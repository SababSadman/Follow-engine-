"""monitor.bat / python follow.py monitor: a live console screen of what the follow engine is doing.

Shows the run state, the account being worked on and the step (profile check / follow / like n of m / waiting and
until when), today's counts against every cap, the cooldown, active hours, the queue, all limits and random gaps from
the settings, the OpenCLI command, the latest actions and the run log. Refreshes every second.
Reads only. The one exception: key S asks an active run to stop at its next step (the same as the Stop button).
Closing the monitor never stops a run.
"""
from __future__ import annotations

import os
import shutil
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import live, pacing, store
from .lock import read_lock
from .settings import FollowSettings

# ---- colours (ANSI; Windows 10+ consoles understand them once VT mode is on) --------------------------------------
_USE_COLOR = not os.environ.get("NO_COLOR")
_C = {"g": "32", "y": "33", "r": "31", "c": "36", "b": "1", "d": "2"}


def c(text: str, color: str) -> str:
    return f"\x1b[{_C[color]}m{text}\x1b[0m" if _USE_COLOR else text


def _vis_len(s: str) -> int:
    import re
    return len(re.sub(r"\x1b\[[0-9;]*m", "", s))


def _fit(s: str, width: int) -> str:
    """Cut a line to the console width without breaking colour codes."""
    if _vis_len(s) <= width:
        return s
    import re
    out, n = [], 0
    for part in re.split(r"(\x1b\[[0-9;]*m)", s):
        if part.startswith("\x1b["):
            out.append(part)
            continue
        room = width - 1 - n
        if room <= 0:
            continue
        out.append(part[:room])
        n += len(part[:room])
    return "".join(out) + "…" + ("\x1b[0m" if _USE_COLOR else "")


def bar(n: int, cap: int, width: int = 20) -> str:
    cap = max(cap, 1)
    filled = min(width, round(width * n / cap))
    color = "g" if n < cap * 0.7 else "y" if n < cap else "r"
    return c("█" * filled, color) + c("░" * (width - filled), "d") + f" {n}/{cap}"


def dur(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    if s >= 3600:
        return f"{s // 3600} h {s % 3600 // 60:02d} min"
    return f"{s // 60} min {s % 60:02d} s" if s >= 60 else f"{s} s"


def _rng(pair, unit: str) -> str:
    lo, hi = pair
    f = (lambda x: f"{x:g}")
    return f"{f(lo)}-{f(hi)} {unit}" if hi != lo else f"{f(lo)} {unit}"


def _hhmm(ts_text: str | None) -> str:
    return f"{store.parse_ts(ts_text).astimezone():%H:%M:%S}" if ts_text else ""


SHORT = {store.QUEUED: "Queued", store.FOLLOWING: "Likes pending", store.REQUESTED: "Requested",
         store.ALREADY: "Already following", store.DONE: "Done", store.SKIPPED: "Skipped", store.REVIEW: "Needs review"}
PHASE_TEXT = {live.STARTING: "STARTING", live.CHECKING: "CHECKING", live.READING: "READING",
              live.PROFILE: "OPENING PROFILE", live.FOLLOW: "FOLLOWING", live.LIKE: "LIKING",
              live.WAITING: "WAITING", live.ENDED: "ENDED"}


def _tail(path: Path | None, n: int) -> list[str]:
    if not path or not Path(path).exists():
        return []
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 8000))
            lines = f.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return lines[-n:]


def _latest_log(S: FollowSettings) -> Path | None:
    try:
        logs = sorted(S.log_dir.glob("follow-*.log"))
    except OSError:
        return None
    return logs[-1] if logs else None


# ---- the screen --------------------------------------------------------------------------------------------------
def render(S: FollowSettings, conn, now: datetime | None = None, width: int = 110) -> list[str]:
    now = now or datetime.now().astimezone()
    L: list[str] = []
    rule = c("─" * min(width, 110), "d")

    def row(label: str, text: str) -> None:
        L.append(f" {c(f'{label:<11}', 'b')}{text}")

    L.append(f" {c('FOLLOW ENGINE · live monitor', 'b')}   {now:%a %d %b %H:%M:%S}   "
             + c("Q close · S stop the run · closing this window never stops a run", "d"))
    L.append(rule)

    # run + what it is doing now
    lock = read_lock(S.lock_path)
    st = live.read(S.live_path)
    if lock:
        log_name = Path(lock.get("log_file") or "").name
        row("RUN", c("RUNNING", "g") + f"  since {str(lock.get('started', ''))[11:19]}  pid {lock.get('pid')}"
            + (f"  · log {log_name}" if log_name else ""))
        if S.stop_path.exists():
            row("", c("Stop requested: the run ends at its next step.", "y"))
        if st and st.get("pid") == lock.get("pid"):
            phase = st.get("phase") or ""
            text = c(PHASE_TEXT.get(phase, phase.upper()), "y" if phase == live.WAITING else "c")
            if phase == live.WAITING and st.get("until"):
                left = (st["until"] - now).total_seconds()
                text += f"  {c(dur(left), 'b')} left · {st.get('detail', '')} (until {st['until']:%H:%M:%S})"
            else:
                text += f"  {st.get('detail', '')}"
            row("NOW", text)
            if st.get("handle"):
                row("ACCOUNT", c("@" + st["handle"], "b") + "  " + " · ".join(
                    x for x in (st.get("company"), st.get("tier")) if x) + f"   https://www.instagram.com/{st['handle']}/")
            else:
                row("ACCOUNT", c("(between accounts)", "d"))
            if st.get("account"):
                row("FROM", f"@{st['account']} (signed in, checked)")
        else:
            row("NOW", "starting…")
    else:
        row("RUN", c("NOT RUNNING", "y") + "  · start it in the Follow Engine window (start.bat) or: "
            "python follow.py run")
        lr = store.last_run(conn)
        if lr:
            ended = f"{store.parse_ts(lr['finished_at']).astimezone():%a %d %b %H:%M}" if lr["finished_at"] else ""
            row("LAST RUN", f"#{lr['id']} {lr['status']} · {lr['end_reason'] or ''} · ended {ended} · "
                f"{lr['accounts']} account(s), {lr['actions']} action(s)")
    row("EXPECTED", f"@{S.expected_username}" if S.expected_username
        else c("not set: put your handle in config/follow.local.yaml", "r"))
    L.append(rule)

    # today against the caps
    b = pacing.budget(conn, now)
    row("FOLLOWS", bar(b.follows_today, S.follows_per_day) + "  today (cap caps.follows_per_day)")
    row("ACTIONS", bar(b.actions_today, S.actions_per_day) + "  today, follows + likes (cap caps.actions_per_day)")
    hour = bar(b.actions_last_hour, S.actions_per_hour) + "  in the last 60 min (cap caps.actions_per_hour)"
    if b.actions_last_hour >= S.actions_per_hour and b.hour_times:
        hour += c(f"  full, frees up at {b.hour_times[0] + timedelta(hours=1):%H:%M:%S}", "y")
    row("LAST HOUR", hour)
    inside = pacing.in_active_hours(now, S)
    row("HOURS", pacing.active_text(S) + "  " + (c("inside now", "g") if inside else
                                                 c(f"outside now, next start {pacing.next_active_start(now, S):%a %H:%M}", "y")))
    cd = store.cooldown(conn, now)
    row("COOLDOWN", c(f"ACTIVE until {pacing.local(cd[0]):%a %d %b %H:%M} ({dur((cd[0] - now).total_seconds())} left): "
                      f"{cd[1]}", "r") if cd else c("none", "g"))
    counts = store.counts_by_state(conn)
    row("QUEUE", " · ".join(f"{SHORT[k]} {c(str(counts[k]), 'b')}" for k in store.STATES))
    L.append(rule)

    # the settings in force
    lo, hi = S.likes_range
    likes = f"{lo}-{hi}" if hi != lo else f"{lo}"
    row("LIMITS", f"follows/day {S.follows_per_day} · actions/day {S.actions_per_day} · actions/hour "
        f"{S.actions_per_hour} · likes per account {likes} (random)")
    row("GAPS", f"between accounts {_rng(S.gap('between_accounts_minutes'), 'min')} · look at profile "
        f"{_rng(S.gap('profile_view_seconds'), 's')} · follow→1st like {_rng(S.gap('follow_to_like_seconds'), 's')}")
    row("", f"between likes {_rng(S.gap('between_likes_seconds'), 's')} · after a skipped profile "
        f"{_rng(S.gap('after_skip_seconds'), 's')}   (each wait is random inside its range)")
    row("SAFETY", f"cooldown {S.cooldown_hours:g} h after an Instagram warning · stop after "
        f"{S.max_consecutive_errors} errors in a row · re-read follows every {S.following_refresh_hours:g} h")
    row("OPENCLI", " ".join(S.opencli_command) + f" · profile {S.opencli_profile or '(auto)'} · timeout "
        f"{S.opencli_timeout:g} s")
    L.append(rule)

    # latest actions
    L.append(f" {c('RECENT ACTIONS', 'b')}")
    acts = conn.execute("SELECT at, handle, action, post_index, ok, kind, status, message, counted FROM actions "
                        "ORDER BY id DESC LIMIT 8").fetchall()
    if not acts:
        L.append(c("   nothing yet", "d"))
    for a in acts:
        res = c("ok", "g") if a["ok"] else c(a["kind"] or "failed", "r")
        what = a["action"] + (f" {a['post_index']}" if a["post_index"] else "")
        extra = a["status"] or a["message"] or ""
        L.append(f"   {_hhmm(a['at'])}  {what:<9} {('@' + a['handle']) if a['handle'] else '':<32} {res:<12} "
                 f"{extra}{c('  (counts)', 'd') if a['counted'] else ''}")
    L.append(rule)

    # log tail
    log_path = Path(lock["log_file"]) if lock and lock.get("log_file") else _latest_log(S)
    L.append(f" {c('LOG', 'b')} " + c(log_path.name if log_path else "(no run yet)", "d"))
    for line in _tail(log_path, 8):
        color = "r" if " WARNING " in line or " ERROR " in line else "d"
        L.append("   " + c(line, color))
    return [_fit(x, width) for x in L]


# ---- the loop ----------------------------------------------------------------------------------------------------
def _key() -> str:
    if sys.platform == "win32":
        import msvcrt
        if msvcrt.kbhit():
            return msvcrt.getwch().lower()
    return ""


def run(S: FollowSettings, refresh: float = 1.0) -> int:
    if sys.platform == "win32":
        os.system("")  # turns on ANSI colours in the Windows console
    msg, msg_until = "", 0.0
    sys.stdout.write("\x1b[?25l")  # hide the cursor
    try:
        while True:
            conn = store.connect(S.db_path)
            try:
                width = max(60, shutil.get_terminal_size((110, 40)).columns)
                lines = render(S, conn, width=width)
            finally:
                conn.close()
            if msg and time.monotonic() < msg_until:
                lines.append(" " + c(msg, "y"))
            sys.stdout.write("\x1b[H\x1b[2J" + "\n".join(lines) + "\n")
            sys.stdout.flush()
            end = time.monotonic() + refresh
            while time.monotonic() < end:
                k = _key()
                if k == "q":
                    return 0
                if k == "s":
                    if read_lock(S.lock_path):
                        S.stop_path.parent.mkdir(parents=True, exist_ok=True)
                        S.stop_path.write_text(datetime.now().isoformat(), encoding="utf-8")
                        msg = "Stop requested. The run ends at its next step (a call already sent finishes first)."
                    else:
                        msg = "No run is active."
                    msg_until = time.monotonic() + 8
                    break
                time.sleep(0.1)
    except KeyboardInterrupt:
        return 0
    finally:
        sys.stdout.write("\x1b[?25h\x1b[0m\n")
        sys.stdout.flush()

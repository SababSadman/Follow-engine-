"""The Live monitor page (http://localhost:8503/monitor): what the follow engine is doing right now.

Shows the run state, the account being worked on and the step (profile check / follow / like n of m / waiting, with a
countdown), today's counts against every cap, active hours, cooldown, the queue, every limit and random wait in force,
the latest actions and the run log. The live part refreshes every 2 seconds on its own.
Reads only. The one exception is "Stop the run", which asks an active run to stop at its next step.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from . import live, pacing, store
from .lock import read_lock
from .monitor import PHASE_TEXT, SHORT, _latest_log, _rng, _tail, dur
from .settings import ConfigError, FollowSettings, load

PHASE_ICON = {live.CHECKING: ":material/fact_check:", live.READING: ":material/list:",
              live.PROFILE: ":material/person_search:", live.FOLLOW: ":material/person_add:",
              live.LIKE: ":material/favorite:", live.WAITING: ":material/hourglass_top:",
              live.ENDED: ":material/stop_circle:", live.STARTING: ":material/play_circle:"}


def render(root: Path) -> None:
    try:
        S = load(root=Path(root))
    except ConfigError as e:
        st.error(str(e), title="Settings problem (config/follow.yaml or config/follow.local.yaml)")
        return
    st.caption("Updates by itself every 2 seconds. This page only watches; leaving it never stops a run.")
    if not S.expected_username:
        from .settings_ui import handle_box
        st.warning("Put your Instagram handle below before the first run.", title="Instagram handle not set",
                   icon=":material/warning:")
        handle_box(Path(root), "mon_handle")
    _live_view(S)
    _settings_view(S)


def _local(text: str | None) -> str:
    return f"{store.parse_ts(text).astimezone():%a %d %b %H:%M:%S}" if text else ""


@st.fragment(run_every="2s")
def _live_view(S: FollowSettings) -> None:
    now = datetime.now().astimezone()
    lock = read_lock(S.lock_path)
    lv = live.read(S.live_path)
    mine = bool(lock and lv and lv.get("pid") == lock.get("pid"))
    conn = store.connect(S.db_path)
    try:
        _run_box(S, conn, lock, now)
        _now_box(S, lv if mine else None, lock, now)
        _today(S, conn, now)
        _queue(conn)
        _recent(S, conn, lock)
    finally:
        conn.close()


def _run_box(S: FollowSettings, conn, lock: dict | None, now: datetime) -> None:
    if lock:
        log_name = Path(lock.get("log_file") or "").name
        with st.container(horizontal=True, vertical_alignment="center"):
            st.success(f"Started {str(lock.get('started', ''))[11:19]} · pid {lock.get('pid')}"
                       + (f" · log {log_name}" if log_name else ""), title="Running", icon=":material/play_circle:")
            stop = st.button("Stop the run", icon=":material/stop:", key="mon_stop",
                             disabled=S.stop_path.exists(),
                             help="Asks the run to stop at its next step. A call already sent to Instagram finishes first.")
        if stop:
            S.stop_path.parent.mkdir(parents=True, exist_ok=True)
            S.stop_path.write_text(datetime.now().isoformat(), encoding="utf-8")
            st.toast("Stop requested. The run ends at its next step.")
        if S.stop_path.exists():
            st.warning("The run ends at its next step.", title="Stop requested", icon=":material/pending:")
    else:
        lr = store.last_run(conn)
        last = (f"Last run #{lr['id']}: {lr['status']} · {lr['end_reason'] or ''} · ended {_local(lr['finished_at'])} · "
                f"{lr['accounts']} account(s), {lr['actions']} action(s)") if lr else "No run yet."
        st.info(last + " Start a run on the Follow page.", title="Not running", icon=":material/pause_circle:")


def _now_box(S: FollowSettings, lv: dict | None, lock: dict | None, now: datetime) -> None:
    with st.container(border=True):
        st.markdown("**Right now**")
        if not lock:
            st.caption("Nothing is running.")
        elif not lv:
            st.caption("The run is starting…")
        else:
            phase = lv.get("phase") or ""
            handle = lv.get("handle")
            with st.container(horizontal=True):
                st.metric("Step", PHASE_TEXT.get(phase, phase.upper()).capitalize(), icon=PHASE_ICON.get(phase),
                          border=True, help="What the run is doing this moment")
                st.metric("Account", f"@{handle}" if handle else "between accounts", border=True,
                          help="The Instagram account being worked on")
                st.metric("Following from", f"@{lv['account']}" if lv.get("account") else "checking…", border=True,
                          help="The Instagram account Chrome is signed in to (checked at the start of the run)")
            if handle:
                bits = " · ".join(x for x in (lv.get("company"), lv.get("tier")) if x)
                st.markdown(f"{bits}  ·  [open the profile](https://www.instagram.com/{handle}/)" if bits else
                            f"[open the profile](https://www.instagram.com/{handle}/)")
            if phase == live.WAITING and lv.get("until"):
                start, end = lv.get("at") or now, lv["until"]
                total = max(1.0, (end - start).total_seconds())
                left = max(0.0, (end - now).total_seconds())
                st.progress(min(1.0, max(0.0, 1 - left / total)),
                            text=f"Waiting {dur(left)} more · {lv.get('detail', '')} (until {end:%H:%M:%S})")
            else:
                st.caption(lv.get("detail") or "")


def _cap(label: str, n: int, cap: int, help_text: str) -> None:
    with st.container(border=True):
        st.metric(label, f"{n} / {cap}", help=help_text)
        st.progress(min(1.0, n / max(cap, 1)))


def _today(S: FollowSettings, conn, now: datetime) -> None:
    from .ui import limits_link
    st.subheader("Today")
    limits_link()
    b = pacing.budget(conn, now)
    with st.container(horizontal=True):
        _cap("Follows today", b.follows_today, S.follows_per_day, "caps.follows_per_day in config/follow.yaml")
        _cap("Actions today", b.actions_today, S.actions_per_day,
             "Follows + likes today. caps.actions_per_day in config/follow.yaml")
        _cap("Last 60 minutes", b.actions_last_hour, S.actions_per_hour,
             "Rolling hour; when full, the run waits. caps.actions_per_hour in config/follow.yaml")
        inside = pacing.in_active_hours(now, S)
        with st.container(border=True):
            st.metric("Active hours", "Now" if inside else f"{pacing.next_active_start(now, S):%a %H:%M}",
                      help=pacing.active_text(S))
            st.caption(pacing.active_text(S))
    if b.actions_last_hour >= S.actions_per_hour and b.hour_times:
        free = b.hour_times[0] + pd.Timedelta(hours=1)
        st.caption(f"Hourly limit full: the next action fits at {free.astimezone():%H:%M:%S}.")
    cd = store.cooldown(conn, now)
    if cd:
        st.error(f"Nothing runs until {pacing.local(cd[0]):%a %d %b %H:%M} ({dur((cd[0] - now).total_seconds())} left). "
                 f"Reason: {cd[1]}. Don't clear it; tell the owner.", title="Cooldown after an Instagram warning",
                 icon=":material/block:")


def _queue(conn) -> None:
    st.subheader("Queue")
    counts = store.counts_by_state(conn)
    with st.container(horizontal=True):
        for k in store.STATES:
            st.metric(SHORT[k], counts[k], border=True)


def _recent(S: FollowSettings, conn, lock: dict | None) -> None:
    with st.container(horizontal=True, vertical_alignment="bottom"):
        st.subheader("Recent actions")
        rows = st.segmented_control("Show", [15, 50, 100, 500], default=15, key="mon_rows",
                                    format_func=lambda n: f"last {n}", required=True)
    acts = pd.DataFrame([dict(r) for r in conn.execute(
        "SELECT at, handle, action, post_index, ok, kind, status, message, counted FROM actions "
        "ORDER BY id DESC LIMIT ?", (int(rows or 15),))])
    if acts.empty:
        st.caption("Nothing done yet.")
    else:
        acts["at"] = acts["at"].map(_local)
        acts["result"] = acts.apply(lambda r: "ok" if r["ok"] else r["kind"], axis=1)
        acts["counted"] = acts["counted"].map({1: "yes", 0: ""})
        acts["post_index"] = acts["post_index"].map(lambda v: "" if pd.isna(v) else str(int(v)))
        st.dataframe(acts[["at", "action", "handle", "post_index", "result", "status", "message", "counted"]],
                     alt="The latest profile checks, follows and likes", hide_index=True,
                     column_config={"at": "Time", "action": "Action", "handle": "Instagram", "post_index": "Post",
                                    "result": "Result", "status": "Status",
                                    "message": st.column_config.TextColumn("Message", width="large"),
                                    "counted": st.column_config.TextColumn("Counts toward limits")})
    log_path = Path(lock["log_file"]) if lock and lock.get("log_file") else _latest_log(S)
    st.subheader("Run log")
    lines = _tail(log_path, 15)
    if lines:
        st.caption(log_path.name)
        st.code("\n".join(lines), language=None)
    else:
        st.caption("No run yet.")


def settings_rows(S: FollowSettings) -> list[dict]:
    lo, hi = S.likes_range
    return [
        {"Setting": "Follows per day", "Value": str(S.follows_per_day), "Set in": "caps.follows_per_day"},
        {"Setting": "Actions per day (follows + likes)", "Value": str(S.actions_per_day), "Set in": "caps.actions_per_day"},
        {"Setting": "Actions per rolling hour", "Value": str(S.actions_per_hour), "Set in": "caps.actions_per_hour"},
        {"Setting": "Likes per account (random)", "Value": f"{lo}-{hi}" if hi != lo else str(lo),
         "Set in": "likes_per_account"},
        {"Setting": "Wait: look at the profile before following", "Value": _rng(S.gap("profile_view_seconds"), "s"),
         "Set in": "gaps.profile_view_seconds"},
        {"Setting": "Wait: follow → first like", "Value": _rng(S.gap("follow_to_like_seconds"), "s"),
         "Set in": "gaps.follow_to_like_seconds"},
        {"Setting": "Wait: between likes", "Value": _rng(S.gap("between_likes_seconds"), "s"),
         "Set in": "gaps.between_likes_seconds"},
        {"Setting": "Wait: before the next account", "Value": _rng(S.gap("between_accounts_minutes"), "min"),
         "Set in": "gaps.between_accounts_minutes"},
        {"Setting": "Wait: after a skipped profile", "Value": _rng(S.gap("after_skip_seconds"), "s"),
         "Set in": "gaps.after_skip_seconds"},
        {"Setting": "Active hours", "Value": pacing.active_text(S), "Set in": "active.hours / active.days"},
        {"Setting": "Cooldown after an Instagram warning", "Value": f"{S.cooldown_hours:g} h",
         "Set in": "safety.cooldown_hours_on_warning"},
        {"Setting": "Stop after errors in a row", "Value": str(S.max_consecutive_errors),
         "Set in": "safety.max_consecutive_errors"},
        {"Setting": "Re-read who you already follow", "Value": f"every {S.following_refresh_hours:g} h",
         "Set in": "sync.following_refresh_hours"},
        {"Setting": "Instagram account (expected)", "Value": f"@{S.expected_username}" if S.expected_username else "not set",
         "Set in": "follow.local.yaml: account.expected_username"},
        {"Setting": "OpenCLI command", "Value": " ".join(S.opencli_command), "Set in": "opencli.command"},
        {"Setting": "Chrome profile", "Value": S.opencli_profile or "(the one connected)", "Set in": "opencli.profile"},
    ]


def _settings_view(S: FollowSettings) -> None:
    st.subheader("Limits and random waits in force")
    from .ui import limits_link
    limits_link()
    st.caption("Each wait is a random time inside its range. Set by the owner in config/follow.yaml "
               "(your own handle and OpenCLI details in config/follow.local.yaml).")
    st.dataframe(pd.DataFrame(settings_rows(S)), alt="Every limit and random wait the follow run uses",
                 hide_index=True, column_config={"Setting": st.column_config.TextColumn(width="large"),
                                                 "Value": st.column_config.TextColumn(width="medium")})

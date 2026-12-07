"""The follow + like loop.

Per account: open the profile and check it -> wait -> follow -> wait -> like post 1 -> wait -> like post 2 (-> 3).
The check reads, fresh from Instagram, whether this account already follows the profile (or has a request
pending). If so the profile is marked and skipped: nothing is sent, and the next account comes after a short gap.
Before every account the caps, active hours, cooldown and a stop request are checked. Any Instagram warning
ends the run at once and starts a cooldown. Every OpenCLI call is written to the actions table as it happens.
"""
from __future__ import annotations

import logging
import os
import random
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import live
from . import opencli as oc
from . import pacing, store
from .settings import FollowSettings

log = logging.getLogger("follow")


@dataclass
class Outcome:
    stop: str = ""        # non-empty: end the run with this reason
    error: bool = False   # an unexplained error (counts toward max_consecutive_errors)
    skipped: bool = False  # nothing was sent (already followed / requested / not found): short gap, not counted


class Runner:
    def __init__(self, settings: FollowSettings, conn, cli: oc.OpenCLI, clock: pacing.Clock | None = None,
                 rng: random.Random | None = None):
        self.s = settings
        self.conn = conn
        self.cli = cli
        self.clock = clock or pacing.Clock()
        self.rng = rng or random.Random()
        self.stop_requested = False
        self.run_id: int | None = None
        self.me = ""                       # the signed-in Instagram account, once checked
        self.current: dict | None = None   # the account being worked on (for the live status)

    # ---- stop + waiting ------------------------------------------------------------------------------------------
    def request_stop(self) -> None:
        self.stop_requested = True

    def stopping(self) -> bool:
        return self.stop_requested or self.s.stop_path.exists()

    def _live(self, phase: str, detail: str = "", until: datetime | None = None) -> None:
        """What the run is doing now -> data/follow.live.json (shown by monitor.bat and the window)."""
        c = self.current or {}
        live.write(self.s.live_path, pid=os.getpid(), run_id=self.run_id, phase=phase, detail=detail, until=until,
                   account=self.me, handle=c.get("handle"), company=c.get("company_name"), tier=c.get("tier"),
                   at=self.clock.now())

    def wait(self, seconds: float, why: str = "") -> bool:
        """Sleep in short steps; False as soon as a stop is requested."""
        if seconds > 0 and why:
            log.info("waiting %s (%s)", _dur(seconds), why)
        end = self.clock.now() + timedelta(seconds=seconds)
        if seconds > 0:
            self._live(live.WAITING, why or "waiting", until=end)
        while True:
            if self.stopping():
                return False
            left = (end - self.clock.now()).total_seconds()
            if left <= 0:
                return True
            self.clock.sleep(min(1.0, left))

    # ---- helpers -------------------------------------------------------------------------------------------------
    def _record(self, handle: str | None, action: str, res: oc.Result, counted: bool, post_index: int | None = None,
                status: str = "") -> None:
        store.record_action(self.conn, self.run_id, handle, action, res.ok, res.kind, status or res.status,
                            "" if res.ok else res.text(), post_index=post_index, counted=counted,
                            at=self.clock.now())

    def _cooldown(self, why: str) -> str:
        until = self.clock.now() + timedelta(hours=self.s.cooldown_hours)
        store.set_cooldown(self.conn, until, why)
        msg = f"Instagram warning: {why}. Cooldown until {pacing.local(until):%a %d %b %H:%M}"
        log.warning(msg)
        return msg

    # ---- preflight -----------------------------------------------------------------------------------------------
    def preflight(self) -> tuple[bool, str, str]:
        """(ok, reason, my_handle). Nothing is sent to Instagram here; only reads."""
        now = self.clock.now()
        if not self.s.expected_username:
            return False, "Set your Instagram handle (expected_username) in config/follow.local.yaml first", ""
        cd = store.cooldown(self.conn, now)
        if cd:
            return False, f"Cooldown until {pacing.local(cd[0]):%a %d %b %H:%M} ({cd[1]})", ""
        if not pacing.in_active_hours(now, self.s):
            nxt = pacing.next_active_start(now, self.s)
            return False, f"Outside active hours ({pacing.active_text(self.s)}). Next start {nxt:%a %d %b %H:%M}", ""
        verdict, msg = pacing.budget(self.conn, now).check(self.s, 1, True)
        if verdict == "day":
            return False, msg.capitalize() + ". It continues tomorrow", ""
        ok, why = oc.doctor_ok(self.cli.doctor())
        if not ok:
            return False, f"Chrome is not ready: {why}", ""
        if not self.cli.has_state_check():
            return False, ("The 'already following?' check is not installed in OpenCLI. "
                           "Run: python follow.py install-check"), ""
        who = self.cli.whoami()
        if not who.ok:
            return False, f"Could not read the signed-in Instagram account: {who.text()}", ""
        me = str(who.row().get("username") or "").lower()
        if me != self.s.expected_username:
            return False, (f"Chrome is signed in to @{me or '?'}, but config/follow.local.yaml expects "
                           f"@{self.s.expected_username}. Nothing was done"), me
        return True, "", me

    def refresh_following(self, me: str, force: bool = False) -> str:
        """Marks queued accounts you already follow. Returns a stop reason on an Instagram warning, else ''."""
        last = store.get_meta(self.conn, "following_checked_at")
        if not force and last:
            age = self.clock.now() - store.parse_ts(last)
            if age < timedelta(hours=self.s.following_refresh_hours):
                return ""
        log.info("reading the accounts @%s already follows (up to %d)", me, self.s.following_limit)
        self._live(live.READING, f"reading the accounts @{me} already follows")
        res = self.cli.following(me, self.s.following_limit)
        self._record(None, "check", res, counted=False, status="following list")
        if res.ok:
            rows = res.data if isinstance(res.data, list) else []
            n = store.mark_already_following(self.conn, (str(r.get("username") or "") for r in rows))
            store.set_meta(self.conn, "following_checked_at", store.ts(self.clock.now()))
            store.set_meta(self.conn, "following_count", str(len(rows)))
            log.info("you follow %d accounts; %d queued targets marked already following", len(rows), n)
            return ""
        if res.kind in oc.STOP_KINDS:
            return self._cooldown(res.text())
        log.warning("could not read your following list (%s); continuing", res.text())
        return ""

    # ---- one account ---------------------------------------------------------------------------------------------
    def _fail(self, handle: str, stage: str, res: oc.Result) -> Outcome:
        """A profile or follow call failed."""
        if res.kind == oc.NOT_FOUND:
            store.set_state(self.conn, handle, store.SKIPPED, f"Profile not found ({res.message})")
            log.info("@%s: profile not found, skipped", handle)
            return Outcome(skipped=True)
        if res.kind in oc.STOP_KINDS:
            if stage == "follow":
                store.set_state(self.conn, handle, store.REVIEW,
                                "Instagram warning during follow; check the profile to see whether it went through")
            return Outcome(stop=self._cooldown(res.text()))
        if res.kind == oc.BROWSER:
            return Outcome(stop=f"Chrome not reachable: {res.text()}")
        if res.kind == oc.SETUP:
            return Outcome(stop=f"OpenCLI is missing a command ({res.text()}). Run: python follow.py install-check")
        if res.kind == oc.TIMEOUT:
            if stage == "follow":
                store.set_state(self.conn, handle, store.REVIEW, "No answer while following; check the profile by hand")
            return Outcome(stop=f"OpenCLI did not answer ({stage} @{handle})")
        store.set_state(self.conn, handle, store.REVIEW, f"{stage} failed: {res.text()}")
        log.warning("@%s: %s failed: %s", handle, stage, res.text())
        return Outcome(error=True)

    def process(self, t, planned_likes: int) -> Outcome:
        self.current = {"handle": t["handle"], "company_name": t["company_name"], "tier": t["tier"]}
        try:
            return self._process(t, planned_likes)
        finally:
            self.current = None

    def _process(self, t, planned_likes: int) -> Outcome:
        h = t["handle"]
        if t["state"] == store.QUEUED:
            log.info("@%s (%s): opening profile, checking whether you already follow it", h, t["company_name"] or "")
            self._live(live.PROFILE, "opening the profile, checking whether you already follow it")
            res = self.cli.state(h)
            row = res.row()
            following, requested = row.get("following"), row.get("requested")
            seen = ("already following" if following is True else "request already pending" if requested is True
                    else "not followed yet" if following is False else "follow status unclear")
            self._record(h, "profile", res, counted=False, status=seen if res.ok else "")
            if not res.ok:
                return self._fail(h, "profile", res)
            stamp = store.ts(self.clock.now())
            if following is True:
                store.update_target(self.conn, h, state=store.ALREADY, last_action_at=stamp, likes_target=0,
                                    note="Already followed (seen on the profile); skipped")
                log.info("@%s: you already follow it; skipped", h)
                return Outcome(skipped=True)
            if requested is True:
                store.update_target(self.conn, h, state=store.REQUESTED, last_action_at=stamp, likes_target=0,
                                    note="Follow request was already pending; skipped")
                log.info("@%s: follow request already pending; skipped", h)
                return Outcome(skipped=True)
            if following is not False:
                store.set_state(self.conn, h, store.REVIEW,
                                "Could not tell whether you already follow it; nothing was sent")
                log.warning("@%s: follow status unclear (%s); nothing sent", h, row)
                return Outcome(error=True)
            posts = row.get("posts")
            posts = int(posts) if isinstance(posts, (int, float)) or str(posts).isdigit() else None
            if not self.wait(pacing.pick(self.rng, self.s.gap("profile_view_seconds")), "looking at the profile"):
                return Outcome(stop="stopped by you")
            self._live(live.FOLLOW, "following")
            res = self.cli.follow(h)
            sent = res.ok or res.kind not in (oc.BROWSER, oc.NOT_FOUND)
            self._record(h, "follow", res, counted=sent)
            if not res.ok:
                return self._fail(h, "follow", res)
            now = store.ts(self.clock.now())
            if res.status.lower().startswith("request"):
                store.update_target(self.conn, h, state=store.REQUESTED, followed_at=now, likes_target=0,
                                    note="Private account: follow request sent")
                log.info("@%s: private, follow request sent", h)
                return Outcome()
            target = planned_likes if posts is None else min(planned_likes, posts)
            store.update_target(self.conn, h, state=store.FOLLOWING if target else store.DONE, followed_at=now,
                                likes_target=target, likes_done=0,
                                note=None if target or not planned_likes else "No posts to like")
            log.info("@%s: followed; liking %d post(s)", h, target)
            t = store.get_target(self.conn, h)
            first_gap = self.s.gap("follow_to_like_seconds")
        else:
            log.info("@%s: resuming likes (%d of %d done)", h, t["likes_done"], t["likes_target"] or 0)
            first_gap = self.s.gap("between_likes_seconds")

        target, done = int(t["likes_target"] or 0), int(t["likes_done"] or 0)
        note = None
        for idx in range(done + 1, target + 1):
            gap = first_gap if idx == done + 1 else self.s.gap("between_likes_seconds")
            if not self.wait(pacing.pick(self.rng, gap), f"before like {idx}"):
                return Outcome(stop="stopped by you")  # stays 'following'; the next run continues the likes
            self._live(live.LIKE, f"liking post {idx} of {target}")
            res = self.cli.like(h, idx)
            already = res.ok and "already" in res.status.lower()
            sent = (res.ok and not already) or res.kind not in (oc.OK, oc.BROWSER, oc.NOT_FOUND)
            self._record(h, "like", res, counted=sent, post_index=idx)
            if res.ok:
                store.update_target(self.conn, h, likes_done=idx)
                continue
            if res.kind == oc.NOT_FOUND:
                note = f"Only {idx - 1} post(s) could be liked ({res.message})"
                break
            if res.kind in oc.STOP_KINDS:
                return Outcome(stop=self._cooldown(res.text()))
            if res.kind in oc.HALT_KINDS:
                # Safe to resume: `like` checks first and never un-likes a post that is already liked.
                return Outcome(stop=f"{'Chrome not reachable' if res.kind == oc.BROWSER else 'OpenCLI did not answer'}: "
                                    f"{res.text()}")
            note = f"Like {idx} failed: {res.text()}"
            store.update_target(self.conn, h, state=store.DONE, note=note)
            log.warning("@%s: %s", h, note)
            return Outcome(error=True)
        store.update_target(self.conn, h, state=store.DONE, **({"note": note} if note else {}))
        log.info("@%s: done", h)
        return Outcome()

    # ---- the run -------------------------------------------------------------------------------------------------
    def run(self, hours: float | None = None, max_accounts: int | None = None) -> str:
        """Returns why the run ended."""
        try:
            self.s.stop_path.unlink()
        except FileNotFoundError:
            pass
        self.run_id = store.start_run(self.conn, os.getpid())
        self._live(live.CHECKING, "checking Chrome, the extension and the signed-in Instagram account")
        ok, why, me = self.preflight()
        if not ok:
            log.warning("not started: %s", why)
            store.finish_run(self.conn, self.run_id, "refused", why)
            self._live(live.ENDED, "not started: " + why)
            return why
        self.me = me
        log.info("signed in as @%s; caps today: %d actions, %d follows, %d per hour", me, self.s.actions_per_day,
                 self.s.follows_per_day, self.s.actions_per_hour)
        reason = self.refresh_following(me)
        status = "stopped" if reason else "ok"
        if not reason:
            reason, status = self._loop(hours, max_accounts)
        store.finish_run(self.conn, self.run_id, status, reason)
        self._live(live.ENDED, reason)
        log.info("run ended: %s", reason)
        return reason

    def _loop(self, hours: float | None, max_accounts: int | None) -> tuple[str, str]:
        deadline = self.clock.now() + timedelta(hours=hours) if hours else None
        lo, hi = self.s.likes_range
        accounts = errors = skipped = 0
        gap_due = skip_gap_due = False
        planned: dict[str, int] = {}
        while True:
            if self.stopping():
                return "stopped by you", "stopped"
            if max_accounts and accounts >= max_accounts:
                return f"done {accounts} account(s) as asked" + (f" ({skipped} skipped)" if skipped else ""), "ok"
            now = self.clock.now()
            if deadline and now >= deadline:
                return "time limit reached", "ok"
            cd = store.cooldown(self.conn, now)
            if cd:
                return f"cooldown until {pacing.local(cd[0]):%a %d %b %H:%M}", "stopped"
            if not pacing.in_active_hours(now, self.s):
                return "outside active hours", "ok"
            t = store.next_target(self.conn)
            if t is None:
                return "all accounts done" + (f" ({skipped} skipped this run)" if skipped else ""), "ok"
            resuming = t["state"] == store.FOLLOWING
            if resuming:
                needed = max(0, int(t["likes_target"] or 0) - int(t["likes_done"] or 0))
            else:
                planned.setdefault(t["handle"], self.rng.randint(lo, hi))
                needed = 1 + planned[t["handle"]]
            b = pacing.budget(self.conn, now)
            verdict, msg = b.check(self.s, needed, not resuming)
            if verdict == "day":
                return msg + "; it continues tomorrow", "ok"
            if verdict == "hour":
                wait_s = b.hour_wait(self.s, needed, now)
                if deadline and now + timedelta(seconds=wait_s) >= deadline:
                    return "time limit reached", "ok"
                if not self.wait(wait_s, msg):
                    return "stopped by you", "stopped"
                continue
            if gap_due:
                gap_due = False
                if not self.wait(pacing.pick(self.rng, self.s.gap("between_accounts_minutes")) * 60, "before the next account"):
                    return "stopped by you", "stopped"
                continue  # re-check hours, caps and stop after the wait
            if skip_gap_due:
                skip_gap_due = False
                if not self.wait(pacing.pick(self.rng, self.s.gap("after_skip_seconds")), "after a skipped profile"):
                    return "stopped by you", "stopped"
                continue
            out = self.process(t, planned.pop(t["handle"], 0) if not resuming else 0)
            if out.skipped:
                # Nothing was sent: it does not count toward --max-accounts and gets a short gap, not the long one.
                skipped += 1
                errors = 0
                if out.stop:
                    return out.stop, "stopped"
                skip_gap_due = True
                continue
            accounts += 1
            store.add_run_account(self.conn, self.run_id)
            if out.stop:
                return out.stop, "stopped"
            errors = errors + 1 if out.error else 0
            if errors >= self.s.max_consecutive_errors:
                return f"{errors} errors in a row; check the accounts marked Needs review", "stopped"
            gap_due = True


def _dur(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s // 60} min {s % 60} s" if s >= 60 else f"{s} s"


def plan_preview(settings: FollowSettings, conn, n: int, now: datetime | None = None) -> dict:
    """What a run would do next, without sending anything (run --dry-run)."""
    now = now or pacing.Clock().now()
    b = pacing.budget(conn, now)
    lo, hi = settings.likes_range
    cd = store.cooldown(conn, now)
    return {
        "targets": [dict(r) for r in store.queue_preview(conn, n)],
        "likes_range": (lo, hi),
        "actions_today": b.actions_today, "follows_today": b.follows_today, "actions_last_hour": b.actions_last_hour,
        "in_active_hours": pacing.in_active_hours(now, settings),
        "next_active": pacing.next_active_start(now, settings),
        "active_text": pacing.active_text(settings),
        "cooldown": cd,
        "accounts_left_today": int(max(0, min(settings.follows_per_day - b.follows_today,
                                              (settings.actions_per_day - b.actions_today) // (1 + (lo + hi) / 2)))),
    }

"""Caps, active hours and random waits. Times are this computer's local time; the tracker stores UTC."""
from __future__ import annotations

import random
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import store
from .settings import WEEKDAYS, FollowSettings


class Clock:
    """Real time. Tests use a fake with the same two methods."""

    def now(self) -> datetime:
        return datetime.now().astimezone()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


def local(dt: datetime) -> datetime:
    return dt.astimezone()


def day_start(now: datetime) -> datetime:
    n = local(now)
    return n.replace(hour=0, minute=0, second=0, microsecond=0)


def in_active_hours(now: datetime, s: FollowSettings) -> bool:
    n = local(now)
    start, end = s.active_window
    minute = n.hour * 60 + n.minute
    return n.weekday() in s.active_days and start <= minute < end


def next_active_start(now: datetime, s: FollowSettings) -> datetime:
    """The next moment inside the active window (now, if already inside)."""
    if in_active_hours(now, s):
        return now
    n = local(now)
    start, _ = s.active_window
    for add in range(0, 8):
        d = (n + timedelta(days=add)).replace(hour=start // 60, minute=start % 60, second=0, microsecond=0)
        if d > n and d.weekday() in s.active_days:
            return d
    return n + timedelta(days=7)  # pragma: no cover - at least one day is always active


def active_text(s: FollowSettings) -> str:
    start, end = s.active_window
    days = ", ".join(WEEKDAYS[d] for d in s.active_days)
    return f"{start // 60:02d}:{start % 60:02d}-{end // 60:02d}:{end % 60:02d} on {days}"


@dataclass
class Budget:
    actions_today: int
    follows_today: int
    actions_last_hour: int
    hour_times: list  # counted action times in the last hour, oldest first

    def check(self, s: FollowSettings, needed_actions: int, needs_follow: bool) -> tuple[str, str]:
        """('ok' | 'day' | 'hour', message) for starting work that sends `needed_actions` actions."""
        if needs_follow and self.follows_today >= s.follows_per_day:
            return "day", f"daily follow cap reached ({self.follows_today}/{s.follows_per_day})"
        if self.actions_today + needed_actions > s.actions_per_day:
            return "day", f"daily action cap reached ({self.actions_today}/{s.actions_per_day})"
        if self.actions_last_hour + needed_actions > s.actions_per_hour:
            return "hour", f"hourly cap reached ({self.actions_last_hour}/{s.actions_per_hour} in the last hour)"
        return "ok", ""

    def hour_wait(self, s: FollowSettings, needed_actions: int, now: datetime) -> float:
        """Seconds until enough of the last hour's actions age out to fit `needed_actions` more."""
        drop = self.actions_last_hour + needed_actions - s.actions_per_hour
        if drop <= 0:
            return 0.0
        oldest = self.hour_times[drop - 1]
        return max(1.0, (oldest + timedelta(hours=1) - now).total_seconds() + 1)


def budget(conn, now: datetime) -> Budget:
    start = day_start(now)
    hour = now - timedelta(hours=1)
    hour_times = store.counted_times(conn, hour)
    return Budget(actions_today=len(store.counted_times(conn, start)),
                  follows_today=len(store.counted_times(conn, start, "follow")),
                  actions_last_hour=len(hour_times), hour_times=hour_times)


def pick(rng: random.Random, pair: tuple[float, float]) -> float:
    lo, hi = pair
    return lo if hi <= lo else rng.uniform(lo, hi)

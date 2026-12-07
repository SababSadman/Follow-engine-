"""The Settings page (http://localhost:8503/settings): change the Instagram handle, the daily limits, likes per
account, every random wait, active hours and the safety values from the screen.

Saved for this computer only, in config/follow.local.yaml (config/follow.yaml keeps the team values). A value equal
to the team value is not stored, so later team changes still reach this computer. A run that is already going keeps
the limits it started with; changes apply from the next run.
"""
from __future__ import annotations

from datetime import time
from pathlib import Path

import streamlit as st

from .lock import read_lock
from .settings import (WEEKDAYS, ConfigError, FollowSettings, limits_editable, load, local_overrides, read_local,
                       reset_limits, save_changes, team_raw)

KEY = "set_"  # widget key prefix on this page


def _pair_team(team: dict, *path) -> str:
    v = team
    for k in path:
        v = v[k]
    if isinstance(v, (list, tuple)):
        return f"{v[0]:g}-{v[1]:g}" if v[0] != v[1] else f"{v[0]:g}"
    return f"{v:g}" if isinstance(v, (int, float)) else str(v)


def _t(minutes: int) -> time:
    return time(min(23, minutes // 60), minutes % 60 if minutes < 24 * 60 else 59)


def save_handle(root: Path, handle: str) -> FollowSettings:
    """Used by the handle box on the Follow page too."""
    return save_changes(root, {("account", "expected_username"): handle.strip().lstrip("@").lower()})


def handle_box(root: Path, key: str) -> None:
    """A small form to set the Instagram handle, shown where the 'handle not set' warning is."""
    with st.form(key, border=False):
        with st.container(horizontal=True, vertical_alignment="bottom"):
            h = st.text_input("Your Instagram handle (the account you follow from)", placeholder="your_handle",
                              key=key + "_in")
            ok = st.form_submit_button("Save handle", type="primary", icon=":material/save:")
    if ok:
        if not h.strip():
            st.error("Type your handle first.")
            return
        try:
            save_handle(root, h)
        except ConfigError as e:
            st.error(str(e))
            return
        st.toast(f"Saved: @{h.strip().lstrip('@').lower()}")
        st.rerun()


def render(root: Path) -> None:
    root = Path(root)
    try:
        S = load(root=root)
    except ConfigError as e:
        st.error(f"{e}. Fix the file, or reset this computer's limits below.", title="Settings problem")
        if st.button("Reset limits to the team values", key=KEY + "reset_broken"):
            reset_limits(root)
            st.rerun()
        return
    team = team_raw(root)
    editable = limits_editable(root)
    st.caption("Changes are saved for this computer only (config/follow.local.yaml). The team values come from "
               "config/follow.yaml; each field's help shows the team value. Slower is safer: Instagram publishes "
               "no limits.")
    if read_lock(S.lock_path):
        st.info("A run is going. It keeps the limits it started with; changes apply from the next run.",
                title="Run active", icon=":material/info:")
    if not editable:
        st.warning("The owner has locked the limits (ui.allow_limit_changes: false in config/follow.yaml). "
                   "You can still set your Instagram handle.", title="Limits are locked", icon=":material/lock:")
    if st.session_state.pop(KEY + "saved", False):
        st.success("Saved. The next run uses these values.", title="Settings saved", icon=":material/check_circle:")
    lo, hi = S.likes_range
    start, end = S.active_window
    off = not editable

    with st.form(KEY + "form"):
        st.subheader("Your Instagram account")
        handle = st.text_input("Instagram handle you follow from (without @)", value=S.expected_username,
                               key=KEY + "handle", help="Chrome must be signed in to this account, or no run starts.")

        st.subheader("Daily limits")
        with st.container(horizontal=True):
            follows = st.number_input("Follows per day", 1, 200, S.follows_per_day, key=KEY + "follows",
                                      disabled=off, help=f"Team value: {_pair_team(team, 'caps', 'follows_per_day')}")
            actions = st.number_input("Actions per day (follows + likes)", 1, 1000, S.actions_per_day,
                                      key=KEY + "actions", disabled=off,
                                      help=f"Team value: {_pair_team(team, 'caps', 'actions_per_day')}")
            per_hour = st.number_input("Actions per rolling hour", 1, 200, S.actions_per_hour, key=KEY + "hour",
                                       disabled=off, help=f"When reached, the run waits. Team value: "
                                                          f"{_pair_team(team, 'caps', 'actions_per_hour')}")
        likes = st.slider("Likes per account (a random number in this range)", 0, 5, (lo, hi), key=KEY + "likes",
                          disabled=off, help=f"0 = follow only. Team value: {_pair_team(team, 'likes_per_account')}")

        st.subheader("Random waits")
        st.caption("Each wait is a random time between the two values.")
        gaps = {}
        for name, label, unit, top in (
                ("profile_view_seconds", "Look at the profile before following", "seconds", 300),
                ("follow_to_like_seconds", "From the follow to the first like", "seconds", 600),
                ("between_likes_seconds", "Between two likes", "seconds", 600),
                ("between_accounts_minutes", "Before the next account", "minutes", 120),
                ("after_skip_seconds", "After a profile you already follow (skipped)", "seconds", 600)):
            g_lo, g_hi = S.gap(name)
            gaps[name] = st.slider(f"{label} ({unit})", 0, top, (int(g_lo), int(g_hi)), key=KEY + name, disabled=off,
                                   help=f"Team value: {_pair_team(team, 'gaps', name)} {unit}")

        st.subheader("Active hours")
        with st.container(horizontal=True):
            t_start = st.time_input("From", _t(start), key=KEY + "from", step=900, disabled=off,
                                    help=f"Team value: {team['active']['hours']}")
            t_end = st.time_input("Until", _t(end), key=KEY + "until", step=900, disabled=off)
        days = st.pills("Days", WEEKDAYS, selection_mode="multi", default=[WEEKDAYS[d] for d in S.active_days],
                        key=KEY + "days", disabled=off, help="Team value: " + ", ".join(team["active"]["days"]))

        st.subheader("Safety")
        with st.container(horizontal=True):
            cooldown = st.number_input("Cooldown after an Instagram warning (hours)", 0, 336, int(S.cooldown_hours),
                                       key=KEY + "cooldown", disabled=off,
                                       help=f"Team value: {_pair_team(team, 'safety', 'cooldown_hours_on_warning')}")
            errors = st.number_input("Stop after this many errors in a row", 1, 20, S.max_consecutive_errors,
                                     key=KEY + "errors", disabled=off,
                                     help=f"Team value: {_pair_team(team, 'safety', 'max_consecutive_errors')}")
            refresh = st.number_input("Re-read who you already follow every (hours)", 1, 168,
                                      int(S.following_refresh_hours), key=KEY + "refresh", disabled=off,
                                      help=f"Team value: {_pair_team(team, 'sync', 'following_refresh_hours')}")
        submitted = st.form_submit_button("Save settings", type="primary", icon=":material/save:")

    if submitted:
        values: dict = {("account", "expected_username"): handle.strip().lstrip("@").lower()}
        if editable:
            values.update({
                ("caps", "follows_per_day"): int(follows), ("caps", "actions_per_day"): int(actions),
                ("caps", "actions_per_hour"): int(per_hour), ("likes_per_account",): [int(likes[0]), int(likes[1])],
                ("active", "hours"): f"{t_start:%H:%M}-{t_end:%H:%M}", ("active", "days"): list(days or []),
                ("safety", "cooldown_hours_on_warning"): int(cooldown),
                ("safety", "max_consecutive_errors"): int(errors), ("sync", "following_refresh_hours"): int(refresh),
            })
            for name, (g_lo, g_hi) in gaps.items():
                values[("gaps", name)] = [int(g_lo), int(g_hi)]
        try:
            save_changes(root, values)
        except ConfigError as e:
            st.error(str(e), title="Not saved")
        else:
            st.session_state[KEY + "saved"] = True
            st.rerun()

    _changed(root, editable)


def _changed(root: Path, editable: bool) -> None:
    diffs = local_overrides(root)
    st.subheader("Different from the team values on this computer")
    if not diffs:
        st.caption("None: this computer uses the team values.")
        return
    higher = []
    for path, mine, team in diffs:
        fmt = (lambda v: "-".join(f"{x:g}" if isinstance(x, (int, float)) else str(x) for x in v)
               if isinstance(v, (list, tuple)) else str(v))
        st.markdown(f"- `{path}`: **{fmt(mine)}** (team: {fmt(team)})")
        if path.startswith("caps.") and isinstance(mine, (int, float)) and isinstance(team, (int, float)) and mine > team:
            higher.append(path)
    if higher:
        st.warning("Higher daily limits than the team values raise the risk of an Instagram block. Check with the "
                   "owner first.", title="Above the team limits", icon=":material/warning:")
    if editable and st.button("Reset limits to the team values", icon=":material/restart_alt:", key=KEY + "reset",
                              help="Removes this computer's limits, waits and hours. Your Instagram handle stays."):
        reset_limits(root)
        for k in [k for k in st.session_state if str(k).startswith(KEY)]:
            del st.session_state[k]
        st.rerun()

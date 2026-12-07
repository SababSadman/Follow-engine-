"""The follow tracker screen (app.py, start.bat, http://localhost:8503).

render(root) reads config/ under `root`, so tests pass a temporary folder and never see the real data.
A run is started as a separate process (python follow.py run): closing or switching the page never stops it
halfway, and Stop asks it to end at its next step.
"""
from __future__ import annotations

import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from . import live
from . import opencli as oc
from . import pacing, source, store
from .cli import do_sync, make_cli
from .export import LIST_COLUMNS, export_tracker, follow_list_frame, write_follow_list
from .lock import pid_alive, read_lock
from .settings import ConfigError, FollowSettings, load


def limits_link() -> None:
    """Link to the Settings page (only works inside the multi-page app; skipped elsewhere, e.g. in tests)."""
    try:
        st.page_link("app_pages/settings.py", label="Change limits, waits and hours", icon=":material/tune:")
    except Exception:  # noqa: BLE001 - st.page_link refuses pages outside st.navigation
        pass


def _db(S: FollowSettings):
    conn = store.connect(S.db_path)
    store.fix_stale_runs(conn, pid_alive)
    return conn


BR = "  " + chr(10)  # markdown line break inside one alert


def _local(text: str | None) -> str:
    return f"{pacing.local(store.parse_ts(text)):%a %d %b %H:%M}" if text else ""


def start_run(S: FollowSettings, max_accounts: int = 0, hours: float = 0) -> None:
    """Launch `python follow.py run` detached; it owns data/follow.lock and writes its own log."""
    args = [sys.executable, str(S.root / "follow.py"), "run"]
    if max_accounts:
        args += ["--max-accounts", str(int(max_accounts))]
    if hours:
        args += ["--hours", str(hours)]
    flags = (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if sys.platform == "win32" else 0
    subprocess.Popen(args, cwd=str(S.root), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     stdin=subprocess.DEVNULL, creationflags=flags)


def request_stop(S: FollowSettings) -> None:
    S.stop_path.parent.mkdir(parents=True, exist_ok=True)
    S.stop_path.write_text(datetime.now().isoformat(), encoding="utf-8")


def render(root: Path) -> None:
    try:
        S = load(root=Path(root))
    except ConfigError as e:
        st.error(str(e), title="Settings problem (config/follow.yaml or config/follow.local.yaml)")
        return
    st.caption("Follows and likes the Instagram accounts in your sheet (VIP first when the sheet has a Tier column). "
               "The sheet is only read; progress is kept in data/follow.db. Settings: config/follow.yaml and "
               "config/follow.local.yaml")
    if not S.expected_username:
        from .settings_ui import handle_box
        st.warning("Put your Instagram handle below (or in config/follow.local.yaml) before the first run.",
                   title="Instagram handle not set", icon=":material/warning:")
        handle_box(Path(root), "fw_handle")
    _status(S)
    limits_link()
    _sheets(S)
    _controls(S)
    _tables(S)


@st.fragment(run_every="10s")
def _status(S: FollowSettings) -> None:
    conn = _db(S)
    now = pacing.Clock().now()
    lock = read_lock(S.lock_path)
    cd = store.cooldown(conn, now)
    if cd:
        st.error(f"Nothing runs until {pacing.local(cd[0]):%a %d %b %H:%M}. Reason: {cd[1]}",
                 title="Cooldown after an Instagram warning", icon=":material/block:")
    if lock:
        now_text = ""
        lv = live.read(S.live_path)
        if lv and lv.get("pid") == lock.get("pid"):
            who = f"@{lv['handle']} ({lv.get('company') or ''}): " if lv.get("handle") else ""
            left = (f", {max(0, int((lv['until'] - now).total_seconds()))} s left"
                    if lv.get("phase") == live.WAITING and lv.get("until") else "")
            now_text = f"{BR}Now: {who}{lv.get('detail') or lv.get('phase')}{left}"
        st.info(f"Run active since {lock.get('started', '')} (pid {lock.get('pid')}). "
                f"Log: {Path(lock.get('log_file') or '').name}{now_text}{BR}For a live view of every step and "
                "limit, open **Live monitor** in the sidebar.", title="Running", icon=":material/play_circle:")
    counts = store.counts_by_state(conn)
    b = pacing.budget(conn, now)
    with st.container(horizontal=True):
        st.metric("Queued", counts[store.QUEUED], border=True)
        st.metric("Done", counts[store.DONE], border=True)
        st.metric("Likes pending", counts[store.FOLLOWING], border=True)
        st.metric("Requested (private)", counts[store.REQUESTED], border=True)
        st.metric("Already following", counts[store.ALREADY], border=True)
        st.metric("Needs review", counts[store.REVIEW], border=True)
        st.metric("Skipped", counts[store.SKIPPED], border=True)
    with st.container(horizontal=True):
        st.metric("Actions today", f"{b.actions_today} / {S.actions_per_day}", border=True)
        st.metric("Follows today", f"{b.follows_today} / {S.follows_per_day}", border=True)
        st.metric("Last hour", f"{b.actions_last_hour} / {S.actions_per_hour}", border=True)
        inside = pacing.in_active_hours(now, S)
        st.metric("Active hours", "Now" if inside else f"{pacing.next_active_start(now, S):%a %H:%M}",
                  border=True, help=pacing.active_text(S))
    lr = store.last_run(conn)
    if lr:
        st.caption(f"Last run #{lr['id']}: {lr['status']}, {lr['end_reason'] or 'running'} · started "
                   f"{_local(lr['started_at'])} · {lr['accounts']} account(s), {lr['actions']} action(s)")
    conn.close()


def save_upload(S: FollowSettings, name: str, data: bytes) -> Path:
    """Saves an uploaded sheet into the input folder. Never overwrites: a second copy gets _2, _3 ..."""
    S.input_dir.mkdir(parents=True, exist_ok=True)
    stem, suffix = Path(name).stem, Path(name).suffix.lower()
    p, n = S.input_dir / f"{stem}{suffix}", 2
    while p.exists():
        p, n = S.input_dir / f"{stem}_{n}{suffix}", n + 1
    p.write_bytes(data)
    return p


def load_sheets(S: FollowSettings) -> None:
    lines: list[str] = []
    try:
        conn = _db(S)
        added, total = do_sync(S, conn, lines)
        conn.close()
    except FileNotFoundError as e:
        st.error(str(e))
        return
    if total:
        st.success(f"{total} Instagram account(s) in the sheets, {added} new in the queue.", title="Sheets loaded")
        if added:
            try:
                conn = _db(S)
                csv_path, _ = write_follow_list(conn, S.output_dir)
                conn.close()
                st.caption(f"Follow list saved: {csv_path} (+ .xlsx)")
            except OSError as e:
                st.caption(f"The follow list file could not be written ({e}).")
    else:
        st.warning("No Instagram handles were found. The sheet needs a column of instagram.com links or handles "
                   "(header like Instagram, Handle or Username).", title="Nothing loaded")
    if lines:
        st.caption("  \n".join(lines))


def _sheets(S: FollowSettings) -> None:
    files = source.sheet_files(S.input_dir)
    with st.container(border=True):
        st.markdown("**Your sheet**")
        if files:
            st.caption(f"In {S.input_dir}: " + ", ".join(p.name for p in files))
        else:
            st.caption(f"No sheet yet. Upload your Instagram Excel here, or copy it into {S.input_dir}")
        with st.container(horizontal=True, vertical_alignment="bottom"):
            up = st.file_uploader("Add a sheet (.xlsx or .csv)", type=["xlsx", "xlsm", "csv"], key="fw_upload")
            load = st.button("Load sheets", type="primary" if files and not _queue_size(S) else "secondary",
                             icon=":material/sync:", key="fw_sync",
                             help="Adds new accounts from every sheet in the input folder. Progress is never reset; "
                                  "the sheets are only read.")
        if up is not None and st.session_state.get("fw_saved_upload") != up.file_id:
            p = save_upload(S, up.name, up.getvalue())
            st.session_state["fw_saved_upload"] = up.file_id
            st.toast(f"Saved {p.name} in the input folder.")
            load = True
        if load:
            load_sheets(S)


def _queue_size(S: FollowSettings) -> int:
    conn = _db(S)
    n = conn.execute("SELECT COUNT(*) FROM targets").fetchone()[0]
    conn.close()
    return int(n)


def _controls(S: FollowSettings) -> None:
    running = read_lock(S.lock_path) is not None
    with st.container(border=True):
        st.markdown("**Follow run**")
        with st.container(horizontal=True, vertical_alignment="bottom"):
            max_accounts = st.number_input("Max accounts (0 = until a cap)", min_value=0, max_value=500, value=0,
                                           step=1, key="fw_max_accounts")
            hours = st.number_input("Stop after hours (0 = no limit)", min_value=0.0, max_value=12.0, value=0.0,
                                    step=0.5, key="fw_hours")
            start = st.button("Start follow", type="primary", icon=":material/play_arrow:", disabled=running,
                              key="fw_start")
            stop = st.button("Stop follow", icon=":material/stop:", disabled=not running, key="fw_stop")
        st.caption("Chrome must be open with the OpenCLI extension connected and signed in to Instagram. "
                   "Each account: open the profile and check it. If you already follow it (or a request is pending) "
                   "it is marked and skipped, and nothing is sent. Otherwise: wait, follow, wait, like 2-3 recent "
                   "posts. Random waits between accounts. The run keeps going if you leave this page.")
        if start:
            start_run(S, int(max_accounts), float(hours))
            st.toast("Follow run started. If Chrome or the account is not ready it ends at once; the reason shows "
                     "under the counts.")
            st.rerun()
        if stop:
            request_stop(S)
            st.toast("Stop requested. The run ends at its next step.")

    with st.container(horizontal=True):
        if st.button("Check Chrome", icon=":material/fact_check:", key="fw_doctor",
                     help="Is the extension connected, and which Instagram account is signed in? Reads only."):
            cli = make_cli(S)
            ok, why = oc.doctor_ok(cli.doctor())
            if not ok:
                st.error(f"Chrome extension: {why}")
            elif not cli.has_state_check() and not cli.install_state_check().ok:
                st.error("The 'already following?' check could not be installed. Run setup-opencli.bat again.")
            else:
                who = cli.whoami()
                me = str(who.row().get("username") or "").lower() if who.ok else ""
                if not who.ok:
                    st.error(f"Instagram: {who.text()}")
                elif S.expected_username and me == S.expected_username:
                    st.success(f"Ready: Chrome is signed in to @{me}.")
                else:
                    st.warning(f"Chrome is signed in to @{me}; config/follow.local.yaml expects "
                               f"@{S.expected_username or '(not set)'}.")
        if st.button("Export follow tracker", icon=":material/download:", key="fw_export"):
            st.session_state["fw_export_path"] = str(export_tracker(_db(S), S.output_dir))
        if st.session_state.get("fw_export_path"):
            p = Path(st.session_state["fw_export_path"])
            if p.exists():
                st.download_button(f"Download {p.name}", p.read_bytes(), file_name=p.name,
                                   icon=":material/file_download:", key="fw_dl",
                                   mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    conn = _db(S)
    if store.cooldown(conn, pacing.Clock().now()):
        with st.expander("End the cooldown early"):
            st.caption("Only if you checked Instagram and the account has no warning. Restarting too soon is how "
                       "temporary blocks become longer ones.")
            sure = st.checkbox("I checked the account in the Instagram app", key="fw_cd_sure")
            if st.button("Clear cooldown", disabled=not sure, key="fw_cd_clear"):
                store.clear_cooldown(conn)
                st.rerun()
    conn.close()


def _tables(S: FollowSettings) -> None:
    conn = _db(S)
    running = read_lock(S.lock_path) is not None
    st.subheader("Follow accounts")
    df = follow_list_frame(conn)
    if df.empty:
        st.info("The follow queue is empty. Add your sheet above and press Load sheets.")
        conn.close()
        return
    state = {h: r for h, r in conn.execute("SELECT handle, state FROM targets")}
    df["state"] = df["handle"].map(state)
    with st.container(horizontal=True, vertical_alignment="bottom"):
        picked = st.pills("Status", [store.STATE_LABELS[s] for s in store.STATES], selection_mode="multi",
                          key="fw_f_state")
        query = st.text_input("Search", placeholder="handle or company", key="fw_f_q")
        st.download_button("Follow list (CSV)", df[LIST_COLUMNS].to_csv(index=False).encode("utf-8"),
                           file_name=f"follow_list_{datetime.now():%Y-%m-%dT%H-%M}.csv", mime="text/csv",
                           icon=":material/file_download:", key="fw_dl_list",
                           help="All accounts in this format: handle, url, company_id, company_name, tier, status, "
                                "likes, followed, last, note")
    view = df
    if picked:
        view = view[view["status"].isin(picked)]
    if query:
        q = query.strip().lower().lstrip("@")
        view = view[view["handle"].str.contains(q, regex=False)
                    | view["company_name"].fillna("").str.lower().str.contains(q, regex=False)]
    st.dataframe(
        view[LIST_COLUMNS],
        alt="Instagram accounts in the follow queue with their status",
        hide_index=True,
        column_config={
            "handle": st.column_config.TextColumn("Instagram"),
            "url": st.column_config.LinkColumn("Profile", display_text="open"),
            "company_id": st.column_config.TextColumn("Company ID"),
            "company_name": st.column_config.TextColumn("Company"),
            "tier": st.column_config.TextColumn("Tier"),
            "status": st.column_config.TextColumn("Status"),
            "likes": st.column_config.TextColumn("Likes"),
            "followed": st.column_config.TextColumn("Followed"),
            "last": st.column_config.TextColumn("Last action"),
            "note": st.column_config.TextColumn("Note", width="large"),
        },
    )
    st.caption(f"{len(view)} of {len(df)} accounts")

    with st.expander("Requeue or skip accounts"):
        st.caption("Needs review means the result was unclear. Open the profile, then requeue it (it is followed "
                   "again on the next run) or skip it (never touched).")
        choices = df.loc[df["state"].isin([store.REVIEW, store.SKIPPED, store.QUEUED]), "handle"].tolist()
        chosen = st.multiselect("Accounts", choices, key="fw_fix_handles")
        with st.container(horizontal=True):
            if st.button("Requeue", disabled=not chosen or running, key="fw_requeue"):
                for h in chosen:
                    store.update_target(conn, h, state=store.QUEUED, followed_at=None, likes_target=None,
                                        likes_done=0, note="Requeued by you")
                st.rerun()
            if st.button("Skip", disabled=not chosen, key="fw_skip"):
                for h in chosen:
                    store.set_state(conn, h, store.SKIPPED, "Skipped by you")
                st.rerun()

    with st.expander("Loaded the wrong sheet?"):
        st.caption("Removes every queued account that was never touched. Followed, done, skipped and needs-review "
                   "accounts stay. Then take the wrong file out of the input folder and press Load sheets.")
        sure = st.checkbox("Remove all untouched queued accounts", key="fw_clear_sure")
        if st.button("Clear queue", disabled=not sure or running, key="fw_clear_queue"):
            n = store.clear_queued(conn)
            st.toast(f"Removed {n} queued account(s).")
            st.rerun()

    st.subheader("Recent follow actions")
    acts = pd.DataFrame([dict(r) for r in conn.execute(
        "SELECT at, handle, action, post_index, ok, kind, status, message, counted FROM actions ORDER BY id DESC LIMIT 100")])
    conn.close()
    if acts.empty:
        st.caption("Nothing done yet.")
        return
    acts["at"] = acts["at"].map(_local)
    acts["result"] = acts.apply(lambda r: "ok" if r["ok"] else r["kind"], axis=1)
    acts["counted"] = acts["counted"].map({1: "yes", 0: ""})
    st.dataframe(acts[["at", "handle", "action", "post_index", "result", "status", "message", "counted"]],
                 alt="The latest follow, like and profile actions", hide_index=True,
                 column_config={"at": "Time", "handle": "Instagram", "action": "Action", "post_index": "Post",
                                "result": "Result", "status": "Status",
                                "message": st.column_config.TextColumn("Message", width="large"),
                                "counted": st.column_config.TextColumn("Counts toward caps")})

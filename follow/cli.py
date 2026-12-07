"""python follow.py <command>. Run `python follow.py --help` with the project's virtual environment."""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path

from . import opencli as oc
from . import pacing, source, store
from .lock import LockHeld, RunLock, pid_alive, read_lock
from .runner import Runner, plan_preview
from .settings import ConfigError, FollowSettings, load

log = logging.getLogger("follow")


def setup_logging(settings: FollowSettings, to_file: bool) -> Path | None:
    log.setLevel(logging.INFO)
    log.handlers.clear()
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(fmt)
    log.addHandler(h)
    if not to_file:
        return None
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    path = settings.log_dir / f"follow-{datetime.now():%Y%m%d-%H%M%S}.log"
    fh = logging.FileHandler(path, encoding="utf-8")
    fh.setFormatter(fmt)
    log.addHandler(fh)
    return path


def make_cli(settings: FollowSettings) -> oc.OpenCLI:
    return oc.OpenCLI(settings.opencli_command, settings.opencli_profile, settings.opencli_timeout)


def open_store(settings: FollowSettings):
    conn = store.connect(settings.db_path)
    store.fix_stale_runs(conn, pid_alive)
    return conn


# ---- commands ------------------------------------------------------------------------------------------------------
def do_sync(settings: FollowSettings, conn, report: list | None = None) -> tuple[int, int]:
    """Adds new handles from the input sheets to the queue. Returns (added, handles in the sheets). `report` (a list)
    receives one line per sheet read or ignored."""
    rows, rep = source.read_targets(settings.input_dir, settings.target_tiers, exclude=settings.expected_username,
                                    sheets=settings.sheet_names, column=settings.sheet_column,
                                    only_status=settings.sheet_statuses)
    if report is not None:
        report.extend(rep.lines())
    added = store.add_targets(conn, rows)
    store.set_meta(conn, "synced_at", store.ts())
    return added, len(rows)


def cmd_sync(settings, args) -> int:
    conn = open_store(settings)
    lines: list[str] = []
    added, total = do_sync(settings, conn, lines)
    for line in lines:
        print("  " + line)
    print(f"{total} Instagram account(s) in the sheets; {added} new in the queue.")
    if not total:
        return 1
    if added:
        from .export import write_follow_list
        csv_path, xlsx_path = write_follow_list(conn, settings.output_dir)
        print(f"Follow list written: {csv_path}  (+ {xlsx_path.name})")
    if args.following:
        if not settings.expected_username:
            print("Set expected_username in config/follow.local.yaml to check who you already follow.")
            return 1
        r = Runner(settings, conn, make_cli(settings))
        why = r.refresh_following(settings.expected_username, force=True)
        if why:
            print(why)
            return 1
    return 0


def cmd_install_check(settings, args) -> int:
    """Install the read-only 'already following?' OpenCLI command (follow/opencli_plugin -> ~/.opencli/plugins/igfollow)."""
    cli = make_cli(settings)
    if cli.has_state_check():
        print("Already installed: opencli igfollow state <user>")
        return 0
    res = cli.install_state_check()
    if res.ok and cli.has_state_check():
        print("Installed: opencli igfollow state <user>")
        return 0
    print("Install failed: " + (res.text() or "unknown error"))
    return 1


def cmd_doctor(settings, args) -> int:
    cli = make_cli(settings)
    ok, why = oc.doctor_ok(cli.doctor())
    print("     OpenCLI command: " + " ".join(settings.opencli_command))
    print(("OK   " if ok else "FAIL ") + "Chrome extension: " + why)
    if not ok:
        return 1
    check = cli.has_state_check()
    print(("OK   " if check else "FAIL ") + "'Already following?' check: " +
          ("installed (opencli igfollow state)" if check else "missing - run: python follow.py install-check"))
    if not check:
        return 1
    who = cli.whoami()
    me = str(who.row().get("username") or "").lower() if who.ok else ""
    if not who.ok:
        print("FAIL Instagram login: " + who.text())
        return 1
    want = settings.expected_username
    match = bool(want) and me == want
    print(("OK   " if match else "FAIL ") + f"Signed in as @{me}" +
          ("" if match else f" (config/follow.local.yaml expects @{want or '(not set)'})"))
    return 0 if match else 1


def cmd_status(settings, args) -> int:
    conn = open_store(settings)
    now = pacing.Clock().now()
    counts = store.counts_by_state(conn)
    files = source.sheet_files(settings.input_dir)
    print(f"Sheets in {settings.input_dir}: " + (", ".join(p.name for p in files) or "none yet"))
    print("Signed-in account expected: " + (f"@{settings.expected_username}" if settings.expected_username
                                            else "not set (config/follow.local.yaml)"))
    print("Accounts:")
    for k in store.STATES:
        print(f"  {store.STATE_LABELS[k]:<28} {counts[k]}")
    b = pacing.budget(conn, now)
    print(f"Today: {b.actions_today}/{settings.actions_per_day} actions, {b.follows_today}/{settings.follows_per_day} "
          f"follows; last hour {b.actions_last_hour}/{settings.actions_per_hour}")
    print(f"Active hours: {pacing.active_text(settings)} ({'now inside' if pacing.in_active_hours(now, settings) else 'now outside'})")
    cd = store.cooldown(conn, now)
    if cd:
        print(f"COOLDOWN until {pacing.local(cd[0]):%a %d %b %H:%M}: {cd[1]}")
    lock = read_lock(settings.lock_path)
    print("Run: " + (f"RUNNING (pid {lock['pid']}, since {lock.get('started')})" if lock else "not running"))
    lr = store.last_run(conn)
    if lr:
        print(f"Last run #{lr['id']}: {lr['status']} - {lr['end_reason'] or ''} ({lr['accounts']} accounts, "
              f"{lr['actions']} actions)")
    return 0


def cmd_run(settings, args) -> int:
    conn = open_store(settings)
    if args.dry_run:
        p = plan_preview(settings, conn, args.max_accounts or 10)
        print(f"DRY RUN - nothing is sent. Likes per account: {p['likes_range'][0]}-{p['likes_range'][1]}")
        print(f"Today so far: {p['actions_today']}/{settings.actions_per_day} actions, "
              f"{p['follows_today']}/{settings.follows_per_day} follows. About {p['accounts_left_today']} more account(s) fit today.")
        print(f"Active hours: {p['active_text']}; " + ("inside now" if p["in_active_hours"]
                                                         else f"next start {p['next_active']:%a %d %b %H:%M}"))
        if p["cooldown"]:
            print(f"COOLDOWN until {pacing.local(p['cooldown'][0]):%a %d %b %H:%M}: {p['cooldown'][1]}")
        print("Next accounts:")
        for i, t in enumerate(p["targets"], 1):
            extra = f" (resume likes {t['likes_done']}/{t['likes_target']})" if t["state"] == store.FOLLOWING else ""
            print(f"  {i:>2}. @{t['handle']:<30} {t['tier'] or '':<26} {t['company_name'] or ''}{extra}")
        if not p["targets"]:
            print("  (queue empty: put your sheet in the input folder, then run `python follow.py sync`)")
        return 0
    path = setup_logging(settings, to_file=True)
    if args.sync:
        added, total = do_sync(settings, conn)
        log.info("sync: %d accounts in the sheets, %d new", total, added)
    runner = Runner(settings, conn, make_cli(settings))
    try:
        with RunLock(settings.lock_path, "follow run", log_file=path, on_signal=runner.request_stop):
            reason = runner.run(hours=args.hours, max_accounts=args.max_accounts)
    except LockHeld as e:
        print(f"Another follow run is active (pid {e.info.get('pid')}). Stop it first: python follow.py stop")
        return 2
    print(reason)
    lr = store.last_run(conn)
    return 0 if lr and lr["status"] == "ok" else 1


def cmd_stop(settings, args) -> int:
    lock = read_lock(settings.lock_path)
    if not lock:
        print("No follow run is active.")
        return 0
    settings.stop_path.parent.mkdir(parents=True, exist_ok=True)
    settings.stop_path.write_text(datetime.now().isoformat(), encoding="utf-8")
    print("Stop requested. The run ends at the next step (a call already sent is finished and recorded first).")
    return 0


def cmd_requeue(settings, args) -> int:
    return _set_states(settings, args.handles, store.QUEUED, "Requeued by you")


def cmd_skip(settings, args) -> int:
    return _set_states(settings, args.handles, store.SKIPPED, "Skipped by you")


def _set_states(settings, handles, state, note) -> int:
    conn = open_store(settings)
    rc = 0
    for h in handles:
        h = h.strip().lstrip("@").lower()
        t = store.get_target(conn, h)
        if not t:
            print(f"@{h}: not in the tracker")
            rc = 1
            continue
        if state == store.QUEUED and t["followed_at"]:
            store.update_target(conn, h, state=store.QUEUED, followed_at=None, likes_target=None, likes_done=0, note=note)
        else:
            store.set_state(conn, h, state, note)
        print(f"@{h}: {store.STATE_LABELS[state]}")
    return rc


def cmd_clear_cooldown(settings, args) -> int:
    conn = open_store(settings)
    store.clear_cooldown(conn)
    print("Cooldown cleared.")
    return 0


def cmd_clear_queue(settings, args) -> int:
    if read_lock(settings.lock_path):
        print("A follow run is active. Stop it first: python follow.py stop")
        return 2
    n = store.clear_queued(open_store(settings))
    print(f"Removed {n} queued account(s) that were never touched. Followed / done / skipped accounts are kept.")
    return 0


def cmd_convert(settings, args) -> int:
    """Load the sheets, then write the follow list (handle, url, company_id, ... note) as CSV + XLSX."""
    from .export import write_follow_list
    conn = open_store(settings)
    lines: list[str] = []
    added, total = do_sync(settings, conn, lines)
    for line in lines:
        print("  " + line)
    csv_path, xlsx_path = write_follow_list(conn, settings.output_dir)
    print(f"{total} account(s) in the sheets, {added} new. Follow list written: {csv_path}  (+ {xlsx_path.name})")
    return 0 if total else 1


def cmd_monitor(settings, args) -> int:
    from .monitor import run as run_monitor
    return run_monitor(settings, refresh=args.refresh)


def cmd_export(settings, args) -> int:
    from .export import export_tracker
    conn = open_store(settings)
    path = export_tracker(conn, settings.output_dir)
    print(f"Written: {path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="follow.py", description="Follow + like the Instagram accounts in your sheet (via OpenCLI).")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sync", help="add new accounts from the sheets in the input folder to the queue (sheets are only read)")
    s.add_argument("--following", action="store_true", help="also read who you already follow (needs Chrome)")
    sub.add_parser("doctor", help="check Chrome, the extension and which Instagram account is signed in")
    sub.add_parser("install-check", help="install the read-only 'already following?' OpenCLI check (once)")
    sub.add_parser("status", help="counts, today's usage, cooldown and run state")
    r = sub.add_parser("run", help="follow + like until a cap, the time limit, the end of active hours or a stop")
    r.add_argument("--hours", type=float, help="stop after this many hours")
    r.add_argument("--max-accounts", type=int, help="stop after this many accounts")
    r.add_argument("--dry-run", action="store_true", help="show what would happen next; nothing is sent")
    r.add_argument("--sync", action="store_true", help="load the sheets first")
    sub.add_parser("stop", help="ask the active run to stop")
    rq = sub.add_parser("requeue", help="put accounts back in the queue (after you checked them)")
    rq.add_argument("handles", nargs="+")
    sk = sub.add_parser("skip", help="never act on these accounts")
    sk.add_argument("handles", nargs="+")
    sub.add_parser("clear-queue", help="remove queued accounts that were never touched (e.g. after loading the wrong sheet)")
    sub.add_parser("clear-cooldown", help="end a cooldown early (only once you are sure the account is fine)")
    sub.add_parser("export", help="write output/follow_tracker_<date>.xlsx")
    sub.add_parser("convert", help="load the sheets and write output/follow_list_<date>.csv + .xlsx "
                                   "(handle, url, company_id, company_name, tier, status, likes, followed, last, note)")
    m = sub.add_parser("monitor", help="live console screen: current account, step, waits, counts, limits, log")
    m.add_argument("--refresh", type=float, default=1.0, help="seconds between refreshes (default 1)")
    return p


COMMANDS = {"sync": cmd_sync, "doctor": cmd_doctor, "install-check": cmd_install_check, "status": cmd_status, "run": cmd_run, "stop": cmd_stop,
            "requeue": cmd_requeue, "skip": cmd_skip, "clear-queue": cmd_clear_queue, "clear-cooldown": cmd_clear_cooldown,
            "export": cmd_export, "convert": cmd_convert, "monitor": cmd_monitor}


def main(argv: list[str] | None = None, settings: FollowSettings | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        settings = settings or load()
    except ConfigError as e:
        print(f"Settings problem (config/follow.yaml or config/follow.local.yaml): {e}")
        return 78
    try:
        return COMMANDS[args.cmd](settings, args)
    except FileNotFoundError as e:
        print(str(e))
        return 1

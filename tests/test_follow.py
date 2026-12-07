"""Follow Engine: offline tests. OpenCLI is faked; no browser, no network; the input sheet is only read."""
from __future__ import annotations

import hashlib
import random
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from follow import opencli as oc
from follow import pacing, source, store
from follow.cli import do_sync, main
from follow.export import export_tracker
from follow.runner import Runner, plan_preview
from follow.settings import ConfigError, load

MONDAY_10 = datetime(2026, 12, 7, 10, 0).astimezone()  # a Monday, inside 09:00-18:00


class FakeClock:
    def __init__(self, start=MONDAY_10):
        self.t = start
        self.slept = 0.0

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += timedelta(seconds=seconds)
        self.slept += seconds


def ok(data):
    return oc.Result(True, oc.OK, data=data)


def fail(kind, message, code=""):
    return oc.Result(False, kind, code=code, message=message)


class FakeCLI:
    """Same methods as follow.opencli.OpenCLI. `script` maps (command, handle[, index]) -> Result."""

    def __init__(self, me="me", script=None, connected=True, check_installed=True):
        self.me = me
        self.script = dict(script or {})
        self.connected = connected
        self.check_installed = check_installed
        self.calls: list[tuple] = []

    def _get(self, key, default):
        self.calls.append(key)
        r = self.script.get(key, default)
        return r() if callable(r) else r

    def doctor(self):
        self.calls.append(("doctor",))
        return ok({"extensionConnected": self.connected, "connectivity": {"ok": self.connected},
                   "issues": [] if self.connected else ["Daemon is running but the extension is not connected."]})

    def whoami(self):
        return self._get(("whoami",), ok({"user_id": "1", "username": self.me, "full_name": "Me"}))

    def has_state_check(self):
        return self.check_installed

    def state(self, h):
        return self._get(("state", h), ok([{"username": h, "following": False, "requested": False,
                                             "private": False, "posts": 12}]))

    def follow(self, h):
        return self._get(("follow", h), ok([{"status": "Following", "username": h}]))

    def like(self, h, i):
        return self._get(("like", h, i), ok([{"status": "Liked", "user": h, "post": f"post {i}"}]))

    def following(self, h, limit):
        return self._get(("following", h), ok([]))

    def sent(self, kind):
        return [c for c in self.calls if c[0] == kind]


@pytest.fixture
def input_dir(tmp_path):
    """The input sheet (same accounts the Discovery Engine version of these tests used). Returns its folder."""
    import openpyxl
    folder = tmp_path / "input"
    folder.mkdir()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Instagram Follow List"
    ws.append(["Company ID", "Company", "Tier", "Instagram"])
    for row in [("C1", "Alpha Co", "2 - High Value (top 20%)", "https://www.instagram.com/alpha/"),
                ("C2", "Beta Co", "1 - VIP (top 5%)", "https://instagram.com/Beta_Co"),
                ("C3", "Gamma Co", "3 - Mid Value", "https://www.instagram.com/gamma/"),
                ("C4", "Delta Co", "1 - VIP (top 5%)", "https://www.instagram.com/delta/?hl=en"),
                ("C5", "Dup Co", "3 - Mid Value", "https://www.instagram.com/alpha/"),
                ("C6", "No IG Co", "1 - VIP (top 5%)", None),
                ("C7", "Me Co", "1 - VIP (top 5%)", "https://www.instagram.com/me/")]:
        ws.append(list(row))
    wb.create_sheet("Notes").append(["Instagram", "https://www.instagram.com/notes_only/"])  # ignored: follow list wins
    wb.save(folder / "accounts.xlsx")
    return folder


def make_settings(tmp_path, input_dir, **over):
    base = {"account": {"expected_username": "me"},
            "sheet": {"folder": str(input_dir)},
            "likes_per_account": [2, 2],
            "gaps": {"between_accounts_minutes": [1, 1], "profile_view_seconds": [5, 5],
                     "follow_to_like_seconds": [20, 20], "between_likes_seconds": [10, 10],
                     "after_skip_seconds": [30, 30]},
            "caps": {"actions_per_day": 100, "follows_per_day": 50, "actions_per_hour": 100}}
    for k, v in over.items():
        base[k] = {**base.get(k, {}), **v} if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return load(root=tmp_path, path=tmp_path / "none.yaml", overrides=base)


@pytest.fixture
def setup(tmp_path, input_dir):
    s = make_settings(tmp_path, input_dir)
    conn = store.connect(s.db_path)
    do_sync(s, conn)
    return s, conn


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def runner(s, conn, cli, clock=None):
    return Runner(s, conn, cli, clock=clock or FakeClock(), rng=random.Random(1))


# ---- settings ------------------------------------------------------------------------------------------------------
def test_real_config_file_loads():
    s = load(path=Path(__file__).resolve().parent.parent / "config" / "follow.yaml")
    assert s.likes_range[0] <= s.likes_range[1]
    assert s.raw["opencli"]["command"] == "auto" and s.opencli_profile == "" and s.expected_username == ""
    assert s.input_dir.name == "input" and s.target_tiers == []


@pytest.mark.parametrize("over, msg", [
    ({"caps": {"actions_per_hour": 2}}, "actions_per_hour"),
    ({"likes_per_account": [3, 1]}, "likes_per_account"),
    ({"active": {"hours": "18:00-09:00"}}, "overnight"),
    ({"active": {"days": ["Funday"]}}, "weekday"),
    ({"gaps": {"profile_view_seconds": [-1, 5]}}, "profile_view_seconds"),
])
def test_bad_settings_are_refused(tmp_path, over, msg):
    with pytest.raises(ConfigError, match=msg):
        load(root=tmp_path, path=tmp_path / "x.yaml", overrides=over)


# ---- OpenCLI output ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("code, message, exit_code, kind", [
    ("BROWSER_CONNECT", 'Browser profile "x" is not connected', 69, oc.BROWSER),
    ("COMMAND_EXEC", "Failed to follow: HTTP 429", 1, oc.BLOCKED),
    ("COMMAND_EXEC", "feedback_required: Try Again Later", 1, oc.BLOCKED),
    ("COMMAND_EXEC", "challenge_required", 1, oc.BLOCKED),
    ("COMMAND_EXEC", "Failed to follow: HTTP 403", 1, oc.BLOCKED),
    ("COMMAND_EXEC", "HTTP 403 - make sure you are logged in to Instagram", 1, oc.AUTH),
    ("AUTH_REQUIRED", "Instagram requires login to read x's posts", 77, oc.AUTH),
    ("EMPTY_RESULT", "No visible posts for x; check the username and whether the account is private.", 66, oc.NOT_FOUND),
    ("COMMAND_EXEC", "User not found: x", 1, oc.NOT_FOUND),
    ("TIMEOUT", "timed out", 75, oc.TIMEOUT),
    ("COMMAND_EXEC", "Instagram follow returned no success evidence", 1, oc.ERROR),
    ("unknown_command", "Unknown command: igfollow", 2, oc.SETUP),
])
def test_error_kinds(code, message, exit_code, kind):
    assert oc.classify_error(code, message, exit_code) == kind


def test_parse_output_and_argv():
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout='log line\n{"ok":true,"data":[{"status":"Following","username":"a"}]}\n', stderr="")

    cli = oc.OpenCLI(["node", "main.js"], profile="main", runner=fake_run)
    r = cli.follow("a")
    assert r.ok and r.status == "Following"
    assert seen["argv"] == ["node", "main.js", "--profile", "main", "instagram", "follow", "a"]
    bad = oc.parse_output('{"ok":false,"error":{"code":"BROWSER_CONNECT","message":"not connected","exitCode":69}}', "", 69)
    assert not bad.ok and bad.kind == oc.BROWSER
    assert oc.parse_output("", "node: not found", 127).kind == oc.TIMEOUT
    cli.state("b")
    assert seen["argv"] == ["node", "main.js", "--profile", "main", "igfollow", "state", "b"]


def test_state_check_detection():
    def listing(found):
        def run(argv, **kw):
            cmds = [{"command": "igfollow state"}] if found else []
            return subprocess.CompletedProcess(argv, 0, stdout=json_line({"ok": True, "data": {"commands": cmds}}), stderr="")
        return run
    assert oc.OpenCLI(["node"], runner=listing(True)).has_state_check()
    assert not oc.OpenCLI(["node"], runner=listing(False)).has_state_check()
    assert oc.PLUGIN_DIR.joinpath("state.js").exists() and oc.PLUGIN_DIR.joinpath("opencli-plugin.json").exists()


def json_line(obj):
    import json
    return json.dumps(obj) + "\n"


def test_subprocess_timeout_and_missing_node():
    def slow(argv, **kw):
        raise subprocess.TimeoutExpired(argv, 1)

    def missing(argv, **kw):
        raise FileNotFoundError("node")

    assert oc.OpenCLI(["node"], runner=slow).follow("a").kind == oc.TIMEOUT
    assert oc.OpenCLI(["node"], runner=missing).follow("a").kind == oc.BROWSER


# ---- source + sync -------------------------------------------------------------------------------------------------
def test_read_targets_order_dedup_and_filters(input_dir):
    rows, report = source.read_targets(input_dir, [], exclude="me")
    assert [r["handle"] for r in rows] == ["beta_co", "delta", "alpha", "gamma"]  # VIP, VIP, High, Mid; dup + me gone
    assert rows[2]["company_id"] == "C1" and rows[2]["company_name"] == "Alpha Co"  # first (best) row keeps the handle
    assert rows[0]["source"] == "accounts.xlsx / Instagram Follow List row 3"
    assert report.used[0]["column"] == "Instagram" and report.used[0]["handles"] == 6
    vip, _ = source.read_targets(input_dir, ["VIP"])
    assert {r["handle"] for r in vip} == {"beta_co", "delta", "me"}


def test_sync_is_idempotent_and_keeps_progress(setup):
    s, conn = setup
    store.set_state(conn, "alpha", store.DONE, "x")
    added, total = do_sync(s, conn)
    assert (added, total) == (0, 4)
    assert store.get_target(conn, "alpha")["state"] == store.DONE


def test_sheet_untouched(tmp_path, input_dir):
    sheet = input_dir / "accounts.xlsx"
    before = digest(sheet)
    s = make_settings(tmp_path, input_dir)
    conn = store.connect(s.db_path)
    do_sync(s, conn)
    plan_preview(s, conn, 10, now=MONDAY_10)
    runner(s, conn, FakeCLI()).run(max_accounts=2)
    assert digest(sheet) == before
    assert sorted(p.name for p in input_dir.iterdir()) == ["accounts.xlsx"]


# ---- runs ----------------------------------------------------------------------------------------------------------
def test_happy_path_profile_follow_likes(setup):
    s, conn = setup
    cli = FakeCLI()
    clock = FakeClock()
    reason = runner(s, conn, cli, clock).run(max_accounts=2)
    assert "2 account" in reason
    order = [c for c in cli.calls if c[0] in ("state", "follow", "like")]
    assert order == [("state", "beta_co"), ("follow", "beta_co"), ("like", "beta_co", 1), ("like", "beta_co", 2),
                     ("state", "delta"), ("follow", "delta"), ("like", "delta", 1), ("like", "delta", 2)]
    t = store.get_target(conn, "beta_co")
    assert t["state"] == store.DONE and t["likes_done"] == 2 and t["followed_at"]
    counted = conn.execute("SELECT action, COUNT(*) n FROM actions WHERE counted=1 GROUP BY action").fetchall()
    assert {r["action"]: r["n"] for r in counted} == {"follow": 2, "like": 4}
    # waits: 5 s profile + 20 s + 10 s per account, plus one 1 min gap between them
    assert clock.slept == pytest.approx(2 * (5 + 20 + 10) + 60)
    assert store.last_run(conn)["status"] == "ok"


def test_private_account_gets_request_and_no_likes(setup):
    s, conn = setup
    cli = FakeCLI(script={("follow", "beta_co"): ok([{"status": "Request sent", "username": "beta_co"}])})
    runner(s, conn, cli).run(max_accounts=1)
    assert store.get_target(conn, "beta_co")["state"] == store.REQUESTED
    assert not cli.sent("like")


def test_likes_limited_by_post_count_and_already_liked_not_counted(setup):
    s, conn = setup
    cli = FakeCLI(script={("state", "beta_co"): ok({"following": False, "posts": 1}),
                          ("like", "beta_co", 1): ok([{"status": "Already liked", "user": "beta_co"}])})
    runner(s, conn, cli).run(max_accounts=1)
    t = store.get_target(conn, "beta_co")
    assert t["state"] == store.DONE and t["likes_target"] == 1 and t["likes_done"] == 1
    assert len(cli.sent("like")) == 1
    assert conn.execute("SELECT COUNT(*) FROM actions WHERE action='like' AND counted=1").fetchone()[0] == 0


def test_fewer_posts_than_planned(setup):
    s, conn = setup
    cli = FakeCLI(script={("like", "beta_co", 2): fail(oc.NOT_FOUND, "Post index 2 not found; beta_co has 1 recent posts.")})
    runner(s, conn, cli).run(max_accounts=1)
    t = store.get_target(conn, "beta_co")
    assert t["state"] == store.DONE and t["likes_done"] == 1 and "Only 1" in t["note"]


def test_missing_profile_is_skipped_and_run_continues(setup):
    s, conn = setup
    cli = FakeCLI(script={("state", "beta_co"): fail(oc.NOT_FOUND, "User not found: beta_co")})
    runner(s, conn, cli).run(max_accounts=2)
    assert store.get_target(conn, "beta_co")["state"] == store.SKIPPED
    assert ("follow", "beta_co") not in cli.calls
    assert store.get_target(conn, "delta")["state"] == store.DONE


def test_block_on_follow_stops_with_cooldown(setup):
    s, conn = setup
    cli = FakeCLI(script={("follow", "beta_co"): fail(oc.BLOCKED, "feedback_required: Try Again Later")})
    clock = FakeClock()
    reason = runner(s, conn, cli, clock).run()
    assert "Cooldown until" in reason
    assert store.get_target(conn, "beta_co")["state"] == store.REVIEW
    assert store.get_target(conn, "delta")["state"] == store.QUEUED
    assert store.cooldown(conn, clock.now()) is not None
    # the next run refuses before touching Chrome
    cli2 = FakeCLI()
    reason2 = runner(s, conn, cli2, FakeClock(clock.now() + timedelta(hours=1))).run()
    assert reason2.startswith("Cooldown") and not cli2.calls


def test_block_on_like_keeps_account_resumable(setup):
    s, conn = setup
    cli = FakeCLI(script={("like", "beta_co", 2): fail(oc.BLOCKED, "HTTP 429")})
    runner(s, conn, cli).run()
    t = store.get_target(conn, "beta_co")
    assert t["state"] == store.FOLLOWING and t["likes_done"] == 1


def test_wrong_account_refuses_and_sends_nothing(setup):
    s, conn = setup
    cli = FakeCLI(me="someone_else")
    reason = runner(s, conn, cli).run()
    assert "someone_else" in reason
    assert not cli.sent("follow") and not cli.sent("state")
    assert store.last_run(conn)["status"] == "refused"


def test_chrome_not_connected_refuses(setup):
    s, conn = setup
    cli = FakeCLI(connected=False)
    assert "Chrome is not ready" in runner(s, conn, cli).run()
    assert not cli.sent("follow")


def test_missing_expected_username_refuses(tmp_path, input_dir):
    s = make_settings(tmp_path, input_dir, account={"expected_username": ""})
    conn = store.connect(s.db_path)
    cli = FakeCLI()
    assert "expected_username" in runner(s, conn, cli).run()
    assert not cli.calls


def test_outside_active_hours_refuses(setup):
    s, conn = setup
    cli = FakeCLI()
    sunday = datetime(2026, 12, 6, 10, 0).astimezone()
    assert "Outside active hours" in runner(s, conn, cli, FakeClock(sunday)).run()
    late = datetime(2026, 12, 7, 18, 30).astimezone()
    assert "Outside active hours" in runner(s, conn, cli, FakeClock(late)).run()
    assert not cli.calls


def test_run_ends_at_end_of_active_hours(setup):
    s, conn = setup
    cli = FakeCLI()
    reason = runner(s, conn, cli, FakeClock(datetime(2026, 12, 7, 17, 58).astimezone())).run()
    assert reason == "outside active hours"
    assert len(cli.sent("follow")) == 2  # 17:58 and ~17:59:35; then the clock passes 18:00


def test_daily_follow_cap(tmp_path, input_dir):
    s = make_settings(tmp_path, input_dir, caps={"follows_per_day": 1})
    conn = store.connect(s.db_path)
    do_sync(s, conn)
    cli = FakeCLI()
    reason = runner(s, conn, cli).run()
    assert "daily follow cap" in reason and len(cli.sent("follow")) == 1
    # same day again: refused before touching Chrome
    cli2 = FakeCLI()
    assert "daily follow cap" in runner(s, conn, cli2, FakeClock(MONDAY_10 + timedelta(hours=2))).run().lower()
    assert not cli2.calls


def test_daily_action_cap_counts_likes(tmp_path, input_dir):
    s = make_settings(tmp_path, input_dir, caps={"actions_per_day": 7})
    conn = store.connect(s.db_path)
    do_sync(s, conn)
    cli = FakeCLI()
    reason = runner(s, conn, cli).run()
    assert "daily action cap" in reason
    assert len(cli.sent("follow")) == 2  # 3 + 3 actions; a third account would need 3 more (> 7)


def test_hourly_cap_waits_instead_of_stopping(tmp_path, input_dir):
    s = make_settings(tmp_path, input_dir, caps={"actions_per_hour": 3},
                      gaps={"between_accounts_minutes": [0, 0], "profile_view_seconds": [0, 0],
                            "follow_to_like_seconds": [0, 0], "between_likes_seconds": [0, 0]})
    conn = store.connect(s.db_path)
    do_sync(s, conn)
    clock = FakeClock()
    runner(s, conn, FakeCLI(), clock).run(max_accounts=2)
    assert clock.slept >= 3600  # waited for the first hour's actions to age out
    times = store.counted_times(conn, MONDAY_10 - timedelta(days=1))
    for i in range(len(times)):
        window = [t for t in times if times[i] - timedelta(hours=1) < t <= times[i]]
        assert len(window) <= 3


def test_stop_file_and_resume_likes(setup):
    s, conn = setup

    class StopAfterFollow(FakeCLI):
        def follow(self, h):
            r = super().follow(h)
            s.stop_path.write_text("stop")
            return r

    r1 = runner(s, conn, StopAfterFollow()).run()
    assert r1 == "stopped by you"
    t = store.get_target(conn, "beta_co")
    assert t["state"] == store.FOLLOWING and t["likes_done"] == 0
    cli = FakeCLI()
    runner(s, conn, cli).run(max_accounts=1)  # the new run removes the old stop file and resumes the likes first
    assert cli.calls[2:5] == [("following", "me"), ("like", "beta_co", 1), ("like", "beta_co", 2)] or \
        [c for c in cli.calls if c[0] == "like"][:2] == [("like", "beta_co", 1), ("like", "beta_co", 2)]
    assert ("follow", "beta_co") not in cli.calls
    assert store.get_target(conn, "beta_co")["state"] == store.DONE


def test_consecutive_errors_stop_the_run(tmp_path, input_dir):
    s = make_settings(tmp_path, input_dir, safety={"max_consecutive_errors": 2})
    conn = store.connect(s.db_path)
    do_sync(s, conn)
    err = fail(oc.ERROR, "Instagram follow returned no success evidence")
    cli = FakeCLI(script={("follow", h): err for h in ("beta_co", "delta", "alpha", "gamma")})
    reason = runner(s, conn, cli).run()
    assert "2 errors in a row" in reason
    assert len(cli.sent("follow")) == 2
    assert store.counts_by_state(conn)[store.REVIEW] == 2


def test_browser_lost_on_profile_leaves_account_queued(setup):
    s, conn = setup
    cli = FakeCLI(script={("state", "beta_co"): fail(oc.BROWSER, "not connected", "BROWSER_CONNECT")})
    assert "Chrome not reachable" in runner(s, conn, cli).run()
    assert store.get_target(conn, "beta_co")["state"] == store.QUEUED
    assert not store.cooldown(conn, MONDAY_10)


def test_following_list_marks_already_followed(setup):
    s, conn = setup
    cli = FakeCLI(script={("following", "me"): ok([{"username": "beta_co"}, {"username": "Delta"}, {"username": "zzz"}])})
    runner(s, conn, cli).run(max_accounts=1)
    assert store.get_target(conn, "beta_co")["state"] == store.ALREADY
    assert store.get_target(conn, "delta")["state"] == store.ALREADY
    assert ("follow", "alpha") in cli.calls and ("follow", "beta_co") not in cli.calls
    # read once; a second run the same day does not read it again
    cli2 = FakeCLI()
    runner(s, conn, cli2, FakeClock(MONDAY_10 + timedelta(hours=1))).run(max_accounts=1)
    assert not cli2.sent("following")


# ---- per-account "already following?" check -------------------------------------------------------------------------
def test_already_followed_on_profile_is_marked_and_skipped(setup):
    s, conn = setup
    cli = FakeCLI(script={("state", "beta_co"): ok([{"username": "beta_co", "following": True, "requested": False,
                                                     "private": False, "posts": 9}])})
    clock = FakeClock()
    reason = runner(s, conn, cli, clock).run(max_accounts=1)
    t = store.get_target(conn, "beta_co")
    assert t["state"] == store.ALREADY and "seen on the profile" in t["note"] and not t["followed_at"]
    assert ("follow", "beta_co") not in cli.calls and not [c for c in cli.sent("like") if c[1] == "beta_co"]
    # the skip does not use up --max-accounts: the next account is followed in the same run
    assert store.get_target(conn, "delta")["state"] == store.DONE and "1 skipped" in reason
    # short gap after the skip (30 s), not the long between-accounts gap
    assert clock.slept == pytest.approx(30 + 5 + 20 + 10)
    # nothing sent for the skip; the check is not counted against the caps
    assert conn.execute("SELECT COUNT(*) FROM actions WHERE handle='beta_co' AND counted=1").fetchone()[0] == 0
    row = conn.execute("SELECT status FROM actions WHERE handle='beta_co' AND action='profile'").fetchone()
    assert row["status"] == "already following"
    # a later run never visits it again
    cli2 = FakeCLI()
    runner(s, conn, cli2, FakeClock(MONDAY_10 + timedelta(hours=2))).run()
    assert ("state", "beta_co") not in cli2.calls


def test_pending_request_is_marked_and_skipped(setup):
    s, conn = setup
    cli = FakeCLI(script={("state", "beta_co"): ok([{"following": False, "requested": True, "private": True}])})
    runner(s, conn, cli).run(max_accounts=1)
    t = store.get_target(conn, "beta_co")
    assert t["state"] == store.REQUESTED and "already pending" in t["note"]
    assert ("follow", "beta_co") not in cli.calls


def test_unclear_follow_status_sends_nothing(setup):
    s, conn = setup
    cli = FakeCLI(script={("state", "beta_co"): ok([{"username": "beta_co", "posts": 3}])})
    runner(s, conn, cli).run(max_accounts=1)
    assert store.get_target(conn, "beta_co")["state"] == store.REVIEW
    assert ("follow", "beta_co") not in cli.calls


def test_every_account_skipped_ends_cleanly(setup):
    s, conn = setup
    cli = FakeCLI(script={("state", h): ok([{"following": True}]) for h in ("beta_co", "delta", "alpha", "gamma")})
    reason = runner(s, conn, cli).run(max_accounts=2)
    assert reason.startswith("all accounts done") and not cli.sent("follow") and not cli.sent("like")
    assert store.counts_by_state(conn)[store.ALREADY] == 4  # your own handle is never queued


def test_missing_check_refuses_before_any_profile(setup):
    s, conn = setup
    cli = FakeCLI(check_installed=False)
    reason = runner(s, conn, cli).run()
    assert "install-check" in reason
    assert not cli.sent("state") and not cli.sent("follow")


def test_check_disappearing_mid_run_stops_and_keeps_account_queued(setup):
    s, conn = setup
    cli = FakeCLI(script={("state", "beta_co"): fail(oc.SETUP, "Unknown command: igfollow", "unknown_command")})
    reason = runner(s, conn, cli).run()
    assert "Unknown command" in reason
    assert store.get_target(conn, "beta_co")["state"] == store.QUEUED and not cli.sent("follow")
    assert not store.cooldown(conn, MONDAY_10)


def test_hours_limit(setup):
    s, conn = setup
    cli = FakeCLI()
    reason = runner(s, conn, cli).run(hours=0.02)  # 72 s: one account (35 s) then the 60 s gap passes the limit
    assert reason == "time limit reached"
    assert len(cli.sent("follow")) == 1


# ---- commands + export ---------------------------------------------------------------------------------------------
def test_export_never_overwrites(setup):
    s, conn = setup
    runner(s, conn, FakeCLI()).run(max_accounts=1)
    p1 = export_tracker(conn, s.output_dir)
    p2 = export_tracker(conn, s.output_dir)
    assert p1 != p2 and p1.exists() and p2.exists()
    import pandas as pd
    df = pd.read_excel(p1, sheet_name="Tracker")
    assert list(df["Instagram"][:2]) == ["@beta_co", "@delta"]
    assert df.loc[0, "Status"] == "Done" and df.loc[0, "Followed"] == "Yes"
    assert len(pd.read_excel(p1, sheet_name="Actions log")) >= 4


def test_requeue_and_skip_commands(setup, capsys):
    s, conn = setup
    runner(s, conn, FakeCLI()).run(max_accounts=1)
    assert main(["skip", "@Delta"], settings=s) == 0
    assert store.get_target(conn, "delta")["state"] == store.SKIPPED
    assert main(["requeue", "beta_co"], settings=s) == 0
    t = store.get_target(conn, "beta_co")
    assert t["state"] == store.QUEUED and t["followed_at"] is None and t["likes_done"] == 0
    assert main(["skip", "nobody"], settings=s) == 1


def test_dry_run_sends_nothing(setup, capsys):
    s, conn = setup
    assert main(["run", "--dry-run"], settings=s) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "@beta_co" in out
    assert conn.execute("SELECT COUNT(*) FROM actions").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0

"""Follow Engine: reading teammates' sheets, local settings, finding OpenCLI, clearing the queue, the screen."""
from __future__ import annotations

import openpyxl
import pytest

from follow import handles, opencli as oc, source, store
from follow.cli import do_sync, main
from follow.settings import load


def xlsx(path, sheets: dict):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(list(r))
    wb.save(path)
    return path


def settings(tmp_path, **over):
    base = {"account": {"expected_username": "me"}, "sheet": {"folder": str(tmp_path / "input")}}
    base.update(over)
    return load(root=tmp_path, path=tmp_path / "none.yaml", overrides=base)


@pytest.mark.parametrize("cell, handle", [
    ("https://www.instagram.com/Beta_Co/", "beta_co"), ("instagram.com/delta?hl=en", "delta"),
    ("http://instagr.am/x.y_z", "x.y_z"), ("https://www.instagram.com/_u/deep/", "deep"),
    ("@Plain.Handle", "plain.handle"), ("plain_handle", "plain_handle"),
    ("Insta: https://instagram.com/inside_text more", "inside_text"),
    ("https://www.instagram.com/p/ABC123/", None), ("https://www.instagram.com/", None),
    ("https://facebook.com/abc", None), ("Found", None), ("Not checked", None), ("yes", None), ("", None),
    (None, None), ("12345", None), ("has space", None), ("...", None),
])
def test_handle_parsing(cell, handle):
    assert handles.parse(cell) == handle


def test_tier_rank():
    assert [source.tier_rank(t) for t in ("1 - VIP (top 5%)", "VIP", "High value", "Mid", "Standard", "", None,
                                          "4 - Standard")] == [1, 1, 2, 3, 4, 9, 9, 4]


def test_no_sheet_gives_a_clear_message(tmp_path):
    s = settings(tmp_path)
    with pytest.raises(FileNotFoundError, match="Put your Instagram Excel"):
        do_sync(s, store.connect(s.db_path))
    assert main(["sync"], settings=s) == 1


def test_plain_handle_column_csv_and_excel_lock_files(tmp_path):
    (tmp_path / "input").mkdir()
    (tmp_path / "input" / "list.csv").write_text("Name;Username;Status\nA;@one;Found\nB;two;Found\nC;;\n",
                                                 encoding="utf-8")
    (tmp_path / "input" / "~$list.xlsx").write_bytes(b"lock file")  # Excel's lock file is never read
    rows, report = source.read_targets(tmp_path / "input")
    assert [(r["handle"], r["company_name"]) for r in rows] == [("one", "A"), ("two", "B")]
    assert report.used == [{"source": "list.csv", "column": "Username", "rows": 3, "handles": 2}]


def test_link_column_wins_over_a_status_column_and_hyperlinks_are_read(tmp_path):
    folder = tmp_path / "input"
    folder.mkdir()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Company", "Instagram", "Profile", "Notes"])
    ws.append(["A", "Found", "https://www.instagram.com/a_co/", ""])
    ws.append(["B", "Found", "Visit", ""])
    ws["C3"].hyperlink = "https://www.instagram.com/b_co/"
    ws.append(["C", "Not checked", "", ""])
    wb.save(folder / "companies.xlsx")
    rows, report = source.read_targets(folder)
    assert [r["handle"] for r in rows] == ["a_co", "b_co"]
    assert report.used[0]["column"] == "Profile"


def test_header_not_on_first_row_and_every_tab_used(tmp_path):
    folder = tmp_path / "input"
    folder.mkdir()
    xlsx(folder / "book.xlsx", {"North": [(), ("List for Rushil",), ()],
                                "South": [("Handle",), ("@south1",), ("south2",)]})
    # "North" has a title row only -> no Instagram column -> ignored, "South" is read
    rows, report = source.read_targets(folder)
    assert [r["handle"] for r in rows] == ["south1", "south2"]
    assert rows[0]["source"] == "book.xlsx / South row 2"
    assert any("North" in x for x in report.ignored)


def test_sheet_and_column_from_config(tmp_path):
    folder = tmp_path / "input"
    folder.mkdir()
    xlsx(folder / "book.xlsx", {"Mine": [("Who", "Other IG"), ("x1", "https://instagram.com/o1")],
                                "Theirs": [("Who",), ("y1",)]})
    rows, _ = source.read_targets(folder, sheets=["mine"], column="Who")
    assert [r["handle"] for r in rows] == ["x1"]
    rows, report = source.read_targets(folder, column="nope")
    assert rows == [] and report.ignored == ["book.xlsx: no column 'nope' with Instagram handles on any tab (Mine, Theirs)"]


def test_broken_workbook_is_reported_not_fatal(tmp_path):
    folder = tmp_path / "input"
    folder.mkdir()
    (folder / "bad.xlsx").write_bytes(b"not a zip")
    (folder / "ok.csv").write_text("Instagram\nhttps://instagram.com/good\n", encoding="utf-8")
    rows, report = source.read_targets(folder)
    assert [r["handle"] for r in rows] == ["good"]
    assert report.ignored and report.ignored[0].startswith("bad.xlsx")


def test_sync_from_several_files_dedups_and_keeps_progress(tmp_path):
    folder = tmp_path / "input"
    folder.mkdir()
    (folder / "a.csv").write_text("Instagram,Tier\n@x,Standard\n@me,VIP\n", encoding="utf-8")
    (folder / "b.csv").write_text("Instagram,Tier\n@x,VIP\n@y,\n", encoding="utf-8")
    s = settings(tmp_path)
    conn = store.connect(s.db_path)
    lines = []
    assert do_sync(s, conn, lines) == (2, 2)           # x (VIP copy wins), y; your own handle is never queued
    assert store.get_target(conn, "x")["tier"] == "VIP" and len(lines) == 2
    store.set_state(conn, "x", store.DONE)
    (folder / "c.csv").write_text("Instagram\n@z\n@x\n", encoding="utf-8")
    assert do_sync(s, conn) == (1, 3)
    assert store.get_target(conn, "x")["state"] == store.DONE


def test_clear_queue_keeps_touched_accounts(tmp_path, capsys):
    folder = tmp_path / "input"
    folder.mkdir()
    (folder / "a.csv").write_text("Instagram\n@a\n@b\n@c\n", encoding="utf-8")
    s = settings(tmp_path)
    conn = store.connect(s.db_path)
    do_sync(s, conn)
    store.set_state(conn, "a", store.DONE)
    store.record_action(conn, None, "b", "profile", False, kind="browser")  # touched, still queued
    assert main(["clear-queue"], settings=s) == 0
    assert {r["handle"] for r in conn.execute("SELECT handle FROM targets")} == {"a", "b"}
    assert "Removed 1" in capsys.readouterr().out


def test_local_file_overrides_shared_file(tmp_path):
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "follow.yaml").write_text("account: {expected_username: ''}\ncaps: {follows_per_day: 10}\n"
                                     "opencli: {command: auto}\n", encoding="utf-8")
    assert load(root=tmp_path).expected_username == ""          # no local file is fine
    (cfg / "follow.local.yaml").write_text("account: {expected_username: '@My_Shop'}\n"
                                           "opencli: {command: [node, x.js], profile: work}\n", encoding="utf-8")
    s = load(root=tmp_path)
    assert s.expected_username == "my_shop" and s.opencli_command == ["node", "x.js"] and s.opencli_profile == "work"
    assert s.follows_per_day == 10                               # the rest still comes from follow.yaml
    assert load(root=tmp_path, path=cfg / "follow.yaml").expected_username == ""  # explicit path: no local file


def test_find_opencli(tmp_path, monkeypatch):
    npm = tmp_path / "npm"
    main_js = npm / "node_modules" / "@jackwener" / "opencli" / "dist" / "src" / "main.js"
    main_js.parent.mkdir(parents=True)
    main_js.write_text("")
    node = str(tmp_path / "node.exe")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(oc.shutil, "which", lambda name: {"opencli": str(npm / "opencli.cmd"), "node": node}.get(name))
    assert oc.find_opencli() == [node, str(main_js)]
    main_js.unlink()
    assert oc.find_opencli() == [str(npm / "opencli.cmd")]
    monkeypatch.setattr(oc.shutil, "which", lambda name: None)
    assert oc.find_opencli() == ["opencli"]
    res = oc.OpenCLI(["surely-not-installed-opencli-xyz"]).doctor()
    assert res.kind == oc.BROWSER and "setup-opencli.bat" in res.message


def test_auto_command_is_resolved_once(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(oc, "find_opencli", lambda: calls.append(1) or ["node", "m.js"])
    s = settings(tmp_path)
    assert s.opencli_command == ["node", "m.js"] and s.opencli_command == ["node", "m.js"] and len(calls) == 1


def test_save_upload_never_overwrites(tmp_path):
    from follow.ui import save_upload
    s = settings(tmp_path)
    p1 = save_upload(s, "My List.xlsx", b"1")
    p2 = save_upload(s, "My List.xlsx", b"2")
    assert (p1.name, p2.name) == ("My List.xlsx", "My List_2.xlsx") and p1.read_bytes() == b"1"


def test_screen_renders_and_loads_sheets(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "follow.yaml").write_text("opencli: {command: [node, x.js]}\n", encoding="utf-8")
    (cfg / "follow.local.yaml").write_text("account: {expected_username: me}\n", encoding="utf-8")
    (tmp_path / "input").mkdir()
    (tmp_path / "input" / "a.csv").write_text("Company,Instagram\nA Co,https://instagram.com/a_co\n", encoding="utf-8")

    def page(root):
        from pathlib import Path

        from follow import ui
        ui.render(Path(root))

    at = AppTest.from_function(page, args=(str(tmp_path),), default_timeout=30).run()
    assert not at.exception
    assert any("empty" in i.value for i in at.info)
    at.button(key="fw_sync").click().run()
    assert not at.exception
    assert any("1 Instagram account" in x.value for x in at.success)
    assert at.dataframe[0].value["handle"].tolist() == ["a_co"]


def test_engine_companies_sheet_only_found_rows(tmp_path):
    """The engine's Companies tab lists Candidate / Needs review URLs too; only Found ones are followed."""
    folder = tmp_path / "input"
    folder.mkdir()
    xlsx(folder / "export.xlsx", {
        "Companies": [("ID", "Company", "Tier", "Status", "Instagram", "Instagram URL"),
                      ("C1", "A", "1 - VIP", "Active", "Found", "https://www.instagram.com/a_found/"),
                      ("C2", "B", "1 - VIP", "Active", "Candidate", "https://www.instagram.com/b_cand/"),
                      ("C3", "C", "2 - High", "Active", "Needs review", "https://www.instagram.com/c_rev/"),
                      ("C4", "D", "2 - High", "Active", "Not checked", None)],
        "Instagram Follow List": [("Company", "Tier", "Priority", "Handle", "Profile link", "Followers")]})
    rows, report = source.read_targets(folder, only_status=["Found"])
    assert [r["handle"] for r in rows] == ["a_found"]         # empty follow list tab -> Companies tab is used
    assert report.used[0]["held_back"] == 2 and "left out" in report.lines()[0]
    rows, _ = source.read_targets(folder, only_status=[])     # switched off: every URL
    assert [r["handle"] for r in rows] == ["a_found", "b_cand", "c_rev"]
    s = settings(tmp_path)
    assert s.sheet_statuses == ["Found"]
    assert do_sync(s, store.connect(s.db_path)) == (1, 1)


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="the .cmd wrapper case is Windows only")
def test_timeout_ends_a_wrapped_process_tree(tmp_path):
    """A .cmd wrapper whose child never answers: the call must come back soon after the timeout."""
    import subprocess
    import sys
    import time
    wrapper = tmp_path / "slow.cmd"
    wrapper.write_text("@echo off" + chr(13) + chr(10) + f'"{sys.executable}" -c "import time; time.sleep(60)"' + chr(13) + chr(10), encoding="utf-8")
    t0 = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        oc.run_process([str(wrapper)], timeout=2, text=True)
    assert time.monotonic() - t0 < 20
    res = oc.OpenCLI([str(wrapper)], timeout=2).doctor()
    assert res.kind == oc.TIMEOUT and time.monotonic() - t0 < 40
    ok = oc.run_process([sys.executable, "-c", "print('{\"ok\": true, \"data\": 1}')"], timeout=30, text=True)
    assert oc.parse_output(ok.stdout, ok.stderr, ok.returncode).ok


# ---- follow list in the "handle,url,company_id,..." format ----------------------------------------------------------
def test_follow_list_has_the_export_format(tmp_path):
    import csv
    folder = tmp_path / "input"
    folder.mkdir()
    # the Discovery Engine export layout (2026-12-05 style): one row per company, Found / Candidate / Not found
    (folder / "export.csv").write_text(
        "\ufeffcompany_id,company,tier,customer_status,search_order,instagram_status,instagram_url,instagram_score,"
        "facebook_status,facebook_url\n"
        "C0001,Camp A,1 - VIP (top 5%),Active,1,Found,https://www.instagram.com/camp_a/,100,Found,https://facebook.com/a\n"
        "C0002,B Club,1 - VIP (top 5%),Active,2,Candidate,https://www.instagram.com/b_club/,60,Not found,\n"
        "C0003,C Co,2 - High Value (top 20%),Active,3,Not found,,,Not checked,\n"
        "C0004,D Co,1 - VIP (top 5%),Active,4,Found,https://www.instagram.com/d_co/,90,Found,https://facebook.com/d\n",
        encoding="utf-8")
    s = settings(tmp_path)
    assert main(["convert"], settings=s) == 0
    out = sorted((tmp_path / "output").glob("follow_list_*.csv"))
    assert len(out) == 1 and out[0].with_suffix(".xlsx").exists()
    rows = list(csv.DictReader(open(out[0], encoding="utf-8")))
    assert list(rows[0].keys()) == ["handle", "url", "company_id", "company_name", "tier", "status", "likes",
                                    "followed", "last", "note"]
    assert [(r["handle"], r["url"], r["company_id"], r["company_name"], r["tier"], r["status"], r["likes"]) for r in rows] == [
        ("camp_a", "https://www.instagram.com/camp_a/", "C0001", "Camp A", "1 - VIP (top 5%)", "Queued", ""),
        ("d_co", "https://www.instagram.com/d_co/", "C0004", "D Co", "1 - VIP (top 5%)", "Queued", "")]
    assert not out[0].read_bytes().startswith(b"\xef\xbb\xbf")  # plain UTF-8, like the example file


def test_sync_writes_follow_list_only_when_something_was_added(tmp_path):
    folder = tmp_path / "input"
    folder.mkdir()
    (folder / "a.csv").write_text("Instagram\n@a\n", encoding="utf-8")
    s = settings(tmp_path)
    main(["sync"], settings=s)
    main(["sync"], settings=s)
    assert len(list((tmp_path / "output").glob("follow_list_*.csv"))) == 1


# ---- live status + monitor -----------------------------------------------------------------------------------------
def test_live_status_and_monitor_screen(tmp_path):
    from datetime import datetime
    from test_follow import MONDAY_10, FakeCLI, FakeClock
    from follow import live, monitor
    from follow.runner import Runner
    import random
    folder = tmp_path / "input"
    folder.mkdir()
    (folder / "a.csv").write_text("Company,Tier,Instagram\nAlpha Co,1 - VIP,@alpha\nBeta Co,2 - High,@beta\n",
                                  encoding="utf-8")
    s = settings(tmp_path, likes_per_account=[2, 2],
                 caps={"actions_per_day": 30, "follows_per_day": 10, "actions_per_hour": 8})
    conn = store.connect(s.db_path)
    do_sync(s, conn)
    seen = []

    class Spy(FakeCLI):
        def like(self, h, i):
            seen.append(live.read(s.live_path))
            return super().like(h, i)

    r = Runner(s, conn, Spy(), clock=FakeClock(), rng=random.Random(1))
    r.run(max_accounts=1)
    assert seen[0]["phase"] == live.LIKE and seen[0]["handle"] == "alpha" and seen[0]["company"] == "Alpha Co"
    assert seen[0]["detail"] == "liking post 1 of 2" and seen[0]["account"] == "me"
    end = live.read(s.live_path)
    assert end["phase"] == live.ENDED and "1 account" in end["detail"]

    monitor._USE_COLOR = False
    screen = "\n".join(monitor.render(s, conn, now=MONDAY_10 + __import__("datetime").timedelta(minutes=5), width=200))
    for text in ("NOT RUNNING", "LAST RUN", "@me", "1/10", "3/30", "3/8", "inside now", "COOLDOWN   none",
                 "Done 1", "Queued 1", "follows/day 10", "actions/hour 8", "likes per account 2",
                 "between accounts 4-12 min", "look at profile 5-20 s", "follow→1st like 20-90 s",
                 "between likes 15-60 s", "after a skipped profile 20-60 s", "cooldown 48 h", "Needs review 0", "like 2",
                 "@alpha", "RECENT ACTIONS"):
        assert text in screen, text


def test_monitor_shows_the_running_account_and_wait(tmp_path, monkeypatch):
    import os
    from datetime import datetime, timedelta
    from follow import live, monitor
    s = settings(tmp_path)
    conn = store.connect(s.db_path)
    now = datetime(2026, 12, 7, 10, 0).astimezone()
    monkeypatch.setattr(monitor, "read_lock", lambda p: {"pid": 4242, "started": "2026-12-07T09:58:00",
                                                         "log_file": str(tmp_path / "x.log")})
    live.write(s.live_path, pid=4242, phase=live.WAITING, detail="before the next account",
               until=now + timedelta(minutes=6, seconds=5), account="me", handle=None)
    monitor._USE_COLOR = False
    screen = "\n".join(monitor.render(s, conn, now=now, width=200))
    assert "RUNNING" in screen and "6 min 05 s left · before the next account (until 10:06:05)" in screen
    live.write(s.live_path, pid=4242, phase=live.FOLLOW, detail="following", account="me", handle="beta_co",
               company="Beta Co", tier="1 - VIP")
    screen = "\n".join(monitor.render(s, conn, now=now, width=200))
    assert "FOLLOWING  following" in screen and "@beta_co  Beta Co · 1 - VIP" in screen
    assert all(len(x) <= 60 for x in monitor.render(s, conn, now=now, width=60))


# ---- the Live monitor page -----------------------------------------------------------------------------------------
def _monitor_page(root):
    from pathlib import Path

    from follow import monitor_ui
    monitor_ui.render(Path(root))


def _cfg(tmp_path):
    cfg = tmp_path / "config"
    cfg.mkdir(exist_ok=True)
    (cfg / "follow.yaml").write_text("opencli: {command: [node, x.js]}\n", encoding="utf-8")
    (cfg / "follow.local.yaml").write_text("account: {expected_username: me}\n", encoding="utf-8")


def test_monitor_page_not_running(tmp_path):
    from streamlit.testing.v1 import AppTest
    _cfg(tmp_path)
    at = AppTest.from_function(_monitor_page, args=(str(tmp_path),), default_timeout=30).run()
    assert not at.exception
    assert any(i.proto.title == "Not running" or "No run yet" in i.value for i in at.info)
    labels = [m.label for m in at.metric]
    for want in ("Follows today", "Actions today", "Last 60 minutes", "Active hours", "Queued", "Needs review"):
        assert want in labels, want
    table = at.dataframe[-1].value
    assert "Wait: before the next account" in table["Setting"].tolist()
    assert table.set_index("Setting").loc["Wait: before the next account", "Value"] == "4-12 min"
    assert table.set_index("Setting").loc["Likes per account (random)", "Value"] == "2-3"


def test_monitor_page_running_shows_account_step_and_wait(tmp_path):
    import json
    import os
    from datetime import datetime, timedelta
    from streamlit.testing.v1 import AppTest
    from follow import live
    _cfg(tmp_path)
    s = load(root=tmp_path)
    s.lock_path.parent.mkdir(parents=True, exist_ok=True)
    s.lock_path.write_text(json.dumps({"pid": os.getpid(), "cmd": "follow run", "started": "2026-12-08T10:00:00",
                                       "log_file": None}), encoding="utf-8")
    now = datetime.now().astimezone()
    live.write(s.live_path, pid=os.getpid(), phase=live.WAITING, detail="before the next account", account="me",
               handle="beta_co", company="Beta Co", tier="1 - VIP", at=now - timedelta(minutes=2),
               until=now + timedelta(minutes=4))
    at = AppTest.from_function(_monitor_page, args=(str(tmp_path),), default_timeout=30).run()
    assert not at.exception
    assert any(x.proto.title == "Running" for x in at.success)
    m = {x.label: x.value for x in at.metric}
    assert m["Step"] == "Waiting" and m["Account"] == "@beta_co" and m["Following from"] == "@me"
    assert any("Beta Co · 1 - VIP" in x.value for x in at.markdown)
    at.button(key="mon_stop").click().run()
    assert s.stop_path.exists()
    assert any(x.proto.title == "Stop requested" for x in at.warning)


def test_app_has_follow_and_monitor_pages():
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    root = Path(__file__).resolve().parent.parent
    for page in ("app_pages/follow.py", "app_pages/monitor.py"):
        assert (root / page).exists()
    src = (root / "app.py").read_text(encoding="utf-8")
    assert 'url_path="monitor"' in src and 'position="sidebar"' in src


# ---- editing limits from the screen ----------------------------------------------------------------------------------
def _team(tmp_path, extra=""):
    cfg = tmp_path / "config"
    cfg.mkdir(exist_ok=True)
    (cfg / "follow.yaml").write_text("opencli: {command: [node, x.js]}\ncaps: {follows_per_day: 10}\n" + extra,
                                     encoding="utf-8")


def test_save_changes_writes_only_differences_and_validates(tmp_path):
    from follow.settings import local_overrides, read_local, reset_limits, save_changes, ConfigError
    _team(tmp_path)
    s = save_changes(tmp_path, {("account", "expected_username"): "me", ("caps", "follows_per_day"): 12,
                                ("caps", "actions_per_day"): 30, ("gaps", "between_accounts_minutes"): [6, 15],
                                ("likes_per_account",): [1, 2]})
    assert (s.follows_per_day, s.gap("between_accounts_minutes"), s.likes_range) == (12, (6.0, 15.0), (1, 2))
    local = read_local(tmp_path)
    assert local["caps"] == {"follows_per_day": 12}           # 30 = team value: not stored
    assert local["account"]["expected_username"] == "me"
    assert load(root=tmp_path).follows_per_day == 12
    assert ("caps.follows_per_day", 12, 10) in local_overrides(tmp_path)
    # back to the team value -> the key disappears again
    save_changes(tmp_path, {("caps", "follows_per_day"): 10})
    assert "caps" not in read_local(tmp_path)
    # an impossible combination is refused and nothing is written
    before = (tmp_path / "config" / "follow.local.yaml").read_text(encoding="utf-8")
    with pytest.raises(ConfigError):
        save_changes(tmp_path, {("caps", "actions_per_hour"): 1})
    assert (tmp_path / "config" / "follow.local.yaml").read_text(encoding="utf-8") == before
    reset_limits(tmp_path)
    assert read_local(tmp_path) == {"account": {"expected_username": "me"}}
    assert local_overrides(tmp_path) == []


def _settings_page(root):
    from pathlib import Path

    from follow import settings_ui
    settings_ui.render(Path(root))


def test_settings_page_edits_limits(tmp_path):
    from streamlit.testing.v1 import AppTest
    from follow.settings import read_local
    _team(tmp_path)
    at = AppTest.from_function(_settings_page, args=(str(tmp_path),), default_timeout=30).run()
    assert not at.exception
    assert at.number_input(key="set_follows").value == 10
    assert at.slider(key="set_between_accounts_minutes").value == (4, 12)
    at.text_input(key="set_handle").set_value("@My_Shop")
    at.number_input(key="set_follows").set_value(15)
    at.slider(key="set_likes").set_value((1, 2))
    at.slider(key="set_between_accounts_minutes").set_value((8, 20))
    at.pills(key="set_days").set_value(["Mon", "Tue", "Wed"])
    at.button[0].click().run()   # the form's Save settings
    assert not at.exception
    s = load(root=tmp_path)
    assert s.expected_username == "my_shop" and s.follows_per_day == 15 and s.likes_range == (1, 2)
    assert s.gap("between_accounts_minutes") == (8.0, 20.0) and s.active_days == [0, 1, 2]
    assert any(x.proto.title == "Settings saved" for x in at.success)
    assert any(x.proto.title == "Above the team limits" for x in at.warning)
    assert "between_accounts_minutes" in str(read_local(tmp_path))
    at.button(key="set_reset").click().run()
    assert load(root=tmp_path).follows_per_day == 10 and load(root=tmp_path).expected_username == "my_shop"


def test_settings_page_refuses_bad_values_and_can_be_locked(tmp_path):
    from streamlit.testing.v1 import AppTest
    _team(tmp_path)
    at = AppTest.from_function(_settings_page, args=(str(tmp_path),), default_timeout=30).run()
    at.number_input(key="set_hour").set_value(2)   # below 1 follow + up to 3 likes
    at.button[0].click().run()
    assert any(x.proto.title == "Not saved" for x in at.error)
    assert load(root=tmp_path).actions_per_hour == 8
    _team(tmp_path, "ui: {allow_limit_changes: false}\n")
    at = AppTest.from_function(_settings_page, args=(str(tmp_path),), default_timeout=30).run()
    assert at.number_input(key="set_follows").disabled and not at.text_input(key="set_handle").disabled
    assert any(x.proto.title == "Limits are locked" for x in at.warning)


def test_handle_can_be_set_on_the_follow_page(tmp_path):
    from streamlit.testing.v1 import AppTest
    _team(tmp_path)
    (tmp_path / "input").mkdir()

    def page(root):
        from pathlib import Path

        from follow import ui
        ui.render(Path(root))

    at = AppTest.from_function(page, args=(str(tmp_path),), default_timeout=30).run()
    assert any(x.proto.title == "Instagram handle not set" for x in at.warning)
    at.text_input(key="fw_handle_in").set_value("shop_one")
    at.button(key="FormSubmitter:fw_handle-Save handle").click().run()
    assert not at.exception
    assert load(root=tmp_path).expected_username == "shop_one"
    assert not any(x.proto.title == "Instagram handle not set" for x in at.warning)

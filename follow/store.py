"""The follow tracker: data/follow.db (SQLite). The input sheets are never written to."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

# Target states.
QUEUED = "queued"                    # not touched yet
FOLLOWING = "following"              # followed; likes still to do (a stopped run resumes here)
REQUESTED = "requested"              # private account: follow request sent, nothing to like
ALREADY = "already_following"        # you followed it before this tool (never followed again)
DONE = "done"                        # followed and liked as planned
SKIPPED = "skipped"                  # profile gone / renamed, or skipped by you
REVIEW = "needs_review"              # something unclear happened: check the profile by hand, then requeue or skip
STATES = [QUEUED, FOLLOWING, REQUESTED, ALREADY, DONE, SKIPPED, REVIEW]
STATE_LABELS = {QUEUED: "Queued", FOLLOWING: "Following (likes pending)", REQUESTED: "Requested (private)",
                ALREADY: "Already following", DONE: "Done", SKIPPED: "Skipped", REVIEW: "Needs review"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS targets (
  handle TEXT PRIMARY KEY, company_id TEXT, company_name TEXT, tier TEXT, tier_rank INTEGER, search_order INTEGER,
  url TEXT, source TEXT, state TEXT NOT NULL DEFAULT 'queued', likes_target INTEGER,
  likes_done INTEGER NOT NULL DEFAULT 0, added_at TEXT, followed_at TEXT, last_action_at TEXT, note TEXT
);
CREATE INDEX IF NOT EXISTS idx_targets_queue ON targets(state, tier_rank, search_order);
CREATE TABLE IF NOT EXISTS actions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER, handle TEXT, action TEXT NOT NULL,  -- profile|follow|like|check
  post_index INTEGER, ok INTEGER NOT NULL, kind TEXT, status TEXT, message TEXT,
  counted INTEGER NOT NULL DEFAULT 0,   -- 1 = a follow/like that was sent to Instagram (counts against the caps)
  at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_actions_at ON actions(at);
CREATE INDEX IF NOT EXISTS idx_actions_handle ON actions(handle);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL,
  end_reason TEXT, pid INTEGER, accounts INTEGER NOT NULL DEFAULT 0, actions INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

_TS = "%Y-%m-%dT%H:%M:%SZ"


def ts(dt: datetime | None = None) -> str:
    """UTC timestamp text that sorts correctly."""
    return (dt or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime(_TS)


def parse_ts(s: str) -> datetime:
    return datetime.strptime(s, _TS).replace(tzinfo=timezone.utc)


def connect(path: Path | str) -> sqlite3.Connection:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.executescript(SCHEMA)
    return conn


# ---- meta ----------------------------------------------------------------------------------------------------------
def get_meta(conn, key: str) -> str | None:
    r = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return r["value"] if r else None


def set_meta(conn, key: str, value: str | None) -> None:
    if value is None:
        conn.execute("DELETE FROM meta WHERE key=?", (key,))
    else:
        conn.execute("INSERT INTO meta (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (key, value))


def cooldown(conn, now: datetime) -> tuple[datetime, str] | None:
    """(until, reason) while a cooldown is active, else None."""
    until = get_meta(conn, "cooldown_until")
    if not until:
        return None
    end = parse_ts(until)
    return (end, get_meta(conn, "cooldown_reason") or "") if end > now else None


def set_cooldown(conn, until: datetime, reason: str) -> None:
    set_meta(conn, "cooldown_until", ts(until))
    set_meta(conn, "cooldown_reason", reason)


def clear_cooldown(conn) -> None:
    set_meta(conn, "cooldown_until", None)
    set_meta(conn, "cooldown_reason", None)


# ---- targets -------------------------------------------------------------------------------------------------------
def add_targets(conn, rows: Iterable[dict]) -> int:
    """Insert new handles as queued. Existing rows are never changed, so progress survives every sync."""
    added = 0
    now = ts()
    conn.execute("BEGIN IMMEDIATE")
    try:
        for r in rows:
            cur = conn.execute(
                "INSERT OR IGNORE INTO targets (handle, company_id, company_name, tier, tier_rank, search_order, url, "
                "source, state, added_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (r["handle"], r.get("company_id"), r.get("company_name"), r.get("tier"), r.get("tier_rank", 9),
                 r.get("search_order", 0), r.get("url"), r.get("source"), QUEUED, now))
            added += cur.rowcount
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return added


def clear_queued(conn) -> int:
    """Remove accounts that were never touched (state queued, no action). Everything already done stays."""
    return conn.execute("DELETE FROM targets WHERE state=? AND followed_at IS NULL AND last_action_at IS NULL",
                        (QUEUED,)).rowcount


def get_target(conn, handle: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM targets WHERE handle=?", (handle.lower(),)).fetchone()


def next_target(conn) -> sqlite3.Row | None:
    """Unfinished likes first (a stopped run resumes there), then the queue in tier order."""
    r = conn.execute("SELECT * FROM targets WHERE state=? ORDER BY followed_at, handle LIMIT 1", (FOLLOWING,)).fetchone()
    if r:
        return r
    return conn.execute("SELECT * FROM targets WHERE state=? ORDER BY tier_rank, search_order, handle LIMIT 1",
                        (QUEUED,)).fetchone()


def queue_preview(conn, n: int) -> list[sqlite3.Row]:
    following = conn.execute("SELECT * FROM targets WHERE state=? ORDER BY followed_at, handle", (FOLLOWING,)).fetchall()
    queued = conn.execute("SELECT * FROM targets WHERE state=? ORDER BY tier_rank, search_order, handle LIMIT ?",
                          (QUEUED, n)).fetchall()
    return (list(following) + list(queued))[:n]


def update_target(conn, handle: str, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    conn.execute(f"UPDATE targets SET {cols} WHERE handle=?", (*fields.values(), handle))


def set_state(conn, handle: str, state: str, note: str | None = None) -> None:
    assert state in STATES, state
    if note is None:
        conn.execute("UPDATE targets SET state=? WHERE handle=?", (state, handle))
    else:
        conn.execute("UPDATE targets SET state=?, note=? WHERE handle=?", (state, note, handle))


def mark_already_following(conn, handles: Iterable[str]) -> int:
    """Queued targets you already follow become already_following. Returns how many changed."""
    n = 0
    for h in {x.strip().lower() for x in handles if x}:
        n += conn.execute("UPDATE targets SET state=?, note=? WHERE handle=? AND state=?",
                          (ALREADY, "Already followed before this tool", h, QUEUED)).rowcount
    return n


def counts_by_state(conn) -> dict[str, int]:
    out = {s: 0 for s in STATES}
    for r in conn.execute("SELECT state, COUNT(*) n FROM targets GROUP BY state"):
        out[r["state"]] = r["n"]
    return out


# ---- actions -------------------------------------------------------------------------------------------------------
def record_action(conn, run_id: int | None, handle: str | None, action: str, ok: bool, kind: str = "",
                  status: str = "", message: str = "", post_index: int | None = None, counted: bool = False,
                  at: datetime | None = None) -> None:
    conn.execute("INSERT INTO actions (run_id, handle, action, post_index, ok, kind, status, message, counted, at) "
                 "VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (run_id, handle, action, post_index, int(bool(ok)), kind, status, (message or "")[:500],
                  int(bool(counted)), ts(at)))
    if handle:
        conn.execute("UPDATE targets SET last_action_at=? WHERE handle=?", (ts(at), handle))
    if run_id and counted:
        conn.execute("UPDATE runs SET actions = actions + 1 WHERE id=?", (run_id,))


def counted_times(conn, since: datetime, action: str | None = None) -> list[datetime]:
    """When each counted follow/like since `since` happened (oldest first)."""
    sql = "SELECT at FROM actions WHERE counted=1 AND at>=?"
    params: list = [ts(since)]
    if action:
        sql += " AND action=?"
        params.append(action)
    return [parse_ts(r["at"]) for r in conn.execute(sql + " ORDER BY at", params)]


# ---- runs ----------------------------------------------------------------------------------------------------------
def start_run(conn, pid: int) -> int:
    return int(conn.execute("INSERT INTO runs (started_at, status, pid) VALUES (?,?,?)", (ts(), "running", pid)).lastrowid)


def finish_run(conn, run_id: int, status: str, end_reason: str) -> None:
    conn.execute("UPDATE runs SET status=?, end_reason=?, finished_at=? WHERE id=?", (status, end_reason, ts(), run_id))


def add_run_account(conn, run_id: int) -> None:
    conn.execute("UPDATE runs SET accounts = accounts + 1 WHERE id=?", (run_id,))


def last_run(conn) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()


def fix_stale_runs(conn, alive) -> None:
    """A 'running' row whose process is gone becomes 'stopped'. alive(pid) -> bool."""
    for r in conn.execute("SELECT id, pid FROM runs WHERE status='running'").fetchall():
        if not alive(int(r["pid"] or 0)):
            conn.execute("UPDATE runs SET status='stopped', end_reason=COALESCE(end_reason, 'process ended'), "
                         "finished_at=COALESCE(finished_at, ?) WHERE id=?", (ts(), r["id"]))

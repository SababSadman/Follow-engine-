"""Exports. Always new files; nothing is ever overwritten.

* follow list  -> output/follow_list_<date>.csv + .xlsx: one row per Instagram account, the same columns as the
  follow table on screen (handle, url, company_id, company_name, tier, status, likes, followed, last, note).
  Written after every sheet load that adds accounts, so a teammate's sheet comes out in this format.
* follow tracker -> output/follow_tracker_<date>.xlsx: every account with all details + the actions log.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from . import store

COLUMNS = {
    "company_name": "Company", "company_id": "Company ID", "tier": "Tier", "handle": "Instagram", "url": "Profile link",
    "source": "From sheet", "state_label": "Status", "followed": "Followed", "likes_done": "Likes done", "likes_target": "Likes planned",
    "followed_at": "Followed at (UTC)", "last_action_at": "Last action (UTC)", "note": "Note",
}


LIST_COLUMNS = ["handle", "url", "company_id", "company_name", "tier", "status", "likes", "followed", "last", "note"]


def _local(text) -> str:
    """UTC tracker time -> 'Tue 08 Dec 10:42' in this computer's time ('' when empty)."""
    if not text or (isinstance(text, float) and text != text):
        return ""
    return f"{store.parse_ts(text).astimezone():%a %d %b %H:%M}"


def follow_list_frame(conn) -> pd.DataFrame:
    """The follow list: queue order (VIP first), one row per account, LIST_COLUMNS only."""
    rows = [dict(r) for r in conn.execute("SELECT * FROM targets ORDER BY tier_rank, search_order, handle")]
    out = pd.DataFrame([{
        "handle": r["handle"], "url": r["url"] or f"https://www.instagram.com/{r['handle']}/",
        "company_id": r["company_id"] or "", "company_name": r["company_name"] or "", "tier": r["tier"] or "",
        "status": store.STATE_LABELS.get(r["state"], r["state"]),
        "likes": f"{r['likes_done']}/{int(r['likes_target'])}" if r["likes_target"] is not None else "",
        "followed": _local(r["followed_at"]), "last": _local(r["last_action_at"]), "note": r["note"] or "",
    } for r in rows], columns=LIST_COLUMNS)
    return out


def write_follow_list(conn, output_dir: Path) -> tuple[Path, Path]:
    """output/follow_list_<date>.csv (UTF-8, no index) and the same as .xlsx."""
    df = follow_list_frame(conn)
    stem = f"follow_list_{datetime.now():%Y-%m-%dT%H-%M}"
    csv_path = unique_path(Path(output_dir), stem, ".csv")
    df.to_csv(csv_path, index=False, encoding="utf-8")
    xlsx_path = unique_path(Path(output_dir), csv_path.stem, ".xlsx")
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as xw:
        df.to_excel(xw, sheet_name="Follow list", index=False)
        ws = xw.book.worksheets[0]
        ws.freeze_panes = "A2"
        for col in ws.columns:
            width = max((len(str(c.value)) for c in col[:200] if c.value is not None), default=8)
            ws.column_dimensions[col[0].column_letter].width = min(60, max(10, width + 2))
    return csv_path, xlsx_path


def tracker_frame(conn) -> pd.DataFrame:
    rows = [dict(r) for r in conn.execute("SELECT * FROM targets ORDER BY tier_rank, search_order, handle")]
    df = pd.DataFrame(rows, columns=list(rows[0].keys()) if rows else
                      ["handle", "company_id", "company_name", "tier", "url", "source", "state", "likes_done", "likes_target",
                       "followed_at", "last_action_at", "note"])
    df["state_label"] = df["state"].map(store.STATE_LABELS).fillna(df["state"])
    followed = {store.FOLLOWING, store.DONE, store.REQUESTED, store.ALREADY}
    df["followed"] = df["state"].map(lambda s: "Yes" if s in followed else "No")
    df["handle"] = "@" + df["handle"].astype(str)
    return df[list(COLUMNS)].rename(columns=COLUMNS)


def unique_path(folder: Path, stem: str, suffix: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / f"{stem}{suffix}"
    n = 2
    while p.exists():
        p = folder / f"{stem}_{n}{suffix}"
        n += 1
    return p


def export_tracker(conn, output_dir: Path) -> Path:
    path = unique_path(Path(output_dir), f"follow_tracker_{datetime.now():%Y-%m-%d_%H%M}", ".xlsx")
    actions = pd.DataFrame([dict(r) for r in conn.execute(
        "SELECT at AS 'Time (UTC)', handle AS Instagram, action AS Action, post_index AS Post, "
        "CASE ok WHEN 1 THEN 'ok' ELSE kind END AS Result, status AS Status, message AS Message, "
        "CASE counted WHEN 1 THEN 'yes' ELSE '' END AS Counted, run_id AS Run FROM actions ORDER BY id")])
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        tracker_frame(conn).to_excel(xw, sheet_name="Tracker", index=False)
        actions.to_excel(xw, sheet_name="Actions log", index=False)
        for ws in xw.book.worksheets:
            ws.freeze_panes = "A2"
            for col in ws.columns:
                width = max((len(str(c.value)) for c in col[:200] if c.value is not None), default=8)
                ws.column_dimensions[col[0].column_letter].width = min(60, max(10, width + 2))
    return path

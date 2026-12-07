"""Reads the Instagram accounts to follow from the sheets in the input folder. Sheets are only read, never changed.

Any .xlsx / .xlsm / .csv in input/ counts. In each file:
  * a sheet named like "Instagram Follow List" (the Discovery Engine export) is used on its own if there is one,
    otherwise every sheet (or only the sheets named in config: sheet.sheets);
  * the Instagram column is found by itself: the column with the most instagram.com links, else a column called
    Handle / Instagram / Username / IG ... holding plain handles (or the header named in config: sheet.column);
  * Company, Company ID and Tier columns are used when present (Tier sorts VIP first). Otherwise sheet order.
  * if the sheet has the Discovery Engine's Instagram status column (Found / Candidate / Needs review ...), only
    rows with an allowed status (config: sheet.only_status, default Found) are used, so unconfirmed matches are
    never followed.
A cell's hyperlink counts too, so a cell that shows "Visit" but links to instagram.com/abc is read as @abc.
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import handles

SUFFIXES = (".xlsx", ".xlsm", ".csv")

HANDLE_HEADERS = {"handle", "instagram", "instagramhandle", "ighandle", "ig", "username", "instagramusername",
                  "igusername", "iguser", "instagramaccount", "igaccount", "account", "instagramid", "insta",
                  "instahandle", "profile", "instagramprofile", "igprofile", "instagramurl", "igurl", "profilelink",
                  "instagramlink", "iglink", "link", "url"}
COMPANY_HEADERS = ["company", "companyname", "business", "businessname", "brand", "brandname", "client", "name",
                   "accountname", "organisation", "organization"]
ID_HEADERS = ["companyid", "id", "clientid", "customerid", "accountid"]
TIER_HEADERS = ["tier", "prioritytier", "valuetier", "segment"]
STATUS_HEADERS = ["instagramstatus", "igstatus", "instagram", "status"]
ENGINE_STATUSES = {"found", "candidate", "notfound", "needsreview", "notchecked", "rejected", "error"}
_TIER_WORDS = [("vip", 1), ("high", 2), ("mid", 3), ("medium", 3), ("standard", 4), ("low", 5)]


class SheetError(ValueError):
    pass


@dataclass
class Table:
    file: str
    sheet: str
    headers: list[str]
    rows: list[list[str]]            # cell text; an instagram.com hyperlink replaces the shown text
    first_row: int = 2               # spreadsheet row number of rows[0]

    @property
    def label(self) -> str:
        return self.file if self.sheet == "" else f"{self.file} / {self.sheet}"


@dataclass
class Report:
    """What a sync read, for the screen and the command line."""
    used: list[dict] = field(default_factory=list)     # {"source", "column", "rows", "handles"}
    ignored: list[str] = field(default_factory=list)   # "<file / sheet>: why"
    only_status: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        out = [f"{u['source']}: column '{u['column']}', {u['handles']} handle(s) in {u['rows']} row(s)"
               + (f"; {u['held_back']} not marked {'/'.join(self.only_status) or 'Found'} in '{u['status_column']}' "
                  "left out" if u.get("held_back") else "") for u in self.used]
        return out + [f"ignored {x}" for x in self.ignored]


def norm(header) -> str:
    return re.sub(r"[^a-z0-9]", "", str(header or "").lower())


def tier_rank(tier: str | None) -> int:
    """'1 - VIP (top 5%)' -> 1, 'VIP' -> 1, 'High' -> 2 ... Unknown or empty sorts last (9)."""
    t = (tier or "").strip().lower()
    m = re.match(r"\s*(\d+)", t)
    if m:
        return int(m.group(1))
    for word, rank in _TIER_WORDS:
        if word in t:
            return rank
    return 9


def tier_allowed(tier: str | None, wanted: list[str]) -> bool:
    if not wanted:
        return True
    t = (tier or "").lower()
    return any(w.lower() in t for w in wanted)


# ---- reading files -------------------------------------------------------------------------------------------------
def sheet_files(folder: Path) -> list[Path]:
    folder = Path(folder)
    if not folder.is_dir():
        return []
    return sorted((p for p in folder.iterdir()
                   if p.is_file() and p.suffix.lower() in SUFFIXES and not p.name.startswith(("~$", "."))),
                  key=lambda p: p.name.lower())


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _trim(rows: list[list[str]]) -> tuple[list[str], list[list[str]], int]:
    """First non-empty row = headers. Returns (headers, data rows, spreadsheet row number of the first data row)."""
    for i, r in enumerate(rows):
        if any(c for c in r):
            width = len(r)
            data = [(x + [""] * width)[:width] for x in rows[i + 1:]]
            return [c or f"Column {j + 1}" for j, c in enumerate(r)], data, i + 2
    return [], [], 2


def read_tables(path: Path) -> list[Table]:
    path = Path(path)
    if path.suffix.lower() == ".csv":
        raw = path.read_bytes()
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        rows = [[_text(c) for c in r] for r in csv.reader(text.splitlines(), dialect)]
        h, data, first = _trim(rows)
        return [Table(path.name, "", h, data, first)] if h else []

    import openpyxl  # imported here so the CSV path and tests stay light
    try:
        wb = openpyxl.load_workbook(path, data_only=True)  # not read_only: hyperlinks are only kept in full mode
    except Exception as e:  # noqa: BLE001 - any unreadable workbook is reported, never fatal
        raise SheetError(f"{path.name} could not be opened ({e.__class__.__name__}: {e}). "
                         "Is it a real .xlsx file? Save it again from Excel.") from e
    out = []
    try:
        for ws in wb.worksheets:
            rows = []
            for r in ws.iter_rows():
                cells = []
                for c in r:
                    link = getattr(getattr(c, "hyperlink", None), "target", None)
                    cells.append(link.strip() if link and handles.is_link(link) else _text(c.value))
                rows.append(cells)
            h, data, first = _trim(rows)
            if h:
                out.append(Table(path.name, ws.title, h, data, first))
    finally:
        wb.close()
    return out


# ---- finding columns -----------------------------------------------------------------------------------------------
def _find(headers: list[str], names: list[str]) -> int | None:
    normed = [norm(h) for h in headers]
    for want in names:  # in order of preference
        if want in normed:
            return normed.index(want)
    return None


def pick_column(t: Table, override: str = "") -> int | None:
    """Index of the Instagram column, or None."""
    if override:
        i = _find(t.headers, [norm(override)])
        if i is None:
            return None
        return i if any(handles.parse(r[i]) for r in t.rows) else None
    # 1. the column with the most instagram.com links
    best, best_n = None, 0
    for i in range(len(t.headers)):
        n = sum(1 for r in t.rows if handles.is_link(r[i]) and handles.parse(r[i]))
        if n > best_n:
            best, best_n = i, n
    if best is not None:
        return best
    # 2. a column named like a handle column with plain handles in it
    for i, h in enumerate(t.headers):
        if norm(h) in HANDLE_HEADERS:
            n = sum(1 for r in t.rows if handles.from_text(r[i]))
            if n > best_n:
                best, best_n = i, n
    return best


def status_column(t: Table, handle_col: int) -> int | None:
    """The engine's per-account status column (values like Found / Candidate / Not checked), if the sheet has one."""
    normed = [norm(h) for h in t.headers]
    for want in STATUS_HEADERS:
        for i, h in enumerate(normed):
            if h == want and i != handle_col and any(norm(r[i]) in ENGINE_STATUSES for r in t.rows):
                return i
    return None


def _chosen_tables(tables: list[Table], wanted: list[str], column: str) -> list[Table]:
    if wanted:
        names = {norm(w) for w in wanted}
        return [t for t in tables if t.sheet == "" or norm(t.sheet) in names]
    follow = [t for t in tables if "followlist" in norm(t.sheet) and pick_column(t, column) is not None]
    return follow or tables  # an empty "Instagram Follow List" tab does not hide the other tabs


# ---- the targets ---------------------------------------------------------------------------------------------------
def read_targets(folder: Path, tiers: list[str] | None = None, exclude: str = "", sheets: list[str] | None = None,
                 column: str = "", only_status: list[str] | None = None) -> tuple[list[dict], Report]:
    """Every handle in the input sheets, best tier first, then file and row order. One row per handle."""
    files = sheet_files(folder)
    if not files:
        raise FileNotFoundError(f"No sheet found in {Path(folder)}. Put your Instagram Excel (.xlsx) or .csv there.")
    report = Report(only_status=list(only_status or []))
    found: list[dict] = []
    order = 0
    for f in files:
        try:
            tables = read_tables(f)
        except SheetError as e:
            report.ignored.append(f"{f.name}: {e}")
            continue
        except OSError as e:
            report.ignored.append(f"{f.name}: could not be read ({e}). Close it in Excel and try again.")
            continue
        why = f"no column '{column}' with Instagram handles" if column else "no column with Instagram links or handles"
        missed = []
        chosen = _chosen_tables(tables, sheets or [], column)
        if not chosen:
            report.ignored.append(f"{f.name}: none of the tabs {', '.join(sheets or [])} is in this file")
        for t in chosen:
            col = pick_column(t, column)
            if col is None:
                missed.append(t)
                continue
            i_co, i_id, i_tier = (_find(t.headers, COMPANY_HEADERS), _find(t.headers, ID_HEADERS),
                                  _find(t.headers, TIER_HEADERS))
            i_st = status_column(t, col) if only_status else None
            allowed = {norm(x) for x in only_status or []}
            n = held_back = 0
            for k, r in enumerate(t.rows):
                h = handles.parse(r[col])
                if not h:
                    continue
                if i_st is not None and norm(r[i_st]) not in allowed:
                    held_back += 1
                    continue
                n += 1
                order += 1
                tier = r[i_tier] if i_tier is not None and i_tier != col else ""
                found.append({"handle": h,
                              "company_name": (r[i_co] if i_co is not None and i_co != col else "") or None,
                              "company_id": (r[i_id] if i_id is not None and i_id != col else "") or None,
                              "tier": tier or None, "tier_rank": tier_rank(tier), "search_order": order,
                              "url": f"https://www.instagram.com/{h}/", "source": f"{t.label} row {t.first_row + k}"})
            used = {"source": t.label, "column": t.headers[col], "rows": sum(1 for r in t.rows if any(r)), "handles": n}
            if i_st is not None:
                used["status_column"], used["held_back"] = t.headers[i_st], held_back
            report.used.append(used)
        if missed and len(missed) == len(chosen) and len(missed) > 1:
            report.ignored.append(f"{f.name}: {why} on any tab ({', '.join(t.sheet for t in missed)})")
        else:
            report.ignored.extend(f"{t.label}: {why}" for t in missed)
    out: dict[str, dict] = {}
    exclude = (exclude or "").strip().lstrip("@").lower()
    for r in sorted(found, key=lambda x: (x["tier_rank"], x["search_order"])):
        if not tier_allowed(r["tier"], tiers or []) or r["handle"] == exclude or r["handle"] in out:
            continue
        out[r["handle"]] = r
    return list(out.values()), report

"""config/follow.yaml (+ config/follow.local.yaml) -> FollowSettings, with defaults and validation.

follow.yaml holds the shared settings (caps, waits, hours). follow.local.yaml is this computer's own file: your
Instagram handle and, only if needed, how to start OpenCLI. Values in follow.local.yaml win.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

DEFAULTS: dict[str, Any] = {
    "account": {"expected_username": ""},
    "opencli": {"command": "auto", "profile": "", "timeout_seconds": 120},
    "sheet": {"folder": "input", "sheets": [], "column": "", "only_status": ["Found"]},
    "targets": {"tiers": []},
    "likes_per_account": [2, 3],
    "caps": {"actions_per_day": 30, "follows_per_day": 10, "actions_per_hour": 8},
    "gaps": {"between_accounts_minutes": [4, 12], "profile_view_seconds": [5, 20],
             "follow_to_like_seconds": [20, 90], "between_likes_seconds": [15, 60],
             "after_skip_seconds": [20, 60]},
    "active": {"hours": "09:00-18:00", "days": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]},
    "safety": {"cooldown_hours_on_warning": 48, "max_consecutive_errors": 3},
    "sync": {"following_refresh_hours": 20, "following_limit": 2000},
    "ui": {"allow_limit_changes": True},
    "paths": {"follow_db": "data/follow.db", "lock_file": "data/follow.lock", "stop_file": "data/follow.stop",
              "log_dir": "data/logs", "output_dir": "output",
              "live_file": "data/follow.live.json"},
}


class ConfigError(ValueError):
    pass


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _pair(raw, name: str) -> tuple[float, float]:
    if isinstance(raw, (int, float)):
        raw = [raw, raw]
    if not (isinstance(raw, (list, tuple)) and len(raw) == 2 and all(isinstance(x, (int, float)) for x in raw)):
        raise ConfigError(f"{name} must be [min, max] numbers")
    lo, hi = float(raw[0]), float(raw[1])
    if lo < 0 or hi < lo:
        raise ConfigError(f"{name} must be [min, max] with 0 <= min <= max")
    return lo, hi


def _hhmm(s: str, name: str) -> int:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", s.strip())
    if not m or int(m.group(1)) > 24 or int(m.group(2)) > 59:
        raise ConfigError(f"{name}: '{s}' is not HH:MM")
    return int(m.group(1)) * 60 + int(m.group(2))


@dataclass
class FollowSettings:
    root: Path
    raw: dict[str, Any]
    _found_cli: list[str] | None = field(default=None, repr=False, compare=False)

    # ---- paths ---------------------------------------------------------------------------------------------------
    def _path(self, key: str) -> Path:
        p = Path(self.raw["paths"][key])
        return p if p.is_absolute() else self.root / p

    @property
    def db_path(self) -> Path:
        return self._path("follow_db")

    @property
    def lock_path(self) -> Path:
        return self._path("lock_file")

    @property
    def stop_path(self) -> Path:
        return self._path("stop_file")

    @property
    def live_path(self) -> Path:
        return self._path("live_file")

    @property
    def log_dir(self) -> Path:
        return self._path("log_dir")

    @property
    def output_dir(self) -> Path:
        return self._path("output_dir")

    @property
    def input_dir(self) -> Path:
        p = Path(str(self.raw["sheet"].get("folder") or "input"))
        return p if p.is_absolute() else self.root / p

    @property
    def sheet_names(self) -> list[str]:
        return [str(x) for x in (self.raw["sheet"].get("sheets") or [])]

    @property
    def sheet_statuses(self) -> list[str]:
        return [str(x) for x in (self.raw["sheet"].get("only_status") or [])]

    @property
    def sheet_column(self) -> str:
        return str(self.raw["sheet"].get("column") or "").strip()

    # ---- values --------------------------------------------------------------------------------------------------
    @property
    def expected_username(self) -> str:
        return str(self.raw["account"].get("expected_username") or "").strip().lstrip("@").lower()

    @property
    def opencli_command(self) -> list[str]:
        """opencli.command, or for "auto" (the default) the OpenCLI installed with npm on this computer."""
        cmd = self.raw["opencli"]["command"]
        if not cmd or (isinstance(cmd, str) and cmd.strip().lower() == "auto"):
            if self._found_cli is None:
                from .opencli import find_opencli
                self._found_cli = find_opencli()
            return list(self._found_cli)
        return [str(c) for c in (cmd if isinstance(cmd, list) else [cmd])]

    @property
    def opencli_profile(self) -> str:
        return str(self.raw["opencli"].get("profile") or "")

    @property
    def opencli_timeout(self) -> float:
        return float(self.raw["opencli"].get("timeout_seconds") or 120)

    @property
    def target_tiers(self) -> list[str]:
        return [str(s) for s in (self.raw["targets"].get("tiers") or [])]

    @property
    def likes_range(self) -> tuple[int, int]:
        lo, hi = _pair(self.raw["likes_per_account"], "likes_per_account")
        return int(lo), int(hi)

    @property
    def actions_per_day(self) -> int:
        return int(self.raw["caps"]["actions_per_day"])

    @property
    def follows_per_day(self) -> int:
        return int(self.raw["caps"]["follows_per_day"])

    @property
    def actions_per_hour(self) -> int:
        return int(self.raw["caps"]["actions_per_hour"])

    def gap(self, name: str) -> tuple[float, float]:
        return _pair(self.raw["gaps"][name], f"gaps.{name}")

    @property
    def active_window(self) -> tuple[int, int]:
        """(start, end) in minutes after local midnight."""
        text = str(self.raw["active"]["hours"])
        if "-" not in text:
            raise ConfigError("active.hours must look like 09:00-18:00")
        a, b = text.split("-", 1)
        return _hhmm(a, "active.hours"), _hhmm(b, "active.hours")

    @property
    def active_days(self) -> list[int]:
        """Weekday numbers (Mon = 0)."""
        return [WEEKDAYS.index(d) for d in self._days()]

    def _days(self) -> list[str]:
        out = []
        for d in self.raw["active"]["days"] or []:
            k = str(d).strip()[:3].title()
            if k not in WEEKDAYS:
                raise ConfigError(f"active.days: '{d}' is not a weekday")
            out.append(k)
        return out

    @property
    def cooldown_hours(self) -> float:
        return float(self.raw["safety"]["cooldown_hours_on_warning"])

    @property
    def max_consecutive_errors(self) -> int:
        return int(self.raw["safety"]["max_consecutive_errors"])

    @property
    def following_refresh_hours(self) -> float:
        return float(self.raw["sync"]["following_refresh_hours"])

    @property
    def following_limit(self) -> int:
        return int(self.raw["sync"]["following_limit"])

    def validate(self) -> None:
        """Raises ConfigError on anything a run could trip over later."""
        lo, hi = self.likes_range
        per_account = 1 + hi
        if self.follows_per_day < 1:
            raise ConfigError("caps.follows_per_day must be at least 1")
        if self.actions_per_day < per_account:
            raise ConfigError(f"caps.actions_per_day must be at least {per_account} (1 follow + up to {hi} likes)")
        if self.actions_per_hour < per_account:
            raise ConfigError(f"caps.actions_per_hour must be at least {per_account} (1 follow + up to {hi} likes)")
        for g in ("between_accounts_minutes", "profile_view_seconds", "follow_to_like_seconds", "between_likes_seconds",
                  "after_skip_seconds"):
            self.gap(g)
        start, end = self.active_window
        if end <= start:
            raise ConfigError("active.hours: the end must be later than the start (overnight windows are not supported)")
        if not self._days():
            raise ConfigError("active.days: pick at least one day")
        if self.cooldown_hours < 0 or self.max_consecutive_errors < 1:
            raise ConfigError("safety values must be positive")
        cmd = self.raw["opencli"]["command"]
        if isinstance(cmd, list) and not cmd:
            raise ConfigError("opencli.command is empty (use auto)")


def _read(p: Path) -> dict:
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"{p.name} must be a mapping")
    return data


def load(root: Path | None = None, path: Path | None = None, overrides: dict | None = None) -> FollowSettings:
    """DEFAULTS < config/follow.yaml < config/follow.local.yaml < overrides. With an explicit `path` only that file
    is read (no local file), so tests never pick up this computer's settings."""
    root = Path(root or ROOT)
    cfg_path = Path(path) if path else root / "config" / "follow.yaml"
    raw = copy.deepcopy(DEFAULTS)
    files = [cfg_path] if path else [cfg_path, root / "config" / "follow.local.yaml"]
    for p in files:
        if p.exists():
            try:
                raw = _merge(raw, _read(p))
            except yaml.YAMLError as e:
                raise ConfigError(f"{p.name} is not valid YAML: {e}") from e
    s = FollowSettings(root=root, raw=_merge(raw, overrides or {}))
    s.validate()
    return s


# ---- editing from the screen (Settings page) -------------------------------------------------------------------------
LIMIT_SECTIONS = ("caps", "gaps", "likes_per_account", "active", "safety", "sync")
_LOCAL_HEADER = ("# Your own settings for this computer (written by the Settings page; you can also edit it with\n"
                 "# Notepad). Anything here overrides config/follow.yaml. Delete a line to go back to the team value.\n")


def team_raw(root: Path | None = None) -> dict:
    """The team values: DEFAULTS < config/follow.yaml (without this computer's follow.local.yaml)."""
    root = Path(root or ROOT)
    raw = copy.deepcopy(DEFAULTS)
    p = root / "config" / "follow.yaml"
    if p.exists():
        raw = _merge(raw, _read(p))
    return raw


def local_file(root: Path | None = None) -> Path:
    return Path(root or ROOT) / "config" / "follow.local.yaml"


def read_local(root: Path | None = None) -> dict:
    p = local_file(root)
    return _read(p) if p.exists() else {}


def limits_editable(root: Path | None = None) -> bool:
    """The owner can lock the limits on the Settings page with ui.allow_limit_changes: false in follow.yaml."""
    return bool((team_raw(root).get("ui") or {}).get("allow_limit_changes", True))


def _norm_value(v):
    if isinstance(v, (list, tuple)):
        return [_norm_value(x) for x in v]
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return v.strip() if isinstance(v, str) else v
    return float(v)


def _get(d: dict, path: tuple):
    for k in path:
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d


def _set(d: dict, path: tuple, value) -> None:
    for k in path[:-1]:
        if not isinstance(d.get(k), dict):
            d[k] = {}
        d = d[k]
    d[path[-1]] = value


def _drop(d: dict, path: tuple) -> None:
    parents = []
    for k in path[:-1]:
        if not isinstance(d.get(k), dict):
            return
        parents.append((d, k))
        d = d[k]
    d.pop(path[-1], None)
    for parent, k in reversed(parents):  # remove sections left empty
        if parent[k] == {}:
            parent.pop(k)


def write_local(root: Path | None, data: dict) -> None:
    p = local_file(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    body = yaml.safe_dump(data, sort_keys=False, default_flow_style=None, allow_unicode=True) if data else ""
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(_LOCAL_HEADER + "\n" + body, encoding="utf-8")
    tmp.replace(p)


def save_changes(root: Path | None, values: dict) -> "FollowSettings":
    """values: {("caps", "follows_per_day"): 12, ("likes_per_account",): [2, 3], ...}.
    A value equal to the team value is removed from follow.local.yaml (so later team changes reach this computer);
    any other value is written there. Everything is checked first: on a ConfigError nothing is written."""
    root = Path(root or ROOT)
    team = team_raw(root)
    new_local = copy.deepcopy(read_local(root))
    for path, value in values.items():
        if _norm_value(value) == _norm_value(_get(team, path)):
            _drop(new_local, path)
        else:
            _set(new_local, path, value)
    s = FollowSettings(root=root, raw=_merge(team, new_local))
    s.validate()
    write_local(root, new_local)
    return s


def reset_limits(root: Path | None = None) -> None:
    """Back to the team limits: removes every limit, wait and hours value from follow.local.yaml (the Instagram
    handle and OpenCLI settings stay)."""
    data = read_local(root)
    for k in LIMIT_SECTIONS:
        data.pop(k, None)
    write_local(root, data)


def local_overrides(root: Path | None = None) -> list[tuple[str, object, object]]:
    """[(setting path, this computer's value, team value)] for every limit that differs from the team value."""
    team, local = team_raw(root), read_local(root)
    out = []

    def walk(d, path):
        for k, v in d.items():
            if isinstance(v, dict):
                walk(v, path + (k,))
            elif path[:1] and path[0] in LIMIT_SECTIONS or (not path and k in LIMIT_SECTIONS):
                if _norm_value(v) != _norm_value(_get(team, path + (k,))):
                    out.append((".".join(path + (k,)), v, _get(team, path + (k,))))
    walk(local, ())
    return out

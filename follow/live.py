"""data/follow.live.json: what the active run is doing right now (written by the runner, read by monitor.bat and
the window). Best effort: a failed write never disturbs a run, a missing or half-written file reads as None."""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

# phases
STARTING, CHECKING, READING, PROFILE, FOLLOW, LIKE, WAITING, ENDED = (
    "starting", "checking", "reading", "profile", "follow", "like", "waiting", "ended")


def write(path: Path, **data) -> None:
    path = Path(path)
    data = {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in data.items()}
    data.setdefault("at", datetime.now().astimezone().isoformat())
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:  # e.g. the monitor is reading the file this very moment on Windows
        pass


def read(path: Path) -> dict | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    for k in ("at", "until"):
        if data.get(k):
            try:
                data[k] = datetime.fromisoformat(data[k])
            except (TypeError, ValueError):
                data[k] = None
    return data

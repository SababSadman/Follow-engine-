"""Single-run lock file: data/run.lock = JSON {pid, cmd, started, log_file}.

A live pid holding the lock -> LockHeld (the CLI exits with code 2, "another run is active").
A stale lock (dead pid) is replaced. Released on exit (context manager, atexit and SIGINT/SIGTERM).
"""
from __future__ import annotations

import atexit
import json
import os
import signal
import sys
import threading
from datetime import datetime
from pathlib import Path


class LockHeld(Exception):
    def __init__(self, info: dict):
        self.info = info
        super().__init__("another run is active")


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.restype = wintypes.HANDLE
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = wintypes.DWORD()
            if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return True
            return code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def read_lock(lock_path: Path) -> dict | None:
    """Lock info if a live process holds it, else None (missing, unreadable or stale)."""
    try:
        info = json.loads(Path(lock_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(info, dict) or not pid_alive(int(info.get("pid") or 0)):
        return None
    return info


class RunLock:
    def __init__(self, lock_path: Path, cmd: str, log_file: Path | str | None = None, on_signal=None):
        """on_signal: called by the FIRST SIGINT/SIGTERM/SIGBREAK instead of raising (a graceful stop request); a second
        signal raises KeyboardInterrupt as usual."""
        self.on_signal = on_signal
        self._signalled = False
        self.path = Path(lock_path)
        self.cmd = cmd
        self.log_file = str(log_file) if log_file else None
        self._held = False
        self._old_handlers: dict = {}

    def acquire(self) -> "RunLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        info = {"pid": os.getpid(), "cmd": self.cmd, "started": datetime.now().isoformat(timespec="seconds"),
                "log_file": self.log_file}
        for _ in range(3):
            try:
                with open(self.path, "x", encoding="utf-8") as f:
                    json.dump(info, f)
                break
            except FileExistsError:
                held = read_lock(self.path)
                if held is not None:
                    raise LockHeld(held)
                try:  # stale: replace it
                    self.path.unlink()
                except FileNotFoundError:
                    pass
        else:  # pragma: no cover - lost the race three times
            raise LockHeld(read_lock(self.path) or {})
        self._held = True
        atexit.register(self.release)
        self._install_signals()
        return self

    def release(self) -> None:
        if not self._held:
            return
        self._held = False
        try:
            info = json.loads(self.path.read_text(encoding="utf-8"))
            if info.get("pid") == os.getpid():
                self.path.unlink()
        except (OSError, ValueError):
            pass
        self._restore_signals()

    def _install_signals(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            return

        def handler(signum, frame):
            if self.on_signal is not None and not self._signalled:
                self._signalled = True
                self.on_signal()
                return
            raise KeyboardInterrupt

        for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
            sig = getattr(signal, name, None)
            if sig is None:
                continue
            try:
                self._old_handlers[sig] = signal.signal(sig, handler)
            except (ValueError, OSError):  # pragma: no cover
                pass

    def _restore_signals(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            return
        for sig, old in self._old_handlers.items():
            try:
                signal.signal(sig, old)
            except (ValueError, OSError, TypeError):  # pragma: no cover
                pass
        self._old_handlers.clear()

    def __enter__(self) -> "RunLock":
        return self.acquire()

    def __exit__(self, *exc) -> bool:
        self.release()
        return False

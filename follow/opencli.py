"""Runs OpenCLI (installed with: npm install -g @jackwener/opencli) as a subprocess and sorts every outcome into a kind.

OpenCLI prints {"ok": true, "data": ...} or {"ok": false, "error": {"code", "message", "hint"}} on stdout.
Kinds the runner acts on:
  ok         done
  blocked    Instagram pushed back (429, feedback_required, challenge, "try again later" ...) -> stop + cooldown
  auth       not logged in / login wall -> stop + cooldown
  browser    Chrome / extension / daemon not reachable -> stop (nothing was sent)
  timeout    no answer in time; the action may or may not have happened -> stop, check by hand
  not_found  profile or post does not exist
  setup      the add-on's own OpenCLI check (igfollow state) is not installed -> stop (nothing was sent)
  error      anything else

The "already following?" check is a small read-only OpenCLI plugin kept in follow/opencli_plugin/
(command: opencli igfollow state <user>). Install it once with:  python follow.py install-check
(setup-opencli.bat does this for you).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

PLUGIN_DIR = Path(__file__).resolve().parent / "opencli_plugin"
_MAIN_JS = Path("@jackwener") / "opencli" / "dist" / "src" / "main.js"
NOT_INSTALLED = ("Could not start OpenCLI ({}). Install it with setup-opencli.bat (needs Node.js), or set "
                 "opencli.command in config/follow.local.yaml.")


def _npm_root() -> Path | None:
    """`npm root -g` (only asked when OpenCLI is not in a usual place; a custom npm prefix)."""
    npm = shutil.which("npm")
    if not npm:
        return None
    try:
        out = subprocess.run([npm, "root", "-g"], capture_output=True, text=True, timeout=30,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0)
    except (OSError, subprocess.SubprocessError):
        return None
    line = (out.stdout or "").strip().splitlines()
    return Path(line[-1]) if out.returncode == 0 and line else None


def find_opencli() -> list[str]:
    """How to start the OpenCLI installed with `npm install -g @jackwener/opencli`: `node <npm>/@jackwener/opencli/
    dist/src/main.js`. Starting node directly (not the opencli.cmd wrapper) lets a timeout end OpenCLI cleanly and
    skips any other program that is also called "opencli" on PATH (such as a desktop app's shim). Falls back to the
    `opencli` on PATH, then to ["opencli"], which fails with a clear message when nothing is installed."""
    exe = shutil.which("opencli")
    node = shutil.which("node")
    if node:
        roots = []
        if os.environ.get("APPDATA"):
            roots.append(Path(os.environ["APPDATA"]) / "npm" / "node_modules")   # Windows default
        if exe:
            roots.append(Path(exe).resolve().parent / "node_modules")
        roots.append(Path(node).resolve().parent / "node_modules")
        roots.append(Path(node).resolve().parent.parent / "lib" / "node_modules")  # macOS / Linux layout
        for r in roots:
            if (r / _MAIN_JS).is_file():
                return [node, str(r / _MAIN_JS)]
        r = _npm_root()
        if r and (r / _MAIN_JS).is_file():
            return [node, str(r / _MAIN_JS)]
    return [exe] if exe else ["opencli"]


def run_process(argv: list[str], timeout: float | None = None, **kw) -> subprocess.CompletedProcess:
    """subprocess.run that, on a timeout, ends the whole process tree. (subprocess.run only ends the direct child;
    when that is a .cmd wrapper, the node process behind it keeps the output open and run() waits forever.)"""
    kw.pop("capture_output", None)
    with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, **kw) as p:
        try:
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            p.kill()
            try:
                p.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                pass
            raise subprocess.TimeoutExpired(argv, timeout) from None
        return subprocess.CompletedProcess(argv, p.returncode, out, err)

OK, BLOCKED, AUTH, BROWSER, TIMEOUT, NOT_FOUND, ERROR = "ok", "blocked", "auth", "browser", "timeout", "not_found", "error"
SETUP = "setup"
STOP_KINDS = {BLOCKED, AUTH}          # cooldown
HALT_KINDS = {BROWSER, TIMEOUT, SETUP}  # stop the run, no cooldown

_BLOCKED_RE = re.compile(
    r"\b429\b|feedback_required|challenge|checkpoint|try again later|action (was )?blocked|temporarily blocked|"
    r"rate.?limit|too many requests|wait a few minutes|we restrict|suspicious|spam", re.I)
_AUTH_RE = re.compile(r"\b401\b|log ?in|logged in|sign ?in|login wall|sessionid", re.I)
_NOT_FOUND_RE = re.compile(r"user not found|no instagram user named|not found|no visible posts|post index \d+ not found|"
                           r"page isn.t available", re.I)
_FORBIDDEN_RE = re.compile(r"\b403\b")


@dataclass
class Result:
    ok: bool
    kind: str
    data: Any = None
    code: str = ""
    message: str = ""
    hint: str = ""
    exit_code: int | None = None
    raw: str = field(default="", repr=False)

    def row(self) -> dict:
        """The first row of the data (OpenCLI returns a list of rows or one object)."""
        d = self.data
        if isinstance(d, list):
            return d[0] if d and isinstance(d[0], dict) else {}
        return d if isinstance(d, dict) else {}

    @property
    def status(self) -> str:
        return str(self.row().get("status") or "")

    def text(self) -> str:
        return (self.message + (" (" + self.hint + ")" if self.hint else "")).strip()


def classify_error(code: str, message: str, exit_code: int | None) -> str:
    code = (code or "").upper()
    msg = message or ""
    if code == "UNKNOWN_COMMAND":
        return SETUP
    if code in ("BROWSER_CONNECT", "SESSION_BUSY") or exit_code == 69:
        return BROWSER
    if code == "TIMEOUT" or exit_code == 75:
        return TIMEOUT
    if _BLOCKED_RE.search(msg):
        return BLOCKED
    if code in ("AUTH_REQUIRED", "LOGIN_WALL") or exit_code == 77 or _AUTH_RE.search(msg):
        return AUTH
    if _FORBIDDEN_RE.search(msg):
        return BLOCKED
    if code == "EMPTY_RESULT" or exit_code == 66 or _NOT_FOUND_RE.search(msg) or re.search(r"\b404\b", msg):
        return NOT_FOUND
    return ERROR


def parse_output(stdout: str, stderr: str, returncode: int | None) -> Result:
    payload = None
    for line in reversed((stdout or "").strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                payload = json.loads(line)
                break
            except ValueError:
                continue
    if payload is None:
        try:
            payload = json.loads(stdout) if stdout and stdout.strip().startswith("{") else None
        except ValueError:
            payload = None
    if not isinstance(payload, dict):
        # No readable answer (crash, node missing ...): the outcome is unknown, so it is never read as "not found".
        msg = "OpenCLI gave no readable answer: " + (stderr or stdout or "(empty)").strip()[-400:]
        return Result(False, TIMEOUT, message=msg, exit_code=returncode, raw=stdout or "")
    if payload.get("ok") is True:
        return Result(True, OK, data=payload.get("data"), exit_code=returncode, raw=stdout)
    err = payload.get("error") or {}
    code = str(err.get("code") or "")
    msg = str(err.get("message") or "unknown error")
    ec = err.get("exitCode", returncode)
    return Result(False, classify_error(code, msg, ec), code=code, message=msg, hint=str(err.get("hint") or ""),
                  exit_code=ec, raw=stdout)


class OpenCLI:
    """One method per OpenCLI command the add-on uses. `runner` is subprocess.run (tests pass a fake)."""

    def __init__(self, command: list[str], profile: str = "", timeout: float = 120,
                 runner: Callable[..., Any] | None = None):
        self.command = list(command)
        self.profile = profile
        self.timeout = timeout
        self.runner = runner or run_process

    def call(self, *args: str, timeout: float | None = None) -> Result:
        argv = self.command + (["--profile", self.profile] if self.profile else []) + [str(a) for a in args]
        kw: dict[str, Any] = {"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace",
                              "timeout": timeout or self.timeout}
        if sys.platform == "win32":
            kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = self.runner(argv, **kw)
        except subprocess.TimeoutExpired:
            return Result(False, TIMEOUT, message=f"OpenCLI did not answer within {int(timeout or self.timeout)} s")
        except FileNotFoundError as e:
            return Result(False, BROWSER, message=NOT_INSTALLED.format(e))
        except OSError as e:
            return Result(False, BROWSER, message=NOT_INSTALLED.format(e))
        return parse_output(proc.stdout, proc.stderr, proc.returncode)

    # ---- commands ------------------------------------------------------------------------------------------------
    def doctor(self) -> Result:
        return self.call("doctor")

    def whoami(self) -> Result:
        return self.call("instagram", "whoami")

    def profile_info(self, handle: str) -> Result:  # (not "profile": that name is the Chrome profile attribute)
        return self.call("instagram", "profile", handle)

    def state(self, handle: str) -> Result:
        """Opens the profile and reads (only reads) {following, requested, private, posts}. Needs the igfollow plugin."""
        return self.call("igfollow", "state", handle)

    def has_state_check(self) -> bool:
        """Is the igfollow plugin installed? (no browser needed)"""
        res = self.call("list", "igfollow", timeout=60)
        cmds = (res.data or {}).get("commands") if res.ok and isinstance(res.data, dict) else None
        return any((c or {}).get("command") == "igfollow state" for c in cmds or [])

    def install_state_check(self) -> Result:
        """opencli plugin install <follow/opencli_plugin> (links the folder into ~/.opencli/plugins/igfollow)."""
        return self.call("plugin", "install", str(PLUGIN_DIR), timeout=300)

    def follow(self, handle: str) -> Result:
        return self.call("instagram", "follow", handle)

    def like(self, handle: str, index: int) -> Result:
        return self.call("instagram", "like", handle, "--index", str(index))

    def following(self, handle: str, limit: int) -> Result:
        return self.call("instagram", "following", handle, "--limit", str(limit), timeout=max(self.timeout, 600))


def doctor_ok(res: Result) -> tuple[bool, str]:
    """Is the Chrome extension connected? (ok, explanation)"""
    if not res.ok:
        return False, res.text() or "OpenCLI doctor failed"
    d = res.data if isinstance(res.data, dict) else {}
    conn = d.get("connectivity") or {}
    if d.get("extensionConnected") and conn.get("ok", True):
        return True, "Chrome extension connected"
    issues = d.get("issues") or []
    return False, (issues[0] if issues else conn.get("error") or "Chrome extension not connected").splitlines()[0]

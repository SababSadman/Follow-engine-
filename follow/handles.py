"""Instagram handle from a profile link or a bare handle. (Same rules as the Discovery Engine's link reader.)"""
from __future__ import annotations

import re
from urllib.parse import urlparse

IG_HOSTS = ("instagram.com", "instagr.am")
_REJECT = {"p", "reel", "reels", "tv", "explore", "accounts", "stories", "direct", "about", "legal", "developer",
           "share", "s", "web"}
_HANDLE_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
# Words that show up in status columns ("Found", "Yes" ...) and must never be read as a handle.
_NOT_HANDLES = {"found", "notfound", "yes", "no", "none", "null", "nan", "na", "n.a", "tbd", "todo", "unknown",
                "pending", "done", "skip", "skipped", "candidate", "review", "needsreview", "notchecked", "true",
                "false", "instagram", "handle", "username"}


def from_url(text: str) -> str | None:
    """'https://www.instagram.com/Beta_Co/?hl=en' -> 'beta_co'. None if it is not an Instagram profile link."""
    s = (text or "").strip()
    if not s:
        return None
    if s.startswith("//"):
        s = "https:" + s
    elif not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", s):
        s = "https://" + s
    try:
        p = urlparse(s)
        host = (p.hostname or "").lower().rstrip(".")
    except ValueError:
        return None
    if p.scheme.lower() not in ("http", "https") or not any(host == h or host.endswith("." + h) for h in IG_HOSTS):
        return None
    segs = [x for x in p.path.split("/") if x]
    if segs and segs[0].lower() == "_u" and len(segs) > 1:  # deep link /_u/<handle>
        segs = segs[1:]
    if not segs:
        return None
    first = segs[0].lower()
    if first in _REJECT or not _HANDLE_RE.match(segs[0]) or set(first) <= {"."}:
        return None
    return first


def from_text(text: str) -> str | None:
    """'@Beta_Co' or 'beta_co' -> 'beta_co'. None for anything that is not a plain handle."""
    s = (text or "").strip().lstrip("@").strip()
    if not _HANDLE_RE.match(s) or set(s) <= {"."} or s.lower() in _NOT_HANDLES or s.replace(".", "").isdigit():
        return None
    return s.lower()


def parse(value) -> str | None:
    """A cell -> handle: a profile link anywhere in the text, else a bare handle."""
    if value is None:
        return None
    s = str(value).strip()
    if not s or s.lower() == "nan":
        return None
    m = re.search(r"(?:https?://)?(?:[a-z0-9-]+\.)*(?:instagram\.com|instagr\.am)/[^\s,;\"'<>]*", s, re.I)
    if m:
        return from_url(m.group(0))
    return from_text(s)


def is_link(value) -> bool:
    return bool(value) and bool(re.search(r"instagram\.com/|instagr\.am/", str(value), re.I))

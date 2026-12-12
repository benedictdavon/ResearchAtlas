"""What a path string means, independent of the host (docs/transcript-formats.md, "Path flavors"; D37).

Transcripts and configs hold paths from several machines: POSIX paths, Windows drive paths and UNC shares. Each is
interpreted by its own rules (`posixpath` or `ntpath`), never by the host's `os.path`, and nothing here touches the
filesystem. A Windows path and a Linux path never compare equal, even when one machine mounts the other; there is
no automatic mapping.

- display form: POSIX paths as `posixpath.normpath` gives them; Windows paths as `C:/Dir/file` (drive letter upper
  case, forward slashes, components as first observed); UNC paths as `//server/share/dir`.
- comparison key: POSIX is case-sensitive; Windows and UNC compare components case-insensitively (the default on
  Windows; a case-sensitive Windows directory could in principle hold two names that this merges).
- membership is component-bounded: `C:/lab` contains `C:/lab/x`, not `C:/laboratory`.
- relative, drive-relative (`C:x`), root-relative (`\\x`), device (`\\\\?\\`, `\\\\.\\`) and empty paths are rejected.
- a `//server/share/...` path is read as UNC; it can only match a configured UNC root.
"""

import ntpath
import posixpath
import re
from urllib.parse import unquote, urlsplit

POSIX, WINDOWS, UNC = "posix", "windows", "unc"
DRIVE_RE = re.compile(r"[A-Za-z]:[\\/]")
UNC_RE = re.compile(r"(?:\\\\|//)([^\\/\s?*\"<>|]+)[\\/]+([^\\/\s?*\"<>|]+)(?:[\\/]|$)")
DEVICE_RE = re.compile(r"[\\/]{2}[?.][\\/]")


def flavor(p):
    """POSIX, WINDOWS, UNC, or None for anything that is not an absolute path of a known flavor."""
    if not isinstance(p, str) or not p or "\0" in p:
        return None
    if DEVICE_RE.match(p):
        return None
    if DRIVE_RE.match(p):
        return WINDOWS
    if (p.startswith("\\\\") or (p.startswith("//") and not p.startswith("///"))) and UNC_RE.match(p):
        return UNC
    if p.startswith("/"):
        return POSIX
    return None


def normalize(p):
    """Display form of an absolute path, or None (see the module docstring)."""
    f = flavor(p)
    if f == POSIX:
        return posixpath.normpath(p)
    if f == WINDOWS:
        n = ntpath.normpath(p).replace("\\", "/")
        return n[0].upper() + n[1:]
    if f == UNC:
        return ntpath.normpath(p.replace("/", "\\")).replace("\\", "/")
    return None


def key(p):
    """Comparison key: ("posix", path) or ("win", casefolded path); None for an unusable path."""
    n = normalize(p)
    if n is None:
        return None
    return ("posix", n) if flavor(p) == POSIX else ("win", n.casefold())


def key_under(k, root_key):
    """True when key k equals root_key or lies below it, on component boundaries."""
    if k is None or root_key is None or k[0] != root_key[0]:
        return False
    return k[1] == root_key[1] or k[1].startswith(root_key[1].rstrip("/") + "/")


def under(path, roots):
    """True if path equals or lies under one of the roots, compared by key (lexical, no filesystem access)."""
    k = key(path)
    return k is not None and any(key_under(k, key(r)) for r in roots)


def best_root(path, roots):
    """The longest configured root containing path, in display form (POSIX roots as configured minus a trailing
    slash, as before D37); None if there is none."""
    k = key(path)
    best = None
    for root in roots:
        rk = key(root)
        if key_under(k, rk) and (best is None or len(rk[1]) > len(best[0][1])):
            best = (rk, root)
    if best is None:
        return None
    root = best[1]
    return (root.rstrip("/") or "/") if flavor(root) == POSIX else normalize(root)


def bucket(path):
    """Timeout bucket for verification: /mnt/<name> or the first directory (POSIX), the drive (`C:`), or the
    server and share (`//server/share`, lower case)."""
    f = flavor(path)
    if f == WINDOWS:
        return path[0].upper() + ":"
    if f == UNC:
        m = UNC_RE.match(path)
        return f"//{m.group(1)}/{m.group(2)}".casefold()
    parts = path.split("/")  # ['', 'mnt', 'nas_data', ...]
    if len(parts) > 2 and parts[1] == "mnt":
        return "/".join(parts[:3])
    return "/" + parts[1] if len(parts) > 1 else "/"


def from_uri(uri):
    """Path of a `file:` URI, percent-decoded exactly once: `file:///C:/a%20b` -> `C:/a b`, `file:///c%3A/x` ->
    `C:/x`, `file://server/share/x` -> `//server/share/x` (the authority is kept), `file:///mnt/x` -> `/mnt/x`.
    None for other schemes or unusable paths."""
    try:
        parts = urlsplit(uri)
    except ValueError:
        return None
    if parts.scheme.lower() != "file":
        return None
    path = unquote(parts.path)
    host = parts.netloc
    if host and host.lower() != "localhost":
        return normalize("//" + host + path) if flavor("//" + host + path) == UNC else None
    if re.match(r"/[A-Za-z]:(?:[\\/]|$)", path):
        path = path[1:] + ("/" if len(path) == 3 else "")
    return normalize(path)


def host_flavors(platform):
    """Path flavors a host can verify directly: Windows drives and shares on Windows, POSIX paths elsewhere."""
    return (WINDOWS, UNC) if platform == "win32" else (POSIX,)

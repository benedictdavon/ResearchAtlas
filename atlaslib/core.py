"""Shared helpers: config, JSONL I/O, path harvesting regexes, and the condensed-writer state."""

import io
import json
import os
import posixpath
import re
import tomllib
from datetime import UTC, datetime
from pathlib import Path

from atlaslib import path_text, transcript_io

SOURCE_DIR = Path(__file__).resolve().parent.parent
HOME_ENV = "RESEARCHATLAS_HOME"


class ConfigError(Exception):
    """The configuration file is missing or invalid."""


def default_home():
    """Atlas home: $RESEARCHATLAS_HOME, else the source checkout atlaslib runs from, else ~/.researchatlas."""
    env = os.environ.get(HOME_ENV)
    if env:
        return Path(env).expanduser().resolve()
    if (SOURCE_DIR / "pyproject.toml").is_file() and (SOURCE_DIR / "atlas.py").is_file():
        return SOURCE_DIR
    return Path.home() / ".researchatlas"


def _expand(value):
    return os.path.expanduser(value) if isinstance(value, str) else value


def _expand_paths(cfg):
    """Expand a leading ~ in every configured path (sources, project roots, path roots, abbreviations)."""
    src = cfg.setdefault("sources", {})
    for key, value in list(src.items()):
        src[key] = [_expand(v) for v in value] if isinstance(value, list) else _expand(value)
    cop = src.get("copilot")
    if isinstance(cop, dict):
        for key in ("chat_storage", "agent_state", "vscode_storage"):
            cop[key] = _expand(cop.get(key))
        cop["chat_dirs"] = [{k: _expand(v) for k, v in d.items()} for d in cop.get("chat_dirs") or []]
        cop["workspace_cwd"] = {k: _expand(v) for k, v in (cop.get("workspace_cwd") or {}).items()}
    proj = cfg["project"]
    if not isinstance(proj.get("include_mentions", True), bool):
        raise ConfigError("project.include_mentions must be true or false")
    for key in ("roots", "cwd_also", "exclude_cwd"):
        if key in proj:
            proj[key] = [_expand(v) for v in proj[key]]
    cfg["paths"]["roots"] = [_expand(v) for v in cfg["paths"]["roots"]]
    abbrev = cfg.setdefault("knowledge", {}).get("abbreviations", {})
    cfg["knowledge"]["abbreviations"] = {k: _expand(v) for k, v in abbrev.items()}


def load_config(path=None):
    """Load config.toml. Relative work/knowledge/ledger/mirror paths resolve against the config file's folder."""
    path = Path(path).expanduser() if path else default_home() / "config.toml"
    if not path.is_file():
        raise ConfigError(f"no config file at {path}. Create one with `researchatlas init`, or pass --config.")
    with open(path, "rb") as fh:
        try:
            cfg = tomllib.load(fh)
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"{path}: {exc}") from None
    for section in ("project", "paths", "limits"):
        if section not in cfg:
            raise ConfigError(f"{path}: missing [{section}] section")
    home = path.resolve().parent
    cfg["home"] = home
    _expand_paths(cfg)
    proj = cfg["project"]
    proj["work_dir"] = home / proj["work_dir"]
    proj["knowledge_dir"] = home / proj["knowledge_dir"]
    # Review ledger (D25): committed next to knowledge/, unless configured elsewhere.
    proj["review_ledger"] = (
        home / proj["review_ledger"]
        if proj.get("review_ledger")
        else proj["knowledge_dir"].parent / "reviewed_sessions.jsonl"
    )
    cop = cfg["sources"].get("copilot")
    if isinstance(cop, dict) and cop.get("chat_storage"):
        cop["chat_storage"] = str(home / cop["chat_storage"])
    return cfg


def work_paths(cfg):
    """Locations of the generated intermediates (docs/architecture.md, Data files)."""
    w = cfg["project"]["work_dir"]
    return {
        "work": w,
        "sessions_dir": w / "sessions",
        "sessions_index": w / "sessions.jsonl",
        "pathhits_dir": w / "pathhits",
        "paths": w / "paths.jsonl",
    }


def read_jsonl(path):
    """Yield parsed records; skip blank or malformed lines (live files may end mid-line)."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def write_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def strip_nul_padding(line):
    """Remove NUL bytes that precede a record (D52). An interrupted write can leave a zero-filled block in front of
    the next complete record. Returns (line, padded). Only leading NULs are removed: a line that is all NULs, or
    whose remainder is not a complete record, still counts as malformed."""
    nul = b"\x00" if isinstance(line, bytes) else "\x00"
    if not line.startswith(nul):
        return line, False
    return line.lstrip(nul), True


def walk_jsonl(path, state=None):
    """Yield (line_no, record) for each parseable line; skip malformed or partial lines. A complete record behind
    leading NUL padding is recovered and counted as `nul_padded` (D52). Compressed files are decoded, and their
    decompressed size is recorded as `content_size` (D53)."""
    raw = transcript_io.open_transcript(path)
    with io.TextIOWrapper(raw, encoding="utf-8", errors="replace") as fh:
        for n, line in enumerate(fh, 1):
            complete = line.endswith("\n")
            line, padded = strip_nul_padding(line.strip())
            line = line.strip()
            if not line and not padded:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                if state is not None:
                    key = "bad_records" if complete else "partial_tail"
                    state[key] = state.get(key, 0) + 1
                continue
            if padded and state is not None:
                state["nul_padded"] = state.get("nul_padded", 0) + 1
            yield n, record
        if state is not None and transcript_io.is_compressed(path):
            state["content_size"] = raw.raw.total


def read_json(path):
    """Small JSON file (e.g. a subagent .meta.json); {} if missing or malformed."""
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {}


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(s):
    """ISO-8601 UTC string (any fraction) to aware datetime, or None."""
    if not isinstance(s, str) or len(s) < 19:
        return None
    try:
        return datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=UTC)
    except ValueError:
        return None


def collapse_ws(text):
    return " ".join(str(text).split())


MD_HEADING_RE = re.compile(r"^#{1,6}\s+(.*)$", re.M)
BLANK_RUN_RE = re.compile(r"\n\s*\n(\s*\n)+")


def tidy_body(text):
    """Demote markdown headings inside message text to bold (only '### <ts> <label>' lines are
    section headings in condensed files) and collapse runs of blank lines."""
    return BLANK_RUN_RE.sub("\n\n", MD_HEADING_RE.sub(r"**\1**", text))


def truncate(text, limit):
    """Cut text to limit chars and mark the cut (docs/configuration.md, [limits])."""
    if limit is None or len(text) <= limit:
        return text
    return text[:limit] + f" …[truncated {len(text) - limit} chars]"


# Path body stops at whitespace, quotes, backticks, <>|,;{}[]*?$ (docs/transcript-formats.md D17), plus ':' and '\'
# (grep "file:line:" suffixes and JSON/JS escapes otherwise glue onto the path).
PATH_STOP = "\\s\"'`<>|,;:{}\\[\\]*?$\\\\"
# Parentheses are not stops: names like "1x1(iw612)" and "tier1a_feat_PCA_(10D).png" occur. A "(...)" group is
# taken whole (PATH_GROUP), so a ")" with no "(" inside the path (prose, "func(path, x)") still ends it.
PATH_GROUP = r"\([^" + PATH_STOP + r"()]*\)"
# Recording folders are named "YYYY-MM-DD HH:MM:SS" (e.g. exports/.../files/2026-08-13 05:37:04),
# or "YYYY-MM-DD HH_MM_SS", so a " HH:MM:SS" / " HH_MM_SS" right after a date stays part of the path despite the
# space and colons.
# A path may also start right after a literal backslash + n/t/r (doubly escaped tool output: "notice.xlsx\n/mnt/...").
PATH_RE_TMPL = (
    r"(?:(?<=file://)|(?<![\w./-])|(?<=\\[ntr]))(?:{root})(?=/|[^\w.\-]|$)"
    r"(?:[^" + PATH_STOP + r"()]|" + PATH_GROUP + r"|(?<=\d-\d\d) \d\d[:_]\d\d[:_]\d\d)*"
)
# Kind guess by extension (docs/cli.md, paths). Anything else: "dir" if verified as a
# directory, else "other".
PATH_KINDS = [
    ("data", ".npy .npz .h5 .hdf5 .mat .csv .dat .pkl .pickle .parquet .feather .bin .json .txt .wav"),
    ("notebook", ".ipynb"),
    ("code", ".py .sh .cc .h .cpp"),
    ("doc", ".md .pdf .html"),
    ("config", ".yaml .yml .toml .ini"),
    ("figure", ".png .jpg .jpeg .svg"),
    ("model", ".onnx .tflite .pt .pth .ckpt"),
]
_KIND_BY_EXT = {ext: kind for kind, exts in PATH_KINDS for ext in exts.split()}


def _posix_regex(roots):
    alts = "|".join(re.escape(r.rstrip("/")) for r in sorted(roots, key=len, reverse=True))
    return re.compile(PATH_RE_TMPL.replace("{root}", "(?:" + alts + ")"))


# Windows and UNC paths (D37). A separator is a run of `\` and `/` (one slash, or backslashes escaped once or more);
# nothing else in an escape is a separator. Unquoted names stop at whitespace and at the POSIX stop characters (a ':'
# after the drive is never part of a Windows name, so "file.py:12:" suffixes end the path). A path in double or single
# quotes runs to the matching quote, so names with spaces survive and the next shell argument is never taken.
# Every repetition is a maximal separator run followed by at least one name character, so a run of backslashes can be
# split only one way: matching stays linear even when a quote never closes (a backtracking blow-up was found in review).
WIN_SEP = r"[\\/]+"
WIN_STOP = "\\s\"'`<>|,;:{}\\[\\]*?$\\\\/"
WIN_NAME = r"(?:[^" + WIN_STOP + r"()]|\([^" + WIN_STOP + r"()]*\))"
WIN_START = r"(?:(?<![\w.\-/\\:])|(?<=\\[ntr]))"
FILE_URI_RE = re.compile(r"file://[^\s\"'`<>|]+")


def _win_root_pattern(root):
    """Regex for one Windows or UNC root as it may be spelled in text: either slash, JSON-escaped backslashes, any
    letter case."""
    disp = path_text.normalize(root).rstrip("/")
    if path_text.flavor(root) == path_text.UNC:
        head, comps = r"[\\/]{2,}", disp[2:].split("/")
        body = WIN_SEP.join(re.escape(c) for c in comps)
        return "(?i:" + head + body + ")"
    comps = [c for c in disp.split("/")[1:] if c]
    return "(?i:" + re.escape(disp[:2]) + "".join(WIN_SEP + re.escape(c) for c in comps) + ")"


class _Hit:
    """Match-like result of PathPattern (only group(0) is used)."""

    def __init__(self, text):
        self.text = text

    def group(self, n=0):
        return self.text


class PathPattern:
    """Path matcher for configs with Windows or UNC roots (D37): the legacy regex for the POSIX roots, a Windows
    grammar for the others, and decoded `file:` URIs that fall under a Windows or UNC root. Offers the two methods
    callers use on a compiled regex: finditer() and search()."""

    def __init__(self, roots):
        posix = [r for r in roots if path_text.flavor(r) == path_text.POSIX]
        win = [r for r in roots if path_text.flavor(r) in (path_text.WINDOWS, path_text.UNC)]
        self.posix = _posix_regex(posix) if posix else None
        self.win_keys = [path_text.key(r) for r in win]
        alts = "|".join(_win_root_pattern(r) for r in sorted(win, key=len, reverse=True))
        root = "(?:" + alts + ")"
        tail = r"(?=[\\/]|[^\w.\-]|$)"
        quoted = [
            r"(?<=" + q + r")" + root + r"(?:" + WIN_SEP + r"[^" + q + r"\r\n<>|*?:\\/]+)*" + r"[\\/]*(?=" + q + r")"
            for q in ('"', "'")
        ]
        unquoted = WIN_START + root + tail + r"(?:" + WIN_SEP + WIN_NAME + r"+)*" + r"[\\/]*"
        self.win = re.compile("|".join(quoted + [unquoted]))

    def finditer(self, text):
        if self.posix is not None:
            yield from self.posix.finditer(text)
        yield from self.win.finditer(text)
        if "file:" in text:
            for m in FILE_URI_RE.finditer(text):
                p = path_text.from_uri(m.group(0).rstrip(".,;:)'\""))
                if p and path_text.flavor(p) != path_text.POSIX and path_text.under(p, self.win_roots()):
                    yield _Hit(p)

    def win_roots(self):
        return [k[1] for k in self.win_keys]

    def search(self, text):
        return next(iter(self.finditer(text)), None)


NEVER_RE = re.compile(r"(?!)")


def path_regex(roots):
    """Matcher for absolute paths under any of the roots (D17). With POSIX roots only it is the compiled legacy regex,
    unchanged; with a Windows or UNC root it is a PathPattern (D37). No roots match nothing."""
    usable = [r for r in roots if path_text.flavor(r)]
    if not usable:
        return NEVER_RE
    if all(path_text.flavor(r) == path_text.POSIX for r in usable):
        return _posix_regex(usable)
    return PathPattern(usable)


# grep -n context lines glue "-<line>-<text>" onto a file name, e.g. ".../loader.py-52-#". The part before the
# suffix is cut only if it ends in a known extension (_KIND_BY_EXT), so
# ".../test_d4f.cpython-310-pytest-9.1.1.pyc" stays whole.
GREP_CONTEXT_RE = re.compile(r"^(.*?\.[A-Za-z0-9]{1,8})-\d+-.*$")


def clean_path(raw):
    """Strip trailing punctuation, normalize by the path's own flavor (D37); None if empty or over 400 chars.

    POSIX text is normalized with posixpath on every host (it used to go through the host's os.path, which turned
    `/mnt/x` into `\\mnt\\x` on Windows). Windows and UNC text gets its display form (`C:/dir/file`)."""
    p = raw
    m = GREP_CONTEXT_RE.match(raw)
    if m and m.group(1)[m.group(1).rfind(".") :].lower() in _KIND_BY_EXT:
        p = m.group(1)
    if path_text.flavor(p) in (path_text.WINDOWS, path_text.UNC):
        p = p.rstrip(".:'\\/")
        if re.fullmatch(r"[A-Za-z]:", p):
            p += "/"
        if not p or len(p) > 400:
            return None
        return path_text.normalize(p)
    p = p.rstrip(".:'/")
    if not p or len(p) > 400:
        return None
    return posixpath.normpath(p)


def scan_paths(text, rx, hits):
    """Count root-prefixed absolute paths in text into hits (dict path -> count)."""
    if not isinstance(text, str) or not text:
        return
    for m in rx.finditer(text):
        p = clean_path(m.group(0))
        if p:
            hits[p] = hits.get(p, 0) + 1


def scan_obj(obj, rx, hits):
    """Scan every string in a JSON-like object (keys and values)."""
    if isinstance(obj, str):
        scan_paths(obj, rx, hits)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            scan_paths(k, rx, hits)
            scan_obj(v, rx, hits)
    elif isinstance(obj, list):
        for v in obj:
            scan_obj(v, rx, hits)


def id_matches(value, prefixes):
    """True if a session id starts with one of the configured prefixes, in any letter case."""
    return bool(value) and any(value.lower().startswith(p.lower()) for p in prefixes)


def under(path, prefixes):
    """True if path equals or lies under one of the prefixes, by flavor-aware comparison keys on component
    boundaries (D37). Relative or malformed paths are never under anything; POSIX keeps exact-case comparison."""
    return bool(path) and path_text.under(path, prefixes)


class ProjectMatcher:
    """A lexical root prefix alone cannot select an entire transcript (D39)."""

    def __init__(self, roots):
        self.roots = roots
        self.pattern = path_regex(roots)

    def search(self, text):
        # Decode file URIs once. A raw prefix in an encoded ../ path must not count.
        if "file://" in text:
            if any(
                under(path_text.from_uri(m.group().rstrip(".,;:)'\"")), self.roots) for m in FILE_URI_RE.finditer(text)
            ):
                return True
            text = FILE_URI_RE.sub(" ", text)
        return any(under(m.group(0), self.roots) for m in self.pattern.finditer(text))


def new_state(rx, rx_proj, body_path, lim):
    """Per-session parse state: streams condensed body to body_path, collects hits and flags."""
    return {
        "rx": rx,
        "rx_proj": rx_proj,
        "lim": lim,
        "fh": open(body_path, "w", encoding="utf-8", newline="\n"),
        "hits": {},
        "n_text": 0,
        "n_user": 0,
        "wrote": False,
        "open_agent": False,
        "first_user": None,
        "start": None,
        "end": None,
        "last_ts": None,
        "agent_texts": [],
        "mention": False,
        "title": None,
        "cli": None,
        "cwd": None,
        # T3 context handoffs (sources/handoff.py, D35): counts and up to 3 bounded notes for the session index.
        "t3": {"inline": 0, "replayed": 0, "ambiguous": 0, "unattributed": 0, "notes": []},
        "replay_seq": None,  # Codex native injection: historical items still expected after a context item
    }


def note_ts(st, ts):
    """Track session start/end and the last seen timestamp."""
    if ts is None:
        return
    st["start"] = ts if st["start"] is None or ts < st["start"] else st["start"]
    st["end"] = ts if st["end"] is None or ts > st["end"] else st["end"]
    st["last_ts"] = ts


USER_VIA_T3 = "USER (via T3)"  # typed in T3 Code; Claude Code itself records no human origin for it (D55)
USER_LABELS = ("USER", USER_VIA_T3)


def heading(st, label, ts, text, limit, counts=True, scan=True):
    """Write one '### <ts> <label>' section with truncated text. Scans full text for paths unless scan=False
    (an unverified lead must not add path hits or select the session by mention)."""
    text = (text or "").strip()
    if not text:
        return
    ts = ts or st["last_ts"]
    if scan:
        scan_paths(text, st["rx"], st["hits"])
        if st["rx_proj"].search(text):
            st["mention"] = True
    if st["wrote"]:
        st["fh"].write("\n")
    stamp = ts.strftime("%Y-%m-%d %H:%M") if ts else "----"
    st["fh"].write(f"### {stamp} {label}\n{tidy_body(truncate(text, limit))}\n")
    st["wrote"] = True
    st["open_agent"] = label.startswith("AGENT")
    if counts:
        st["n_text"] += 1
    if label in (*USER_LABELS, "TASK (from parent)"):
        st["n_user"] += 1
        if st["first_user"] is None:
            st["first_user"] = text


def bullet(st, ts, line):
    """Append one tool-call bullet under the current AGENT section (opens one if needed)."""
    if not line:
        return
    ts = ts or st["last_ts"]
    if st["rx_proj"].search(line):
        st["mention"] = True
    if not st["open_agent"]:
        if st["wrote"]:
            st["fh"].write("\n")
        stamp = ts.strftime("%Y-%m-%d %H:%M") if ts else "----"
        st["fh"].write(f"### {stamp} AGENT\n")
        st["open_agent"] = True
        st["wrote"] = True
    st["fh"].write(f"- {line}\n")


def cmd_line(cmd, workdir, lim):
    """Format one shell command bullet body: `$ cmd` (in workdir)."""
    cmd = truncate(collapse_ws(cmd), lim["tool_input"])
    return f"`$ {cmd}`" + (f" (in {workdir})" if workdir else "")

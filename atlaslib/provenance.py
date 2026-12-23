"""What is known about the session behind a finding: indexed, stale, no longer indexed, or excluded (D61).

A findings file outlives the session index on purpose. Provider logs are deleted after a while, and the finding stays a
legitimate record. An excluded session is different: nothing from it may be shown. The index alone cannot tell the two
apart, so `extract` keeps the few fields that the exclusion rules need for sessions that are not indexed (any more).
When that record or the index is missing or damaged, an active rule hides what it cannot judge.
"""

import json
import re

from atlaslib.core import id_matches, under, work_paths

DEPARTED = "departed.jsonl"  # generated, in the work folder
FIELDS = ("source", "id", "short_id", "cwd", "parent_id", "owner_session_id")
RELATIVES = ("parent_id", "owner_session_id")
CITED_RE = re.compile(r"\b(codex|claude|copilot|antigravity):\s?([\w.-]+)", re.I)
NAMED_RE = re.compile(r"\b(codex|claude|copilot|antigravity):\s?([0-9a-f]{8}[\w.-]*)", re.I)  # also outside brackets
FILE_RE = re.compile(r"(codex|claude|copilot|antigravity)_(.+?)(?:_\d+)?\.md", re.I)


def read_rows(path):
    """(rows, complete). Not complete: the file is missing, or a line is damaged or not a session row."""
    if not path.is_file():
        return [], False
    rows, complete = [], True
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line) if line.strip() else None
        except ValueError:
            row = {}
        if row is None:
            continue
        if isinstance(row, dict) and row.get("id") and row.get("source") and all(_text(row.get(f)) for f in FIELDS):
            rows.append(row)
        else:
            complete = False
    return rows, complete


def _text(value):
    return value is None or isinstance(value, str)


def read_index(wp):
    """(rows, sound) of the session index. It is not sound when generated files show that rows are gone."""
    rows, sound = read_rows(wp["sessions_index"])
    known = {f"{r['source']}_{r.get('short_id')}.json" for r in rows}
    if any(p.name not in known for p in wp["pathhits_dir"].glob("*.json")):
        sound = False
    if not rows and wp["paths"].is_file() and wp["paths"].stat().st_size:
        sound = False
    return rows, sound


def evidence_damaged(wp):
    """Whether records of sessions existed and are no longer complete. An atlas of an earlier version is not damaged:
    it never had a DEPARTED file."""
    departed = wp["work"] / DEPARTED
    if departed.is_file() and not (read_rows(departed)[1] and wp["sessions_index"].is_file()):
        return True
    return wp["sessions_index"].is_file() and not read_index(wp)[1]


def kept_text(knowledge):
    """(file, it is named after one session) for everything written from sessions: findings, pages, handovers, facts."""
    for folder, pattern, by_session in (
        (knowledge.parent / "findings", "*.md", True),
        (knowledge, "*.md", False),
        (knowledge / "handovers", "*.md", False),
        (knowledge, "temporal-facts.jsonl", False),
    ):
        for path in sorted(folder.glob(pattern)) if folder.is_dir() else []:
            yield path, by_session


def cited_on(line):
    """{(source, id)} of the sessions that one line names: in brackets, or anywhere when it is plainly a session id."""
    found = [m for part in re.findall(r"\[([^\]\n]*)\]", line) for m in CITED_RE.finditer(part)]
    return {(m.group(1).lower(), m.group(2).lower().rstrip(".-")) for m in (*found, *NAMED_RE.finditer(line))}


def cited_sessions(knowledge):
    """{(source, id as written)} of every session that kept text names."""
    out = set()
    for path, by_session in kept_text(knowledge):
        if by_session and (m := FILE_RE.fullmatch(path.name)):
            out.add((m.group(1).lower(), m.group(2).lower()))
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            out |= cited_on(line)
    return out


def names(row, source, sid):
    """Whether an id as written can mean this session: often shortened, or with something added, as in a file name."""
    short = (row.get("short_id") or "").lower()
    return row["source"] == source and (row["id"].lower().startswith(sid) or (len(short) > 7 and sid.startswith(short)))


def departed_rows(previous, known, candidates, index, cited, damaged=False):
    """Rows for DEPARTED. `previous`: rows of the last index. `known`: the last DEPARTED rows. `index`: the new index.

    basis "indexed": the session was in the index once. Kept for good, so that a rule added after its transcript was
        deleted still applies.
    basis "excluded": never indexed, but kept text cites it, or it is an ancestor of a session that is indexed or kept.
    basis "ancestor": the same for an ancestor that nothing excludes yet: a later rule may name only the ancestor.
    basis "not found": kept text cites it and no transcript is known. Looked for again by every `extract`.
    basis "lost": the same, but records were `damaged`, so it may well be an excluded session.
    All but the first go when nothing needs them. Other sessions, as of unrelated projects, leave no trace."""
    indexed = {(r["source"], r["id"]) for r in index}
    rows = {(r["source"], r["id"]): r for r in known if r.get("basis", "indexed") == "indexed"}
    rows |= {(r["source"], r["id"]): {**r, "basis": "indexed"} for r in previous}
    pool = {(r["source"], r["id"]): r for r in known if r.get("basis") in ("excluded", "ancestor")}
    for c in candidates:
        if c["key"] in rows:  # the transcript knows best where the session ran
            rows[c["key"]] |= {k: c[k] for k in FIELDS if c.get(k)}
        pool[c["key"]] = {**c, "short_id": c["short"], "basis": "excluded" if c["excluded"] else "ancestor"}
    for key, r in pool.items():
        if key not in rows and r["basis"] == "excluded" and any(names(r, *c) for c in cited):
            rows[key] = r
    wanted = [*rows.values(), *index]
    while wanted:  # parents of parents
        r = wanted.pop()
        for key in ((r["source"], r.get(k)) for k in RELATIVES):
            if key in pool and key not in rows and key not in indexed:
                rows[key] = pool[key]
                wanted.append(pool[key])
    earlier = {(r["source"], r["id"]): r["basis"] for r in known if r.get("basis") in ("not found", "lost")}
    have = [*rows.values(), *index]
    for source, sid in cited:
        if not any(names(r, source, sid) for r in have):
            basis = earlier.get((source, sid)) or ("lost" if damaged else "not found")
            rows[source, sid] = {"source": source, "id": sid, "short_id": sid, "basis": basis}
    kept = [
        {**{f: r.get(f) for f in FIELDS}, "basis": r.get("basis", "indexed")}
        for key, r in rows.items()
        if key not in indexed
    ]
    return sorted(kept, key=lambda r: (r["source"], r["id"]))


def excluded_sessions(rows, project):
    """{(source, id)} that the current rules exclude: by id prefix, by folder, and all their subagents and forks."""
    prefixes, folders = project.get("exclude_ids") or (), project.get("exclude_cwd") or []

    def named(r):
        return any(id_matches(r.get(k), prefixes) for k in ("id", *RELATIVES))

    out = {(r["source"], r["id"]) for r in rows if named(r) or under(r.get("cwd"), folders)}
    changed = True
    while changed:
        more = {(r["source"], r["id"]) for r in rows if any((r["source"], r.get(k)) in out for k in RELATIVES)} - out
        out |= more
        changed = bool(more)
    return out


class Sources:
    """The state of cited sessions under the configuration as it is now, not as it was at the last `extract`."""

    def __init__(self, cfg):
        wp, project = work_paths(cfg), cfg["project"]
        self.index, index_ok = read_index(wp)
        departed, _ = read_rows(wp["work"] / DEPARTED)  # a damaged row leaves its session "unknown"
        self.rows = self.index + departed
        self.excluded = excluded_sessions(self.rows, project)
        self.prefixes = [x.lower() for x in project.get("exclude_ids") or []]
        rules = bool(self.prefixes or project.get("exclude_cwd"))
        # Without a sound index nobody can tell which condensed files and paths come from an excluded session.
        self.blind = rules and not index_ok
        # A cited session without any record may be an excluded one. Without rules there is nothing to hide.
        self.sure = not rules
        self.indexed = {(r["source"], r["id"]) for r in self.index}
        self.newly_excluded = self.excluded & self.indexed  # the rules changed after the last `extract`
        self.cache = {}

    def state(self, source, sid):
        """None (indexed), "stale", "gone" (no longer indexed), "excluded" or "unknown" (no record yet)."""
        key = (source.lower(), sid.lower())
        if key not in self.cache:
            self.cache[key] = self._state(*key)
        return self.cache[key]

    def _state(self, source, sid):
        # A short id is the start of the full one, so a rule may be longer than the id that a finding cites.
        if any(sid.startswith(x) or x.startswith(sid) for x in self.prefixes):
            return "excluded"
        hits = [r for r in self.rows if names(r, source, sid)]
        if any((r["source"], r["id"]) in self.excluded for r in hits):
            return "excluded"
        live = [r for r in hits if (r["source"], r["id"]) in self.indexed]
        if not live:
            recorded = any(r.get("basis") != "lost" for r in hits)
            return "gone" if recorded or self.sure else "unknown"
        return "stale" if all(r.get("stale") for r in live) else None

    def file_state(self, name):
        """State of the session that a findings file is named after; None for any other file name."""
        m = FILE_RE.fullmatch(name)
        return self.state(m.group(1), m.group(2)) if m else None

    def line_states(self, line):
        """States of the sessions that one line names."""
        return {self.state(source, sid) for source, sid in cited_on(line)}

    def hidden_files(self):
        """Condensed files of sessions that are still indexed but excluded by the current rules."""
        return {
            r["condensed_path"].rsplit("/", 1)[-1]
            for r in self.index
            if r.get("condensed_path") and (r["source"], r["id"]) in self.newly_excluded
        }

"""What is known about the session behind a finding: indexed, stale, no longer indexed, or excluded (D61).

A findings file outlives the session index on purpose. Provider logs are deleted after a while, and the finding stays a
legitimate record. An excluded session is different: nothing from it may be shown. The index alone cannot tell the two
apart, so `extract` keeps the few fields that the exclusion rules need for sessions that are not indexed (any more).
When that record or the index is missing or damaged, an active rule hides what it cannot judge.
"""

import json
import re

from atlaslib.core import under, work_paths

DEPARTED = "departed.jsonl"  # generated, in the work folder
FIELDS = ("source", "id", "short_id", "cwd", "parent_id", "owner_session_id")
CITED_RE = re.compile(r"\b(codex|claude|copilot|antigravity):([\w.-]+)", re.I)
FILE_RE = re.compile(r"(codex|claude|copilot|antigravity)_(.+?)(?:_\d+)?\.md", re.I)


def read_rows(path):
    """(rows, complete). Not complete: the file is missing, or a line is damaged or names no session."""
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
        if isinstance(row, dict) and isinstance(row.get("id"), str) and isinstance(row.get("source"), str):
            rows.append(row)
        else:
            complete = False
    return rows, complete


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
    """{(source, id)} of the sessions cited in brackets on one line."""
    return {
        (m.group(1).lower(), m.group(2).lower())
        for part in re.findall(r"\[([^\]\n]*)\]", line)
        for m in CITED_RE.finditer(part)
    }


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
    """Whether an id as written, often shortened, can mean this session."""
    return row["source"] == source and ((row.get("short_id") or "").lower() == sid or row["id"].lower().startswith(sid))


def departed_rows(previous, known, candidates, indexed, cited):
    """Rows for DEPARTED. `previous`: rows of the last index. `known`: the last DEPARTED rows.

    basis "indexed": the session was in the index once. Kept for good, so that a rule added after its transcript was
        deleted still applies.
    basis "excluded": never indexed, but kept text cites it, or it is an ancestor of a kept session. Kept while that is
        so. Other excluded sessions, such as those of unrelated projects, leave no trace.
    basis "not found": kept text cites it and no transcript is known. Looked for again by every `extract`."""
    rows = {(r["source"], r["id"]): {**r, "basis": "indexed"} for r in previous}
    rows |= {(r["source"], r["id"]): r for r in known if r.get("basis", "indexed") == "indexed"}
    pool = {(r["source"], r["id"]): r for r in known if r.get("basis") == "excluded"}
    pool |= {c["key"]: {**c, "short_id": c["short"], "basis": "excluded"} for c in candidates if c["excluded"]}
    rows |= {key: r for key, r in pool.items() if key not in rows and any(names(r, *c) for c in cited)}
    wanted = [*rows.values()]
    while wanted:  # parents of parents, for rules that name an ancestor
        r = wanted.pop()
        key = (r["source"], r.get("parent_id"))
        if key in pool and key not in rows:
            rows[key] = pool[key]
            wanted.append(pool[key])
    have = [*rows.values(), *({"source": s, "id": i, "short_id": n} for (s, i), n in indexed.items())]
    for source, sid in cited:
        if not any(names(r, source, sid) for r in have):
            rows[source, sid] = {"source": source, "id": sid, "short_id": sid, "basis": "not found"}
    kept = [{**{f: r.get(f) for f in FIELDS}, "basis": r["basis"]} for key, r in rows.items() if key not in indexed]
    return sorted(kept, key=lambda r: (r["source"], r["id"]))


def excluded_sessions(rows, project):
    """{(source, id)} that the current rules exclude: by id prefix, by folder, and all their subagents and forks."""
    prefixes, folders = tuple(project.get("exclude_ids") or ()), project.get("exclude_cwd") or []

    def named(r):
        return any(r.get(k) and r[k].startswith(prefixes) for k in ("id", "owner_session_id", "parent_id"))

    out = {(r["source"], r["id"]) for r in rows if (prefixes and named(r)) or under(r.get("cwd"), folders)}
    changed = True
    while changed:
        more = {(r["source"], r["id"]) for r in rows if (r["source"], r.get("parent_id")) in out} - out
        out |= more
        changed = bool(more)
    return out


class Sources:
    """The state of cited sessions under the configuration as it is now, not as it was at the last `extract`."""

    def __init__(self, cfg):
        wp, project = work_paths(cfg), cfg["project"]
        self.index, index_ok = read_rows(wp["sessions_index"])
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
            return "gone" if hits or self.sure else "unknown"
        return "stale" if all(r.get("stale") for r in live) else None

    def file_state(self, name):
        """State of the session that a findings file is named after; None for any other file name."""
        m = FILE_RE.fullmatch(name)
        return self.state(m.group(1), m.group(2)) if m else None

    def line_states(self, line):
        """States of the sessions cited in brackets on one line."""
        return {self.state(source, sid) for source, sid in cited_on(line)}

    def hidden_files(self):
        """Condensed files of sessions that are still indexed but excluded by the current rules."""
        return {
            r["condensed_path"].rsplit("/", 1)[-1]
            for r in self.index
            if r.get("condensed_path") and (r["source"], r["id"]) in self.newly_excluded
        }

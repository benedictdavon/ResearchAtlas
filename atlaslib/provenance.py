"""What is known about the session behind a finding: indexed, stale, no longer indexed, or excluded (D61).

A findings file outlives the session index on purpose. Provider logs are deleted after a while, and the finding stays a
legitimate record. An excluded session is different: nothing from it may be shown. The index alone cannot tell the two
apart, so `extract` keeps the few fields that the exclusion rules need for every session that is not indexed (any more).
"""

import re

from atlaslib.core import read_jsonl, under, work_paths

DEPARTED = "departed.jsonl"  # generated, in the work folder
FIELDS = ("source", "id", "short_id", "cwd", "parent_id", "owner_session_id")
CITED_RE = re.compile(r"\b(codex|claude|copilot|antigravity):([\w.-]+)", re.I)
FILE_RE = re.compile(r"(codex|claude|copilot|antigravity)_(.+?)(?:_\d+)?\.md", re.I)


def departed_rows(known, candidates, indexed):
    """Rows for DEPARTED: sessions seen before (`known`: earlier index and DEPARTED rows) or excluded now, without the
    ones that are indexed. A row stays after its transcript is deleted, so a rule added later still applies to it."""
    rows = {(r["source"], r["id"]): r for r in known}
    for c in candidates:
        if c["excluded"]:
            rows[c["key"]] = {**c, "short_id": c["short"]}
    kept = [{f: r.get(f) for f in FIELDS} for key, r in rows.items() if key not in indexed]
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
        departed = wp["work"] / DEPARTED
        self.index = list(read_jsonl(wp["sessions_index"])) if wp["sessions_index"].exists() else []
        self.rows = self.index + (list(read_jsonl(departed)) if departed.exists() else [])
        self.excluded = excluded_sessions(self.rows, project)
        self.prefixes = [x.lower() for x in project.get("exclude_ids") or []]
        # Without the record an unindexed session may be an excluded one. Nothing to rule out if there are no rules.
        self.checkable = departed.exists() or not (self.prefixes or project.get("exclude_cwd"))
        self.indexed = {(r["source"], r["id"]) for r in self.index}
        self.newly_excluded = self.excluded & self.indexed  # the rules changed after the last `extract`
        self.cache = {}

    def state(self, source, sid):
        """None (indexed), "stale", "gone" (no longer indexed), "excluded" or "unknown" (cannot be checked yet)."""
        key = (source.lower(), sid.lower())
        if key not in self.cache:
            self.cache[key] = self._state(*key)
        return self.cache[key]

    def _state(self, source, sid):
        # A short id is the start of the full one, so a rule may be longer than the id that a finding cites.
        if any(sid.startswith(x) or x.startswith(sid) for x in self.prefixes):
            return "excluded"
        hits = [
            r
            for r in self.rows
            if r["source"] == source and ((r.get("short_id") or "").lower() == sid or r["id"].lower().startswith(sid))
        ]
        if any((r["source"], r["id"]) in self.excluded for r in hits):
            return "excluded"
        live = [r for r in hits if (r["source"], r["id"]) in self.indexed]
        if not live:
            return "gone" if hits or self.checkable else "unknown"
        return "stale" if all(r.get("stale") for r in live) else None

    def file_state(self, name):
        """State of the session that a findings file is named after; None for any other file name."""
        m = FILE_RE.fullmatch(name)
        return self.state(m.group(1), m.group(2)) if m else None

    def line_states(self, line):
        """States of the sessions cited in brackets on one line."""
        cited = {m.groups() for part in re.findall(r"\[([^\]\n]*)\]", line) for m in CITED_RE.finditer(part)}
        return {self.state(source, sid) for source, sid in cited}

    def hidden_files(self):
        """Condensed files of sessions that are still indexed but excluded by the current rules."""
        return {
            r["condensed_path"].rsplit("/", 1)[-1]
            for r in self.index
            if r.get("condensed_path") and (r["source"], r["id"]) in self.newly_excluded
        }

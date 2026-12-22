"""Explicit, source-linked project facts with bitemporal queries (D46).

This module stores reviewed assertions only. It never extracts facts from transcripts or executes them.
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = "researchatlas.temporal-facts.v1"
LEDGER_NAME = "temporal-facts.jsonl"
MAX_LEDGER_BYTES = 8 * 1024 * 1024
MAX_EVENTS = 50_000
MIN_OUTPUT_BUDGET = 256
MAX_OUTPUT_BUDGET = 65_536
_STAMP = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)$")
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")


class TemporalError(ValueError):
    """A temporal ledger or query is incomplete, invalid or too large to report safely."""


def _timestamp(value, field):
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise TemporalError(f"{field} must include a timezone")
        parsed = value
    elif isinstance(value, str) and _STAMP.fullmatch(value):
        if value.endswith("-00:00"):
            raise TemporalError(f"{field} uses -00:00, which means the timezone is unknown")
        try:
            parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        except ValueError:
            raise TemporalError(f"{field} is not a valid ISO-8601 timestamp") from None
        offset = re.search(r"([+-])(\d\d):(\d\d)$", value)
        if offset and (int(offset.group(2)) > 23 or int(offset.group(3)) > 59):
            raise TemporalError(f"{field} has an invalid timezone offset")
    else:
        raise TemporalError(f"{field} must be an ISO-8601 timestamp with seconds and an explicit timezone")
    try:
        return parsed.astimezone(UTC)
    except (OverflowError, ValueError):
        raise TemporalError(f"{field} cannot be represented in UTC") from None


def _stamp(parsed):
    precision = "microseconds" if parsed.microsecond else "seconds"
    return parsed.astimezone(UTC).isoformat(timespec=precision).replace("+00:00", "Z")


def _text(value, field, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise TemporalError(f"{field} must be a non-empty string of at most {limit} characters")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise TemporalError(f"{field} must contain only UTF-8-encodable characters") from None
    if value != value.strip() or any(ord(char) < 32 for char in value):
        raise TemporalError(f"{field} must not contain surrounding whitespace or control characters")
    return value


def _identifier(value, field):
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise TemporalError(f"{field} must be 1-64 letters, digits, dots, underscores, colons or hyphens")
    return value


def _scope_value(value, field):
    if value is None:
        return None
    value = _text(value, field, 128)
    return value


def _validate_evidence(evidence_id, citation):
    evidence_id = _text(evidence_id, "evidence id", 256)
    citation = _text(citation, "citation", 512)
    if len(citation) < 3 or not citation.startswith("[") or not citation.endswith("]"):
        raise TemporalError("citation must be a bracketed source reference")
    return evidence_id, citation


@dataclass(frozen=True)
class Fact:
    """One reviewed assertion, with explicit effective and recorded times."""

    id: str
    subject: str
    predicate: str
    value: str
    recorded_at: str | datetime
    valid_from: str | datetime
    evidence_id: str
    citation: str
    task: str | None = None
    branch: str | None = None
    valid_until: str | datetime | None = None
    supersedes: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "id", _identifier(self.id, "id"))
        object.__setattr__(self, "subject", _text(self.subject, "subject", 256))
        object.__setattr__(self, "predicate", _text(self.predicate, "predicate", 128))
        object.__setattr__(self, "value", _text(self.value, "value", 2048))
        object.__setattr__(self, "recorded_at", _stamp(_timestamp(self.recorded_at, "recorded_at")))
        object.__setattr__(self, "valid_from", _stamp(_timestamp(self.valid_from, "valid_from")))
        if self.valid_until is not None:
            end = _timestamp(self.valid_until, "valid_until")
            if end <= _timestamp(self.valid_from, "valid_from"):
                raise TemporalError("valid_until must be later than valid_from")
            object.__setattr__(self, "valid_until", _stamp(end))
        object.__setattr__(self, "task", _scope_value(self.task, "task"))
        object.__setattr__(self, "branch", _scope_value(self.branch, "branch"))
        evidence_id, citation = _validate_evidence(self.evidence_id, self.citation)
        object.__setattr__(self, "evidence_id", evidence_id)
        object.__setattr__(self, "citation", citation)
        if not isinstance(self.supersedes, (tuple, list)):
            raise TemporalError("supersedes must be a list of fact ids")
        supersedes = tuple(_identifier(value, "superseded fact id") for value in self.supersedes)
        if len(supersedes) != len(set(supersedes)) or self.id in supersedes:
            raise TemporalError("supersedes must contain unique ids and cannot refer to the new fact")
        object.__setattr__(self, "supersedes", supersedes)

    def to_dict(self):
        return {
            "schema": SCHEMA,
            "kind": "claim",
            "id": self.id,
            "subject": self.subject,
            "predicate": self.predicate,
            "value": self.value,
            "scope": {"task": self.task, "branch": self.branch},
            "recorded_at": self.recorded_at,
            "validity": {"from": self.valid_from, "until": self.valid_until},
            "evidence": {"id": self.evidence_id, "citation": self.citation},
            "supersedes": list(self.supersedes),
        }


@dataclass(frozen=True)
class Retraction:
    """A cited, immutable withdrawal of a previously recorded fact."""

    id: str
    target: str
    recorded_at: str | datetime
    effective_at: str | datetime
    evidence_id: str
    citation: str
    task: str | None = None
    branch: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "id", _identifier(self.id, "id"))
        object.__setattr__(self, "target", _identifier(self.target, "target"))
        if self.id == self.target:
            raise TemporalError("a retraction cannot target itself")
        object.__setattr__(self, "recorded_at", _stamp(_timestamp(self.recorded_at, "recorded_at")))
        object.__setattr__(self, "effective_at", _stamp(_timestamp(self.effective_at, "effective_at")))
        object.__setattr__(self, "task", _scope_value(self.task, "task"))
        object.__setattr__(self, "branch", _scope_value(self.branch, "branch"))
        evidence_id, citation = _validate_evidence(self.evidence_id, self.citation)
        object.__setattr__(self, "evidence_id", evidence_id)
        object.__setattr__(self, "citation", citation)

    def to_dict(self):
        return {
            "schema": SCHEMA,
            "kind": "retract",
            "id": self.id,
            "target": self.target,
            "scope": {"task": self.task, "branch": self.branch},
            "recorded_at": self.recorded_at,
            "effective_at": self.effective_at,
            "evidence": {"id": self.evidence_id, "citation": self.citation},
        }


Event = Fact | Retraction


def _event_from_dict(row):
    if not isinstance(row, dict) or row.get("schema") != SCHEMA:
        raise TemporalError("record has an unsupported temporal-facts schema")
    kind = row.get("kind")
    if kind == "claim":
        expected = {
            "schema",
            "kind",
            "id",
            "subject",
            "predicate",
            "value",
            "scope",
            "recorded_at",
            "validity",
            "evidence",
            "supersedes",
        }
        if set(row) != expected:
            raise TemporalError("claim record has missing or unknown fields")
        scope, validity, evidence = row["scope"], row["validity"], row["evidence"]
        if not isinstance(scope, dict) or set(scope) != {"task", "branch"}:
            raise TemporalError("claim scope must contain task and branch")
        if not isinstance(validity, dict) or set(validity) != {"from", "until"}:
            raise TemporalError("claim validity must contain from and until")
        if not isinstance(evidence, dict) or set(evidence) != {"id", "citation"}:
            raise TemporalError("claim evidence must contain id and citation")
        return Fact(
            id=row["id"],
            subject=row["subject"],
            predicate=row["predicate"],
            value=row["value"],
            recorded_at=row["recorded_at"],
            valid_from=validity["from"],
            valid_until=validity["until"],
            task=scope["task"],
            branch=scope["branch"],
            evidence_id=evidence["id"],
            citation=evidence["citation"],
            supersedes=row["supersedes"],
        )
    if kind == "retract":
        expected = {"schema", "kind", "id", "target", "scope", "recorded_at", "effective_at", "evidence"}
        if set(row) != expected:
            raise TemporalError("retraction record has missing or unknown fields")
        scope, evidence = row["scope"], row["evidence"]
        if not isinstance(scope, dict) or set(scope) != {"task", "branch"}:
            raise TemporalError("retraction scope must contain task and branch")
        if not isinstance(evidence, dict) or set(evidence) != {"id", "citation"}:
            raise TemporalError("retraction evidence must contain id and citation")
        return Retraction(
            id=row["id"],
            target=row["target"],
            task=scope["task"],
            branch=scope["branch"],
            recorded_at=row["recorded_at"],
            effective_at=row["effective_at"],
            evidence_id=evidence["id"],
            citation=evidence["citation"],
        )
    raise TemporalError("record kind must be claim or retract")


def _scope(event):
    return event.task, event.branch


def normalize_events(events):
    """Validate records and explicit links, removing only byte-equivalent duplicate event ids."""
    unique = {}
    for raw in events:
        event = raw if isinstance(raw, (Fact, Retraction)) else _event_from_dict(raw)
        canonical = event.to_dict()
        previous = unique.get(event.id)
        if previous is not None:
            if previous.to_dict() != canonical:
                raise TemporalError(f"duplicate id {event.id!r} has conflicting records")
            continue
        unique[event.id] = event
        if len(unique) > MAX_EVENTS:
            raise TemporalError(f"ledger exceeds the {MAX_EVENTS} event limit")

    evidence_citations = {}
    for event in unique.values():
        previous = evidence_citations.setdefault(event.evidence_id, event.citation)
        if previous != event.citation:
            raise TemporalError(f"evidence id {event.evidence_id!r} has conflicting citations")

    for event in unique.values():
        if isinstance(event, Fact):
            for target_id in event.supersedes:
                target = unique.get(target_id)
                if not isinstance(target, Fact):
                    raise TemporalError(f"supersedes target {target_id!r} is missing or is not a claim")
                if (target.subject, target.predicate, _scope(target)) != (
                    event.subject,
                    event.predicate,
                    _scope(event),
                ):
                    raise TemporalError(f"supersedes target {target_id!r} has a different key or scope")
                if _timestamp(event.recorded_at, "recorded_at") < _timestamp(target.recorded_at, "recorded_at"):
                    raise TemporalError(f"superseding fact {event.id!r} was recorded before its target")
        else:
            target = unique.get(event.target)
            if not isinstance(target, Fact):
                raise TemporalError(f"retraction target {event.target!r} is missing or is not a claim")
            if _scope(event) != _scope(target):
                raise TemporalError(f"retraction target {event.target!r} has a different scope")
            if _timestamp(event.recorded_at, "recorded_at") < _timestamp(target.recorded_at, "recorded_at"):
                raise TemporalError(f"retraction {event.id!r} was recorded before its target")

    # Iterative color DFS keeps cycle checks safe for long, imported histories.
    colors = {}
    for start in unique:
        if colors.get(start, 0):
            continue
        colors[start] = 1
        stack = [(start, iter(unique[start].supersedes if isinstance(unique[start], Fact) else ()))]
        while stack:
            node, children = stack[-1]
            child = next(children, None)
            if child is None:
                colors[node] = 2
                stack.pop()
                continue
            color = colors.get(child, 0)
            if color == 1:
                raise TemporalError(f"supersession cycle includes {child!r}")
            if color == 0:
                colors[child] = 1
                target = unique[child]
                stack.append((child, iter(target.supersedes if isinstance(target, Fact) else ())))
    return list(unique.values())


def _redirected(path, file_stat):
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    attributes = getattr(file_stat, "st_file_attributes", 0)
    return stat.S_ISLNK(file_stat.st_mode) or bool(attributes & reparse_flag)


def _checked_path(path):
    """Reject symlinks and Windows reparse points in every existing path component."""
    path = Path(os.path.abspath(os.fspath(path)))
    components = [*reversed(path.parents), path]
    for component in components:
        try:
            info = os.lstat(component)
        except FileNotFoundError:
            continue
        if _redirected(component, info):
            raise TemporalError(f"temporal ledger path must not cross a symlink or redirect: {component}")
        if component != path and not stat.S_ISDIR(info.st_mode):
            raise TemporalError(f"temporal ledger parent is not a directory: {component}")
    try:
        target_info = os.lstat(path)
    except FileNotFoundError:
        return path
    if not stat.S_ISREG(target_info.st_mode):
        raise TemporalError("temporal-facts.jsonl is not a regular file")
    return path


@contextmanager
def _writer_lock(path):
    """Serialize cooperating writers with an exclusive-create lock shared by CLI and API."""
    path = _checked_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path = _checked_path(path)
    lock_path = _checked_path(path.with_name(f".{path.name}.lock"))
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise TemporalError("temporal ledger is busy; retry after the other writer exits") from None
    try:
        identity = os.fstat(fd)
    except OSError:
        os.close(fd)
        try:
            os.unlink(lock_path)
        except FileNotFoundError:
            pass
        raise
    try:
        yield
    finally:
        os.close(fd)
        try:
            current = os.lstat(lock_path)
        except FileNotFoundError:
            current = None
        if current is not None:
            if (current.st_dev, current.st_ino) != (identity.st_dev, identity.st_ino):
                raise TemporalError("temporal writer lock ownership changed; inspect the lock before retrying")
            os.unlink(lock_path)


class _ParsedJSONObject(dict):
    """Mapping that defers duplicate-key rejection until its knowledge cutoff is known."""

    def __init__(self, pairs):
        super().__init__()
        self.duplicate_keys = set()
        for key, value in pairs:
            if key in self:
                self.duplicate_keys.add(key)
            self[key] = value


def _reject_duplicate_json_keys(value):
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, _ParsedJSONObject):
            if item.duplicate_keys:
                key = min(item.duplicate_keys)
                raise TemporalError(f"duplicate JSON key {key!r} in temporal ledger")
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)


def _reject_constant(token):
    raise ValueError(f"invalid JSON constant {token}")


def read_ledger(path, *, known_at=None):
    """Load a strict, bounded JSONL ledger; optionally validate only events known by a cutoff."""
    path = _checked_path(path)
    cutoff = _timestamp(known_at, "known_at") if known_at is not None else None
    if not path.exists():
        return []
    with path.open("rb") as stream:
        data = stream.read(MAX_LEDGER_BYTES + 1)
    if len(data) > MAX_LEDGER_BYTES:
        raise TemporalError(f"ledger exceeds the {MAX_LEDGER_BYTES}-byte limit")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise TemporalError("ledger is not valid UTF-8") from None
    events = []
    for number, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line, object_pairs_hook=_ParsedJSONObject, parse_constant=_reject_constant)
        except json.JSONDecodeError as exc:
            raise TemporalError(f"invalid JSON on ledger line {number}: {exc.msg}") from None
        except (RecursionError, ValueError):
            raise TemporalError(f"invalid or excessively nested JSON on ledger line {number}") from None
        if cutoff is not None and isinstance(row, dict) and "recorded_at" in row:
            if "recorded_at" in getattr(row, "duplicate_keys", ()):
                _reject_duplicate_json_keys(row)
            try:
                recorded_at = _timestamp(row["recorded_at"], "recorded_at")
            except TemporalError:
                raise TemporalError("cannot determine whether a ledger record is known by this cutoff") from None
            if recorded_at > cutoff:
                continue
        _reject_duplicate_json_keys(row)
        events.append(_event_from_dict(row))
        if len(events) > MAX_EVENTS:
            raise TemporalError(f"ledger exceeds the {MAX_EVENTS} event limit")
    return normalize_events(events)


def _write_ledger(path, events):
    path = _checked_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path = _checked_path(path)
    lines = [json.dumps(event.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":")) for event in events]
    content = ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")
    if len(content) > MAX_LEDGER_BYTES:
        raise TemporalError(f"ledger exceeds the {MAX_LEDGER_BYTES}-byte limit")
    name = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", prefix=".temporal-", suffix=".tmp", dir=path.parent, delete=False
        ) as stream:
            name = stream.name
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        path = _checked_path(path)
        os.replace(name, path)
    except OSError:
        if name and os.path.exists(name):
            os.unlink(name)
        raise


def append_event(path, event):
    """Atomically record an immutable event; serialize read-modify-publish across processes."""
    with _writer_lock(path):
        current = read_ledger(path)
        for old in current:
            if old.id == event.id:
                if old.to_dict() == event.to_dict():
                    return False
                raise TemporalError(f"event id {event.id!r} already exists with different content")
        updated = normalize_events([*current, event])
        _write_ledger(path, updated)
        return True


def _evidence_row(event):
    return {"id": event.evidence_id, "citation": event.citation}


def _events_known_by(events, cutoff):
    visible = []
    for event in events:
        if isinstance(event, (Fact, Retraction)):
            recorded_at = event.recorded_at
        elif isinstance(event, dict) and "recorded_at" in event:
            recorded_at = event["recorded_at"]
        else:
            visible.append(event)
            continue
        try:
            recorded_time = _timestamp(recorded_at, "recorded_at")
        except TemporalError:
            raise TemporalError("cannot determine whether a ledger record is known by this cutoff") from None
        if recorded_time <= cutoff:
            visible.append(event)
    return visible


def query_facts(events, *, as_of, known_at=None, task=None, branch=None, subject=None, predicate=None):
    """Return facts in one exact task/branch scope at two times; omitted known_at means known as of as_of."""
    as_dt = _timestamp(as_of, "as_of")
    known_was_defaulted = known_at is None
    known_dt = _timestamp(as_of if known_at is None else known_at, "known_at")
    task = _scope_value(task, "task")
    branch = _scope_value(branch, "branch")
    if subject is not None:
        subject = _text(subject, "subject filter", 256)
    if predicate is not None:
        predicate = _text(predicate, "predicate filter", 128)

    known_events = normalize_events(_events_known_by(events, known_dt))
    facts = [event for event in known_events if isinstance(event, Fact) and _scope(event) == (task, branch)]
    retractions = [event for event in known_events if isinstance(event, Retraction) and _scope(event) == (task, branch)]
    superseders = {}
    facts_by_key = {}
    for fact in facts:
        facts_by_key.setdefault((fact.subject, fact.predicate), []).append(fact)
        for target in fact.supersedes:
            superseders.setdefault(target, []).append(fact)
    retractions_by_target = {}
    for event in retractions:
        retractions_by_target.setdefault(event.target, []).append(event)

    fact_keys = {
        key
        for key in facts_by_key
        if (subject is None or key[0] == subject) and (predicate is None or key[1] == predicate)
    }
    if subject is not None and predicate is not None and not fact_keys:
        fact_keys.add((subject, predicate))

    result_groups = []
    for key_subject, key_predicate in sorted(fact_keys):
        key_facts = facts_by_key.get((key_subject, key_predicate), ())
        active = []
        withdrawn = []
        for fact in key_facts:
            start = _timestamp(fact.valid_from, "valid_from")
            ends = []
            if fact.valid_until is not None:
                ends.append(_timestamp(fact.valid_until, "valid_until"))
            ends.extend(_timestamp(successor.valid_from, "valid_from") for successor in superseders.get(fact.id, ()))
            retracts = retractions_by_target.get(fact.id, ())
            ends.extend(_timestamp(retraction.effective_at, "effective_at") for retraction in retracts)
            effective_end = min(ends) if ends else None
            if start <= as_dt and (effective_end is None or as_dt < effective_end):
                active.append((fact, effective_end))
            if effective_end is not None and as_dt >= effective_end and retracts:
                effective_retracts = [
                    item
                    for item in retracts
                    if _timestamp(item.effective_at, "effective_at") <= as_dt
                    and (
                        fact.valid_until is None
                        or _timestamp(item.effective_at, "effective_at") < _timestamp(fact.valid_until, "valid_until")
                    )
                ]
                if effective_retracts:
                    withdrawn.append((fact, effective_end, effective_retracts))

        grouped_values = {}
        for fact, effective_end in active:
            by_interval = grouped_values.setdefault(fact.value, {})
            interval = (
                _timestamp(fact.valid_from, "valid_from"),
                effective_end,
            )
            assertion = by_interval.setdefault(
                interval,
                {"ids": [], "evidence": []},
            )
            assertion["ids"].append(fact.id)
            assertion["evidence"].append(_evidence_row(fact))

        alternatives = []
        for value in sorted(grouped_values):
            assertions = []
            ordered_intervals = sorted(
                grouped_values[value].items(),
                key=lambda item: (
                    item[0][0],
                    item[0][1] is None,
                    item[0][1] or datetime.max.replace(tzinfo=UTC),
                ),
            )
            for (valid_from, valid_until), row in ordered_intervals:
                assertions.append(
                    {
                        "validity": {
                            "from": _stamp(valid_from),
                            "until": _stamp(valid_until) if valid_until is not None else None,
                        },
                        "ids": sorted(set(row["ids"])),
                        "evidence": sorted({(item["id"], item["citation"]) for item in row["evidence"]}),
                    }
                )
                assertions[-1]["evidence"] = [
                    {"id": evidence_id, "citation": citation} for evidence_id, citation in assertions[-1]["evidence"]
                ]
            alternatives.append({"value": value, "assertions": assertions})

        withdrawal_rows = []
        for fact, _effective_end, evidence_events in withdrawn:
            withdrawal_rows.append(
                {
                    "fact_id": fact.id,
                    "value": fact.value,
                    "effective_at": _stamp(
                        min(_timestamp(item.effective_at, "effective_at") for item in evidence_events)
                    ),
                    "fact_evidence": _evidence_row(fact),
                    "retractions": [
                        {"id": item.id, "evidence": _evidence_row(item)}
                        for item in sorted(evidence_events, key=lambda item: item.id)
                    ],
                }
            )
        withdrawal_rows.sort(key=lambda item: (_timestamp(item["effective_at"], "effective_at"), item["fact_id"]))

        change_conflicts = []
        for fact in key_facts:
            changes = []
            for successor in superseders.get(fact.id, ()):
                effective = _timestamp(successor.valid_from, "valid_from")
                if effective <= as_dt:
                    changes.append(
                        (
                            ("supersede", successor.value, successor.valid_from, successor.valid_until),
                            {
                                "id": successor.id,
                                "kind": "supersede",
                                "effective_at": _stamp(effective),
                                "value": successor.value,
                                "evidence": _evidence_row(successor),
                            },
                        )
                    )
            for retraction in retractions_by_target.get(fact.id, ()):
                effective = _timestamp(retraction.effective_at, "effective_at")
                if effective <= as_dt:
                    changes.append(
                        (
                            ("retract", retraction.effective_at),
                            {
                                "id": retraction.id,
                                "kind": "retract",
                                "effective_at": _stamp(effective),
                                "evidence": _evidence_row(retraction),
                            },
                        )
                    )
            signatures = {signature for signature, _ in changes}
            if len(signatures) > 1:
                change_conflicts.append(
                    {
                        "target_id": fact.id,
                        "events": sorted(
                            (item for _, item in changes),
                            key=lambda item: (_timestamp(item["effective_at"], "effective_at"), item["id"]),
                        ),
                    }
                )
        change_conflicts.sort(key=lambda item: item["target_id"])

        if len(alternatives) > 1 or change_conflicts:
            status = "conflict"
        elif alternatives:
            status = "resolved"
        elif withdrawal_rows:
            status = "withdrawn"
        else:
            status = "unknown"
        result_groups.append(
            {
                "subject": key_subject,
                "predicate": key_predicate,
                "scope": {"task": task, "branch": branch},
                "status": status,
                "alternatives": alternatives,
                "withdrawn": withdrawal_rows,
                "change_conflicts": change_conflicts,
            }
        )

    return {
        "as_of": _stamp(as_dt),
        "known_at": _stamp(known_dt),
        "known_at_defaulted": known_was_defaulted,
        "scope": {"task": task, "branch": branch},
        "groups": result_groups,
        "unknown": not result_groups or all(group["status"] == "unknown" for group in result_groups),
    }


def _json_line(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"


def render_query(result, budget=16_000):
    """Render full conflict groups and whole optional groups within a UTF-8 byte limit."""
    if isinstance(budget, bool) or not isinstance(budget, int) or not MIN_OUTPUT_BUDGET <= budget <= MAX_OUTPUT_BUDGET:
        raise TemporalError(f"budget must be between {MIN_OUTPUT_BUDGET} and {MAX_OUTPUT_BUDGET} UTF-8 bytes")
    groups = result["groups"]
    required = [group for group in groups if group["status"] == "conflict" or group["change_conflicts"]]
    optional = [group for group in groups if group["status"] != "conflict" and not group["change_conflicts"]]

    empty_result = dict(result)
    empty_result["groups"] = []
    empty_result["omitted_groups"] = 0
    empty_text = _json_line(empty_result)
    fixed_bytes = len(empty_text.encode("utf-8")) - len(b"[]") - len(b"0")
    sizes = {}
    for group in groups:
        group_text = _json_line(group)[:-1]
        sizes[id(group)] = len(group_text.encode("utf-8"))

    def size_for(count, payload_bytes):
        omitted = len(groups) - count
        body = len(b"[]") + payload_bytes + max(0, count - 1)
        return fixed_bytes + body + len(str(omitted))

    selected_payload = sum(sizes[id(group)] for group in required)
    if size_for(len(required), selected_payload) > budget:
        raise TemporalError("budget is too small to include every conflicting alternative and its citations")
    selected = list(required)
    for group in optional:
        addition = sizes[id(group)]
        if size_for(len(selected) + 1, selected_payload + addition) <= budget:
            selected.append(group)
            selected_payload += addition
    value = dict(result)
    value["groups"] = selected
    value["omitted_groups"] = len(groups) - len(selected)
    text = _json_line(value)
    if len(text.encode("utf-8")) > budget:
        raise TemporalError("budget is too small for the temporal query header")
    return text


def _write_stdout(text):
    binary = getattr(sys.stdout, "buffer", None)
    if binary is None:
        sys.stdout.write(text)
    else:
        binary.write(text.encode("utf-8"))


def cmd_facts(cfg, args):
    """Project-local CLI entry point for the immutable temporal facts ledger."""
    path = Path(cfg["project"]["knowledge_dir"]) / LEDGER_NAME
    try:
        if args.facts_action == "query":
            known_at = args.known_at or args.as_of
            result = query_facts(
                read_ledger(path, known_at=known_at),
                as_of=args.as_of,
                known_at=args.known_at,
                task=args.task,
                branch=args.branch,
                subject=args.subject,
                predicate=args.predicate,
            )
            _write_stdout(render_query(result, args.budget))
            return 0
        if args.facts_action == "record":
            event = Fact(
                id=args.id,
                subject=args.subject,
                predicate=args.predicate,
                value=args.value,
                recorded_at=args.recorded_at,
                valid_from=args.valid_from,
                valid_until=args.valid_until,
                task=args.task,
                branch=args.branch,
                evidence_id=args.evidence_id,
                citation=args.citation,
                supersedes=tuple(args.supersedes or ()),
            )
            added = append_event(path, event)
            print(f"{'Recorded' if added else 'Already recorded'} fact {event.id}.")
            return 0
        if args.facts_action == "retract":
            event = Retraction(
                id=args.id,
                target=args.target,
                recorded_at=args.recorded_at,
                effective_at=args.effective_at,
                task=args.task,
                branch=args.branch,
                evidence_id=args.evidence_id,
                citation=args.citation,
            )
            added = append_event(path, event)
            print(f"{'Recorded' if added else 'Already recorded'} retraction {event.id}.")
            return 0
        raise TemporalError("unknown facts operation")
    except (OSError, TemporalError) as exc:
        print(f"INCOMPLETE facts: {exc}", file=sys.stderr)
        return 1

"""Incremental body-free tool observations and transient project-scoped search (D43).

The durable index contains source references and small outcome cues only. Search examines
transcript values in memory and returns references; exact content remains available through
``tool-result`` when explicitly requested.
"""

import hashlib
import json
import math
import os
import re
import stat
import subprocess
import sys
import tempfile
from argparse import Namespace
from collections import Counter
from pathlib import Path

from atlaslib import tool_results as d42
from atlaslib.core import work_paths

SCHEMA = "researchatlas.observations.v2"
LEGACY_SCHEMA = "researchatlas.observations.v1"
SUMMARY_REVISION = 2
REPORT_SCHEMA = "researchatlas.observations-report.v1"
STORE_NAME = "tool-observations.json"
MAX_STORE_BYTES = 8 * 1024 * 1024
MAX_OUTPUT_BYTES = 64 * 1024
MAX_SESSIONS = 256
MAX_CALLS_PER_SESSION = 48
MAX_PROJECT_EVENTS = 100_000
MAX_SEARCH_IDS = 10_000
MAX_SEARCH_LIMIT = 20
MAX_QUERY_BYTES = 8_192
MAX_QUERY_TERMS = 128
MAX_QUERY_ATOMS = 512
WORKER_REQUEST_BYTES = 1_048_576
WORKER_TIMEOUT_SECONDS = d42.LOOKUP_TIMEOUT_SECONDS
ATOM_RE = re.compile(r"[\w]+(?:[./:+@-][\w]+)*", re.UNICODE)
SAFE_TOOL_RE = re.compile(r"[A-Za-z0-9_.:+-]{1,64}\Z")
SHA256_RE = re.compile(r"[a-f0-9]{64}\Z")
RESULT_KINDS = frozenset({"text", "object", "array", "number", "boolean", "null"})
ERROR_STATES = frozenset({"unknown", "error_observed", "not_flagged"})


def _scope_id(cfg):
    """Hash the effective project/source selection without persisting its local paths."""
    project = cfg.get("project", {})
    sources = cfg.get("sources", {})

    def path_value(value):
        if value is None:
            return None
        try:
            return os.path.normcase(os.path.normpath(os.path.abspath(os.fspath(value))))
        except (TypeError, ValueError, OSError):
            raise d42.ToolResultError("observations require valid project and provider paths") from None

    selection = {
        "work_dir": path_value(project.get("work_dir")),
        "roots": sorted(project.get("roots", [])),
        "exclude_cwd": sorted(project.get("exclude_cwd", [])),
        "exclude_ids": sorted(project.get("exclude_ids", [])),
        "codex_sessions": path_value(sources.get("codex_sessions")),
        "claude_projects": path_value(sources.get("claude_projects")),
    }
    if sources.get("codex_archived_sessions"):  # only when set, so existing stores keep their scope (D53)
        selection["codex_archived_sessions"] = path_value(sources["codex_archived_sessions"])
    try:
        payload = json.dumps(selection, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
    except (TypeError, ValueError, UnicodeEncodeError):
        raise d42.ToolResultError("observations require valid project selection settings") from None
    return hashlib.sha256(payload).hexdigest()


def _safe_work_dir(cfg):
    try:
        work_dir = Path(cfg["project"]["work_dir"]).absolute()
    except (KeyError, TypeError, OSError):
        raise d42.ToolResultError("observations require a valid project work directory") from None

    # Reject redirects in the path before creating or reading the store.
    current = Path(work_dir.anchor)
    for index, part in enumerate(work_dir.parts[1:], 1):
        current = current / part
        try:
            item = current.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            raise d42.ToolResultError("observation work directory is unavailable") from None
        if d42._is_redirect(item):
            raise d42.ToolResultError("observation work directory contains a redirect")
        if index < len(work_dir.parts) - 1 and not stat.S_ISDIR(item.st_mode):
            raise d42.ToolResultError("observation work directory has a non-directory parent")
    try:
        work_dir.mkdir(parents=True, exist_ok=True)
        final = work_dir.lstat()
    except OSError:
        raise d42.ToolResultError("observation work directory is unavailable") from None
    if d42._is_redirect(final) or not stat.S_ISDIR(final.st_mode):
        raise d42.ToolResultError("observation work directory is redirected or is not a directory")
    return work_dir


def _read_store(path):
    try:
        before = path.lstat()
    except FileNotFoundError:
        return None
    except OSError:
        raise d42.ToolResultError("cannot inspect the compact observation index") from None
    if d42._is_redirect(before) or not stat.S_ISREG(before.st_mode):
        raise d42.ToolResultError("compact observation index is redirected or is not a regular file")
    if before.st_size > MAX_STORE_BYTES:
        raise d42.ToolResultError("compact observation index exceeds its bounded read limit")
    try:
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags)
        with os.fdopen(fd, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not d42._same_stat(before, opened):
                raise d42.ToolResultError("compact observation index changed while opening")
            raw = stream.read(MAX_STORE_BYTES + 1)
            closed = os.fstat(stream.fileno())
        after = path.lstat()
        if len(raw) > MAX_STORE_BYTES:
            raise d42.ToolResultError("compact observation index exceeds its bounded read limit")
        if not d42._same_stat(opened, closed) or not d42._same_stat(closed, after):
            raise d42.ToolResultError("compact observation index changed while reading")
        value = d42._json_line(raw, "compact observation index")
    except d42.ToolResultError:
        raise
    except (OSError, ValueError):
        raise d42.ToolResultError("cannot read the compact observation index safely") from None
    _validate_store(value)
    return value


def _validate_store(value):
    if not isinstance(value, dict) or set(value) != {"schema", "scope_id", "sessions"}:
        raise d42.ToolResultError("compact observation index has an unsupported format")
    schema = value.get("schema")
    if schema not in {SCHEMA, LEGACY_SCHEMA}:
        raise d42.ToolResultError("compact observation index has an unsupported format")
    if not isinstance(value.get("scope_id"), str) or not SHA256_RE.fullmatch(value["scope_id"]):
        raise d42.ToolResultError("compact observation index has an unsupported format")
    sessions = value.get("sessions")
    if not isinstance(sessions, list) or len(sessions) > MAX_SESSIONS:
        raise d42.ToolResultError("compact observation index has an invalid session list")
    identities = set()
    for session in sessions:
        legacy_fields = {
            "source",
            "session_id",
            "raw_size",
            "raw_mtime",
            "source_digest",
            "calls",
        }
        current_fields = legacy_fields | {"provenance_digest", "summary_digest"}
        expected_fields = legacy_fields if schema == LEGACY_SCHEMA else current_fields
        if not isinstance(session, dict) or set(session) != expected_fields:
            raise d42.ToolResultError("compact observation index contains a malformed session")
        source, sid = session.get("source"), session.get("session_id")
        if (
            not isinstance(source, str)
            or source not in {"codex", "claude"}
            or not isinstance(sid, str)
            or not d42.SESSION_ID_RE.fullmatch(sid)
        ):
            raise d42.ToolResultError("compact observation index contains a malformed session identity")
        identity = (source, sid)
        if identity in identities:
            raise d42.ToolResultError("compact observation index contains a duplicate session")
        identities.add(identity)
        size, mtime = session.get("raw_size"), session.get("raw_mtime")
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise d42.ToolResultError("compact observation index contains an invalid source size")
        if isinstance(mtime, bool) or not isinstance(mtime, (int, float)) or not math.isfinite(mtime):
            raise d42.ToolResultError("compact observation index contains an invalid source timestamp")
        if not isinstance(session.get("source_digest"), str) or not SHA256_RE.fullmatch(session["source_digest"]):
            raise d42.ToolResultError("compact observation index contains an invalid source fingerprint")
        calls = session.get("calls")
        if not isinstance(calls, list) or len(calls) > MAX_CALLS_PER_SESSION:
            raise d42.ToolResultError("compact observation index contains an invalid call list")
        seen_call_ids = set()
        for call in calls:
            _validate_call(call, source, sid)
            if call["call_id"] in seen_call_ids:
                raise d42.ToolResultError("compact observation index contains a duplicate call")
            seen_call_ids.add(call["call_id"])
        if schema == SCHEMA:
            for field in ("provenance_digest", "summary_digest"):
                if not isinstance(session.get(field), str) or not SHA256_RE.fullmatch(session[field]):
                    raise d42.ToolResultError("compact observation index contains an invalid cache fingerprint")
            if session["summary_digest"] != _summary_digest(value["scope_id"], session):
                raise d42.ToolResultError("compact observation index metadata failed its integrity check")


def _validate_call(call, source, sid):
    fields = {
        "call_id",
        "action_ref",
        "result_ref",
        "tool",
        "result_bytes",
        "result_kind",
        "error_flag",
        "exit_status",
    }
    if not isinstance(call, dict) or set(call) != fields:
        raise d42.ToolResultError("compact observation index contains a malformed call")
    if not isinstance(call["call_id"], str) or not d42.CALL_ID_RE.fullmatch(call["call_id"]):
        raise d42.ToolResultError("compact observation index contains an invalid call id")
    ref_prefix = f"{source}:{sid} line:"
    for key in ("action_ref", "result_ref"):
        ref = call.get(key)
        if (
            not isinstance(ref, str)
            or not ref.startswith(ref_prefix)
            or not re.fullmatch(re.escape(ref_prefix) + r"[1-9][0-9]*(?: block:[0-9]+)?", ref)
        ):
            raise d42.ToolResultError("compact observation index contains an invalid source reference")
    if not isinstance(call.get("tool"), str) or not SAFE_TOOL_RE.fullmatch(call["tool"]):
        raise d42.ToolResultError("compact observation index contains an invalid tool label")
    size = call.get("result_bytes")
    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
        raise d42.ToolResultError("compact observation index contains an invalid result size")
    if call.get("result_kind") not in RESULT_KINDS or call.get("error_flag") not in ERROR_STATES:
        raise d42.ToolResultError("compact observation index contains an invalid result cue")
    status = call.get("exit_status")
    if status is not None and (isinstance(status, bool) or not isinstance(status, int)):
        raise d42.ToolResultError("compact observation index contains an invalid exit status")


def _atomic_publish(path, raw):
    if len(raw) > MAX_STORE_BYTES:
        raise d42.ToolResultError("compact observation index exceeds its bounded write limit")
    try:
        existing = path.lstat()
    except FileNotFoundError:
        existing = None
    except OSError:
        raise d42.ToolResultError("cannot inspect the compact observation index before publication") from None
    if existing is not None and (d42._is_redirect(existing) or not stat.S_ISREG(existing.st_mode)):
        raise d42.ToolResultError("compact observation index is redirected or is not a regular file")
    temp_path = None
    try:
        fd, name = tempfile.mkstemp(prefix=".tool-observations-", suffix=".tmp", dir=path.parent)
        temp_path = Path(name)
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
        temp_path = None
        try:
            dir_fd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
    except d42.ToolResultError:
        raise
    except OSError:
        raise d42.ToolResultError("could not publish the compact observation index atomically") from None
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except OSError:
                pass


def _json_bytes(value):
    try:
        return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(
            "ascii"
        )
    except (TypeError, ValueError, UnicodeEncodeError, RecursionError):
        raise d42.ToolResultError("compact observations could not be serialized safely") from None


def _provenance_digest(candidate):
    row = candidate["row"]
    provenance = {
        "source": candidate["source"],
        "session_id": candidate["id"],
        "cwd": row.get("cwd"),
        "kind": row.get("kind"),
        "raw_path": row.get("raw_path"),
    }
    return hashlib.sha256(_json_bytes(provenance)).hexdigest()


def _summary_digest(scope_id, session):
    summary = {key: value for key, value in session.items() if key != "summary_digest"}
    bound = {"revision": SUMMARY_REVISION, "scope_id": scope_id, "summary": summary}
    return hashlib.sha256(_json_bytes(bound)).hexdigest()


def _make_session(scope_id, candidate, source_digest, calls):
    row = candidate["row"]
    session = {
        "source": candidate["source"],
        "session_id": candidate["id"],
        "raw_size": row["raw_size"],
        "raw_mtime": row["raw_mtime"],
        "source_digest": source_digest,
        "provenance_digest": _provenance_digest(candidate),
        "calls": calls,
    }
    session["summary_digest"] = _summary_digest(scope_id, session)
    return session


def _result_kind(value):
    if value is None:
        return "null"
    if isinstance(value, str):
        return "text"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, list):
        return "array"
    return "object"


def _explicit_exit_status(event):
    values = []
    sources = [event.get("value")]
    extra = event.get("extra")
    if isinstance(extra, dict):
        sources.append(extra)
        if isinstance(extra.get("toolUseResult"), dict):
            sources.append(extra["toolUseResult"])
    for source in sources:
        if not isinstance(source, dict):
            continue
        for key in ("exit_code", "exitCode", "exit_status", "returncode"):
            status = source.get(key)
            if isinstance(status, int) and not isinstance(status, bool):
                if not -(2**31) <= status < 2**31:
                    raise d42.ToolResultError("tool result contains an out-of-range explicit exit status")
                values.append(status)
    if len(set(values)) > 1:
        raise d42.ToolResultError("tool result contains conflicting explicit exit statuses")
    return values[0] if values else None


def _error_state(event, exit_status):
    if event.get("error_flag") is True:
        return "error_observed"
    not_flagged = event.get("error_flag") is False
    sources = [event.get("value")]
    extra = event.get("extra")
    if isinstance(extra, dict):
        sources.append(extra)
        if isinstance(extra.get("toolUseResult"), dict):
            sources.append(extra["toolUseResult"])
    for source in sources:
        if not isinstance(source, dict):
            continue
        marker = source.get("is_error")
        if isinstance(marker, bool):
            if marker:
                return "error_observed"
            not_flagged = True
        error = source.get("error")
        if error not in (None, False, "", [], {}):
            return "error_observed"
        success = source.get("success")
        if isinstance(success, bool):
            if not success:
                return "error_observed"
            not_flagged = True
    if exit_status is not None and exit_status != 0:
        return "error_observed"
    return "not_flagged" if not_flagged else "unknown"


def _result_size(event):
    try:
        payload = json.dumps(
            [event.get("value"), event.get("extra")],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, RecursionError, UnicodeEncodeError):
        raise d42.ToolResultError("tool result metadata cannot be summarized safely") from None
    return len(payload)


def _safe_tool(value):
    return value if isinstance(value, str) and SAFE_TOOL_RE.fullmatch(value) else "custom"


def _query_terms(query):
    if not isinstance(query, str):
        raise d42.ToolResultError("search query must be text")
    try:
        if len(query.encode("utf-8")) > MAX_QUERY_BYTES:
            raise d42.ToolResultError("search query exceeds its bounded length")
    except UnicodeEncodeError:
        raise d42.ToolResultError("search query is not valid UTF-8 text") from None
    atoms = [match.group(0) for match in ATOM_RE.finditer(query)]
    if len(atoms) > MAX_QUERY_ATOMS:
        raise d42.ToolResultError(f"search query may contain at most {MAX_QUERY_ATOMS} word tokens")
    base_sequence = []
    candidates = []
    for atom in atoms:
        pieces = _split_atom(atom)
        folded = atom.casefold()
        if len(pieces) > 1:
            candidates.append(folded)
        for piece in pieces:
            base_sequence.append(piece.casefold())
            candidates.append(piece.casefold())
    filtered = [term for term in candidates if term not in d42.STOP_WORDS]
    if not filtered:
        filtered = candidates
    terms = list(dict.fromkeys(filtered))
    if not terms:
        raise d42.ToolResultError("search query needs at least one searchable word or identifier")
    if len(terms) > MAX_QUERY_TERMS:
        raise d42.ToolResultError(f"search query may contain at most {MAX_QUERY_TERMS} useful words")
    phrase_sequence = [term for term in base_sequence if term not in d42.STOP_WORDS]
    if not phrase_sequence:
        phrase_sequence = base_sequence
    phrases = tuple(dict.fromkeys(zip(phrase_sequence, phrase_sequence[1:], strict=False)))
    return tuple(terms), phrases


def _split_atom(atom):
    """Split identifiers on separators, camel case and digit boundaries while keeping the whole atom too."""
    pieces = []
    current = ""
    for index, char in enumerate(atom):
        if not char.isalnum():
            if current:
                pieces.append(current.casefold())
                current = ""
            continue
        if current:
            previous = current[-1]
            following = atom[index + 1] if index + 1 < len(atom) else ""
            camel = char.isupper() and (
                previous.islower() or previous.isdigit() or (previous.isupper() and following.islower())
            )
            digit = char.isdigit() != previous.isdigit()
            if camel or digit:
                pieces.append(current.casefold())
                current = ""
        current += char
    if current:
        pieces.append(current.casefold())
    return pieces


def _search_text_leaves(value):
    """Iterate JSON strings, keys and scalar numbers without building another body-sized string."""
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            yield item
        elif item is None:
            continue
        elif isinstance(item, bool):
            yield "true" if item else "false"
        elif isinstance(item, (int, float)):
            yield str(item)
        elif isinstance(item, list):
            stack.extend(reversed(item))
        elif isinstance(item, dict):
            for key in reversed(sorted(item)):
                stack.append(item[key])
                stack.append(key)


def _text_features(values, terms, phrases):
    term_set = set(terms)
    phrase_set = set(phrases)
    tf = Counter()
    phrase_tf = Counter()
    length = 0
    for value in values:
        for text in _search_text_leaves(value):
            previous = None
            for match in ATOM_RE.finditer(text):
                atom = match.group(0)
                pieces = _split_atom(atom)
                whole = atom.casefold()
                if len(pieces) > 1 and whole in term_set:
                    tf[whole] = min(4, tf[whole] + 1)
                for piece in pieces:
                    length = min(1_000_000, length + 1)
                    if piece in term_set:
                        tf[piece] = min(4, tf[piece] + 1)
                    if previous is not None:
                        phrase = (previous, piece)
                        if phrase in phrase_set:
                            phrase_tf[phrase] = min(3, phrase_tf[phrase] + 1)
                    previous = piece
    return {"tf": dict(tf), "length": length, "phrases": dict(phrase_tf)}


class _SearchIndex:
    """Length-normalized, fielded BM25 statistics over transient tool-pair features."""

    def __init__(self, terms, phrases, *, include_match_fields=False):
        self.terms = terms
        self.phrases = phrases
        self.include_match_fields = include_match_fields
        self.documents = 0
        self.action_length = 0
        self.result_length = 0
        self.action_df = Counter()
        self.result_df = Counter()
        self.any_df = Counter()
        self.candidates = {}
        self.ambiguous_ids = set()

    def add(self, call, action, result, session_rank, source, session_id):
        self.documents += 1
        self.action_length += action["length"]
        self.result_length += result["length"]
        action_terms = set(action["tf"])
        result_terms = set(result["tf"])
        self.action_df.update(action_terms)
        self.result_df.update(result_terms)
        self.any_df.update(action_terms | result_terms)
        matched = action_terms | result_terms
        if not matched:
            return
        call_id = call["call_id"]
        if call_id not in self.candidates:
            if len(self.candidates) >= MAX_SEARCH_IDS:
                raise d42.ToolResultError("search match count exceeds its bounded limit; narrow the query")
            self.candidates[call_id] = {
                **call,
                "source": source,
                "session_id": session_id,
                "_action": action,
                "_result": result,
                "_session_rank": session_rank,
                "query_match_count": len(matched),
                "query_term_count": len(self.terms),
            }

    def _idf(self, term, frequencies):
        df = frequencies.get(term, 0)
        return math.log1p((self.documents - df + 0.5) / (df + 0.5))

    def _bm25(self, field, average, frequencies):
        score = 0.0
        length = field["length"]
        norm = 1.2 * (1 - 0.75 + 0.75 * length / (average or 1.0))
        for term, tf in field["tf"].items():
            score += self._idf(term, frequencies) * tf * 2.2 / (tf + norm)
        return score

    def ranked(self):
        if not self.documents:
            return []
        average_action = self.action_length / self.documents
        average_result = self.result_length / self.documents
        total_idf = sum(self._idf(term, self.any_df) for term in self.terms)
        ranked = []
        for call_id, candidate in self.candidates.items():
            action, result = candidate.pop("_action"), candidate.pop("_result")
            matched = set(action["tf"]) | set(result["tf"])
            coverage = math.fsum(self._idf(term, self.any_df) for term in matched) / (total_idf or 1.0)
            score = 2.0 * self._bm25(action, average_action, self.action_df)
            score += self._bm25(result, average_result, self.result_df)
            score += 1.5 * coverage
            if action["tf"] and result["tf"]:
                score += 0.25 * coverage
            for phrase, count in action["phrases"].items():
                phrase_idf = sum(self._idf(term, self.any_df) for term in phrase) / 2
                # One exact pair contributes the weight of two individual action terms.
                score += 4.0 * phrase_idf * min(count, 2)
            for phrase, count in result["phrases"].items():
                phrase_idf = sum(self._idf(term, self.any_df) for term in phrase) / 2
                score += 0.35 * phrase_idf * min(count, 2)
            candidate["rank_score"] = round(score * 1_000_000)
            if self.include_match_fields:
                candidate["action_query_match_count"] = len(set(action["tf"]) & set(self.terms))
                candidate["result_query_match_count"] = len(set(result["tf"]) & set(self.terms))
            ranked.append((call_id, candidate))
        ranked.sort(
            key=lambda item: (
                -item[1]["rank_score"],
                item[1]["_session_rank"],
                -_ref_line(item[1]["result_ref"]),
                item[1]["source"],
                item[1]["session_id"],
                item[0],
            )
        )
        return ranked


class _SessionCollector:
    """Retain pair metadata and query-token features; event bodies live only during callbacks."""

    def __init__(
        self,
        terms=(),
        phrases=(),
        project_counts=None,
        project_event_count=None,
        search_index=None,
        session_rank=0,
        source=None,
        session_id=None,
    ):
        self.terms = terms
        self.phrases = phrases
        self.project_counts = project_counts
        self.project_event_count = project_event_count
        self.search_index = search_index
        self.session_rank = session_rank
        self.source = source
        self.session_id = session_id
        self.calls = {}

    def consume(self, event):
        if event.get("error_flag_malformed"):
            raise d42.ToolResultError("tool result contains a malformed explicit error marker")
        if self.project_event_count is not None:
            self.project_event_count[0] += 1
            if self.project_event_count[0] > MAX_PROJECT_EVENTS:
                raise d42.ToolResultError("project tool-event count exceeds the bounded observation search limit")
        call_id = event.get("call_id")
        if not isinstance(call_id, str) or not d42.CALL_ID_RE.fullmatch(call_id):
            return
        state = self.calls.setdefault(
            call_id,
            {"actions": 0, "results": 0, "action": None, "result": None},
        )
        if self.project_counts is not None:
            counts = self.project_counts.setdefault(call_id, [0, 0])
            counts[0 if event["kind"] == "action" else 1] += 1
        if event["kind"] == "action":
            state["actions"] += 1
            if state["actions"] == 1:
                state["action"] = {
                    "shape": {
                        "has_value": event["has_value"],
                        "family": event.get("family"),
                        "order": event["order"],
                    },
                    "ref": event["ref"],
                    "tool": _safe_tool(event["tool"]),
                    "features": _text_features((event.get("tool"), event.get("value")), self.terms, self.phrases)
                    if self.terms
                    else None,
                }
            return

        state["results"] += 1
        if state["results"] == 1:
            status = _explicit_exit_status(event)
            state["result"] = {
                "shape": {
                    "has_value": event["has_value"],
                    "family": event.get("family"),
                    "order": event["order"],
                },
                "ref": event["ref"],
                "result_bytes": _result_size(event),
                "result_kind": _result_kind(event.get("value")),
                "error_flag": _error_state(event, status),
                "exit_status": status,
                "features": _text_features((event.get("value"), event.get("extra")), self.terms, self.phrases)
                if self.terms
                else None,
            }

    def finish(self):
        calls = []
        for call_id, state in self.calls.items():
            action, result = state["action"], state["result"]
            complete = (
                state["actions"] == 1
                and state["results"] == 1
                and action is not None
                and result is not None
                and d42._complete_pair(action["shape"], result["shape"])
            )
            if not complete:
                if self.search_index and _has_terms(action, result):
                    self.search_index.ambiguous_ids.add(call_id)
                continue
            call = {
                "call_id": call_id,
                "action_ref": action["ref"],
                "result_ref": result["ref"],
                "tool": action["tool"],
                "result_bytes": result["result_bytes"],
                "result_kind": result["result_kind"],
                "error_flag": result["error_flag"],
                "exit_status": result["exit_status"],
            }
            calls.append(call)
            if self.search_index:
                self.search_index.add(
                    call,
                    action["features"],
                    result["features"],
                    self.session_rank,
                    self.source,
                    self.session_id,
                )
        calls.sort(key=lambda call: _ref_line(call["result_ref"]), reverse=True)
        return calls


def _has_terms(action, result):
    return any(event is not None and event.get("features") and event["features"]["tf"] for event in (action, result))


def _ref_line(ref):
    match = re.search(r" line:([0-9]+)", ref)
    return int(match.group(1)) if match else 0


def _recent_key(candidate):
    row = candidate["row"]
    end = row.get("end")
    start = row.get("start")
    stamp = end if isinstance(end, str) else start if isinstance(start, str) else ""
    return stamp[:40], candidate["source"], candidate["id"]


def _serialize_store(scope_id, sessions):
    payload = {"schema": SCHEMA, "scope_id": scope_id, "sessions": sessions}
    raw = _json_bytes(payload)
    _validate_store(payload)
    if len(raw) > MAX_STORE_BYTES:
        raise d42.ToolResultError("compact observation index exceeds its bounded write limit")
    return payload, raw


def _flatten_observations(sessions, limit):
    rows = []
    for session in sessions:
        for call in session["calls"]:
            rows.append({"source": session["source"], "session_id": session["session_id"], **call})
            if len(rows) >= limit:
                return rows
    return rows


def _refresh_impl(cfg, mode, query=None, limit=10, *, include_source_digest=False, include_match_fields=False):
    if mode not in {"update", "read", "search"}:
        raise d42.ToolResultError("unsupported observation operation")
    if (
        not isinstance(include_source_digest, bool)
        or not isinstance(include_match_fields, bool)
        or ((include_source_digest or include_match_fields) and mode != "search")
    ):
        raise d42.ToolResultError("source digests and match fields are available only for explicit search verification")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_SEARCH_LIMIT:
        raise d42.ToolResultError(f"limit must be between 1 and {MAX_SEARCH_LIMIT}")
    terms, phrases = _query_terms(query) if mode == "search" else ((), ())
    work_dir = _safe_work_dir(cfg)
    scope_id = _scope_id(cfg)
    store_path = work_dir / STORE_NAME
    previous = _read_store(store_path)
    same_scope = previous is not None and previous["schema"] == SCHEMA and previous["scope_id"] == scope_id
    previous_sessions = (
        {(item["source"], item["session_id"]): item for item in previous["sessions"]} if same_scope else {}
    )

    roots = d42._source_roots(cfg)
    rows = d42._read_index(work_paths(cfg)["sessions_index"])
    candidates = sorted(d42._selected_sessions(cfg, rows, roots), key=_recent_key, reverse=True)
    recent = {(item["source"], item["id"]) for item in candidates[:MAX_SESSIONS]}
    stored_sessions = []
    rebuilt_sessions = 0
    reused_sessions = 0
    search_counts = {} if mode == "search" else None
    search_event_count = [0] if mode == "search" else None
    search_index = _SearchIndex(terms, phrases, include_match_fields=include_match_fields) if mode == "search" else None
    source_digests = {} if mode == "search" and include_source_digest else None
    scanned_sessions = 0

    for session_rank, candidate in enumerate(candidates):
        source, sid, row = candidate["source"], candidate["id"], candidate["row"]
        key = (source, sid)
        old = previous_sessions.get(key)
        keep = key in recent
        if mode != "search" and not keep:
            continue
        provenance = _provenance_digest(candidate)
        cache_matches_source = old is not None and old["provenance_digest"] == provenance

        if mode == "search":
            collector = _SessionCollector(
                terms,
                phrases,
                project_counts=search_counts,
                project_event_count=search_event_count,
                search_index=search_index,
                session_rank=session_rank,
                source=source,
                session_id=sid,
            )
            _, digest = d42._read_transcript(candidate, None, return_digest=True, event_callback=collector.consume)
            if source_digests is not None:
                source_digests[(source, sid)] = digest
            scanned_sessions += 1
            calls = collector.finish()
            unchanged = (
                keep and cache_matches_source and old["raw_size"] == row["raw_size"] and old["source_digest"] == digest
            )
            if keep:
                if unchanged:
                    calls = old["calls"]
                    reused_sessions += 1
                else:
                    rebuilt_sessions += 1
        elif keep and cache_matches_source:
            digest = d42._digest_transcript(candidate)
            scanned_sessions += 1
            unchanged = old["raw_size"] == row["raw_size"] and old["source_digest"] == digest
            if unchanged:
                calls = old["calls"]
                reused_sessions += 1
            else:
                collector = _SessionCollector()
                _, parsed_digest = d42._read_transcript(
                    candidate, None, return_digest=True, event_callback=collector.consume
                )
                scanned_sessions += 1
                if parsed_digest != digest:
                    raise d42.ToolResultError("source changed during incremental observation refresh; retry")
                calls = collector.finish()
                rebuilt_sessions += 1
        else:
            collector = _SessionCollector()
            _, digest = d42._read_transcript(candidate, None, return_digest=True, event_callback=collector.consume)
            scanned_sessions += 1
            calls = collector.finish()
            rebuilt_sessions += 1

        if keep:
            stored_calls = calls[:MAX_CALLS_PER_SESSION]
            stored_sessions.append(_make_session(scope_id, candidate, digest, stored_calls))

    # Search candidates are transient. An ID is shown only when it forms one complete pair
    # across the entire current project snapshot, matching D42's exact lookup rules.
    matches = []
    suppressed = set(search_index.ambiguous_ids) if search_index else set()
    if mode == "search":
        for call_id, candidate in search_index.ranked():
            counts = search_counts.get(call_id, [0, 0])
            if counts != [1, 1]:
                suppressed.add(call_id)
            else:
                candidate.pop("_session_rank", None)
                if source_digests is not None:
                    candidate["source_digest"] = source_digests[(candidate["source"], candidate["session_id"])]
                matches.append(candidate)
        matches = matches[:limit]

    store, store_bytes = _serialize_store(scope_id, stored_sessions)
    old_keys = set(previous_sessions)
    new_keys = {(item["source"], item["session_id"]) for item in stored_sessions}
    removed_sessions = len(old_keys - new_keys) if same_scope else len(previous["sessions"]) if previous else 0
    old_bytes = None
    if previous is not None and same_scope:
        old_bytes = _json_bytes(previous)
    if old_bytes != store_bytes:
        _atomic_publish(store_path, store_bytes)

    refresh = {
        "eligible_sessions": len(candidates),
        "scanned_sessions": scanned_sessions,
        "indexed_sessions": len(stored_sessions),
        "reused_sessions": reused_sessions,
        "rebuilt_sessions": rebuilt_sessions,
        "removed_sessions": removed_sessions,
        "stored_observations": sum(len(session["calls"]) for session in stored_sessions),
        "store_bytes": len(store_bytes),
    }
    if mode == "update":
        return {"schema": REPORT_SCHEMA, "mode": mode, **refresh}
    if mode == "read":
        return {
            "schema": REPORT_SCHEMA,
            "mode": mode,
            **refresh,
            "observations": _flatten_observations(stored_sessions, limit),
        }
    return {
        "schema": REPORT_SCHEMA,
        "mode": mode,
        **refresh,
        "matches": matches,
        "suppressed_ambiguous": len(suppressed),
        "match_scope": "unique complete action/result pairs in the current indexed project snapshot",
        "content_note": "Search reads untrusted transcript values transiently; output contains no excerpts or bodies.",
    }


def _format_report(report):
    try:
        rendered = d42._escape_unsafe_json(
            json.dumps(report, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)
        )
        size = len((rendered + "\n").encode("utf-8"))
    except (TypeError, ValueError, RecursionError, UnicodeEncodeError):
        raise d42.ToolResultError("observation report could not be serialized safely") from None
    if size > MAX_OUTPUT_BYTES:
        raise d42.ToolResultError("observation report exceeds its bounded output limit")
    return rendered


def _worker_config(cfg):
    try:
        project = cfg["project"]
        sources = cfg.get("sources", {})
        work_dir = Path(project["work_dir"]).absolute()
        request = {
            "project": {
                "work_dir": os.fspath(work_dir),
                "roots": project.get("roots", []),
                "exclude_cwd": project.get("exclude_cwd", []),
                "exclude_ids": project.get("exclude_ids", []),
            },
            "sources": {key: os.fspath(sources[key]) for key in d42.SOURCE_KEYS if sources.get(key)},
        }
        payload = _json_bytes(request)
    except (KeyError, TypeError, ValueError, OSError):
        raise d42.ToolResultError(
            "observations require valid project roots, work directory and provider sources"
        ) from None
    if len(payload) > WORKER_REQUEST_BYTES:
        raise d42.ToolResultError("observation worker request exceeds its bounded size")
    return payload


def _run_worker(cfg, mode, *, query=None, limit=10, include_source_digest=False, include_match_fields=False):
    payload = _worker_config(cfg)
    request = {
        "cfg": json.loads(payload),
        "mode": mode,
        "query": query,
        "limit": limit,
        "include_source_digest": include_source_digest,
        "include_match_fields": include_match_fields,
    }
    raw_request = _json_bytes(request)
    if len(raw_request) > WORKER_REQUEST_BYTES:
        raise d42.ToolResultError("observation worker request exceeds its bounded size")
    package_root = Path(__file__).resolve().parent.parent
    worker_code = (
        "import sys\n"
        f"sys.path.insert(0, {os.fspath(package_root)!r})\n"
        "from atlaslib.observations import _worker_main\n"
        "raise SystemExit(_worker_main())\n"
    )
    try:
        process = subprocess.Popen(
            [sys.executable, "-B", "-c", worker_code],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=package_root,
        )
    except OSError:
        raise d42.ToolResultError("could not start the bounded observation worker") from None
    try:
        stdout, _ = process.communicate(input=raw_request, timeout=WORKER_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise d42.ToolResultError(
            f"observation source scan exceeded {WORKER_TIMEOUT_SECONDS} seconds; narrow project.roots and retry"
        ) from None
    if len(stdout) > MAX_OUTPUT_BYTES:
        raise d42.ToolResultError("observation worker output exceeded its bounded size")
    response = d42._json_line(stdout, "observation worker response")
    if not isinstance(response, dict):
        raise d42.ToolResultError("observation worker returned an invalid response")
    if process.returncode != 0:
        error = response.get("error")
        raise d42.ToolResultError(error if isinstance(error, str) else "observation scan failed safely")
    if response.get("schema") != REPORT_SCHEMA or response.get("mode") != mode:
        raise d42.ToolResultError("observation worker returned an invalid report")
    return response


def _worker_main():
    try:
        raw = sys.stdin.buffer.read(WORKER_REQUEST_BYTES + 1)
        if len(raw) > WORKER_REQUEST_BYTES:
            raise d42.ToolResultError("observation worker request exceeds its bounded size")
        request = d42._json_line(raw, "observation worker request")
        if not isinstance(request, dict) or not isinstance(request.get("cfg"), dict):
            raise d42.ToolResultError("observation worker request is invalid")
        cfg = request["cfg"]
        if not isinstance(cfg.get("project"), dict) or not isinstance(cfg.get("sources"), dict):
            raise d42.ToolResultError("observation worker request is invalid")
        cfg["project"]["work_dir"] = Path(cfg["project"]["work_dir"])
        report = _refresh_impl(
            cfg,
            request.get("mode"),
            request.get("query"),
            request.get("limit", 10),
            include_source_digest=request.get("include_source_digest", False),
            include_match_fields=request.get("include_match_fields", False),
        )
        rendered = _format_report(report)
        status = 0
    except d42.ToolResultError as exc:
        rendered = json.dumps({"error": str(exc)}, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
        status = 1
    except Exception:
        rendered = json.dumps({"error": "observation worker failed safely"}, separators=(",", ":"))
        status = 1
    sys.stdout.buffer.write(rendered.encode("utf-8"))
    return status


def update_observations(cfg):
    """Refresh the compact project observation index through a bounded one-shot worker."""
    return _run_worker(cfg, "update")


def read_observations(cfg, limit=10):
    """Refresh and return recent compact observations, without transcript bodies."""
    return _run_worker(cfg, "read", limit=limit)


def search_observations(cfg, query, limit=10, *, include_source_digest=False, include_match_fields=False):
    """Rank action/result pairs by lexical relevance without persisting query matches."""
    return _run_worker(
        cfg,
        "search",
        query=query,
        limit=limit,
        include_source_digest=include_source_digest,
        include_match_fields=include_match_fields,
    )


def cmd_observations(cfg, args):
    """CLI adapter for opt-in D43 update, read and search operations."""
    from contextlib import redirect_stderr, redirect_stdout
    from io import StringIO

    from atlaslib.extract import cmd_extract

    if args.observation_mode in {"read", "search"} and not 1 <= args.limit <= MAX_SEARCH_LIMIT:
        print(f"observations: limit must be between 1 and {MAX_SEARCH_LIMIT}", file=sys.stderr)
        return 1
    if args.observation_mode == "search":
        try:
            _query_terms(" ".join(args.query))
        except d42.ToolResultError as exc:
            print(f"observations: {exc}", file=sys.stderr)
            return 1

    try:
        # Refresh the normal project index before observing it. Keep this opt-in command's output compact.
        extraction_warnings = StringIO()
        with redirect_stdout(StringIO()), redirect_stderr(extraction_warnings):
            extracted = cmd_extract(cfg, Namespace(force=False))
        if extracted not in (None, 0):
            raise d42.ToolResultError("normal session extraction did not complete; observations were not updated")
        if extraction_warnings.getvalue():
            raise d42.ToolResultError(
                "normal session extraction reported incomplete sources; observations were not updated"
            )
        if args.observation_mode == "update":
            report = update_observations(cfg)
        elif args.observation_mode == "read":
            report = read_observations(cfg, args.limit)
        else:
            report = search_observations(cfg, " ".join(args.query), args.limit)
        rendered = _format_report(report) + "\n"
    except d42.ToolResultError as exc:
        print(f"observations: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError):
        print("observations: project extraction or refresh failed safely", file=sys.stderr)
        return 1
    if hasattr(sys.stdout, "buffer"):
        sys.stdout.buffer.write(rendered.encode("utf-8"))
    else:
        sys.stdout.write(rendered)
    return 0

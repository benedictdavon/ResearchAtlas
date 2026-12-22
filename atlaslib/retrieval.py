"""Opt-in multi-strategy retrieval with source checks (D47)."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from atlaslib import publication, temporal
from atlaslib.core import _iso, path_regex, work_paths
from atlaslib.find import BM25, md_sections, query_tokens, snippet, tokens
from atlaslib.instructions import indexed_user_sections
from atlaslib.observations import MAX_SEARCH_LIMIT, search_observations
from atlaslib.sources import SOURCES
from atlaslib.tool_results import (
    MAX_BATCH_VERIFY_IDS,
    MAX_TOTAL_BYTES,
    MAX_TRANSCRIPT_BYTES,
    ToolResultError,
    _read_index,
    _selected_sessions,
    _source_roots,
    verify_tool_results,
)

SCHEMA = "researchatlas.retrieval.v1"
DEFAULT_BUDGET = 16_000
MIN_BUDGET = 256
MAX_BUDGET = 65_536
MAX_QUERY_BYTES = 8_192
MAX_QUERY_TERMS = 128
MAX_ROOT_SESSIONS = 100
MAX_SESSION_RESULTS = 2_000
MAX_FACT_GROUPS = 512
MAX_FACT_CITATIONS = 512
MAX_KNOWLEDGE_FILE_BYTES = 4 * 1024 * 1024
MAX_KNOWLEDGE_BYTES = 32 * 1024 * 1024
MAX_FILE_CITATION_BYTES = 8 * 1024 * 1024
MAX_WORKER_REQUEST_BYTES = 1024 * 1024
MAX_WORKER_OUTPUT_BYTES = 1024 * 1024
WORKER_TIMEOUT_SECONDS = 150
RRF_BASE = 1_000_000
ACTION_INTENT = frozenset(
    "add call check create delete execute find inspect list open read retrieve run search show test write".split()
)
RESULT_INTENT = frozenset("answer output result returned status value error found".split())
FILE_CITATION_RE = re.compile(r"^\[file:([^\]]+)\]$")
TOOL_CITATION_RE = re.compile(r"^\[tool-result:([A-Za-z0-9_.:-]{1,200})\]$")
SESSION_SECTION_CITATION_RE = re.compile(r"^\[(codex|claude):([A-Za-z0-9_.-]{4,128})#([1-9][0-9]{0,8})\]$")
SESSION_DATE_CITATION_RE = re.compile(r"^\[(codex|claude):([A-Za-z0-9_.-]{4,128}) (\d{4}-\d\d-\d\d)\]$")


class RetrievalError(ValueError):
    """A requested retrieval or evidence check could not be completed safely."""


def _json_line(value):
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    except (TypeError, ValueError, RecursionError, UnicodeEncodeError):
        raise RetrievalError("retrieval report could not be serialized safely") from None


def _validate_budget(budget):
    if isinstance(budget, bool) or not isinstance(budget, int) or not MIN_BUDGET <= budget <= MAX_BUDGET:
        raise RetrievalError(f"budget must be between {MIN_BUDGET} and {MAX_BUDGET} UTF-8 bytes")


def _is_redirect(info):
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & reparse)


def _stable_read(path, *, limit, expected_parent=None):
    """Read one non-redirected regular file and reject a concurrent replacement or rewrite."""
    path = Path(path)
    try:
        before = path.lstat()
        if _is_redirect(before) or not stat.S_ISREG(before.st_mode):
            raise RetrievalError("evidence source is redirected or is not a regular file")
        _check_parent_chain(path)
        if expected_parent is not None:
            parent = Path(expected_parent).resolve(strict=True)
            if path.resolve(strict=True).parent != parent:
                raise RetrievalError("evidence source resolves outside its expected directory")
        if before.st_size > limit:
            raise RetrievalError("evidence source exceeds its bounded read limit")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags)
        with os.fdopen(fd, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not _same_stat(before, opened):
                raise RetrievalError("evidence source changed while opening")
            data = stream.read(limit + 1)
            after = os.fstat(stream.fileno())
        if len(data) > limit:
            raise RetrievalError("evidence source exceeds its bounded read limit")
        if not _same_stat(opened, after) or not _same_stat(after, path.lstat()):
            raise RetrievalError("evidence source changed while reading")
        return data
    except RetrievalError:
        raise
    except (OSError, ValueError):
        raise RetrievalError("evidence source is missing or unavailable") from None


def _same_stat(left, right):
    return (
        left.st_size == right.st_size
        and left.st_mtime_ns == right.st_mtime_ns
        and getattr(left, "st_ino", None) == getattr(right, "st_ino", None)
        and getattr(left, "st_dev", None) == getattr(right, "st_dev", None)
    )


def _check_parent_chain(path):
    """Reject a redirected directory anywhere in the path, including Windows junctions."""
    absolute = Path(os.path.abspath(path))
    current = Path(absolute.anchor)
    for part in absolute.parts[1:-1]:
        current = current / part
        info = current.lstat()
        if _is_redirect(info) or not stat.S_ISDIR(info.st_mode):
            raise RetrievalError("evidence path contains a redirected or non-directory parent")


def _query(query):
    if not isinstance(query, str) or not query.strip():
        raise RetrievalError("search query must not be empty")
    try:
        size = len(query.encode("utf-8"))
    except UnicodeEncodeError:
        raise RetrievalError("search query is not valid UTF-8 text") from None
    if size > MAX_QUERY_BYTES:
        raise RetrievalError(f"search query exceeds {MAX_QUERY_BYTES} UTF-8 bytes")
    terms = query_tokens([query])
    if not terms:
        raise RetrievalError("search query has no searchable terms")
    if len(terms) > MAX_QUERY_TERMS:
        raise RetrievalError(f"search query exceeds {MAX_QUERY_TERMS} terms")
    return tuple(dict.fromkeys(terms))


def _normalize_strategies(strategies):
    allowed = ("knowledge", "sessions", "observations", "facts")
    if strategies is None:
        strategies = ("knowledge", "sessions")
    if isinstance(strategies, str):
        strategies = (strategies,)
    try:
        normalized = tuple(dict.fromkeys(strategies))
    except TypeError:
        raise RetrievalError("strategies must be a sequence of strategy names") from None
    if not normalized or any(item not in allowed for item in normalized):
        raise RetrievalError(f"strategies must be selected from: {', '.join(allowed)}")
    return tuple(item for item in allowed if item in normalized)


def _section_docs(cfg):
    directory = Path(cfg["project"]["knowledge_dir"])
    try:
        info = directory.lstat()
        if _is_redirect(info) or not stat.S_ISDIR(info.st_mode):
            raise RetrievalError("knowledge directory is redirected or is not a directory")
    except FileNotFoundError:
        return []
    except OSError:
        raise RetrievalError("knowledge directory is unavailable") from None
    docs = []
    total = 0
    for path in sorted(directory.glob("*.md"), key=lambda item: item.name.casefold()):
        raw = _stable_read(path, limit=MAX_KNOWLEDGE_FILE_BYTES, expected_parent=directory)
        total += len(raw)
        if total > MAX_KNOWLEDGE_BYTES:
            raise RetrievalError("project knowledge exceeds its bounded search size")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise RetrievalError(f"knowledge file {path.name!r} is not valid UTF-8") from None
        lines = text.splitlines()
        rel = Path(os.path.relpath(path, cfg["home"])).as_posix()
        for start, heading, body in md_sections(lines):
            full_text = " ".join([*heading, *(line for _, line in body)])
            docs.append(
                {
                    "source_key": f"knowledge:{rel}:{start}",
                    "citation": f"[file:{rel}:{start}]",
                    "file": rel,
                    "line": start,
                    "heading": heading[1:] if len(heading) > 1 else heading,
                    "body": body,
                    "text": full_text,
                }
            )
    return docs


def _precision(text, terms, query):
    found = set(tokens(text))
    count = len(found.intersection(terms))
    complete = bool(terms) and set(terms).issubset(found)
    phrase = " ".join(tokens(query))
    folded = " ".join(tokens(text))
    exact_phrase = bool(phrase) and f" {phrase} " in f" {folded} "
    mode = "phrase" if exact_phrase else "all_terms" if complete else "lexical"
    return count, complete, exact_phrase, mode


def _score_documents(docs, query, terms):
    token_docs = [tokens(doc["text"]) for doc in docs]
    model = BM25(token_docs)
    ranked = []
    for index, doc in enumerate(docs):
        matched, complete, phrase, mode = _precision(doc["text"], terms, query)
        lexical = model.score(index, terms)
        if not matched or lexical <= 0:
            continue
        # Precision signals order candidates within one strategy; fusion later compares ranks only.
        score = int(round(lexical * 100_000)) + matched * 1_000
        score += 2_000_000 if complete else 0
        score += 2_000_000 if phrase else 0
        ranked.append((score, doc, matched, mode))
    ranked.sort(key=lambda item: (-item[0], item[1]["source_key"]))
    return ranked


def _best_excerpt(doc, terms):
    candidates = [(len(set(tokens(line)) & set(terms)), number, line) for number, line in doc["body"]]
    candidates = [item for item in candidates if item[0]]
    if candidates:
        _, number, text = max(candidates, key=lambda item: (item[0], -item[1]))
        return number, snippet(text, terms)
    return doc["line"], snippet(doc["text"], terms)


def _stable_id(kind, identity):
    digest = hashlib.sha256(f"{kind}\0{identity}".encode()).hexdigest()[:20]
    return f"{kind}-{digest}"


def _result(kind, identity, citation, score, mode, text, source_check, **fields):
    content_key = json.dumps(fields.get("payload", text), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return {
        "id": _stable_id(kind, f"{identity}\0{content_key}"),
        "strategy": kind,
        "strategies": [kind],
        "rank_score": score,
        "_route_scores": {kind: score},
        "match": {"mode": mode},
        "citation": citation,
        "evidence_status": source_check,
        "claim_status": "unverified",
        "text": text,
        **fields,
    }


def _knowledge_results(cfg, query, terms):
    docs = _section_docs(cfg)
    out = []
    for score, doc, _matched, mode in _score_documents(docs, query, terms):
        line, excerpt = _best_excerpt(doc, terms)
        citation = f"[file:{doc['file']}:{line}]"
        out.append(
            _result(
                "knowledge",
                f"{doc['source_key']}:{line}",
                citation,
                score,
                mode,
                excerpt,
                {
                    "status": "verified_current_source",
                    "method": "opened the cited knowledge file and matched its current line",
                    "claim_verified": False,
                },
                heading=doc["heading"],
                location={"file": doc["file"], "line": line},
            )
        )
    return out


def _safe_session_text(cfg, turns):
    """Rebuild matched D35 root sessions from current raw sources and compare the complete condensed body."""
    wp = work_paths(cfg)
    rows = _read_index(wp["sessions_index"])
    roots = _source_roots(cfg)
    candidates = _selected_sessions(cfg, rows, roots)
    candidates = {
        (item["source"], item["id"]): item
        for item in candidates
        if item["row"].get("kind") == "root" and item["row"].get("selected_by") == "cwd"
    }
    needed = {(turn["provider"], turn["session_id"]) for turn in turns}
    if len(needed) > MAX_ROOT_SESSIONS:
        raise RetrievalError(f"session matches span more than {MAX_ROOT_SESSIONS} root sessions; narrow the query")
    total = sum(candidates[key]["stat"].st_size for key in needed if key in candidates)
    if total > MAX_TOTAL_BYTES:
        raise RetrievalError("matching session sources exceed the bounded verification read limit")

    paths = []
    for key in sorted(needed):
        candidate = candidates.get(key)
        if candidate is None:
            raise RetrievalError("matching session evidence is missing, excluded or outside the configured project")
        paths.append(candidate)

    ctx = {
        "rx": path_regex(cfg["paths"]["roots"]),
        "rx_proj": path_regex(cfg["project"]["roots"]),
        "lim": cfg["limits"],
        "codex_by_id": {},
        "codex_names": {},
    }
    output = {}
    for candidate in paths:
        row = candidate["row"]
        source, sid = candidate["source"], candidate["id"]
        module = SOURCES[source]
        meta = {}
        if source == "codex":
            meta = module.codex_meta(candidate["resolved"])
            if (
                not isinstance(meta, dict)
                or module.codex_class(meta) != "root"
                or module.session_identity(meta, candidate["resolved"])[0] != sid
            ):
                raise RetrievalError("indexed Codex source identity changed; run extract and retry")
            if meta.get("cwd") != row.get("cwd"):
                raise RetrievalError("indexed Codex working directory changed; run extract and retry")
        elif source == "claude":
            current_cwd = module.claude_first_cwd(candidate["resolved"])
            if current_cwd != row.get("cwd"):
                raise RetrievalError("indexed Claude working directory changed; run extract and retry")
        parsed = {
            "source": source,
            "kind": "root",
            "id": sid,
            "short": row.get("short_id"),
            "path": candidate["resolved"],
            "parent_id": None,
            "cwd": row.get("cwd"),
            "meta": meta,
        }
        condensed_path = wp["sessions_dir"] / f"{source}_{row.get('short_id')}.md"
        if (
            condensed_path.is_symlink()
            or not isinstance(row.get("condensed_path"), str)
            or Path(row["condensed_path"]).name != condensed_path.name
        ):
            raise RetrievalError("indexed session citation is missing or redirected")
        try:
            condensed = _stable_read(
                condensed_path,
                limit=MAX_TRANSCRIPT_BYTES,
                expected_parent=wp["sessions_dir"],
            ).decode("utf-8")
        except UnicodeDecodeError:
            raise RetrievalError("indexed session citation is not valid UTF-8") from None
        _, separator, _ = condensed.partition("\n\n")
        if not separator or not condensed.startswith(f"# {source}:{row.get('short_id')} "):
            raise RetrievalError("indexed session header is invalid or tampered")
        with tempfile.TemporaryDirectory(prefix="researchatlas-d47-") as temp_dir:
            body_path = Path(temp_dir) / "body.md"
            parsed_state = module.condense(parsed, ctx, body_path)
            try:
                rebuilt_body = body_path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                raise RetrievalError("current session source could not be recondensed") from None
        try:
            if not _same_stat(candidate["stat"], candidate["path"].stat()):
                raise RetrievalError("indexed session source changed during verification; run extract and retry")
        except OSError:
            raise RetrievalError("indexed session source disappeared during verification") from None
        current_metadata = {
            "cwd": parsed_state.get("cwd"),
            "start": _iso(parsed_state["start"]) if parsed_state.get("start") else None,
            "end": _iso(parsed_state["end"]) if parsed_state.get("end") else None,
            "n_user_msgs": parsed_state.get("n_user"),
            "cli_version": parsed_state.get("cli") or meta.get("cli_version"),
        }
        indexed_metadata = {key: row.get(key) for key in current_metadata}
        parsed_t3 = parsed_state.get("t3") or {}
        current_diagnostics = {}
        if any(parsed_t3.get(key) for key in ("inline", "replayed", "ambiguous", "unattributed")):
            current_diagnostics = {
                "t3_inline": parsed_t3["inline"],
                "t3_replayed_items": parsed_t3["replayed"],
                "t3_ambiguous": parsed_t3["ambiguous"],
                "t3_unattributed": parsed_t3["unattributed"],
                "notes": parsed_t3["notes"],
            }
        if indexed_metadata != current_metadata or row.get("diagnostics", {}) != current_diagnostics:
            raise RetrievalError("indexed session metadata differs from its current source; run extract and retry")
        _, separator, indexed_body = condensed.partition("\n\n")
        if not separator or indexed_body != rebuilt_body:
            raise RetrievalError("indexed session text differs from its current source; run extract and retry")
        output[(source, sid)] = {
            "status": "verified_current_source",
            "method": (
                "reparsed the configured root transcript and matched its D35 body and indexed time/scope metadata"
            ),
            "claim_verified": False,
            "handoff": row.get("diagnostics", {}),
        }
    return output


def _session_results(cfg, query, terms):
    try:
        turns = indexed_user_sections(
            cfg,
            include_copilot=False,
            include_cwd_also=False,
            apply_exclusions=True,
            strict=True,
        )
    except (OSError, ValueError) as exc:
        raise RetrievalError(f"indexed user evidence is unavailable: {exc}") from None
    docs = []
    for turn in turns:
        docs.append(
            {
                "turn": turn,
                "source_key": f"session:{turn['provider']}:{turn['session_id']}:{turn['section']}",
                "text": turn["text"],
            }
        )
    ranked = _score_documents(docs, query, terms)
    if len(ranked) > MAX_SESSION_RESULTS:
        raise RetrievalError(f"session search exceeds its {MAX_SESSION_RESULTS}-turn candidate limit; narrow the query")
    verified = _safe_session_text(cfg, [doc["turn"] for _, doc, _, _ in ranked]) if ranked else {}
    out = []
    for score, doc, matched, mode in ranked:
        turn = doc["turn"]
        source = turn["provider"]
        citation = f"[{source}:{turn['session_id']}#{turn['section']}]"
        source_check = verified[(source, turn["session_id"])]
        excerpt = snippet(" ".join(turn["text"].split()), terms)
        out.append(
            _result(
                "sessions",
                doc["source_key"],
                citation,
                score,
                mode,
                excerpt,
                source_check,
                session={
                    "provider": source,
                    "id": turn["session_id"],
                    "section": turn["section"],
                    "timestamp": turn["stamp"],
                    "scope": "root session selected by cwd under project.roots",
                    "source_role": turn["source_role"],
                    "boundary": "D35",
                    "handoff": turn.get("handoff", {}),
                },
                match={"mode": mode, "matched_terms": matched, "query_terms": len(terms)},
            )
        )
    return out


def _json_text(value):
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError, RecursionError, UnicodeEncodeError):
        return str(value)


def _observation_results(cfg, query, *, tool_cache=None):
    try:
        report = search_observations(
            cfg,
            query,
            limit=MAX_SEARCH_LIMIT,
            include_source_digest=True,
            include_match_fields=True,
        )
    except (OSError, ValueError, ToolResultError) as exc:
        raise RetrievalError(f"tool observation search failed safely: {exc}") from None
    matches = report.get("matches")
    if not isinstance(matches, list):
        raise RetrievalError("tool observation search returned an invalid report")
    terms = _query(query)
    normalized = set(terms)
    action_intent = bool(normalized.intersection(ACTION_INTENT))
    result_intent = bool(normalized.intersection(RESULT_INTENT))
    call_ids = [item.get("call_id") for item in matches if isinstance(item, dict)]
    call_ids = list(dict.fromkeys(item for item in call_ids if isinstance(item, str)))
    if tool_cache is None:
        tool_cache = {}
    try:
        missing_ids = [call_id for call_id in call_ids if call_id not in tool_cache]
        if missing_ids:
            tool_cache.update(verify_tool_results(cfg, missing_ids))
    except ToolResultError as exc:
        raise RetrievalError(f"tool observation source verification failed safely: {exc}") from None
    verified = {call_id: tool_cache[call_id] for call_id in call_ids if call_id in tool_cache}
    out = []
    rejected = 0
    for item in matches:
        call_id = item.get("call_id") if isinstance(item, dict) else None
        if not isinstance(call_id, str) or call_id not in verified:
            rejected += 1
            continue
        exact = verified[call_id]
        if exact.get("status") != "verified_current_source":
            rejected += 1
            continue
        for key in ("source", "session_id", "action_ref", "result_ref", "source_digest"):
            if item.get(key) != exact.get(key):
                raise RetrievalError(
                    "tool observation no longer matches its current exact source digest or references; retry search"
                )
        query_count = item.get("query_term_count")
        matched = item.get("query_match_count")
        action_hits = item.get("action_query_match_count")
        result_hits = item.get("result_query_match_count")
        if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in (query_count, matched)):
            raise RetrievalError("D43 observation search returned invalid unique-term counts")
        if any(
            isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in (action_hits, result_hits)
        ):
            raise RetrievalError("D43 observation search returned invalid field counts")
        if matched > query_count or action_hits > query_count or result_hits > query_count:
            raise RetrievalError("D43 observation search returned out-of-range field counts")
        focus = "action" if action_hits > result_hits else "result" if result_hits > action_hits else "mixed"
        # D43 counts each term once across fields. Intent gives a small field-specific bonus.
        aligned = max(action_hits if action_intent else 0, result_hits if result_intent else 0)
        route_score = int(item.get("rank_score", 0))
        score = (2_000_000 if matched == query_count else 0) + matched * 1_000 + aligned * 100 + route_score
        mode = "all_terms" if matched == query_count else "lexical"
        citation = f"[tool-result:{call_id}]"
        tool_name = item.get("tool") if isinstance(item.get("tool"), str) else "tool"
        result_kind = item.get("result_kind") if isinstance(item.get("result_kind"), str) else "unknown"
        result_bytes = item.get("result_bytes") if isinstance(item.get("result_bytes"), int) else 0
        # Both event locations share the tool's provider and session. Preserve line and block numbers.
        prefix = f"{item['source']}:{item['session_id']} "
        if not all(item[key].startswith(prefix) for key in ("action_ref", "result_ref")):
            raise RetrievalError("tool event references disagree with the verified session")
        out.append(
            _result(
                "observations",
                f"{item['source']}:{item['session_id']}:{call_id}",
                citation,
                score,
                mode,
                f"{tool_name} action; {result_kind} result, {result_bytes} bytes",
                {
                    "status": "verified_current_source",
                    "method": "pair, lines and digest",
                    "claim_verified": False,
                },
                tool={
                    "call_id": call_id,
                    "source": item["source"],
                    "session_id": item["session_id"],
                    "action_ref": item["action_ref"].removeprefix(prefix),
                    "result_ref": item["result_ref"].removeprefix(prefix),
                    "tool": tool_name,
                    "result_kind": result_kind,
                    "result_bytes": result_bytes,
                    "error_flag": item.get("error_flag"),
                    "exit_status": item.get("exit_status"),
                    "match_focus": focus,
                },
                match={"mode": mode, "matched_terms": matched, "query_terms": query_count},
            )
        )
    diagnostics = {
        "searched": len(matches),
        "batch_verified": len(out),
        "suppressed_ambiguous": report.get("suppressed_ambiguous", 0),
        "rejected_at_exact_lookup": rejected,
        "bodies_persisted": False,
    }
    return out, diagnostics


def _roots(cfg):
    project = cfg.get("project", {})
    configured = list(project.get("roots", []))
    configured.append(project["knowledge_dir"])
    values = []
    seen = set()
    for item in configured:
        if not isinstance(item, (str, os.PathLike)):
            raise RetrievalError("configured project roots are invalid")
        root = Path(os.path.abspath(item))
        key = os.path.normcase(os.path.normpath(os.fspath(root)))
        if key not in seen:
            seen.add(key)
            values.append(root)
    return values


def _inside(path, roots):
    for root in roots:
        try:
            path.relative_to(root)
            return True
        except ValueError:
            pass
    return False


def _parse_file_reference(raw_ref):
    file_part, marker, anchor = raw_ref.partition("#")
    line_number = None
    line_match = re.fullmatch(r"(.+):([0-9]+)", file_part)
    if line_match:
        file_part, raw_line = line_match.groups()
        line_number = int(raw_line)
        if line_number < 1:
            raise RetrievalError("file citation line must be a positive 1-based line number")
    if not file_part or "\x00" in file_part or (marker and not anchor.strip()):
        raise RetrievalError("malformed file citation")
    return file_part, line_number, anchor.strip() if marker else None


def _file_candidates(cfg, file_part):
    raw_path = Path(file_part)
    allowed_roots = _roots(cfg)
    if raw_path.is_absolute():
        possible = [raw_path]
    else:
        bases = [Path(cfg["home"]), *cfg["project"].get("roots", []), cfg["project"]["knowledge_dir"]]
        possible = [Path(base) / raw_path for base in bases]
    candidates = {}
    redirected = None
    for candidate in possible:
        absolute = Path(os.path.abspath(candidate))
        if not _inside(absolute, allowed_roots):
            continue
        # Only a candidate that exists can be evidence. A base that lacks the file (e.g. a project root under macOS's
        # /home symlink) must not reject a citation that resolves elsewhere; an existing file behind a redirect still
        # fails the parent-chain check below.
        if not os.path.lexists(absolute):
            continue
        try:
            _check_parent_chain(absolute)
            info = absolute.lstat()
        except FileNotFoundError:
            continue
        except RetrievalError as exc:
            redirected = str(exc)
            continue
        except OSError:
            continue
        if _is_redirect(info) or not stat.S_ISREG(info.st_mode):
            redirected = "cited file is redirected or is not a regular file"
            continue
        key = os.path.normcase(os.path.normpath(os.fspath(absolute)))
        candidates[key] = absolute
    if redirected:
        raise RetrievalError(redirected)
    if len(candidates) > 1:
        raise RetrievalError("file citation is ambiguous across configured project roots")
    if not candidates:
        raise RetrievalError("cited file is missing or outside configured project roots")
    return next(iter(candidates.values()))


def _verify_file_citation(cfg, citation, *, cache=None):
    match = FILE_CITATION_RE.fullmatch(citation)
    if not match:
        return {"status": "unverified", "reason": "unsupported citation format", "claim_verified": False}
    cache = cache if cache is not None else {"files": {}, "bytes": 0}
    try:
        file_part, line_number, anchor = _parse_file_reference(match.group(1))
        path = _file_candidates(cfg, file_part)
        key = os.path.normcase(os.path.normpath(os.fspath(path)))
        if key not in cache["files"]:
            raw = _stable_read(path, limit=MAX_FILE_CITATION_BYTES)
            cache["bytes"] += len(raw)
            if cache["bytes"] > MAX_KNOWLEDGE_BYTES:
                raise RetrievalError("verified file citations exceed their bounded total read size")
            cache["files"][key] = raw.decode("utf-8")
        lines = cache["files"][key].splitlines()
        if line_number is not None and line_number > len(lines):
            raise RetrievalError("cited line is outside the current file")
        if anchor is not None:
            anchor_slug = anchor.casefold()
            headings = {
                re.sub(r"[^a-z0-9 -]", "", line.lstrip("#").strip().casefold()).replace(" ", "-")
                for line in lines
                if re.match(r"^#{1,6}\s+", line)
            }
            if anchor_slug not in headings:
                raise RetrievalError("cited heading is missing from the current file")
        target = "file" if line_number is None else f"line {line_number} in the current file"
        if anchor is not None:
            target += " and the cited heading"
        return {
            "status": "verified_current_source",
            "method": f"opened the current non-redirected source and resolved the {target}",
            "freshness_note": "file citations carry no historical digest; only the current target is checked",
            "claim_verified": False,
        }
    except (RetrievalError, OSError, UnicodeDecodeError, ValueError) as exc:
        return {
            "status": "rejected",
            "reason": str(exc) or "cited file could not be read safely",
            "claim_verified": False,
        }


def _session_matches(citation, turns):
    exact = SESSION_SECTION_CITATION_RE.fullmatch(citation)
    if exact:
        provider, session_id, raw_section = exact.groups()
        section = int(raw_section)
        matches = [
            turn
            for turn in turns
            if turn["provider"] == provider and turn["session_id"] == session_id and turn["section"] == section
        ]
    else:
        legacy = SESSION_DATE_CITATION_RE.fullmatch(citation)
        if not legacy:
            return None, "unsupported session citation format"
        provider, prefix, date = legacy.groups()
        matches = [
            turn
            for turn in turns
            if turn["provider"] == provider and turn["session_id"].startswith(prefix) and turn["stamp"].startswith(date)
        ]
    if not matches:
        return None, "session citation is missing from current root USER sections"
    identities = {(turn["provider"], turn["session_id"]) for turn in matches}
    if len(identities) != 1:
        return None, "session citation is ambiguous"
    return matches, None


def _verify_citations(cfg, citations, *, allow_tool_scan, tool_cache=None):
    unique = sorted(set(citations))
    if len(unique) > MAX_FACT_CITATIONS:
        raise RetrievalError(f"fact evidence exceeds the {MAX_FACT_CITATIONS}-citation verification limit")
    checks = {}
    file_cache = {"files": {}, "bytes": 0}
    session_pending = {}
    tool_ids = []
    if tool_cache is None:
        tool_cache = {}
    for citation in unique:
        try:
            encoded_size = len(citation.encode("utf-8")) if isinstance(citation, str) else 0
        except UnicodeEncodeError:
            encoded_size = 2049
        if not isinstance(citation, str) or not citation or encoded_size > 2048:
            checks[citation] = {"status": "rejected", "reason": "citation is malformed", "claim_verified": False}
        elif TOOL_CITATION_RE.fullmatch(citation):
            if allow_tool_scan:
                tool_ids.append(TOOL_CITATION_RE.fullmatch(citation).group(1))
            else:
                checks[citation] = {
                    "status": "unverified",
                    "reason": "tool transcript verification requires explicit observation permission",
                    "claim_verified": False,
                }
        elif FILE_CITATION_RE.fullmatch(citation):
            checks[citation] = _verify_file_citation(cfg, citation, cache=file_cache)
        elif SESSION_SECTION_CITATION_RE.fullmatch(citation) or SESSION_DATE_CITATION_RE.fullmatch(citation):
            session_pending[citation] = None
        else:
            checks[citation] = {
                "status": "unverified",
                "reason": "citation type is not supported by the source verifier",
                "claim_verified": False,
            }
    if tool_ids:
        if len(set(tool_ids)) > MAX_BATCH_VERIFY_IDS:
            raise RetrievalError(f"fact evidence exceeds the {MAX_BATCH_VERIFY_IDS}-tool-citation batch limit")
        unique_tool_ids = list(dict.fromkeys(tool_ids))
        try:
            missing_ids = [call_id for call_id in unique_tool_ids if call_id not in tool_cache]
            if missing_ids:
                tool_cache.update(verify_tool_results(cfg, missing_ids))
        except ToolResultError as exc:
            raise RetrievalError(f"tool citation verification failed safely: {exc}") from None
        for citation in unique:
            match = TOOL_CITATION_RE.fullmatch(citation)
            if match:
                exact = tool_cache.get(
                    match.group(1),
                    {"status": "rejected", "reason": "tool citation was not present in the batch report"},
                )
                checks[citation] = {key: value for key, value in exact.items() if key != "source_digest"}
    if session_pending:
        try:
            turns = indexed_user_sections(
                cfg,
                include_copilot=False,
                include_cwd_also=False,
                apply_exclusions=True,
                strict=True,
            )
            relevant = []
            for citation in session_pending:
                matches, error = _session_matches(citation, turns)
                if error:
                    checks[citation] = {"status": "rejected", "reason": error, "claim_verified": False}
                else:
                    session_pending[citation] = matches
                    relevant.extend(matches)
            if relevant:
                source_checks = _safe_session_text(cfg, relevant)
                for citation, matches in session_pending.items():
                    if matches:
                        provider, session_id = matches[0]["provider"], matches[0]["session_id"]
                        checks[citation] = {
                            **source_checks[(provider, session_id)],
                            "method": "matched the exact current root USER section to a re-parsed source session",
                            "claim_verified": False,
                        }
        except (OSError, ValueError, RetrievalError, ToolResultError) as exc:
            for citation in session_pending:
                if citation not in checks:
                    checks[citation] = {"status": "rejected", "reason": str(exc), "claim_verified": False}
    return checks


def _verify_citation_impl(cfg, citation, *, allow_tool_scan=True):
    """Check that a citation resolves to current evidence; this does not verify claim truth."""
    if not isinstance(citation, str):
        return {"status": "rejected", "reason": "citation is malformed", "claim_verified": False}
    try:
        return _verify_citations(cfg, [citation], allow_tool_scan=allow_tool_scan).get(
            citation, {"status": "unverified", "reason": "citation type is not supported", "claim_verified": False}
        )
    except (RetrievalError, ToolResultError) as exc:
        return {"status": "rejected", "reason": str(exc), "claim_verified": False}


def _fact_search_text(group):
    """Search fact content only; schema/property names must not become accidental query matches."""
    values = [group.get("subject", ""), group.get("predicate", ""), group.get("status", "")]
    values.extend(item.get("value", "") for item in group.get("alternatives", []))
    for item in group.get("withdrawn", []):
        values.extend((item.get("value", ""), item.get("effective_at", "")))
    for conflict in group.get("change_conflicts", []):
        for event in conflict.get("events", []):
            values.extend((event.get("value", ""), event.get("kind", ""), event.get("effective_at", "")))
    return " ".join(value for value in values if isinstance(value, str))


def _citation_status(checks):
    statuses = [item.get("status") for item in checks.values()]
    if not statuses:
        return "unverified"
    if all(status == "verified_current_source" for status in statuses):
        return "verified_current_source"
    if "verified_current_source" in statuses:
        return "partially_verified"
    if all(status == "rejected" for status in statuses):
        return "rejected"
    return "unverified"


def _fact_results(
    cfg,
    query,
    terms,
    *,
    as_of,
    known_at=None,
    task=None,
    branch=None,
    allow_tool_scan=False,
    tool_cache=None,
):
    if not as_of:
        raise RetrievalError("the facts strategy requires an explicit as_of timestamp")
    path = Path(cfg["project"]["knowledge_dir"]) / temporal.LEDGER_NAME
    try:
        events = temporal.read_ledger(path, known_at=known_at or as_of)
        resolved = temporal.query_facts(events, as_of=as_of, known_at=known_at, task=task, branch=branch)
    except (OSError, temporal.TemporalError) as exc:
        raise RetrievalError(f"temporal fact search failed safely: {exc}") from None
    docs = []
    for group in resolved["groups"]:
        text = _fact_search_text(group)
        matched, complete, phrase, mode = _precision(text, terms, query)
        if matched:
            docs.append((group, text, matched, complete, phrase, mode))
    docs.sort(
        key=lambda item: (
            -item[2],
            not item[3],
            not item[4],
            item[0]["subject"],
            item[0]["predicate"],
            _fact_search_text(item[0]),
        )
    )
    if len(docs) > MAX_FACT_GROUPS:
        raise RetrievalError(f"facts search exceeds its {MAX_FACT_GROUPS}-group candidate limit; narrow the query")
    citations_by_group = {id(group): sorted(_fact_citations(group)) for group, *_ in docs}
    all_citations = sorted({citation for rows in citations_by_group.values() for citation in rows})
    checks_by_citation = _verify_citations(cfg, all_citations, allow_tool_scan=allow_tool_scan, tool_cache=tool_cache)
    out = []
    for rank, (group, _text, matched, complete, phrase, mode) in enumerate(docs):
        citations = citations_by_group[id(group)]
        checks = {citation: checks_by_citation[citation] for citation in citations}
        citation_status = _citation_status(checks)
        score = 2_000_000 if complete else 0
        score += 2_000_000 if phrase else 0
        score += matched * 1_000 + RRF_BASE // (60 + rank)
        source_status = {
            "status": citation_status,
            "citations": checks,
            "claim_verified": False,
            "note": "checking a citation target does not establish the fact's truth",
        }
        context = {
            "as_of": resolved["as_of"],
            "known_at": resolved["known_at"],
            "known_at_defaulted": resolved["known_at_defaulted"],
            "scope": resolved["scope"],
        }
        identity = _json_text({"context": context, "group": group})
        out.append(
            _result(
                "facts",
                identity,
                ", ".join(citations) or "(no citation)",
                score,
                "all_terms" if complete else mode,
                f"{group['subject']} / {group['predicate']}: {group['status']}",
                source_status,
                temporal=context,
                payload=group,
            )
        )
    return out


def _fact_citations(group):
    found = set()
    for alternative in group.get("alternatives", []):
        for assertion in alternative.get("assertions", []):
            found.update(row.get("citation") for row in assertion.get("evidence", []) if isinstance(row, dict))
    for withdrawn in group.get("withdrawn", []):
        fact_evidence = withdrawn.get("fact_evidence")
        if isinstance(fact_evidence, dict):
            found.add(fact_evidence.get("citation"))
        for retraction in withdrawn.get("retractions", []):
            evidence = retraction.get("evidence") if isinstance(retraction, dict) else None
            if isinstance(evidence, dict):
                found.add(evidence.get("citation"))
    for conflict in group.get("change_conflicts", []):
        for event in conflict.get("events", []):
            evidence = event.get("evidence") if isinstance(event, dict) else None
            if isinstance(evidence, dict):
                found.add(evidence.get("citation"))
    return {item for item in found if isinstance(item, str) and item}


def _dedupe(results):
    merged = {}
    for item in results:
        identity = (item["citation"], item.get("text", ""), _json_text(item.get("payload")))
        prior = merged.get(identity)
        if prior is None:
            merged[identity] = item
            continue
        prior["strategies"] = sorted(set(prior["strategies"]) | set(item["strategies"]))
        prior["_route_scores"].update(item["_route_scores"])
        prior["rank_score"] = max(prior["rank_score"], item["rank_score"])
        if prior["evidence_status"]["status"] != item["evidence_status"]["status"]:
            statuses = {prior["evidence_status"]["status"], item["evidence_status"]["status"]}
            if "verified_current_source" in statuses:
                prior["evidence_status"]["status"] = "partially_verified"
            elif "unverified" in statuses:
                prior["evidence_status"]["status"] = "unverified"
            elif statuses == {"rejected"}:
                prior["evidence_status"]["status"] = "rejected"
    return list(merged.values())


def _pack(report, results, budget):
    _validate_budget(budget)
    strategy_ranks = {}
    for strategy in report["strategies"]:
        ranked = sorted(
            [item for item in results if strategy in item["strategies"]],
            key=lambda item: (-item["_route_scores"].get(strategy, 0), item["id"]),
        )
        for rank, item in enumerate(ranked):
            strategy_ranks.setdefault(item["id"], []).append(RRF_BASE // (60 + rank))
    for item in results:
        # Raw BM25/observation/fact score scales differ. Compare only per-strategy ranks at fusion.
        item["rank_score"] = sum(strategy_ranks.get(item["id"], ()))
        item.pop("_route_scores", None)
    results.sort(key=lambda item: (-item["rank_score"], item["id"]))
    required, optional = [], []
    for item in results:
        payload = item.get("payload") or {}
        conflict = payload.get("status") == "conflict" or payload.get("change_conflicts")
        (required if conflict else optional).append(item)
    # Account for each serialized item once, with one comma between items. The
    # empty report already includes [] and the final newline, plus one count digit.
    selected = []
    used = len(_json_line(dict(report, matches=[], omitted_results=0)).encode("utf-8")) - 1
    if used + 1 > budget:
        raise RetrievalError("budget is too small for retrieval metadata")
    for i, item in enumerate(required + optional):
        addition = len(_json_line(item).encode("utf-8")) - 1 + bool(selected)
        remaining = len(results) - len(selected) - 1
        if used + addition + len(str(remaining)) <= budget:
            selected.append(item)
            used += addition
        elif i < len(required):
            raise RetrievalError("budget is too small to include a complete fact conflict and its citations")
    selected.sort(key=lambda item: (-item["rank_score"], item["id"]))
    final = dict(report, matches=selected, omitted_results=len(results) - len(selected))
    if len(_json_line(final).encode("utf-8")) > budget:
        raise RetrievalError("retrieval report exceeds the global UTF-8 byte budget")
    return final


def _collect_strategies(cfg, query, chosen, *, as_of=None, known_at=None, task=None, branch=None):
    terms = _query(query)
    fact_options = (as_of, known_at, task, branch)
    if "facts" not in chosen and any(value is not None for value in fact_options):
        raise RetrievalError("--as-of, --known-at, --task and --branch require the facts strategy")
    if "facts" in chosen and known_at is not None and as_of is None:
        raise RetrievalError("the facts strategy requires --as-of when --known-at is supplied")
    results = {}
    diagnostics = {}
    tool_verification_cache = {}
    for strategy in chosen:
        if strategy == "knowledge":
            results[strategy] = _knowledge_results(cfg, query, terms)
        elif strategy == "sessions":
            results[strategy] = _session_results(cfg, query, terms)
        elif strategy == "observations":
            results[strategy], diagnostics[strategy] = _observation_results(
                cfg, query, tool_cache=tool_verification_cache
            )
        else:
            results[strategy] = _fact_results(
                cfg,
                query,
                terms,
                as_of=as_of,
                known_at=known_at,
                task=task,
                branch=branch,
                allow_tool_scan="observations" in chosen,
                tool_cache=tool_verification_cache,
            )
    return results, diagnostics


def _report_for(query, chosen, result_sets, diagnostics, budget):
    results = _dedupe([copy.deepcopy(item) for strategy in chosen for item in result_sets[strategy]])
    scope = {}
    if "knowledge" in chosen:
        scope["knowledge"] = "configured project knowledge files"
    if "sessions" in chosen:
        scope["sessions"] = "current configured root USER sections selected by cwd under project.roots"
    if "observations" in chosen:
        scope["observations"] = "current unique Codex/Claude action-result pairs; bodies are not returned"
    if "facts" in chosen:
        scope["facts"] = "exact task/branch pair; see each result's temporal scope"
    report = {
        "schema": SCHEMA,
        "query": query,
        "strategies": list(chosen),
        "scope": scope,
        "verification_note": (
            "Source checks confirm a current citation target; they do not verify the truth of a claim."
        ),
        "diagnostics": copy.deepcopy(diagnostics),
        "matches": [],
        "omitted_results": 0,
    }
    return _pack(report, results, budget)


def _retrieve_impl(
    cfg,
    query,
    *,
    strategies=None,
    budget=DEFAULT_BUDGET,
    as_of=None,
    known_at=None,
    task=None,
    branch=None,
):
    """Retrieve and verify selected source groups inside the bounded worker."""
    _validate_budget(budget)
    chosen = _normalize_strategies(strategies)
    result_sets, diagnostics = _collect_strategies(
        cfg, query, chosen, as_of=as_of, known_at=known_at, task=task, branch=branch
    )
    return _report_for(query, chosen, result_sets, diagnostics, budget)


def _compare_impl(cfg, query, *, strategies=("knowledge", "sessions"), budget=DEFAULT_BUDGET, **options):
    chosen = _normalize_strategies(strategies)
    _validate_budget(budget)
    result_sets, diagnostics = _collect_strategies(cfg, query, chosen, **options)

    def build(per_report_budget):
        individual = {
            strategy: _report_for(
                query,
                (strategy,),
                result_sets,
                {strategy: diagnostics[strategy]} if strategy in diagnostics else {},
                per_report_budget,
            )
            for strategy in chosen
        }
        combined = _report_for(query, chosen, result_sets, diagnostics, per_report_budget)
        return {"individual": individual, "combined": combined}

    # The evaluation envelope is one serialized response, so its per-strategy and combined
    # reports share the caller's byte budget instead of each receiving the full allowance.
    low, high = MIN_BUDGET, budget
    best = None
    while low <= high:
        per_report_budget = (low + high) // 2
        try:
            candidate = build(per_report_budget)
            candidate_size = len(_json_line(candidate).encode("utf-8"))
        except RetrievalError:
            low = per_report_budget + 1
            continue
        if candidate_size <= budget:
            best = candidate
            low = per_report_budget + 1
        else:
            high = per_report_budget - 1
    if best is None:
        raise RetrievalError("strategy comparison cannot fit its complete reports within the global byte budget")
    return best


def _worker_config_value(value):
    if isinstance(value, Path):
        return os.fspath(value)
    if isinstance(value, dict):
        return {str(key): _worker_config_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_worker_config_value(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise RetrievalError("configuration contains an unsupported value for bounded retrieval")


def _worker_cfg(cfg):
    try:
        config = _worker_config_value(cfg)
        config["home"] = os.fspath(cfg["home"])
        config["project"]["work_dir"] = os.fspath(cfg["project"]["work_dir"])
        config["project"]["knowledge_dir"] = os.fspath(cfg["project"]["knowledge_dir"])
        return config
    except (KeyError, TypeError, OSError, ValueError):
        raise RetrievalError("retrieval requires a valid atlas home and project configuration") from None


def _dispatch_worker(cfg, request):
    operation = request.get("operation")
    if operation == "retrieve":
        report = _retrieve_impl(
            cfg,
            request.get("query"),
            strategies=request.get("strategies"),
            budget=request.get("budget", DEFAULT_BUDGET),
            as_of=request.get("as_of"),
            known_at=request.get("known_at"),
            task=request.get("task"),
            branch=request.get("branch"),
        )
    elif operation == "compare":
        report = _compare_impl(
            cfg,
            request.get("query"),
            strategies=request.get("strategies", ("knowledge", "sessions")),
            budget=request.get("budget", DEFAULT_BUDGET),
            as_of=request.get("as_of"),
            known_at=request.get("known_at"),
            task=request.get("task"),
            branch=request.get("branch"),
        )
    elif operation == "verify":
        report = _verify_citation_impl(
            cfg, request.get("citation"), allow_tool_scan=request.get("allow_tool_scan", True)
        )
    else:
        raise RetrievalError("unsupported retrieval worker operation")
    return report


def _worker_main():
    try:
        raw = sys.stdin.buffer.read(MAX_WORKER_REQUEST_BYTES + 1)
        if len(raw) > MAX_WORKER_REQUEST_BYTES:
            raise RetrievalError("retrieval worker request exceeds its bounded size")
        request = json.loads(raw.decode("utf-8"))
        cfg = request.get("cfg") if isinstance(request, dict) else None
        if not isinstance(cfg, dict) or not isinstance(cfg.get("project"), dict):
            raise RetrievalError("retrieval worker request has invalid configuration")
        cfg["home"] = Path(cfg["home"])
        cfg["project"]["work_dir"] = Path(cfg["project"]["work_dir"])
        cfg["project"]["knowledge_dir"] = Path(cfg["project"]["knowledge_dir"])
        # D38 guards the complete read, including any nested D43 and D42
        # requests. Acquire inside the bounded worker so the timeout covers it.
        with publication.access(cfg["project"]["work_dir"], write=False):
            report = _dispatch_worker(cfg, request)
        rendered = _json_line(report)
        if len(rendered.encode("utf-8")) > MAX_WORKER_OUTPUT_BYTES:
            raise RetrievalError("retrieval worker output exceeds its bounded size")
        status = 0
    except Exception as exc:
        message = (
            str(exc)
            if isinstance(
                exc, (RetrievalError, ToolResultError, temporal.TemporalError, publication.PublicationUnavailable)
            )
            else ("retrieval worker failed safely")
        )
        rendered = json.dumps({"error": message}, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
        status = 1
    sys.stdout.buffer.write(rendered.encode("utf-8"))
    return status


def _run_worker(cfg, operation, **fields):
    request = {"cfg": _worker_cfg(cfg), "operation": operation, **fields}
    try:
        payload = json.dumps(
            request, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError):
        raise RetrievalError("retrieval request could not be serialized safely") from None
    if len(payload) > MAX_WORKER_REQUEST_BYTES:
        raise RetrievalError("retrieval worker request exceeds its bounded size")
    package_root = Path(__file__).resolve().parent.parent
    worker_code = (
        "import sys\n"
        f"sys.path.insert(0, {os.fspath(package_root)!r})\n"
        "from atlaslib.retrieval import _worker_main\n"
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
        raise RetrievalError("could not start the bounded retrieval worker") from None
    try:
        stdout, _ = process.communicate(input=payload, timeout=WORKER_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise RetrievalError(
            f"retrieval source check exceeded {WORKER_TIMEOUT_SECONDS} seconds; narrow project.roots and retry"
        ) from None
    if len(stdout) > MAX_WORKER_OUTPUT_BYTES:
        raise RetrievalError("retrieval worker output exceeds its bounded size")
    try:
        response = json.loads(stdout.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise RetrievalError("retrieval worker returned an invalid response") from None
    if process.returncode != 0:
        error = response.get("error") if isinstance(response, dict) else None
        raise RetrievalError(error if isinstance(error, str) else "retrieval failed safely")
    return response


def retrieve(
    cfg,
    query,
    *,
    strategies=None,
    budget=DEFAULT_BUDGET,
    as_of=None,
    known_at=None,
    task=None,
    branch=None,
):
    """Retrieve selected evidence in a killable worker with one global UTF-8 budget."""
    return _run_worker(
        cfg,
        "retrieve",
        query=query,
        strategies=strategies,
        budget=budget,
        as_of=as_of,
        known_at=known_at,
        task=task,
        branch=branch,
    )


def compare_strategies(cfg, query, *, strategies=("knowledge", "sessions"), budget=DEFAULT_BUDGET, **options):
    """Return independent strategy reports and a combined report for controlled offline evaluation."""
    return _run_worker(
        cfg,
        "compare",
        query=query,
        strategies=strategies,
        budget=budget,
        **options,
    )


def verify_citation(cfg, citation, *, allow_tool_scan=True):
    """Reopen a supported citation through a bounded worker; this does not verify claim truth."""
    return _run_worker(cfg, "verify", citation=citation, allow_tool_scan=allow_tool_scan)


def format_retrieval(report, budget=DEFAULT_BUDGET):
    """Serialize one retrieval report and enforce the same single global UTF-8 byte cap."""
    _validate_budget(budget)
    rendered = _json_line(report)
    if len(rendered.encode("utf-8")) > budget:
        raise RetrievalError("retrieval report exceeds the global UTF-8 byte budget")
    return rendered


def cmd_retrieve(cfg, args):
    """CLI adapter for opt-in D47 retrieval; observations and facts require explicit strategy selection."""
    try:
        strategies = args.strategy if args.strategy else None
        if args.include_tools:
            strategies = tuple(strategies or ("knowledge", "sessions")) + ("observations",)
        report = retrieve(
            cfg,
            " ".join(args.query),
            strategies=strategies,
            budget=args.budget,
            as_of=args.as_of,
            known_at=args.known_at,
            task=args.task,
            branch=args.branch,
        )
        output = format_retrieval(report, args.budget)
    except (OSError, RetrievalError) as exc:
        print(f"retrieve: {exc}", file=sys.stderr)
        return 1
    binary = getattr(sys.stdout, "buffer", None)
    if binary is None:
        sys.stdout.write(output)
    else:
        binary.write(output.encode("utf-8"))
    return 0

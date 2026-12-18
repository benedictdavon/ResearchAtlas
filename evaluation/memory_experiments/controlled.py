"""D48: offline, label-blind context comparison for ResearchAtlas development workflows.

This module reads data files only. It never imports or executes an external adapter, reader, or judge.
See controlled.md for the JSONL contracts and CLI.
"""

import argparse
import hashlib
import json
import math
import re
import shutil
import sys
import time
from collections import defaultdict
from pathlib import Path

from atlaslib.find import BM25, query_tokens, tokens
from atlaslib.instructions import select as d41_select

SCHEMA = "researchatlas-controlled-eval-v1"
RENDER_ID = "paragraphs-v4-verbatim"
COHORTS = {"public-development", "synthetic-development"}
SYSTEMS = ("chronological", "recency", "bm25", "d41")
SYSTEM_LABELS = {
    "chronological": "Chronological baseline (oldest evidence first)",
    "recency": "Recency baseline (newest evidence selected first)",
    "bm25": "BM25 baseline (ResearchAtlas Okapi BM25 implementation)",
    "d41": "ResearchAtlas D41 ordered historical user-turn selector",
    "d41-reserved": "D41 with estimated metadata reservation",
}
ID = re.compile(r"^[\w.-]+$", re.UNICODE)
D41_REF = re.compile(r"\[([\w.-]+):(\d+)\] ", re.UNICODE)
ACCOUNTING_FIELDS = (
    "retrieval_ms",
    "read_ms",
    "write_ms",
    "verification_ms",
    "retry_count",
    "calls",
    "input_tokens",
    "output_tokens",
    "estimated_cost_usd",
)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha_bytes(value):
    return hashlib.sha256(value).hexdigest()


def sha_object(value):
    return sha_bytes(canonical(value).encode("utf-8"))


def _reject_json_constant(value):
    raise ValueError(f"non-finite JSON number {value} is not supported")


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def read_jsonl(path):
    raw = Path(path).read_bytes()
    rows = []
    for number, line in enumerate(raw.decode("utf-8").split("\n"), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line, object_pairs_hook=_unique_object, parse_constant=_reject_json_constant)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{number}: invalid JSON: {exc.msg}") from exc
        except ValueError as exc:
            raise ValueError(f"{path}:{number}: invalid JSON value: {exc}") from exc
        if not isinstance(row, dict):
            raise ValueError(f"{path}:{number}: each JSONL row must be an object")
        rows.append(row)
    return rows, raw


def jsonl_bytes(rows):
    return "".join(canonical(row) + "\n" for row in rows).encode("utf-8")


def write_new(path, raw):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(raw)


def write_json_new(path, value):
    write_new(path, (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8"))


def fresh_dir(path, *, under=None):
    path = Path(path).resolve()
    if under is not None and path.is_relative_to(Path(under).resolve()):
        raise ValueError("output directory must be outside its input run")
    path.mkdir(parents=True, exist_ok=False)
    return path


def _identifier(value, field):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError(f"{field} must contain only letters, digits, underscore, dot, or hyphen")
    return value


def normalize_histories(rows):
    found, normalized = set(), []
    for row in rows:
        if set(row) - {"cohort", "scope_id", "history_id", "evidence"}:
            raise ValueError("history rows contain unsupported fields; keep labels out of the frozen input")
        scope = _identifier(row.get("scope_id"), "scope_id")
        history = _identifier(row.get("history_id"), "history_id")
        cohort = row.get("cohort")
        if cohort not in COHORTS:
            raise ValueError("cohort must be public-development or synthetic-development")
        key = (scope, history)
        if key in found:
            raise ValueError(f"duplicate history: {key}")
        found.add(key)
        evidence = row.get("evidence")
        if not isinstance(evidence, list):
            raise ValueError(f"{key}: evidence must be a list")
        sources, orders, items = set(), set(), []
        for item in evidence:
            if not isinstance(item, dict):
                raise ValueError(f"{key}: evidence entries must be objects")
            if set(item) - {"source_id", "order", "role", "speaker", "text", "timestamp"}:
                raise ValueError(f"{key}: evidence entries contain unsupported fields")
            source_id = _identifier(item.get("source_id"), "source_id")
            order = item.get("order")
            role = item.get("role")
            text = item.get("text")
            if isinstance(order, bool) or not isinstance(order, int) or order < 0:
                raise ValueError(f"{key}: evidence order must be a nonnegative integer")
            if role not in ("user", "assistant", "other"):
                raise ValueError(f"{key}: role must be user, assistant, or other")
            if not isinstance(text, str) or not text.strip():
                raise ValueError(f"{key}: evidence text must be nonempty")
            if source_id in sources or order in orders:
                raise ValueError(f"{key}: duplicate source_id or evidence order")
            sources.add(source_id)
            orders.add(order)
            value = {"source_id": source_id, "order": order, "role": role, "text": text}
            if "speaker" in item:
                if not isinstance(item["speaker"], str) or not item["speaker"].strip():
                    raise ValueError(f"{key}: speaker must be nonempty text")
                value["speaker"] = " ".join(item["speaker"].split())
            if "timestamp" in item:
                if not isinstance(item["timestamp"], str):
                    raise ValueError(f"{key}: timestamp must be a string")
                timestamp = " ".join(item["timestamp"].split())
                if not timestamp:
                    raise ValueError(f"{key}: timestamp must be nonempty")
                value["timestamp"] = timestamp
            items.append(value)
        items.sort(key=lambda item: (item["order"], item["source_id"]))
        normalized.append({"cohort": cohort, "scope_id": scope, "history_id": history, "evidence": items})
    normalized.sort(key=lambda row: (row["scope_id"], row["history_id"]))
    return normalized


def normalize_queries(rows, history_keys):
    seen, normalized = set(), []
    for row in rows:
        if set(row) - {"cohort", "scope_id", "history_id", "question_id", "query"}:
            raise ValueError("query rows contain unsupported fields; keep labels out of the frozen input")
        scope = _identifier(row.get("scope_id"), "scope_id")
        history = _identifier(row.get("history_id"), "history_id")
        question = _identifier(row.get("question_id"), "question_id")
        cohort = row.get("cohort")
        query = row.get("query")
        key = (scope, history, question)
        if key in seen:
            raise ValueError(f"duplicate query: {key}")
        if (scope, history) not in history_keys:
            raise ValueError(f"query references unknown history: {key}")
        if cohort not in COHORTS or not isinstance(query, str) or not query.strip():
            raise ValueError(f"{key}: invalid cohort or empty query")
        seen.add(key)
        normalized.append(
            {"cohort": cohort, "scope_id": scope, "history_id": history, "question_id": question, "query": query}
        )
    if not normalized:
        raise ValueError("at least one query is required")
    normalized.sort(key=lambda row: (row["scope_id"], row["history_id"], row["question_id"]))
    return normalized


def _budget_digest(budget):
    return sha_object({"budget_bytes": budget, "render": RENDER_ID})


def _history_digests(histories):
    return {(row["scope_id"], row["history_id"]): sha_object(row["evidence"]) for row in histories}


def _query_key(row):
    return (row["scope_id"], row["history_id"], row["question_id"])


def _evidence_text(evidence, text=None):
    body = evidence["text"] if text is None else text
    prefix = []
    if evidence.get("timestamp"):
        prefix.append(evidence["timestamp"])
    speaker = evidence.get("speaker") or (
        evidence.get("role") if evidence.get("role") in ("user", "assistant") else None
    )
    if speaker:
        prefix.append(f"{speaker}:")
    return " ".join([*prefix, body])


def _render_blocks(items, budget):
    selected, used = [], 0
    for evidence, citation in items:
        block = f"[{citation}] {_evidence_text(evidence)}"
        cost = len(block.encode("utf-8")) + (2 if selected else 0)
        if used + cost <= budget:
            selected.append((evidence, citation, block))
            used += cost
    return "\n\n".join(block for _, _, block in selected), selected


def _sentence(item, number):
    sentences = re.split(r"(?<=[.!?])\s+", item["text"])
    if number >= len(sentences):
        raise ValueError("citation outside source sentence range")
    return sentences[number]


def _select_context(system, history, query, budget):
    evidence = history["evidence"]
    started = time.perf_counter()
    if system == "chronological":
        context, selected = _render_blocks(((item, item["source_id"]) for item in evidence), budget)
        considered = len(evidence)
    elif system == "recency":
        _, chosen = _render_blocks(((item, item["source_id"]) for item in reversed(evidence)), budget)
        selected_ids = {item["source_id"] for item, _, _ in chosen}
        selected = [
            (item, item["source_id"], f"[{item['source_id']}] {_evidence_text(item)}")
            for item in evidence
            if item["source_id"] in selected_ids
        ]
        context = "\n\n".join(block for _, _, block in selected)
        considered = len(evidence)
    elif system == "bm25":
        docs = [tokens(_evidence_text(item)) for item in evidence]
        index = BM25(docs)
        terms = query_tokens([query])
        ranking = sorted(
            ((index.score(position, terms), position) for position in range(len(evidence))),
            key=lambda pair: (-pair[0], pair[1]),
        )
        matches = [(evidence[position], evidence[position]["source_id"]) for score, position in ranking if score > 0]
        context, selected = _render_blocks(matches, budget)
        considered = len(matches)
    elif system in ("d41", "d41-reserved"):
        user_evidence = [item for item in evidence if item["role"] == "user"]
        turns = [(item["source_id"], item["text"]) for item in user_evidence]
        context, sources = d41_select(turns, budget)
        by_id = {item["source_id"]: item for item in user_evidence}
        # Optional audit arm. Let D41 decide which sentences to drop before
        # restoring chronological order. The final renderer still enforces the cap.
        if system == "d41-reserved":
            overhead = sum(len(_evidence_text(by_id[k], "").encode()) for k in sources)
            if len(context.encode()) + overhead > budget:
                context, sources = d41_select(turns, max(0, budget - overhead))
        candidates = []
        # A sentence can contain blank lines and citation-like strings. Advance
        # by its exact source length instead of splitting on paragraph breaks.
        cursor = 0
        for index, source in enumerate(sources):
            if index:
                if not context.startswith("\n\n", cursor):
                    raise ValueError("unexpected D41 separator")
                cursor += 2
            match = D41_REF.match(context, cursor)
            if not match or match.group(1) != source or source not in by_id:
                raise ValueError("D41 selector returned an unrecognized source citation")
            sentence = _sentence(by_id[source], int(match.group(2)))
            if not context.startswith(sentence, match.end()):
                raise ValueError("D41 sentence differs from source")
            cursor = match.end() + len(sentence)
            candidates.append((dict(by_id[source], text=sentence), f"{source}:{match.group(2)}"))
        if cursor != len(context):
            raise ValueError("uncited D41 content")
        _, rendered = _render_blocks(candidates, budget)
        selected = [(by_id[item["source_id"]], citation, block) for item, citation, block in rendered]
        context = "\n\n".join(block for _, _, block in selected)
        considered = len(user_evidence)
    else:
        raise ValueError(f"unknown context system {system}")
    elapsed_ms = (time.perf_counter() - started) * 1000
    return context, selected, considered, elapsed_ms


def _empty_accounting(**known):
    result = {key: None for key in ACCOUNTING_FIELDS}
    result.update({"retry_count": 0, "calls": 0})
    result.update(known)
    return result


def _validate_accounting(accounting, label):
    if not isinstance(accounting, dict) or set(accounting) != set(ACCOUNTING_FIELDS):
        raise ValueError(f"{label}: invalid accounting fields")
    for name, value in accounting.items():
        if value is None:
            continue
        if name in ("retry_count", "calls", "input_tokens", "output_tokens"):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{label}: invalid {name}")
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValueError(f"{label}: invalid {name}")


def _context_row(system, history, query, budget, history_digest, budget_digest):
    context, selected, considered, elapsed_ms = _select_context(system, history, query["query"], budget)
    used = len(context.encode("utf-8"))
    if used > budget:
        raise ValueError(f"{system} emitted {used} UTF-8 bytes over its {budget}-byte budget")
    settings = {
        "implementation": {
            "chronological": "controlled chronological selector v1",
            "recency": "controlled reverse-chronology selector v1",
            "bm25": "atlaslib.find.BM25 with tokens/query_tokens",
            "d41": "atlaslib.instructions.select (D41), user-role evidence only; shared metadata-aware renderer",
            "d41-reserved": "D41 with a second selection pass reserving first-pass metadata bytes on overflow",
        }[system],
        "budget_bytes": budget,
        "render": RENDER_ID,
    }
    if system in ("d41", "d41-reserved"):
        settings["decision"] = "D41"
    if system == "bm25":
        settings["k1"] = 1.2
        settings["b"] = 0.75
    evidence = [
        {
            "source_id": item["source_id"],
            "citation": f"[{citation}]",
            "text": block.split(" ", 1)[1],
        }
        for item, citation, block in selected
    ]
    return {
        "cohort": query["cohort"],
        "scope_id": query["scope_id"],
        "history_id": query["history_id"],
        "question_id": query["question_id"],
        "system_id": system,
        "label": SYSTEM_LABELS[system],
        "provenance": "direct",
        "history_sha256": history_digest,
        "query_sha256": sha_object(query["query"]),
        "budget_sha256": budget_digest,
        "settings": settings,
        "settings_sha256": sha_object(settings),
        "context": context,
        "context_sha256": sha_bytes(context.encode("utf-8")),
        "context_utf8_bytes": used,
        "evidence": evidence,
        "diagnostics": {"considered_evidence_count": considered, "selected_citation_count": len(selected)},
        "accounting": _empty_accounting(retrieval_ms=round(elapsed_ms, 6)),
    }


def _validate_context_row(row, query, history, budget, history_digest, budget_digest):
    key = _query_key(query)
    for field, expected in (
        ("cohort", query["cohort"]),
        ("scope_id", key[0]),
        ("history_id", key[1]),
        ("question_id", key[2]),
        ("history_sha256", history_digest),
        ("query_sha256", sha_object(query["query"])),
        ("budget_sha256", budget_digest),
    ):
        if row.get(field) != expected:
            raise ValueError(f"context {key}: mismatched {field}")
    if row.get("provenance") not in ("direct", "imported", "published"):
        raise ValueError(f"context {key}: invalid provenance")
    system = row.get("system_id")
    if not isinstance(system, str) or not system:
        raise ValueError(f"context {key}: missing system_id")
    settings = row.get("settings")
    if not isinstance(settings, dict) or row.get("settings_sha256") != sha_object(settings):
        raise ValueError(f"context {key}/{system}: settings hash mismatch")
    setting_budget = settings.get("budget_bytes")
    if isinstance(setting_budget, bool) or setting_budget != budget or settings.get("render") != RENDER_ID:
        raise ValueError(f"context {key}/{system}: settings do not match the frozen budget and renderer")
    context = row.get("context")
    if not isinstance(context, str):
        raise ValueError(f"context {key}/{system}: context must be text")
    context_bytes = len(context.encode("utf-8"))
    if row.get("context_utf8_bytes") != context_bytes or context_bytes > budget:
        raise ValueError(f"context {key}/{system}: byte count or budget violation")
    if row.get("context_sha256") != sha_bytes(context.encode("utf-8")):
        raise ValueError(f"context {key}/{system}: context hash mismatch")
    source_text = {item["source_id"]: item for item in history["evidence"]}
    evidence = row.get("evidence")
    if not isinstance(evidence, list):
        raise ValueError(f"context {key}/{system}: evidence must be a list")
    citations, blocks = set(), []
    for ref in evidence:
        source_id = ref.get("source_id") if isinstance(ref, dict) else None
        if not isinstance(source_id, str) or source_id not in source_text:
            raise ValueError(f"context {key}/{system}: evidence is outside the query history")
        citation, excerpt = ref.get("citation"), ref.get("text")
        item = source_text[source_id]
        if citation == f"[{source_id}]":
            supported = excerpt == _evidence_text(item)
        else:
            match = re.fullmatch(rf"\[{re.escape(source_id)}:(0|[1-9][0-9]*)\]", citation or "")
            if not match:
                raise ValueError(f"context {key}/{system}: citation missing from context")
            supported = excerpt == _evidence_text(item, _sentence(item, int(match.group(1))))
        if not supported:
            raise ValueError(f"context {key}/{system}: evidence excerpt is outside its source history")
        if citation in citations:
            raise ValueError(f"context {key}/{system}: duplicate citation")
        citations.add(citation)
        blocks.append(f"{citation} {excerpt}")
    if "\n\n".join(blocks) != context:
        raise ValueError(f"context {key}/{system}: rendered text is not fully supported by cited evidence")
    _validate_accounting(row.get("accounting"), f"context {key}/{system}")
    return system


def _validate_contexts(manifest, histories, queries, contexts):
    budget = manifest.get("budget_bytes")
    if isinstance(budget, bool) or not isinstance(budget, int) or budget <= 0:
        raise ValueError("manifest has invalid budget_bytes")
    budget_digest = _budget_digest(budget)
    if manifest.get("budget_sha256") != budget_digest:
        raise ValueError("manifest budget digest mismatch")
    if manifest.get("cohort") not in COHORTS:
        raise ValueError("manifest cohort is invalid")
    if manifest.get("history_count") != len(histories) or manifest.get("question_count") != len(queries):
        raise ValueError("manifest input counts do not match the frozen inputs")
    if any(row["cohort"] != manifest["cohort"] for row in (*histories, *queries)):
        raise ValueError("manifest cohort does not match the frozen inputs")
    by_history = {(row["scope_id"], row["history_id"]): row for row in histories}
    history_digests = _history_digests(histories)
    query_map = {_query_key(row): row for row in queries}
    seen, systems = set(), defaultdict(set)
    settings_by_system, provenance_by_system = {}, {}
    for row in contexts:
        if not isinstance(row, dict):
            raise ValueError("context rows must be objects")
        key = (row.get("scope_id"), row.get("history_id"), row.get("question_id"))
        system = row.get("system_id")
        full_key = (*key, system)
        if full_key in seen:
            raise ValueError(f"duplicate context row: {full_key}")
        seen.add(full_key)
        if key not in query_map:
            raise ValueError(f"extra context row: {full_key}")
        query = query_map[key]
        history_key = key[:2]
        _validate_context_row(
            row,
            query,
            by_history[history_key],
            budget,
            history_digests[history_key],
            budget_digest,
        )
        settings_digest = row["settings_sha256"]
        if system in settings_by_system and settings_by_system[system] != settings_digest:
            raise ValueError(f"mismatched settings within system {system}")
        settings_by_system[system] = settings_digest
        provenance = row["provenance"]
        if system in provenance_by_system and provenance_by_system[system] != provenance:
            raise ValueError(f"mismatched provenance within system {system}")
        provenance_by_system[system] = provenance
        systems[system].add(key)
    expected = set(query_map)
    for system, keys in systems.items():
        if keys != expected:
            missing = sorted(expected - keys)
            raise ValueError(f"incomplete context coverage for {system}: missing {missing[:3]}")
    system_rows = manifest.get("systems", [])
    expected_systems = {row.get("system_id") for row in system_rows}
    if not expected_systems or len(expected_systems) != len(system_rows) or set(systems) != expected_systems:
        raise ValueError("manifest system assignment does not match context rows")
    if manifest.get("system_count") != len(system_rows):
        raise ValueError("manifest system count does not match system assignment")
    for row in system_rows:
        system = row["system_id"]
        if row.get("settings_sha256") != settings_by_system[system]:
            raise ValueError(f"manifest settings mismatch for system {system}")
        if row.get("provenance") != provenance_by_system[system]:
            raise ValueError(f"manifest provenance mismatch for system {system}")
    expected_count = len(expected) * len(systems)
    if len(contexts) != expected_count:
        raise ValueError("context file has duplicate, missing, or extra rows")
    system_order = [row["system_id"] for row in system_rows]
    expected_order = [(*key, system) for key in sorted(expected) for system in system_order]
    actual_order = [
        (row.get("scope_id"), row.get("history_id"), row.get("question_id"), row.get("system_id")) for row in contexts
    ]
    if actual_order != expected_order:
        raise ValueError("context rows are not in stable question/system order")


def _load_run(run_dir):
    run_dir = Path(run_dir).resolve()
    manifest_path, checksum_path = run_dir / "manifest.json", run_dir / "manifest.sha256"
    if not manifest_path.is_file() or not checksum_path.is_file():
        raise ValueError("run is missing manifest.json or manifest.sha256")
    manifest_raw = manifest_path.read_bytes()
    if checksum_path.read_text(encoding="ascii").strip() != sha_bytes(manifest_raw):
        raise ValueError("manifest checksum mismatch")
    manifest = json.loads(manifest_raw, object_pairs_hook=_unique_object, parse_constant=_reject_json_constant)
    if manifest.get("schema") != SCHEMA:
        raise ValueError("unsupported run schema")
    files = manifest.get("files")
    if not isinstance(files, dict) or set(files) != {"histories.jsonl", "queries.jsonl", "contexts.jsonl"}:
        raise ValueError("manifest file list is invalid")
    for filename, digest in files.items():
        path = run_dir / filename
        if not path.is_file() or sha_bytes(path.read_bytes()) != digest:
            raise ValueError(f"run file hash mismatch: {filename}")
    if manifest.get("input_sha256") != {key: files[key] for key in ("histories.jsonl", "queries.jsonl")}:
        raise ValueError("manifest input hashes do not match its files")
    histories_raw, _ = read_jsonl(run_dir / "histories.jsonl")
    queries_raw, _ = read_jsonl(run_dir / "queries.jsonl")
    histories = normalize_histories(histories_raw)
    history_keys = {(row["scope_id"], row["history_id"]) for row in histories}
    queries = normalize_queries(queries_raw, history_keys)
    if jsonl_bytes(histories) != (run_dir / "histories.jsonl").read_bytes():
        raise ValueError("histories.jsonl is not canonical")
    if jsonl_bytes(queries) != (run_dir / "queries.jsonl").read_bytes():
        raise ValueError("queries.jsonl is not canonical")
    contexts, _ = read_jsonl(run_dir / "contexts.jsonl")
    if not contexts:
        raise ValueError("run has no context rows")
    _validate_contexts(manifest, histories, queries, contexts)
    return run_dir, manifest, histories, queries, contexts


def validate(run_dir):
    _load_run(run_dir)
    return True


def prepare(histories_path, queries_path, out_dir, budget=20_000):
    if isinstance(budget, bool) or not isinstance(budget, int) or budget <= 0:
        raise ValueError("budget must be a positive UTF-8 byte count")
    started = time.perf_counter()
    raw_histories, _ = read_jsonl(histories_path)
    raw_queries, _ = read_jsonl(queries_path)
    histories = normalize_histories(raw_histories)
    history_keys = {(row["scope_id"], row["history_id"]) for row in histories}
    queries = normalize_queries(raw_queries, history_keys)
    if len(history_keys) != len(histories):
        raise ValueError("duplicate history keys")
    used_histories = {(row["scope_id"], row["history_id"]) for row in queries}
    if used_histories != history_keys:
        raise ValueError("input includes unreferenced histories")
    cohorts = {row["cohort"] for row in histories} | {row["cohort"] for row in queries}
    if len(cohorts) != 1:
        raise ValueError("histories and queries must use one cohort")
    input_read_ms = (time.perf_counter() - started) * 1000
    histories_raw, queries_raw = jsonl_bytes(histories), jsonl_bytes(queries)
    digest_histories = _history_digests(histories)
    budget_digest = _budget_digest(budget)
    by_history = {(row["scope_id"], row["history_id"]): row for row in histories}
    contexts, retrieval_by_system = [], defaultdict(float)
    generation_started = time.perf_counter()
    for query in queries:
        hkey = (query["scope_id"], query["history_id"])
        for system in SYSTEMS:
            row = _context_row(system, by_history[hkey], query, budget, digest_histories[hkey], budget_digest)
            contexts.append(row)
            retrieval_by_system[system] += row["accounting"]["retrieval_ms"]
    generation_ms = (time.perf_counter() - generation_started) * 1000
    validation_started = time.perf_counter()
    manifest = {
        "schema": SCHEMA,
        "cohort": cohorts.pop(),
        "budget_bytes": budget,
        "budget_sha256": budget_digest,
        "history_count": len(histories),
        "question_count": len(queries),
        "system_count": len(SYSTEMS),
        "systems": [
            {
                "system_id": system,
                "label": SYSTEM_LABELS[system],
                "provenance": "direct",
                "settings_sha256": next(row["settings_sha256"] for row in contexts if row["system_id"] == system),
            }
            for system in SYSTEMS
        ],
    }
    _validate_contexts(manifest, histories, queries, contexts)
    validation_ms = (time.perf_counter() - validation_started) * 1000
    out = fresh_dir(out_dir)
    contexts_raw = jsonl_bytes(contexts)
    write_started = time.perf_counter()
    write_new(out / "histories.jsonl", histories_raw)
    write_new(out / "queries.jsonl", queries_raw)
    write_new(out / "contexts.jsonl", contexts_raw)
    artifact_write_ms = (time.perf_counter() - write_started) * 1000
    manifest.update(
        {
            "input_sha256": {
                "histories.jsonl": sha_bytes(histories_raw),
                "queries.jsonl": sha_bytes(queries_raw),
            },
            "files": {
                "histories.jsonl": sha_bytes(histories_raw),
                "queries.jsonl": sha_bytes(queries_raw),
                "contexts.jsonl": sha_bytes(contexts_raw),
            },
            "accounting": {
                "input_read_ms": round(input_read_ms, 6),
                "generation_ms": round(generation_ms, 6),
                "validation_ms": round(validation_ms, 6),
                "artifact_write_ms": round(artifact_write_ms, 6),
                "retrieval_ms_by_system": {key: round(value, 6) for key, value in retrieval_by_system.items()},
                "stored_jsonl_bytes_by_system": {
                    system: sum(len(jsonl_bytes([row])) for row in contexts if row["system_id"] == system)
                    for system in SYSTEMS
                },
                "retrieval_calls": len(contexts),
                "external_calls": 0,
                "retry_count": 0,
                "input_tokens": None,
                "output_tokens": None,
                "estimated_cost_usd": None,
                "manifest_write_ms": None,
            },
        }
    )
    manifest_raw = (json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    write_new(out / "manifest.json", manifest_raw)
    write_new(out / "manifest.sha256", (sha_bytes(manifest_raw) + "\n").encode("ascii"))
    return out


def _copy_run_files(source, out, contexts):
    for name in ("histories.jsonl", "queries.jsonl"):
        shutil.copyfile(source / name, out / name)
    contexts_raw = jsonl_bytes(contexts)
    write_new(out / "contexts.jsonl", contexts_raw)
    return contexts_raw


def _import_accounting(value):
    if value is None:
        return {field: None for field in ACCOUNTING_FIELDS}
    if not isinstance(value, dict) or set(value) - set(ACCOUNTING_FIELDS):
        raise ValueError("imported accounting must use the documented fields")
    accounting = {field: value.get(field) for field in ACCOUNTING_FIELDS}
    _validate_accounting(accounting, "imported accounting")
    return accounting


def import_contexts(run_dir, external_path, out_dir, system_id, label, provenance="imported"):
    import_started = time.perf_counter()
    source, manifest, histories, queries, contexts = _load_run(run_dir)
    if provenance not in ("imported", "published"):
        raise ValueError("imported context provenance must be imported or published")
    system_id = _identifier(system_id, "system_id")
    if system_id in {item["system_id"] for item in manifest["systems"]}:
        raise ValueError(f"system_id already exists: {system_id}")
    if not isinstance(label, str) or not label.strip():
        raise ValueError("label must be nonempty")
    external, external_raw = read_jsonl(external_path)
    import_read_ms = (time.perf_counter() - import_started) * 1000
    validation_started = time.perf_counter()
    query_map = {_query_key(row): row for row in queries}
    history_map = {(row["scope_id"], row["history_id"]): row for row in histories}
    digest_histories = _history_digests(histories)
    budget, budget_digest = manifest["budget_bytes"], manifest["budget_sha256"]
    rows, seen = [], set()
    for item in external:
        key = (item.get("scope_id"), item.get("history_id"), item.get("question_id"))
        if key in seen:
            raise ValueError(f"duplicate imported context: {key}")
        seen.add(key)
        if key not in query_map:
            raise ValueError(f"extra imported context: {key}")
        query = query_map[key]
        hkey = key[:2]
        if (
            item.get("history_sha256") != digest_histories[hkey]
            or item.get("query_sha256") != sha_object(query["query"])
            or item.get("budget_sha256") != budget_digest
        ):
            raise ValueError(f"imported context has mismatched input or budget digests: {key}")
        settings, context = item.get("settings"), item.get("context")
        if not isinstance(settings, dict):
            raise ValueError(f"imported context is missing settings: {key}")
        if not isinstance(context, str):
            raise ValueError(f"imported context is missing text: {key}")
        context_digest, context_size = sha_bytes(context.encode("utf-8")), len(context.encode("utf-8"))
        if item.get("settings_sha256") != sha_object(settings):
            raise ValueError(f"imported settings digest mismatch: {key}")
        if item.get("context_sha256") != context_digest or item.get("context_utf8_bytes") != context_size:
            raise ValueError(f"imported context digest or byte count mismatch: {key}")
        row = {
            "cohort": query["cohort"],
            "scope_id": key[0],
            "history_id": key[1],
            "question_id": key[2],
            "system_id": system_id,
            "label": label,
            "provenance": provenance,
            "history_sha256": item["history_sha256"],
            "query_sha256": item["query_sha256"],
            "budget_sha256": item["budget_sha256"],
            "settings": settings,
            "settings_sha256": item["settings_sha256"],
            "context": context,
            "context_sha256": context_digest,
            "context_utf8_bytes": context_size,
            "evidence": item.get("evidence"),
            "diagnostics": item.get("diagnostics", {}),
            "accounting": _import_accounting(item.get("accounting")),
        }
        _validate_context_row(row, query, history_map[hkey], budget, digest_histories[hkey], budget_digest)
        rows.append(row)
    expected = set(query_map)
    if seen != expected:
        raise ValueError(f"incomplete imported context coverage; missing {sorted(expected - seen)[:3]}")
    if not rows or len({row["settings_sha256"] for row in rows}) != 1:
        raise ValueError("imported system settings must be present and identical across questions")
    rows.sort(key=lambda row: (*_query_key(row), row["system_id"]))
    systems = [
        *manifest["systems"],
        {
            "system_id": system_id,
            "label": label,
            "provenance": provenance,
            "settings_sha256": rows[0]["settings_sha256"],
        },
    ]
    system_order = {item["system_id"]: index for index, item in enumerate(systems)}
    combined = sorted([*contexts, *rows], key=lambda row: (*_query_key(row), system_order[row["system_id"]]))
    child_manifest = dict(manifest)
    child_manifest.update(
        {
            "systems": systems,
            "system_count": len(systems),
            "parent_manifest_sha256": sha_bytes((source / "manifest.json").read_bytes()),
            "imported_context_sources": [
                *manifest.get("imported_context_sources", []),
                {
                    "system_id": system_id,
                    "provenance": provenance,
                    "input_sha256": sha_bytes(external_raw),
                    "settings_sha256": rows[0]["settings_sha256"] if rows else None,
                },
            ],
        }
    )
    _validate_contexts(child_manifest, histories, queries, combined)
    import_validation_ms = (time.perf_counter() - validation_started) * 1000
    out = fresh_dir(out_dir, under=source)
    write_started = time.perf_counter()
    contexts_raw = _copy_run_files(source, out, combined)
    import_write_ms = (time.perf_counter() - write_started) * 1000
    child_manifest["files"] = dict(manifest["files"], **{"contexts.jsonl": sha_bytes(contexts_raw)})
    accounting = dict(manifest.get("accounting", {}))
    accounting.update(
        {
            "imported_contexts": len(rows),
            "import_read_ms": round(import_read_ms, 6),
            "import_validation_ms": round(import_validation_ms, 6),
            "import_write_ms": round(import_write_ms, 6),
        }
    )
    by_system = defaultdict(list)
    for row in combined:
        by_system[row["system_id"]].append(row)
    per_system = {}
    for system in system_order:
        metrics = {}
        for field in ACCOUNTING_FIELDS:
            values = [row["accounting"][field] for row in by_system[system]]
            metrics[field] = sum(values) if values and all(value is not None for value in values) else None
        metrics["stored_jsonl_bytes"] = sum(len(jsonl_bytes([row])) for row in by_system[system])
        per_system[system] = metrics
    accounting["per_system"] = per_system
    accounting["retrieval_ms_by_system"] = {
        system: accounting["per_system"][system]["retrieval_ms"] for system in system_order
    }
    accounting["stored_jsonl_bytes_by_system"] = {
        system: accounting["per_system"][system]["stored_jsonl_bytes"] for system in system_order
    }
    child_manifest["accounting"] = accounting
    manifest_raw = (json.dumps(child_manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    write_new(out / "manifest.json", manifest_raw)
    write_new(out / "manifest.sha256", (sha_bytes(manifest_raw) + "\n").encode("ascii"))
    return out


def _validate_scoring_rows(rows, queries, histories):
    query_map = {_query_key(row): row for row in queries}
    history_sources = {
        (row["scope_id"], row["history_id"]): {item["source_id"] for item in row["evidence"]} for row in histories
    }
    history_digests = _history_digests(histories)
    by_key = {}
    for row in rows:
        key = (row.get("scope_id"), row.get("history_id"), row.get("question_id"))
        if key in by_key:
            raise ValueError(f"duplicate scoring row: {key}")
        if key not in query_map:
            raise ValueError(f"extra scoring row: {key}")
        query = query_map[key]
        if row.get("history_sha256") != history_digests[key[:2]] or row.get("query_sha256") != sha_object(
            query["query"]
        ):
            raise ValueError(f"{key}: scoring labels do not match the frozen history and query")
        scorable = row.get("scorable")
        expected = row.get("expected_source_ids")
        if (
            not isinstance(scorable, bool)
            or (scorable and not isinstance(expected, list))
            or (not scorable and expected is not None)
        ):
            raise ValueError(f"{key}: scorable and expected_source_ids disagree")
        if expected is not None and (
            any(not isinstance(source, str) for source in expected)
            or len(expected) != len(set(expected))
            or any(source not in history_sources[key[:2]] for source in expected)
        ):
            raise ValueError(f"{key}: duplicate or out-of-history expected source")
        by_key[key] = {
            "scorable": scorable,
            "expected_source_ids": expected,
            "diagnostic": row.get("diagnostic"),
        }
    expected_keys = set(query_map)
    if set(by_key) != expected_keys:
        raise ValueError(f"incomplete scoring coverage; missing {sorted(expected_keys - set(by_key))[:3]}")
    return by_key


def _load_scores(path, queries, histories):
    rows, raw = read_jsonl(path)
    return _validate_scoring_rows(rows, queries, histories), raw


def score(run_dir, scoring_path, out_dir):
    run, manifest, histories, queries, contexts = _load_run(run_dir)
    labels, scoring_raw = _load_scores(scoring_path, queries, histories)
    rows, by_system = [], defaultdict(dict)
    query_map = {_query_key(row): row for row in queries}
    source_items = {(h["scope_id"], h["history_id"]): {i["source_id"]: i for i in h["evidence"]} for h in histories}
    for context in contexts:
        key = (context["scope_id"], context["history_id"], context["question_id"])
        label = labels[key]
        actual = {ref["source_id"] for ref in context["evidence"]}
        expected = label["expected_source_ids"] or []
        recovered = sorted(set(expected) & actual)
        whole = {
            ref["source_id"]
            for ref in context["evidence"]
            if ref["text"] == _evidence_text(source_items[key[:2]][ref["source_id"]])
        }
        delivered = sorted(set(expected) & whole)
        coverage = len(recovered) / len(expected) if label["scorable"] and expected else None
        complete = (len(recovered) == len(expected)) if label["scorable"] and expected else None
        row = {
            "scope_id": key[0],
            "history_id": key[1],
            "question_id": key[2],
            "system_id": context["system_id"],
            "provenance": context["provenance"],
            "diagnostic": label["diagnostic"],
            "scorable": label["scorable"],
            "expected_source_count": len(expected) if label["scorable"] else None,
            "recovered_source_ids": recovered if label["scorable"] else None,
            "coverage_status": "unknown"
            if not label["scorable"]
            else "known_zero_targets"
            if not expected
            else "scored",
            "coverage": coverage,
            "complete": complete,
            "whole_source_ids": delivered if label["scorable"] else None,
            "whole_coverage": len(delivered) / len(expected) if expected else None,
            "whole_complete": len(delivered) == len(expected) if expected else None,
            "context_sha256": context["context_sha256"],
        }
        rows.append(row)
        by_system[context["system_id"]][key] = row
    baselines, paired = ("chronological", "recency", "bm25"), {}
    systems = [row["system_id"] for row in manifest["systems"]]
    for system in systems:
        if system in baselines:
            continue
        for baseline in baselines:
            wins = losses = ties = unknown = zero_targets = 0
            coverage_deltas = []
            for key in sorted(query_map):
                left, right = by_system[system][key], by_system[baseline][key]
                if left["complete"] is None or right["complete"] is None:
                    if left["coverage_status"] == "unknown" or right["coverage_status"] == "unknown":
                        unknown += 1
                    else:
                        zero_targets += 1
                    continue
                coverage_deltas.append(left["coverage"] - right["coverage"])
                if left["complete"] == right["complete"]:
                    ties += 1
                elif left["complete"]:
                    wins += 1
                else:
                    losses += 1
            paired[f"{system} vs {baseline}"] = {
                "paired_scored_questions": len(coverage_deltas),
                "completeness_wins": wins,
                "completeness_losses": losses,
                "completeness_ties": ties,
                "unknown_label_questions": unknown,
                "known_zero_target_questions": zero_targets,
                "unscored_questions": unknown + zero_targets,
                "mean_coverage_difference": round(sum(coverage_deltas) / len(coverage_deltas), 6)
                if coverage_deltas
                else None,
            }
    out = fresh_dir(out_dir, under=run)
    report = {
        "schema": SCHEMA,
        "run_manifest_sha256": sha_bytes((run / "manifest.json").read_bytes()),
        "scoring_input_sha256": sha_bytes(scoring_raw),
        "source_provenance": "retrieval_diagnostic_only",
        "metric_scope": "annotated evidence coverage; no answer accuracy is inferred",
        "systems": systems,
        "rows": rows,
        "paired_comparisons": paired,
    }
    write_json_new(out / "retrieval-report.json", report)
    write_new(out / "retrieval-rows.jsonl", jsonl_bytes(rows))
    return out


def import_downstream(run_dir, scores_path, out_dir, evaluation_id, provenance="imported"):
    run, _, _, _, contexts = _load_run(run_dir)
    if provenance not in ("imported", "published"):
        raise ValueError("downstream score provenance must be imported or published")
    if not isinstance(evaluation_id, str) or not evaluation_id.strip():
        raise ValueError("evaluation_id must be nonempty")
    binding = ("context_sha256", "history_sha256", "query_sha256", "budget_sha256", "settings_sha256")
    expected_context = {(*_query_key(row), row["system_id"]): row for row in contexts}
    raw, scores_raw = read_jsonl(scores_path)
    imported, seen, settings = [], set(), None
    for item in raw:
        key = (item.get("scope_id"), item.get("history_id"), item.get("question_id"), item.get("system_id"))
        if key in seen:
            raise ValueError(f"duplicate downstream score row: {key}")
        seen.add(key)
        if key not in expected_context:
            raise ValueError(f"extra downstream score row: {key}")
        if any(item.get(field) != expected_context[key][field] for field in binding):
            raise ValueError(f"downstream score is bound to a different context: {key}")
        reader, judge = item.get("reader_settings"), item.get("judge_settings")
        if not isinstance(reader, dict) or not reader or not isinstance(judge, dict) or not judge:
            raise ValueError(f"downstream score is missing reader or judge settings: {key}")
        pair = (sha_object(reader), sha_object(judge))
        if settings is None:
            settings = pair
        elif pair != settings:
            raise ValueError("downstream rows use mismatched reader or judge settings")
        value = item.get("score")
        if "score" not in item or (
            value is not None and (not isinstance(value, (int, float)) or not math.isfinite(value))
        ):
            raise ValueError(f"expected finite downstream score or null: {key}")
        imported.append(
            {
                "scope_id": key[0],
                "history_id": key[1],
                "question_id": key[2],
                "system_id": key[3],
                **{field: item[field] for field in binding},
                "reader_settings": reader,
                "reader_settings_sha256": pair[0],
                "judge_settings": judge,
                "judge_settings_sha256": pair[1],
                "score": item["score"],
                "accounting": _import_accounting(item.get("accounting")),
                "provenance": provenance,
            }
        )
    if seen != set(expected_context):
        raise ValueError(f"incomplete downstream scores; missing {sorted(set(expected_context) - seen)[:3]}")
    imported.sort(key=lambda row: (row["scope_id"], row["history_id"], row["question_id"], row["system_id"]))
    out = fresh_dir(out_dir, under=run)
    report = {
        "schema": SCHEMA,
        "evaluation_id": evaluation_id,
        "provenance": provenance,
        "context_run_manifest_sha256": sha_bytes((run / "manifest.json").read_bytes()),
        "input_sha256": sha_bytes(scores_raw),
        "reader_settings_sha256": settings[0] if settings else None,
        "judge_settings_sha256": settings[1] if settings else None,
        "metric_scope": "imported downstream result; preserved without executing a reader or judge",
        "rows": imported,
    }
    write_json_new(out / "downstream-report.json", report)
    return out


def export_benchmark(benchmark, input_dir, histories_path, queries_path):
    from .controlled_benchmarks import export_inputs

    histories_path, queries_path = Path(histories_path).resolve(), Path(queries_path).resolve()
    if histories_path == queries_path or histories_path.exists() or queries_path.exists():
        raise ValueError("history and query outputs must be distinct new files")
    histories, queries = export_inputs(benchmark, Path(input_dir))
    write_new(histories_path, jsonl_bytes(histories))
    write_new(queries_path, jsonl_bytes(queries))
    return len(histories), len(queries)


def export_labels(benchmark, input_dir, out_path, run_dir):
    from .controlled_benchmarks import export_inputs, export_scoring

    _, _, histories, queries, _ = _load_run(run_dir)
    current_histories, current_queries = export_inputs(benchmark, Path(input_dir))
    if (
        normalize_histories(current_histories) != histories
        or normalize_queries(current_queries, _history_digests(histories)) != queries
    ):
        raise ValueError("benchmark inputs differ from frozen histories or queries")
    rows = export_scoring(benchmark, Path(input_dir))
    history_digests = _history_digests(histories)
    query_map = {_query_key(row): row for row in queries}
    for row in rows:
        key = _query_key(row)
        if key not in query_map:
            raise ValueError(f"benchmark label has no matching frozen question: {key}")
        row["history_sha256"] = history_digests[key[:2]]
        row["query_sha256"] = sha_object(query_map[key]["query"])
    _validate_scoring_rows(rows, queries, histories)
    write_new(out_path, jsonl_bytes(rows))
    return len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export-benchmark", help="export label-free prepared development inputs")
    export.add_argument("benchmark", choices=("longmemeval", "amabench", "memorycode"))
    export.add_argument("input", type=Path)
    export.add_argument("--histories", type=Path, required=True)
    export.add_argument("--queries", type=Path, required=True)
    labels = commands.add_parser("export-labels", help="export retrieval labels separately after context freezing")
    labels.add_argument("benchmark", choices=("longmemeval", "amabench", "memorycode"))
    labels.add_argument("input", type=Path)
    labels.add_argument("--run", type=Path, required=True, help="existing frozen contexts to bind the labels to")
    labels.add_argument("--out", type=Path, required=True)
    freeze = commands.add_parser("freeze", help="generate equal-budget contexts from label-free JSONL")
    freeze.add_argument("--histories", type=Path, required=True)
    freeze.add_argument("--queries", type=Path, required=True)
    freeze.add_argument("--out", type=Path, required=True)
    freeze.add_argument("--budget", type=int, default=20_000, help="UTF-8 bytes including citations and separators")
    check = commands.add_parser("validate", help="verify hashes, rows, provenance, citations, and budgets")
    check.add_argument("run", type=Path)
    imported = commands.add_parser("import-contexts", help="attach data-only external contexts to a frozen run")
    imported.add_argument("run", type=Path)
    imported.add_argument("input", type=Path)
    imported.add_argument("--system-id", required=True)
    imported.add_argument("--label", required=True)
    imported.add_argument("--provenance", choices=("imported", "published"), default="imported")
    imported.add_argument("--out", type=Path, required=True)
    scored = commands.add_parser("score", help="join evidence labels after freezing; emits retrieval diagnostics only")
    scored.add_argument("run", type=Path)
    scored.add_argument("labels", type=Path)
    scored.add_argument("--out", type=Path, required=True)
    downstream = commands.add_parser("import-downstream", help="bind external reader/judge scores to exact contexts")
    downstream.add_argument("run", type=Path)
    downstream.add_argument("input", type=Path)
    downstream.add_argument("--evaluation-id", required=True)
    downstream.add_argument("--provenance", choices=("imported", "published"), default="imported")
    downstream.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "export-benchmark":
            histories, queries = export_benchmark(args.benchmark, args.input, args.histories, args.queries)
            print(json.dumps({"histories": histories, "queries": queries}))
        elif args.command == "export-labels":
            print(json.dumps({"scoring_rows": export_labels(args.benchmark, args.input, args.out, args.run)}))
        elif args.command == "freeze":
            print(prepare(args.histories, args.queries, args.out, args.budget))
        elif args.command == "validate":
            validate(args.run)
            print("valid")
        elif args.command == "import-contexts":
            print(import_contexts(args.run, args.input, args.out, args.system_id, args.label, args.provenance))
        elif args.command == "score":
            print(score(args.run, args.labels, args.out))
        elif args.command == "import-downstream":
            print(import_downstream(args.run, args.input, args.out, args.evaluation_id, args.provenance))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"controlled evaluation: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc


if __name__ == "__main__":
    main()

"""Reproduce the D48 review on the pinned, already exposed development groups only."""

import gzip
import json
import re
import sys
import time
from collections import Counter, defaultdict

from evaluation.longmemeval.data import digest, read
from evaluation.longmemeval.phase3 import chronological

from . import controlled as c
from .audit_delivery import BASE, checked_inputs
from .baseline import A, L, M, sha
from .controlled_benchmarks import _history, _query, export_inputs
from .observations import requested
from .reasoning import local
from .report import compare

SUPPLEMENT = "fdf817150081587ee73cdba3e5a34faffda6a9b333d214b5de32c3686f53fcb8"


def conversation_input(d, rows, question):
    items = []
    for order, (text, key) in enumerate(chronological([(v, k) for k, v in rows.items()])):
        title, _, body = text.partition("\n")
        header = title.removeprefix(f"[{key}] ### ")
        stamp, role = header[:16], header[17:]
        items.append(
            dict(
                source_id=key,
                order=order,
                role={"USER": "user", "AGENT (final)": "assistant"}[role],
                timestamp=stamp,
                text=body,
            )
        )
    scope, history = f"longmemeval-{d.name}", f"history-{d.name}"
    return _history(scope, history, items), _query(scope, history, "q", question["date"] + "\n" + question["text"])


def pinned_inputs():
    path = BASE / "delivery03/supplement.json"
    if digest(path) != SUPPLEMENT:
        raise ValueError("unexpected development metadata")
    supplement = read(path)
    histories, queries, raw, excluded = [], [], {}, {}
    groups = defaultdict(set)
    for d, data, _ in checked_inputs():
        groups[d.parent].add(d.name)
        if d.parent == L:
            rows, question, truncated = data
            h, q = conversation_input(d, rows, question)
            histories.append(h)
            queries.append(q)
            raw[h["scope_id"]] = rows, question
            excluded[d.name] = truncated
        if (
            d.parent == M
            and sha(json.dumps(data[1]["context"], sort_keys=True)) != supplement[str(d).replace("/", "\\")]
        ):
            raise ValueError("speaker metadata changed")
    yield L, histories, queries, raw, excluded
    for suite in (A, M):
        if {case["case"] for case in read(suite / "manifest.json")["cases"]} != groups[suite]:
            raise ValueError("pilot membership changed")
        yield suite, *export_inputs(suite.parent.name, suite), {}, {}


def rerank(suite, run, raw, out):
    """Export label-blind experimental rankings under the shared renderer."""
    _, manifest, histories, queries, contexts = c._load_run(run)
    by_scope = {h["scope_id"]: h["evidence"] for h in histories}
    controls = {c._query_key(r): r for r in contexts if r["system_id"] == "bm25"}
    cap = manifest["budget_bytes"]
    arm = "local" if suite == L else "named-first"
    settings = dict(budget_bytes=cap, render=c.RENDER_ID, implementation=arm)
    external = []
    for q in queries:
        control = controls[c._query_key(q)]
        start = time.perf_counter()
        items = {i["source_id"]: i for i in by_scope[q["scope_id"]]}
        if suite == L:
            order = [key for _, key in local(*raw[q["scope_id"]])]
        else:
            named = {f"step-{i}" for i in requested(q["query"])}
            # Same lexical ranking as D48, including candidates beyond the first packed context.
            _, ranked, _, _ = c._select_context("bm25", {"evidence": list(items.values())}, q["query"], sys.maxsize)
            order = [k for k in items if k in named] + [key for _, key, _ in ranked if key not in named]
        _, chosen = c._render_blocks(((items[key], key) for key in order), cap)
        chosen.sort(key=lambda row: row[0]["order"])
        text = "\n\n".join(b for _, _, b in chosen)
        refs = [dict(source_id=key, citation=f"[{key}]", text=c._evidence_text(i)) for i, key, _ in chosen]
        elapsed = (time.perf_counter() - start) * 1000
        external.append(
            dict(
                **{
                    field: control[field]
                    for field in (
                        "scope_id",
                        "history_id",
                        "question_id",
                        "history_sha256",
                        "query_sha256",
                        "budget_sha256",
                    )
                },
                settings=settings,
                settings_sha256=c.sha_object(settings),
                context=text,
                context_sha256=sha(text),
                context_utf8_bytes=len(text.encode()),
                evidence=refs,
                accounting=c._empty_accounting(retrieval_ms=elapsed, calls=0, retry_count=0),
            )
        )
    path = out / "candidate.jsonl"
    c.write_new(path, c.jsonl_bytes(external))
    return c.import_contexts(run, path, out / "paired", arm, arm)


def freeze(out, cap):
    for suite, histories, queries, raw, excluded in pinned_inputs():
        directory = c.fresh_dir(out / suite.parent.name)
        h, q = directory / "h.jsonl", directory / "q.jsonl"
        c.write_new(h, c.jsonl_bytes(histories))
        c.write_new(q, c.jsonl_bytes(queries))
        run = c.prepare(h, q, directory / "controls", cap)
        if suite == L:
            c.write_json_new(directory / "truncated.json", {k: sorted(v) for k, v in excluded.items()})
        if suite != M:
            run = rerank(suite, run, raw, directory)
        c.validate(run)
        print("validated", run, flush=True)


def long_labels(run, path, excluded):
    _, _, hs, qs, _ = c._load_run(run)
    digests = c._history_digests(hs)
    labels = []
    for q in qs:
        scope, h, key = c._query_key(q)
        case = h.removeprefix("history-")
        targets = set(read(L / case / "reference.json")["eligible_turns"])
        if targets.intersection(excluded[case]):
            raise ValueError("truncated annotated turn")
        labels.append(
            dict(
                scope_id=scope,
                history_id=h,
                question_id=key,
                history_sha256=digests[scope, h],
                query_sha256=c.sha_object(q["query"]),
                scorable=bool(targets),
                expected_source_ids=sorted(targets) or None,
                diagnostic="eligible turns",
            )
        )
    c.write_new(path, c.jsonl_bytes(labels))


def mentor_coverage(ref, items, evidence):
    literals = [v[0] for _, v in ref["history_regex"] if isinstance(v, list)]
    body = "\n".join(
        r["text"].removeprefix(c._evidence_text(items[r["source_id"]], ""))
        for r in evidence
        if items[r["source_id"]]["role"] == "user"
    )
    hits = sum(bool(re.search(r"(?<!\w)" + re.escape(x) + r"(?!\w)", body)) for x in literals)
    return hits, len(literals)


def evaluate(out):
    summary = {}
    with gzip.open(out / "requests.gz", "xt", encoding="utf8") as stream:
        for suite in (L, A, M):
            name = suite.parent.name
            directory = out / name
            run = directory / ("controls" if suite == M else "paired")
            path = directory / "labels.jsonl"
            if suite == L:
                long_labels(run, path, read(directory / "truncated.json"))
            else:
                c.export_labels(name, suite, path, run)
            result = c.score(run, path, directory / "score")
            _, _, histories, _, contexts = c._load_run(run)
            items = {h["scope_id"]: {i["source_id"]: i for i in h["evidence"]} for h in histories}
            scores = {(*c._query_key(r), r["system_id"]): r for r in c.read_jsonl(result / "retrieval-rows.jsonl")[0]}
            counts = defaultdict(Counter)
            paired = defaultdict(dict)
            for row in contexts:
                scope, h, key = c._query_key(row)
                case = h.removeprefix("history-")
                arm = row["system_id"]
                score = scores[scope, h, key, arm]
                stream.write(json.dumps([scope, key, arm, row["context"], "", ""]) + "\n")
                count = counts[arm]
                count.update(
                    queries=1, context_bytes=row["context_utf8_bytes"], retrieval_ms=row["accounting"]["retrieval_ms"]
                )
                if suite == M:
                    hits, n = mentor_coverage(read(M / case / "reference.json"), items[scope], row["evidence"])
                elif score["whole_complete"] is not None:
                    hits, n = len(score["whole_source_ids"]), score["expected_source_count"]
                else:
                    continue
                count.update(hits=hits, targets=n, scored=1, complete=int(hits == n))
                paired[case, key][arm] = int(hits == n)
            candidate = {L: "local", A: "named-first", M: "d41"}[suite]
            groups = defaultdict(list)
            for (case, _), values in paired.items():
                domain = read(A / case / "case.json")["domain"] if suite == A else name
                groups[domain, case].append(values[candidate] - values["bm25"])
            summary[name] = dict(counts=counts, vs_bm25=compare(groups))
            c.write_json_new(directory / "paired-outcomes.json", [[case, key, v] for (case, key), v in paired.items()])
    c.write_json_new(out / "summary.json", summary)
    print(json.dumps(summary, indent=2))


def sensitivity(out):
    """Replay individual changes with the original input files and the same byte caps."""
    target = c.fresh_dir(out / "sensitivity")
    # Freeze both variants before consulting the labels. Only the date in the
    # lexical query and the citation spelling in dialogue histories change.
    for suite in (L, M):
        name = suite.parent.name
        base = out / name / "controls"
        _, manifest, hs, qs, _ = c._load_run(base)
        if suite == L:
            for q in qs:
                q["query"] = q["query"].split("\n", 1)[1]
        else:
            for h in hs:
                for item in h["evidence"]:
                    match = re.fullmatch(r"session-(\d+)-turn-(\d+)", item["source_id"])
                    item["source_id"] = f"{int(match[1])}.{int(match[2])}"
        hpath, qpath = target / (name + "-h.jsonl"), target / (name + "-q.jsonl")
        c.write_new(hpath, c.jsonl_bytes(hs))
        c.write_new(qpath, c.jsonl_bytes(qs))
        c.prepare(hpath, qpath, target / name, manifest["budget_bytes"])
    results = defaultdict(Counter)
    with gzip.open(target / "requests.gz", "xt", encoding="utf8") as stream:
        for suite in (L, M, A):
            name = suite.parent.name
            run = out / name / "paired" if suite == A else target / name
            _, _, hs, qs, contexts = c._load_run(run)
            items = {h["scope_id"]: {i["source_id"]: i for i in h["evidence"]} for h in hs}
            questions = {c._query_key(q): q["query"] for q in qs}
            for row in contexts:
                scope, h, key = c._query_key(row)
                arm = row["system_id"]
                if (suite == L and arm != "bm25") or (suite == A and arm not in ("bm25", "named-first")):
                    continue
                case = h.removeprefix("history-")
                ref = read(suite / case / "reference.json")
                stream.write(json.dumps([scope, key, arm, row["context"], "", ""]) + "\n")
                if suite == M:
                    hits, n = mentor_coverage(ref, items[scope], row["evidence"])
                    results["compact-" + arm].update(hits=hits, n=n, complete=int(hits == n))
                    continue
                actual = {r["source_id"] for r in row["evidence"]}
                if suite == L:
                    sets = {"text-only": set(ref["eligible_turns"])}
                else:
                    explicit = requested(questions[scope, h, key])
                    mentioned = requested(ref[key]["answer"])
                    sets = {
                        kind: {f"step-{i}" for i in ids} & items[scope].keys()
                        for kind, ids in (("additional", mentioned - explicit), ("union", explicit | mentioned))
                    }
                for kind, expected in sets.items():
                    if not expected:
                        continue
                    minimum = len("\n\n".join(f"[{i}] {c._evidence_text(items[scope][i])}" for i in expected).encode())
                    results[kind + "-" + arm].update(
                        scored=1,
                        hits=len(expected & actual),
                        n=len(expected),
                        complete=int(expected <= actual),
                        oversize=int(minimum > row["settings"]["budget_bytes"]),
                    )
    c.write_json_new(target / "summary.json", results)
    print(json.dumps(results))


def reserve(out):
    """Measure whether reserving speaker prefixes prevents chronological tail loss."""
    target = c.fresh_dir(out / "reserve")
    arm = "d41-reserved"
    runs = {}
    for kind, base in (("original", out / "memorycode/controls"), ("compact", out / "sensitivity/memorycode")):
        _, manifest, hs, qs, _ = c._load_run(base)
        by_scope = {h["scope_id"]: h for h in hs}
        digests = c._history_digests(hs)
        rows = [
            c._context_row(
                arm,
                by_scope[q["scope_id"]],
                q,
                manifest["budget_bytes"],
                digests[c._query_key(q)[:2]],
                manifest["budget_sha256"],
            )
            for q in qs
        ]
        path = target / (kind + ".jsonl")
        c.write_new(path, c.jsonl_bytes(rows))
        runs[kind] = c.import_contexts(base, path, target / kind, arm, c.SYSTEM_LABELS[arm])
    results = defaultdict(Counter)
    with gzip.open(target / "requests.gz", "xt", encoding="utf8") as stream:
        for kind, run in runs.items():
            _, _, hs, _, contexts = c._load_run(run)
            items = {h["scope_id"]: {i["source_id"]: i for i in h["evidence"]} for h in hs}
            for row in contexts:
                if row["system_id"] != arm:
                    continue
                scope, h, key = c._query_key(row)
                ref = read(M / h.removeprefix("history-") / "reference.json")
                hits, n = mentor_coverage(ref, items[scope], row["evidence"])
                results[kind].update(
                    complete=int(hits == n), hits=hits, targets=n, retrieval_ms=row["accounting"]["retrieval_ms"]
                )
                stream.write(json.dumps([scope, key, kind, row["context"], "", ""]) + "\n")
    c.write_json_new(target / "summary.json", results)
    print(json.dumps(results))


if __name__ == "__main__":
    name, cap = sys.argv[1:]
    if not re.fullmatch("[a-z0-9-]+", name):
        raise ValueError("use a new run name")
    out = BASE / name
    if cap == "reserve":
        reserve(out)
    elif cap == "sensitivity":
        sensitivity(out)
    else:
        freeze(c.fresh_dir(out), int(cap))
        evaluate(out)

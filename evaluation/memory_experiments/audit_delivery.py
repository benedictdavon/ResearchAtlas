"""Independent public-development checks on evidence availability and D47 locator delivery.

No model calls. The delivery diagnostic uses complete source blocks from the local pilot
as an optimistic, cost-free expansion of archived D47 locators. It is not a tool call.
"""

import gzip
import json
import re
import sys
from collections import Counter, defaultdict

from atlaslib.instructions import select
from evaluation.amabench.__main__ import raw_bm25, step_text
from evaluation.longmemeval.data import digest, fit, read
from evaluation.memorycode.__main__ import turns

from .baseline import ROOT, A, L, M, sha
from .observations import load_steps, requested
from .observations import select as rank_steps
from .reasoning import conversation, local
from .report import compare
from .retrieval import history_rows

PIN = "6333336c46c343dabff66210e0c1719c21ab4acc2d11fd98ce9ba9d9d50ad48d"
DISCOVERY_PIN = "58257fe0d068027d6a2966308da23d1f2c48b13826fc3fdbce70ebac9a7a45e1"
BASE = ROOT / "six-priorities"
CAPS = (5000, 10000, 20000)


def checked_inputs():
    """Rebuild only the 185 pinned development groups, independently of their references."""
    path = BASE / "p6-development.json"
    if digest(path) != PIN:
        raise ValueError("development manifest does not match the recorded SHA-256")
    manifest = read(path)["groups"]
    for suite, count in ((L, 100), (A, 50), (M, 35)):
        name = suite.parent.name
        groups = manifest[name]
        if sorted(groups) != [f"case-{n:03}" for n in range(1, count + 1)]:
            raise ValueError("wrong development groups")
        for case, expected in groups.items():
            d = suite / case
            if d.resolve() != d.absolute():
                raise ValueError("redirected pilot directory")
            if suite == L:
                home = ROOT / "b3/longmemeval" / case / "atlas"
                meta = read(home / "meta.json")
                for filename in meta["messages"]:
                    source = home / "work/sessions" / filename
                    if source.resolve() != source.absolute() or source.name != filename:
                        raise ValueError("unexpected public export path")
                rows = history_rows(home, meta)
                question = read(d / "question.json")
                history_hash = sha(json.dumps(rows, ensure_ascii=False))
                queries = {"q": sha(json.dumps(question, ensure_ascii=False, sort_keys=True))}
                data = rows, question, set(meta["truncated"])
            else:
                info = read(d / "case.json")
                if suite == A:
                    path = d / "steps.json"
                    queries = {q["uuid"]: sha(q["text"]) for q in info["questions"]}
                else:
                    path = d / "sessions.json"
                    queries = {str(q["index"]): sha(q["text"]) for q in info["tasks"]}
                history_hash = digest(path)
                data = read(path), info
            if expected != {"history_sha256": history_hash, "query_sha256": queries}:
                raise ValueError(f"development inputs changed at {d}")
            yield d, data, queries


def discovery():
    reports = {}
    if digest(BASE / "p5-all.gz") != DISCOVERY_PIN:
        raise ValueError("D47 archive changed")
    with gzip.open(BASE / "p5-all.gz", "rt", encoding="utf8") as stream:
        for line in stream:
            case, key, arm, text, _, _ = json.loads(line)
            report = json.loads(text)
            if arm != "observations" or report["strategies"] != [arm] or (case, key) in reports:
                raise ValueError("unexpected discovery report")
            if len(text.encode()) > 16000 or report["omitted_results"]:
                raise ValueError("expected all D47 candidates at 16,000 bytes")
            reports[case, key] = report
    return reports


def capped_control(blocks, pairs, question, indices):
    """Isolate the shortlist limit while preserving the original raw BM25 scores."""
    ranked = rank_steps(pairs, question, CAPS[-1])[2]
    selected = {i for _, i in fit([(blocks[i], i) for i in ranked], CAPS[-1])}
    if selected != indices:
        raise ValueError("independent BM25 replay disagrees with the raw control")
    return {i for _, i in fit([(blocks[i], i) for i in ranked[:20]], CAPS[-1])}


def build():
    reports = discovery()
    pending = {}
    hashes = {}
    controls = {}
    selections = {}
    for d, data, queries in checked_inputs():
        if d.parent == L:
            rows, question, truncated = data
            order = local(rows, question)
            views = {cap: set(conversation(order, cap)[1]) for cap in CAPS}
            selections[str(d)] = {cap: sha(conversation(order, cap)[0]) for cap in CAPS}
            pending[d] = rows, truncated, views
        elif d.parent == M:
            sessions, info = data
            mentor = [
                (f"{i}.{j}", body)
                for i, session in enumerate(sessions)
                for j, (role, body) in enumerate(turns(session, info["context"]))
                if role == "user"
            ]
            views = {cap: select(mentor, cap)[0] for cap in CAPS}
            selections[str(d)] = {cap: sha(text) for cap, text in views.items()}
            pending[d] = mentor, views
            hashes[str(d)] = sha(json.dumps(info["context"], sort_keys=True))
        else:
            steps, info = data
            home = ROOT / "b3/amabench" / d.name / "atlas-native"
            raw = home / "raw"
            if raw.resolve() != raw.absolute() or any(p.resolve() != p.absolute() for p in raw.glob("rollout-*.jsonl")):
                raise ValueError("unexpected public export path")
            pairs, sources = load_steps(home, info["atlas"]["native"]["ids"])
            if pairs != {s["turn_idx"]: (s["action"] or "", str(s["observation"] or "")) for s in steps}:
                raise ValueError("public tool export differs from original trajectory")
            lookup = {(sid, cid): n for n, (sid, cid, _, _) in sources.items()}
            blocks = {s["turn_idx"]: step_text(s) for s in steps}
            views = {}
            for key, expected in queries.items():
                report = reports.pop((d.name, key))
                if sha(report["query"]) != expected:
                    raise ValueError("D47 question drift")
                tools = [item["tool"] for item in report["matches"]]
                order = [lookup[t["session_id"], t["call_id"]] for t in tools]
                if len(order) != len(set(order)):
                    raise ValueError("duplicate locator")
                ranked = [(blocks[i], i) for i in order]
                packed = {cap: {i for _, i in fit(ranked, cap)} for cap in CAPS}
                control, indices = raw_bm25(steps, report["query"])
                ids = {steps[i]["turn_idx"] for i in indices}
                if control != "\n\n".join(blocks[i] for i in sorted(ids)) or len(control.encode()) > CAPS[-1]:
                    raise ValueError("raw step control changed")
                capped = capped_control(blocks, pairs, report["query"], ids)
                controls[d, key] = info["domain"], ids, capped
                selections[f"{d}/{key}"] = {
                    "bm25": sha(control),
                    "capped": sha("\n\n".join(blocks[i] for i in sorted(capped))),
                    "expanded": {cap: sha("\n\n".join(blocks[i] for i in sorted(packed[cap]))) for cap in CAPS},
                }
                views[key] = report["query"], set(order), packed
            pending[d] = blocks, views
            hashes[str(d)] = sha(json.dumps(sources, sort_keys=True))
    if reports or len(pending) != 185:
        raise ValueError("unpaired reports or incomplete development sweep")
    return pending, hashes, controls, selections


def score(pending, controls):
    totals = defaultdict(Counter)
    failures = defaultdict(list)
    comparisons = defaultdict(lambda: defaultdict(list))
    for d, data in pending.items():
        ref = read(d / "reference.json")
        if d.parent == M:
            mentor, views = data
            literals = [value[0] for _, value in ref["history_regex"] if isinstance(value, list)]
            for cap in CAPS:
                counts = totals[f"mentor_{cap}"]
                body = re.sub(r"(?m)^\[\d+\.\d+:\d+\] ", "", views[cap])
                for name, text in (("available", "\n".join(t for _, t in mentor)), ("selected", body)):
                    found = sum(bool(re.search(r"(?<!\w)" + re.escape(x) + r"(?!\w)", text)) for x in literals)
                    counts[name] += found
                    counts[name + "_complete"] += found == len(literals)
                    if found < len(literals):
                        failures[f"mentor_{cap}_{name}"].append(d.name)
                counts["literals"] += len(literals)
                counts["groups"] += 1
            continue
        if d.parent == L:
            rows, truncated, views = data
            targets = set(ref["eligible_turns"])
            if not targets:
                continue
            if truncated & targets or targets - rows.keys():
                raise ValueError("incomplete annotated turn in public export")
            cases = [("turns", d.name, targets, set(rows), views)]
        else:
            rows, views = data
            cases = []
            for key, (question, located, packed) in views.items():
                explicit = requested(question) & rows.keys()
                extra = (requested(ref[key]["answer"]) & rows.keys()) - explicit
                for kind, targets in (("explicit", explicit), ("additional", extra), ("union", explicit | extra)):
                    if targets:
                        stratum, control, capped = controls[d, key]
                        current = int(targets <= packed[CAPS[-1]])
                        baseline = int(targets <= control)
                        limited = int(targets <= capped)
                        delta = current - baseline
                        comparisons[kind][stratum, d.name].append(delta)
                        comparisons[kind + "_cap_effect"][stratum, d.name].append(limited - baseline)
                        comparisons[kind + "_vs_capped"][stratum, d.name].append(current - limited)
                        if delta < 0 and not limited:
                            failures[f"{kind}_loss_shared_with_cap"].append(f"{d.name}/{key}")
                        if delta:
                            direction = "gain" if delta > 0 else "loss"
                            failures[f"{kind}_{direction}_vs_bm25"].append(f"{d.name}/{key}")
                        cases.append((kind, f"{d.name}/{key}", targets, located, packed))
        for kind, key, targets, located, packed in cases:
            minimum = len("\n\n".join(rows[i] for i in sorted(targets)).encode())
            for cap in CAPS:
                counts = totals[f"{kind}_{cap}"]
                counts["queries"] += 1
                counts["targets"] += len(targets)
                counts["hits"] += len(targets & packed[cap])
                counts["located"] += targets <= located
                counts["fits"] += minimum <= cap
                if targets <= packed[cap]:
                    outcome = "delivered"
                elif minimum > cap:
                    outcome = "over_budget"
                elif not targets <= located:
                    outcome = "absent_from_candidates"
                else:
                    outcome = "packing"
                counts[outcome] += 1
                if outcome != "delivered":
                    failures[f"{kind}_{cap}_{outcome}"].append(key)
    return totals, failures, {kind: compare(groups) for kind, groups in comparisons.items()}


def main(name):
    if not re.fullmatch(r"[\w-]+", name):
        raise ValueError("expected a fresh local run name")
    out = BASE / name
    out.mkdir(exist_ok=False)
    pending, hashes, controls, selections = build()
    hashes["discovery"] = digest(BASE / "p5-all.gz")
    (out / "supplement.json").write_text(json.dumps(hashes, sort_keys=True), encoding="utf8")
    (out / "selections.json").write_text(json.dumps(selections, sort_keys=True), encoding="utf8")
    totals, failures, paired = score(pending, controls)
    for label, values in (("totals", totals), ("failures", failures), ("paired", paired)):
        (out / f"{label}.json").write_text(json.dumps(values, indent=2, sort_keys=True), encoding="utf8")
    print(json.dumps(totals, sort_keys=True))
    print(json.dumps(paired, sort_keys=True))


if __name__ == "__main__":
    main(sys.argv[1])

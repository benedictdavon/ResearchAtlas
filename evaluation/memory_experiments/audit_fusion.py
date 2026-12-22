"""Offline rank-fusion controls on public AMA development exports, with and without locator labels."""

import json
from collections import Counter
from itertools import zip_longest

from atlaslib.find import BM25, query_tokens, tokens
from evaluation.longmemeval.data import fit, words
from evaluation.memory_experiments.baseline import ROOT, A, read
from evaluation.memory_experiments.observations import load_steps, requested


def rankings(steps, labelled, questions):
    ids = sorted(steps)
    actions = [(f"Step {i}:\n" if labelled else "") + "Action: " + steps[i][0] for i in ids]
    full = [action + "\nObservation: " + steps[i][1] for action, i in zip(actions, ids, strict=True)]
    indexes = [BM25([tokens(doc) for doc in docs]) for docs in (actions, full)]
    reports = {}
    for question in questions:
        terms = query_tokens(words(question["text"]))
        lists = []
        scores = Counter()
        for index in indexes:
            pairs = [(i, index.score(n, terms)) for n, i in enumerate(ids)]
            order = [i for i, score in sorted(pairs, key=lambda p: -p[1]) if score]
            lists.append(order)
            for rank, i in enumerate(order, 1):
                scores[i] += 1 / (60 + rank)
        reports[question["uuid"]] = {
            "action": lists[0],
            "full": lists[1],
            "alternate": list(dict.fromkeys(i for pair in zip_longest(*lists) for i in pair if i is not None)),
            "rrf": sorted(scores, key=lambda i: (-scores[i], i)),
        }
    return reports


def pack(steps, sources, runs, totals):
    """Use the same complete, cited evidence for every arm. Only the order differs."""
    blocks = {
        i: f"[{sources[i][0]} {sources[i][1]}]\nStep {i}:\nAction: {action}\nObservation: {result}"
        for i, (action, result) in steps.items()
    }
    for report in runs.values():
        for arm, order in list(report.items()):
            chosen = fit(((blocks[i], i) for i in order), 16_000)
            size = len("\n\n".join(text for text, _ in chosen).encode())
            if size > 16_000:
                raise ValueError("pack exceeded budget")
            totals[arm + "_bytes"] += size
            report[arm + "_packed"] = [i for _, i in chosen]


def audit():
    cases = read(A / "manifest.json")["cases"]
    if [case["case"] for case in cases] != [f"case-{i:03}" for i in range(1, 51)]:
        raise ValueError("expected the 50 public development cases")
    totals = Counter()
    results = {}
    for entry in cases:
        case = A / entry["case"]
        info = read(case / "case.json")
        home = ROOT / "b3/amabench" / case.name / "atlas-native"
        raw = home / "raw"
        if raw.resolve() != raw.absolute() or any(p.resolve() != p.absolute() for p in raw.glob("rollout-*.jsonl")):
            raise ValueError("redirected public input")
        steps, sources = load_steps(home, info["atlas"]["native"]["ids"])
        questions = info["questions"]
        runs = {flag: rankings(steps, flag, questions) for flag in (True, False)}
        pack(steps, sources, runs[True], totals)
        # Neither reference answers nor target IDs enter ranking.
        refs = read(case / "reference.json")
        for q in questions:
            key = q["uuid"]
            totals["questions"] += 1
            explicit = requested(q["text"]) & steps.keys()
            extra = (requested(refs[key]["answer"]) & steps.keys()) - explicit
            for kind, targets in (("explicit", explicit), ("additional", extra)):
                if not targets:
                    continue
                totals[kind + "_questions"] += 1
                totals[kind + "_targets"] += len(targets)
                for flag, run in runs.items():
                    for k in (5, 10, None) if flag else (5, 10):
                        prefix = f"{'labelled' if flag else 'masked'}_{kind}_{k or '16kb'}"
                        suffix = "_packed" if k is None else ""
                        control = targets <= set(run[key]["action" + suffix][:k])
                        for arm in ("action", "full", "alternate", "rrf"):
                            order = run[key][arm + suffix]
                            row = results.setdefault(prefix, {}).setdefault(arm, Counter())
                            hits = targets.intersection(order[:k])
                            complete = targets == hits
                            row["hits"] += len(hits)
                            row["complete"] += complete
                            row["wins"] += complete and not control
                            row["losses"] += control and not complete
    if totals["questions"] != 200:
        raise ValueError("incomplete public development sweep")
    return {"totals": totals, "results": results}


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2))

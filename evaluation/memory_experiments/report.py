"""Paired development contrasts. Resample groups, stratifying by suite metadata."""

import json
import random
import statistics
import sys
from collections import Counter, defaultdict

from evaluation.longmemeval.data import read, write

from .baseline import ROOT, A, L, M, P


def compare(groups):
    rng = random.Random("ra-memory-v1")
    split = defaultdict(list)
    for (stratum, _), vals in groups.items():
        split[stratum].append((sum(vals), len(vals)))
    draws = []
    for _ in range(10000):
        total = count = 0
        for strata in split.values():
            for delta, n in rng.choices(strata, k=len(strata)):
                total += delta
                count += n
        draws.append(total / count)
    draws.sort()
    pairs = [x for v in groups.values() for x in v]
    return dict(
        n=len(pairs),
        groups=len(groups),
        wins=sum(x > 0 for x in pairs),
        losses=sum(x < 0 for x in pairs),
        delta=statistics.mean(pairs),
        ci=[draws[249], draws[9749]],
    )


def summary(out, p):
    by_arm = defaultdict(dict)
    rows = read((P if p == L else p) / "metrics.json")["rows"]
    historical = {(r["case"], str(r.get("uuid", r.get("task", "q")))): r for r in rows}
    for f in sorted((out / p.parent.name).glob("*/scores.json")):
        for row in read(f):
            key = (row["case"], row["key"])
            arm = row["arm"]
            if key in by_arm[arm] or key not in historical:
                raise ValueError(key)
            if row.get("correct", row.get("original")) != historical[key].get(arm):
                raise ValueError((arm, key))
            by_arm[arm][key] = row
    if not by_arm or any(len(g) != len(rows) for g in by_arm.values()):
        raise ValueError("missing assignments")
    results = {}
    for arm, tasks in by_arm.items():
        arm_stats = {"bytes": sum(r["bytes"] for r in tasks.values())}
        for field in [
            "complete",
            "recall",
            "terms",
            "correct",
            "markers",
            "ref_markers",
            "original",
            "verified",
            "original_perfect",
            "verified_perfect",
            "changed",
            "ms",
            "verify_ms",
        ]:
            values = sorted(r[field] for r in tasks.values() if r.get(field) is not None)
            if values:
                arm_stats[field] = [len(values), sum(values), statistics.mean(values)]
                if field in ("ms", "verify_ms"):
                    arm_stats[field] = [statistics.median(values), values[int(0.95 * len(values)) - 1]]
        results[arm] = arm_stats
    contrasts = {}
    for a, b, k, j in {
        L: [
            ("D9", "routedTime20000", "complete", "complete"),
            ("D8", "routedTime20000", "complete", "complete"),
            ("D9", "derived20000", "complete", "complete"),
        ],
        A: [("C", "hybrid", "complete", "complete"), ("C", "focus20000", "terms", "terms")],
        M: [
            ("R9", "R9", "original", "verified"),
            ("R9", "R9", "original_perfect", "verified_perfect"),
            ("K", "K", "original", "verified"),
            ("F", "F", "original", "verified"),
            ("R9", "sentences10000", "complete", "complete"),
        ],
    }[p]:
        groups = defaultdict(list)
        for key, row in by_arm[a].items():
            if k not in row:
                continue
            meta = historical[key]
            stratum = meta.get("stratum", meta.get("domain", meta.get("sessions")))
            groups[stratum, key[0]].append(by_arm[b][key][j] - row[k])
        contrasts[f"{a}.{k}-{b}.{j}"] = compare(groups)
    return dict(arms=results, contrasts=contrasts)


def main():
    out = ROOT / sys.argv[1]
    result = {p.parent.name: summary(out, p) for p in (L, A, M)}
    tokens = defaultdict(Counter)
    for line in (out / "tokens.jsonl").read_text().splitlines():
        case, key, arm, c, t, version = json.loads(line)
        tokens[case.split("/")[0] + "/" + arm].update(dict(n=1, context=c, prompt=t))
    result["tokens"] = tokens
    write(out / "report.json", result)
    for p in (L, A, M):
        print(result[p.parent.name]["contrasts"])


if __name__ == "__main__":
    main()

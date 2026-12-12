"""Audit a locked development screen without making any calls."""

import ast
import json
import statistics
import sys
from collections import defaultdict

from evaluation.longmemeval.data import digest, read, write
from evaluation.longmemeval.phase2 import token_sum
from evaluation.longmemeval.phase3 import citation_support
from evaluation.memorycode import __main__ as mc

from .baseline import DATA, ROOT, A, L, M, sha
from .report import compare
from .screen import ORDERED, PAIRS, QA


def usage(files):
    values = [read(f) for f in files if f.exists()]
    if not values:
        return {}
    times = sorted(r["elapsed_ms"] for r in values)
    return dict(
        n=len(values),
        input=sum(token_sum(r["usage"]) for r in values),
        cache_read=sum(r["usage"].get("cache_read_input_tokens", 0) for r in values),
        cache_write=sum(r["usage"].get("cache_creation_input_tokens", 0) for r in values),
        output=sum(r["usage"]["output_tokens"] for r in values),
        latency=[statistics.median(times), times[int(0.95 * len(times)) - 1]],
    )


def applicability(out, tasks, arms):
    """Compare only rules scorable on both answers as a secondary diagnostic."""
    sys.path.insert(0, str(DATA.parent / "code"))
    from extract_objects import get_all_objects

    matched = {arm: [] for arm in arms}
    for case, pair in tasks.items():
        if any(pair[a].get("score") is None for a in arms):
            continue
        checks = read(M / case / "reference.json")["history_regex"]
        table = []
        for arm in arms:
            item = pair[arm]
            answer = read(out / f"r{item['i']}/response.json")["result"]
            values = [mc.compute_score(answer, k, v, get_all_objects) for k, v in checks]
            item["failed"] = [i for i, x in enumerate(values) if x == 0]
            item["skipped"] = [i for i, x in enumerate(values) if x is None]
            table.append(values)
        common = [row for row in zip(*table, strict=True) if None not in row]
        if common:
            for index, arm in enumerate(arms):
                matched[arm].append(statistics.mean(row[index] for row in common))
    return {k: statistics.mean(v) if v else None for k, v in matched.items()}


def audit(out):
    cfg = read(out / "lock.json")
    if digest(out / "jobs.json") != cfg["jobs"]:
        raise ValueError("screen drift")
    jobs = read(out / "jobs.json")
    results = {}
    for p, (left, right) in (QA if cfg.get("qa") else ORDERED if cfg.get("work_org") else PAIRS).items():
        suite = p.parent.name
        tasks = defaultdict(dict)
        totals = {}
        for arm in [left, right]:
            ids = [i for i, j in enumerate(jobs) if j["suite"] == suite and j["arm"] == arm]
            if len(ids) != 12:
                raise ValueError(arm)
            for i in ids:
                d = out / f"r{i}"
                j = jobs[i]
                source = p / j["case"]
                entry = dict(i=i, prompt=sha(j["prompt"]))
                if (d / "score.json").exists():
                    response = read(d / "response.json")
                    expected = sha(json.dumps([j["system"], j["prompt"], cfg["model"], cfg["effort"]]))
                    if read(d / "attempt.json")["input"] != expected or response["model"] != cfg["model"]:
                        raise ValueError(i)
                    entry.update(read(d / "score.json"))
                    if p == L:
                        ref = read(source / "reference.json")
                        entry.update(
                            citation_support(
                                response["result"],
                                j["prompt"].partition("History:\n")[2],
                                set(ref["eligible_turns"]),
                                set(ref["eligible_sessions"]),
                            )
                        )
                    if p == M:
                        try:
                            tree = ast.parse(mc.extract_code(response["result"]))
                            entry["definitions"] = sum(
                                isinstance(n, (ast.FunctionDef, ast.ClassDef)) for n in ast.walk(tree)
                            )
                        except SyntaxError:
                            entry["definitions"] = None
                tasks[j["case"]][arm] = entry
            rows = [x[arm] for x in tasks.values()]
            scores = [x["score"] for x in rows if x.get("score") is not None]
            totals[arm] = dict(
                assigned=len(ids),
                scored=len(scores),
                value=sum(scores) / len(ids),
                completed=statistics.mean(scores) if scores else None,
                reader=usage([out / f"r{i}/response.json" for i in ids]),
                judge=usage([out / f"j{i}/response.json" for i in ids]),
            )
            if p == M:
                totals[arm].update(
                    perfect=sum(bool(x.get("perfect")) for x in rows),
                    verified=sum((x.get("verified") or [0])[0] or 0 for x in rows) / len(ids),
                    verified_perfect=sum(bool(x.get("verified", [0, False])[1]) for x in rows),
                )
            if p == L:
                totals[arm].update(
                    {k: sum(x.get(k, 0) for x in rows) for k in ("citations", "valid_citations", "gold_citations")}
                )

        def stratum(name, p=p):
            if p == A:
                return read(A / name / "case.json")["domain"]
            if p == M:
                return read(M / name / "case.json")["sessions"] >= 50
            return next(r["D9"] for r in read(L.parent / "phase3/holdout100/metrics.json")["rows"] if r["case"] == name)

        paired = {
            (stratum(k), k): [v[right]["score"] - v[left]["score"]]
            for k, v in tasks.items()
            if v[left].get("score") is not None and v[right].get("score") is not None
        }
        results[suite] = dict(
            totals=totals,
            contrast=compare(paired) if paired else {},
            identical=sum(v[left]["prompt"] == v[right]["prompt"] for v in tasks.values()),
            tasks=tasks,
        )
        if p == M:
            results[suite]["common"] = applicability(out, tasks, (left, right))
            perfect = {
                (stratum(k), k): [v[right]["perfect"] - v[left]["perfect"]]
                for k, v in tasks.items()
                if v[left].get("perfect") is not None and v[right].get("perfect") is not None
            }
            results[suite]["perfect_contrast"] = compare(perfect) if perfect else {}
    return results


if __name__ == "__main__":
    out = ROOT / sys.argv[1]
    report = audit(out)
    write(out / "screen-report.json", report)
    for suite, result in report.items():
        print(suite, {k: v for k, v in result.items() if k != "tasks"})

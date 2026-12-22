"""Build label-free development contexts before scoring. Existing public exports only."""

import gzip
import json
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor

from evaluation.amabench import __main__ as ama
from evaluation.longmemeval.data import digest, fit, read, write

from . import observations as obs
from . import reasoning as qa
from .account import payload
from .baseline import ROOT, A, L, freeze, sha
from .retrieval import FOLLOW, history_rows
from .study import record, score


def build(job):
    base, old, d, dest = job
    dest.mkdir(parents=True)
    home = base / d.parent.parent.name / d.name
    with gzip.open(old / "contexts.gz") as f:
        saved = json.load(f)
    trace = read(old / "trace.json")
    tasks = {}
    if d.parent == L:
        home = home / "atlas"
        rows = history_rows(home, read(home / "meta.json"))
        if {k: sha(t) for k, t in rows.items()} != trace["sources"]:
            raise ValueError("source drift")
        q = read(d / "question.json")
        arms = tasks["q"] = {k: saved["q"][k] for k in ("routedTime20000", "derived20000")}
        trace["local_order"] = {}
        for name, plural, units in [
            ("original", False, False),
            ("plural", True, False),
            ("units", False, True),
            ("local", True, True),
        ]:
            start = time.perf_counter()
            ranked = qa.local(rows, q, plural, units)
            ms = (time.perf_counter() - start) * 1000
            trace["local_order"][name] = [k for _, k in ranked]
            for cap in (10000, 15000, 20000) if name == "local" else (20000,):
                arms[name + str(cap)] = record(*qa.conversation(ranked, cap), ms=ms)
            if name == "local":
                adaptive = 20000 if FOLLOW.search(q["text"]) or qa.TIME.search(q["text"]) else 10000
                arms["adaptive"] = record(*qa.conversation(ranked, adaptive), ms=ms)
                arms["lead"] = record(*qa.conversation(ranked, adaptive, lead=5000), ms=ms)
                for limit in (5000, 7500):
                    arms[f"small{limit}"] = record(
                        *qa.conversation(ranked, 20000 if adaptive == 20000 else limit), ms=ms
                    )
                timed = [(qa.calendar(t), k) for t, k in ranked] if qa.TIME.search(q["text"]) else ranked
                arms["calendar"] = record(*qa.conversation(timed, 20000), ms=(time.perf_counter() - start) * 1000)
        if arms["original20000"]["sha"] != arms["derived20000"]["sha"]:
            raise ValueError("local control drift")
    else:
        info = read(d / "case.json")
        steps, sources = obs.load_steps(home / "atlas-native", info["atlas"]["native"]["ids"])
        if json.loads(json.dumps(sources)) != trace or steps != {
            r["turn_idx"]: (r["action"] or "", str(r["observation"] or "")) for r in read(d / "steps.json")
        }:
            raise ValueError("source drift")
        for q in info["questions"]:
            k = q["uuid"]
            arms = tasks[k] = {a: saved[k][a] for a in ("C", "hybrid", "ledger")}
            for name, cap in [("edges", 20000), ("timeline", 20000), ("short", 10000), ("selective", 20000)]:
                t = time.perf_counter()
                arms[name] = record(
                    *qa.timeline(steps, q["text"], cap, name != "edges", name == "selective"),
                    ms=(time.perf_counter() - t) * 1000,
                )
            links = {}
            t = time.perf_counter()
            arms["linked"] = record(
                *qa.timeline(steps, q["text"], 20000, selective=True, protect=5, links=links),
                ms=(time.perf_counter() - t) * 1000,
            )
            arms["linked"]["links"] = links
            for name, opts in [
                ("top1", dict(protect=1)),
                ("top3", dict(protect=3)),
                ("top5", dict(protect=5)),
                ("noOrigin", dict(origin=False)),
                ("noChanges", dict(changes=False)),
            ]:
                t = time.perf_counter()
                arms[name] = record(
                    *qa.timeline(steps, q["text"], 20000, selective=True, **opts), ms=(time.perf_counter() - t) * 1000
                )
    if any(v["bytes"] > 20000 for arms in tasks.values() for v in arms.values()):
        raise ValueError("cap exceeded")
    with gzip.open(dest / "contexts.gz", "xt", encoding="utf8") as f:
        json.dump(tasks, f, ensure_ascii=False)
    write(dest / "trace.json", trace)
    return digest(dest / "contexts.gz")


def evaluate(d, dest, stream):
    with gzip.open(dest / "contexts.gz") as f:
        tasks = json.load(f)
    for k, arms in tasks.items():
        for name, item in arms.items():
            system, prompt = payload(d, k, name, item["context"])
            stream.write(
                json.dumps([d.parent.parent.name + "/" + d.name, k, name, item["context"], system, prompt]) + "\n"
            )
    metrics = score(d, tasks, read(dest / "trace.json"))
    if d.parent == L:
        gold = set(read(d / "reference.json")["eligible_turns"])
        if gold:
            for metric in metrics:
                item = tasks["q"][metric["arm"]]
                if metric["arm"] in ("adaptive", "lead"):
                    # Only complete turns count. A partial block at the boundary cannot earn credit.
                    blocks = re.split(r"\n\n(?=\[S\d+\.\d+\] ### )", item["context"])
                    if [t.split("]", 1)[0][1:] for t in blocks] != item["ids"]:
                        raise ValueError("misaligned source blocks")
                    front = fit(list(zip(blocks, item["ids"], strict=True)), 5000, contiguous=True)
                    metric["first_complete"] = gold.issubset(k for _, k in front)
    if d.parent == A:
        steps = {r["turn_idx"]: ama.step_text(r) for r in read(d / "steps.json")}
        refs = read(d / "reference.json")
        for m in metrics:
            k = m["key"]
            body = tasks[k][m["arm"]]["context"]
            expanded = body
            if m["arm"] == "linked":
                for n, src in tasks[k]["linked"]["links"].items():
                    original = steps[int(n)]
                    head, _, result = original.partition("\nObservation: ")
                    marker = head + f"\nObservation: [identical to observation at step {src}]"
                    if (
                        marker not in body
                        or steps[src] not in body
                        or not steps[src].endswith("\nObservation: " + result)
                    ):
                        raise ValueError("invalid observation link")
                    expanded = expanded.replace(marker, original, 1)
                if expanded != tasks[k]["top5"]["context"]:
                    raise ValueError("lossy compaction")
            cited = obs.requested(refs[k]["answer"]) & steps.keys()
            if cited:
                m["ref_recovered"] = sum(steps[n] in expanded for n in cited) / len(cited)
                m["ref_full"] = sum(steps[n] in body for n in cited) / len(cited)
            m["all_pairs"] = sum(t in body for t in steps.values()) / len(steps)
    write(dest / "scores.json", metrics)


def main(base, old, out):
    freeze(out)
    jobs = [
        (base, old / p.parent.name / d.name, d, out / p.parent.name / d.name)
        for p in (L, A)
        for d in sorted(p.glob("case-*"))
    ]
    if len(jobs) != 150:
        raise ValueError("development data only")
    with ProcessPoolExecutor(5) as pool:
        hashes = list(pool.map(build, jobs))
    write(
        out / "inputs.json", dict(base=digest(base / "freeze.json"), study=digest(old / "freeze.json"), contexts=hashes)
    )
    with gzip.open(out / "requests.gz", "xt", encoding="utf8") as stream:
        for _, _, d, dest in jobs:
            evaluate(d, dest, stream)


if __name__ == "__main__":
    main(*(ROOT / x for x in sys.argv[1:]))

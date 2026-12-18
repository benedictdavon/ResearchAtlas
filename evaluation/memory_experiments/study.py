"""Offline only. Persist contexts before joining any labels or verdicts."""

import gzip
import json
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor

from evaluation.amabench import __main__ as ama
from evaluation.longmemeval import phase3
from evaluation.longmemeval.data import digest, read, write
from evaluation.memorycode import __main__ as mc

from . import instructions as ins
from . import observations as o
from . import retrieval as r
from .baseline import DATA, ROOT, A, L, M, P, freeze, sha

CAPS = (5000, 10000, 20000)


def record(ctx, ids=(), ranks=(), ms=None):
    return dict(context=ctx, ids=ids, rank=ranks, sha=sha(ctx), bytes=len(ctx.encode()), ms=ms)


def control(old):
    return {
        a: record(row["context"], row.get("turns", []), ms=row.get("retrieval_ms"))
        for a, row in old.items()
        if a in ("C", "D8", "D9", "F", "K", "R8", "R9", "R9n", "R8n", "R9o", "R8o")
    }


def build(base, d, dest):
    home = base / d.parent.parent.name / d.name / "atlas"
    tasks = {}
    trace = {}
    if d.parent == L:
        q = read(d / "question.json")
        old = read(P / d.name / "contexts.json")
        queries = old["D9"]["query_terms"]
        meta = read(home / "meta.json")
        rows = r.history_rows(home, meta)
        index, sections, legacy = phase3.candidates(home, meta, queries, True, 1000)
        trace = dict(
            legacy=[k for _, k in legacy], truncated=meta["truncated"], sources={k: sha(t) for k, t in rows.items()}
        )
        arms = control(old)
        start = time.perf_counter()
        ordering = r.prioritize(rows, q, r.rank(rows, q, [r.words(q["text"]), *queries]), temporal=True)
        trace["order"] = [k for _, k in ordering]
        trace["rank_ms"] = 1000 * (time.perf_counter() - start)
        for cap in CAPS:
            for name, (text, ids) in r.contexts(rows, q, queries, legacy, index + sections, cap):
                if len(text.encode()) > cap:
                    raise ValueError("over budget")
                arms[name + str(cap)] = record(text, ids)
        for name, ref in [("fixed0", "D8"), ("fixed50", "D9")]:
            if arms[name + "20000"]["sha"] != arms[ref]["sha"]:
                raise ValueError("baseline drift")
        tasks["q"] = arms
    elif d.parent == A:
        info = read(d / "case.json")
        old = read(d / "contexts.json")
        steps, trace = o.load_steps(home.with_name("atlas-native"), info["atlas"]["native"]["ids"])
        if steps != {s["turn_idx"]: (s["action"] or "", str(s["observation"] or "")) for s in read(d / "steps.json")}:
            raise ValueError("pair mismatch")
        for q in info["questions"]:
            key = q["uuid"]
            arms = control(old[key])
            for name, kwargs in [
                (f"g{g}-{lim}", dict(group=g, limit=lim)) for g in (1, 25) for lim in (0, 512, 1024, None)
            ] + [
                ("reserve", dict(priority=True)),
                ("adjacent", dict(priority=True, neighbor=True)),
                ("compact", dict(priority=True, neighbor=True, compact=True)),
            ]:
                for cap in CAPS if name in ("reserve", "compact", "adjacent") else (20000,):
                    t = time.perf_counter()
                    text, ids, ranks = o.select(steps, q["text"], cap, **kwargs)
                    arms[name + str(cap)] = record(text, ids, ranks, 1000 * (time.perf_counter() - t))
            for cap in CAPS:
                t = time.perf_counter()
                text, ids = o.focus(steps, q["text"], cap)
                arms["focus" + str(cap)] = record(text, ids, ms=1000 * (time.perf_counter() - t))
            if len(o.requested(q["text"])) and not o.requested(q["text"]).issubset(arms["reserve20000"]["ids"]):
                arms["hybrid"] = arms["focus20000"]
            else:
                arms["hybrid"] = arms["reserve20000"]
            start = time.perf_counter()
            text, ids = o.ledger(steps, q["text"], 20000)
            arms["ledger"] = record(text, ids, ms=1000 * (time.perf_counter() - start))
            if arms["g1-None20000"]["sha"] != arms["C"]["sha"]:
                raise ValueError(("raw control drift", d, key))
            tasks[key] = arms
    else:
        info = read(d / "case.json")
        old = read(d / "contexts.json")
        turns = [
            (f"{i}.{j}", b)
            for i, t in enumerate(read(d / "sessions.json"))
            for j, (role, b) in enumerate(mc.turns(t, info["context"]))
            if role == "user"
        ]
        trace = dict(sources={k: sha(b) for k, b in turns}, imports=ins.required(turns))
        for key in old:
            arms = control(old[key])
            for mode in ("all", "subject", "rules", "priority", "sentences", "ordered"):
                for cap in CAPS:
                    t = time.perf_counter()
                    text, ids = ins.extracts(turns, cap, mode)
                    arms[mode + str(cap)] = record(text, ids, ms=1000 * (time.perf_counter() - t))
            tasks[key] = arms
    with gzip.open(dest / "contexts.gz", "wt", encoding="utf8") as f:
        json.dump(tasks, f, ensure_ascii=False)
    write(dest / "trace.json", trace)
    return tasks, trace


def score(d, tasks, trace):
    out = []
    if d.parent == M:
        sys.path.insert(0, str(DATA.parent / "code"))
        from extract_objects import get_all_objects

        rules = read(d / "reference.json")["history_regex"]
        literals = [v[0] for _, v in rules if isinstance(v, list)]
    elif d.parent == L:
        gold = set(read(d / "reference.json")["eligible_turns"])
    else:
        steps = {s["turn_idx"]: s for s in read(d / "steps.json")}
        questions = {q["uuid"]: q["text"] for q in read(d / "case.json")["questions"]}
        refs = read(d / "reference.json")
    for key, arms in tasks.items():
        for arm, row in arms.items():
            text = row["context"]
            m = dict(case=d.name, key=key, arm=arm, bytes=row["bytes"], ms=row["ms"])
            if d.parent == L:
                if gold:
                    missing = sorted(gold - set(row["ids"]))
                    m.update(
                        missing=missing,
                        complete=not missing,
                        recall=1 - len(missing) / len(gold),
                        absent=sorted(gold - set(trace["legacy"])),
                    )
                if arm in ("D8", "D9", "C"):
                    judge = phase3.locate(P, {"case": d.name}, arm, "judge")
                    m["correct"] = phase3.verdict(read(judge)["result"])
            elif d.parent == A:
                wanted = o.requested(questions[key])
                if wanted:
                    missing = [
                        n
                        for n in sorted(wanted)
                        if n not in steps
                        or ama.step_text(steps[n]) not in text.replace(f"Step {n}.\nAction:", f"Step {n}:\nAction:")
                    ]
                    m.update(
                        complete=not missing,
                        wanted=sorted(wanted),
                        missing=missing,
                        markers=all(re.search(rf"\bstep {n}[:.]", text, re.I) for n in wanted),
                    )
                cited = o.requested(refs[key]["answer"]) & steps.keys()
                if cited:
                    m["ref_markers"] = len([n for n in cited if re.search(rf"\bstep {n}[:.]", text, re.I)]) / len(cited)
                m["terms"] = ama.coverage(refs[key]["answer"], text)
                if arm in ("R9n", "R8n", "C", "F", "R9o", "R8o"):
                    m["correct"] = ama.ama_verdict(read(d / f"judge-{arm}-{key}.json")["result"])
            else:
                if literals:
                    miss = [v for v in literals if not re.search(r"(?<!\w)" + re.escape(v) + r"(?!\w)", text)]
                    m.update(missing=miss, complete=not miss, recall=1 - len(miss) / len(literals))
                if arm in ("R9", "R8", "K", "F", "C"):
                    raw = read(d / f"answer-{arm}-{key}.json")["result"]
                    code = mc.extract_code(raw)
                    start = time.perf_counter()
                    fixed = ins.apply_imports(code, trace["imports"])
                    m["verify_ms"] = 1000 * (time.perf_counter() - start)
                    m["changed"] = fixed != code
                    m["draft_hash"] = sha(code)
                    m["verified_hash"] = sha(fixed)
                    for field, answer in [("original", raw), ("verified", fixed)]:
                        s, perfect = mc.score_output(answer, rules, get_all_objects)
                        m[field] = s
                        m[field + "_perfect"] = perfect
                        m[field + "_failed"] = [
                            i for i, (k, v) in enumerate(rules) if mc.compute_score(answer, k, v, get_all_objects) == 0
                        ]
            out.append(m)
    return out


def run(job):
    base, d, dest = job
    start = time.perf_counter()
    dest.mkdir(parents=True)
    tasks, trace = build(base, d, dest)
    elapsed = time.perf_counter() - start
    write(dest / "scores.json", score(d, tasks, trace))
    return elapsed


def main():
    base, out = [ROOT / x for x in sys.argv[1:]]
    if read(base / "counts.json") != [6453, 1420, 64]:
        raise ValueError("baseline")
    freeze(out)
    write(
        out / "inputs.json",
        dict(base=digest(base / "freeze.json"), scorer=digest(DATA.parent / "code/extract_objects.py")),
    )
    jobs = [(base, d, out / p.parent.name / d.name) for p in (L, A, M) for d in sorted(p.glob("case-*"))]
    with ProcessPoolExecutor(5) as pool:
        times = list(pool.map(run, jobs))
    write(out / "seconds.json", times)


if __name__ == "__main__":
    main()

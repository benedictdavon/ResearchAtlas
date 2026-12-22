"""Quarantine unseen groups via metadata only. No predictions or reference answers."""

import re
import sys
from collections import Counter, defaultdict

from evaluation.amabench.__main__ import load
from evaluation.longmemeval.data import read, stratum, write

from .baseline import AM, DATA, LM, ROOT, A, L, M, sha


def key(x):
    return sha("ra-memory-v1/" + str(x))


def shape(text):
    return frozenset(re.findall(r"[a-z]+", text.lower()))


def near(a, b):
    return len(a & b) >= 0.8 * len(a | b)


def take(pool, quota, blocked):
    selected = defaultdict(list)
    counts = Counter()
    for group, uid, features in sorted(pool, key=lambda row: key(row[1])):
        if len(selected[group]) >= quota[group]:
            continue
        if any(near(features, x) for x in blocked):
            counts[group] += 1
            continue
        blocked.append(features)
        selected[group].append(key(uid))
    return dict(selected=selected, counts={g: len(selected[g]) for g in quota}, similar_skips=counts)


def longmem():
    manifests = sorted(L.parent.rglob("*manifest*.json"))
    used = {c["id"].removesuffix("_abs") for f in manifests for c in read(f)["cases"]}
    rows = read(LM)
    blocked = [shape(r["question"]) for r in rows if r["question_id"].removesuffix("_abs") in used]
    # Group paired variants by family and shared target session. Generic distractors do not define targets.
    families = defaultdict(set)
    for row in rows:
        families[row["question_id"].removesuffix("_abs")].update(row["answer_session_ids"])
    seen = set().union(*(families[k] for k in used))
    pool = []
    for row in sorted(rows, key=lambda r: (stratum(r) != "abstention", key(r["question_id"]))):
        family = row["question_id"].removesuffix("_abs")
        if family in used or families[family] & seen:
            continue
        used.add(family)
        seen.update(families[family])
        pool.append((stratum(row), row["question_id"], shape(row["question"])))
    quota = dict(
        zip(
            (
                "single-session-user",
                "single-session-assistant",
                "single-session-preference",
                "multi-session",
                "temporal-reasoning",
                "knowledge-update",
                "abstention",
            ),
            (12, 10, 6, 26, 26, 12, 8),
            strict=True,
        )
    )
    return dict(manifests=len(manifests), **take(pool, quota, blocked))


def trajectories():
    used = {c["episode_id"] for c in read(A / "manifest.json")["cases"]}
    rows = load(AM)
    blocked = [shape(r["task"]) for r in rows if r["episode_id"] in used]
    pool = [
        (r["domain"], r["episode_id"], shape(r["task"]))
        for r in rows
        if r["episode_id"] not in used and len({q["type"] for q in r["qa_pairs"]}) >= 4
    ]
    return take(pool, {r["domain"]: 8 for r in rows}, blocked)


def dialogues():
    used = {c["dialogue"] for c in read(M / "manifest.json")["cases"]}
    blocked = [shape(t["text"]) for d in M.glob("case-*") for t in read(d / "case.json")["tasks"]]
    picks = {"short": [], "long": []}
    eligible = Counter()
    for p in sorted(DATA.glob("dialogue_*.json"), key=lambda p: key(p.name)):
        if p.name in used:
            continue
        sessions = read(p)["sessions"]
        if len(sessions) < 10:
            continue
        group = "long" if len(sessions) >= 50 else "short"
        fresh = []
        for i, q in enumerate(sessions[-1]["history_eval_query"]):
            f = shape(q)
            if not any(near(f, x) for x in blocked + [t for _, t in fresh]):
                fresh.append((i, f))
        if len(fresh) >= 4:
            eligible[group] += 1
            if len(picks[group]) < 15:
                chosen = sorted(fresh, key=lambda x: key((p.name, x[0])))[:4]
                picks[group].append([key(p.name), [key((p.name, i)) for i, _ in chosen]])
                blocked.extend(f for _, f in chosen)
    return dict(selected=picks, counts={k: len(v) for k, v in picks.items()}, eligible=eligible)


if __name__ == "__main__":
    out = ROOT / sys.argv[1] / "quarantine.json"
    if out.exists():
        raise FileExistsError(out)
    write(out, dict(longmem=longmem(), ama=trajectories(), mc=dialogues()))

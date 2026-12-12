"""Recompute offline QA diagnostics and independently verify completed native screens."""

import gzip
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from math import comb

from evaluation.amabench import __main__ as ama
from evaluation.longmemeval import models, phase3
from evaluation.longmemeval.data import digest, read

from .account import payload
from .baseline import ROOT, A, L, sha
from .reasoning import advice
from .report import compare
from .screen import EFFORT, MODEL, QA, RUBRIC, qa_cases
from .screen_report import audit


def offline(out):
    costs = {}
    for line in (out / "tokens.jsonl").read_text(encoding="utf8").splitlines():
        name, k, arm, ctx, prompt, _ = json.loads(line)
        key = (name, k, arm)
        if key in costs:
            raise ValueError("duplicate cost")
        costs[key] = (ctx, prompt)
    for p in (L, A):
        scores = defaultdict(dict)
        suite = p.parent.name
        for path in sorted((out / suite).glob("*/scores.json")):
            for row in read(path):
                k = (path.parent.name, row["key"])
                arm = row["arm"]
                if k in scores[arm] or row["case"] != k[0]:
                    raise ValueError("case mismatch")
                row["context"], row["prompt"] = costs.pop((suite + "/" + k[0], k[1], arm))
                scores[arm][k] = row
        left = "derived20000" if p == L else "ledger"
        for name, values in scores.items():
            if values.keys() != scores[left].keys() or len(values) != (100 if p == L else 200):
                raise ValueError("incomplete development rows")
            rows = list(values.values())
            observed = [r for r in rows if "complete" in r]
            print(
                name,
                sum(r["complete"] for r in observed),
                "/",
                len(observed),
                sum(r["context"] for r in rows),
                sum(r["prompt"] for r in rows),
                {
                    f: round(statistics.mean(r[f] for r in rows if r.get(f) is not None), 5)
                    for f in ("ref_full", "ref_recovered", "ref_markers", "terms", "first_complete")
                    if any(r.get(f) is not None for r in rows)
                },
            )
        right = "adaptive" if p == L else "selective"
        for field in ("complete", "context") if p == L else ("complete", "ref_full", "terms", "context"):
            groups = defaultdict(list)
            for k, r in scores[right].items():
                if field not in r:
                    continue
                label = (
                    read(p / k[0] / "case.json")["domain"] if p == A else read(p / k[0] / "reference.json")["stratum"]
                )
                groups[label, k[0]].append(r[field] - scores[left][k][field])
            print(field, compare(groups))
    if costs:
        raise ValueError("unmatched costs")


def source_line(answer, context, gold):
    """Secondary audit only. Accept plain IDs on a final Sources line, never arbitrary prose."""
    last = answer.rstrip().split("\n")[-1]
    ids = set(re.findall(r"(?<![\w.])S\d{3,}\.\d+(?!\w|\.\d)", last)) if last.startswith("Sources:") else set()
    visible = set(re.findall(r"(?m)^\[(S\d{3,}\.\d+)\] ### ", context))
    return Counter(
        reported=len(ids),
        visible=len(ids & visible),
        annotated=len(ids & visible & gold),
        all_annotated=int(bool(gold) and gold.issubset(ids & visible)),
    )


def verify(out, expected, replay=None):
    cfg = read(out / "lock.json")
    if not cfg.get("qa") or not cfg.get("work_org") or digest(out / "lock.json") != expected:
        raise ValueError("wrong run")
    if (cfg["model"], cfg["effort"]) != (MODEL, EFFORT):
        raise ValueError("model drift")
    study = ROOT / cfg["study"]
    assignments = {(p.parent.name, name, k, arm) for p in QA for name, k in qa_cases(p, study) for arm in QA[p]}
    report = audit(out)
    jobs = read(out / "jobs.json")
    rubric = models.official_rubric(RUBRIC, cfg["rubric"])
    if len(jobs) != 48 or len(list(out.glob("*/attempt.json"))) != 96:
        raise ValueError("wrong number of attempts")
    sources = defaultdict(Counter)
    seen = set()
    versions = set()
    for i, j in enumerate(jobs):
        p = next(p for p in QA if p.parent.name == j["suite"])
        d = p / j["case"]
        if digest(d / "reference.json") != j["ref"]:
            raise ValueError("changed reference")
        ref = read(d / "reference.json")
        answer = read(out / f"r{i}/response.json")["result"]
        if p == L:
            sources[j["arm"]].update(
                source_line(answer, j["prompt"].partition("History:\n")[2], set(ref["eligible_turns"]))
            )
            prompt = rubric(
                ref["question_type"],
                read(d / "question.json")["text"],
                ref["answer"],
                answer,
                abstention=ref["stratum"] == "abstention",
            )
            verdict = phase3.verdict
        else:
            info = read(d / "case.json")
            q = next(x for x in info["questions"] if x["uuid"] == j["key"])
            prompt = ama.judge_prompt(info, q, ref[j["key"]]["answer"], answer)
            verdict = ama.ama_verdict
        if digest(study / j["suite"] / j["case"] / "trace.json") != j["trace"]:
            raise ValueError("changed source trace")
        question = read(d / "question.json")["text"] if p == L else q["text"]
        with gzip.open((replay or study) / j["suite"] / j["case"] / "contexts.gz") as f:
            text = json.load(f)[j["key"]]["adaptive" if p == L else j["arm"]]["context"]
        system, body = payload(d, j["key"], j["arm"], text)
        if p == A or j["arm"] == "checked":
            system += " " + advice(question, p == A)
        if (j["system"], j["prompt"]) != (system, body):
            raise ValueError("reader replay mismatch")
        for tag, system, content in [("r", j["system"], j["prompt"]), ("j", models.JUDGE_SYSTEM, prompt)]:
            path = out / f"{tag}{i}"
            response = read(path / "response.json")
            versions.add(response["version"])
            pin = sha(json.dumps([system, content, cfg["model"], cfg["effort"]]))
            if (
                read(path / "attempt.json")["input"] != pin
                or response["context_leak"]
                or response["model"] != cfg["model"]
            ):
                raise ValueError(path)
            if not response["limits"] or any(
                e.get("isUsingOverage") is not False
                or e.get("overageStatus") != "rejected"
                or e.get("status") != "allowed"
                for e in response["limits"]
            ):
                raise ValueError("unverified native usage")
        if verdict(response["result"]) != read(out / f"r{i}/score.json")["score"]:
            raise ValueError("verdict changed")
        seen.add((j["suite"], j["case"], j["key"], j["arm"]))
    if seen != assignments or len(seen) != 48 or len(versions) != 1:
        raise ValueError("assignment or version drift")
    for p, (a, b) in QA.items():
        suite = report[p.parent.name]
        if len(suite["tasks"]) != 12:
            raise ValueError("invalid task count")
        for pair in suite["tasks"].values():
            x, y = [jobs[pair[k]["i"]] for k in (a, b)]
            if (
                x["key"] != y["key"]
                or (x["system"] == y["system"]) != (p == A)
                or (x["prompt"] == y["prompt"]) != (p == L)
            ):
                raise ValueError("confounded pair")
        delta = suite["contrast"]
        wins, losses = delta["wins"], delta["losses"]
        n = wins + losses
        print(p.parent.name, "exact paired p", min(1, 2 * sum(comb(n, i) for i in range(min(wins, losses) + 1)) / 2**n))
    print("Secondary source-line counts", dict(sources))
    print("All reader and judge inputs, usage and verdicts verified", versions)


if __name__ == "__main__":
    directory = ROOT / sys.argv[1]
    if len(sys.argv) == 2:
        offline(directory)
    else:
        verify(directory, sys.argv[2], ROOT / sys.argv[3] if len(sys.argv) > 3 else None)

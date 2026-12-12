"""Locked paired native development screen. Explicit execution only, exclusive attempts."""

import gzip
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

from evaluation.amabench import __main__ as ama
from evaluation.longmemeval import models, phase3
from evaluation.longmemeval.data import digest, read, write
from evaluation.memorycode import __main__ as mc

from .account import payload
from .baseline import DATA, ROOT, A, L, M, P, freeze, sha
from .instructions import apply_imports
from .reasoning import advice
from .reserve import key

PAIRS = {L: ("D9", "routedTime20000"), A: ("C", "hybrid"), M: ("K", "sentences10000")}
ORDERED = {M: ("K", "ordered10000")}
QA = {L: ("adaptive", "checked"), A: ("ledger", "selective")}
MODEL = "claude-haiku-5-5"
EFFORT = "high"
RUBRIC = L.parent / "upstream/src/evaluation/evaluate_qa.py"


def assignments(p):
    rows = read((P if p == L else p) / "metrics.json")["rows"]

    def stratum(r):
        if p == L:
            return r["D9"]
        if p == A:
            return (r["domain"], r["C"])
        return r["sessions"] >= 50

    picked = set()
    for group in sorted({stratum(r) for r in rows}):
        quota = 1 if p == A else 6
        for row in sorted(rows, key=lambda r: key((r["case"], r.get("uuid"), r.get("task")))):
            if row["case"] in picked or stratum(row) != group:
                continue
            picked.add(row["case"])
            yield row["case"], str(row.get("uuid", row.get("task", "q")))
            quota -= 1
            if quota == 0:
                break
        if quota:
            raise ValueError("missing stratum")


def auth(work_org=None):
    status = json.loads(
        subprocess.check_output(["claude", "auth", "status", "--json"], env=models.hermetic_env(), timeout=25)
    )
    if not (
        status.get("loggedIn")
        and status.get("authMethod") == "claude.ai"
        and status.get("apiProvider") == "firstParty"
        and status.get("subscriptionType")
        and not status.get("apiKeySource")
    ):
        raise RuntimeError("subscription authentication unavailable")
    if work_org is not None and (
        status["subscriptionType"] not in ("team", "enterprise")
        or not status.get("orgId")
        or sha(status["orgId"])[:16] != work_org
    ):
        raise RuntimeError("Claude work organization changed")


def qa_cases(p, study):
    if p == L:
        yield from assignments(L)
        return
    groups = {}
    for d in sorted(A.glob("case-*")):
        info = read(d / "case.json")
        with gzip.open(study / "amabench" / d.name / "contexts.gz") as f:
            tasks = json.load(f)
        for q in info["questions"]:
            k = q["uuid"]
            if tasks[k]["ledger"]["context"] == tasks[k]["selective"]["context"]:
                continue
            groups.setdefault(info["domain"], []).append((d.name, k, q["text"]))
    used = set()
    for domain in sorted(groups):
        for dependency in (True, False):
            options = [
                (name, k)
                for name, k, text in groups[domain]
                if name not in used
                and bool(
                    re.search(
                        r"\b(?:why|before|after|first|last|cause\w*|led|precondition\w*|sequence|earl\w*|chang\w*)\b",
                        text,
                        re.I,
                    )
                )
                == dependency
            ]
            if not options:
                raise ValueError(("missing changed-input stratum", domain, dependency))
            pick = min(options, key=key)
            used.add(pick[0])
            yield pick


def lock(study, out, work_org=None, *, qa=False):
    if qa and not work_org:
        raise ValueError("pinned work subscription required")
    freeze(out)
    jobs = []
    for p, arms in (QA if qa else ORDERED if work_org else PAIRS).items():
        for name, k in qa_cases(p, study) if qa else assignments(p):
            base = study / p.parent.name / name
            with gzip.open(base / "contexts.gz", "rt", encoding="utf8") as f:
                variants = json.load(f)[k]
            for arm in arms:
                text = variants["adaptive" if arm == "checked" else arm]["context"]
                system, prompt = payload(p / name, k, arm, text)
                if qa and (arm == "checked" or p == A):
                    source = p / name
                    question = (
                        read(source / "question.json")["text"]
                        if p == L
                        else next(q["text"] for q in read(source / "case.json")["questions"] if q["uuid"] == k)
                    )
                    system += " " + advice(question, p == A)
                jobs.append(
                    dict(
                        suite=p.parent.name,
                        case=name,
                        key=k,
                        arm=arm,
                        system=system,
                        prompt=prompt,
                        ref=digest(p / name / "reference.json"),
                        trace=digest(base / "trace.json"),
                    )
                )
    jobs.sort(key=lambda j: key((j["suite"], j["case"], j["arm"])))
    if len(jobs) != (48 if qa else 24 if work_org else 72):
        raise ValueError("wrong size")
    write(out / "jobs.json", jobs)
    write(
        out / "lock.json",
        dict(
            work_org=work_org,
            qa=qa,
            model=MODEL,
            effort=EFFORT,
            study=study.name,
            jobs=digest(out / "jobs.json"),
            rubric=phase3.RUBRIC_SHA,
            scorer=digest(DATA.parent / "code/extract_objects.py"),
        ),
    )
    print(digest(out / "lock.json"))


def call(out, tag, system, prompt):
    dest = out / tag
    dest.mkdir()
    (dest / "empty").mkdir()
    write(dest / "attempt.json", dict(input=sha(json.dumps([system, prompt, MODEL, EFFORT]))))
    result = models.claude(MODEL, (dest / "empty").resolve(), system, prompt, budget="0.50", effort=EFFORT)
    limits = [e["rate_limit_info"] for e in result["events"] if e.get("type") == "rate_limit_event"]
    init = next(e for e in result["events"] if e.get("subtype") == "init")
    stored = {k: result[k] for k in ("model", "result", "usage", "elapsed_ms", "context_leak")}
    stored["version"] = init.get("claude_code_version")
    stored["limits"] = [
        {k: v for k, v in x.items() if k in ("status", "isUsingOverage", "overageStatus", "overageDisabledReason")}
        for x in limits
    ]
    write(dest / "response.json", stored)
    if (
        result["context_leak"]
        or init.get("tools")
        or not limits
        or any(
            x.get("isUsingOverage") is not False or x.get("overageStatus") != "rejected" or x.get("status") != "allowed"
            for x in limits
        )
    ):
        raise RuntimeError("stop for isolation or usage review")
    print(tag, stored["version"], stored["limits"][:1], flush=True)
    return stored


def execute(out, expected, mode):
    if digest(out / "lock.json") != expected:
        raise ValueError("lock changed")
    cfg = read(out / "lock.json")
    if (
        cfg["jobs"] != digest(out / "jobs.json")
        or (cfg["model"], cfg["effort"]) != (MODEL, EFFORT)
        or cfg["scorer"] != digest(DATA.parent / "code/extract_objects.py")
    ):
        raise ValueError("inputs changed")
    jobs = read(out / "jobs.json")
    work_org = cfg.get("work_org")
    if cfg.get("qa"):
        expected_jobs = {
            (p.parent.name, name, k, arm) for p in QA for name, k in qa_cases(p, ROOT / cfg["study"]) for arm in QA[p]
        }
        if (
            not work_org
            or len(jobs) != 48
            or {(j["suite"], j["case"], j["key"], j["arm"]) for j in jobs} != expected_jobs
        ):
            raise ValueError("invalid paired QA assignments")
    elif work_org:
        expected_jobs = {(name, k, arm) for name, k in assignments(M) for arm in ORDERED[M]}
        if (
            len(jobs) != 24
            or any(j["suite"] != "memorycode" for j in jobs)
            or {(j["case"], j["key"], j["arm"]) for j in jobs} != expected_jobs
        ):
            raise ValueError("expected only ordered and curated MemoryCode pairs")
    auth(work_org)
    if mode == "first":
        call(out, "r0", jobs[0]["system"], jobs[0]["prompt"])
        return
    first = read(out / "r0/response.json")
    if (
        not first["limits"]
        or first["context_leak"]
        or any(
            x.get("isUsingOverage") is not False or x.get("overageStatus") != "rejected" or x.get("status") != "allowed"
            for x in first["limits"]
        )
    ):
        raise RuntimeError("quota")
    rubric = models.official_rubric(RUBRIC, cfg["rubric"])
    sys.path.insert(0, str(DATA.parent / "code"))
    from extract_objects import get_all_objects

    def run(i):
        j = jobs[i]
        p = next(p for p in PAIRS if p.parent.name == j["suite"])
        d = p / j["case"]
        base = ROOT / cfg["study"] / j["suite"] / j["case"]
        if digest(d / "reference.json") != j["ref"] or digest(base / "trace.json") != j["trace"]:
            raise ValueError("source changed")
        if work_org and i:
            auth(work_org)
        response = first if i == 0 else call(out, f"r{i}", j["system"], j["prompt"])
        if response["version"] != first["version"]:
            raise ValueError("CLI drift")
        answer = response["result"]
        ref = read(d / "reference.json")
        if p == M:
            rules = ref["history_regex"]
            score, perfect = mc.score_output(answer, rules, get_all_objects)
            code = mc.extract_code(answer)
            try:
                fixed = apply_imports(code, read(base / "trace.json")["imports"])
            except SyntaxError:
                fixed = code
            result = dict(score=score, perfect=perfect, verified=mc.score_output(fixed, rules, get_all_objects))
        else:
            if p == L:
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
                q = next(q for q in info["questions"] if q["uuid"] == j["key"])
                prompt = ama.judge_prompt(info, q, ref[j["key"]]["answer"], answer)
                verdict = ama.ama_verdict
            if work_org:
                auth(work_org)
            judge = call(out, f"j{i}", models.JUDGE_SYSTEM, prompt)
            if judge["version"] != first["version"]:
                raise ValueError("judge CLI drift")
            result = dict(score=verdict(judge["result"]))
        write(out / f"r{i}/score.json", result)

    with ThreadPoolExecutor(4) as pool:
        for start in range(0, len(jobs), 4):
            list(pool.map(run, range(start, start + 4)))


if __name__ == "__main__":
    mode, run_id, arg, *options = sys.argv[1:]
    if mode == "lock":
        lock(ROOT / arg, ROOT / run_id)
    elif mode == "lock-qa":
        lock(ROOT / arg, ROOT / run_id, read(ROOT / "h2/lock.json")["work_org"], qa=True)
    elif mode == "lock-ordered" and len(options) == 1 and options[0]:
        lock(ROOT / arg, ROOT / run_id, options[0])
    elif mode in ("first", "remaining"):
        execute(ROOT / run_id, arg, mode)
    else:
        raise ValueError("unknown action")

"""Phase 2: controlled retrieval ablation over the frozen pilot artifacts (docs/memory-retrieval-phase2.md).

The frozen pilot run (condensed sessions, curated knowledge, contexts, answers and judgements) is read-only input.
Everything this module writes goes under its own output directory. Arms:

    C, D     frozen pilot answers and judgements (BM25 over raw rounds; curated knowledge + legacy `find`)
    Cr, Dr   the frozen C and D contexts answered again under isolation v2 (run-to-run and isolation control)
    D1       D with `find --ranked`, one message per session
    D2       D with `find --per-session 3`, legacy all-words matching
    D3       D with `find --ranked --per-session 3`
    D4       D3 searched with queries an agent wrote from the question, its date and INDEX.md
    M        diagnostic: BM25 over condensed messages with the full question, 20 KB, no curated layer

    python -m evaluation.longmemeval.phase2 prepare work/longmemeval/s2 work/longmemeval/phase2/dev
    python -m evaluation.longmemeval.phase2 queries work/longmemeval/phase2/dev
    python -m evaluation.longmemeval.phase2 run answer work/longmemeval/phase2/dev --arms D3
    python -m evaluation.longmemeval.phase2 run judge work/longmemeval/phase2/dev --arms D3
    python -m evaluation.longmemeval.phase2 metrics work/longmemeval/phase2/dev
"""

import argparse
import hashlib
import json
import math
import random
import re
import statistics
import subprocess
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from types import SimpleNamespace

from atlaslib.find import find_knowledge, md_sections, rank_knowledge, search_sessions

from .__main__ import CITATION, RUBRIC_SHA, verdict
from .atlas import CITE, TURN_HEADING
from .data import BUDGET, bm25, fit, read, words, write
from .models import ANSWER, ANSWER_SYSTEM, ISOLATION, JUDGE, JUDGE_SYSTEM, REDACTED, claude, official_rubric
from .retrieval_ablation import messages

PER_SESSION = 3  # declared before any Phase 2 result was seen; other values are a retrieval-only sensitivity check
RRF_K = 60
MAX_QUERIES = 3
FROZEN = ("C", "D", "D0", "B")
ARMS = ("Cr", "Dr", "D1", "D2", "D3", "D4", "M")
QUERY_BUDGET = "0.02"
# What an agent sees before it searches: the question, its date and the atlas INDEX.md. Never labels.
QUERY_SYSTEM = (
    "You are an assistant about to answer a user's question. Your memory of earlier conversations with this user "
    "is searched with a keyword search tool that ranks past messages by BM25 over the words in a query. Write "
    f"up to {MAX_QUERIES} search queries that would retrieve the past messages needed to answer. Each query is a "
    "few keywords; use words the user or assistant would likely have written at the time, and include synonyms "
    "where useful. Account, email or identity details elsewhere in your context are not part of the user's "
    "history; never use them in a query. Reply with one query per line and nothing else."
)


def d_terms(question):
    """The pilot harness's query heuristic for D and D0: the four longest non-stopword question terms."""
    candidates = list(dict.fromkeys(words(question)))
    return sorted(candidates, key=lambda term: (-len(term), candidates.index(term)))[:4]


def d_searches(question):
    terms = d_terms(question)
    return [terms[:2], *([term] for term in terms)] if terms else []


def section_at(home, rel, line, sdir):
    path = home / rel
    lines = path.read_text(encoding="utf-8").split("\n")
    if path.parent == sdir:
        headings = [i + 1 for i, text in enumerate(lines) if TURN_HEADING.match(text)]
        start = max((i for i in headings if i <= line), default=1)
        end = next((i for i in headings if i > line), len(lines) + 1)
        return start, "\n".join(lines[start - 1 : end - 1]).strip()
    sections = md_sections(lines)
    number, _, body = next(section for section in sections if section[2][0][0] <= line <= section[2][-1][0])
    return number, "\n".join(text for _, text in body)


def fuse(rankings):
    """Reciprocal rank fusion of several ranked key lists; first appearance breaks ties."""
    scores, first = defaultdict(float), {}
    for ranking in rankings:
        for rank, key in enumerate(dict.fromkeys(ranking), 1):
            scores[key] += 1 / (RRF_K + rank)
            first.setdefault(key, len(first))
    return sorted(scores, key=lambda key: (-scores[key], first[key]))


def assemble(
    home, metadata, searches, *, ranked, per_session, curated, session_cap=None, knowledge_cap=None, header=False
):
    """D-style context: curated INDEX.md and sections share the 20 KB budget with session messages (half at most).

    Each search is one `find` call. Unranked candidates keep the pilot's search order; ranked searches are merged
    by reciprocal rank fusion (a single search keeps its own order). `session_cap` and `knowledge_cap` limit the
    hits taken per search, as the pilot took 5 sessions and 4 sections; None takes hits until the budget is full.
    `header=True` lets a session file's header block be its best hit, as in the pilot; the header maps to no
    message, so such a session contributes nothing (a pilot harness artifact, measured in `sensitivity`)."""
    start = time.perf_counter()
    sdir, kdir = home / "work/sessions", home / "projects/case/knowledge"
    session_lists, knowledge_lists = [], []
    for search in searches:
        hits = search_sessions(sdir, search, home, ranked=ranked, per_session=per_session, header=header)
        hits = hits[:session_cap]
        session_lists.append([(rel, n) for _, rel, _, _, lines in hits for _, n, _ in lines])
        if curated:
            found = rank_knowledge(kdir, search, home) if ranked else find_knowledge(kdir, search, home)
            knowledge_lists.append([(rel, line) for _, rel, line, _, _ in found[:knowledge_cap]])
    merge = fuse if ranked and len(searches) > 1 else lambda lists: list(dict.fromkeys(k for x in lists for k in x))
    index = []
    if curated:
        identity = (kdir / "INDEX.md").read_text(encoding="utf-8")
        index = [("=== ResearchAtlas INDEX.md ===\n" + identity, [])] if len(identity.encode()) <= 4000 else []
    recovered = {}
    for rel, line in merge(session_lists):
        number, body = section_at(home, rel, line, sdir)
        msg = metadata["messages"].get(Path(rel).name, {}).get(str(number))
        if msg:
            recovered.setdefault(msg, f"[{msg}] {body}")
    raw = fit(((text, cid) for cid, text in recovered.items()), BUDGET // 2 if curated else BUDGET)
    raw.sort(key=lambda item: (item[1].split(".")[0], int(item[1].split(".")[1])))
    remaining = BUDGET - sum(len(text.encode("utf-8")) + 2 for text, _ in raw)
    sections = []
    for rel, line in merge(knowledge_lists) if curated else []:
        _, body = section_at(home, rel, line, sdir)
        sections.append((f"=== {Path(rel).name}:{line} ===\n{body}", CITE.findall(body)))
    curated_rows = fit([*index, *sections], remaining)
    cited = {metadata["ids"][key] for _, refs in curated_rows for key in refs if key in metadata["ids"]}
    return {
        "context": "\n\n".join(text for text, _ in [*curated_rows, *raw]),
        "turns": [cid for _, cid in raw],
        "curated_source_sessions": sorted(cited),
        "query_terms": searches,
        "retrieval_ms": 1000 * (time.perf_counter() - start),
    }


def message_bm25_context(home, metadata, question):
    """Arm M: the pilot's BM25-over-condensed-messages diagnostic, rendered as a context."""
    start = time.perf_counter()
    rows = messages(home, metadata)
    values = [[SimpleNamespace(text=low, cid=cid, rendered=text)] for cid, low, text in rows]
    chosen = fit(((value[0].rendered, value[0].cid) for value in bm25(question, values)), BUDGET)
    chosen.sort(key=lambda item: (item[1].split(".")[0], int(item[1].split(".")[1])))
    return {
        "context": "\n\n".join(text for text, _ in chosen),
        "turns": [cid for _, cid in chosen],
        "curated_source_sessions": [],
        "query_terms": [words(question)],
        "retrieval_ms": 1000 * (time.perf_counter() - start),
    }


def arm_contexts(home, metadata, question, queries=None):
    """Deterministic contexts for every arm that needs no model call; D4 needs `queries`."""
    searches, single = d_searches(question), [d_terms(question)]
    contexts = {
        "D1": assemble(home, metadata, single, ranked=True, per_session=1, curated=True),
        "D2": assemble(
            home,
            metadata,
            searches,
            ranked=False,
            per_session=PER_SESSION,
            curated=True,
            session_cap=5,
            knowledge_cap=4,
        ),
        "D3": assemble(home, metadata, single, ranked=True, per_session=PER_SESSION, curated=True),
        "M": message_bm25_context(home, metadata, question),
    }
    if queries is not None:
        contexts["D4"] = assemble(home, metadata, queries, ranked=True, per_session=PER_SESSION, curated=True)
    return contexts


def sensitivity(home, metadata, question):
    """Retrieval-only grid (no model calls): per-session depth, query source and the curated half."""
    searches, single, full = d_searches(question), [d_terms(question)], [words(question)]
    grid = {
        "and k=1 cap5 header (pilot D0)": assemble(
            home, metadata, searches, ranked=False, per_session=1, curated=False, session_cap=5, header=True
        )["turns"],
        "full question, uncurated 20 KB: ranked k=3 header": assemble(
            home, metadata, full, ranked=True, per_session=3, curated=False, header=True
        )["turns"],
    }
    for k in (1, 2, 3, 5, 1000):
        grid[f"and k={k} cap5"] = assemble(
            home, metadata, searches, ranked=False, per_session=k, curated=False, session_cap=5
        )["turns"]
        grid[f"and k={k} uncapped"] = assemble(home, metadata, searches, ranked=False, per_session=k, curated=False)[
            "turns"
        ]
        grid[f"ranked k={k} q=d-terms"] = assemble(home, metadata, single, ranked=True, per_session=k, curated=False)[
            "turns"
        ]
        grid[f"ranked k={k} q=question"] = assemble(home, metadata, full, ranked=True, per_session=k, curated=False)[
            "turns"
        ]
    for k in (1, 3):
        grid[f"curated ranked k={k} q=question"] = assemble(
            home, metadata, full, ranked=True, per_session=k, curated=True
        )["turns"]
    grid["curated and k=1 cap5 (D without header artifact)"] = assemble(
        home, metadata, searches, ranked=False, per_session=1, curated=True, session_cap=5, knowledge_cap=4
    )["turns"]
    return grid


def prepare(args):
    if args.out.resolve().is_relative_to(args.frozen.resolve()):
        raise ValueError("phase 2 output must not live inside the frozen run")
    if (args.out / "manifest.json").exists():
        raise SystemExit(f"{args.out} is already prepared; answers may depend on its contexts")
    manifest = read(args.frozen / "manifest.json")
    for item in manifest["cases"]:
        src, case = args.frozen / item["case"], args.out / item["case"]
        question = read(src / "question.json")
        metadata = read(src / "atlas.json")
        frozen = read(src / "contexts.json")
        contexts = arm_contexts(src / "atlas", metadata, question["text"])
        contexts["Cr"] = dict(frozen["C"], source="frozen C context")
        contexts["Dr"] = dict(read(src / "context-D.json"), source="frozen D context")
        write(case / "contexts.json", contexts)
        write(case / "sensitivity.json", sensitivity(src / "atlas", metadata, question["text"]))
        write(case / "question.json", question)
    write(
        args.out / "manifest.json",
        dict(manifest, phase2={"frozen_run": str(args.frozen), "per_session": PER_SESSION, "arms": ARMS}),
    )
    print(f"prepared {len(manifest['cases'])} cases in {args.out}", flush=True)


def query_prompt(question, index_text):
    """The D4 query-writing input. Takes only what an agent would have: question, its date and INDEX.md."""
    index = f"\n\nMemory index (INDEX.md):\n{index_text}" if index_text else ""
    return f"Question time: {question['date']}\nQuestion: {question['text']}{index}"


def parse_queries(text):
    text = text.replace(REDACTED, " ")
    lines = [re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", line).strip().strip('"`') for line in text.splitlines()]
    return [words(line) for line in lines if words(line)][:MAX_QUERIES]


def queries(args):
    manifest = read(args.out / "manifest.json")
    frozen = Path(manifest["phase2"]["frozen_run"])
    directory = (args.out.parent / "inference-empty").resolve()
    directory.mkdir(exist_ok=True)

    def one(item):
        case, src = args.out / item["case"], frozen / item["case"]
        target = case / "queries-D4.json"
        if not target.exists():
            question = read(case / "question.json")
            identity = (src / "atlas/projects/case/knowledge/INDEX.md").read_text(encoding="utf-8")
            index_text = identity if len(identity.encode()) <= 4000 else ""
            result = claude(ANSWER, directory, QUERY_SYSTEM, query_prompt(question, index_text), budget=QUERY_BUDGET)
            result["queries"] = parse_queries(result["result"])
            write(target, result)
        result = read(target)
        if not result["queries"]:
            raise ValueError(f"no usable query for {item['case']}")
        contexts = read(case / "contexts.json")
        if "D4" in contexts:  # built from these queries already; never rebuild what an answer may depend on
            return
        question = read(case / "question.json")
        contexts["D4"] = arm_contexts(src / "atlas", read(src / "atlas.json"), question["text"], result["queries"])[
            "D4"
        ]
        write(case / "contexts.json", contexts)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(one, item): item["case"] for item in manifest["cases"]}
        failures = [(futures[f], str(f.exception())) for f in as_completed(futures) if f.exception()]
    if failures:
        print(json.dumps(failures, indent=1), file=sys.stderr)
        raise SystemExit(1)
    print("D4 queries ready", flush=True)


def jobs(args):
    directory = (args.out.parent / "inference-empty").resolve()
    directory.mkdir(exist_ok=True)
    manifest = read(args.out / "manifest.json")
    frozen = Path(manifest["phase2"]["frozen_run"])
    rubric = official_rubric(args.rubric, RUBRIC_SHA) if args.phase == "judge" else None
    write(
        args.out / f"config-{args.phase}-{'-'.join(args.arms)}.json",
        {
            "phase": args.phase,
            "arms": args.arms,
            "answer_model": ANSWER,
            "judge_model": JUDGE,
            "rubric_sha256": RUBRIC_SHA,
            "isolation": ISOLATION,
            "per_session": PER_SESSION,
            "python": sys.version,
            "claude_version": subprocess.run(
                ["claude", "--version"], capture_output=True, check=True, text=True, timeout=30
            ).stdout.strip(),
        },
    )

    def execute(item, arm):
        case = args.out / item["case"]
        question = read(case / "question.json")
        answer_path = case / f"answer-{arm}.json"
        if args.phase == "answer":
            if answer_path.exists():
                return
            context = read(case / "contexts.json")[arm]
            prompt = (
                f"Question time: {question['date']}\nQuestion: {question['text']}\n\nHistory:\n{context['context']}"
            )
            write(answer_path, claude(ANSWER, directory, ANSWER_SYSTEM, prompt))
            return
        judge_path = case / f"judge-{arm}-{JUDGE}.json"
        if judge_path.exists():
            return
        # The reference is read from the frozen run only here, after the answer exists.
        ref = read(frozen / item["case"] / "reference.json")
        answer = read(answer_path)["result"]
        prompt = rubric(
            ref["question_type"], question["text"], ref["answer"], answer, abstention=ref["stratum"] == "abstention"
        )
        result = claude(JUDGE, directory, JUDGE_SYSTEM, prompt)
        result["correct"] = verdict(result["result"])
        write(judge_path, result)

    failures, started = [], time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        tasks = {
            pool.submit(execute, item, arm): (item["case"], arm) for item in manifest["cases"] for arm in args.arms
        }
        for future in as_completed(tasks):
            if error := future.exception():
                failures.append({"case": tasks[future][0], "arm": tasks[future][1], "error": str(error)})
                print(f"ERROR {args.phase} {tasks[future]}: {error}", file=sys.stderr, flush=True)
    write(
        args.out / f"{args.phase}-execution-{'-'.join(args.arms)}.json",
        {"elapsed_s": time.perf_counter() - started, "requests": len(tasks), "failures": failures},
    )
    if failures:
        raise SystemExit(1)


# --------------------------------------------------------------------------------------------- statistics


def wilson(k, n, z=1.96):
    if not n:
        return None
    p = k / n
    centre, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round((centre - half) / (1 + z * z / n), 3), round((centre + half) / (1 + z * z / n), 3)]


def mcnemar_exact(b, c):
    """Two-sided exact McNemar p-value from the discordant counts b and c."""
    n = b + c
    if not n:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2**n
    return min(1.0, 2 * tail)


def paired_bootstrap(left, right, draws=10_000, seed="researchatlas-phase2"):
    """95% percentile interval for mean(right) - mean(left) over paired cases."""
    rng = random.Random(seed)
    n = len(left)
    diffs = sorted(sum(right[i] - left[i] for i in (rng.randrange(n) for _ in range(n))) / n for _ in range(draws))
    return [round(diffs[int(0.025 * draws) - 1], 3), round(diffs[int(0.975 * draws) - 1], 3)]


def compare(rows, left, right):
    pairs = [(r[left], r[right]) for r in rows if r.get(left) is not None and r.get(right) is not None]
    b = sum(lv and not rv for lv, rv in pairs)  # left right, right wrong
    c = sum(rv and not lv for lv, rv in pairs)
    return {
        "n": len(pairs),
        f"{left}_only": b,
        f"{right}_only": c,
        "mcnemar_exact_p": round(mcnemar_exact(b, c), 4),
        "diff_ci95": paired_bootstrap([int(x) for x, _ in pairs], [int(y) for _, y in pairs]) if pairs else None,
    }


def citations(answer, context, gold, gold_sessions):
    """Provenance as in the pilot: IDs the answer cites, those present in its context, and those on gold evidence."""
    cited = set(CITATION.findall(answer))
    valid = cited & set(CITATION.findall(context))
    return {
        "citations": len(cited),
        "valid_citations": len(valid),
        "gold_citations": len({c for c in valid if c in gold or c in gold_sessions}),
    }


def token_sum(usage):
    keys = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    return sum(usage.get(key, 0) or 0 for key in keys)


def metrics(args):
    manifest = read(args.out / "manifest.json")
    frozen = Path(manifest["phase2"]["frozen_run"])
    rows, retrieval = [], defaultdict(lambda: defaultdict(list))
    for item in manifest["cases"]:
        case, src = args.out / item["case"], frozen / item["case"]
        ref = read(src / "reference.json")
        gold, gold_sessions = set(ref["eligible_turns"]), set(ref["eligible_sessions"])
        contexts = read(case / "contexts.json")
        pilot = read(src / "contexts.json")
        pilot["D"] = read(src / "context-D.json")
        row = {"case": item["case"], "id": item["id"], "stratum": ref["stratum"], "n_gold": len(gold)}
        for arm in (*FROZEN, *ARMS):
            if arm in FROZEN:
                context, answer_path, judge_path = (
                    pilot[arm],
                    src / f"answer-{arm}.json",
                    src / f"judge-{arm}-{JUDGE}.json",
                )
            else:
                context = contexts.get(arm)
                answer_path, judge_path = case / f"answer-{arm}.json", case / f"judge-{arm}-{JUDGE}.json"
            if context is None:
                continue
            turns = set(context["turns"])
            answer = read(answer_path) if answer_path.exists() else {}
            judge = read(judge_path) if judge_path.exists() else {}
            row[arm] = verdict(judge["result"]) if "result" in judge else None
            row[f"{arm}:info"] = {
                "turn_recall": len(turns & gold) / len(gold) if gold else None,
                "turn_precision": len(turns & gold) / len(turns) if gold and turns else (0.0 if gold else None),
                "session_recall": len({t.split(".")[0] for t in turns} & gold_sessions) / len(gold_sessions)
                if gold_sessions
                else None,
                "all_gold": gold <= turns if gold else None,
                "context_bytes": len(context["context"].encode("utf-8")),
                "context_turns": len(turns),
                "retrieval_ms": context.get("retrieval_ms"),
                "input_tokens": token_sum(answer.get("usage", {})) if answer else None,
                "output_tokens": answer.get("usage", {}).get("output_tokens") if answer else None,
                "answer_usd": answer.get("cost_usd"),
                "answer_ms": answer.get("elapsed_ms"),
                "judge_usd": judge.get("cost_usd"),
                "context_leak": answer.get("context_leak"),
                "query_terms": context.get("query_terms"),
                **citations(answer.get("result", ""), context["context"], gold, gold_sessions),
            }
        query = case / "queries-D4.json"
        if query.exists():
            q = read(query)
            row["D4:query"] = {
                "usd": q["cost_usd"],
                "ms": q["elapsed_ms"],
                "tokens": token_sum(q["usage"]),
                "queries": q["queries"],
                "context_leak": q.get("context_leak"),
            }
        sens = read(case / "sensitivity.json") if (case / "sensitivity.json").exists() else {}
        if gold:
            for name, found in sens.items():
                found = set(found)
                retrieval[name]["recall"].append(len(found & gold) / len(gold))
                retrieval[name]["precision"].append(len(found & gold) / len(found) if found else 0.0)
                retrieval[name]["all"].append(gold <= found)
        rows.append(row)

    present = [arm for arm in (*FROZEN, *ARMS) if any(arm in row for row in rows)]
    summary = {}
    for arm in present:
        info = [row[f"{arm}:info"] for row in rows if f"{arm}:info" in row]
        scored = [row[arm] for row in rows if row.get(arm) is not None]

        def mean(key, items=info):
            values = [x[key] for x in items if x.get(key) is not None]
            return round(statistics.mean(values), 3) if values else None

        def median(key, items=info):
            values = [x[key] for x in items if x.get(key) is not None]
            return round(statistics.median(values), 1) if values else None

        multi = [row[f"{arm}:info"] for row in rows if f"{arm}:info" in row and row["n_gold"] >= 2]
        by_stratum = defaultdict(list)
        for row in rows:
            if row.get(arm) is not None:
                by_stratum[row["stratum"]].append(row[arm])
        summary[arm] = {
            "scored": len(scored),
            "correct": sum(scored),
            "accuracy": round(sum(scored) / len(scored), 3) if scored else None,
            "wilson95": wilson(sum(scored), len(scored)),
            "by_stratum": {k: f"{sum(v)}/{len(v)}" for k, v in sorted(by_stratum.items())},
            "turn_recall": mean("turn_recall"),
            "turn_precision": mean("turn_precision"),
            "session_recall": mean("session_recall"),
            "all_gold": mean("all_gold"),
            "all_gold_multi_evidence": mean("all_gold", multi),
            "multi_evidence_cases": len([x for x in multi if x.get("all_gold") is not None]),
            "median_context_bytes": median("context_bytes"),
            "median_context_turns": median("context_turns"),
            "median_retrieval_ms": median("retrieval_ms"),
            "median_input_tokens": median("input_tokens"),
            "median_answer_ms": median("answer_ms"),
            "answer_usd": round(sum(x.get("answer_usd") or 0 for x in info), 4),
            "judge_usd": round(sum(x.get("judge_usd") or 0 for x in info), 4),
            "context_leaks": sum(1 for x in info if x.get("context_leak")),
            "citations": sum(x.get("citations", 0) for x in info),
            "valid_citations": sum(x.get("valid_citations", 0) for x in info),
            "gold_citations": sum(x.get("gold_citations", 0) for x in info),
            "answers_citing": sum(1 for x in info if x.get("citations")),
        }
    if any("D4:query" in row for row in rows):
        q = [row["D4:query"] for row in rows if "D4:query" in row]
        summary["D4"]["query_generation"] = {
            "calls": len(q),
            "usd": round(sum(x["usd"] for x in q), 4),
            "median_ms": round(statistics.median(x["ms"] for x in q), 1),
            "median_tokens": statistics.median(x["tokens"] for x in q),
            "context_leaks": sum(1 for x in q if x.get("context_leak")),
        }
    comparisons = {}
    for right in present:
        for left in ("D", "C", "Dr", "Cr", "D3"):
            if left != right and left in present and summary[left]["scored"] and summary[right]["scored"]:
                comparisons[f"{left} vs {right}"] = compare(rows, left, right)
    grid = {
        name: {
            "turn_recall": round(statistics.mean(v["recall"]), 3),
            "turn_precision": round(statistics.mean(v["precision"]), 3),
            "all_gold": round(statistics.mean(v["all"]), 3),
        }
        for name, v in retrieval.items()
    }
    by_stratum_recall = {
        arm: {
            stratum: round(statistics.mean(vals), 3)
            for stratum, vals in sorted(
                _group(
                    (row["stratum"], row[f"{arm}:info"]["turn_recall"])
                    for row in rows
                    if f"{arm}:info" in row and row[f"{arm}:info"]["turn_recall"] is not None
                ).items()
            )
        }
        for arm in present
    }
    report = {
        "summary": summary,
        "comparisons": comparisons,
        "turn_recall_by_stratum": by_stratum_recall,
        "retrieval_grid": grid,
        "rows": rows,
    }
    write(args.out / "metrics.json", report)
    print(json.dumps({"summary": summary, "comparisons": comparisons}, indent=1))


def _group(pairs):
    groups = defaultdict(list)
    for key, value in pairs:
        groups[key].append(value)
    return groups


# --------------------------------------------------------------------------------------------- failure analysis

ABSTAINED = re.compile(
    r"(not (?:mentioned|stated|specified|available|enough|in the)|no (?:information|record|mention)|"
    r"(?:does|do|did)n[’']t (?:say|mention|include|specify)|insufficient|cannot (?:determine|tell)|"
    r"can[’']t (?:determine|tell|find)|unable to)",
    re.I,
)


def stage(row, arm, hypothesis):
    """First stage that lost the annotated evidence for a wrong answer (a triage heuristic, as in failures.py)."""
    info = row[f"{arm}:info"]
    if row["stratum"] == "abstention":
        return "abstention"
    if info["turn_recall"] is None:
        return "no-annotated-turns"
    if info["turn_recall"] == 0:
        return "retrieval-miss"
    if not info["all_gold"]:
        return "retrieval-partial"
    return "reader-abstained-with-evidence" if ABSTAINED.search(hypothesis) else "reader-or-reasoning"


def analysis(args):
    """Failure stages per arm and paired transitions against D and C, with questions and answers for reading."""
    report = read(args.out / "metrics.json")
    manifest = read(args.out / "manifest.json")
    frozen = Path(manifest["phase2"]["frozen_run"])
    arms = [arm for arm in report["summary"] if report["summary"][arm]["scored"]]
    stages, transitions = defaultdict(Counter), defaultdict(list)
    for row in report["rows"]:
        src, case = frozen / row["case"], args.out / row["case"]

        def hypothesis(arm, src=src, case=case):
            path = (src if arm in FROZEN else case) / f"answer-{arm}.json"
            return read(path)["result"] if path.exists() else ""

        for arm in arms:
            if row.get(arm) is False:
                stages[arm][stage(row, arm, hypothesis(arm))] += 1
        for base in ("D", "C"):
            for arm in arms:
                if arm == base or row.get(arm) is None or row.get(base) is None or row[arm] == row[base]:
                    continue
                ref = read(src / "reference.json")
                transitions[f"{base}->{arm}"].append(
                    {
                        "case": row["case"],
                        "stratum": row["stratum"],
                        "direction": "improved" if row[arm] else "regressed",
                        "question": read(case / "question.json")["text"],
                        "reference": ref["answer"],
                        "base_answer": hypothesis(base),
                        "arm_answer": hypothesis(arm),
                        "base_recall": row[f"{base}:info"]["turn_recall"],
                        "arm_recall": row[f"{arm}:info"]["turn_recall"],
                        "arm_queries": row[f"{arm}:info"]["query_terms"],
                    }
                )
    result = {
        "stages": {arm: dict(counter) for arm, counter in stages.items()},
        "transition_counts": {
            key: dict(Counter(f"{t['direction']}:{t['stratum']}" for t in items)) for key, items in transitions.items()
        },
        "transitions": transitions,
    }
    write(args.out / "analysis.json", result)
    print(json.dumps({k: result[k] for k in ("stages", "transition_counts")}, indent=1))


# --------------------------------------------------------------------------------------------- holdout


def holdout(args):
    """Freeze a stratified holdout of unseen S questions. Writes question IDs and strata only, never answers."""
    from .data import STRATA, digest, stratum

    dataset = read(args.dataset)
    seen = set()
    for path in args.exclude:
        seen |= {item["id"].removesuffix("_abs") for item in read(path)["cases"]}
    quotas = dict(zip(STRATA, args.quotas, strict=True))
    grouped = defaultdict(list)
    for row in dataset:
        grouped[stratum(row)].append(row["question_id"])
    chosen, used = [], set(seen)
    for group in ("abstention", *STRATA[:-1]):  # abstention families first, as in the pilot
        ranked = sorted(grouped[group], key=lambda q: hashlib.sha256(f"{args.seed}/{q}".encode()).digest())
        picked = []
        for qid in ranked:
            if qid.removesuffix("_abs") not in used:
                used.add(qid.removesuffix("_abs"))
                picked.append(qid)
            if len(picked) == quotas[group]:
                break
        if len(picked) != quotas[group]:
            raise ValueError(f"not enough unseen rows for {group}")
        chosen += [{"id": qid, "stratum": group} for qid in picked]
    chosen.sort(key=lambda item: item["id"])
    manifest = {
        "purpose": "Phase 2 held-out validation. Do not prepare, inspect or score before the configuration is frozen.",
        "seed": args.seed,
        "source": args.dataset.name,
        "dataset_sha256": digest(args.dataset),
        "excluded_manifests": [str(path) for path in args.exclude],
        "excluded_families": len(seen),
        "quotas": quotas,
        "realized_strata": Counter(item["stratum"] for item in chosen),
        "cases": [dict(item, case=f"case-{n:03}") for n, item in enumerate(chosen, 1)],
    }
    write(args.out, manifest)
    print(json.dumps({k: v for k, v in manifest.items() if k != "cases"}, indent=1))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("prepare")
    p.add_argument("frozen", type=Path)
    p.add_argument("out", type=Path)
    p = commands.add_parser("queries")
    p.add_argument("out", type=Path)
    p.add_argument("--workers", type=int, default=4)
    p = commands.add_parser("run")
    p.add_argument("phase", choices=("answer", "judge"))
    p.add_argument("out", type=Path)
    p.add_argument("--arms", nargs="+", choices=ARMS, required=True)
    p.add_argument("--workers", type=int, choices=range(1, 17), default=4, metavar="1–16")
    p.add_argument("--rubric", type=Path, default=Path("work/longmemeval/upstream/src/evaluation/evaluate_qa.py"))
    p = commands.add_parser("metrics")
    p.add_argument("out", type=Path)
    p = commands.add_parser("analysis")
    p.add_argument("out", type=Path)
    p = commands.add_parser("holdout")
    p.add_argument("dataset", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--exclude", type=Path, nargs="+", required=True)
    p.add_argument("--seed", required=True)
    p.add_argument("--quotas", type=int, nargs=7, required=True, help="per stratum, in data.STRATA order")
    args = parser.parse_args()
    {
        "prepare": prepare,
        "queries": queries,
        "run": jobs,
        "metrics": metrics,
        "analysis": analysis,
        "holdout": holdout,
    }[args.command](args)


if __name__ == "__main__":
    main()

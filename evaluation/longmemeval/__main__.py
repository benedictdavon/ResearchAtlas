"""Prepare, execute and summarize the bounded ResearchAtlas pilot."""

import argparse
import json
import re
import statistics
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import partial
from pathlib import Path

from .atlas import generate_knowledge, ingest, retrieve
from .data import (
    BUDGET,
    SEED,
    assert_not_frozen,
    bm25,
    digest,
    hypothesis_path,
    isolate,
    raw_context,
    read,
    rounds,
    select,
    stratum,
    write,
)
from .models import ANSWER, ANSWER_SYSTEM, JUDGE, JUDGE_SYSTEM, OPENAI_JUDGE, claude, official_rubric, openai_judge

# B is the full as-of history (official long-context reading); B20 is its budget-matched recency tail.
# D0 is ResearchAtlas `find` over condensed sessions without curated knowledge, isolating the curation layer.
ARMS = ("A", "B", "B20", "C", "D", "D0")
# Per-call spend caps for the Claude CLI; only the full-history arm needs more than the default.
ANSWER_BUDGET = {"B": "0.60"}
# A ~300 KB claim batch measured up to $0.21 on S; the cap only aborts a call and never changes its output.
CURATION_BUDGET = "0.60"
CITATION = re.compile(r"\[(S\d{3,}(?:\.\d+)?)\]")
RUBRIC_SHA = "5085eb9ae08b91c6c4f97c6bea9b8c2d6e55f9ec72c27734cafa0a04f00a430a"


def prepare(args):
    dataset = read(args.dataset)
    oracle_ids = []
    if args.variant == "s":
        if not args.oracle_manifest:
            raise ValueError("S requires the frozen Oracle manifest")
        oracle_ids = [item["id"] for item in read(args.oracle_manifest)["cases"]]
    if args.cases:
        # A frozen ID manifest (the Phase 2 holdout): take exactly those rows, in the manifest's order.
        wanted = [item["id"] for item in read(args.cases)["cases"]]
        by_id = {row["question_id"]: row for row in dataset}
        if overlap := {qid.removesuffix("_abs") for qid in wanted} & {qid.removesuffix("_abs") for qid in oracle_ids}:
            raise ValueError(f"case manifest overlaps the excluded manifest: {sorted(overlap)}")
        rows = [by_id[qid] for qid in wanted]
    else:
        rows = select(dataset, args.variant, oracle_ids)
    locations = []
    for n, row in enumerate(rows, 1):
        name = f"case-{n:03}"
        case = args.out / name
        turns, gold = isolate(row, args.cutoff)
        values = rounds(turns)
        query = row["question"]
        full = raw_context(values, budget=None)
        full["retrieval_ms"] = 0
        start = time.perf_counter()
        raw = raw_context(reversed(values), contiguous=True)
        raw["retrieval_ms"] = (time.perf_counter() - start) * 1000
        start = time.perf_counter()
        sparse = raw_context(bm25(query, values))
        sparse["retrieval_ms"] = (time.perf_counter() - start) * 1000
        metadata = ingest(case / "atlas", turns)
        write(case / "atlas.json", metadata)
        # JSON round-trip makes line-number keys match the resume path.
        diagnostic = retrieve(case / "atlas", read(case / "atlas.json"), query)
        write(
            case / "contexts.json",
            {
                "A": {"context": "", "turns": [], "retrieval_ms": 0},
                "B": full,
                "B20": raw,
                "C": sparse,
                "D0": diagnostic,
            },
        )
        write(
            case / "reference.json",
            dict(
                gold,
                question_id=row["question_id"],
                question_type=row["question_type"],
                stratum=stratum(row),
                answer=row["answer"],
            ),
        )
        write(case / "question.json", {"text": query, "date": row["question_date"]})
        locations.append({"case": name, "id": row["question_id"], "stratum": stratum(row)})
    manifest = {
        "variant": args.variant,
        "seed": SEED,
        "source": args.dataset.name,
        "dataset_sha256": digest(args.dataset),
        "total_rows": len(dataset),
        "source_strata": Counter(stratum(row) for row in dataset),
        "context_cap_utf8_bytes": BUDGET,
        "cutoff": args.cutoff,
        "case_manifest": str(args.cases) if args.cases else None,
        "cases": locations,
    }
    write(args.out / "manifest.json", manifest)
    print(json.dumps(manifest, ensure_ascii=False), flush=True)


def jobs(args):
    assert_not_frozen(args.out)
    directory = (args.out.parent / "inference-empty").resolve()
    directory.mkdir(exist_ok=True)
    manifest = read(args.out / "manifest.json")
    rubric = official_rubric(args.rubric, RUBRIC_SHA) if args.phase == "judge" else None
    alias = OPENAI_JUDGE if args.judge == "official" else JUDGE
    config = {
        "phase": args.phase,
        "arms": args.arms,
        "variant": manifest["variant"],
        "workers": args.workers,
        "answer_model": ANSWER,
        "judge_model": alias,
        "rubric_sha256": RUBRIC_SHA,
        "python": sys.version,
        "claude_version": subprocess.run(
            ["claude", "--version"], capture_output=True, check=True, text=True, timeout=30
        ).stdout.strip(),
    }
    write(args.out / f"config-{args.phase}.json", config)

    def execute(case, arm):
        question = read(case / "question.json")
        target = hypothesis_path(case, arm)
        if args.phase == "answer":
            if target.exists():
                return
            if arm == "D":
                metadata = read(case / "atlas.json")
                curate = partial(claude, ANSWER, directory, budget=CURATION_BUDGET)
                generate_knowledge(case / "atlas", metadata, curate)
                context = retrieve(case / "atlas", metadata, question["text"], curated=True)
                write(case / "context-D.json", context)
            else:
                context = read(case / "contexts.json")[arm]
            prompt = (
                f"Question time: {question['date']}\nQuestion: {question['text']}\n\nHistory:\n{context['context']}"
            )
            result = claude(ANSWER, directory, ANSWER_SYSTEM, prompt, budget=ANSWER_BUDGET.get(arm, "0.035"))
            write(target, result)
        else:
            target_judge = case / f"judge-{arm}-{alias}.json"
            if target_judge.exists():
                return
            if not target.exists():
                raise FileNotFoundError(f"answer missing for {arm}")
            ref = read(case / "reference.json")
            answer = read(target)["result"]
            prompt = rubric(
                ref["question_type"], question["text"], ref["answer"], answer, abstention=ref["stratum"] == "abstention"
            )
            if args.judge == "official":
                result = openai_judge(prompt)
                result["correct"] = verdict(result["result"])
            else:
                result = claude(JUDGE, directory, JUDGE_SYSTEM, prompt)
                result["correct"] = verdict(result["result"])
            write(target_judge, result)

    failures = []
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        tasks = {
            pool.submit(execute, args.out / row["case"], arm): (row["case"], row["id"], arm)
            for row in manifest["cases"]
            for arm in args.arms
        }
        for future in as_completed(tasks):
            case, qid, arm = tasks[future]
            if error := future.exception():
                failures.append({"case": case, "id": qid, "arm": arm, "error": str(error)})
                print(f"ERROR {args.phase} {case}/{arm}: {error}", file=sys.stderr, flush=True)
            else:
                print(f"{args.phase} {case}/{arm}", flush=True)
    write(
        args.out / f"{args.phase}-execution.json",
        {"elapsed_s": time.perf_counter() - started, "requests": len(tasks), "failures": failures},
    )
    if failures:
        raise SystemExit(1)


def verdict(text):
    """Leading yes/no of a judge reply; the rubric asks for one word, but terse rationales sometimes follow."""
    match = re.match(r"\W*(yes|no)(?![a-z])", text.strip(), re.I)
    return {"yes": True, "no": False}[match.group(1).lower()] if match else None


def recall(found, gold):
    return len(found & gold) / len(gold) if gold else None


def get_tokens(usage, keys):
    return sum(usage.get(key, 0) or 0 for key in keys)


def metrics(args):
    assert_not_frozen(args.out)
    manifest = read(args.out / "manifest.json")
    alias = OPENAI_JUDGE if args.judge == "official" else JUDGE
    rows, ingestion = [], []
    for item in manifest["cases"]:
        case = args.out / item["case"]
        ref = read(case / "reference.json")
        atlas = read(case / "atlas.json")
        contexts = read(case / "contexts.json")
        if (case / "context-D.json").exists():
            contexts["D"] = read(case / "context-D.json")
        retained = {cid for mapping in atlas["messages"].values() for cid in mapping.values()} - set(atlas["truncated"])
        cur_path = case / "atlas/curation.json"
        curation = read(cur_path) if cur_path.exists() else None
        recorded = {
            "id": item["id"],
            "stratum": ref["stratum"],
            "future_sessions": ref["removed_future_sessions"],
            "future_gold_sessions": len(set(ref["sessions"]) - set(ref["eligible_sessions"])),
            "eligible_gold_turns": len(ref["eligible_turns"]),
            "retained_gold_turns": len(retained & set(ref["eligible_turns"])),
            "truncated_turns": len(atlas["truncated"]),
            "raw_bytes": atlas["raw_bytes"],
            "generated_bytes": atlas["generated_bytes"],
            "refresh_ms": atlas["refresh_ms"],
            "curation": curation,
        }
        ingestion.append(recorded)
        for arm in ARMS:
            context = contexts.get(arm)
            ans_path, judge_path = hypothesis_path(case, arm), case / f"judge-{arm}-{alias}.json"
            answer = read(ans_path) if ans_path.exists() else {}
            judge = read(judge_path) if judge_path.exists() else {}
            citation_ids = set(CITATION.findall(answer.get("result", "")))
            usage = answer.get("usage", {})
            turns = set(context["turns"]) if context else set()
            if arm in ("D", "D0"):
                full_turns = turns - set(atlas["truncated"])
            else:
                full_turns = turns
            sessions = {cid.split(".")[0] for cid in turns}
            sources = set(context.get("curated_source_sessions", [])) if context else set()
            all_cited_sources = sessions | sources
            available = set(CITATION.findall(context["context"])) if context else set()
            proper = {key for key in citation_ids if key in available}
            annotated = {key for key in proper if key in ref["eligible_turns"] or key in ref["eligible_sessions"]}
            rows.append(
                {
                    "id": item["id"],
                    "case": item["case"],
                    "arm": arm,
                    "stratum": ref["stratum"],
                    "future_gold_sessions": recorded["future_gold_sessions"],
                    "prepared": context is not None,
                    "answered": bool(answer),
                    "correct": verdict(judge["result"]) if "result" in judge else None,
                    "session_recall": recall(sessions, set(ref["eligible_sessions"])) if context else None,
                    "linked_session_recall": recall(all_cited_sources, set(ref["eligible_sessions"]))
                    if context
                    else None,
                    "turn_recall": recall(full_turns, set(ref["eligible_turns"])) if context else None,
                    "all_turns": set(ref["eligible_turns"]) <= full_turns
                    if context and ref["eligible_turns"]
                    else None,
                    "context_bytes": len(context["context"].encode("utf-8")) if context else None,
                    "retrieval_ms": context["retrieval_ms"] if context else None,
                    "input_tokens": get_tokens(
                        usage, ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
                    )
                    if answer
                    else None,
                    "output_tokens": usage.get("output_tokens"),
                    "answer_cost_usd": answer.get("cost_usd"),
                    "judge_cost_usd": judge.get("cost_usd"),
                    "citation_count": len(citation_ids),
                    "valid_citations": len(proper),
                    "annotated_citations": len(annotated),
                    "citation_eligible": bool(ref["eligible_turns"] or ref["eligible_sessions"]),
                }
            )
    summary = {}
    for arm in ARMS:
        by_arm = [row for row in rows if row["arm"] == arm]
        groups = {"all": by_arm}
        groups.update(
            {group: [row for row in by_arm if row["stratum"] == group] for group in manifest["source_strata"]}
        )
        summary[arm] = {group: rollup(bucket) for group, bucket in groups.items()}
    write(
        args.out / "metrics.json",
        {"variant": manifest["variant"], "judge": alias, "summary": summary, "ingestion": ingestion, "rows": rows},
    )
    for arm in ARMS:
        overall = summary[arm]["all"]
        print(arm, json.dumps(overall), flush=True)
        if overall["answered"] != overall["scored"]:
            # An unparsed verdict would silently leave the accuracy denominator.
            print(f"WARNING {arm}: {overall['answered'] - overall['scored']} answered but unscored", file=sys.stderr)
    for arm in ARMS:
        with (args.out / f"hypotheses-{arm}.jsonl").open("w", encoding="utf-8") as handle:
            for row in rows:
                if row["arm"] == arm and row["answered"]:
                    answer = read(hypothesis_path(args.out / row["case"], arm))["result"]
                    handle.write(json.dumps({"question_id": row["id"], "hypothesis": answer}, ensure_ascii=True) + "\n")


def rollup(rows):
    def mean(key):
        values = [row[key] for row in rows if row[key] is not None]
        return statistics.mean(values) if values else None

    def median(key):
        values = [row[key] for row in rows if row[key] is not None]
        return statistics.median(values) if values else None

    return {
        "planned": len(rows),
        "prepared": sum(row["prepared"] for row in rows),
        "answered": sum(row["answered"] for row in rows),
        "scored": sum(row["correct"] is not None for row in rows),
        "correct": sum(row["correct"] is True for row in rows),
        "accuracy": mean("correct"),
        "turn_recall": mean("turn_recall"),
        "session_recall": mean("session_recall"),
        "linked_session_recall": mean("linked_session_recall"),
        "all_turns": mean("all_turns"),
        "median_context_bytes": median("context_bytes"),
        "median_query_ms": median("retrieval_ms"),
        "median_input_tokens": median("input_tokens"),
        "median_output_tokens": median("output_tokens"),
        "answer_usd": sum(row["answer_cost_usd"] or 0 for row in rows),
        "judge_usd": sum(row["judge_cost_usd"] or 0 for row in rows),
        "citation_count": sum(row["citation_count"] for row in rows),
        "valid_citations": sum(row["valid_citations"] for row in rows),
        "annotated_citations": sum(row["annotated_citations"] for row in rows),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("prepare")
    setup.add_argument("variant", choices=("oracle", "s"))
    setup.add_argument("dataset", type=Path)
    setup.add_argument("out", type=Path)
    setup.add_argument("--oracle-manifest", type=Path)
    setup.add_argument("--cutoff", choices=("day", "minute"), default="day")
    setup.add_argument("--cases", type=Path, help="frozen case-ID manifest to prepare instead of the seeded sample")
    run = commands.add_parser("run")
    run.add_argument("phase", choices=("answer", "judge"))
    run.add_argument("out", type=Path)
    run.add_argument("--arms", nargs="+", choices=ARMS, default=ARMS)
    run.add_argument("--workers", type=int, choices=range(1, 17), default=4, metavar="1–16")
    run.add_argument("--rubric", type=Path, default=Path("work/longmemeval/upstream/src/evaluation/evaluate_qa.py"))
    report = commands.add_parser("metrics")
    report.add_argument("out", type=Path)
    for command in (run, report):
        command.add_argument("--judge", choices=("sonnet", "official"), default="sonnet")
    args = parser.parse_args()
    {"prepare": prepare, "run": jobs, "metrics": metrics}[args.command](args)


if __name__ == "__main__":
    main()

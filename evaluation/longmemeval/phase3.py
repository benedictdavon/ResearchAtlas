"""Phase 3: context allocation between curated knowledge and transcript evidence (docs/memory-allocation-phase3.md).

Reads the frozen pilot run (atlas homes, curated knowledge, references) and the Phase 2 development run (D4 queries,
answers and judgements). Neither is modified; everything is written under the Phase 3 output directory. Arms:

    C      frozen pilot BM25 over raw rounds (Cr: the same contexts answered again in Phase 2 under isolation v2)
    M      Phase 2 diagnostic: BM25 over condensed messages, full question, 20 KB, no curated layer
    D4     frozen Phase 2 configuration: transcript messages first, capped at 50%; INDEX.md + curated sections fill
           the rest of the 20,000-byte budget
    D5     D4 with unused curation capacity reassigned: curated first, capped at 50%; transcript messages fill the
           rest; any space still left goes back to curated sections (work-conserving, deterministic)
    D6     D4 with transcript messages capped at 75%; curated fills the rest (at least 25%)
    D7     D4's queries and ranked multi-hit search over transcript messages only (no INDEX.md, no sections)
    D8     exploratory: D7 without the 3-messages-per-session cap
    D9     post hoc: D5 without the 3-messages-per-session cap

Retrieval (ranked `find`, 3 messages per session, the frozen D4 agent queries fused by RRF), the reader, its prompt
and the judge are unchanged from Phase 2. Only the split of the byte budget differs.

    W=work/longmemeval
    python -m evaluation.longmemeval.phase3 prepare $W/s2 $W/phase2/dev $W/phase3/dev
    python -m evaluation.longmemeval.phase3 run answer work/longmemeval/phase3/dev --arms D5 D6 D7
    python -m evaluation.longmemeval.phase3 run judge work/longmemeval/phase3/dev --arms D5 D6 D7
    python -m evaluation.longmemeval.phase3 metrics work/longmemeval/phase3/dev
    python -m evaluation.longmemeval.phase3 curation work/longmemeval/phase3/dev
"""

import argparse
import json
import re
import statistics
import subprocess
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from atlaslib.find import rank_knowledge, search_sessions

from .__main__ import CITATION, RUBRIC_SHA, verdict
from .atlas import CITE
from .data import BUDGET, fit, read, words, write
from .failures import term_coverage
from .models import ANSWER, ANSWER_SYSTEM, ISOLATION, JUDGE, JUDGE_SYSTEM, claude, official_rubric
from .phase2 import PER_SESSION, compare, fuse, message_bm25_context, section_at, token_sum, wilson

INDEX_LIMIT = 4000  # INDEX.md is shown only when it fits in 4 KB, as in D and D4
# Allocation policies. `transcript_share` caps transcript bytes first and gives the rest to curated text (D4's rule);
# `curated_share` caps curated bytes first and gives the rest to transcript messages, then tops curated up (D5).
POLICIES = {
    "D4": {"kind": "split", "transcript_share": 0.5},
    "D5": {"kind": "reassign", "curated_share": 0.5},
    "D6": {"kind": "split", "transcript_share": 0.75},
    "D7": {"kind": "transcript-only"},
    # Exploratory, added after the retrieval-only grid and before any Phase 3 answer: D7 without the per-session
    # cap, so messages compete on rank alone. Not part of the requested arms; reported separately.
    "D8": {"kind": "transcript-only", "per_session": 1000},
    # Post hoc, added after D5–D8 were judged: D5's allocation without the per-session cap. It separates the effect
    # of the cap from the effect of dropping the curated layer, which D8 changes together.
    "D9": {"kind": "reassign", "curated_share": 0.5, "per_session": 1000},
}
NEW_ARMS = ("D5", "D6", "D7", "D8", "D9")
# Second runs on identical contexts (run-to-run control). `<arm>#2` re-answers that arm's stored context. C needs
# no new call: Cr already answered the frozen C contexts again (Phase 2), so Cr serves as C's second run.
REPEATABLE = ("C", "D4", "D5", "D6", "D7", "D8", "D9", "M")
ARMS = (*NEW_ARMS, *(f"{arm}#2" for arm in REPEATABLE if arm != "C"))
# Phrases a curator uses to flag disagreement or replacement; counted, never used for retrieval.
CONFLICT = re.compile(r"\b(conflict\w*|contradict\w*|unresolved|inconsistent|supersed\w*|disagree\w*)\b", re.I)


def size(rows):
    """Bytes `fit` charges for rows: UTF-8 length plus a two-byte separator each."""
    return sum(len(text.encode("utf-8")) + 2 for text, _ in rows)


def allocate(curated, transcript, budget, policy):
    """Split one byte budget between ranked curated rows and ranked transcript rows.

    `curated` and `transcript` are (text, metadata) lists in priority order; whole rows are packed with `fit`, so a
    row that does not fit is skipped and later, smaller rows may still enter. Returns (curated rows, transcript rows),
    each in priority order. Deterministic and label-free."""
    kind = policy["kind"]
    if kind == "split":
        raw = fit(transcript, int(budget * policy["transcript_share"]))
        return fit(curated, budget - size(raw)), raw
    if kind == "reassign":
        numbered = [(text, n) for n, (text, _) in enumerate(curated)]
        first = fit(numbered, int(budget * policy["curated_share"]))
        raw = fit(transcript, budget - size(first))
        taken = {n for _, n in first}
        extra = fit([row for row in numbered if row[1] not in taken], budget - size(first) - size(raw))
        return [curated[n] for n in sorted(taken | {n for _, n in extra})], raw
    if kind == "transcript-only":
        return [], fit(transcript, budget)
    raise ValueError(f"unknown allocation policy {kind}")


def candidates(home, metadata, searches, curated=True, per_session=PER_SESSION):
    """Ranked candidate rows exactly as Phase 2's D4 assembly collects them, before any budget is applied.

    Returns (INDEX.md rows, curated section rows, transcript rows). Transcript rows are (text, turn id); curated rows
    are (text, cited short ids). Ranked `find`, PER_SESSION messages per session, RRF across several searches.
    `curated=False` skips the knowledge search and INDEX.md, as an agent without a curated layer would."""
    sdir, kdir = home / "work/sessions", home / "projects/case/knowledge"
    session_lists, knowledge_lists = [], []
    for search in searches:
        hits = search_sessions(sdir, search, home, ranked=True, per_session=per_session)
        session_lists.append([(rel, n) for _, rel, _, _, lines in hits for _, n, _ in lines])
        if curated:
            knowledge_lists.append([(rel, line) for _, rel, line, _, _ in rank_knowledge(kdir, search, home)])

    def merge(lists):
        return fuse(lists) if len(searches) > 1 else list(dict.fromkeys(k for x in lists for k in x))

    identity = (kdir / "INDEX.md").read_text(encoding="utf-8") if curated else ""
    fits = identity and len(identity.encode()) <= INDEX_LIMIT
    index = [("=== ResearchAtlas INDEX.md ===\n" + identity, [])] if fits else []
    recovered = {}
    for rel, line in merge(session_lists):
        number, body = section_at(home, rel, line, sdir)
        msg = metadata["messages"].get(Path(rel).name, {}).get(str(number))
        if msg:
            recovered.setdefault(msg, f"[{msg}] {body}")
    sections = []
    for rel, line in merge(knowledge_lists):
        _, body = section_at(home, rel, line, sdir)
        sections.append((f"=== {Path(rel).name}:{line} ===\n{body}", CITE.findall(body)))
    return index, sections, [(text, cid) for cid, text in recovered.items()]


def chronological(rows):
    return sorted(rows, key=lambda item: (item[1].split(".")[0], int(item[1].split(".")[1])))


def assemble(home, metadata, searches, policy, budget=BUDGET):
    """A D-family context under one allocation policy, with how the budget was used by each memory source."""
    start = time.perf_counter()
    curated_layer = policy["kind"] != "transcript-only"
    depth = policy.get("per_session", PER_SESSION)
    index, sections, transcript = candidates(home, metadata, searches, curated_layer, depth)
    curated = [*index, *sections]
    curated_rows, raw = allocate(curated, transcript, budget, policy)
    raw = chronological(raw)
    shown_index = [row for row in curated_rows if row[0].startswith("=== ResearchAtlas INDEX.md ===")]
    cited = {metadata["ids"][key] for _, refs in curated_rows for key in refs if key in metadata["ids"]}
    return {
        "context": "\n\n".join(text for text, _ in [*curated_rows, *raw]),
        "turns": [cid for _, cid in raw],
        "curated_source_sessions": sorted(cited),
        "query_terms": searches,
        "retrieval_ms": 1000 * (time.perf_counter() - start),
        "policy": policy,
        "usage": {
            "index_bytes": size(shown_index),
            "section_bytes": size(curated_rows) - size(shown_index),
            "sections": len(curated_rows) - len(shown_index),
            "transcript_bytes": size(raw),
            "messages": len(raw),
            "conflict_markers": sum(len(CONFLICT.findall(row[0])) for row in curated_rows if row not in shown_index),
            "candidate_section_bytes": size(sections),
            "candidate_sections": len(sections),
            "candidate_transcript_bytes": size(transcript),
            "budget_bytes": budget,
        },
    }


def split_context(context):
    """(curated text, transcript text) of a D-family context: transcript rows follow every curated row."""
    if not context["turns"]:
        return context["context"], ""
    at = context["context"].find(f"[{context['turns'][0]}] ")
    return context["context"][:at], context["context"][at:]


# --------------------------------------------------------------------------------------------- tokens


def solve(matrix, vector):
    """Gaussian elimination for a small dense system (no numpy at run time)."""
    n = len(vector)
    rows = [list(map(float, row)) + [float(value)] for row, value in zip(matrix, vector, strict=True)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(rows[r][col]))
        rows[col], rows[pivot] = rows[pivot], rows[col]
        if abs(rows[col][col]) < 1e-12:
            raise ValueError("token calibration is singular: the samples do not vary in both byte counts")
        for r in range(n):
            if r != col:
                factor = rows[r][col] / rows[col][col]
                rows[r] = [a - factor * b for a, b in zip(rows[r], rows[col], strict=True)]
    return [rows[i][n] / rows[i][i] for i in range(n)]


def token_model(samples):
    """Least squares tokens ≈ a + b·curated bytes + c·other prompt bytes, from answered prompts.

    `samples` are (curated bytes, other bytes, measured reader input tokens). The measured count includes the CLI's
    fixed system overhead, which the intercept absorbs. No local Claude tokenizer exists, so this is a calibration
    against real usage, used to compare budgets before answering; reported reader tokens are always measured."""
    xs = [(1.0, c, o) for c, o, _ in samples]
    ys = [t for _, _, t in samples]
    xtx = [[sum(x[i] * x[j] for x in xs) for j in range(3)] for i in range(3)]
    xty = [sum(x[i] * y for x, y in zip(xs, ys, strict=True)) for i in range(3)]
    a, b, c = solve(xtx, xty)
    residuals = [y - (a + b * x[1] + c * x[2]) for x, y in zip(xs, ys, strict=True)]
    return {
        "intercept": round(a, 1),
        "tokens_per_curated_byte": round(b, 4),
        "tokens_per_transcript_byte": round(c, 4),
        "residual_sd": round(statistics.pstdev(residuals), 1),
        "n": len(samples),
    }


def prompt_text(question, context):
    return f"Question time: {question['date']}\nQuestion: {question['text']}\n\nHistory:\n{context}"


def calibrate(phase2):
    """Fit the token model on every Phase 2 answer whose prompt can be rebuilt from stored contexts."""
    samples = []
    for case in sorted(phase2.glob("case-*")):
        contexts, question = read(case / "contexts.json"), read(case / "question.json")
        for arm, context in contexts.items():
            answer = case / f"answer-{arm}.json"
            if not answer.exists():
                continue
            curated = split_context(context)[0] if arm != "M" and arm != "Cr" else ""
            total = len(prompt_text(question, context["context"]).encode("utf-8"))
            samples.append((len(curated.encode("utf-8")), total - len(curated.encode("utf-8")), _tokens(answer)))
    return token_model(samples)


def _tokens(path):
    return token_sum(read(path)["usage"])


def estimate(model, question, context, curated_text):
    curated = len(curated_text.encode("utf-8"))
    other = len(prompt_text(question, context).encode("utf-8")) - curated
    return round(
        model["intercept"] + model["tokens_per_curated_byte"] * curated + model["tokens_per_transcript_byte"] * other
    )


# --------------------------------------------------------------------------------------------- prepare


def prepare(args):
    for frozen in (args.frozen, args.phase2):
        if args.out.resolve().is_relative_to(frozen.resolve()):
            raise ValueError("phase 3 output must not live inside a frozen run")
    manifest = read(args.phase2 / "manifest.json")
    model = calibrate(args.calibrate_from or args.phase2)  # holdout runs pass the dev run: no refit on holdout
    mismatches = []
    for item in manifest["cases"]:
        src, p2, case = args.frozen / item["case"], args.phase2 / item["case"], args.out / item["case"]
        question, metadata = read(p2 / "question.json"), read(src / "atlas.json")
        queries = read(p2 / "queries-D4.json")["queries"]
        stored = read(p2 / "contexts.json")
        contexts = {arm: assemble(src / "atlas", metadata, queries, policy) for arm, policy in POLICIES.items()}
        # D4 is regenerated, not copied: an exact match shows every D5–D7 difference comes from allocation alone.
        if (contexts["D4"]["context"], contexts["D4"]["turns"]) != (stored["D4"]["context"], stored["D4"]["turns"]):
            mismatches.append(item["case"])
        contexts["C"] = dict(read(src / "contexts.json")["C"], source="frozen pilot C")
        contexts["M"] = dict(stored["M"], source="phase 2 M")
        for arm, context in contexts.items():
            curated = split_context(context)[0] if arm in POLICIES else ""
            context["estimated_tokens"] = estimate(model, question, context["context"], curated)
            if arm in NEW_ARMS and context["context"] == contexts["D4"]["context"]:
                context["same_as"] = "D4"
        if (case / "contexts.json").exists() and not args.force:
            old = read(case / "contexts.json")
            changed = [
                a
                for a in old
                if a in contexts
                and (old[a]["context"], old[a]["turns"]) != (contexts[a]["context"], contexts[a]["turns"])
            ]
            if changed:
                raise SystemExit(f"{item['case']}: contexts {changed} differ from the stored ones; pass --force")
        write(case / "contexts.json", contexts)
        write(case / "question.json", question)
    write(
        args.out / "manifest.json",
        dict(
            manifest,
            phase3={
                "frozen_run": str(args.frozen),
                "phase2_run": str(args.phase2),
                "policies": POLICIES,
                "budget_bytes": BUDGET,
                "token_model": model,
                "d4_reproduction_mismatches": mismatches,
            },
        ),
    )
    print(json.dumps({"cases": len(manifest["cases"]), "token_model": model, "d4_mismatches": mismatches}, indent=1))
    if mismatches:
        raise SystemExit("D4 did not regenerate byte for byte; allocation arms would not be controlled")


# --------------------------------------------------------------------------------------------- answering


def locate(out, item, arm, kind):
    """Path of an arm's answer or judgement. First runs of C, M and D4 live in the frozen runs; an arm whose
    context is byte-identical to D4's reuses D4's result for the same run number (stated in the report)."""
    manifest = read(out / "manifest.json")["phase3"]
    frozen, phase2 = Path(manifest["frozen_run"]) / item["case"], Path(manifest["phase2_run"]) / item["case"]
    base, run = (arm.split("#") + ["1"])[:2]
    context = read(out / item["case"] / "contexts.json")[base]
    if context.get("same_as") == "D4":
        base = "D4"
    name = f"answer-{base}" if kind == "answer" else f"judge-{base}"
    suffix = ".json" if kind == "answer" else f"-{JUDGE}.json"
    if run == "1":
        home = {"C": frozen, "M": phase2, "D4": phase2}.get(base, out / item["case"])
        return home / f"{name}{suffix}"
    return out / item["case"] / f"{name}#{run}{suffix}"


def jobs(args):
    directory = (args.out.parent / "inference-empty").resolve()
    directory.mkdir(exist_ok=True)
    manifest = read(args.out / "manifest.json")
    frozen = Path(manifest["phase3"]["frozen_run"])
    rubric = official_rubric(args.rubric, RUBRIC_SHA) if args.phase == "judge" else None
    subset = set(read(args.subset)["cases"]) if args.subset else None
    write(
        args.out / f"config-{args.phase}-{'-'.join(a.replace('#', 'r') for a in args.arms)}.json",
        {
            "phase": args.phase,
            "arms": args.arms,
            "subset": str(args.subset) if args.subset else None,
            "answer_model": ANSWER,
            "judge_model": JUDGE,
            "rubric_sha256": RUBRIC_SHA,
            "isolation": ISOLATION,
            "policies": POLICIES,
            "python": sys.version,
            "claude_version": subprocess.run(
                ["claude", "--version"], capture_output=True, check=True, text=True, timeout=30
            ).stdout.strip(),
        },
    )
    calls = Counter()

    def execute(item, arm):
        case = args.out / item["case"]
        question = read(case / "question.json")
        answer_path = locate(args.out, item, arm, "answer")
        if args.phase == "answer":
            if answer_path.exists():
                return
            if not answer_path.is_relative_to(args.out):
                raise ValueError(f"refusing to write a frozen run: {answer_path}")
            context = read(case / "contexts.json")[arm.split("#")[0]]
            write(answer_path, claude(ANSWER, directory, ANSWER_SYSTEM, prompt_text(question, context["context"])))
            calls["answer"] += 1
            return
        judge_path = locate(args.out, item, arm, "judge")
        if judge_path.exists():
            return
        if not judge_path.is_relative_to(args.out):
            raise ValueError(f"refusing to write a frozen run: {judge_path}")
        ref = read(frozen / item["case"] / "reference.json")  # labels are read only here, after the answer exists
        answer = read(answer_path)["result"]
        prompt = rubric(
            ref["question_type"], question["text"], ref["answer"], answer, abstention=ref["stratum"] == "abstention"
        )
        result = claude(JUDGE, directory, JUDGE_SYSTEM, prompt)
        result["correct"] = verdict(result["result"])
        write(judge_path, result)
        calls["judge"] += 1

    failures, started = [], time.perf_counter()
    cases = [item for item in manifest["cases"] if subset is None or item["case"] in subset]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        unique = {}  # two arms can map to one result file (a context identical to D4's); call the model once
        for item in cases:
            for arm in args.arms:
                unique.setdefault(locate(args.out, item, arm, args.phase), (item, arm))
        tasks = {pool.submit(execute, item, arm): (item["case"], arm) for item, arm in unique.values()}
        for future in as_completed(tasks):
            if error := future.exception():
                failures.append({"case": tasks[future][0], "arm": tasks[future][1], "error": str(error)})
                print(f"ERROR {args.phase} {tasks[future]}: {error}", file=sys.stderr, flush=True)
    write(
        args.out / f"{args.phase}-execution-{'-'.join(a.replace('#', 'r') for a in args.arms)}.json",
        {
            "elapsed_s": time.perf_counter() - started,
            "requests": len(tasks),
            "new_calls": dict(calls),
            "failures": failures,
        },
    )
    print(json.dumps({"requests": len(tasks), "new_calls": dict(calls), "failures": len(failures)}))
    if failures:
        raise SystemExit(1)


# --------------------------------------------------------------------------------------------- metrics


def citation_support(answer, context, gold, gold_sessions):
    """Answer citations: present in the context, on gold evidence, and whether the cited messages contain the
    answer's own content words (a lexical support check; the report reads a sample by hand)."""
    cited = sorted(set(CITATION.findall(answer)))
    valid = [c for c in cited if f"[{c}]" in context]
    body = answer.split("Sources:")[0]
    claim = set(words(body))
    texts = {}
    for block in re.split(r"\n\n(?=\[S\d{3}\.\d+\] )", context):
        match = re.match(r"\[(S\d{3}\.\d+)\] ", block)
        if match:
            texts[match.group(1)] = block
    turn_cites = [c for c in valid if "." in c and c in texts]
    support = None
    if turn_cites and claim:
        present = set(words(" ".join(texts[c] for c in turn_cites)))
        support = round(len(claim & present) / len(claim), 3)
    return {
        "citations": len(cited),
        "valid_citations": len(valid),
        "gold_citations": len([c for c in valid if c in gold or c in gold_sessions]),
        "turn_citation_support": support,
    }


def metrics(args):
    manifest = read(args.out / "manifest.json")
    frozen = Path(manifest["phase3"]["frozen_run"])
    arms = ("C", "Cr", "M", "D4", *NEW_ARMS, *(f"{a}#2" for a in REPEATABLE))
    rows = []
    for item in manifest["cases"]:
        case, src = args.out / item["case"], frozen / item["case"]
        ref = read(src / "reference.json")
        gold, gold_sessions = set(ref["eligible_turns"]), set(ref["eligible_sessions"])
        contexts = read(case / "contexts.json")
        p2 = Path(manifest["phase3"]["phase2_run"]) / item["case"]
        contexts["Cr"] = read(p2 / "contexts.json")["Cr"]
        row = {"case": item["case"], "id": item["id"], "stratum": ref["stratum"], "n_gold": len(gold)}
        for arm in arms:
            base = arm.split("#")[0]
            context = contexts.get(base)
            if arm in ("Cr", "C#2"):
                answer_path, judge_path = p2 / "answer-Cr.json", p2 / f"judge-Cr-{JUDGE}.json"
            else:
                answer_path, judge_path = locate(args.out, item, arm, "answer"), locate(args.out, item, arm, "judge")
            if context is None or (arm.endswith("#2") and not judge_path.exists()):
                continue
            turns = set(context["turns"])
            answer = read(answer_path) if answer_path.exists() else {}
            judge = read(judge_path) if judge_path.exists() else {}
            curated_text, transcript_text = split_context(context) if base in POLICIES else ("", context["context"])
            usage = context.get("usage", {})
            row[arm] = verdict(judge["result"]) if "result" in judge else None
            row[f"{arm}:info"] = {
                "turn_recall": len(turns & gold) / len(gold) if gold else None,
                "turn_precision": len(turns & gold) / len(turns) if gold and turns else (0.0 if gold else None),
                "session_recall": len({t.split(".")[0] for t in turns} & gold_sessions) / len(gold_sessions)
                if gold_sessions
                else None,
                "all_gold": gold <= turns if gold else None,
                "context_bytes": len(context["context"].encode("utf-8")),
                "curated_bytes": usage.get("index_bytes", 0) + usage.get("section_bytes", 0),
                "index_bytes": usage.get("index_bytes", 0),
                "section_bytes": usage.get("section_bytes", 0),
                "sections": usage.get("sections", 0),
                "transcript_bytes": usage.get("transcript_bytes", len(context["context"].encode("utf-8"))),
                "context_turns": len(turns),
                "estimated_tokens": context.get("estimated_tokens"),
                "same_as_d4": context.get("same_as") == "D4",
                "retrieval_ms": context.get("retrieval_ms"),
                "input_tokens": token_sum(answer.get("usage", {})) if answer else None,
                "answer_usd": answer.get("cost_usd"),
                "answer_ms": answer.get("elapsed_ms"),
                "judge_usd": judge.get("cost_usd"),
                "context_leak": answer.get("context_leak"),
                "curated_conflict_markers": usage.get("conflict_markers", 0),
                "answer_terms_curated": term_coverage(ref["answer"], curated_text.lower()) if curated_text else None,
                "answer_terms_transcript": term_coverage(ref["answer"], transcript_text.lower())
                if transcript_text
                else None,
                "curated_cites_gold_session": bool(set(context.get("curated_source_sessions", [])) & gold_sessions),
                **citation_support(answer.get("result", ""), context["context"], gold, gold_sessions),
            }
        rows.append(row)

    present = [arm for arm in arms if any(arm in row for row in rows)]
    summary = {arm: summarize(rows, arm) for arm in present}
    comparisons = {}
    pairs = (
        [("D4", a) for a in (*NEW_ARMS, "M", "C", "Cr")] + [("C", a) for a in NEW_ARMS] + [("Cr", a) for a in NEW_ARMS]
    )
    pairs += [("M", "D7"), ("D5", "D6"), ("D5", "D7"), ("D6", "D7"), ("M", "D8"), ("D7", "D8")]
    pairs += [("D8", "D9"), ("D5", "D9"), ("M", "D9")]
    for left, right in pairs:
        if left in present and right in present:
            comparisons[f"{left} vs {right}"] = compare(rows, left, right)
    repeats = {}
    for arm in REPEATABLE:
        second = f"{arm}#2"
        paired = [row for row in rows if row.get(second) is not None and row.get(arm) is not None]
        if paired:
            repeats[arm] = {
                "n": len(paired),
                "run1_correct": sum(row[arm] for row in paired),
                "run2_correct": sum(row[second] for row in paired),
                "flips": sum(row[arm] != row[second] for row in paired),
                "flip_cases": [row["case"] for row in paired if row[arm] != row[second]],
            }
    report = {
        "token_model": manifest["phase3"]["token_model"],
        "summary": summary,
        "comparisons": comparisons,
        "repeats": repeats,
        "repeat_comparisons": repeat_comparisons(rows),
        "rows": rows,
    }
    write(args.out / "metrics.json", report)
    printable = {
        arm: {k: v for k, v in s.items() if k in ("correct", "scored", "turn_recall", "all_gold_multi_evidence")}
        for arm, s in summary.items()
    }
    print(json.dumps({"summary": printable, "comparisons": comparisons, "repeats": repeats}, indent=1))


def repeat_comparisons(rows):
    """Paired comparisons on the repeated subset using both runs: a case counts as correct by its mean over runs."""
    result = {}
    pairs = [("D4", "D5"), ("D4", "D6"), ("D4", "D7"), ("D4", "D8"), ("D5", "D7"), ("D5", "D8"), ("C", "D5")]
    pairs += [("D8", "D9"), ("D4", "D9")]
    for left, right in [*pairs, ("C", "D7"), ("C", "D8"), ("M", "D7"), ("M", "D8")]:
        paired = [r for r in rows if all(r.get(a) is not None for a in (left, right, f"{left}#2", f"{right}#2"))]
        if not paired:
            continue
        lefts = [(r[left] + r[f"{left}#2"]) / 2 for r in paired]
        rights = [(r[right] + r[f"{right}#2"]) / 2 for r in paired]
        result[f"{left} vs {right}"] = {
            "n": len(paired),
            "left_mean_correct": round(sum(lefts), 1),
            "right_mean_correct": round(sum(rights), 1),
            "cases_right_better_both_runs": sum(
                not r[left] and not r[f"{left}#2"] and r[right] and r[f"{right}#2"] for r in paired
            ),
            "cases_left_better_both_runs": sum(
                r[left] and r[f"{left}#2"] and not r[right] and not r[f"{right}#2"] for r in paired
            ),
        }
    return result


def summarize(rows, arm):
    info = [row[f"{arm}:info"] for row in rows if f"{arm}:info" in row]
    scored = [row[arm] for row in rows if row.get(arm) is not None]

    def values(key, items=info):
        return [x[key] for x in items if x.get(key) is not None]

    def mean(key, items=info):
        found = values(key, items)
        return round(statistics.mean(found), 3) if found else None

    def median(key, items=info):
        found = values(key, items)
        return round(statistics.median(found), 1) if found else None

    multi = [row[f"{arm}:info"] for row in rows if f"{arm}:info" in row and row["n_gold"] >= 2]
    by_stratum = defaultdict(list)
    for row in rows:
        if row.get(arm) is not None:
            by_stratum[row["stratum"]].append(row[arm])
    supports = values("turn_citation_support")
    return {
        "scored": len(scored),
        "correct": sum(scored),
        "accuracy": round(sum(scored) / len(scored), 3) if scored else None,
        "wilson95": wilson(sum(scored), len(scored)),
        "by_stratum": {k: f"{sum(v)}/{len(v)}" for k, v in sorted(by_stratum.items())},
        "turn_recall": mean("turn_recall"),
        "turn_precision": mean("turn_precision"),
        "session_recall": mean("session_recall"),
        "all_gold_multi_evidence": mean("all_gold", multi),
        "multi_evidence_cases": len([x for x in multi if x.get("all_gold") is not None]),
        "median_context_bytes": median("context_bytes"),
        "mean_curated_bytes": mean("curated_bytes"),
        "mean_index_bytes": mean("index_bytes"),
        "mean_section_bytes": mean("section_bytes"),
        "mean_sections": mean("sections"),
        "mean_transcript_bytes": mean("transcript_bytes"),
        "median_context_turns": median("context_turns"),
        "median_estimated_tokens": median("estimated_tokens"),
        "max_estimated_tokens": max(values("estimated_tokens"), default=None),
        "median_input_tokens": median("input_tokens"),
        "max_input_tokens": max(values("input_tokens"), default=None),
        "median_retrieval_ms": median("retrieval_ms"),
        "median_answer_ms": median("answer_ms"),
        "answer_usd": round(sum(x.get("answer_usd") or 0 for x in info), 4),
        "judge_usd": round(sum(x.get("judge_usd") or 0 for x in info), 4),
        "contexts_same_as_d4": sum(1 for x in info if x.get("same_as_d4")),
        "context_leaks": sum(1 for x in info if x.get("context_leak")),
        "answers_citing": sum(1 for x in info if x.get("citations")),
        "citations": sum(x.get("citations", 0) for x in info),
        "valid_citations": sum(x.get("valid_citations", 0) for x in info),
        "gold_citations": sum(x.get("gold_citations", 0) for x in info),
        "median_turn_citation_support": round(statistics.median(supports), 3) if supports else None,
        "cases_with_conflict_markers": sum(1 for x in info if x.get("curated_conflict_markers")),
        "cases_curated_cites_gold_session": sum(1 for x in info if x.get("curated_cites_gold_session")),
    }


# --------------------------------------------------------------------------------------------- curation utility


CLAIM_FILLER = frozenset("codex sources source status result results caveat note".split())
MIN_CLAIM_WORDS = 4
CITE_DATE = re.compile(r"\[codex:([0-9a-f-]{13})\s+(\d{4}-\d{2}-\d{2})", re.I)
SESSION_DAY = re.compile(r"^### (\d{4}-\d{2}-\d{2}) ", re.M)


def claim_support(home, metadata, curated_text):
    """For each curated line that cites a session, the share of its content words found in the cited sessions'
    condensed text. A lexical proxy for "the source supports the claim": high overlap is necessary, not sufficient."""
    sdir = home / "work/sessions"
    by_session = {short: sdir / f"codex_{short}.md" for short in metadata["ids"]}
    by_session = {short: path for short, path in by_session.items() if path.is_file()}
    days = {short: set(SESSION_DAY.findall(path.read_text(encoding="utf-8"))) for short, path in by_session.items()}
    results = []
    for line in curated_text.splitlines():
        refs = CITE.findall(line)
        if not refs:
            continue
        known = [r for r in refs if r in by_session]
        dated = [(short, day) for short, day in CITE_DATE.findall(line) if short in days]
        date_errors = [f"{short} {day}" for short, day in dated if day not in days[short]]
        # Citation-only lines ("Sources: [...]") carry no claim of their own; score lines with real content only.
        claim = set(words(CITE.sub(" ", line))) - CLAIM_FILLER
        if len(claim) < MIN_CLAIM_WORDS:
            results.append(
                {
                    "refs": refs,
                    "resolved": len(known) == len(refs),
                    "support": None,
                    "dated": len(dated),
                    "date_errors": date_errors,
                    "line": line[:300],
                }
            )
            continue
        if not known:
            results.append(
                {"refs": refs, "resolved": False, "support": None, "dated": 0, "date_errors": [], "line": line[:300]}
            )
            continue
        text = set(words(" ".join(by_session[r].read_text(encoding="utf-8") for r in known)))
        results.append(
            {
                "refs": refs,
                "resolved": len(known) == len(refs),
                "support": round(len(claim & text) / len(claim), 3),
                "dated": len(dated),
                "date_errors": date_errors,
                "line": line[:300],
            }
        )
    return results


def curation(args):
    """Per-case curation utility: answer-bearing text by source, curated-only information, distraction, conflicts,
    claim citation support, and outcome transitions between allocations. Reads labels; run after judging."""
    report = read(args.out / "metrics.json")
    manifest = read(args.out / "manifest.json")
    frozen = Path(manifest["phase3"]["frozen_run"])
    cases, support_rows = [], []
    for row in report["rows"]:
        src, case = frozen / row["case"], args.out / row["case"]
        ref, contexts = read(src / "reference.json"), read(case / "contexts.json")
        metadata = read(src / "atlas.json")
        d4 = row["D4:info"]
        curated_text, transcript_text = split_context(contexts["D4"])
        d7_cov = term_coverage(ref["answer"], contexts["D7"]["context"].lower())
        support = claim_support(src / "atlas", metadata, curated_text)
        support_rows += [dict(s, case=row["case"]) for s in support]
        curated_cov, transcript_cov = d4["answer_terms_curated"] or 0, d4["answer_terms_transcript"] or 0
        if row["stratum"] in ("abstention", "single-session-preference"):
            role = "not-applicable (no answer string)"
        elif curated_cov > max(transcript_cov, d7_cov or 0):
            role = "curated-only answer terms"
        elif curated_cov == 1 and transcript_cov == 1:
            role = "redundant (both hold answer terms)"
        elif curated_cov > 0 and curated_cov >= transcript_cov:
            role = "curated at least as complete"
        elif curated_cov == 0:
            role = "curated holds no answer terms"
        else:
            role = "curated partial, transcript more complete"
        hypothesis = {}
        for arm in ("D4", *NEW_ARMS):
            path = locate(args.out, {"case": row["case"]}, arm, "answer")
            hypothesis[arm] = read(path)["result"] if path.exists() else None
        cases.append(
            {
                "case": row["case"],
                "stratum": row["stratum"],
                "outcomes": {arm: row.get(arm) for arm in ("C", "M", "D4", *NEW_ARMS)},
                "role": role,
                "answer_terms": {"d4_curated": curated_cov, "d4_transcript": transcript_cov, "d7": d7_cov},
                "d4_curated_bytes": d4["curated_bytes"],
                "d4_sections": d4["sections"],
                "curated_cites_gold_session": d4["curated_cites_gold_session"],
                "conflict_markers": d4["curated_conflict_markers"],
                "recall": {arm: row[f"{arm}:info"]["turn_recall"] for arm in ("D4", *NEW_ARMS)},
                "all_gold": {arm: row[f"{arm}:info"]["all_gold"] for arm in ("D4", *NEW_ARMS)},
                "claim_lines": len(support),
                "question": read(case / "question.json")["text"],
                "reference": ref["answer"],
                "answers": hypothesis,
            }
        )
    roles = defaultdict(Counter)
    for item in cases:
        o = item["outcomes"]
        key = "both" if o["D4"] and o["D7"] else "D4 only" if o["D4"] else "D7 only" if o["D7"] else "neither"
        roles[item["role"]][key] += 1
    supported = [s["support"] for s in support_rows if s["support"] is not None]
    result = {
        "role_by_outcome_D4_vs_D7": {role: dict(counter) for role, counter in roles.items()},
        "claim_citations": {
            "lines_with_citations": len(support_rows),
            "unresolved": sum(1 for s in support_rows if not s["resolved"]),
            "scored_claim_lines": len(supported),
            "dated_citations": sum(s["dated"] for s in support_rows),
            "citation_date_errors": sum(len(s["date_errors"]) for s in support_rows),
            "date_error_lines": [s for s in support_rows if s["date_errors"]][:15],
            "median_support": round(statistics.median(supported), 3) if supported else None,
            "support_below_0.5": sum(1 for s in supported if s < 0.5),
            "support_at_least_0.8": sum(1 for s in supported if s >= 0.8),
            "lowest": sorted((s for s in support_rows if s["support"] is not None), key=lambda s: s["support"])[:15],
        },
        "conflict_cases": [
            {k: c[k] for k in ("case", "stratum", "outcomes", "conflict_markers")}
            for c in cases
            if c["conflict_markers"]
        ],
        "cases": cases,
    }
    write(args.out / "curation.json", result)
    print(json.dumps({k: result[k] for k in ("role_by_outcome_D4_vs_D7", "claim_citations")}, indent=1)[:4000])


def latency(args):
    """Retrieval plus allocation wall time per arm, measured apart from `prepare` (whose first arm per case pays
    for cold file reads). Each case is warmed once, then every arm runs `--repeats` times in rotated order."""
    manifest = read(args.out / "manifest.json")
    frozen, phase2 = Path(manifest["phase3"]["frozen_run"]), Path(manifest["phase3"]["phase2_run"])
    timings = defaultdict(list)
    for n, item in enumerate(manifest["cases"]):
        src = frozen / item["case"]
        metadata, question = read(src / "atlas.json"), read(phase2 / item["case"] / "question.json")
        queries = read(phase2 / item["case"] / "queries-D4.json")["queries"]
        home = src / "atlas"

        def run(arm, home=home, metadata=metadata, queries=queries, text=question["text"]):
            if arm == "M":
                return message_bm25_context(home, metadata, text)
            return assemble(home, metadata, queries, POLICIES[arm])

        order = [*POLICIES, "M"]
        for arm in order:
            run(arm)
        for repeat in range(args.repeats):
            shift = (n + repeat) % len(order)
            for arm in order[shift:] + order[:shift]:
                start = time.perf_counter()
                run(arm)
                timings[arm].append(1000 * (time.perf_counter() - start))
    result = {
        arm: {"median_ms": round(statistics.median(v), 1), "p90_ms": round(sorted(v)[int(0.9 * len(v))], 1)}
        for arm, v in timings.items()
    }
    result["note"] = (
        "excludes D4 query writing (Phase 2 median 3.0 s per question); Windows 11, Python " + sys.version.split()[0]
    )
    write(args.out / "latency.json", result)
    print(json.dumps(result, indent=1))


def grid(args):
    """Retrieval-only diagnostic (no model calls, labels read only to score): which retrieval choice limits complete
    multi-evidence coverage once transcripts get the whole budget? Query form × messages per session, 20 KB,
    transcript only. Not used to select the frozen configuration (see the report)."""
    manifest = read(args.out / "manifest.json")
    frozen, phase2 = Path(manifest["phase3"]["frozen_run"]), Path(manifest["phase3"]["phase2_run"])
    scores = defaultdict(lambda: defaultdict(list))
    for item in manifest["cases"]:
        src = frozen / item["case"]
        metadata, question = read(src / "atlas.json"), read(phase2 / item["case"] / "question.json")
        agent = read(phase2 / item["case"] / "queries-D4.json")["queries"]
        ref = read(src / "reference.json")
        gold = set(ref["eligible_turns"])
        if not gold:
            continue
        forms = {
            "agent queries, RRF": agent,
            "agent queries joined": [list(dict.fromkeys(t for q in agent for t in q))],
            "full question": [words(question["text"])],
            "question + agent queries, RRF": [words(question["text"]), *agent],
        }
        for form, searches in forms.items():
            for depth in (1, 3, 5, 1000):
                transcript = candidates(src / "atlas", metadata, searches, curated=False, per_session=depth)[2]
                turns = {cid for _, cid in fit(transcript, BUDGET)}
                cell = scores[f"{form} | k={depth if depth < 1000 else 'all'}"]
                cell["recall"].append(len(turns & gold) / len(gold))
                if len(gold) >= 2:
                    cell["all_gold_multi"].append(gold <= turns)
    result = {
        name: {key: round(statistics.mean(values), 3) for key, values in cell.items()} for name, cell in scores.items()
    }
    write(args.out / "transcript-grid.json", result)
    print(json.dumps(result, indent=1))


def audit(args):
    """Case-isolation checks for prepared runs; reads no labels. For every case and every context in the given
    run folders: no condensed session is dated after the question day (as-of cutoff); every turn ID a context shows
    belongs to that case's own atlas; and the empty working directory of the model calls is still empty. Answer and
    judge replies are counted for flagged account identifiers. Exits non-zero on any violation."""
    from .data import date

    report = {"cases": 0, "contexts": 0, "future_sessions": [], "foreign_turns": [], "context_leaks": 0, "replies": 0}
    for run in args.runs:
        frozen = run
        manifest = read(run / "manifest.json")
        if "phase3" in manifest:
            frozen = Path(manifest["phase3"]["frozen_run"])
        elif "phase2" in manifest:
            frozen = Path(manifest["phase2"]["frozen_run"])
        for item in manifest["cases"]:
            case, src = run / item["case"], frozen / item["case"]
            question = read(case / "question.json")
            day = date(question["date"]).date()
            # The case's own turns: every turn of its as-of history (the full-history context lists them all), plus
            # the turns its condensed atlas maps (a subset; a few messages are not mapped, see the Phase 4 report).
            own = set(read(src / "contexts.json")["B"]["turns"])
            own |= {cid for msgs in read(src / "atlas.json")["messages"].values() for cid in msgs.values()}
            later = sorted(
                {
                    d
                    for d in SESSION_DAY.findall(
                        "".join(p.read_text(encoding="utf-8") for p in (src / "atlas/work/sessions").glob("*.md"))
                    )
                    if d > f"{day}"
                }
            )
            if later:
                report["future_sessions"].append({"case": item["case"], "days": later})
            report["cases"] += 1
            for name in ("contexts.json", "context-D.json"):
                if not (case / name).exists():
                    continue
                stored = read(case / name)
                contexts = {"D": stored} if name == "context-D.json" else stored
                for arm, context in contexts.items():
                    report["contexts"] += 1
                    shown = set(re.findall(r"\[(S\d{3}\.\d+)\]", context.get("context", "")))
                    if foreign := sorted(shown - own):
                        report["foreign_turns"].append({"case": item["case"], "arm": arm, "turns": foreign[:5]})
            for reply in case.glob("*.json"):
                if reply.name.startswith(("answer-", "judge-", "queries-")):
                    report["replies"] += 1
                    report["context_leaks"] += read(reply).get("context_leak") or 0
        empty = run.parent / "inference-empty"
        report.setdefault("inference_dirs_not_empty", [])
        if empty.exists() and any(empty.iterdir()):
            report["inference_dirs_not_empty"].append(str(empty))
    print(json.dumps(report, indent=1))
    if args.out:
        write(args.out, report)
    if report["future_sessions"] or report["foreign_turns"] or report["inference_dirs_not_empty"]:
        raise SystemExit("isolation audit failed")


def scan(args):
    """Scan every file under the given folders for the signed-in account's email, local account name or name-like
    fragments, and for any email address. Prints counts and file names only, never the matched values."""
    from .models import EMAIL, account_identity

    email, username = account_identity()
    local = [part for part in re.split(r"[^a-z]+", email.split("@")[0]) if len(part) >= 5]
    report = {"files": 0, "email_addresses": [], "account_email": [], "account_name_fragments": [], "username": []}
    for root in args.paths:
        for path in sorted(
            p
            for p in root.rglob("*")
            if p.is_file() and p.suffix in (".json", ".jsonl", ".txt", ".log", ".md", ".toml", ".csv")
        ):
            text = path.read_text(encoding="utf-8", errors="replace")
            low = text.lower()
            report["files"] += 1
            if EMAIL.search(text):
                report["email_addresses"].append(str(path))
            if email and email in low:
                report["account_email"].append(str(path))
            if any(re.search(rf"\b{re.escape(part)}\b", low) for part in local):
                report["account_name_fragments"].append(str(path))
            if len(username) >= 3 and re.search(rf"(?<![/\\]){re.escape(username)}\b(?![/\\])", low):
                report["username"].append(str(path))
    report["checked_identity"] = {"email": bool(email), "name_fragments": len(local), "username": bool(username)}
    print(json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in report.items()}, indent=1))
    if args.out:
        write(args.out, report)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("prepare")
    p.add_argument("frozen", type=Path, help="frozen pilot run (read-only), e.g. work/longmemeval/s2")
    p.add_argument("phase2", type=Path, help="Phase 2 development run (read-only), e.g. work/longmemeval/phase2/dev")
    p.add_argument("out", type=Path)
    p.add_argument(
        "--calibrate-from", type=Path, help="Phase 2 run whose answers fit the token model (default: phase2)"
    )
    p.add_argument("--force", action="store_true", help="overwrite stored contexts even if they differ")
    p = commands.add_parser("run")
    p.add_argument("phase", choices=("answer", "judge"))
    p.add_argument("out", type=Path)
    p.add_argument("--arms", nargs="+", choices=ARMS, required=True)
    p.add_argument("--subset", type=Path, help="JSON file with a `cases` list; limits the run to those cases")
    p.add_argument("--workers", type=int, choices=range(1, 17), default=4, metavar="1–16")
    p.add_argument("--rubric", type=Path, default=Path("work/longmemeval/upstream/src/evaluation/evaluate_qa.py"))
    p = commands.add_parser("metrics")
    p.add_argument("out", type=Path)
    p = commands.add_parser("curation")
    p.add_argument("out", type=Path)
    p = commands.add_parser("latency")
    p.add_argument("out", type=Path)
    p.add_argument("--repeats", type=int, default=3)
    p = commands.add_parser("audit")
    p.add_argument("runs", type=Path, nargs="+")
    p.add_argument("--out", type=Path)
    p = commands.add_parser("scan")
    p.add_argument("paths", type=Path, nargs="+")
    p.add_argument("--out", type=Path)
    p = commands.add_parser("grid")
    p.add_argument("out", type=Path)
    args = parser.parse_args()
    handlers = {
        "prepare": prepare,
        "run": jobs,
        "metrics": metrics,
        "curation": curation,
        "latency": latency,
        "grid": grid,
        "scan": scan,
        "audit": audit,
    }
    handlers[args.command](args)


if __name__ == "__main__":
    main()

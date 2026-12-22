"""Attach deterministic root-cause signals to every judged-wrong answer.

The label is a triage heuristic, not a verdict: it says which pipeline stage first lost the annotated evidence.
Representative failures still need manual reading (see docs/memory-benchmark-pilot.md).
"""

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from .__main__ import ARMS
from .atlas import CLAIM_CITE
from .data import assert_not_frozen, read, words, write
from .models import JUDGE

ABSTAIN = re.compile(
    r"\b(not (?:mentioned|stated|specified|available|enough|in the)|no (?:information|record|mention)|"
    r"(?:does|do|did)n[’']t (?:say|mention|include|specify)|insufficient|cannot (?:determine|tell)|"
    r"can[’']t (?:determine|tell|find)|unable to)\b",
    re.I,
)


def knowledge_text(case):
    directory = case / "atlas/projects/case/knowledge"
    return "\n".join(path.read_text(encoding="utf-8") for path in sorted(directory.glob("*.md"))).lower()


TYPES = (
    "single-session-user",
    "single-session-preference",
    "single-session-assistant",
    "multi-session",
    "temporal-reasoning",
    "knowledge-update",
)
NOT_ANSWER_STRINGS = ("abstention", "single-session-preference")


def official_grouping(out, metrics):
    """Upstream print_qa_metrics.py grouping: `_abs` questions stay in their question_type and are also pooled."""
    result = {}
    types = {row["id"]: read(out / row["case"] / "reference.json")["question_type"] for row in metrics["rows"]}
    for arm in ARMS:
        rows = [row for row in metrics["rows"] if row["arm"] == arm and row["correct"] is not None]
        if not rows:
            continue
        by_type = {t: [row["correct"] for row in rows if types[row["id"]] == t] for t in TYPES}
        present = {t: sum(v) / len(v) for t, v in by_type.items() if v}
        abstention = [row["correct"] for row in rows if "_abs" in row["id"]]
        result[arm] = {
            "overall": round(sum(row["correct"] for row in rows) / len(rows), 4),
            "task_averaged": round(sum(present.values()) / len(present), 4),
            "abstention": round(sum(abstention) / len(abstention), 4) if abstention else None,
            "by_type": {t: f"{sum(v)}/{len(v)}" for t, v in by_type.items() if v},
        }
    return result


def removed_replies(case):
    """Tombstones of curator replies deleted for privacy (`claims-<n>.removed.json`), keyed by stage.

    A tombstone keeps usage and the labels derived from the reply before removal, so the frozen baseline's
    compliance and survival figures stay reproducible without the reply text (docs/memory-retrieval-phase2.md)."""
    return {
        path.name.removesuffix(".removed.json"): read(path)
        for path in sorted((case / "atlas/curation-calls").glob("claims-*.removed.json"))
    }


def claim_replies(case):
    paths = sorted((case / "atlas/curation-calls").glob("claims-*.json"))
    return [path for path in paths if not path.name.endswith(".removed.json")]


def curator_compliance(case):
    """Classify each saved claims reply with the harness gate: compliant, preamble before valid claims, or refusal."""
    kinds = {stage: tomb["derived_before_removal"]["compliance_kind"] for stage, tomb in removed_replies(case).items()}
    for path in claim_replies(case):
        text = read(path).get("result", "")
        valid = "# Claims" in text and bool(CLAIM_CITE.search(text))
        kinds[path.stem] = (
            "compliant" if valid and text.lstrip().startswith("# Claims") else "preamble+claims" if valid else "refusal"
        )
    return dict(sorted(kinds.items()))


def claims_text(case):
    return "\n".join(read(path).get("result", "") for path in claim_replies(case))


def claims_coverage(case, answer):
    """Answer-term coverage of all claims replies; when a reply was removed, the value recorded before removal."""
    recorded = [tomb["derived_before_removal"]["case_claims_coverage"] for tomb in removed_replies(case).values()]
    if recorded:
        return recorded[0]
    claims = claims_text(case)
    return term_coverage(answer, claims.lower()) if claims else None


def term_coverage(answer, text):
    # Whole-token membership: substring matching counted "paris" inside "comparison". Some reference answers are
    # integers in the dataset (five holdout cases, e.g. 3 or 120), so the answer is read as text.
    terms, present = set(words(str(answer))), set(words(text))
    return round(len(terms & present) / len(terms), 2) if terms else None


def label(arm, ref, row, context_turns, truncated, hypothesis):
    eligible = set(ref["eligible_turns"])
    if ref["stratum"] == "abstention":
        return "abstention-answered" if not ABSTAIN.search(hypothesis) else "abstention-judged-wrong"
    if len(ref["eligible_turns"]) < len(ref["turns"]):
        return "evidence-removed-by-cutoff"
    if arm == "A":
        return "no-memory"
    if eligible and eligible & truncated and arm in ("D", "D0"):
        return "condensation-truncated-evidence"
    if eligible and not eligible & context_turns:
        return "retrieval-miss" if arm != "D" or not row["linked_session_recall"] else "curated-pointer-only"
    if eligible and not eligible <= context_turns:
        return "retrieval-partial"
    if ABSTAIN.search(hypothesis):
        return "reader-abstained-with-evidence"
    return "reader-or-reasoning"


def analyze(out):
    assert_not_frozen(out)
    metrics = read(out / "metrics.json")
    failures, counts = [], defaultdict(Counter)
    for row in metrics["rows"]:
        if row["correct"] is not False:
            continue
        case = out / row["case"]
        ref = read(case / "reference.json")
        atlas = read(case / "atlas.json")
        contexts = read(case / "contexts.json")
        if (case / "context-D.json").exists():
            contexts["D"] = read(case / "context-D.json")
        context = contexts[row["arm"]]
        hypothesis = read(case / f"answer-{row['arm']}.json")["result"]
        kind = label(row["arm"], ref, row, set(context["turns"]), set(atlas["truncated"]), hypothesis)
        counts[row["arm"]][kind] += 1
        record = {
            "case": row["case"],
            "id": row["id"],
            "arm": row["arm"],
            "stratum": ref["stratum"],
            "label": kind,
            "question": read(case / "question.json")["text"],
            "reference": ref["answer"],
            "hypothesis": hypothesis,
            "eligible_gold_turns": ref["eligible_turns"],
            "gold_turns_in_context": sorted(set(ref["eligible_turns"]) & set(context["turns"])),
            "gold_turns_truncated": sorted(set(ref["eligible_turns"]) & set(atlas["truncated"])),
            "context_bytes": row["context_bytes"],
        }
        if row["arm"] == "D":
            text = knowledge_text(case)
            record["answer_terms_in_curated_knowledge"] = term_coverage(ref["answer"], text)
            record["curation_flags"] = (read(case / "atlas/curation.json") or {}).get("flags", [])
        failures.append(record)
    # Survival for every case, not only failures: do the claims and then the knowledge pages hold the answer tokens?
    # A token heuristic: numeric answers can match unrelated tokens and long references rarely match in full.
    survival, compliance = [], {}
    for item in read(out / "manifest.json")["cases"]:
        case = out / item["case"]
        if (case / "atlas/curation.json").exists():
            ref = read(case / "reference.json")
            compliance[item["case"]] = curator_compliance(case)
            survival.append(
                {
                    "case": item["case"],
                    "id": item["id"],
                    "stratum": ref["stratum"],
                    "claims_coverage": claims_coverage(case, ref["answer"]),
                    "coverage": term_coverage(ref["answer"], knowledge_text(case)),
                    "curator_refusal": "refusal" in compliance[item["case"]].values(),
                }
            )
    answerable = [row for row in survival if row["stratum"] not in NOT_ANSWER_STRINGS]

    def full(rows, key):
        rows = [row for row in rows if row[key] is not None]
        return f"{sum(row[key] == 1 for row in rows)}/{len(rows)}" if rows else "n/a"

    clean = [row for row in answerable if not row["curator_refusal"]]
    survival_summary = {
        "answer_bearing_cases": len(answerable),
        "claims_full": full(answerable, "claims_coverage"),
        "knowledge_full": full(answerable, "coverage"),
        "without_refusal_cases": {
            "claims_full": full(clean, "claims_coverage"),
            "knowledge_full": full(clean, "coverage"),
        },
    }
    batches = Counter(kind for kinds in compliance.values() for kind in kinds.values())
    pairs = Counter()
    by_case = defaultdict(dict)
    for row in metrics["rows"]:
        by_case[row["id"]][row["arm"]] = row["correct"]
    for outcome in by_case.values():
        for left, right in (("C", "D"), ("D0", "D"), ("B", "C"), ("B20", "C")):
            if left in outcome and right in outcome:
                pairs[f"{left}+{right}-" if outcome[left] and outcome[right] is False else ""] += 1
                pairs[f"{left}-{right}+" if outcome[left] is False and outcome[right] else ""] += 1
    pairs.pop("", None)
    result = {
        "judge": JUDGE,
        "labels": {arm: dict(counts[arm]) for arm in ARMS if counts[arm]},
        "discordant_pairs": dict(pairs),
        "official_grouping": official_grouping(out, metrics),
        "survival_summary": survival_summary,
        "curator_batches": dict(batches),
        "curator_refusal_cases": sorted(case for case, kinds in compliance.items() if "refusal" in kinds.values()),
        "curated_answer_term_coverage": survival,
        "failures": failures,
    }
    write(out / "failures.json", result)
    keys = ("labels", "discordant_pairs", "official_grouping", "survival_summary", "curator_batches")
    print(json.dumps({key: result[key] for key in keys}, indent=1))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    analyze(parser.parse_args().out)

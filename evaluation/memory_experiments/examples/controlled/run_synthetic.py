"""Run a fully synthetic freeze/score path inside a temporary directory."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
MODULE = "evaluation.memory_experiments.controlled"


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def run(*args):
    subprocess.run([sys.executable, "-m", MODULE, *map(str, args)], cwd=ROOT, check=True)


def main():
    with tempfile.TemporaryDirectory(prefix="researchatlas-controlled-") as temp:
        root = Path(temp)
        histories = root / "histories.jsonl"
        queries = root / "queries.jsonl"
        labels = root / "labels.jsonl"
        frozen = root / "contexts"
        scored = root / "retrieval-diagnostics"
        write_jsonl(
            histories,
            [
                {
                    "cohort": "synthetic-development",
                    "scope_id": "synthetic-case-001",
                    "history_id": "synthetic-history-001",
                    "evidence": [
                        {
                            "source_id": "turn-001",
                            "order": 0,
                            "role": "user",
                            "text": "For public functions, use snake_case names and start with ra_.",
                        },
                        {
                            "source_id": "turn-002",
                            "order": 1,
                            "role": "assistant",
                            "text": "The marker is café 🛰️ and the citation budget counts UTF-8 bytes.",
                        },
                        {
                            "source_id": "turn-003",
                            "order": 2,
                            "role": "user",
                            "text": "Always prefix each exported function with ra_ and avoid class wrappers.",
                        },
                    ],
                }
            ],
        )
        write_jsonl(
            queries,
            [
                {
                    "cohort": "synthetic-development",
                    "scope_id": "synthetic-case-001",
                    "history_id": "synthetic-history-001",
                    "question_id": "synthetic-question-001",
                    "query": "Which naming rule applies to public functions?",
                }
            ],
        )
        run("freeze", "--histories", histories, "--queries", queries, "--out", frozen, "--budget", "240")

        # Scoring labels are written only after the label-blind context run exists.
        label_rows = [
            {
                "scope_id": "synthetic-case-001",
                "history_id": "synthetic-history-001",
                "question_id": "synthetic-question-001",
                "scorable": True,
                "expected_source_ids": ["turn-001", "turn-003"],
                "diagnostic": "synthetic annotated rule turns",
            }
        ]
        frozen_contexts = [
            json.loads(line)
            for line in (frozen / "contexts.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        for label in label_rows:
            matching = next(
                row
                for row in frozen_contexts
                if row["scope_id"] == label["scope_id"]
                and row["history_id"] == label["history_id"]
                and row["question_id"] == label["question_id"]
            )
            label["history_sha256"] = matching["history_sha256"]
            label["query_sha256"] = matching["query_sha256"]
        write_jsonl(labels, label_rows)
        run("validate", frozen)
        run("score", frozen, labels, "--out", scored)
        report = json.loads((scored / "retrieval-report.json").read_text(encoding="utf-8"))
        print(json.dumps(report["paired_comparisons"], indent=2))


if __name__ == "__main__":
    main()

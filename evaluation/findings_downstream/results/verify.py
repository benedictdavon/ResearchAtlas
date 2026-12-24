"""Score the published answers again and rebuild the tables. Needs no model, account, sandbox or built project.

python -B -m evaluation.findings_downstream.results.verify
"""

import json
from pathlib import Path

from .. import report, runner, scoring

HERE = Path(__file__).resolve().parent
SCORED = ("status", "correct", "supported", "joint", "claims", "review", "wrong_kinds")


def rows(name):
    return [json.loads(x) for x in (HERE / name).read_text(encoding="utf-8").splitlines()]


def rescore(row, tasks, locations):
    """The marks of one session, from its answer and commands. What the agent was shown (`seen`) is taken as recorded,
    because tool results are not published."""
    task = tasks[row["task"]]
    calls = [(tool, arguments, "") for tool, arguments in row["commands"]]
    searched = any(scoring.in_atlas(t, a) for t, a, _ in calls)
    marks = scoring.score(task, row["answer"], locations[task["project"]], searched)
    marks["cause"] = scoring.failure_cause(task, marks, row["seen"], calls, row["ended"])
    return marks


def main():
    found, tasks = rows("holdout.jsonl"), {t["id"]: t for t in runner.tasks("holdout")}
    locations = json.loads((HERE / "locations.json").read_text(encoding="utf-8"))
    for row in found:
        marks = rescore(row, tasks, locations)
        for key in (*SCORED, "cause"):
            if marks[key] != row[key]:
                raise SystemExit(f"{row['slot']}: {key} is {marks[key]!r}, published {row[key]!r}")
    summary = report.summarize(found, {r["slot"]: r["arm"] for r in found}, {}, "holdout")
    if report.markdown(summary) != (HERE / "tables.md").read_text(encoding="utf-8"):
        raise SystemExit("tables.md does not follow from holdout.jsonl")
    print(f"{len(found)} sessions scored again, tables rebuilt: identical")


if __name__ == "__main__":
    main()

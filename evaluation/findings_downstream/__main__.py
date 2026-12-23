"""python -B -m evaluation.findings_downstream COMMAND

Offline: build, probe, account, freeze, keys, status, grade, review, report.
Live, only after a recorded approval: isolation, run.
"""

import argparse
import json
from pathlib import Path

from . import report, runner
from .fixtures import WORLDS


def main():
    ap = argparse.ArgumentParser(
        prog="findings_downstream", description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("build", "probe", "status"):
        sub.add_parser(name)
    for name in ("account", "isolation"):
        sub.add_parser(name).add_argument("--config-dir", required=True, type=Path)
    for name in ("freeze", "keys", "grade", "review", "report"):
        sub.add_parser(name).add_argument("--split", required=True, choices=("dev", "holdout"))
    p = sub.add_parser("run")
    p.add_argument("--split", required=True, choices=("dev", "holdout"))
    p.add_argument("--seed", required=True, type=int)
    p.add_argument("--config-dir", required=True, type=Path)
    p = sub.add_parser("approve", help="record what the user approved, in the user's words")
    p.add_argument("--stage", required=True, choices=("preflight", "holdout"))
    p.add_argument("--config-dir", required=True, type=Path)
    p.add_argument("--words", required=True)
    p.add_argument("--weekly-stop", type=float, help="stop when this share of the weekly quota is used")
    p.add_argument("--no-quota-stop", action="store_true", help="run until the account's own limit")
    a = ap.parse_args()

    if a.command == "build":
        for project in WORLDS:
            print(project, runner.home_digest(runner.build(project))[:16])
    elif a.command == "probe":
        for project in WORLDS:
            seen, bad = runner.probe(project)
            print(project, "PROBLEM " + str(bad) if bad else "isolated", json.dumps(seen) if bad else "")
    elif a.command == "status":
        print(
            json.dumps({"used": runner.Ledger(runner.WORK / "ledger.jsonl").totals(), "limits": runner.TOTAL}, indent=1)
        )
    elif a.command == "account":
        print(json.dumps(runner.account(a.config_dir), indent=1))
    elif a.command == "freeze":
        digest, parts = runner.frozen_digest(a.split)
        runner.write_json(runner.WORK / f"frozen-{a.split}.json", {"digest": digest, "parts": parts})
        print(digest)
    elif a.command == "approve":
        acct = runner.account(a.config_dir)
        if acct["problems"]:
            raise SystemExit(f"STOP: {acct}")
        entry = {"account": acct["fingerprint"], "words": a.words, "time": runner.now()}
        entry["quota_stop"] = {"seven_day": a.weekly_stop} if a.weekly_stop else {}
        if a.no_quota_stop:
            entry["quota_stop"] = dict.fromkeys(runner.QUOTA_STOP)
        if a.stage == "holdout":
            entry["digest"] = runner.frozen_digest("holdout")[0]
        runner.write_json(runner.WORK / "approvals.json", {**runner.approvals(), a.stage: entry})
        print(json.dumps(entry, indent=1))
    elif a.command == "isolation":
        problems = runner.run_isolation(a.config_dir)
        print("\n".join(problems) or "isolation holds")
        return 1 if problems else 0
    elif a.command == "run":
        print(runner.run_stage(a.split, a.seed, a.config_dir))
    elif a.command == "keys":
        path = runner.WORK / f"KEYS-{a.split}.md"
        path.write_text(report.key_sheet(a.split), encoding="utf-8", newline="\n")
        print(path)
    else:
        return after(a.command, a.split)
    return 0


def after(command, split):
    rows = runner.grade(split)
    decided = runner.WORK / "runs" / f"{split}-review.json"
    decisions = runner.read_json(decided) if decided.exists() else {}
    if command == "grade":
        print(f"{len(rows)} sessions graded; {sum(r['joint'] is None for r in rows)} need review")
    elif command == "review":  # shows no arm
        by_id = {t["id"]: t for t in runner.tasks(split)}
        for r in rows:
            if r["joint"] is None and r["slot"] not in decisions:
                rec = runner.read_json(runner.WORK / "runs" / split / f"{r['slot']}.json")
                shown = {"slot": r["slot"], "why": r["review"], "task": by_id[r["task"]], "answer": rec["answer"]}
                print(json.dumps(shown, indent=1, ensure_ascii=False))
        print(f'Write decisions to {decided}: {{"SLOT": {{"correct": true, "supported": false, "note": "..."}}}}')
    else:
        frozen = runner.read_json(runner.WORK / "runs" / split / "frozen.json")["digest"]
        if frozen != runner.frozen_digest(split)[0]:
            raise SystemExit("STOP: protocol, code, keys or homes changed after the runs started")
        arms = runner.read_json(runner.WORK / "runs" / f"{split}-arms.sealed.json")
        text = report.markdown(report.summarize(rows, arms, decisions, split))
        path = runner.WORK / f"REPORT-{split}.md"
        path.write_text(text, encoding="utf-8", newline="\n")
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

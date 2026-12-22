"""D47 observation discovery and citation audit. Public AMA pilot exports only, no reader calls."""

import argparse
import gzip
import json
import shutil
import statistics
import tempfile
import time
from collections import Counter
from pathlib import Path

from atlaslib.core import load_config
from atlaslib.retrieval import format_retrieval, retrieve
from evaluation.memory_experiments.baseline import ROOT, A, read
from evaluation.memory_experiments.observations import load_steps, requested


def public_refs(home):
    """Independently derive exact call and result lines from the exported Codex records."""
    refs = {}
    for path in sorted((home / "raw").glob("rollout-*.jsonl")):
        sid = path.stem.removeprefix("rollout-")
        for line, raw in enumerate(path.read_bytes().splitlines(), 1):
            event = json.loads(raw)
            if event.get("type") != "response_item":
                continue
            item = event["payload"]
            kind = item["type"]
            if kind in ("function_call", "function_call_output"):
                key = sid, item["call_id"], kind
                if key in refs:
                    raise ValueError("duplicate provider event")
                refs[key] = f"codex:{sid} line:{line}"
    return refs


def original_layout(report):
    """Repack the same candidates in the verbose pre-compaction layout. No change to ranking."""
    if report["omitted_results"]:
        raise ValueError("need the complete candidate list for the layout control")
    original = dict(report, matches=[])
    for item in report["matches"]:
        tool = item["tool"]
        prefix = f"{tool['source']}:{tool['session_id']} "
        method = "D43 fielded search matched the current unique D42 action/result pair in one batch scan"
        row = dict(
            item,
            evidence_status=dict(item["evidence_status"], method=method),
            match=dict(item["match"], focus=tool["match_focus"]),
            tool=dict(tool, action_ref=prefix + tool["action_ref"], result_ref=prefix + tool["result_ref"]),
        )
        original["matches"].append(row)
        original["omitted_results"] = len(report["matches"]) - len(original["matches"])
        if len(format_retrieval(original, 65_536).encode()) > 16_000:
            original["matches"].pop()
            original["omitted_results"] += 1
    return format_retrieval(original, 16_000)


def replay_layout(source, target):
    with gzip.open(source, "rt", encoding="utf8") as src, gzip.open(target, "xt", encoding="utf8") as dst:
        for line in src:
            record = json.loads(line)
            record[3] = original_layout(json.loads(record[3]))
            dst.write(json.dumps(record) + "\n")


def audit(sample=False, *, requests=None):
    totals = Counter()
    latency = []
    cases = [row["case"] for row in read(A / "manifest.json")["cases"]]
    if cases != [f"case-{i:03}" for i in range(1, 51)]:
        raise ValueError("expected the public development manifest")
    for name in cases[::5] if sample else cases:
        case = A / name
        home = ROOT / "b3/amabench" / name / "atlas-native"
        raw = home / "raw"
        index = home / "work/sessions.jsonl"
        for path in (raw, index, home / "config.toml", *raw.glob("rollout-*.jsonl")):
            if path.resolve() != path.absolute():
                raise ValueError("redirected development export")
        cfg = load_config(home / "config.toml")
        if set(cfg["sources"]) != {"codex_sessions"} or Path(cfg["sources"]["codex_sessions"]) != raw.resolve():
            raise ValueError("unexpected provider configuration")
        info = read(case / "case.json")
        steps, src = load_steps(home, info["atlas"]["native"]["ids"])
        lookup = {(sid, cid): i for i, (sid, cid, _, _) in src.items()}
        refs = public_refs(home)
        questions = info["questions"][:1] if sample else info["questions"]
        rankings = {}
        with tempfile.TemporaryDirectory(dir=ROOT.resolve()) as tmp:
            cfg["project"]["work_dir"] = Path(tmp)
            shutil.copyfile(index, Path(tmp) / index.name)
            for question in questions:
                started = time.perf_counter()
                report = retrieve(cfg, question["text"], strategies=("observations",), budget=16_000)
                rendered = format_retrieval(report, 16_000)
                size = len(rendered.encode())
                latency.append((time.perf_counter() - started) * 1000)
                if size > 16_000:
                    raise ValueError("output exceeded UTF-8 budget")
                if requests is not None:
                    record = [name, question["uuid"], "observations", rendered, "", ""]
                    requests.write(json.dumps(record) + "\n")
                order = []
                for row in report["matches"]:
                    tool = row["tool"]
                    sid, cid = tool["session_id"], tool["call_id"]
                    i = lookup[sid, cid]
                    # D43 sizes the encoded [value, extra] pair, not the unescaped tool output.
                    encoded = json.dumps([steps[i][1], None], ensure_ascii=False, separators=(",", ":")).encode()
                    if (
                        i in order
                        or tool["source"] != "codex"
                        or f"codex:{sid} {tool['action_ref']}" != refs[sid, cid, "function_call"]
                        or f"codex:{sid} {tool['result_ref']}" != refs[sid, cid, "function_call_output"]
                        or tool["result_bytes"] != len(encoded)
                        or row["citation"] != f"[tool-result:{cid}]"
                    ):
                        raise ValueError(f"incorrect source metadata in {name} at {i}")
                    order.append(i)
                rankings[question["uuid"]] = order
                totals["questions"] += 1
                totals["verified_locators"] += len(order)
                totals["response_bytes"] += size
        # Read references only after every ranking for this trajectory is fixed.
        answers = read(case / "reference.json")
        for q in questions:
            order = rankings[q["uuid"]]
            explicit = requested(q["text"]) & steps.keys()
            additional = (requested(answers[q["uuid"]]["answer"]) & steps.keys()) - explicit
            for label, targets in (("explicit", explicit), ("additional", additional)):
                if not targets:
                    continue
                totals[label + "_queries"] += 1
                totals[label + "_targets"] += len(targets)
                for k in (5, 10, None):
                    prefix = f"{label}_{k or 'budget'}"
                    hits = targets.intersection(order[:k])
                    totals[prefix + "_hits"] += len(hits)
                    totals[prefix + "_complete"] += hits == targets
    if totals["questions"] != (10 if sample else 200):
        raise ValueError("incomplete development sweep")
    return dict(totals, median_ms=statistics.median(latency), total_ms=sum(latency))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", action="store_true", help="first question of every fifth case, starting at 001")
    parser.add_argument("--requests", help="create a fresh gzip JSONL file for the offline tokens.py proxy")
    parser.add_argument("--replay-layout", nargs=2, metavar=("INPUT", "OUTPUT"), help="recreate verbose reports")
    args = parser.parse_args()
    if args.replay_layout:
        replay_layout(*args.replay_layout)
        raise SystemExit(0)
    if args.requests:
        with gzip.open(args.requests, "xt", encoding="utf8") as stream:
            result = audit(args.sample, requests=stream)
    else:
        result = audit(args.sample)
    print(json.dumps(result, indent=2))

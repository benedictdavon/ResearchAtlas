"""Measure discovery on public development exports. The snapshot lives in a scratch directory."""

import json
import shutil
import statistics
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

from atlaslib import observations as obs
from atlaslib.core import load_config
from evaluation.memory_experiments.baseline import ROOT, A, read
from evaluation.memory_experiments.observations import load_steps, requested, select


def audit():
    totals = Counter()
    samples = defaultdict(list)
    for case in sorted(A.glob("case-*")):
        info = read(case / "case.json")
        home = ROOT / "b3/amabench" / case.name / "atlas-native"
        cfg = load_config(home / "config.toml")
        raw = home.resolve() / "raw"
        if (
            raw.resolve() != raw
            or Path(cfg["sources"]["codex_sessions"]) != raw
            or cfg["sources"].get("claude_projects")
        ):
            raise ValueError("expected public development export")
        steps, src = load_steps(home, info["atlas"]["native"]["ids"])
        lookup = {(sid, cid): n for n, (sid, cid, _, _) in src.items()}
        with tempfile.TemporaryDirectory(dir=ROOT.resolve()) as tmp:
            cfg["project"]["work_dir"] = Path(tmp)
            shutil.copyfile(home / "work/sessions.jsonl", Path(tmp) / "sessions.jsonl")
            for label in ("cold", "warm"):
                started = time.perf_counter()
                result = obs.update_observations(cfg)
                samples[label + "_ms"].append((time.perf_counter() - started) * 1000)
                totals[label + "_rebuilt"] += result["rebuilt_sessions"]
                totals[label + "_reused"] += result["reused_sessions"]
            totals["stored"] += result["stored_observations"]
            totals["store_bytes"] += result["store_bytes"]
            totals["source_bytes"] += sum(p.stat().st_size for p in raw.glob("rollout-*.jsonl"))
            snapshot = Path(tmp) / obs.STORE_NAME
            before = snapshot.read_bytes()
            rankings = {}
            for q in info["questions"]:
                totals["all"] += 1
                text = q["text"]
                try:
                    obs._query_terms(text)
                except ValueError:
                    rankings[q["uuid"]] = None
                else:
                    start = time.perf_counter()
                    report = obs.search_observations(cfg, text, limit=5)
                    samples["search_ms"].append((time.perf_counter() - start) * 1000)
                    samples["response_bytes"].append(len((obs._format_report(report) + "\n").encode()))
                    rankings[q["uuid"]] = [lookup[row["session_id"], row["call_id"]] for row in report["matches"]]
            if before != snapshot.read_bytes():
                raise ValueError("unchanged sources produced different snapshots")
        # Score only after all product searches for this trajectory have finished.
        refs = read(case / "reference.json")
        for q in info["questions"]:
            text = q["text"]
            order = rankings[q["uuid"]]
            explicit = requested(text) & steps.keys()
            additional = (requested(refs[q["uuid"]]["answer"]) & steps.keys()) - explicit
            arms = {
                "recent": sorted(steps, reverse=True),
                "actions": select(steps, text, 16000, limit=0)[2],
                "clipped": select(steps, text, 16000, limit=512)[2],
                "full": select(steps, text, 16000)[2],
                "observations": order or [],
            }
            for label, want in (("", explicit), ("additional_", additional)):
                if not want:
                    continue
                totals[label + "queries"] += 1
                totals[label + "targets"] += len(want)
                totals[label + "possible_hits"] += min(len(want), 5)
                totals[label + "possible_complete"] += len(want) <= 5
                totals[label + "rejected"] += order is None
                for arm, ranked in arms.items():
                    ids = set(ranked[:5])
                    totals[label + arm + "_hits"] += len(want & ids)
                    totals[label + arm + "_complete"] += want <= ids
                product = want <= set(arms["observations"])
                baseline = want <= set(arms["actions"][:5])
                totals[label + "wins_vs_actions"] += product and not baseline
                totals[label + "losses_vs_actions"] += baseline and not product
    if not totals["queries"]:
        raise ValueError("missing development inputs")
    result = dict(totals)
    for key, values in samples.items():
        result[key] = dict(n=len(values), median=statistics.median(values), p95=sorted(values)[int(len(values) * 0.95)])
    return result


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2))

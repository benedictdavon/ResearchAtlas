"""Check known-ID retrieval against public AMA development exports, without reader calls."""

import json
import statistics
import time
from collections import Counter

from atlaslib import tool_results as tr
from atlaslib.core import load_config
from evaluation.memory_experiments.baseline import ROOT, A, read
from evaluation.memory_experiments.observations import load_steps


def audit():
    counts = Counter()
    sizes, times, workers = [], [], []
    for case in sorted(A.glob("case-*")):
        home = ROOT / "b3/amabench" / case.name / "atlas-native"
        cfg = load_config(home / "config.toml")
        expected = (home / "raw").resolve()
        if (
            cfg["sources"].get("claude_projects")
            or expected != (home.resolve() / "raw")
            or str(cfg["sources"]["codex_sessions"]).replace("\\", "/") != expected.as_posix()
        ):
            raise ValueError("expected only the public Codex export directory")
        steps, src = load_steps(home, read(case / "case.json")["atlas"]["native"]["ids"])
        counts["sessions"] += len({s[0] for s in src.values()})
        for n, (sid, cid, _, length) in sorted(src.items()):
            start = time.perf_counter()
            report = tr._retrieve_tool_result_impl(cfg, cid)
            times.append(time.perf_counter() - start)
            if (
                report["session_id"] != sid
                or report["call_id"] != cid
                or json.loads(report["action"]["input"])["cmd"] != f"step {n}: {steps[n][0]}"
                or report["result"]["value"] != steps[n][1]
            ):
                raise ValueError(f"pair mismatch in {case.name} at {n}")
            counts["exact"] += 1
            counts["empty"] += length == 0
            for field in ("observed_links", "inferred_candidates"):
                counts[field] += bool(report["causal_dependencies"][field])
            try:
                size = len((tr.format_tool_result(report, tr.MAX_OUTPUT_BUDGET) + "\n").encode())
            except tr.ToolResultError as error:
                if "raise --budget" not in str(error):
                    raise
                counts["oversize"] += 1
                continue
            sizes.append(size)
            counts["fits_default"] += size <= tr.DEFAULT_OUTPUT_BUDGET
            if n == min(src):
                start = time.perf_counter()
                if tr.retrieve_tool_result(cfg, cid) != report:
                    raise ValueError("worker mismatch")
                workers.append(time.perf_counter() - start)
        counts["trajectories"] += 1
    if not workers:
        raise ValueError("no public development controls found")
    summary = dict(counts)
    for label, values in (("bytes_returnable", sizes), ("seconds", times), ("worker_seconds", workers)):
        summary[label] = dict(
            n=len(values), median=statistics.median(values), p95=sorted(values)[int(len(values) * 0.95)]
        )
    return summary


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2))

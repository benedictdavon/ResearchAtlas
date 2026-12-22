"""Extraction cost of the prior release and the current code on one synthetic history (plan P6: incremental
extraction performance and storage overhead).

    python -m evaluation.project_memory.perf --sessions 200 --out work/project-memory/perf.json

Both source trees are copied into the same temporary folder, so neither runs from a slower file system (on WSL a
checkout under /mnt/c is much slower to import from than /tmp). The history has N Claude and N Codex sessions in the
project, a tenth of them carrying a T3 handoff, plus N/2 unrelated sessions that mention the project only in tool
output. For each release: a cold `extract`, a warm one with nothing changed, an incremental one after 5% of the
transcripts grew, and `paths`. Medians of --repeat runs. No model, network or user data is involved.
"""

import argparse
import json
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .harness import REPO, _jsonl, export_prior, write_home
from .scenarios import Case, codex_uid, filler, t3_inline, uid


def world(root, n, rng):
    research = root / "research"
    (research / "lab-a").mkdir(parents=True)
    cwd = str(research / "lab-a")
    other = str(root / "elsewhere")
    paths = []
    for i in range(n):
        sid = uid(rng)
        text = f"Session {i}: check {cwd}/runs/{i}/metrics.csv. " + filler(rng, 1500)
        if i % 10 == 0:
            text = t3_inline([("user", filler(rng, 4000)), ("assistant", filler(rng, 4000))], text)
        recs = [
            {
                "type": "user",
                "timestamp": "2026-12-01T10:00:00.000Z",
                "cwd": cwd,
                "origin": {"kind": "human"},
                "message": {"role": "user", "content": text},
            },
            {
                "type": "assistant",
                "timestamp": "2026-12-01T10:01:00.000Z",
                "cwd": cwd,
                "apiBlockIndex": 0,
                "message": {
                    "id": "m1",
                    "role": "assistant",
                    "stop_reason": "end_turn",
                    "content": [{"type": "text", "text": filler(rng, 3000)}],
                },
            },
        ]
        p = root / "agents/claude/projects/p" / f"{sid}.jsonl"
        _jsonl(p, recs)
        paths.append(p)
        cid = codex_uid(rng)
        recs = [
            {
                "timestamp": "2026-12-01T11:00:00.000Z",
                "type": "session_meta",
                "payload": {"id": cid, "cwd": cwd, "cli_version": "0.161.0", "source": "cli"},
            },
            {
                "timestamp": "2026-12-01T11:00:00.000Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": filler(rng, 1200)}],
                },
            },
            {
                "timestamp": "2026-12-01T11:01:00.000Z",
                "type": "response_item",
                "payload": {
                    "type": "function_call_output",
                    "call_id": "c",
                    "output": f"{cwd}/data/{i}.npy\n" + filler(rng, 2000),
                },
            },
        ]
        p = root / f"agents/codex/sessions/2026/12/01/rollout-2026-12-01T11-00-00-{cid}.jsonl"
        _jsonl(p, recs)
        paths.append(p)
    for _ in range(n // 2):
        recs = [
            {
                "type": "user",
                "timestamp": "2026-12-01T12:00:00.000Z",
                "cwd": other,
                "origin": {"kind": "human"},
                "message": {"role": "user", "content": filler(rng, 800)},
            },
            {
                "type": "user",
                "timestamp": "2026-12-01T12:00:00.000Z",
                "cwd": other,
                "message": {
                    "role": "user",
                    "content": [{"type": "tool_result", "tool_use_id": "t", "content": f"{cwd}/README.md"}],
                },
            },
        ]
        _jsonl(root / "agents/claude/projects/q" / f"{uid(rng)}.jsonl", recs)
    return research, paths


def run(src, cfg, *argv):
    t0 = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, "-B", str(src / "atlas.py"), "--config", str(cfg), *argv],
        capture_output=True,
        cwd=src,
        timeout=600,
    )
    if proc.returncode:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace")[-500:])
    return time.perf_counter() - t0


def bench(n, repeat):
    import random

    out = {}
    with tempfile.TemporaryDirectory(prefix="pm-perf-") as td:
        td = Path(td)
        trees = {"prior": export_prior(td / "prior"), "current": td / "current"}
        shutil.copytree(REPO / "atlaslib", trees["current"] / "atlaslib", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(REPO / "atlas.py", trees["current"] / "atlas.py")
        shutil.copy(REPO / "pyproject.toml", trees["current"] / "pyproject.toml")
        for label, src in trees.items():
            samples = {"cold": [], "warm": [], "incremental": [], "paths": []}
            for r in range(repeat):
                root = td / f"w-{label}-{r}"
                research, paths = world(root, n, random.Random(7))
                case = Case("perf", "perf", "lab-a", [], knowledge={"INDEX.md": "# lab-a\n"})
                cfg = write_home(root, root / "home", case, research, False)
                samples["cold"].append(run(src, cfg, "extract"))
                samples["warm"].append(run(src, cfg, "extract"))
                for p in paths[: max(1, len(paths) // 20)]:
                    with open(p, "a", encoding="utf-8") as fh:
                        fh.write(
                            json.dumps({"type": "system", "subtype": "noop", "timestamp": "2026-12-01T13:00:00Z"})
                            + "\n"
                        )
                samples["incremental"].append(run(src, cfg, "extract"))
                samples["paths"].append(run(src, cfg, "paths"))
                work = root / "home" / "work"
                index = [json.loads(x) for x in (work / "sessions.jsonl").read_text(encoding="utf-8").splitlines()]
                info = {
                    "work_bytes": sum(p.stat().st_size for p in work.rglob("*") if p.is_file()),
                    "selected": len(index),
                    "condensed_bytes": sum(p.stat().st_size for p in (work / "sessions").glob("*.md")),
                }
            out[label] = {k: round(statistics.median(v), 3) for k, v in samples.items()} | info
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sessions", type=int, default=200)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    res = {"platform": platform.platform(), "python": platform.python_version(), "sessions_per_provider": args.sessions}
    res["results"] = bench(args.sessions, args.repeat)
    text = json.dumps(res, indent=1)
    print(text)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

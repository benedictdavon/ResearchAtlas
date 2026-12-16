"""Paired offline comparison with 76061b0. Run with python -m evaluation.project_memory.compare.

Token counting uses the optional evaluation-only tiktoken package and its cached public vocabularies.
Each policy sees the same world at the same path. No provider, network inference or private sessions.
"""

import argparse
import json
import shutil
import tempfile
from pathlib import Path

from .harness import (
    REPO,
    build_world,
    cli,
    export_prior,
    fixture_revision,
    grep,
    open_top_section,
    score,
    startup,
    thread_text,
)
from .scenarios import cases


def checked(src, cfg, *argv):
    text, _, rc = cli(src, cfg, *argv)
    if rc:
        raise RuntimeError(f"{argv[0]} failed ({rc}): {text[-300:]}")
    return text


def contexts(case, research, cfg, src, compact=False):
    checked(src, cfg, "extract")
    checked(src, cfg, "paths")
    pages = startup(case, cfg, True)
    if case.scenario == "12":
        return {"compact": pages} if compact else {"snippets": pages, "full": pages, "simple": pages}
    native = [("thread", thread_text(case, research)), ("grep", grep(case, research))]
    query = list(case.query)
    find = checked(src, cfg, "find", *(["--open"] if compact else []), *query)
    base = native + pages + [("find", find)]
    state = [("state_cmd", checked(src, cfg, "state", *(["--brief"] if compact else [])))] if case.state else []
    if compact:
        return {"compact": base + state}
    section = open_top_section(find, cfg)
    optional = [("current", checked(src, cfg, "find", "--current", *query))]
    if find.startswith("No match"):
        optional.append(("ranked", checked(src, cfg, "find", "--ranked", *query)))
    return {
        "snippets": base + optional + state,
        "full": base + section + optional + state,
        "simple": base + section + state,
    }


def compare(prior, split, encodings):
    rows = []
    for case in cases(split):
        with tempfile.TemporaryDirectory(prefix="atlas-pair-") as folder:
            research, homes = build_world(case, Path(folder))
            cfg = homes["new_state"]
            variants = contexts(case, research, cfg, prior)
            # This directory belongs to this synthetic case only. Reuse the exact paths for both releases.
            shutil.rmtree(cfg.parent / "work")
            variants.update(contexts(case, research, cfg, REPO, True))
            for name, blocks in variants.items():
                result = score(case, blocks)
                text = "\n".join(value for _, value in blocks)
                tokens = {k: len(enc.encode_ordinary(text)) for k, enc in encodings.items()}
                rows.append({"scenario": case.scenario, "policy": name, **result, "tokens": tokens})
    totals = {}
    for policy in dict.fromkeys(row["policy"] for row in rows):
        group = [r for r in rows if r["policy"] == policy]
        totals[policy] = {
            "passed": sum(r["pass"] for r in group),
            "cases": len(group),
            "failed": [r["scenario"] for r in group if not r["pass"]],
            "blockers": sum(bool(r["blockers"]) for r in group),
            "tokens": {k: sum(r["tokens"][k] for r in group) for k in encodings},
        }
    return {"fixture": fixture_revision(), "split": split, "summary": totals, "rows": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", default="76061b0")
    parser.add_argument("--split", choices=("dev", "holdout"), default="holdout")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--tokens", action="store_true", help="use optional tiktoken with cached vocabularies")
    args = parser.parse_args()
    encodings = {}
    if args.tokens:
        import tiktoken

        encodings = {k: tiktoken.get_encoding(k) for k in ("o200k_base", "cl100k_base")}
    with tempfile.TemporaryDirectory() as folder:
        prior = export_prior(Path(folder), args.baseline)
        results = compare(prior, args.split, encodings)
    results["baseline"] = args.baseline
    if args.tokens:
        results["tiktoken"] = tiktoken.__version__
    args.out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results["summary"], indent=2))


if __name__ == "__main__":
    main()

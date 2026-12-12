"""Run the offline project-memory comparison.

    python -m evaluation.project_memory --split dev --out work/project-memory/dev.json
    python -m evaluation.project_memory --split holdout --out work/project-memory/holdout.json

The prior release is exported from Git (needs the full history). Results go to --out (default under work/, which is
gitignored); nothing is written to the repository or to any real atlas.
"""

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

from .harness import ARMS, REPO, environment, export_prior, run_case, summarize
from .scenarios import cases


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--split", choices=("dev", "holdout"), required=True)
    ap.add_argument("--out", help="result JSON (default work/project-memory/<split>.json)")
    ap.add_argument("--contexts", help="also write every assembled context to this JSON file (for inspection)")
    ap.add_argument("--only", nargs="*", help="scenario numbers to run, e.g. 01 06")
    ap.add_argument(
        "--reader",
        choices=("snippets", "open-section"),
        default="snippets",
        help="snippets: arms read only command output; open-section: arms with an atlas also open the top section",
    )
    args = ap.parse_args(argv)
    out = Path(args.out) if args.out else REPO / "work" / "project-memory" / f"{args.split}-{args.reader}.json"
    t0 = time.time()
    rows, perf, kept = [], {}, {} if args.contexts else None
    with tempfile.TemporaryDirectory(prefix="pm-prior-") as td:
        prior = export_prior(Path(td))
        for case in cases(args.split):
            if args.only and case.scenario not in args.only:
                continue
            r, p = run_case(case, prior, kept, args.reader)
            rows += r
            perf[f"{case.scenario}-{case.split}"] = p
            passed = " ".join(f"{x['arm']}={'P' if x['pass'] else '-'}" for x in r)
            print(f"{case.scenario} {case.title[:46]:46s} {passed}", flush=True)
    summary = summarize(rows)
    result = {
        "split": args.split,
        "reader": args.reader,
        "environment": environment(),
        "summary": summary,
        "rows": rows,
        "perf": perf,
    }
    result["wall_s"] = round(time.time() - t0, 1)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1, sort_keys=True), encoding="utf-8")
    if args.contexts:
        Path(args.contexts).write_text(json.dumps(kept, indent=1, ensure_ascii=False), encoding="utf-8")
    cols = ("pass", "facts", "cites", "block", "stale", "leak", "chars", "sec")
    print("\narm  " + " ".join(f"{c:>7s}" for c in cols))
    for arm in ARMS:
        s = summary[arm]
        values = (
            f"{s['pass']}/{s['cases']}",
            f"{s['fact_recall_mean'] or 0:.2f}",
            f"{s['citation_coverage_mean'] or 0:.2f}",
            s["blockers"],
            s["stale_as_current"],
            s["contaminated_cases"],
            s["context_chars_median"],
            f"{s['retrieval_s_median']:.3f}",
        )
        print(f"{arm:4s} " + " ".join(f"{v!s:>7s}" for v in values))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

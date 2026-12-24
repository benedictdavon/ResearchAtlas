"""P0 control: representative legacy CLI output, frozen before the project-memory changes.

The golden file `tests/golden/legacy_cli.txt` was written by this module (`python -B tests/test_legacy_snapshots.py
--write`) against commit 488ee3d, before any project-memory change. Default `find`, `find --ranked`,
`find --per-session 2`, a no-match query, a ranked coverage warning and an unchanged review ledger must keep
producing exactly that output. Only the temporary root and the host path separator inside file labels are
normalised; line numbers, ordering, warnings, content and return codes are compared as they are.
"""

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_atlas import TempAtlasCase, dump_jsonl, make_config  # noqa: E402

from atlaslib.cli import main  # noqa: E402
from atlaslib.core import work_paths  # noqa: E402

GOLDEN = Path(__file__).resolve().parent / "golden" / "legacy_cli.txt"

DECISIONS = (
    "# Protocol\n## Validation split\nCurrent: use split B since 2026-12-11.\n"
    + "".join(f"Superseded: use split {s} for benchmark validation.\n" for s in "ACD")
    + "\n## Seed policy\n- **Current:** seed 937 for every validation run. [file:config/eval.toml]\n"
    + "- **Superseded:** seed 1 (2026-11-02). [claude:8d2f4c1a 2026-11-02]\n"
)
DATASETS = (
    "# Datasets\n\n## Field recordings\n- **Current:** `/mnt/data/demo_project/raw/v2/` ✓ 2026-12-01\n"
    "- **Superseded:** `/mnt/data/demo_project/raw/v1/` ✗ 2026-11-20, replaced by v2.\n"
    "```text\n# not a heading: validation split notes\n```\n"
)
SESSION_A = (
    "# codex:01a1619b-8270 — Validation split check\n- kind: root\n\n"
    "### 2026-12-10 10:00 USER\nWhich validation split do we use for the benchmark?\n\n"
    "### 2026-12-10 10:01 AGENT (final)\nThe validation split is B; split A was retired.\n\n"
    "### 2026-12-10 10:02 USER\nRerun the benchmark on split B with seed 937.\n"
)
SESSION_B = (
    "# claude:8d2f4c1a — Seed policy\n- kind: root\n\n"
    "### 2026-11-02 09:00 USER\nUse seed 1 for the validation split for now.\n"
)
PATHS = [
    {"path": "/mnt/data/demo_project/raw/v2", "status": "exists", "n_sessions": 3},
    {"path": "/mnt/data/demo_project/raw/v1", "status": "missing", "n_sessions": 5},
    {"path": "/mnt/data/demo_project/splits/validation_b.json", "status": "exists", "n_sessions": 1},
]

QUERIES = [
    ("default", ["benchmark", "validation", "split"]),
    ("default-two-groups", ["validation"]),
    ("ranked", ["--ranked", "benchmark", "validation", "split"]),
    ("ranked-absent-word", ["--ranked", "april", "validation"]),
    ("per-session-2", ["--per-session", "2", "split"]),
    ("limit-1", ["--limit", "1", "split"]),
    ("no-match", ["0230", "rowing"]),
]


def build(case):
    # There is no session index before the ledger block, so no exclusion rule may be active (D61).
    case.cfg, case.cfg_path = make_config(case.tmp, exclude_cwd=())
    kdir = case.cfg["project"]["knowledge_dir"]
    kdir.mkdir(parents=True, exist_ok=True)
    # Fixtures are written with LF on every host so byte counts and digests match the golden file.
    (kdir / "decisions.md").write_text(DECISIONS, encoding="utf-8", newline="\n")
    (kdir / "datasets.md").write_text(DATASETS, encoding="utf-8", newline="\n")
    wp = work_paths(case.cfg)
    wp["sessions_dir"].mkdir(parents=True, exist_ok=True)
    (wp["sessions_dir"] / "codex_01a1619b-8270.md").write_text(SESSION_A, encoding="utf-8", newline="\n")
    (wp["sessions_dir"] / "claude_8d2f4c1a.md").write_text(SESSION_B, encoding="utf-8", newline="\n")
    dump_jsonl(wp["paths"], PATHS)


def run(case, *argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        rc = main(["--config", str(case.cfg_path), *argv])
    text = out.getvalue().replace(str(case.tmp), "<TMP>")
    if os.sep != "/":  # relative file labels use the host separator; the content does not
        text = text.replace("knowledge" + os.sep, "knowledge/").replace(
            "work" + os.sep + "sessions" + os.sep, "work/sessions/"
        )
    return rc, text


def ledger_block(case):
    """Mark the session twice: the second call must leave the ledger byte-identical."""
    wp = work_paths(case.cfg)
    dump_jsonl(
        wp["sessions_index"],
        [
            {
                "source": "codex",
                "id": "01a1619b-8270-7000-8000-000000000001",
                "short_id": "01a1619b-8270",
                "kind": "root",
                "condensed_path": "work/sessions/codex_01a1619b-8270.md",
            }
        ],
    )
    ledger = case.cfg["project"]["review_ledger"]
    rc1, out1 = run(case, "mark-reviewed", "codex:01a1619b", "--note", "baseline")
    first = ledger.read_bytes()
    rc2, out2 = run(case, "mark-reviewed", "codex:01a1619b")
    row = json.loads(first)
    row["reviewed"] = "<DATE>"
    return (
        f"rc={rc1}\n{out1}rc={rc2}\n{out2}unchanged={first == ledger.read_bytes()}\n"
        + json.dumps(row, sort_keys=True)
        + "\n"
    )


def render(case):
    build(case)
    blocks = []
    for name, argv in QUERIES:
        rc, text = run(case, "find", *argv)
        blocks.append(f"=== find {name}: {' '.join(argv)}\nrc={rc}\n{text}")
    blocks.append("=== ledger: mark-reviewed twice\n" + ledger_block(case))
    return "".join(blocks)


class LegacySnapshotTests(TempAtlasCase):
    def test_legacy_find_and_ledger_output_unchanged(self):
        expected = GOLDEN.read_text(encoding="utf-8")
        self.assertEqual(render(self), expected)


if __name__ == "__main__" and "--write" in sys.argv:
    c = TempAtlasCase()
    c.setUp()
    try:
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(render(c), encoding="utf-8", newline="\n")
        print(f"wrote {GOLDEN}")
    finally:
        c.doCleanups()
elif __name__ == "__main__":
    unittest.main()

"""P2: `find --current` separates the declared current decision from history (D34).

Ordinary `find`, `--ranked` and `--per-session` stay as they were; tests/test_legacy_snapshots.py pins them.
"""

import contextlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_atlas import TempAtlasCase, make_config  # noqa: E402

from atlaslib.cli import main  # noqa: E402
from atlaslib.find import classify_status, find_current  # noqa: E402

R1 = "# Protocol\n## Validation split\nCurrent: use split B since 2026-12-11.\n" + "".join(
    f"Superseded: use split {s} for benchmark validation.\n" for s in "ACD"
)
P21 = (
    "# Decisions\n\n## Benchmark validation split\n"
    "- **Current:** Use split B with seed 937. Verified 2026-12-11. [file:config/eval.toml]\n"
    "- **Superseded:** Split A was replaced by B on 2026-12-11. [file:reports/change.md]\n"
    "- **Rejected:** Split C overlaps the evaluation set. [file:reports/leakage.md]\n"
)


class CurrentCase(TempAtlasCase):
    def write_knowledge(self, name, text, cfg=None):
        kdir = (cfg or self.cfg)["project"]["knowledge_dir"]
        kdir.mkdir(parents=True, exist_ok=True)
        (kdir / name).write_text(text, encoding="utf-8", newline="\n")

    def run_find(self, *argv, cfg_path=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main(["--config", str(cfg_path or self.cfg_path), "find", *argv])
        return rc, out.getvalue(), err.getvalue()

    def answers(self, out):
        """Lines of the exact-answer group only."""
        if "== current:" not in out:
            return ""
        block = out.split("== current:", 1)[1]
        return block.split("\n==", 1)[0]


class ClassifierTests(unittest.TestCase):
    def test_supported_label_forms(self):
        cases = {
            "Current: use B": ("current", "use B"),
            "- **Current:** use B": ("current", "use B"),
            "* **current**: use B": ("current", "use B"),
            "  + __Superseded:__ A": ("superseded", "A"),
            "1. Rejected: C": ("rejected", "C"),
            "- PROPOSED: D": ("proposed", "D"),
            "- **Uncertain:** E": ("uncertain", "E"),
            "- **Current:** 試驗 B": ("current", "試驗 B"),
        }
        for line, want in cases.items():
            self.assertEqual(classify_status(line), want, line)

    def test_prose_and_other_fields_are_not_labels(self):
        for line in (
            "The current split is B.",
            "Current decision: decisions.md#x",
            "- currently: B",
            "## Current: heading",
            "- - Current: two list markers",
            "> Current: quoted",
            "Currents: B",
            "",
        ):
            self.assertIsNone(classify_status(line), line)


class FindCurrentTests(CurrentCase):
    def test_current_exact_beats_three_old_rows(self):
        self.write_knowledge(
            "decisions.md",
            P21
            + "".join(
                f"- **Superseded:** benchmark validation split {s} for the benchmark validation split run.\n"
                for s in "XYZ"
            ),
        )
        rc, out, _ = self.run_find("--current", "benchmark", "validation", "split")
        self.assertEqual(rc, 0)
        answers = self.answers(out)
        self.assertIn("decisions.md:4", answers)
        self.assertIn("Use split B with seed 937", answers)
        for old in ("Split A", "split X", "split Y", "split Z", "Split C"):
            self.assertNotIn(old, answers)
        self.assertIn("citation present, not checked", answers)

    def test_current_historical_only_match(self):
        self.write_knowledge("decisions.md", R1)
        rc, out, _ = self.run_find("--current", "benchmark", "validation", "split")
        self.assertEqual(rc, 0)
        self.assertEqual(self.answers(out), "")
        self.assertIn("partial — verify section", out)
        self.assertIn("decisions.md:3", out)
        self.assertIn("use split B since 2026-12-11", out)
        self.assertIn("unverified: no citation", out)
        self.assertIn("does not contain: benchmark", out)
        self.assertIn("No declared current entry matches every word", out)

    def test_current_conflict(self):
        self.write_knowledge(
            "decisions.md",
            "## Validation split\n- **Current:** split B. Verified 2026-12-11. [file:a.toml]\n"
            "- **Current:** split E. Verified 2026-12-12, newer. [file:b.toml]\n",
        )
        rc, out, _ = self.run_find("--current", "validation", "split")
        self.assertEqual(rc, 0)
        self.assertEqual(self.answers(out), "")
        self.assertIn("conflict", out)
        self.assertIn("decisions.md:2", out)
        self.assertIn("decisions.md:3", out)

    def test_current_unlabelled_and_fenced(self):
        self.write_knowledge(
            "decisions.md",
            "## Validation split\nThe current validation split is X.\n"
            "```markdown\n- **Current:** validation split Y [file:x]\n```\n"
            "~~~\nCurrent: validation split Z\n~~~\n"
            "- **Proposed:** validation split P [file:p]\n"
            "- **Rejected:** validation split R [file:r]\n"
            "- **Uncertain:** validation split U [file:u]\n",
        )
        rc, out, _ = self.run_find("--current", "validation", "split")
        self.assertEqual(rc, 0)
        self.assertEqual(self.answers(out), "")
        self.assertIn("no declared current entry", out)
        for line in ("split Y", "split Z"):
            self.assertNotIn(line, out)

    def test_current_old_identifier(self):
        self.write_knowledge(
            "datasets.md",
            "## Field recordings\n- **Current:** recordings-v2 at `/mnt/data/v2` ✓ 2026-12-01. [file:manifest.json]\n"
            "- **Superseded:** recordings-v1 at `/mnt/data/v1`, retired 2026-11-20. [file:retire.md]\n",
        )
        rc, out, _ = self.run_find("--current", "recordings-v1")
        self.assertEqual(rc, 0)
        self.assertEqual(self.answers(out), "")
        self.assertIn("does not contain: recordings-v1", out)
        self.assertIn(":3 superseded", out)
        self.assertNotRegex(out, r"recordings-v2[^\n]*recordings-v1")

    def test_current_project_isolation(self):
        other_cfg, other_path = make_config(self.tmp / "other")
        self.write_knowledge("decisions.md", "## Seed\n- **Current:** seed 937. [file:a.toml]\n")
        self.write_knowledge("decisions.md", "## Seed\n- **Current:** seed 1234. [file:b.toml]\n", cfg=other_cfg)
        _, out, _ = self.run_find("--current", "seed")
        _, other, _ = self.run_find("--current", "seed", cfg_path=other_path)
        self.assertIn("seed 937", out)
        self.assertNotIn("1234", out)
        self.assertIn("seed 1234", other)
        self.assertNotIn("937", other)

    def test_current_skips_sessions_paths_and_handovers(self):
        self.write_knowledge("decisions.md", "## Seed\n- **Current:** seed 937. [file:a.toml]\n")
        sdir = self.cfg["project"]["work_dir"] / "sessions"
        sdir.mkdir(parents=True)
        (sdir / "codex_x.md").write_text("### 2026-12-10 10:00 USER\nCurrent: seed 5\n", encoding="utf-8")
        (self.cfg["project"]["knowledge_dir"] / "handovers").mkdir()
        (self.cfg["project"]["knowledge_dir"] / "handovers" / "t-1.md").write_text(
            "## Seed\n- **Current:** seed 6\n", encoding="utf-8"
        )
        _, out, _ = self.run_find("--current", "seed")
        self.assertNotIn("seed 5", out)
        self.assertNotIn("seed 6", out)
        self.assertNotIn("== sessions", out)

    def test_current_source_and_limit(self):
        long = "x" * 400
        self.write_knowledge(
            "decisions.md",
            "".join(f"## Seed {i}\n- **Current:** {long} seed {i}{'' if i else ' [file:s.toml]'}\n" for i in range(3)),
        )
        rc, out, _ = self.run_find("--current", "--limit", "1", "seed")
        self.assertEqual(rc, 0)
        self.assertIn("(2 more; raise --limit)", out)
        self.assertIn("decisions.md:2", out)
        self.assertIn("citation present, not checked", out)  # status kept outside the 200-char snippet window
        _, out2, _ = self.run_find("--current", "--limit", "5", "seed")
        self.assertIn("unverified: no citation", out2)
        before = sorted(p.relative_to(self.tmp) for p in self.tmp.rglob("*"))
        self.assertEqual(self.run_find("--current", "--limit", "5", "seed")[1], out2)
        self.assertEqual(sorted(p.relative_to(self.tmp) for p in self.tmp.rglob("*")), before)
        for argv in (["--ranked"], ["--per-session", "2"], ["--limit", "0"]):
            rc, _, err = self.run_find("--current", *argv, "seed")
            self.assertEqual(rc, 2, argv)
            self.assertIn("error:", err)
        self.assertEqual(self.run_find("--current", "--per-session", "1", "seed")[0], 0)

    def test_current_empty_knowledge_dir_and_no_match(self):
        rc, out, _ = self.run_find("--current", "seed")
        self.assertEqual(rc, 0)
        self.assertIn("No declared current entry matches every word", out)
        self.assertIn("researchatlas find seed", out)

    def test_same_decision_declared_in_two_files_lists_both(self):
        self.write_knowledge("decisions.md", "## Seed\n- **Current:** seed 937. [file:a.toml]\n")
        self.write_knowledge("experiments.md", "## Seed\n- **Current:** seed 938. [file:b.toml]\n")
        _, out, _ = self.run_find("--current", "seed")
        answers = self.answers(out)
        self.assertIn("decisions.md:2", answers)
        self.assertIn("experiments.md:2", answers)
        self.assertIn("2 sections declare a current entry", out)

    def test_wrapped_current_entry_keeps_its_citation(self):
        self.write_knowledge(
            "decisions.md",
            "## Evaluation split\n- **Current:** leave-one-site-out folds.\n  [copilot:c41e9b07 2026-03-15]\n"
            "- **Superseded:** random split.\n",
        )
        _, out, _ = self.run_find("--current", "evaluation", "split")
        self.assertIn("citation present, not checked", self.answers(out))

    def test_find_current_function_shape(self):
        self.write_knowledge("decisions.md", R1)
        res = find_current(self.cfg["project"]["knowledge_dir"], ["validation", "split"], self.tmp)
        self.assertEqual([h["line"] for h in res["exact"]], [3])
        self.assertEqual(res["conflicts"], [])


if __name__ == "__main__":
    unittest.main()

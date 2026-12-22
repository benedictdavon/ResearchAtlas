"""Checks of the offline project-memory harness itself: split separation, key isolation and the scorer.

python -B -m unittest evaluation.project_memory.test_project_memory
"""

import json
import tempfile
import unittest
from pathlib import Path

from .harness import BUDGET, build_world, current_marked, export_prior, has, run_case, score, session_files
from .scenarios import cases


def key_values(case):
    out = []
    for name, value in case.key.items():
        if name == "citations":
            continue
        out += value if isinstance(value, list) else [value]
    return [str(v) for v in out]


class SplitTests(unittest.TestCase):
    def test_twelve_scenarios_per_split_and_deterministic(self):
        dev, hold = cases("dev"), cases("holdout")
        self.assertEqual([c.scenario for c in dev], [f"{i:02d}" for i in range(1, 13)])
        self.assertEqual([c.scenario for c in hold], [c.scenario for c in dev])
        self.assertEqual([c.key for c in cases("dev")], [c.key for c in dev])

    def test_holdout_changes_values_ids_and_dates(self):
        for d, h in zip(cases("dev"), cases("holdout"), strict=True):
            if d.key:
                self.assertNotEqual(d.key, h.key, d.scenario)
            self.assertNotEqual([s.sid for s in d.sessions], [s.sid for s in h.sessions], d.scenario)

    def test_queries_never_contain_an_expected_value(self):
        for case in cases("dev") + cases("holdout"):
            query = " ".join(case.query).lower()
            for value in key_values(case):
                self.assertNotIn(value.lower(), query, (case.scenario, case.split))


class IsolationTests(unittest.TestCase):
    def test_the_answer_key_is_never_written_into_a_world(self):
        sentinel = "ANSWER-KEY-SENTINEL-7f3b"
        for case in cases("dev"):
            case.key = {"facts": [sentinel], "current": sentinel, "forbidden": [sentinel]}
            with tempfile.TemporaryDirectory() as td:
                build_world(case, Path(td))
                for p in Path(td).rglob("*"):
                    if p.is_file():
                        self.assertNotIn(sentinel, p.read_text(encoding="utf-8", errors="replace"), p)

    def test_projects_and_homes_are_separate_folders(self):
        case = cases("dev")[10]  # two projects with similar files
        with tempfile.TemporaryDirectory() as td:
            research, homes = build_world(case, Path(td))
            cfg = homes["new_state"].read_text(encoding="utf-8")
            self.assertIn("lab-a", cfg)
            self.assertNotIn("lab-b", cfg)
            self.assertTrue((research / "lab-b/configs/eval.toml").is_file())


class ScorerTests(unittest.TestCase):
    def test_token_boundaries(self):
        self.assertTrue(has("use split B now", "split B"))
        self.assertFalse(has("use split Bx now", "split B"))
        self.assertTrue(has("macro-F1 0.81.", "0.81"))
        self.assertFalse(has("macro-F1 0.812", "0.81"))

    def test_current_marking_follows_announcing_lines(self):
        lines = ["  d.md:3  Split  [current; citation present, not checked]", "      use split B", "other line"]
        self.assertEqual(current_marked(lines), {0, 1})
        lines = ["      current entry d.md:3  [unverified: no citation]", "          use split B", "x"]
        self.assertEqual(current_marked(lines), {0, 1})

    def make(self, checks, key):
        case = cases("dev")[0]
        case.checks, case.key = checks, key
        return case

    def test_superseded_value_on_a_current_line_is_a_blocker_unless_negated(self):
        case = self.make(("current",), {"current": "v3", "superseded": ["v2"]})
        bad = score(case, [("find", "- **Current:** v2 labels")])
        self.assertEqual(bad["stale_as_current"], 1)
        self.assertFalse(bad["pass"])
        good = score(case, [("find", "- **Current:** v3 labels\n- **Superseded:** v2, replaced by v3")])
        self.assertTrue(good["pass"])

    def test_duplicates_count_distinct_transcripts(self):
        found = "  work/sessions/claude_aaaa.md:3  loader v4 is the default\n"
        found += "  work/sessions/codex_bbbb.md:9  loader v4 is the default"
        blocks = [("find", found)]
        self.assertEqual(session_files(blocks, "loader v4 is the default"), 2)
        self.assertEqual(session_files([("thread", "USER: loader v4 is the default")], "loader v4 is the default"), 1)

    def test_contamination_and_startup_budget(self):
        case = self.make(("no_contamination",), {"forbidden": ["seed = 11"]})
        self.assertEqual(score(case, [("grep", "seed = 11")])["blockers"], ["cross-project leak"])
        case = self.make(("startup_budget",), {})
        self.assertTrue(score(case, [("index", "x" * BUDGET)])["pass"])
        self.assertFalse(score(case, [("index", "x" * (BUDGET + 1))])["pass"])


class SmokeTests(unittest.TestCase):
    def test_one_dev_case_end_to_end(self):
        with tempfile.TemporaryDirectory() as td:
            try:
                prior = export_prior(Path(td))
            except (OSError, RuntimeError) as exc:
                self.skipTest(f"prior release unavailable (shallow clone or no git): {exc}")
            case = cases("dev")[5]  # an old dataset file still exists
            rows, perf = run_case(case, prior)
        by_arm = {r["arm"]: r for r in rows}
        self.assertEqual(set(by_arm), {"A", "B", "C", "D1", "D2", "D"})
        self.assertTrue(by_arm["D"]["pass"], json.dumps(by_arm["D"]))
        self.assertEqual(perf["new"]["extract_rc"], 0)


if __name__ == "__main__":
    unittest.main()

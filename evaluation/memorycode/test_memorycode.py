"""Checks for the MemoryCode harness on synthetic dialogues (no dataset, no model calls)."""

import ast
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ..longmemeval.phase3 import POLICIES
from ..replay import atlas_context
from . import __main__ as mc

CONTEXT = {"mentor": "Emma", "mentee": "Oliver", "company": "LEAP"}


def functions(code):
    """A minimal stand-in for upstream get_all_objects: function names and argument names only."""
    tree = ast.parse(code)
    found = {"function": [], "function argument": [], "comment": [], "import": []}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            found["function"].append([node.name])
            found["function argument"] += [[a.arg] for a in node.args.args]
    return found


def dialogue(n):
    sessions = []
    for s in range(n):
        rule = "start function names with f_" if s == 1 else f"we talked about hiking trip {s}"
        sessions.append({"text": f"Emma: Hi Oliver. Today: {rule}.\n\nOliver: Thanks Emma, noted.\nAnother line."})
    return {"context": CONTEXT, "sessions": sessions}


class DialogueTests(unittest.TestCase):
    def test_turns_split_on_speaker_prefixes_and_keep_continuation_lines(self):
        parts = mc.turns("Emma: Hi.\nMore.\n\nOliver: Ok.\nSecond line.", CONTEXT)
        self.assertEqual(parts, [("user", "Hi.\nMore."), ("assistant", "Ok.\nSecond line.")])

    def test_sessions_are_ingested_by_the_cli_and_retrievable(self):
        with TemporaryDirectory() as work:
            home = Path(work) / "case-001" / "atlas"
            meta = mc.ingest(home, dialogue(12))
            self.assertEqual(len(meta["ids"]), 12)
            context = atlas_context(home, [["function", "names", "f_"]], POLICIES["D8"])
            self.assertIn("start function names with f_", context["context"])

    def test_task_prompt_for_full_history_is_the_upstream_wording(self):
        prompt = mc.task_prompt(CONTEXT, "F", "HISTORY", "function that merges two lists")
        self.assertEqual(
            prompt,
            "This is a thread of dialogues between you and your mentor Emma:\n HISTORY \nBased on information "
            "provided, write a function that merges two lists. Do not provide example usage. You must follow all "
            "the latest coding guidelines provided by your mentor, including any possible updates.",
        )
        self.assertIn("no record", mc.task_prompt(CONTEXT, "N", "", "x"))


class ScoringTests(unittest.TestCase):
    def test_score_is_the_mean_over_applicable_instructions(self):
        regexes = [["function", "^f_.*"], ["function argument", "^e_.*"], ["class", "^C.*"]]
        good = "```python\ndef f_merge(e_a, e_b):\n    return e_a + e_b\n```"
        half = "def f_merge(a, b):\n    return a + b"

        def objects(code):
            found = functions(code)
            found["class"] = []  # no class written: that instruction is not applicable
            return found

        self.assertEqual(mc.score_output(good, regexes, objects), (1.0, True))
        self.assertEqual(mc.score_output(half, regexes, objects), (0.5, False))
        self.assertEqual(mc.score_output("def broken(:", regexes, objects), (0.0, False))

    def test_cluster_bootstrap_resamples_dialogues(self):
        rows = [{"case": f"c{i}", "A": 0.0, "B": 1.0} for i in range(5)]
        self.assertEqual(mc.cluster_bootstrap(rows, "A", "B"), [1.0, 1.0])
        self.assertIsNone(mc.cluster_bootstrap(rows, "A", "Z"))


class SampleTests(unittest.TestCase):
    def test_sample_takes_levels_and_task_indices_only(self):
        import json

        with TemporaryDirectory() as work:
            data = Path(work) / "dataset"
            data.mkdir()
            n = 0
            for level in mc.LEVELS:
                for _ in range(mc.PER_LEVEL + 1):
                    n += 1
                    sessions = [{"history_eval_query": [], "text": "x"} for _ in range(level - 1)]
                    sessions.append({"history_eval_query": [f"task {k}" for k in range(6)], "text": "x"})
                    (data / f"dialogue_{n}.json").write_text(json.dumps({"sessions": sessions}), encoding="utf-8")
            out = Path(work) / "manifest.json"
            mc.sample(type("A", (), {"dataset": data, "out": out})())
            manifest = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(len(manifest["cases"]), len(mc.LEVELS) * mc.PER_LEVEL)
            self.assertTrue(all(len(c["tasks"]) == mc.MAX_TASKS for c in manifest["cases"]))
            self.assertTrue(all(re.fullmatch(r"case-\d{3}", c["case"]) for c in manifest["cases"]))


if __name__ == "__main__":
    unittest.main()

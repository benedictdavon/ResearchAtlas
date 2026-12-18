"""Synthetic fixtures only."""

import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from atlaslib.core import read_jsonl
from evaluation import replay
from evaluation.amabench import __main__ as ama
from evaluation.longmemeval import atlas
from evaluation.longmemeval.data import Turn
from evaluation.memorycode import __main__ as mc
from evaluation.validation import validate_sessions

from . import instructions as ins
from . import observations as obs
from . import retrieval as r
from .baseline import normalized


class TestMemory(unittest.TestCase):
    def test_public_exporters(self):
        with tempfile.TemporaryDirectory(dir=".") as temp:
            root = Path(os.path.relpath(temp))
            lme = root / "lme"
            meta = atlas.ingest(lme, [Turn("S001", 0, datetime(2025, 3, 4), "user", "Find my notes")])
            self.assertEqual(len(meta["ids"]), 1)
            home = root / "ama"
            steps = [dict(turn_idx=8, action="list", observation="count -2")]
            ids = ama.ingest(home, "inventory", steps, "native")["ids"]
            self.assertEqual(obs.load_steps(home, ids)[0], {8: ("list", "count -2")})
            rows = list(read_jsonl(home / "work/sessions.jsonl"))
            for bad in [
                [],
                rows * 2,
                [dict(rows[0], cwd=str(home.resolve() / "projectX"))],
                [dict(rows[0], raw_path="Z:/missing")],
            ]:
                with self.assertRaises(ValueError):
                    validate_sessions(home, ids, bad)
            with self.assertRaises(ValueError):
                obs.load_steps(home, {"other": 1})
            code = root / "mc"
            meta = mc.ingest(
                code,
                dict(context=dict(mentor="A", mentee="B"), sessions=[dict(text="A: Always import math.\nB: Sure.")]),
            )
            self.assertEqual(len(meta["ids"]), 1)

            def model(_system, _content):
                return dict(result="invalid", usage={}, elapsed_ms=1, cost_usd=0)

            with self.assertRaisesRegex(ValueError, "INDEX"):
                replay.curate_one(code, meta["ids"], model, "original")
            with self.assertRaisesRegex(ValueError, "changed"):
                replay.curate_one(code, meta["ids"], model, "modified")

    def test_source_order(self):
        def event(kind, key):
            return replay.item("", dict(type=kind, call_id=key, output=key))

        events = [
            event("function_call", "a"),
            event("function_call", "b"),
            event("function_call_output", "b"),
            event("function_call_output", "a"),
        ]
        self.assertEqual([v for _, v in obs.pairs(events)], ["a", "b"])
        for bad in (events[:-1], events + events[:1], events + events[-1:]):
            with self.assertRaises(ValueError):
                list(obs.pairs(bad))

    def test_steps(self):
        self.assertEqual(obs.requested("from steps 23-26 and step 8. ```step 30```"), {23, 24, 25, 26, 8})
        data = {i: ("act", "x" * 1000 + "-42") for i in range(30)}
        text, keys = obs.focus(data, "between step 24 and step 26", 600)
        self.assertTrue({24, 25, 26}.issubset(keys))
        self.assertIn("[omitted]", text)
        self.assertIn("-42", text)
        self.assertLessEqual(len(text.encode()), 600)
        self.assertEqual(obs.focus(dict(reversed(data.items())), "between step 24 and step 26", 600), (text, keys))
        for budget in range(80):
            self.assertLessEqual(len(obs.clip(chr(0x754C) * 100, budget).encode()), budget)

    def test_imports(self):
        turns = [
            ("0", "Always import math."),
            ("1", "Never import math."),
            ("2", "Always import hashlib."),
            ("3", "Always import x_not_real."),
            ("4", "```Always import os.```"),
        ]
        self.assertEqual(ins.required(turns), {"hashlib": "2"})
        code = '"Module."\nfrom __future__ import annotations\n# keep\nx=1'
        fixed = ins.apply_imports(code, ins.required(turns))
        self.assertIn("annotations\nimport hashlib\n# keep", fixed)
        self.assertEqual(ins.apply_imports(fixed, ins.required(turns)), fixed)
        self.assertFalse(ins.required([("1", "For example, always import math.")]))
        with self.assertRaises(ValueError):
            ins.apply_imports(code, {"os\npass": "2"})

    def test_time_and_order(self):
        q = dict(text="Did I finish the run two weeks ago?", date="2024/03/08 (Fri) 12:00")
        self.assertEqual(r.anchor(q), "2024-02-23")
        rows = {"S001.1": "[S001.1] ### 2024-02-23 USER\nDone.", "S002.1": "[S002.1] ### 2023-01-01 USER\nRun."}

        def run(rows):
            return dict(r.contexts(rows, q, [], [], [], 200))

        self.assertEqual(run(rows), run(dict(reversed(rows.items()))))
        self.assertEqual(run(rows)["routedTime"][1], list(rows))
        self.assertNotEqual(normalized("Step 3: -3"), normalized("Step 3: 3"))
        self.assertEqual(normalized("[codex_a:2] abc"), normalized("[codex_a:5]  abc"))

    def test_local_names(self):
        from .naming import conventions, rename

        rules = conventions(
            [
                ("a", "Start variable names with 'old_'."),
                ("b", "Start variable names with 'new_' and method names with 'do_'."),
            ]
        )
        code = "def total(number):\n    answer = number + 1  # note\n    return answer"
        fixed = rename(code, rules)
        self.assertEqual(fixed, code.replace("answer", "new_answer"))
        self.assertEqual(rename(fixed, rules), fixed)
        collision = "def total(new_answer):\n    answer=new_answer\n    return answer"
        self.assertEqual(rename(collision, rules), collision)
        self.assertFalse(
            conventions([("a", "Start variable names with 'old_'."), ("b", "Include a digit in variable names.")])
        )

    def test_frozen_context_ignores_labels(self):
        info = {"text": "When did I finish?", "date": "2025/03/08 (Sat) 12:00"}
        rows = {"S001.1": "[S001.1] ### 2025-03-01 USER\nI finished yesterday."}

        def get(answer):
            return dict(r.contexts(rows, dict(info, answer=answer), [], [], [], 100))

        self.assertEqual(get("x"), get("y"))

    def test_guarded_snapshot(self):
        from unittest.mock import patch

        from .baseline import L
        from .screen import assignments

        rows = [dict(case=str(i), D9=bool(i % 2)) for i in range(30)]
        with patch("evaluation.memory_experiments.screen.read", return_value=dict(rows=rows)):
            first = list(assignments(L))
            rows.reverse()
            self.assertEqual(first, list(assignments(L)))
        self.assertEqual(12, len(set(first)))

    def test_sentence_order_and_ledger(self):
        text, _ = ins.extracts([("0.1", "Always import math. Always import json.")], 500, "ordered")
        self.assertLess(text.index("math"), text.index("json"))
        steps = {n: ("look", "y" * 2000) for n in range(15)}
        text, ids = obs.ledger(steps, "step 7", 4000)
        self.assertLessEqual(len(text.encode()), 4000)
        self.assertIn("Step 7:\nAction: look\nObservation: " + "y" * 2000, text)
        self.assertIn(3, ids)

    def test_work_org_guard(self):
        import json
        from unittest.mock import patch

        from .baseline import sha
        from .screen import auth

        team = dict(
            loggedIn=True,
            authMethod="claude.ai",
            apiProvider="firstParty",
            subscriptionType="team",
            orgId="synthetic-team",
        )
        pin = sha(team["orgId"])[:16]
        with patch("evaluation.memory_experiments.screen.subprocess.check_output") as status:
            status.return_value = json.dumps(team)
            auth(pin)
            for override in (
                dict(subscriptionType="pro"),
                dict(orgId="other"),
                dict(orgId=None),
                dict(loggedIn=False),
                dict(apiKeySource="env"),
                dict(apiProvider="thirdParty"),
            ):
                status.return_value = json.dumps(team | override)
                with self.assertRaises(RuntimeError):
                    auth(pin)

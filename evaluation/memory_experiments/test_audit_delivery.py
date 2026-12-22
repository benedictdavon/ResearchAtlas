"""Synthetic controls for the independent evidence delivery audit."""

import unittest
from unittest.mock import patch

from evaluation.amabench.__main__ import raw_bm25, step_text

from . import audit_delivery as audit


class DeliveryAuditTests(unittest.TestCase):
    def test_cap_excludes_a_candidate_even_when_every_block_fits(self):
        steps = [{"turn_idx": i, "action": "check", "observation": "amber"} for i in range(1, 22)]
        blocks = {s["turn_idx"]: step_text(s) for s in steps}
        pairs = {s["turn_idx"]: (s["action"], s["observation"]) for s in steps}
        _, indices = raw_bm25(steps, "amber")
        intact = {steps[i]["turn_idx"] for i in indices}
        self.assertEqual(len(intact), 21)
        self.assertEqual(audit.capped_control(blocks, pairs, "amber", intact), set(range(1, 21)))
        with self.assertRaisesRegex(ValueError, "disagrees"):
            audit.capped_control(blocks, pairs, "amber", {1})

    def test_distinguishes_location_from_delivery_and_reports_whole_block_bound(self):
        d = audit.A / "synthetic"
        rows = {1: "雪" * 2000, 2: "short"}
        packed = {5000: set(), 10000: set(), 20000: {1}}
        views = {"q": ("check step 1", {1}, packed)}
        with patch.object(audit, "read", return_value={"q": {"answer": "see steps 1 and 2"}}):
            totals, _, paired = audit.score({d: (rows, views)}, {(d, "q"): ("s", {1, 2}, {1})})
        self.assertEqual(totals["explicit_5000"]["over_budget"], 1)
        self.assertEqual(totals["explicit_10000"]["packing"], 1)
        self.assertEqual(totals["explicit_20000"]["delivered"], 1)
        self.assertEqual(totals["additional_20000"]["absent_from_candidates"], 1)
        self.assertEqual(paired["union"]["losses"], 1)
        self.assertEqual(paired["union_vs_capped"]["losses"], 0)

    def test_numbers_in_source_labels_cannot_satisfy_a_rule(self):
        d = audit.M / "synthetic"
        views = dict.fromkeys(audit.CAPS, "[17.1:0] Keep the release name.")
        with patch.object(audit, "read", return_value={"history_regex": [["r", ["17"]]]}):
            totals, _, _ = audit.score({d: ([("17.1", "Keep the release name.")], views)}, {})
        self.assertEqual(totals["mentor_20000"]["selected"], 0)

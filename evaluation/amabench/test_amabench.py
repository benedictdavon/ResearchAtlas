"""Checks for the AMA-Bench harness on synthetic trajectories (no dataset, no model calls)."""

import json
import unittest
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory

from ..longmemeval.data import BUDGET, read
from ..longmemeval.phase3 import POLICIES
from . import __main__ as ama


def trajectory(n=30):
    return [
        {"turn_idx": i, "action": f"open drawer {i}", "observation": f"In drawer {i} you see a key{i} and a pen."}
        for i in range(n)
    ]


class TranscriptTests(unittest.TestCase):
    def test_native_mapping_keeps_actions_and_drops_observations_narrated_keeps_both(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            for mapping, keeps_observation in (("native", False), ("narrated", True)):
                home = root / "case-001" / f"atlas-{mapping}"
                meta = ama.ingest(home, "Find the key.", trajectory(), mapping)
                self.assertEqual(len(meta["ids"]), 2)  # 30 steps in sessions of 25
                text = "".join(p.read_text(encoding="utf-8") for p in (home / "work/sessions").glob("*.md"))
                self.assertIn("step 7: open drawer 7" if mapping == "native" else "Action: open drawer 7", text)
                self.assertEqual("key7" in text, keeps_observation)

    def test_ranked_context_respects_the_budget_and_policy(self):
        with TemporaryDirectory() as work:
            home = Path(work) / "case-001" / "atlas-narrated"
            ama.ingest(home, "Find the key.", trajectory(), "narrated")
            for name in ("D8", "D9"):
                context = ama.atlas_context(home, [["key7", "drawer"]], POLICIES[name])
                self.assertIn("key7", context["context"])
                self.assertLessEqual(context["curated_bytes"] + context["transcript_bytes"], BUDGET)
                self.assertEqual(context["curated_bytes"], 0)  # no knowledge base yet


class ArmTests(unittest.TestCase):
    def test_raw_bm25_returns_matching_steps_in_order(self):
        text, chosen = ama.raw_bm25(trajectory(), "What was in drawer 12?")
        self.assertIn("key12", text)
        self.assertEqual(chosen, sorted(chosen))

    def test_full_history_drops_oldest_steps_beyond_the_cap(self):
        steps = [{"turn_idx": i, "action": "a", "observation": "x" * 50_000} for i in range(12)]
        text, omitted = ama.full_history(steps)
        self.assertGreater(omitted, 0)
        self.assertTrue(text.startswith(f"[{omitted} earlier steps omitted"))
        self.assertIn("Step 11:", text)
        self.assertLessEqual(len(text.encode()), ama.FULL_CAP + 100)

    def test_verdict_follows_the_last_yes_or_no(self):
        self.assertTrue(ama.ama_verdict("yes"))
        self.assertFalse(ama.ama_verdict("No."))
        self.assertTrue(ama.ama_verdict("<think>no idea</think> Yes"))
        self.assertFalse(ama.ama_verdict("yes... actually no"))
        self.assertFalse(ama.ama_verdict("maybe"))


class SampleTests(unittest.TestCase):
    def test_sample_is_stratified_deterministic_and_label_free(self):
        rows = []
        for domain, quota in ama.QUOTAS.items():
            for e in range(quota + 3):
                qa = [
                    {"question": "q", "answer": "SECRET", "type": t, "question_uuid": f"{domain}-{e}-{t}-{k}"}
                    for t in ama.TYPES
                    for k in range(3)
                ]
                rows.append({"episode_id": f"{domain}-{e}", "domain": domain, "qa_pairs": qa})
        with TemporaryDirectory() as work:
            data = Path(work) / "d.jsonl"
            data.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
            for name in ("m1.json", "m2.json"):
                ama.sample(Namespace(dataset=data, out=Path(work) / name))
            first, second = read(Path(work) / "m1.json"), read(Path(work) / "m2.json")
            self.assertEqual(first["cases"], second["cases"])
            self.assertEqual(len(first["cases"]), sum(ama.QUOTAS.values()))
            self.assertNotIn("SECRET", json.dumps(first))
            types = {q.split("-")[2] for c in first["cases"] for q in c["questions"]}
            self.assertEqual(types, set(ama.TYPES))


if __name__ == "__main__":
    unittest.main()

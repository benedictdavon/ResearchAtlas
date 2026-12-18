"""Regression checks for leakage, budget enforcement, and benchmark export."""

import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from atlaslib.core import read_jsonl

from .atlas import CITE, CLAIM_CITE, export, ingest, retrieve
from .data import BUDGET, Turn, bm25, fit, isolate, raw_context, read, rounds, write


class PilotTests(unittest.TestCase):
    def test_claims_gate_accepts_claim_citations_but_not_prose(self):
        # Claim files cite [shortid date]; knowledge files cite [codex:id date].
        self.assertTrue(CLAIM_CITE.search("- fact | who: USER | [09909e1e 2023-05-28]"))
        self.assertTrue(CLAIM_CITE.search("- fact | [60a6df80-72a9 2023-05-20]"))
        self.assertTrue(CLAIM_CITE.search("- fact | [codex:60a6df80-72a9 2023-05-20]"))
        self.assertTrue(CLAIM_CITE.search("- fact | [codex_8d91d587-d855 2023-05-27]"))
        self.assertFalse(CLAIM_CITE.search("What batch name should I use?"))
        self.assertFalse(CITE.search("- fact | [09909e1e 2023-05-28]"))

    def test_chronology_and_evidence_labels_cross_only_the_scorer_boundary(self):
        row = {
            "question_id": "reserved_abs",
            "question_type": "knowledge-update",
            "question": "reserved question",
            "answer": "reserved answer",
            "question_date": "2024/01/02 (Tue) 12:00",
            "haystack_session_ids": ["gold_future", "gold_past", "repeat", "repeat"],
            "haystack_dates": [
                "2024/01/02 (Tue) 12:01",
                "2024/01/01 (Mon) 12:00",
                "2024/01/02 (Tue) 12:00",
                "2024/01/01 (Mon) 12:00",
            ],
            "haystack_sessions": [
                [{"role": "user", "content": value, "has_answer": n < 2}]
                for n, value in enumerate(("future", "past", "equal", "older"))
            ],
            "answer_session_ids": ["gold_future", "gold_past"],
        }
        same_day, day_gold = isolate(row)
        self.assertEqual([t.text for t in same_day], ["past", "older", "equal", "future"])
        self.assertEqual(day_gold["eligible_turns"], ["S001.1", "S004.1"])
        later = dict(row, haystack_dates=["2024/01/03 (Wed) 00:00", *row["haystack_dates"][1:]])
        self.assertEqual([t.text for t in isolate(later)[0]], ["past", "older", "equal"])
        turns, gold = isolate(row, "minute")
        self.assertEqual([t.text for t in turns], ["past", "older", "equal"])
        self.assertEqual(gold["eligible_turns"], ["S001.1"])
        self.assertEqual(gold["sessions"], ["S001", "S004"])
        self.assertEqual(gold["duplicate_distractor_occurrences"], 1)
        with TemporaryDirectory() as work:
            home = Path(work)
            export(home, turns)
            written = "\n".join(path.read_text(encoding="utf-8") for path in (home / "raw").glob("*.jsonl"))
            for forbidden in ("reserved", "gold_", "has_answer", "future"):
                self.assertNotIn(forbidden, written)

    def test_budget_and_chronological_rendering_after_ranking(self):
        time = datetime(2024, 1, 1)
        turns = [
            Turn("S001", 0, time, "user", "fern was accepted"),
            Turn("S002", 0, time, "user", "fern fern"),
            Turn("S002", 1, time, "assistant", "confirmed fern fern fern"),
        ]
        values = rounds(turns)
        ranked = bm25("the fern", values)
        self.assertEqual(ranked[0][0].session, "S002")
        result = raw_context(ranked)
        self.assertEqual(result["turns"], ["S001.1", "S002.1", "S002.2"])
        self.assertEqual(fit([("界" * BUDGET, "big"), ("ok", "small")]), [("ok", "small")])
        self.assertEqual(fit([("界" * BUDGET, "big"), ("ok", "small")], contiguous=True), [])

    def test_real_parser_export_keeps_message_boundaries_after_open_fence(self):
        time = datetime(2024, 1, 1)
        turns = [
            Turn("S001", 0, time, "user", "unfinished code fence:\n```py\nfern = 7"),
            Turn("S001", 1, time, "assistant", "The recorded value is 7.\r\nRecovered from fern."),
            Turn("S001", 2, time, "user", "y" * 8100 + "deliberately clipped"),
        ]
        with TemporaryDirectory() as work:
            home = Path(work)
            metadata = ingest(home, turns)
            write(home / "meta.json", metadata)
            context = retrieve(home, read(home / "meta.json"), "recorded value fern")
            self.assertEqual(metadata["truncated"], ["S001.3"])
            self.assertIn("S001.2", context["turns"])
            self.assertEqual(len(list(read_jsonl(home / "work/sessions.jsonl"))), 1)


if __name__ == "__main__":
    unittest.main()

"""Regression checks for the Phase 2 retrieval ablation harness and call isolation (synthetic data only)."""

import json
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from .atlas import ingest, retrieve
from .data import Turn, read, write
from .models import REDACTED, hermetic_env, leaked_identifiers, sanitize
from .phase2 import (
    PER_SESSION,
    assemble,
    d_searches,
    fuse,
    mcnemar_exact,
    parse_queries,
    query_prompt,
    wilson,
)

IDENTITY = ("jane.q.doe42@example.org", "jdoe")


class IsolationTests(unittest.TestCase):
    def test_hermetic_env_keeps_startup_variables_and_drops_session_state(self):
        env = hermetic_env(
            {
                "PATH": "p",
                "USERPROFILE": "u",
                "APPDATA": "a",
                "CLAUDE_CODE_SESSION_ID": "x",
                "CLAUDE_CODE_MESSAGING_TOKEN": "t",
                "CLAUDE_EFFORT": "high",
                "T3CODE_THREAD_ID": "y",
                "OPENAI_API_KEY": "k",
            }
        )
        self.assertEqual(env, {"PATH": "p", "USERPROFILE": "u", "APPDATA": "a"})

    def test_leaks_are_identifiers_absent_from_the_input(self):
        self.assertEqual(leaked_identifiers("Thanks Jane", "q", IDENTITY), [])  # four letters: too common to flag
        self.assertEqual(leaked_identifiers("doe42 bought it", "q", IDENTITY), ["doe42"])
        self.assertEqual(leaked_identifiers("jdoe and x@y.io", "q", IDENTITY), ["jdoe", "x@y.io"])
        self.assertEqual(leaked_identifiers("jdoe and x@y.io", "jdoe wrote x@y.io", IDENTITY), [])

    def test_sanitize_drops_init_paths_and_redacts_everywhere(self):
        response = {
            "result": "Hi doe42",
            "raw": {"result": "Hi doe42"},
            "events": [
                {"type": "system", "subtype": "init", "model": "m", "cwd": "C:/Users/x", "memory_paths": {"a": 1}},
                {"type": "assistant", "message": {"content": [{"type": "text", "text": "Hi DOE42"}]}},
            ],
        }
        import evaluation.longmemeval.models as models

        models._ACCOUNT[:] = [IDENTITY]
        try:
            clean = sanitize(response, "question")
        finally:
            models._ACCOUNT.clear()
        self.assertEqual(clean["events"][0], {"type": "system", "subtype": "init", "model": "m"})
        self.assertEqual(clean["context_leak"], 1)
        self.assertNotIn("doe42", json.dumps(clean).lower())
        self.assertIn(REDACTED, clean["raw"]["result"])


class QueryWriterTests(unittest.TestCase):
    def test_prompt_holds_only_question_date_and_index(self):
        question = {"text": "How many mugs did I buy?", "date": "2023/05/30 (Tue) 10:00"}
        prompt = query_prompt(question, "# Atlas index")
        self.assertEqual(
            prompt,
            f"Question time: {question['date']}\nQuestion: {question['text']}\n\n"
            "Memory index (INDEX.md):\n# Atlas index",
        )
        self.assertNotIn("Memory index", query_prompt(question, ""))

    def test_parse_queries_strips_list_marks_and_redactions(self):
        text = f'1. coffee mugs coworkers\n- "gift budget"\n\n* {REDACTED} phone\nfourth query'
        self.assertEqual(parse_queries(text), [["coffee", "mugs", "coworkers"], ["gift", "budget"], ["phone"]])


class AssemblyTests(unittest.TestCase):
    def build(self, home):
        time = datetime(2024, 1, 1)
        turns = [
            Turn("S001", 0, time, "user", "I adopted a hamster called Pip."),
            Turn("S001", 1, time, "assistant", "Hamsters like tunnels."),
            Turn("S001", 2, time, "user", "Pip now has a tunnel and a wheel."),
            Turn("S002", 0, datetime(2024, 1, 2), "user", "The fern was accepted by the committee."),
        ]
        write(home / "meta.json", ingest(home, turns))
        kdir = home / "projects/case/knowledge"
        kdir.mkdir(parents=True)
        (kdir / "INDEX.md").write_text("# Index\n\n## Pets\nhamster Pip [codex:aaaa 2024-01-01]\n", encoding="utf-8")
        return read(home / "meta.json")

    def test_legacy_settings_reproduce_the_pilot_retriever(self):
        with TemporaryDirectory() as work:
            home = Path(work)
            meta = self.build(home)
            for question in ("What is my hamster called?", "Which fern was accepted?"):
                for curated in (False, True):
                    old = retrieve(home, meta, question, curated=curated)
                    new = assemble(
                        home,
                        meta,
                        d_searches(question),
                        ranked=False,
                        per_session=1,
                        curated=curated,
                        session_cap=5,
                        knowledge_cap=4,
                        header=True,
                    )
                    self.assertEqual((old["context"], old["turns"]), (new["context"], new["turns"]))

    def test_ranked_multi_hit_returns_several_messages_of_one_session(self):
        with TemporaryDirectory() as work:
            home = Path(work)
            meta = self.build(home)
            one = assemble(home, meta, [["pip", "hamster", "tunnels"]], ranked=True, per_session=1, curated=False)
            many = assemble(
                home, meta, [["pip", "hamster", "tunnels"]], ranked=True, per_session=PER_SESSION, curated=False
            )
            self.assertEqual(len(one["turns"]), 1)
            self.assertEqual(many["turns"], ["S001.1", "S001.2", "S001.3"])

    def test_fusion_rewards_agreement_across_queries(self):
        self.assertEqual(fuse([["a", "b", "c"], ["c", "b"], ["b"]])[0], "b")
        self.assertEqual(fuse([["a"], ["z"]]), ["a", "z"])


class HoldoutPrepareTests(unittest.TestCase):
    def test_prepare_takes_exactly_the_listed_cases_and_rejects_overlap(self):
        from argparse import Namespace

        from .__main__ import prepare

        def row(qid, text):
            return {
                "question_id": qid,
                "question_type": "single-session-user",
                "question": f"what about {text}?",
                "answer": "reserved answer",
                "question_date": "2024/01/02 (Tue) 12:00",
                "haystack_session_ids": [f"h_{qid}"],
                "haystack_dates": ["2024/01/01 (Mon) 12:00"],
                "haystack_sessions": [[{"role": "user", "content": f"I like {text}.", "has_answer": True}]],
                "answer_session_ids": [f"h_{qid}"],
            }

        with TemporaryDirectory() as work:
            root = Path(work)
            write(root / "data.json", [row("q1", "ferns"), row("q2", "mugs"), row("q3", "kites")])
            write(root / "holdout.json", {"cases": [{"id": "q3"}, {"id": "q1"}]})
            write(root / "seen.json", {"cases": [{"id": "q2"}]})
            args = Namespace(
                variant="s",
                dataset=root / "data.json",
                out=root / "run",
                oracle_manifest=root / "seen.json",
                cutoff="day",
                cases=root / "holdout.json",
            )
            prepare(args)
            manifest = read(root / "run/manifest.json")
            self.assertEqual([c["id"] for c in manifest["cases"]], ["q3", "q1"])
            self.assertIn("kites", read(root / "run/case-001/question.json")["text"])
            write(root / "seen.json", {"cases": [{"id": "q1_abs"}]})
            with self.assertRaises(ValueError):
                prepare(Namespace(**{**vars(args), "out": root / "run2"}))


class StatisticsTests(unittest.TestCase):
    def test_exact_mcnemar_and_wilson(self):
        self.assertAlmostEqual(mcnemar_exact(13, 4), 0.049, places=3)  # the pilot's C vs D
        self.assertAlmostEqual(mcnemar_exact(5, 2), 0.453, places=3)
        self.assertEqual(mcnemar_exact(0, 0), 1.0)
        self.assertEqual(wilson(29, 50), [0.442, 0.706])


if __name__ == "__main__":
    unittest.main()

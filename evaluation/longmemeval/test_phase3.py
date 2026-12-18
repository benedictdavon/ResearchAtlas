"""Regression checks for the Phase 3 context-allocation harness (synthetic data only)."""

import random
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from .atlas import ingest
from .data import BUDGET, Turn, read, write
from .phase2 import PER_SESSION
from .phase2 import assemble as phase2_assemble
from .phase3 import (
    POLICIES,
    allocate,
    assemble,
    citation_support,
    locate,
    size,
    split_context,
    token_model,
)


def rows(prefix, sizes):
    return [(f"{prefix}{n}:" + "x" * (s - len(f"{prefix}{n}:")), f"{prefix}{n}") for n, s in enumerate(sizes)]


class AllocationTests(unittest.TestCase):
    def test_split_caps_transcript_first_and_gives_curated_the_rest(self):
        curated, transcript = rows("k", [300, 300, 300]), rows("t", [400] * 5)
        got_curated, got_raw = allocate(curated, transcript, 2000, POLICIES["D4"])
        self.assertEqual(len(got_raw), 2)  # two 402-byte rows fit under 1,000
        self.assertLessEqual(size(got_raw), 1000)
        self.assertEqual(len(got_curated), 3)  # the remaining 1,196 bytes take every curated row

    def test_reassign_gives_unused_curated_capacity_to_transcript(self):
        curated, transcript = rows("k", [300]), rows("t", [400] * 6)
        d4_curated, d4_raw = allocate(curated, transcript, 2000, POLICIES["D4"])
        d5_curated, d5_raw = allocate(curated, transcript, 2000, POLICIES["D5"])
        self.assertEqual(d4_curated, d5_curated)
        self.assertEqual(len(d4_raw), 2)
        self.assertEqual(len(d5_raw), 4)  # 2,000 − 302 curated bytes hold four 402-byte messages

    def test_reassign_caps_curated_at_its_share_then_tops_it_up(self):
        curated, transcript = rows("k", [600, 600, 600]), rows("t", [300])
        got_curated, got_raw = allocate(curated, transcript, 2000, POLICIES["D5"])
        self.assertEqual([m for _, m in got_raw], ["t0"])
        # First pass: one 602-byte row fits under 1,000; the top-up then adds one more in the space left over.
        self.assertEqual([m for _, m in got_curated], ["k0", "k1"])

    def test_transcript_only_and_every_policy_stay_within_budget(self):
        rng = random.Random(7)
        for _ in range(200):
            curated = rows("k", [rng.randint(50, 3000) for _ in range(rng.randint(0, 8))])
            transcript = rows("t", [rng.randint(50, 3000) for _ in range(rng.randint(0, 20))])
            for name, policy in POLICIES.items():
                got_curated, got_raw = allocate(curated, transcript, BUDGET, policy)
                self.assertLessEqual(size(got_curated) + size(got_raw), BUDGET, name)
                if policy["kind"] == "transcript-only":  # D7, D8
                    self.assertEqual(got_curated, [])
                if policy["kind"] == "reassign":  # D5, D9: curated never loses rows it had under D4
                    d4_curated = allocate(curated, transcript, BUDGET, POLICIES["D4"])[0]
                    if size(d4_curated) <= BUDGET // 2:
                        self.assertTrue(set(d4_curated) <= set(got_curated), name)
                if name == "D5":  # never less transcript than D4 when curated cannot use its half
                    d4_raw = allocate(curated, transcript, BUDGET, POLICIES["D4"])[1]
                    if size(curated) <= BUDGET // 2:
                        self.assertGreaterEqual(size(got_raw), size(d4_raw))

    def test_unknown_policy_is_rejected(self):
        with self.assertRaises(ValueError):
            allocate([], [], 100, {"kind": "llm"})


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
        (kdir / "INDEX.md").write_text("# Index\n\n## Pets\nhamster Pip\n", encoding="utf-8")
        (kdir / "experiments.md").write_text("# Pets\n\n## Pip\nThe hamster Pip has a wheel.\n", encoding="utf-8")
        return read(home / "meta.json")

    def test_d4_policy_reproduces_the_phase2_assembler(self):
        with TemporaryDirectory() as work:
            home = Path(work)
            meta = self.build(home)
            for searches in ([["pip", "hamster"]], [["pip", "wheel"], ["fern", "committee"]]):
                old = phase2_assemble(home, meta, searches, ranked=True, per_session=PER_SESSION, curated=True)
                new = assemble(home, meta, searches, POLICIES["D4"])
                self.assertEqual((old["context"], old["turns"]), (new["context"], new["turns"]))

    def test_transcript_only_has_no_index_or_sections_and_split_context_separates_sources(self):
        with TemporaryDirectory() as work:
            home = Path(work)
            meta = self.build(home)
            d7 = assemble(home, meta, [["pip", "wheel"]], POLICIES["D7"])
            self.assertNotIn("INDEX.md", d7["context"])
            self.assertNotIn("experiments.md", d7["context"])
            self.assertEqual(d7["usage"]["index_bytes"] + d7["usage"]["section_bytes"], 0)
            d5 = assemble(home, meta, [["pip", "wheel"]], POLICIES["D5"])
            curated, transcript = split_context(d5)
            self.assertIn("experiments.md", curated)
            self.assertTrue(transcript.startswith(f"[{d5['turns'][0]}] "))
            self.assertEqual(d5["usage"]["sections"], 2)  # the file-title section and "## Pip"


class TokenModelTests(unittest.TestCase):
    def test_least_squares_recovers_known_rates(self):
        rng = random.Random(3)
        samples = []
        for _ in range(60):
            curated, other = rng.randint(0, 10_000), rng.randint(1_000, 20_000)
            samples.append((curated, other, 800 + 0.41 * curated + 0.35 * other))
        model = token_model(samples)
        self.assertAlmostEqual(model["intercept"], 800, delta=0.5)
        self.assertAlmostEqual(model["tokens_per_curated_byte"], 0.41, places=3)
        self.assertAlmostEqual(model["tokens_per_transcript_byte"], 0.35, places=3)


class RunLayoutTests(unittest.TestCase):
    def test_first_runs_read_frozen_results_and_identical_contexts_reuse_d4(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            out, frozen, phase2 = root / "p3", root / "s2", root / "p2"
            write(out / "manifest.json", {"phase3": {"frozen_run": str(frozen), "phase2_run": str(phase2)}})
            write(out / "case-001/contexts.json", {"D4": {}, "D5": {}, "D6": {"same_as": "D4"}, "C": {}, "M": {}})
            item = {"case": "case-001"}
            self.assertEqual(locate(out, item, "C", "answer"), frozen / "case-001/answer-C.json")
            self.assertEqual(locate(out, item, "D4", "answer"), phase2 / "case-001/answer-D4.json")
            self.assertEqual(locate(out, item, "D5", "answer"), out / "case-001/answer-D5.json")
            self.assertEqual(locate(out, item, "D6", "answer"), phase2 / "case-001/answer-D4.json")
            self.assertEqual(locate(out, item, "D6#2", "answer"), out / "case-001/answer-D4#2.json")
            self.assertEqual(locate(out, item, "D5#2", "judge"), out / "case-001/judge-D5#2-claude-sonnet-5-5.json")


class GuardTests(unittest.TestCase):
    def test_tools_refuse_to_write_a_frozen_baseline_run(self):
        from .data import assert_not_frozen

        with TemporaryDirectory() as work:
            root = Path(work)
            write(root / "baseline-pilot.sha256.json", {"runs": {"s2": {}}})
            with self.assertRaises(SystemExit):
                assert_not_frozen(root / "s2")
            assert_not_frozen(root / "holdout")  # not listed, so writable

    def test_bootstrap_interval_is_symmetric_for_a_constant_difference(self):
        from .phase2 import paired_bootstrap

        self.assertEqual(paired_bootstrap([0] * 20, [0] * 20), [0.0, 0.0])
        self.assertEqual(paired_bootstrap([0] * 20, [1] * 20), [1.0, 1.0])

    def test_answer_term_coverage_accepts_integer_reference_answers(self):
        from .failures import term_coverage

        self.assertEqual(term_coverage(3, "you finished 3 projects"), 1.0)
        self.assertEqual(term_coverage(120, "about 12 minutes"), 0.0)


class CitationTests(unittest.TestCase):
    def test_support_is_the_share_of_answer_words_in_cited_messages(self):
        context = "=== x.md:1 ===\nnote\n\n[S001.1] 2024-01-01 user: I adopted a hamster called Pip.\n\n[S002.1] fern"
        result = citation_support("Your hamster is Pip.\n\nSources: [S001.1], [S009.4]", context, {"S001.1"}, {"S001"})
        self.assertEqual((result["citations"], result["valid_citations"], result["gold_citations"]), (2, 1, 1))
        self.assertEqual(result["turn_citation_support"], 1.0)
        self.assertIsNone(citation_support("No idea.", context, set(), set())["turn_citation_support"])


if __name__ == "__main__":
    unittest.main()

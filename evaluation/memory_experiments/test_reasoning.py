"""Synthetic QA regressions. No native calls, sessions or public labels."""

import unittest

from . import reasoning as qa
from .qa_report import source_line


class TestReasoning(unittest.TestCase):
    def test_scoped_expansion(self):
        rows = {"S001.1": "[S001.1] ### 2026-03-01 13:00 USER\nI attend the glass class."}
        q = dict(text="Which classes?", date="2026/03/01 (Sun) 14:00")
        self.assertTrue(qa.local(rows, q))
        self.assertEqual(qa.local(rows, q), qa.local(rows, dict(q, answer="unrelated")))

    def test_calendar_uses_message_day(self):
        body = "I did it yesterday. I started two weeks ago."
        user = "[S003.1] ### 2024-03-01 11:45 USER\n" + body
        other = user.replace("USER", "AGENT")
        updated = qa.calendar(user + "\n\n" + other)
        self.assertIn("yesterday=2024-02-29", updated)
        self.assertIn("two weeks ago=2024-02-16", updated)
        self.assertTrue(updated.endswith(body + "\n\n" + other))
        self.assertEqual(qa.calendar(other), other)

    def test_lead_preserves_evidence(self):
        ranked = [("third", "S001.3"), ("first", "S001.1"), ("second", "S001.2")]
        plain = qa.conversation(ranked, 30)
        lead = qa.conversation(ranked, 30, lead=7)
        self.assertEqual(lead[1], ["S001.3", "S001.1", "S001.2"])
        self.assertEqual(sorted(lead[1]), sorted(plain[1]))
        self.assertEqual(len(plain[0]), len(lead[0]))

    def test_source_line(self):
        body = "[S001.1] ### 2026-02-01 10:59 USER\nI saw [S002.5]."
        counts = source_line("S999.1\nSources: [S001.1], S002.5, S001.1", body, {"S001.1"})
        self.assertEqual(counts, dict(reported=2, visible=1, annotated=1, all_annotated=1))
        self.assertEqual(source_line("S001.1", body, {"S001.1"})["reported"], 0)

    def test_window(self):
        text = "界 " * 100 + " distinctive identifier " + "界 " * 100
        fragment = qa.excerpt(text, 150, {"distinctive", "identifier"})
        self.assertIn("distinctive identifier", fragment)
        self.assertEqual(fragment.count("[omitted]"), 2)
        self.assertLessEqual(len(fragment.encode()), 150)

    def test_budget_and_priority(self):
        steps = {n: ("inspect", "界" * 500) for n in range(10)}
        steps[4] = ("check", "open")
        steps[5] = ("check", "closed")
        for selective in (True, False):
            for cap in (0, 40, 150, 300, 2000):
                body, ids = qa.timeline(steps, "steps 4 through 5", cap, selective=selective)
                self.assertLessEqual(len(body.encode()), cap)
                self.assertEqual(ids, sorted(set(ids)))
                if cap >= 150:
                    self.assertIn("Observation: open", body)
                    self.assertIn("Observation: closed", body)

    def test_origin_precedes_reuse(self):
        steps = {2: ("find", "id xyz " + "a" * 300), 3: ("find", "id xyz " + "b" * 300), 5: ("use xyz", "ok")}
        body, _ = qa.timeline(steps, "Before step 5, who found 'xyz'?", 480, selective=True)
        self.assertIn(steps[2][1], body)
        self.assertNotIn(steps[3][1], body)
        self.assertIn("Observation: ok", body)

    def test_identical_links(self):
        value = "record " * 100
        steps = {n: ("refresh", value) for n in range(5)}
        steps[4] = ("refresh", value + "updated")
        links = {}
        body, _ = qa.timeline(steps, "step 2", 5000, selective=True, links=links)
        self.assertEqual(links, {1: 0, 3: 0})
        self.assertIn("Step 2:\nAction: refresh\nObservation: " + value, body)
        self.assertIn(value + "updated", body)
        self.assertEqual(body.count("identical to observation at step 0"), 2)
        with self.assertRaises(ValueError):
            qa.timeline(steps, "step 2", 5000, selective=True, links=links)

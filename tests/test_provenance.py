"""Findings and the sessions behind them: exclusion, lost sources (D61). Synthetic transcripts only."""

import contextlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from test_atlas import ROOT_DP, TempAtlasCase, cx_meta, cx_msg, dump_jsonl  # noqa: E402

from atlaslib.cli import main  # noqa: E402
from atlaslib.core import read_jsonl, work_paths  # noqa: E402
from atlaslib.provenance import DEPARTED  # noqa: E402

ONE = "01a1619b-8270-7000-8000-000000000001"
TWO = "01a1700a-530c-7000-8000-000000000002"
CHILD = "01a1802b-1111-7000-8000-000000000003"


class ProvenanceCase(TempAtlasCase):
    def setUp(self):
        super().setUp()
        self.raw = {}
        self.session(ONE, "2026-10-10", "amber start")
        self.session(TWO, "2026-10-20", "amber later")
        self.findings = self.cfg["project"]["knowledge_dir"].parent / "findings"
        self.finding(ONE, "2026-10-10", "Amber loader batch is 64")
        self.finding(TWO, "2026-10-20", "Amber loader queue is 8")
        self.assertEqual(self.cli("extract")[0], 0)

    def session(self, sid, day, text, **meta):
        rec = cx_meta(sid, **meta)
        rec["timestamp"] = rec["payload"]["timestamp"] = f"{day}T10:00:00.000Z"
        path = self.tmp / "codex/sessions" / f"rollout-{day}T10-00-00-{sid}.jsonl"
        dump_jsonl(path, [rec, cx_msg("user", text, ts=f"{day}T10:00:00.000Z")])
        self.raw[sid] = path

    def finding(self, sid, day, text, part="", cited=None):
        self.findings.mkdir(parents=True, exist_ok=True)
        path = self.findings / f"codex_{sid[:13]}{part}.md"
        cite = f"[codex:{(cited or sid)[:13]} {day} L8]"
        path.write_text(f"# Findings: codex:{sid[:13]} — Loader\n\n## RESULTS\n- {text} {cite}\n", encoding="utf-8")
        return path

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main(["--config", str(self.cfg_path), *args])
        return rc, out.getvalue(), err.getvalue()

    def rules(self, ids=(), cwd=None):
        text = self.cfg_path.read_text(encoding="utf-8")
        keep = [x for x in text.split("\n") if not x.startswith(("exclude_ids", "exclude_cwd"))]
        at = keep.index("[project]") + 1
        folders = ["/home/user/ResearchAtlas"] if cwd is None else [cwd] if cwd else []
        quoted = [", ".join(f'"{x}"' for x in xs) for xs in (ids, folders)]
        keep[at:at] = [f"exclude_ids = [{quoted[0]}]", f"exclude_cwd = [{quoted[1]}]"]
        self.cfg_path.write_text("\n".join(keep), encoding="utf-8")

    def found(self, *words):
        return self.cli("find", *(words or ("amber",)))[1]


class ExclusionTests(ProvenanceCase):
    def assert_hidden(self, out):
        self.assertNotIn("batch is 64", out)
        self.assertNotIn("amber start", out)
        self.assertIn("queue is 8", out)

    def test_every_form_of_an_id_rule_hides_the_findings(self):
        self.assertIn("batch is 64", self.found())
        for rule in (ONE[:8], ONE[:13], ONE):
            with self.subTest(rule):
                self.rules(ids=[rule])
                self.assert_hidden(self.found())  # at once, before the next extract
                self.assertIn("exclusion rules changed", self.found())
                self.assertEqual(self.cli("extract")[0], 0)
                self.assert_hidden(self.found())
                self.assertNotIn("exclusion rules changed", self.found())
                self.rules()  # taking the rule back shows them again
                self.assertEqual(self.cli("extract")[0], 0)
                self.assertIn("batch is 64", self.found())

    def test_ranked_and_multi_hit_search_obey_the_rules_too(self):
        self.rules(ids=[ONE[:13]])
        for option in (["--ranked"], ["--per-session", "3"]):
            self.assert_hidden(self.found(*option, "amber"))

    def test_no_word_of_an_excluded_finding_changes_the_result(self):
        self.rules(ids=[ONE[:13]])
        self.cli("extract")
        out = self.found("batch")
        self.assertIn("No match for 'batch'", out)

    def test_later_parts_and_lines_that_cite_an_excluded_session(self):
        self.finding(ONE, "2026-10-12", "Amber part two is 65", part="_2")
        self.finding(TWO, "2026-10-20", "Amber copied is 66", part="_2", cited=ONE)
        self.rules(ids=[ONE[:13]])
        self.cli("extract")
        out = self.found()
        self.assertNotIn("is 65", out)
        self.assertNotIn("is 66", out)
        self.assertIn("queue is 8", out)

    def test_folder_rule(self):
        self.session(CHILD, "2026-10-25", "amber sub", cwd=ROOT_DP + "/private/notes")
        self.finding(CHILD, "2026-10-25", "Amber private is 67")
        self.cli("extract")
        self.assertIn("is 67", self.found())
        self.rules(cwd=ROOT_DP + "/private")
        self.assertNotIn("is 67", self.found())
        self.cli("extract")
        self.assertNotIn("is 67", self.found())
        self.assertIn("batch is 64", self.found())

    def test_subagents_and_forks_of_an_excluded_session(self):
        spawn = {"subagent": {"thread_spawn": {"parent_thread_id": ONE, "depth": 1}}}
        for meta in ({"source": spawn, "parent_thread_id": ONE}, {"forked_from_id": ONE}):
            with self.subTest(meta):
                self.rules()
                self.session(CHILD, "2026-10-25", "amber sub", **meta)
                self.finding(CHILD, "2026-10-25", "Amber child is 68")
                self.cli("extract")
                self.assertIn("is 68", self.found())
                self.rules(ids=[ONE[:13]])
                self.assertNotIn("is 68", self.found())
                self.cli("extract")
                self.assertNotIn("is 68", self.found())

    def test_extract_and_search_agree_when_the_excluded_parent_is_gone(self):
        self.session(ONE, "2026-10-10", "amber start", cwd=ROOT_DP + "/private")
        self.session(CHILD, "2026-10-25", "amber sub", parent_thread_id=ONE)
        self.finding(CHILD, "2026-10-25", "Amber child is 68")
        self.cli("extract")
        self.raw[ONE].unlink()
        self.cli("extract")
        for rule in ({"ids": [ONE[:13]]}, {"cwd": ROOT_DP + "/private"}):
            with self.subTest(rule):
                self.rules(**rule)
                self.cli("extract")
                out = self.found()
                self.assertNotIn("is 68", out)
                self.assertNotIn("amber sub", out)
                self.assertNotIn("exclusion rules changed", out)

    def test_a_rule_added_after_the_transcript_was_deleted(self):
        self.session(CHILD, "2026-10-25", "amber sub", cwd=ROOT_DP + "/private/notes")
        self.finding(CHILD, "2026-10-25", "Amber private is 67")
        self.cli("extract")
        self.raw[CHILD].unlink()
        self.cli("extract")
        self.assertIn("is 67", self.found())  # a deleted log does not take the record with it
        self.rules(cwd=ROOT_DP + "/private")
        self.assertNotIn("is 67", self.found())
        self.cli("extract")
        self.assertNotIn("is 67", self.found())

    def test_findings_wait_until_the_rules_can_be_checked(self):
        """An index from before this record existed: a finding of an unindexed session might be excluded."""
        self.finding(CHILD, "2026-10-25", "Amber unknown is 69")
        (work_paths(self.cfg)["work"] / DEPARTED).unlink()
        out = self.found()
        self.assertNotIn("is 69", out)
        self.assertIn("note: 1 findings are not searched until the exclusion rules can be checked", out)
        self.assertIn("batch is 64", out)
        self.cli("extract")
        self.assertIn("is 69", self.found())

    def test_read_and_check_claims_refuse_an_excluded_session(self):
        path = self.finding(ONE, "2026-10-10", "Amber loader batch is 64")
        self.cli("paths")
        self.assertEqual(self.cli("read", f"codex:{ONE[:13]}")[0], 0)
        self.rules(ids=[ONE[:13]])
        rc, out, err = self.cli("read", f"codex:{ONE[:13]}")
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("excluded", err)
        rc, _, err = self.cli("check-claims", str(path))
        self.assertEqual(rc, 1)
        self.assertIn("names no indexed session", err)

    def test_refresh_lists_kept_text_and_deletes_nothing(self):
        page = self.cfg["project"]["knowledge_dir"] / "decisions.md"
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(f"# D\n\n## Loader\n- Batch is 64. [codex:{ONE[:13]} 2026-10-10]\n", encoding="utf-8")
        self.assertIn("still shown; nothing is deleted): 0", self.cli("refresh")[1])
        self.rules(ids=[ONE[:13]])
        out = self.cli("refresh")[1].replace("\\", "/")
        self.assertIn("still shown; nothing is deleted): 2", out)
        self.assertIn(f"findings/codex_{ONE[:13]}.md\n", out)
        self.assertIn("knowledge/decisions.md:4\n", out)
        self.assertTrue((self.findings / f"codex_{ONE[:13]}.md").exists())

    def record(self):
        rows = read_jsonl(work_paths(self.cfg)["work"] / DEPARTED)
        return {r["id"][:13]: (r["basis"], r["cwd"]) for r in rows}

    def test_the_record_holds_no_unrelated_excluded_sessions(self):
        """An excluded session of another project is not cited anywhere: no id, folder or parent of it is stored."""
        other = "/home/user/secret_client/app"
        self.session(CHILD, "2026-10-25", "unrelated", cwd=other)
        self.rules(cwd="/home/user/secret_client")
        self.cli("extract")
        self.assertEqual(self.record(), {})
        for path in work_paths(self.cfg)["work"].rglob("*"):
            if path.is_file():
                text = path.read_text(encoding="utf-8")
                self.assertNotIn("secret_client", text, path)
                self.assertNotIn(CHILD, text, path)

    def test_the_record_keeps_what_the_rules_need(self):
        """Cited excluded sessions and their excluded ancestors stay, also when no earlier index knew them."""
        private, grandchild = ROOT_DP + "/private", "01a1904c-2222-7000-8000-000000000004"
        self.session(CHILD, "2026-10-25", "middle", cwd=private)
        self.session(grandchild, "2026-10-26", "amber deep", parent_thread_id=CHILD)
        self.finding(grandchild, "2026-10-26", "Amber deep is 70")
        self.rules(cwd=private)
        self.cli("extract")
        self.assertEqual(self.record(), {grandchild[:13]: ("excluded", ROOT_DP), CHILD[:13]: ("excluded", private)})
        for sid in (grandchild, CHILD):
            self.raw[sid].unlink()
        for _ in range(2):  # both transcripts are gone; only the record still links the finding to the folder
            self.cli("extract")
            self.assertEqual(set(self.record()), {grandchild[:13], CHILD[:13]})
            self.assertNotIn("is 70", self.found())
        for path in self.findings.glob(f"codex_{grandchild[:13]}*"):
            path.unlink()
        self.cli("extract")
        self.assertEqual(self.record(), {})  # nothing kept cites them any more

    def test_a_session_that_was_indexed_stays_on_record(self):
        self.raw[ONE].unlink()
        for path in self.findings.glob("*"):
            path.unlink()
        self.cli("extract")
        self.assertEqual(self.record(), {ONE[:13]: ("indexed", ROOT_DP)})

    def test_text_that_returns_later_waits_for_extract(self):
        """A finding restored from a backup may cite an excluded session that left no trace."""
        private = ROOT_DP + "/private"
        self.session(CHILD, "2026-10-25", "amber sub", cwd=private)
        self.rules(cwd=private)
        self.cli("extract")
        self.finding(CHILD, "2026-10-25", "Amber restored is 71")
        for _ in range(2):  # unknown at first, then known to be excluded
            self.assertNotIn("is 71", self.found())
            self.cli("extract")
        self.assertEqual(self.record(), {CHILD[:13]: ("excluded", private)})

    def test_extract_twice_gives_the_same_record(self):
        self.rules(ids=[ONE[:13]])
        self.cli("extract")
        record = work_paths(self.cfg)["work"] / DEPARTED
        before = record.read_bytes()
        self.assertIn(ONE.encode(), before)
        self.cli("extract")
        self.assertEqual(record.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()

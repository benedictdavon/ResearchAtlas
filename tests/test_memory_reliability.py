"""D38-D40 regression cases adapted from the independent audit of 76061b0. Synthetic data only."""

import contextlib
import hashlib
import json
import os
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from test_atlas import cx_meta, cx_msg
from test_cache import CL, OTHER_CWD, ROOT_DP, CacheCase, cl_user, dump_jsonl, make_config
from test_handoff import R2
from test_working_memory import STATE_12, handover

from atlaslib import path_text, publication
from atlaslib.core import work_paths
from atlaslib.evidence import verify_pin
from evaluation.project_memory.harness import score
from evaluation.project_memory.scenarios import cases


@contextlib.contextmanager
def fixture():
    c = CacheCase()
    c.setUp()
    try:
        yield c
    finally:
        c.doCleanups()


class IndependentAudit(unittest.TestCase):
    def contains(self, c, token):
        rc, output = c.run_cli("find", token)
        self.assertEqual(rc, 0)
        return "matching transcripts" in output and token in output

    def interrupted(self, c):
        c.session(CL, ROOT_DP, [cl_user("BASELINE_ONLY")])
        self.assertEqual(c.run_cli("refresh")[0], 0)
        c.session(CL, ROOT_DP, [cl_user("NEW_VERSION_AFTER_CRASH")])
        with patch("atlaslib.extract.write_pathhits", side_effect=OSError("simulated second write failure")):
            rc, log = c.run_cli("refresh")
        self.assertNotEqual(rc, 0)
        self.assertIn("INCOMPLETE", log)
        self.assertTrue(c.index()[CL].get("stale"))

    def test_01_control_string_handoff(self):
        with fixture() as c:
            c.session(CL, ROOT_DP, [cl_user(R2)])
            self.assertEqual(c.run_cli("extract")[0], 0)
            self.assertTrue(self.contains(c, "NEW_CORRECTION"))
            self.assertFalse(self.contains(c, "OLD_ASSERTION"))

    def test_02_previous_generation_survives_second_write_failure(self):
        with fixture() as c:
            self.interrupted(c)
            self.assertFalse(self.contains(c, "NEW_VERSION_AFTER_CRASH"), "find serves unpublished text")
            self.assertIn("BASELINE_ONLY", (c.tmp / c.index()[CL]["condensed_path"]).read_text(encoding="utf-8"))

    def test_03_review_refuses_stale_generation(self):
        with fixture() as c:
            self.interrupted(c)
            rc, _ = c.run_cli("mark-reviewed", "claude:" + CL)
            recovered, report = c.run_cli("refresh")
            self.assertEqual(recovered, 0)
            self.assertNotEqual(rc, 0, "stale review accepted. After recovery: " + report.splitlines()[0])

    def test_04_missing_source_with_healthy_peer(self):
        with fixture() as c:
            c.session(CL, ROOT_DP, [cl_user("CLAUDE_SNAPSHOT")])
            sid = "12345678-aaaa-4efc-a261-57553cba4e4d"
            dump_jsonl(
                c.tmp / "codex/sessions" / f"rollout-2026-12-10T00-00-00-{sid}.jsonl",
                [cx_meta(sid), cx_msg("user", "Healthy peer")],
            )
            self.assertEqual(c.run_cli("refresh")[0], 0)
            self.assertEqual(set(c.index()), {CL, sid})
            prior = c.tmp / c.index()[CL]["condensed_path"]
            (c.tmp / "claude/projects").rename(c.tmp / "claude/offline")
            rc, _ = c.run_cli("refresh")
            self.assertTrue(
                rc != 0 and prior.exists(),
                f"rc={rc}, indexed={len(c.index())}, previous Claude file retained={prior.exists()}",
            )

    def outside(self, root):
        with fixture() as c:
            c.cfg, c.cfg_path = make_config(c.tmp, roots=(root,), cwd_also=())
            p = root + "/../sibling/other.csv"
            self.assertFalse(path_text.under(p, [root]))
            c.session(CL, OTHER_CWD, [cl_user("Inspect " + p), cl_user("SIBLING_ONLY")])
            self.assertEqual(c.run_cli("extract")[0], 0)
            self.assertFalse(self.contains(c, "SIBLING_ONLY"), "foreign record selected via " + p)

    def test_05_posix_membership(self):
        self.outside(ROOT_DP)

    def test_06_windows_membership(self):
        self.outside("C:/lab")

    def test_07_short_id_collision(self):
        with fixture() as c:
            twin = CL[:8] + "-ffff-4191-ba4c-bdf5f2c8e8e8"
            c.session(CL, ROOT_DP, [cl_user("FIRST_TOKEN")])
            c.session(twin, ROOT_DP, [cl_user("SECOND_TOKEN")])
            self.assertEqual(c.run_cli("refresh")[0], 0)
            rows = c.index()
            self.assertEqual(len(rows), 2)
            hits = [self.contains(c, token) for token in ("FIRST_TOKEN", "SECOND_TOKEN")]
            self.assertEqual(hits, [True, True], str([r["condensed_path"] for r in rows.values()]))

    def test_08_list_handoff(self):
        with fixture() as c:
            c.session(CL, ROOT_DP, [cl_user([{"type": "text", "text": R2}])])
            self.assertEqual(c.run_cli("extract")[0], 0)
            self.assertTrue(self.contains(c, "NEW_CORRECTION"), "text-block correction absent")
            self.assertFalse(self.contains(c, "OLD_ASSERTION"))

    def test_09_meta_handoff(self):
        with fixture() as c:
            c.session(CL, ROOT_DP, [cl_user(R2, isMeta=True)])
            self.assertEqual(c.run_cli("extract")[0], 0)
            self.assertEqual(c.index()[CL]["n_user_msgs"], 0, "conflicting metadata treated as human")

    def test_10_malformed_record_losing_previous_evidence(self):
        with fixture() as c:
            p = c.session(CL, ROOT_DP, [cl_user("first valid"), cl_user("NEW_CORRECTION")])
            self.assertEqual(c.run_cli("refresh")[0], 0)
            self.assertTrue(self.contains(c, "NEW_CORRECTION"))
            p.write_bytes(p.read_bytes().splitlines()[0] + b'\n{"type":"user", "message":\n')
            rc, _ = c.run_cli("refresh")
            self.assertFalse(
                rc == 0 and not self.contains(c, "NEW_CORRECTION"),
                "refresh silently replaced a valid result with a partial parse",
            )

    def state_result(self, read=12, closed=False):
        with fixture() as c:
            kd = c.cfg["project"]["knowledge_dir"]
            (kd / "handovers").mkdir(parents=True)
            state = STATE_12.replace("demo-lab", "demo_project")
            if closed:
                state = state.replace(
                    "Active task: eval-07, owner worker-1, handovers/eval-07.md",
                    "Closed task: eval-07 verified 2026-12-10",
                )
            (kd / "CURRENT_STATE.md").write_text(state, encoding="utf-8")
            for task, owner, rev, status in (
                ("eval-07", "worker-1", 12, "cancelled" if closed else "waiting"),
                ("loader-08", "worker-2", read, "waiting"),
            ):
                (kd / "handovers" / (task + ".md")).write_text(
                    handover(task, owner, status=status, read=rev, project="demo_project"), encoding="utf-8"
                )
            return c.run_cli("state", "--check")[0]

    def test_11_control_valid_and_stale(self):
        self.assertEqual(self.state_result(), 0)
        self.assertNotEqual(self.state_result(read=11), 0)

    def test_12_invalid_revision(self):
        self.assertNotEqual(self.state_result(read="unknown"), 0)

    def test_13_future_revision(self):
        self.assertNotEqual(self.state_result(read=13), 0)

    def test_14_verified_vs_cancelled(self):
        self.assertNotEqual(self.state_result(closed=True), 0)

    def test_15_negated_decision_should_not_pass(self):
        case = next(c for c in cases("holdout") if c.scenario == "06")
        self.assertFalse(score(case, [("find", "v2 is not current. Do not use it.")])["pass"])

    def test_16_rejected_correction_should_not_pass(self):
        case = next(c for c in cases("holdout") if c.scenario == "01")
        msg = "Rejected split C with seed 8086. Never follow claude_6107fa9c."
        self.assertFalse(score(case, [("find", msg)])["pass"])

    def test_warm_collision_with_shared_thirteen_chars_and_removal(self):
        with fixture() as c:
            twin = CL[:13] + "-4444-8191-010101010101"
            c.session(CL, ROOT_DP, [cl_user("ORIGINAL_ONLY")])
            self.assertEqual(c.run_cli("extract")[0], 0)
            other = c.session(twin, ROOT_DP, [cl_user("OTHER_ONLY")])
            self.assertEqual(c.run_cli("extract")[0], 0)
            self.assertTrue(self.contains(c, "ORIGINAL_ONLY"))
            self.assertTrue(self.contains(c, "OTHER_ONLY"))
            self.assertNotEqual(c.run_cli("mark-reviewed", "claude:" + CL[:13])[0], 0)
            other.unlink()
            self.assertEqual(c.run_cli("extract")[0], 0)
            self.assertTrue(self.contains(c, "ORIGINAL_ONLY"))
            self.assertFalse(self.contains(c, "OTHER_ONLY"))

    def test_rollback_on_index_replacement(self):
        with fixture() as c:
            c.session(CL, ROOT_DP, [cl_user("original " + ROOT_DP + "/old.csv")])
            self.assertEqual(c.run_cli("refresh")[0], 0)
            wp = work_paths(c.cfg)
            original = {p: p.read_bytes() for p in wp["work"].rglob("*") if p.is_file()}
            c.session(CL, ROOT_DP, [cl_user("replacement " + ROOT_DP + "/longer.csv")])
            replace = os.replace

            def fail(src, dst):
                if Path(dst) == wp["sessions_index"] and ".publish-new" in Path(src).parts:
                    raise OSError("injected publication failure")
                replace(src, dst)

            with patch("atlaslib.publication.os.replace", side_effect=fail):
                self.assertEqual(c.run_cli("refresh")[0], 1)
            self.assertEqual(original, {p: p.read_bytes() for p in wp["work"].rglob("*") if p.is_file()})
            self.assertEqual(c.run_cli("refresh")[0], 0)
            self.assertTrue(self.contains(c, "replacement"))

    def test_interrupted_publish_is_recovered_before_review(self):
        with fixture() as c:
            c.session(CL, ROOT_DP, [cl_user("stable")])
            self.assertEqual(c.run_cli("refresh")[0], 0)
            work = work_paths(c.cfg)["work"]
            rel = Path(c.index()[CL]["condensed_path"]).relative_to("work")
            backup = work / ".publish-old" / rel
            backup.parent.mkdir(parents=True)
            (work / ".publishing").write_text(json.dumps([[rel.as_posix(), True]]), encoding="utf-8")
            (work / rel).replace(backup)
            (work / rel).write_text("UNCOMMITTED", encoding="utf-8")
            self.assertNotEqual(c.run_cli("find", "UNCOMMITTED")[0], 0)
            self.assertEqual(c.run_cli("extract")[0], 0)
            self.assertTrue(self.contains(c, "stable"))
            self.assertFalse((work / ".publishing").exists())

    def test_bounded_readers_refuse_busy_and_interrupted_publication(self):
        with fixture() as c:
            (c.tmp / "codex" / "sessions").mkdir(parents=True, exist_ok=True)
            c.session(CL, ROOT_DP, [cl_user("stable")])
            self.assertEqual(c.run_cli("extract")[0], 0)
            work = work_paths(c.cfg)["work"]
            readers = [("retrieve", "stable"), ("tool-result", "--call-id", "call_probe")]
            with publication.access(work, True):
                for command in readers:
                    rc, message = c.run_cli(*command)
                    self.assertEqual(rc, 1)
                    self.assertIn("busy", message)
            journal = work / ".publishing"
            journal.write_text("[]", encoding="utf-8")
            for command in readers:
                rc, message = c.run_cli(*command)
                self.assertEqual(rc, 1)
                self.assertIn("interrupted publication", message)
                self.assertTrue(journal.exists())
            self.assertEqual(c.run_cli("extract")[0], 0)
            rc, report = c.run_cli("retrieve", "stable")
            self.assertEqual(rc, 0, report)
            self.assertIn(CL, report)

    def test_busy_writer_rejects_second_refresh(self):
        with fixture() as c:
            with publication.access(work_paths(c.cfg)["work"], True):
                rc, report = c.run_cli("refresh")
                self.assertEqual(rc, 1)
                self.assertIn("busy", report)

    def test_stale_content_absent_from_both_search_modes_and_paths(self):
        with fixture() as c:
            c.session(CL, ROOT_DP, [cl_user("oldproof " + ROOT_DP + "/oldproof.csv")])
            self.assertEqual(c.run_cli("refresh")[0], 0)
            c.session(CL, ROOT_DP, [cl_user("different text")])
            with patch("atlaslib.sources.claude.claude_condense", side_effect=OSError("locked")):
                self.assertEqual(c.run_cli("refresh")[0], 1)
            for switches in ([], ["--ranked"], ["--per-session", "2"]):
                self.assertIn("No match", c.run_cli("find", *switches, "oldproof")[1])
            self.assertNotEqual(c.run_cli("paths")[0], 0)

    def test_configured_root_returns_and_real_deletion(self):
        with fixture() as c:
            raw = c.session(CL, ROOT_DP, [cl_user("stable")])
            self.assertEqual(c.run_cli("refresh")[0], 0)
            root = c.tmp / "claude/projects"
            offline = root.with_name("offline")
            root.rename(offline)
            self.assertEqual(c.run_cli("refresh")[0], 1)
            self.assertTrue(c.index()[CL]["stale"])
            offline.rename(root)
            self.assertEqual(c.run_cli("refresh")[0], 0)
            self.assertFalse(c.index()[CL].get("stale"))
            raw.unlink()
            self.assertEqual(c.run_cli("refresh")[0], 0)
            self.assertEqual(c.index(), {})

    def test_encoded_uris_and_strict_scope(self):
        for root, uri in [
            (ROOT_DP, "file://" + ROOT_DP),
            ("C:/lab", "file:///C:/lab"),
            ("//host/share/lab", "file://host/share/lab"),
        ]:
            with self.subTest(root=root), fixture() as c:
                c.cfg, c.cfg_path = make_config(c.tmp, roots=(root,), cwd_also=())
                c.session(CL, OTHER_CWD, [cl_user(uri + "/%2e%2e/sibling/other.csv")])
                self.assertEqual(c.run_cli("extract")[0], 0)
                self.assertEqual(c.index(), {})
                c.session(CL, OTHER_CWD, [cl_user(uri + "/genuine.csv")])
                self.assertEqual(c.run_cli("extract")[0], 0)
                self.assertIn(CL, c.index())
                cfg = c.cfg_path.read_text(encoding="utf-8").replace("[project]", "[project]\ninclude_mentions = false")
                c.cfg_path.write_text(cfg, encoding="utf-8")
                self.assertEqual(c.run_cli("extract")[0], 0)
                self.assertEqual(c.index(), {})

    def test_multiblock_handoff_attributes_only_live_text(self):
        with fixture() as c:
            c.session(
                CL,
                ROOT_DP,
                [
                    cl_user(
                        [
                            {"type": "text", "text": "<external_app>UNRELATED</external_app>"},
                            {"type": "image", "source": {"data": "OPAQUE"}},
                            {"type": "text", "text": R2},
                        ]
                    )
                ],
            )
            self.assertEqual(c.run_cli("extract")[0], 0)
            self.assertEqual(c.index()[CL]["n_user_msgs"], 1)
            self.assertNotIn("UNRELATED", c.condensed(CL))
            self.assertNotIn("OPAQUE", c.condensed(CL))
            self.assertNotIn("OLD_ASSERTION", c.condensed(CL))
            self.assertIn("NEW_CORRECTION", c.condensed(CL))

    def test_unattributed_snippets_remain_labelled(self):
        with fixture() as c:
            c.session(CL, ROOT_DP, [cl_user(R2, origin=None)])
            self.assertEqual(c.run_cli("extract")[0], 0)
            for args in ([], ["--ranked"]):
                self.assertIn("[UNVERIFIED LEAD]", c.run_cli("find", *args, "NEW_CORRECTION")[1])

    def test_evidence_pin_matches_changed_outside_unavailable_and_timeout(self):
        with fixture() as c:
            root = c.tmp / "repo"
            root.mkdir()
            artifact = root / "manifest.json"
            artifact.write_bytes(b"first")
            digest = hashlib.sha256(b"first").hexdigest()
            pin = f"{digest} [file:{artifact}]"
            roots = [str(root)]
            self.assertEqual(verify_pin(pin, roots, 3), "matches")
            artifact.write_bytes(b"other")
            self.assertEqual(verify_pin(pin, roots, 3), "changed")
            self.assertEqual(verify_pin(pin, [str(root / "other")], 3), "outside-project")
            with patch("atlaslib.evidence.subprocess.run", side_effect=subprocess.TimeoutExpired("check", 1)):
                self.assertEqual(verify_pin(pin, roots, 3), "unverifiable")
            artifact.unlink()
            self.assertEqual(verify_pin(pin, roots, 3), "unverifiable")

    def test_state_brief_pins_and_conflicting_fields(self):
        with fixture() as c:
            kd = c.cfg["project"]["knowledge_dir"]
            kd.mkdir(parents=True)
            state = "\n".join(line for line in STATE_12.splitlines() if not line.startswith("Active task:"))
            page = kd / "CURRENT_STATE.md"
            page.write_text(
                state.replace("demo-lab", "demo_project") + "\nEvidence SHA256: invalid\n", encoding="utf-8"
            )
            self.assertEqual(c.run_cli("state", "--brief", "--check")[0], 0)
            rc, report = c.run_cli("state", "--verify-evidence", "--check", "--brief")
            self.assertEqual(rc, 1)
            self.assertIn("artifact-invalid-pin", report)
            with page.open("a", encoding="utf-8") as fh:
                fh.write("Revision: 73\n")
            self.assertIn("duplicate-field", c.run_cli("state", "--check")[1])

    def test_open_expands_one_section_and_discloses_truncation(self):
        with fixture() as c:
            kd = c.cfg["project"]["knowledge_dir"]
            kd.mkdir(parents=True)
            (kd / "note.md").write_text(
                "## Answer\nkeyword\nsecond line\n" + "x" * 2100 + "\n## Other\nhidden", encoding="utf-8"
            )
            rc, out = c.run_cli("find", "--open", "keyword")
            self.assertEqual(rc, 0)
            self.assertIn("second line", out)
            self.assertIn("truncated", out)
            self.assertNotIn("hidden", out)
            self.assertNotEqual(c.run_cli("find", "--open", "--current", "keyword")[0], 0)

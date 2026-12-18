"""Synthetic D47 retrieval and citation-verification regressions."""

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_atlas import ROOT_DP, cx_call, cx_meta, cx_output, dump_jsonl, make_config  # noqa: E402
from test_cache import CL, CacheCase  # noqa: E402

from atlaslib.core import work_paths  # noqa: E402
from atlaslib.retrieval import (  # noqa: E402
    RetrievalError,
    compare_strategies,
    format_retrieval,
    retrieve,
    verify_citation,
)
from atlaslib.temporal import Fact, Retraction, append_event  # noqa: E402


class RetrievalTests(CacheCase):
    def setUp(self):
        super().setUp()
        self.knowledge = self.cfg["project"]["knowledge_dir"]
        self.knowledge.mkdir(parents=True, exist_ok=True)
        (self.tmp / "codex" / "sessions").mkdir(parents=True, exist_ok=True)

    def test_utf8_budget_exact_fit_and_token_boundaries(self):
        (self.knowledge / "policy.md").write_text("# Rules\nAmber caches 雪.\n", encoding="utf-8")
        report = retrieve(self.cfg, "amber cache", strategies="knowledge")
        self.assertEqual(report["matches"][0]["match"]["mode"], "lexical")
        size = len(format_retrieval(report).encode())
        self.assertEqual(retrieve(self.cfg, "amber cache", strategies="knowledge", budget=size), report)
        smaller = retrieve(self.cfg, "amber cache", strategies="knowledge", budget=size - 1)
        self.assertEqual(smaller["matches"], [])
        self.assertEqual(smaller["omitted_results"], 1)

    def test_batch_errors_retain_the_worker_diagnostic(self):
        from atlaslib.tool_results import ToolResultError, verify_tool_results

        with self.assertRaisesRegex(ToolResultError, "unique valid call IDs"):
            verify_tool_results(self.cfg, ["same", "same"])

    def test_combines_independent_strategies_and_respects_one_utf8_budget(self):
        (self.knowledge / "policy.md").write_text(
            "# Migration\n\nUse the precise amber cache migration route.\n", encoding="utf-8"
        )
        self.session(CL, ROOT_DP, [self._user("Use the precise amber cache migration route in sessions.")])
        self.assertEqual(self.run_cli("extract")[0], 0)

        compared = compare_strategies(self.cfg, "amber cache migration", budget=5000)
        individual = compared["individual"]
        combined = compared["combined"]
        self.assertLessEqual(len(json.dumps(compared, ensure_ascii=False).encode("utf-8")), 5000)
        self.assertTrue(individual["knowledge"]["matches"])
        self.assertTrue(individual["sessions"]["matches"])
        self.assertEqual(combined["strategies"], ["knowledge", "sessions"])
        self.assertGreaterEqual(len(combined["matches"]), 2)
        rendered = format_retrieval(combined, 5000)
        self.assertLessEqual(len(rendered.encode("utf-8")), 5000)
        self.assertIn("[file:", rendered)
        self.assertIn(f"[claude:{CL}#", rendered)

    def test_generated_file_and_exact_user_section_citations_round_trip(self):
        (self.knowledge / "policy.md").write_text("# Policy\nSearchable phrase.\n", encoding="utf-8")
        self.session(CL, ROOT_DP, [self._user("Exact current user marker.")])
        self.assertEqual(self.run_cli("extract")[0], 0)

        report = retrieve(self.cfg, "searchable phrase", strategies=("knowledge",))
        file_citation = report["matches"][0]["citation"]
        self.assertEqual(file_citation, "[file:knowledge/policy.md:2]")
        self.assertEqual(verify_citation(self.cfg, file_citation)["status"], "verified_current_source")
        self.assertEqual(verify_citation(self.cfg, "[claude:" + CL + "#1]")["status"], "verified_current_source")
        self.assertEqual(verify_citation(self.cfg, "[file:knowledge/policy.md:0]")["status"], "rejected")
        self.assertEqual(verify_citation(self.cfg, "[file:knowledge/policy.md:3]")["status"], "rejected")

    def test_file_citation_rejects_ambiguous_roots(self):
        first = self.tmp / "root-one"
        second = self.tmp / "root-two"
        first.mkdir()
        second.mkdir()
        (first / "policy.md").write_text("first\n", encoding="utf-8")
        (second / "policy.md").write_text("second\n", encoding="utf-8")
        cfg, _ = make_config(self.tmp / "ambiguous-atlas", roots=(str(first), str(second)))
        ambiguous = verify_citation(cfg, "[file:policy.md:1]")
        self.assertEqual(ambiguous["status"], "rejected")
        self.assertIn("ambiguous", ambiguous["reason"])

    def test_file_citation_rejects_a_redirected_configured_root(self):
        from atlaslib import retrieval

        root = self.tmp / "redirected-root"
        root.mkdir()
        (root / "policy.md").write_text("target\n", encoding="utf-8")
        cfg, _ = make_config(self.tmp / "redirect-atlas", roots=(str(root),))
        root_inode = root.lstat().st_ino
        with mock.patch.object(retrieval, "_is_redirect", side_effect=lambda info: info.st_ino == root_inode):
            redirected = retrieval._verify_file_citation(cfg, "[file:policy.md:1]")
        self.assertEqual(redirected["status"], "rejected")
        self.assertIn("redirect", redirected["reason"])

    def test_redirected_root_without_the_file_does_not_reject_a_valid_citation(self):
        # macOS: /home is a symlink, so a project root under it must not poison a citation found elsewhere.
        from atlaslib import retrieval

        root = self.tmp / "redirected-empty-root"
        root.mkdir()
        cfg, _ = make_config(self.tmp / "redirect-empty-atlas", roots=(str(root),))
        knowledge = Path(cfg["project"]["knowledge_dir"])
        knowledge.mkdir(parents=True, exist_ok=True)
        (knowledge / "policy.md").write_text("target\n", encoding="utf-8")
        root_inode = root.lstat().st_ino
        with mock.patch.object(retrieval, "_is_redirect", side_effect=lambda info: info.st_ino == root_inode):
            result = retrieval._verify_file_citation(cfg, "[file:policy.md:1]")
        self.assertEqual(result["status"], "verified_current_source", result)

    def test_file_citation_rejects_out_of_scope_absolute_paths(self):
        outside = self.tmp / "outside.md"
        outside.write_text("outside scope\n", encoding="utf-8")
        result = verify_citation(self.cfg, f"[file:{outside}:1]")
        self.assertEqual(result["status"], "rejected")

    def test_more_than_one_hundred_turns_in_one_session_are_ranked(self):
        turns = [self._user(f"bulk-search marker {index}") for index in range(101)]
        self.session(CL, ROOT_DP, turns)
        self.assertEqual(self.run_cli("extract")[0], 0)

        report = retrieve(self.cfg, "bulk-search marker", strategies=("sessions",))
        self.assertTrue(report["matches"])
        self.assertGreater(report["omitted_results"], 0)

    def test_same_stat_timestamp_change_does_not_verify_old_session_metadata(self):
        raw = self.session(CL, ROOT_DP, [self._user("Current marker amber cache.")])
        self.assertEqual(self.run_cli("extract")[0], 0)
        prior = raw.stat()
        raw.write_bytes(raw.read_bytes().replace(b"10:00:00.000Z", b"10:05:00.000Z"))
        os.utime(raw, ns=(prior.st_atime_ns, prior.st_mtime_ns))

        with self.assertRaisesRegex(RetrievalError, "metadata differs from its current source"):
            retrieve(self.cfg, "current marker", strategies=("sessions",))

    def test_replayed_handoff_is_not_searchable_and_live_user_evidence_is(self):
        from test_handoff import t3_inline, t3_message

        old = t3_message("user", "REPLAY_ONLY_CANARY use cobalt cache.")
        live = "LIVE_SUFFIX_CANARY use amber cache."
        self.session(CL, ROOT_DP, [self._user(t3_inline([old], live))])
        self.assertEqual(self.run_cli("extract")[0], 0)

        live_result = retrieve(self.cfg, "amber cache", strategies=("sessions",))
        old_result = retrieve(self.cfg, "cobalt", strategies=("sessions",))
        self.assertTrue(live_result["matches"])
        self.assertFalse(old_result["matches"])
        self.assertEqual(live_result["matches"][0]["session"]["source_role"], "USER")
        self.assertEqual(live_result["matches"][0]["session"]["boundary"], "D35")

    def test_tampered_condensed_text_is_rejected(self):
        self.session(CL, ROOT_DP, [self._user("Fresh migration policy for amber cache.")])
        self.assertEqual(self.run_cli("extract")[0], 0)
        row = self.index()[CL]
        condensed = self.tmp / row["condensed_path"]
        original = condensed.read_text(encoding="utf-8")
        condensed.write_text(original.replace("Fresh migration", "Stale migration"), encoding="utf-8")

        with self.assertRaisesRegex(RetrievalError, "tampered|differs from its current source"):
            retrieve(self.cfg, "stale migration", strategies=("sessions",))

    def test_same_stat_raw_rewrite_is_detected_by_reparse(self):
        raw = self.session(CL, ROOT_DP, [self._user("Current marker ember cache.")])
        self.assertEqual(self.run_cli("extract")[0], 0)
        prior = raw.stat()
        raw.write_bytes(raw.read_bytes().replace(b"ember", b"ivory"))
        os.utime(raw, ns=(prior.st_atime_ns, prior.st_mtime_ns))

        with self.assertRaisesRegex(RetrievalError, "differs from its current source"):
            retrieve(self.cfg, "ember cache", strategies=("sessions",))

    @staticmethod
    def _user(text):
        from test_atlas import cl_user

        return cl_user(text)

    def test_observation_route_checks_action_and_result_then_emits_no_bodies(self):
        sid = "d47-observation-session"
        (self.tmp / "claude" / "projects").mkdir(parents=True, exist_ok=True)
        source = self.tmp / "codex" / "sessions" / "2026" / "12" / "15" / f"rollout-2026-12-15T10-00-00-{sid}.jsonl"
        rows = [
            cx_meta(sid, cwd=ROOT_DP),
            cx_call("search", {"query": "search calibration"}, "action_match"),
            cx_output("private action result", "action_match"),
            cx_call("read", {"query": "unrelated"}, "result_match"),
            cx_output("search calibration result private", "result_match"),
        ]
        dump_jsonl(source, rows)
        stat_row = source.stat()
        index = work_paths(self.cfg)["sessions_index"]
        dump_jsonl(
            index,
            [
                {
                    "source": "codex",
                    "id": sid,
                    "short_id": sid[:13],
                    "kind": "root",
                    "cwd": ROOT_DP,
                    "raw_path": str(source),
                    "raw_size": stat_row.st_size,
                    "raw_mtime": stat_row.st_mtime,
                }
            ],
        )

        from atlaslib.observations import search_observations

        default_d43 = search_observations(self.cfg, "search calibration")
        self.assertNotIn("source_digest", json.dumps(default_d43))
        self.assertNotIn("action_query_match_count", json.dumps(default_d43))
        self.assertNotIn("result_query_match_count", json.dumps(default_d43))

        report = retrieve(self.cfg, "search calibration", strategies=("observations",))
        tools = [item["tool"]["call_id"] for item in report["matches"]]
        self.assertEqual(set(tools), {"action_match", "result_match"})
        self.assertEqual(report["matches"][0]["tool"]["match_focus"], "action")
        self.assertEqual(report["matches"][0]["tool"]["action_ref"], "line:2")
        self.assertEqual(report["matches"][0]["tool"]["result_ref"], "line:3")
        self.assertNotIn("private action result", json.dumps(report))
        self.assertFalse(report["diagnostics"]["observations"]["bodies_persisted"])
        self.assertEqual(report["diagnostics"]["observations"]["batch_verified"], 2)
        self.assertNotIn("source_digest", json.dumps(report))
        self.assertNotIn("private action result", (self.tmp / "work" / "tool-observations.json").read_text())

    def test_observation_digest_change_between_discovery_and_verification_fails_closed(self):
        from atlaslib import retrieval

        match = {
            "call_id": "call_123",
            "source": "codex",
            "session_id": "synthetic-session",
            "action_ref": "codex:synthetic-session line:2",
            "result_ref": "codex:synthetic-session line:3",
            "source_digest": "a" * 64,
            "rank_score": 1,
            "query_term_count": 2,
            "query_match_count": 2,
            "action_query_match_count": 2,
            "result_query_match_count": 1,
            "tool": "search",
            "result_kind": "text",
            "result_bytes": 20,
        }
        exact = {
            "call_123": {
                "status": "verified_current_source",
                "source": "codex",
                "session_id": "synthetic-session",
                "action_ref": match["action_ref"],
                "result_ref": match["result_ref"],
                "source_digest": "b" * 64,
            }
        }
        with (
            mock.patch.object(
                retrieval,
                "search_observations",
                return_value={"matches": [match], "suppressed_ambiguous": 0},
            ),
            mock.patch.object(retrieval, "verify_tool_results", return_value=exact),
        ):
            with self.assertRaisesRegex(RetrievalError, "source digest"):
                retrieval._observation_results(self.cfg, "search calibration")

    def test_tool_citation_verification_reuses_batch_cache_without_exposing_digest(self):
        from atlaslib import retrieval

        exact = {
            "call_123": {
                "status": "verified_current_source",
                "source": "codex",
                "session_id": "synthetic-session",
                "action_ref": "codex:synthetic-session line:2",
                "result_ref": "codex:synthetic-session line:3",
                "source_digest": "a" * 64,
                "claim_verified": False,
            }
        }
        cache = {}
        with mock.patch.object(retrieval, "verify_tool_results", return_value=exact) as verifier:
            checks = retrieval._verify_citations(
                self.cfg, ["[tool-result:call_123]"], allow_tool_scan=True, tool_cache=cache
            )
            repeated = retrieval._verify_citations(
                self.cfg, ["[tool-result:call_123]"], allow_tool_scan=True, tool_cache=cache
            )

        verifier.assert_called_once_with(self.cfg, ["call_123"])
        self.assertEqual(checks["[tool-result:call_123]"]["status"], "verified_current_source")
        self.assertEqual(checks, repeated)
        self.assertNotIn("source_digest", json.dumps(checks))

    def test_facts_retain_withdrawal_and_change_conflict_evidence(self):
        knowledge_file = self.knowledge / "fact-evidence.md"
        knowledge_file.write_text(
            "Original assertion.\nRetraction evidence.\nReplacement evidence.\n", encoding="utf-8"
        )
        ledger = self.knowledge / "temporal-facts.jsonl"
        append_event(
            ledger,
            Fact(
                id="release-old",
                subject="release channel",
                predicate="color",
                value="blue",
                recorded_at="2026-01-01T00:00:00Z",
                valid_from="2026-01-01T00:00:00Z",
                evidence_id="evidence-release-old",
                citation="[file:knowledge/fact-evidence.md:1]",
            ),
        )
        append_event(
            ledger,
            Retraction(
                id="release-withdrawal",
                target="release-old",
                recorded_at="2026-01-02T00:00:00Z",
                effective_at="2026-01-02T00:00:00Z",
                evidence_id="evidence-release-withdrawal",
                citation="[file:knowledge/fact-evidence.md:2]",
            ),
        )
        withdrawn = retrieve(
            self.cfg,
            "release channel",
            strategies=("facts",),
            as_of="2026-01-03T00:00:00Z",
            known_at="2026-01-03T00:00:00Z",
        )["matches"][0]
        self.assertEqual(withdrawn["payload"]["status"], "withdrawn")
        self.assertEqual(
            set(withdrawn["evidence_status"]["citations"]),
            {"[file:knowledge/fact-evidence.md:1]", "[file:knowledge/fact-evidence.md:2]"},
        )

        append_event(
            ledger,
            Fact(
                id="deploy-old",
                subject="deployment",
                predicate="state",
                value="staged",
                recorded_at="2026-01-01T00:00:00Z",
                valid_from="2026-01-01T00:00:00Z",
                evidence_id="evidence-deploy-old",
                citation="[file:knowledge/fact-evidence.md:1]",
            ),
        )
        append_event(
            ledger,
            Fact(
                id="deploy-new",
                subject="deployment",
                predicate="state",
                value="live",
                recorded_at="2026-01-02T00:00:00Z",
                valid_from="2026-01-02T00:00:00Z",
                evidence_id="evidence-deploy-new",
                citation="[file:knowledge/fact-evidence.md:3]",
                supersedes=("deploy-old",),
            ),
        )
        append_event(
            ledger,
            Retraction(
                id="deploy-retract",
                target="deploy-old",
                recorded_at="2026-01-02T00:00:00Z",
                effective_at="2026-01-02T00:00:00Z",
                evidence_id="evidence-deploy-retract",
                citation="[file:knowledge/fact-evidence.md:2]",
            ),
        )
        conflict = retrieve(
            self.cfg,
            "deployment state",
            strategies=("facts",),
            as_of="2026-01-03T00:00:00Z",
            known_at="2026-01-03T00:00:00Z",
        )["matches"][0]
        self.assertEqual(conflict["payload"]["status"], "conflict")
        self.assertTrue(conflict["payload"]["change_conflicts"])
        self.assertEqual(
            set(conflict["evidence_status"]["citations"]),
            {
                "[file:knowledge/fact-evidence.md:1]",
                "[file:knowledge/fact-evidence.md:2]",
                "[file:knowledge/fact-evidence.md:3]",
            },
        )

    def test_facts_preserve_conflicts_and_verify_only_supported_citation_targets(self):
        from atlaslib.temporal import LEDGER_NAME

        cited = self.knowledge / "decision.md"
        cited.write_text("# Release channel\nThe reviewed source exists.\n", encoding="utf-8")
        citation = "[file:decision.md#release-channel]"
        ledger = self.knowledge / LEDGER_NAME
        for fact_id, value in (("channel-blue", "blue"), ("channel-green", "green")):
            append_event(
                ledger,
                Fact(
                    id=fact_id,
                    subject="release channel",
                    predicate="color",
                    value=value,
                    recorded_at="2026-01-01T00:00:00Z",
                    valid_from="2026-01-01T00:00:00Z",
                    evidence_id=f"evidence-{fact_id}",
                    citation=citation,
                ),
            )

        report = retrieve(
            self.cfg,
            "release channel",
            strategies=("facts",),
            as_of="2026-02-01T00:00:00Z",
            known_at="2026-02-01T00:00:00Z",
        )
        group = report["matches"][0]
        self.assertEqual(group["payload"]["status"], "conflict")
        self.assertEqual(group["temporal"]["scope"], {"task": None, "branch": None})
        self.assertEqual(group["evidence_status"]["status"], "verified_current_source")
        self.assertEqual(group["claim_status"], "unverified")
        self.assertEqual(verify_citation(self.cfg, "[file:missing.md]")["status"], "rejected")
        self.assertEqual(verify_citation(self.cfg, "[codex:manual-citation 2026-01-01]")["status"], "rejected")

    def test_facts_do_not_scan_tool_transcripts_without_explicit_permission(self):
        ledger = self.knowledge / "temporal-facts.jsonl"
        append_event(
            ledger,
            Fact(
                id="tool-citation-fact",
                subject="tool lookup",
                predicate="result",
                value="found",
                recorded_at="2026-01-01T00:00:00Z",
                valid_from="2026-01-01T00:00:00Z",
                evidence_id="tool-evidence",
                citation="[tool-result:call_123]",
            ),
        )
        result = retrieve(
            self.cfg,
            "tool lookup",
            strategies=("facts",),
            as_of="2026-01-02T00:00:00Z",
        )["matches"][0]
        self.assertEqual(result["evidence_status"]["status"], "unverified")
        reason = result["evidence_status"]["citations"]["[tool-result:call_123]"]["reason"]
        self.assertIn("explicit observation permission", reason)

    def test_facts_search_content_not_json_schema_keys_and_options_are_not_ignored(self):
        ledger = self.knowledge / "temporal-facts.jsonl"
        append_event(
            ledger,
            Fact(
                id="schema-key-fact",
                subject="deployment",
                predicate="state",
                value="ready",
                recorded_at="2026-01-01T00:00:00Z",
                valid_from="2026-01-01T00:00:00Z",
                evidence_id="schema-key-evidence",
                citation="[file:missing.md]",
            ),
        )
        no_schema_hit = retrieve(
            self.cfg,
            "scope evidence validity",
            strategies=("facts",),
            as_of="2026-01-02T00:00:00Z",
        )
        self.assertFalse(no_schema_hit["matches"])
        with self.assertRaisesRegex(RetrievalError, "require the facts strategy"):
            retrieve(self.cfg, "deployment", task="task-1")

        rejected = retrieve(
            self.cfg,
            "deployment state",
            strategies=("facts",),
            as_of="2026-01-02T00:00:00Z",
        )["matches"][0]
        self.assertEqual(rejected["evidence_status"]["status"], "rejected")

    def test_cli_tool_search_is_opt_in(self):
        (self.knowledge / "policy.md").write_text("# Policy\n\nSearchable phrase.\n", encoding="utf-8")
        rc, output = self.run_cli("retrieve", "searchable", "phrase", "--strategy", "knowledge")
        self.assertEqual(rc, 0, output)
        self.assertNotIn("observations", json.loads(output)["strategies"])
        self.assertFalse((self.tmp / "work" / "tool-observations.json").exists())


if __name__ == "__main__":
    unittest.main()

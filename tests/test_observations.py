"""Synthetic regressions for incremental compact observations (D43)."""

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))

from test_atlas import (  # noqa: E402
    OTHER_CWD,
    ROOT_DP,
    TempAtlasCase,
    cl_block,
    cl_tool_result,
    cx_call,
    cx_meta,
    cx_output,
    dump_jsonl,
)

from atlaslib import tool_results as d42  # noqa: E402
from atlaslib.cli import main  # noqa: E402
from atlaslib.core import work_paths  # noqa: E402
from atlaslib.observations import (  # noqa: E402
    STORE_NAME,
    _refresh_impl,
    read_observations,
    search_observations,
    update_observations,
)
from atlaslib.tool_results import ToolResultError, _retrieve_tool_result_impl, retrieve_tool_result  # noqa: E402


def indexed_row(source, session_id, cwd, path, *, start="2026-12-13T10:00:00.000Z"):
    file_stat = path.stat()
    return {
        "source": source,
        "id": session_id,
        "short_id": session_id[:13],
        "kind": "root",
        "cwd": cwd,
        "raw_path": str(path),
        "raw_size": file_stat.st_size,
        "raw_mtime": file_stat.st_mtime,
        "start": start,
        "end": start,
    }


class ObservationTests(TempAtlasCase):
    def setUp(self):
        super().setUp()
        self.index = work_paths(self.cfg)["sessions_index"]
        (self.tmp / "codex" / "sessions").mkdir(parents=True, exist_ok=True)
        (self.tmp / "claude" / "projects").mkdir(parents=True, exist_ok=True)

    @property
    def store_path(self):
        return work_paths(self.cfg)["work"] / STORE_NAME

    def write_index(self, rows):
        dump_jsonl(self.index, rows)

    def codex_session(self, sid, call_id, action_text, result, *, cwd=ROOT_DP):
        path = self.tmp / "codex" / "sessions" / "2026" / "12" / "13" / f"rollout-2026-12-13T10-00-00-{sid}.jsonl"
        records = [cx_meta(sid, cwd=cwd), cx_call("Bash", {"command": action_text}, call_id)]
        records.append(cx_output(result, call_id))
        dump_jsonl(path, records)
        return path

    def claude_session(self, sid, call_id, action_text, result, *, explicit_error=None):
        folder = self.tmp / "claude" / "projects" / "demo-project"
        path = folder / f"{sid}.jsonl"
        action = cl_block(
            {
                "type": "tool_use",
                "id": call_id,
                "name": "Read",
                "input": {"file_path": action_text},
            },
            mid="msg_action",
        )
        tool_result = cl_tool_result(result, {"exit_code": 0})
        tool_result["message"]["content"][0]["tool_use_id"] = call_id
        if explicit_error is not None:
            tool_result["message"]["content"][0]["is_error"] = explicit_error
        dump_jsonl(path, [action, tool_result])
        return path

    def test_update_privacy_reuse_and_exact_search_round_trip(self):
        sid = "codex-observe-001"
        call_id = "call_permission_17"
        path = self.codex_session(
            sid,
            call_id,
            "protocol calibration PRIVATE_COMMAND_CANARY",
            {
                "exit_code": 17,
                "error": "permission denied",
                "diagnostic": "PRIVATE_RESULT_CANARY",
            },
        )
        self.write_index([indexed_row("codex", sid, ROOT_DP, path)])

        first = update_observations(self.cfg)
        stored = self.store_path.read_bytes()
        second = update_observations(self.cfg)
        self.assertEqual(first["rebuilt_sessions"], 1)
        self.assertEqual(second["reused_sessions"], 1)
        self.assertEqual(second["rebuilt_sessions"], 0)
        self.assertEqual(self.store_path.read_bytes(), stored)

        persisted = stored.decode("utf-8")
        self.assertNotIn("PRIVATE_COMMAND_CANARY", persisted)
        self.assertNotIn("PRIVATE_RESULT_CANARY", persisted)
        self.assertNotIn(str(path), persisted)
        observation = read_observations(self.cfg)["observations"][0]
        self.assertEqual(observation["call_id"], call_id)
        self.assertEqual(observation["error_flag"], "error_observed")
        self.assertEqual(observation["exit_status"], 17)
        self.assertGreater(observation["result_bytes"], 0)

        found = search_observations(self.cfg, "protocol calibration")
        self.assertEqual(found["matches"][0]["call_id"], call_id)
        self.assertEqual(found["matches"][0]["query_match_count"], 2)
        self.assertNotIn("PRIVATE_COMMAND_CANARY", json.dumps(found))
        self.assertNotIn("PRIVATE_RESULT_CANARY", json.dumps(found))
        exact = retrieve_tool_result(self.cfg, call_id)
        self.assertEqual(exact["session_id"], sid)
        self.assertEqual(exact["result"]["value"]["exit_code"], 17)
        self.assertEqual(exact["result"]["value"]["diagnostic"], "PRIVATE_RESULT_CANARY")

    def test_long_query_ranks_rare_action_tokens_over_a_noisy_result_distractor(self):
        primary = self.codex_session(
            "codex-rank-primary-012",
            "call_primary_rank",
            "ADC drift sample 7.1 chamber pressure baseline dataset calibration ClampZX sensor ID_4",
            "short status",
        )
        distractor_body = (
            "ADC drift sample chamber pressure baseline dataset calibration sensor id 4 target alignment " * 600
        )
        distractor = self.codex_session(
            "codex-rank-distractor-013", "call_distractor_rank", "run report", distractor_body
        )
        baseline = self.codex_session(
            "codex-rank-baseline-014",
            "call_baseline_rank",
            "ADC drift sample chamber pressure baseline dataset calibration sensor",
            "target alignment complete",
        )
        self.write_index(
            [
                indexed_row("codex", "codex-rank-primary-012", ROOT_DP, primary, start="2026-12-13T10:00:00Z"),
                indexed_row("codex", "codex-rank-distractor-013", ROOT_DP, distractor, start="2026-12-13T09:00:00Z"),
                indexed_row("codex", "codex-rank-baseline-014", ROOT_DP, baseline, start="2026-12-13T08:00:00Z"),
            ]
        )
        query = (
            "Please find the ADC drift for sample 7.1 in chamber pressure baseline dataset calibration using "
            "ClampZX sensor ID_4 before target alignment fails during repeated acquisitions"
        )

        report = search_observations(self.cfg, query, limit=5)

        self.assertGreater(report["matches"][0]["query_term_count"], 16)
        self.assertEqual(report["matches"][0]["call_id"], "call_primary_rank")
        scores = {match["call_id"]: match["rank_score"] for match in report["matches"]}
        self.assertGreater(scores["call_primary_rank"], scores["call_distractor_rank"])

    def test_mixed_case_identifier_unicode_and_single_digit_result_search(self):
        identifier = self.codex_session("codex-identifier-015", "call_identifier", "Load SampleID_0042", "complete")
        result_only = self.codex_session("codex-unicode-016", "call_unicode", "read notes", "ΔΟΚΙΜΉ section 7")
        self.write_index(
            [
                indexed_row("codex", "codex-identifier-015", ROOT_DP, identifier),
                indexed_row("codex", "codex-unicode-016", ROOT_DP, result_only),
            ]
        )

        identifier_hit = search_observations(self.cfg, "sample id 0042")
        self.assertEqual(identifier_hit["matches"][0]["call_id"], "call_identifier")

        unicode_hit = search_observations(self.cfg, "δοκιμή 7")
        self.assertEqual(unicode_hit["matches"][0]["call_id"], "call_unicode")
        self.assertEqual(unicode_hit["matches"][0]["query_match_count"], 2)

        digit_hit = search_observations(self.cfg, "7")
        self.assertEqual(digit_hit["matches"][0]["call_id"], "call_unicode")

    def test_warm_read_hashes_without_json_reparse_and_d42_lookup_does_not_hash(self):
        sid = "codex-warm-017"
        path = self.codex_session(sid, "call_warm", "verify stable record", "verified")
        self.write_index([indexed_row("codex", sid, ROOT_DP, path)])
        _refresh_impl(self.cfg, "update")

        with (
            mock.patch.object(d42, "_read_transcript", side_effect=AssertionError("warm path reparsed source")),
            mock.patch.object(d42, "_digest_transcript", wraps=d42._digest_transcript) as digest,
        ):
            report = _refresh_impl(self.cfg, "read")
        self.assertEqual(report["reused_sessions"], 1)
        digest.assert_called_once()

        with mock.patch.object(d42.hashlib, "sha256", side_effect=AssertionError("D42 hashed its source")):
            exact = _retrieve_tool_result_impl(self.cfg, "call_warm")
        self.assertEqual(exact["session_id"], sid)

    def test_cached_summary_integrity_failure_is_visible_and_not_overwritten(self):
        sid = "codex-tamper-018"
        path = self.codex_session(sid, "call_tamper", "inspect clean summary", "no body stored")
        self.write_index([indexed_row("codex", sid, ROOT_DP, path)])
        update_observations(self.cfg)
        stored = json.loads(self.store_path.read_text(encoding="utf-8"))
        stored["sessions"][0]["calls"][0]["tool"] = "Altered"
        tampered = json.dumps(stored, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
        self.store_path.write_bytes(tampered)

        with self.assertRaisesRegex(ToolResultError, "integrity check"):
            read_observations(self.cfg)
        self.assertEqual(self.store_path.read_bytes(), tampered)

    def test_legacy_v1_cache_is_rebuilt_before_reuse(self):
        sid = "codex-legacy-019"
        path = self.codex_session(sid, "call_legacy", "refresh cached sample", "ready")
        self.write_index([indexed_row("codex", sid, ROOT_DP, path)])
        update_observations(self.cfg)
        current = json.loads(self.store_path.read_text(encoding="utf-8"))
        legacy = {
            "schema": "researchatlas.observations.v1",
            "scope_id": current["scope_id"],
            "sessions": [
                {key: value for key, value in session.items() if key not in {"provenance_digest", "summary_digest"}}
                for session in current["sessions"]
            ],
        }
        self.store_path.write_text(json.dumps(legacy, sort_keys=True, separators=(",", ":")), encoding="utf-8")

        refreshed = update_observations(self.cfg)

        self.assertEqual(refreshed["rebuilt_sessions"], 1)
        self.assertEqual(
            json.loads(self.store_path.read_text(encoding="utf-8"))["schema"], "researchatlas.observations.v2"
        )

    def test_search_finds_claude_and_keeps_unknown_error_distinct_from_success(self):
        sid = "claude-observe-002"
        call_id = "claude_call_2026"
        path = self.claude_session(sid, call_id, "assay compliance report", "audit evidence available")
        self.write_index([indexed_row("claude", sid, ROOT_DP, path)])

        report = search_observations(self.cfg, "assay compliance")

        self.assertEqual(len(report["matches"]), 1)
        self.assertEqual(report["matches"][0]["source"], "claude")
        self.assertEqual(report["matches"][0]["error_flag"], "unknown")
        self.assertEqual(report["matches"][0]["exit_status"], 0)
        exact = retrieve_tool_result(self.cfg, call_id)
        self.assertEqual(exact["result"]["value"], "audit evidence available")

    def test_explicit_claude_error_flag_is_recorded_without_body(self):
        sid = "claude-error-003"
        path = self.claude_session(sid, "claude_call_error", "instrument timeout audit", "failed", explicit_error=True)
        self.write_index([indexed_row("claude", sid, ROOT_DP, path)])

        report = update_observations(self.cfg)

        self.assertEqual(report["stored_observations"], 1)
        self.assertEqual(read_observations(self.cfg)["observations"][0]["error_flag"], "error_observed")

    def test_duplicate_call_ids_are_suppressed_for_exact_lookup(self):
        first = self.codex_session("codex-duplicate-004", "call_duplicate", "alpha measurement", "alpha result")
        second = self.codex_session("codex-duplicate-005", "call_duplicate", "alpha measurement", "other result")
        self.write_index(
            [
                indexed_row("codex", "codex-duplicate-004", ROOT_DP, first, start="2026-12-13T09:00:00Z"),
                indexed_row("codex", "codex-duplicate-005", ROOT_DP, second, start="2026-12-13T10:00:00Z"),
            ]
        )

        report = search_observations(self.cfg, "alpha measurement")

        self.assertEqual(report["matches"], [])
        self.assertEqual(report["suppressed_ambiguous"], 1)
        with self.assertRaises(ToolResultError):
            retrieve_tool_result(self.cfg, "call_duplicate")

    def test_same_size_same_mtime_rewrite_is_detected_and_removed_history_is_purged(self):
        sid = "codex-change-006"
        path = self.codex_session(sid, "call_change", "run calibration", "metrics ready")
        row = indexed_row("codex", sid, ROOT_DP, path)
        self.write_index([row])
        update_observations(self.cfg)
        old_store = json.loads(self.store_path.read_text(encoding="utf-8"))
        old_stat = path.stat()

        raw = path.read_bytes()
        changed = raw.replace(b"metrics ready", b"metrics error")
        self.assertEqual(len(raw), len(changed))
        path.write_bytes(changed)
        os.utime(path, ns=(old_stat.st_atime_ns, old_stat.st_mtime_ns))
        rebuilt = update_observations(self.cfg)
        new_store = json.loads(self.store_path.read_text(encoding="utf-8"))
        self.assertEqual(rebuilt["rebuilt_sessions"], 1)
        self.assertNotEqual(old_store["sessions"][0]["source_digest"], new_store["sessions"][0]["source_digest"])

        self.write_index([])
        removed = update_observations(self.cfg)
        self.assertEqual(removed["removed_sessions"], 1)
        self.assertEqual(read_observations(self.cfg)["observations"], [])

    def test_excluded_and_cross_project_sessions_do_not_leak(self):
        included = self.codex_session("codex-included-007", "call_included", "temperature sensor", "21 C")
        excluded = self.codex_session("codex-excluded-008", "call_excluded", "temperature sensor", "99 C")
        self.write_index(
            [
                indexed_row("codex", "codex-included-007", ROOT_DP, included),
                indexed_row("codex", "codex-excluded-008", ROOT_DP, excluded),
            ]
        )
        self.cfg["project"]["exclude_ids"] = ["codex-excluded-"]
        update_observations(self.cfg)
        self.assertEqual([row["call_id"] for row in read_observations(self.cfg)["observations"]], ["call_included"])

        other = dict(self.cfg)
        other["project"] = dict(self.cfg["project"])
        other["project"]["roots"] = [OTHER_CWD]
        other["project"]["exclude_ids"] = []
        foreign = read_observations(other)
        self.assertEqual(foreign["observations"], [])
        self.assertNotIn("call_included", self.store_path.read_text(encoding="utf-8"))

        base_again = read_observations(self.cfg)
        self.assertEqual([row["call_id"] for row in base_again["observations"]], ["call_included"])
        self.cfg["project"]["exclude_ids"] = ["codex-"]
        excluded_now = update_observations(self.cfg)
        self.assertEqual(excluded_now["removed_sessions"], 1)
        self.assertEqual(read_observations(self.cfg)["observations"], [])

    def test_stale_or_malformed_source_fails_without_replacing_previous_index(self):
        sid = "codex-failclosed-009"
        path = self.codex_session(sid, "call_safe", "review source limits", "bounded")
        self.write_index([indexed_row("codex", sid, ROOT_DP, path)])
        update_observations(self.cfg)
        previous = self.store_path.read_bytes()

        with path.open("ab") as stream:
            stream.write(b"\n")
        with self.assertRaises(ToolResultError):
            update_observations(self.cfg)
        self.assertEqual(self.store_path.read_bytes(), previous)

        path.write_bytes(b"{malformed json}\n")
        self.write_index([indexed_row("codex", sid, ROOT_DP, path)])
        with self.assertRaises(ToolResultError):
            update_observations(self.cfg)
        self.assertEqual(self.store_path.read_bytes(), previous)

    def test_interrupted_publication_keeps_the_previous_complete_index(self):
        sid = "codex-interrupt-010"
        path = self.codex_session(sid, "call_interrupt", "inspect stable data", "first")
        self.write_index([indexed_row("codex", sid, ROOT_DP, path)])
        update_observations(self.cfg)
        previous = self.store_path.read_bytes()

        path.write_bytes(path.read_bytes().replace(b"first", b"other"))
        self.write_index([indexed_row("codex", sid, ROOT_DP, path)])
        with mock.patch("atlaslib.observations.os.replace", side_effect=OSError("interrupted")):
            with self.assertRaises(ToolResultError):
                _refresh_impl(self.cfg, "update")
        self.assertEqual(self.store_path.read_bytes(), previous)
        self.assertEqual(list(self.store_path.parent.glob(".tool-observations-*.tmp")), [])

    def test_cli_search_refreshes_extraction_and_returns_compact_json(self):
        sid = "codex-cli-011"
        path = self.codex_session(sid, "call_cli", "spectrometer baseline", "stable reading")
        self.write_index([indexed_row("codex", sid, ROOT_DP, path)])
        output = io.StringIO()
        with (
            mock.patch("atlaslib.extract.cmd_extract", return_value=None) as extract,
            contextlib.redirect_stdout(output),
        ):
            status = main(["--config", str(self.cfg_path), "observations", "search", "spectrometer", "baseline"])
        self.assertEqual(status, 0)
        extract.assert_called_once()
        report = json.loads(output.getvalue())
        self.assertEqual(report["matches"][0]["call_id"], "call_cli")
        self.assertNotIn("stable reading", output.getvalue())

    def test_cli_discovers_new_sessions_and_returns_exact_result_without_manual_extract(self):
        def run(*args):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                status = main(["--config", str(self.cfg_path), *args])
            self.assertEqual(status, 0)
            return json.loads(output.getvalue())

        self.codex_session("cli-first", "call_old", "inspect chamber elsewhere 7", "chamber 7")
        self.assertEqual(run("observations", "update")["stored_observations"], 1)
        self.codex_session("cli-second", "call_new", "calibrate chamber 7", "ready")
        hits = run("observations", "search", "chamber 7")
        self.assertEqual({row["call_id"] for row in hits["matches"]}, {"call_old", "call_new"})
        found = run("observations", "search", "calibrate chamber 7", "--limit", "1")
        self.assertEqual(found["stored_observations"], 2)
        self.assertEqual(found["matches"][0]["call_id"], "call_new")
        exact = run("tool-result", "--call-id", found["matches"][0]["call_id"])
        self.assertEqual(exact["result"]["value"], "ready")


if __name__ == "__main__":
    unittest.main()

"""Synthetic regression tests for opt-in exact tool-result retrieval (D42)."""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from test_atlas import (  # noqa: E402
    OTHER_CWD,
    ROOT_DP,
    TempAtlasCase,
    cl_block,
    cl_text,
    cx_call,
    cx_meta,
    cx_output,
    dump_jsonl,
)

from atlaslib.cli import main  # noqa: E402
from atlaslib.core import work_paths  # noqa: E402
from atlaslib.tool_results import ToolResultError, format_tool_result, retrieve_tool_result  # noqa: E402


def tool_row(source, session_id, cwd, path, kind="root"):
    stat = path.stat()
    return {
        "source": source,
        "id": session_id,
        "short_id": session_id[:13],
        "kind": kind,
        "cwd": cwd,
        "raw_path": str(path),
        "raw_size": stat.st_size,
        "raw_mtime": stat.st_mtime,
    }


class ToolResultTests(TempAtlasCase):
    def setUp(self):
        super().setUp()
        self.index = work_paths(self.cfg)["sessions_index"]
        (self.tmp / "codex" / "sessions").mkdir(parents=True, exist_ok=True)
        (self.tmp / "claude" / "projects").mkdir(parents=True, exist_ok=True)

    def write_index(self, rows):
        dump_jsonl(self.index, rows)

    def codex_session(self, sid, records, cwd=ROOT_DP):
        path = self.tmp / "codex" / "sessions" / "2026" / "12" / "13" / f"rollout-2026-12-13T10-00-00-{sid}.jsonl"
        dump_jsonl(path, [cx_meta(sid, cwd=cwd), *records])
        return path

    def test_codex_exact_pair_and_observed_identifier_link_are_project_scoped(self):
        sid = "codex-result-001"
        path = self.codex_session(
            sid,
            [
                cx_call("search", {"query": "find run_0427"}, "call_prior"),
                cx_output("Found run_0427 in the report.", "call_prior"),
                cx_call("read", {"run_id": "run_0427"}, "call_target"),
                cx_output("Exact result: α\nline two", "call_target"),
            ],
        )
        outside = self.codex_session(
            "codex-other-001",
            [cx_call("read", {"secret": "OUTSIDE_PROJECT_CANARY"}, "call_target"), cx_output("OUTSIDE", "call_target")],
            cwd=OTHER_CWD,
        )
        rows = [tool_row("codex", sid, ROOT_DP, path), tool_row("codex", "codex-other-001", OTHER_CWD, outside)]
        self.write_index(rows)
        before = self.index.read_bytes()

        report = retrieve_tool_result(self.cfg, "call_target")

        self.assertEqual(report["source"], "codex")
        self.assertEqual(report["session_id"], sid)
        self.assertEqual(report["action"]["tool"], "read")
        self.assertEqual(report["result"]["value"], "Exact result: α\nline two")
        self.assertIn("codex:codex-result-001 line:4", report["action_ref"])
        self.assertEqual(len(report["causal_dependencies"]["observed_links"]), 1)
        self.assertEqual(report["causal_dependencies"]["coverage"], "complete")
        observed = report["causal_dependencies"]["observed_links"][0]
        self.assertEqual(observed["identifier"], ["run_0427"])
        self.assertIn("line:3", observed["result_ref"])
        self.assertEqual(report["causal_dependencies"]["inferred_candidates"], [])
        self.assertNotIn("OUTSIDE_PROJECT_CANARY", json.dumps(report))
        self.assertEqual(self.index.read_bytes(), before)

    def test_codex_inferred_overlap_is_separate_from_observed_links(self):
        sid = "codex-cause-002"
        path = self.codex_session(
            sid,
            [
                cx_call("search", {"query": "pilot"}, "call_words"),
                cx_output("The pipeline calibration uses protein values.", "call_words"),
                cx_call("read", {"query": "pipeline calibration protein"}, "call_target"),
                cx_output("done", "call_target"),
            ],
        )
        self.write_index([tool_row("codex", sid, ROOT_DP, path)])

        report = retrieve_tool_result(self.cfg, "call_target")

        self.assertEqual(report["causal_dependencies"]["observed_links"], [])
        inferred = report["causal_dependencies"]["inferred_candidates"]
        self.assertEqual(len(inferred), 1)
        self.assertEqual(inferred[0]["relation"], "inferred_lexical_overlap")
        self.assertEqual(inferred[0]["overlap"], ["calibration", "pipeline", "protein"])
        self.assertIn("line:3", inferred[0]["result_ref"])

    def test_codex_custom_tool_result_shape_is_supported(self):
        sid = "codex-custom-003"
        custom_action = {
            "type": "response_item",
            "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "custom_3", "input": "pwd"},
        }
        custom_result = {
            "type": "response_item",
            "payload": {"type": "custom_tool_call_output", "call_id": "custom_3", "output": {"stdout": "dir"}},
        }
        path = self.codex_session(sid, [custom_action, custom_result])
        self.write_index([tool_row("codex", sid, ROOT_DP, path)])

        report = retrieve_tool_result(self.cfg, "custom_3")

        self.assertEqual(report["action"], {"tool": "exec", "input": "pwd"})
        self.assertEqual(report["result"]["value"], {"stdout": "dir"})

    def test_later_duplicate_prior_call_invalidates_an_observed_link(self):
        sid = "codex-cause-004"
        path = self.codex_session(
            sid,
            [
                cx_call("search", {"query": "run_0427"}, "call_prior"),
                cx_output("Found run_0427", "call_prior"),
                cx_call("read", {"run_id": "run_0427"}, "call_target"),
                cx_output("done", "call_target"),
                cx_call("search-again", {}, "call_prior"),
                cx_output("second result", "call_prior"),
            ],
        )
        self.write_index([tool_row("codex", sid, ROOT_DP, path)])

        report = retrieve_tool_result(self.cfg, "call_target")

        self.assertEqual(report["causal_dependencies"]["observed_links"], [])

    def test_claude_tool_use_and_tool_result_are_paired_by_exact_provider_id(self):
        sid = "claude-session-002"
        path = self.tmp / "claude" / "projects" / "project-key" / f"{sid}.jsonl"
        records = [
            {"type": "user", "cwd": ROOT_DP, "message": {"role": "user", "content": "inspect it"}},
            cl_text("checking"),
            cl_block({"type": "tool_use", "id": "toolu_target", "name": "Read", "input": {"file_path": "notes.txt"}}),
            {
                "type": "user",
                "cwd": ROOT_DP,
                "message": {
                    "role": "user",
                    "content": [{"type": "tool_result", "tool_use_id": "toolu_target", "content": "exact α output"}],
                },
                "toolUseResult": {"stdout": "exact α output", "stderr": ""},
            },
        ]
        dump_jsonl(path, records)
        self.write_index([tool_row("claude", sid, ROOT_DP, path)])

        report = retrieve_tool_result(self.cfg, "toolu_target")

        self.assertEqual(report["source"], "claude")
        self.assertEqual(report["action"]["tool"], "Read")
        self.assertEqual(report["action"]["input"], {"file_path": "notes.txt"})
        self.assertEqual(report["result"]["value"], "exact α output")
        self.assertEqual(report["result"]["toolUseResult"], {"stdout": "exact α output", "stderr": ""})
        self.assertIn("block:0", report["action_ref"])
        self.assertIn("block:0", report["result_ref"])

    def test_claude_subagent_lookup_validates_scoped_identity(self):
        owner, aid = "owning-session", "abc123def"
        sid = f"{aid}.{owner}"
        path = self.tmp / "claude" / "projects" / "project-key" / owner / "subagents" / f"agent-{aid}.jsonl"
        dump_jsonl(
            path,
            [
                {
                    "type": "user",
                    "cwd": ROOT_DP,
                    "sessionId": owner,
                    "message": {"role": "user", "content": "inspect it"},
                },
                cl_block({"type": "tool_use", "id": "toolu_child", "name": "Read", "input": {}}),
                {
                    "type": "user",
                    "message": {
                        "role": "user",
                        "content": [{"type": "tool_result", "tool_use_id": "toolu_child", "content": "result"}],
                    },
                },
            ],
        )
        row = tool_row("claude", sid, ROOT_DP, path, kind="subagent")
        row.update(agent_id=aid, owner_session_id=owner)
        self.write_index([row])
        self.assertIn(f"claude:{sid} ", retrieve_tool_result(self.cfg, "toolu_child")["action_ref"])
        self.write_index([dict(row, owner_session_id="another-session")])
        with self.assertRaisesRegex(ToolResultError, "does not match its owning session"):
            retrieve_tool_result(self.cfg, "toolu_child")

    def test_same_call_id_in_multiple_project_sessions_fails_closed(self):
        rows = []
        for sid in ("codex-ambiguous-01", "codex-ambiguous-02"):
            path = self.codex_session(sid, [cx_call("read", {}, "call_repeat"), cx_output("x", "call_repeat")])
            rows.append(tool_row("codex", sid, ROOT_DP, path))
        self.write_index(rows)

        with self.assertRaisesRegex(ToolResultError, "multiple indexed project sessions"):
            retrieve_tool_result(self.cfg, "call_repeat")

    def test_configured_excluded_session_is_not_searched(self):
        sid = "codex-excluded-01"
        path = self.codex_session(sid, [cx_call("read", {}, "call_excluded"), cx_output("secret", "call_excluded")])
        self.write_index([tool_row("codex", sid, ROOT_DP, path)])
        cfg = self.cfg | {"project": self.cfg["project"] | {"exclude_ids": ["codex-excluded"]}}

        with self.assertRaisesRegex(ToolResultError, "no matching action/result pair"):
            retrieve_tool_result(cfg, "call_excluded")

    def test_duplicate_actions_missing_results_and_reversed_events_fail_closed(self):
        cases = (
            [cx_call("read", {}, "call_bad"), cx_call("read", {}, "call_bad"), cx_output("x", "call_bad")],
            [cx_call("read", {}, "call_bad")],
            [cx_output("x", "call_bad"), cx_call("read", {}, "call_bad")],
        )
        for number, records in enumerate(cases):
            with self.subTest(number=number):
                sid = f"codex-invalid-{number}"
                path = self.codex_session(sid, records)
                self.write_index([tool_row("codex", sid, ROOT_DP, path)])
                with self.assertRaises(ToolResultError):
                    retrieve_tool_result(self.cfg, "call_bad")

    def test_mixed_tool_families_and_changed_codex_scope_fail_closed(self):
        sid = "codex-mixed"
        wrong = cx_output("wrong family", "call_target")
        wrong["payload"]["type"] = "custom_tool_call_output"
        for record in [wrong, cx_meta("other"), {"type": "turn_context", "payload": {"cwd": OTHER_CWD}}]:
            with self.subTest(record=record):
                records = [cx_call("read", {}, "call_target"), record]
                if record is not wrong:
                    records.append(cx_output("outside", "call_target"))
                path = self.codex_session(sid, records)
                self.write_index([tool_row("codex", sid, ROOT_DP, path)])
                with self.assertRaises(ToolResultError):
                    retrieve_tool_result(self.cfg, "call_target")

    def test_claude_record_identity_role_and_scope_are_checked_after_header(self):
        sid = "claude-mixed"
        path = self.tmp / "claude" / "projects" / "project-key" / f"{sid}.jsonl"
        action = cl_block({"type": "tool_use", "name": "Read", "id": "call_target", "input": {}})
        result = {"type": "tool_result", "tool_use_id": "call_target", "content": "outside"}
        user = {"type": "user", "message": {"role": "user", "content": [result]}}
        for update in [{"sessionId": "different"}, {"cwd": OTHER_CWD}, {"type": "assistant"}]:
            with self.subTest(update=update):
                dump_jsonl(path, [action, user | update])
                self.write_index([tool_row("claude", sid, ROOT_DP, path)])
                with self.assertRaises(ToolResultError):
                    retrieve_tool_result(self.cfg, "call_target")

    def test_stale_mismatched_and_malformed_sources_fail_closed(self):
        sid = "codex-stale-001"
        path = self.codex_session(sid, [cx_call("read", {}, "call_stale"), cx_output("x", "call_stale")])
        row = tool_row("codex", sid, ROOT_DP, path)
        path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        self.write_index([row])
        with self.assertRaisesRegex(ToolResultError, "stale"):
            retrieve_tool_result(self.cfg, "call_stale")

        path = self.codex_session(
            "codex-mismatch-01", [cx_call("read", {}, "call_stale"), cx_output("x", "call_stale")]
        )
        row = tool_row("codex", "codex-mismatch-01", ROOT_DP, path)
        path.write_text(
            path.read_text(encoding="utf-8").replace(ROOT_DP, OTHER_CWD),
            encoding="utf-8",
        )
        row = tool_row("codex", "codex-mismatch-01", ROOT_DP, path)
        self.write_index([row])
        with self.assertRaisesRegex(ToolResultError, "identity or project directory"):
            retrieve_tool_result(self.cfg, "call_stale")

        path = self.codex_session("codex-partial-01", [cx_call("read", {}, "call_stale"), cx_output("x", "call_stale")])
        row = tool_row("codex", "codex-partial-01", ROOT_DP, path)
        with open(path, "ab") as fh:
            fh.write(b'{"type":"response_item"}')
        row = tool_row("codex", "codex-partial-01", ROOT_DP, path)
        self.write_index([row])
        with self.assertRaisesRegex(ToolResultError, "incomplete record"):
            retrieve_tool_result(self.cfg, "call_stale")

    def test_record_behind_nul_padding_is_read_and_padding_alone_fails_closed(self):
        # D52: an interrupted write can leave zero bytes in front of a complete record.
        sid = "codex-padded-001"
        path = self.codex_session(sid, [cx_call("read", {}, "call_padded")])
        with open(path, "ab") as fh:
            fh.write(b"\x00" * 4096 + json.dumps(cx_output("PADDED_RESULT", "call_padded")).encode("utf-8") + b"\n")
        self.write_index([tool_row("codex", sid, ROOT_DP, path)])
        self.assertIn("PADDED_RESULT", format_tool_result(retrieve_tool_result(self.cfg, "call_padded")))

        sid = "codex-padded-002"
        path = self.codex_session(sid, [cx_call("read", {}, "call_padonly"), cx_output("x", "call_padonly")])
        with open(path, "ab") as fh:
            fh.write(b"\x00" * 64 + b"\n")
        self.write_index([tool_row("codex", sid, ROOT_DP, path)])
        with self.assertRaisesRegex(ToolResultError, "only NUL padding"):
            retrieve_tool_result(self.cfg, "call_padonly")

    def test_indexed_path_outside_configured_source_root_is_rejected(self):
        sid = "codex-redirect-01"
        path = self.codex_session(sid, [cx_call("read", {}, "call_redirect"), cx_output("x", "call_redirect")])
        row = tool_row("codex", sid, ROOT_DP, path)
        outside = self.tmp / "outside.jsonl"
        outside.write_bytes(path.read_bytes())
        row["raw_path"] = str(outside)
        row.update({"raw_size": outside.stat().st_size, "raw_mtime": outside.stat().st_mtime})
        self.write_index([row])

        with self.assertRaisesRegex(ToolResultError, "outside its configured provider root"):
            retrieve_tool_result(self.cfg, "call_redirect")

    def test_symlinked_transcript_is_rejected(self):
        sid = "codex-symlink-001"
        target = self.codex_session(sid, [cx_call("read", {}, "call_link"), cx_output("x", "call_link")])
        link = target.with_name(f"rollout-2026-12-13T10-00-00-{sid}-link.jsonl")
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation is unavailable in this test environment")
        self.write_index([tool_row("codex", sid, ROOT_DP, link)])

        with self.assertRaisesRegex(ToolResultError, "redirect"):
            retrieve_tool_result(self.cfg, "call_link")

    def test_terminal_controls_are_escaped_and_budget_never_silently_truncates(self):
        sid = "codex-safe-001"
        path = self.codex_session(
            sid,
            [cx_call("read", {}, "call_safe"), cx_output("ansi:\x1b[31m red \u202ehidden", "call_safe")],
        )
        self.write_index([tool_row("codex", sid, ROOT_DP, path)])
        report = retrieve_tool_result(self.cfg, "call_safe")
        rendered = format_tool_result(report)
        self.assertNotIn("\x1b", rendered)
        self.assertIn(r"\u001b", rendered)
        self.assertIn(r"\u202e", rendered)
        self.assertEqual(json.loads(rendered)["result"]["value"], "ansi:\x1b[31m red \u202ehidden")
        with self.assertRaisesRegex(ToolResultError, "raise --budget"):
            format_tool_result(report, 512)

    def test_cli_returns_deterministic_json_with_utf8(self):
        sid = "codex-cli-001"
        path = self.codex_session(sid, [cx_call("read", {}, "call_cli"), cx_output("結果", "call_cli")])
        self.write_index([tool_row("codex", sid, ROOT_DP, path)])
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = main(["--config", str(self.cfg_path), "tool-result", "--call-id", "call_cli"])
        self.assertEqual(code, 0)
        output = stdout.getvalue()
        self.assertIn("結果", output)
        self.assertEqual(json.loads(output)["result"]["value"], "結果")
        self.assertNotIn("raw_path", output)
        raw = io.BytesIO()
        with contextlib.redirect_stdout(io.TextIOWrapper(raw, encoding="ascii", newline="\r\n")) as redirected:
            code = main(["--config", str(self.cfg_path), "tool-result", "--call-id", "call_cli"])
            self.assertEqual(code, 0)
            self.assertEqual(raw.getvalue(), output.encode("utf-8"))
            redirected.detach()

    def test_cli_budget_error_has_no_traceback(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = main(["--config", str(self.cfg_path), "tool-result", "--call-id", "a", "--budget", "1"])
        self.assertEqual(code, 1)
        self.assertIn("budget", stderr.getvalue())

    def test_large_neighbor_does_not_hide_a_small_result(self):
        sid = "codex-large"
        path = self.codex_session(
            sid,
            [
                cx_call("read", {}, "large"),
                cx_output("x" * (3 * 1024 * 1024), "large"),
                cx_call("read", {}, "small"),
                cx_output("found", "small"),
            ],
        )
        self.write_index([tool_row("codex", sid, ROOT_DP, path)])
        self.assertEqual(retrieve_tool_result(self.cfg, "small")["result"]["value"], "found")
        with self.assertRaisesRegex(ToolResultError, "raise --budget"):
            retrieve_tool_result(self.cfg, "large")


if __name__ == "__main__":
    unittest.main()

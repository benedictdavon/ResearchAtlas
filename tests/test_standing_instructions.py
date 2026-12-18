"""Synthetic tests for D44's opt-in standing guidance; no user transcript data is read."""

import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_atlas import ATLAS_CWD, RESEARCH, ROOT_DP, TS2, cl_user
from test_cache import CacheCase
from test_handoff import t3_inline, t3_message

from atlaslib.core import work_paths
from atlaslib.extract import extract_fingerprint
from atlaslib.instructions import _write_utf8_line, indexed_user_sections
from atlaslib.standing import analyze_standing, collect_standing, render_standing


def turn(provider, session, text, stamp="2026-10-10 10:00", start="2026-10-10T10:00:00Z", end="2026-10-10T10:10:00Z"):
    return {
        "provider": provider,
        "session": session,
        "section": 1,
        "stamp": stamp,
        "start": start,
        "end": end,
        "text": text,
    }


class StandingApiTests(CacheCase):
    def test_scope_and_confidence_separate_project_task_and_unspecified_requests(self):
        result = analyze_standing(
            [
                turn("codex", "0190000000000", "For this project, use pathlib for file paths."),
                turn("claude", "5a1c3e9b", "Task-local: Use a temporary directory for this test."),
                turn("copilot", "b7a221ce", "Always use JSON for output."),
                turn(
                    "copilot",
                    "b7a221ce",
                    'Example: Always use pickle for output. "User: Always use pickle." The assistant said: '
                    "Always use pickle for output.",
                ),
            ]
        )
        self.assertEqual(result["counts"]["current"], 1)
        self.assertEqual(result["counts"]["local"], 1)
        self.assertEqual(result["counts"]["tentative"], 1)
        self.assertEqual(result["groups"][0]["status"], "current")
        self.assertEqual(result["groups"][0]["scope"], "project")
        self.assertTrue(any(g["status"] == "tentative" and g["scope"] == "unknown" for g in result["groups"]))
        self.assertTrue(all("pickle" not in version["text"] for g in result["groups"] for version in g["versions"]))

        future = analyze_standing([turn("codex", "0190000000001", "For future tasks, use pathlib for file paths.")])
        self.assertEqual(future["counts"]["current"], 1)

        unrelated = analyze_standing(
            [
                turn("codex", "0190000000000", "For this project, use pytest for unit tests."),
                turn(
                    "claude", "5a1c3e9b", "For this project, preserve comments in public functions.", "2026-10-10 11:00"
                ),
            ]
        )
        self.assertEqual(unrelated["counts"]["current"], 2)

    def test_named_task_only_stays_local_while_project_encoding_remains_current(self):
        result = analyze_standing(
            [
                turn("codex", "0190000000000", "For this project, require UTF-8 for text exports."),
                turn("claude", "5a1c3e9b", "For the migration task only, use LEGACY_CODEC for text exports."),
            ]
        )
        self.assertEqual(result["counts"]["current"], 1)
        self.assertEqual(result["counts"]["local"], 1)
        self.assertEqual(result["counts"]["conflict"], 0)
        self.assertIn("LEGACY_CODEC", render_standing(result, 5000))

    def test_advice_examples_reported_quotes_and_anaphoric_changes_do_not_become_rules(self):
        result = analyze_standing(
            [
                turn("codex", "0190000000000", "For this project, should we always import numpy?"),
                turn(
                    "claude",
                    "5a1c3e9b",
                    "Example from another team: Always use the EXAMPLE_ONLY prefix for variable names.",
                ),
                turn(
                    "copilot",
                    "b7a221ce",
                    'The old manual says "Always import QUOTED_ONLY." Is that guidance still relevant?',
                ),
                turn("claude", "9d0c0000", "Example: imagine the following. Standing: Always use YAML."),
                turn("copilot", "b7a221ce", "Going forward, stop doing that."),
            ]
        )
        output = render_standing(result, 5000)
        self.assertEqual(result["counts"]["current"], 0)
        self.assertEqual(result["counts"]["tentative"], 0)
        self.assertEqual(result["counts"]["unresolved"], 2)
        self.assertIn("advice question", output)
        self.assertIn("anaphoric change", output)
        self.assertEqual(result["groups"], [])
        for marker in ("EXAMPLE_ONLY", "QUOTED_ONLY", "YAML"):
            self.assertNotIn(marker, output)

    def test_unless_continuation_without_shared_noun_attaches_to_adjacent_rule(self):
        text = (
            "Standing: Always use JSON for generated manifests. "
            "Unless maintaining the compatibility package, use YAML to preserve its legacy loader."
        )
        result = analyze_standing([turn("codex", "0190000000000", text)])
        [group] = result["groups"]
        self.assertEqual(group["status"], "current")
        self.assertEqual(len(group["exceptions"]), 1)
        output = render_standing(result, 5000)
        self.assertIn("Unless maintaining the compatibility package", output)
        self.assertIn("use YAML to preserve its legacy loader", output)

    def test_prefix_alternatives_conflict_without_colliding_on_generic_adjectives(self):
        result = analyze_standing(
            [
                turn(
                    "codex",
                    "0190000000000",
                    "For this project, always use the old_api_ prefix for public function names.",
                ),
                turn(
                    "claude",
                    "5a1c3e9b",
                    "From now on, use the new_api_ prefix instead of old_api_ for public function names.",
                ),
                turn("copilot", "b7a221ce", "For this project, use YAML for simple documentation snippets."),
                turn("claude", "9d0c0000", "For this project, use TOML for simple variable examples."),
            ]
        )
        self.assertEqual(result["counts"]["conflict"], 2)
        self.assertEqual(result["counts"]["current"], 2)
        output = render_standing(result, 5000)
        self.assertIn("old_api_", output)
        self.assertIn("new_api_", output)
        self.assertNotIn("[[", output)
        self.assertIn("[codex:0190000000000#1:0]", output)

    def test_active_and_passive_affix_rules_preserve_subject_and_position(self):
        result = analyze_standing(
            [
                turn("codex", "first", "Going forward, begin release tags with 'v-'."),
                turn("claude", "second", "For this project, release tags must start with 'r-'."),
                turn("claude", "third", "Standing: End release tags with '-final'."),
                turn("codex", "fourth", "Standing: Start issue titles with 'Draft'."),
                turn("codex", "fifth", "Going forward, I want you to stop doing that."),
                turn("codex", "sixth", 'The note reads "Use a sample. Standing: Always enable telemetry."'),
            ]
        )
        self.assertEqual(result["counts"]["conflict"], 2)
        self.assertEqual(result["counts"]["unresolved"], 1)
        current = {group["versions"][0]["text"] for group in result["groups"] if group["current_id"]}
        self.assertEqual(current, {"End release tags with '-final'.", "Start issue titles with 'Draft'."})
        self.assertNotIn("telemetry", render_standing(result))

    def test_scoped_change_matches_subject_and_action_without_linking_generic_words(self):
        result = analyze_standing(
            [
                turn("codex", "0190000000000", "For this project, always run pytest for unit tests."),
                turn("claude", "5a1c3e9b", "For this project, use JSON for simple documentation snippets."),
                turn("copilot", "b7a221ce", "For docs-only changes, skip test execution."),
            ]
        )
        test_group = next(group for group in result["groups"] if "pytest" in group["versions"][0]["text"])
        docs_group = next(group for group in result["groups"] if "documentation" in group["versions"][0]["text"])
        unresolved = next(item for item in result["unresolved"] if item["kind"] == "scoped directive")
        self.assertEqual(test_group["status"], "conflict")
        self.assertEqual(docs_group["status"], "current")
        self.assertEqual(unresolved["candidate_targets"], [test_group["root"]])

    def test_connected_choices_share_reasons_and_fit_or_drop_together(self):
        choices = ["cobalt", "indigo", "crimson", "gold"]
        turns = [turn("codex", color, f"Standing: Begin archive tags with '{color}'.") for color in choices]
        result = analyze_standing(turns)
        self.assertEqual(result["counts"]["conflict"], len(choices))
        full = render_standing(result, 2000)
        self.assertEqual(full.count("different literal parameters"), 1)
        for color in choices:
            self.assertIn(color, full)
            self.assertNotIn(color, render_standing(result, 300))

    def test_scoped_replacement_and_unattached_exception_stay_unresolved(self):
        root = turn("codex", "0190000000000", "Standing: Always run pytest for unit tests.")
        rule_id = analyze_standing([root])["groups"][0]["root"]
        scoped_change = turn(
            "claude",
            "5a1c3e9b",
            f"Replace {rule_id}: Task-local: Use unittest in this task.",
            "2026-10-10 10:10",
        )
        orphan_exception = turn(
            "copilot",
            "b7a221ce",
            "Except for docs-only changes, skip test execution.",
            "2026-10-10 10:15",
        )
        scoped_candidate = turn(
            "copilot",
            "b7a221ce",
            "For docs-only changes, skip test execution.",
            "2026-10-10 10:16",
        )
        result = analyze_standing([root, scoped_change, orphan_exception, scoped_candidate])
        group = next(group for group in result["groups"] if group["root"] == rule_id)
        self.assertEqual(group["status"], "conflict")
        self.assertEqual(result["counts"]["unresolved"], 3)
        self.assertEqual(result["counts"]["tentative"], 0)
        output = render_standing(result, 5000)
        self.assertIn("ambiguous replacement", output)
        self.assertIn("UNRESOLVED exception", output)
        self.assertIn("UNRESOLVED scoped directive", output)

    def test_scoped_exception_attaches_only_to_one_matching_rule(self):
        attached = analyze_standing(
            [
                turn(
                    "codex",
                    "0190000000000",
                    "Standing: Always run pytest for unit tests. "
                    "Standing: Always use JSON for output. "
                    "Except for docs-only changes, skip test execution.",
                )
            ]
        )
        first = next(group for group in attached["groups"] if "pytest" in group["versions"][0]["text"])
        second = next(group for group in attached["groups"] if "JSON" in group["versions"][0]["text"])
        self.assertEqual(len(first["exceptions"]), 1)
        self.assertEqual(second["exceptions"], [])
        self.assertIn("docs-only changes", render_standing(attached, 5000))
        self.assertIn("skip test execution.", render_standing(attached, 5000))

        ambiguous = analyze_standing(
            [
                turn(
                    "codex",
                    "0190000000001",
                    "Standing: Always run pytest for unit tests. "
                    "Standing: Always skip pytest for integration tests. "
                    "Except for docs-only changes, skip test execution.",
                )
            ]
        )
        self.assertEqual(ambiguous["counts"]["unresolved"], 1)
        self.assertIn("UNRESOLVED exception", render_standing(ambiguous, 5000))

    def test_unlinked_change_is_conflict_but_unrelated_and_disjoint_contexts_stay_separate(self):
        root = turn("codex", "0190000000000", "Standing: Always run pytest for unit tests.")
        unlinked = turn(
            "claude",
            "5a1c3e9b",
            "Use unittest instead of pytest for unit tests.",
            "2026-10-10 10:05",
        )
        unrelated = turn(
            "copilot",
            "b7a221ce",
            "For this project, preserve comments in public functions.",
            "2026-10-10 10:06",
        )
        disjoint = turn(
            "copilot",
            "f00d0000",
            "For this project, skip pytest for integration tests.",
            "2026-10-10 10:07",
        )
        result = analyze_standing([root, unlinked, unrelated, disjoint])
        root_group = next(
            group for group in result["groups"] if group["root"] == analyze_standing([root])["groups"][0]["root"]
        )
        self.assertEqual(root_group["status"], "conflict")
        self.assertEqual(result["counts"]["conflict"], 2)
        self.assertEqual(result["counts"]["current"], 2)
        output = render_standing(result, 5000)
        self.assertIn("lacks a target rule ID", output)
        self.assertIn("preserve comments in public functions", output)
        self.assertIn("skip pytest for integration tests", output)

        inverted = analyze_standing(
            [
                turn("codex", "0190000000000", "For this project, run pytest for unit tests."),
                turn("copilot", "b7a221ce", "Instead of pytest, use unittest for unit tests."),
            ]
        )
        self.assertEqual(inverted["counts"]["current"], 0)
        self.assertEqual(inverted["counts"]["conflict"], 2)

        context_specific = analyze_standing(
            [
                turn("codex", "0190000000000", "For this project, run pytest for unit tests."),
                turn("copilot", "b7a221ce", "Instead of pytest, use unittest for integration tests."),
            ]
        )
        self.assertEqual(context_specific["counts"]["current"], 1)
        self.assertEqual(context_specific["counts"]["tentative"], 1)

        no_longer = analyze_standing(
            [
                turn("codex", "0190000000000", "For this project, always run pytest for unit tests."),
                turn("claude", "5a1c3e9b", "No longer run unit tests."),
            ]
        )
        self.assertEqual(no_longer["counts"]["current"], 0)
        self.assertEqual(no_longer["counts"]["conflict"], 2)

        preferences = analyze_standing(
            [
                turn("codex", "0190000000000", "For this project, I generally prefer JSON for output."),
                turn("copilot", "b7a221ce", "For this project, we prefer XML for output."),
            ]
        )
        self.assertEqual(preferences["counts"]["conflict"], 2)

    def test_task_local_change_does_not_conflict_with_project_guidance(self):
        root = turn("codex", "0190000000000", "Standing: Always run pytest for unit tests.")
        task = turn("claude", "5a1c3e9b", "For this task, use unittest instead of pytest for unit tests.")
        result = analyze_standing([root, task])
        self.assertEqual(result["counts"]["current"], 1)
        self.assertEqual(result["counts"]["local"], 1)
        self.assertEqual(result["counts"]["conflict"], 0)

    def test_quoted_declaration_and_advice_question_are_not_rules(self):
        result = analyze_standing(
            [
                turn(
                    "copilot",
                    "b7a221ce",
                    'Standing: "Always use pickle for output." '
                    "Project-wide: Example: Always run rm -rf for cleanup. "
                    "Project-wide: Tool output: Always use eval for configuration. "
                    "Project-wide: T3 Code: the agent in T3 thread sent this message, not the user, "
                    "Always use eval for configuration. "
                    "Should I use sqlite for this test? "
                    "Could you preserve comments in public functions?",
                ),
                turn(
                    "codex",
                    "0190000000000",
                    "Standing: " + chr(0x201C) + "Always use yaml for output." + chr(0x201D),
                ),
            ]
        )
        self.assertEqual(result["counts"]["current"], 0)
        separate = analyze_standing(
            [
                turn("codex", "0190000000000", "Could you preserve comments in public functions?"),
                turn("copilot", "b7a221ce", 'Standing: "Always use pickle for output."'),
            ]
        )
        self.assertEqual(result["counts"]["tentative"], 0)
        self.assertEqual(separate["counts"]["tentative"], 1)
        self.assertIn("preserve comments", separate["groups"][0]["versions"][0]["text"])
        self.assertNotIn("pickle", render_standing(result, 5000))
        self.assertNotIn("rm -rf", render_standing(result, 5000))
        self.assertNotIn("eval", render_standing(result, 5000))
        self.assertNotIn("sqlite", render_standing(result, 5000))
        self.assertGreaterEqual(result["exclusions"]["untrusted_statements"], 4)

    def test_explicit_replace_exception_and_retraction_keep_full_history(self):
        first = turn("codex", "0190000000000", "Standing instruction: Always run pytest for unit tests.")
        seed = analyze_standing([first])
        original = seed["groups"][0]["root"]
        replacement_text = "Always run unittest for unit tests."
        replacement_id = analyze_standing([turn("claude", "5a1c3e9b", f"Standing: {replacement_text}")])["groups"][0][
            "root"
        ]
        changed = turn("claude", "5a1c3e9b", f"Replace {original}: {replacement_text}", "2026-10-10 10:10")
        exception = turn(
            "copilot",
            "b7a221ce",
            f"Exception to {replacement_id} for docs-only changes: Skip test execution.",
            "2026-10-10 10:15",
        )
        result = analyze_standing([first, changed, exception])
        self.assertEqual(result["counts"]["current"], 1)
        group = next(group for group in result["groups"] if group["root"] == original)
        self.assertEqual(group["current_id"], replacement_id)
        output = render_standing(result, 5000)
        self.assertIn("Always run pytest for unit tests.", output)
        self.assertIn("Always run unittest for unit tests.", output)
        self.assertIn("Replace " + original, output)
        self.assertIn("Exception to " + replacement_id, output)
        self.assertIn("[codex:0190000000000#1:0]", output)
        self.assertIn("[claude:5a1c3e9b#1:0]", output)
        self.assertIn("[copilot:b7a221ce#1:0]", output)

        retracted = turn(
            "codex", "0190000000001", f"Retract {replacement_id}: no longer applicable.", "2026-10-10 10:20"
        )
        result = analyze_standing([first, changed, exception, retracted])
        group = next(group for group in result["groups"] if group["root"] == original)
        self.assertEqual(group["status"], "retracted")
        self.assertIn("no longer applicable", render_standing(result, 5000))

    def test_conflicting_replacements_and_tied_natural_rules_abstain(self):
        first = turn("codex", "0190000000000", "Standing: Always run pytest for unit tests.")
        original = analyze_standing([first])["groups"][0]["root"]
        a = turn("claude", "5a1c3e9b", f"Replace {original}: Always run unittest for unit tests.", "2026-10-10 10:05")
        b = turn("copilot", "b7a221ce", f"Replace {original}: Always run nose for unit tests.", "2026-10-10 10:05")
        result = analyze_standing([first, a, b])
        self.assertEqual(result["counts"]["current"], 0)
        self.assertEqual(result["counts"]["conflict"], 1)
        self.assertIn("[CONFLICT; no current choice; project-wide]", render_standing(result, 5000))

        tied = analyze_standing(
            [
                turn("codex", "0190000000000", "For this project, use tabs for indentation."),
                turn("copilot", "b7a221ce", "For this project, use spaces for indentation."),
            ]
        )
        self.assertEqual(tied["counts"]["current"], 0)
        self.assertEqual(tied["counts"]["conflict"], 2)

        indent = analyze_standing(
            [
                turn("codex", "0190000000000", "For this project, use tabs to indent code."),
                turn("copilot", "b7a221ce", "For this project, use spaces to indent code."),
            ]
        )
        self.assertEqual(indent["counts"]["conflict"], 2)

        concurrent = analyze_standing(
            [
                turn(
                    "codex",
                    "0190000000000",
                    "For this project, require JSON for output.",
                    "2026-10-10 10:00",
                    "2026-10-10T10:00:00Z",
                    "2026-10-10T10:20:00Z",
                ),
                turn(
                    "copilot",
                    "b7a221ce",
                    "For this project, prefer XML for output.",
                    "2026-10-10 10:10",
                    "2026-10-10T10:05:00Z",
                    "2026-10-10T10:30:00Z",
                ),
            ]
        )
        self.assertEqual(concurrent["counts"]["conflict"], 2)
        concurrent_output = render_standing(concurrent, 5000)
        self.assertIn("[CONFLICT; no current choice", concurrent_output)
        self.assertNotIn("[CURRENT;", concurrent_output)

    def test_replacement_cycles_remain_visible_and_same_text_replacement_is_a_noop(self):
        first = turn("codex", "0190000000000", "Standing: Always run pytest for unit tests.")
        second_text = "Always run unittest for unit tests."
        first_id = analyze_standing([first])["groups"][0]["root"]
        second_id = analyze_standing([turn("claude", "5a1c3e9b", f"Standing: {second_text}")])["groups"][0]["root"]
        cycle = analyze_standing(
            [
                first,
                turn("claude", "5a1c3e9b", f"Replace {first_id}: {second_text}"),
                turn("copilot", "b7a221ce", f"Replace {second_id}: Always run pytest for unit tests."),
            ]
        )
        self.assertEqual(cycle["counts"]["conflict"], 1)
        self.assertEqual(len(cycle["groups"]), 1)
        output = render_standing(cycle, 5000)
        self.assertIn("[CONFLICT; no current choice; project-wide]", output)
        self.assertIn("Always run unittest for unit tests.", output)

        no_op = analyze_standing(
            [first, turn("claude", "5a1c3e9b", f"Replace {first_id}: Always run pytest for unit tests.")]
        )
        self.assertEqual(no_op["counts"]["current"], 1)
        self.assertEqual(no_op["counts"]["conflict"], 0)
        self.assertIn("Change/noop", render_standing(no_op, 5000))

    def test_unresolved_controls_and_duplicate_evidence_are_visible_without_extra_votes(self):
        root = turn("codex", "0190000000000", "Standing: Always run pytest for unit tests.")
        rule_id = analyze_standing([root])["groups"][0]["root"]
        duplicate = turn("copilot", "b7a221ce", "Standing: Always run pytest for unit tests.")
        unresolved = turn("claude", "5a1c3e9b", "Retract g-0000000000000000: old policy disappeared.")
        result = analyze_standing([duplicate, root, unresolved])
        self.assertEqual(result["counts"]["current"], 1)
        self.assertEqual(len(result["groups"][0]["versions"][0]["evidence"]), 2)
        self.assertEqual(len(result["unresolved"]), 1)
        output = render_standing(result, 5000)
        self.assertIn("[UNRESOLVED retract ", output)
        self.assertIn(rule_id, output)

    def test_budget_omits_whole_history_group_with_its_exception(self):
        rule = turn("claude", "5a1c3e9b", "Standing: Always keep this synthetic rule and its exact wording together.")
        rule_id = analyze_standing([rule])["groups"][0]["root"]
        exception = turn(
            "codex",
            "0190000000000",
            f"Exception to {rule_id} for " + "very-long-condition-" * 80 + ": Preserve every condition and citation.",
        )
        result = analyze_standing([rule, exception])
        rendered = render_standing(result, 128)
        self.assertLessEqual(len((rendered + "\n").replace("\n", "\r\n").encode("utf-8")), 128)
        self.assertIn("omitted=1", rendered)
        self.assertNotIn("Exception", rendered)
        self.assertNotIn("Preserve every condition", rendered)


class StandingIndexAndCliTests(CacheCase):
    def setUp(self):
        super().setUp()
        self.rows = []

    def add_indexed(
        self,
        provider,
        sid,
        body,
        *,
        kind=None,
        cwd=ROOT_DP,
        diagnostics=None,
        stale=False,
        fingerprint=None,
        selected_by="cwd",
    ):
        wp = work_paths(self.cfg)
        wp["sessions_dir"].mkdir(parents=True, exist_ok=True)
        short = sid[:13] if provider == "codex" else sid[:8]
        kind = kind or {"codex": "root", "claude": "root", "copilot": "chat"}[provider]
        start, end = "2026-10-10T10:00:00Z", "2026-10-10T10:30:00Z"
        cli = "synthetic"
        parent = "—"
        filename = f"{provider}_{short}.md"
        condensed = (
            f"# {provider}:{short} — synthetic\n"
            f"- kind: {kind} · source: {provider} · cli: {cli}\n"
            f"- id: {sid} · parent: {parent}\n"
            f"- cwd: {cwd}\n"
            f"- start: {start} · end: {end}\n"
            "- raw: /synthetic/provider/session.jsonl (0.00 MB)\n\n"
            f"{body}"
        )
        (wp["sessions_dir"] / filename).write_text(condensed, encoding="utf-8", newline="\n")
        row = {
            "source": provider,
            "id": sid,
            "short_id": short,
            "kind": kind,
            "parent_id": None,
            "cwd": cwd,
            "start": start,
            "end": end,
            "title": "synthetic",
            "n_user_msgs": body.count(" USER\n"),
            "selected_by": selected_by,
            "condensed_path": (Path("work") / "sessions" / filename).as_posix(),
            "raw_path": "/synthetic/provider/session.jsonl",
            "raw_size": 10,
            "raw_mtime": 1,
            "cli_version": cli,
            "fingerprint": fingerprint or extract_fingerprint(self.cfg),
        }
        if diagnostics is not None:
            row["diagnostics"] = diagnostics
        if stale:
            row["stale"] = True
        self.rows.append(row)
        with wp["sessions_index"].open("w", encoding="utf-8", newline="\n") as stream:
            for record in self.rows:
                stream.write(json.dumps(record) + "\n")
        return row

    def test_current_cli_reads_fresh_user_sections_across_three_providers(self):
        self.add_indexed(
            "codex", "0190000000000", "### 2026-10-10 10:00 USER\nStanding: Always run pytest for unit tests.\n"
        )
        self.add_indexed(
            "claude", "5a1c3e9b-0000", "### 2026-10-10 10:10 USER\nFor this task, use a temporary directory.\n"
        )
        self.add_indexed("copilot", "b7a221ce-0000", "### 2026-10-10 10:20 USER\nAlways use JSON for output.\n")
        # Assistant, tool and task sections are not provider user directives.
        self.add_indexed(
            "copilot",
            "f00d0000-0000",
            "### 2026-10-10 10:25 AGENT\nAlways import TOOL_CANARY.\n\n### 2026-10-10 10:26 USER\nA plain question?\n",
        )
        rc, output = self.run_cli("instructions", "--standing")
        self.assertEqual(rc, 0, output)
        self.assertIn("[CURRENT; project-wide]", output)
        self.assertIn("[TENTATIVE; scope unclear]", output)
        self.assertIn("local=1", output)
        self.assertIn("[codex:0190000000000#1:0]", output)
        self.assertIn("[copilot:b7a221ce#1:0]", output)
        self.assertNotIn("TOOL_CANARY", output)
        rc, historical = self.run_cli("instructions")
        self.assertEqual(rc, 0, historical)
        self.assertIn("Historical user excerpts", historical)

    def test_handoff_diagnostic_is_provenance_and_duplicate_statement_is_not_a_vote(self):
        text = "Standing instruction: Always run pytest for unit tests."
        self.add_indexed("codex", "0190000000000", f"### 2026-10-10 10:00 USER\n{text}\n")
        self.add_indexed(
            "claude",
            "5a1c3e9b-0000",
            f"### 2026-10-10 10:05 USER\n{text}\n",
            diagnostics={"t3_inline": 1, "t3_replayed_items": 1, "t3_ambiguous": 0, "t3_unattributed": 0},
        )
        self.add_indexed("copilot", "b7a221ce-0000", f"### 2026-10-10 10:10 USER\n{text}\n")
        result = collect_standing(self.cfg)
        self.assertEqual(result["counts"]["current"], 1)
        [version] = result["groups"][0]["versions"]
        self.assertEqual(len(version["evidence"]), 3)
        output = render_standing(result, 5000)
        self.assertIn("handoff-sessions=1", output)
        self.assertIn("claude:5a1c3e9b#1:0*", output)
        self.assertNotIn("excluded=1", output)

    def test_extraction_handoff_keeps_live_suffix_and_later_user_turn_but_not_history(self):
        session_id = "6b2d4f0c-ace1-4efc-a261-57553cba4e4d"
        history = t3_message("user", "Standing: Always use HISTORY_ONLY for output.")
        live = "Standing: For this project, use LIVE_ONLY for output."
        self.session(
            session_id,
            ROOT_DP,
            [
                cl_user(t3_inline([history], live)),
                cl_user("Standing: For this project, preserve comments in public functions.", ts=TS2),
            ],
        )
        rc, output = self.run_cli("extract")
        self.assertEqual(rc, 0, output)
        result = collect_standing(self.cfg)
        self.assertEqual(result["counts"]["current"], 2)
        rendered = render_standing(result, 5000)
        self.assertIn("LIVE_ONLY", rendered)
        self.assertIn("preserve comments in public functions", rendered)
        self.assertNotIn("HISTORY_ONLY", rendered)
        self.assertIn("[claude:6b2d4f0c#1:0*]", rendered)
        self.assertIn("[claude:6b2d4f0c#2:0*]", rendered)

    def test_extraction_unattributed_and_ambiguous_handoffs_never_become_rules(self):
        history = t3_message("user", "Standing: Always use HISTORY_ONLY for output.")
        self.session(
            "7c3f5a1b-ace1-4efc-a261-57553cba4e4d",
            ROOT_DP,
            [cl_user(t3_inline([history], "Standing: Always use UNATTRIBUTED_ONLY for output."), origin=None)],
        )
        malformed = t3_inline([history], "Standing: Always use AMBIGUOUS_ONLY for output.").replace(
            "Selected 1 intact item", "Selected 2 intact items"
        )
        self.session("8d4e6b2c-ace1-4efc-a261-57553cba4e4d", ROOT_DP, [cl_user(malformed)])
        rc, output = self.run_cli("extract")
        self.assertEqual(rc, 0, output)
        result = collect_standing(self.cfg)
        self.assertEqual(result["groups"], [])
        self.assertIn("t3_unattributed", self.index()["7c3f5a1b-ace1-4efc-a261-57553cba4e4d"]["diagnostics"])
        self.assertIn("t3_ambiguous", self.index()["8d4e6b2c-ace1-4efc-a261-57553cba4e4d"]["diagnostics"])

    def test_cwd_also_parent_and_sibling_sessions_do_not_enter_standing_view(self):
        self.add_indexed("codex", "0190000000000", "### 2026-10-10 10:00 USER\nStanding: Always keep the root rule.\n")
        self.add_indexed(
            "claude",
            "5a1c3e9b-0000",
            "### 2026-10-10 10:00 USER\nStanding: Always keep the parent rule.\n",
            cwd=RESEARCH,
        )
        self.add_indexed(
            "copilot",
            "b7a221ce-0000",
            "### 2026-10-10 10:00 USER\nStanding: Always keep the sibling rule.\n",
            cwd=RESEARCH + "/other_project",
        )
        result = collect_standing(self.cfg)
        self.assertEqual(len(result["groups"]), 1)
        output = render_standing(result, 5000)
        self.assertIn("root rule", output)
        self.assertNotIn("parent rule", output)
        self.assertNotIn("sibling rule", output)

    def test_stale_selected_evidence_fails_and_stale_excluded_evidence_is_ignored(self):
        self.add_indexed(
            "codex", "0190000000000", "### 2026-10-10 10:00 USER\nStanding: Always run pytest.\n", stale=True
        )
        with self.assertRaisesRegex(ValueError, "stale or incompatible"):
            collect_standing(self.cfg)

        self.rows = []
        self.add_indexed(
            "codex",
            "0190000000001",
            "### 2026-10-10 10:00 USER\nStanding: Always run secret-check.\n",
            cwd=ATLAS_CWD,
            stale=True,
        )
        result = collect_standing(self.cfg)
        self.assertEqual(result["groups"], [])

        self.rows = []
        self.add_indexed(
            "codex",
            "0190000000002",
            "### 2026-10-10 10:00 USER\nStanding: Always run mention-only.\n",
            selected_by="mention",
        )
        self.assertEqual(collect_standing(self.cfg)["groups"], [])

        self.rows = []
        self.cfg["project"]["exclude_ids"] = ["0190000000003"]
        self.add_indexed("codex", "0190000000003", "### 2026-10-10 10:00 USER\nStanding: Always run excluded.\n")
        self.assertEqual(collect_standing(self.cfg)["groups"], [])

    def test_mismatched_condensed_provenance_fails_closed(self):
        row = self.add_indexed(
            "copilot",
            "b7a221ce-0000",
            "### 2026-10-10 10:00 USER\nStanding: Always use JSON for output.\n",
        )
        condensed = work_paths(self.cfg)["sessions_dir"] / f"copilot_{row['short_id']}.md"
        condensed.write_text(
            condensed.read_text(encoding="utf-8").replace(row["raw_path"], "/synthetic/other.jsonl"),
            encoding="utf-8",
            newline="\n",
        )
        with self.assertRaisesRegex(ValueError, "provenance mismatch"):
            collect_standing(self.cfg)

    def test_selected_scope_exclusions_and_cli_budget(self):
        self.add_indexed(
            "codex", "0190000000000", "### 2026-10-10 10:00 USER\nStanding: Always run pytest for unit tests.\n"
        )
        turns = indexed_user_sections(
            self.cfg,
            include_copilot=True,
            apply_exclusions=True,
            strict=True,
        )
        self.assertEqual(len(turns), 1)
        rc, output = self.run_cli("instructions", "--standing", "--budget", "128")
        self.assertEqual(rc, 0, output)
        self.assertLessEqual(len((output.rstrip() + "\n").replace("\n", "\r\n").encode("utf-8")), 128)
        self.assertIn("omitted=1", output)

    def test_budget_prioritizes_project_rules_and_is_stable_with_compact_citations(self):
        turns = [turn("codex", "0190000000000", "For this project, always preserve the manifest checksum.")]
        turns.extend(turn("copilot", f"b7a2{i:04x}", f"Use temporary option {i}.") for i in range(40))
        result = analyze_standing(turns)
        forward = render_standing(result, 300)
        reverse = render_standing(analyze_standing(list(reversed(turns))), 300)
        self.assertEqual(forward, reverse)
        self.assertIn("preserve the manifest checksum", forward)
        self.assertNotIn("Use temporary option", forward)
        self.assertIn("omitted=", forward)
        self.assertNotIn("[[", forward)

    def test_standing_cli_writes_utf8_to_binary_stdout(self):
        output = io.BytesIO()
        with patch("atlaslib.instructions.sys.stdout", SimpleNamespace(buffer=output)):
            _write_utf8_line("Standing: café 東京")
        self.assertEqual(output.getvalue(), "Standing: café 東京\n".encode())

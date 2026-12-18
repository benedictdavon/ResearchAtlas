"""D46 bitemporal facts regressions use only in-memory and temporary synthetic evidence."""

import contextlib
import io
import json
import multiprocessing
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_atlas import TempAtlasCase, make_config  # noqa: E402

from atlaslib import temporal  # noqa: E402
from atlaslib.cli import main  # noqa: E402
from atlaslib.temporal import (  # noqa: E402
    Fact,
    Retraction,
    TemporalError,
    append_event,
    query_facts,
    read_ledger,
    render_query,
)

JAN = "2026-01-01T00:00:00Z"
FEB = "2026-02-01T00:00:00Z"
MAR = "2026-03-01T00:00:00Z"
APR = "2026-04-01T00:00:00Z"


def _paused_writer(path, ready, proceed, outcome):
    import atlaslib.temporal as temporal

    original_write = temporal._write_ledger

    def pause_before_publish(ledger_path, events):
        ready.set()
        if not proceed.wait(15):
            raise TimeoutError("synthetic writer release was not signaled")
        original_write(ledger_path, events)

    temporal._write_ledger = pause_before_publish
    try:
        outcome.put(("ok", temporal.append_event(path, fact("process-writer", "kept"))))
    except Exception as exc:  # report child-process failures to the parent test
        outcome.put(("error", type(exc).__name__, str(exc)))


def fact(
    event_id,
    value,
    *,
    subject="experiment",
    predicate="status",
    recorded_at=JAN,
    valid_from=JAN,
    valid_until=None,
    evidence_id=None,
    citation=None,
    task=None,
    branch=None,
    supersedes=(),
):
    return Fact(
        id=event_id,
        subject=subject,
        predicate=predicate,
        value=value,
        recorded_at=recorded_at,
        valid_from=valid_from,
        valid_until=valid_until,
        evidence_id=evidence_id or f"evidence-{event_id}",
        citation=citation or f"[file:decisions.md#{event_id}]",
        task=task,
        branch=branch,
        supersedes=supersedes,
    )


class TemporalApiTests(unittest.TestCase):
    def test_timezone_normalization_and_start_inclusive_end_exclusive(self):
        current = fact(
            "period",
            "running",
            recorded_at="2026-03-01T08:00:00+08:00",
            valid_from="2026-03-01T08:00:00+08:00",
            valid_until="2026-03-02T08:00:00+08:00",
        )
        at_start = query_facts([current], as_of="2026-03-01T00:00:00Z")
        self.assertEqual(at_start["groups"][0]["status"], "resolved")
        self.assertEqual(at_start["groups"][0]["alternatives"][0]["value"], "running")
        at_end = query_facts([current], as_of="2026-03-02T00:00:00Z")
        self.assertEqual(at_end["groups"][0]["status"], "unknown")
        self.assertEqual(current.recorded_at, "2026-03-01T00:00:00Z")

    def test_recorded_time_prevents_retroactive_future_knowledge_leakage(self):
        original = fact("old", "draft")
        correction = fact("corrected", "final", recorded_at=MAR, supersedes=("old",))

        known_in_february = query_facts([original, correction], as_of=FEB, known_at=FEB)
        known_in_april = query_facts([original, correction], as_of=FEB, known_at=APR)
        self.assertEqual(known_in_february["groups"][0]["alternatives"][0]["value"], "draft")
        self.assertEqual(known_in_april["groups"][0]["alternatives"][0]["value"], "final")

    def test_later_recording_without_explicit_supersession_stays_a_conflict(self):
        early = fact("early", "green", recorded_at=JAN)
        late = fact("late", "blue", recorded_at=MAR)
        result = query_facts([early, late], as_of=APR, known_at=APR)
        group = result["groups"][0]
        self.assertEqual(group["status"], "conflict")
        self.assertEqual([item["value"] for item in group["alternatives"]], ["blue", "green"])
        citations = {
            evidence["citation"]
            for alternative in group["alternatives"]
            for assertion in alternative["assertions"]
            for evidence in assertion["evidence"]
        }
        self.assertEqual(citations, {"[file:decisions.md#early]", "[file:decisions.md#late]"})

    def test_explicit_future_correction_changes_only_at_its_effective_boundary(self):
        original = fact("old", "before")
        planned = fact("new", "after", recorded_at=FEB, valid_from=MAR, supersedes=("old",))
        before = query_facts([original, planned], as_of="2026-02-28T23:59:59Z", known_at=FEB)
        boundary = query_facts([original, planned], as_of=MAR, known_at=FEB)
        self.assertEqual(before["groups"][0]["alternatives"][0]["value"], "before")
        self.assertEqual(boundary["groups"][0]["alternatives"][0]["value"], "after")

    def test_retraction_is_cited_and_does_not_rewrite_earlier_knowledge(self):
        original = fact("old", "accepted")
        withdrawal = Retraction(
            id="withdrawal",
            target="old",
            recorded_at=MAR,
            effective_at="2026-03-15T00:00:00Z",
            evidence_id="evidence-withdrawal",
            citation="[file:decisions.md#withdrawal]",
        )
        before = query_facts([original, withdrawal], as_of="2026-03-14T23:59:59Z", known_at=APR)
        after = query_facts([original, withdrawal], as_of="2026-03-15T00:00:00Z", known_at=APR)
        earlier_knowledge = query_facts([original, withdrawal], as_of=APR, known_at=FEB)
        self.assertEqual(before["groups"][0]["status"], "resolved")
        self.assertEqual(after["groups"][0]["status"], "withdrawn")
        self.assertEqual(
            after["groups"][0]["withdrawn"][0]["retractions"][0]["evidence"]["citation"],
            "[file:decisions.md#withdrawal]",
        )
        self.assertEqual(earlier_knowledge["groups"][0]["status"], "resolved")

    def test_task_and_branch_scopes_are_exact_and_independent(self):
        main_a = fact("main-a", "ready", branch="main")
        main_b = fact("main-b", "blocked", recorded_at=FEB, branch="main")
        experiment = fact("experiment-a", "running", branch="experiment")
        task_fact = fact("task-a", "review", task="task-7", branch="main")
        events = [main_a, main_b, experiment, task_fact]

        main = query_facts(events, as_of=MAR, branch="main")
        other_branch = query_facts(events, as_of=MAR, branch="experiment")
        task = query_facts(events, as_of=MAR, task="task-7", branch="main")
        unscoped = query_facts(events, as_of=MAR)
        self.assertEqual(main["groups"][0]["status"], "conflict")
        self.assertEqual(other_branch["groups"][0]["alternatives"][0]["value"], "running")
        self.assertEqual(task["groups"][0]["alternatives"][0]["value"], "review")
        self.assertTrue(unscoped["unknown"])

    def test_conflicting_changes_are_reported_even_if_one_value_remains(self):
        original = fact("old", "source")
        replacement = fact("new", "replacement", recorded_at=FEB, supersedes=("old",))
        retraction = Retraction(
            id="retract-old",
            target="old",
            recorded_at=FEB,
            effective_at=MAR,
            evidence_id="evidence-retract",
            citation="[file:decisions.md#retract]",
        )
        group = query_facts([original, replacement, retraction], as_of=APR)["groups"][0]
        self.assertEqual(group["status"], "conflict")
        self.assertEqual(group["alternatives"][0]["value"], "replacement")
        self.assertEqual(len(group["change_conflicts"]), 1)
        self.assertEqual(
            {event["kind"] for event in group["change_conflicts"][0]["events"]},
            {"supersede", "retract"},
        )

    def test_duplicate_evidence_is_deduplicated_but_duplicate_ids_must_match(self):
        first = fact("same-a", "known", evidence_id="one-source", citation="[Xabc#2]")
        second = fact("same-b", "known", evidence_id="one-source", citation="[Xabc#2]")
        result = query_facts([first, first, second], as_of=FEB)
        assertion = result["groups"][0]["alternatives"][0]["assertions"][0]
        self.assertEqual(assertion["ids"], ["same-a", "same-b"])
        self.assertEqual(assertion["evidence"], [{"id": "one-source", "citation": "[Xabc#2]"}])
        with self.assertRaisesRegex(TemporalError, "duplicate id"):
            query_facts([first, fact("same-a", "different")], as_of=FEB)
        with self.assertRaisesRegex(TemporalError, "conflicting citations"):
            query_facts(
                [
                    first,
                    fact("same-evidence", "known", evidence_id="one-source", citation="[file:other.md]"),
                ],
                as_of=FEB,
            )

    def test_ambiguous_times_missing_evidence_and_cycles_are_rejected(self):
        with self.assertRaisesRegex(TemporalError, "explicit timezone"):
            fact("bad-time", "unknown", recorded_at="2026-01-01")
        with self.assertRaisesRegex(TemporalError, "timezone"):
            fact("naive-time", "unknown", recorded_at="2026-01-01T00:00:00")
        with self.assertRaisesRegex(TemporalError, "unknown"):
            fact("unknown-zone", "unknown", recorded_at="2026-01-01T00:00:00-00:00")
        with self.assertRaisesRegex(TemporalError, "evidence id"):
            Fact("no-source", "s", "p", "v", JAN, JAN, "", "[file:decisions.md]")
        with self.assertRaisesRegex(TemporalError, "citation"):
            Fact("no-citation", "s", "p", "v", JAN, JAN, "evidence", "[]")

        left = fact("left", "one", supersedes=("right",))
        right = fact("right", "two", supersedes=("left",))
        with self.assertRaisesRegex(TemporalError, "cycle"):
            query_facts([left, right], as_of=FEB)

    def test_fractional_times_sort_canonically_with_open_and_closed_ends(self):
        events = [
            fact(
                "closed",
                "same",
                valid_from="2026-01-01T00:00:00.125Z",
                valid_until="2026-02-01T00:00:00Z",
            ),
            fact("open", "same", valid_from="2026-01-01T00:00:00.125000+00:00"),
            fact("later", "same", valid_from="2026-01-01T00:00:00.500Z"),
        ]
        result = query_facts(events, as_of="2026-01-01T00:00:00.750Z")
        assertions = result["groups"][0]["alternatives"][0]["assertions"]
        self.assertEqual(
            [(row["validity"]["from"], row["validity"]["until"]) for row in assertions],
            [
                ("2026-01-01T00:00:00.125000Z", FEB),
                ("2026-01-01T00:00:00.125000Z", None),
                ("2026-01-01T00:00:00.500000Z", None),
            ],
        )
        before_fraction = query_facts(
            [fact("fraction", "active", valid_from="2026-01-01T00:00:00.100Z")],
            as_of="2026-01-01T00:00:00.099999Z",
        )
        after_fraction = query_facts(
            [fact("fraction", "active", valid_from="2026-01-01T00:00:00.100Z")],
            as_of="2026-01-01T00:00:00.100001Z",
        )
        self.assertEqual(before_fraction["groups"][0]["status"], "unknown")
        self.assertEqual(after_fraction["groups"][0]["alternatives"][0]["value"], "active")

    def test_invalid_offsets_and_utc_overflow_are_temporal_errors(self):
        for timestamp in (
            "2026-01-01T00:00:00+02:85",
            "0001-01-01T00:00:00+23:59",
            "9999-12-31T23:59:59-23:59",
        ):
            with self.subTest(timestamp=timestamp), self.assertRaises(TemporalError):
                fact("bad-time", "value", recorded_at=timestamp)

    def test_malformed_json_fails_cleanly_even_before_cutoff_filtering(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = Path(directory).resolve() / "invalid.jsonl"
            for value in ("NaN", "Infinity", "-Infinity", "[" * 2000 + "]" * 1999):
                ledger.write_text('{"recorded_at":"' + MAR + '","value":' + value + "}", encoding="utf-8")
                with self.assertRaisesRegex(TemporalError, "JSON on ledger line 1"):
                    read_ledger(ledger, known_at=FEB)

    def test_jsonl_rejects_duplicate_keys_and_round_trips_u2028_safely(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = Path(directory).resolve() / "duplicate.jsonl"
            ledger.write_text(
                '{"schema":"researchatlas.temporal-facts.v1","schema":"researchatlas.temporal-facts.v1"}\n',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(TemporalError, "duplicate JSON key"):
                read_ledger(ledger)

            unicode_ledger = Path(directory).resolve() / "unicode.jsonl"
            event = fact("unicode", "first\u2028second")
            append_event(unicode_ledger, event)
            self.assertEqual(read_ledger(unicode_ledger), [event])
            self.assertEqual(
                query_facts(read_ledger(unicode_ledger), as_of=FEB)["groups"][0]["alternatives"][0]["value"],
                "first\u2028second",
            )
        with self.assertRaisesRegex(TemporalError, "UTF-8-encodable"):
            fact("surrogate", "invalid\ud800value")

    def test_future_events_do_not_leak_through_earlier_cutoff_errors_or_output(self):
        earlier = fact("same-id", "past")
        future_duplicate = fact("same-id", "future", recorded_at=MAR)
        result = query_facts([earlier, future_duplicate], as_of=FEB, known_at=FEB)
        rendered = render_query(result)
        self.assertIn('"value":"past"', rendered)
        self.assertNotIn("future", rendered)

        with tempfile.TemporaryDirectory() as directory:
            ledger = Path(directory).resolve() / "cutoff.jsonl"
            future_with_duplicate_key = json.dumps(future_duplicate.to_dict(), separators=(",", ":")).replace(
                '"value":"future"', '"value":"future","value":"shadow"', 1
            )
            ledger.write_text(
                json.dumps(earlier.to_dict()) + "\n" + future_with_duplicate_key + "\n",
                encoding="utf-8",
            )
            self.assertEqual(read_ledger(ledger, known_at=FEB), [earlier])
            with self.assertRaisesRegex(TemporalError, "duplicate JSON key"):
                read_ledger(ledger)

    def test_budget_omits_whole_nonconflicting_groups_and_never_hides_conflicts(self):
        events = [
            fact("conflict-a", "甲", citation="[file:decisions.md#a]"),
            fact("conflict-b", "乙", recorded_at=FEB, citation="[file:decisions.md#b]"),
            fact(
                "large-one",
                "界" * 150,
                subject="large-one",
                evidence_id="large-one-source",
                citation="[file:decisions.md#large-one]",
            ),
            fact(
                "large-two",
                "界" * 150,
                subject="large-two",
                evidence_id="large-two-source",
                citation="[file:decisions.md#large-two]",
            ),
        ]
        result = query_facts(events, as_of=APR)
        successful = None
        for budget in range(256, 4096):
            try:
                output = render_query(result, budget)
            except TemporalError:
                continue
            parsed = json.loads(output)
            if parsed["omitted_groups"]:
                successful = (output, parsed, budget)
                break
        self.assertIsNotNone(successful)
        output, parsed, budget = successful
        self.assertLessEqual(len(output.encode("utf-8")), budget)
        self.assertTrue(any(group["status"] == "conflict" for group in parsed["groups"]))
        self.assertEqual(parsed["omitted_groups"], 2)

        too_small = None
        for budget in range(256, len(output.encode("utf-8"))):
            try:
                parsed_small = json.loads(render_query(result, budget))
            except TemporalError:
                too_small = budget
                break
            self.assertTrue(any(group["status"] == "conflict" for group in parsed_small["groups"]))
        self.assertIsNotNone(too_small)


class TemporalCliTests(TempAtlasCase):
    def run_cli(self, *argv, cfg_path=None):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = main(["--config", str(cfg_path or self.cfg_path), *argv])
        return code, output.getvalue()

    def test_cli_record_query_and_cross_project_isolation(self):
        recorded = self.run_cli(
            "facts",
            "record",
            "--id",
            "current",
            "--subject",
            "detector",
            "--predicate",
            "status",
            "--value",
            "calibrated",
            "--recorded-at",
            JAN,
            "--valid-from",
            JAN,
            "--evidence-id",
            "decision-detector",
            "--citation",
            "[file:knowledge/decisions.md#detector]",
            "--branch",
            "main",
        )
        self.assertEqual(recorded[0], 0, recorded[1])
        ledger = Path(self.cfg["project"]["knowledge_dir"]) / "temporal-facts.jsonl"
        self.assertEqual(len(read_ledger(ledger)), 1)

        with mock.patch.dict(sys.modules, {"atlaslib.publication": None}):
            query = self.run_cli("facts", "query", "--as-of", FEB, "--branch", "main", "--subject", "detector")
        self.assertEqual(query[0], 0, query[1])
        self.assertEqual(json.loads(query[1])["groups"][0]["alternatives"][0]["value"], "calibrated")

        other_cfg, other_path = make_config(self.tmp / "other-project", roots=("/tmp/other-project",))
        other = self.run_cli(
            "facts", "query", "--as-of", FEB, "--branch", "main", "--subject", "detector", cfg_path=other_path
        )
        self.assertEqual(other[0], 0, other[1])
        self.assertTrue(json.loads(other[1])["unknown"])
        self.assertFalse((Path(other_cfg["project"]["knowledge_dir"]) / "temporal-facts.jsonl").exists())

    def test_cli_requires_cited_timestamped_input_and_retracts_without_deleting(self):
        args = (
            "facts",
            "record",
            "--id",
            "evidence",
            "--subject",
            "detector",
            "--predicate",
            "status",
            "--value",
            "calibrated",
            "--recorded-at",
            "2026-01-01",
            "--valid-from",
            JAN,
            "--evidence-id",
            "source",
            "--citation",
            "[Xabc#2]",
        )
        self.assertEqual(self.run_cli(*args)[0], 1)
        self.assertFalse((Path(self.cfg["project"]["knowledge_dir"]) / "temporal-facts.jsonl").exists())

        self.assertEqual(
            self.run_cli(
                "facts",
                "record",
                "--id",
                "fact",
                "--subject",
                "detector",
                "--predicate",
                "status",
                "--value",
                "calibrated",
                "--recorded-at",
                JAN,
                "--valid-from",
                JAN,
                "--evidence-id",
                "source",
                "--citation",
                "[Xabc#2]",
            )[0],
            0,
        )
        self.assertEqual(
            self.run_cli(
                "facts",
                "retract",
                "--id",
                "withdrawal",
                "--target",
                "fact",
                "--recorded-at",
                FEB,
                "--effective-at",
                MAR,
                "--evidence-id",
                "withdrawal-source",
                "--citation",
                "[file:knowledge/decisions.md#withdrawal]",
            )[0],
            0,
        )
        ledger = Path(self.cfg["project"]["knowledge_dir"]) / "temporal-facts.jsonl"
        self.assertEqual(len(read_ledger(ledger)), 2)
        query = self.run_cli("facts", "query", "--as-of", MAR, "--subject", "detector")
        self.assertEqual(query[0], 0, query[1])
        self.assertEqual(json.loads(query[1])["groups"][0]["status"], "withdrawn")

    def test_api_append_is_idempotent_and_does_not_follow_a_ledger_symlink(self):
        ledger = Path(self.cfg["project"]["knowledge_dir"]) / "temporal-facts.jsonl"
        event = fact("api", "safe")
        self.assertTrue(append_event(ledger, event))
        self.assertFalse(append_event(ledger, event))
        outside = self.tmp / "outside.jsonl"
        outside.write_text("", encoding="utf-8")
        ledger.unlink()
        try:
            ledger.symlink_to(outside)
        except OSError:
            self.skipTest("symlinks are unavailable in this environment")
        with self.assertRaisesRegex(TemporalError, "symlink"):
            append_event(ledger, event)

    def test_cross_process_writer_lock_is_visible_and_prevents_lost_updates(self):
        ledger = Path(self.cfg["project"]["knowledge_dir"]) / "temporal-facts.jsonl"
        context = multiprocessing.get_context("spawn")
        ready = context.Event()
        proceed = context.Event()
        outcome = context.Queue()
        process = context.Process(target=_paused_writer, args=(str(ledger), ready, proceed, outcome))
        process.start()
        try:
            self.assertTrue(ready.wait(15), "first process did not reach the protected publish step")
            with self.assertRaisesRegex(TemporalError, "busy"):
                append_event(ledger, fact("parent-writer", "kept"))
        finally:
            proceed.set()
            process.join(20)
        self.assertEqual(process.exitcode, 0)
        self.assertEqual(outcome.get(timeout=2), ("ok", True))
        self.assertTrue(append_event(ledger, fact("parent-writer", "kept")))
        self.assertEqual({event.id for event in read_ledger(ledger)}, {"process-writer", "parent-writer"})

    def test_failed_publish_cleans_lock_and_temporary_file_for_retry(self):
        ledger = Path(self.cfg["project"]["knowledge_dir"]) / "temporal-facts.jsonl"
        lock = ledger.with_name(f".{ledger.name}.lock")
        with mock.patch("atlaslib.temporal.os.replace", side_effect=OSError("synthetic replace failure")):
            with self.assertRaisesRegex(OSError, "synthetic replace failure"):
                append_event(ledger, fact("retry", "safe"))
        self.assertFalse(lock.exists())
        self.assertEqual(list(ledger.parent.glob(".temporal-*.tmp")), [])
        self.assertTrue(append_event(ledger, fact("retry", "safe")))
        self.assertEqual([event.id for event in read_ledger(ledger)], ["retry"])

    def test_cli_reports_a_busy_shared_temporal_writer_lock(self):
        from atlaslib.temporal import _writer_lock

        ledger = Path(self.cfg["project"]["knowledge_dir"]) / "temporal-facts.jsonl"
        with _writer_lock(ledger):
            code, output = self.run_cli(
                "facts",
                "record",
                "--id",
                "busy-cli",
                "--subject",
                "detector",
                "--predicate",
                "status",
                "--value",
                "calibrated",
                "--recorded-at",
                JAN,
                "--valid-from",
                JAN,
                "--evidence-id",
                "busy-source",
                "--citation",
                "[Xabc#2]",
            )
        self.assertEqual(code, 1)
        self.assertIn("busy", output)
        self.assertFalse(ledger.exists())

    def test_redirected_parent_is_rejected(self):
        real_parent = self.tmp / "real-parent"
        real_parent.mkdir()
        redirected_parent = self.tmp / "redirected-parent"
        try:
            redirected_parent.symlink_to(real_parent, target_is_directory=True)
        except OSError:
            redirected_parent.mkdir()
            real_check = temporal._redirected
            with mock.patch(
                "atlaslib.temporal._redirected",
                side_effect=lambda component, info: component == redirected_parent or real_check(component, info),
            ):
                with self.assertRaisesRegex(TemporalError, "symlink or redirect"):
                    append_event(redirected_parent / "temporal-facts.jsonl", fact("redirected", "blocked"))
        else:
            with self.assertRaisesRegex(TemporalError, "symlink or redirect"):
                append_event(redirected_parent / "temporal-facts.jsonl", fact("redirected", "blocked"))
        self.assertFalse((real_parent / "temporal-facts.jsonl").exists())


if __name__ == "__main__":
    unittest.main()

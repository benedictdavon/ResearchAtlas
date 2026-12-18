"""End-to-end tests for the offline controlled evaluator; all fixtures are synthetic."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from evaluation.memory_experiments import controlled
from evaluation.memory_experiments.controlled_benchmarks import export_inputs, export_scoring


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


class ControlledRunTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.histories_path = self.root / "histories.jsonl"
        self.queries_path = self.root / "queries.jsonl"
        self.labels_path = self.root / "labels.jsonl"
        write_jsonl(
            self.histories_path,
            [
                {
                    "cohort": "synthetic-development",
                    "scope_id": "scope-a",
                    "history_id": "history-a",
                    "evidence": [
                        {
                            "source_id": "src-old",
                            "order": 0,
                            "role": "user",
                            "text": "The public function should use a snake_case name and start with ra_.",
                        },
                        {
                            "source_id": "src-mid",
                            "order": 1,
                            "role": "assistant",
                            "text": "The marker is café 🛰️; output uses UTF-8 and citations.",
                        },
                        {
                            "source_id": "src-late",
                            "order": 2,
                            "role": "user",
                            "text": "For every exported function, always prefix it with ra_ and avoid a class wrapper.",
                        },
                    ],
                }
            ],
        )
        write_jsonl(
            self.queries_path,
            [
                {
                    "cohort": "synthetic-development",
                    "scope_id": "scope-a",
                    "history_id": "history-a",
                    "question_id": "q-prefix",
                    "query": "Which prefix and name style should a public function use?",
                },
                {
                    "cohort": "synthetic-development",
                    "scope_id": "scope-a",
                    "history_id": "history-a",
                    "question_id": "q-marker",
                    "query": "What marker was selected?",
                },
                {
                    "cohort": "synthetic-development",
                    "scope_id": "scope-a",
                    "history_id": "history-a",
                    "question_id": "q-unknown",
                    "query": "Which detail is unavailable?",
                },
                {
                    "cohort": "synthetic-development",
                    "scope_id": "scope-a",
                    "history_id": "history-a",
                    "question_id": "q-empty",
                    "query": "Is there an annotated source for this question?",
                },
            ],
        )
        self.run_dir = controlled.prepare(self.histories_path, self.queries_path, self.root / "run", budget=240)
        queries, _ = controlled.read_jsonl(self.run_dir / "queries.jsonl")
        histories, _ = controlled.read_jsonl(self.run_dir / "histories.jsonl")
        history_digest = controlled._history_digests(histories)[("scope-a", "history-a")]
        query_digests = {row["question_id"]: controlled.sha_object(row["query"]) for row in queries}
        labels = [
            {
                "scope_id": "scope-a",
                "history_id": "history-a",
                "question_id": "q-prefix",
                "scorable": True,
                "expected_source_ids": ["src-old", "src-late"],
                "diagnostic": "synthetic annotated rule turns",
            },
            {
                "scope_id": "scope-a",
                "history_id": "history-a",
                "question_id": "q-marker",
                "scorable": True,
                "expected_source_ids": ["src-mid"],
                "diagnostic": "synthetic annotated marker turn",
            },
            {
                "scope_id": "scope-a",
                "history_id": "history-a",
                "question_id": "q-unknown",
                "scorable": False,
                "expected_source_ids": None,
                "diagnostic": "no evidence target supplied",
            },
            {
                "scope_id": "scope-a",
                "history_id": "history-a",
                "question_id": "q-empty",
                "scorable": True,
                "expected_source_ids": [],
                "diagnostic": "known zero annotated targets",
            },
        ]
        for row in labels:
            row["history_sha256"] = history_digest
            row["query_sha256"] = query_digests[row["question_id"]]
        write_jsonl(self.labels_path, labels)

    def tearDown(self):
        self.temp.cleanup()

    def test_contexts_are_paired_label_free_and_byte_bounded(self):
        self.assertTrue(controlled.validate(self.run_dir))
        manifest = json.loads((self.run_dir / "manifest.json").read_text(encoding="utf-8"))
        histories, _ = controlled.read_jsonl(self.run_dir / "histories.jsonl")
        queries, _ = controlled.read_jsonl(self.run_dir / "queries.jsonl")
        rows, _ = controlled.read_jsonl(self.run_dir / "contexts.jsonl")
        self.assertEqual(manifest["cohort"], "synthetic-development")
        self.assertEqual(len(histories), 1)
        self.assertEqual(len(queries), 4)
        self.assertEqual(len(rows), 16)
        self.assertEqual([row["system_id"] for row in rows[:4]], list(controlled.SYSTEMS))
        self.assertEqual(manifest["accounting"]["external_calls"], 0)
        self.assertEqual(manifest["accounting"]["retry_count"], 0)
        self.assertIsNone(manifest["accounting"]["input_tokens"])
        self.assertIsNone(manifest["accounting"]["estimated_cost_usd"])
        for row in rows:
            self.assertLessEqual(len(row["context"].encode("utf-8")), 240)
            self.assertEqual(row["context_utf8_bytes"], len(row["context"].encode("utf-8")))
            self.assertEqual(row["budget_sha256"], manifest["budget_sha256"])
            self.assertEqual(row["history_sha256"], rows[0]["history_sha256"])
            expected_query = next(q for q in queries if q["question_id"] == row["question_id"])
            self.assertEqual(row["query_sha256"], controlled.sha_object(expected_query["query"]))
        d41 = next(row for row in rows if row["system_id"] == "d41" and row["question_id"] == "q-prefix")
        self.assertIn("D41", d41["label"])
        self.assertIn("[src-old:0]", d41["context"])
        self.assertIn("[src-late:0]", d41["context"])
        self.assertNotIn("café", d41["context"])

    def test_label_join_reports_retrieval_coverage_and_paired_outcomes(self):
        out = controlled.score(self.run_dir, self.labels_path, self.root / "scored")
        report = json.loads((out / "retrieval-report.json").read_text(encoding="utf-8"))
        d41 = [row for row in report["rows"] if row["system_id"] == "d41"]
        self.assertEqual(len(d41), 4)
        unknown = next(row for row in d41 if row["question_id"] == "q-unknown")
        self.assertIsNone(unknown["coverage"])
        self.assertIsNone(unknown["complete"])
        self.assertIsNone(unknown["expected_source_count"])
        self.assertEqual(unknown["coverage_status"], "unknown")
        empty = next(row for row in d41 if row["question_id"] == "q-empty")
        self.assertEqual(empty["expected_source_count"], 0)
        self.assertIsNone(empty["coverage"])
        self.assertIsNone(empty["complete"])
        self.assertEqual(empty["coverage_status"], "known_zero_targets")
        self.assertEqual(report["source_provenance"], "retrieval_diagnostic_only")
        self.assertIn("no answer accuracy", report["metric_scope"])
        self.assertEqual(report["paired_comparisons"]["d41 vs chronological"]["unscored_questions"], 2)
        self.assertEqual(report["paired_comparisons"]["d41 vs chronological"]["unknown_label_questions"], 1)
        self.assertEqual(report["paired_comparisons"]["d41 vs chronological"]["known_zero_target_questions"], 1)
        self.assertEqual(report["paired_comparisons"]["d41 vs chronological"]["paired_scored_questions"], 2)

    def test_separate_import_requires_matching_inputs_settings_and_complete_rows(self):
        contexts, _ = controlled.read_jsonl(self.run_dir / "contexts.jsonl")
        external = []
        for row in contexts:
            if row["system_id"] != "bm25":
                continue
            external.append(
                {
                    key: row[key]
                    for key in (
                        "scope_id",
                        "history_id",
                        "question_id",
                        "history_sha256",
                        "query_sha256",
                        "budget_sha256",
                        "settings",
                        "settings_sha256",
                        "context",
                        "context_sha256",
                        "context_utf8_bytes",
                        "evidence",
                        "diagnostics",
                        "accounting",
                    )
                }
            )
        external_path = self.root / "external.jsonl"
        write_jsonl(external_path, external)
        imported = controlled.import_contexts(
            self.run_dir, external_path, self.root / "imported", "external-search", "External search", "published"
        )
        self.assertTrue(controlled.validate(imported))
        imported_rows, _ = controlled.read_jsonl(imported / "contexts.jsonl")
        self.assertEqual(
            {row["provenance"] for row in imported_rows if row["system_id"] == "external-search"}, {"published"}
        )
        imported_manifest = json.loads((imported / "manifest.json").read_text(encoding="utf-8"))
        for field in ("import_read_ms", "import_validation_ms", "import_write_ms"):
            self.assertIsInstance(imported_manifest["accounting"][field], (int, float))
            self.assertGreaterEqual(imported_manifest["accounting"][field], 0)
        external_accounting = imported_manifest["accounting"]["per_system"]["external-search"]
        self.assertEqual(external_accounting["calls"], 0)
        self.assertEqual(external_accounting["retry_count"], 0)
        self.assertEqual(
            external_accounting["stored_jsonl_bytes"],
            imported_manifest["accounting"]["stored_jsonl_bytes_by_system"]["external-search"],
        )

        write_jsonl(self.root / "missing.jsonl", external[:-1])
        with self.assertRaisesRegex(ValueError, "incomplete imported context coverage"):
            controlled.import_contexts(
                self.run_dir, self.root / "missing.jsonl", self.root / "bad-missing", "partial", "Partial"
            )
        write_jsonl(self.root / "duplicate.jsonl", [*external, external[0]])
        with self.assertRaisesRegex(ValueError, "duplicate imported context"):
            controlled.import_contexts(
                self.run_dir, self.root / "duplicate.jsonl", self.root / "bad-duplicate", "duplicate", "Duplicate"
            )
        extra = [dict(row) for row in external]
        extra[-1]["question_id"] = "q-outside"
        write_jsonl(self.root / "extra.jsonl", extra)
        with self.assertRaisesRegex(ValueError, "extra imported context"):
            controlled.import_contexts(
                self.run_dir, self.root / "extra.jsonl", self.root / "bad-extra", "extra", "Extra"
            )
        mismatched = [dict(row) for row in external]
        mismatched[0]["budget_sha256"] = "0" * 64
        write_jsonl(self.root / "mismatch.jsonl", mismatched)
        with self.assertRaisesRegex(ValueError, "mismatched input or budget"):
            controlled.import_contexts(
                self.run_dir, self.root / "mismatch.jsonl", self.root / "bad-mismatch", "wrong", "Wrong"
            )
        wrong_settings = json.loads(json.dumps(external))
        wrong_settings[0]["settings"]["budget_bytes"] += 1
        wrong_settings[0]["settings_sha256"] = controlled.sha_object(wrong_settings[0]["settings"])
        write_jsonl(self.root / "wrong-settings.jsonl", wrong_settings)
        with self.assertRaisesRegex(ValueError, "settings do not match the frozen budget and renderer"):
            controlled.import_contexts(
                self.run_dir,
                self.root / "wrong-settings.jsonl",
                self.root / "bad-settings",
                "wrong-settings",
                "Wrong settings",
            )
        wrong_citation = json.loads(json.dumps(external))
        evidence_row = next(row for row in wrong_citation if row["evidence"])
        old_source = evidence_row["evidence"][0]["source_id"]
        evidence_row["evidence"][0]["source_id"] = next(
            source for source in ("src-old", "src-mid", "src-late") if source != old_source
        )
        write_jsonl(self.root / "wrong-citation.jsonl", wrong_citation)
        with self.assertRaisesRegex(ValueError, "citation missing from context"):
            controlled.import_contexts(
                self.run_dir, self.root / "wrong-citation.jsonl", self.root / "bad-citation", "wrong-cite", "Wrong"
            )

        foreign_text = json.loads(json.dumps(external))
        evidence_row = next(row for row in foreign_text if row["evidence"])
        evidence_ref = evidence_row["evidence"][0]
        old_block = f"{evidence_ref['citation']} {evidence_ref['text']}"
        new_excerpt = "text copied from a different synthetic history"
        evidence_row["context"] = evidence_row["context"].replace(
            old_block, f"{evidence_ref['citation']} {new_excerpt}"
        )
        evidence_ref["text"] = new_excerpt
        evidence_row["context_sha256"] = controlled.sha_bytes(evidence_row["context"].encode("utf-8"))
        evidence_row["context_utf8_bytes"] = len(evidence_row["context"].encode("utf-8"))
        write_jsonl(self.root / "foreign-evidence.jsonl", foreign_text)
        with self.assertRaisesRegex(ValueError, "evidence excerpt is outside its source history"):
            controlled.import_contexts(
                self.run_dir,
                self.root / "foreign-evidence.jsonl",
                self.root / "bad-foreign-evidence",
                "foreign-evidence",
                "Foreign evidence",
            )

    def test_downstream_scores_bind_to_exact_context_and_shared_reader_judge_settings(self):
        contexts, _ = controlled.read_jsonl(self.run_dir / "contexts.jsonl")
        reader = {"model": "synthetic-reader-v1", "prompt_sha256": "a" * 64}
        judge = {"rubric": "synthetic-rubric-v1", "version": "1"}
        scores = [
            {
                "scope_id": row["scope_id"],
                "history_id": row["history_id"],
                "question_id": row["question_id"],
                "system_id": row["system_id"],
                **{
                    field: row[field]
                    for field in (
                        "context_sha256",
                        "history_sha256",
                        "query_sha256",
                        "budget_sha256",
                        "settings_sha256",
                    )
                },
                "reader_settings": reader,
                "judge_settings": judge,
                "score": 0.0,
            }
            for row in contexts
        ]
        score_path = self.root / "downstream.jsonl"
        write_jsonl(score_path, scores)
        out = controlled.import_downstream(
            self.run_dir, score_path, self.root / "downstream-output", "synthetic-reader-judge", "published"
        )
        report = json.loads((out / "downstream-report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["provenance"], "published")
        self.assertEqual(report["reader_settings_sha256"], controlled.sha_object(reader))
        self.assertEqual(report["judge_settings_sha256"], controlled.sha_object(judge))
        self.assertEqual(len(report["rows"]), len(contexts))
        self.assertEqual(report["rows"][0]["score"], 0.0)

        bad_settings = [dict(row) for row in scores]
        bad_settings[-1] = dict(bad_settings[-1], judge_settings={"rubric": "different"})
        write_jsonl(self.root / "bad-settings.jsonl", bad_settings)
        with self.assertRaisesRegex(ValueError, "mismatched reader or judge settings"):
            controlled.import_downstream(
                self.run_dir, self.root / "bad-settings.jsonl", self.root / "bad-settings-output", "bad"
            )
        for field in ("history_sha256", "query_sha256", "budget_sha256", "settings_sha256"):
            write_jsonl(score_path, [dict(scores[0], **{field: "0" * 64}), *scores[1:]])
            with self.assertRaisesRegex(ValueError, "different context"):
                controlled.import_downstream(self.run_dir, score_path, self.root / "wrong-input", "wrong")
        bad_context = [dict(row) for row in scores]
        bad_context[0] = dict(bad_context[0], context_sha256="0" * 64)
        write_jsonl(self.root / "bad-context.jsonl", bad_context)
        with self.assertRaisesRegex(ValueError, "different context"):
            controlled.import_downstream(
                self.run_dir, self.root / "bad-context.jsonl", self.root / "bad-context-output", "bad"
            )

    def test_tampering_and_incomplete_rows_fail_validation(self):
        duplicate_run = self.root / "duplicate-run"
        shutil.copytree(self.run_dir, duplicate_run)
        rows, _ = controlled.read_jsonl(duplicate_run / "contexts.jsonl")
        write_jsonl(duplicate_run / "contexts.jsonl", rows[:-1])
        with self.assertRaisesRegex(ValueError, "run file hash mismatch"):
            controlled.validate(duplicate_run)
        with self.assertRaises(FileExistsError):
            controlled.prepare(self.histories_path, self.queries_path, self.run_dir, budget=240)

    def test_score_rejects_missing_extra_and_out_of_history_labels(self):
        valid, _ = controlled.read_jsonl(self.labels_path)
        write_jsonl(self.root / "missing-labels.jsonl", valid[:-1])
        with self.assertRaisesRegex(ValueError, "incomplete scoring coverage"):
            controlled.score(self.run_dir, self.root / "missing-labels.jsonl", self.root / "missing-label-output")
        write_jsonl(self.root / "duplicate-labels.jsonl", [*valid, valid[0]])
        with self.assertRaisesRegex(ValueError, "duplicate scoring row"):
            controlled.score(self.run_dir, self.root / "duplicate-labels.jsonl", self.root / "duplicate-label-output")
        extra = [dict(row) for row in valid]
        extra[-1]["question_id"] = "q-outside"
        write_jsonl(self.root / "extra-labels.jsonl", extra)
        with self.assertRaisesRegex(ValueError, "extra scoring row"):
            controlled.score(self.run_dir, self.root / "extra-labels.jsonl", self.root / "extra-label-output")
        outside = [dict(row) for row in valid]
        outside[0] = dict(outside[0], expected_source_ids=["not-in-history"])
        write_jsonl(self.root / "outside-labels.jsonl", outside)
        with self.assertRaisesRegex(ValueError, "out-of-history"):
            controlled.score(self.run_dir, self.root / "outside-labels.jsonl", self.root / "outside-label-output")
        stale = [dict(row) for row in valid]
        stale[0]["query_sha256"] = "0" * 64
        write_jsonl(self.root / "stale-labels.jsonl", stale)
        with self.assertRaisesRegex(ValueError, "do not match the frozen history and query"):
            controlled.score(self.run_dir, self.root / "stale-labels.jsonl", self.root / "stale-label-output")

    def test_sentence_offsets_preserve_metadata_and_source_whitespace(self):
        histories, _ = controlled.read_jsonl(self.histories_path)
        item = histories[0]["evidence"][0]
        item.update(
            role="user", timestamp="2026-01-05", text="An intro. Use function names\n\n    like_this.\u2028More."
        )
        write_jsonl(self.histories_path, histories)
        run = controlled.prepare(self.histories_path, self.queries_path, self.root / "multiline", budget=400)
        _, manifest, hs, qs, cs = controlled._load_run(run)
        row = next(r for r in cs if r["system_id"] == "d41")
        self.assertIn("[src-old:1] 2026-01-05 user: Use function names\n\n    like_this.", row["context"])
        labels, _ = controlled.read_jsonl(self.labels_path)
        for label in labels:
            label["history_sha256"] = row["history_sha256"]
        write_jsonl(self.labels_path, labels)
        out = controlled.score(run, self.labels_path, self.root / "partial")
        scores, _ = controlled.read_jsonl(out / "retrieval-rows.jsonl")
        hit = next(r for r in scores if r["system_id"] == "d41" and r["question_id"] == "q-prefix")
        self.assertTrue(hit["complete"])
        self.assertFalse(hit["whole_complete"])
        self.assertEqual(hit["whole_source_ids"], ["src-late"])
        row["context"] = row["context"].replace("src-old:1", "src-old:0")
        row["evidence"][0]["citation"] = "[src-old:0]"
        row["context_sha256"] = controlled.sha_bytes(row["context"].encode())
        with self.assertRaisesRegex(ValueError, "outside its source"):
            controlled._validate_context_row(row, qs[0], hs[0], 400, row["history_sha256"], manifest["budget_sha256"])

    def test_metadata_reservation_preserves_late_high_priority_sentence(self):
        history = {
            "evidence": [
                dict(source_id=str(n), role="user", speaker="Project manager", text=t)
                for n, t in enumerate(("Function names vary.", "Always use function prefix ra_."))
            ]
        }
        plain = controlled._select_context("d41", history, "", 83)[0]
        reserved = controlled._select_context("d41-reserved", history, "", 83)[0]
        self.assertIn("names vary", plain)
        self.assertNotIn("ra_", plain)
        self.assertIn("ra_", reserved)
        self.assertLessEqual(len(reserved.encode()), 83)

    def test_duplicate_json_keys_rejected(self):
        self.histories_path.write_text('{"id":1,"id":2}', encoding="utf8")
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            controlled.read_jsonl(self.histories_path)

    def test_freeze_rejects_label_fields_in_history_input(self):
        histories, _ = controlled.read_jsonl(self.histories_path)
        histories[0]["reference_answer"] = "This field must never enter a frozen run."
        write_jsonl(self.root / "with-labels.jsonl", histories)
        with self.assertRaisesRegex(ValueError, "keep labels out"):
            controlled.prepare(self.root / "with-labels.jsonl", self.queries_path, self.root / "bad-run", budget=240)


class BenchmarkAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def _manifest(self, directory, case="case-001", **extra):
        directory.mkdir(parents=True)
        write_json(directory / "manifest.json", {"cases": [{"case": case, **extra}]})
        return directory

    def test_longmemeval_export_does_not_read_reference_until_scoring(self):
        directory = self._manifest(self.root / "longmemeval" / "pilot", id="question-1")
        base = directory / "case-001"
        base.mkdir()
        write_json(base / "question.json", {"text": "Which style was requested?"})
        write_json(
            base / "contexts.json",
            {
                "B": {
                    "context": (
                        "[S001.1] 2026-01-01 09:00 user: Use snake_case for function names.\n\n"
                        "[S001.2] 2026-01-01 09:01 assistant: I will use snake_case.\n"
                    )
                }
            },
        )
        histories, queries = export_inputs("longmemeval", directory)
        self.assertEqual([row["source_id"] for row in histories[0]["evidence"]], ["S001.1", "S001.2"])
        self.assertEqual(queries[0]["query"], "Which style was requested?")
        write_json(base / "reference.json", {"eligible_turns": ["S001.1"]})
        labels = export_scoring("longmemeval", directory)
        self.assertEqual(labels[0]["expected_source_ids"], ["S001.1"])
        histories_path, queries_path = self.root / "histories.jsonl", self.root / "queries.jsonl"
        write_jsonl(histories_path, histories)
        write_jsonl(queries_path, queries)
        run = controlled.prepare(histories_path, queries_path, self.root / "frozen")
        frozen_contexts, _ = controlled.read_jsonl(run / "contexts.jsonl")
        self.assertTrue(any("2026-01-01 09:00 user:" in row["context"] for row in frozen_contexts))
        labels_path = self.root / "bound-labels.jsonl"
        self.assertEqual(controlled.export_labels("longmemeval", directory, labels_path, run), 1)
        bound, _ = controlled.read_jsonl(labels_path)
        self.assertEqual(bound[0]["expected_source_ids"], ["S001.1"])
        self.assertEqual(
            bound[0]["history_sha256"],
            controlled._history_digests(histories)[("longmemeval-case-001", "history-case-001")],
        )
        self.assertEqual(bound[0]["query_sha256"], controlled.sha_object("Which style was requested?"))

        write_json(base / "question.json", {"date": "2026-01-02", "text": "Which style was requested?"})
        with self.assertRaisesRegex(ValueError, "differ from frozen"):
            controlled.export_labels("longmemeval", directory, self.root / "stale.jsonl", run)
        write_json(base / "question.json", {"text": "Which style was requested?"})
        path = base / "contexts.json"
        path.write_text(path.read_text().replace("snake_case", "camelCase"), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "differ from frozen"):
            controlled.export_labels("longmemeval", directory, self.root / "stale.jsonl", run)

    def test_amabench_explicit_targets_and_memorycode_unknown_labels(self):
        ama = self._manifest(self.root / "amabench" / "pilot")
        base = ama / "case-001"
        base.mkdir()
        write_json(base / "case.json", {"questions": [{"uuid": "ama-q1", "text": "What happened in step 2?"}]})
        write_json(
            base / "steps.json",
            [
                {"turn_idx": 1, "action": "open file", "observation": "opened"},
                {"turn_idx": 2, "action": "run check", "observation": "check passed"},
            ],
        )
        histories, queries = export_inputs("amabench", ama)
        self.assertEqual(len(histories[0]["evidence"]), 2)
        self.assertEqual(queries[0]["question_id"], "ama-q1")
        ama_labels = export_scoring("amabench", ama)
        self.assertEqual(ama_labels[0]["expected_source_ids"], ["step-2"])

        memory = self._manifest(self.root / "memorycode" / "pilot")
        base = memory / "case-001"
        base.mkdir()
        write_json(
            base / "case.json",
            {
                "context": {"mentor": "Mira", "mentee": "Lee"},
                "tasks": [{"index": 0, "text": "a function that merges two lists"}],
            },
        )
        write_json(base / "sessions.json", ["Mira: Prefix helpers with ra_.\n\nLee: Understood."])
        memory_histories, memory_queries = export_inputs("memorycode", memory)
        self.assertEqual([item["role"] for item in memory_histories[0]["evidence"]], ["user", "assistant"])
        self.assertEqual([item["speaker"] for item in memory_histories[0]["evidence"]], ["Mira", "Lee"])
        self.assertEqual(memory_queries[0]["question_id"], "0")
        memory_labels = export_scoring("memorycode", memory)
        self.assertFalse(memory_labels[0]["scorable"])
        self.assertIsNone(memory_labels[0]["expected_source_ids"])
        memory_histories_path, memory_queries_path = self.root / "mc-histories.jsonl", self.root / "mc-queries.jsonl"
        write_jsonl(memory_histories_path, memory_histories)
        write_jsonl(memory_queries_path, memory_queries)
        memory_run = controlled.prepare(memory_histories_path, memory_queries_path, self.root / "mc-frozen")
        memory_contexts, _ = controlled.read_jsonl(memory_run / "contexts.jsonl")
        self.assertTrue(any("Mira:" in row["context"] and "Lee:" in row["context"] for row in memory_contexts))
        memory_labels_path = self.root / "mc-labels.jsonl"
        self.assertEqual(controlled.export_labels("memorycode", memory, memory_labels_path, memory_run), 1)
        bound_memory_labels, _ = controlled.read_jsonl(memory_labels_path)
        self.assertFalse(bound_memory_labels[0]["scorable"])
        self.assertIsNone(bound_memory_labels[0]["expected_source_ids"])

    def test_sealed_input_directory_is_rejected(self):
        directory = self.root / "holdout100"
        directory.mkdir()
        with self.assertRaisesRegex(ValueError, "sealed holdout"):
            export_inputs("amabench", directory)


if __name__ == "__main__":
    unittest.main()

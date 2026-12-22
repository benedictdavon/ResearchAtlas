"""P1: working-memory pages (CURRENT_STATE.md, handovers/<task-id>.md) and `researchatlas state` (D33).

These are deterministic fixture checks: required fields, ids, links, ownership and staleness signals. They cannot
show that an agent follows the procedure; that is scored separately (evaluation/project_memory, P6).
"""

import contextlib
import io
import re
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_atlas import TempAtlasCase  # noqa: E402

from atlaslib.cli import main  # noqa: E402
from atlaslib.state import (  # noqa: E402
    HANDOVER_REQUIRED,
    STATE_REQUIRED,
    TASK_ID_RE,
    check_state,
    parse_fields,
)

REPO = Path(__file__).resolve().parent.parent
EXAMPLE = REPO / "examples" / "demo" / "knowledge"
TEMPLATES = REPO / "docs" / "templates" / "working-memory"

STATE_12 = """# Project state
Updated UTC: 2026-12-10T10:00:00Z
Revision: 12
Project: demo-lab
Base: main @ 0123abc
Objective: compare the new loader with baseline v2 on validation split B.
Constraints: seed 937, no test split, no second job while run-42 is active.
Current decision: decisions.md#validation-split [file:config/eval.toml]
Last verified: manifest recorded run-42, split B, seed 937. [file:runs/42/manifest.json]
Active task: eval-07, owner worker-1, handovers/eval-07.md
Active task: loader-08, owner worker-2, handovers/loader-08.md
Blocked: no final metrics yet. Job status must be checked again.
Next safe action: inspect run-42 status and verify the output manifest.
"""


def handover(
    task, owner, status="waiting", read=12, project="demo-lab", observed=None, job="runner demo-local, run-42"
):
    observed = observed or "epoch 3 completed. [file:runs/42/progress.json]"
    return (
        f"# {task}\nProject: {project}\nOwner: {owner}\nState revision read: {read}\n"
        "Branch and commit: feature/loader @ 4567def\nScope: evaluation only, runs/42/\n"
        f"Status: {status}\nLast checked UTC: 2026-12-10T10:02:00Z\n"
        "Inputs: dataset-v2, split B, seed 937, config/eval.toml\n"
        f"Job identity: {job}\nObserved: {observed}\n"
        "Attempted: validation. Exit code unknown. No final metric yet.\n"
        "Do not repeat: job submission. Confirm the runner state before any retry.\n"
        "Next safe action: inspect the run-42 manifest and final result.\n"
        "Acceptance: matching run ID, commit, split, seed, exit 0 and finite validation score.\n"
    )


def merge(kdir, task, status, date="2026-12-11"):
    """The documented coordinator merge (docs/working-memory.md, Merge), applied mechanically for the fixture:
    re-read the state, change only the merged task's line, bump the revision once, never touch other tasks.
    Re-applying an identical update is a no-op."""
    path = kdir / "CURRENT_STATE.md"
    text = path.read_text(encoding="utf-8")
    closed = f"Closed task: {task} {status} {date}, handovers/{task}.md"
    if closed in text:
        return text  # identical update already accepted: nothing changes, no revision bump
    lines = []
    for line in text.splitlines():
        if line.startswith(f"Active task: {task},"):
            line = closed
        elif line.startswith("Revision:"):
            line = f"Revision: {int(line.split(':', 1)[1]) + 1}"
        lines.append(line)
    new = "\n".join(lines) + "\n"
    path.write_text(new, encoding="utf-8", newline="\n")
    return new


def codes(issues):
    return sorted(code for code, _, _ in issues["warnings"])


class StateCase(TempAtlasCase):
    def setUp(self):
        super().setUp()
        self.kdir = self.cfg["project"]["knowledge_dir"]
        (self.kdir / "handovers").mkdir(parents=True)

    def write(self, rel, text):
        path = self.kdir / rel
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    def snapshot(self):
        return {p.relative_to(self.tmp): p.read_bytes() for p in sorted(self.tmp.rglob("*")) if p.is_file()}

    def run_state(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main(["--config", str(self.cfg_path), "state", *argv])
        return rc, out.getvalue(), err.getvalue()


class ExampleAndTemplateTests(StateCase):
    def test_cold_start_example_names_every_fact_without_a_transcript(self):
        shutil.copytree(EXAMPLE, self.kdir, dirs_exist_ok=True)
        summary, issues = check_state(self.kdir, project="birdsong")
        self.assertEqual(issues["warnings"], [])
        text = (self.kdir / "CURRENT_STATE.md").read_text(encoding="utf-8")
        task = summary["active"][0]
        hand = (self.kdir / "handovers" / f"{task['id']}.md").read_text(encoding="utf-8")
        self.assertEqual(summary["fields"]["Project"], "birdsong")
        self.assertRegex(summary["fields"]["Base"], r"@ [0-9a-f]{7}")
        self.assertEqual(task["id"], "exp014-cnn-site")
        for fact in ("site_folds.json", "seed 937", "run 14", "Blocked:", "Next safe action:"):
            self.assertIn(fact, text + hand, fact)
        self.assertEqual([c for c, _, _ in issues["notes"]], ["last-observation"])

    def test_example_index_links_resolve_and_state_fits_budget(self):
        index = (EXAMPLE / "INDEX.md").read_text(encoding="utf-8")
        for target in re.findall(r"\]\(([^)#]+)\)", index):
            self.assertTrue((EXAMPLE / target).is_file(), target)
        self.assertIn("CURRENT_STATE.md", index)
        size = len(index) + len((EXAMPLE / "CURRENT_STATE.md").read_text(encoding="utf-8"))
        self.assertLess(size, 8000)

    def test_templates_carry_every_required_field(self):
        state = dict((k, v) for _, k, v in parse_fields((TEMPLATES / "CURRENT_STATE.md").read_text(encoding="utf-8")))
        hand = dict(
            (k, v) for _, k, v in parse_fields((TEMPLATES / "handovers/task-id.md").read_text(encoding="utf-8"))
        )
        self.assertTrue(set(STATE_REQUIRED) <= set(state), set(STATE_REQUIRED) - set(state))
        self.assertTrue(set(HANDOVER_REQUIRED) <= set(hand), set(HANDOVER_REQUIRED) - set(hand))
        for name in (
            "INDEX.md",
            "decisions.md",
            "architecture.md",
            "failures.md",
            "experiments.md",
            "open_questions.md",
        ):
            self.assertTrue((TEMPLATES / name).is_file(), name)

    def test_task_id_rule(self):
        for good in ("eval-07", "loader-08", "a", "x" * 40):
            self.assertRegex(good, TASK_ID_RE)
        for bad in ("Eval-07", "-x", "eval_07", "../x", "a/b", "x" * 41, "", "eval 07", "é"):
            self.assertIsNone(TASK_ID_RE.fullmatch(bad), bad)


class StateAcceptanceTests(StateCase):
    def setUp(self):
        super().setUp()
        self.write("CURRENT_STATE.md", STATE_12)
        self.write("handovers/eval-07.md", handover("eval-07", "worker-1"))
        self.write("handovers/loader-08.md", handover("loader-08", "worker-2", job="none"))

    def test_two_workers_at_revision_12_both_survive_the_merges(self):
        self.write("handovers/eval-07.md", handover("eval-07", "worker-1", "verified"))
        merge(self.kdir, "eval-07", "verified")
        _, issues = check_state(self.kdir, project="demo-lab")
        # Worker 2 wrote against revision 12; the state is now 13, so its merge must re-read first.
        self.assertIn("stale-read", codes(issues))
        self.write("handovers/loader-08.md", handover("loader-08", "worker-2", "verified", job="none"))
        final = merge(self.kdir, "loader-08", "verified")
        self.assertIn("Revision: 14", final)
        self.assertIn("Closed task: eval-07 verified", final)
        self.assertIn("Closed task: loader-08 verified", final)
        self.assertEqual(final.count("task:"), 2)

    def test_repeating_an_accepted_update_changes_nothing(self):
        self.write("handovers/eval-07.md", handover("eval-07", "worker-1", "verified"))
        first = merge(self.kdir, "eval-07", "verified")
        self.assertEqual(merge(self.kdir, "eval-07", "verified"), first)
        self.assertEqual(first.count("Revision: 13"), 1)

    def test_handover_for_another_project_is_flagged_and_nothing_is_written(self):
        self.write("handovers/eval-07.md", handover("eval-07", "worker-1", project="other-lab"))
        before = self.snapshot()
        rc, out, _ = self.run_state()
        self.assertEqual(rc, 0)
        self.assertIn("project-mismatch", out)
        self.assertEqual(self.snapshot(), before)

    def test_state_for_another_project_than_the_config_is_flagged(self):
        _, issues = check_state(self.kdir, project="demo_project")
        self.assertIn("project-mismatch", codes(issues))

    def test_missing_and_orphan_handovers(self):
        (self.kdir / "handovers" / "loader-08.md").unlink()
        self.write("handovers/stray-09.md", handover("stray-09", "worker-3"))
        _, issues = check_state(self.kdir, project="demo-lab")
        self.assertIn("no-handover", codes(issues))
        self.assertIn("orphan-handover", codes(issues))

    def test_interrupted_job_is_a_last_observation_not_a_fact(self):
        rc, out, _ = self.run_state()
        self.assertEqual(rc, 0)
        self.assertIn("last-observation", out)
        self.assertIn("runner demo-local, run-42", out)
        self.assertIn("2026-12-10T10:02:00Z", out)
        self.assertRegex(out, r"verify .*before")

    def test_false_completion_stays_flagged(self):
        self.write("handovers/eval-07.md", handover("eval-07", "worker-1", "verified", observed="exit 0, done"))
        _, issues = check_state(self.kdir, project="demo-lab")
        self.assertIn("unverified-completion", codes(issues))
        self.assertIn("finished-but-active", codes(issues))

    def test_cancelled_task_listed_as_active_is_flagged(self):
        self.write("handovers/loader-08.md", handover("loader-08", "worker-2", "cancelled", job="none"))
        _, issues = check_state(self.kdir, project="demo-lab")
        self.assertIn("finished-but-active", codes(issues))

    def test_closed_in_state_but_still_open_in_handover(self):
        self.write(
            "CURRENT_STATE.md",
            STATE_12.replace(
                "Active task: loader-08, owner worker-2, handovers/loader-08.md",
                "Closed task: loader-08 verified 2026-12-11, handovers/loader-08.md",
            ),
        )
        _, issues = check_state(self.kdir, project="demo-lab")
        self.assertIn("open-but-closed", codes(issues))

    def test_bad_ids_statuses_duplicates_and_owner_mismatch(self):
        self.write(
            "CURRENT_STATE.md",
            STATE_12 + "Active task: ../../outside, owner x, handovers/../../outside.md\n"
            "Active task: eval-07, owner worker-9, handovers/eval-07.md\n",
        )
        self.write("handovers/loader-08.md", handover("loader-08", "worker-2", "finished"))
        _, issues = check_state(self.kdir, project="demo-lab")
        found = codes(issues)
        for code in ("bad-id", "duplicate-task", "bad-status"):
            self.assertIn(code, found)

    def test_owner_mismatch(self):
        self.write("handovers/eval-07.md", handover("eval-07", "worker-5"))
        _, issues = check_state(self.kdir, project="demo-lab")
        self.assertIn("owner-mismatch", codes(issues))

    def test_missing_required_fields_and_bad_revision(self):
        self.write(
            "CURRENT_STATE.md",
            STATE_12.replace("Revision: 12\n", "Revision: twelve\n").replace(
                "Objective: compare the new loader with baseline v2 on validation split B.\n", ""
            ),
        )
        _, issues = check_state(self.kdir, project="demo-lab")
        self.assertIn("missing-field", codes(issues))
        self.assertIn("bad-field", codes(issues))

    def test_fields_inside_code_fences_are_ignored(self):
        fields = parse_fields("Project: a\n```\nProject: b\n```\n~~~\nStatus: x\n~~~\nOwner: c\n")
        self.assertEqual([(k, v) for _, k, v in fields], [("Project", "a"), ("Owner", "c")])

    def test_long_lines_parse_in_linear_time(self):
        import time

        t0 = time.perf_counter()
        fields = parse_fields("Objective: a" + " " * 50_000 + "b\nOwner:   worker-1   \n")
        self.assertLess(time.perf_counter() - t0, 1.0)
        self.assertEqual(fields[1][1:], ("Owner", "worker-1"))

    def test_over_budget_state_is_flagged(self):
        self.write("INDEX.md", "# x\n" + "filler line\n" * 800)
        _, issues = check_state(self.kdir, project="demo-lab")
        self.assertIn("over-budget", codes(issues))

    def test_check_flag_sets_the_exit_code_and_missing_state_is_guidance(self):
        self.write("handovers/eval-07.md", handover("eval-07", "worker-5"))
        rc, _, _ = self.run_state("--check")
        self.assertEqual(rc, 1)
        (self.kdir / "CURRENT_STATE.md").unlink()
        rc, out, _ = self.run_state()
        self.assertEqual(rc, 0)
        self.assertIn("no CURRENT_STATE.md", out)

    def test_handovers_stay_out_of_find_and_cited_paths(self):
        from atlaslib.refresh import cited_paths

        self.write("handovers/eval-07.md", handover("eval-07", "worker-1") + "`/mnt/data/secret/handover.csv`\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["--config", str(self.cfg_path), "find", "handover.csv"])
        self.assertIn("No match", out.getvalue())
        self.assertNotIn("/mnt/data/secret/handover.csv", [p for p, _, _ in cited_paths(self.cfg)])


if __name__ == "__main__":
    unittest.main()

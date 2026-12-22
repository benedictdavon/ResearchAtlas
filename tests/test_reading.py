"""The shorter reading view and reading only what is new (D58). Synthetic transcripts only."""

import contextlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from test_atlas import (  # noqa: E402
    CX_CHILD,
    CX_ROOT,
    ROOT_DP,
    TempAtlasCase,
    cl_text,
    cl_tool,
    cl_user,
    cx_call,
    cx_meta,
    cx_msg,
    dump_jsonl,
)

from atlaslib.cli import main  # noqa: E402
from atlaslib.core import read_jsonl, work_paths  # noqa: E402
from atlaslib.reading import compact, routine_command, split_parts  # noqa: E402
from atlaslib.review import load_ledger  # noqa: E402

CL = "5a1c3e9b-ace1-4efc-a261-57553cba4e4d"


def run(command):
    return cx_call("exec_command", {"cmd": command})


class RoutineCommandTests(unittest.TestCase):
    def test_reading_searching_and_status_are_routine(self):
        for command in (
            "ls -la src",
            "cd /repo && git status --short; git log --oneline -3 | head",
            "git -C /repo --no-pager diff --stat",
            "grep -rn 'rm -rf' docs | wc -l",
            "sed -n 1,20p a.py 2>/dev/null",
            "Get-Content a.py | Select-Object -First 5",
            "$p = Get-Content a.py; $p | Measure-Object -Line",
            "gh pr view 3 --json state",
            "ruff check . && ruff format --check .",
            'rg "a;b|c" src',
            "find . -name '*.py'",
        ):
            with self.subTest(command=command):
                self.assertTrue(routine_command(command))

    def test_anything_that_can_change_state_or_is_unknown_stays_visible(self):
        for command in (
            "rm -rf build",
            "ls; rm -rf build",
            "cat a > b",
            "cat a >> b",
            "echo $(rm x)",
            "echo `rm x`",
            "cat <<'EOF'",
            "sed -i s/a/b/ f",
            "find . -name x -delete",
            "find . -exec rm {} +",
            "sort a -o b",
            "git commit -m 'x'",
            "git -C /repo push",
            "git branch -D x",
            "gh pr merge 3",
            "gh api -X DELETE x",
            "ruff check --fix .",
            "ruff format .",
            "python -m unittest",
            "curl https://example.org",
            "Get-ChildItem x | Remove-Item",
            "unknown-tool --list",
            "./deploy.sh",
            "MODE=prod ./deploy.sh",
            "cat list | xargs rm",
            # line breaks are collapsed to spaces in condensed files
            "Get-Content a.txt Remove-Item b.txt",
            "ls src rm -rf src",
            "cat a.py python run.py",
            "git status git commit -m x",
            # quotes whose end depends on the shell
            r'grep "a\"b" ; rm x',
            r'grep "a\" ; rm x',
            "grep 'unfinished ; rm x",
            "",
        ):
            with self.subTest(command=command):
                self.assertFalse(routine_command(command))


class CompactTests(unittest.TestCase):
    def test_hidden_steps_keep_line_numbers_and_changed_files(self):
        lines = [
            "### 2026-10-10 10:00 USER",
            "- Read /not/a/step, I typed this",
            "",
            "### 2026-10-10 10:01 AGENT",
            "Plan:",
            "- Read the docs",
            "",
            "- Read /repo/a.py",
            "- `$ git status` (in /repo)",
            "- Edit /repo/a.py",
            "- Edit /repo/a.py",
            "- `$ python run.py --lr 0.1` (in /repo)",
            "- `$ python other.py` (in /elsewhere)",
            "- patch: b.py",
            "- Agent: helper — do it",
        ]
        self.assertEqual(
            compact(lines, 11, "/repo")[7:],
            [
                "- [2 routine steps hidden, lines 18-21; changed: a.py]",
                "- `$ python run.py --lr 0.1`",
                "- `$ python other.py` (in /elsewhere)",
                "- [line 24; changed: b.py]",
                "- Agent: helper — do it",
            ],
        )
        self.assertEqual(compact(lines, 11, "/repo")[:7], lines[:7])

    def test_long_visible_command_is_capped_and_points_to_its_line(self):
        out = compact(["### 2026-10-10 10:01 AGENT", f"- `$ python run.py {'x' * 300}`"], 1, None)
        self.assertTrue(out[1].endswith("…` [full: line 2]"))
        self.assertLess(len(out[1]), 240)


class ReadCommandTests(TempAtlasCase):
    def codex(self, records, sid=CX_ROOT):
        path = self.tmp / "codex" / "sessions" / f"rollout-2026-10-10T10-00-00-{sid}.jsonl"
        dump_jsonl(path, [cx_meta(sid), *records])

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main(["--config", str(self.cfg_path), *args])
        return rc, out.getvalue(), err.getvalue()

    BASE = (
        cx_msg("user", "First request"),
        run("git status"),
        cx_msg("assistant", "First answer", phase="final_answer"),
    )

    def test_views_and_line_ranges(self):
        self.codex(self.BASE)
        self.cli("extract")
        rc, short, _ = self.cli("read", CX_ROOT[:13])
        self.assertEqual(rc, 0)
        self.assertIn("1 routine step hidden, line 12", short)
        self.assertNotIn("git status", short)
        self.assertIn("git status", self.cli("read", f"codex:{CX_ROOT}", "--full")[1])
        self.assertEqual(self.cli("read", CX_ROOT, "--lines", "12")[1], "- `$ git status`\n")
        (row,) = read_jsonl(work_paths(self.cfg)["sessions_index"])
        before = (self.cfg["home"] / row["condensed_path"]).read_text(encoding="utf-8")
        self.assertEqual(self.cli("read", CX_ROOT, "--full")[1], before)

    def test_new_shows_only_what_was_added_with_context(self):
        self.codex(self.BASE)
        self.cli("extract")
        self.cli("mark-reviewed", CX_ROOT)
        self.assertIn("nothing new", self.cli("read", CX_ROOT, "--new")[1])
        self.codex([*self.BASE, cx_msg("user", "Second request"), run("python train.py")])
        self.cli("extract")
        rc, out, err = self.cli("read", CX_ROOT, "--new")
        self.assertEqual((rc, err), (0, ""))
        context, _, new = out.partition("[new since the review]")
        self.assertIn("First request", context)
        self.assertIn("First answer", context)
        self.assertNotIn("First", new)
        self.assertIn("Second request", new)
        self.assertIn("python train.py", new)

    def test_steps_added_under_an_old_heading_show_that_section_again(self):
        self.codex([cx_msg("user", "Go"), run("python one.py")])
        self.cli("extract")
        self.cli("mark-reviewed", CX_ROOT)
        self.codex([cx_msg("user", "Go"), run("python one.py"), run("python two.py")])
        self.cli("extract")
        new = self.cli("read", CX_ROOT, "--new")[1].partition("[new since the review]")[2]
        self.assertIn("python one.py", new)
        self.assertIn("python two.py", new)

    def test_changed_or_unrecorded_history_is_shown_in_full(self):
        self.codex(self.BASE)
        self.cli("extract")
        rc, out, err = self.cli("read", CX_ROOT, "--new")
        self.assertIn("never reviewed", err)
        self.assertIn("First request", out)
        self.cli("mark-reviewed", CX_ROOT)
        self.codex([cx_msg("user", "Rewritten request"), *self.BASE[1:], cx_msg("user", "Second request")])
        self.cli("extract")
        rc, out, err = self.cli("read", CX_ROOT, "--new")
        self.assertIn("changed or was not recorded", err)
        self.assertIn("Rewritten request", out)

    def test_ledger_keeps_its_format_and_lost_marks_mean_a_full_read(self):
        self.codex(self.BASE)
        self.cli("extract")
        self.cli("mark-reviewed", CX_ROOT)
        (row,) = load_ledger(self.cfg["project"]["review_ledger"]).values()
        self.assertEqual(set(row), {"session", "reviewed", "sha", "bytes", "note"})
        (work_paths(self.cfg)["work"] / "reviewed_bodies.jsonl").unlink()
        rc, out, err = self.cli("read", CX_ROOT, "--new")
        self.assertEqual(rc, 0)
        self.assertIn("not recorded", err)
        self.assertIn("First request", out)

    def test_a_list_item_in_agent_text_is_not_a_step(self):
        path = self.tmp / "claude" / "projects" / "p" / f"{CL}.jsonl"
        dump_jsonl(
            path,
            [
                cl_user("go"),
                cl_text("Notes:\n- Read /x/y\n\nDone reading.", idx=0),
                cl_tool("Read", {"file_path": "/x/z"}, idx=1),
            ],
        )
        self.cli("extract")
        out = self.cli("read", CL)[1]
        self.assertIn("- Read /x/y", out)
        self.assertNotIn("/x/z", out)

    def test_session_that_grows_during_a_review_keeps_its_place(self):
        self.codex(self.BASE)
        report = self.tmp / "report.txt"
        report.write_text(self.cli("refresh", "--no-verify-cited")[1], encoding="utf-8")
        self.codex([*self.BASE, cx_msg("user", "Second request")])
        self.cli("extract")
        self.assertIn("stays pending", self.cli("mark-reviewed", "--report", str(report))[1])
        rc, out, err = self.cli("read", CX_ROOT, "--new")
        self.assertEqual((rc, err), (0, ""))
        self.assertIn("Second request", out.partition("[new since the review]")[2])
        # A later refresh, before the next review, must not move the place.
        self.cli("refresh", "--no-verify-cited")
        self.assertIn("Second request", self.cli("read", CX_ROOT, "--new")[1])

    def test_long_sessions_can_be_read_in_parts_without_loss(self):
        self.codex([cx_msg("user", f"request {i} " + "word " * 300) for i in range(60)])
        self.cli("extract")
        whole = self.cli("read", CX_ROOT)[1].split("\n")
        self.assertIn("use --part 1 to --part 4", whole[0])
        parts = [self.cli("read", CX_ROOT, "--part", str(n))[1] for n in range(1, 5)]
        self.assertLess(max(map(len, parts)), 30_000)
        self.assertEqual([x for p in parts for x in p.split("\n")[1:] if x], [x for x in whole[1:] if x])
        self.assertTrue(all(p.split("\n")[1].startswith(("# ", "### ")) for p in parts))
        self.assertEqual(self.cli("read", CX_ROOT, "--part", "5")[0], 1)

    def test_file_parts_cover_every_line_once(self):
        self.codex([cx_msg("user", f"request {i} " + "word " * 300) for i in range(60)])
        self.cli("extract")
        (row,) = read_jsonl(work_paths(self.cfg)["sessions_index"])
        path = self.cfg["home"] / row["condensed_path"]
        lines = path.read_text(encoding="utf-8").split("\n")
        got = []
        for entry in self.cli("read", CX_ROOT, "--parts")[1].strip().split("\n"):
            name, _, rest = entry.partition(" offset ")
            offset, _, limit = rest.partition(" limit ")
            self.assertEqual(Path(name).resolve(), path.resolve())
            part = lines[int(offset) - 1 : int(offset) - 1 + int(limit)]
            self.assertLessEqual(sum(len(x) + 1 for x in part), 30_000)
            got += part
        self.assertEqual(got, lines)
        self.cli("mark-reviewed", CX_ROOT)
        self.assertIn("nothing new", self.cli("read", CX_ROOT, "--new", "--parts")[1])

    def test_one_long_section_still_splits(self):
        lines = ["### h", *["x" * 9] * 10]
        parts = split_parts(lines, 40)
        self.assertEqual([x for p in parts for x in p], lines)
        self.assertTrue(all(sum(len(x) + 1 for x in p) <= 40 for p in parts))

    def test_unknown_and_ambiguous_ids_fail(self):
        self.codex(self.BASE)
        self.codex(self.BASE, CX_CHILD)
        self.cli("extract")
        for term in ("codex:ffff", CX_ROOT[:8], f"claude:{CX_ROOT}"):
            with self.subTest(term=term):
                self.assertEqual(self.cli("read", term)[0], 1)
        self.assertEqual(self.cli("read", CX_ROOT, "--lines", "5-2")[0], 1)
        self.assertEqual(ROOT_DP, next(iter(read_jsonl(work_paths(self.cfg)["sessions_index"])))["cwd"])


if __name__ == "__main__":
    unittest.main()

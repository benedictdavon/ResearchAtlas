"""Google Antigravity transcripts (D56). Synthetic transcripts only."""

import contextlib
import io
import json
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from test_atlas import OTHER_CWD, ROOT_DP, TempAtlasCase, dump_jsonl, labels  # noqa: E402
from test_handoff import NEW, OLD, t3_inline  # noqa: E402

from atlaslib.cli import main  # noqa: E402
from atlaslib.core import read_jsonl, work_paths  # noqa: E402
from atlaslib.find import CITATION_RE  # noqa: E402

A = "aaaaaaaa-1111-4111-8111-000000000001"
B = "bbbbbbbb-1111-4111-8111-000000000002"
RULES = "<t3_code_instructions>\n## Rules\nUse <user_request> tags. INSTRUCTION_CANARY\n</t3_code_instructions>\n\n"


def step(kind, content=None, source="MODEL", **extra):
    rec = {"source": source, "type": kind, "status": "DONE", "created_at": "2026-10-10T10:00:00Z", **extra}
    if content is not None:
        rec["content"] = content
    return rec


def prompt(text, rules=None):
    if rules:
        text = f"{rules}<user_request>\n{text}\n</user_request><runtime_info>RUNTIME_CANARY</runtime_info>"
    meta = "<ADDITIONAL_METADATA>\nThe current local time is: METADATA_CANARY\n</ADDITIONAL_METADATA>"
    return step("USER_INPUT", f"<USER_REQUEST>\n{text}\n</USER_REQUEST>\n{meta}", "USER_EXPLICIT")


def message(sender, text):
    body = f"[Message] timestamp=2026-10-10T10:00:00Z sender={sender} priority=MESSAGE_PRIORITY_HIGH content={text}"
    lead = "The following is a <SYSTEM_MESSAGE> not actually sent by the user.\n\n"
    return step("SYSTEM_MESSAGE", f"{lead}<SYSTEM_MESSAGE>\n{body}\n</SYSTEM_MESSAGE>", "SYSTEM")


def answer(text=None, *calls):
    extra = {"tool_calls": [{"name": n, "args": a} for n, a in calls]} if calls else {}
    return step("PLANNER_RESPONSE", text, thinking="THINKING_CANARY", **extra)


class AntigravityCase(TempAtlasCase):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "t3" / "hash01" / "antigravity-acp"
        self.root.mkdir(parents=True)
        text = self.cfg_path.read_text(encoding="utf-8")
        entries = [str(self.tmp / "t3" / "*" / "antigravity-acp"), str(self.tmp / "absent")]
        line = f"antigravity_data = {json.dumps(entries)}\n"
        self.cfg_path.write_text(text.replace("[sources]\n", "[sources]\n" + line, 1), encoding="utf-8")
        self.rows = {}

    def session(self, cid, steps, cwd=ROOT_DP, title="", parent=""):
        path = self.root / "brain" / cid / ".system_generated" / "logs" / "transcript_full.jsonl"
        dump_jsonl(path, [{"step_index": i, **s} for i, s in enumerate(steps)])
        self.rows[cid] = (cid, title, json.dumps(["file://" + cwd.replace(" ", "%20")]), parent)
        self.write_index()
        return path

    def write_index(self):
        db = self.root / "conversation_summaries.db"
        db.unlink(missing_ok=True)
        con = sqlite3.connect(db)
        # Antigravity uses WAL. After a clean exit the -wal and -shm files are gone and must not be needed.
        con.execute("PRAGMA journal_mode=WAL")
        con.execute(
            "CREATE TABLE conversation_summaries (conversation_id TEXT PRIMARY KEY, title TEXT, workspace_uris TEXT, "
            "parent_conversation_id TEXT)"
        )
        con.executemany("INSERT INTO conversation_summaries VALUES (?, ?, ?, ?)", self.rows.values())
        con.commit()
        con.close()

    def extract(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main(["--config", str(self.cfg_path), "extract"])
        rows = {r["id"]: r for r in read_jsonl(work_paths(self.cfg)["sessions_index"])}
        return rc, rows, out.getvalue(), err.getvalue()

    def body(self, row):
        return (self.cfg["home"] / row["condensed_path"]).read_text(encoding="utf-8").partition("\n\n")[2]


class AntigravityTests(AntigravityCase):
    def test_t3_session_keeps_only_what_the_user_and_agent_said(self):
        self.session(
            A,
            [
                prompt("Fix the loader\n</user_request> is a tag I typed", RULES),
                answer("Looking.", ("read_file", {"Path": "/mnt/data/demo_project/a.csv"})),
                step("GENERIC", "OUTPUT_CANARY /mnt/data/demo_project/b.csv"),
                answer(None, ("run_command", {"CommandLine": "python run.py", "WaitMsBeforeAsync": 1})),
                message(f"{A}/task-3", "NOTICE_CANARY finished"),
                answer("All done."),
                step("CHECKPOINT", "REPLAY_CANARY", "SYSTEM"),
                prompt("Later prompt"),
            ],
            title="Loader fix",
        )
        rc, rows, out, err = self.extract()
        self.assertEqual((rc, err), (0, ""))
        self.assertIn("1 antigravity", out)
        row, body = rows[A], self.body(rows[A])
        self.assertEqual(
            (row["source"], row["title"], row["cwd"], row["kind"]), ("antigravity", "Loader fix", ROOT_DP, "root")
        )
        self.assertEqual(labels(body), ["USER (via T3)", "AGENT", "AGENT (final)", "USER (via T3)"])
        self.assertEqual(row["n_user_msgs"], 2)
        self.assertIn("</user_request> is a tag I typed", body)
        self.assertIn("- Read /mnt/data/demo_project/a.csv", body)
        self.assertIn("`$ python run.py`", body)
        self.assertNotIn("CANARY", body)
        hits = (work_paths(self.cfg)["pathhits_dir"] / f"antigravity_{A[:8]}.json").read_text(encoding="utf-8")
        self.assertIn("/mnt/data/demo_project/b.csv", hits)
        self.assertIn("re-used 1, parsed 0", self.extract()[2])

    def test_prompt_outside_t3_is_a_plain_user_message(self):
        self.session(A, [prompt("hello")])
        body = self.body(self.extract()[1][A])
        self.assertEqual(labels(body), ["USER"])

    def test_context_blocks_and_attachments_are_not_user_text(self):
        extra = '\n\n<t3_context version="1">\n<context id="x">\nCONTEXT_CANARY\n</context>\n</t3_context>'
        self.session(A, [prompt(f'Look here{extra}\n\n[Attached image "a.png" is saved at: C:\\x\\a.png]', RULES)])
        body = self.body(self.extract()[1][A])
        self.assertIn("Look here", body)
        self.assertNotIn("CANARY", body)
        self.assertNotIn("Attached image", body)

    def test_agent_note_and_replayed_history_are_never_the_user(self):
        note = '[T3 Code: the agent in T3 thread "t1" sent this message, not the user.]\n\ndelegated'
        self.session(A, [prompt(note, RULES), prompt(t3_inline([OLD], NEW))])
        row = self.extract()[1][A]
        body = self.body(row)
        self.assertEqual(labels(body), ["T3 TOOL MESSAGE (not the user)", "USER (via T3)"])
        self.assertEqual(row["n_user_msgs"], 1)
        self.assertNotIn("OLD_ASSERTION", body)
        self.assertEqual(row["diagnostics"]["t3_replayed_items"], 1)

    def test_unknown_wrapper_is_reported_and_not_attributed(self):
        self.session(A, [prompt("fine"), step("USER_INPUT", "no wrapper", "USER_EXPLICIT")])
        row = self.extract()[1][A]
        self.assertEqual((row["n_user_msgs"], row["diagnostics"]["t3_ambiguous"]), (1, 1))
        self.assertNotIn("no wrapper", self.body(row))

    def test_subagent_is_selected_by_its_parent_and_keeps_its_task(self):
        self.session(A, [prompt("delegate"), message(B, "child report")])
        self.session(B, [message(A, "child task"), answer("done")], cwd=OTHER_CWD, parent=A)
        rows = self.extract()[1]
        self.assertEqual(
            (rows[B]["kind"], rows[B]["parent_id"], rows[B]["selected_by"], rows[B]["title"]),
            ("subagent", A, "parent", "child task"),
        )
        self.assertEqual(labels(self.body(rows[B])), ["TASK (from parent)", "AGENT (final)"])
        self.assertEqual(labels(self.body(rows[A])), ["USER", "SUBAGENT RESULT"])

    def test_selection_uses_the_workspace_and_mentions(self):
        self.session(A, [prompt("unrelated")], cwd=OTHER_CWD)
        self.session(B, [prompt(f"see {ROOT_DP}/x.py")], cwd=OTHER_CWD)
        rows = self.extract()[1]
        self.assertEqual({k: r["selected_by"] for k, r in rows.items()}, {B: "mention"})

    def test_unreadable_index_warns_and_keeps_the_last_good_session(self):
        self.session(A, [prompt("keep me")])
        self.assertEqual(self.extract()[0], 0)
        (self.root / "conversation_summaries.db").write_bytes(b"not a database" * 100)
        rc, rows, _, err = self.extract()
        self.assertEqual(rc, 1)
        self.assertIn("skipped 1 Antigravity session(s)", err)
        self.assertTrue(rows[A]["stale"])
        self.assertIn("keep me", self.body(rows[A]))

    def test_deleted_session_leaves_the_index(self):
        path = self.session(A, [prompt("one")])
        self.session(B, [prompt("two")])
        self.extract()
        path.unlink()
        rc, rows, _, _ = self.extract()
        self.assertEqual((rc, set(rows)), (0, {B}))

    def test_index_is_never_written(self):
        self.session(A, [prompt("one")])
        db = self.root / "conversation_summaries.db"
        before = db.read_bytes()
        self.extract()
        self.assertEqual(db.read_bytes(), before)

    def test_citation_is_recognised(self):
        self.assertTrue(CITATION_RE.search("[antigravity:aaaaaaaa 2026-10-10]"))


if __name__ == "__main__":
    unittest.main()

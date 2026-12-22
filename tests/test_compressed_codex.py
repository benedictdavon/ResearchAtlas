"""Compressed and archived Codex rollouts (D53). Synthetic transcripts only."""

import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))

from test_atlas import (  # noqa: E402
    CX_CHILD,
    CX_ROOT,
    OTHER_CWD,
    ROOT_DP,
    TempAtlasCase,
    cx_call,
    cx_meta,
    cx_msg,
    cx_output,
    dump_jsonl,
)

from atlaslib import transcript_io  # noqa: E402
from atlaslib.cli import main  # noqa: E402
from atlaslib.core import read_jsonl, walk_jsonl, work_paths  # noqa: E402
from atlaslib.retrieval import _safe_session_text  # noqa: E402
from atlaslib.review import condensed_digest, load_ledger, pending_sessions, save_ledger, session_key  # noqa: E402
from atlaslib.tool_results import ToolResultError, retrieve_tool_result, verify_tool_results  # noqa: E402


def compress(data):
    """One frame written as a stream, so its header does not declare the decompressed size."""
    try:
        from compression import zstd
    except ImportError:
        import zstandard

        c = zstandard.ZstdCompressor().compressobj()
    else:
        c = zstd.ZstdCompressor()
    return c.compress(data) + c.flush()


def no_decoder():
    return mock.patch.object(transcript_io, "_decoder_factory", return_value=None)


class CompressedCase(TempAtlasCase):
    def setUp(self):
        super().setUp()
        self.sessions = self.tmp / "codex" / "sessions"
        self.archived = self.tmp / "codex" / "archived_sessions"
        self.sessions.mkdir(parents=True)
        (self.tmp / "claude" / "projects").mkdir(parents=True)

    def rollout(self, sid=CX_ROOT, *, text="synthetic question", cwd=ROOT_DP, folder=None):
        path = (folder or self.sessions / "2026" / "10" / "10") / f"rollout-2026-10-10T10-00-00-{sid}.jsonl"
        records = [
            cx_meta(sid, cwd=cwd),
            cx_msg("user", text),
            cx_call("read", {"q": "x"}, "call_a"),
            cx_output("exact result α", "call_a"),
            cx_msg("assistant", "synthetic answer", phase="final_answer"),
        ]
        dump_jsonl(path, records)
        return path

    def pack(self, path):
        """Replace a plain rollout by its compressed form, as Codex does."""
        out = path.with_name(path.name + ".zst")
        out.write_bytes(compress(path.read_bytes()))
        path.unlink()
        return out

    def extract(self):
        """(exit code, stdout, stderr) of one extract run."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main(["--config", str(self.cfg_path), "extract"])
        return rc, out.getvalue(), err.getvalue()

    def index(self):
        return list(read_jsonl(work_paths(self.cfg)["sessions_index"]))

    def body(self, row):
        return (self.cfg["home"] / row["condensed_path"]).read_text(encoding="utf-8").partition("\n\n")[2]

    def add_archive(self):
        text = self.cfg_path.read_text(encoding="utf-8")
        line = f"codex_archived_sessions = '{self.archived}'\n"
        self.cfg_path.write_text(text.replace("[sources]\n", "[sources]\n" + line, 1), encoding="utf-8")
        self.cfg["sources"]["codex_archived_sessions"] = str(self.archived)


class MissingDecoderTests(CompressedCase):
    """These run without any zstd decoder installed."""

    def test_new_compressed_sessions_are_reported_and_do_not_block_others(self):
        self.rollout(CX_CHILD)
        (self.sessions / f"rollout-2026-10-10T10-00-00-{CX_ROOT}.jsonl.zst").write_bytes(b"\x28\xb5\x2f\xfd")
        with no_decoder():
            rc, _, err = self.extract()
        self.assertEqual(rc, 0)
        self.assertIn("skipped 1 compressed Codex rollout(s)", err)
        self.assertIn("zstandard", err)
        self.assertEqual([r["id"] for r in self.index()], [CX_CHILD])

    def test_indexed_session_that_became_unreadable_is_kept_as_stale(self):
        path = self.rollout()
        self.assertEqual(self.extract()[0], 0)
        path.unlink()
        path.with_name(path.name + ".zst").write_bytes(b"\x28\xb5\x2f\xfd")
        with no_decoder():
            rc, _, _ = self.extract()
        self.assertEqual(rc, 1)
        (row,) = self.index()
        self.assertTrue(row["stale"])
        self.assertIn("synthetic question", self.body(row))

    def test_unreadable_plain_header_is_reported(self):
        dump_jsonl(self.sessions / f"rollout-2026-10-10T10-00-00-{CX_ROOT}.jsonl", ["{broken"])
        rc, _, err = self.extract()
        self.assertEqual(rc, 0)
        self.assertIn("skipped 1 Codex rollout(s) without a readable session header", err)

    def test_missing_archive_folder_is_not_an_error(self):
        self.add_archive()
        self.rollout()
        self.assertEqual(self.extract()[0], 0)
        self.assertEqual(retrieve_tool_result(self.cfg, "call_a")["session_id"], CX_ROOT)

    def test_archived_rollout_is_indexed_and_live_copy_wins(self):
        self.add_archive()
        self.rollout(CX_CHILD, folder=self.archived)
        live = self.rollout(CX_ROOT, text="live copy")
        self.rollout(CX_ROOT, text="archived copy", folder=self.archived)
        self.assertEqual(self.extract()[0], 0)
        rows = {r["id"]: r for r in self.index()}
        self.assertEqual(set(rows), {CX_ROOT, CX_CHILD})
        self.assertEqual(rows[CX_ROOT]["raw_path"], str(live))


class RewoundThreadTests(CompressedCase):
    """Several files with one thread id, as Codex writes after a rewind (D54)."""

    def test_each_file_is_its_own_session_linked_to_the_thread(self):
        self.rollout(CX_ROOT, text="first attempt")
        later = self.sessions / f"rollout-2026-10-10T11-00-00-{CX_CHILD}.jsonl"
        base = {"thread_id": CX_ROOT, "end_ordinal_exclusive": 2, "end_byte_offset": 100}
        dump_jsonl(
            later,
            [
                cx_meta(CX_ROOT, history_base=base),
                cx_msg("user", "second attempt"),
                cx_call("read", {"q": "y"}, "call_b"),
                cx_output("later result", "call_b"),
            ],
        )
        names = self.tmp / "codex" / "session_index.jsonl"
        dump_jsonl(names, [{"id": CX_ROOT, "thread_name": "Named thread", "updated_at": "2026-10-10"}])
        rc, _, err = self.extract()
        self.assertEqual((rc, err), (0, ""))
        rows = {r["id"]: r for r in self.index()}
        self.assertEqual(set(rows), {CX_ROOT, CX_CHILD})
        self.assertIsNone(rows[CX_ROOT]["parent_id"])
        self.assertEqual(rows[CX_CHILD]["parent_id"], CX_ROOT)
        self.assertEqual({r["title"] for r in rows.values()}, {"Named thread"})
        self.assertIn("second attempt", self.body(rows[CX_CHILD]))
        self.assertEqual(retrieve_tool_result(self.cfg, "call_b")["session_id"], CX_CHILD)
        checked = _safe_session_text(self.cfg, [{"provider": "codex", "session_id": CX_CHILD}])
        self.assertEqual(checked["codex", CX_CHILD]["status"], "verified_current_source")

    def test_excluding_the_thread_excludes_its_later_files(self):
        self.rollout(CX_ROOT)
        dump_jsonl(
            self.sessions / f"rollout-2026-10-10T11-00-00-{CX_CHILD}.jsonl",
            [cx_meta(CX_ROOT), cx_msg("user", "second attempt")],
        )
        text = self.cfg_path.read_text(encoding="utf-8")
        self.cfg_path.write_text(text.replace("exclude_ids = []", f'exclude_ids = ["{CX_ROOT}"]'), encoding="utf-8")
        self.assertEqual(self.extract()[0], 0)
        self.assertEqual(self.index(), [])


@unittest.skipUnless(transcript_io.zstd_available(), "needs a zstd decoder")
class CompressedTests(CompressedCase):
    def test_reader_matches_plain_bytes_across_frames_and_sizes(self):
        data = "".join(f'{{"n": {i}, "t": "é{i * 7919}"}}\n' for i in range(40_000)).encode()
        path = self.tmp / "x.jsonl.zst"
        path.write_bytes(compress(data[:99_999]) + compress(data[99_999:]))
        with transcript_io.open_transcript(path) as fh:
            self.assertEqual(fh.read(), data)
        state = {}
        self.assertEqual(sum(1 for _ in walk_jsonl(path, state)), 40_000)
        self.assertEqual(state, {"content_size": len(data)})

    def test_truncated_corrupt_and_empty_files_raise(self):
        # Incompressible enough to span many blocks, cut on every kind of boundary.
        import random

        good = compress(random.Random(1).randbytes(300_000))
        for bad in (b"", good[:3], good[:-1], good[: len(good) // 2], b"not zstd data", good + b"garbage"):
            path = self.tmp / "bad.jsonl.zst"
            path.write_bytes(bad)
            with self.subTest(size=len(bad)), self.assertRaises(transcript_io.TranscriptReadError):
                with transcript_io.open_transcript(path) as fh:
                    fh.read()

    def test_compressed_session_gives_the_same_text_as_the_plain_one(self):
        path = self.rollout()
        self.assertEqual(self.extract()[0], 0)
        (before,) = self.index()
        plain_body = self.body(before)
        packed = self.pack(path)
        rc, out, err = self.extract()
        self.assertEqual((rc, err), (0, ""))
        (after,) = self.index()
        self.assertEqual(self.body(after), plain_body)
        self.assertEqual(after["raw_path"], str(packed))
        self.assertEqual(after["raw_content_size"], before["raw_size"])
        for key in ("id", "short_id", "title", "start", "end", "n_user_msgs", "fingerprint"):
            self.assertEqual(after[key], before[key])
        self.assertIn("re-used 1, parsed 0", self.extract()[1])

    def test_compression_alone_keeps_a_review_but_new_content_does_not(self):
        path = self.rollout()
        self.extract()
        (row,) = self.index()
        sha, size = condensed_digest(row, self.cfg["home"])
        ledger_path = self.cfg["project"]["review_ledger"]
        save_ledger(ledger_path, {session_key(row): {"session": session_key(row), "sha": sha, "bytes": size}})
        self.pack(path)
        self.extract()
        self.assertEqual(pending_sessions(self.index(), load_ledger(ledger_path), self.cfg["home"]), ([], []))

        path.with_name(path.name + ".zst").unlink()
        self.pack(self.rollout(text="a different question"))
        self.extract()
        new, changed = pending_sessions(self.index(), load_ledger(ledger_path), self.cfg["home"])
        self.assertEqual((len(new), len(changed)), (0, 1))

    def test_plain_copy_wins_while_both_exist(self):
        path = self.rollout(text="old text")
        packed = self.pack(path)
        self.rollout(text="resumed text")
        self.assertTrue(packed.exists())
        self.assertEqual(self.extract()[0], 0)
        (row,) = self.index()
        self.assertEqual(row["raw_path"], str(path))
        self.assertIn("resumed text", self.body(row))

    def test_truncated_session_fails_and_keeps_the_last_good_output(self):
        path = self.rollout(text="long " * 60_000)
        self.extract()
        packed = self.pack(path)
        packed.write_bytes(packed.read_bytes()[:-1])
        rc, _, err = self.extract()
        self.assertEqual(rc, 1)
        (row,) = self.index()
        self.assertTrue(row["stale"])

    def test_selection_by_mention_reads_compressed_text(self):
        self.pack(self.rollout(CX_ROOT, text=f"see {ROOT_DP}/a.py", cwd=OTHER_CWD))
        self.pack(self.rollout(CX_CHILD, text="unrelated", cwd=OTHER_CWD))
        rc, out, _ = self.extract()
        self.assertEqual(rc, 0)
        self.assertEqual([(r["id"], r["selected_by"]) for r in self.index()], [(CX_ROOT, "mention")])
        self.assertIn("skipped by byte prefilter 1", out)

    def test_corrupt_mention_candidate_does_not_stop_the_run(self):
        self.rollout(CX_CHILD)
        packed = self.pack(self.rollout(CX_ROOT, text="long " * 60_000, cwd=OTHER_CWD))
        packed.write_bytes(packed.read_bytes()[:-1])
        with mock.patch("atlaslib.sources.codex.codex_meta", side_effect=self.header):
            rc, _, err = self.extract()
        self.assertEqual(rc, 1)
        self.assertIn("truncated", err)
        self.assertEqual([r["id"] for r in self.index()], [CX_CHILD])

    @staticmethod
    def header(path):
        """A readable header in a file whose tail is damaged."""
        sid = transcript_io.plain_name(path)[: -len(".jsonl")][-36:]
        return cx_meta(sid, cwd=OTHER_CWD if sid == CX_ROOT else ROOT_DP)["payload"]

    def test_exact_tool_result_and_session_verification_read_compressed_and_archived_files(self):
        path = self.rollout()
        self.extract()
        plain = verify_tool_results(self.cfg, ["call_a"])["call_a"]
        packed = self.pack(path)
        for archived in (False, True):
            with self.subTest(archived=archived):
                if archived:
                    self.add_archive()
                    self.archived.mkdir()
                    packed.replace(self.archived / packed.name)
                self.assertEqual(self.extract()[0], 0)
                self.assertEqual(retrieve_tool_result(self.cfg, "call_a")["result"]["value"], "exact result α")
                self.assertEqual(verify_tool_results(self.cfg, ["call_a"])["call_a"], plain)
                checked = _safe_session_text(self.cfg, [{"provider": "codex", "session_id": CX_ROOT}])
                self.assertEqual(checked["codex", CX_ROOT]["status"], "verified_current_source")

    def test_exact_lookup_bounds_the_decompressed_size(self):
        from atlaslib import tool_results

        self.pack(self.rollout(text="a" * 200_000))
        self.extract()
        with mock.patch.object(tool_results, "MAX_TRANSCRIPT_BYTES", 100_000):
            with self.assertRaisesRegex(ToolResultError, "bounded transcript read limit"):
                tool_results._retrieve_tool_result_impl(self.cfg, "call_a")


if __name__ == "__main__":
    unittest.main()

"""P4: paths recorded in transcripts are parsed by their own flavor, and verified safely on every host (D37).

P4a is lexical (what a path string means); P4b is verification (what this computer can reach). Every P4a test runs
on every host: a Windows path in a transcript means the same on Linux and on Windows. No test touches a network
share, a real drive letter or a user transcript.
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_atlas import OTHER_CWD, TempAtlasCase, cand, cl_user, dump_jsonl, make_config  # noqa: E402
from test_handoff import t3_inline, t3_message  # noqa: E402

from atlaslib import path_text, paths  # noqa: E402
from atlaslib.cli import main  # noqa: E402
from atlaslib.core import clean_path, path_regex, scan_paths, under, work_paths  # noqa: E402
from atlaslib.extract import mention_needles, raw_mentions, select_candidates  # noqa: E402
from atlaslib.paths import _path_mount, _paths_aggregate, verify_paths  # noqa: E402
from atlaslib.refresh import expand_cited, new_frequent_paths  # noqa: E402
from atlaslib.sources.copilot import _folder_path, uri_path  # noqa: E402

WIN = sys.platform == "win32"


def harvest(text, roots):
    hits = {}
    scan_paths(text, path_regex(roots), hits)
    return hits


class FlavorTests(unittest.TestCase):
    def test_flavors(self):
        cases = {
            "C:\\lab\\x.csv": "windows",
            "c:/lab": "windows",
            "C:\\": "windows",
            "\\\\server\\share\\lab": "unc",
            "//server/share/lab": "unc",
            "/mnt/data": "posix",
            "///mnt/data": "posix",
            "/": "posix",
            "C:relative": None,
            "..\\outside": None,
            "\\rooted-on-current-drive": None,
            "\\\\?\\C:\\x": None,
            "\\\\.\\pipe\\x": None,
            "relative/x": None,
            "": None,
            None: None,
        }
        for p, want in cases.items():
            self.assertEqual(path_text.flavor(p), want, p)

    def test_display_and_keys(self):
        self.assertEqual(path_text.normalize("c:\\Lab\\run\\..\\metrics.csv"), "C:/Lab/metrics.csv")
        self.assertEqual(path_text.normalize("\\\\Server\\Share\\Lab\\a.csv"), "//Server/Share/Lab/a.csv")
        self.assertEqual(path_text.normalize("/lab/./A.csv"), "/lab/A.csv")
        self.assertEqual(path_text.key("C:\\lab\\run\\metrics.csv"), path_text.key("c:/LAB/run/metrics.csv"))
        self.assertNotEqual(path_text.key("/lab/A.csv"), path_text.key("/lab/a.csv"))
        self.assertNotEqual(path_text.key("C:/lab/x"), path_text.key("/lab/x"))
        self.assertNotEqual(path_text.key("C:/mnt/c/lab"), path_text.key("/mnt/c/lab"))
        self.assertIsNone(path_text.key("C:relative"))

    def test_membership_is_component_bounded_and_lexical(self):
        self.assertTrue(under("C:\\lab\\run\\metrics.csv", ["C:\\lab"]))  # R3
        self.assertTrue(under("c:/LAB/run", ["C:\\lab\\"]))
        self.assertFalse(under("C:\\laboratory\\x.csv", ["C:\\lab"]))
        self.assertFalse(under("C:\\lab\\..\\other\\x.csv", ["C:\\lab"]))
        self.assertFalse(under("/lab/x", ["C:\\lab"]))
        self.assertFalse(under("C:relative", ["C:\\"]))
        self.assertFalse(under("C:\\lab\\x", []))
        self.assertTrue(under("//server/share/lab/a.csv", ["\\\\server\\share"]))
        self.assertFalse(under("//server/other/lab/a.csv", ["\\\\server\\share"]))
        # POSIX keeps its old meaning.
        self.assertTrue(under("/home/user/research/demo_project/x", ["/home/user/research/demo_project/"]))
        self.assertFalse(under("/home/user/research/demo_project2", ["/home/user/research/demo_project"]))

    def test_uris_decode_exactly_once(self):
        self.assertEqual(path_text.from_uri("file:///C:/Lab%20Data/a.csv"), "C:/Lab Data/a.csv")
        self.assertEqual(path_text.from_uri("file:///c%3A/Lab/a%2520b.csv"), "C:/Lab/a%20b.csv")
        self.assertEqual(path_text.from_uri("file://server/share/lab/a.csv"), "//server/share/lab/a.csv")
        self.assertEqual(path_text.from_uri("file:///mnt/data/a.csv"), "/mnt/data/a.csv")
        self.assertIsNone(path_text.from_uri("https://example.com/a"))

    def test_timeout_buckets(self):
        self.assertEqual(_path_mount("C:/lab/a"), "C:")
        self.assertEqual(_path_mount("c:/lab/a"), "C:")
        self.assertEqual(_path_mount("D:/lab/a"), "D:")
        self.assertEqual(_path_mount("//server/share/lab/a"), "//server/share")
        self.assertEqual(_path_mount("//SERVER/Share/x"), "//server/share")
        self.assertNotEqual(_path_mount("//server/share/x"), _path_mount("//server/other/x"))
        self.assertEqual(_path_mount("/mnt/nas_data/a/b"), "/mnt/nas_data")
        self.assertEqual(_path_mount("/home/user/x"), "/home")


class HarvestTests(unittest.TestCase):
    def test_r3_full_file_hit(self):
        self.assertEqual(harvest("C:\\lab\\run\\metrics.csv", ["C:\\lab"]), {"C:/lab/run/metrics.csv": 1})

    def test_both_spellings_aggregate_to_one_file(self):
        hits = harvest("read C:\\lab\\run\\metrics.csv then c:/lab/run/metrics.csv", ["C:\\lab"])
        rows = _paths_aggregate([{"source": "codex", "short_id": "a", "hits": hits}], ["C:\\lab"], 5)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["n_mentions"], 2)
        self.assertEqual(rows[0]["root"], "C:/lab")

    def test_quoted_unicode_path_with_spaces(self):
        text = 'python eval.py "C:\\Lab Data\\試驗 2\\metrics.csv" --next'
        self.assertEqual(harvest(text, ["C:\\Lab Data"]), {"C:/Lab Data/試驗 2/metrics.csv": 1})
        text = "open 'C:/Lab Data/run 1/a.csv', then stop"
        self.assertEqual(harvest(text, ["C:\\Lab Data"]), {"C:/Lab Data/run 1/a.csv": 1})

    def test_unquoted_path_stops_at_whitespace_and_never_takes_the_next_argument(self):
        self.assertEqual(
            harvest("C:\\lab\\a.csv --out C:\\lab\\b.csv", ["C:\\lab"]), {"C:/lab/a.csv": 1, "C:/lab/b.csv": 1}
        )
        self.assertEqual(harvest("see C:\\lab\\a.csv:12: error", ["C:\\lab"]), {"C:/lab/a.csv": 1})
        self.assertEqual(harvest("C:\\lab\\loader.py-52-#comment", ["C:\\lab"]), {"C:/lab/loader.py": 1})
        self.assertEqual(harvest("C:\\lab\\case(a).yaml)", ["C:\\lab"]), {"C:/lab/case(a).yaml": 1})

    def test_unc_and_file_uri(self):
        roots = ["\\\\server\\share\\lab"]
        text = "\\\\server\\share\\lab\\a.csv and file://server/share/lab/a.csv and \\\\server\\other\\lab\\b.csv"
        self.assertEqual(harvest(text, roots), {"//server/share/lab/a.csv": 2})
        self.assertEqual(harvest("file:///C:/Lab%20Data/a.csv", ["C:/Lab Data"]), {"C:/Lab Data/a.csv": 1})

    def test_json_escaped_backslashes(self):
        dumped = json.dumps({"p": "C:\\lab\\x.csv"})  # '{"p": "C:\\\\lab\\\\x.csv"}' as raw text
        self.assertEqual(harvest(dumped, ["C:\\lab"]), {"C:/lab/x.csv": 1})

    def test_relative_truncated_and_empty_root_list(self):
        self.assertEqual(harvest("C:lab\\x.csv ..\\lab\\x.csv lab\\x.csv", ["C:\\lab"]), {})
        rows = _paths_aggregate([{"source": "c", "short_id": "a", "hits": {"C:/lab/very…": 1}}], ["C:\\lab"], 5)
        self.assertEqual(rows, [])
        self.assertEqual(harvest("C:\\lab\\x.csv /mnt/data/y", []), {})
        self.assertIsNone(path_regex([]).search("C:\\lab\\x.csv /mnt/data/y anything"))

    def test_root_glued_to_a_word_or_inside_a_longer_name_is_not_found(self):
        self.assertEqual(harvest("xC:\\lab\\a.csv C:\\laboratory\\b.csv", ["C:\\lab"]), {})

    def test_posix_spellings_stay_distinct_and_unchanged(self):
        hits = harvest("/mnt/data/lab/A.csv /mnt/data/lab/a.csv", ["/mnt/data"])
        self.assertEqual(hits, {"/mnt/data/lab/A.csv": 1, "/mnt/data/lab/a.csv": 1})
        self.assertEqual(clean_path("/mnt/data/a/../b/"), "/mnt/data/b")

    def test_mixed_posix_and_windows_roots(self):
        roots = ["/mnt/data", "C:\\lab"]
        text = "/mnt/data/a.csv and C:\\lab\\b.csv and /mnt/data/2026-01-02 03:04:05/x.npy"
        self.assertEqual(
            harvest(text, roots), {"/mnt/data/a.csv": 1, "C:/lab/b.csv": 1, "/mnt/data/2026-01-02 03:04:05/x.npy": 1}
        )

    def test_posix_only_config_uses_the_exact_legacy_regex(self):
        rx = path_regex(["/mnt/data", "/home/user/research"])
        self.assertTrue(hasattr(rx, "pattern"))  # a compiled re.Pattern, as before D37


class BacktrackingTests(unittest.TestCase):
    """Escaped text can hold long runs of backslashes; matching must stay linear (found in the final review)."""

    def test_long_separator_runs_without_a_closing_quote(self):
        bs = chr(92)
        for roots, prefix in (
            (["C:" + bs + "lab"], "C:" + bs + "lab"),
            (["//srv/share"], bs * 2 + "srv" + bs + "share"),
        ):
            rx = path_regex(roots)
            for text in (
                '"' + prefix + bs * 5000 + "x",
                "'" + prefix + (bs + "/") * 2500 + "x",
                prefix + bs * 5000 + "x",
            ):
                t0 = time.perf_counter()
                list(rx.finditer(text))
                self.assertLess(time.perf_counter() - t0, 1.0, (roots, text[:20]))

    def test_separator_runs_still_parse(self):
        bs = chr(92)
        self.assertEqual(harvest("C:" + bs * 4 + "lab" + bs * 4 + "x.csv", ["C:" + bs + "lab"]), {"C:/lab/x.csv": 1})
        self.assertEqual(harvest('"C:' + bs + "lab" + bs + bs + 'x y.csv"', ["C:" + bs + "lab"]), {"C:/lab/x y.csv": 1})


class SelectionAndPrefilterTests(TempAtlasCase):
    def test_excluded_subdirectory_wins(self):
        cfg, _ = make_config(self.tmp / "w", roots=("C:\\lab",), cwd_also=(), exclude_cwd=("C:\\lab\\exclude",))
        sel = select_candidates(
            [
                cand("claude", "root", "aaaa1111", "c:\\LAB\\run"),
                cand("claude", "root", "bbbb2222", "C:\\lab\\exclude\\x"),
            ],
            cfg,
        )
        self.assertEqual(sel, {("claude", "aaaa1111"): "cwd"})

    def test_prefilter_cannot_hide_an_escaped_or_case_changed_windows_root(self):
        cfg, _ = make_config(self.tmp / "w", roots=("C:\\Lab Data\\proj",), cwd_also=())
        needles = mention_needles(cfg)
        raw = self.tmp / "raw.jsonl"
        for spelling in ("c:\\\\lab data\\\\PROJ\\\\x", "C:/Lab Data/proj/x", "file:///C:/Lab%20Data/proj/x"):
            raw.write_text(json.dumps({"t": spelling}), encoding="utf-8")
            self.assertTrue(raw_mentions(raw, needles), spelling)
        cfg2, _ = make_config(self.tmp / "u", roots=("C:\\試驗\\proj",), cwd_also=())
        raw.write_text(json.dumps({"t": "C:\\試驗\\proj\\x"}), encoding="utf-8")  # \\u escapes in the raw bytes
        self.assertTrue(raw_mentions(raw, mention_needles(cfg2)))
        raw.write_text(json.dumps({"t": "nothing to see"}), encoding="utf-8")
        self.assertFalse(raw_mentions(raw, needles))

    def test_posix_prefilter_is_unchanged(self):
        self.assertEqual(mention_needles(self.cfg), [r.encode("utf-8") for r in self.cfg["project"]["roots"]])


class WindowsTranscriptExtractionTests(TempAtlasCase):
    ROOT = "C:\\Users\\dev\\Lab Data\\proj"

    def setUp(self):
        super().setUp()
        self.cfg, self.cfg_path = make_config(self.tmp, roots=(self.ROOT,), cwd_also=())
        text = self.cfg_path.read_text(encoding="utf-8")
        text = text.replace('roots = ["/mnt/data"', 'roots = ["C:\\\\Users\\\\dev\\\\Lab Data", "/mnt/data"')
        self.cfg_path.write_text(text, encoding="utf-8")

    def session(self, sid, cwd, records):
        for r in records:
            r["cwd"] = cwd
        dump_jsonl(self.tmp / "claude" / "projects" / "p" / f"{sid}.jsonl", records)

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = main(["--config", str(self.cfg_path), *argv])
        return rc, out.getvalue()

    def test_mention_in_json_escaped_text_selects_and_replay_does_not(self):
        sid1, sid2 = "5a1c3e9b-ace1-4efc-a261-57553cba4e4d", "6b2d4f0c-ace1-4efc-a261-57553cba4e4d"
        self.session(sid1, OTHER_CWD, [cl_user("please check c:\\users\\DEV\\lab data\\proj\\runs\\7\\m.csv now")])
        old = t3_message("user", "look at C:\\Users\\dev\\Lab Data\\proj\\runs\\1")
        self.session(sid2, OTHER_CWD, [cl_user(t3_inline([old], "unrelated"))])
        rc, out = self.run_cli("extract")
        self.assertEqual(rc, 0, out)
        index = {r["id"]: r for r in map(json.loads, work_paths(self.cfg)["sessions_index"].read_text().splitlines())}
        self.assertEqual(list(index), [sid1])
        self.assertEqual(index[sid1]["selected_by"], "mention")
        rc, out = self.run_cli("paths", "--no-verify")
        self.assertIn("C:/users/DEV/lab data/proj/runs/7/m.csv", out)  # first observed spelling, drive upper case

    def test_windows_cwd_session_is_selected(self):
        self.session("7c3e5a1d-ace1-4efc-a261-57553cba4e4d", "c:\\users\\dev\\lab data\\proj\\src", [cl_user("hi")])
        self.run_cli("extract")
        self.assertIn('"selected_by": "cwd"', work_paths(self.cfg)["sessions_index"].read_text())


class CitedPathTests(unittest.TestCase):
    def test_expand_cited_accepts_windows_and_quoted_spans(self):
        self.assertEqual(expand_cited("C:\\lab\\x.csv", {}), "C:/lab/x.csv")
        self.assertEqual(expand_cited('"C:\\Lab Data\\x.csv"', {}), "C:/Lab Data/x.csv")
        self.assertEqual(expand_cited("BS/data/x.csv", {"BS": "C:\\Users\\dev\\bs"}), "C:/Users/dev/bs/data/x.csv")
        self.assertEqual(expand_cited("/mnt/data/x/", {}), "/mnt/data/x")  # POSIX unchanged
        self.assertEqual(expand_cited("C:relative\\x", {}), None)

    def test_new_frequent_paths_compare_windows_keys(self):
        rows = [
            {"path": "C:/Lab/a/x.csv", "status": "exists", "n_sessions": 2, "last_seen": "2026-01-01T00:00:00Z"},
            {"path": "C:/Lab/b.csv", "status": "exists", "n_sessions": 2, "last_seen": "2026-01-01T00:00:00Z"},
        ]
        n, shown = new_frequent_paths(rows, {"c:/lab/A"}, set(), 1, set())
        self.assertEqual([r["path"] for r in shown], ["C:/Lab/b.csv"])
        n, shown = new_frequent_paths(rows, set(), set(), 1, {"c:/lab/b.csv"})
        self.assertEqual([r["path"] for r in shown], ["C:/Lab/a/x.csv"])


class CopilotUriTests(unittest.TestCase):
    def test_vscode_drive_uris_and_unc_authority(self):
        self.assertEqual(_folder_path("file:///c%3A/Users/dev/proj"), "C:/Users/dev/proj")
        self.assertEqual(_folder_path("file://server/share/proj"), "//server/share/proj")
        self.assertEqual(_folder_path("vscode-remote://ssh-remote%2Bbox/home/dev/proj"), "/home/dev/proj")
        self.assertEqual(uri_path("file:///c%3A/Users/dev/a.py"), "C:/Users/dev/a.py")
        self.assertEqual(uri_path({"scheme": "file", "path": "/c:/Users/dev/a.py"}), "C:/Users/dev/a.py")
        self.assertEqual(uri_path({"path": "/home/dev/a.py"}), "/home/dev/a.py")  # unchanged
        self.assertEqual(uri_path("/home/dev/a.py"), "/home/dev/a.py")
        self.assertIsNone(uri_path("relative/a.py"))


class VerifyTests(unittest.TestCase):
    """P4b: real local files, bounded deadlines, cleanup, foreign flavors."""

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = Path(td.name)

    def test_r4_existing_missing_directory_unicode_and_spaces(self):
        f = self.tmp / "試驗 data" / "metrics run.csv"
        f.parent.mkdir()
        f.write_text("x", encoding="utf-8")
        paths_ = [str(f), str(self.tmp / "absent.csv"), str(f.parent), str(self.tmp / "absent" / "x")]
        t0 = time.monotonic()
        res = verify_paths(paths_, 2)
        self.assertLess(time.monotonic() - t0, 30)
        self.assertEqual([res[p]["status"] for p in paths_], ["exists", "missing", "exists", "missing"])
        self.assertEqual(res[str(f)]["size"], 1)
        self.assertTrue(res[str(f.parent)]["is_dir"])

    def test_foreign_flavor_is_unreachable_without_a_probe(self):
        foreign = "/mnt/data/x.csv" if WIN else "C:/lab/x.csv"
        with mock.patch.object(paths, "_PathProbe", side_effect=AssertionError("no probe for a foreign path")):
            res = verify_paths([foreign, "relative/x"], 1)
        self.assertEqual(res[foreign]["status"], "unreachable")
        self.assertIn("cannot be checked from this", res[foreign]["error"])
        self.assertEqual(res["relative/x"]["status"], "unreachable")

    def test_hung_probe_times_out_is_killed_and_the_next_probe_works(self):
        real = paths._PathProbe
        made = []

        def factory():
            probe = real()
            if not made:  # the first helper never answers
                probe.kill()  # closes the real helper's pipes
                probe.proc = subprocess.Popen(
                    [sys.executable, "-I", "-c", "import time; time.sleep(60)"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                )
                probe._start_reader()
            made.append(probe)
            return probe

        existing = self.tmp / "ok.csv"
        existing.write_text("x", encoding="utf-8")
        with mock.patch.object(paths, "_PathProbe", side_effect=factory):
            t0 = time.monotonic()
            res = verify_paths([str(self.tmp / "hang.csv"), str(existing)], 1)
            elapsed = time.monotonic() - t0
        self.assertEqual(res[str(self.tmp / "hang.csv")]["status"], "unreachable")
        self.assertIn("timeout", res[str(self.tmp / "hang.csv")]["error"])
        self.assertEqual(res[str(existing)]["status"], "exists")
        self.assertLess(elapsed, 20)
        self.assertIsNotNone(made[0].proc.poll())  # killed and reaped
        self.assertIsNotNone(made[1].proc.poll())

    def test_helper_failures_are_unreachable_never_missing(self):
        for failure in (EOFError("helper stdout closed"), ValueError("bad line"), OSError("pipe")):
            probe = mock.Mock()
            probe.check.side_effect = failure
            with mock.patch.object(paths, "_PathProbe", return_value=probe):
                res = verify_paths([str(self.tmp / "a")], 1)
            self.assertEqual(res[str(self.tmp / "a")]["status"], "unreachable", failure)
            probe.kill.assert_called()

    def test_failure_to_start_the_helper(self):
        with mock.patch.object(paths, "_PathProbe", side_effect=OSError("cannot spawn")):
            res = verify_paths([str(self.tmp / "a")], 1)
        self.assertEqual(res[str(self.tmp / "a")]["status"], "unreachable")
        self.assertIn("cannot spawn", res[str(self.tmp / "a")]["error"])

    def test_reply_for_the_wrong_path_is_rejected(self):
        probe = paths._PathProbe()
        self.addCleanup(probe.kill)
        with mock.patch.object(probe, "_send", lambda p: probe.__class__._send(probe, str(self.tmp / "other"))):
            with self.assertRaises(ValueError):
                probe.check(str(self.tmp / "asked"), 5)

    def test_three_timeouts_skip_only_that_bucket(self):
        calls = []

        class Fake:
            def check(self, path, timeout_s):
                calls.append(path)
                if path.startswith(hung):
                    return None
                return {"path": path, "status": "missing"}

            def kill(self):
                pass

        hung = "/mnt/hung/" if not WIN else "Z:/hung/"
        other = "/mnt/ok/" if not WIN else "Y:/ok/"
        plist = [hung + str(i) for i in range(5)] + [other + "a"]
        with mock.patch.object(paths, "_PathProbe", Fake):
            res = verify_paths(plist, 1)
        self.assertEqual(len([c for c in calls if c.startswith(hung)]), 3)
        self.assertIn("skipped", res[hung + "4"]["error"])
        self.assertEqual(res[other + "a"]["status"], "missing")

    def test_newline_and_unencodable_paths_are_refused_before_the_helper(self):
        bad = str(self.tmp / "a\nb")
        surrogate = str(self.tmp) + os.sep + "x\udcff"
        res = verify_paths([bad, surrogate], 1)
        self.assertEqual(res[bad]["status"], "unreachable")
        self.assertIn(res[surrogate]["status"], ("missing", "unreachable"))  # never a crash, never "exists"


class SymlinkGuardTests(unittest.TestCase):
    def test_privilege_error_is_the_only_skip_reason(self):
        from test_copilot_sync import symlink_or_skip

        privilege = OSError(22, "A required privilege is not held by the client")
        privilege.winerror = 1314  # what Windows sets; OSError ignores the winerror argument on POSIX
        with self.assertRaises(unittest.SkipTest):
            symlink_or_skip(self, privilege)
        with self.assertRaises(OSError):
            symlink_or_skip(self, OSError(13, "denied"))


class StdoutEncodingTests(unittest.TestCase):
    def test_redirected_output_is_utf8_on_every_host(self):
        with tempfile.TemporaryDirectory() as td:
            cfg, path = make_config(Path(td))
            kdir = cfg["project"]["knowledge_dir"]
            kdir.mkdir(parents=True)
            (kdir / "INDEX.md").write_text(
                "## Labels\nlabels v2 `/mnt/data/v2` ✓ 2026-03-16 試驗 — ok\n", encoding="utf-8"
            )
            env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
            proc = subprocess.run(
                [sys.executable, "-B", "-m", "atlaslib", "--config", str(path), "find", "labels"],
                capture_output=True,
                cwd=Path(__file__).resolve().parent.parent,
                env=env,
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
            self.assertIn("✓ 2026-03-16 試驗 — ok", proc.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()

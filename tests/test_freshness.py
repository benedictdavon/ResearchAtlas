"""Path checks in findings are history, with a time (D61). Real files in a temporary folder."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))

from test_atlas import ROOT_DP, dump_jsonl, make_config  # noqa: E402
from test_provenance import ONE, TWO, ProvenanceCase  # noqa: E402

from atlaslib import path_text  # noqa: E402
from atlaslib.claims import dated_paths, last_check  # noqa: E402
from atlaslib.core import read_jsonl, work_paths  # noqa: E402

OLD, NEW = "2026-10-11T08:00:00Z", "2026-12-20T14:05:09Z"
ELSEWHERE = "/mnt/archive/x.csv" if sys.platform == "win32" else "Z:\\archive\\x.csv"  # cannot be looked at from here


def keyed(known):
    return {path_text.key(p): c for p, c in known.items()}


class MarkTests(unittest.TestCase):
    def shown(self, mark, known=None):
        return dated_paths(f"Labels | paths: `/d/a.csv`{mark} (raw) | [codex:x 2026-10-10 L8]", keyed(known or {}))

    def test_no_wording_claims_that_a_path_exists_now(self):
        for mark, known, expected in (
            ("", {}, "[unchecked]"),
            (" ✓exists", {}, "[unchecked]"),  # an undated mark of an older file says nothing
            (" ?not-indexed", {}, "[unchecked]"),
            (f" ✓existed {OLD}", {}, f"[last checked {OLD}: existed]"),
            (f" ✗missing {OLD}", {}, f"[last checked {OLD}: missing]"),
            (f" ?unreachable {OLD}", {}, f"[last checked {OLD}: unreachable]"),
            (f" ✓existed {OLD}", {"/d/a.csv": ("missing", NEW)}, f"[last checked {NEW}: missing]"),
            (f" ✓existed {NEW}", {"/d/a.csv": ("missing", OLD)}, f"[last checked {NEW}: existed]"),
            (f" ✓existed {NEW}", {"/d/a.csv": ("missing", NEW)}, f"[last checked {NEW}: missing]"),
            (" ✓exists", {"/d/a.csv": ("unreachable", NEW)}, f"[last checked {NEW}: unreachable]"),
        ):
            out = self.shown(mark, known)
            self.assertIn(f"`/d/a.csv` {expected} (raw) |", out, mark)
            self.assertNotIn("exists", out)

    def test_relative_paths(self):
        def check(known, written=None, when=None):
            return last_check("a.py", written, when, keyed(known), ["/p", "/p/sub"])

        gone, there, failed = ("missing", NEW), ("exists", NEW), ("unreachable", NEW)
        self.assertEqual(check({"/p/a.py": gone, "/p/sub/a.py": there}), there)
        self.assertEqual(check({"/p/a.py": gone, "/p/sub/a.py": gone})[0], "not found")  # maybe in another folder
        self.assertEqual(check({"/p/a.py": gone, "/p/sub/a.py": gone}, "✓existed", OLD), gone)
        self.assertEqual(check({"/p/a.py": gone, "/p/sub/a.py": failed}, "✓existed", OLD), failed)
        self.assertEqual(check({}, "✓existed", OLD), ("exists", OLD))


class FreshnessTests(ProvenanceCase):
    def setUp(self):
        super().setUp()
        self.proj = self.tmp / "proj"
        self.data = self.proj / "data.csv"
        self.data.parent.mkdir()
        self.data.write_text("x", encoding="utf-8")
        self.cfg, self.cfg_path = make_config(self.tmp, roots=(ROOT_DP, str(self.proj)))
        self.session(ONE, "2026-10-10", "amber start", cwd=str(self.proj))
        self.assertEqual(self.cli("refresh")[0], 0)

    def log(self, *paths):
        text = "Amber labels | paths: " + "; ".join(f"`{p}`" for p in paths) + " | who: AGENT |"
        path = self.finding(ONE, "2026-10-10", text)
        self.assertEqual(self.cli("refresh")[0], 0)
        rc, _, err = self.cli("check-claims", str(path))
        self.assertEqual((rc, err), (0, ""))
        return path

    def report(self):
        rc, out, _ = self.cli("refresh")
        self.assertEqual(rc, 0)
        return out

    def test_a_deleted_file_is_noticed_and_never_shown_as_existing(self):
        name = self.data.as_posix()
        path = self.log(name)
        self.assertRegex(path.read_text(encoding="utf-8"), rf"`{name}` ✓existed \d{{4}}-\d\d-\d\dT[\d:]+Z")
        self.assertRegex(self.found(), rf"`{name}` \[last checked [\dTZ:-]+: existed\]")
        written = path.read_bytes()
        self.data.unlink()
        self.assertIn(": existed]", self.found())  # still only a dated statement
        out = self.report()
        self.assertIn("Paths in findings: 1; missing 1", out)
        self.assertIn("no longer OK: 1; new since the last refresh: 1", out)
        self.assertIn(f"  missing  {name}  <- codex_{ONE[:13]}.md:4", out)
        self.assertRegex(self.found(), rf"`{name}` \[last checked [\dTZ:-]+: missing\]")
        self.assertIn("no longer OK: 1; new since the last refresh: 0", self.report())
        self.data.write_text("x", encoding="utf-8")
        self.assertIn("no longer OK: 0", self.report())
        self.assertIn(": existed]", self.found())
        self.assertEqual(path.read_bytes(), written)  # searching and refreshing do not edit the record

    def test_three_states_stay_apart(self):
        self.log(self.data.as_posix(), (self.proj / "none.csv").as_posix(), ELSEWHERE)
        out = self.found()
        self.assertEqual([out.count(f": {s}]") for s in ("existed", "missing", "unreachable")], [1, 1, 1])
        self.assertIn("Paths in findings: 3; exists 1, missing 1, unreachable 1", self.report())
        self.finding(ONE, "2026-10-12", f"Amber new | paths: `{self.proj.as_posix()}/later.csv` |", part="_2")
        self.assertIn("later.csv` [unchecked]", self.found())

    def test_a_path_that_was_never_there_is_not_reported_as_lost(self):
        self.log((self.proj / "none.csv").as_posix())
        self.assertIn("no longer OK: 0", self.report())

    def test_relative_paths_are_checked_in_the_session_folder(self):
        path = self.log("data.csv", "other.csv")
        self.assertIn("`data.csv` ✓existed", path.read_text(encoding="utf-8"))
        self.assertIn("Paths in findings: 2; exists 1, not found (relative) 1", self.report())
        self.assertRegex(
            self.found(), r"`data.csv` \[last checked [^\]]+: existed\]; `other.csv` \[last checked [^\]]+: not found\]"
        )
        self.data.unlink()
        self.assertIn(f"  missing  {self.proj.as_posix()}/data.csv  <- ", self.report().replace("\\", "/"))
        self.assertRegex(self.found(), r"`data.csv` \[last checked [^\]]+: missing\]")

    def test_a_mount_that_hangs_is_unreachable_not_missing(self):
        name = self.data.as_posix()
        self.log(name)
        failed = {"status": "unreachable", "checked_at": NEW, "error": "timeout after 5s"}
        with (
            mock.patch("atlaslib.refresh.verify_paths", lambda paths, _: {p: failed for p in paths}),
            mock.patch("atlaslib.paths.verify_paths", lambda paths, _: {p: failed for p in paths}),
        ):
            self.assertIn(f"  unreachable  {name}  <- ", self.report())

    def test_skipping_verification_checks_nothing(self):
        self.log(self.data.as_posix())
        self.data.unlink()
        out = self.cli("refresh", "--no-verify-cited")[1]
        self.assertNotIn("Paths in findings", out)
        self.assertIn(": existed]", self.found())

    def test_paths_of_excluded_sessions_are_not_looked_up(self):
        self.log(self.data.as_posix())
        self.rules(ids=[ONE[:13]])
        self.assertIn("Paths in findings: 0", self.report())

    def test_stored_path_results_show_when_they_were_checked(self):
        rows = [{"path": "/mnt/data/amber.csv", "status": "exists", "checked_at": NEW, "n_sessions": 2}]
        dump_jsonl(work_paths(self.cfg)["paths"], [*rows, {"path": "/mnt/data/amber2.csv", "status": "unverified"}])
        out = self.found()
        self.assertIn(f"amber.csv  status=exists checked={NEW} n_sessions=2", out)
        self.assertIn("amber2.csv  status=unverified checked=never", out)

    def test_lost_sources_are_labelled_and_kept(self):
        index = work_paths(self.cfg)["sessions_index"]
        dump_jsonl(index, [{**r, "stale": r["id"] == ONE} for r in read_jsonl(index)])
        lines = [x for x in self.found().split("\n") if "[RESULTS]" in x]
        self.assertEqual(["[source stale]" in x for x in lines], ["batch" in x for x in lines])
        self.raw[TWO].unlink()
        self.cli("extract")
        lines = [x for x in self.found().split("\n") if "[RESULTS]" in x]
        self.assertEqual(["[source no longer indexed]" in x for x in lines], ["queue" in x for x in lines])

    def test_ties_use_the_citation_date_not_a_date_in_the_text(self):
        self.finding(ONE, "2026-10-10", "Export window is 30 days, review planned 2027-03-01")
        self.finding(TWO, "2026-10-20", "Export window is 14 days")
        out = self.found("export", "window")
        self.assertLess(out.index("14 days"), out.index("30 days"))


if __name__ == "__main__":
    unittest.main()

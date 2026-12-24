"""Defects found in the independent review of D61, each reproduced before it was fixed. Synthetic sessions only."""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from test_atlas import ROOT_DP, dump_jsonl, make_config  # noqa: E402
from test_provenance import CHILD, ONE, TWO, ProvenanceCase  # noqa: E402

from atlaslib import path_text  # noqa: E402
from atlaslib.claims import dated_paths, last_check  # noqa: E402
from atlaslib.cli import main  # noqa: E402
from atlaslib.core import read_jsonl, work_paths  # noqa: E402

T1, T2, T3 = "2026-10-11T08:00:00Z", "2026-11-11T08:00:00Z", "2026-12-20T14:05:09Z"
SEARCHES = ([], ["--ranked"], ["--per-session", "3"], ["--open"])


class MissingIndexTests(ProvenanceCase):
    """1. Without the session index nobody can tell which condensed files and paths belong to an excluded session."""

    def setUp(self):
        super().setUp()
        self.wp = work_paths(self.cfg)
        self.private = ROOT_DP + "/private"
        self.session(CHILD, "2026-10-25", "amber secret", cwd=self.private)
        self.finding(CHILD, "2026-10-25", "Amber private is 67")
        self.cli("extract")
        row = {"path": "/mnt/data/amber_secret.csv", "status": "exists", "checked_at": T1, "n_sessions": 1}
        dump_jsonl(self.wp["paths"], [row])
        (self.wp["work"] / ".paths-dirty").unlink(missing_ok=True)
        page = self.cfg["project"]["knowledge_dir"] / "notes.md"
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text("# N\n\n## Amber\n- amber curated note\n", encoding="utf-8")

    def assert_closed(self):
        for option in SEARCHES:
            rc, out, err = self.cli("find", *option, "amber")
            self.assertEqual((rc, err), (0, ""), option)
            for text in ("amber secret", "amber_secret", "is 67", "== sessions", "== paths"):
                self.assertNotIn(text, out, option)
            self.assertIn("amber curated note", out, option)
            self.assertIn("run refresh", out, option)

    def test_missing_index_hides_sessions_paths_and_findings(self):
        for rule in ({"cwd": self.private}, {"ids": [CHILD[:13]], "cwd": ""}):
            with self.subTest(rule):
                self.rules(**rule)
                self.cli("extract")
                self.session(CHILD, "2026-10-25", "amber secret", cwd=self.private)
                (self.wp["sessions_dir"] / f"codex_{CHILD[:13]}.md").write_text(
                    "# codex:x — t\n\n### 2026-10-25 10:00 USER\namber secret\n", encoding="utf-8"
                )
                (self.wp["work"] / ".paths-dirty").unlink(missing_ok=True)
                self.wp["sessions_index"].unlink()
                self.assert_closed()
                self.cli("extract")
                self.assertIn("amber later", self.found())  # what is allowed is back after the recovery

    def test_index_lost_while_the_session_was_still_allowed(self):
        self.wp["sessions_index"].unlink()
        self.rules(cwd=self.private)
        self.assert_closed()

    def test_damaged_records_are_not_trusted(self):
        for name in ("sessions.jsonl", "departed.jsonl"):
            with self.subTest(name):
                self.rules(cwd=self.private)
                self.cli("extract")
                path = self.wp["work"] / name
                path.write_text(path.read_text(encoding="utf-8")[:-20], encoding="utf-8")
                self.assertNotIn("is 67", self.found())
                self.assertNotIn("amber secret", self.found())
                self.assertIn("run refresh", self.found())
                self.cli("extract", "--force")

    def test_commands_that_need_the_index_refuse(self):
        self.rules(cwd=self.private)
        self.wp["sessions_index"].unlink()
        before = self.wp["paths"].read_bytes()
        rc, out, err = self.cli("paths")
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("run extract", err)
        self.assertEqual(self.wp["paths"].read_bytes(), before)
        rc, out, err = self.cli("check-claims", str(self.findings / f"codex_{TWO[:13]}.md"))
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("run refresh", err)
        for argv in (
            ["read", f"codex:{CHILD[:13]}"],
            ["instructions"],
            ["retrieve", "amber"],
            ["observations", "read"],
        ):
            rc, out, err = self.cli(*argv)
            self.assertNotEqual(rc, 0, argv)
            self.assertNotIn("amber secret", out + err)

    def test_a_hand_built_folder_without_rules_still_works(self):
        self.rules(cwd="")
        self.wp["sessions_index"].unlink()
        for option in SEARCHES:
            out = self.found(*option, "amber")
            for text in ("amber later", "amber_secret.csv", "queue is 8", "amber curated note"):
                self.assertIn(text, out, option)


class LostRelativePathTests(ProvenanceCase):
    """2. A relative path may lie in several folders. Losing it counts once, whatever the other folders say."""

    def setUp(self):
        super().setUp()
        self.top, self.sub = self.tmp / "proj", self.tmp / "proj" / "sub"
        self.sub.mkdir(parents=True)
        self.cfg, self.cfg_path = make_config(self.tmp, roots=(ROOT_DP, str(self.top), str(self.sub)))
        self.session(ONE, "2026-10-10", "amber start", cwd=str(self.top))
        self.finding(ONE, "2026-10-10", "Amber table | paths: `data.csv` |")
        self.cli("refresh")

    def lost(self):
        rc, out, _ = self.cli("refresh")
        self.assertEqual(rc, 0)
        line = next(x for x in out.split("\n") if x.startswith("Findings paths that were there"))
        return int(line.rsplit(" ", 1)[1]), out

    def test_removed_from_either_folder_is_reported_once(self):
        for folder in (self.top, self.sub):
            with self.subTest(folder.name):
                (folder / "data.csv").write_text("x", encoding="utf-8")
                self.assertEqual(self.lost()[0], 0)
                (folder / "data.csv").unlink()
                count, out = self.lost()
                self.assertEqual(count, 1, out)
                self.assertIn("data.csv  <- ", out)
                self.assertEqual(self.lost()[0], 0)

    def test_still_there_in_another_folder_is_not_lost(self):
        for folder in (self.top, self.sub):
            (folder / "data.csv").write_text("x", encoding="utf-8")
        self.lost()
        (self.top / "data.csv").unlink()
        self.assertEqual(self.lost()[0], 0)
        (self.sub / "data.csv").unlink()
        self.assertEqual(self.lost()[0], 1)

    def test_a_folder_that_was_never_checked_before(self):
        """The earlier refresh knew one of the two folders only."""
        (self.top / "data.csv").write_text("x", encoding="utf-8")
        self.lost()
        stored = work_paths(self.cfg)["work"] / "finding_paths.jsonl"
        rows = [r for r in read_jsonl(stored) if "/sub/" not in r["path"].replace("\\", "/")]
        self.assertEqual(len(rows), 1)
        dump_jsonl(stored, rows)
        (self.top / "data.csv").unlink()
        self.assertEqual(self.lost()[0], 1)
        self.assertEqual(self.lost()[0], 0)


class RelativeEvidenceTests(unittest.TestCase):
    """3. "Missing" needs every possible folder looked at, after the last time the file was seen."""

    def check(self, known, when=None, folders=("/p", "/p/sub"), mark="✓existed"):
        known = {path_text.key(p): c for p, c in known.items()}
        line = f"X | paths: `a.py`{f' {mark} {when}' if when else ''} | [codex:x 2026-10-10 L8]"
        shown = dated_paths(line, known, list(folders)).split("`a.py` [")[1].split("]")[0]
        return last_check("a.py", mark if when else None, when, known, list(folders)), shown

    def test_one_folder_missing_and_the_other_unchecked_is_not_missing(self):
        found, shown = self.check({"/p/a.py": ("missing", T2)}, when=T1)
        self.assertNotEqual(found[0], "missing")
        self.assertIn(f"last checked {T1}: existed", shown)
        self.assertIn("incomplete", shown)
        self.assertIn("incomplete", self.check({"/p/a.py": ("missing", T2)})[1])

    def test_complete_absence(self):
        both = {"/p/a.py": ("missing", T2), "/p/sub/a.py": ("missing", T3)}
        self.assertEqual(self.check(both, when=T1)[0], ("missing", T2))  # complete only as of the older look
        self.assertIn("not found", self.check(both)[1])  # never seen: maybe relative to some other folder

    def test_a_look_older_than_the_last_sighting_proves_nothing(self):
        found, shown = self.check({"/p/a.py": ("missing", T1), "/p/sub/a.py": ("missing", T3)}, when=T2)
        self.assertNotEqual(found[0], "missing")
        self.assertIn(f"last checked {T2}: existed", shown)

    def test_unreachable_wins_over_missing_and_unchecked(self):
        self.assertEqual(self.check({"/p/a.py": ("unreachable", T2)}, when=T1)[0], ("unreachable", T2))
        both = {"/p/a.py": ("unreachable", T2), "/p/sub/a.py": ("missing", T3)}
        self.assertEqual(self.check(both, when=T1)[0], ("unreachable", T2))
        self.assertEqual(self.check(both)[0], ("unreachable", T2))

    def test_existence_is_reported_with_its_newest_time(self):
        old = {"/p/a.py": ("exists", T1), "/p/sub/a.py": ("missing", T3)}
        self.assertEqual(self.check(old)[0], ("exists", T1))  # the other folder says nothing about this one
        self.assertEqual(self.check(old, when=T2)[0], ("exists", T2))
        self.assertEqual(self.check({"/p/a.py": ("exists", T3)}, when=T1)[0], ("exists", T3))

    def test_changed_folders(self):
        known = {"/p/a.py": ("missing", T2), "/p/sub/a.py": ("missing", T2)}
        self.assertEqual(self.check(known, when=T1)[0][0], "missing")
        self.assertNotEqual(self.check(known, when=T1, folders=("/p", "/p/sub", "/new"))[0][0], "missing")
        self.assertEqual(self.check(known, when=T1, folders=("/p", "/p"))[0], ("missing", T2))  # listed twice
        self.assertEqual(self.check(known, when=T1, folders=())[0], ("exists", T1))  # session unknown now
        self.assertIsNone(self.check(known, folders=())[0])


class TieTests(ProvenanceCase):
    """4. At equal scores the newest citation comes first, and a finding without a dated citation last."""

    def order(self, *findings):
        """Put each text in its own file, `a.md`, `b.md`, ... and return the letters in the order that find prints."""
        for old in self.findings.glob("*.md"):
            old.unlink()
        for name, text in zip("abcd", findings, strict=False):
            (self.findings / f"{name}.md").write_text(f"# F\n\n## DECISIONS\n- {text}\n", encoding="utf-8")
        out = self.found("cutoff")
        return "".join(x.split(".md:")[0][-1] for x in out.split("\n") if "[DECISIONS]" in x)

    def test_undated_comes_after_dated(self):
        dated = f"Cutoff is 0.52 [codex:{TWO[:13]} 2026-10-20 L8]"
        self.assertEqual(self.order("Cutoff is 0.35", dated), "ba")
        self.assertEqual(self.order("Cutoff is 0.35 [file:docs/a.md]", dated), "ba")
        self.assertEqual(self.order("Cutoff is 0.35 [file:runs/2027-01-01/a.md]", dated), "ba")

    def test_only_a_real_citation_counts(self):
        dated = f"Cutoff is 0.52 [codex:{TWO[:13]} 2026-10-20 L8]"
        for text in (
            f"Cutoff is 0.35, said codex:{ONE[:13]} 2027-03-01 in passing",
            f"Cutoff is 0.35 [plan, see codex:{ONE[:13]} 2027-03-01]",
            f"Cutoff is 0.35 [codex:{ONE[:13]} 2026-99-99 L8]",
        ):
            self.assertEqual(self.order(text, dated), "ba", text)

    def test_two_citations_in_one_bracket(self):
        two = f"Cutoff is 0.52 [codex:{ONE[:13]} 2026-01-01 L8; codex:{TWO[:13]} 2026-11-20 L9]"
        self.assertEqual(self.order(f"Cutoff is 0.35 [codex:{ONE[:13]} 2026-10-10 L8]", two), "ba")

    def test_equal_dates_keep_file_order(self):
        same = f"Cutoff is 0.5 [codex:{TWO[:13]} 2026-10-20 L8]"
        self.assertEqual(self.order(same, same, "Cutoff is 1", "Cutoff is 2"), "abcd")


class SecondReviewTests(ProvenanceCase):
    """Defects that a review of the first fixes found."""

    def setUp(self):
        super().setUp()
        self.wp = work_paths(self.cfg)
        self.private = ROOT_DP + "/private"

    def child(self, **meta):
        """A session in the project whose finding and text say `child`."""
        self.session(CHILD, "2026-10-25", "amber child", **meta)
        self.finding(CHILD, "2026-10-25", "Amber child is 68")

    def assert_child_hidden(self, *when):
        out = self.found()
        self.assertNotIn("amber child", out, when)
        self.assertNotIn("child is 68", out, when)
        self.assertIn("queue is 8", out, when)

    def test_an_index_that_lost_whole_lines_is_not_sound(self):
        self.child(cwd=self.private)
        self.raw[CHILD].write_text(
            self.raw[CHILD]
            .read_text(encoding="utf-8")
            .replace("amber child", f"amber child {self.private}/secret.csv"),
            encoding="utf-8",
        )
        self.cli("refresh")
        self.assertIn("secret.csv", self.found("secret"))
        self.rules(cwd=self.private)
        index = self.wp["sessions_index"]
        rows = index.read_text(encoding="utf-8").splitlines(keepends=True)
        stored = self.wp["paths"].read_bytes()
        for text in ("", "\n", "".join(x for x in rows if CHILD not in x)):
            index.write_text(text, encoding="utf-8")
            out = self.found("secret")
            self.assertNotIn("secret.csv", out, repr(text[:20]))
            self.assertIn("missing or damaged", out)
            rc, _, err = self.cli("paths")
            self.assertEqual((rc, "run extract" in err), (1, True))
            self.assertEqual(self.wp["paths"].read_bytes(), stored)

    def test_an_atlas_without_sessions_is_sound(self):
        for path in self.raw.values():
            path.unlink()
        self.cli("refresh")
        self.assertNotIn("missing or damaged", self.found())

    def test_evidence_that_was_damaged_is_not_taken_for_absent(self):
        for name in ("departed.jsonl", "sessions.jsonl"):
            with self.subTest(name):
                self.rules()
                self.child(cwd=self.private)
                self.cli("extract")
                self.raw[CHILD].unlink()
                if name == "departed.jsonl":
                    self.cli("extract")
                self.rules(cwd=self.private)
                path = self.wp["work"] / name
                text = path.read_text(encoding="utf-8")
                path.write_text("".join(x[:-20] + "\n" if CHILD in x else x + "\n" for x in text.splitlines()), "utf-8")
                self.assert_child_hidden("damaged")
                for _ in range(2):  # extract cannot restore what is lost, so it must not start to show it
                    rc, _, err = self.cli("extract")
                    self.assertEqual(rc, 0)
                    self.assert_child_hidden("after extract")
                self.assertIn("damaged", err)
                (self.wp["work"] / "departed.jsonl").unlink()  # the documented way to accept the loss
                self.cli("extract")
                self.assertIn("child is 68", self.found())

    def test_owner_and_never_indexed_parents_count(self):
        outside = "/home/user/other/app"
        self.session(ONE, "2026-10-10", "amber start", cwd=outside)
        for path in self.findings.glob(f"codex_{ONE[:13]}*"):
            path.unlink()
        self.child(parent_thread_id=ONE)
        self.cli("extract", "--force")
        self.assertIn("child is 68", self.found())
        self.raw[ONE].unlink()
        self.cli("extract")
        self.rules(cwd=outside)
        self.assert_child_hidden("at once")
        self.cli("extract")
        self.assert_child_hidden("after extract")

    def test_other_ways_to_write_the_same_session(self):
        self.child(cwd=self.private)
        self.cli("extract")
        short = CHILD[:13]
        names = (f"codex_{short}_part2.md", f"codex_{short}-2.md", f"codex_{short} (copy).md", f"codex_{short}_2_3.md")
        lines = (
            f"Amber child is 68 [codex:{short}. 2026-10-25]",
            f"Amber child is 68 [codex: {short} 2026-10-25]",
            f"Amber child is 68 (codex:{short} 2026-10-25 L8)",
            f"Amber child is 68 | codex:{short} 2026-10-25 L8",
        )
        for rule in ({"cwd": self.private}, {"ids": [short]}):
            self.rules()
            self.cli("extract")
            for name, text in (*((n, "Amber child is 68") for n in names), *(("notes.md", x) for x in lines)):
                with self.subTest(name=name, text=text, rule=rule):
                    path = self.findings / name
                    path.write_text(f"# F\n\n## RESULTS\n- {text}\n", encoding="utf-8")
                    self.rules(**rule)
                    self.assert_child_hidden("at once")
                    self.cli("extract")
                    self.assert_child_hidden("after extract")
                    path.unlink()

    def test_the_case_of_an_id_rule_does_not_matter(self):
        self.child()
        self.cli("extract")
        self.rules(ids=[CHILD[:13].upper()])
        for _ in range(2):
            self.assert_child_hidden()
            self.assertNotEqual(self.cli("read", f"codex:{CHILD[:13]}")[0], 0)
            self.cli("extract")

    def test_records_of_an_unexpected_shape(self):
        """Rows without a basis (earlier commits of this change) or with wrong types must not stop any command."""
        self.child(cwd=self.private)
        self.cli("extract")
        self.raw[CHILD].unlink()
        self.cli("extract")
        path = self.wp["work"] / "departed.jsonl"
        row = next(r for r in read_jsonl(path) if r["id"] == CHILD)
        for change in ({"basis": None}, {"parent_id": []}, {"short_id": 7}, {"cwd": 1}):
            with self.subTest(change):
                dump_jsonl(path, [{k: v for k, v in {**row, **change}.items() if k != "basis" or v}])
                self.rules(cwd=self.private)
                for _ in range(2):
                    self.assert_child_hidden(change)
                    self.assertEqual(self.cli("extract")[0], 0)


class LostPathHistoryTests(LostRelativePathTests):
    def test_paths_and_a_skipped_check_do_not_swallow_the_report(self):
        for between in (["paths"], ["refresh", "--no-verify-cited"]):
            with self.subTest(between):
                name = (self.top / "table.csv").as_posix()
                self.session(ONE, "2026-10-10", f"amber start {name}", cwd=str(self.top))
                self.finding(ONE, "2026-10-10", f"Amber table | paths: `{name}` |")
                Path(name).write_text("x", encoding="utf-8")
                self.cfg_path.write_text(
                    self.cfg_path.read_text(encoding="utf-8").replace('"/mnt/data"', f'"{self.top.as_posix()}"'),
                    "utf-8",
                )
                self.assertEqual(self.lost()[0], 0)
                self.assertIn(name, {r["path"] for r in read_jsonl(work_paths(self.cfg)["paths"])})
                Path(name).unlink()
                self.assertEqual(self.cli(*between)[0], 0)
                self.assertEqual(self.lost()[0], 1)
                self.assertEqual(self.lost()[0], 0)

    def test_a_file_that_was_seen_is_missing_not_unknown(self):
        (self.top / "data.csv").write_text("x", encoding="utf-8")
        self.lost()
        (self.top / "data.csv").unlink()
        for _ in range(2):
            out = self.lost()[1]
            self.assertIn("no longer OK: 1;", out)
            self.assertRegex(self.found(), r"`data.csv` \[last checked [^\]]+: missing\]")

    def test_a_new_folder_does_not_repeat_the_report(self):
        (self.top / "data.csv").write_text("x", encoding="utf-8")
        self.lost()
        (self.top / "data.csv").unlink()
        self.assertEqual(self.lost()[0], 1)
        (self.top / "more").mkdir()
        text = self.cfg_path.read_text(encoding="utf-8")
        here, more = json.dumps(str(self.sub)), json.dumps(str(self.top / "more"))
        self.cfg_path.write_text(text.replace(here, f"{here}, {more}", 1), encoding="utf-8")
        self.assertEqual(self.lost()[0], 0)

    def test_every_cited_session_gives_a_folder(self):
        other = self.tmp / "proj" / "elsewhere"
        other.mkdir()
        self.session(TWO, "2026-10-20", "amber later", cwd=str(other))
        path = self.finding(ONE, "2026-10-10", "Amber both | paths: `t.csv` |")
        text = path.read_text(encoding="utf-8").rstrip("\n")
        path.write_text(f"{text} [codex:{TWO[:13]} 2026-10-20 L8]\n", encoding="utf-8")
        (other / "t.csv").write_text("x", encoding="utf-8")
        self.lost()
        self.assertRegex(self.found("both"), r"`t.csv` \[last checked [^\]]+: existed\]")
        (other / "t.csv").unlink()
        self.assertEqual(self.lost()[0], 1)


class SearchHintTests(ProvenanceCase):
    """The hint to search the filesystem leads to the findings files, which the commands cannot protect. It is left out
    when an exclusion withholds something, whatever the words are: it must not tell that a withheld text matched."""

    HINT = "search the filesystem"

    def setUp(self):
        super().setUp()
        self.wp = work_paths(self.cfg)
        self.private = ROOT_DP + "/private"
        self.session(CHILD, "2026-10-25", "amber zqhidden", cwd=self.private)
        self.finding(CHILD, "2026-10-25", "Amber private is zqhidden")
        self.cli("extract")
        page = self.cfg["project"]["knowledge_dir"] / "notes.md"
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text("# N\n\n## Amber\n- amber curated note\n", encoding="utf-8")

    def assert_neutral(self):
        for option in SEARCHES:
            for words in ("{}", "amber {}"):
                with self.subTest(option=option, words=words):
                    hidden, absent = (self.found(*option, words.format(w)) for w in ("zqhidden", "zqabsent"))
                    self.assertEqual(hidden.replace("zqhidden", "zqabsent"), absent)
                    self.assertNotIn(self.HINT, absent)
                    self.assertIn("in what this search covers", absent.lower())
                    self.assertIn("Don't guess a path; ask the user.", absent)

    def test_withheld_sessions_and_findings(self):
        for rule in ({"cwd": self.private}, {"ids": [CHILD[:13]], "cwd": ""}):
            with self.subTest(rule):
                self.rules(**rule)
                self.assert_neutral()  # before the next extract
                self.cli("extract")
                self.assert_neutral()
                self.wp["sessions_index"].unlink()
                self.assert_neutral()
                self.rules(cwd="")
                self.cli("extract", "--force")

    def test_findings_alone_are_enough(self):
        """Nothing but the findings file says that the session exists: excluded by its id, or not yet known."""
        self.raw.pop(CHILD).unlink()
        for name in ("sessions.jsonl", "departed.jsonl"):
            path = self.wp["work"] / name
            rows = path.read_text(encoding="utf-8").splitlines(keepends=True) if path.exists() else []
            path.write_text("".join(x for x in rows if CHILD not in x), encoding="utf-8")
        for path in self.wp["pathhits_dir"].glob(f"*{CHILD[:13]}*"):
            path.unlink()
        self.rules(ids=[CHILD[:13]], cwd="")
        self.assert_neutral()
        self.rules()
        self.assertIn("findings are not searched", self.found("zqhidden"))
        self.assert_neutral()

    def test_the_hint_stays_when_nothing_is_withheld(self):
        for cwd in ("", None):  # no rule, and a rule that matches no session of this atlas
            with self.subTest(cwd):
                self.rules(cwd=cwd)
                self.cli("extract")
                plain, ranked = self.found("zqabsent"), self.found("--ranked", "amber zqabsent")
                self.assertIn("No match for 'zqabsent' in the atlas. Don't guess a path; ask the user or", plain)
                self.assertIn("Not in the atlas: zqabsent", ranked)
                for out in (plain, ranked):
                    self.assertIn(self.HINT, out)

    def test_a_new_atlas_is_not_called_damaged(self):
        """The configuration that `init` writes has a folder rule."""
        home = self.tmp / "new"
        for argv in (["init", "--home", str(home)], ["--config", str(home / "config.toml"), "find", "amber"]):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(argv), 0)
        self.assertIn("no session index yet", out.getvalue())
        self.assertIn("run refresh", out.getvalue())
        self.assertNotIn("damaged", out.getvalue())

    def test_a_folder_without_an_index_is_not_called_new(self):
        self.wp["sessions_index"].unlink()
        self.assertIn("missing or damaged", self.found())


if __name__ == "__main__":
    unittest.main()

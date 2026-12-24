"""check-claims (D59). Synthetic transcripts only."""

import contextlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from test_atlas import CX_ROOT, ROOT_DP, TempAtlasCase, cx_meta, cx_msg, dump_jsonl  # noqa: E402

from atlaslib.cli import main  # noqa: E402
from atlaslib.core import work_paths  # noqa: E402

SID = CX_ROOT[:13]
CHECKED = "2026-12-20T14:05:09Z"


class CheckClaimsTests(TempAtlasCase):
    def setUp(self):
        super().setUp()
        path = self.tmp / "codex" / "sessions" / f"rollout-2026-10-10T10-00-00-{CX_ROOT}.jsonl"
        dump_jsonl(path, [cx_meta(CX_ROOT), cx_msg("user", "hello")])
        self.cli("extract")
        rows = [
            {"path": "/mnt/data/a.csv", "status": "exists"},
            {"path": "C:/lab/b.csv", "status": "missing"},
            {"path": "/mnt/slow", "status": "unreachable"},
            {"path": f"{ROOT_DP}/src/b.py", "status": "exists"},
            {"path": f"{ROOT_DP}/src/c.py", "status": "missing"},
        ]
        rows = [{**r, "checked_at": CHECKED} for r in rows] + [{"path": "/mnt/undated", "status": "exists"}]
        dump_jsonl(work_paths(self.cfg)["paths"], rows)
        self.file = self.tmp / "claims.md"

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main(["--config", str(self.cfg_path), *args])
        return rc, out.getvalue(), err.getvalue()

    def check(self, *claims):
        head = ["# Claims: b1", "- sessions: x", "", "## DATASET"]
        self.file.write_text("\n".join([*head, *claims, "", "## NOTES", "- free text", ""]), encoding="utf-8")
        rc, out, err = self.cli("check-claims", str(self.file))
        return rc, out, err, self.file.read_text(encoding="utf-8").split("\n")

    def test_statuses_come_from_the_verified_paths(self):
        cite = f"[codex:{SID} 2026-10-10]"
        paths = "`/mnt/data/a.csv` (raw); `c:\\lab\\b.csv` (old), `/mnt/new`; `src/a.py`"
        claim = f"- Uses `x` | paths: {paths} | who: USER | {cite}"
        rc, out, err, lines = self.check(claim, f"- Slow | paths: `/mnt/slow`; `/mnt/undated` | {cite}")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(
            lines[4],
            f"- Uses `x` | paths: `/mnt/data/a.csv` ✓existed {CHECKED} (raw); "
            f"`c:\\lab\\b.csv` ✗missing {CHECKED} (old), "
            f"`/mnt/new` ?unchecked; `src/a.py` | who: USER | {cite}",
        )
        self.assertIn(f"`/mnt/slow` ?unreachable {CHECKED}; `/mnt/undated` ?unchecked", lines[5])
        self.assertIn("2 claims", out)
        self.assertEqual(lines[-2], "- free text")
        # A second run, or a status the model guessed, gives the same file.
        before = self.file.read_bytes()
        self.file.write_bytes(before.replace(f"✗missing {CHECKED}".encode(), "✓exists".encode()))
        self.assertEqual(self.cli("check-claims", str(self.file))[0], 0)
        self.assertEqual(self.file.read_bytes(), before)

    def test_relative_paths_are_looked_up_in_the_session_folder(self):
        cite = f"[codex:{SID} 2026-10-10]"
        rc, out, _, lines = self.check(f"- Loader | paths: `src/b.py` (new); `src/c.py` (old) | {cite}")
        self.assertEqual(rc, 0)
        # "missing" is not reported: the path may be relative to another folder.
        self.assertEqual(lines[4], f"- Loader | paths: `src/b.py` ✓existed {CHECKED} (new); `src/c.py` (old) | {cite}")
        self.assertIn("relative, not found 1", out)

    def test_citations_that_cannot_be_opened_are_reported(self):
        rc, _, err, _ = self.check(
            f"- ok [codex:{SID} 2026-10-10]",
            "- file only [file:docs/a.md]",
            f"- wrong date [codex:{SID} 2026-10-11]",
            "- wrong id [codex:ffffffff 2026-10-10]",
            "- nothing",
        )
        self.assertEqual(rc, 1)
        self.assertEqual(len(err.strip().split("\n")), 3)
        for text in ("line 7: ", "no section dated 2026-10-11", "names no indexed session", "line 9: no citation"):
            self.assertIn(text, err)

    def test_line_numbers_and_secrets_are_checked(self):
        key = "sk-" + "a1" * 15
        name = next((work_paths(self.cfg)["sessions_dir"]).glob("*.md"))
        body = [*name.read_text(encoding="utf-8").splitlines(), "", "### 2026-10-11 09:00 USER", "later", ""]
        name.write_text("\n".join(body), encoding="utf-8")
        rc, out, err, lines = self.check(
            f"- right line [codex:{SID} 2026-10-10 L8]",
            f"- line in the header [codex:{SID} 2026-10-10 L2]",
            f"- line of another day [codex:{SID} 2026-10-10 L{len(body) - 1}]",
            f"- the key is {key} [codex:{SID} 2026-10-10 L8]",
            f"- api_key: rotated on Monday, 3 tokens = 12 calls [codex:{SID} 2026-10-10 L8]",
        )
        self.assertEqual(rc, 1)
        self.assertEqual(len(err.strip().split("\n")), 2)
        self.assertIn("line 7: ", err)
        self.assertIn("line 8: looks like it contains a password", err)
        self.assertNotIn(key, out + err)

    def test_find_searches_the_findings_folder(self):
        folder = self.cfg["project"]["knowledge_dir"].parent / "findings"
        self.assertNotIn("findings", self.cli("find", "hello")[1])
        folder.mkdir(parents=True)
        (folder / f"codex_{SID}.md").write_text(
            f"# Findings: codex:{SID} — Loader work\n- summary: amber\n\n## SETTINGS\n"
            f"- Amber dither is 15% [codex:{SID} 2026-10-10 L8]\n- Other [codex:{SID} 2026-10-10 L8]\n",
            encoding="utf-8",
        )
        out = self.cli("find", "loader", "amber")[1]
        self.assertIn("== findings: 1 with every word, 0 with some", out)
        self.assertIn(":5  [SETTINGS]  Amber dither is 15%", out)
        self.assertNotIn("lacks", out)

    def findings(self, *lines):
        folder = self.cfg["project"]["knowledge_dir"].parent / "findings"
        folder.mkdir(parents=True, exist_ok=True)
        text = "\n".join(f"- {x} [codex:{SID} 2026-10-10 L8]" for x in lines)
        (folder / f"codex_{SID}.md").write_text(
            f"# Findings: codex:{SID} — Loader\n\n## RESULTS\n{text}\n", encoding="utf-8"
        )

    def shown(self, *args):
        out = self.cli("find", *args)[1]
        return out, [x.split("]  ", 1)[1] for x in out.split("\n") if "[RESULTS]" in x]

    def test_find_ranks_findings_with_some_words_and_names_the_rest(self):
        self.findings("Test alpha", "Test beta", "Test gamma", "Test zebra", "Test zebra harness")
        out, shown = self.shown("test", "zebra", "harness", "quokka")
        self.assertIn("No match for all of 'test zebra harness quokka'", out)
        self.assertIn("== findings: 0 with every word, 5 with some", out)
        self.assertTrue(shown[0].startswith("Test zebra harness"))
        self.assertTrue(shown[0].endswith("[lacks: quokka]"))
        self.assertTrue(shown[1].startswith("Test zebra ["))
        # A rare word beats a common one.
        self.assertTrue(self.shown("test", "gamma")[1][0].startswith("Test gamma"))

    def test_find_ignores_word_endings_and_filler_and_shows_the_whole_finding(self):
        long = "The deliverable was " + "very " * 60 + "late"
        self.findings("Other", long)
        out, shown = self.shown("what", "were", "the", "deliverables")
        self.assertIn("== findings: 1 with every word, 0 with some", out)
        self.assertEqual(shown, [f"{long} [codex:{SID} 2026-10-10 L8]"])

    def test_find_without_any_match_still_says_so(self):
        self.findings("Amber")
        out = self.cli("find", "quokka")[1]
        self.assertIn("No match for 'quokka' in the atlas.", out)
        self.assertNotIn("findings", out)

    def test_file_without_claims_fails(self):
        self.file.write_text("I cannot help with that.", encoding="utf-8")
        self.assertEqual(self.cli("check-claims", str(self.file))[0], 1)
        self.assertEqual(self.file.read_text(encoding="utf-8"), "I cannot help with that.")


if __name__ == "__main__":
    unittest.main()

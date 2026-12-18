"""P5: extraction cache validity, failure recovery and upgrade/rollback on synthetic atlases (D36).

The extraction cache reuses a session when its raw transcript's size and mtime are unchanged. A parser fix or a
configuration change does not touch the transcript, so the cache key must also carry a parser revision and a
fingerprint of the settings that shape the output.
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_atlas import (  # noqa: E402
    OTHER_CWD,
    ROOT_DP,
    TS2,
    TempAtlasCase,
    cl_tool_result,
    cl_user,
    dump_jsonl,
    make_config,
)
from test_handoff import NEW, OLD, t3_inline  # noqa: E402

from atlaslib import extract  # noqa: E402
from atlaslib.cli import main  # noqa: E402
from atlaslib.core import read_jsonl, work_paths  # noqa: E402

CL = "5a1c3e9b-ace1-4efc-a261-57553cba4e4d"
CL2 = "6b2d4f0c-ace1-4efc-a261-57553cba4e4d"


class CacheCase(TempAtlasCase):
    def session(self, sid, cwd, records):
        for r in records:
            r["cwd"] = cwd
        path = self.tmp / "claude" / "projects" / "proj" / f"{sid}.jsonl"
        dump_jsonl(path, records)
        return path

    def run_cli(self, *argv, cfg_path=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = main(["--config", str(cfg_path or self.cfg_path), *argv])
        return rc, out.getvalue()

    def index(self, cfg=None):
        p = work_paths(cfg or self.cfg)["sessions_index"]
        return {r["id"]: r for r in read_jsonl(p)} if p.exists() else {}

    def condensed(self, sid, cfg=None):
        return (work_paths(cfg or self.cfg)["sessions_dir"] / f"claude_{sid[:8]}.md").read_text(encoding="utf-8")

    def keep_mtime(self, path, data):
        """Rewrite a transcript with the same size and mtime (a parser fix never touches the raw file)."""
        st = path.stat()
        path.write_bytes(data)
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


class ParserRevisionTests(CacheCase):
    def test_parser_upgrade_reparses_an_unchanged_transcript(self):
        """A pre-fix atlas holds R2's damaged condensed text; the fixed parser must replace it without --force."""
        raw = self.session(CL, ROOT_DP, [cl_user(t3_inline([OLD], NEW))])
        self.run_cli("extract")
        rec = self.index()[CL]
        self.assertIn("fingerprint", rec)
        # Simulate the old release's outputs: damaged text and an index row without a fingerprint.
        cpath = self.tmp / rec["condensed_path"]
        cpath.write_text("# claude:5a1c3e9b — OLD\n\n### 2026-10-10 10:00 USER\nOLD_ASSERTION\n", encoding="utf-8")
        old = {k: v for k, v in rec.items() if k != "fingerprint"}
        dump_jsonl(work_paths(self.cfg)["sessions_index"], [old])
        self.keep_mtime(raw, raw.read_bytes())
        _, out = self.run_cli("extract")
        self.assertIn("re-used 0, parsed 1", out)
        self.assertIn("NEW_CORRECTION", self.condensed(CL))
        self.assertNotIn("OLD_ASSERTION", self.condensed(CL))

    def test_parser_revision_bump_alone_invalidates(self):
        self.session(CL, ROOT_DP, [cl_user("hello")])
        self.run_cli("extract")
        with mock.patch.object(extract, "PARSER_REVISION", extract.PARSER_REVISION + 1):
            _, out = self.run_cli("extract")
        self.assertIn("re-used 0, parsed 1", out)

    def test_unchanged_second_run_reuses_everything(self):
        self.session(CL, ROOT_DP, [cl_user("hello")])
        # Root bytes only in a tool result: parsed once, not a mention, then served from the negative cache.
        self.session(CL2, OTHER_CWD, [cl_user("unrelated"), cl_tool_result(f"{ROOT_DP}/x.csv")])
        _, first = self.run_cli("extract")
        self.assertIn("unselected: cached 0, parsed 1", first)
        _, out = self.run_cli("extract")
        self.assertIn("re-used 1, parsed 0; unselected: cached 1, parsed 0", out)

    def test_config_change_lets_an_old_negative_result_become_selected(self):
        self.session(CL2, OTHER_CWD, [cl_user("see /home/user/research/new_lab/a.csv")])
        self.run_cli("extract")
        self.assertEqual(self.index(), {})
        cfg2, path2 = make_config(self.tmp, roots=(ROOT_DP, "/home/user/research/new_lab"))
        _, out = self.run_cli("extract", cfg_path=path2)
        self.assertEqual([r["selected_by"] for r in self.index(cfg2).values()], ["mention"])

    def test_config_change_drops_a_previous_mention_match(self):
        self.session(CL2, OTHER_CWD, [cl_user(f"see {ROOT_DP}/a.csv")])
        self.run_cli("extract")
        self.assertEqual([r["selected_by"] for r in self.index().values()], ["mention"])
        cfg2, path2 = make_config(self.tmp, roots=("/home/user/research/model_bank",))
        self.run_cli("extract", cfg_path=path2)
        self.assertEqual(self.index(cfg2), {})

    def test_limit_change_reparses(self):
        self.session(CL, ROOT_DP, [cl_user("y" * 50)])
        self.run_cli("extract")
        text = self.cfg_path.read_text(encoding="utf-8").replace("user_text = 8000", "user_text = 10")
        self.cfg_path.write_text(text, encoding="utf-8")
        _, out = self.run_cli("extract")
        self.assertIn("re-used 0, parsed 1", out)
        self.assertIn("…[truncated 40 chars]", self.condensed(CL))

    def test_fingerprint_is_deterministic_and_secret_free(self):
        a = extract.extract_fingerprint(self.cfg)
        self.assertRegex(a, r"^[0-9a-f]{16}$")
        self.assertEqual(a, extract.extract_fingerprint(self.cfg))
        # The atlas home, work and knowledge folders are not part of it: a moved home keeps its cache.
        moved = make_config(self.tmp / "moved")[0] | {"sources": self.cfg["sources"]}
        self.assertEqual(extract.extract_fingerprint(moved), a)
        self.session(CL, ROOT_DP, [cl_user("x")])
        self.run_cli("extract")
        self.assertNotIn(json.dumps(str(self.tmp / "claude"))[1:-1], json.dumps(self.index()[CL]["fingerprint"]))

    def test_unchanged_review_survives_a_reparse_with_identical_output(self):
        self.session(CL, ROOT_DP, [cl_user("hello")])
        self.run_cli("extract")
        self.run_cli("mark-reviewed", "claude:5a1c")
        with mock.patch.object(extract, "PARSER_REVISION", extract.PARSER_REVISION + 1):
            _, out = self.run_cli("refresh", "--no-verify-cited")
        self.assertIn("1 reviewed, 0 new, 0 changed", out)


class EquivalenceTests(CacheCase):
    def build(self):
        self.session(CL, ROOT_DP, [cl_user("Use split B."), cl_user(t3_inline([OLD], NEW), ts=TS2)])
        self.session(CL2, OTHER_CWD, [cl_user(f"compare with {ROOT_DP}/runs/7")])

    def outputs(self):
        wp = work_paths(self.cfg)
        files = {}
        for d in (wp["sessions_dir"], wp["pathhits_dir"]):
            for p in sorted(d.iterdir()):
                files[p.name] = p.read_bytes()
        return self.index(), files

    def test_cold_warm_and_forced_runs_agree(self):
        self.build()
        self.run_cli("extract")
        cold = self.outputs()
        self.run_cli("extract")
        warm = self.outputs()
        self.run_cli("extract", "--force")
        forced = self.outputs()
        self.assertEqual(cold, warm)
        self.assertEqual(cold, forced)


class NulPaddingTests(CacheCase):
    """D52: an interrupted write can leave a zero-filled block in front of the next complete record."""

    def padded_session(self, padding_line):
        lines = [json.dumps(cl_user("before the padding", cwd=ROOT_DP)), padding_line]
        path = self.tmp / "claude" / "projects" / "proj" / f"{CL}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
        return path

    def test_complete_record_behind_nul_padding_is_recovered_and_refresh_reports(self):
        record = json.dumps(cl_user("RECORD_BEHIND_PADDING", cwd=ROOT_DP))
        self.padded_session("\x00" * 8192 + record)
        rc, out = self.run_cli("extract")
        self.assertEqual(rc, 0, out)
        self.assertIn("recovered after NUL padding", out)
        self.assertIn("RECORD_BEHIND_PADDING", self.condensed(CL))
        self.assertNotIn("stale", self.index()[CL])
        rc, out = self.run_cli("refresh", "--no-verify-cited")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("INCOMPLETE", out)

    def test_padding_without_a_complete_record_still_fails(self):
        for line in ("\x00" * 64, "\x00" * 64 + '{"type": "user", "mess'):
            with self.subTest(line=line[-12:]):
                self.padded_session(line)
                rc, out = self.run_cli("extract")
                self.assertEqual(rc, 1, out)
                self.assertIn("1 malformed record(s)", out)

    def test_nul_inside_a_record_is_not_stripped(self):
        record = json.dumps(cl_user("x", cwd=ROOT_DP))
        self.padded_session(record[:10] + "\x00" * 16 + record[10:])
        rc, out = self.run_cli("extract")
        self.assertEqual(rc, 1, out)
        self.assertIn("1 malformed record(s)", out)


class FailureRecoveryTests(CacheCase):
    def test_parser_error_keeps_the_last_good_outputs_and_reports_an_incomplete_refresh(self):
        raw = self.session(CL, ROOT_DP, [cl_user("first version")])
        self.run_cli("extract")
        good = self.condensed(CL)
        dump_jsonl(raw, [cl_user("second version", cwd=ROOT_DP)])
        with mock.patch("atlaslib.sources.claude.claude_condense", side_effect=RuntimeError("boom")):
            rc, out = self.run_cli("refresh", "--no-verify-cited")
        self.assertEqual(rc, 1)
        self.assertIn("INCOMPLETE", out)
        self.assertIn("boom", out)
        self.assertEqual(self.condensed(CL), good)  # last good artifact kept, not deleted
        rec = self.index()[CL]
        self.assertTrue(rec.get("stale"))
        self.assertNotIn("sha=", out.split("INCOMPLETE", 1)[1])  # no report a reviewer could mark from
        rc, out = self.run_cli("extract")  # parser fixed: recovers
        self.assertEqual(rc, 0)
        self.assertIn("second version", self.condensed(CL))
        self.assertNotIn("stale", self.index()[CL])

    def test_error_on_a_new_session_is_reported_and_extract_exits_nonzero(self):
        self.session(CL, ROOT_DP, [cl_user("x")])
        with mock.patch("atlaslib.sources.claude.claude_condense", side_effect=RuntimeError("bad")):
            rc, out = self.run_cli("extract")
        self.assertEqual(rc, 1)
        self.assertIn("errors 1", out)

    def test_interrupted_write_leaves_the_previous_file(self):
        self.session(CL, ROOT_DP, [cl_user("first")])
        self.run_cli("extract")
        before = self.index()[CL]
        real_replace = os.replace

        def failing(src, dst):
            if str(dst).endswith(".md"):
                raise OSError("disk full")
            return real_replace(src, dst)

        self.session(CL, ROOT_DP, [cl_user("second, longer")])
        with mock.patch("atlaslib.extract.os.replace", side_effect=failing):
            rc, _ = self.run_cli("extract")
        self.assertEqual(rc, 1)
        self.assertIn("first", self.condensed(CL))
        after = self.index()[CL]
        self.assertTrue(after.pop("stale"))
        self.assertIn("disk full", after.pop("error"))
        self.assertEqual(after, before)  # the last good record, unchanged apart from the flag
        self.assertEqual([p.name for p in work_paths(self.cfg)["sessions_dir"].glob(".*.tmp")], [])
        rc, _ = self.run_cli("extract")  # the write works again: recovered, flag gone
        self.assertEqual(rc, 0)
        self.assertIn("second, longer", self.condensed(CL))
        self.assertNotIn("stale", self.index()[CL])

    def test_a_stale_record_is_never_reused_as_fresh(self):
        self.session(CL, ROOT_DP, [cl_user("same text")])
        self.run_cli("extract")
        with mock.patch("atlaslib.sources.claude.claude_condense", side_effect=PermissionError("locked")):
            with mock.patch.object(extract, "PARSER_REVISION", extract.PARSER_REVISION + 1):
                rc, _ = self.run_cli("extract")
        self.assertEqual(rc, 1)
        self.assertTrue(self.index()[CL]["stale"])
        rc, out = self.run_cli("extract")  # transcript and settings unchanged since the failed run
        self.assertEqual(rc, 0)
        self.assertIn("re-used 0, parsed 1", out)
        self.assertNotIn("stale", self.index()[CL])

    def test_partial_transcript_line_and_corrupted_index(self):
        raw = self.session(CL, ROOT_DP, [cl_user("complete")])
        with open(raw, "a", encoding="utf-8") as fh:
            fh.write('{"type": "user", "message": {"content": "half')
        rc, _ = self.run_cli("extract")
        self.assertEqual(rc, 0)
        self.assertIn("complete", self.condensed(CL))
        wp = work_paths(self.cfg)
        wp["sessions_index"].write_text("{not json\n" + wp["sessions_index"].read_text(), encoding="utf-8")
        rc, out = self.run_cli("extract")
        self.assertEqual(rc, 0)
        self.assertIn("complete", self.condensed(CL))

    def test_sources_and_knowledge_stay_byte_identical(self):
        raw = self.session(CL, ROOT_DP, [cl_user("x")])
        kdir = self.cfg["project"]["knowledge_dir"]
        kdir.mkdir(parents=True)
        (kdir / "decisions.md").write_text("## A\n- **Current:** a\n", encoding="utf-8")
        (kdir / "handovers").mkdir()
        (kdir / "handovers" / "t-1.md").write_text("Status: waiting\n", encoding="utf-8")
        before = {p: p.read_bytes() for p in [raw, *kdir.rglob("*.md")]}
        self.run_cli("refresh", "--no-verify-cited")
        self.run_cli("extract", "--force")
        self.assertEqual({p: p.read_bytes() for p in before}, before)


class UpgradeRollbackTests(CacheCase):
    """P5.3 rehearsal: identical raw inputs, two homes, the new code upgrading an old-format cache."""

    def test_upgrade_from_old_cache_and_from_empty_cache_agree_and_rollback_copy_is_untouched(self):
        self.session(CL, ROOT_DP, [cl_user(t3_inline([OLD], NEW))])
        self.session(CL2, OTHER_CWD, [cl_user("nothing here"), cl_tool_result(f"{ROOT_DP}/x.csv")])
        self.run_cli("extract")
        self.run_cli("mark-reviewed", "claude:5a1c")
        wp = work_paths(self.cfg)
        # Old-release cache: rows and negative results without fingerprints.
        rows = [{k: v for k, v in r.items() if k not in ("fingerprint", "diagnostics")} for r in self.index().values()]
        dump_jsonl(wp["sessions_index"], rows)
        unsel = wp["work"] / "unselected.jsonl"
        dump_jsonl(unsel, [{k: v for k, v in r.items() if k != "fingerprint"} for r in read_jsonl(unsel)])
        baseline = self.tmp.parent / (self.tmp.name + "-baseline")
        shutil.copytree(self.tmp, baseline)
        self.addCleanup(shutil.rmtree, baseline, True)
        baseline_bytes = {p.relative_to(baseline): p.read_bytes() for p in baseline.rglob("*") if p.is_file()}
        _, upgraded = self.run_cli("extract")
        self.assertIn("re-used 0, parsed 1; unselected: cached 0, parsed 1", upgraded)
        warm = self.index()
        shutil.rmtree(wp["work"])
        self.run_cli("extract")
        self.assertEqual(self.index(), warm)
        self.run_cli("extract", "--force")
        self.assertEqual(self.index(), warm)
        # Rollback copy: untouched, and the old ledger still answers for it.
        self.assertEqual(
            {p.relative_to(baseline): p.read_bytes() for p in baseline.rglob("*") if p.is_file()}, baseline_bytes
        )


if __name__ == "__main__":
    unittest.main()


class ReviewCycleTests(CacheCase):
    """P5.2 with real refresh reports: stale reports, fresh reviews, identity across providers."""

    def report(self, name):
        rc, out = self.run_cli("refresh", "--no-verify-cited")
        self.assertEqual(rc, 0, out)
        path = self.tmp / name
        path.write_text(out, encoding="utf-8")
        return path

    def ledger(self):
        p = self.cfg["project"]["review_ledger"]
        return p.read_text(encoding="utf-8").splitlines() if p.exists() else []

    def test_old_report_keeps_changed_content_pending_and_a_fresh_review_clears_it(self):
        raw = self.session(CL, ROOT_DP, [cl_user("first")])
        self.session(CL2, OTHER_CWD, [cl_user("ignored"), cl_tool_result(f"{ROOT_DP}/x.csv")])
        old_report = self.report("r1.txt")
        dump_jsonl(raw, [cl_user("first", cwd=ROOT_DP), cl_user("second", ts=TS2, cwd=ROOT_DP)])
        self.run_cli("extract")
        rc, out = self.run_cli("mark-reviewed", "--report", str(old_report))
        self.assertEqual(rc, 0)
        self.assertIn("stays pending", out)
        _, out = self.run_cli("refresh", "--no-verify-cited")
        self.assertIn("Changed since review (condensed text differs): 1", out)
        new_report = self.report("r2.txt")
        self.run_cli("mark-reviewed", "--report", str(new_report))
        _, out = self.run_cli("refresh", "--no-verify-cited")
        self.assertIn("1 reviewed, 0 new, 0 changed", out)

    def test_invalid_selection_leaves_the_whole_ledger_unchanged(self):
        self.session(CL, ROOT_DP, [cl_user("a")])
        self.session("5a1c3e9b-ffff-4efc-a261-57553cba4e4e", ROOT_DP, [cl_user("b")])
        report = self.report("r.txt")
        self.run_cli("mark-reviewed", "claude:5a1c3e9b-ace1")
        before = self.ledger()
        for argv in (["5a1c3e9b"], ["--report", str(report), "claude:5a1c3e9b"], ["nosuchid"]):
            rc, _ = self.run_cli("mark-reviewed", *argv)
            self.assertEqual(rc, 2, argv)
            self.assertEqual(self.ledger(), before, argv)

    def test_same_prefix_across_providers_keeps_full_identity_and_no_duplicates(self):
        shared = "5a1c3e9b-ace1-7000-8000-000000000001"
        self.session(shared, ROOT_DP, [cl_user("claude side")])
        codex_dir = self.tmp / "codex" / "sessions" / "2026" / "10" / "10"
        dump_jsonl(
            codex_dir / f"rollout-2026-10-10T10-00-00-{shared}.jsonl",
            [
                {
                    "timestamp": "2026-10-10T10:00:00.000Z",
                    "type": "session_meta",
                    "payload": {"id": shared, "cwd": ROOT_DP, "cli_version": "0.161.0", "source": "cli"},
                },
                {
                    "timestamp": "2026-10-10T10:00:00.000Z",
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "user",
                        "content": [{"type": "input_text", "text": "codex"}],
                    },
                },
            ],
        )
        report = self.report("r.txt")
        self.assertIn("claude:5a1c3e9b", report.read_text(encoding="utf-8"))
        self.assertIn("codex:5a1c3e9b-ace1", report.read_text(encoding="utf-8"))
        self.run_cli("mark-reviewed", "--report", str(report))
        first = self.ledger()
        self.assertEqual(sorted(json.loads(x)["session"] for x in first), [f"claude:{shared}", f"codex:{shared}"])
        rc, out = self.run_cli("mark-reviewed", "--report", str(report))
        self.assertIn("2 already up to date", out)
        self.assertEqual(self.ledger(), first)


class PriorReleaseRollbackTests(CacheCase):
    """P5.3: the prior release (488ee3d) still answers control queries from the untouched baseline copy."""

    PRIOR = "488ee3d"

    def export_prior(self):
        repo = Path(__file__).resolve().parent.parent
        dest = self.tmp.parent / (self.tmp.name + "-prior")
        self.addCleanup(shutil.rmtree, dest, True)
        try:
            listing = subprocess.run(
                [
                    "git",
                    "-C",
                    str(repo),
                    "archive",
                    "--format=zip",
                    self.PRIOR,
                    "atlaslib",
                    "atlas.py",
                    "pyproject.toml",
                ],
                capture_output=True,
                timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.skipTest(f"git is not available to export the prior release: {exc}")
        if listing.returncode != 0:
            self.skipTest(f"prior release {self.PRIOR} is not in this checkout (shallow clone?)")
        with zipfile.ZipFile(io.BytesIO(listing.stdout)) as zf:
            zf.extractall(dest)
        return dest

    def run_prior(self, prior, cfg_path, *argv):
        proc = subprocess.run(
            [sys.executable, "-B", str(prior / "atlas.py"), "--config", str(cfg_path), *argv],
            capture_output=True,
            cwd=prior,
            timeout=120,
        )
        return proc.returncode, proc.stdout.decode("utf-8", "replace")

    def test_rollback_to_the_prior_release_on_the_baseline_copy(self):
        prior = self.export_prior()
        self.session(CL, ROOT_DP, [cl_user("Use split B with seed 937.")])
        kdir = self.cfg["project"]["knowledge_dir"]
        kdir.mkdir(parents=True)
        (kdir / "decisions.md").write_text("## Split\n- **Current:** split B. [file:a.toml]\n", encoding="utf-8")
        rc, _ = self.run_prior(prior, self.cfg_path, "extract")  # baseline built by the prior release
        self.assertEqual(rc, 0)
        self.run_prior(prior, self.cfg_path, "mark-reviewed", "claude:5a1c")
        baseline = self.tmp.parent / (self.tmp.name + "-baseline")
        shutil.copytree(self.tmp, baseline)
        self.addCleanup(shutil.rmtree, baseline, True)
        before = {p.relative_to(baseline): p.read_bytes() for p in baseline.rglob("*") if p.is_file()}
        rc, out = self.run_cli("refresh", "--no-verify-cited")  # upgrade the working home only
        self.assertEqual(rc, 0, out)
        self.assertIn("1 reviewed, 0 new, 0 changed", out)  # same condensed text: the review survives
        cfg_b = baseline / "config.toml"
        cfg_b.write_text(
            cfg_b.read_text(encoding="utf-8").replace(json.dumps(str(self.tmp))[1:-1], json.dumps(str(baseline))[1:-1]),
            encoding="utf-8",
        )
        rc, out = self.run_prior(prior, cfg_b, "find", "split")
        self.assertEqual(rc, 0)
        self.assertIn("decisions.md", out)
        self.assertIn("seed 937", out)
        after = {p.relative_to(baseline): p.read_bytes() for p in baseline.rglob("*") if p.is_file()}
        changed = {k for k in before if before[k] != after.get(k)} - {Path("config.toml")}
        self.assertEqual(changed, set())


class LineEndingReviewTests(CacheCase):
    def test_review_recorded_over_crlf_text_survives_the_lf_upgrade(self):
        """Before D37 Windows wrote condensed files with CRLF. The same text with LF is the same review."""
        import hashlib

        from atlaslib.review import load_ledger, pending_sessions, save_ledger

        self.session(CL, ROOT_DP, [cl_user("same text")])
        self.run_cli("extract")
        rec = self.index()[CL]
        data = (self.tmp / rec["condensed_path"]).read_bytes()
        self.assertNotIn(b"\r", data)
        crlf_sha = hashlib.sha256(data.replace(b"\n", b"\r\n")).hexdigest()[:12]
        ledger_path = self.cfg["project"]["review_ledger"]
        save_ledger(
            ledger_path, {f"claude:{CL}": {"session": f"claude:{CL}", "reviewed": "2026-01-01", "sha": crlf_sha}}
        )
        new, changed = pending_sessions([rec], load_ledger(ledger_path), self.tmp)
        self.assertEqual((new, changed), ([], []))
        (self.tmp / rec["condensed_path"]).write_bytes(data + b"more\n")  # a real change is still a change
        new, changed = pending_sessions([rec], load_ledger(ledger_path), self.tmp)
        self.assertEqual(len(changed), 1)

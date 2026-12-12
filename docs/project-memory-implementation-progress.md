# Project memory implementation progress

Living handover for the [implementation plan](project-memory-implementation-plan.md). A different model or
provider should be able to resume from this page without the original chat. Update it after every milestone.

## Status

| Phase | State | Notes |
|---|---|---|
| P0 baseline | done | R1–R4 reproduced; legacy CLI output frozen in `tests/golden/legacy_cli.txt` |
| P1 working memory | pending | |
| P2 `find --current` | pending | |
| P3 T3 replay ingestion | pending | |
| P4 cross-platform paths | pending | |
| P5 cache and recovery | pending | |
| P6 offline evaluation | pending | |
| P7 optional extensions | not started by design | assessment only |

**Next safe action:** start P1.

## Environment

- Branch `research/long-term-memory-baseline`, base `488ee3d`. Pre-existing user edits preserved and never staged
  by this work: `docs/README.md`, `docs/memory-validation-phase4.md` (modified), `docs/project-memory-findings.md`,
  `docs/project-memory-implementation-plan.md` (untracked).
- The Phase 4 pipeline that the earlier memory note said must not be disturbed had finished
  (`work/phase4/logs/steps.log`: "pilots complete", 2026-12-11 17:35), so `atlaslib/` could be changed.
- Native Windows 11: Python 3.12.9 (miniconda). Ubuntu WSL 2: Python 3.14.4. Ruff pinned at 0.17.4 (installed in a
  scratch venv; the global ruff on PATH is 0.15.17 and must not be used for the checks).

## P0 — baseline

Commands (repository root):

```sh
python -B -m unittest discover -s tests -v          # Windows
wsl -e bash -lc "cd <repo> && python3 -B -m unittest discover -s tests -v"
ruff check . ; ruff format --check . ; git diff --check
python -B <scratch>/probe.py                         # the plan's copyable probe, verbatim
```

| Check | Windows 3.12.9 | WSL 3.14.4 |
|---|---|---|
| unittest | 237 run, 61 failures (incl. subtests), 1 error | 237 run, OK |
| ruff check | pass | — |
| ruff format --check | 1 file: the untracked plan's embedded Python block (pre-existing) | — |
| git diff --check | clean | — |

Windows failures by cause:

| Cause | Tests | Classification |
|---|---|---|
| `clean_path` runs host `os.path.normpath`, turning POSIX transcript paths into `\mnt\...` | 55 records across PathHarvest, Codex/Claude condense and Copilot tests | genuine defect (P4a) |
| Tests set `HOME` only; Windows `expanduser` reads `USERPROFILE` | `test_tilde_is_expanded`, `test_installed_package_falls_back_to_dot_dir`, `test_init_writes_loadable_template` | test assumption (P4) |
| Demo writes Windows paths into TOML basic strings (`\U` escape) and builds the Claude project folder from a drive path | `test_demo_runs_end_to_end` | genuine defect in the demo (P4) |
| `os.symlink` needs a privilege (WinError 1314) | `test_existing_destination_symlink_cannot_escape_mirror` (error) | missing privilege (P4: skip only on 1314, add mocked guard) |

Probe (identical on both hosts unless noted):

| ID | Observed before any change |
|---|---|
| R1 | `find_knowledge` and `rank_knowledge` both show only the three superseded rows A, C, D; current B hidden |
| R2 | Claude human origin: 1 user message, `OLD_ASSERTION` kept, `NEW_CORRECTION` lost. Claude no origin: record skipped entirely. Codex: 1 user, old kept, correction lost |
| R3 | `under("C:\lab\run\metrics.csv", ["C:\lab"])` is False; harvest yields only `C:\lab` |
| R4 | Windows: `OSError [WinError 10093]` from `select` on a pipe. WSL: `exists`, `missing` |

Additional observation: condensed files and other generated text are written with host newlines, so the same
synthetic session hashes differently on Windows (CRLF) and WSL (LF). Since native-Windows `paths`/`refresh` crashed
on R4, no working Windows atlas can depend on CRLF output. Handled in P4.

Legacy control: `tests/test_legacy_snapshots.py` compares default `find`, `--ranked`, `--per-session 2`,
`--limit 1`, a no-match query, a ranked absent-word warning and a twice-run `mark-reviewed` with
`tests/golden/legacy_cli.txt`, written on WSL before any production change. Passes on both hosts. Only the temp root
and the host separator in relative file labels are normalised.

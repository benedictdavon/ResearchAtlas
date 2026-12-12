# Project memory implementation progress

Living handover for the [implementation plan](project-memory-implementation-plan.md). A different model or
provider should be able to resume from this page without the original chat. Update it after every milestone.

## Status

| Phase | State | Notes |
|---|---|---|
| P0 baseline | done | R1–R4 reproduced; legacy CLI output frozen in `tests/golden/legacy_cli.txt` |
| P1 working memory | done | convention, templates, demo example, `researchatlas state` (D33) |
| P2 `find --current` | done | opt-in, labelled lines only; legacy output byte-identical (D34) |
| P3 T3 replay ingestion | pending | |
| P4 cross-platform paths | pending | |
| P5 cache and recovery | pending | |
| P6 offline evaluation | pending | |
| P7 optional extensions | not started by design | assessment only |

**Next safe action:** start P3.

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

## P1 — working memory (D33)

Files: `docs/working-memory.md` (ownership, update timing, evidence, staleness, conflicts, parallel workers, resume,
archive, agent-instruction example), `docs/templates/working-memory/` (INDEX, CURRENT_STATE, decisions,
architecture, failures, experiments, open_questions, handovers/task-id), `examples/demo/knowledge/`
(CURRENT_STATE.md, handovers/exp014-cnn-site.md, open_questions.md, decisions.md in heading-per-decision form),
`atlaslib/state.py` + `state` subcommand, prompts (initial-build, incremental-update), getting-started pointer
example, cli.md, knowledge-format.md, D33, roadmap, changelog. Demo now copies `handovers/` and runs `state`.

Decision: a small read-only `state` checker instead of documentation only, because the plan's P1 acceptance rows
("stale or wrong worktree cannot silently replace the state", "interrupted job results in a status check", "false
completion stays unverified") need a mechanical signal; prose alone gives none. It writes nothing and builds handover
paths only from ids matching `[a-z0-9][a-z0-9-]{0,39}`.

Tests: `tests/test_working_memory.py` (20): cold start from the example, index links and budget, template fields,
task-id rule, two workers at revision 12 (stale-read flagged, both tasks survive), idempotent re-merge, wrong
project (flagged, byte-identical tree), missing/orphan handovers, last observation of a job, false completion,
cancelled-but-active, closed-but-open, bad id with `../`, duplicate, bad status, owner mismatch, missing fields,
fences, over-budget, `--check` exit code, handovers outside `find` and cited paths.

Results: Windows 258 run, failure set identical to baseline (61 F, 1 E); WSL 258 OK; ruff check clean; format clean
except the pre-existing plan doc.

Limit: the merge in the two-worker test is the documented procedure applied by a test helper; whether an agent
follows it is a P6 question.

## P2 — `find --current` (D34)

Files: `atlaslib/find.py` (new block after the ranked code: `classify_status`, `labelled_lines`, `find_current`,
`cmd_find_current`; legacy and ranked functions untouched), `atlaslib/cli.py` (`--current`), docs/cli.md,
docs/knowledge-format.md (Status labels), D34, changelog, demo step `find --current evaluation split`.

Tests: `tests/test_find_current.py` (14) covering every row of the plan's P2 table: exact beats three high-overlap
superseded rows; R1 verbatim gives a partial warning, the B line, `unverified: no citation` and "does not contain:
benchmark"; conflict lists both lines; unlabelled prose, fenced labels, proposed/rejected/uncertain never answer;
retired identifier is never attributed to the replacement; project isolation across two configs; sessions, paths
and handovers are not read; long lines, `--limit 1`, omitted counts, invalid combinations (exit 2), repeated
calls identical and nothing written; empty knowledge dir; same decision in two files; wrapped bullet keeps its
citation. Legacy control: `tests/test_legacy_snapshots.py` unchanged and passing.

Observed while testing: on native Windows, piping or redirecting CLI output crashes on `✓` (stdout cp1252). Listed
for P4.

Results: Windows 272 run, failure set identical to baseline; WSL 272 OK; ruff clean except the pre-existing plan doc.

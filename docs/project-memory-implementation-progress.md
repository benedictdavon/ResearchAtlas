# Project memory implementation progress

Living handover for the [implementation plan](project-memory-implementation-plan.md). A different model or
provider should be able to resume from this page without the original chat. Update it after every milestone.

## Status

| Phase | State | Notes |
|---|---|---|
| P0 baseline | done | R1–R4 reproduced; legacy CLI output frozen in `tests/golden/legacy_cli.txt` |
| P1 working memory | done | convention, templates, demo example, `researchatlas state` (D33) |
| P2 `find --current` | done | opt-in, labelled lines only; legacy output byte-identical (D34) |
| P3 T3 replay ingestion | done | classifier + Claude/Codex wiring + diagnostics (D35); cache fingerprint shipped with it (D36) |
| P4 cross-platform paths | done | path_text + Windows probe transport (D37); Windows baseline 61F/1E -> 0 |
| P5 cache and recovery | done | fingerprint, keep-last-good, INCOMPLETE refresh, CRLF review compat, prior-release rollback (D36) |
| P6 offline evaluation | done | 12 scenarios x 6 arms, dev + held-out, both hosts; report docs/project-memory-evaluation.md |
| P7 optional extensions | assessed, none built | evidence table in the evaluation report; triggers in roadmap.md |

| Final review | done | 2 linear-time regex fixes + adversarial tests; see Final review below |

**Next safe action:** human review of the branch, then the authorized live trial in [the evaluation report](project-memory-evaluation.md#live-trial-prepared-pending-authorization). Nothing is pushed.

## Environment

- Branch `research/long-term-memory-baseline`, base `488ee3d`. Pre-existing user edits preserved and never staged
  by this work: `docs/README.md`, `docs/memory-validation-phase4.md` (modified), `docs/project-memory-findings.md`,
  `docs/project-memory-implementation-plan.md` (untracked).
- The Phase 4 pipeline that the earlier memory note said must not be disturbed had finished
  (`work/phase4/logs/steps.log`: "pilots complete", 2026-12-11 17:35), so `atlaslib/` could be changed.
- Native Windows 11: Python 3.12.9 (miniconda). Ubuntu WSL 2: Python 3.14.4. Ruff pinned at 0.17.4 (installed in a
  scratch venv; the global ruff on PATH is 0.15.17 and must not be used for the checks).
- Python 3.11.4 (`py -3.11`) is also installed on Windows and is used to check the minimum supported version.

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

## P3 — T3 handoff replay (D35) and the parser cache transition (D36)

Formats verified against the pinned T3 source (fetched read-only from raw.githubusercontent.com at 4a68c84103da):
`withInlineContext` = `context + "

User message:
" + userText`; `selectHistory` notice
`Selected N intact item(s); omitted M item(s).[ Omitted item IDs ...] Historical material is context, ...`;
`renderHistoricalMessage` header `[Historical <role>; <kind>; thread=…; run=…; item=…; provider-thread=…;
status=…(; run-status=…)]`; strategies `delta_since_target_last_seen`, `fork_delta_summary` (shown as
`merge_back / fork_delta_summary`), `full_thread_summary`, `checkpoint_summary`, `manual_context`; compact coverage
form; Codex `injectHistory` sends `historyResponseItems` via `thread/inject_items` (context item + one item per
message). The plan's paraphrase matched the source; the compact form, `oldContext` summary text and the omitted-ID
list were added to the fixtures from the source.

Files: `atlaslib/sources/handoff.py` (new, pure), `atlaslib/sources/claude.py` (`claude_handoff`, title rule),
`atlaslib/sources/codex.py` (`codex_replay`, inline split before `codex_user_part`), `atlaslib/core.py`
(`new_state` counters, `heading(scan=False)`), `atlaslib/extract.py` (index `diagnostics`, `PARSER_REVISION`,
`extract_fingerprint`, `fresh(..., fingerprint)`), `atlaslib/refresh.py` (Transcript diagnostics section on every
run), transcript-formats.md, refresh-guide.md, architecture.md, D35, D36, changelog.

Tests: `tests/test_handoff.py` (30): pinned and plan fixtures, LF/CRLF, every coverage form incl. compact, delta,
fork, old summary, two handoffs, zero items, omitted IDs; nine ambiguous shapes (empty/blank suffix, nested
delimiter, unknown strategy, truncated envelope, count mismatch, nested header, no coverage, garbage after notice);
ordinary look-alikes; Claude human/no-origin/meta/tool-result/other-origin/subagent; budgets 7,999/8,000/8,001 with
multi-byte text; replay supplies no path hits or mention; Codex inline, native injection + real correction, sequence
end on unrelated message, stray history item, IDE context inside the suffix, spawned subagent; whole extractions:
replay-only mention does not select (cold and warm), fresh mention does, title from the correction instead of
ai-title, replay-only session has null condensed path and a diagnostic shown on every refresh even after review,
diagnostics not searchable, a new correction makes a reviewed session pending, repeated handover adds no
confirmation, another project's config never sees it, ordinary session bytes unchanged under `--force`.
`tests/test_cache.py` ParserRevision/Equivalence/UpgradeRollback (10) cover D36 (committed with P5).

Exit gate: extraction, refresh and review cycle demonstrated in `ExtractionTests`; historical-only project stays
absent after warm re-extraction. Results: WSL 317 run, only the 3 not-yet-implemented P5 recovery tests fail;
Windows adds the 2 new handoff tests that hit the known P4 `normpath` defect.

Limits: provider log shapes come from source and synthetic fixtures; whether Codex writes injected items as
`response_item` messages is unverified. No general T3 transcript support is claimed.

## P4 — paths by flavor, bounded verification on Windows (D37)

Files: `atlaslib/path_text.py` (new, pure: flavor, display, key, component membership, best root, timeout bucket,
`file:` URI decoding), `atlaslib/core.py` (`path_regex` returns the legacy regex for POSIX-only roots, a
`PathPattern` for Windows/UNC roots, a never-matching regex for none; flavor-aware `clean_path`; `under` by keys; LF
writers), `atlaslib/paths.py` (`_paths_aggregate` by key with earliest spelling, `_path_root`/`_path_mount` via
path_text, foreign flavor `unreachable` without a probe, probe identity check, Windows reader-thread transport,
start/encode failures handled), `atlaslib/refresh.py` (quoted and Windows cited spans, key-based new paths),
`atlaslib/sources/copilot.py` (`_folder_path`, `uri_path`), `atlaslib/copilot_import.py`, `atlaslib/extract.py`
(Windows-safe mention prefilter, POSIX `condensed_path`, LF), `atlaslib/review.py` (LF ledger), `atlaslib/cli.py`
(UTF-8 output), `atlaslib/find.py`/`refresh.py`/`state.py`/`paths.py` (listings sorted by name string),
`examples/demo/run_demo.py` (TOML forward slashes, Claude folder naming), CI Windows 3.12 job (bash step),
configuration.md, transcript-formats.md, cli.md, README, background.md, D37, changelog.

Test-assumption fixes (no assertion weakened): `test_config` sets `USERPROFILE` as well as `HOME` and expects
`expanduser`'s exact string; the symlink test skips only on WinError 1314 via `symlink_or_skip`, and a new mocked
guard test covers the escape check on every host.

Tests: `tests/test_path_text.py` (34) — every row of the plan's P4a table, R3, R4, foreign flavor, hung probe
killed and reaped with the next probe working, helper EOF/ValueError/OSError, failure to start, reply for the wrong
path, per-bucket timeout cutoff, newline/unencodable paths, UTF-8 redirected output in a subprocess, Windows
transcript extraction (JSON-escaped mention selects, replay mention does not, Windows cwd selects).

Measured (median of 5): Windows 11 / Python 3.12.9: 100 existing 0.065 s, 100 missing 0.061 s. WSL / 3.14.4:
0.024 s and 0.024 s. Package install + `init`/`find`/`state` smoke with an isolated home passed on Windows.

Probe after P4 (both hosts): R1 legacy unchanged (control); R2 correction kept, no replay; R3 `True`,
`{'C:/lab/run/metrics.csv': 1}`; R4 `['exists', 'missing']`.

Results: Windows 352 run — only the 3 not-yet-built P5 recovery tests fail, 1 skip (WinError 1314, explained);
WSL 352 run — the same 3 fail. Baseline was Windows 61 F + 1 E.

Not claimed: the `Operating System` classifier in pyproject.toml still says POSIX until the CI Windows job has run
(it cannot run without a push, which is out of scope).

## P5 — cache correctness, recovery, upgrade and rollback (D36)

The fingerprint itself shipped with P3. This milestone adds recovery and rehearsals.

Files: `atlaslib/extract.py` (errors keep the last good record and files flagged `stale` + `error`; a stale record
is never fresh; exit 1 on any failed transcript), `atlaslib/refresh.py` (`INCOMPLETE refresh` with no session
lines), `atlaslib/review.py` (`crlf_digest`: a review over CRLF text still covers the same LF text), cli.md,
architecture.md (one writer per home), refresh-guide.md (upgrade/rollback, INCOMPLETE symptom), D36, changelog.

Tests: `tests/test_cache.py` (21): parser upgrade re-parses an unchanged transcript (R2-damaged cache replaced
without `--force`), revision bump alone, unchanged second run reuses everything incl. the negative cache, config
change selects an old negative result and drops an old mention match, limit change, deterministic secret-free
fingerprint independent of the home location, unchanged review survives a re-parse; cold = warm = forced outputs;
parser exception keeps last good output, INCOMPLETE report, recovery; new-session error exits 1; interrupted write
keeps the previous file and record (flagged), cleans temps, recovers; stale record never reused; partial transcript
line and corrupted index line; sources, topic pages and handovers byte-identical; old-format cache and empty cache
upgrade identically, rollback copy untouched; real report cycle (stale report keeps changed content pending, fresh
review clears it), invalid selections leave the ledger unchanged, same 8-char prefix across Claude and Codex keeps
full identity without duplicates; the prior release (git archive 488ee3d) answers `find` from the untouched
baseline copy; CRLF-era review survives the LF upgrade.

Defect found by the rollback rehearsal: on Windows the prior release wrote CRLF condensed files, so after the D37
LF change every reviewed session reappeared as "changed" (−1 byte per line). Fixed with `crlf_digest`; a real text
change is still a change (tested).

Results: Windows 358 run, OK, 1 skip (WinError 1314). WSL 358 run, OK. Ruff check clean; format clean except the
pre-existing plan doc.

Limits: no lock against concurrent writers (documented single-writer rule); the rollback test skips with a reason
when the prior commit is absent (shallow clone).

## P6 — offline evaluation

Files: `evaluation/project_memory/` (`scenarios.py` 12 generators, `harness.py` world/arms/scorer, `__main__.py`,
`perf.py` extraction benchmark, `test_project_memory.py` 11 checks, `PROTOCOL.md`), report
`docs/project-memory-evaluation.md`. Freeze: `95dd381` (+ wording `23b315e`) before any held-out case was run.

Commands (results in gitignored `work/project-memory/`):

```sh
python -B -m unittest evaluation.project_memory.test_project_memory            # 11 OK on both hosts
python -B -m evaluation.project_memory --split {dev,holdout} --reader {snippets,open-section} --out work/project-memory/<host>-<split>-<reader>.json
python -B -m evaluation.project_memory.perf --sessions 200 --repeat 3 --out work/project-memory/<host>-perf.json
```

Held-out passes (WSL, snippets / open-section): A 2/2, B 3/5, C 5/7, D1 6/7, D2 9/11, D 11/12. Windows: B 4/6,
C 6/8, D1 7/8 (prior release skips the sibling session in scenario 11 because its byte prefilter never matches a
JSON-escaped Windows root), others equal. Dev and held-out pass patterns are identical on both hosts.

Decisions (pre-registered rules): keep C over B (+2); `find --current` does not meet +2 (D1 vs C: +1 / +0), so it is
labelled experimental in cli.md, the CLI help, D34 and every agent-instruction example; keep D2's fixes.

Dev-phase harness fixes (all before the freeze, listed in PROTOCOL.md): scenario 01 current thread, scenario 04
label and query, the open-section reader policy, scenario 08 query, scenario 09 split variation. Found by reading
dev contexts and by the harness's own split-separation and query-leakage tests.

Measurement caveat found and handled: the four-arm harness runs the prior release from a /tmp export and the current
code from the checkout, which on WSL (/mnt/c) inflates the current code's start-up; `perf.py` runs both from one
temp folder. Equal-footing result: 1–12% slower extraction, 8–9% less condensed text.

## Final review

Own review (skeptical-maintainer pass), with each finding reproduced before fixing:

| Finding | Evidence | Fix | Test |
|---|---|---|---|
| Quoted Windows-path regex backtracked exponentially on a long run of backslashes without a closing quote (deeply escaped tool output could hang `extract`) | 1.8 ms at 20 backslashes, 12 ms at 24, test with 5,000 killed by a 120 s timeout | separators are one maximal `[\/]+` run and every repetition needs a name character, so the split is unique | `BacktrackingTests` (5,000-character runs < 1 s, separator runs still parse) |
| `state` field regex `(.*?)\s*$` quadratic on long lines | 0.14 s / 0.61 s / 2.47 s for 5k / 10k / 20k spaces | match `(.*)$`, strip in the caller | `test_long_lines_parse_in_linear_time` |
| §7 cases not yet explicit: 100,000-character handover, hostile instructions in replayed history, pathological near-miss envelopes | — | none needed | `AdversarialHandoffTests` |

Checked without finding a defect: POSIX-only harvesting uses the unchanged legacy regex (legacy snapshot and all
PathHarvest tests pass); committed diff holds only synthetic paths and no generated folders.

Known limitations recorded rather than fixed: `find` prints the matching line of an unverified T3 lead without its
section label (the group header still says "leads, not verified"); Codex thread names from `session_index.jsonl`
are not part of the cache key (pre-existing); `PARSER_REVISION` must be bumped by hand; Claude text blocks inside
list content are still unread (pre-existing).

Independent review: a separate reviewer agent was launched on the full diff but failed with an API timeout before
reporting, so no independent findings exist. The remaining areas were reviewed by hand: the path probe is killed and
replaced after any timeout, EOF, bad line or answer for another path (late answers cannot be misattributed), and
paths with newlines or unencodable characters are never sent to it.

Final checks after the fixes (2026-12-12): Windows 3.12.9 364 tests OK (1 skip, WinError 1314), Windows 3.11.4 364
OK (1 skip), WSL 3.14.4 364 OK; evaluation self-tests 11 OK on all three; `ruff check` clean; `ruff format --check`
clean except the user's untracked plan document.

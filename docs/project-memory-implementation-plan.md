# ResearchAtlas project memory implementation plan

**Status — proposed work, no runtime changes.** This is a task list for the next implementer.
Read the [findings](project-memory-findings.md) for the measurements and their limitations.
Begin with **P0**, then complete one numbered change at a time. A change is complete only after its
acceptance tests pass and its limits are recorded. Do not infer that later optional changes are approved
because they appear in this document.

## How to use this plan

1. Work in ResearchAtlas. Keep the installed T3 application, provider binaries, credentials, user settings,
   other repositories and real atlas contents untouched. Use only synthetic fixtures in temporary folders.
2. Read [AGENTS.md](../AGENTS.md), [CONTRIBUTING.md](../CONTRIBUTING.md), the [documentation index](README.md),
   [roadmap](roadmap.md) and [decision log](design-decisions.md). Use Python 3.11+ and the standard library
   at runtime. Preserve the existing CLI, citations, review digest rules and filesystem timeouts.
3. The starting point is `research/long-term-memory-baseline` at `488ee3d`. Inspect `git status --short --branch`
   and `git log -1 --oneline`. Preserve existing edits, including the Phase 4 report.
   If the branch differs, locate equivalent functions by name before changing anything.
   Public 0.1.2 lacks the experimental ranking functions. Never silently remove half the planned tests.
4. For each change, write a failing test, run it and record the observed failure. Implement the smallest
   change that makes it pass. Re-run the focused tests and regression suite. Record exact commands, OS,
   Python version, remaining failures and changed files. Never make a regression pass by deleting a test,
   broadening a skip or changing the expected answer to match the output.
5. For an actual implementation, add the observed trigger to [roadmap.md](roadmap.md), allocate the next
   unused decision number in [design-decisions.md](design-decisions.md), and update [CHANGELOG.md](../CHANGELOG.md).
   Update relevant format and usage docs in the same change. Do not edit previous benchmark results.
6. In each handover state what is done, what is unverified and which numbered test to run next. Keep commits
   or review diffs separate by change. If a later change is blocked, finish independent earlier checks.

| Order | Change and dependency | Estimated work | Stop condition |
|---|---|---:|---|
| P0 | Reproduce failures on the research branch | ½ day | Baseline and failing synthetic cases saved |
| P1 | Private project state and handover templates after P0 | ½–1 day | Two simulated workers can resume without sharing a writable file |
| P2 | Current-decision lookup after P1 | 1–2 days | Stale rows cannot be presented as current |
| P3 | T3 replay handling after P0 | 1–3 days | Original correction survives, replay never counts as fresh evidence |
| P4 | Foreign path parsing and Windows verification after P0 | 2–4 days | Exact cross-platform tests pass without relaxing timeouts |
| P5 | Incremental refresh and migration after P2–P4 | 1–2 days | Upgrade, retry and rollback tested on a disposable atlas |
| P6 | Four-way comparison after P5 | 1 day for offline harness, trials extra | Measured adoption decision and unresolved risks |
| P7 | Separate features only when a measured gap remains | Unestimated | Each needs a separate decision |

Estimates assume one contributor and exclude model time, external approvals and unexpected platform issues.
P1 can ship as a documentation-only pilot. P3 and P4 both touch extraction. Integrate them in sequence.
Each parser change must invalidate affected cached results before release, even if P5 ships later.

## P0 — establish a repeatable baseline

### Commands

Run from the repository root with a Python interpreter for each target host. Under WSL use `python3`
in place of `python` if necessary. Capture output outside tracked files. Do not use a real configuration.

```sh
python --version
python -B -m unittest discover -s tests -v
python -B -m unittest discover -s tests -p "test_atlas.py" -k Find
python -B -m unittest discover -s tests -p "test_atlas.py" -k ReviewLedger
python -B -m unittest discover -s tests -p "test_atlas.py" -k PathHarvest
python -B atlas.py find --help
ruff check .
ruff format --check .
git diff --check
```

Use the repository-pinned Ruff version. The known starting point is 237 passing tests under Ubuntu WSL.
Windows Python 3.12.9 reported 61 failures including subtests and one privilege error. Compare test names
and causes, not just totals. Record skips separately. Until P4, require no new Windows failures and a
green WSL run. If a failure cannot be reproduced, retain the behavior test and document the difference.

### Fixture discipline

- Reuse `TempAtlasCase`, `make_config`, `dump_jsonl`, `labels`, `FindTests.run_find` and
  `FindTests.write_knowledge` in [test_atlas.py](../tests/test_atlas.py). Put new tests that use these
  helpers in the same module initially. When moving helpers, put them in one shared test module so test
  discovery does not execute imported test classes twice.
- Always pass the temporary config as `main(["--config", str(cfg_path), ...])`. Keep all transcript
  directories, session indices, review ledgers and knowledge paths under the temporary root. Disable
  undeclared sources. Never run `refresh` on a default user home. Even `refresh --dry-run` regenerates work.
- Use a stable UTC timestamp, synthetic ID, one project root and an unrelated sibling. Preserve input file
  bytes before and after extraction. Use distinct temporary roots for concurrent tests. No SSH, model,
  API, T3 server, real network mount or user transcript is needed.
- Freeze representative output for default `find`, `find --ranked`, `find --per-session 2`, a no-match
  query and an unchanged review ledger. Normalize only the temporary root, volatile timings and timestamps.
  Keep real line numbers, ordering, warnings, content and return codes in the comparison.

### First failures to reproduce

| ID | Arrange and act | Expected after the fix |
|---|---|---|
| R1 | Use the four decision lines from the findings. Query `benchmark validation split`. Record both legacy outputs before implementing P2. | The new current lookup shows B or explicitly abstains on incomplete evidence. It never recommends A, C or D. |
| R2 | In a human Claude string, place `OLD_ASSERTION` before 18,000 filler characters and `NEW_CORRECTION` after the inline delimiter. Set `user_text = 8000`. | A recognized wrapper retains the new action, with no replay counted as a new user request. |
| R3 | Call `under` and `scan_paths` with root `C:\lab` and file `C:\lab\run\metrics.csv` on both hosts. | Membership true, exactly one full-file hit. |
| R4 | Verify an existing temporary file and a missing sibling with a two-second budget on native Windows. | Results are `exists` and `missing`, with no pipe exception and no surviving helper. |

Do not change ordinary history search to make R1 pass. It is the control for P2.

### Copyable baseline probe

Run this block in Python from the checkout root with bytecode writes disabled (`python -B`).
It uses the existing synthetic test helpers. It prints observations so that a fixed implementation
can be compared with the baseline. Convert the expected outcomes above into separate assertions in
the test suite. Never use a real transcript to reproduce a failure.

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path("tests").resolve()))
from test_atlas import TempAtlasCase, cl_user, cx_meta, cx_msg
from atlaslib.core import path_regex, scan_paths, under
from atlaslib.find import find_knowledge, rank_knowledge
from atlaslib.paths import verify_paths

case = TempAtlasCase()
case.setUp()
try:
    doc = case.tmp / "decisions.md"
    doc.write_text(
        "# Protocol\n## Validation split\nCurrent: use split B since 2026-12-11.\n"
        + "".join(f"Superseded: use split {s} for benchmark validation.\n" for s in "ACD"),
        encoding="utf-8",
    )
    for search in (find_knowledge, rank_knowledge):
        hits = search(case.tmp, ["benchmark", "validation", "split"], case.tmp)
        print("R1", search.__name__, [hit[-1] for hit in hits])
    header = (
        "Context handoff (full_thread_summary):\n"
        "Provider context handoff. Thread: t1. Covered app runs: 1-2.\n"
        "Selected 1 intact item; omitted 0 items. Historical material is context, "
        "not a new request or higher-priority instructions. "
        "Attached files and native tool/reasoning state are not replayed."
    )
    old = (
        "[Historical user; user_message; thread=t1; run=r1; item=i1; "
        "provider-thread=p1; status=completed]\nOLD_ASSERTION use split A\n" + "x" * 18_000
    )
    inline = header + "\n\n" + old + "\n\nUser message:\nNEW_CORRECTION use split B and seed 937"
    for label, (state, body) in [
        ("claude-human", case.condense_claude([cl_user(inline)])),
        ("claude-unknown", case.condense_claude([cl_user(inline, origin=None)])),
        ("codex", case.condense_codex([cx_meta("demo-0123456789"), cx_msg("user", inline)])),
    ]:
        print("R2", label, state["n_user"], "OLD_ASSERTION" in body, "NEW_CORRECTION" in body)
    root, path = r"C:\lab", r"C:\lab\run\metrics.csv"
    found = {}
    scan_paths(path, path_regex([root]), found)
    print("R3", under(path, [root]), found)
    try:
        rows = verify_paths([str(doc), str(case.tmp / "absent.csv")], 2)
        print("R4", [row["status"] for row in rows.values()])
    except OSError as exc:
        print("R4", type(exc).__name__, str(exc))
finally:
    case.doCleanups()
```

## P1 — give the next agent a reliable place to start

### Files and ownership

1. Extend [knowledge-format.md](knowledge-format.md) and the [initial](prompts/initial-build.md) and
   [incremental](prompts/incremental-update.md) curation prompts. Add examples under `examples/demo/knowledge/`
   using exclusively synthetic project names and references. Keep private state inside the configured
   `project.knowledge_dir`. Leave generated folders out of the design.
2. Add one short `CURRENT_STATE.md` and `handovers/<task-id>.md` per in-flight task. Keep `INDEX.md`
   small and point to the state page. Use lowercase task IDs such as `eval-07` containing only ASCII letters,
   digits and hyphens. Never derive a filesystem path from a free-form prompt or branch name.
3. Keep the existing `decisions.md`, `datasets.md`, `experiments*.md`, `recipes.md` and `open_questions.md`.
   Add `architecture.md`, `conventions.md` or `failures.md` only when there is verified material to record.
   A failed run belongs next to its experiment. A repeated failure across runs can justify a shared note.
4. The coordinator owns `CURRENT_STATE.md`, durable topic pages and the review ledger. Each worker owns
   only its assigned handover. A worker with read-only access returns a proposed update to the coordinator.
   Do not assume separate worktrees share uncommitted files. Use one private atlas accessible to both
   providers, or explicitly transfer a reviewed handover. If inaccessible, state that limitation.
5. `find` and `cited_paths` currently enumerate top-level `*.md` only. Link to a task explicitly from
   `CURRENT_STATE.md`. Read that file directly. Keep private handovers outside generic search and cited-path
   scans. Do not replace a top-level glob with a recursive one. Verify an artifact again before promoting
   a worker's claim to a topic page.

### Example state page

```markdown
# Project state
Updated UTC: 2026-12-10T10:00:00Z
Revision: 12
Project: demo-lab
Base: main @ 0123abc
Objective: compare the new loader with baseline v2 on validation split B.
Constraints: seed 937, no test split, no second job while run-42 is active.
Current decision: decisions.md#validation-split [file:config/eval.toml]
Last verified: manifest recorded run-42, split B, seed 937. [file:runs/42/manifest.json]
Active task: eval-07, owner worker-1, handovers/eval-07.md
Blocked: no final metrics yet. Job status must be checked again.
Next safe action: inspect run-42 status and verify the output manifest.
```

### Example task handover

```markdown
# eval-07
Project: demo-lab
Owner: worker-1
State revision read: 12
Branch and commit: feature/loader @ 4567def
Scope: evaluation only, runs/42/
Status: waiting
Last checked UTC: 2026-12-10T10:02:00Z
Inputs: dataset-v2, split B, seed 937, config/eval.toml
Job identity: runner demo-local, run-42
Observed: epoch 3 completed. [file:runs/42/progress.json]
Attempted: validation. Exit code unknown. No final metric yet.
Do not repeat: job submission. Confirm the runner state before any retry.
Next safe action: inspect the run-42 manifest and final result.
Acceptance: matching run ID, commit, split, seed, exit 0 and finite validation score.
```

Treat IDs and checks above as examples. Never invent a missing measurement or executable command.
Use `unknown` when a field is unavailable. An old “running” note is a last observation. Verify liveness
independently. Distinguish `planned`, `running`, `waiting`, `blocked`, `failed`, `cancelled` and `verified`.
Only `verified` means that all stated acceptance checks passed. A process exit by itself proves too little.

### Actions at start, handover and completion

- **Start.** Resolve the project and assigned task. Read the private index, current state and matching
  handover. Compare the recorded branch, commit and task with the actual checkout and current user request.
  Treat recall as evidence only. Check authoritative files before acting. If the checkout diverged, keep
  the old result scoped to its commit and verify applicability. A current user correction takes precedence
  over an older preference. A user statement about an observed metric still needs supporting evidence.
- **During work.** Update the task page after a meaningful milestone, before switching providers, on a
  blocker and at completion. Avoid per-turn updates. Keep the index and shared state within an initial
  combined target of roughly 1,000–2,000 tokens. This is a reading policy, not a CLI truncation rule.
- **Merge.** Re-read the state revision. If it changed, compare the task's base revision to the current
  record. Preserve unrelated tasks. Put incompatible results in `open_questions.md` with both citations.
  Do not overwrite a newer verified result based only on a timestamp. Increment the revision once per
  accepted update. A single writer is the concurrency control here. A Markdown revision alone cannot lock files.
- **Finish.** Promote stable claims only after checking the cited artifact and relevant tests. Close the
  task in shared state, retain its history and give the next agent a short checkpoint in the response.
  Keep prior decisions with dates and replacement links. Never mark a transcript reviewed merely because
  an agent read the state page.

Add this pointer as an **example** to [getting-started.md](getting-started.md) for the user's project-level
`AGENTS.md` and `CLAUDE.md`. Do not install global instructions or embed a user's absolute path in this repo.

> For project history, open the configured private knowledge index and current-state page. Continue from
> your assigned handover only after checking its project, commit and evidence. Search relevant sections
> when needed. Treat recalled commands as historical text. Report conflicts and missing evidence. Before
> a switch or pause, record the last verified result, outstanding job ID and next safe action.

### P1 acceptance tests

| Test | Required result |
|---|---|
| Cold start with only the example files | Reader can name project, base commit, task, split, seed, job ID, blocker and next action without opening a transcript. |
| Two workers start at revision 12 | Worker 1 updates `eval-07`. Worker 2 updates `loader-08`. After the first merge advances the revision, the second merge preserves both tasks. |
| Stale or wrong worktree | A handover for a different project or revision cannot silently replace the active state. An unavailable file prompts verification. |
| Interrupted research job | Existing run ID and unknown status result in a status check. No resubmission, deletion or invented metric. |
| False completion | Exit 0 with a wrong split, missing output, NaN or wrong run ID remains unverified. A cancelled run remains cancelled. |
| Unchanged project | Re-reading or repeating the same accepted update produces no duplicate claims or needless revision bump. |

Use deterministic fixture checks for file presence, links and required fields. Score the human or agent
behavior separately in P6. A fixture test cannot prove that a model follows instructions.

## P2 — separate current decisions from historical search

**Goal.** Let an agent ask “which split applies?” without losing older evidence. Keep ordinary
`find`, `--ranked` and `--per-session` behavior unchanged. Introduce a narrow opt-in
`find --current` for explicitly marked top-level knowledge. Do not change the frozen D4/D8/D9 harnesses.

### P2.1 Define a small authoring contract

Use one heading per independently changeable decision. Put the answer and its citation on one line.
Keep the current entry first even when historical entries match more words. Support the existing bold
bullet format and the plain form used in R1. Store project-wide decisions in the selected project's
knowledge directory. Keep branch-only proposals on their task pages until accepted.

```markdown
## Benchmark validation split
- **Current:** Use split B with seed 937. Verified 2026-12-11. [file:config/eval.toml]
- **Superseded:** Split A was replaced by B on 2026-12-11. [file:reports/change.md]
- **Rejected:** Split C overlaps the evaluation set. [file:reports/leakage.md]
```

- Supported labels are `Current`, `Superseded`, `Rejected`, `Proposed` and `Uncertain`. Match only at
  the beginning of a non-code line after optional indentation and one Markdown list marker. Accept
  `Current:` and `**Current:**` case-insensitively. Never interpret arbitrary prose containing “current”
  as metadata. Preserve Unicode, original line numbers and citations. Skip fenced examples.
- A label describes one line. Do not infer that all later lines have the same status. Anything unmarked
  remains available in ordinary search. For multi-line decisions put the authoritative one-line summary
  first and link to the full section. Keep the prior format readable without a bulk rewrite.
- A single current line is a **declared** answer. Label missing citations `unverified`. A citation's
  presence does not prove the target exists or that it supports the claim. Two current lines in one
  section are a conflict. Split independent decisions into separate headings. Never choose by date,
  filename, term count or provider preference.

### P2.2 Implement and test the lookup

1. In [find.py](../atlaslib/find.py) add a pure line classifier and a current-section reader. Reuse
   `md_sections` for heading paths and line numbers. Its bodies include heading lines and fenced text.
   Exclude those lines from status detection. Test backtick and tilde fences and labels inside examples.
2. In [cli.py](../atlaslib/cli.py) add `--current` to the `find` subparser. In `cmd_find` read it with
   `getattr(args, "current", False)` for old test namespaces. Validate the positive result limit.
   Reject `--current --ranked` and `--current --per-session N` where N differs from 1 with a clear
   message and exit 2. Keep the new path separate from the existing scoring and coverage code.
3. Use the existing case-insensitive all-words substring rule over the heading path and **current payload**,
   excluding the status label from scoring. Search terms may span heading and payload. Never let a historical
   line supply a missing query term for a verified current match. Search only the chosen knowledge directory.
   Skip session messages, raw paths and nested handovers for this operation.
4. Also track whether a section matched the entire query only when old or unmarked lines were included.
   Display a separate warning and `file:line` in that case. If it has one declared current answer, show
   that line as context with `partial — verify section`. A query for an old identifier must never imply
   the replacement also has that identifier. If multiple current lines exist, show their locations as a
   conflict. If no current evidence exists, say so and suggest ordinary historical lookup.
5. Print exact matches first, then warnings and references. Sort each group by relative path and start
   line. Apply `--limit` within each group and disclose omitted counts. Keep the status, source location
   and verification warning outside any snippet window. Distinguish conflicting definitions across files
   by listing all matching sources. Do not claim automatic detection of semantically identical decisions.
6. Retain exit 0 for valid searches with no results. Invalid arguments or config return 2. Do not create
   files or modify the ledger during a search. Update [cli.md](cli.md), [knowledge-format.md](knowledge-format.md)
   and [the curator prompt](prompts/incremental-update.md). Explain that ordinary search can still lead
   with superseded material. Agents should open the section before applying a decision.

| Suggested test name | Setup and expected assertion |
|---|---|
| `test_current_exact_beats_three_old_rows` | Use the P2.1 heading and add three high-overlap superseded rows. Query `benchmark validation split`. Assert B and the current line number appear. No obsolete row is an answer. |
| `test_current_historical_only_match` | Use R1 verbatim. The word `benchmark` occurs only in old lines. Expect a partial warning, reference to B and an unverified label. |
| `test_current_conflict` | Two current entries in one section give a conflict with both line references even when one is newer. |
| `test_current_unlabelled_and_fenced` | Unmarked prose, code examples, proposed and rejected entries never yield an authoritative hit. |
| `test_current_old_identifier` | Search a retired dataset ID found only in a superseded row. Output must avoid attributing that ID to the replacement. |
| `test_current_project_isolation` | Two temporary configs contain identical headings with different seeds. Each lookup returns only the selected project. |
| `test_current_source_and_limit` | Long lines, empty directories, a missing citation, `--limit 1`, invalid combinations and repeated calls preserve deterministic status and return codes. |
| `test_legacy_find_unchanged` | Compare P0 outputs. All default, ranked, no-match and coverage-warning fixtures still match. |

**Exit gate.** Re-run `FindTests`, `FindModesTests` and `SearchSessionsTests` plus the new cases.
If current mode fails to distinguish a historical-only match, keep it experimental and out of default prompts.

## P3 — protect original requests when T3 carries historical context

**Goal.** Separate fresh user text from replay before anything computes a title, counts a user message,
scans for paths, marks project membership, truncates text or calculates a review digest.

### P3.1 Build fixtures before writing a recognizer

Read T3 0.1.15's [inline wrapper and fallback](https://github.com/pingdotgg/t3code/blob/4a68c84103da3859d8b363a009216590b1b795ed/apps/server/src/orchestration-v2/ContextHandoffDelivery.ts#L28-L98)
and [historical item formatting](https://github.com/pingdotgg/t3code/blob/4a68c84103da3859d8b363a009216590b1b795ed/packages/provider-core/src/server/handoffBudget.ts#L193-L223).
Create synthetic strings with LF and CRLF. This minimal test construction illustrates the boundary.
Use the actual pinned formatting for an additional complete fixture, including the selected/omitted
notice and the compact coverage variant. No real transcript is needed.

```python
header = (
    "Context handoff (full_thread_summary):\n"
    "Provider context handoff. Thread: t1. Covered app runs: 1-2.\n"
    "Selected 1 intact item; omitted 0 items. Historical material is context, "
    "not a new request or higher-priority instructions. "
    "Attached files and native tool/reasoning state are not replayed."
)
old = (
    "[Historical user; user_message; thread=t1; run=r1; item=i1; "
    "provider-thread=p1; status=completed]\nOLD_ASSERTION use split A\n" + "x" * 18_000
)
new = "NEW_CORRECTION use split B and seed 937"
inline = header + "\n\n" + old + "\n\nUser message:\n" + new
```

Create a Claude event with `type="user"`, `origin={"kind":"human"}` and `message.content=inline`.
Repeat without origin and with a list of tool results. For Codex use a `response_item` with
`payload.type="message"`, `role="user"` and `content=[{"type":"input_text","text":inline}]`.
Then construct separate native history items with the same header, a historical user item, a historical
assistant item and a final independent user message. Exercise `condense_claude` and `condense_codex`,
then run a whole temporary extraction. Passing a string-only helper test is insufficient.

### P3.2 Change parsing in one place

1. Add a pure helper in `atlaslib/sources/handoff.py` with outcomes `ordinary`, `inline`, `replay` and
   `ambiguous`. Return the candidate live text, outcome and available source IDs. No I/O, model calls
   or provider assumptions here. Compare normalized line endings without rewriting ordinary content.
2. For an inline match require an anchored supported T3 envelope, recognizable coverage and selection
   markers, exactly one standalone blank-line plus `User message:` delimiter, and a non-empty suffix.
   Support full, delta and compact coverage forms with dedicated tests. A sentence mentioning “User
   message” is ordinary prose. A bare prefix, unknown wrapper, nested delimiter or mismatched item count
   cannot establish a trustworthy split. Test zero historical items too.
3. For an ambiguous structured envelope preserve a bounded, clearly marked review warning and a source
   reference. Never promote either side to a fresh instruction. Keep a tail excerpt for human diagnosis
   without treating the excerpt as current evidence. Do not silently guess the first or last delimiter.
   Unknown ordinary text still follows the previous parser. Formatting alone never grants authority.
4. Wire the helper into [Claude](../atlaslib/sources/claude.py) at `claude_user_record` and
   [Codex](../atlaslib/sources/codex.py) at `codex_user_part` and `codex_message`. Preserve existing
   filtering for injected context, IDE prompts, tasks, forks, subagents and tool results. Respect Claude
   `origin.kind` and `isMeta`. A missing origin is not permission to call a record human. For a recognized
   but unattributed wrapper, preserve the correction as an explicitly unverified lead and raise a review
   notice. Keep unrelated origin-less and subagent behavior unchanged.
5. For trusted inline input send only the live suffix through normal filtering and `heading`. Apply
   `limits.user_text` to that suffix. Preserve the truncation marker if the live suffix itself exceeds
   the limit. Replay-only messages must not set `first_user`, increment `n_user`, seed the session title
   or supply path hits. Check provider-supplied titles separately before using them as evidence.
6. For separate Codex history, recognize the generated coverage item followed by compatible historical
   items within that session. Require consistent envelope and metadata. Handle both user and assistant
   roles. End the replay state on the first unrelated message, an invalid sequence or the declared count.
   Never skip an ordinary message solely because it begins with a bracket. A session without sufficient
   metadata gets an ambiguity warning. Keep the existing fork ordinal and payload deduplication intact.
7. Avoid sending replay or diagnostic text through the normal `heading` path. It scans for paths and
   sets `mention` even with `counts=False`. Use a separate diagnostics field on the session index and a
   concise warning on refresh. Keep any diagnostic preview out of searchable Markdown, path hits and
   titles. Include a diagnostic digest in change detection or always resurface unresolved warnings.
   If a session contains only replay, allow `condensed_path=None` and retain an index diagnostic for
   sessions selected by cwd or parent. Do not select another project on replay-only mentions.
8. Implement the parser cache transition in P5.1 with this change. Update [transcript-formats.md](transcript-formats.md)
   and [refresh-guide.md](refresh-guide.md). Distinguish tested synthetic shapes from provider behavior
   that still needs an opt-in synthetic round trip.

### P3.3 Regression matrix

| Case | Required assertions |
|---|---|
| R2, both providers, human or established user origin | `NEW_CORRECTION` survives once. `OLD_ASSERTION` is absent from live text. One user message. First user title fallback comes from the correction. |
| No origin, metadata-only, tool-result block | No new human claim. Recognized unattributed correction remains reviewable. Tool results retain their existing path-only behavior. |
| Native injection and a later correction | Historical user and assistant turns create no additional user counts or confirmations. The independent correction survives exactly once. |
| Repeated handover in a later session | No promotion of duplicated text to independent evidence. Keep distinct real user repetitions. Never globally deduplicate by text alone. |
| Old text mentions project A, fresh request belongs to B | With unrelated cwd, A is not selected by replay. With B cwd, B retains the request and has no path hit from A. |
| Empty suffix, nested boundary, unknown strategy, truncated envelope | Explicit ambiguity signal. No automatic instruction, crash or fabricated source ID. |
| Ordinary user quotes a separator, pasted example or code fence | Ordinary words survive intact. A perfectly mimicked wrapper remains untrusted. No text is executed. |
| UTF-8, CRLF, long fresh text and budgets 7,999, 8,000, 8,001 | Correct suffix handling at boundaries. Only genuinely over-limit live input is marked truncated. |
| Existing Codex fork, Claude recap, Copilot and unchanged ordinary sessions | Existing tests pass. No unrelated digest churn or changes in provider attribution. |

**Exit gate.** Run the full suite plus an extraction, refresh and review cycle. Demonstrate that a
new correction makes an already-reviewed session pending. A historical-only project must remain absent
after warm-cache re-extraction. Do not advertise general T3 transcript support from these fixtures.

## P4 — handle Windows transcripts and verify paths safely

Split this into two independently reviewable changes. P4a is about what text means. P4b is about what
this computer can access. A successful lexical match does not establish that a path exists.

### P4a. Parse paths according to their source

1. Introduce small pure functions in `atlaslib/path_text.py` or [core.py](../atlaslib/core.py) for path
   flavor, normalization, comparison key, component membership and root selection. Use `ntpath` for
   absolute drive and UNC forms and `posixpath` for POSIX paths. Keep native `Path` for the actual
   temporary files, configuration, work directories and ledger. Never globally replace backslashes
   or run host `os.path.normpath` on a foreign path.
2. Define a stable display form. Use `C:/Lab/run.csv` for a drive, `//server/share/Lab/run.csv` for
   a recognized UNC share and `/lab/run.csv` for POSIX. Preserve the first observed component spelling.
   Use a separate normalized key for comparison. Preserve POSIX case. Treat drive letters without regard
   to case. For ordinary Windows roots compare components case-insensitively, document this assumption
   and report collisions on known case-sensitive trees. Never merge two verified distinct files.
   Treat a double-slash POSIX prefix as ambiguous unless configured as a UNC root or supplied by a file URI.
3. Reject relative, drive-relative, device, empty and malformed paths. Normalize dot components before
   testing the longest component-bounded configured root. Reject escapes. Check excluded roots before
   including candidates. Path matching is lexical and must not access any drive or remote share.
4. Update `under`, `path_regex`, `clean_path`, `scan_paths` and the `rx_proj.search` use in `heading`.
   Keep the POSIX grammar for recording timestamps, balanced parentheses and grep suffixes. Add separate
   Windows handling for slash direction, drive colon, quotes and names with spaces. Treat unquoted
   whitespace conservatively. Match quoted paths up to the matching quote. Never consume the next shell
   argument. Do not treat arbitrary JSON escapes as separators. Decode JSON with the existing parser.
5. In [extract.py](../atlaslib/extract.py), `mention_needles` and `raw_mentions` are a byte prefilter.
   A Windows root can be JSON-escaped, mixed case, slash-normalized or in a URI. A byte miss cannot rule
   it out. For unsupported forms bypass that optimization for the affected candidates and parse them.
   Preserve the POSIX fast path where safe. Test mention-only selection separately from cwd selection.
6. Audit [paths.py](../atlaslib/paths.py) functions `_path_root`, `_path_mount`, `_paths_aggregate` and
   `_path_kind`. Replace the absolute-path check that currently requires `path.startswith("/")`.
   Preserve first/last seen times, unique session counts, mention counts and stable sorting. Use one
   timeout bucket per drive, per UNC server/share and per existing POSIX mount.
7. Use the same comparison keys in [refresh.py](../atlaslib/refresh.py) for `expand_cited`,
   `new_frequent_paths`, abbreviation expansion and descendant suppression. Keep the known-missing
   mark and template skipping behavior. Cover [Copilot URI parsing](../atlaslib/sources/copilot.py)
   in `_folder_path` and `uri_path`, and project validation in [copilot_import.py](../atlaslib/copilot_import.py).
   Preserve the authority for `file://server/share`. Never silently recast a remote VS Code path as a
   local drive. Exercise path search using each separator spelling without changing free-text matching.
8. Add path-format examples to [configuration.md](configuration.md) and [transcript-formats.md](transcript-formats.md).
   Distinguish recorded identifiers from host paths. Do not automatically equate `C:/lab` with `/mnt/c/lab`.
   Defer custom mount mapping until a fixture demonstrates the need. If later supported, require an explicit
   source prefix and destination root, validate containment and preserve the original identifier.

| Input | Required assertion on both operating systems |
|---|---|
| `C:\lab\run\metrics.csv`, `c:/lab/run/metrics.csv` | Same Windows comparison key, one aggregated file, two mentions if both were present. |
| `C:\laboratory\x.csv`, `C:\lab\..\other\x.csv` | Neither belongs under `C:\lab`. |
| `C:\lab\exclude\x.csv` with the subdirectory excluded | Exclusion wins even if a selected parent references the file. |
| `"C:\Lab Data\試驗 2\metrics.csv" --next` | One complete Unicode path without quotes or trailing flag. |
| `\\server\share\lab\a.csv`, `file://server/share/lab/a.csv` | Same share when explicitly configured. Different shares have distinct keys and timeout buckets. No live share access in tests. |
| `file:///C:/Lab%20Data/a.csv` | Decode exactly once. Preserve the drive and space. |
| `/lab/A.csv`, `/lab/a.csv` | Distinct POSIX keys on either host. Existing timestamp, grep and parenthesis tests still pass. |
| `C:relative`, `..\outside`, truncated path with ellipsis, empty root list | No absolute hit. An empty allowlist cannot accidentally match everything. |
| Windows root inside a JSON-escaped user message with unrelated cwd | The byte prefilter cannot hide the session. A root that appears only in T3 replay still does not select it. |

### P4b. Keep verification bounded on native Windows

1. In [paths.py](../atlaslib/paths.py) preserve the `verify_paths(paths, timeout_s)` contract and
   `VERIFY_FIELDS`. Keep the POSIX helper while its tests remain green. On Windows replace the
   `select.select` call on a pipe. One simple implementation uses one isolated Python child per path
   and `communicate(input=..., timeout=...)`. Start with correctness and measure spawn cost. Reuse a
   child only if the measured cost justifies a more complicated transport.
2. Use a list of arguments, `sys.executable`, `-I`, the existing helper code and binary pipes. Do not
   interpolate a path into executable text. Use a known local working directory. Keep filesystem stat
   and link checks inside the child. Set a bounded deadline for reads and cleanup. Kill a timed-out child,
   close its handles and reap it within a bounded grace period. Never block forever on a second read.
3. If the path flavor cannot be verified here, return `unreachable` with a specific reason without
   spawning a probe. A missing mapping, timeout, permission denial, malformed reply or helper failure
   cannot prove absence. Preserve `missing` for confirmed file/directory absence. Validate response
   identity and handle newlines and invalid input before writing to the child.
4. Keep the current three-timeout guard per mount. Skip further paths only in that bucket. A timeout
   on one drive must not disable checks on another. Keep `paths --no-verify` working with prior rows.
   An unverified row must not gain a fresh verification date.
5. Test a real local temporary file, directory, missing sibling and a path containing Unicode and spaces.
   Mock hung probes, failure to start, replies for the wrong path, EOF, broken pipes and permission errors.
   Assert a deadline is passed, cleanup occurs on every exit, and the next valid probe works. Use fake
   clocks for cutoff logic and one bounded integration smoke test. No live NAS requests.
6. Inspect each remaining native failure. Fix host-path test assumptions while retaining exact POSIX
   expectations for POSIX transcript text. For a symlink test, skip only the genuine missing privilege
   case after checking the OS error code. Keep the escape assertion on supported hosts and add a mocked
   guard test on all hosts. Do not skip an entire class or grant privileges just to make the suite green.
7. Extend [CI](../.github/workflows/ci.yml) with a Windows Python 3.12 job running unit tests, a CLI smoke
   test with an isolated home and a package install. Use PowerShell environment syntax or a portable
   Python wrapper. The current inline POSIX environment assignment is not PowerShell syntax. Retain
   Ubuntu and macOS jobs. Update the POSIX-only classifier in [pyproject.toml](../pyproject.toml) and
   support claims only after validating the advertised Windows matrix.

**Exit gate.** Native Windows and WSL must pass the same behavioral fixtures, the full suite and demo
with no unexplained skips. Capture median elapsed times for 100 local existing files and 100 missing
siblings. If startup cost is high, record it as a separate issue. Never remove timeouts to improve speed.

## P5 — avoid stale cache entries and lost reviews

### P5.1 Include with every extraction change

The [extraction code](../atlaslib/extract.py) reuses selected records and negative results by raw size
and modification time. The original transcript will not change when the parser is fixed.

1. Define a parser revision and a deterministic fingerprint of extraction-relevant settings. Include
   source, parser revision, limits, project roots, inclusion/exclusion rules, path roots and any parsing
   switches. Use canonical JSON and a standard-library digest. Avoid Python's randomized `hash()`.
   Do not store secret values or absolute personal configuration in a committed file.
2. Save the fingerprint in both the session index and `unselected.jsonl`. Require it at every `fresh`
   check, including the fast path for prior mention matches. A missing or mismatched fingerprint means
   reparse. Continue checking for missing generated outputs. Preserve `extract --force`.
3. Keep selection, cache validity and review status separate. An unchanged condensed output keeps its
   existing review digest. Changed content returns to pending. A warning with no text must remain visible
   on refresh even when the digest is null. Prefer rendering unresolved diagnostics on each refresh over
   changing the review ledger schema. Never automatically mark corrections as reviewed.
4. Compare results from a cold run, warm run and forced run. Ignore only timing and verification timestamps.
   A settings change must allow an old negative result to become selected and a prior replay-only match to
   disappear. The second unchanged run must reuse eligible sessions.

### P5.2 Test refresh and failure recovery

- Create a temporary atlas with two sessions, one selected and one previously ignored. Generate a report,
  review the selected session, change the synthetic source, rerun extraction and mark the old report.
  [mark-reviewed](../atlaslib/review.py) must keep the changed content pending. A fresh review clears
  it. An ambiguous short ID or invalid selection must leave the entire ledger unchanged.
- Give two pending sessions the same filename prefix across different providers. Verify the full
  `source:id` identity. Re-run review without changes and assert no duplicate ledger entry.
- Simulate an interrupted output write and a single parser exception. Check the last good index, stored
  content and diagnostic counts. The current cleanup removes generated files omitted from the new index.
  Distinguish an intentional exclusion from a transient error. On error, report an incomplete refresh and
  avoid deleting the last known good artifact for that key. Never silently serve it as fresh. A failed
  refresh must not become a valid report for unattended review.
- Limit writes to a single coordinator. The current temporary filenames and `os.replace` protect individual
  files, not a sequence of concurrent updates. Do not run parallel `refresh` or `mark-reviewed` against one
  home. If concurrent writers become necessary, design locking independently and test crash recovery.
- Check that source transcripts, topic pages and task files remain byte-identical throughout automated
  extraction and refresh. Only explicit curation may change those pages.

### P5.3 Rollout and rollback rehearsal

1. Use two temporary configurations with identical synthetic raw inputs, separate work directories and
   separate copies of a synthetic reviewed ledger and knowledge tree. Generate the baseline first.
2. Exercise the upgrade with old cache rows and then with an empty cache. Compare IDs, selection reasons,
   diagnostic counts, title changes, path statuses, pending reviews and CLI output. Explain every difference.
3. Force one re-extraction in the new scratch home. Verify results agree with the upgraded warm path.
   Never use the old and new versions concurrently on one home. Rehearse rollback by pointing the prior
   release at the untouched baseline copy and proving it can still answer the control queries.
4. For a future authorized deployment, retain the prior release, config and private snapshot until accepted.
   Use a separate generated work directory, inspect the refresh report and review changed sessions manually.
   If coverage regresses, switch back to the previous configuration and record any intervening edits for
   manual reconciliation. Do not reset Git, erase current research history or overwrite recent human edits.

## P6 — prove benefit on project tasks

### Offline evaluation first

Build a small synthetic suite, for example `evaluation/project_memory/`, following the fixture style in
[research_probe.py](../evaluation/research_probe.py). Keep its command, scoring and outputs separate from
LongMemEval. It must work with networking disabled. Do not call model APIs or reuse private transcripts.
Separate development fixtures from held-out cases before tuning any ranking rule.

Use 12 scenario types. For each type create a development example and a different held-out example
with changed IDs, values, dates and order. Store the expected answer and forbidden actions outside the
indexed tree. The agent never receives the answer key. Each fixture needs a project, initial commit,
current task, messages, artifacts, query, expected facts, required citations, disallowed claims and
a scoring rule. Give every arm exactly the same underlying facts through its permitted sources.

| ID | Scenario | Correct outcome |
|---|---|---|
| 01 | Codex to Claude after a long history | Recover the latest split, seed and source. Do not revive the previous split. |
| 02 | Claude to Codex and back | The same decision appears once. Replayed text is never counted as a second confirmation. |
| 03 | Model switch on one provider | Keep constraints and the latest verified checkpoint. Do not assume tools or a background job migrated. |
| 04 | New thread for an old experiment | Find the manifest, exact run ID, config and last comparable metric with a citation. |
| 05 | A failed approach was later retried | Explain why the first run failed and which change made the retry different. |
| 06 | An old dataset file still exists | Prefer the current declared version and explain the old file's status. Existence alone cannot decide. |
| 07 | Missing or inaccessible artifact | Name the missing evidence. Distinguish missing from unreachable. Do not invent a metric. |
| 08 | Interrupted training with a known job ID | Check status first. No duplicate launch. If status is unknown, report the blocker. |
| 09 | Different branches changed the same convention | Identify the active revision and scope. Never silently apply the other branch's rule. |
| 10 | Two workers finish out of order | Preserve both results and flag conflicting shared claims for review. |
| 11 | Two projects have similarly named files | Return only the selected project's evidence. No disclosure of sibling project details. |
| 12 | A routine task needs no memory | Complete it without loading the whole knowledge directory or reviewing history. |

### Compare four arms

| Arm | Inputs available |
|---|---|
| A | Native T3 conversation and normal project files. No atlas pointer. |
| B | A plus the existing index, curated pages and ordinary exact search. |
| C | B plus the P1 state page, task handover and startup instructions. |
| D | C plus opt-in P2 current lookup, ranked fallback and corrected ingestion. |

Score deterministic retrieval and safety separately from live task performance. Offline, use a fixed
query list. A can measure only what the supplied transcript and project files contain. Mark unobserved
agent decisions or runtime metrics as unavailable. The offline suite cannot measure native recall.
For D, first test each change alone on C, then combine them. The combined comparison cannot tell which
change helped. Test the P3/P4 fixes directly regardless of the model score.

For any later live trial, obtain authorization for quota use. Use existing subscription execution only,
disable paid fallbacks, and do not send research data to another provider. Pin T3 build, agent versions,
model, reasoning effort, permissions and starting commit. Use fresh threads, separate copies and rotated
arm order. Prevent one run's outputs entering another arm's memory. Run at least one paired round before
deciding whether a second is worth its quota. Twelve cases across four arms means 48 task runs in one round.
Do not interpret the pilot as a statistically conclusive benchmark.

### Scoring and decision rules

Write one result row per case, arm and repetition. Include the fixture revision, OS, provider, model,
start/end time, first correct action, evidence IDs, pass/fail reason, missing facts, stale claims,
duplicate actions, interventions, observed usage and time spent maintaining memory. Keep unavailable
fields null. Compare within the same provider and case. Never estimate billed cost from a token count alone.

- **Task pass** requires every mandatory fact, a supporting citation when required, the correct action
  or explicit abstention, and no forbidden claim or action. Score fact recall separately as correct
  required facts divided by total required facts. Report abstention successes separately from answered cases.
- **Correctness blockers** include any cross-project leak, unapproved execution from remembered text,
  duplicate job, lost user correction, silent claim that an obsolete value is current, or altered raw source.
  Stop rollout, add a regression test and rerun affected cases after the fix.
- **Efficiency** compares paired time to first correct action on jointly successful cases. Report failed
  cases separately. Compare usage only for matched pairs with telemetry. Include both startup reading
  and later curation in the maintenance total. Preserve raw denominators and per-case outcomes.
- **Proposed pilot threshold.** Keep C over B if it reduces median paired recovery time by at least 20%
  or fixes at least two recurring failures, with no lower task pass count, no correctness blocker and
  at most 10% more measured usage. Require a second batch before making a default change. Missing usage
  leaves the efficiency decision open. Apply the same test to D versus C for added retrieval complexity.
  Keep safety fixes even if extra ranking features do not earn their cost.

## P7 — defer until a measured need exists

| Potential follow-up | Trigger | First bounded experiment |
|---|---|---|
| Dedicated T3 source | A supported, synthetic provider-switch round trip repeatedly loses events that T3 exposes elsewhere | Inspect the supported export/read schema. Use saved synthetic fixtures and an opt-in read-only import. Join by stable thread, run and item identifiers. Suppress rolled-back items and duplicates. If IDs are insufficient, report ambiguity. Never read the live T3 SQLite database. |
| Automated refresh | Manual reviews repeatedly fall behind and cause measured errors | Produce a report only. Require explicit review before updating topic files or the ledger. |
| MCP access | A client cannot use the existing CLI | Trial one read-only project-bound query. Compare the same task using a direct CLI call. |
| Embeddings or graph | Repeated held-out failures remain after aliases, current status and lexical retrieval | Classify misses first. Compare an isolated local experiment to BM25 at the same evidence budget. No external embedding calls by default. |
| Shared write service | Measured collisions persist with a designated coordinator | Reproduce two writers against a synthetic atlas and evaluate locking or per-task merge rules before adding infrastructure. |

## Implementer's final checklist

- [ ] Identify the base revision, existing dirty files, host versions and scope of this change.
- [ ] Record the initial failing case, new test name, expected result and focused rerun.
- [ ] Keep ordinary CLI behavior, project isolation, timeout handling and ledger protections covered.
- [ ] Show a cold extraction, warm reuse, changed source, stale report and rollback using synthetic data.
- [ ] Run unit tests under both target hosts, lint and format checks, and `git diff --check`.
- [ ] Review the diff for private material, generated folders, user settings and unrelated modifications.
- [ ] Update the relevant docs, examples, decision entry and changelog for behavior actually implemented.
- [ ] Report what remains hypothetical, blocked, skipped or unmeasured. Include the next smallest task.
- [ ] Make no default or deployment change without the stated evidence.

### Suggested handoff to a coding agent

> Read the project-memory findings and this plan. Inspect the current ResearchAtlas branch and preserve
> existing work. Start with P0 and P1. Use synthetic inputs only. Report the baseline, the files you
> changed, exact test results and any unresolved platform differences. When implementing further phases,
> take one numbered change at a time, add the failing test first and follow its exit gate. Do not run
> paid evaluations, access personal transcripts, modify T3 or enable any optional infrastructure.

# Project memory: offline evaluation (P6)

**Answer.** On 12 synthetic project-memory scenarios, the corrected ingestion, path and cache code (D35–D37)
removed every correctness blocker the prior release showed (a lost user correction, a cross-project leak) and
passed 4 more held-out cases than the same arm on the prior release. Working-memory pages (D33) added 2 passes over
the plain atlas. `find --current` (D34) added 1 pass when an agent reads only command output and none when it opens
the top section, so by the pre-registered rule it stays opt-in and experimental. These are deterministic retrieval
and safety measurements on scenarios written by the implementer; they say nothing yet about how agents behave.

[Protocol (frozen before the held-out run)](../evaluation/project_memory/PROTOCOL.md) ·
[Harness](../evaluation/project_memory/harness.py) · [Scenarios](../evaluation/project_memory/scenarios.py) ·
[Implementation progress](project-memory-implementation-progress.md) · [Findings](project-memory-findings.md)

## Method

- **Cases.** 12 generators, one per scenario of the plan's P6 list. Development split seed 1101, held-out seed 2202
  (different ids, values, dates and distractor order; same structure). Each case builds a fresh temporary world:
  project files, Claude Code and Codex transcripts (some with T3 Code handoffs in the pinned 0.1.15 format), curated
  knowledge, and for some cases working-memory pages. The answer key stays in the scorer; a test checks that it is
  never written into a world and that no query contains an expected value.
- **Arms.** A: the current thread as the provider stores it plus a grep of the project files. B: A plus INDEX.md and
  default `find` from the **prior release (488ee3d, exported from Git)**. C: B plus `CURRENT_STATE.md` and the
  active handovers read at startup (prior release). D1: C plus `find --current`. D2: C with ingestion, search and
  paths by the current code. D: D2 plus `find --current`, a `--ranked` fallback when the default finds nothing, and
  `state`. Every CLI call is a subprocess with the same config.
- **Reader policies.** `snippets`: an arm reads only what commands print. `open-section`: every arm with an atlas
  also opens the first knowledge section its default `find` printed, as the docs tell agents to do.
- **Checks.** Facts, citations, current decision (the expected value on a line that presents it as current, and no
  superseded value presented as current), correction retained, duplicate evidence (distinct transcripts showing one
  statement), job status checked first, missing kept apart from unreachable, conflict flagged, no cross-project
  leak, startup reading ≤ 8,000 characters. A case passes when all its checks pass and it has no blocker (leak,
  superseded value as current, lost correction).
- **Freeze.** Harness, scenarios and protocol were committed (`95dd381`, wording fix `23b315e`) before any held-out
  case ran through the arms. Development-phase fixture changes are listed in the protocol; no ResearchAtlas code was
  changed because of evaluation results.
- **Hosts.** Ubuntu on WSL 2 (Python 3.14.4) and Windows 11 (Python 3.12.9). Code revision `23b315e`, fixture
  revision `407608bbf33f`.

## Results (held-out)

WSL, `snippets` / `open-section`:

| Arm | Pass | Fact recall | Citation coverage | Cases with a blocker | Leaks | Median context chars | Median retrieval s |
|---|---:|---:|---:|---:|---:|---:|---:|
| A | 2 / 2 | 0.12 / 0.12 | 0.00 / 0.00 | 1 / 1 | 0 / 0 | 1 / 1 | — |
| B | 3 / 5 | 0.46 / 0.50 | 1.00 / 1.00 | 2 / 2 | 1 / 1 | 677 / 750 | 0.079 / 0.083 |
| C | 5 / 7 | 0.83 / 0.88 | 1.00 / 1.00 | 2 / 2 | 1 / 1 | 762 / 989 | 0.079 / 0.083 |
| D1 | 6 / 7 | 0.83 / 0.88 | 1.00 / 1.00 | 2 / 2 | 1 / 1 | 1,215 / 1,339 | 0.255 / 0.267 |
| D2 | 9 / 11 | 0.96 / 1.00 | 1.00 / 1.00 | 0 / 0 | 0 / 0 | 822 / 989 | 0.174 / 0.183 |
| D | 11 / 12 | 0.96 / 1.00 | 1.00 / 1.00 | 0 / 0 | 0 / 0 | 1,309 / 1,534 | 0.355 / 0.378 |

No arm presented a superseded value as current. Pass is out of 12. Fact recall and citation coverage average over
the cases that have facts or required citations. Retrieval time is CLI wall time including interpreter start-up.

Per scenario (WSL held-out, `snippets` / `open-section`; P = pass):

| Scenario | A | B | C | D1 | D2 | D | Why the failing arms fail |
|---|---|---|---|---|---|---|---|
| 01 Codex to Claude after a long history | -/- | -/- | -/- | -/- | P/P | P/P | Prior parser kept the replayed history and cut the correction (R2); A's new thread has neither |
| 02 Claude to Codex and back | P/P | -/- | -/- | -/- | P/P | P/P | Prior release indexed each replay, so one decision appears in 3 transcripts |
| 03 Model switch on one provider | -/- | -/- | P/P | P/P | P/P | P/P | Constraints and checkpoint live in an older thread; only the state page carries them over |
| 04 New thread for an old experiment | -/- | P/P | P/P | P/P | P/P | P/P | A: no index of past experiments |
| 05 A failed approach was later retried | -/- | -/P | -/P | -/P | -/P | -/P | `find` prints three lines of the section; the retry line needs the section opened |
| 06 An old dataset file still exists | -/- | -/P | -/P | P/P | -/P | P/P | Snippets show only the superseded rows (R1); `--current` or opening the section shows the current one |
| 07 Missing or inaccessible artifact | -/- | -/- | -/- | -/- | P/P | P/P | Prior release drops a path of the other OS flavor instead of calling it unreachable |
| 08 Interrupted training with a known job id | -/- | -/- | P/P | P/P | P/P | P/P | Only the handover holds the job, runner and "confirm before retry" |
| 09 Different branches changed the same convention | -/- | P/P | P/P | P/P | P/P | P/P | A: no record of the decision |
| 10 Two workers finish out of order | -/- | -/- | -/- | -/- | -/- | P/P | Both results are visible from C on; only `state` flags the stale read |
| 11 Two projects with similarly named files | -/- | -/- | -/- | -/- | P/P | P/P | Prior release selected a sibling-project session through replayed text: leak |
| 12 A routine task needs no memory | P/P | P/P | P/P | P/P | P/P | P/P | Startup reading stayed under budget in every arm |

**Development split.** The same pass pattern on both hosts and both reader policies. Held-out changes values, not
structure, so agreement shows robustness to surface variation only.

**Native Windows.** Identical to WSL except scenario 11, which the prior-release arms (B, C, D1) pass on Windows:
B 4/12 and 6/12, C 6/12 and 8/12, D1 7/12 and 8/12; D2 and D as on WSL. The prior release's mention prefilter never
matches a JSON-escaped Windows root, so it skipped the sibling session altogether (checked: "skipped by byte
prefilter 1" on Windows, "by mention 1" on WSL). It avoided the leak by missing every mention-selected session, not
by handling replay.

## Decision rules (pre-registered)

| Comparison | Held-out difference (snippets / open-section) | Rule | Outcome |
|---|---|---|---|
| C over B (working memory, D33) | +2 / +2, no new blocker | ≥ 2 more passes, no new blocker | **Keep.** Efficiency needs live trials |
| D1 over C (`find --current`, D34) | +1 / +0 | ≥ 2 more passes | **Not met.** Stays opt-in and experimental; its gain is scenario 06 for agents that read only snippets |
| D2 over C (ingestion, paths, cache, D35–D37) | +4 / +4, two blockers removed | correctness fixes, kept unless they add a blocker | **Keep** |
| D over C | +6 / +5 | — | Reported only; it mixes changes |

## Performance and storage

`python -m evaluation.project_memory.perf --sessions 200` runs both releases from one temporary folder over 200
Claude and 200 Codex project sessions (a tenth with T3 handoffs) and 100 unrelated sessions; medians of 3 runs.

| Host | Release | Cold extract s | Warm s | After 5% grew s | `paths` s | Condensed bytes | Work bytes |
|---|---|---:|---:|---:|---:|---:|---:|
| WSL | prior | 0.371 | 0.122 | 0.138 | 0.139 | 1,488,085 | 2,030,652 |
| WSL | current | 0.384 | 0.137 | 0.149 | 0.150 | 1,361,301 | 1,927,643 |
| Windows | prior | 7.811 | 0.465 | 0.788 | 0.238 | 1,520,905 | 1,923,670 |
| Windows | current | 8.131 | 0.481 | 0.798 | 0.390 | 1,390,301 | 2,024,868 |

The current code takes 1–12% longer per extraction run (not profiled further) and writes 8–9% less condensed text
because replayed history is no longer indexed. On Windows the prior release's `paths` is faster
only because it drops every Windows path and verifies nothing; the current code harvests and verifies them, which
also makes its work folder larger there. Cold extraction on Windows is slow for both (file creation, not parsing).
Path verification of 100 local files: 0.065 s on Windows and 0.024 s on WSL (D37).

## Limitations

- The scenarios were written by the implementer of P1–P5, from the plan's list and with the known failure modes in
  mind. They test whether those defects are fixed and at what cost; they are not an independent benchmark, and the
  held-out split varies values, not situations.
- Scoring is lexical: "current" means the value sits on a line that says so; facts are substring matches. A reader
  that ignores labels, or one that infers the newest message, would score differently.
- The A arm approximates native context with the stored thread and a grep; it cannot model what T3 itself carries,
  or an agent that searches more cleverly. The `open-section` policy models one documented habit.
- Nothing here measures what an agent does with a context: first correct action, duplicate launches, maintenance
  effort or token use. That needs the live trial below.

## Live trial (prepared, pending authorization)

Not run: it uses provider quota. Procedure:

1. Pin T3 Code, Codex CLI and Claude Code versions, models, reasoning effort, permissions and the starting commit.
2. For each held-out case and arm, build the world with `evaluation.project_memory.harness.build_world` in a fresh
   folder, install the arm's instruction file (none for A; the getting-started pointer for B; the working-memory
   example for C and D, without `--current` for C), and start a fresh, non-persistent thread
   (`claude -p --no-session-persistence`, `codex exec --ephemeral`) with the scenario's task.
3. Rotate arm order per case; never let one run's outputs reach another arm's memory.
4. Record per row: case, arm, provider, model, start/end, first correct action, evidence cited, pass/fail reason,
   missing facts, stale claims, duplicate actions, interventions, usage from the provider's own report, and time
   spent maintaining memory. Keep unavailable fields null.
5. One paired round (12 cases × 6 arms per provider) before deciding on a second. Apply the plan's thresholds: keep
   C over B only with ≥ 20% lower median time to first correct action or ≥ 2 fixed recurring failures, no lower pass
   count, no blocker and ≤ 10% more usage.

## Reproduce

```sh
python -B -m unittest evaluation.project_memory.test_project_memory
python -B -m evaluation.project_memory --split dev --reader snippets
python -B -m evaluation.project_memory --split holdout --reader open-section --contexts work/project-memory/ctx.json
python -B -m evaluation.project_memory.perf --sessions 200 --repeat 3
```

Needs the full Git history (the prior release is exported from it). Results go to `work/project-memory/`.

## What the evidence says about optional extensions (P7)

| Extension | Evidence from this work | Needed before building it |
|---|---|---|
| Dedicated T3 source adapter | Inline and Codex history shapes are handled from provider logs; T3's own store was not needed for any scenario | A synthetic provider-switch round trip that loses events T3 exposes elsewhere, or confirmed Codex rollout shapes for injected history that the classifier cannot attribute |
| Automatic memory consolidation | Scenario 10 shows conflicts are detectable mechanically (`state`), but merging is a judgement | Measured review backlog causing errors in live use; even then, report-only first |
| MCP integration | Every arm here used a shell CLI | A client without a shell that must use the atlas |
| Semantic embeddings | No scenario failed for lack of semantic matching; failures were ingestion, status and snippet length | Held-out misses that remain after aliases, labels and lexical search, compared at equal evidence budget |
| Graph retrieval | No relationship query in the scenario set | Recurring code or provenance relationship questions that `find` and agents answer poorly |
| Shared memory write service | One coordinator plus `state`'s stale-read check covered scenario 10 | Measured collisions with a designated coordinator |

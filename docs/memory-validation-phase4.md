# Phase 4: independent validation and cross-benchmark evaluation

Status: **holdout complete; AMA-Bench and MemoryCode pilots in progress.** Section 4 was committed (`6369d65`)
before any held-out case was prepared, so the frozen protocol can be checked against Git history. Results were added
afterwards.

## 1. Ranked-retrieval regression (D32)

**Defect.** In the Phase 3 research probe, question R8 asks for April field recordings that were never recorded.
Default `find` answers `No match ... don't guess a path`. `find --ranked` printed the March recordings instead,
with no sign that "april" occurs nowhere. An agent reading that output could take March for April. The repository
benchmark scores this case as A6.

**Root cause.** The ranking was not the defect. BM25 accepts any section or message that shares one word with the
query, which is how D30 gained recall. What was missing was coverage information: the output never said which query
words a hit contained, or that a word occurs nowhere in the atlas. The default mode gets that signal for free from
its all-words rule.

**Fix (commit `1ee7477`).**

- When a query word occurs in no knowledge section, path or session message, ranked mode names it
  (`Not in the atlas: april`) and repeats the don't-guess advice.
- When every word occurs somewhere but no single result holds them all, it says so.
- Each printed section and message is labelled `[lacks: ...]`.
- Ranking, matching and the default mode are unchanged. The ranking functions take an optional `stats` dict and
  return exactly what they returned before.

The independent review found two more defects, both fixed:

- a crash when a message matched every word only across a line break;
- a full match below the shown messages was not counted as complete.

**Tests.** Seven new `FindModesTests` cover:

- an absent word;
- a full match with no warning and no label;
- partial matches;
- a word found only in paths;
- unchanged ranked results with coverage stats on;
- the line-break crash;
- a full match below the shown messages.

Results:

- Under WSL: 237 tests passed, plus 26 evaluation tests.
- On Windows: the 61 failures and 1 error already known there. The suite targets POSIX, and WSL is the reference
  platform.
- `ruff check` and `ruff format --check`: clean.

**Backward compatibility.** The default mode's output is byte-identical. All 400 Phase 3 development contexts
regenerate byte for byte, so no development result changes and the frozen arms behave as in Phase 3. On the
research probe:

- R8: ranked mode now prints `Not in the atlas: april`.
- R1–R7: no warning appears. Coverage is unchanged (default 5 of 7, ranked 6 of 7).

**Production defect or harness limitation.** The missing signal was a production defect in `find --ranked` (an
experimental mode, off by default), and it is fixed. The LongMemEval harness has a separate limitation that is not a
defect. It builds reader contexts directly from the ranking functions and always fills its byte budget, so it never
shows the reader a `No match` or `Not in the atlas` line. An agent reacting to that signal is therefore not modelled.
Only the abstention questions test the matching behaviour, at the reader. The probe tests the CLI output.

## 2. Independent review of Phases 1–3

An independent reviewer read the Phase 1–3 code, reports and harness without being given these conclusions. It
found no blocker. The should-fix items were fixed before anything was committed:

- the bootstrap's lower interval index was off by one (re-computed; no reported conclusion changes; the old metrics
  are kept outside Git);
- `prepare` could overwrite a stored manifest;
- frozen runs could be written to (now refused by `assert_not_frozen`);
- a non-hermetic model call path existed (removed);
- account and sign-in details in two reports were removed;
- the order of numbers in the Phase 2 report was fixed.

These nits were not fixed, so they are recorded here:

- some helpers are duplicated across the harness modules: `section_at`, the abstention markers, recall and token
  counting;
- the environment whitelist still passes `USERNAME`, `COMPUTERNAME`, `USER` and `LOGNAME`, kept so the runs stay
  comparable with isolation v2;
- redaction could in principle alter a judged answer (it was observed 0 times on judged answers);
- the power simulation's `residual_sd` is a population SD.

The work is in eight logical commits on `research/long-term-memory-baseline`. Nothing was pushed or merged.

| Commit | Content |
| --- | --- |
| `1ee7477` | ranked and multi-hit `find` with the term-coverage report |
| `8fd491e` | evaluation harness, architecture audit and pilot report |
| `7edbc5a` | Phase 2 retrieval ablation |
| `1620004` | Phase 3 allocation harness, research probe and report |
| `f66a140` | decisions D30–D32 |
| `dbb9497` | case-isolation audit |
| `6369d65` | frozen holdout protocol |
| `56b7bae` | AMA-Bench and MemoryCode harnesses |

Before each commit, a privacy scan ran over the exact files committed. It found no credentials and no transcripts;
the only e-mail addresses are synthetic test data.

## 3. Contamination and case isolation

The contamination risk of running the reader and judge through a subscription CLI is accepted, as the brief
allows. No separately billed API was used. Isolation is **reduced, not complete**. The measures:

- **Minimal environment and safe mode (isolation v2).**
  - Whitelisted environment variables.
  - `--safe-mode`; no tools; single-turn calls; `--no-session-persistence`.
  - Each call runs from an empty directory that is checked to stay empty.
  - Holdout curation also runs under isolation v2. Development curation ran in the pilot's inherited environment.
- **PII detection and redaction.** Every reply is scanned for account identifiers that the prompt did not contain,
  and redacted before it is stored. On the development runs, 2 of 2,116 stored replies had a token redacted. Both
  are query-writing replies, which are not scored.
- **Case isolation audit** (`phase3 audit`, added in `dbb9497`; reads no labels). Development result over 150 case
  folders and 1,050 stored contexts:
  - no condensed session is dated after its question day;
  - no context shows a turn ID from outside its own case;
  - every inference directory is empty.

  Of the 25,025 development turns, 4 are not mapped by the condensed atlas (none is a gold turn). They are counted
  through the case's full-history context, which removed an earlier false flag on one case.
- **No access to gold, future or other-case data.**
  - Gold labels are read only by `metrics` and `failures`, after the answers are stored.
  - Sessions after the question day are removed before ingestion.
  - Each case has its own atlas home.
  - The reader never sees the evidence annotation.

**Holdout audit** (`work/phase4/audit-holdout.json`), over 300 case folders, 2,100 stored contexts and 2,688
stored replies:

- no future session;
- no foreign turn;
- every inference directory empty;
- one reply with a redacted token. It is a query-writing reply (case-006), which is not scored.

The privacy scan (`work/phase4/privacy-scan-holdout.json`) found:

- no account e-mail and no account-name fragments;
- 91 files with e-mail addresses. All of them occur in the LongMemEval chats themselves, or in text condensed or
  curated from them.

**A new isolation gap.** The scan found the local operating-system account name in 5 files of one case (case-060):

- the case's curated INDEX.md;
- the curator's reply;
- three reader contexts built from it (`context-D.json` and the stored `contexts.json` of phases 2 and 3).

The case's input does not contain it. The curation call runs in the case's atlas home, whose absolute path sits under
the user's profile folder. The chats mention a different user's Windows paths, and the curator compared the two in
an open question.

- The reply scanner does not redact the name, because the path is part of the call's own input.
- No score depends on it.
- All of these files stay outside Git.

The fix is to run curation from an atlas root that does not contain the account name. It is listed in section 8.

**What remains.** The CLI still runs with the user's account. Its system prompt and any server-side state are
outside the harness's control. Its models may have seen the public LongMemEval data during training. Isolation
therefore covers the local environment and the data the harness passes in, not the model's provenance.

## 4. Frozen held-out protocol (v4)

Frozen on 2026-12-10, before any holdout case was prepared, ingested, curated, answered or judged. The full record
is `work/longmemeval/phase4/holdout-protocol-v4.json` (SHA-256 `c7f3f0fb7afe56d0…`). The code it tests is commit
`dbb9497`.

**Cases.** The frozen 100-case LongMemEval-S extension, `holdout-manifest-100.json` (SHA-256 `4ea2340c…`, seed
`researchatlas-lme-phase2-holdout-20261210-v1`).

| Stratum | Cases |
| --- | --- |
| single-session-user | 14 |
| single-session-assistant | 11 |
| single-session-preference | 8 |
| multi-session | 23 |
| temporal-reasoning | 20 |
| knowledge-update | 15 |
| abstention | 9 |

It shares no question ID and no question family with the 50 development cases or any pilot manifest. Sessions dated
after the question day are removed before ingestion.

**Arms.**

| Arm | Role | Configuration |
| --- | --- | --- |
| C | Baseline | BM25 over raw rounds, full question, 20 KB |
| M | Baseline | BM25 over condensed messages, full question, 20 KB |
| D4 | Reference | Ranked `find`, 3 messages per transcript, agent queries fused by RRF; transcripts up to 50%, curated text fills the rest |
| D5 | Secondary | Curated text first, up to 50%; transcripts fill the rest; curated text tops up |
| D8 | Secondary | Transcripts only, no per-transcript cap |
| **D9** | **Primary** | D5's allocation with no per-transcript cap; curated layer kept |

**Runs.** Every arm is answered and judged twice on all 100 cases. Tests use run 1; run 2 measures stability.

**Models.**

- Reader: `claude-haiku-5-5`, low effort. The same model writes queries and curates.
- Judge: `claude-sonnet-5-5`, with the pinned upstream rubric.
- Calls are tool-less and single-turn under isolation v2.

The protocol file records the hash of every prompt.

**Statistics.**

- Paired test: exact two-sided McNemar.
- Paired difference: seeded bootstrap percentile 95% interval, 10,000 draws.
- Proportions: Wilson intervals.

**Hypotheses and criteria.**

| Id | Class | Criterion |
| --- | --- | --- |
| H2 | **Primary confirmatory** | D9 is not worse than C by more than 10 points: lower bound of the paired interval for (D9 − C) above −0.10. "Superior to C" also needs the interval to exclude 0 and McNemar p < 0.05 |
| H1 | Secondary confirmatory | D9 beats D4: McNemar p < 0.05 on run 1, and both runs favour D9. Expected power is about 0.56 |
| H3 | Secondary confirmatory | Complete multi-evidence coverage of D9 is at least D4's + 0.10 |
| H4 | Secondary confirmatory | All curated citations resolve, ≤ 1% have wrong dates, D9's gold-evidence citations are ≥ 90% of D4's, and no answer cites an ID outside its context |
| H5 | Secondary confirmatory | Median reader tokens of D9 ≤ 1.10 × C's, median retrieval ≤ 500 ms, no context over 20,000 bytes |
| — | Secondary descriptive | D5 vs D4, D8 vs D4, M vs C, strata, abstention, flips between runs, failure stages, provenance, storage and cost |
| H6 | Exploratory | D8 vs D9 (what curated text adds when retrieval is uncapped), D5 vs D9, conflict notes, curated-only evidence |

There is one primary test. Secondary p values are unadjusted.

**Reporting language.**

- *Superior* only when the superiority criterion holds.
- *Not worse than* (non-inferior) when H2 holds without it.
- Otherwise, *no statistically detectable difference*, reported with the interval.

D9 becomes the harness reference only if H2–H5 hold and it is not below D4 in either run. A production default never
changes on LongMemEval alone.

**Changes since the Phase 3 plan (v3).**

- 100 cases, using the approved extension instead of 60.
- H2 is the single primary test: about 0.94 power at n = 100 if the development effects hold. H1 becomes secondary.
- The interval method is named.
- D32 and the review fixes changed `atlaslib/find.py` and the harness. All 400 Phase 3 development contexts regenerate
  byte for byte, so the arms behave as before.
- Holdout curation runs under isolation v2. Development curation ran in the pilot's inherited environment.

## 5. Held-out results (LongMemEval-S, 100 cases)

All 100 cases were ingested, curated, answered and judged under protocol v4, with no change to cases, arms,
prompts, models or criteria. The analysis is `work/phase4/analyze_holdout.py`, which reads stored outputs only, and
its output is `work/phase4/holdout-analysis.json`.

**Effect of the D32 regression fix.** None on these results. The fix does not change the ranking functions'
return values. All 400 development contexts regenerate byte for byte, and the holdout contexts were built by the
same code.

### 5.1 Accuracy

Run 1 is scored. Run 2 repeats answering and judging on the same contexts. For C, run 2 is the stored `Cr`.

| Arm | Run 1 | Wilson 95% | Run 2 | Flips |
| --- | --- | --- | --- | --- |
| C (BM25, raw rounds) | 74 | 0.646–0.816 | 73 | 3 |
| M (BM25, condensed) | 79 | 0.700–0.858 | 81 | 4 |
| D4 (Phase 2 reference) | 78 | 0.689–0.850 | 75 | 3 |
| D5 | 80 | 0.711–0.867 | 78 | 6 |
| D8 (transcripts, uncapped) | **85** | 0.767–0.907 | 84 | 7 |
| **D9 (primary)** | **85** | 0.767–0.907 | **87** | 4 |

D5 shares D4's stored answer in the 3 cases where their contexts are identical, as on the development set. The
`metrics` summary also shows D6 with 1 case. That is not a run: D6 was not answered, and in case-028 its context
equals an answered arm's.

### 5.2 Frozen hypotheses

| Id | Class | Result | Verdict |
| --- | --- | --- | --- |
| H2 | Primary | D9 − C = +0.11, paired 95% interval [+0.02, +0.20], McNemar p = 0.027 (16 vs 5 discordant) | **Holds: D9 is superior to C** |
| H1 | Secondary | D9 − D4 = +0.07, interval [+0.01, +0.13], McNemar p = 0.065 (9 vs 2). Both runs favour D9 (85 vs 78, 87 vs 75) | **Does not hold**: no statistically detectable difference by the pre-registered test |
| H3 | Secondary | Complete multi-evidence coverage: D9 0.732 vs D4 0.500 (56 cases) | Holds |
| H4 | Secondary | Curated citations: 1,202 lines, 0 unresolved, 1 wrong date in 1,328 (0.08%); no answer cites an ID outside its context. **Gold-evidence citations: D9 58 vs D4 68 = 0.85** (run 2: 63 vs 53 = 1.19) | **Does not hold** (one criterion fails on run 1) |
| H5 | Secondary | Median reader tokens D9 8,244 vs C 7,584 (1.087×); median retrieval 180 ms; largest context 19,998 bytes | Holds |

**Reference rule.** D9 was to become the harness reference only if H2–H5 hold. H4 fails on one criterion, so **D9
does not become the harness reference under the frozen rule**. D4 remains the reference.

The failing criterion is a citation count that reverses between runs (0.85, then 1.19). That suggests reader
variance more than a provenance loss. The rule is applied as frozen anyway.

No production default changes. The protocol forbids that on LongMemEval alone.

### 5.3 Secondary and exploratory comparisons

| Comparison | Discordant | McNemar p | Paired 95% interval |
| --- | --- | --- | --- |
| C vs D8 | 3 / 14 | 0.013 | +0.03 to +0.19 |
| D4 vs D8 | 5 / 12 | 0.14 | −0.01 to +0.15 |
| D4 vs D5 | 2 / 4 | 0.69 | −0.03 to +0.07 |
| C vs M | 4 / 9 | 0.27 | −0.02 to +0.12 |
| M vs D8 | 3 / 9 | 0.15 | −0.01 to +0.13 |
| **H6** D8 vs D9 | 5 / 5 | 1.00 | −0.06 to +0.06 |
| **H6** D5 vs D9 | 2 / 7 | 0.18 | −0.01 to +0.11 |

These p values are unadjusted. Across both runs:

- D9 beats D4 on 9 cases in both runs and loses on 2.
- D8 beats C on 11 cases in both runs and loses on 3.

**By stratum** (run 1, correct of total):

| Stratum | n | C | M | D4 | D5 | D8 | D9 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| multi-session | 23 | 7 | 11 | 11 | 13 | 15 | 16 |
| temporal-reasoning | 20 | 15 | 17 | 14 | 15 | 15 | 15 |
| knowledge-update | 15 | 15 | 15 | 14 | 14 | 15 | 14 |
| single-session-user | 14 | 14 | 13 | 12 | 12 | 14 | 13 |
| single-session-assistant | 11 | 11 | 10 | 11 | 11 | 11 | 11 |
| single-session-preference | 8 | 3 | 5 | 7 | 6 | 7 | 7 |
| abstention | 9 | 9 | 8 | 9 | 9 | 8 | 9 |

Almost the whole gain over C is in multi-session questions (+9 for D9) and preference questions (+4). On
single-session and knowledge-update questions, C is already at or near ceiling.

**What the comparisons show.**

- **The per-transcript cap was the bottleneck, as on the development set.** D8 and D9 (uncapped) both beat their
  capped counterparts by 5–7 points.
- **The curated layer added no accuracy.** D8 and D9 tie at 85, with 5 discordant cases each way.
- **The curated layer added provenance.** D9's answers carry 93 valid citations against D8's 36, and curated
  knowledge cites a gold session in 49 cases.

### 5.4 Failure analysis (run 1)

| Arm | Wrong | Gold evidence not retrieved | Partly retrieved | Complete evidence, reader or judge | Abstention |
| --- | --- | --- | --- | --- | --- |
| C | 26 | 10 | 12 | 4 | 0 |
| M | 21 | 4 | 10 | 6 | 1 |
| D4 | 22 | 9 | 11 | 2 | 0 |
| D5 | 20 | 10 | 6 | 4 | 0 |
| D8 | 15 | 1 | 6 | 7 | 1 |
| D9 | 15 | 2 | 10 | 3 | 0 |

- D9's remaining errors are mostly partial retrieval on multi-session questions. Curated text took up to half the
  budget there.
- D8's remaining errors are mostly reader errors with complete evidence. More retrieval would not fix them.
- Answer-term retention in D9's context (100 cases):
  - the answer's words are complete in both curated and transcript text in 22 cases;
  - in transcript text only in 28;
  - in curated text only in 2;
  - in neither in 48 (paraphrased, partial or numeric answers).

### 5.5 Cost, storage, latency and rate limits

**Calls.** 2,988 model calls in all:

| Calls | Model | Count | API-equivalent cost |
| --- | --- | --- | --- |
| Curation | Haiku | 300 | $14.84 |
| Agent queries | Haiku | 100 | $0.03 |
| Answers | Haiku | 1,294 | $1.61 |
| Judgments | Sonnet | 1,294 | $5.29 |
| **Total** | | **2,988** | **$21.77** |

Inference was billed through the subscription, so these figures are the CLI's API-equivalent estimates, not
charges. 6 answer calls were saved by shared identical contexts.

**Ingestion.** A median case has 48 sessions and 598 KB of raw rollout. The atlas generates 570 KB (0.96× raw).
Refresh takes a median 1.6 s (maximum 2.5 s). Curated knowledge adds a median 11 KB. 35 messages were clipped by
condensation across all cases.

**Latency.**

- Median retrieval: C 33 ms, M 45 ms, D4–D9 175–206 ms. The D arms run the CLI and up to 3 agent queries.
- Median answer: 4.8–5.2 s for every arm.

**Rate limits and interruptions.**

- The subscription's 5-hour usage limit stopped the run twice, at 17:37 and at 20:36. 186 and 56 calls were refused
  and later retried.
- The host restarted at about 00:17 and killed the runner. It was resumed at 10:29 from stored results.
- After the last limit reset, about 1,100 calls ran in 35 minutes without hitting the limit again.
- No result was recomputed or overwritten by a retry, because model steps skip stored outputs.

**Deviations from protocol v4.**

1. The `metrics` step crashed on the 5 cases whose reference answer is an integer. It is an analysis helper
   (`failures.term_coverage`). It was fixed (the answer is read as text, with a regression test) after every model
   output was stored. No model input or output depends on it.
2. The isolation gap in case-060 (section 3).
3. Run 2 of C is the stored `Cr` run from phase 2, as on the development set.

## 6. Independent benchmarks

Both pilot protocols were frozen before any model call on either benchmark. Only sampling and deterministic
ingestion had run. The records are `work/phase4/amabench-protocol.json` (SHA-256 `8384db70…`) and
`work/phase4/memorycode-protocol.json` (SHA-256 `3f854446…`). The code they test is commit `56b7bae`. Both pilots
are exploratory: they make no confirmatory claim, and the LongMemEval holdout keeps that role.

### 6.1 AMA-Bench

**Benchmark.** AMA-Bench (arXiv 2602.22769; data and AMA-Hub code under MIT, AMA-Hub at `ddfd319`) pairs 208 real
agent trajectories with 12 open-ended questions each. The six domains are SWE, text-to-SQL, web, open-world tool
use, games and embodied tasks. Question types:

- A: recall and temporal order;
- B: causal and state dependency;
- C: state updating;
- D: state abstraction.

An LLM judge scores the answers yes or no.

**Integration** (`evaluation/amabench`).

- Each trajectory is cut into sessions of 25 steps.
- It is written as Codex-shaped transcripts that the unmodified CLI condenses and indexes.
- Curation uses the production prompts, unchanged.

Two mappings are tested:

- **Native.** Each action is a tool call and each observation a tool output. This is how a coding agent's history
  reaches ResearchAtlas, and production condensation drops tool output.
- **Narrated (diagnostic).** Action and observation are one agent message per step, so condensation keeps the
  observation up to its clip limit.

| Arm | Context |
| --- | --- |
| N | no memory: task and question only |
| F | full raw trajectory in AMA's own format, most recent 400,000 bytes |
| C | BM25 over raw steps (action and observation), 20 KB |
| R8n, R8o | ranked `find` over condensed transcripts, no per-session cap, agent queries, 20 KB, transcripts only (native, narrated) |
| R9n, R9o | the same plus curated knowledge, with D9's allocation |

The judge prompt reproduces AMA-Hub's verbatim, including its last-yes/no rule.

**Sample.** 50 trajectories (seeded, stratified by domain: SWE 10, the other five 8 each), one question of each
type per trajectory: 200 questions.

**Deviations from upstream.**

- One question per call. Upstream's long-context setting answers all 12 in one prompt.
- The judge is Claude Sonnet 5.5, not Qwen3-32B. The AMA-Hub README itself recommends a Claude reference judge and
  reports that the judge choice moves scores by up to 0.16.
- The reader is Claude Haiku 5.5, so published baselines (other backbones) are context, not comparisons.

**Results.** *Pending; see the run status in section 9.*

### 6.2 Coding and research-agent benchmark

**Candidates and feasibility**, checked on 2026-12-10 against the papers, dataset cards and repositories
themselves:

| Benchmark | Public | What a run needs | Decision |
| --- | --- | --- | --- |
| MemDev-Bench (arXiv 2610.27524) | No code or data link in the paper or abstract page | A Claude Code agent solving historical SWE tasks in Docker in order, then the base task | Unavailable |
| SWE-ContextBench (arXiv 2602.08316) | Yes: HF `jiayuanz3/SWEContextBench` (MIT on the card), GitHub evaluation code | An agent must first solve experience tasks to create the memory (no trajectories are shipped), then related tasks, scored by SWE-bench tests in pre-built Docker images | Deferred: see below |
| VibeMemBench (arXiv 2609.23570) | Yes (Apache-2.0) | Executable resolution of 111 SWE targets with multi-GB Docker images per target; no question set | Deferred: same blockers |
| SWE-Bench-CL (arXiv 2507.00014) | Yes (MIT) | Docker SWE-bench harness and agent runs | Deferred: same blockers |
| DreamBench-SWE (arXiv 2608.20664) | Hidden oracles not public | — | Unavailable |
| **MemoryCode** (arXiv 2502.13791) | **Yes (Apache-2.0)** | Text-only dialogues, deterministic regex scoring, no Docker | **Run** |

The Docker-based benchmarks are blocked by three things:

1. **Docker.** The Docker daemon is not running on this machine, and Docker is not integrated with WSL, where the
   suite runs.
2. **Uncontrolled agent calls.** Each task needs a multi-turn coding agent with tools. That cannot run under the
   tool-less, single-turn isolation used everywhere else.
3. **Subscription capacity.** It is already the binding constraint: one 5-hour window allowed about 330 Haiku calls.

None of these is a hard impossibility. SWE-ContextBench Lite (300 experience and 99 related tasks) is the next
step. It needs Docker Desktop with WSL integration, an agent runner, and capacity for at least two agent runs per
related task (with and without the atlas built from the experience runs). It is recommended in section 8.

**MemoryCode.** MemoryCode (`1ab87e1`) has 360 synthetic mentor dialogues of 1–100 sessions, published by a third
party.

- The mentor introduces coding conventions (naming prefixes, decorators, docstrings, imports) and later updates some
  of them, among unrelated filler topics.
- After the last session, the mentee writes code for tasks that never mention the rules. Upstream regexes check
  every latest instruction.
- **The set of rules that apply is stated in no single session.** Following it requires knowledge consolidated
  across sessions, which is the synthesized-knowledge test the brief asks for.

**Integration** (`evaluation/memorycode`).

- Each session becomes one transcript: the mentor as the user, the mentee as the assistant.
- The unmodified CLI ingests the transcripts, and curation uses the production prompts.

| Arm | Context |
| --- | --- |
| N | no history |
| F | full history, upstream prompt verbatim |
| C | BM25 over raw turns with the task as query, 20 KB |
| R8 | ranked `find` over condensed sessions, no per-session cap, agent queries, 20 KB transcripts |
| R9 | R8 plus curated knowledge, D9's allocation |
| K | curated knowledge only (INDEX.md and knowledge files, 20 KB), as an agent that reads the atlas first |

**Checks.**

- The history preamble is identical to upstream's. It is checked against text extracted from the upstream source.
- The scorer reproduces upstream `compute_score` with 0 mismatches on all 20,910 published model outputs.
- The five published baselines (GPT-4o, Command R+, Llama 3.1 8B/70B/405B with full history) are scored on the same
  sampled tasks, as context.

**Sample.** 35 dialogues: 5 at each of 10, 15, 20, 30, 40, 50 and 100 sessions, with up to 4 history tasks each,
for 140 tasks.

**Deviations from upstream.**

- Memory arms say "This is what your memory returned about earlier dialogues" instead of "This is a thread of
  dialogues".
- The temperature cannot be set through the CLI (upstream uses 0).
- 4 sampled tasks per dialogue, not all.

**Analysis.**

- Per arm: the mean instruction score and the share of tasks with every instruction followed.
- Paired differences use a dialogue-cluster bootstrap and exact McNemar on all-followed, for K vs F, R9 vs R8,
  R9 vs C, K vs N and F vs N.

**Results** (140 tasks, 35 dialogues; `work/memorycode/pilot/metrics.json`). The score is the mean share of
applicable latest instructions followed. "All" counts tasks with every instruction followed.

| Arm | Score | All | All, Wilson 95% | Median input tokens |
| --- | --- | --- | --- | --- |
| N (no history) | 0.015 | 0/140 | 0.00–0.03 | 869 |
| C (BM25 over raw turns, task as query) | 0.390 | 5/140 | 0.02–0.08 | 1,676 |
| R8 (ResearchAtlas transcripts) | 0.581 | 20/140 | 0.09–0.21 | 7,993 |
| R9 (R8 plus curated knowledge) | 0.658 | 35/140 | 0.19–0.33 | 8,696 |
| K (curated knowledge only) | 0.662 | **42/140** | 0.23–0.38 | 5,687 |
| F (full history) | **0.805** | **52/140** | 0.30–0.45 | 24,523 |

The published full-history outputs, scored on the same 140 tasks, are context only (different models and dates):

| Model | Score | All |
| --- | --- | --- |
| GPT-4o | 0.376 | 8/140 |
| Llama 3.1 405B | 0.248 | 0/140 |
| Llama 3.1 70B | 0.165 | 1/140 |
| Llama 3.1 8B | 0.144 | 1/140 |
| Command R+ | 0.129 | 0/140 |

Paired comparisons (difference in mean score with a dialogue-cluster bootstrap 95% interval; exact McNemar on "all"):

| Comparison | Score difference | 95% interval | "All" discordant | McNemar p |
| --- | --- | --- | --- | --- |
| R8 → R9 (what curated text adds) | +0.077 | +0.017 to +0.142 | 8 / 23 | 0.011 |
| C → R9 | +0.269 | +0.180 to +0.354 | 2 / 32 | < 0.001 |
| N → K | +0.647 | +0.531 to +0.756 | 0 / 42 | < 0.001 |
| F → K | −0.143 | −0.249 to −0.042 | 21 / 11 | 0.11 |
| F → R9 | −0.147 | −0.224 to −0.069 | 26 / 9 | 0.006 |
| K → R9 | −0.003 | −0.067 to +0.063 | 17 / 10 | 0.25 |

What the pilot shows (exploratory):

- **Curated knowledge carries knowledge stated in no single session.**
  - Adding it to the same retrieval (R8 → R9) raises the share of fully compliant code from 14% to 25%.
  - Knowledge alone (K) is the best memory arm on that measure, with 35% less input than R9.
  - This is the first benchmark in the study where the curated layer measurably improves answers. On LongMemEval it
    did not.
- **Retrieval by the task text fails.** BM25 with the task as query (C) finds few rules, because the task never
  mentions them. ResearchAtlas's agent-written queries do better, but still trail curated text.
- **Full history still wins at these lengths.** The median full history is 73 KB, so it fits the reader's context.
  Memory pays off only where history outgrows the context. This pilot does not reach that point.

**Score by number of sessions:**

| Sessions | F | R8 | R9 | K |
| --- | --- | --- | --- | --- |
| 10 | 0.81 | 0.58 | 0.78 | 0.91 |
| 15 | 0.94 | 0.68 | 0.79 | 0.79 |
| 20 | 0.86 | 0.84 | 0.87 | 0.93 |
| 30 | 0.80 | 0.72 | 0.78 | 0.83 |
| 40 | 0.77 | 0.55 | 0.72 | 0.86 |
| 50 | 0.72 | 0.46 | 0.47 | **0.13** |
| 100 | 0.73 | 0.24 | 0.20 | **0.19** |

**Failure analysis: the curator refuses non-research material.**

- Up to 10 sessions, curation is one initial-build call.
- Beyond that, the production pipeline first extracts claims. 12 of the 35 claim-extraction replies opened with a
  refusal:
  - most because the dialogues "are not the research-data material the prompt was written for";
  - one because it "has no file-writing tools", an artefact of replaying curation as a text-only call.
- 8 of those 12 still delivered claims. 4 delivered none:
  - 3 of the 5 fifty-session dialogues, where K scores 0.00, 0.01 and 0.00;
  - 1 hundred-session dialogue.
- At 100 sessions, the rules are scattered over 109 sessions in one 300 KB claim batch, and both retrieval (R8 0.24)
  and curation (K 0.19) lose most of them. Full history keeps 0.73.

The curation prompts are written for research projects: datasets, experiments, paths. Knowledge outside that schema,
here coding conventions, is refused or dropped. That limits domain generality, not retrieval.

**Cost.**

- 70 curation calls ($1.19 API-equivalent) and 140 query calls.
- 840 answer calls: N $0.05, C $0.14, R8 $0.32, R9 $0.34, K $0.27, F $1.12.
- Median ingest: 1.1 s per dialogue. Raw dialogue: 150 KB; condensed: 96 KB; knowledge: 12 KB.
- No reply had an identifier redacted.

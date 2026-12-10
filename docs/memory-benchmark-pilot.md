# LongMemEval pilot: ResearchAtlas against matched baselines

This is a bounded pilot. It covers a 10-case Oracle run and a stratified 50-case run on the cleaned LongMemEval-S release. It answers two questions. First, how does ResearchAtlas's memory pipeline compare with no memory, raw history and standard retrieval under one fixed reader? Second, where does it lose the evidence? It is not a leaderboard result. The harness, protocol deviations and raw outputs are described below so that every number can be regenerated or audited. Read it with the [architecture audit](memory-architecture-audit.md) and the [benchmark review](memory-benchmark-literature.md).

> **Phase 2 corrections (2026-12-10).** See [memory-retrieval-phase2.md](memory-retrieval-phase2.md). The numbers below are unchanged and frozen. Two of their interpretations need qualifying.
> 1. The harness's D and D0 retriever silently dropped any session whose best `find` line was in the transcript header. That cost about 0.06 (D) and 0.10 (D0) of the gold-turn recall attributed below to production `find`. Without the artifact, D0-style retrieval recovers 0.694, not 0.599.
> 2. The "calls are not hermetic" limitation has a cause. Calls inherited the parent agent session's environment, and the Claude CLI attaches the signed-in account's email to every prompt. One curator reply that quoted it (case-044 `claims-1.json`) was removed, and a tombstone keeps `failures.json` reproducible.
> With ranked, multi-hit `find`, the D pipeline reached 37/50 on these same cases. These cases are now a development set.

## Headline

On S (n=50, one run per arm, same reader, same judge):

| Arm | What the reader sees | Correct | 95% Wilson CI |
| --- | --- | --- | --- |
| A | No history | 5/50 (10%) | 4–21% |
| B | Full as-of history, about 176k input tokens | 46/50 (92%) | 81–97% |
| B20 | Most recent 20 KB | 8/50 (16%) | 8–29% |
| C | BM25 over user/assistant rounds, 20 KB | 38/50 (76%) | 63–86% |
| D | ResearchAtlas proxy: curated knowledge plus `find` over condensed sessions, 20 KB | 29/50 (58%) | 44–71% |
| D0 | `find` over condensed sessions only, no curation, 20 KB | 26/50 (52%) | 39–65% |

C beats D on 13 cases and D beats C on 4. The exact McNemar p is 0.049, which is borderline for a single stochastic run. D beats D0 on 5 cases and D0 beats D on 2 (p = 0.45), so the curated layer gave no detectable benefit. Full-context reading beats every budgeted arm, but its answer calls cost about 100 times as much ($12.37 vs about $0.10 per 50 questions).

**Most of the gap between D and C is lost at retrieval. Condensation and the curated layer are not the cause.** Without any model calls, BM25 over ResearchAtlas's own condensed messages recovers 0.852 of gold turns on S. C's BM25 over raw rounds recovers 0.792, and `find` as configured in D0 recovers 0.599. Three factors each contribute part of the loss:

| Change | Gold-turn recall |
| --- | --- |
| Starting point: `find` as configured in D0 | 0.599 |
| Return every matching message instead of one per session | 0.667 |
| Choose the 4 rarest question terms, not the 4 longest | 0.767 |
| Replace AND-substring matching with BM25 | 0.852 |

The first factor is production behaviour. The second is this harness's query heuristic, not ResearchAtlas: in production an agent writes the query. The third is the production matching rule.

These are retrieval-recall results only. No arm has been answered with the improved retrievers. The curated knowledge rarely held the answer, because the production curation prompts are written for research projects and treat personal facts as low priority or skip them.

## What was run

| Item | Setting |
| --- | --- |
| Data | `xiaowu0162/longmemeval-cleaned` at revision `98d7416c`; `longmemeval_oracle.json` and `longmemeval_s_cleaned.json`. Stored under `work/longmemeval/inputs/`, which is gitignored. |
| Case selection | Stratified sample with fixed per-stratum quotas set in code, seed `researchatlas-lme-pilot-20261209-v1`. The S sample excludes the Oracle question IDs (`--oracle-manifest`), and each abstention question stays in the same split as its answerable twin. `manifest.json` records the dataset SHA-256 and the case list. The realized per-stratum counts are in the tables below. |
| Reader | `claude-haiku-5-5` via the Claude CLI. No tools, `--effort low`, one turn, `--setting-sources=`, no session persistence, and one shared answer system prompt for all arms. Each call checks the reported assistant model. Budget caps are $0.035 per call, or $0.60 for B and for curation. |
| Judge | `claude-sonnet-5-5` using the pinned upstream type-specific rubric (`get_anscheck_prompt` at LongMemEval `9e0b455f`). The rubric is loaded from the upstream source by AST so the prompt text is identical. |
| Budget | Arms B20, C, D and D0 get the same 20,000-byte UTF-8 context cap. D splits it: raw session hits get at most half, curated sections the rest. |
| Chronology | Each case sees only sessions dated on or before the question **day** (see the next section). Sessions are rendered in time order after ranking. |
| Leakage controls | `answer`, `answer_session_ids`, `has_answer` and the `_abs` suffix go only to the scorer. Exported rollouts use fresh synthetic IDs. A unit test asserts that none of these strings reach the ingested files. Each case has its own atlas home. Every CLI call runs tool-less in one shared, empty working directory (`work/longmemeval/inference-empty`), so a call sees only its own prompt text. |
| D curation proxy | A tool-less, single-turn Haiku call per stage replays the production prompts. Up to 10 sessions and 300 KB go to `initial-build.md` directly. Above that, sessions are split into batches of at most 300 KB for `claim-extraction.md`, then `digest.md` if there are 3 or more batches, then `initial-build.md`. Every S case produced exactly 2 batches, so **the digest stage was never exercised**. Oracle cases took the direct path with no claims stage. ResearchAtlas then runs `refresh --no-verify-cited` and `mark-reviewed`. |
| D query | The harness takes the 4 longest non-stopword question terms. It runs one AND search on the first two terms, then one search per term, over knowledge and sessions. This is a harness heuristic. The production workflow leaves query formulation to an agent. |

### Deviations from the official protocol

1. **Judge model.** The official judge is GPT-4o (`gpt-4o-2024-08-06`, temperature 0). No OpenAI key was available, so a Claude Sonnet judge applied the identical rubric text. `--judge official` is implemented but has not been run. Absolute accuracy is not comparable to published numbers. Comparisons between arms share the same judge.
2. **Verdict parsing changed after results were seen.** The strict parser accepted only an exact `yes`/`no`. Two Sonnet replies began "No." and then gave a rationale (case-015 D, case-028 B), so they were left unscored. The parser now reads the leading yes/no word. That affects only these two verdicts, both "No", which matches the official script's `'yes' in response` rule. The raw judge files are unchanged.
3. **Day-level cutoff.** In the cleaned release, session times are only consistent with question times at day granularity. 43 Oracle rows and 76 S rows have a session later on the question day, and in 44 S rows that session is gold evidence. A minute-level as-of cutoff would delete evidence the reference depends on. The cutoff is therefore day-level, and minute-level is reported only as a sensitivity check.
4. **ResearchAtlas is approximated, not run as in production.** Production curation is an agent with file tools reading transcripts and primary artifacts. Here a tool-less model receives the files inline. See the curator compliance results below.
5. **Smaller sample and one run per arm.** Official evaluation uses all 500 questions. No variance estimate exists. A pre-fix Oracle run (D 8/10, but B only 7/10) used a different harness, so it is not a repeat measurement.
6. **Abstention as a sampling stratum.** Upstream `print_qa_metrics.py` keeps `_abs` questions inside their `question_type` and also reports them as a separate pool. The pilot sampled abstention as its own stratum, and the stratum tables below show it separately. The official-grouping table recomputes upstream's grouping.

## Oracle (n=10)

| Arm | Correct | Gold-turn recall | Median context |
| --- | --- | --- | --- |
| A | 2/10 | 0 | 0 B |
| B | 10/10 | 1.000 | 28 KB |
| B20 | 7/10 | 0.685 | 17 KB |
| C | 9/10 | 0.926 | 19 KB |
| D | 6/10 | 0.519 | 8 KB |
| D0 | 4/10 | 0.519 | 5 KB |

Oracle histories hold only evidence sessions, so this mostly tests the reader and the condensation. D's misses were: one temporal case with partial retrieval; one abstention case where D answered with baseball counts; and one preference and one "how many bikes" case where the curated layer pointed at the right session but the gold turn was not retrieved. The earlier pre-fix run (D 8/10, B 7/10) is kept in `work/longmemeval/oracle/` for audit. It is not used for conclusions.

## S (n=50) by stratum

| Stratum (n) | A | B | B20 | C | D | D0 |
| --- | --- | --- | --- | --- | --- | --- |
| abstention (5) | 5 | 5 | 5 | 5 | 5 | 5 |
| knowledge-update (7) | 0 | 7 | 1 | 7 | 6 | 6 |
| multi-session (12) | 0 | 9 | 0 | 6 | 7 | 5 |
| single-session-assistant (6) | 0 | 6 | 1 | 6 | 1 | 1 |
| single-session-preference (4) | 0 | 3 | 0 | 1 | 2 | 2 |
| single-session-user (7) | 0 | 7 | 0 | 7 | 6 | 6 |
| temporal-reasoning (9) | 0 | 9 | 1 | 6 | 2 | 1 |
| **total (50)** | **5** | **46** | **8** | **38** | **29** | **26** |

### Official-protocol metrics (S)

Upstream reports three QA numbers: overall accuracy, task-averaged accuracy over the six question types (with `_abs` questions kept inside their type), and abstention accuracy. Those are the official metrics. Everything else in this report is supplementary: per-stratum counts, evidence recall, citations, curation survival, cost and latency. Upstream's retrieval metrics (recall@k and NDCG over ranked sessions or rounds) do not apply directly, because these arms return a budgeted context rather than a ranked list. Gold-turn recall within the context is used in their place.

| Arm | Overall | Task-averaged | Abstention (n=5) |
| --- | --- | --- | --- |
| A | 0.10 | 0.075 | 1.00 |
| B | 0.92 | 0.925 | 1.00 |
| B20 | 0.16 | 0.142 | 1.00 |
| C | 0.76 | 0.753 | 1.00 |
| D | 0.58 | 0.551 | 1.00 |
| D0 | 0.52 | 0.510 | 1.00 |

These scores use the Sonnet judge, so they are not official scores (deviation 1).

Of the 13 cases C won, 5 are single-session-assistant, 4 temporal, 2 multi-session, 1 knowledge-update and 1 single-session-user. Of the 4 D won, 3 are multi-session and 1 preference. All arms pass the 5 abstention cases, including no-memory. This sample cannot tell a memory that knows what is missing from a reader that declines by default.

### Evidence, citations, cost and latency (S)

| Arm | Turn recall | Session recall | All gold turns | Median input tokens | Median query | Answer $ (50) | Citations valid / to gold |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A | 0 | 0 | 0 | 1,119 | — | 0.02 | — |
| B | 1.000 | 1.000 | 1.00 | 175,954 | — | 12.37 | 40/40, 21 |
| B20 | 0.056 | 0.044 | 0.04 | 7,607 | <1 ms | 0.11 | 3/3, 0 |
| C | 0.792 | 0.878 | 0.69 | 7,946 | 44 ms | 0.12 | 8/8, 4 |
| D | 0.577 | 0.760 | 0.40 | 5,712 | 81 ms | 0.10 | 31/31, 26 |
| D0 | 0.599 | 0.824 | 0.42 | 7,070 | 91 ms | 0.11 | 18/18, 13 |

Recall is measured over the eligible annotated `has_answer` turns. D's linked-session recall, which also counts sessions cited by the curated sections, is 0.838. The curated layer often points to the right session without carrying the answer turn. No citation in any arm pointed outside its context. D cites most often, and 26 of its 31 citations land on gold evidence.

Ingestion for D, per S case (median): 0.60 MB of exported raw history; 569 KB of condensed sessions plus index; 10.6 KB of curated knowledge; 2.5 s for `refresh`; 3 curation calls; 109 s and $0.21 of curation (total $10.87 for 50 cases, max $0.31). Judge cost was about $0.26 per arm per 50 cases. Dollar amounts are the CLI's reported API-equivalent cost.

### Minute-level cutoff sensitivity (S, prepared, not answered)

Under a minute-level cutoff, gold-turn recall becomes 0.057 for B20, 0.799 for C and 0.613 for D0. Four of the 50 S cases lose gold evidence, all of them temporal-reasoning. The retrieval ordering of arms does not change. Answering the minute-level contexts was not run.

## Failure analysis by stage

`python -m evaluation.longmemeval.failures <run>` labels each wrong answer by the first stage that lost the annotated evidence. The labels are a triage heuristic. Representative failures were read by hand, and the stage assignments below are based on that reading.

| Arm | Retrieval miss | Retrieval partial | Curated pointer only | Reader / reasoning | Other |
| --- | --- | --- | --- | --- | --- |
| B (4 wrong) | — | — | — | 4 | — |
| C (12) | 5 | 5 | — | 2 | — |
| D (21) | 6 | 9 | 4 | 2 | — |
| D0 (24) | 10 | 12 | — | 2 | — |

No D failure was caused by condensation truncating a gold turn. 16 turns across the 50 S histories were clipped by message-length caps, none of them gold.

**Extraction and consolidation.** Every D knowledge base uses the research schema: `INDEX.md`, `datasets.md`, `decisions.md`, `experiments.md` and `open_questions.md`. Personal facts are largely filed as low priority. In case-029 the whole knowledge base describes a groundwater-classification paper from a distractor session, and "Paris", the current answer, is absent. The loss between stages was estimated with a token heuristic: whether every non-stopword token of the reference answer appears as a whole token in the stage's text. The heuristic is rough in both directions. A numeric answer can match an unrelated date or count, and a long reference rarely matches in full. It covers the 41 S cases whose reference is an answer string, which excludes abstention and preference.

| Stage | Answer fully present, all 41 | Excluding the 10 cases with a curator refusal |
| --- | --- | --- |
| Claims batches (after extraction) | 18/41 | 14/31 |
| Curated knowledge pages (after initial build) | 8/41 | 6/31 |

Claims kept single-session-user answers in 5/7 cases, but the knowledge pages kept 1/7. For temporal reasoning the figures are 4/9 and 1/9. On this heuristic, extraction already misses more than half of the answers, and the build keeps fewer than half of those it received. The research-scoped prompts explain this better than any defect in consolidation, and production would make the same choice on non-research history.

**Curator compliance.** Of 100 S claims batches, 71 were compliant and 16 opened with an "I can't write files" preamble before giving valid claims. The other 13 batches, in 12 cases, failed the gate. The 5 read by hand were real refusals, declining because there were no file tools. In 11 cases the curated layer was still built from the other batch. In case-024 both batches refused, so its build saw only the refresh report and refusal text. The refusals do not explain D's deficit: D was 10/12 on refusal cases and 19/38 on the others.

The 17 flags in `curation.json` were computed with a citation gate that wrongly rejected `[codex_<id> <date>]`. The gate is fixed. `failures.py` recomputes the classification from the saved replies and writes it to `failures.json` as `curator_batches` and `curator_refusal_cases`.

**Retrieval.** This is the main loss. The deterministic ablation (`python -m evaluation.longmemeval.retrieval_ablation <run>`) holds the 20 KB budget fixed:

| Retriever | S turn recall | S all gold turns | Oracle turn recall |
| --- | --- | --- | --- |
| C: BM25 over raw rounds | 0.792 | 0.69 | 0.926 |
| D0: `find`, one hit per session (production) | 0.599 | 0.42 | 0.519 |
| `find`, every matching message | 0.667 | 0.60 | 0.852 |
| `find`, every matching message, 4 rarest in-corpus terms | 0.767 | 0.67 | 0.685 |
| BM25 over condensed messages | **0.852** | **0.80** | 0.907 |

Condensation is not the bottleneck, because BM25 over the condensed messages beats BM25 over raw rounds. On S, the loss divides between the three factors in the headline. One hit per session is production behaviour. The query heuristic belongs to the harness. AND-substring matching is production behaviour.

The heuristic matters most for single-session-assistant questions, where the longest words are often conversational: "discussed", "provided", "earlier", "recommended", "wondering", "previous", "through". Picking the rarest terms instead ("hostel", "soviet", "cartoon", "indie") lifts that stratum's recall from 0.33 to 0.83. Rarity selection is not reliable on its own: on the much smaller Oracle corpora it drops recall from 0.852 to 0.685. BM25 is the only retriever that does well on both. It also leads on temporal questions (0.84, against 0.62 for any AND rule), because those need two separately worded facts, and every AND search needs all its terms in one message.

**Temporal reasoning and supersession.** D answered 2/9 temporal cases, against 6/9 for C and 9/9 for B. Most temporal misses had one of two gold turns, so the reader had only half of the date pair it needed (case-026, -033, -045, -049, -050). In knowledge-update case-029, D surfaced the older Hawaii trip and an assistant turn about Paris, but not the user turn saying the trip had happened, so it answered with the outdated value. Nothing in `find` or the curated layer marks one value as superseding another. The architecture probes confirm this: a reviewed, contradicting session leaves curated knowledge unchanged, and both remain searchable.

**Reader.** All arms share the same reader failures: a total that undercounts (case-016 dinner parties, case-048 kitchen items), and an answer that hedges between two counts (case-013). B's four misses are reader or evaluation cases. Case-028 ("last Thursday" from a Tuesday question date) has a reference of $0.75. B reasoned that the user's "last Thursday" was a week earlier than the question's "last Thursday" and declined to commit. Arguably the label, not the reader, is wrong here.

**Evaluation method.** The judge is not the official one. Preference references are rubric descriptions, which the judge applies strictly: case-015 and case-025 were marked wrong for generic advice. The term-coverage triage originally used substring matching, which counted "paris" inside "comparison", and now uses whole tokens. A no-memory reader passes all abstention questions, so the abstention score cannot separate memory quality.

## Prioritized hypotheses for the next phase

Each experiment holds the reader, judge, budget and case set fixed and changes one variable. They are listed in order of expected impact relative to cost.

| # | Hypothesis | Evidence | Controlled experiment | Cost and regression risk |
| --- | --- | --- | --- | --- |
| 1 | Ranked message retrieval (BM25 or a hybrid) over condensed sessions would close most of the D–C gap | Deterministic recall 0.852 vs 0.599; the only retriever that does well on both S and Oracle. Part of the measured gap belongs to the harness query heuristic, and an agent-written query may recover some of it | Add a ranked mode to `find` behind a flag, keeping AND-substring as the default. Rerun D0 and D on the same 50 cases, then McNemar against the current D | Low cost, stdlib only. Risk: exact path and ID lookups may rank lower, so keep the AND mode and add path-lookup regression tests |
| 2 | Retrieving several hits per session matters even without re-ranking | 0.599 → 0.667 on S, 0.519 → 0.852 on Oracle | Make `find_sessions` return up to *k* messages per session; rerun D0 | Very low cost. Risk: noisier output for agents; cap *k* |
| 3 | The curation prompts' domain scope, not consolidation itself, is why curated knowledge lacks answers | 18/41 answers in claims vs 8/41 in knowledge; research-only file schema | Run one experiment-only prompt variant that keeps user facts and preferences with the same citations. Measure claims→knowledge survival and D accuracy. Do not ship this as the production default | Moderate cost (about $11 per 50 cases). Risk: tuning prompts to the benchmark, so keep it as an experiment-only switch |
| 4 | Time-aware retrieval (date-anchored expansion around the hit, or an as-of filter) would help temporal questions | Temporal 2/9 for D; the reader usually received only one of a date pair | Expand retrieval to date-adjacent sessions for questions with a temporal expression, holding the budget fixed | Low to moderate cost. Risk: budget spent on adjacent noise |
| 5 | Explicit supersession (a validity field on curated entries, or a newest-first tie-break) would reduce outdated answers | Case-029; probes show contradicting reviews leave knowledge unchanged | Use MemoryAgentBench FactConsolidation with periodic refresh checkpoints rather than LongMemEval | Moderate cost. This is where Graphiti's or Mem0's update logic would be tested. It does not justify a graph store until the ranking fixes above have been measured |
| 6 | A raw fallback (curated first, BM25 raw second) is never worse than D0 | D linked recall 0.838 vs turn recall 0.577 | A D variant with the curated half plus ranked raw for the other half | Low cost |
| 7 (deferred) | Karpathy-style LLM-wiki maintenance, with pages updated and contradictions linted at every ingest instead of one retrospective build, would keep current facts current | Indirect only: case-029, and probes in which review leaves knowledge unchanged. The pilot ran a single build, so it cannot test incremental maintenance | Replay the history in time order with refresh plus incremental update at fixed checkpoints, then compare against one retrospective build with the same reader and sources (MemoryAgentBench FactConsolidation) | High cost: one curator call per checkpoint. Risk: each update can compound earlier mistakes, so keep raw fallback |
| 8 (deferred) | Matt Pocock-style domain modeling, with a canonical glossary and aliases, would reduce lexical misses | Indirect: the query-term ablation shows lexical choice matters. But LongMemEval misses are vocabulary mismatches between the question and casual chat, not project jargon | Add a glossary-expanded query arm on real research histories or the AMA-Bench software subset, where a project vocabulary exists | Moderate cost. Risk: a closed vocabulary hides new concepts, so keep an open fallback search. Not testable meaningfully on LongMemEval |

Graph memory, a glossary or domain model, and LLM-wiki-style incremental maintenance are not supported by this evidence as the next step. The measured losses are lexical ranking, one hit per session, and research-scoped curation. None of these needs a graph to fix. They become worth testing after hypotheses 1–3 have been run, on benchmarks with real supersession (MemoryAgentBench) and with research and software artifacts (AMA-Bench software subset, VibeMemBench).

## Full-benchmark cost estimate (not launched)

Linear extrapolation from S pilot costs to all 500 S questions:

| Component | Estimated cost | Estimated wall time |
| --- | --- | --- |
| D curation | about $109 | about 2.5 h at 6 workers, plus usage-limit pauses |
| B full-context answers | about $124 | about 1 h |
| A, B20, C, D, D0 answers | about $5 | under 1 h |
| Judge (6 arms) | about $16 | about 1 h |
| **Total** | **about $255** | **half a day including retries** |

The official GPT-4o judge would add OpenAI cost and needs a key. M (about 1.5M tokens per question) would make B infeasible on this reader, and its curation cost would scale with the number of sessions. Run hypotheses 1–2 on the existing 50 cases (about $1 in answer and judge calls, no curation needed) before any 500-case run.

## Reproduce

All data and outputs live under `work/longmemeval/`, which is gitignored. Commands run from the repository root:

```
# data: download longmemeval_oracle.json and longmemeval_s_cleaned.json (cleaned release, revision 98d7416c)
#       into work/longmemeval/inputs/; clone LongMemEval at 9e0b455f into work/longmemeval/upstream/
W=work/longmemeval
python -m evaluation.longmemeval prepare oracle $W/inputs/longmemeval_oracle.json $W/oracle2
python -m evaluation.longmemeval prepare s $W/inputs/longmemeval_s_cleaned.json $W/s2 --oracle-manifest $W/oracle2/manifest.json
python -m evaluation.longmemeval prepare s $W/inputs/longmemeval_s_cleaned.json $W/s-minute --cutoff minute --oracle-manifest $W/oracle2/manifest.json
python -m evaluation.longmemeval run answer work/longmemeval/s2 --workers 6        # includes D curation
python -m evaluation.longmemeval run judge  work/longmemeval/s2 --workers 6        # --judge official for GPT-4o
python -m evaluation.longmemeval metrics work/longmemeval/s2
python -m evaluation.longmemeval.failures work/longmemeval/s2
python -m evaluation.longmemeval.retrieval_ablation work/longmemeval/s2
python -m evaluation.longmemeval.probes work/longmemeval/architecture-probes
python -m unittest evaluation.longmemeval.test_pilot
```

`failures.py` writes the official grouping, the curator compliance classification and the claims-to-knowledge survival to `<run>/failures.json`. `retrieval_ablation.py` writes `<run>/retrieval-ablation.json`, including the terms chosen for each case. `run` is resumable. Existing answers and judgements are skipped, so a run stopped by usage limits can be restarted. Use `python -m evaluation.longmemeval <command> --help` for the exact flags. Every case directory keeps:
- `question.json`, `reference.json` and `contexts.json` (plus `context-D.json`);
- `answer-<arm>.json` and `judge-<arm>-<model>.json` with full CLI events and usage;
- the complete atlas home, including each curation call in `atlas/curation-calls/`.

## Limitations and blockers

- **Sample size and variance.** One run per arm on 50 cases. Only differences of the size of C vs D are near significance. D vs D0 is not.
- **Proxy fidelity.** The D curator is a tool-less model replaying prompts written for an agent with file access. 13/100 batches refused for that reason. A production run with file tools may curate differently, but probably not more domain-neutrally, given the prompts' priorities.
- **Query heuristic.** D and D0 depend on the harness's term choice. On S, about 0.10 of the 0.25 recall gap between `find` and BM25 is term selection. An agent that writes its own queries could recover part of it, and that has not been measured.
- **Calls are not hermetic.** Despite `--setting-sources=` and a replaced system prompt, the Claude CLI added environment context to calls. One curator reply quoted an injected account notice and another referred to the Windows working directory. The effect applies to all arms alike and was not measured. A direct API harness would remove it.
- **Judge.** No OpenAI key, so the official judge was not run.
- **Account and runtime.** The CLI sign-in used for these runs ends between 2026-12-12 and 2026-12-15. Repeated 5-hour usage limits interrupted runs, and resuming was safe. One "Haiku 5.5 can't help with this" API refusal (case-004 D) succeeded on retry.
- **Benchmark validity.** LongMemEval is personal-assistant chat. It does not test artifact recovery, experiment status, or code and data provenance, which ResearchAtlas is built for. Strong results here would not establish research-memory quality, and weak results partly reflect domain mismatch.
- **Platform.** On Windows the production test suite has 61 failures and 1 error (46 in POSIX-path harvesting, 1 symlink privilege). Path verification fails with a WSAStartup error. None of this touches the LongMemEval path, but it limits the probe coverage.

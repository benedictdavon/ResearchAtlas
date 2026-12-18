# ResearchAtlas | Plan for four public memory experiments

12 December 2026 • Planning only • Baseline branch `research/long-term-memory-baseline`, HEAD `76061b0` plus the local reliability changes. Freeze the actual source tree before the first experiment.

## Decision

Start with **E3, context allocation**. It has a directly measurable failure and a cheap, model-free test. Then test **E2, action and observation retrieval**, and **E4, instruction memory**, independently. Build **E1, task-aware selection**, last. Keep an individual improvement even if routing adds no value. Leave production defaults alone throughout the experiments.

Aim for every task correct, every applicable instruction followed, every material claim supported and zero isolation failures. Track distance from 100% separately for each measure. A perfect score on one sample cannot establish perfection on unseen projects. A wrong answer with complete evidence needs a different experiment from a missing source.

## What the results support

The 440 public tasks below are now **diagnostic data**. The previous replay re-extracted the public sessions, measured retrieval and rescored stored predictions. All 1,420 paired contexts matched between the audited commit and the reliability update, so that route saved zero additional context tokens. Of those contexts, 64 AMA comparisons across cases 031–034 differed from historical reader inputs in whitespace or displayed line numbers. The accuracy figures below describe the archived predictions. No new reader or judge ran for this plan.

The harness calls ranking and packing functions directly. The separate CLI experiment with `--open` saved 5.19% versus manually opening the first section and used 12.16% more than snippets alone. The 37.1% synthetic workflow saving is a separate result. Keep those denominators separate.

| Public sample | Observed outcome | Best immediate question |
| --- | --- | --- |
| LongMemEval-S, 100 questions | Combined D9 and transcript-only D8 each answered 85 correctly. Each won 5 that the other lost. Raw BM25 got 74. | Can we preserve useful notes while recovering the displaced turns? |
| AMA-Bench, 50 trajectories × 4 questions | Native combined R9n got 59/200, native transcripts R8n 58, narrated R9o 56, narrated R8o 63, raw step search C 80 and capped history F 94. | Does the loss come from discarding observations, grouping actions or choosing the wrong steps? |
| MemoryCode, 35 dialogues × 4 tasks | R9 averaged 65.8% compliance with 35 perfect tasks. Curated K got 66.2% and 42 perfect. Transcript R8 got 58.1% and 20 perfect. Full history F got 80.5% and 52 perfect. | Which rules disappeared, which were superseded, and which did the reader see but fail to follow? |

### Failure audit

**LongMemEval.** I reconstructed the D9 selection on all 18 questions with incomplete annotated evidence and checked the final ordered turn IDs against the saved contexts. All 28 missing turns had source mappings. Among the 15 incorrect answers, 10 had partial evidence, 2 had none and 3 had every eligible annotated turn. Seven errors were multi-session and five were temporal.

| First observed failure for a missing turn | Across 18 incomplete cases | Among 12 incorrect, incomplete cases | Test |
| --- | ---: | ---: | --- |
| Ranked and included by D8, displaced in D9 | 13 | 9 | E3, vary the notes allowance |
| Ranked but left out under both policies | 12 | 7 | E3, diversify and measure the cutoff |
| Absent from the candidate list | 3 | 3 | E1, repair query coverage |
| Total missing turns | 28 | 19 | Count unique turn IDs per question |

D8 recovered complete evidence on seven additional questions. Five had been wrong under D9, and only two of those five were correct under D8. Coverage alone is insufficient. D9 also changed verdict on 4/100 identical contexts in the repeat run. Inspect cases 003, 004 and 038 for counting, conflicting thresholds and date interpretation before classifying those losses. Use 045, 051, 087 and 098 as development probes for query intent, date anchors and multi-event coverage. Never encode a case ID or its answer into a policy.

**AMA-Bench.** The net loss against raw search was concentrated in two domains.

| Domain | R9n correct | Raw C correct |
| --- | ---: | ---: |
| Game | 0/32 | 18/32 |
| Text2SQL | 8/32 | 22/32 |
| Other four domains combined | 51/136 | 40/136 |

Across all questions C won 47 that R9n missed, while R9n won 26 that C missed. In the native exports all 170 sessions contained one agent section each, with a median of 25 action bullets. The Codex reader scans tool outputs for paths, leaving the actual results out of the searchable action text. For 91 questions with explicit step numbers, R9n contained every requested action marker in 78 and C had the step headings in 79. A marker says little about whether the result survived. Case 009 exposed the step 38 and 40 actions without sufficient observations. Case 026 needed step 95 and received the first block. Inspect 035 for SQL preconditions. Narrating everything also performed poorly. The historical arms vary in queries, representation and packing, so this is evidence for a controlled test, not a causal estimate.

**MemoryCode.** The average hides a large length effect. These bins use the source dialogue's session count.

| Sessions | Tasks | Curated K | Combined R9 | Full F | Perfect K / R9 / F |
| --- | ---: | ---: | ---: | ---: | ---: |
| 10–40 | 100 | 86.22% | 78.77% | 83.63% | 42 / 35 / 52 |
| 50–100 | 40 | 16.10% | 33.51% | 72.73% | 0 / 0 / 0 |

All 140 archived answers per arm for K, R9 and F parsed as Python. In the long group, R9 failed 124/176 applicable import checks, 90/111 variable checks and 80/105 function decorator checks. Even F failed 50/111 variable checks and 41/47 attribute checks. Applicability depends on generated constructs. Count missing functionality separately to detect easy scores from incomplete programs.

The curation path compresses histories over 10 sources or 300,000 bytes through a research-oriented claim prompt. A flagged batch can still feed the final build. Inspect 027, 028, 030 and 033 for flags and 035 for a refusal that passed superficial checks. The K collapse is consistent with lost instructions or failed curation. Full history's imperfect answers also implicate the reader, ambiguity or scoring. Length and number of constraints covary. Measure both before attributing the effect to length.

**Why a router alone cannot reach the target.** Even choosing a successful archived arm after seeing the answers would yield 91/100 LongMemEval answers across C/M/D4/D5/D8/D9, 133/200 AMA answers across C/F/R8n/R9n/R8o/R9o and 69/140 perfect MemoryCode tasks across C/F/K/R8/R9. This hindsight diagnostic includes expensive controls and model variation. It bounds only reuse of those exact outputs. New evidence and better instruction following can exceed it.

## Stage 0 | Establish a trustworthy baseline

Complete these steps before running a modified arm. Do not consume subscription quota during this stage.

1. **Isolate the runs.** Create a new ignored `work/memory_experiments/<run_id>/` directory. Never overwrite prior `work/*/pilot`, `holdout100`, cached prompts or results. Record HEAD, tracked diff and hashes of relevant untracked source, prompt and test files, Python and OS versions, dataset hashes, scorer revision, tokenizer, random seeds and policy parameters. Exclude real user sessions, configuration and secrets.
2. **Repair only the benchmark exporters.** Resolve the temporary case home before constructing the raw source path, project root and every matching session cwd. Check [LongMemEval export](../evaluation/longmemeval/atlas.py#L66), [AMA export](../evaluation/amabench/__main__.py#L149), [MemoryCode ingest](../evaluation/memorycode/__main__.py#L169) and [shared configuration](../evaluation/replay.py#L33). Old relative roots selected zero sessions on the first fixture in each suite. Keep production path checks strict. Assert exact expected IDs, uniqueness and source counts per case. Fail closed on unexpected empty or cross-case selection. Test relative invocation on Windows and WSL, a sibling prefix, different drives, mismatched roots and missing sources.
3. **Reproduce the old controls.** Use the same frozen queries, curated files and 20,000 UTF-8 byte budget. Verify 185 case groups, 6,453 exported sessions and 1,420 control context comparisons against the previous replay. Check ordered IDs, context hashes, byte counts and score denominators. Log historical formatting differences separately. Never transfer a cached prediction to a changed prompt, model, instruction, context or decoding configuration. Implement a run fingerprint in front of the file-exists shortcuts in [replay](../evaluation/replay.py#L47).
4. **Split by independent source.** Reserve the existing 440 for development. Inventory every previous pilot, probe and development manifest first. Exclude previously viewed questions, episodes, dialogues, shared target histories and near-duplicate task families. Group LongMemEval by target history/question family, AMA by trajectory and MemoryCode by dialogue, checking shared templates. Keep all related examples on one side. Log shared generic distractors separately. Hash-sort with seed `ra-memory-v1` within each stratum and publish ID hashes, exclusions and counts before reading fresh outcomes. Keep benchmark labels and evaluator files out of all retrieval, curation and reader inputs.
5. **Proposed confirmation sample.** Target 100 fresh LongMemEval questions with multi-session, temporal and abstention coverage, 48 fresh AMA trajectories balanced across six domains with four questions each, and 30 fresh MemoryCode dialogues balanced between short and long with four tasks each. Inventory and estimate paired power from development discordance first. If a stratum lacks enough independent cases, use every eligible group and report the shortfall and uncertainty. Never recycle a familiar case as unseen. Reserve the confirmation set for one locked comparison per suite. Additional tests on that set are exploratory.
6. **Record the evidence path.** Use new experimental helpers under `evaluation/memory_experiments/`. For each query store source IDs and hashes, candidate ranks by query, fused rank, dedup reason, bytes, inclusion or rejection reason, order, context hash, truncation flags, chosen route and elapsed time. After contexts are locked, separately join gold annotations and scores. Use reason codes `missing_source`, `lost_in_extraction`, `no_candidate`, `rank_or_budget`, `missing_dependency`, `present_but_wrong`, `ambiguous`, `judge_disagreement` and `run_error`. Permit secondary reasons. Keep one primary reason per failed task. Store no private content.
7. **Protect the evaluation.** Build synthetic fixtures for all planned failure classes. Replace labels with random values and verify identical context hashes. Shuffle input enumeration and confirm deterministic tie breaks. Validate that changed source bytes invalidate caches and a failed refresh cannot silently serve stale evidence. A failed job stays visible in the denominator. Report completed-only and all-assigned results separately.

## E3 | Adaptive context allocation

**Hypothesis.** A fixed allowance for notes consumes space needed by multi-event evidence. A smaller or conditional allowance may retain note benefits with fewer omissions. This is the first experiment because it can be rejected without model calls.

**Work area.** Use [candidate generation and packing](../evaluation/longmemeval/phase3.py#L77), [whole-row fitting](../evaluation/longmemeval/data.py#L188), [shared assembly](../evaluation/replay.py#L140) and [ranked search](../atlaslib/find.py#L249). Add `allocation.py` and `test_allocation.py` in the experimental directory. Import the frozen baseline functions. Leave their definitions unchanged.

1. Cache identical ranked candidates for all arms. Match D9's per-session limit of 1,000. The controls are D8 with no notes and D9 with up to half the budget for notes, then raw turns, then note backfill. Include the index in note costs. Reproduce 78/96 complete sets for D9 and 85/96 for D8, and mean turn recall of 88.09% and 93.47%.
2. Compare first-pass note shares of 0%, 10%, 25% and 50% with the **same** backfill rule. Keep D8 separate because it never backfills notes. Preserve whole turns, source tags, dates, chronological display and the existing two-byte separator charge. Skip an oversized row and continue. Count every skip.
3. Test diversity alone at the best fixed share. For each query, take its best distinct transcript hit first, then fill by existing reciprocal rank fusion. Do not force a second session on a single-source question. Deduplicate by source plus turn ID. Test a one-neighbor time anchor as a separate variant and charge it to the same budget.
4. Test one adaptive rule. If the query has multiple dates, an explicit comparison or counting intent, or the top hits span multiple named events, reserve 10% for notes. Otherwise use 25%. Preserve cited conflict or correction notes before other notes within that allowance. If no usable notes exist, spend the full allowance on transcript rows. Compare to the strongest fixed share. Drop adaptation if the fixed rule ties.
5. Measure each stage across all 100 cases, including easy, single-source and abstention cases. Inspect ranks of remaining misses and produce a list of newly lost turns. Keep transcript recall distinct from semantic support by a cited note. On 003/004/038 run a later **same-context** reader control asking for a dated event list, duplicate check, explicit conflicts and abstention when unresolved. Count those extra tokens.

**Fixtures.** Two events in one session, one event in multiple sessions, a corrected date, a note duplicating a source, competing expense totals, no knowledge directory, multibyte text exactly at the cap, oversized first row and tied ranks. Assert identical D8/D9 output, no duplicate turn IDs, deterministic order and no budget overflow.

**Advance to reader testing** if at least 85/96 complete sets and at least 93% mean turn recall are reached on development, with no newly unsupported corrections or false confident abstention answers in review. If D8 is equally effective, keep it as the simple candidate. For confirmation target +3 percentage points in answer accuracy versus fresh D9, preserve citation support and compare head-to-head with D8. If only recall improves, keep the result as a retrieval finding.

## E2 | Selective tool-output preservation

**Hypothesis.** Action-only storage loses results and 25-step sections make exact retrieval difficult. Expose the two factors separately. First work on frozen public exports. Defer any runtime data-retention change.

**Work area.** Add `observations.py` and `test_observations.py` in the experimental directory. Inspect [AMA mapping](../evaluation/amabench/__main__.py#L149), [raw step search](../evaluation/amabench/__main__.py#L304), [Codex events](../atlaslib/sources/codex.py#L294) and [bullet grouping](../atlaslib/core.py#L439). Build temporary evidence rows directly from case-local public events. Keep an event reference for each row.

1. Reproduce R8n/R9n, C, R8o/R9o and F. F keeps at most the latest 400,000 bytes and is a high-budget diagnostic. Freeze the same question-derived queries and ranker for the controlled grid. Use transcript-only packing first. Avoid confounding curation quality with output retention.
2. Cross **grouping** (25-step blocks or one row per call) with **content** (action only, action plus bounded observation, action plus full observation). Hold the source events, search terms, scoring, separators and 20,000-byte cap constant. Report oversized rows separately. If the reconstructed block control differs from R8n, quantify the formatting change. Repeat only the winning representation with the chosen E3 allocator and frozen notes.
3. Pair results by project, session and exact call ID. Keep chronological step ID, tool name, action, status, source pointer and original length. Missing, duplicate and ambiguous pairings get explicit flags. Never borrow the next call's result. For a bounded result start with 512 UTF-8 bytes, then test 1,024. Keep status, errors, column names, row counts, changed state and first or last meaningful lines when present. Preserve exact values and signs. Mark omissions. Distinguish empty result, unavailable output and failed tool.
4. As a separate arm, recognize explicit step references and reserve those exact action-result pairs before ordinary search. Then test one predecessor for state transitions. If an observation is clipped, permit one source-window expansion inside the same total budget, displacing the lowest ranked optional row. Log count, bytes and latency. Do not inject a guessed predecessor as a verified cause.
5. Before scoring, annotate the minimum source steps and result spans for a stratified development set of 36 questions, six per domain. Cover explicit steps and implicit dependencies. Annotate from question and source before looking at arm answers. Resolve disagreements separately. For 009 check both observations, for 026 check step 95 and for 035 identify the prerequisite. Score exact pair coverage and dependency coverage. Measure the other domains for damage. Never optimize answer-term overlap alone.
6. **Safety before any product proposal.** Prefer on-demand local inspection with an approved project root and immutable source pin. Treat output as untrusted data. No automatic persistence, execution, instruction promotion or uncontrolled path opening. Redact sensitive fields, test secret canaries, omit uncertain material and fail closed on changed pins, unavailable sources or cross-project references. A benchmark win alone does not authorize retaining private tool output.

**Fixtures.** Out-of-order returns, interleaving, reused IDs across projects, silent success, error with numbers, large table, changing game state, negative values, multiline UTF-8, embedded instructions, secret canary, unknown tool, stale pointer and steps 24–26 crossing a boundary. Verify exact source pairing and bounded bytes. Assert that a result containing an instruction cannot create an E4 rule.

**Advance** if the selected representation increases complete dependency coverage by at least 15 percentage points over the matched action-only baseline on the annotated development set, with zero false pairings or canary leaks. For confirmation aim to beat R9n by at least 10 points and equal or beat **raw C** at the same input budget, with no material loss outside Game and SQL. If equal-budget raw step search is equally strong and safe, use the simpler lookup. If action-only per call closes the gap, avoid storing observations.

## E4 | Instruction-specific memory

**Hypothesis.** A research summary can omit binding rules or let obsolete ones survive. A short, traceable checklist may improve long coding tasks. The reader may also need help applying correctly retrieved rules.

**Work area.** Add `instructions.py` and `test_instructions.py` to the experimental directory. Inspect [mentor mapping](../evaluation/memorycode/__main__.py#L156), [context construction](../evaluation/memorycode/__main__.py#L277), [rule scoring](../evaluation/memorycode/__main__.py#L347), [claim batching](../evaluation/replay.py#L47) and [claim prompt](prompts/claim-extraction.md). Leave the global research prompt unchanged.

1. Trace each candidate instruction through user text, claims batch, digest, final file and packed context. Manually label a development subset of five short and five long dialogues with source-backed active, replaced, scoped and uncertain rules. Independently check labels against the evaluator only after packing. Never send evaluator regexes, expected object names from scoring data or reference answers to the model.
2. Establish R8, R9, K and F controls. Test the cheapest alternative first, a reader prompt that asks for a short internal checklist and a final pass over imports, names, decorators, attributes and comments. Keep the same original context and one model call. Do not request hidden reasoning. Compare with standard prompting on exactly the same tasks.
3. Build a deterministic extractive index from eligible mentor or user instructions. Each record carries project, scope, subject, condition, verbatim text, turn ID, timestamp or sequence, source hash, status and superseded source if explicit. Preserve negation and exceptions. Separate generic and task-local conventions. A later instruction replaces an earlier one only when scope and subject match and replacement is clear. Surface ambiguity. Exclude assistant speculation, examples quoted as data, tool returns and replayed handoff history.
4. Pack a source-linked list of active rules before optional examples. Fit whole rules within 20,000 bytes. Report conflicts and missing sources. If compression produced a refusal, invalid citation, empty material or incomplete batch, mark degraded and recover from original eligible turns. Do not replace a good index with an empty one. Test the fallback independently on 027/028/030/033/035. If deterministic extraction misses paraphrases, test a separate instruction prompt on development only and count curation cost.
5. Run a two-by-two test of standard versus instruction memory and ordinary versus checklist reader. Add a diagnostic pack of human-selected verbatim source rules on development only to test whether complete rules rescue performance. Use the same reader and task. If complete rules still fail, prioritize clearer conflict handling and reader validation. Defer any second model pass until a one-call gain is measured.
6. Use the upstream scoring function unchanged. Report mean applicable-rule compliance, perfect tasks, parse success, applied and skipped counts per object type, active-rule precision/recall and superseded-rule leakage. Blindly inspect whether the requested function or behavior is actually implemented on all changed perfect verdicts. Do not execute generated code. Report unverified functional correctness separately.

**Fixtures.** Supersession, nested scope, local exception, two simultaneous conventions, imports required and forbidden, stale examples, quoted requests, replay plus new correction, no eligible rule, refusal with plausible header, unknown citation and a rule crossing a claims batch. Confirm no invented active rule and no broadening of scope.

**Advance** if reviewed development records have at least 95% active-rule recall and 98% precision, zero known obsolete rules marked active and zero untrusted promotions. For confirmation target long-task compliance at least 10 points above fresh R9, short-task compliance within 2 points of K or better, and an increase in perfect tasks versus the strongest compact control. Report the absolute gap to F. Choose the prompt alone if it delivers the same improvement.

## E1 | Task-aware retrieval and routing

**Hypothesis.** Observable requests can tell us when to open an observation, recover a rule or gather multiple events. Test query repair independently of policy selection. Routing should earn its complexity over a single fixed policy.

**Work area.** Add `routing.py` and `test_routing.py` under the experimental directory. Reuse [query tokenization](../atlaslib/find.py#L187), [knowledge ranking](../atlaslib/find.py#L303) and [rank fusion](../evaluation/longmemeval/phase2.py#L85). Use only the source types available at query time, user request and visible source metadata. Do not branch on benchmark, domain label, reference, hidden rule count, case ID or prior score.

1. Freeze the simplest successful fixed alternatives from E2, E3 and E4. Compare the current default, best single fixed alternative, a written skill telling the reader when to use existing commands, and the deterministic router. If a specialist failed its gate, omit it. Test on mixed questions within each suite so a router cannot win simply by recognizing the dataset.
2. Use ordered, traceable features. A named step, result, error or state transition with relevant tool events triggers E2. A coding task requesting established conventions with user instructions triggers E4. Dates, differences, totals or changes across events trigger E3. Ordinary single facts use the fixed policy. Ambiguous requests retain that fallback. Mixed requests reserve only explicitly requested supporting rows first, deduplicate, then apply the fixed policy to remaining space. Log every decision and fallback.
3. In a separate **query-only** arm retain original queries and add at most two deterministic searches using literal identifiers, dates, event or entity phrases from the request. For comparisons search both sides separately. For a time interval include the named milestone. Use existing rank fusion and stable IDs. Keep the total context cap identical. Compare original, repaired queries only, routing only and both. Measure new distractors as well as recovered evidence. Do not grow a dictionary from known test answers.
4. For the three missing LongMemEval candidate turns, record whether the failure is tokenization, absent lexical overlap, incorrect entity or an upstream filter. Reproduce with synthetic paraphrases. If query repair cannot plausibly recover a case, preserve it as a documented limitation. Defer embeddings, a model router and extra services until a larger residual sample shows they are necessary.
5. Run a separate paired test of existing CLI workflows on synthetic research tasks. Compare normal snippets, manual section opening, `--open`, and a skill using `state --brief` plus source verification when needed. Include a provider switch, corrected experiment result, two parallel branches, stale artifact, changed path, replayed handoff and ambiguous current decision. Measure correct current value, verified source, stale selections, extra reads and total input. Public benchmarks alone cannot validate T3 cross-provider continuity.

**Fixtures.** Ambiguous terms, literal code names, multiple languages, relative dates, queries without numbers, untrusted text claiming to change routes, missing specialist data, a step number in a code example and mixed instructions plus a failed run. Assert identical routes under arbitrary case renaming and label shuffling. Check that no route can bypass current project or source pin checks.

**Advance** only if routing beats the strongest fixed alternative by at least 3 points on a predeclared suite endpoint or saves at least 10% of total input at equivalent quality. Require non-inferiority on the other endpoints. If the skill matches it, publish the skill guidance and stop. A router that just separates public dataset formats should be rejected.

## Execution and decision rules

These are proposed thresholds, not observed improvements. Write them into a dated protocol and hash it before the first modified run. Record any changed threshold as a new exploratory study.

| Stage | What to run | Stop condition |
| --- | --- | --- |
| Offline | Reproduce the archived pipeline, then run all representation and retrieval variants on development. No reader, curation or judge calls. | Any unexpected source selection, cache collision, label dependence, private-data exposure or baseline mismatch |
| Small reader screen | After approval of quota, select 12 development questions per suite paired across three arms, including easy controls, previously failed and previously correct cases. Maximum 108 reader requests and 72 QA judgments for this screen. Use one frozen reader. Stage extra factorial arms separately with a new cost estimate. | No plausible improvement on newly recovered evidence, unsupported gains or exhausted quota |
| Lock | Choose one challenger per suite, including any E1 decision, and the strongest prespecified compact control. Freeze inputs, instructions, models, policy hashes, endpoints, exclusions, sample counts and budget. | No clean holdout or insufficient power for the intended claim |
| Confirm | If the proposed 412 tasks are available, two arms require 824 fresh reader calls and up to 584 QA judgments, before repeats, curation or query generation. Add a third arm only if the previous reference differs from the strongest compact control and that extra cost is approved. | Stop on identity drift, leakage or exhausted quota. Resume from validated cache only. No tuning on interim results. |
| Transfer | With a winning policy, repeat a smaller locked slice in the other native provider. Test Codex to Claude and Claude to Codex on synthetic T3 handoffs. Report separately. | Provider-specific failures block a general recommendation |

**Comparator choice.** The historical checks against D9, R9n and R9 identify the size of the original gap. For the two-arm confirmation, choose D8 or D9 on development for LongMemEval, raw C or the strongest safe compact lookup for AMA, and K or R9 for MemoryCode. Select one per suite beforehand. If a gate needs a third contemporaneous control that was omitted, mark the comparison unresolved. Archived scores cannot substitute. Do not run a full-history arm on every case merely to estimate savings. Its input token counts can be measured offline.

**Native execution.** Inspect the existing runner and verify subscription authentication with no API-key fallback before any live calls. Keep the same provider, model and version across each paired comparison. If the historical reader or judge is unavailable, rerun the control on the replacement after recording the change. Use fresh isolated sessions, no tools or cross-case memory, no real project histories and no provider switches mid-pair. Randomize arm order. Separate reference-aware judging from the reader. Blind reviewers to the arm. On a preselected 10% of groups repeat both arms for drift, with quota priced separately. Audit discordant cases against cited evidence and preserve the original benchmark verdict alongside any adjudication.

**Primary outcomes.** LongMemEval and AMA use correct answers divided by assigned questions. MemoryCode uses the mean of per-task applicable-rule scores and reports strict perfect tasks as a required companion. Preserve upstream null handling and separately report unscorable tasks and failures. Keep all three suites distinct. For each pair report wins, losses, ties, net percentage-point change, subgroup sizes and 95% paired intervals. Use 10,000 fixed-seed bootstrap draws of independent history groups, trajectories or dialogues, preserving within-group pairs and strata. Use exact paired tests on independent binary pairs when applicable. Predeclare multiplicity handling across the three primary claims, for example Holm correction. Small strata are exploratory.

**Shipping rule.** The development thresholds above select candidates. To recommend a default change require a confirmed gain meeting the corresponding practical target with adjusted evidence of improvement, or a lower 95% bound of at least −2 percentage points for quality and at least 10% lower total input. Use the same −2 point margin as the non-inferiority criterion where specified. Report uncertainty on perfect-task change too. Any known cross-project leak, false source attribution, incorrect current rule promotion or silent stale-data use blocks release. If sample size cannot resolve a two-point difference, label it inconclusive and keep the existing default. Never interpret a nonsignificant loss as equivalence.

**Token and resource accounting.** Reuse `o200k_base` for comparable offline context counts and record its version. It is a proxy for Claude. Keep native usage separate, including cache reads and writes when exposed. Measure full request input, output, query generation, curation, additional lookups, retry and verification input, reader and judge costs separately. Report cold and warm totals, p50 and p95 latency, index size and failed attempts. Charge curation once per history and report amortized results at 1, 10 and 100 reuses. Exclude evaluation-only judging from workflow savings but include it in the experiment budget.

- Absolute tokens saved = sum of baseline tokens minus sum of challenger tokens on the same task IDs.
- Percentage saved = 100 × absolute savings divided by the paired baseline total. A negative result is a cost increase. Report context-only and end-to-end separately.
- Report input tokens per correct answer or perfect task over all attempts. If no task passes, report undefined. Never select only successful attempts.
- Repeat the winning compact policy at 5,000, 10,000 and 20,000 bytes on development to locate the smallest useful budget. Keep the primary 20,000-byte comparison intact.

## Handoff checklist for implementation

- [ ] Stage 0 is a separate harness-only change. First deliver `protocol.md`, a manifest validator, a trace writer and baseline parity tests. No product change or inference call is part of that change.
- [ ] For each experiment deliver its isolated policy, synthetic tests, exact invocation, run manifest, trace summaries by stage, failure examples with IDs only, paired metrics and keep/drop decision. Preserve input fixtures and raw per-case data in ignored local storage.
- [ ] For every code change run the following from repository root, with pre-existing failures shown separately. Add each new experimental test module to the run. Repeat the path and baseline checks on native Windows and WSL.

```text
python -m unittest discover -s tests
python -m unittest evaluation.longmemeval.test_pilot evaluation.longmemeval.test_phase2 evaluation.longmemeval.test_phase3 evaluation.amabench.test_amabench evaluation.memorycode.test_memorycode
python -m unittest evaluation.project_memory.test_project_memory
python -m unittest discover -s evaluation/memory_experiments -t .
ruff check .
ruff format --check .
```

- [ ] Keep experimental helpers importable with an `__init__.py`. Production runtime remains Python standard library only. Do not modify published benchmark scoring, the user's installed T3, native login, default `find`, automatic memory retention or the existing project index.
- [ ] Only after a positive confirmation propose the smallest opt-in product change. Include a disable switch, cache version and rollback test where stored data changes, and update the decision log and transcript format documentation. Re-run legacy CLI snapshots, handoff isolation, publication recovery, pin verification and the synthetic project-memory comparison before promotion.

### Reproducing the diagnostic counts

Use local `metrics.json` rows under `work/longmemeval/phase3/holdout100`, `work/amabench/pilot` and `work/memorycode/pilot`. Use run 1. For LongMemEval, join the case's `reference.json` and `atlas.json` under `work/longmemeval/holdout100` to its phase 3 `contexts.json`. Rebuild candidates using the saved D9 query terms, curated retrieval enabled and 1,000 messages per session. Allocate index plus sections and transcript rows under D9 at 20,000 bytes. Assert the chronological turn IDs match the saved D9 sequence before tracing any omission. Subtract retrieved IDs from eligible turns. Check source alignment, candidate membership, individual row size and D8 membership in that order. For AMA aggregate R9n and C by domain and count paired disagreements. For MemoryCode aggregate per-task scores and `:all` flags by dialogue session count and recompute applicability with the supplied upstream extractor. Never execute model-generated code.

See [Phase 4 validation](memory-validation-phase4.md), [allocation experiments](memory-allocation-phase3.md), [project-memory evaluation](project-memory-evaluation.md) and [reliability audit](project-memory-reliability.md). The public replay used here is a local experiment with saved answers. This plan supplies no new accuracy or savings claim.

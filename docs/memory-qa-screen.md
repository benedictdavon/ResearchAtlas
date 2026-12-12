# LongMemEval and AMA-Bench follow-up, 13 December 2026

Research branch at 09e2d94 plus local edits. No change to production search, authentication,
tool retention or defaults. All 300 questions were previously used for development. The
confirmation partition stayed sealed. See [the earlier record](memory-development-screen.md)
for the b3 public exports, s7 contexts and h1 baseline. Use the same extraction revision
when rebuilding an export and reading it. All paths below are relative to the repository.

## Decision

Keep the adaptive local retriever for further testing. Drop the longer reader checklist.
Keep selective tool evidence experimental. The small live comparisons give no reliable
increase in answer accuracy. Moving likely evidence earlier and linking identical outputs
are promising offline changes made after the reader inputs were locked. Neither has a live score.

## Fresh native screen h3

The user approved 48 readers and 48 judges on the pinned work subscription. Every
call checked Claude.ai Team authentication, used Haiku 5.5 with high effort requested
on CLI 2.1.332, reported allowed usage with overage disabled, and finished once.
No retries, paid APIs, curation, generated searches or new histories. The run used
467,789 input tokens including cache writes and 60,323 output, of which blinded
judges used 71,103 input and 3,495 output. No calls remain approved.

Jobs were sorted by seeded hash before inference. LongMemEval used the same six
archived D9 wins and six misses as h1. The two arms had identical local history
and question text. Only the system instructions differed. AMA used a hash-selected
pair of distinct trajectories per domain, one each with and without a lexical cue
for dependencies or changes, restricted to changed contexts. Both arms received
the same step-checking instructions. The 12 AMA questions differ from the h1 selection.
The two experiments isolate different changes. Neither estimates population accuracy.

| Suite and arm | Correct | Reader input | Reader output | Reader p50 seconds |
|---|---:|---:|---:|---:|
| LongMemEval adaptive | 7/12 | 76,292 | 7,897 | 5.95 |
| Same evidence with checklist | 6/12 | 78,006 | 9,113 | 6.02 |
| AMA action ledger | 3/12 | 119,932 | 21,923 | 10.36 |
| AMA selective results | 3/12 | 122,456 | 17,895 | 8.96 |

Checklist change −8.33 percentage points, one win and two losses, 95% interval
−33.33 to +16.67. Selective change zero, two wins and two losses, interval −25 to
+25. Both two-sided exact paired tests give p = 1. Intervals use 10,000 seeded
paired bootstrap draws within D9 outcome or domain. Keep official prompt functions
and verdict parsing. The judge is the subscription model, so these are internal
development results. No extra judge replication was authorized. All input digests,
model IDs, versions, limits and stored scores were independently checked, including
rebuilding the blinded judge prompts. No manual adjustment to the scores.

### Reading the disagreements

* LongMemEval 038 and 099 lost credit despite both readers giving the relevant date
  or description. In 100 only the checklist got credit although both declined the
  unsupported comparison. These are consistent with judge or wording sensitivity.
  Both arms passed 007, 028, 037, 054 and 087.
* Both readers missed 022 despite seeing the user's explicit language preferences.
  The checklist mentioned language exchange without naming the requested languages.
  In 003 both counted two items. The two boot mentions describe an exchange and
  a pickup, making the unit of counting consequential. In 033 the date belongs to
  a conference deadline. It does not establish personal submission on that date.
  In 080 the previous month and the trailing month give different purchase windows.
* The original citation diagnostic counts only square brackets, yielding 12 and 3.
  Separately parsing plain and bracketed turn IDs on the final Sources line gave
  26/26 and 27/27 visible, 18 annotated in each, and all annotated IDs cited on
  10/12 questions in each arm. Presence alone does not establish claim support.
* AMA 003 and 038 gained credit. Both 003 answers give the endpoint actions, with
  different emphasis. The 038 answers differ in SQL preconditions. The final query
  has an empty observation. In losses 018 and 045 both gave the mirror or checkbox
  order. The selective 018 reader lacked the full fetch result and qualified its
  claim. Neither gain nor loss can be attributed exclusively to better retrieval.
  Both arms passed 009 and correctly compared two identical states.
* AMA 005 step 71 records moving item 1 and the reference names item 2. In 025
  step 64 creates a test file while the reference describes editing validation.
  In 044 the 10–30 window repeats a three-click cycle and ends with a stop. The
  reference describes two controls. Keep these discrepancies visible in audits.
  The 012 hidden status is an inference. Inspect missing corroborating observations
  in 017, distinguish proposed verification from a recorded change in 030, and
  check each required mitigation in 039. Both arms missed these seven questions.

## Offline study q5

Inputs are label-free. Persist and hash all contexts before joining references.
Token counts use o200k_base 0.12.0 on evidence alone. They exclude native CLI
framing, prompts and outputs. All LongMemEval totals cover 100 questions. Four
without eligible turns are excluded only from evidence completeness. The new local
route uses no model-written query or curated index. Historical route costs appear
in the earlier record. Do not add tokenizer counts to native usage.

| LongMemEval route | All annotated turns | Context tokens |
|---|---:|---:|
| Saved searches and time weighting | 96/96 | 466,125 |
| Earlier local expansion | 94/96 | 466,864 |
| Also expand plurals | 95/96 | 466,871 |
| Instead add time units | 95/96 | 468,192 |
| Both at 20 KB | 96/96 | 468,047 |
| Both at 10 KB | 94/96 | 238,292 |
| Adaptive 10/20 KB | 96/96 | 333,705 |
| Adaptive with 5 KB lead | 96/96 | 333,708 |

The plural and temporal variants were motivated by inspecting 055 and 081.
Temporal and previous-conversation questions receive up to 20,000 UTF-8 bytes,
others 10,000. This saved 28.41% against saved searches at observed coverage.
Lowering the small budget to 7.5/5 KB lost two/seven sets. Calendar hints alone
added cost without improving completeness at 20 KB. The lead variant takes the
highest-ranked whole turns fitting 5 KB, then the remainder, preserving chronology
within each group. It moved complete sets inside the first 5 KB from 23 to 85 of
96 with unchanged evidence IDs and byte counts. Cross-group chronology can be
misread. Test reader performance before promotion.

| AMA route | Full requested sets | Mean full reference-pair coverage | Context tokens |
|---|---:|---:|---:|
| Raw retrieval | 97/136 | 70.93% | 1,101,326 |
| Action ledger | 126/136 | 74.50% | 1,138,705 |
| Spread excerpts across steps | 126/136 | 68.45% | 1,169,416 |
| Selective, without action-change bonus | 126/136 | 77.26% | 1,175,368 |
| Selective, without quoted origins | 126/136 | 79.51% | 1,174,768 |
| Selective | 126/136 | 80.75% | 1,174,602 |
| Also protect five lexical matches | 126/136 | 81.35% | 1,172,656 |
| Link exact repeats in that variant | 126/136 | 77.53% literal, 81.35% expanded | 1,100,602 |

Reference coverage averages the fraction of cited action/result pairs reproduced
for 111 questions with parsed reference indices. This proxy depends on an incomplete
range parser and may include empty source results. All 200 questions contribute to
cost. Ten explicit requests exceed 20 KB before any distractors. Never count an
omission marker as a complete result. Selective priority includes quoted value
origins, adjacent steps, state-changing actions, final state and value per byte.
Against ledger it gained 6.24 points on average (95% interval +1.00 to +12.18,
resampling 47 trajectories by domain), improving 15 questions and losing seven.
Mean answer-term coverage barely moved, 54.69% to 54.74%. Protecting five ranked
matches recovered the 046 regression. Losses remained in 004, 017, 031, 035, 039
and 040. In particular, a join needs earlier schema evidence in 035. In 023 the
new policy recovers the first quoted identifier at step 11 instead of only later reuse.

The linked variant keeps requested pairs verbatim and points 674 other repeated
results across 79 questions to earlier complete results in the same context.
Expansion reproduced all 200 unlinked contexts byte for byte. This saved 6.14%
against the protected variant. Tool contents remain confined to public evaluation.
No persistent application index was added. The q5 and h3 experiment directories
occupied about 20.3 and 1.2 MB. Windows q5 local rank p50/p95 was 56/82 ms,
selective assembly 8/74 ms and linked assembly 8/79 ms with five study workers.
These timings exclude reading files, CLI startup and scoring.

## Reproduce without inference

Use a fresh study directory in place of q5 for rebuilds. Existing b3 and s7 are
the local public baseline and prior study. The tokenizer can use a separate
environment. The final two audit commands operate on the existing locked h3 only.

```text
python -m evaluation.memory_experiments.qa_study b3 s7 newqa
python evaluation/memory_experiments/tokens.py work/memory_experiments/newqa/requests.gz work/memory_experiments/newqa/tokens.jsonl
python -m evaluation.memory_experiments.qa_report newqa
python -m evaluation.memory_experiments.screen_report h3
python -m evaluation.memory_experiments.qa_report h3 48961821c02fd86d0ae78abfd6dfa6fb116a5dde26043a79496b9cae3909936a q5
```

q1 tested spread, q2 added adaptive and selective and supplied the h3 lock.
q3 tested smaller budgets, rank protection and ablations. q4 added lead ordering
and repeat links. A synthetic test found a 48-byte clipping minimum could skip a
short complete pair. q5 fixes that. Of 3,900 q4 contexts only the 10 KB short arm
of AMA 021 changed. All 48 locked reader prompts reproduce from q5.

Next test the lead order against chronological adaptive and linked results against
the strongest unlinked control. Preselect repeated blinded judgments for discordance,
and separately measure source correctness on synthetic contradictory labels. Keep
all development questions out of confirmation. No live continuation is authorized.

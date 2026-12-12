# ResearchAtlas memory engineering record, 12 December 2026

Only the ordered selector has an opt-in CLI. All defaults remain unchanged. No remote push.
The development set contains 440 previously used tasks. All intervals below are descriptive
95% paired percentile intervals over 10,000 seeded group resamples within strata.
They exclude model drift and policy selection uncertainty. Do not interpret them as confirmation.

## Reproduce locally

Use repository root on Windows with Python 3.11+ and the existing public work caches.
Use fresh names for each run. No command in this block calls a model. The optional tokenizer
command can use a separate environment with tiktoken 0.12.0 and the public o200k_base vocabulary.

```text
python -m evaluation.memory_experiments.baseline newbase
python -m evaluation.memory_experiments.study newbase newstudy
python -m evaluation.memory_experiments.reserve newstudy
python -m evaluation.memory_experiments.account newstudy
python evaluation/memory_experiments/tokens.py work/memory_experiments/newstudy/requests.gz work/memory_experiments/newstudy/tokens.jsonl
python -m evaluation.memory_experiments.report newstudy
python -m evaluation.memory_experiments.naming newstudy --original
python -m evaluation.memory_experiments.naming newstudy
python -m unittest discover -s evaluation/memory_experiments -t .
```

The original runs are under ignored work/memory_experiments. Use b2 for the first successful
rebuild and s4 for the expanded study. The first rebuild b1 stopped on an archived AMA narration
refusal. Only documented refusals can now have absent notes. s1 stopped on a wrong experiment
directory. s2 tested base policies, s3 temporal weighting and focused evidence, s4 added
sentence selection, local query expansion and hybrid lookup. Do not use partial directories as baselines.
Run records include HEAD 76061b0 plus local changes, source digests, diffs, dataset digests,
separate per-case contexts, source traces and scores. Protocol SHA-256
32885a32b84dd20365addf2f15cbc40c3ddc8d5deaa8dc14807428d5c94318ff.
The upstream MemoryCode AST extractor hash is ac38f0a990cdd84fd1c5366a4f431cef73ebf161835f24da85bcf9616abc5c2d.
No generated program was run. The shared curation runner now rejects unverified caches or
changed prompts, source material and outputs. Historical results remain readable for analysis.

## Baseline

The benchmark exporters now use absolute case-local roots and check selected identities,
source files, count and cwd. Rebuilt 185 case groups, 6,453 sessions and 1,420 contexts
against historical reader inputs with frozen searches and notes. All LongMemEval ordered IDs matched.
1,356 exact hashes matched. The remaining 64 were restricted to AMA 031-034, equal after removing
whitespace and displayed citation line numbers. The historical reader controls remain the originals.
No prior machine-readable replay trace was available for a separate byte comparison.

Reparsed stored judge responses and rescored archived drafts against original labels, checking
every value against archived metrics. LongMemEval D8 and D9 each scored 85/100, C 74.
D9 repeats flipped 4/100 verdicts. AMA native R9n 59/200, R8n 58, narrated R9o 56, R8o 63,
raw C 80, capped history F 94. C uniquely won 47 vs R9n and lost 26. MemoryCode R9 65.84%,
K 66.19%, R8 58.10%, full history F 80.51%. These are archived outcomes.

## Development experiments

### LongMemEval

Count complete annotated turn sets on 96 nonempty targets. No target turn was flagged as
truncated. Exclude the other four only from recall. Keep all 100 in accuracy and cost.

| Policy at 20,000 bytes | Complete |
|---|---:|
| Legacy 50%, 25%, 10%, zero notes | 78, 80, 79, 85 |
| Adaptive 10/25% notes | 79 |
| Question BM25 alone | 77 |
| Prefer the speaker implied by the request | 89 |
| Also spread weight within session and to nearby turns | 91 |
| Add date anchor and relative-time cues | 92 |
| Also expand inflections and duration units locally | 94 |
| Instead use saved searches with speaker and neighborhood, before relative-time boost | 95 |
| Saved searches plus all temporal cues | 96 |

The final variant gained 18 sets over D9 (18.75 points, interval 11.46 to 26.04)
and 11 over D8, with no lost sets. At 5/10/20 KB it recovered 88/93/96 sets, costing
120,808/237,611/466,125 context tokens versus D9 475,966 and D8 438,960.
At full budget that saves 2.07% vs D9 and costs 6.19% more than D8. The 94-set local
version costs 466,864 tokens and skips both model-written queries and curation.
It misses 055 and 081. The advanced variant depends on historical queries that could see
INDEX.md, so charge that curation too. A date hint alone did not improve the overall count.
The last miss, 081, describes a free trial indirectly via relative time. The time boost was
added after inspecting it. Hold out independent histories before trusting that gain.

Seven of fifteen archived D9 errors involve multiple sessions and five involve time.
The complete-evidence failures include 003 (count eligibility), 004 (contradictory thresholds)
and 038 (calendar inference). A reader that explicitly checks dates and conflicts remains worth testing.

### AMA-Bench

Pair by exact call ID within each exported session and check every reconstructed pair against
the public steps. Missing and duplicate pairs stop the run. Full-pair coverage requires literal
action and result text with step heading, so the action-only control cannot pass by design.
The parser includes turns and ranges, yielding 136 questions, a different denominator from
the earlier single-step diagnostic. Its own interpretation of requests is a proxy.

| Complete requested sets, 20 KB | action | 512 B result | 1024 B result | full result |
|---|---:|---:|---:|---:|
| 25-step groups | 0 | 48 | 58 | 42 |
| Individual calls | 0 | 58 | 77 | 97 |

Individual full results reproduce raw C exactly. Reserve requested steps first for 126/136
(+21.32 points, interval 14.81 to 27.69). Adjacent priority did not lift this count.
All ten remaining full sets individually need 25,446 to 270,687 bytes. Hybrid shares space
across these oversized requests and visibly marks omissions, reaching 136/136 headings only.
It retains 78.52% mean reference step markers on 111 references vs C 73.18%, R9n 90.39%
and F 98.65%. References can omit necessary steps. Explicit lookup solves access to the
requested pair in 026, but the earlier comparison or join preconditions in 035 need dependencies.
A short local window saved 43.14% of C context tokens while reducing mean reference-term
coverage from 51.12% to 45.91%. Reject it as a universal replacement. Hybrid used 1,106,215
tokens vs C 1,101,326, R9n 788,027 and F 7,258,028. Do not persist real tool outputs.
Public export checks are insufficient for secrets, source pinning or adversarial instructions.

### MemoryCode

Measure literal list-valued parameters without inferring polarity, scope or active status.
At 20 KB all mentor turns covered all literals on 48/140 tasks, filtered rules on 112,
prioritized turns on 116. Prioritized sentences at 10 KB reached 132/140, equal to F on
this diagnostic, taking 247,808 context tokens vs R9 749,317, K 479,312 and F 2,751,812.
The same four tasks per dialogue share instructions. The remaining two dialogues have
a missing literal in 027 and a space vs underscore variation in 030. Do not invent spellings
from scoring data. Sentence selection can detach conditions and preserve obsolete rules.

Separate offline postprocessing of archived drafts used mentor-only explicit standard library
import requests and a syntax check. The same upstream scorer was applied again.

| Draft source | Original | Imports | Names alone, guarded | Both | Perfect before / both |
|---|---:|---:|---:|---:|---:|
| R9 | 65.84% | 71.62% | 66.28% | 72.06% | 35 / 42 |
| K | 66.19% | 70.29% | 66.51% | 70.60% | 42 / 42 |
| F | 80.51% | 81.80% | 80.62% | 81.90% | 52 / 54 |

R9 import gains were 40 wins and no losses, +5.78 points (3.49 to 8.52). Perfect-task
change was +5 points (0.71 to 11.43). The seven newly perfect drafts came from 003, 005
and 021, four from 005 alone. Static inspection found substantive implementations.
Functional correctness remains unverified. Imports can change runtime behavior.
The first naming policy applied a superseded prefix in 028 and missed a digit instruction in 030.
Parsing independent subjects and declining ambiguous numeric changes eliminated observed
rule regressions, but added just 0.44 points to R9 without another perfect task. Keep it offline.
After imports, variable, function decorator and attribute checks still failed 113, 85 and 69 times.

## Costs and scope

Historical native usage, including cache creation and reads, from stored completed artifacts.
Each cell gives calls and input/output tokens. Failed attempts without usage remain unknown.

| Workflow | Curation | Query | Reader | Judge |
|---|---|---|---|---|
| D9 | 300, 21009536/2173096 | 100, 163299/3491 | 100, 819189/47373 | 100, 100827/1289 |
| R9n | 52, 560248/236983 | 200, 422788/13631 | 200, 1461282/59109 | 200, 363184/1424 |
| R9 | 70, 2207489/511845 | 140, 221373/13706 | 140, 1163490/221942 | none |

For one query per history with 1/10/100 reuses, D9 curation adds 210095/21010/2101
input tokens per request, R9n 11205/1120/112 and R9 63071/6307/631. Divide the cold
charge by four for four tasks per history. Exclude judges from workflow savings.
Local-only variants avoid recurring query and curation calls. Tokenizer numbers above
use o200k_base as a proxy. Do not combine them with native usage.

Windows p50/p95 milliseconds on in-memory inputs in a five-worker study were 54.5/84.6
for combined LongMemEval ranking, 7.7/68.3 for AMA reservation, 7.3/27.8 for sentence extraction,
0.67/1.80 for R9 import verification. No new persistent product index. Public raw/generated
storage was 60.09/57.93 MB for LongMemEval and 13.27/1.02 MB for native AMA. MemoryCode
raw/condensed was 6.78/4.52 MB. Synthetic Windows handover holdout passed 12/12 for compact,
simple and full workflows, 11/12 for snippets. No claim of improved provider transfer.

## Unseen data

Do not use quarantine.json for tuning. The metadata-only screen considered twelve LongMemEval
manifests, related variants, shared target session IDs and near-duplicate question word sets.
It provisionally reserved 100 LongMemEval groups. The AMA task filter left 40 across five domains
and excluded all 22 remaining Game trajectories as similar. MemoryCode under the four distinct
tasks rule left only one long dialogue, no short ones. This conservative lexical filter needs
a family audit, especially for shared templates and generic distractors. No independent outcomes
were examined. Consider separate tests of new histories with shared task templates and synthetic
novel tasks. Keep those claims distinct. Quarantine SHA-256
4c958155c276939715e22b1c1f86d63f6cec70e359d69c6d588bb76c1be90e3e.

## Locked native screen h1

User-approved cap consumed. No calls remain. Recompute without inference using
`python -m evaluation.memory_experiments.screen_report h1`. Lock SHA-256
0f73047c36f5ccd91ec0f5312afdf980f146d5a676bc088e5a5f9eca274905f1.
Jobs were hashed and randomized before the first reader. The lock command was
`python -m evaluation.memory_experiments.screen lock h1 s4`. Execution was split into
first and remaining, each using that digest. Never reuse a run directory or repeat
these calls without new approval. Each attempt exclusively creates its own directory.

Claude Code 2.1.332, Claude.ai Team, first-party Haiku 5.5 at requested high effort
for both reader and judge. Empty working directories, safe mode, tools disabled, scrubbed
environment. All 120 responses reported allowed usage, overage disabled, no overage used.
72 reader and 48 blinded judge requests, no harness retries. Reader input 554,715 and output
160,029. Judge input 69,364 and output 3,370. Combined 624,079 input including 106,091 cache
reads and 517,744 cache writes. No model-written queries or curation were regenerated.
All assignments completed. Original scoring code and QA rubrics retained. Judge model
differs from the archived Sonnet. These are internal development comparisons.

| 12 distinct histories per suite | Fresh control | Fresh challenger | Wins / losses / ties | Reader input | Reader output |
|---|---:|---:|---:|---:|---:|
| LongMemEval D9 vs routedTime20000 | 4/12 | 5/12 | 1 / 0 / 11 | 105424 to 93856 | 11532 to 9170 |
| AMA raw C vs hybrid | 4/12 | 3/12 | 1 / 2 / 9 | 118502 to 118752 | 11697 to 12340 |
| MemoryCode K vs sentences10000 | 57.81% | 81.14% | 9 / 2 / 1 | 74227 to 43954 | 53743 to 61547 |

LongMemEval selected six historical D9 errors and six passes. AMA selected one historical
raw win and one error per domain. MemoryCode selected six short and six long dialogues.
One hash-selected task per group. These samples do not estimate population accuracy.
Descriptive intervals for change in percentage points were [0,25], [-25,8.33] and
[13.14,32.91] respectively. A twelve-task test cannot resolve small changes or prove parity.

LongMemEval 028 was the only win. Both responses gave the same correct heritage and cited
the same turn, yet received opposite verdicts. In 087 the new reader now answered the correct
event order but still received no credit. The 038 answer named the holiday but qualified
the event. Keep all verdicts. The challenger cited seven visible IDs, all gold, vs seven
visible and three gold under D9. In 033 a conference deadline need not be the submission
date. In 080 the meaning of past month affects inclusion of a purchase. In 099 both
readers declined to name the unnamed artist when the reference accepted a description.
Use a verified event table, precise answer granularity and independent blinded judge audit
before attributing any accuracy change to retrieval.

AMA had ten byte-identical prompt pairs. All three verdict flips (003, 011 and 048)
were among them. In 003 including both endpoints helped, and in 048 both answers gave
the correct count despite disagreement. Only 036 and 039 tested different prompts, both
lost under both policies. In 026 both readers found step 95, yet both were marked wrong.
No demonstrated downstream gain. On the next screen stratify by changed input and
dependency type, reporting unchanged pairs as noise controls. The subsequent offline
ledger variant in s7 reserves full requested steps, lists short actions, then upgrades ranked
observations. It retains 126/136 complete sets and 100% reference step markers across 111
references at 1,138,705 context tokens. Mean answer-term coverage was 54.69% vs C 51.12%.
Markers alone do not establish that the necessary result is present.

MemoryCode mean compliance rose 23.32 points, perfect tasks 2 to 3, short 86.35% to 87.50%,
long 29.28% to 74.78%. Perfect-task change was +8.33 points (interval -16.67 to +33.33). All 24 drafts parsed and contained definitions. Restricting to checks
applicable to both outputs as a sensitivity analysis gave 56.95% vs 81.14%. Import verification
lifted K to 65.70% and added nothing to the new reader. In regressions 002 and 006 the
upstream extractor returned empty attribute lists despite correctly prefixed assignments.
It sees only top-level plain assignments in the constructor. Nested and annotated assignments
are missed. No scoring adjustments. In 034 a class with the requested operations lost applicable
checks as implementation structure changed. Do not infer functional correctness from compliance.

Reader inputs saved 30,273 tokens (40.78%) for MemoryCode. Including output, savings fell
to 22,469 (17.56%). Median reader latency rose from 16.1 to 20.5 s. LongMemEval reader input
fell 10.97% but reconstructed prompt text fell only 1.68% on these tasks. AMA input rose
0.21%. Native input includes variable CLI overhead. At cold start the archived one-time
K curation for these twelve histories adds 994,102 input and 190,081 output across 26 calls.
The new selector needs none. The two LongMemEval arms share an archived 2,550,517 input
and 252,798 output across 48 curation and query calls. Those historical charges are separate
from the 120-call live total. Native reader p50/p95 was 9.0/123.5 s across 72 calls.
Judge p50/p95 was 3.2/6.4 s. Reader input per passing QA task went from 26,356 to
18,771 for LongMemEval and 29,626 to 39,584 for AMA. Per perfect MemoryCode task
it went from 37,114 to 14,651. Small denominators make those ratios unstable.

## Verification and next decision

b3 and s5 repeated b2 and s4. All 13,300 context hashes and non-timing score rows matched.
s6 was a redundant rerun. s7 adds the ledger and ordered sentence variant. Sentence priority
in the live arm could reorder sentences from a single turn. The ordered variant fixes display
order and preserves the 10 KB aggregate token and literal coverage results but changes 34/35
dialogues including all 12 live prompts. Never transfer the live scores to it.

Keep defaults unchanged. Favor ordered instruction extracts for the next controlled test, with
a same-context checklist control, explicit scope and replacement checks, and functionality review.
For AMA test the timeline on changed inputs, including prerequisite discovery and oversized results.
For LongMemEval compare the no-call derived variant with the complete-coverage route and check
reader and judge disagreements separately. The release gate in project-memory-experiments.md
remains open. Private retention, actual provider switching, a clean confirmation split and
cross-provider model replication remain unverified.

## Work subscription replication h2

On 12 December 2026, the approved 24-call run compared fresh K and ordered10000
on the same 12 development tasks as h1. All K prompts matched h1 byte for byte.
All ordered contexts contained exactly the prior sentence IDs sorted by session, turn
and sentence. The paired result evaluates the full memory change vs K. It cannot
isolate the effect of ordering alone across two stochastic runs.

The native CLI verified the pinned Claude.ai Team organization before each reader.
All 24 returned Haiku 5.5 on CLI 2.1.332 with high effort requested and overage disabled.
No checklist, model judge, retry, paid API or new holdout history. Recompute locally with
`python -m evaluation.memory_experiments.screen_report h2`. The input lock SHA-256 is
2f8d6f7d33ea020c6150a770ab115d3ed225c26771712d3508dd07448ba5718a.
All jobs completed. No approved inference remains.

| Development result | Curated K | Ordered 10 KB |
|---|---:|---:|
| Mean compliance | 52.68% | 79.92% |
| Six short histories | 82.02% | 86.51% |
| Six long histories | 23.34% | 73.32% |
| Perfect tasks | 2/12 | 2/12 |
| Common applicable checks only, per-task mean | 55.06% | 80.53% |
| Input including cache writes | 69,120 | 43,954 |
| Output | 50,070 | 62,694 |
| Total reader tokens | 119,190 | 106,648 |
| Median reader seconds | 12.84 | 20.34 |

Eight wins, one loss and three ties. The gain was 27.23 percentage points, with
a descriptive paired 95% interval of 17.64 to 36.18. Perfect rate change was zero
(interval -25 to +25 points). Input fell 36.41% and combined reader tokens fell
10.52%. These figures exclude the stored K curation burden described above. All
drafts parsed and contained definitions. Functionality was not executed or verified.

The one loss, 002, again used correctly prefixed attributes in a try block that the
upstream extractor missed. In 008 the new perfect draft omitted an explicit constructor,
so two fewer checks applied. Keep original scoring. Import failures fell from 17 to
zero and function decorator failures from 22 to one. Attribute failures rose from
seven to twelve, including the extraction issue. Prioritize distinguishing genuinely
incorrect attributes from scorer blind spots and testing the requested behavior on
safe synthetic equivalents. Do not optimize generated structure for scorer coverage.

The ordered variant remains the leading candidate. Reused development dialogues cannot
establish generalization. Keep defaults unchanged pending independent confirmation.

## Local integration

Run `python -m evaluation.memory_experiments.integration b3 s7` against the original
public development exports, or replace those names with the new baseline and study.
The shared selector reproduced all 105 frozen ordered contexts across three budgets.
The first CLI used full timestamps in each citation and missed nine of 193 checked
literal parameters at 10 KB. Compact provider, session, section and sentence references
recovered seven. The CLI retained 191/193 parameters, complete on 33/35 histories,
across 259,018 output bytes on Windows. The remaining misses were in 027 and 030.
Checks exclude the citation text. This measures literal presence only. The CLI reads
filtered condensed sections, so the h2 reader scores do not apply to its output.

LongMemEval routing and AMA observation selection remain in the evaluation harness.
Neither paired screen established a gain in answer accuracy. Keep ordinary search and
tool retention unchanged. No model calls or held-out examples were used for integration.

The integration result repeated from a clean staged snapshot using fresh public
exports (mergecheck2) and the frozen s7 contexts. The original b3 exports used local
parser revision 3. On a clean revision 2 checkout rebuild the baseline first. An
attempt mixing these revisions failed the fingerprint check as intended.

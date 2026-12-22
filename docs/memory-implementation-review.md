# Agent memory implementation review

Starting point on 13 December 2026 is `41345f6` on the local research branch.
See the local product review and [QA experiments](memory-qa-screen.md).
The existing checkout has separate uncommitted reliability work. Evaluate changes
against both the working copy and a clean snapshot before integrating them.

## Review criteria in implementation order

1. **Tool evidence.** Reconstruct an exact action and result from one project and
   session. Verify call identity, reject ambiguous or stale inputs and preserve
   the distinction between an observed result and a possible prerequisite.
   Check that normal extraction has no new raw output retention.
2. **Compact observations.** Incrementally update a bounded, source-linked record.
   Repeating a refresh should be idempotent. Changed, withdrawn or inaccessible
   evidence must not become a current fact. Keep sensitive result bodies out of
   persistent summaries by default.
3. **Standing instructions.** Keep explicit scope, exceptions and replacements.
   Check contradictory and replayed instructions, changes of provider, and
   concurrent tasks. Existing historical excerpts remain reviewable.
4. **Time and conflicts.** Separate the time a claim was recorded from when it
   applies. Preserve historical answers and surface unresolved conflicts. Test
   future changes, ties, retractions and independent branches.
5. **Retrieval and verification.** Combine complementary searches with stable
   deduplication and a total output budget. Recheck cited evidence before use.
   Measure losses against simple search and isolate each added mechanism.
6. **Controlled evaluation.** Compare identical histories and questions with
   fixed budgets, repeatable assignments, explicit provenance and separate
   scoring. Distinguish direct runs from imported or published results.
   Separate retrieval quality from answer accuracy and account for write costs.

Use synthetic fixtures and public development cases only. Keep confirmation
histories sealed. The previous native inference allowances have been consumed.
Do not attribute experimental results to product commands without a direct test.

## 1. Exact tool evidence, 13 December 2026

Run `python -m evaluation.memory_experiments.audit_tool_results` from the repository
with the public AMA pilot and its `b3` Codex exports. The control reconstructs
all pairs with the earlier experiment parser. Supply the known call ID to the
product lookup, then compare action, output and session against that control.
The old product had no command for this operation. No reader or judge ran.

- In 50 public development trajectories across 170 sessions, all 3,618 pairs
  matched in memory, including 29 empty results. The default 16,000-byte JSON
  budget fits 3,568 (98.62%). Another 45 fit a larger explicit budget. Five
  exceeded the 262,144-byte ceiling and fail closed. Among returnable reports
  median size was 2,876 bytes and p95 was 8,855 bytes.
- Median and p95 lookup times on Windows were 13.6 and 27.3 ms in process.
  Running the public API in its bounded worker for the first call of each
  trajectory matched the internal report 50/50 at 134 and 173 ms respectively.
  These measurements cover small project indexes. Each lookup scans all
  eligible transcripts. There are no additional persisted tool bodies.
- The initial 2 MiB record limit blocked all 24 lookups in one trajectory
  due to one 2,823,557-byte record. A 4 MiB input limit fixes the collateral
  failures. The independent output limit stays in force. Review also tightened
  provider type, role, session, cwd and Windows UTF-8 output checks.
- 1,334 reports contained literal reuse and 528 contained inferred overlap.
  These counts can overlap. Neither establishes causal accuracy. The test
  supplies IDs and cannot measure discovery, downstream QA or token savings.
  Size and mtime alone cannot detect a timestamp-preserving same-size rewrite.
  Keep the lookup opt-in. Next measure discovery and refresh costs separately.
- Windows tests ran 414 with two skipped in the working copy and 386 with
  three skipped on a clean snapshot with only this patch. All 17 focused
  tests passed under Ubuntu WSL, including the redirect test. Formatting
  passed. Ruff still reports the baseline import order in `tests/test_cache.py`.

## 2. Observation discovery, 13 December 2026

The discovery control was frozen before the first implementation. Run
`python -m evaluation.memory_experiments.audit_observations` on the same
public exports. Each project gets a fresh temporary work directory and a
copy of its session index. The search receives only the question. For 136
of 200 questions, the existing question parser identifies one or more
steps mentioned in the question and present in the trajectory. Score the
first five returned IDs against those references. There are 564 targets,
of which at most 324 can fit. At most 112 questions can be complete at five.
The exported actions include their step labels, which helps literal search.
This is a development diagnostic for explicit references, with no claim
about implicit dependencies, general conversations or answer accuracy.

| Top five candidates | Referenced steps retrieved | Questions with every step |
| --- | ---: | ---: |
| Most recent steps | 76 | 19 |
| BM25 on actions | 236 | 89 |
| BM25 on actions and first/last result fragments (512 bytes) | 230 | 83 |
| BM25 on actions and full results | 224 | 75 |
| First D43 implementation, distinct term count | 70 | 38 |
| Fielded search, initial action phrase weight 0.75 | 227 | 80 |
| Fielded search, reviewed action phrase weight 4 | 234 | 83 |

The first D43 implementation rejected 61 of 136 questions for exceeding
16 terms. They count as misses. Its full-snapshot validation reused all
170 sessions on a second pass with identical bytes, but still parsed all
events. Across 50 projects the median cold/warm worker times were 172/174 ms.
Median search time for the 75 accepted questions was 188 ms, returning
2,289 bytes. Measurements include process startup and exclude the CLI's
separate extraction. The 3,618 rows occupied 961,756 bytes against 13,267,064
raw bytes. This is extra storage, since originals are still required.
The first version remains a failed development experiment.

**Review decision.** Keep observation search opt-in. With 128 terms,
512 tokens and 8,192 query bytes, no explicit-reference questions were
rejected. A single adjacent action pair now contributes the weight of two
individual action terms. This recovered seven explicit references. The
choice was informed by development data. Against simple action search
there were two complete-question gains and eight losses. In the earlier
0.75-weight run all 11 regressions had missing targets at ranks 6–14.
Action-only scoring of the same parsed fields recovered six of them.
For priority 5 compare complementary retrieval and adaptive limits.

The secondary diagnostic counts only steps cited by reference answers
and absent from the question. References enter scoring after search.
Among 247 additional references across 66 questions, the reviewed search
found 52 in the top five, versus 43 for plain actions, 47 for clipped
results, 48 for full results and 53 at the initial phrase weight.
Reference answers may omit useful evidence. Neither diagnostic scores QA.

The schema-v2 index consumed 990,826 bytes. All 170 warm sessions reused
their summaries. A regression test prevents JSON reparsing on a warm read
and a same-stat rewrite forces a rebuild. There was little measured speedup
including process startup, with median cold/warm times of 155/153 ms. Across
all 200 queries, median search time was 199 ms (p95 413 ms) and the median
report occupied 2,417 UTF-8 bytes. Search still scans source text.

The working and clean Windows suites ran 429 and 401 tests with two and
three skips respectively. All 15 focused tests passed under Ubuntu WSL.
The CLI test performs extraction, adds a session, searches and retrieves
an exact result. A query shared by an action and a different result can
rank either first. Test both candidates and disambiguate by action verb.
Formatting passed. The original unrelated Ruff finding remains.

## 3. Standing instructions, baseline

Before D44, `python -m evaluation.memory_experiments.integration b3 s7`
reproduced 105 frozen selectors and 191/193 literal names on the 35 public
MemoryCode development histories, with 33 histories complete and 259,018
output bytes. Cases 027 and 030 each missed one name. Literal coverage
cannot tell whether an instruction is still applicable.

The independent synthetic cross-provider fixture at
`work/memory_experiments/six-priorities/p3probe.py --baseline` used the
isolated priority 2 snapshot. At 10,000, 512 and 256 bytes, historical
selection included “Never import DEPRECATED_MODULE.” and omitted “Unless
maintaining the compatibility package.” At 10,000 bytes it included a
quotation, an example, a one-task import, the previous naming convention
and its replacement. It omitted the project-wide UTF-8 policy. None of the
assistant, tool, replayed or outside-project markers leaked. D41 labels its
output as history. Test D44 separately for authority, preservation of
exceptions, ambiguity and explicit omissions before considering active use.

### First D44 development screen

The frozen initial implementation excluded the entire Claude session for
one trusted inline T3 handoff. This suppressed the live correction, a later
UTF-8 policy and the compatibility exception. The obsolete Codex prefix
remained current. D35 had already separated historical content from the
live user message. Removing just the envelope exposed a second issue. The
compatibility exception became an orphan because it shared no noun with
its rule. A project-scoped question and a second sentence inside a quotation
could also be promoted to current. Hold D44 for another implementation pass.

Run `python -m evaluation.memory_experiments.audit_standing` against the b3
public development histories. The initial snapshot is saved locally under
`work/memory_experiments/six-priorities/p3-initial`. Score whole rule text
without metadata. Of 193 checked parameters, the eligible D41 text contained
191, D44 rule versions contained 162 before rendering and 22 appeared in
rules classified as current. At 5/10/20 KB the initial D44 view exposed
24/47/67, versus 158/191/191 for D41. At 10 KB it used 341,488 bytes across
35 histories, with complete coverage on five. Its 4,601 tentative groups
competed for output space. In one history four different naming prefixes
were all classified as current. These counts are diagnostic. A historical
literal can be obsolete, so maximizing the current count is inappropriate.

### Interrupted D44 revision, 14 December 2026

I tested a frozen copy of the partially implemented revision in
`work/memory_experiments/six-priorities/p3-resume`. The T3 live correction
and the compatibility exception now survived. Both naming conventions
were incorrectly current. A temporary migration instruction also blocked
an independent project rule.

On the same 35 development histories, rule detection retained 160/193
parameters. Rendering at 5/10/20 KB showed 32/42/56. Of 1,430 groups marked
in conflict, 1,159 were marked solely because of a possible scoped change.
The broad comparison accepted any shared topic word. One scoped change
linked to 101 candidate rules, which then competed for space as a single
unit. This measures why the code blocked those groups, without establishing
the true number of conflicts. Test subject and action agreement before
linking a change. Keep this intermediate snapshot out of production.

### D44–45 integration decision, 14 December 2026

Ship `instructions --standing` as an opt-in review aid. Keep the default
chronological view for broad recall. The independent T3 fixture now shows
the two incompatible prefixes as contested, keeps the project UTF-8 rule,
separates both task-only directives and retains both adjacent exceptions.
At 512 and 256 bytes, omitted groups are counted and exceptions never
appear on their own. The current view relies on the last extraction.

The narrower scoped comparison reduced groups blocked solely by an
unresolved scoped directive from 1,159 to 10 in the first corrected build.
That build still described five incompatible prefixes in one history as
current. Review added active and passive wording for quoted prefixes and
suffixes. All five now conflict. This is a development regression check.
The lexical parser can still miss changes, especially indirect references.

Across the same 35 histories the final view retained 159/193 names before
packing and 37/62/92 at 5/10/20 KB. Printing conflict reasons once per
connected group improved those counts from 35/60/81. At 10 KB it covered
eight histories completely, exposed 19 names in current rules, and used
329,774 bytes under conservative CRLF accounting. Median collection took
81 ms and the slowest history took 305 ms, excluding extraction, rendering
and process launch. The default CLI still matched all 105 selectors and
kept 191/193 names in 259,018 bytes. Standing guidance therefore offers
no demonstrated token or compliance gain over the default. No reader ran.

Windows ran 457 tests with two skips and a clean candidate ran 429 with
three skips. All 28 focused tests passed on Ubuntu WSL. Formatting and
changed-file lint passed. The pre-existing import-order warning in
`tests/test_cache.py` remains. Prioritize task-specific selection and
source verification in priority 5 before changing defaults.

## 4. Temporal review protocol, 14 December 2026

Freeze the following synthetic expectations before inspecting the new
implementation. D34 `find --current` reports Markdown status labels and
does not accept either time coordinate. Do not score that absence as a
wrong answer. Use the same observations for a simple latest-record control.

The project release channel starts as **blue**, recorded and effective
January 1. On January 4 a change to **green** is recorded for January 10.
On January 12 a correction to **amber** explicitly replaces green starting
January 10. A withdrawal recorded January 16 is effective January 15.
Treat all dates as midnight UTC in 2026. The first coordinate is effective
day, the second is knowledge cutoff. Values in each row are fixed in order.

| Effective days | Known by | Expected project channel |
| --- | --- | --- |
| 1, 9, 10 | 3 | blue, blue, blue |
| 9, 10, 11 | 11 | blue, green, green |
| 9, 10, 11, 15 | 12 | blue, amber, amber, amber |
| 14, 15, 16 | 16 | amber, unknown, unknown |

Independently test equal-time contradictory values, an identical duplicate,
a separate branch, an offset crossing midnight and a narrow byte limit.
Reversing input order must preserve the answer. A later correction outside
the knowledge cutoff must not appear in the answer, citations or fields.
The channel is a synthetic illustration, separate from downstream QA.

### Initial D46 review, 14 December 2026

Run `python -m evaluation.memory_experiments.audit_temporal` with no
project configuration. The first implementation saved four events to a
temporary ledger and recovered all 13 expected values, versus 10 for the
latest visible recording. For the two post-withdrawal queries the answer
contained no active value and reported the cited withdrawal. All reports
were byte-identical when input order was reversed, when future records
were physically removed, and when adding a duplicate and a separate branch.
The 13 reports totaled 6,813 bytes and the four-event file used 1,322 bytes.
This tests manually supplied facts and dates. It establishes neither
source authenticity nor automatic extraction accuracy.

Hold the initial version for correction. Synchronizing two writers just
before publication yielded two successful responses but only one new event
on disk. Equal values with a shared start and mixed open/closed intervals
raised a sorting error. A Unicode line separator in a saved value made the
ledger unreadable. Invalid offset minutes were normalized and conversion
outside the UTC date range raised an uncaught exception. Recheck each
against the revised writer. The local snapshot is in
`work/memory_experiments/six-priorities/p4-initial`.

### D46 acceptance, 14 December 2026

The revised ledger retained 13/13 versus 10/13 on the frozen synthetic
queries, with unchanged file and report sizes. On the isolated Windows
snapshot the median read, query and render took 2.94 ms over 13 calls.
Four separate appends took 83 ms in total. These small-sample timings
include filesystem access but exclude CLI startup and human curation.
Each append rewrites the ledger, so this test says little about large files.

In a separate simultaneous start with ten Windows processes, one append
succeeded and nine reported busy. The acknowledged ID was present. Retrying
each busy request serially left all ten unique IDs. The automated two-process
test forces contention during publication. The previous interval, offset,
UTC overflow and Unicode failures now pass. Review also caught nonstandard
JSON constants and uncaught parser recursion errors. The regression uses
an unclosed nested array because deeply nested valid JSON can parse on some
Python builds and a well-formed future record must stay outside the cutoff.

Windows ran 479 tests with three skipped in the checkout and 451 with four
skipped in the isolated snapshot. Ubuntu WSL passed all 22 focused tests.
Formatting and change-specific lint pass. The existing import ordering in
`tests/test_cache.py` still fails full lint. Keep this manual ledger opt-in.
A killed writer can leave a lock, and a citation alone cannot verify a claim.
These results measure temporal resolution, with no model calls or QA scores.

## 5. Retrieval and verification controls, 14 December 2026

Run `python -m evaluation.memory_experiments.audit_fusion` on the same 50
public AMA development exports. Two runs returned identical aggregates.
Rank BM25 actions and BM25 actions plus full output separately. Combine
by alternating candidates starting with actions, or by adding reciprocal
ranks with offset 60. Deduplicate by step within a trajectory. Remove the
exporter's entire step heading in the masked indexes, leaving the question
and original content unchanged. Reference answers enter only after ranking
and packing. Counts below require every cited step in the specified set.

| Diagnostic | Actions | Full | Alternate | Reciprocal ranks |
| --- | ---: | ---: | ---: | ---: |
| Explicit, top 5 of 136 questions | 89 | 75 | 85 | 86 |
| Explicit, masked top 5 | 29 | 27 | 28 | 33 |
| Explicit, top 10 | 98 | 89 | 96 | 99 |
| Explicit, 16,000 bytes | 99 | 92 | 100 | 99 |
| Additional, top 5 of 66 questions | 12 | 13 | 14 | 16 |
| Additional, 16,000 bytes | 20 | 25 | 21 | 20 |
| Mean bytes per question across 200 packed reports | 14,400 | 15,189 | 15,195 | 15,190 |

Every packed arm uses the same whole action/result blocks with session
and call IDs, skipping blocks that cannot fit. Byte counts exclude prompts
and model overhead. These are independent ranking controls before D47.
Masking tests sensitivity to the export format. It does not establish that
the remaining cases require semantic understanding. Reciprocal ranks won
four and lost four explicit questions against action search after packing.
Full results recovered 140/247 additional steps versus 118 for actions,
while losing seven complete explicit questions net. Avoid adopting a single
fusion rule on these results. Check D47 under both candidate and byte limits,
with separate scoring for source integrity and missing evidence. No reader
or judge ran, and no new confirmation queries were opened.

### Interrupted D47 draft, 15 December 2026

The initial implementation passed seven focused Windows tests. Independent
synthetic checks found two non-round-tripping citations. The file verifier
rejected a generated knowledge line reference, and the session verifier
did not recognize the generated Claude section. The citation collector
also returned an empty set for a withdrawn fact with two sources. Hold
integration pending fixes, including bounded reads and avoiding one full
lookup process per observation candidate.

For the timing control use `python -m evaluation.memory_experiments.audit_retrieval --sample`.
The sample takes the first question in cases 001, 006, through 046, chosen
by index before scoring. The local draft copy lives under
`work/memory_experiments/six-priorities/p5-control` with the committed
`a249791` dependencies. The ten cold queries took 28.59 s total, median
2.76 s including worker startup, index updates and report serialization.
All 180 returned tool locators matched independent source and line checks.
The reports totaled 155,474 bytes. The top five contained every explicit
step for 6/10 questions, increasing to 7/10 with the full 16,000-byte
report. These are discovery reports containing metadata. Reading result
bodies would add cost. D43 counts the compact JSON encoding of the value
and extra data for its size field. The first audit incorrectly compared
that field to raw string length and stopped on the first case. The corrected
audit checks the encoded size. Repeat on the revised implementation and
use the full 200 questions for the development comparison.

### D47 integration, 15 December 2026

The revised verifier reopened generated file, Claude and Codex USER
citations, and reported both evidence sources for a withdrawn fact.
The first ten-question run with a single batched D42 verification scan
per query took 4.79 seconds (457 ms median) versus 28.59 seconds for
per-candidate lookups. Both returned 180 correct references. Ranking
also changed, so this timing comparison covers the entire revision.

Run the following on the public development exports, choosing new output
names. The last two commands use tiktoken 0.12.0 with cached o200k_base.

```text
python -m evaluation.memory_experiments.audit_retrieval --requests compact.gz
python -m evaluation.memory_experiments.audit_retrieval --replay-layout compact.gz verbose.gz
python evaluation/memory_experiments/tokens.py compact.gz compact.jsonl
python evaluation/memory_experiments/tokens.py verbose.gz verbose.jsonl
```

Sum column four (one-based) in each JSONL. The replay restores repeated
session identifiers, verification wording and field labels at the same
16,000-byte cap. It reproduced the ten original reports byte for byte
and matched the full pre-compaction run's total bytes and locator count.
The first compaction attempt shortened the text used for tie-breaking.
It changed tied ordering on four sample questions and increased tokens
from 47,899 to 48,580. Keeping that text stable and sharing session IDs
between line references reduced this to 39,420. All ten prefixes matched.

| Public AMA development, 200 questions | Batched, verbose | Batched, compact |
| --- | ---: | ---: |
| Verified tool locators | 3,386 | 3,741 |
| Total response bytes | 2,967,272 | 2,640,817 |
| Response tokens, offline proxy | 908,721 | 743,922 |
| All explicit steps present, 136 questions | 104 | 105 |
| Explicit steps located, 564 targets | 368 | 379 |
| All additional steps present, 66 questions | 32 | 34 |
| Additional steps located, 247 targets | 119 | 130 |

Every verbose locator was retained. The 18.14% proxy reduction covers
discovery output only. It excludes reader input outside the report, tool
bodies and follow-up calls. These metrics cannot establish answer quality.
The compact run took 117.6 s, median 583 ms, including process launch,
observation refresh, verification and formatting. The verbose run took
101.0 s, median 483 ms. Concurrent test workloads differed. No latency
gain from compaction is established. Neither run includes initial extraction.

At five hits the compact route completed 83 explicit questions versus
89 with action BM25, while recovering 53 additional references versus 43.
At ten it completed 97 explicit questions. The 20-candidate ceiling and
lexical matching remain limits. Keep tool search opt-in. The diagnostic
checks every returned call ID, action and result line and encoded result
length. It measures pointers, unlike the earlier whole-result packing test.
All fixtures were public development or synthetic. No live inference.

Windows ran 499 tests (three skipped), the isolated copy 471 (four skipped),
and Ubuntu WSL passed all 20 focused tests. Formatting passed. Full lint
still reports only the unrelated `tests/test_cache.py` import order.

## 6. Paired evaluation plan, 15 December 2026

Before evaluating the new comparison harness, froze the existing 440
development questions in 185 histories at `988518e`. The local file
`work/memory_experiments/six-priorities/p6-development.json` has SHA-256
`6333336c46c343dabff66210e0c1719c21ab4acc2d11fd98ce9ba9d9d50ad48d`.
It pins the 100 previously exposed LongMemEval questions including dates
and b3 history rows, the 200 AMA questions and 50 steps files, and the
140 MemoryCode tasks and 35 session files. No answers or judgments enter
the input manifest. Separately pin adapter settings and any additional
rendering inputs such as task context when building the runs.

Use 20,000 UTF-8 bytes including citations for the main paired comparison.
Keep recency and BM25 controls, report missing evidence and failed rows,
and separate citation discovery from full evidence delivery. Compare
complete eligible turn retrieval, complete explicitly requested steps and
literal instruction parameters by suite. Report task counts and resample
at history level. Downstream evaluation requires identical reader and judge
conditions and context hashes. Never assign archived answers to new inputs.

### Independent delivery audit, 16 December 2026

Run `python -m evaluation.memory_experiments.audit_delivery delivery04`
with a fresh local name and the pinned development manifest and D47
`p5-all.gz` reports under `work/memory_experiments/six-priorities/`.
The script checks both hashes, reconstructs all 185 history groups and
440 questions and writes hashes of the selected contexts before loading
references. Local run `delivery03` adds paired controls. All three runs
returned identical primary totals. The synthetic checks are in
`evaluation.memory_experiments.test_audit_delivery`. This is an
independent analysis of existing selectors, separate from the planned
cross-system comparison harness.

| Complete evidence | 5,000 bytes | 10,000 bytes | 20,000 bytes |
| --- | ---: | ---: | ---: |
| LongMemEval local research selector, 96 annotated questions | 85 | 94 | 96 |
| MemoryCode D41, 35 dialogues with four tasks each | 28 | 33 | 33 |
| AMA named steps, 136 questions | 65 | 83 | 97 |
| AMA additional reference steps, 66 questions | 8 | 15 | 26 |
| AMA union of both sets, 169 questions | 51 | 72 | 93 |

Four LongMemEval questions have no eligible turns. The two misses at
10 KB were 030 and 081. D41 retained 191 of 193 literal parameters at
10 KB and 20 KB. The other two are absent as exact literals in mentor
text (027 and 030). Count the dialogue once for this task-independent
measure. Presence says nothing about compliance, scope or supersession.

For AMA the 16,000-byte D47 locator report stays separate. Simulate
opening each identified pair by using its original whole public step,
including the step label. Pack by rank, skipping blocks that do not fit.
At 20 KB, 13 union cases could not fit even with perfect selection, 50
more lacked a candidate, and 13 more lost a candidate during packing.
In that order the corresponding counts for named steps were 10, 23 and 6.
The overlap between question and reference mentions is counted once.
Thirty-one questions have neither kind of usable reference.

Raw BM25 covered 98 union sets against 93 for D47 expansion. D47 gained
11 and lost 16, including 14 losses with missing candidates. The difference
was −2.96 percentage points (95% paired interval −10.30 to +3.95). Using
only the first 20 BM25 candidates dropped its score to 85, sharing seven
losses with D47. The cap is one source of loss. It cannot explain all
the ranking differences.

### Candidate depth sensitivity

The local diagnostic `depth_audit.py` in the same ignored directory
replays the D43 search with an in-process test override of 100 candidates
on public exports and temporary work directories only. It verifies
pairs with the D42 batch implementation and checks that the first 20
candidate IDs equal the archived D47 set. Keep the D47 order of those
first 20, then append deeper D43 hits. Keep every previously packed block.
The public CLI limits and worker deadlines are unchanged. The run saved
the candidate lists and chosen IDs in `depth01/orders.json` before scoring.

| Candidates | Union located | Union delivered | Complete named sets | Context tokens |
| --- | ---: | ---: | ---: | ---: |
| 20 | 109 | 93 | 97 | 900,964 |
| 40 | 131 | 99 | 103 | 1,040,082 |
| 60 | 140 | 102 | 105 | 1,065,662 |
| 100 | 152 | 103 | 105 | 1,082,923 |
| Raw BM25 without a candidate cap | — | 98 | 97 | 1,101,326 |

These context-only counts cover all 200 questions with chronologically
rendered blocks and tiktoken 0.12.0 o200k_base. The simulation excludes
discovery, verification messages, actual tool-result wrappers and inference.
If a reader also sees every D47 discovery report, the 20-candidate path
would use about 1,644,886 proxy tokens before further overhead, 49.4%
above raw BM25. Keep intermediate rankings internal where possible.

At 60 candidates the union gained nine cases over 20 at an 18.3% increase
in context tokens. Against uncapped BM25 it gained 11 and lost seven,
+2.37 points (95% paired interval −2.44 to +7.39). Intervals resample
trajectories within domains 10,000 times using the existing fixed seed.
These are exploratory development comparisons. The extra candidates can
only add blocks by construction. No inference, official scoring, external
system comparison or default change occurred. Test deeper internal lookup
when the first pass leaves capacity. Do not infer reader accuracy gains.

### D48 integration and paired development results, 16 December 2026

Ran the [controlled evaluator](../evaluation/memory_experiments/controlled.md)
on the frozen development groups above. All 440 questions received
contexts before labels were read. Runs used only local data. The shared
renderer charges UTF-8 bytes for citations, metadata and separators,
preserves indentation and validates numbered sentences against their
exact sources. Citation hits and whole-source delivery are separate.
The label exporter now rechecks histories and questions. Imported
downstream scores bind the question, history, retrieval settings, byte
budget and rendered context, with one reader and judge configuration.

The counts below require all annotated turns, all explicitly named steps,
or every literal mentor rule parameter for a task. The last measure
is a diagnostic on historical instructions. It cannot establish code
compliance. All four tasks of a dialogue share a rule set. BM25 uses
the task question, so its selection can vary across the four tasks.

| Development set at 20,000 bytes | Oldest | Recent | BM25 | Candidate | Paired change vs BM25, 95% interval |
| --- | ---: | ---: | ---: | ---: | ---: |
| LongMemEval, 96 annotated questions | 1 | 5 | 72 | 96 local | +25.0 points [16.7, 34.4] |
| AMA, 136 questions naming steps | 48 | 59 | 98 | 126 named first | +20.6 [14.1, 27.1] |
| MemoryCode, 140 task contexts | 36 | 32 | 22 | 128 D41 | +75.7 [63.6, 87.1] |

The three paired comparisons gained 24, 28 and 106 tasks respectively
and lost none. Intervals use 10,000 seeded history-level bootstrap draws
with AMA domains as strata. Development reuse and the choice of diagnostic
limit generalization. Four LongMemEval questions lack eligible turns.
Sixty-four AMA questions lack in-history explicit targets. D41 sees no
user-role items in raw AMA steps. Its empty output there is inapplicable.

| 20 KB candidate | Target hits | BM25 / candidate proxy tokens | Mean retrieval ms, BM25 / candidate |
| --- | ---: | ---: | ---: |
| LongMemEval local | 172/172 | 446,674 / 466,301 | 31.5 / 49.1 |
| AMA named first | 438/564 | 1,108,994 / 1,113,116 | 10.1 / 11.6 |
| MemoryCode D41 | 189/193 per 35 dialogues | 140,242 / 365,552 | 7.7 / 8.6 |

Tokens are context-only o200k_base counts across every task including
unscored questions. At 10 KB the respective candidates delivered 94,
116 and 104 complete tasks using 237,413, 568,260 and 269,232 tokens.
The respective BM25 counts were 61, 78 and 22. The 20 KB runs spent
15.0 seconds in recorded control input, generation, validation, write
and import stages combined. The separate candidate adapters took another
4.9 seconds for LongMemEval and 2.3 seconds for AMA retrieval. These are
single Windows measurements. Source preparation, extra serializations,
scoring, process startup and tokenization are outside those timers.
Final frozen comparisons occupy 72.7, 45.4 and 23.3 MB. Retaining all
intermediate exports, controls, sensitivity runs and reports costs
550.6 MB at 20 KB and 458.0 MB at 10 KB. These are evaluation artifacts.
There were zero provider calls, retries, model writes or paid API costs.

#### Checks that changed the interpretation

- LongMemEval uses the pinned b3 turns and question date. The local
  research ranker uses the date separately, expands lexical forms and
  time units, and scores neighboring turns and sessions. Removing the
  date from just the lexical query improved BM25 to 77/96 and 71/96
  at 20 and 10 KB. The local advantage at 20 KB remained 19 questions.
  At 10 KB it missed 030 and 081, losing 030 to BM25. Keep the larger
  budget available. All eligible targets fit at 20 KB.
- AMA ranks question-named steps first and fills from the same BM25
  ranking. The diagnostic uses the same step parser, so this tests
  packing and reference resolution. All ten remaining named sets at
  20 KB exceed the whole-block cap, with the largest requiring 270,995
  bytes. At 10 KB twenty sets exceed the cap. On the 66 questions with
  additional steps mentioned in the reference, prioritization fell from
  31 to 30 complete sets at 20 KB and from 13 to 12 at 10 KB. For the
  union of both target types it rose from 99 to 123 of 169 at 20 KB
  and from 67 to 98 at 10 KB. References enter scoring only. This
  experiment uses flat histories and is independent of D47 verification.
- MemoryCode case 031 exposed a renderer issue. Adding speaker prefixes
  after D41 restored chronological order could evict high-priority late
  instructions. On overflow, the audit variant reserves the first pass's
  total speaker bytes and lets the selector choose again. The final cap
  still applies. Short IDs use one-based session.turn coordinates.
  The table counts each dialogue once and tokens across all 140 tasks.

| D41 variant | Complete at 20 KB | Tokens | Complete at 10 KB | Tokens |
| --- | ---: | ---: | ---: | ---: |
| Original renderer | 32/35 | 365,552 | 26/35 | 269,232 |
| Compact citations | 32/35 | 342,924 | 27/35 | 263,692 |
| Reserve metadata | 33/35 | 365,624 | 30/35 | 268,896 |
| Both | 33/35 | 342,456 | 33/35 | 263,580 |

Both changes at 10 KB retained all 191 available literal parameters,
with 27.9% fewer proxy tokens than the original 20 KB arm. Mean selection
time rose from 8.6 to 14.2 ms. Cases 027 and 030 lack one exact literal
each in mentor text. The short citation and reservation experiments apply
only to the evaluation renderer. Ordinary instructions output is unchanged.

#### Reproduction and release decision

Use the local pinned pilot exports and development manifest described
above plus the speaker metadata hashes in delivery03/supplement.json
(SHA-256 fdf817150081587ee73cdba3e5a34faffda6a9b333d214b5de32c3686f53fcb8).
The generic exporter continues to exclude sealed directories. This audit
uses the previously exposed 100-question b3 export by manifest hash.
Use fresh names in the commands below. The recorded runs were controlled01
and controlled02. The optional token step needs a local Python environment
with tiktoken 0.12.0 and cached o200k_base data.

~~~powershell
foreach ($cap in 20000,10000) {
    $name = "repeat-$cap"
    python -m evaluation.memory_experiments.audit_controlled $name $cap
    python -m evaluation.memory_experiments.audit_controlled $name sensitivity
    python -m evaluation.memory_experiments.audit_controlled $name reserve
    $base = "work/memory_experiments/six-priorities/$name"
    foreach ($dir in $base,"$base/sensitivity","$base/reserve") {
        python evaluation/memory_experiments/tokens.py "$dir/requests.gz" "$dir/tokens.jsonl"
    }
}
~~~

Keep the reviewed features opt-in. No new official answer scores, live
reader tests, cross-product runs or confirmation results were obtained.
The [earlier QA screen](memory-qa-screen.md) and [coding screen](memory-development-screen.md)
used different contexts. Next test a bounded excerpt for oversized steps,
protect space for dependencies and evaluate answers on frozen paired
inputs with a newly approved inference budget. Preserve independent
confirmation data until the reader and retrieval settings are locked.

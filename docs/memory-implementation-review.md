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

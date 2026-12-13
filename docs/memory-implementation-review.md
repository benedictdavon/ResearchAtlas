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

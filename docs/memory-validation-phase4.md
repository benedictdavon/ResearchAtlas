# Phase 4: independent validation and cross-benchmark evaluation

Status: **protocol frozen, results pending.** This page is committed before any held-out case is prepared, so the
frozen protocol in section 4 can be checked against Git history. Results are added in later commits.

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

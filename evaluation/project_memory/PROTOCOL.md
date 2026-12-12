# Project-memory offline evaluation: frozen protocol

Committed before any held-out case was run through the arms or scored. The commit that adds this file is the freeze; results are
reported against it in [docs/project-memory-evaluation.md](../../docs/project-memory-evaluation.md).

## What is fixed

- **Cases.** 12 scenario generators in `scenarios.py` (plan P6 list). Development split: seed 1101. Held-out split:
  seed 2202, which changes every id, value, date and distractor order. The development split was used to debug the
  harness. Before the freeze, held-out cases were generated only inside the automated checks in
  `test_project_memory.py` (split separation, no expected value in a query); those checks print no held-out value
  on success, and no held-out case had been run through the arms or scored.
- **Arms.** A (native thread + project grep), B (prior release 488ee3d: INDEX + default `find`), C (B + state page
  and active handovers at startup), D1 (C + `find --current`), D2 (C with the current code's ingestion, search and
  paths), D (D2 + `find --current` + `--ranked` fallback when the default finds nothing + `state`). Same config,
  transcripts, knowledge and working-memory pages for every arm that may use them.
- **Reader policies.** `snippets` (an arm reads only command output) and `open-section` (every arm with an atlas
  also opens the first knowledge section its default `find` printed). Both are reported; neither is preferred.
- **Checks** (per scenario, in `scenarios.py`): facts, citations, current, correction, duplicates, job_check,
  missing_unreachable, conflict, no_contamination, startup_budget. A case passes when all its checks pass and it has
  no correctness blocker (cross-project leak, superseded value presented as current, lost user correction).
- **Measurements.** Fact recall, citation coverage, blockers, superseded-as-current lines, contamination, duplicate
  evidence, context characters, retrieval seconds (CLI wall time), extraction cold/warm seconds, work-folder bytes.

## Development-phase changes (disclosed)

Made after looking at development results and before the freeze: scenario 01's current thread became a later thread
(the memory question is recovery after the switch); scenario 04's entry used `**Result:**` where the format requires
`**Current:**`, and its query became `exp-N macro-F1`; the `open-section` reader policy was added after scenario 05
showed that `find` prints only three lines of a section; scenario 08's query no longer names the job id it asks the
memory to recover; scenario 09's values vary between splits. No ResearchAtlas code was changed in response to the
evaluation.

## Decision rules (from the plan, adapted to offline measurement)

- Keep C over B if C passes at least two more held-out cases than B, with no correctness blocker that B does not
  have. Usage and time to first correct action need live trials; without them the efficiency side stays open.
- Keep D's retrieval additions (`--current`, ranked fallback) over C under the same rule, judged on D1 against C.
  Keep the ingestion, path and cache fixes (D2) regardless of score, as correctness fixes, unless they add a blocker.
- Report every arm, both reader policies, both hosts that ran, development and held-out, including cases where a
  simpler arm wins.

## After the held-out run

No change to `atlaslib/`, `scenarios.py` or the scoring in `harness.py` because of held-out results. A defect found
afterwards is reported with results before and after its fix.

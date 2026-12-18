# Project memory reliability and token benchmark

Measured on 2026-12-12 against ResearchAtlas `76061b0` with the local D38–D40 changes. All data is synthetic.
The evaluation uses a stricter scorer than the original P6 report. These are retrieval and context measurements.
No live model answered the tasks.

## Results

Each row is a paired run over the same 12 holdout cases. Counts cover the complete assembled input context per
case, joined by newlines and tokenized per case before summing. The two token columns use tiktoken 0.12.0 on
Windows Python 3.12.9. WSL independently reproduced the pass counts.

| Policy | Passed | o200k_base | cl100k_base |
|---|---:|---:|---:|
| 76061b0 snippets plus optional commands | 11/12 | 5,661 | 5,712 |
| 76061b0 full, including opening the top section | 12/12 | 6,120 | 6,168 |
| 76061b0 simple, opening the section and skipping optional searches | 12/12 | 4,883 | 4,907 |
| Updated compact workflow | 12/12 | 3,849 | 3,877 |

The compact workflow saved **2,271 o200k tokens (37.1%)** against the full workflow, or **1,034 (21.2%)**
against the simple workflow. The simple baseline shows how much an agent could already save with instructions
alone. The full baseline's optional queries are experimental. The stock CLI does not automatically run them.
The snippet-only miss involved a successful retry below the snippet cutoff. All three policies that opened the
section recovered it. The compact run retrieved all required facts on the eight cases with fact checks and
all required citation targets on the three cases with citation checks.

The development split reproduced the same pass pattern. Full, simple and compact consumed 6,133, 4,893 and
3,857 o200k tokens respectively. The two splits vary values and identifiers within the same scenario families.
The holdout scenarios were previously inspected. Treat them as regressions, not a new blind accuracy estimate.
Temporary directory names can change token counts slightly between runs. Neither tokenizer measures Claude
billing. Provider wrappers, reasoning, tool-call overhead, completions and prompt caching are excluded.
The scorer checks evidence and explicit signals. It cannot establish whether an agent will act correctly.

## Workflow

1. Read the index, current state and relevant handover when continuing work. On a routine task, skip unrelated
   history. The benchmark includes the same startup pages for every policy.
2. Use `researchatlas state --brief --check` to surface inconsistencies. Reconcile warnings. Run
   `--verify-evidence` only if artifact pins were recorded. Check job liveness from the actual runner.
3. Use `researchatlas find --open <terms>`. Follow citations, resolve conflicts and read beyond a truncation
   marker before applying a decision. Reserve `--current` and `--ranked` for unresolved queries.
4. For strict projects, review [selection settings](configuration.md#restrict-session-selection). The first
   refresh re-parses source data after the revision change. Keep shared notes under one coordinator.
   See [recovery behavior](cli.md#reliability-and-compact-reading-options-d38d40).

For comparable scoring the benchmark collects warnings with `state --brief` without `--check`. A deliberately
stale worker is an expected warning. During real work use `--check` and stop to reconcile the conflict.

## Verification and reproduction

Windows Python 3.11.17 and 3.12.9 each ran 392 unit tests with one symlink-privilege skip. WSL Python 3.14.4
passed all 392. All three passed 11 evaluation self-tests. The independent audit went from two controls passing
and 14 targeted failures to 16 passes on both hosts. The integrated suite incorporates the probes. Do not add
the independent count to the unit total. A separate Windows process was terminated immediately after installing
the first changed Markdown file. Search refused the partial publication, recovery restored the original bytes,
and a clean retry published the update.

Run these from the repository root with Git history available. Only `--tokens` requires the optional tiktoken
package and its public vocabulary files. A first tokenizer run may download the vocabularies. There is no
model inference or API key requirement. Keep the JSON outputs outside the source tree.

```sh
python -B -m unittest discover -s tests
python -B -m unittest evaluation.project_memory.test_project_memory
python -B -m evaluation.project_memory.compare --split holdout --tokens --out ../holdout.json
python -B -m evaluation.project_memory.compare --split dev --tokens --out ../dev.json
```

See the [paired runner](../evaluation/project_memory/compare.py), [scorer](../evaluation/project_memory/harness.py)
and [regression tests](../tests/test_memory_reliability.py). Live cross-provider success rates and savings remain
unmeasured. Check representative, authorized, non-sensitive provider sessions before trusting unattended ingestion.

## Integration check, 16 December 2026

The research branch combines D38–D40 with the [later memory features](memory-implementation-review.md).
The bounded workers for `tool-result` and `retrieve` now hold the publication lock while reading. A synthetic
regression checks both commands during an active write and after interruption, then verifies retrieval
after recovery. Keep the work directory local to one environment.

Windows ran 500 repository tests with three skips. Ubuntu WSL passed all 500. Both hosts passed the
11 project-memory and 34 memory-experiment self-tests. The token measurements above remain the earlier
synthetic benchmark. Integration testing did not involve provider calls.

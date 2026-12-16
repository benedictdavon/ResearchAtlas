# Controlled offline context evaluation

The controlled evaluator generates label-blind contexts for the same normalized histories and questions, then joins
evidence labels in a separate command. It runs four context methods:

| System ID | Meaning |
| --- | --- |
| chronological | Simple oldest-first history packing |
| recency | Simple newest-first selection, rendered back in history order |
| bm25 | Simple lexical baseline using ResearchAtlas atlaslib.find.BM25 |
| d41 | The actual atlaslib.instructions.select implementation from D41, given user-role evidence only; timestamp-aware shared rendering |

Each method sees the same input history, question, and UTF-8 byte cap. The context budget includes citation text and
paragraph separators. The BM25 and D41 names identify the implementation accurately; neither is a downstream
answer-quality result. There is no D47 adapter here because D47 expects ResearchAtlas indexed sources and verified
source citations; D41 is the real production selector that can be applied directly to this common evidence form.

The CLI is python -m evaluation.memory_experiments.controlled. It uses only the Python standard library and files.
It never starts a reader, judge, provider, external service, or imported adapter.

## Synthetic example

Run the example from the repository root:

    python evaluation/memory_experiments/examples/controlled/run_synthetic.py

It creates invented histories and labels, freezes contexts first, joins labels second, validates the artifacts, prints
paired retrieval diagnostics, and removes its isolated temporary directory on exit.

## Common input format

Histories and questions are separate UTF-8 JSONL files. Every history row has:

    {"cohort":"public-development","scope_id":"case-001","history_id":"history-001","evidence":[{"source_id":"turn-001","order":0,"role":"user","text":"Use snake_case."}]}

Each evidence source has a stable source ID, a unique nonnegative order within its history, a role (user, assistant,
or other), and nonempty text. Optional speaker and timestamp metadata are retained in the history digest and prefixed
to rendered evidence for every system. This preserves LongMemEval turn roles/times and MemoryCode mentor/mentee names;
the prefixes count against the UTF-8 budget. Evidence text retains code indentation and blank lines.
Whitespace in speaker and timestamp metadata is normalized before hashing. LongMemEval questions include
the date on a separate first line when available.

Each query row has:

    {"cohort":"public-development","scope_id":"case-001","history_id":"history-001","question_id":"q-001","query":"What naming rule applies?"}

Use synthetic-development for invented fixtures. Other cohort names fail closed. Unknown fields also fail closed so
answer labels cannot be hidden in the label-blind inputs. A prepared run rejects unreferenced histories, duplicate
IDs, unknown history references, mixed cohorts, and incomplete query coverage.

## Freeze and score

First export only histories and questions. Freeze creates a new output directory containing canonical copies of both
inputs, contexts for all four methods, a manifest, and SHA-256 checksums:

    python -m evaluation.memory_experiments.controlled freeze --histories histories.jsonl --queries queries.jsonl --out fresh-run --budget 20000
    python -m evaluation.memory_experiments.controlled validate fresh-run

The output directory must not exist. The four systems receive an identical digest of the history, query text, and
budget/rendering rule. The context file also records its exact UTF-8 byte count and digest, selected citations,
considered evidence count, implementation settings, and provenance.

Create a scoring JSONL only after freezing. Each row carries history_sha256 and query_sha256 from its frozen context
row, binding the labels to those exact inputs. A row is either explicitly scorable with source IDs, or explicitly
unknown with scorable:false and expected_source_ids:null. A known empty target list uses scorable:true and
expected_source_ids:[]; its expected count is zero while coverage and completeness stay undefined:

    {"scope_id":"case-001","history_id":"history-001","question_id":"q-001","history_sha256":"<frozen history digest>","query_sha256":"<frozen query digest>","scorable":true,"expected_source_ids":["turn-001"],"diagnostic":"synthetic source annotation"}

Then join those labels to the frozen contexts:

    python -m evaluation.memory_experiments.controlled score fresh-run labels.jsonl --out fresh-retrieval-report

Scoring requires exactly one row per frozen question. It rejects missing, duplicate, extra, or out-of-history targets.
The report counts cited sources in `coverage` and `complete`. Paired comparisons use these citation metrics.
`whole_source_ids`, `whole_coverage` and `whole_complete` separately require the entire source in one verbatim
block. A valid sentence citation can satisfy the first metric while omitting important evidence. Each row distinguishes `unknown`,
`known_zero_targets`, and `scored` coverage. Paired totals keep unknown labels and known zero-target questions separate;
neither is treated as a zero-coverage loss. These are retrieval diagnostics only; they do not establish answer accuracy.

Scoring outputs also use a new directory. Frozen inputs, contexts, labels, reports, and downstream results are never
overwritten by this CLI.

## Prepared benchmark workflows

The exporters read already prepared public development artifacts. export-benchmark reads only the question and
history artifacts listed below. It does not open reference.json, answer files, or judge files. export-labels
requires a frozen run, checks histories and queries against a fresh input export, then reads the fields needed for
separate retrieval diagnostics. It also refuses prepared directories named as holdout, confirmation, reserve, or
unseen inputs.

For PowerShell, create a fresh scratch root before running the commands:

    $evalRoot = Join-Path $env:TEMP ("researchatlas-controlled-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $evalRoot | Out-Null

LongMemEval accepts the prepared S development sample (for example work/longmemeval/s2) with its B full-history
context. Do not use Oracle, holdout, confirmation, or other sealed cases:

    python -m evaluation.memory_experiments.controlled export-benchmark longmemeval work/longmemeval/s2 --histories "$evalRoot/lme-histories.jsonl" --queries "$evalRoot/lme-queries.jsonl"
    python -m evaluation.memory_experiments.controlled freeze --histories "$evalRoot/lme-histories.jsonl" --queries "$evalRoot/lme-queries.jsonl" --out "$evalRoot/lme-run" --budget 20000
    python -m evaluation.memory_experiments.controlled export-labels longmemeval work/longmemeval/s2 --run "$evalRoot/lme-run" --out "$evalRoot/lme-labels.jsonl"
    python -m evaluation.memory_experiments.controlled score "$evalRoot/lme-run" "$evalRoot/lme-labels.jsonl" --out "$evalRoot/lme-report"

AMA-Bench exports the prepared pilot's task, steps, and questions. Its score file marks explicit step numbers in the
question as a narrow development diagnostic; it does not treat the reference answer as a retrieval target:

    python -m evaluation.memory_experiments.controlled export-benchmark amabench work/amabench/pilot --histories "$evalRoot/ama-histories.jsonl" --queries "$evalRoot/ama-queries.jsonl"
    python -m evaluation.memory_experiments.controlled freeze --histories "$evalRoot/ama-histories.jsonl" --queries "$evalRoot/ama-queries.jsonl" --out "$evalRoot/ama-run" --budget 20000
    python -m evaluation.memory_experiments.controlled export-labels amabench work/amabench/pilot --run "$evalRoot/ama-run" --out "$evalRoot/ama-labels.jsonl"
    python -m evaluation.memory_experiments.controlled score "$evalRoot/ama-run" "$evalRoot/ama-labels.jsonl" --out "$evalRoot/ama-report"

MemoryCode exports the prepared pilot's mentor/mentee turns and task questions. Its official labels score generated
code compliance rather than evidence turns, so retrieval coverage is explicitly unknown. Do not turn rule regexes
into presumed source annotations:

    python -m evaluation.memory_experiments.controlled export-benchmark memorycode work/memorycode/pilot --histories "$evalRoot/mc-histories.jsonl" --queries "$evalRoot/mc-queries.jsonl"
    python -m evaluation.memory_experiments.controlled freeze --histories "$evalRoot/mc-histories.jsonl" --queries "$evalRoot/mc-queries.jsonl" --out "$evalRoot/mc-run" --budget 20000
    python -m evaluation.memory_experiments.controlled export-labels memorycode work/memorycode/pilot --run "$evalRoot/mc-run" --out "$evalRoot/mc-labels.jsonl"
    python -m evaluation.memory_experiments.controlled score "$evalRoot/mc-run" "$evalRoot/mc-labels.jsonl" --out "$evalRoot/mc-report"

The export command for AMA-Bench and MemoryCode uses their prepared pilot directories. It does not run their
sampling, atlas ingestion, curation, answer generation, or official scoring steps.

## External context imports

An external system can consume histories.jsonl, queries.jsonl, and manifest.json from a frozen run. It returns one
JSONL row per question with scope_id, history_id, question_id, history_sha256, query_sha256, budget_sha256, settings,
settings_sha256, context, context_sha256, context_utf8_bytes, and evidence. Each evidence item has source_id, a
citation and the corresponding evidence. `[source_id]` requires the whole source. `[source_id:index]` requires
the exact zero-based D41 sentence at that index. Both include the original speaker and time prefixes. Context is the
ordered excerpt blocks rendered as `citation + space + text`, joined by two newlines. The importer checks each excerpt
against the matching history (including speaker and timestamp prefixes when present) and rejects unsupported context text,
which keeps imported evidence within the question's history. Systems that produce summaries instead of extractive evidence need a separately reviewed
adapter; this data-only contract does not claim to verify summaries. Optional diagnostics and accounting use the same
fields as direct contexts. `settings` must declare the frozen `budget_bytes` and render ID
`paragraphs-v4-verbatim`. System-specific settings must remain identical across questions. Digests use
SHA-256 over UTF-8; object digests hash compact JSON with sorted keys, no ASCII
escaping, and separators comma and colon. External settings and contexts are data only: the evaluator never loads or
executes the source system.

Import into a new run directory:

    python -m evaluation.memory_experiments.controlled import-contexts frozen-run external-contexts.jsonl --system-id other-memory --label "Other memory" --provenance imported --out run-with-external

The importer requires matching history, question, and budget digests; exact context hashes and UTF-8 byte counts;
source citations from the corresponding history; identical settings across the imported questions; and complete,
duplicate-free coverage. published is available when contexts come from a published artifact. The original run
remains unchanged.

## Downstream scores and accounting

Downstream reader/judge scores use a separate JSONL with one row for every context system and question. Each row
contains `scope_id`, `history_id`, `question_id`, `system_id` and five hashes copied from the frozen context row
(`history_sha256`, `query_sha256`, `budget_sha256`, `settings_sha256`, `context_sha256`). Supply nonempty
`reader_settings` and `judge_settings` objects and a `score` field with a finite numeric or boolean outcome,
or null for an unavailable score.

    python -m evaluation.memory_experiments.controlled import-downstream run-with-external published-scores.jsonl --evaluation-id reader-judge-v1 --provenance published --out downstream-import

The importer requires the exact context digest, complete system/question coverage, and identical reader and judge
settings across all rows. A score from an old context cannot be attached to a new one. It preserves downstream values
without executing a reader or judge and does not combine them with retrieval diagnostics.

Direct accounting measures input read time, context generation and validation time, artifact write time, retrieval
time by system, and exact per-system JSONL storage bytes. Context imports separately measure run/input reads,
validation, and JSONL artifact writes. Direct local retrieval has zero external calls and retries.
Input/output token counts and estimated cost remain null because no tokenizer, reader, judge, or provider was called.
Per-row read, write, and verification time is null when work is measured only at the run level. Imported accounting
preserves explicit zeros and uses null for unreported values. Imported runs add per-system totals from the supplied
rows; a total stays null if any question's value is unknown. Stored bytes are recomputed from the combined context
file. `external_calls` on the manifest counts calls made by this evaluator, while a system's reported calls and
retries remain in its per-system accounting.

## Limits

The LongMemEval adapter consumes the existing prepared full-history context, not raw upstream input. AMA-Bench
evidence is represented as whole raw steps, not the native/narrated ResearchAtlas transcript variants. The generic
BM25 control is lexical and has no query expansion. D41 is limited to user-role evidence, as in its product contract.
The evaluator does not claim benchmark-wide accuracy, run external systems, or certify that a caller-provided cohort
label is truthful. SHA-256 checks detect changed artifacts relative to their manifest; they are not signatures against
someone who rewrites both an artifact and its manifest.

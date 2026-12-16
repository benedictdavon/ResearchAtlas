# Project memory for T3, Codex and Claude

**Decision — use ResearchAtlas for shared project knowledge.** Start with a small, manually maintained
current-state page and one handover per active task. Keep T3 responsible for running agents, switching
providers, approvals, native authentication and process recovery. Keep the existing research logs and
Git history authoritative for results and code. The first investment should make the newest correction
easy to find and hard to overwrite.

[Implementation plan and acceptance tests](project-memory-implementation-plan.md) ·
[Existing knowledge format](knowledge-format.md) · [Current roadmap](roadmap.md)

## Scope and evidence

Reviewed on 2026-12-12 against ResearchAtlas branch `research/long-term-memory-baseline` at `488ee3d`,
public [0.1.2](https://github.com/benedictdavon/ResearchAtlas/tree/fa9aca4a442ee894fb259d01db6ad7f2e13921b1),
and T3 Code Beta 0.1.15 on Windows. The installed desktop and packaged server matched
[T3 commit 4a68c84103da](https://github.com/pingdotgg/t3code/commit/4a68c84103da3859d8b363a009216590b1b795ed).
The configured Codex CLI reported 0.177.3 and Claude Code on PATH reported 2.1.332. The local research branch
adds experimental ranked and multi-message retrieval. Check the branch before following the plan.

The review used repository source, synthetic tests, local version checks and the repository's reported
benchmark results. No real conversation, research dataset, private atlas or live model request was needed.
No measured gain in end-to-end T3 task success is claimed. Findings below distinguish a reproducible
failure from a risk inferred from the source.

## What already works

| Need | Evidence | Implication |
|---|---|---|
| Cross-provider project history | [Source registry](../atlaslib/sources/__init__.py), [candidate selection](../atlaslib/extract.py) | Codex, Claude and Copilot share a pipeline. A separate T3 source is absent. Whether both native logs cover a given T3 thread remains unverified. |
| Cited, durable knowledge | [Knowledge format](knowledge-format.md), [curator prompt](prompts/incremental-update.md) | Keep the short index and topic files. They already separate current facts, past decisions, experiments and unresolved questions. |
| Incremental review | [Refresh](../atlaslib/refresh.py), [review ledger](../atlaslib/review.py), [ledger tests](../tests/test_atlas.py) | A condensed-content digest identifies changes. A report can become stale before review. Keep the digest guard. A review marker says someone reviewed a session, not that every claim was correct. |
| Search and abstention | [Search implementation](../atlaslib/find.py), [D30–D32](design-decisions.md) | Exact search is the default. Ranked mode reports missing words and partial hits. Neither implements authority or validity dates. |
| Handover within a T3 thread | [Selection](https://github.com/pingdotgg/t3code/blob/4a68c84103da3859d8b363a009216590b1b795ed/packages/provider-core/src/server/handoffBudget.ts#L138-L323), [delivery](https://github.com/pingdotgg/t3code/blob/4a68c84103da3859d8b363a009216590b1b795ed/apps/server/src/orchestration-v2/ContextHandoffDelivery.ts#L29-L161) | T3 selects whole items under a budget, tracks delivery and can carry a delta when returning. Long command output is reduced to its tail. It does not transfer a running process, attachment data or hidden reasoning. |

### A useful distinction

A thread can answer “what did we discuss here?” A project record must also answer “which result is valid
now, on which branch, and what should the next person do?” Repeated transcript text is a weak signal
for that second question. A decision may have changed once after being repeated in ten earlier sessions.

## Reproduced observations

### 1. A short checkpoint preserved an otherwise omitted constraint

In an isolated Node 22 test of T3's selection helpers, 20 alternating messages fit. With 100 messages of
1,000 ASCII characters, short IDs and 64,000 available bytes, 53 survived. The seed and split in the fifth
message were omitted. Appending a short assistant checkpoint preserved that fact while still selecting
53 items. One other item lost its place. At zero available bytes neither variant fit. Six isolated
[upstream test bodies](https://github.com/pingdotgg/t3code/blob/4a68c84103da3859d8b363a009216590b1b795ed/apps/server/src/orchestration-v2/ContextHandoffBudget.test.ts#L175-L444)
also passed with the installed and reviewed upstream helpers. These were selection tests with fixture
substitutions, not live model tests.

**Consequence.** Write a short checkpoint in the normal response at milestones. Keep the durable copy
outside the thread as well. A different thread or a zero-budget switch needs an independent starting point.

### 2. A search result can show only obsolete decisions

The [default and BM25 search functions](../atlaslib/find.py) each choose three matching lines per
knowledge section. In the synthetic section below, searching for `benchmark validation split` returned
all three superseded rows and omitted the current one in both modes. The older rows contained more terms.

```markdown
# Protocol
## Validation split
Current: use split B since 2026-12-11.
Superseded: use split A for benchmark validation.
Superseded: use split C for benchmark validation.
Superseded: use split D for benchmark validation.
```

The entries visibly said “Superseded”. The failure was hiding the usable answer. A reader could
recover it by opening the full section. A search hit alone is insufficient evidence for a current decision.
Keep ordinary history search available and add an explicit current-decision lookup.

### 3. A T3 handover can erase the most recent correction during ingestion

[T3 inline delivery](https://github.com/pingdotgg/t3code/blob/4a68c84103da3859d8b363a009216590b1b795ed/apps/server/src/orchestration-v2/ContextHandoffDelivery.ts#L28-L31)
places history before the user message. [ResearchAtlas headings](../atlaslib/core.py) scan the full input for
paths and mentions, then keep the leading characters. The [example limit](../atlaslib/config.example.toml)
for a user message is 8,000 characters.

With a synthetic history prefix containing an old instruction, 18,000 filler characters and a short
correction after the T3 separator, the [Claude reader](../atlaslib/sources/claude.py) kept only the old
instruction when the string had human origin. An origin-less root string was skipped entirely.
The [Codex classifier](../atlaslib/sources/codex.py) classified the composite input as `USER`.
The [copyable probe](project-memory-implementation-plan.md#copyable-baseline-probe) also reproduced
the loss of the correction after Codex condensation on native Windows.
This demonstrates parser behavior for those input shapes. It does not establish how often native logs
contain them. Codex also has a [separate item injection path](https://github.com/pingdotgg/t3code/blob/4a68c84103da3859d8b363a009216590b1b795ed/apps/server/src/orchestration-v2/Adapters/CodexAdapterV2.ts#L9062-L9081).

**Consequence.** Distinguish replay from new text before truncation, path scanning, project selection and
title generation. A wrapper is formatting, never proof of human origin. Ambiguous records need review.

### 4. Host and transcript paths can disagree

The same branch ran 237 synthetic tests on each platform. Ubuntu WSL passed all 237. Native Windows
Python 3.12.9 reported 61 failure records, including subtests, and one error. The error involved symlink
creation privileges. Some failures reflect POSIX fixture expectations. Three independent probes identified
functional gaps beyond formatting.

| Probe | Observed result | Code to inspect |
|---|---|---|
| Is `C:\lab\run\metrics.csv` under `C:\lab`? | False | [under](../atlaslib/core.py) requires a forward slash at the boundary. |
| Harvest that file from a message | Only `C:\lab` survived | [Path grammar](../atlaslib/core.py) treats a backslash as a stop. |
| Verify a real temporary file on Windows | The pipe wait raised WinError 10093 | [Path probe](../atlaslib/paths.py) calls `select` on a subprocess pipe. |

WSL is a useful reference environment. Moving the process there does not translate Windows paths embedded
in transcript text. A Linux path, a drive path and a UNC share must retain their identities. No automatic
assumption about where a drive or remote volume is mounted is safe.

## What the benchmarks justify

The [project benchmark](benchmark.md) reports lower token use with an index pointer than with the whole
knowledge directory. It covered one project. The [Phase 4 report](memory-validation-phase4.md) records
100 held-out LongMemEval-S cases. The [arm definitions](../evaluation/longmemeval/phase3.py) make the
comparison important.

| Strategy | First run | Repeat |
|---|---:|---:|
| C, BM25 over raw rounds | 74/100 | 73/100 |
| M, BM25 over condensed messages | 79/100 | 81/100 |
| D4, harness reference | 78/100 | 75/100 |
| D8, transcript retrieval with the small per-session cap removed | 85/100 | 84/100 |
| D9, curated plus transcript evidence with flexible allocation | 85/100 | 87/100 |

D9 beat C by 11 points in the first run, with a reported paired 95% interval of 2–20 points. D8 tied
D9 on that run. D9 failed one predefined citation criterion, so D4 remains the harness reference.
The repeat used the same cases. These numbers come from the project report and were not independently
regenerated. They support testing retrieval changes. They do not isolate the benefit of curation for
software tasks, establish T3 quota savings or justify a production ranking change.

## Proposed operating model

| Read order | Where it lives | Who updates it | When to load |
|---|---|---|---|
| Project orientation | `knowledge/INDEX.md` | Project coordinator | At the start of substantive work |
| Working state | `knowledge/CURRENT_STATE.md` and one assigned `knowledge/handovers/<task>.md` | Coordinator owns shared state. Each task has one designated writer. | On continuation, a switch, restart or change of assignment |
| Durable facts | Decisions, datasets, experiments, architecture and failure notes | Curator after checking evidence | Only the relevant sections |
| Historical evidence | Condensed sessions, Git history, manifests, metrics and logs | Existing tools and experiment runners | When a claim needs verification or context is missing |

Use existing agent instructions to point both providers to the same private index. Keep sensitive
research and generated material out of this public repository. An absent or stale memory entry must
never authorize a command, duplicate job launch, merge or change in scope.

## Investment order

1. **Adopt immediately in a synthetic pilot.** A short state page, explicit task ownership, artifact
   references and a handover habit. No new service or paid inference is required for deterministic checks.
2. **Fix reproducible gaps.** Protect corrections, distinguish current decisions and make path handling
   consistent. Validate each change independently before mixing them in a trial.
3. **Measure before expanding.** Try project-scoped retrieval and multi-message search on actual task
   types using synthetic fixtures first. Evaluate maintenance time and correctness as well as token use.
4. **Defer infrastructure.** A T3 export adapter, scheduled consolidation, MCP, embeddings and a graph
   each need a demonstrated gap. Jcode's [external memory ranking tests](https://github.com/1jehuang/jcode/blob/e7574d622acfb83135f2ead2e203b80e1610f48f/crates/jcode-base/src/memory_agent_tests.rs#L45-L139)
   show an additional service dependency. Preserving native provider execution and a local standard-library
   pipeline avoids that dependency.

Open questions remain about actual provider log shapes, duplicated history, shared storage visibility
across worktrees and remote environments, and whether the extra review effort pays for itself.
The [plan](project-memory-implementation-plan.md) defines a stop condition for each.

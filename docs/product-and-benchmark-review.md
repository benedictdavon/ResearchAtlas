# ResearchAtlas product and benchmark review

13 December 2026 · Local research branch at `41345f6` · No new model calls

**Position ResearchAtlas as shared, source-linked project memory for coding agents.**
The most convincing benefit is helping a new agent resume a project with fewer searches.
The weakest capability is reconstructing exactly what happened during a long tool run.

## What an agent actually gets

Imagine Codex starts a training run, Claude investigates a failure and a later T3 thread
needs to decide whether to resume. The useful memory includes the run ID, its current
status, which artifacts establish that status, the relevant decision and the next safe
action. A path existing on disk only establishes existence. A previous plan to run
training does not establish that it ran.

1. **Collect.** `extract` incrementally reads configured Codex, Claude Code and Copilot
   histories. Selection can use a working directory, parent or path mention. Check
   scope carefully on shared machines. Recognized T3 replay is separated from new input.
   The CLI writes condensed Markdown, a JSONL index and per-session path records.
2. **Check.** `paths` tests filesystem paths with timeouts. `refresh` flags changed
   sessions, broken citations to paths and new paths. A review ledger records which
   version of a session was covered.
3. **Curate.** A person or coding agent uses the source evidence to maintain cited
   pages for decisions, experiments and datasets. Current project state and one
   handover per task are maintained separately. `state` checks those pages. It does
   not write them or establish that a background job is still running.
4. **Retrieve.** `find` searches knowledge, verified paths and condensed sessions.
   Ranked and current-only modes are optional. The research branch adds
   `instructions`, which selects chronological excerpts from eligible Codex and
   Claude user turns, with a default 10,000-byte output limit. Check superseded
   rules before applying them. The reader remains responsible for the answer.

The runtime uses standard-library Python and local files. No mandatory database,
embedding server, API key or background process. Agent curation and reading still
cost tokens. Standard tool-output condensation can discard observations. The newer
temporal ranking, action and observation pairing, duplicate links and reader trials
live in the evaluation harness. They do not run on ordinary searches.
See [architecture](architecture.md), [commands](cli.md), [working memory](working-memory.md)
and [the research record](memory-qa-screen.md). The local checkout also has
uncommitted reliability changes. This review describes the branch and does not
assert that an installed release includes every capability.

## Naming recommendation

Keep the repository, CLI, configuration and home paths stable. Use the descriptor
**ResearchAtlas — shared project memory for coding agents**. The name still suits
research and experiment provenance. It undersells engineering handovers and can be
confused with [an academic research workflow site](https://researchatlas.info/).
For a broader public product I would test **HandoffAtlas** as a display name first.
It describes the provider-switching benefit but understates long-term search.
[ProjectAtlas](https://github.com/styler-ai/ProjectAtlas) and
[AgentAtlas](https://agentatlas.dev/) already have adjacent uses. This is a naming
recommendation only. Name availability has not been established.

## What our measurements support

I recomputed the archived aggregates from 100 LongMemEval, 200 AMA and 140
MemoryCode result rows. The reader was Claude Haiku 5.5. The larger QA comparisons
used Sonnet 5.5 judging. These are specific harness configurations, not a score for
typing a default CLI command. The once-held-out LongMemEval set has since been
inspected for development.

| Archive | Local comparison on the same examples | Interpretation |
|---|---|---|
| LongMemEval-S | Raw BM25 74/100, condensed BM25 79, ranked transcripts 85, combined 85 | Combined gained 11 points over raw search. The paired 95% interval was +2 to +20. Curation added no net answer gain over ranked transcripts. |
| AMA-Bench | No history 11/200, native combined 59, raw step BM25 80, capped full trajectory 94 | Raw step search kept action results. The combined route trailed it by 21 answers. |
| MemoryCode | Raw BM25 38.97%, ranked transcripts 58.10%, combined 65.84%, curated only 66.19%, full history 80.51% | These are mean applicable-rule scores. Perfect compliance occurred on 42/140 curated tasks and 52/140 full-history tasks. Generated program behavior was not tested. |

AMA results differ sharply by domain. A single default can conceal important failures.

| Domain | Native combined | Raw step search | Capped history |
|---|---:|---:|---:|
| Embodied | 13/32 | 8/32 | 9/32 |
| Games | 0/32 | 18/32 | 13/32 |
| Open-world QA | 16/32 | 20/32 | 20/32 |
| Software | 4/40 | 5/40 | 10/40 |
| Text-to-SQL | 8/32 | 22/32 | 24/32 |
| Web | 18/32 | 7/32 | 18/32 |

The latest small development screens used Haiku 5.5 high for reading and for QA
judging. On 12 LongMemEval questions, adaptive retrieval gave 7 correct with the plain
reader and 6 with a checklist. Both AMA approaches got 3/12. On 12 MemoryCode tasks,
ordered instruction memory improved compliance from 52.68% to 79.92% and lowered total
reader tokens 10.52%. Both produced just two perfect tasks. The CLI uses additional
filters and different citations. It retained 191/193 checked names offline. It has
no measured 79.92% end-to-end score.

Offline, adaptive retrieval preserved all annotated turns on 96/96 eligible questions
at 28.41% fewer evidence tokens than the saved-search approach. AMA selective retrieval
raised average full coverage of reference-cited pairs from 74.50% to 80.75% on 111
questions. Neither measure counts correct answers. The ten remaining oversized
requests still prevent full literal coverage at 20 KB. Replay details are in
[phase 4](memory-validation-phase4.md), [development screens](memory-development-screen.md)
and [the QA follow-up](memory-qa-screen.md).

For practical use, the [single-project evaluation](benchmark.md) is most relevant.
Across repeated runs on nine questions, an atlas pointer cut tokens by about 51%
for Claude Code and 58% for Codex. Passing runs changed from 19/26 to 26/27 and
13/15 to 14/15 respectively. This measures reading an existing atlas. It omits
the initial authoring burden and says little about other projects.

## Published systems

**LongMemEval-S.** [OmniMemEval's setup](https://github.com/MemTensor/OmniMemEval/blob/main/docs/user_memory/results.md)
uses GPT-4.1 mini to answer and GPT-4o mini to judge. The
[500-question results](https://github.com/MemTensor/OmniMemEval/blob/main/docs/user_memory/benchmark_results/longmemeval.md)
report average answer-stage input including the prompt. Costs of building memory
are excluded. The harness is maintained by MemTensor, maker of MemOS.

| Backend | Answer accuracy | Mean answer input tokens |
|---|---:|---:|
| MemOS | 89.20% | 4,151 |
| Graphiti / Zep | 79.80% | 117,106 |
| Letta | 77.67% | 49,431 |
| Hindsight | 72.20% | 29,755 |
| Supermemory | 66.07% | 6,635 |
| Mem0 | 56.00% | 856 |
| Cognee | 51.80% | 10,305 |

Independent configurations give very different numbers. [Mem0 managed v3](https://github.com/mem0ai/memory-benchmarks#results)
reports 474/500 with top 50. [Mastra](https://mastra.ai/research/observational-memory)
reports 94.87% with GPT-5 mini. [Hindsight](https://arxiv.org/html/2512.12818#S5)
reports 91.4% with Gemini 3 Pro. These rows do not establish a ranking against our
100 questions or each other.

**AMA-Bench.** The [paper, table 5](https://arxiv.org/html/2602.22769#S6) compares
systems with Qwen3-32B on 2,496 open-ended questions. AMA-Agent scored 57.22%,
MemoRAG 46.06%, HippoRAG2 44.80%, BM25 34.36%, MemGPT 33.04% and Mem0 21.04%.
AMA-Agent is a useful design reference because it connects dependent events and
can inspect their underlying evidence. The local 200-question sample uses a
different reader and judge.

**MemoryCode.** [Recall's 0.5.2 evaluation](https://github.com/alirng/recall/blob/main/docs/benchmarks.md)
reports 84.5% overall and 75.7% on 20–100-session histories with startup notes
and search. It used different dialogues and an agent workflow. On our exact
140 tasks the [published full-history outputs](https://github.com/Cohere-Labs-Community/MemoryCode)
averaged 37.63% for GPT-4o and 24.84% for Llama 3.1 405B under our scorer.
Those comparisons change the reader. The most informative control is still
our own Haiku full-history result of 80.51%.

## Product decision

Preserve project isolation, human-readable evidence and native provider execution.
For new work, prioritize task handovers and exact observation lookup. Benchmark
against plain project files and native memories before adding infrastructure.
[Claude Code](https://code.claude.com/docs/en/memory) and
[Codex](https://developers.openai.com/codex/memories/) already have persistent
memory features. A fair comparison requires identical histories, reader, judge,
budget, task completion checks and accounting for both write and read costs.
No such cross-product comparison has yet been run here.

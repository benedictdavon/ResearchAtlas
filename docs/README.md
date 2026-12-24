# Documentation

ResearchAtlas mines coding-agent transcripts (OpenAI Codex CLI, Claude Code, GitHub Copilot), condenses them,
harvests absolute filesystem paths, verifies those paths against disk, and supports a curated, citation-backed
knowledge base (`projects/<project>/knowledge/*.md`) that coding agents read before guessing where data lives.

### Guides

| Page | Read it to |
|------|------------|
| [getting-started.md](getting-started.md) | Install, configure, build the first knowledge base and connect your agents |
| [refresh-guide.md](refresh-guide.md) | Keep the atlas current after new agent sessions |

### Reference

| Page | Contents |
|------|----------|
| [cli.md](cli.md) | Every command, its options, output and exit codes |
| [configuration.md](configuration.md) | The atlas home and every `config.toml` key |
| [knowledge-format.md](knowledge-format.md) | The knowledge files, entry rules, status labels, citations, temporal facts and path marks |
| [working-memory.md](working-memory.md) | `CURRENT_STATE.md` and task handovers: ownership, updates, merges, staleness ([templates](templates/working-memory/)) |
| [transcript-formats.md](transcript-formats.md) | Where each agent stores transcripts, their record formats, and the parsing rules `extract` implements |

### Design

| Page | Contents |
|------|----------|
| [background.md](background.md) | Why ResearchAtlas exists, the kind of project it was built for, and what hasn't been tested |
| [architecture.md](architecture.md) | Goal, non-goals, layout, the transcript-source interface and the generated data files |
| [design-decisions.md](design-decisions.md) | Decision log (D1–D61): what was decided, alternatives, and why. Code comments cite these numbers |
| [roadmap.md](roadmap.md) | Deferred components and the trigger that would justify building each |

### Evaluation

| Page | Contents |
|------|----------|
| [benchmark.md](benchmark.md) | Tokens, cost, time and answer quality with and without the atlas, for Claude Code and Codex |
| [memory-architecture-audit.md](memory-architecture-audit.md) | How memory flows through the CLI and the curator, and where it can be lost |
| [memory-benchmark-literature.md](memory-benchmark-literature.md) | Public memory benchmarks and candidate designs, and what each could test here |
| [memory-benchmark-pilot.md](memory-benchmark-pilot.md) | LongMemEval pilot: ResearchAtlas against no memory, full history and BM25 |
| [memory-retrieval-phase2.md](memory-retrieval-phase2.md) | Phase 2: ranked and multi-hit `find`, a controlled ablation, isolation fixes and the holdout plan |
| [memory-allocation-phase3.md](memory-allocation-phase3.md) | Phase 3: splitting the reader context between curated knowledge and transcripts, what curation adds, and the updated holdout protocol |
| [controlled evaluation](../evaluation/memory_experiments/controlled.md) | Freeze and compare retrieval contexts offline, import external results as data, and score evidence coverage |

### Project memory

| Page | Read it to |
|------|------------|
| [Project memory findings](project-memory-findings.md) | Understand the observed T3 handover, stale decision and Windows path failures, with evidence and limits |
| [Project memory implementation plan](project-memory-implementation-plan.md) | Reproduce the baseline, implement one change at a time and verify migration, rollback and task outcomes |
| [Project memory implementation progress](project-memory-implementation-progress.md) | What was implemented per phase, commands, results and the next safe action (handover) |
| [Project memory evaluation](project-memory-evaluation.md) | Offline four-arm comparison (A–D) on 12 synthetic scenarios, both hosts, held-out split, P7 assessment |
| [findings-downstream-evaluation.md](findings-downstream-evaluation.md) | Exploratory pilot: does partial-word findings search (D60) change what an agent decides? 36 sessions on synthetic projects |
| [Reliability checks](project-memory-reliability.md) | Reproduce the paired synthetic tests for compact reads and interrupted updates |
| [Implementation review](memory-implementation-review.md) | Review the six project memory changes, development measurements and limitations |

### Agent prompts

Give these to a coding agent started in the atlas home.

| Prompt | Use |
|--------|-----|
| [initial-build.md](prompts/initial-build.md) | Build the first knowledge base from all indexed sessions |
| [incremental-update.md](prompts/incremental-update.md) | Apply a refresh report to the knowledge files |
| [session-findings.md](prompts/session-findings.md) | Subagent task: log everything worth keeping from one session |
| [digest.md](prompts/digest.md) | Subagent task: condense the findings of one research track into a digest |
| [claim-extraction.md](prompts/claim-extraction.md) | Earlier batch prompt, kept because the evaluations replay it |

## Design principles

1. **Keep it simple.** Build a deferred component only when its trigger in roadmap.md actually happens.
2. **Read-only toward everything outside the atlas home**: research repos, data mounts, databases. The only
   external edit is the agent pointer line ([getting-started.md](getting-started.md#5-point-your-agents-at-the-atlas)).
3. **Transcripts are leads, not truth.** A past agent saying "the data is at X" stays a lead until a check against
   the filesystem confirms it. Path checks run with timeouts, because network mounts can hang.
4. **Every knowledge claim cites its source**: `[codex:<id13> <date>]`, `[claude:<id8> <date>]`,
   `[copilot:<id8> <date>]` or `[file:<path>]`.
5. **Python 3.11+, stdlib only.** After changing `atlaslib/`, run
   `python -m unittest discover -s tests` (synthetic data only, about 1 to 4 minutes).
6. `work/` is generated and gitignored. `projects/<project>/knowledge/`, `projects/<project>/findings/` and
   `projects/<project>/reviewed_sessions.jsonl` are the curated product. This public repo ignores `projects/`
   because it holds your research; keep it in a private repo or a private fork.

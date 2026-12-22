# Roadmap

Deferred components, each with the **trigger** that would justify building it. A component is built only when its
trigger actually happens, and the decision is recorded in [design-decisions.md](design-decisions.md).

| Component | What it would add | Trigger to build it |
|-----------|-------------------|---------------------|
| **Controlled offline evaluation** | Shared evidence IDs, equal-budget contexts, and data-only cross-system comparisons | Priority 6 requires a reusable comparison that separates retrieval coverage from downstream answers |
| **SQLite catalog** (+ FTS) | Structured queries ("all recordings between two dates with status=verified") | Knowledge files grow past what grep/markdown handle comfortably, or queries need joins/filters |
| **MCP server** | Tool access for agents without a shell; typed queries | A shell-less client must use the atlas, or many users share it |
| **Reconciliation engine** | Automatic conflict detection/merging on each refresh | New sessions arrive too often for agent + user review of `refresh` reports |
| **Scheduled / automatic refresh** | Fresh knowledge without anyone running a command | Reliable scheduling exists (e.g. a persistent service outside an ephemeral container), and on-command refresh is often forgotten |
| **Data-mount inventory scanner** | Discover data that no session ever mentioned | Important datasets turn out to be missing from the atlas because no agent ever touched them |
| **Project-database extractor** | Pull dataset/recording metadata straight from the project's database | The database holds many datasets that transcripts don't cover |
| **Experiment-folder miner** | Systematically summarise every experiment folder (README, notebook header cells) | The acceptance questions (getting-started.md, step 6) fail on experiments that had no agent sessions |
| **Code/document graph** | Relationship graph (scripts ↔ loaders ↔ reports) | Recurring questions about *code* relationships that grep and agents answer poorly. Evaluate against the working atlas first |
| **Multi-project support** | More `projects/<name>/` entries | A second repo needs coverage. The layout already allows it; config currently describes one project |
| **Codex native memories** | Use Codex's own `memories/` feature as a cache | It proves useful alongside the atlas |
| **More Copilot Chat workspaces** | Chat history of further client workspaces | Questions about work done there; add another `--root` to the uploader or a `chat_dirs` entry (refresh-guide.md step 0) |
| **Incremental Copilot upload** | Transfer only changed chat logs | Full-snapshot uploads (D24) become too slow or large |
| **Shared write service / locking for working memory** | Several writers update `CURRENT_STATE.md` safely | Measured collisions persist with one designated coordinator (D33) |
| **Dedicated T3 Code source** | Read T3's supported export instead of provider logs | A synthetic provider-switch round trip loses events T3 exposes elsewhere, or confirmed Codex rollout shapes for injected history that D35 cannot attribute. Never the live T3 database |
| **Explicit path mapping** | Treat `C:/lab` and `/mnt/c/lab` as one file | A fixture shows the need; then an explicit, validated source-prefix → destination-root mapping that keeps the original identifier (D37) |
| **Embeddings / semantic retrieval** | Matching beyond words | Held-out misses that remain after labels, aliases and lexical search, compared at equal evidence budget ([evaluation](project-memory-evaluation.md#what-the-evidence-says-about-optional-extensions-p7)) |
| **Compaction history scanning** | Harvest paths from Codex `compacted.replacement_history` / `retained_context` | Path-recall audits show meaningful misses there (transcript-formats.md, "Path harvesting") |
| **Standing project guidance** | Make reviewed guidance available across sessions | Compact D43 observations prove useful across more synthetic and held-out tasks; keep authority explicit and citations attached |

Principle (D2): every component must fix a limit that was actually observed in use. What the current design has and
hasn't been tried on is in [background.md](background.md#not-yet-tested).

## Built after the first version

- **Google Antigravity source** (D56): Antigravity's own transcript logs, in `atlaslib/sources/antigravity.py`.
  Trigger: Antigravity work done in T3 Code was missing. The live T3 database is still never read.
- **Controlled offline memory evaluation** (D48): four paired context methods, separate label joins, validated imports,
  and exact context binding for downstream scores. Trigger: priority 6 requires equal-input retrieval diagnostics.
- **GitHub Copilot source** (D22, D23): Chat-panel op logs, Copilot agent sessions and server-side transcripts, in
  `atlaslib/sources/copilot.py`. The VS Code agent-host store (`agentSessionData/*/session.db`) is deliberately not
  read.
- **Client-side Copilot uploader** (D24): `tools/copilot_sync.py` + `researchatlas import-copilot`.
- **Per-session review ledger** (D25), **section-aware `find`** (D26).
- **Working memory** (D33): `CURRENT_STATE.md`, task handovers and `researchatlas state`. Trigger: provider and model
  switches dropped early constraints (project-memory-findings.md §1).
- **Current-decision lookup** (D34, experimental), **T3 handoff separation** (D35), **extraction fingerprint and
  failure recovery** (D36), **paths by flavor and native Windows** (D37). Triggers: findings §2–§4.
- **Incremental compact tool observations** (D43): body-free source-linked outcomes, lexical cross-session discovery
  and exact D42 lookup. Trigger: the D42 discovery gap; kept opt-in and bounded.

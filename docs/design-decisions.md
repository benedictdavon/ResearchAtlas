# Design decisions

Format: decision · alternatives considered · why. Code comments cite these numbers. Don't reopen a decision
without new evidence; to change one, add a new entry that supersedes it.

ResearchAtlas was first built for one research project; entries that only concerned that project's data are
reduced to a one-line summary so the numbering stays stable.

### D1 — Hybrid evidence-based approach; code-graph tools deferred
- **Alternatives:** documentation only; a code/document graph tool as the foundation; transcript mining only.
- **Why:** a code graph can't say which dataset is valid or which reference is authoritative. Docs alone go stale.
  Transcripts alone aren't trustworthy. Combine transcript mining, verification against the filesystem, and
  markdown knowledge files.

### D2 — Smallest useful version first; every extra component optional
- **Alternatives:** a multi-phase plan with SQLite, an MCP server, a reconciliation engine, scheduled scanners.
- **Why:** the real cost is checking extraction quality, not writing code, and each extra component adds failure
  modes. Build what every option needs, use it, and add components only when a real limit appears (roadmap.md). Don't build
  stubs or placeholders for deferred parts.

### D3 — Markdown knowledge files, not SQLite
- **Why:** expected volume is at most a few hundred records. Agents read markdown natively, grep is enough, and git
  diffs make review easy. Structured metadata that already lives in a project database stays there. Revisit if
  grep/markdown stops scaling (roadmap.md).

### D4 — No MCP server; CLI + markdown
- **Why:** Codex, Claude Code and Copilot agents all have a shell. MCP adds value only for shell-less clients,
  complex structured queries or many shared users, and needs a long-running server plus client config.

### D5 — Reconcile conflicts once (one LLM pass + one user review), not with an engine
- **Why:** with tens of root sessions it is faster and more accurate to resolve conflicts once: the newest verified
  claim wins by default; unclear ones go to `open_questions.md` for the user. Afterwards `refresh` surfaces new
  material incrementally.

### D6 — Update on command (`refresh`), not by scheduled scanning
- **Alternatives:** automatic incremental updates (cron, daemon).
- **Why:** cron/daemons don't survive container restarts, and periodic crawls of network mounts are costly.
  Knowledge changes only when someone works, so a session-driven refresh (new transcripts + re-checking cited
  paths) matches how the data changes. Agents may run `refresh` themselves.

### D7 — Knowledge lives in the atlas repo; the research repo gets one pointer line
- **Why:** no generated bulk files in the research repo. A short pointer line in its `AGENTS.md` is acceptable.
  Global agent instruction files (`~/.codex/AGENTS.md`, `~/.claude/CLAUDE.md`) point to the atlas too, because an
  `AGENTS.md` inside the atlas home isn't loaded when an agent starts in the research repo (getting-started.md, step 5).

### D8 — Transcripts are leads; paths are verified; claims cite sources
- **Why:** past agent statements can be wrong or out of date. Every path gets a status (`exists` / `missing` /
  `unreachable`) with a check time. Every knowledge claim cites a session id and date, or a file.

### D9 — Plain Python stdlib, one CLI entry
- **Why:** no dependency management. Python 3.11+ (`tomllib` for the TOML config). Split into modules only when the
  file becomes unwieldy (that happened: D23).

### D10 — Progressive disclosure for agents
- **Why:** one giant knowledge file costs every session context and gets ignored. Agents read a short `INDEX.md`
  first and open topic files only as needed.

### D11 — Name and layout: per-project knowledge under `projects/<project>/`
- **Why:** `projects/` rather than `repo/`, so nobody mistakes it for a clone. It holds knowledge *about* a repo,
  never copies of it, and leaves room for more projects.

### D12 — The docs set is the cross-session handoff
- **Why:** users switch chats and agents freely. `docs/` is the source of truth for project context and status;
  every agent keeps it current.

### D13 — Source trust ranking for synthesis
1. The current filesystem / project database (verified facts)
2. Recent transcripts and the experiment folders' own files (results, READMEs, logs)
3. Handoff/summary documents maintained in the research repo
4. Older transcripts
5. Older agent-docs folders known to be outdated (low-trust leads)

Higher ranks win conflicts. Within a rank, newer evidence wins. Material conflicts go to `open_questions.md`.

### D14 — Related repos: all branches, read-only
- **Why:** relevant code may live on feature branches. Read them with `git show` / `git log` / `git ls-tree`;
  never check out, since the working tree may hold someone's work.

### D15 — Codex short ids are 13 characters, not 8
- **Evidence:** UUIDv7 prefixes collide at 8 characters (forks spawned in the same second, e.g. `0190abcd-1234`,
  `0190abcd-5678`); 0 collisions were seen at 13.
- **Decision:** Codex condensed files and citations use the first 13 characters: `[codex:0190abcd-1234 2026-01-02]`.
  Claude keeps 8 (session uuid or subagent `agentId`). Grepping an 8-char prefix still finds them.

### D16 — Skip guardian rollouts and the atlas's own sessions
- **Guardian** rollouts (`source.subagent.other == "guardian"`) are approval reviewers that re-paste parts of the
  parent transcript. Extracting them would duplicate content and mislabel it as user text.
- **Atlas sessions** (cwd under the atlas home, `[project].exclude_cwd`) mention project paths but are about
  building the atlas. They are excluded from selection to avoid circular evidence.

### D17 — `extract` records per-session path hits; `paths` aggregates and verifies
- **Why:** transcripts can total close to a gigabyte; parsing them once avoids a second full pass. `extract` scans all
  content (incl. tool outputs) for absolute paths under the configured roots and writes per-session hits to
  `work/<project>/pathhits/<source>_<shortid>.json`. `paths` aggregates them into `paths.jsonl` and verifies each
  with a timeout. Stop characters: transcript-formats.md, "Path harvesting".

### D18 — refresh "new paths" = not in the previous `paths.jsonl`
- **Alternatives:** `last_seen` after a watermark (one live session re-surfaces thousands of paths); `first_seen`
  after a watermark (misses new paths inside long-running sessions).
- **Decision:** compare against the path set from before this refresh; report existing, uncited paths used in at
  least `[knowledge].new_path_min_sessions` sessions (cap 30). Knowledge files may cite paths with abbreviations
  (`DP/…`, defined in `[knowledge].abbreviations`); refresh expands them.

### D19 — (project-specific; omitted)
When one related repo exists as several clones, take evidence from the freshest object store. Otherwise specific to
the original project.

### D20 — Atlas test sessions never enter the index
- **Problem:** acceptance tests start agents in the research repo, so `extract` would select them by cwd and the
  atlas would cite its own test answers (circular, like D16).
- **Rejected:** a fixed tag in each test prompt; it changes the question the agent sees.
- **Decision:** run test agents without persisting a transcript (`codex exec --ephemeral`,
  `claude -p --no-session-persistence`). For sessions persisted anyway, `[project].exclude_ids` lists ids or id
  prefixes; `extract` excludes them and, transitively, their subagents/forks.

### D21 — Path tokens may contain parentheses; grep-context stripping needs a known extension
- **Evidence:** a path-recall audit showed real paths containing `(` were cut (`…/case_1x1(a).yaml` →
  `…/case_1x1`), the `-NN-` grep-context rule cut `…/x.cpython-311-pytest-8.0.pyc` to `…/x.cpython`, and paths right
  after a literal `\n` in doubly escaped tool output were skipped.
- **Decision (amends D17):** `(…)` groups are part of a path; a `)` without a `(` inside the path ends it. The `-NN-…`
  suffix is stripped only after a known file extension. A path may start right after a literal `\n`/`\t`/`\r`.

### D22 — GitHub Copilot is a third transcript source
- **Why:** much research work happens in the VS Code Copilot Chat panel, which Codex/Claude transcripts don't cover.
  Locations and formats: transcript-formats.md, "GitHub Copilot history".
- **Inputs** (`[sources.copilot]`): A = Chat-panel op logs copied from the client PC (`chat_dirs`, each with its
  workspace folder; `chat_storage`, the uploader mirror, D24), B = Copilot agent sessions (`agent_state`,
  `<id>/events.jsonl`), C = server-side Chat transcripts (`vscode_storage`; cwd from `workspace.json`, else the
  `workspace_cwd` hash map). D (`agentSessionData/*/session.db`) is not read: its sessions exist as Codex rollouts
  or as B.
- **Dedup:** one candidate per session UUID; A beats B beats C, then the largest file. Reported as "copilot
  duplicates dropped".
- **Condensing:** same headings and bullets as Codex/Claude. A: the op log is replayed tolerantly; system-initiated
  or hidden requests get no `USER` heading; `thinking` is dropped; tool results are path-scanned only, except
  subagent results (`SUBAGENT REPORT`); every section carries the request timestamp. B/C: records with
  `data.parentToolCallId` belong to a subagent and are scanned only; `session.compaction_complete` is a `RECAP`.
- **Review fixes:** an inline reference to a code symbol is rendered as its name, not its location (which often
  points into a library and corrupted the prose); tool-message strings are markdown-unescaped before path scanning
  (`demo\_project` would cut the path).
- **Citation:** `[copilot:<id8> <date>]` (13 characters only on an 8-char collision, which `extract` warns about).
- **Rejected:** separate citation prefixes for B (one source is simpler for readers); reading D (redundant, often
  ephemeral).

### D23 — `atlas.py` is a thin shim over the `atlaslib/` package
- **Why:** a third source would have pushed the single file past ~2,300 lines with `if source == …` branches.
- **Decision:** `atlaslib/{core,extract,paths,refresh,review,find,copilot_import,cli}.py` plus one module per source
  in `atlaslib/sources/` behind a small registry (`NAME`, `discover`, `prepare`, `condense`, `title`; documented in
  `sources/__init__.py`). `atlas.py` stays the only CLI entry and re-exports the old names so existing tests run
  unchanged. The split was verified as a pure move (byte-identical outputs from a back-to-back run).
- Not named `atlas/`, because a package of that name would shadow `atlas.py` on import.

### D24 — Client-side selective Copilot upload over existing SSH; server-side transformation
- **Why:** manual workspace searches, ZIP creation and browser upload are cumbersome. A server-to-PC connection
  would need an inbound service on the client; an outbound SSH connection from the client usually already exists.
- **Decision:** `tools/copilot_sync.py` runs on the client (stdlib Python 3.9+). Preview is the default. Explicit
  `--root` prefixes select workspace folders; only `workspace.json` folder mappings and `chatSessions/*.jsonl` are
  bundled. `--upload` uses ordinary SSH/SCP authentication and runs `atlas.py import-copilot <archive> --extract` on
  the server. No credentials in config, no client-side service, no third-party storage, no scheduler, no second
  parser.
- **Storage:** server files go only under `<atlas>/work/copilot_import/workspaceStorage/`
  (`sources.copilot.chat_storage`); older manual imports stay read-only.
- **Amends D22 dedup:** within chat sources a synced mirror beats a manual import even when its current log is
  smaller, so a stale large export can't shadow a newer compacted snapshot. Unchanged mirror files keep their mtimes,
  so extraction caching stays effective.
- **Scope:** on-demand full snapshots of the selected logs; no incremental transfer, no automatic knowledge
  synthesis. Multi-root workspaces and workspaces without a single folder are skipped with a warning.

### D25 — Per-session review ledger replaces the refresh watermark
- **Why:** a single `last_refresh` timestamp was easy to leave un-advanced (every refresh then listed the same
  sessions as "new"), and a session that grew after review was invisible.
- **Decision:** `projects/<project>/reviewed_sessions.jsonl` (committed) has one row per reviewed session:
  `{session, reviewed, sha, bytes, note}`; `sha` = first 12 hex of SHA-256 of the condensed transcript. A session is
  pending when it has no row or its sha differs. `refresh` only reads the ledger and lists "New sessions", "Changed
  since review" and "Atlas feedback in these sessions". After updating knowledge, the agent runs
  `atlas.py mark-reviewed --report <report>` (or explicit ids with `--note`), which records the sha printed in the
  report; a session that changed after the report stays pending. Unknown, ambiguous or unlisted ids write nothing
  (exit 2). `refresh --dry-run` is accepted but is a no-op.
- **Atlas feedback:** pending sessions that used the atlas (`ResearchAtlas/projects/` or `atlas.py find` in their
  text) are scanned for lines that mention the atlas together with correction words (wrong, stale, outdated,
  differ…), max 5 per session, so corrections flow back. False positives are accepted; it is a review aid.
- A deliberate re-extract changes every sha; re-baseline with `mark-reviewed` after checking the diff.
- Review a stable report version even if sessions keep growing during synthesis; mark against that report so later
  content stays pending. Don't broaden a batch to sessions arriving during review.

### D26 — `find` matches per Markdown section, not per line
- **Why:** agents search with natural multi-word queries; line-level all-words matching returned nothing when the
  words were spread over one entry.
- **Decision:** knowledge files are split into fence-aware sections; a section matches when all words occur in it or
  its heading path. Ranking: sections with a line containing all words first, then total hits. Output
  `file:line  heading path` plus up to 3 snippet lines. `paths.jsonl`: existing paths first, then by session count.
  Sessions: matched per message, aggregated per transcript. `--limit` (default 10) applies per group. Stdlib, no
  index.

### D27 — Large topic files become a hub plus track files; a tested recipes file
- **Why:** a knowledge file ordered by ingestion batch listed one item in several places with conflicting statuses.
- **Decision:** `experiments.md` keeps conventions, authoritative logs and an index; entries live in
  `experiments_<track>.md` files, one `###` entry per experiment with the current status first; older claims stay,
  labelled superseded or "conflict between sources". Such a restructuring is checked mechanically (every citation,
  path, backticked span and number of the original survives).
- **Recipes:** `knowledge/recipes.md` holds short copy-paste loaders for the main datasets. Every code block is run
  read-only before it is added and states which interpreter to use and which side effects to avoid. Untested snippets
  are not added.

### D28 — Measure the atlas's impact with a sandboxed four-arm benchmark
- **Question:** does the atlas pointer reduce or increase agent token usage and answer quality compared with the
  alternatives?
- **Method:**
  - A fixed set of questions with atomic rubrics and ground truth checked on disk: most need research history, a
    few are controls that don't.
  - Four arms that differ only in the standing instructions the agent sees: `none` (no atlas), `atlas` (the pointer
    line, getting-started.md step 5), `dump` (an instruction to read every knowledge file in full first), `hint` (a
    folder hint only).
  - Each agent runs as normally configured, fresh and non-persistent (D20), inside a read-only `bwrap` sandbox that
    replaces the on-disk instruction files per arm and hides the atlas from `none`/`hint` (transcript-formats.md, "Agent isolation for
    benchmarks").
  - Primary metric: total tokens incl. subagents. Also cost, wall time, a blind LLM rubric grade and invented paths.
  - Analysis per question (geometric mean of arm/none over repetitions), bootstrapped over questions.
  - A hard spending cap per agent.
- **Outcome:** the pointer arm used clearly fewer tokens than `none` with equal or better grades, so the pointer
  design was kept; dumping the knowledge into context was not adopted.
- **Follow-up (2026-11-06):** the `none` and `atlas` arms rerun with smaller models (Claude Haiku 5.5,
  gpt-6-luna). The atlas raised their pass rates more than the frontier models', at similar token savings.
- **Follow-up (2026-11-06):** all four models rerun at low reasoning effort. With the atlas, three of them kept
  their pass rates; without it, all four dropped. The atlas lets an agent run at lower effort, which is cheaper.
- **Lesson:** budget guards based on list-price estimates, or on the CLI's own cost figure, can undercount real
  billing. Cap on billed spend: the low-effort follow-up stopped runs based on the provider's usage data.
- **Report:** [benchmark.md](benchmark.md).

### D29 — Installable `researchatlas` CLI with an atlas home
- **Alternatives:** keep running `python atlas.py` from a clone with `config.toml` next to the code; a full
  `~/.config` + `~/.local/share` XDG split.
- **Decision:** `pyproject.toml` installs a `researchatlas` command (also `python -m atlaslib`). Config, `work/` and
  knowledge bases live in one *atlas home*: `$RESEARCHATLAS_HOME`, else the source checkout when run from one (so
  `python atlas.py` keeps working unchanged), else `~/.researchatlas`. `researchatlas init` writes the bundled
  template there and never overwrites. Relative paths in `config.toml` resolve against the folder holding it, and
  every configured path may start with `~`.
- **Why:** a pip install has no writable code folder to keep data next to, and one home folder is easier to back up,
  version in a private repo and point agents at than an XDG split. The uploader (D24) runs `python -m atlaslib` from
  the home, so it works with either layout.

### D30 — Experimental ranked and multi-hit `find`
- **Why:** on a 50-question LongMemEval-S development set, legacy `find` (every word as a substring of one message,
  one line per transcript) recovered 0.58 of the annotated evidence turns, against 0.85 for BM25 over the same
  condensed messages. Messages holding the second half of a two-fact answer were lost because a transcript showed
  one line, and any message missing one query word was invisible.
  [Phase 2 report](memory-retrieval-phase2.md)
- **Decision:** `--per-session N` shows up to N matching messages per transcript. `--ranked` scores knowledge
  sections and session messages with Okapi BM25 (k1 1.2, b 0.75, word tokens, a short function-word stoplist, IDF
  over the searched group) and accepts any section or message with a positive score. Paths keep the all-words
  rule, so exact path lookups behave as before. Both are off by default; the legacy code path is untouched and its
  output is byte-identical. The new modes skip the header block above a transcript's first message, whose title
  repeats that message.
- **Alternatives:** an embedding or hybrid ranker (needs a model and an index, against the stdlib-only rule);
  ranked mode as the default (not until it is validated on held-out data and on research-project histories).
- **Status:** experimental. The default changes only after held-out validation.

### D31 — Context allocation stays an agent and harness policy, not a CLI feature
- **Why:** Phase 2's evaluation harness reserved half of a 20 KB reader context for curated knowledge, which was
  suspected of starving transcript evidence. Production `find` has no such budget: it prints ranked snippets and the
  agent decides what to open. On the 50 LongMemEval development cases, giving curated text only the space it uses
  (curated first up to half, transcripts fill the rest) scored 39/50 against 37/50, without significance. Removing
  the 3-messages-per-transcript cap mattered more: complete multi-fact coverage rose from 0.59 to 0.79–0.86. Curated
  text added no measurable accuracy on that personal-chat benchmark, but it added provenance, and on a synthetic
  research history it alone answered a status question. [Phase 3 report](memory-allocation-phase3.md)
- **Decision:** no allocator, packing mode or default change in the CLI. The evaluation harness models allocation
  as configuration (`evaluation/longmemeval/phase3.py`), with deterministic reassignment as the preferred rule wherever
  a budget exists. The curated layer and the curation prompts stay unchanged.
- **Alternatives:** a `find --pack BYTES` context mode (adds production surface before any held-out evidence); an
  LLM-based allocator (no observed failure needs it); dropping the curated layer (not justified by a benchmark that
  does not score provenance or status).
- **Status:** revisit after the holdout (protocol in the Phase 3 report). The missing no-match signal in ranked
  `find` was fixed by D32.

### D32 — Ranked `find` reports term coverage
- **Why:** ranked mode (D30) accepts any section or message that shares one word with the query. Asked for a dataset
  that was never recorded ("april recordings"), it printed March results, and the default mode's "No match … don't
  guess a path" signal was lost. The repository benchmark scores exactly this ([benchmark.md](benchmark.md), A6). The
  cause is not the ranking but missing coverage information: the output never said which query words a hit
  contained, or that a word occurs nowhere.
- **Decision:** in ranked mode, `find` first names query words that occur in no knowledge section, path or session
  message (`Not in the atlas: ...`), and repeats the don't-guess advice. If every word occurs somewhere but no single
  result holds them all, it says so. Each knowledge section and session message it prints is labelled
  `[lacks: ...]` with the query words it misses. Ranking, matching and the default mode are unchanged. The ranking
  functions take an optional `stats` dict for the coverage data and return exactly what they returned before, so
  evaluation contexts are byte-identical (checked on all 400 Phase 3 development contexts).
- **Alternatives:** require a minimum share of query words per hit (would hide useful partial matches and needs a
  tuned threshold); weight rare words more (BM25 already does, and ranking was not the defect); fall back to the
  all-words rule (loses D30's recall gains).
- **Status:** active for `--ranked`. Ranked mode stays experimental (D30).

### D33 — Working memory: a coordinator-owned state page and owner-written task handovers
- **Why:** a T3 provider switch, a model switch or a new thread can omit or replay history. In an isolated test of
  T3's handover selection, a seed and split stated early were dropped from a 100-message thread, and a short
  checkpoint kept them ([findings](project-memory-findings.md) §1). Durable knowledge pages say what is known, not
  what is in flight, who owns it or what the next safe step is.
- **Decision:** `knowledge/CURRENT_STATE.md` (one page, written only by the designated coordinator) and
  `knowledge/handovers/<task-id>.md` (one page per task, written only by its owner), as `Key: value` lines with a
  fixed status vocabulary in which only `verified` means the acceptance checks were observed. A single writer per
  file is the concurrency control; the `Revision` field detects, and does not prevent, a stale merge. Handovers
  live in a subfolder, so `find` and cited-path checks (top-level `*.md` only) never include them. `researchatlas
  state` is a read-only lexical check; nothing in the CLI writes these pages. Rules: [working-memory.md](working-memory.md).
- **Alternatives:** a lock file or write service (no observed collision with one coordinator; roadmap); a SQLite task
  table (D3); recursive search over handovers (would mix private in-flight notes into answers); generating the
  state page from transcripts (would turn old "running" observations into current facts).
- **Limits:** the check cannot see whether a job is alive, whether a cited artifact supports a claim, or whether an
  agent followed the procedure; the last is measured separately (P6).

### D34 — `find --current`: an opt-in lookup of explicitly labelled current decisions
- **Why:** default and ranked `find` show the three best-matching lines of a section. With one current line and
  three superseded lines that repeat the query words, both modes showed only the superseded lines
  ([findings](project-memory-findings.md) §2, reproduction R1). The entries were labelled correctly; the search
  hid the usable answer because older rows had more matching words.
- **Decision:** `find --current` reads only top-level `knowledge/*.md`. A line is a status only when it starts with
  `Current:`, `Superseded:`, `Rejected:`, `Proposed:` or `Uncertain:` (plain or bold, after at most one list
  marker), outside fences, headings and quotes. A section answers only when its single `Current` line plus the
  heading path contains every query word; the label is not scored and no other line may supply a word. Two current
  lines are a conflict. Matches that need historical or unlabelled lines are listed separately with the words the
  current entry lacks. Missing citations are labelled `unverified`. Nothing is chosen by date, file name, word
  count or provider.
- **Alternatives:** demoting `Superseded` lines in the default ranking (changes D26/D30 output that evaluations and
  agents depend on); inferring status from dates or "superseded by" prose (guesses); a status database (D3).
- **Status:** opt-in and experimental. Default, ranked and multi-hit `find` are byte-identical
  (tests/test_legacy_snapshots.py). In the offline evaluation it added one held-out pass for agents that read only
  search output and none for agents that open the top section, short of the pre-registered two
  ([project-memory-evaluation.md](project-memory-evaluation.md)); promotion waits for a live trial. It does not detect two differently worded headings that describe one decision;
  several answers trigger a note instead.

### D35 — Separate T3 Code handoff replay from fresh user text before anything else reads it
- **Why:** T3 Code puts earlier turns in front of the new prompt (`<history>\n\nUser message:\n<new text>`) or
  injects them as separate Codex items. With an 18,000-character history and an 8,000-character user-text limit,
  the Claude and Codex readers kept the old instruction and cut off the new correction, and an origin-less Claude
  record lost both ([findings](project-memory-findings.md) §3, reproduction R2). Replayed text also fed titles,
  user counts, path hits and mention-based project selection.
- **Decision:** one pure classifier (`atlaslib/sources/handoff.py`) labels text `ordinary`, `inline`, `replay` or
  `ambiguous` using the formats at T3 Code 4a68c84103da. A split is trusted only when the whole envelope checks out:
  known strategy, coverage line, exactly one notice, the declared number of historical items, exactly one
  delimiter, non-empty suffix. Claude and Codex readers then keep only the live suffix; whether it is a user message
  still comes only from provider metadata (Claude `origin.kind`, `isMeta`; Codex role). Replay is never written,
  counted, titled, path-scanned or used for selection. Origin-less inline text is kept as a labelled unverified
  lead. Ambiguous text becomes an index diagnostic that `refresh` shows on every run, with a bounded excerpt outside
  every searchable file.
- **Alternatives:** truncating from the end instead of the start (keeps the correction but still indexes the
  history as the user's words); a T3 database reader (the plan forbids the private database, roadmap P7);
  deduplicating by text across sessions (would merge distinct real repetitions).
- **Limits:** shapes are from source and synthetic fixtures; how Codex records injected items in rollouts is
  assumed. A user who pastes a perfect envelope loses its history part from the condensed text (counted as inline).
  Claude text blocks inside list content remain unread, as before.

### D36 — Extraction cache keys include a parser revision and a settings fingerprint
- **Why:** `extract` reused a session when the raw file's size and mtime were unchanged. A parser fix such as D35
  does not touch the transcript, so an upgraded atlas would have kept serving the old, damaged condensed text; a
  configuration change had the same blind spot, including for cached negative results.
- **Decision:** `PARSER_REVISION` (in `extract.py`, bumped with any change to condensed output) plus the source
  settings, project selection rules, path roots and limits are hashed with canonical JSON and SHA-256 into a
  16-hex `fingerprint` stored on every `sessions.jsonl` and `unselected.jsonl` row. A missing or different
  fingerprint means re-parse. The atlas home and work/knowledge folders are not part of it. Review status is
  untouched: an unchanged condensed file keeps its digest and its review; changed text becomes pending.
- **Failure recovery (same decision):** a transcript that fails to parse no longer disappears from the index with its
  outputs deleted. A previously indexed session keeps its last good record and files, flagged `stale` with the error,
  and a stale record is never reused as fresh. `extract` exits 1, and `refresh` then prints `INCOMPLETE` with no
  session lines, so a failed run can never be used as a review report.
- **Line endings:** a review recorded over a CRLF condensed file (Windows before D37) still matches the same text
  written with LF, so the D37 line-ending change does not reopen unchanged reviews. Found by rehearsing a rollback
  against the prior release on Windows.
- **Rehearsed:** cold, warm and forced runs give identical outputs; an old-format cache and an empty cache upgrade to
  the same index; the prior release (488ee3d) still answers `find` from an untouched baseline copy.

### D37 — Paths are interpreted by their own flavor; verification is bounded on every host
- **Why:** on native Windows, 61 test records failed and one errored (findings §4). Three were functional:
  `under("C:\lab\run\metrics.csv", ["C:\lab"])` was false, harvesting that file kept only `C:\lab`, and
  verifying any path raised WinError 10093 because `select` was called on a pipe, so `paths` and `refresh` could not
  run at all. Every POSIX path in a transcript was also normalised with the host's `os.path` into `\mnt\...`.
  Redirected output crashed on `✓` (cp1252), and file listings were sorted case-insensitively.
- **Decision:** `atlaslib/path_text.py` classifies a path as POSIX, Windows drive or UNC and normalises and compares
  it with `posixpath` or `ntpath`, never the host's rules; it never touches the filesystem. Windows/UNC keys are
  case-insensitive, POSIX keys case-sensitive; membership is component-bounded; relative, drive-relative and device
  paths are rejected; different flavors never match and nothing maps `C:` to `/mnt/c`. With only POSIX roots the
  harvesting regex is the pre-D37 one; Windows/UNC roots add a grammar for either slash, escaped backslashes, quoted
  names with spaces and decoded `file:` URIs. Verification refuses a foreign flavor (`unreachable`, no probe), keeps
  the POSIX `select` helper, and on Windows reads the same helper through a thread and a queue with the same deadline,
  one timeout bucket per drive or share. Generated text is LF and index paths use `/` on every host, so a session has
  the same digest on Windows and POSIX. CLI output is UTF-8.
- **Measured:** 100 existing and 100 missing local files verify in a median 0.065 s and 0.061 s on Windows 11
  (Python 3.12.9) and 0.024 s on WSL (3.14.4), so one process per path was not needed.
- **Alternatives:** running everything under WSL (does not translate Windows paths inside transcripts); automatic
  drive mapping (guesses identity; deferred until a fixture needs an explicit, validated mapping); one helper per
  path (correct but slower, and no simpler once deadlines and cleanup are handled).
- **Limits:** case-insensitive Windows comparison can merge two names in a case-sensitive Windows folder. A
  `//server/share` text is always UNC. A path in a knowledge file with spaces must be quoted inside the backticks.
  A Windows atlas built before D37 re-baselines its review digests once (CRLF became LF); before D37 `refresh` could
  not run on Windows, so such atlases are unlikely.

## D38. Publish session evidence together

Stage changed transcripts, path hits and index files in the generated work directory. Record planned replacements
and move prior files to backups before installing changes. Removing the journal commits the publication. A failed
install rolls back. If the process dies, the next writer rolls back before proceeding and readers refuse a pending
journal. A local OS lock serializes cooperating writers and protects CLI readers. This preserves legacy filenames
and avoids copying every unchanged transcript. Exact tool lookup and combined retrieval acquire the lock inside
their bounded worker. The outer retrieval worker protects nested tool scans to avoid taking the Windows lock twice.
The derived path list stays hidden after changes until rebuilt.
An unavailable previously indexed provider root keeps its prior outputs stale. An explicit source removal or
deletion under a healthy source retires its outputs. Colliding short IDs expand to full identities.

This protocol covers cooperating local processes and process interruption. It makes no power-loss, mixed-version
writer or cross-machine locking guarantee. Keep work directories local and separate per environment. Never run
older writers against the same work directory during migration.

## D39. Check project membership and prompt origin before selection

Regexes find possible mentions. Compare normalized paths to configured project roots before promoting a session.
For sensitive projects disable mention selection and restrict additional working directories. Treat a human text
array as a single prompt after removing external context. Keep provenance when displaying an unattributed lead.
Bump the parser revision to invalidate stale positive and negative caches.

## D40. Keep continuity checks short and verify small artifacts on request

An explicitly expanded knowledge section avoids duplicate snippets and a second file read by the agent.
A brief state report omits information already read in the shared pages. Both are opt-in. Check revision validity,
closure consistency and conflicting fields. Running and waiting are previous observations. Require fresh runner
evidence before action. Optional digest pins use a time-limited helper and a 1 MiB file limit. A changed digest
calls for investigation and never authorizes a retry or a change of scope.

## D41. Offer ordered coding guidance as an explicit read

Use the existing project index and condensed user sections. Rank concrete coding conventions
before general discussion and restore chronological order after packing. A paired MemoryCode
development run improved applicable-rule compliance, especially on long histories, but did
not improve the number of perfect tasks. Production uses longer source labels and stricter
filters. Keep the feature opt-in. Do not infer authority from recency, persist tool outputs,
rewrite code automatically or change ordinary search. No migration or rollback of data is needed.

## D42. Retrieve exact tool results only when requested

Use provider call IDs to pair one Codex or Claude Code action with its result from the current project-indexed
source. Require a unique, ordered pair in a fresh, identity-matched transcript under the configured source root.
Require the session cwd to be under `project.roots`; mention-only sessions and extra working directories are not
eligible. Cite provider session and source line for the pair and every earlier candidate. Label literal identifier
reuse as observed evidence, and label lexical overlap separately as an inferred candidate.

Keep retrieval opt-in and transient. Do not add tool output to the normal condensed index or retain it in a new
store. JSON-encode bounded UTF-8 output, mark transcript text as untrusted, and fail closed for ambiguous IDs,
stale or redirected files, malformed records, mismatched session metadata and oversized output. A one-shot reader
process bounds source access to 60 seconds. A durable compact observation index and standing guidance can be
evaluated later against this source-linked lookup. No model call, raw path argument, migration or change to
`extract` and `find` is needed.

## D43. Keep compact tool observations; search transcript content only on demand

- **Why:** D42 proves exact retrieval when a provider call ID is already known, but does not help find a relevant
  action from a task description or query across sessions and providers.
- **Decision:** add opt-in `observations update`, `observations read` and `observations search`. Each CLI operation
  runs the existing incremental extraction first, then uses D42's project selector, strict JSONL reader, identity
  checks and one-shot timeout. Persist only a bounded source/session/call reference, a constrained tool label,
  result size/type, an explicit error-flag state and a structured integer exit status. Search ranks transient action
  and result fields with length-normalized BM25-style term frequency and corpus IDF, weighs action evidence twice as
  strongly, and boosts exact adjacent query-token pairs. Unicode casefolding, common identifier splits and numeric
  tokens (including single digits) support long task questions and precise references. It emits matching source
  references and scores, never excerpts, query text or transcript bodies. Search returns only a unique complete
  provider pair from the current project snapshot, so its call ID can be passed to D42 for exact evidence.
- **Incremental refresh:** warm `update`/`read` stream-hash recent source files before parsing. When the source
  digest and a hash of index provenance (cwd, source identity, kind and raw path) match, reuse cached summary rows
  without decoding JSON. A digest/provenance change triggers the strict parser. Each session's canonical summary
  digest binds the scope, source digest, provenance digest, summary fields and schema revision; an integrity failure
  stops the operation. Search still parses eligible transcript text transiently. Successful publication atomically
  replaces one deterministic JSON file and drops removed/excluded/out-of-window sessions. A failed read or write
  leaves the previous complete file in place but returns no observation result.
- **Alternatives:** store excerpts or full results (rejected because they retain sensitive prompt/tool content);
  use an embedding or model service (rejected because search must stay offline, bounded and source-verifiable);
  append events incrementally (rejected because source removal, exclusions, malformed partial files and same-stat
  rewrites require snapshot reconciliation).
- **Limits:** `work/tool-observations.json` uses schema v2 and a digest of work/source roots and project selection;
  no raw path is stored. Its cache rows include SHA-256 source/provenance fingerprints and a canonical, source-bound
  summary integrity digest. Prior v1 body-free indexes are ignored and rebuilt after a successful refresh. It caps
  at 256 recent sessions, 48 pairs per session and 8 MiB; results are capped at 64 KiB. Search accepts 128 useful
  terms/512 tokens/8 KiB, is lexical, covers Codex and Claude Code only, and refuses more than 100,000 tool events
  or 10,000 matching call IDs. Warm update/read read each selected recent source for hashing but skip JSON parsing
  when the content and provenance are unchanged; same-size rewrites are still detected. Search parses the current
  source snapshot. The one-shot reader has D42's 60-second deadline and 512 MiB project ceiling. Recency orders
  display only; it does not establish authority. Tokenization does not stem words or segment CJK text. Standing
  guidance remains deferred.

## D44. Offer opt-in standing guidance without resolving rules by recency

- **Why:** D41 makes historical user excerpts easy to review, but it cannot say which statements are project-wide,
  tentative, task-local, superseded or in conflict. Picking the latest matching sentence would silently cancel
  unrelated guidance and confuse parallel tasks.
- **Decision:** add `instructions --standing` and a deterministic `analyze_standing(turns)` API. Reuse the current
  index and condensed `USER` sections for Codex roots, Claude roots and selected Copilot chat/agent/transcript
  sessions. Require the current extraction fingerprint, provider/session/header identity and `selected_by=cwd`;
  honor configured project roots and exclusions. Do not read raw transcripts, create another store, call a model,
  execute guidance or alter the existing chronological `instructions` default.
- **Authority and scope:** `Standing:`, `Standing instruction:`, `Project-wide:` and clear natural project scopes
  such as `For this project` or `Going forward` establish project-wide rules. A plain directive is tentative;
  `Tentative standing instruction:` marks it explicitly. `Task-local:` and clear current-task wording stay local.
  D35 attribution decides which USER sections are eligible; tool and assistant sections never supply rules.
- **Changes:** each displayed rule gets a stable content-and-scope ID. `Replace <id>: <wording>`, `Retract <id>:`
  and `Exception to <id> for <condition>: <wording>` preserve the full change text, condition and provider citation.
  Exceptions remain grouped with their target through byte-budget packing. An unknown target stays unresolved.
  Multiple replacements from one version, replacement cycles, opposite directives and overlapping alternatives are
  shown as conflicts with no current choice. A later timestamp alone never replaces a rule.
- **Alternatives:** promote every imperative automatically (rejected because prompts often contain one-off work);
  require a separate handwritten project file for every rule (rejected because the existing index carries source
  evidence); infer changes with a model or semantic database (rejected because the view must be offline, bounded
  and reproducible).
- **Limits:** candidate and scope cues are English text patterns, and conflict checks are lexical/conservative.
  Ambiguous or unrecognized wording can remain tentative or unresolved; readers must inspect the cited user turn.
  Output is opt-in, review-only and bounded in UTF-8 bytes. This supersedes D43's deferral of standing guidance;
  it does not change normal extraction or search.

## D45. Attribute standing statements conservatively and keep conflict groups compact

- **Why:** synthetic D44 regressions showed that an inline T3 diagnostic could hide a live correction, a project
  prefix change could leave two exclusive values marked current, reported examples could be mistaken for rules, and
  loose topic-word links could pull unrelated instructions into one conflict component. Large outputs also spent
  too much of their byte budget on repeated labels and unspecified requests.
- **Decision:** read only the D35-produced attributed USER sections under `project.roots`; do not drop unrelated live
  USER turns just because a session has handoff diagnostics, and do not extend standing selection to `cwd_also`.
  Preserve diagnostics as evidence metadata. Attribute by paragraph before sentence splitting. Advice questions,
  reported or quoted examples, pasted material and examples from elsewhere do not create rules. Named task-only
  directions remain task-local. Adjacent `Unless`/`Except` continuations attach to their one preceding rule even
  without shared topic words; unclear multi-rule attribution stays unresolved. An unresolved narrow directive only
  blocks a rule when its action and specific subject match.
- **Conflict and output:** precompute directive action, subject and literal-value features, then compare candidates
  through bounded token buckets. Alternatives that differ in selected literal values on the same subject and
  operation become conflicts; timestamps never choose a winner. Generic adjectives do not create links. Render
  project rules and coherent conflict components before unspecified requests, keep full histories and exceptions
  atomic at the UTF-8 budget, deduplicate evidence references, avoid duplicate labels and write CLI pipe output as
  UTF-8 on Windows.
- **Alternatives:** keep excluding the whole session on a handoff diagnostic (rejected because D35 already separates
  live text from replayed history); let any shared topic word connect groups (rejected because generic words create
  large false conflicts); rank different values by time (rejected because parallel sessions are not votes); retain
  one-off requests at the same priority as project constraints (rejected because they crowd the bounded screen).
- **Limits:** matching is deterministic, lexical and conservative, not semantic. Unrecognized or ambiguous changes
  remain visible as unresolved or conflict material. The view remains read-only and changes neither D35 extraction
  nor D41's default chronological excerpts.

## D46. Record reviewed facts with explicit effective and knowledge time

- **Why:** chronological excerpts and standing labels cannot answer what a cited decision said at a past effective
  time, what was known by a separate cutoff, or whether two project claims conflict. Selecting the newest statement
  would erase history and can leak later knowledge into an earlier answer.
- **Decision:** add an opt-in `facts` CLI and reusable temporal API backed by one JSONL ledger in the configured
  project's knowledge directory. Claims carry a stable event ID, subject/predicate/value, exact task/branch scope,
  recorded time, inclusive start, exclusive end, evidence ID and citation. Corrections explicitly supersede prior
  claim IDs; retractions are separate cited events. Timestamps require seconds and timezone and normalize to UTC.
  Queries filter by `known_at` before validating visible event links, then resolve effective intervals. Unlinked
  overlapping values remain conflicts regardless of recorded time. Project, task and branch scope pairs are exact;
  nothing is inherited implicitly.
- **Evidence and authority:** recording is manual and opt-in. The CLI stores the supplied citation verbatim but does
  not open, verify or rank its target. A citation identifies a source for human review; it does not make the claim a
  live directive. No transcript, tool result or handoff text is automatically promoted to a fact.
- **Concurrency and output:** API and CLI writes use the same exclusive-create lock file across read, validation and
  atomic replacement. Busy writers fail visibly and can retry; query readers see a complete prior or new ledger.
  Output is bounded in UTF-8 bytes. Non-conflict groups may be counted as omitted, but conflict alternatives and
  citations are required in full or the query fails.
- **Alternatives:** choose a latest claim by timestamp (rejected because recording time is not authority); merge
  project and branch scopes (rejected because parallel work must remain independent); extract facts from prose
  automatically (rejected because meaning and evidence attribution require review); rely on last-writer replacement
  (rejected because concurrent accepted claims could be lost).
- **Limits:** the lock coordinates cooperating API/CLI writers on a shared local filesystem with atomic exclusive
  file creation, including Windows and WSL processes using the same path. Network or redirected filesystems,
  direct edits and non-cooperating writers are outside the guarantee. A hard process termination can leave a lock
  file; after verifying no writer remains, an operator removes it manually. Atomic replacement does not guarantee
  survival across power loss. Citations are not verified, and temporal intervals express the curator's asserted
  dates rather than independently establishing them. Invalid UTF-8, malformed JSON, or a missing/ambiguous
  `recorded_at` cannot be classified by a cutoff and makes the query fail closed.

## D47. Fuse opt-in retrieval strategies and verify source references

- **Why:** D26/D30 search provides broad lexical recall, while D41–D46 add narrower evidence with stronger scope,
  provenance and time rules. Returning one strategy alone can miss a complementary match; trusting a stored citation
  without reopening its source can surface stale, redirected or edited evidence.
- **Decision:** add an opt-in `retrieve` CLI and reusable `retrieve` / `compare_strategies` APIs. Independently
  rank curated knowledge, current root USER sections and D43 observations. BM25 recall and all-term/phrase precision
  rank candidates within each strategy; reciprocal-rank fusion compares strategy ranks, never raw scores with
  incompatible scales. Reparse matching configured Codex/Claude root sessions and compare their D35 body plus
  indexed time, scope, provider and handoff metadata with the current source. For explicit tool-observation searches,
  discover pairs with D43, then verify at most 100 candidates in one strict D42 source scan; compare whole-source
  SHA-256 digests and exact call/session/line references. Return metadata and citations only. D46 groups retain exact
  effective and recorded times, exact scope, alternatives, withdrawals and conflicts. One UTF-8 budget covers the
  full JSON report, metadata and citations; conflict groups stay atomic.
- **Source checks:** generated file citations use `[file:<path>:<1-based-line>]`; `#heading` citations remain
  supported. Relative paths resolve only inside configured knowledge/project roots, ambiguous matches and redirected
  ancestors are rejected. Generated session citations use `[codex|claude:<full-id>#<USER-section>]`; current root
  selection, provider configuration, exclusions and replay filtering still apply. Legacy dated session references
  are accepted only when they resolve uniquely. Manual file citations contain no historical digest, so verification
  confirms only that their current file/line/heading exists. Unsupported citations remain unverified. Source
  existence and citation resolution never establish claim truth.
- **Alternatives:** merge snippets from existing `find` output (rejected because it includes broader, less scoped
  session content and does not check current sources); persist retrieved bodies (rejected because D43 already has a
  body-free store and D42 is the explicit exact-content route); scan tools on every search (rejected because tool
  discovery is opt-in); select a latest D46 value (rejected because time and exact-scope conflict semantics must be
  preserved).
- **Limits:** retrieval remains lexical, English-token based and offline. It ranks at most 2,000 USER turns spanning
  at most 100 distinct root sessions; D43 returns at most 20 candidates. One retrieval worker has a 150-second
  deadline; D43 and D42 source scans retain their 60-second deadlines and existing 256 MiB/file, 512 MiB/project
  transcript limits. Knowledge reads cap each file at 4 MiB and the set at 32 MiB. Citation checks cap each file at
  8 MiB and unique fact citations at 512 (including no more than 100 tool citations per batch). Copilot session
  retrieval, paraphrases and claim-truth validation are not included. A D43 search may refresh its existing
  body-free observation snapshot; other strategies add no store or default behavior change.

## D48. Freeze controlled retrieval contexts and import results as data

- **Why:** priority 6 needs equal histories, questions and UTF-8 budgets before evidence is scored. Benchmark-specific
  answer flows cannot establish retrieval coverage, and executing third-party adapters would make an offline
  comparison difficult to audit.
- **Decision:** add an offline evaluator under evaluation/memory_experiments/controlled.py. Normalize each history
  to stable source IDs, scope/history IDs, roles, and optional speaker/timestamp metadata; normalize each query to a
  stable question ID. Freeze chronological, recency, BM25 and the real D41 selector with deterministic history,
  query and budget digests. Read evidence labels only through a separate scoring input. Check every context hash,
  source excerpt, citation, budget byte, setting, row key and cohort before scoring. Report retrieval coverage and
  paired outcomes separately from downstream answers.
- **Interoperability:** imports contain JSON data only. An imported context must match the frozen history, question,
  budget, source citations and complete question set. A downstream score binds the history, question, budget,
  retrieval settings and context digests. All systems share reader and judge settings. Provenance distinguishes direct, imported and
  published artifacts. New outputs always use fresh directories.
- **Alternatives:** execute adapters supplied by other systems (rejected because code execution obscures the evidence
  boundary); translate legacy answer scores to new contexts (rejected because outcomes are context-specific); claim
  D47 parity from a flat common history (rejected because D47 requires indexed, source-verified atlas evidence).
- **Limits:** the benchmark adapters read prepared public development artifacts only. AMA-Bench retrieval labels
  cover explicit step references in the question. MemoryCode does not annotate evidence turns, so its retrieval
  coverage remains unknown. D41 sees user-role evidence only. The harness does not run readers or judges, calculate
  answer accuracy, execute external systems, or establish that a supplied cohort label is truthful. Hashes detect
  changes relative to the stored manifest but are not signatures against coordinated artifact and manifest edits.

## D49. Scope Claude subagent identities to the owning session (2026-12-17)

- **Problem:** different Claude sessions may reuse an agent ID. A global duplicate check blocked extraction,
  including for sessions outside project selection. Byte-identical records can still have different parents.
- **Decision:** use `<agent-id>.<owning-session-id>` as the indexed subagent ID and resolve nested parents in the
  same owner. Keep existing short citations when unambiguous; use scoped IDs for collisions. Exact-source reads
  validate both the owner directory and native agent filename. Reject duplicates within a scope.
- **Review compatibility:** reconstruct the old identity header in memory and compare the full condensed digest
  (including the legacy CRLF variant). Recognize a legacy review only for a unique matching indexed record.
  Unresolved legacy entries stay in the ledger and affected records without scoped reviews remain pending.
  Refresh does not rewrite the ledger.
- **Alternatives:** keep the first file or deduplicate by content (loses distinct parent context); derive the ID
  from a path or content hash (changes on a move or append).

## D50. Accept standalone Copilot responder metadata as an empty chat (2026-12-17)

- A VS Code chat log can consist of one `kind:1` assignment to `responderUsername`, with no snapshot or messages.
  Keep the session and its empty review digest without synthesizing history. Require the exact one-operation
  shape; do not relax failures for malformed or unreplayable records in other logs.
- Do not synthesize a base snapshot for arbitrary snapshotless logs: later operations may depend on missing
  history and must still trigger an incomplete extraction.

## D51. Verify line-ending-only review changes against the ledger (2026-12-17)

- Older extraction read the body with universal newlines before writing LF on POSIX or CRLF on Windows. Preserving
  the body's original line endings can give the same text a different digest, including when it contains mixed
  CRLF, LF, and standalone CR.
- Keep the exact condensed bytes and the ledger unchanged. If the exact digest does not match, reconstruct the two
  older output styles and require a full review digest match and, when recorded, the matching byte count. Apply the
  same rule after reconstructing a legacy Claude identity; it must still match only one owner (D49).
- Do not ignore other whitespace or changes to the number of line breaks. Do not rewrite output or rebaseline the
  ledger: either would change existing digests without evidence of what was reviewed.

## D52. Recover complete records behind leading NUL padding (2026-12-18)

- An interrupted write can leave a zero-filled block in front of the next complete JSONL record. A real Claude
  session had two subagent lines with about 8 KB of NUL bytes before an intact record. Version 0.1.2 skipped them
  silently; the strict extraction rule (D50) failed the session permanently, so `refresh` never produced a review
  report for an atlas containing it.
- Strip only leading NUL bytes, then require a complete JSON record. Count each recovered line and warn. A line
  that is only NUL padding, a padded incomplete record, or a NUL inside a record still counts as malformed. The
  strict tool-result reader (D42) applies the same rule and refuses a padding-only line.
- Bump the parser revision so indexed sessions re-extract. Do not strip NULs elsewhere or relax other malformed
  lines: that would hide corruption the reviewer should see.

## D53. Read compressed and archived Codex rollouts (2026-12-22)

- Codex replaces older rollouts with `rollout-*.jsonl.zst` and moves archived ones to `archived_sessions`. Discovery
  matched only live `.jsonl` files, so most of a long history was missing without any message.
- **Decoder:** use `compression.zstd` on Python 3.14+, else the optional `zstandard` package. The required runtime
  stays standard library only. Without a decoder, warn with the number of skipped rollouts. A session that is already
  indexed is kept as stale and fails the run (D36, D38) instead of disappearing.
- **Integrity:** a truncated or corrupt stream raises an error. Ending early would look like a shorter session.
  Exact lookups apply their transcript size limit to the decompressed bytes and hash those bytes, so a source digest
  is the same before and after compression.
- **Duplicates:** the same file name can exist twice while Codex compresses, restores or archives it. Keep one: live
  before archived, then plain before compressed, because a resumed session continues in the plain file.
- **Reviews:** compression changes only the `- raw:` header line of the condensed file. Record the decompressed size
  and accept a review whose digest matches the reconstructed uncompressed header. A move to the archive folder still
  shows as changed, because the index does not record the original location.
- **Alternatives:** require `zstandard` (adds a dependency for everyone); call the `zstd` program (often absent on
  Windows); decompress to a cache (a second copy of private transcripts on disk).

## D54. Index each file of a rewound Codex thread (2026-12-22)

- A thread can span several rollouts with the same header `id`, written after a rewind or an edited prompt. The
  duplicate-identity check (D49) then stopped the whole extraction.
- **Decision:** when the header id and the file id are both UUIDs and differ, use the file id as the session id and
  the thread id as its parent. The first file keeps the thread id. Exact lookups validate the same identity, titles
  fall back to the thread name, and excluding the thread excludes its later files.
- Turns that were later rewound stay indexed: they happened, and may hold the only record of a failed attempt.
  The later file names the thread as its parent; the first file has no forward link.
- **Alternatives:** keep only the newest file (loses the history before the rewind, which that file only references);
  merge the files into one session (line citations would no longer point into one raw file).

## D55. Attribute prompts submitted through T3 Code (2026-12-22)

- T3 Code drives Claude Code through its SDK. Those prompts have no `origin`, so the human-origin rule (D39) dropped
  every user message, title and mention of such sessions, and showed only the agent's side.
- **Decision:** accept the provider metadata that identifies them (`entrypoint: "t3-code"`, `promptSource: "sdk"`, no
  origin, not meta, not a compaction summary, main session) under a separate label, `USER (via T3)`. It counts as a
  user message, and the reading commands return the label as `source_role`.
- **Other senders:** T3 puts a `[T3 Code: ...]` note before prompts from agents, tools and schedules. Label these
  `T3 TOOL MESSAGE (not the user)` for Claude and Codex, and never count them as user guidance. This text can only
  remove authority, never grant it, so D35's rule that text does not decide authority still holds.
- **Limit:** a T3 version that did not write the note leaves no way to tell an agent's prompt from the user's. The
  separate label keeps that uncertainty visible.
- **Alternatives:** label them `USER` (hides the weaker evidence); accept every origin-less record (would admit
  injected reminders, interruptions and compaction summaries).

## D56. Read Google Antigravity's own transcript logs (2026-12-22)

- T3 Code can run Antigravity as a provider. It gives Antigravity a private data folder, where Antigravity writes a
  plain JSONL log per conversation and a small SQLite index with titles, workspaces and parents.
- **Decision:** add an `antigravity` source that reads the logs and, read-only, that index. Strip the instructions T3
  adds to prompts. Attribute messages as in D55. A subagent links to its parent conversation.
- **Failure:** the working folder exists only in the index. If the index cannot be read, skip its sessions with a
  warning and keep earlier output as stale (D36), because selection by project would be wrong.
- **Limits:** conversations without a JSONL log are not indexed; older desktop versions stored only opaque files.
  `retrieve`, `instructions` and `tool-result` stay limited to their verified providers.
- **Alternatives:** read T3's own database, which names the sender of every message (the roadmap forbids reading the
  live database: it is private, changes between versions, and also stores login sessions); decode the `.pb` files
  (opaque).

## D57. Recognize prompts that T3 Code writes itself (2026-12-22)

- D55 relied on T3's sender note. Four automatic prompts have none: results of delegated tasks, pull request updates,
  and two messages after a server restart. They were labelled as the user's.
- **Decision:** match T3's full fixed opening words, only at the start of a prompt, and label it
  `T3 TOOL MESSAGE (not the user)`. As in D55, text can remove authority and never grant it.
- A bare `Continue where you left off.` stays the user's: people type it, and it carries no instruction to misattribute.
- **Limit:** new T3 wording needs a new pattern. Until then such a prompt shows as `USER (via T3)`.

## D58. Read sessions without routine steps, and only what is new (2026-12-22)

- In 37 real sessions, tool steps were 41% of the condensed text. The prompts also ask agents to read a changed
  session completely, so a long session that gains one message is read again in full.
- **Decision:** add `read`. It replaces runs of routine steps with a marker that keeps their line numbers and the files
  changed, caps the visible commands, and never touches text from the user or the agent. `--new` starts after the part
  a review covered, with the last reviewed request and final answer as context.
- **Safety:** a command is routine only when every part is on a short list of reading, searching, listing and status
  commands, under both POSIX and PowerShell quoting. Unknown commands, writes, redirects, substitutions and commands
  cut inside a quote stay visible. The condensed file is unchanged and still searched in full.
- **Read marks:** how far a review read is stored in the generated `work/` folder, checked by digest. `refresh` records it
  for the sessions it lists, so one that grows before `mark-reviewed` keeps its place. The committed
  ledger keeps its format. Without a valid mark, the whole session is shown.
- **Measured:** 23% less text over the 37 sessions; among the largest, from 1% (mostly prose) to 34%. In a small paired test
  (4 sessions, 25 key facts each, two sets of notes per version, blind judge), notes from the full text held 77.8% of
  the facts and notes from the shorter view 77.5%, for 29% fewer input tokens.
- **Limits:** four sessions cannot rule out a loss of ten points or more; three of the four scored slightly lower. Notes
  from both versions missed about a fifth of the facts; the 900-word limit may cause that, and may hide a difference. The
  consolidation prompts still ask for the full text.
- **Alternatives:** hide every command (41% less, but drops experiments, commits and settings); drop progress updates
  too (loses reasons and dead ends, and the end of interrupted sessions).

## D59. One findings file per session (2026-12-22)

- Consolidation kept only what the knowledge files had room for. In a trial on 4 sessions, extracted claims held 57% of
  the key facts, so a later question often meant reading a session again. The prompt also asked for one lookup per path,
  and each step sends the whole conversation again.
- **Decision:** an agent reads one session in one step and writes everything worth asking about later to
  `projects/<project>/findings/<source>_<id>.md`. The knowledge files stay short and are written from the findings.
  `find` searches both. A session that grew gets a second file for its new part, so no record is rewritten.
- **Script instead of model:** `check-claims` fills in the path statuses and checks the citations, and reports text
  shaped like a password or key. For a relative path only "exists" is shown, because "missing" may mean that it was
  relative to another folder.
- **Read once, write once, measured** (4 sessions, 2 runs each, the earlier claims prompt): 80% fewer tokens processed,
  27% lower cost, the same recall (57%).
- **Findings, measured** (Sonnet, blind judge, 25 key facts per session, pass rule fixed before the runs):

  | Prompt | Sessions per agent | Recall, 4 known sessions | Recall, 3 new sessions |
  |---|---|---|---|
  | Claims | 4 | 57% | |
  | Claims | 1 | 72% | 70% |
  | Findings | 4 | 84.5%, 86.5% | |
  | **Findings** | **1** | **93.5%, 95.5%** | **91%** |

  Both changes help, the prompt more. With one session per agent, findings had at most 1.6 unsupported claims per 100
  and lost no critical fact. They are a fifth to a quarter as long as the condensed sessions. One session per agent
  costs about 22% more than four together ($1.30 against $1.06 at API prices).
- **Limits:** seven sessions from two projects, one model, and one run for the new sessions. The judge and the fact
  lists come from the same model. The trial measured what the files contain, not whether an agent later finds the right line.
- **After the trial:** the prompt no longer asks the model to join relative paths (it did not), and gained the paragraph
  on sessions that were logged before. That paragraph and the digest step were not tested.
- **Unchanged:** `claim-extraction.md`, which the evaluations replay. `initial-build.md` and `digest.md` did change, so a new
  replay is not directly comparable with the earlier ones.

## D60. `find` shows findings that have only some of the words (2026-12-23)

- A finding is one or two sentences, and `find` asked for every search word in one of them. In a reading test (24 questions,
  Haiku and Sonnet, one run each) agents first searched with 2 to 5 words and rarely saw a finding from the right session.
  With the findings files they answered about as well as without them (Haiku 16.5 and 16.5 of 24, Sonnet 21 and 20) and
  did not save the 30% of tokens that was the pass rule (Haiku 29%, Sonnet -4%).
- **Decision:** any word can match. A word counts by its rarity among the findings (IDF), a word that only the session title
  has counts 0.3, common endings are ignored, ties go to the newest. Each finding names the words it lacks and is printed
  in full, because a cut one costs another step.
- **Kept:** `No match for all of ...` comes first when nothing in the atlas has every word. Knowledge, paths and sessions still
  need every word, so their output is unchanged.
- **Measured without a model.** A finding counts as right when it is from the fact's session and holds a good part of the fact,
  judged without the query. The design was chosen on the first two rows; the last was run once, afterwards:

  | Searches | n | Right finding in the first 10 | Nothing shown | Found before, lost now |
  |---|---|---|---|---|
  | First searches agents typed | 76 | 20% → 58% | 55% → 0% | 0 |
  | Their later searches | 76 | 20% → 32% | 45% → 7% | 0 |
  | Random words from facts, 10 held-out sessions | 448 | 23% → 69% | 60% → 0% | 0 |

- **Rejected:** BM25, a bonus for the number of words, credit for words elsewhere in the same session, and matching parts of
  joined names gained 0 to 3 points or lost some. A minimum score lost right findings.
- **Limits:** output grows from about 350 to 1,300 tokens per search. Whether agents now take fewer steps, answer better, or read
  too much into partial matches was not measured. The held-out searches are made up, from two projects.

## D61. Findings follow the exclusion rules and never vouch for the present (2026-12-23)

- **Scope:** a mitigation in the `researchatlas` commands. It is not a privacy barrier for agents: an agent that can open
  the atlas folder can read what the commands leave out. What stays reachable is listed below.
- **Why (exclusion):** excluding a session removed it from the index and from session search, but `find` read every file in
  `findings/`, so what had been logged from it was still shown.
- **Decision:** `find` does not search the findings of a session under `exclude_ids` or `exclude_cwd`, or of its
  subagents and forks. This covers later parts (`_2`) and single lines that name such a session. The rules are read from the
  configuration at every search, so a new rule works before the next `extract`; until then stored paths are not
  searched, `read` refuses the session, and `paths` asks for `extract` first.
- **Record:** the index forgets the folder and parent of a session that leaves it. `extract` therefore keeps
  `departed.jsonl` in the work folder: source, ids, folder and parent, and no text. It holds sessions that were indexed
  once, so that a rule added after the transcript was deleted still applies; excluded sessions that findings, knowledge
  pages, handovers or facts cite; parents and owners of indexed or recorded sessions, because a rule may name only the
  parent; and cited sessions without a known transcript. All but the first go when nothing needs them. Other sessions,
  such as excluded ones of unrelated projects, leave no trace.
- **Not hidden:** a session whose transcript was deleted. Providers delete old logs, and the finding is then the only
  record. Hiding everything that is not indexed was rejected for this reason.
- **When it cannot be told:** an active rule hides what it cannot judge. Without a sound session index, `find` searches no
  sessions and no stored paths, and `paths`, `read` and `check-claims` refuse. A finding that cites a session without
  any record is held back. Each case says so and names `refresh` as the way out. With no rule there is nothing to hide,
  so a hand-built folder without an index works as before.
- **No match:** the usual hint to search the filesystem leads to the files that the commands cannot protect. `find`
  leaves it out when an excluded session is on record, a finding is left out, or the index cannot be trusted. This never
  depends on a match in withheld text, which the wording would otherwise give away.
- **Damaged records:** a line that cannot be read, an index that lost rows for which other generated files exist, or a
  missing index beside `departed.jsonl`. `extract` cannot restore such evidence. If a cited session is unknown after
  that, its findings stay held back and `extract` warns, until the record is restored or `departed.jsonl` is deleted.
- **Interruption:** `departed.jsonl` is installed together with the index. After a crash both are rolled back by the next
  command that writes. **Run `extract` or `refresh` with this version before going back to an older one**: older code does
  not know the file in the journal, stops, and changes nothing.
- **Nothing is moved or deleted.** `refresh` lists the findings files, and the lines in findings, knowledge pages,
  handovers and facts, that come from or cite an excluded session.
- **Still reachable** (each has a test in `tests/test_exclusion_sweep.py`):
  - *Direct file access.* Findings files stay as they are, for `grep`, `cat` or an editor. In a pilot with
    36 agent sessions, 28 of the 33 that needed memory touched findings files that way.
  - *Curated notes.* Knowledge pages (`find`, `retrieve`), `CURRENT_STATE.md` (`state`), handovers and facts
    (`facts query`, `retrieve`) that cite an excluded session are still shown. They were written from several sources, and leaving out single lines
    could change what the rest says. Text that names no session is not even listed.
  - *Legacy orphans.* A session that left the index before the first `extract` of this version, or whose record was lost
    with the work folder, has no known folder or parent. A rule for its own id applies; a folder rule, or a rule for its parent, does not. Its findings are
    shown as `source no longer indexed`.
- **Never covered:** the provider's own transcripts, saved `refresh` reports, Git history, backups and other tools.
- **Checked** by a black-box sweep over the commands that print session data (`tests/test_exclusion_sweep.py`), with
  synthetic Codex, Claude, Copilot (chat, agent and transcript) and Antigravity sessions, and by opening atlases made with
  the real code of 0.2.0 and of the commit before this change (`tests/test_upgrade.py`).
- **Why (path checks):** `check-claims` wrote `✓exists` without a date, `find` printed it as it was, and `refresh` checked only
  the paths of the knowledge files. A file deleted months later still read as existing.
- **Decision:** a stored check is history. `check-claims` writes `✓existed`, `✗missing` or `?unreachable` with the time
  of the check, and `?unchecked` when there was none. `find` prints the newest dated check in words, `[last checked
  <time>: existed]`, and never that a path exists. Undated marks of older files are shown as `[unchecked]`. Results from
  `paths.jsonl` carry `checked=<time>`.
- **States:** `missing` was looked for and not there; `unreachable` could not be looked at (time limit, access error, a
  path of another system); `unchecked` was never looked at. A relative path may lie in several folders. It existed if
  it was seen in one of them, `unreachable` if one could not be looked at since, and `missing` only when all of them were
  looked at after the last sighting. Otherwise the last sighting is shown with `later checks incomplete`. A relative
  path that was never seen is `not found`, because it may belong to some other folder.
- **`missing` is not proof of deletion.** The check asks the file system. A drive or share that is not mounted usually
  looks like an empty or absent folder, and its files are then reported `missing`, not `unreachable`.
- **`refresh`** checks the paths of findings as well and stores the results in `finding_paths.jsonl` in the work folder. It
  lists those that were there and are not any more, once; findings are a record, so old losses are only counted. No
  findings file is edited.
- **Source state:** a finding whose session is stale or no longer indexed is labelled and kept.
- **Ties** in the ranking use the newest valid date inside a session citation, `[codex:<id> <date> ...]`. Findings without
  one come last. The latest date anywhere in the text used to count, so a planned date in the future won.
- **Unchanged:** which findings match and how they are scored. Whether a correction should rank above what it replaces
  is a separate question.

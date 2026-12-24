# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- `researchatlas read SESSION`: one condensed session without its routine steps, or with `--new` only what was added
  since its review. The condensed files and the review ledger are unchanged (D58).
- One findings file per session in `projects/<project>/findings/`: a detailed, cited record that later questions are
  answered from, so sessions are not read again. New prompt `session-findings.md`, used by the build and update
  prompts; `find` searches the findings (D59).
- `researchatlas check-claims FILE`: path statuses, citation checks and a password and key check for a findings file, by
  script instead of one agent lookup per path (D59).
- Read Codex rollouts that Codex compressed to `.jsonl.zst`, in extraction, exact tool-result lookup, observations
  and retrieval checks. Needs Python 3.14+ or the optional `zstandard` package. Compression alone does not reopen
  a review (D53).
- `find` prints whole findings and also those with only some of the words, best first, naming the words they lack. The
  other groups still need every word (D60). The agent instructions to copy now say when to add related words.
- Google Antigravity source, including sessions run through T3 Code: `antigravity_data` in `[sources]`. Covers
  extraction, paths, `find`, `refresh` and reviews. `retrieve`, `instructions` and `tool-result` do not read it
  yet (D56).
- Optional `codex_archived_sessions` source for archived Codex rollouts (D53).

### Fixed
- `find` no longer shows findings of a session excluded with `exclude_ids` or `exclude_cwd`, or of its subagents and
  forks. New rules apply at once. This is a mitigation in the commands, not a removal: the files stay readable on disk,
  and knowledge pages, state, handovers and facts that cite an excluded session are still shown. `refresh` lists them
  (D61, [what excluding a session does](docs/configuration.md#what-excluding-a-session-does)).
- Path statuses in findings carry the time of the check, and `find` shows them as past checks, never as existing now.
  `missing`, `unreachable` and `unchecked` are separate, and `refresh` checks the paths of findings too. A relative path
  counts as missing only when every folder it may lie in was looked at (D61).
- `find` labels findings whose session is stale or no longer indexed, and breaks ties by the citation date instead of any
  date in the text (D61).
- With an exclusion rule active and the session index missing or damaged, `find` no longer searches sessions and stored
  paths, and `paths` refuses, instead of ignoring the rule (D61).
- When an exclusion withholds something, a `find` without a match no longer suggests searching the filesystem, and says
  "in what this search covers" instead of "in the atlas". A new atlas is not called damaged (D61).
- `tool-result` no longer returns tool calls of a subagent or fork whose parent is excluded by `exclude_cwd`, and
  `exclude_ids` works in any letter case (D61).
- Prompts that T3 Code writes itself (delegated-task results, pull request updates, restart notices) no longer
  count as the user's, in Claude, Codex and Antigravity sessions (D57).
- Keep prompts typed in T3 Code for Claude sessions, as `USER (via T3)`; they were dropped, with their titles and
  project mentions. Messages that T3 marks as sent by an agent or tool are labelled as not the user, in Claude
  and Codex sessions. Sessions are re-extracted, and affected ones show as changed since review (D55).
- Index every file of a rewound or edited Codex thread. Files sharing a thread id used to stop extraction (D54).
- Warn about Codex rollouts that are skipped because they cannot be read, instead of leaving a silent gap (D53).

## [0.2.0] - 2026-12-18

### Project memory reliability
- File-citation checks ignore a configured base that does not contain the cited file, so a project root under
  a symlink (such as macOS `/home`) no longer rejects a valid citation; an existing file behind a redirect is
  still refused.
- Recover a complete Claude or Codex record behind leading NUL padding left by an interrupted write, with a
  warning; padding alone or an incomplete record still fails extraction (D52).
- Preserve reviews across line-ending-only changes when the reconstructed older output matches the ledger (D51).
- Index a standalone Copilot responder-metadata stub as an empty chat, without accepting other bad operations (D50).
- Scope Claude subagent IDs to their owning sessions so duplicate agent IDs no longer block extraction.
  Recognize unambiguous legacy review digests without editing the ledger (D49).
- Recover staged session updates after interruption, exclude stale evidence from review and search,
  preserve unavailable sources, and disambiguate session IDs.
- Validate normalized mentions, Claude text blocks, task revisions and conflicting closure outcomes.
- Add optional strict selection, expanded section reading, brief state checks and small artifact digest pins.
- Add a paired synthetic accuracy and token comparison and strengthen negative scoring checks.

### Added
- Add the offline controlled evaluation harness (D48): label-blind chronological, recency, BM25 and D41 contexts,
  data-only external imports, evidence coverage diagnostics, and downstream score binding to exact context/settings.
- Opt-in `researchatlas retrieve` and a reusable multi-strategy API that fuses lexical and precise knowledge/session
  matches by reciprocal rank, rechecks exact current file/session citations, optionally discovers D43 tool
  observations and verifies them in one digest-checked D42 batch scan, and preserves D46 time/scope/conflicts within
  one global UTF-8 byte budget (D47).
- Opt-in `researchatlas facts record/query/retract` and a reusable bitemporal API for manually reviewed, cited facts,
  exact task/branch scope, explicit corrections and retractions, conflicts and bounded historical queries (D46).
  Concurrent writers share a lock. Citations remain curator-supplied references.
- Opt-in `researchatlas instructions --standing` and a deterministic API for established project guidance, tentative
  natural-language candidates, task-local scope, explicit replacement/retraction/exception history and conflicts
  across selected Codex, Claude and Copilot user sections (D44). Existing chronological excerpts are unchanged;
  no new store, model call or automatic application is added.
- Refine D44 attribution and display: retain D35 live USER suffixes with handoff provenance, keep named task-only
  directions local, detect specific literal conflicts, leave reported material unresolved, and prioritize compact
  coherent groups with reliable UTF-8 pipe output (D45).
- Opt-in `researchatlas observations update/read/search` refreshes a compact body-free index and discovers unique
  Codex/Claude Code tool pairs with fielded length-aware lexical ranking (D43). Warm reads validate source digests
  before reusing integrity-checked summaries. Exact content remains behind D42 `tool-result`; no excerpts, prompts
  or tool-result bodies are persisted.
- Opt-in `researchatlas tool-result --call-id` retrieves one exact Codex or Claude Code action/result pair from the
  current indexed project sessions, with source-linked observed identifier reuse separated from inferred lexical
  candidates (D42). No tool output is persisted and normal extraction/search are unchanged.
- Add opt-in `researchatlas instructions` to review chronological, source-linked coding guidance
  within a UTF-8 byte limit. No model call, transcript rescan or new memory store.
- Working memory for multi-agent and cross-provider continuation: a `CURRENT_STATE.md` page and one
  `handovers/<task-id>.md` per task in the knowledge folder, with ownership, merge and staleness rules
  (docs/working-memory.md), templates (docs/templates/working-memory/) and a filled synthetic example in the demo.
  `researchatlas state` checks these pages read-only and reports stale reads, missing or orphan handovers, project
  mismatches, finished tasks still listed as active, unsupported completions and the last observation of running
  jobs (D33). The curator prompts describe the coordinator's merge.
- Experimental `find --current` answers "which decision applies now" from entries labelled `Current:` in the
  knowledge files. It never presents a superseded, rejected, proposed, uncertain or unlabelled line as the answer,
  reports two current
  entries under one heading as a conflict, flags current entries without a citation as unverified, and lists
  sections that match only with historical lines separately (D34). Ordinary `find`, `--ranked` and
  `--per-session` are unchanged.
- Offline project-memory evaluation (`evaluation/project_memory/`): 12 synthetic scenarios with development and
  held-out splits, arms A–D (the prior release exported from Git for B and C), two reader policies, deterministic
  scoring, a frozen protocol and an extraction benchmark. Report: docs/project-memory-evaluation.md.
- `find --per-session N` shows up to N matching messages per transcript, and experimental `find --ranked` ranks
  knowledge sections and session messages with BM25 instead of requiring every word (D30). Defaults are unchanged.
- LongMemEval Phase 3 evaluation harness (`evaluation/longmemeval/phase3.py`): context-allocation policies, a
  token-budget calibration, repeat runs, curation-utility and citation checks, and an artifact privacy scan; a
  holdout power calculator (`evaluation/longmemeval/power.py`); and a deterministic research-memory probe
  (`evaluation/research_probe.py`). Report: docs/memory-allocation-phase3.md. No CLI behaviour changed (D31).

### Fixed
- T3 Code context handoffs no longer erase the user's newest message. Claude Code and Codex transcripts that carry
  replayed history (inline `User message:` envelopes or Codex history items) now keep only the live text as the user
  message; replayed history is not indexed, titled, counted, path-scanned or used for project selection, and
  envelopes that do not check out become diagnostics listed on every `refresh` (D35).
- Upgrading no longer serves stale extraction output: cached sessions and negative results carry a parser revision
  and settings fingerprint and are re-parsed when either changes. Unchanged output keeps its review (D36).
- Native Windows: paths in transcripts and config are read by their own flavor (POSIX, drive, UNC) instead of the
  host's rules, so `C:\lab\run\metrics.csv` is under `C:\lab`, is harvested whole (also quoted with spaces,
  JSON-escaped or as a `file:` URI) and aggregates with `c:/lab/run/metrics.csv`; POSIX paths are no longer turned
  into `\mnt\...` on Windows. Path verification no longer fails with WinError 10093, stays bounded per drive or share,
  and reports paths of the other OS as `unreachable` instead of checking them. Redirected output is UTF-8, generated
  files are LF and listings sort the same on every host. The demo runs on Windows. With only POSIX roots, harvesting
  behaves exactly as before (D37).
- A transcript that fails to parse no longer deletes the session's last good condensed file and path hits. They
  are kept and flagged stale, `extract` exits 1 and `refresh` prints `INCOMPLETE` instead of a report that
  `mark-reviewed` could use (D36).
- `find --ranked` no longer hides that the atlas lacks what was asked for. It names query words that occur nowhere
  (`Not in the atlas: ...`), says when no single result holds every word, and labels each hit with the words it
  lacks (D32). The default mode and the ranking itself are unchanged.

## [0.1.2] - 2026-11-06

### Added
- Benchmark results at low reasoning effort for all four models (Claude Opus 5.5, Claude Haiku 5.5, gpt-6.1-sol,
  gpt-6-luna), and a table comparing every model and effort level.

### Changed
- Benchmark report: costs checked against per-model billing. The first run's gpt-6.1-sol bill is $46.41 (was
  $45.50, an earlier snapshot), so its Codex cost figures rise by about 2%. Ratios are unchanged.

## [0.1.1] - 2026-11-06

### Added
- Benchmark results for smaller models (Claude Haiku 5.5 and gpt-6-luna) in the benchmark report.

### Changed
- Benchmark report: corrected the first run's answer key for A3's database status and regraded that item; excluded
  one run that saw an expected answer. Figures updated.

## [0.1.0] - 2026-11-06

First public release.

### Added
- `researchatlas` CLI, installable with pip (Python 3.11+, no dependencies), also runnable as `python atlas.py`
  from a source checkout. Config, generated files and knowledge bases live in one atlas home
  (`$RESEARCHATLAS_HOME`, the source checkout, or `~/.researchatlas`); `researchatlas init` creates it.
- `extract`: select a project's sessions from OpenAI Codex CLI, Claude Code and GitHub Copilot (VS Code Chat,
  Copilot agent and VS Code Server) transcripts, condense them to Markdown and harvest the absolute paths they
  mention. Incremental: unchanged transcripts are reused.
- `paths`: aggregate harvested paths and verify each one on disk, with per-path timeouts for network mounts.
- `refresh` and `mark-reviewed`: report sessions to review, cited paths that broke, new uncited paths and sessions
  that found the atlas wrong; a review ledger records what the knowledge base covers.
- `find`: search the knowledge base by section, then verified paths, then condensed sessions.
- `import-copilot` and `tools/copilot_sync.py`: preview and upload selected VS Code Chat logs from a client PC
  over SSH.
- Agent prompts for building the first knowledge base and for applying a refresh report.
- Documentation by reader: getting started, refresh guide, CLI, configuration and knowledge-format references,
  transcript formats, architecture, design decisions, background and scope, and a benchmark report.
- End-to-end demo on a fictional project (`examples/demo`).
- CI on Ubuntu and macOS with Python 3.11 to 3.13.

[Unreleased]: https://github.com/benedictdavon/ResearchAtlas/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/benedictdavon/ResearchAtlas/compare/v0.1.2...v0.2.0
[0.1.2]: https://github.com/benedictdavon/ResearchAtlas/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/benedictdavon/ResearchAtlas/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/benedictdavon/ResearchAtlas/releases/tag/v0.1.0

# CLI reference

```
researchatlas [--config PATH] <command> [options]
```

From a source checkout, `python atlas.py` and `python -m atlaslib` run the same CLI.

| Global option | Meaning |
|---|---|
| `--config PATH` | Config file to use. Default: `config.toml` in the atlas home ([configuration.md](configuration.md)) |
| `--version` | Print the version and exit |

**Exit codes:** `0` success; `1` the run failed (unreadable input, `paths` before `extract`, a rejected Copilot
archive); `2` usage or configuration error (missing or invalid config, empty search, `mark-reviewed` rejecting an
id). Commands never modify anything outside the atlas home. Output is UTF-8, also when redirected to a file on
Windows, so a saved report can always be read back by `mark-reviewed`.

| Command | Purpose |
|---|---|
| [`init`](#init) | Create `config.toml` in the atlas home |
| [`extract`](#extract) | Select and condense the project's sessions; harvest their paths |
| [`paths`](#paths) | Aggregate harvested paths and verify them on disk |
| [`refresh`](#refresh) | `extract` + `paths`, then report what the knowledge base needs to catch up on |
| [`mark-reviewed`](#mark-reviewed) | Record sessions as covered by the knowledge base |
| [`read`](#read-d58) | Print one session without routine steps, or only what is new since its review |
| [`check-claims`](#check-claims-d59) | Add path statuses to a findings file and check its citations |
| [`find`](#find) | Search knowledge, logged findings, verified paths and condensed sessions |
| [`state`](#state) | Check the working-memory pages (`CURRENT_STATE.md`, `handovers/`) |
| [`facts`](#facts-d46) | Query or append manually reviewed, cited temporal facts |
| [`retrieve`](#retrieve-d47) | Combine source-checked knowledge, session, tool-observation and temporal retrieval |
| [`import-copilot`](#import-copilot) | Install VS Code Chat logs uploaded from a client PC |

## `init`

```
researchatlas init [--home DIR]
```

Copies the bundled template to `<home>/config.toml`. Never overwrites an existing file. `--home` defaults to the
atlas home; when it differs, `init` prints the `RESEARCHATLAS_HOME` setting to use.

## `extract`

```
researchatlas extract [--force]
```

Reads Codex, Claude Code and GitHub Copilot transcripts and writes one condensed Markdown file per selected session
plus a metadata index. Per-source parsing rules: [transcript-formats.md](transcript-formats.md).

- **Selection:** sessions whose working directory is under `[project].roots` or `cwd_also`; subagents and forks of
  selected sessions; and sessions elsewhere whose text mentions a `[project].roots` path. Excluded: `exclude_cwd`,
  `exclude_ids` and their descendants, and Codex guardian reviewers (D16, D20).
- **Kept:** user messages, the agent's visible messages, compaction summaries, subagent tasks and reports, and
  tool-call *inputs* (commands, file paths), each truncated per `[limits]`.
- **Dropped:** system prompts, injected instruction files and environment blocks, reasoning, tool *outputs* (scanned
  for paths only), and token or telemetry records.
- **Path hits:** every kept text and tool output is scanned for absolute paths under `[paths].roots`; per-session
  counts go to `pathhits/` (D17).
- **Incremental:** a session whose raw file is unchanged (size and mtime) and that was written by the same parser
  revision with the same extraction settings (`fingerprint`, D36) is reused; `--force` re-extracts everything.
  Unselected sessions are cached the same way, and outputs of sessions no longer selected are removed.
- **Failures:** a transcript that cannot be parsed produces a warning and the other sessions are still processed.
  A session that had been indexed before keeps its last good condensed file and path hits, flagged `stale` with the
  error in `sessions.jsonl`, and is re-parsed on the next run. The run then exits `1` (D36).

Output (under `work/<project>/`, see [architecture.md](architecture.md#data-files)): `sessions/<source>_<id>.md`,
`sessions.jsonl`, `pathhits/`, `unselected.jsonl`, `departed.jsonl`, and a summary on stdout.

## `paths`

```
researchatlas paths [--no-verify]
```

Aggregates the per-session path hits into one record per path and checks each path on disk in a helper
subprocess with a per-path timeout (`[paths].verify_timeout_s`), so a hung network mount can't stall the run.
Each path gets a status: `exists`, `missing` or `unreachable` (timeout, I/O error, a failed helper, or a path of
another flavor than the host's, such as a Windows path on Linux), plus a kind guessed from the extension (data,
notebook, code, doc, config, figure, model, dir, other). Paths are shown in their display form: POSIX as written,
Windows as `C:/dir/file`, UNC as `//server/share/dir` (D37).

Writes `work/<project>/paths.jsonl` and prints counts by status, root and kind and the most-used paths.
`--no-verify` re-aggregates only and keeps the previous verification fields. Fails (exit 1) if `extract` hasn't
run.

## `refresh`

```
researchatlas refresh [--no-verify-cited] > work/<project>/refresh_YYYYMMDD.txt
```

Runs `extract` and `paths` (their output captured), then prints a report in three parts. It writes no review state;
save the report, because `mark-reviewed` reads it. If `extract` failed for any transcript, `refresh` prints
`INCOMPLETE refresh: ...` and the extract summary instead of a report, lists no sessions (so the output cannot be
used with `mark-reviewed --report`) and exits `1` (D36). Sessions with an ambiguous or unverified T3 handoff are
listed under "Transcript diagnostics" on every run (D35).

1. **Sessions.** Compares the session index with the review ledger (D25). Lists "New sessions (not reviewed)" and
   "Changed since review" as `<source>:<short id>  <start>  <kind>  sha=<12 hex>  <title>`, each followed by its
   condensed file. Then "Atlas feedback in these sessions": lines where a session that consulted the atlas called
   something in it wrong or stale.
   Last, "Kept text of excluded sessions": findings files, and lines in findings, knowledge pages, handovers or facts, that
   come from or cite a session excluded by the configuration. `find` skips such findings but shows the curated notes.
   All of it stays readable on disk; nothing is moved or deleted (D61).
2. **Cited paths.** Re-verifies every path cited in `knowledge/*.md` and lists those now `missing` or
   `unreachable`, with the `file:line` that cites them. `--no-verify-cited` skips this. A cited path is a backtick
   span, with any text from ` (` on removed and cut at the first space (unless the space starts a ` HH:MM:SS`
   time). Spans containing `<>{}*` or template tokens (`YYYY`, `HH:MM:SS`, `HHMMSS`) are ignored, spans starting
   with an abbreviation key are expanded, and spans marked `✗` are skipped as known-missing. A span in double
   quotes (`` `"C:\Lab Data\x.csv"` ``) is one path, spaces included. Windows paths are compared without regard to
   case or slash direction (D37). Then the paths in findings: counts by state, and those that were there and are missing
   or unreachable for the first time since the last refresh (D61).
3. **New paths.** Existing paths that weren't in `paths.jsonl` before this refresh, used in at least
   `[knowledge].new_path_min_sessions` sessions, and not under a cited path; caches such as `.git` and
   `__pycache__` are skipped. Top 30 (D18).

An agent then applies the report to the knowledge files ([refresh-guide.md](refresh-guide.md)).

## `mark-reviewed`

```
researchatlas mark-reviewed --report REPORT [ID ...] [--note TEXT]
researchatlas mark-reviewed ID ... [--note TEXT]
```

Records sessions in the review ledger (`projects/<project>/reviewed_sessions.jsonl`) with a hash of their condensed
text. With `--report`, it marks every session the report lists, at the hash the report printed; a session that
changed after the report therefore stays pending. IDs (`<source>:<id prefix>` or a bare prefix) limit it to some
sessions. `--note` stores a note with each row.

Any unknown, ambiguous or (with `--report`) unlisted id aborts the whole command without writing (exit 2).

## `read` (D58)

```
researchatlas read SESSION [--full] [--new] [--part N | --parts] [--lines FIRST-LAST]
```

Prints one condensed session. `SESSION` is `<source>:<id prefix>` or a bare prefix that names one session.

By default, routine steps are replaced by a marker with their line numbers, for example
`- [3 routine steps hidden, lines 210-212; changed: src/a.py]`. A step is routine when every part of it only reads,
searches, lists or checks status. Anything else stays visible, including commands the classifier does not know;
visible commands are capped at 200 characters. Text from the user and the agent is never shortened.

| Option | Meaning |
|---|---|
| `--full` | Keep every step |
| `--new` | Only what was added since `mark-reviewed`, after the last reviewed request and final answer as context. If the reviewed part changed, or was reviewed before this option existed, the whole session is shown and the reason is printed |
| `--part N` | One part of about 28,000 characters, cut at section headings, for tools that shorten long output. Without it, a long session starts by saying how many parts it has |
| `--parts` | List the file parts (`<file> offset N limit N`) that cover the session, or with `--new` its new part, for an agent's own Read tool |
| `--lines 210-212` | Print those lines of the condensed file unchanged |

The condensed file is never changed, and `find` still searches all of it.

## `check-claims` (D59)

```
researchatlas check-claims FILE
```

Checks one findings or claims file written by an agent, and rewrites it with fresh path statuses.

- Each path in a `paths:` field gets the result and time of its last check by `paths` or `refresh`: `✓existed <time>`,
  `✗missing <time>` or `?unreachable <time>`; `?unchecked` when there was none. The mark describes that moment, not now.
  A relative path is looked up in the session's folder and the project roots below it, and is marked only when it
  existed there (D61).
- Reported on stderr: a finding without a citation, a session that is not indexed, a date or line number that does not
  match the session, and text shaped like a password, key or token. The secret itself is never printed.

Exit 1 when there is a problem to fix.

## `find`

```
researchatlas find WORD ... [--limit N] [--per-session N] [--ranked]
researchatlas find --current WORD ... [--limit N]
```

Case-insensitive search in four groups, each limited to `N` results (default 10):

1. **Knowledge:** `knowledge/*.md` split into Markdown sections. A section matches when all words occur in it or its
   heading path; sections with one line containing all words rank first. Prints `file:line  heading path` and up
   to three matching lines (D26).
2. **Findings:** single logged findings in `findings/*.md` (D59), printed in full. Any of the words can match, best
   first: a rare word counts more than a common one, a word that only the session title has counts a little, and word
   endings such as `-s` and `-ing` are ignored. `[lacks: word]` names the words a finding does not have. When nothing in
   the atlas has every word, the output starts with `No match for all of ...`: read those findings as leads, not as an
   answer (D60). Findings of excluded sessions are not searched. Each path shows its last
   check, `[last checked <time>: existed | missing | unreachable | not found]`, or `[unchecked]`: look again before using
   it. `later checks incomplete` means that not every folder of a relative path was looked at since. Files on a drive
   that is not mounted usually read as `missing`.
   `[source stale]` and `[source no longer indexed]` say that the session cannot be opened as it was (D61).
3. **Paths:** `paths.jsonl`, paths that existed at the last check first, then by number of sessions. `checked=` is when the status was found.
4. **Sessions:** condensed transcripts, matched per message and aggregated per file. These are leads, not
   verified facts.

Two experimental options change the knowledge and session groups (D30). Without them the output is unchanged.

- `--per-session N` prints up to `N` matching messages per session file (default 1), best first. The header block
  above a transcript's first message is not counted as a message in this mode.
- `--ranked` scores knowledge sections and session messages with BM25 over word tokens and drops the all-words
  rule for them: a section or message that shares any non-stopword token with the query can match, ranked by
  score. Tokens split on `_`, so `rec_export_0920` also finds `export`. There is no stemming (`hamster` does not
  match `hamsters`). Paths still need every word. Combine it with `--per-session` to see several ranked messages
  from one transcript. Because one shared word is enough, a search for something the atlas never recorded would
  otherwise look like a hit, so ranked output reports term coverage (D32):
  - `Not in the atlas: april (...)` first when a query word occurs in no knowledge section, path or session message.
    The hits that follow match only the other words. Don't guess a path from them.
  - `No single section, path or message contains all of: ...` when every word occurs somewhere but never together.
  - `[lacks: word]` after each knowledge section or session message that misses a query word.
  Without `--ranked`, a query with no all-words match still prints `No match ...`. When an exclusion withholds
  something, both messages say `what this search covers` instead of `the atlas` (D61).
- `--per-session 1` (the default) uses the legacy search, which also counts the header block above a transcript's
  first message; `--per-session 2` or more skips it. A transcript that matches only in its header therefore shows up
  at 1 and not at 2.

### `find --current` (experimental)

Answers "which decision applies now?" from entries the knowledge files explicitly label (D34,
[knowledge-format.md](knowledge-format.md#status-labels)). Ordinary `find` can still lead with superseded material,
because it ranks by matching words; `--current` never lets a historical line stand in for the answer. It reads only
top-level `knowledge/*.md` (no sessions, paths or `handovers/`) and prints up to three groups, each sorted by file and
line and limited by `--limit`:

1. `== current:` sections with exactly one `Current` line whose heading path plus that line contain every word.
   Each shows `file:line  heading  [current; citation present, not checked]` or `[current; unverified: no
   citation]`, then the entry. When several sections answer, a note says they conflict if they describe the same
   decision. A citation is not opened or checked.
2. `== conflict:` sections with two or more `Current` lines, with every location. Neither is chosen; dates, file
   names and word counts never decide.
3. `== partial — verify section:` sections that contain every word only together with superseded, rejected,
   proposed, uncertain or unmarked lines. Shows which lines matched and the section's current entry, if any, with
   the query words it does not contain. A query for a retired identifier lands here: the replacement is shown as
   context, never as having that identifier.

Without a group-1 answer it says `No declared current entry matches every word` and points to ordinary `find`.
`--current` cannot be combined with `--ranked` or `--per-session N` (N ≠ 1), and `--limit` must be at least 1
(exit 2). It writes nothing. Open the section before applying a decision. It stays experimental: in the offline
evaluation it helped only agents that read search output without opening the section
([project-memory-evaluation.md](project-memory-evaluation.md)).

## `state`

```
researchatlas state [--check]
```

Reads `knowledge/CURRENT_STATE.md` and `knowledge/handovers/*.md` ([working-memory.md](working-memory.md), D33) and
prints the revision, objective, blocker, next safe action, each active task with its status and last check time,
the startup reading size, and warnings: missing fields, invalid task ids or statuses, tasks without a handover and
open handovers without a task, a handover or state page for another project, a handover written against an older
state revision (`stale-read`), finished tasks still listed as active, `verified` without a cited artifact, and an
`INDEX.md` plus `CURRENT_STATE.md` above 8,000 characters. A `running` or `waiting` task is printed as a
`last-observation` note with its job identity: verify it before acting. The check is lexical; it does not open cited
artifacts or contact a job runner.

Writes nothing. Exit `0`, also when there is no `CURRENT_STATE.md` (working memory is optional); with `--check`,
exit `1` when there are warnings. Handover pages sit in a subfolder, so `find` and `refresh`'s cited-path check, which
read only top-level `knowledge/*.md`, never include them.

## `import-copilot`

```
researchatlas import-copilot ARCHIVE [--extract]
```

Installs a ZIP produced by [`tools/copilot_sync.py`](../tools/copilot_sync.py) into
`<atlas home>/work/copilot_import/workspaceStorage/`, which `[sources.copilot].chat_storage` must point to (D24).
Usually the uploader runs it over SSH; see [refresh-guide.md](refresh-guide.md), step 0.

- Accepts only `<hash>/workspace.json` and `<hash>/chatSessions/<uuid>.jsonl` entries. Rejects unexpected,
  duplicate or symlink entries, oversized `workspace.json` files, workspaces without a folder, and workspaces
  outside the project selection (`roots` and `cwd_also`, minus `exclude_cwd`).
- Stages everything, then replaces changed files atomically. Unchanged files keep their mtimes, so extraction
  caching stays effective, and older logs not in the archive are retained.
- `--extract` then runs `extract`. It doesn't verify paths or touch the knowledge base or the ledger.

## Reliability and compact reading options (D38–D40)

- `find --open WORDS` expands the top matching knowledge section in place of its snippets. It prints up to
  2,000 characters and marks truncation. Other results remain visible. Incompatible with `--current`.
- `state --brief` keeps revision, warnings and liveness notes. Combine with `--check` for nonzero status on
  warnings and `--verify-evidence` for optional [digest checks](working-memory.md#compact-continuation-d40).
- A busy work directory or pending publication can return 1. Retry after the writer exits. Use `refresh` to
  recover interrupted publication. Stale sessions are unavailable to search and review. Changed extraction
  hides the previous path list until `paths` or `refresh` succeeds. Empty, successfully indexed sources produce
  an empty path list. A configured root that previously supplied sessions and is now unavailable makes refresh
  incomplete. Restore access and retry. Keep `.atlas.lock`, `.publishing`, `.paths-dirty`, `.publish-new` and
  `.publish-old` reserved for the application. Work directories contain generated files only.

## `facts` (D46)

```text
researchatlas facts query --as-of INSTANT [--known-at INSTANT] [--subject TEXT] [--predicate TEXT]
                          [--task ID] [--branch NAME] [--budget BYTES]
researchatlas facts record --id ID --subject TEXT --predicate TEXT --value TEXT
                            --recorded-at INSTANT --valid-from INSTANT [--valid-until INSTANT]
                            --evidence-id ID --citation '[source reference]' [--task ID] [--branch NAME]
                            [--supersedes FACT_ID ...]
researchatlas facts retract --id ID --target FACT_ID --recorded-at INSTANT --effective-at INSTANT
                             --evidence-id ID --citation '[source reference]' [--task ID] [--branch NAME]
```

All times require seconds and an explicit timezone. `--as-of` is the inclusive effective-time query point;
`--known-at` defaults to that same instant and limits events by their recorded time. Validity ends are exclusive.
The ledger is `temporal-facts.jsonl` in the configured project's knowledge directory. Facts are recorded only from
manual curation: the CLI does not scan Markdown, transcripts, user messages, tool results or handoffs to extract
claims. It stores a citation verbatim and does not open or verify its target, so citation correctness and the fact's
meaning remain the curator's responsibility.

Scope is an exact `(task, branch)` pair. Omitting both means project scope; task-only and branch-only scopes are
distinct, and project facts are not inherited into narrower queries. Corrections require `--supersedes`; a later
recording by itself never wins. Differing overlapping claims stay in conflict.

The query budget is 256–65,536 UTF-8 bytes and includes citations. Whole non-conflict groups may be counted in
`omitted_groups`; conflicts and their citations are never omitted. If all conflict material cannot fit, the query
fails rather than hiding an alternative. Writers use one exclusive-create lock file around read, validation and
atomic replacement, shared by API and CLI calls to the same ledger. A busy writer returns exit 1 immediately; retry
after it exits. On Windows and WSL this coordinates cooperating processes on a shared local filesystem that
supports atomic exclusive file creation. A process terminated abruptly can leave the lock file behind. After
confirming no writer is active, remove `.temporal-facts.jsonl.lock` from the knowledge directory to recover. Direct
ledger edits, non-cooperating writers, redirected/network filesystems and power-loss durability are not covered.

## instructions

```text
researchatlas instructions
researchatlas --config PATH instructions --budget 5000
```

After a successful extract or refresh, review coding guidance from earlier Codex and Claude
user messages. The default limit is 10,000 UTF-8 bytes, including citations and the reminder.
The minimum is 128. No model, authentication change, raw transcript read or extra index is required.
Omit this command to disable the feature. Existing search and working memory behave as before.

For a provider handover, read current project instructions and state first. Run this command if
you need past coding conventions. Follow the cited session back to the original user turn to
check scope, exceptions and replacements before relying on a candidate. A citation such as
`[C12345678#3:0]` identifies the provider (C for Claude, X for Codex), session alias,
one-based condensed section and zero-based sentence. Parallel sessions may tie within a minute.
The output is historical evidence. It can include examples, obsolete requests and sensitive text.
Review before sharing. It never grants permission to act.

Only indexed root sessions directly inside configured project roots qualify. Mention-only
sessions, extra working directories outside those roots, forks, subagents and other providers
are excluded. The selector uses English coding terms and prefers specific directives and recent
turns while packing whole sentences. It may miss paraphrases or separate related sentences.
An incompatible or stale eligible index requires a new successful extract. An empty result
does not establish that the project has no conventions.

### Current standing view (opt-in, D44–D45)

```text
researchatlas instructions --standing [--budget BYTES]
```

Run `extract` first. This view reads selected Codex, Claude and Copilot user sections and reports project rules,
tentative candidates, local instructions, conflicts, unresolved changes and supersession history.
Only sessions selected by working directory under `project.roots` qualify. Configured exclusions apply.
Extra `cwd_also` directories and mention-only matches cannot introduce project rules. An asterisk on a
citation marks a session with T3 handoff diagnostics. The extractor separates live messages from replayed
history. This view checks the index fingerprint and condensed headers without opening raw transcripts.
It cannot detect unindexed changes.

Use `Standing: <rule>` or `Project-wide: <rule>` when the wording should be treated as an established project rule.
Clear phrases such as “For this project” and “Going forward” are also recognized. A bare imperative such as
“Always use JSON” is only a tentative candidate; `Tentative standing instruction: <rule>` labels it explicitly.
`Task-local: <instruction>` and “For this task” statements remain task-scoped. The natural-language detector is
English and lexical, so inspect each cited user section before relying on a candidate.

The output gives each rule a stable `g-<16 hex digits>` ID. Copy the displayed ID for explicit changes:

```text
Replace g-0123456789abcdef: Run unittest for the complete suite.
Retract g-0123456789abcdef: The policy no longer applies.
Exception to g-0123456789abcdef for docs-only changes: Skip the test run.
```

Each change keeps its wording, condition and citation. Unknown targets and conflicts need review.
The view keeps connected alternatives, changes and exceptions together. If the group exceeds the budget,
the header counts the omissions. The minimum budget is 128 UTF-8 bytes. No rule is executed or automatically applied.

A conditional directive without a target ID can remain unresolved. An adjacent `Unless` or `Except` clause
can attach to a single preceding rule in the same paragraph, even without a shared topic word. Use the
ID-based exception form when the relationship is unclear. Replacement cycles and competing changes have
no current choice. Use the chronological view to check omitted evidence and directives whose wording
the English parser missed.

## `tool-result` (D42)

```text
researchatlas tool-result --call-id CALL_ID [--budget BYTES]
```

Retrieves one exact action/result pair by provider call ID from current indexed Codex or Claude Code sessions.
Run `extract` after new sessions arrive. The lookup accepts no transcript path and reads only indexed sessions whose
`cwd` is under `[project].roots`; mention-only sessions and sessions under other working directories are excluded.
The default JSON output budget is 16,000 UTF-8 bytes, with a hard maximum of 262,144. An oversized pair fails
without being silently truncated. A one-shot reader process enforces a 60-second total scan deadline and is killed
if a source mount blocks.

Output includes provider and session identity plus line references for the action, result and earlier evidence.
Earlier tool outputs that contain an identifier also used by the retrieved action are listed under
`observed_links`. Lexical overlap without identifier reuse is listed separately under `inferred_candidates` and
does not establish causation. `causal_dependencies.coverage` is `complete` or `bounded-prefix`; the latter means
the earlier-event scan reached its fixed safety limit and may omit candidates. Transcript content is untrusted data.
No tool output is stored, and `extract` and `find` behavior is unchanged.

The command fails when the call ID is missing, duplicated, incomplete or out of order; the index or source is
malformed, stale, redirected or mismatched; or a bounded read limit is exceeded. Run `extract` to update a stale
index. Use narrower `[project].roots` if the indexed source set exceeds the scan limits.

## `observations` (D43)

```text
researchatlas observations update
researchatlas observations read [--limit N]
researchatlas observations search WORDS... [--limit N]
```

Each operation first runs the normal incremental `extract`, then refreshes the project-scoped observation snapshot
from the current indexed Codex and Claude Code sessions. This workflow is opt-in; ordinary `extract`, `find` and
`tool-result` behavior is unchanged. No service, model call, event-by-event curation or transcript path argument is
used.

`update` prints bounded refresh counts. `read` shows recent compact observations. `search` uses fielded BM25-style
term frequency, length normalization and corpus IDF over action and result text in memory. Action matches weigh
twice as much as result matches; exact adjacent query-token pairs get a phrase boost. It casefolds Unicode, splits
common identifiers on underscores/camel case/digit boundaries, and keeps single-digit references. Results include
the number of matched query terms and a bounded rank score, but no excerpts. It returns only the call ID,
provider/session/line references, a safe tool label, result size and kind, explicit error cues and an explicit exit
status when the provider stored one. A search hit is shown only when its call ID identifies one complete pair
across the current project snapshot; ambiguous or incomplete matches are suppressed and counted. Use the returned
call ID with `tool-result --call-id` to inspect the exact untrusted evidence and its earlier observed/inferred
dependencies.

The generated schema-v2 `work/tool-observations.json` stores only source/session identifiers, source size/modification
time and SHA-256 source/provenance fingerprints, call IDs and D42 line references, a constrained tool label, result
byte size/type, an error-flag state (`unknown`, `error_observed` or `not_flagged`), an explicit exit status and a
source-bound digest of the canonical summary. It stores no prompt, command, input/result body, excerpt, search query
or raw source path. `not_flagged` does not mean success. A successful refresh replaces excluded, removed or
no-longer-current sessions; a failed refresh returns an error without replacing the previous complete file. Treat
that old file as unavailable after a failed command. A prior v1 cache is ignored and rebuilt after a successful
refresh.

Warm `update` and `read` stream-hash the selected recent source files before parsing. When the source fingerprint
and hashed index provenance match the integrity-checked cache, they reuse its compact rows without JSON parsing.
A changed digest or source provenance triggers a full strict parse; this catches same-size rewrites with restored
timestamps. `search` parses transcript values transiently to build its lexical ranking. This is not offset-based
tailing. The D43 reader uses D42's one-shot 60-second worker and 512 MiB project read ceiling; the preceding normal
`extract` keeps its existing filesystem behavior. The observation snapshot keeps at most 256 recent sessions and
48 calls per session; the file is capped at 8 MiB and command output at 64 KiB. Search accepts at most 128 useful
terms, 512 word tokens and 8,192 UTF-8 bytes, and scans at most 100,000 tool events or 10,000 matching call IDs.
Narrow `[project].roots` if a bounded limit is reached. Copilot results, stemming, paraphrase matching, excerpts,
standing guidance and automatic code changes are not part of D43.

## `retrieve` (D47)

```text
researchatlas retrieve WORDS... [--strategy knowledge|sessions|observations|facts]...
                           [--include-tools] [--budget BYTES]
                           [--as-of INSTANT] [--known-at INSTANT] [--task ID] [--branch NAME]
```

The default combines curated `knowledge/*.md` with current root USER sections from configured Codex and Claude
sessions. It applies deterministic BM25 lexical ranking and a higher precision route for complete-term and exact
phrase matches, then fuses the selected strategy ranks and deduplicates identical evidence. Each result carries its
citation, match type, scope/provenance, source-check status and an explicit `claim_status: unverified`. Checking a
citation confirms that its source can be reopened; it does not establish that the source supports a claim or that the
claim is true.

Repeat `--strategy` to select or compare sources. The reusable `atlaslib.retrieval.compare_strategies(cfg, query)`
API returns one report per selected strategy and a combined report, each subject to the requested report budget.
The complete comparison object shares one global UTF-8 byte budget across those reports.
Candidates are ranked inside each strategy, then fused with reciprocal-rank scores so an observation's larger raw
BM25 score cannot dominate a different route. Tool scanning is opt-in: pass `--include-tools` or
`--strategy observations`. D43 searches action and result text transiently; one bounded D42 batch scan reopens all
returned pairs and checks their session, call, line references and source digest. The unified report contains
observation metadata and citations, not tool bodies or digests. Use `tool-result --call-id` to inspect the exact pair.
Each tool row stores `source` and `session_id` once. The `action_ref` and `result_ref` fields give the line and
optional block within that session.

The session strategy selects only current, configured, root sessions under `project.roots` that were selected by
working directory. It honors exclusions and D35 attribution, reparses matching Codex/Claude sources, and rejects
changed or redirected sources and tampered condensed text or indexed time/scope metadata. Generated citations use
`[codex:<full-id>#<section>]` or `[claude:<full-id>#<section>]` and resolve to one exact current root USER section.
The strategy does not search Copilot sessions. It checks source identity and freshness, while claim truth remains
unverified.

The facts strategy requires `--as-of`; optional `--known-at` defaults to that time, and `--task`/`--branch` use
D46's exact scope rules. Surfaced temporal groups retain their original effective and recorded times, scope,
alternatives, withdrawals, conflicts and citations. File citations with `:line` or `#heading` are checked against
current, non-redirected sources within the configured knowledge directory or project roots. A file citation has
no historical digest, so its check only establishes that the present target exists. Session citations resolve
exactly as above. Tool citations
remain unverified unless tool scanning is explicitly selected; unsupported manual citations remain unverified.
Supplying `--as-of`, `--known-at`, `--task` or `--branch` without selecting `facts` is an error.

`--budget` is one UTF-8 byte limit for the complete JSON report, including query, diagnostics, result metadata and
citations (256–65,536 bytes; default 16,000). Results are packed whole. Conflict groups and their evidence are kept
atomic; if a conflict cannot fit, the command fails instead of hiding an alternative. The report counts other omitted
results. Search accepts at most 8,192 query bytes and 128 distinct lexical terms. It ranks at most 2,000 matching
USER turns across 100 root sessions; D43 returns at most 20 candidates. Knowledge reads cap each file at 4 MiB and
all knowledge at 32 MiB. Source and citation reads run in killable workers: D47 has a 150-second deadline, while
D42/D43 scans retain their 60-second deadlines and 256 MiB/file, 512 MiB/project transcript limits. A fact query
matches at most 512 groups and checks at most 512 unique citations, including at most 100 tool citations in one
batch. File citation checks cap each file at 8 MiB and the set at 32 MiB. Search is offline and read-only except
that an explicitly selected D43 observation search may refresh its existing body-free
`work/tool-observations.json` snapshot.

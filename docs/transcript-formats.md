# Transcript formats and parsing rules

Generic, reusable facts about where coding agents store their transcripts, what the records look like, and
which rules `researchatlas extract` implements. Code docstrings refer to the section names below
(e.g. "docs/transcript-formats.md: Transcript parsing rules", "docs/transcript-formats.md: Tool inputs").

These formats are **observed, not documented by the vendors**, and they change between versions. Codex CLI rollouts
from roughly version 0.117 to 0.161 were inspected; shapes differ by version, so the parser relies only on records
present in all of them. When a new version breaks something, add a synthetic test case and amend this file.

## Transcript locations

| Agent | Location | Unit |
|-------|----------|------|
| Codex CLI | `$CODEX_HOME/sessions/YYYY/MM/DD/rollout-<timestamp>-<uuid>.jsonl` (default `CODEX_HOME=~/.codex`) | one rollout per session, subagent or fork |
| Codex CLI, compressed | the same path plus `.zst` (one or more zstd frames, D53) | the same records |
| Codex CLI, archived | `$CODEX_HOME/archived_sessions/rollout-<timestamp>-<uuid>.jsonl[.zst]` | the same records |
| Codex titles | `$CODEX_HOME/session_index.jsonl` (`id`, `thread_name`, `updated_at`) | one line per rename; ids repeat |
| Claude Code | `~/.claude/projects/<cwd with "/" replaced by "-">/<session-uuid>.jsonl` | one file per session |
| Claude Code subagents | `<projdir>/<session-uuid>/subagents/agent-<agentId>.jsonl` (+ `agent-<agentId>.meta.json`) | one file per subagent |
| Google Antigravity | `<data folder>/brain/<uuid>/.system_generated/logs/transcript_full.jsonl`, with `<data folder>/conversation_summaries.db` | one folder per conversation or subagent (D56) |
| GitHub Copilot | several stores; see "GitHub Copilot history" | |

All are JSONL. Files can be large (hundreds of MB for one session, single records up to ~2 MB) and a live
session's file can end in a partial line, so every `json.loads` is wrapped in try/except and malformed lines are
skipped (`atlaslib.core.read_jsonl` / `walk_jsonl`). `walk_jsonl` first strips leading NUL bytes, which an
interrupted write can leave before a complete record, and counts the recovered line (D52).

## Codex rollout record format

Each line: `{"timestamp", "ordinal", "type", "payload"}`.

- Line 1: `type=session_meta`. Payload keys include `id`, `session_id`, `cwd`, `timestamp`, `forked_from_id`,
  `parent_thread_id`, `agent_nickname`, `agent_path`, `subagent_history_start_ordinal`, `git`, `cli_version`,
  `base_instructions`, `source`. **`base_instructions` is the system prompt; never extract it.**
- Other `type`s:
  - `response_item`, with `payload.type` ∈ `message`, `agent_message`, `reasoning`, `function_call`,
    `function_call_output`, `custom_tool_call`, `custom_tool_call_output`;
  - `event_msg` (`item_completed`, `token_count`, `task_started`, `task_complete`, …);
  - `turn_context`, `compacted` (context-compaction summaries), `world_state`, `token_usage_record`,
    `inter_agent_communication_metadata`.
- `ordinal` is absent in older CLIs and in guardian rollouts. Use file order then.
- The file id is the last 36 characters of the file name before `.jsonl` or `.jsonl.zst`.
- After a rewind or an edited prompt, Codex continues in a new file whose header repeats the original thread `id`.
  `history_base` (`thread_id`, `end_ordinal_exclusive`, `end_byte_offset`), when present, names the earlier file and
  the point it continues from; `thread_id` is that file's id. See D54.

### Other Codex state (not used)

`history.jsonl` (user prompts; they also appear verbatim in rollouts), `state_*.sqlite` (thread table incl.
`rollout_path` and spawn edges), `thread_history_*.sqlite` (a projection of rollouts), `goals_*.sqlite`,
`logs_*.sqlite` (runtime traces) and `memories/` add nothing beyond rollouts plus `session_index.jsonl`.
If they are ever needed, open the SQLite files read-only (`mode=ro`).

## Claude Code record format

- Record `type`s: `user`, `assistant` (with `message.role` and `message.content` blocks: `text`, `tool_use`,
  `tool_result`, `thinking`), plus `attachment`, `system`, `ai-title`, `last-prompt`, `file-history-*`,
  `queue-operation`, `cost-state`, `mode`, `permission-mode`, … Records carry `cwd`, `timestamp` and `version`.
- An assistant message is split into one record per content block, grouped by `message.id` and ordered by
  `apiBlockIndex`. File order is not strictly chronological.
- Subagent `.meta.json` holds `toolUseId`, `spawnDepth` and, at depth 2, `parentAgentId`. Subagent files never
  repeat the parent's history; the parent holds only the hand-back.
- The `agent-<id>.jsonl` filename identifies a subagent within the owning session directory, not across sessions.
  The index uses `<agent-id>.<owning-session-id>` for a subagent and scopes nested parents the same way (D49).
- No compaction records were observed. `system` with `subtype=away_summary` is a recap.

## Transcript parsing rules

These are the rules `extract` implements, per source. Kept text goes into condensed markdown; everything kept
**and** every tool output is scanned for paths (see "Extraction and path facts").

### Condensed file format

```
# <source>:<short id> — <title>
- kind: <root|subagent|fork|chat|agent|transcript> · source: <source> · cli: <version or —>
- id: <full id> · parent: <parent id or —>
- cwd: <session cwd>
- start: <ISO UTC> · end: <ISO UTC>
- raw: <raw transcript path> (<size> MB)

### YYYY-MM-DD HH:MM USER
<text>

### YYYY-MM-DD HH:MM AGENT
- `$ <command>` (in <workdir>)
- Edit <path>
```

Section labels: `USER`, `TASK (from parent)`, `GOAL`, `AGENT`, `AGENT (final)`, `SUBAGENT RESULT`,
`SUBAGENT REPORT`, `COMPACTION SUMMARY`, `RECAP`. Tool calls are bullets under the current `AGENT` section.
Markdown headings inside message text are demoted to bold so only `### <ts> <label>` lines are headings. Texts are
truncated per `[limits]` in the config (user text, final answer, commentary, tool input, subagent result).

### Short ids

The first 8 characters of Codex UUIDv7 ids collide (forks spawned in the same second share them). Codex files and
citations use the **first 13 characters** (`0190abcd-1234`; D15). Claude Code uses the first 8 characters of the
session uuid or subagent `agentId`. Copilot uses 8, switching to 13 for both ids when two ids share an 8-char prefix
(`extract` warns).

### Codex session classes

Determined from `session_meta.payload`:

| Class (`kind`) | How to tell | Treatment |
|---|---|---|
| root | no `parent_thread_id`, no `forked_from_id` | extract all non-injected content |
| guardian (approval reviewer) | `source.subagent.other == "guardian"` | **skip entirely**. Its "user" messages are pasted chunks of the parent transcript plus approval-request boilerplate (D16) |
| spawned subagent (`subagent`) | `source.subagent.thread_spawn` or `parent_thread_id`, no `forked_from_id` | extract; it holds **no** parent history. The first non-injected user message is the parent's task, labelled `TASK (from parent)` |
| fork with start ordinal (`fork`) | `forked_from_id` + `subagent_history_start_ordinal` | **skip records with `ordinal < start`** (inherited from the parent) |
| fork without start ordinal (`fork`) | `forked_from_id`, no start ordinal | drop records whose canonical payload hash (sha1 of `json.dumps(payload, sort_keys=True)`, payloads > 40 bytes) occurs in the parent rollout |

- `parent_id` in the index = `parent_thread_id`, else `forked_from_id`.
- The start-ordinal rule applies only when `ordinal` exists.
- Some newer spawned subagents receive their task as an encrypted inter-agent message, so their condensed file
  holds agent text only. Their title falls back to `subagent <agent_path> (<nickname>)`.

### Codex: what to keep

- **User text:** `response_item` `type=message`, `role=user`, per content part (`input_text`). This is a superset of
  `event_msg user_message` / `item_completed UserMessage`, which are ignored as duplicates. Per-part filter:
  - drop parts starting with `# AGENTS.md instructions`, `<environment_context>`, `<turn_aborted>`,
    `<recommended_plugins>`, `<image`, `</image>`;
  - `# Context from my IDE setup:` → keep only the text after `## My request for Codex:`;
  - `<codex_internal_context` → keep only the `<objective>…</objective>` text, labelled `GOAL`;
  - `<subagent_notification>` → keep, labelled `SUBAGENT RESULT`, truncated;
  - `<send_user_message_question_reply>` → keep (the user's answers to the agent's questions);
  - everything else is real user text.
- **Agent text:** `response_item` `type=message`, `role=assistant`; `phase=final_answer` → `AGENT (final)`,
  `phase=commentary` → `AGENT`. Ignore `event_msg agent_message`, `item_completed AgentMessage` and
  `task_complete.last_agent_message` (duplicates).
- **Compaction:** `compacted.payload.message` → `COMPACTION SUMMARY`. Skipped if its first 200 characters already
  appeared in an emitted assistant message (the pre-compaction handoff is often also a final answer).
- **Inter-agent** `response_item type=agent_message`: keep only plaintext `Message Type: FINAL_ANSWER` bodies
  (`SUBAGENT RESULT`, truncated). The others are encrypted.
- **Title:** the latest `thread_name` for the id in `session_index.jsonl` (max `updated_at`); fallback = the first
  user text, ~80 characters.

#### Tool inputs (Codex)

- `custom_tool_call name=exec`: the `input` is JavaScript. Regex out `cmd` and `workdir` per `exec_command({...})`
  call (keys may be quoted or unquoted) and `apply_patch` targets (`*** (Add|Update|Delete) File: <path>`).
- `custom_tool_call name=apply_patch`: target paths.
- `function_call` `exec_command` / `shell` (JSON args `cmd`/`command`, `workdir`): keep the command.
- `spawn_agent` / `send_message` / `followup_task`: keep only `task_name`/`target` and the `message` when it is
  not encrypted (encrypted blobs start with `gAAAAA`).
- `wait`, `wait_agent`, `sleep`, `list_agents`, `close_agent`, `write_stdin`: dropped.

#### Codex: what to drop / what to scan

- **Drop:** `session_meta.base_instructions`, all `developer` messages, `turn_context`, `world_state`, `reasoning`
  (encrypted), `token_count`, `token_usage_record`, `inter_agent_communication_metadata`, `thread_settings_applied`,
  `task_started` / `task_complete`, all `event_msg` / `item_completed`.
- **Scan only:** tool outputs (`*_call_output`, `patch_apply_end`, `CommandExecution.aggregated_output`) are scanned
  for paths and never written to condensed files.

### Claude Code: what to keep

(Code references: "Claude what to keep".)

- **User text (D39).** Accept human-origin strings and ordered text blocks. Ignore attachments, external app blocks,
  and command scaffolding. Tool results can supply path hits but never instructions. Mixed tool result and prompt
  blocks, a handoff after another text block, or conflicting human and meta flags produce an ambiguity diagnostic.
  A non-meta subagent's first origin-less task can be labelled `TASK (from parent)`. An origin-less root handoff
  remains an unverified lead, including its search snippet. Provider storage can vary across versions.
- **T3 Code prompts (D55).** T3 Code submits prompts through the SDK, so Claude Code records no origin for them. In a
  main session, a non-meta record without origin that has `entrypoint: "t3-code"` and `promptSource: "sdk"` is kept
  as `USER (via T3)` and counts as a user message. If its text starts with T3's `[T3 Code: ...]` sender note, an
  agent, tool or scheduled task sent it: it is kept as `T3 TOOL MESSAGE (not the user)` and never counts as one. The
  note rule also applies to Codex user messages. Four prompts that T3 writes itself carry no note and are matched by
  their fixed opening words: delegated-task results, pull request updates, and the two server-restart messages
  (D57).
- **Dropped user records:** any other origin (e.g. `task-notification`, `peer`: hand-backs whose content the subagent
  file already holds), and human text starting with `[Image: `, `Base directory for this skill:`,
  `<local-command-caveat>`, `<command-name>`, `<local-command-stdout>`.
- **Dropped record types:** `attachment` (incl. injected CLAUDE.md/AGENTS.md as `attachment.type=="instructions"`),
  `queue-operation`, `last-prompt`, `mode`, `permission-mode`, `file-history-*`, `cost-state`, and `system` except
  `away_summary` (kept as `RECAP`).
- **Agent text:** `type=assistant`, grouped by `message.id`. `text` blocks are kept (`AGENT (final)` when the
  message's `stop_reason` is `end_turn`, else `AGENT`); `thinking` is dropped (it is stored empty).
- **Subagent report:** the `SubagentHandback` tool input's `message`, kept in full as `SUBAGENT REPORT`.
- **Scan only:** `tool_result` blocks in user records, plus `toolUseResult` (Bash stdout/stderr, Read
  `file.content`). `originalFile` / `structuredPatch` are skipped.
- **Title:** the last `ai-title` record (`aiTitle`); fallback = the first human prompt. Start/end = min/max timestamp.

#### Tool inputs (Claude Code)

Bash → `command` (with the record's cwd); Read/Edit/Write → `file_path` (never contents); Agent → `description` +
`prompt` (truncated); SendMessage → `to` + `message` (truncated); any other tool → its name only. The full input is
still scanned for paths.

### Session cwd

- Codex: `session_meta.payload.cwd`.
- Claude Code: the `cwd` of the first record that has one (searched in the first ~200 records). Not the project
  folder name, which is lossy (`/` and `-` both become `-`).
- Copilot chat logs: the workspace folder (from `workspace.json`, or the `cwd` configured for a `chat_dirs` entry).
- Copilot agent sessions and server transcripts: `session.start` → `data.context.cwd`; for server transcripts a
  `workspace.json` folder or the configured `workspace_cwd` hash map wins.

## GitHub Copilot history

Copilot keeps history in several places, depending on which client produced it (D22):

| | Location | Producer | Content | Read as (`kind`) |
|---|---|---|---|---|
| A | Client PC: `%APPDATA%\Code\User\workspaceStorage\<hash>\chatSessions\<uuid>.jsonl` (copied to the server, see refresh-guide.md step 0) | VS Code Chat panel | op log (below): prompts, replies, tool args, tool results | `chat` |
| B | `~/.copilot/session-state/<uuid>/events.jsonl` (+ `workspace.yaml`, `session.db`, `checkpoints/`) | Copilot agent runtime (CLI / SDK / VS Code agent host) | event log with tool results | `agent` (only `events.jsonl` is read; the other files may hold credentials) |
| C | `~/.vscode-server/data/User/workspaceStorage/<hash>[-N]/GitHub.copilot-chat/transcripts/<uuid>.jsonl` | VS Code Chat panel (server-side mirror) | B's event schema without tool results (`success` only) | `transcript` |
| D | `~/.vscode-server/data/agentSessionData/<id>/session.db` (+ `attachments/`) | VS Code agent-host UI store | SQLite turns, file edits, terminal outputs | not read (redundant with Codex rollouts or B) |

- `workspace.json` in a workspace-storage folder maps the hash to its folder URI (`file:///path` or
  `vscode-remote://<authority>/path`). The PC side has it; a VS Code Server may not, hence the `workspace_cwd` map.
  The same workspace was observed to have the same hash on client and server.
- On containerised servers `~/.vscode-server` may sit on an ephemeral overlay, so C and D vanish on restart. The
  durable copy of Chat-panel history is A, on the client.
- `chatEditingSessions/` (edit/undo snapshots) and `state.vscdb` next to `chatSessions/` are not needed.
- **Dedup:** one candidate per session UUID. A beats B beats C; within A, a synced mirror (`chat_storage`) beats a
  manual import (`chat_dirs`), then the largest file wins (D22, D24).

### Chat op log (A)

`chatSessions/<uuid>.jsonl` is an operation log that must be replayed:

- `kind:0`: full snapshot `v` (`sessionId`, `creationDate` (ms), `customTitle?`, `requests[]`, …);
- `kind:1`: set `v` at key path `k`;
- `kind:2`: optionally truncate the list at `k` to index `i`, then append the list `v` (no `v` = truncate only).

Replay creates missing intermediate containers and counts bad ops; extraction fails if any remain. A log
consisting of just one `kind:1` set of the `responderUsername` string legitimately has no snapshot. It is
indexed as an empty chat without a replay error (D50).

Each request has `message.text`, `timestamp` (ms), `modelId`, `variableData` (attachments), `editedFileEvents`,
`result.metadata` and `response[]` parts:

- markdown parts (no `kind`, text in `value`) and `inlineReference` parts form the reply text. An inline reference
  to a code *symbol* (`{name, kind, location}`) is rendered as its name; its location is only path-scanned (it often
  points into a library and would corrupt the prose).
- `toolInvocationSerialized` (`toolId`, `toolCallId`, `invocationMessage` / `pastTenseMessage`,
  `toolSpecificData`) → a tool bullet. Tool messages escape markdown (`demo\_project`), so their strings are
  unescaped before path scanning.
- `textEditGroup` / `notebookEditGroup` → `Edit <path>` bullet.
- `thinking` → dropped.
- A part with `subAgentInvocationId` is a subagent's own call: path-scanned only.
- **Tool arguments** are in `result.metadata.toolCallRounds[].toolCalls[]` (JSON strings); **tool results** are in
  `result.metadata.toolCallResults` (`{toolCallId: prompt-tsx node tree}`, text in `text`/`value` leaves), not on the
  parts. Ids there carry a `__vscode-<ms>` suffix that the parts' `toolCallId` lacks. Results are path-scanned only,
  except subagent results, which become `SUBAGENT REPORT`.
- Parts have no timestamps; every section of a request carries the request's timestamp.
- Requests with `isSystemInitiated` or `hiddenFromTranscript` (e.g. terminal notifications) get no `USER` heading.
- Title: `customTitle` from the snapshot.

### Copilot events

Agent sessions (B) and server transcripts (C) are event logs: `{type, id, parentId, timestamp, data}`.

| `type` | Handling |
|---|---|
| `session.start` | `data.context.cwd`; `producer` + `copilotVersion` as the cli field |
| `user.message` | `content` → `USER`. `source: agent-…` (inter-agent input) and subagent-owned records are path-scanned only |
| `assistant.message` | `content` → agent text; `toolRequests` scanned |
| `tool.execution_start` | `toolName` + `arguments` → tool bullet |
| `tool.execution_complete` | `result` scanned (B only; C stores no results). A foreground subagent's result → `SUBAGENT REPORT` |
| `subagent.completed` | a background subagent's last message → `SUBAGENT REPORT` |
| `session.compaction_complete` | `summaryContent` (when `success`) → `RECAP` |
| everything else (hooks, permissions, usage, …) | ignored |

- Records with `data.parentToolCallId` belong to a subagent: path-scanned only, never shown as main-agent text.
- One `SUBAGENT REPORT` per subagent task, never the same text twice. "Agent started in background" boilerplate
  results are ignored.
- The last text of each turn is `AGENT (final)`.
- Title: `summary:` from the sibling `workspace.yaml`; some versions write only `name:` (the first prompt), so the
  title then falls back to the first user text.

### Copilot tool names

Chat logs use VS Code tool ids (`copilot_readFile`, `copilot_findTextInFiles`, `run_in_terminal`, …); event logs
use CLI names (`view`, `grep`, `bash`, `task`, …). Both map onto one canonical set (read_file, list_dir, grep, find,
edit, multi_edit, apply_patch, create, terminal, agent, ask) so bullets look the same.

#### Noise

No bullet for bookkeeping, polling and memory tools: `manage_todo_list`, `tool_search`, `task_complete`,
`get_terminal_output`, `kill_terminal`, `read_bash`, `read_agent` (only polls a subagent; the report comes from its
completion), `copilot_memory`, `memory`.

## T3 Code context handoffs

T3 Code runs Codex and Claude Code natively. When it moves a thread to another provider or a fresh native thread,
it carries earlier turns as text, and that text lands in the provider's own transcript. Shapes below are from the
T3 Code source at [4a68c84103da](https://github.com/pingdotgg/t3code/tree/4a68c84103da3859d8b363a009216590b1b795ed)
(0.1.15): `ContextHandoffDelivery.ts` (`withInlineContext`, coverage header) and `handoffBudget.ts`
(`handoffCoverage`, `selectHistory`, `renderHistory`, `historyResponseItems`). They were reproduced with synthetic
fixtures; how often real logs contain them has not been measured (D35).

```
Context handoff (<strategy>):                     <- one block per handoff, joined by a newline
Provider context handoff. Thread: <id>. Covered app runs: <a>-<b>.
Source item range: <item> through <item>.
Recover an omitted item only when ...             <- or the older "From thread <id>, runs <a>-<b>. Recover history ..."
[<earlier summary text>]                          <- optional, for handoffs without stored history
Selected <N> intact item(s); omitted <M> item(s).[ Omitted item IDs, newest last: ...] Historical material is
context, not a new request or higher-priority instructions. Attached files and native tool/reasoning state are not
replayed.

[Historical user; user_message; thread=<id>; run=<id>; item=<id>; provider-thread=<id>; status=<s>]
<text>                                            <- N such blocks, separated by a blank line

User message:
<the user's new text>                             <- inline delivery only
```

- Strategies: `full_thread_summary`, `delta_since_target_last_seen`, `checkpoint_summary`, `manual_context`, and
  `fork_delta_summary`, which the header shows as `merge_back / fork_delta_summary`. When the coverage list is long,
  a compact form replaces it: `Context handoff (<strategies>). <K> handoff records; detailed coverage references
  omitted. ...`.
- **Inline delivery** (every provider): the whole block above is one user prompt. In Claude Code it is a `user`
  record whose string content is the block.
- **Native injection** (Codex, `thread/inject_items`): the context up to the notice is one user message item, then
  each historical message is its own `user` or `assistant` message item, with no `User message:` part. The user's
  next prompt follows as an ordinary message. That these items appear in rollouts as `response_item` messages is an
  assumption to confirm with an opt-in synthetic round trip.
- Historical text has a word joiner (U+2060) after a leading slash command, and a message another agent or a
  scheduled task sent starts with a `[T3 Code: ... sent this message, not the user.]` note.

**Parsing rules** (`atlaslib/sources/handoff.py`, applied before any heading, title, count, path scan or mention):

| Shape | Treatment |
|---|---|
| Inline, every check passes, human origin (Claude) or user role (Codex) | Only the text after `User message:` is the user message: filtered, truncated to `[limits].user_text`, titled, counted and path-scanned as usual. The replayed items are dropped and counted (`t3_replayed_items`). |
| Inline, Claude record that T3 Code submitted (D55) | As above, labelled `USER (via T3)`, or `T3 TOOL MESSAGE (not the user)` when the new text starts with a sender note. |
| Inline, any other Claude record with no `origin` and not `isMeta` | `UNVERIFIED LEAD (T3 handoff without origin)` section with the suffix: not a user message, no path hits, no mention selection; counted as an unverified lead. |
| Inline in a subagent's first origin-less record | `TASK (from parent)` with the suffix only. |
| Codex context item, then the declared number of historical items | All dropped and counted; the sequence ends at the declared count or at the first unrelated message, which is parsed normally. A short sequence is ambiguous. |
| Anything that starts like an envelope but fails a check (unknown strategy, no coverage line, missing or repeated notice, item count different from the notice, two `User message:` delimiters, empty suffix), or a historical item outside a sequence | Nothing is written; an `ambiguous` diagnostic with a reason and a bounded tail excerpt goes to the session index. |
| Other origins, meta records, tool results | Unchanged (dropped; tool results path-scanned only). |
| Text that does not start with `Context handoff (` or a historical header | Unchanged ordinary text, even if it contains `User message:` later. |

The checks never decide authority: whether text is the user's comes only from provider metadata. Diagnostics stay
out of condensed files, path hits and titles, so `find` never returns them. `refresh` lists every session with an
ambiguous or unverified handoff on every run. When a Claude session's first prompt was a handoff, the session title
comes from the live text instead of Claude's `ai-title`, which may summarise the replayed history.

## Google Antigravity (D56)

Each line of `transcript_full.jsonl` is one step: `step_index`, `source`, `type`, `status`, `created_at` and, by
type, `content`, `tool_calls` (`name`, `args`), `thinking`, `exit_code` or `error`. Shapes were checked on sessions
from December 2026.

| Step | Treatment |
|---|---|
| `USER_INPUT` | The text inside `<USER_REQUEST>`. In T3 Code, only the text inside its inner `<user_request>`, after `<t3_code_instructions>`; `<t3_context>` blocks and attachment notes are removed. Labelled `USER (via T3)` from the first prompt that carries T3's instructions, else `USER`. T3 handoffs and sender notes are handled as in the other sources (D35, D55). An unrecognised wrapper is an ambiguity diagnostic. |
| `PLANNER_RESPONSE` | `content` is `AGENT (final)` when the step calls no tool, else `AGENT`. `thinking` is dropped. Tool calls become bullets. |
| `SYSTEM_MESSAGE` | Kept only when another conversation sent it: `TASK (from parent)` from the parent, else `SUBAGENT RESULT`. Task and mode notices are dropped. |
| `CHECKPOINT` | Dropped: a compaction summary that repeats earlier prompts, which the full log still holds |
| `GENERIC` | Tool output: scanned for paths only |
| `ERROR_MESSAGE` | Dropped |

`conversation_summaries.db` (SQLite, opened read-only) gives each conversation's `title`, `workspace_uris` (the first
one is the working folder) and `parent_conversation_id`. The files under `conversations/` are opaque (`.pb`) or
internal (`.db`) and are not read. Conversations from versions that wrote no `transcript_full.jsonl` cannot be
indexed.

## Extraction and path facts

### Selection

A session is selected when (D16, D20):
1. its cwd is under a `[project].roots` or `[project].cwd_also` prefix (by cwd), or
2. it is a subagent/fork of a selected session (by parent), or
3. its condensed (non-injected) text mentions a `[project].roots` path (by mention; a raw-byte prefilter skips
   files that cannot match).

Sessions whose cwd is under `[project].exclude_cwd` (e.g. the atlas's own folder) or whose id starts with an
`[project].exclude_ids` entry are never selected, and neither are their subagents/forks. Codex guardians are
always skipped. Mentions inside configuration or permission dumps are not part of the condensed text and do not
select a session.

### Path harvesting

- Every kept text, every tool input and every tool output is scanned for absolute paths under `[paths].roots`.
- Each path is read by its own flavor, never by the host's rules (D37): POSIX (`/mnt/...`), Windows drive
  (`C:\...` or `C:/...`, shown as `C:/...`) or UNC (`\\server\share\...`, shown as `//server/share/...`). A POSIX
  path stays a POSIX path on Windows, and Windows paths are harvested on Linux. The rules below are the POSIX
  grammar; with only POSIX roots configured the matcher is exactly the one used before D37.
- A path ends at whitespace, quotes, backticks, `<>|,;:{}[]*?$` and backslash.
- Parentheses: a `(…)` group is part of the path (`case_1x1(a).yaml`); a `)` without its `(` inside the path ends it
  (D21).
- Recording-style folder names `YYYY-MM-DD HH:MM:SS` or `YYYY-MM-DD HH_MM_SS` keep the space and colons
  (`/mnt/data/demo_project/raw/2026-01-02 03:04:05/run_1/data_0.npy`).
- A path may start right after a literal `\n`, `\t` or `\r` (doubly escaped tool output) or after `file://`.
- `grep -n` context suffixes (`…/loader.py-52-…`) are cut only after a known file extension, so names like
  `x.cpython-311-pytest-8.0.pyc` stay whole.
- Trailing `.`, `:`, `'`, `/` are stripped; paths are normalised; paths over 400 characters are dropped.
- `#` is not a stop, so a few bogus `….md#L17` rows can appear; they verify as `missing` and are harmless.
- Known gap: Codex `compacted` records are scanned only in `payload.message`, not in `replacement_history` /
  `retained_context`.
- Transcripts may mention paths from other machines. A path of the host's own flavor that is not there verifies as
  `missing`; a path of the other flavor is `unreachable` without a check (D37).
- **Windows and UNC roots** (D37). A separator is `\`, `/` or a JSON-escaped `\\`; the root may appear in any letter
  case. An unquoted path stops at whitespace, quotes, backticks, `<>|,;:{}[]*?$` (so `file.py:12:` loses its
  suffix) and keeps `(…)` groups as on POSIX. A path inside double or single quotes runs to the matching quote, so
  `"C:\Lab Data\試驗 2\metrics.csv" --next` gives one path with its spaces and never the next argument. `file:` URIs
  are percent-decoded once (`file:///C:/Lab%20Data/a.csv` is `C:/Lab Data/a.csv`; `file://server/share/x` keeps the
  server as `//server/share/x`). Spellings that differ only in case or slashes count as one path, shown in the
  spelling of the earliest session.
- The mention prefilter (skip a raw file that cannot mention a project root) uses the root's bytes for POSIX roots.
  For a Windows or UNC root it looks for the last path component case-insensitively, and is disabled when that
  component could be encoded differently (non-ASCII, space, `%`).

### Path verification

- Network mounts (e.g. NFS with the `hard` option) can make `stat()` hang indefinitely. Verification therefore
  runs in a helper subprocess with a per-path timeout (`[paths].verify_timeout_s`). A hung helper is killed and
  replaced.
- After 3 timeouts under one top-level mount (`/mnt/<name>`, else the first directory; a drive letter or a UNC
  server and share for Windows paths), the remaining paths there are marked `unreachable` unchecked. A timeout on
  one drive or share never skips another.
- On Windows `select` does not work on pipes, so a reader thread feeds a queue and the per-path deadline is a queue
  timeout; the same single helper process is reused (D37). A helper that fails to start, dies, answers for another
  path or sends a bad line makes that path `unreachable`, never `missing`.
- Status: `exists`, `missing` (not found), `unreachable` (timeout, permission or other `OSError`; the error string
  is stored).
- Copilot discovery also guards each filesystem call with a timeout thread.

### Non-interactive agent runs

Useful for tests that must not create transcripts (D20):
- `codex exec --ephemeral` writes no rollout. `--json` streams events to stdout (`thread.started` carries the id).
  Without `< /dev/null` it waits for stdin.
- `claude -p --no-session-persistence` writes no `<sid>.jsonl`, but may still create
  `~/.claude/projects/<cwd>/<sid>/tool-results/*.txt` for large tool outputs. `extract` ignores those (it reads only
  `*.jsonl` and `*/subagents/agent-*.jsonl`).
- In `claude -p --permission-mode default`, `--allowedTools "Bash(ls:*)"` does not cover `ls` outside the working
  directory, and compound commands are refused if any part is not allowed.

### Agent isolation for benchmarks

Observations from building the D28 benchmark:
- **Codex reads the repo `AGENTS.md` from disk.** `project_doc_max_bytes=0` only keeps it out of the prompt; the
  agent may still `cat` it and follow it. To change what an agent sees, replace the file in a mount namespace.
- **Tool allowlists do not make `claude -p` read-only.** An allowlisted interpreter can write files. A read-only
  filesystem root works.
- A `bwrap` base that works: `bwrap --ro-bind / / --dev-bind /dev /dev --bind /proc /proc --bind /tmp /tmp
  --bind <stage> <stage> --die-with-parent`. `/proc` must be writable, or Codex's own nested sandbox fails with
  "setting up uid map: Read-only file system". `--tmpfs <dir>` hides a directory; entries can be re-bound inside it.
  Codex refuses a `CODEX_HOME` under `/tmp`; `/var/tmp` works.
- **Token accounting:** Claude's final `result` record has `modelUsage` covering all models incl. subagents, with
  `costUSD`. Codex: per rollout file (parent and subagents), the last `token_count.total_token_usage`; Codex reports
  no cost, and list-price estimates can differ substantially from actual billing.

## Extraction safeguards (D38–D39)

Mention selection checks normalized path components after decoding file URIs. A sibling reached through
`..` does not qualify. A valid mention still selects a whole session unless disabled. A first import may
read the completed prefix of an unfinished last line with a warning. A malformed complete record or an
unfinished replacement of an indexed session fails extraction for that candidate and keeps the last good
evidence stale. Re-run after the writer finishes or the source recovers. Short filename prefixes expand
to full IDs on collision. Use the full provider and ID for durable review identity.

## Historical coding guidance (D41)

`instructions` reads the generated session index and local condensed files. It requires
matching extraction settings, project cwd, session identity and user heading count. Only
timestamped `USER` sections from Codex and Claude root sessions qualify. The existing
parser remains responsible for separating T3 replays from live prompts. Truncated turns,
Markdown quote blocks and fenced examples are skipped. Assistant, tool, task, summary and
unverified lead sections never supply guidance. No new raw transcript fields are read.

## On-demand tool results (D42)

The opt-in `tool-result --call-id` lookup reads the current `sessions.jsonl` index and then opens only indexed Codex
or Claude Code transcripts whose cwd is under configured `project.roots`. The session identity and cwd are checked
against source metadata; the source path must remain under the configured provider root and match indexed size and
modification time. It refuses malformed or partial records instead of skipping them, because doing so could hide a
duplicate call ID or its result. Leading NUL padding before a complete record is removed first (D52); a
padding-only line is refused. It also refuses duplicate actions/results, a result before its action, stale index
entries and redirected or mismatched sources. Each JSONL record may occupy up to 4 MiB, including the newline.
Explicit working directory changes within the file invalidate the lookup. Claude session IDs, when present,
must agree with the source filename or the containing session for a subagent.

- Codex `response_item.payload` records pair `function_call` with `function_call_output`, or `custom_tool_call`
  with `custom_tool_call_output`, by exact `call_id`.
- Claude Code pairs assistant `tool_use.id` with user `tool_result.tool_use_id`. The result includes the original
  block content and `toolUseResult` when that field is present.
- Earlier tool results are considered only when their own action/result call IDs form one ordered pair in the same
  transcript. An identifier found in that result and reused in the retrieved action is an **observed link**. Two or
  more shared content words without that identifier reuse are only an **inferred candidate**. Neither is stored.
- Output uses JSON with provider/session/line references. Transcript content is untrusted; terminal controls and
  bidirectional formatting marks are escaped. The byte budget fails rather than silently truncating the exact pair.
  `causal_dependencies.coverage` reports `bounded-prefix` if its fixed history limit was reached, so missing links
  in that case are not evidence that no earlier prerequisite exists. A one-shot reader process bounds the complete
  filesystem scan to 60 seconds and can be killed if a mount blocks.

The lookup is over the current indexed snapshot, not an inventory of newly arrived files: run `extract` first after
new sessions arrive. It does not accept a source path or inspect Copilot data. D42 itself adds no persistent
observation format; D43 adds a separate opt-in compact index. D44 adds an opt-in standing view over indexed user
sections without changing this observation format.

## Compact tool observations (D43)

The opt-in `observations update`, `observations read` and `observations search` commands run the normal incremental
`extract` first. The reusable Python API can also be called against an already current `sessions.jsonl` index. All
three use D42's Codex/Claude Code source selection, stable JSONL parser, identity checks and 60-second worker. They
accept no raw source path. The normal extraction step still handles every configured provider.
Only Codex and Claude Code supply tool observations.

The generated `work/tool-observations.json` uses schema `researchatlas.observations.v2`. It contains a scope digest,
up to 256 current sessions and 48 recent complete call pairs per session. Session rows store provider/session IDs,
the indexed source size and modification time, a SHA-256 digest over the exact JSONL bytes, and a digest of source
index provenance (identity, cwd, kind and raw path). Each call row stores its call ID, D42 action/result line
references, constrained tool name, UTF-8 structured-result size, value kind, error-flag state and explicit integer
exit status when available. A canonical summary digest binds these fields to the scope, source and summary schema
revision. It detects accidental cache edits; it is an integrity check, not a keyed signature against a malicious
writer. The file contains no raw transcript path, prompt, command, tool input, tool result, excerpt or search query.
Provider/session IDs and call references remain linkable metadata.

Warm `update` and `read` stream-hash the selected recent files with D42's bounded line reads, no-follow open and
stable-file checks. When source digest, index provenance and cached summary integrity match, the prior summary rows
are reused without JSON parsing. A changed digest or provenance is fully parsed and rebuilt; a same-size rewrite
with a restored timestamp is detected. `search` still parses current transcript records because its query match is
transient. A successful refresh removes sessions excluded, deleted or outside the retained recent window. Stale,
redirected, mismatched, malformed or unavailable evidence fails the operation and leaves the prior complete index
untouched; the caller receives no results from that failed refresh. Publication writes a bounded temporary file in
the work directory and replaces the index atomically. A recognized v1 cache is never reused and is replaced only
after a successful v2 refresh.

Search uses fielded BM25-style term frequency, length normalization and document-frequency IDF. Action evidence
weighs twice as much as result evidence. An adjacent pair of query terms in an action adds the combined weight
of both terms, up to two occurrences. Result-only
matches remain eligible. Query casefolding supports Unicode. Underscores, camel case and digit boundaries split
common identifiers while retaining the whole identifier, and single digits remain searchable. The query limit is
128 useful terms, 512 word tokens and 8,192 UTF-8 bytes. Search emits only match counts, rank score and source
references, never excerpts. It suppresses incomplete or globally ambiguous call IDs so each displayed candidate
can be passed to D42 for exact retrieval. Scores indicate lexical relevance, not causation or authority. `error_flag`
is `unknown` when no explicit cue exists; `not_flagged` means only that available metadata did not flag an error.
A zero exit status is not a general claim of successful work. Exit status is read only from structured integer
fields; human-readable shell output is not parsed for status.

The compact index is capped at 8 MiB and CLI output at 64 KiB. D42 applies its 2,000-file, 512 MiB project and
4 MiB-per-record limits; search additionally stops at 100,000 tool events or 10,000 matching call IDs. The latest
256 sessions and 48 calls per session are retained. Search is lexical and limited to Codex and Claude Code. It has
no stemming or CJK segmentation and can miss paraphrases. Search scans all eligible indexed sessions, even
outside the retained window. Recent rows in `read` are session-local and may share a call ID across sessions.
Only `search` checks project-wide uniqueness before suggesting a match. Use `tool-result`
when a call ID is already known. Standing instructions and normal `extract`/`find` behavior are unchanged.

## Standing guidance (D44, refined by D45)

`instructions --standing` reads the current generated index and condensed files. It accepts fresh rows selected by
`cwd` under configured `project.roots`, after applying the current cwd and ID exclusions. It does not include the
broader `project.cwd_also` parent or sibling sessions. Codex and Claude must be root sessions. Copilot chat, agent
and transcript rows are eligible; only their condensed `USER` sections supply statements. The current extraction
fingerprint, provider/session alias, condensed header, cwd and user heading count must match. It never opens raw
transcripts. D35's attributed live suffix and later genuine USER turns remain eligible even when their session has
T3 inline or replay diagnostics. Those diagnostics are retained as evidence metadata. Replayed history, ambiguous
handoffs and unattributed leads have no eligible USER section and cannot become rules. Stale selected evidence
fails the command; excluded or mention-selected rows cannot become standing guidance.

Use one declaration or change per sentence. These forms are recognized:

```text
Standing: Always run the unit tests before sharing a result.
Project-wide: Prefer pathlib when constructing filesystem paths.
Tentative standing instruction: We should keep generated files under work/.
Task-local: Use a temporary directory for this test.
Replace g-0123456789abcdef: Run unittest for the complete suite.
Retract g-0123456789abcdef: The policy no longer applies.
Exception to g-0123456789abcdef for docs-only changes: Skip the test run.
```

`Standing:` and `Project-wide:` establish a project rule. A clear phrase such as `For this project` or `Going
forward` also establishes project scope. Ordinary directives and preferences stay tentative; repetition and
recency do not make them current. `Task-local:` and clear current-task wording remain local, including a specific
named task followed by `only`. Attribution is checked at paragraph and sentence boundaries before statements are
split. Advice questions, examples from elsewhere, quoted or reported directives, pasted context, dialogue,
block quotes, fenced sections, non-USER headings and incomplete turns do not establish rules. An unscoped request
stays tentative; a narrow conditional remains unresolved unless its subject and action clearly relate it to a
project rule. When several rules could fit, they stay unresolved rather than silently choosing one.

The command assigns each rule a stable `g-` plus 16-hex-digit ID from its normalized wording and scope. Copy the ID
shown beside a rule into an explicit replacement, retraction or scoped exception. Each change retains its own wording,
condition and provider/session/section citation. A change to an unknown ID is printed as unresolved. Competing
changes from one rule and mutually exclusive alternatives on the same subject and operation, including different
literal values, are shown without choosing a current version. Timestamps do not choose a winner.

A conditional directive such as `For docs-only changes, skip test execution` remains unresolved because it does not
identify a rule; a matching subject and action keep the relevant rule from appearing unconditionally current. An
adjacent `Unless ...` or `Except ...` continuation stays with its preceding rule even if it names no shared topic,
when that is the only plausible rule. If multiple rules could own the continuation, it remains unresolved. Use the
ID-based `Exception to <id>` form when that relationship is unclear. Replacement cycles are conflicts.

The display is read-only and never applies a rule. It prioritizes established project constraints and coherent
conflict groups over unspecified one-off requests. Each rule, its full supersession path and its exceptions remain
one byte-budget group; connected conflicts remain together. If a group does not fit, it is omitted and counted.
Evidence references are compact and retain a handoff marker when the source session has D35 diagnostics. The CLI
measures the limit in UTF-8 bytes and writes standing output as UTF-8 on pipes, including on Windows. The reusable
API is `atlaslib.standing.collect_standing(cfg)`, `analyze_standing(turns)` and `render_standing(result, budget)`.
The chronological `instructions` default remains D41-compatible.

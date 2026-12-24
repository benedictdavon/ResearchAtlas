# Configuration

## The atlas home

Everything ResearchAtlas reads or writes, apart from the transcripts themselves, lives in one folder, the
*atlas home* (D29):

1. `$RESEARCHATLAS_HOME`, if set;
2. else the source checkout, when the CLI runs from one (`python atlas.py`);
3. else `~/.researchatlas`.

`researchatlas init` writes the template [`atlaslib/config.example.toml`](../atlaslib/config.example.toml) to
`<home>/config.toml`. `--config PATH` uses another file; the folder holding the config file is then the home.
Relative `work_dir`, `knowledge_dir`, `review_ledger` and `chat_storage` values resolve against the home, and every
path may start with `~`. A missing file or section stops the CLI with a message (exit 2).

The home is worth keeping in a private git repository: `projects/` holds the curated knowledge and the review
ledger, while `work/` is generated and can be rebuilt with `researchatlas extract`.

## Example

```toml
[sources]
codex_sessions = "~/.codex/sessions"
codex_archived_sessions = "~/.codex/archived_sessions"
codex_session_index = "~/.codex/session_index.jsonl"
claude_projects = "~/.claude/projects"

[sources.copilot]                                   # optional; omit keys you don't use
chat_storage = "work/copilot_import/workspaceStorage"
chat_dirs = [ { path = "~/copilot_export/chatSessions", cwd = "~/research/demo_project" } ]
agent_state = "~/.copilot/session-state"
vscode_storage = "~/.vscode-server/data/User/workspaceStorage"
workspace_cwd = { "<workspace hash>" = "~/research/demo_project" }

[project]
name = "demo_project"
work_dir = "work/demo_project"
knowledge_dir = "projects/demo_project/knowledge"
# review_ledger = "projects/demo_project/reviewed_sessions.jsonl"   # default: next to knowledge/
roots = ["~/research/demo_project"]
cwd_also = ["~/research"]
exclude_cwd = ["~/.researchatlas"]
exclude_ids = []

[paths]
roots = ["/mnt/data", "~/research"]
verify_timeout_s = 5
max_session_ids = 20

[limits]
user_text = 8000
agent_final = 40000
agent_commentary = 2000
tool_input = 400
subagent_result = 3000

[knowledge]
abbreviations = { DP = "~/research/demo_project", RAW = "/mnt/data/demo_project/raw" }
new_path_min_sessions = 1
```

## `[sources]`

Every key is optional; a missing key disables that source. Where each agent stores its transcripts:
[transcript-formats.md](transcript-formats.md#transcript-locations).

| Key | Meaning |
|---|---|
| `codex_sessions` | OpenAI Codex CLI rollouts (`~/.codex/sessions`), plain or compressed (`.jsonl.zst`, D53) |
| `codex_archived_sessions` | Archived Codex rollouts (`~/.codex/archived_sessions`, D53). Add it to configs created before this key existed |
| `codex_session_index` | Codex thread-name index, used for session titles |
| `claude_projects` | Claude Code transcripts (`~/.claude/projects`) |
| `antigravity_data` | Google Antigravity data folders, a list; wildcards allowed (D56). T3 Code's is `~/.t3/userdata/providers/antigravity/*/antigravity-acp`, the CLI's `~/.gemini/antigravity-cli` |

Codex compresses older rollouts. Reading them needs Python 3.14+ or the optional decoder, installed with
`pip install zstandard` (or the package extra `researchatlas[zstd]`). Without it, `extract` and `refresh` warn how
many rollouts were skipped. A session that was indexed before Codex compressed it is kept but marked stale, and the
run exits 1 until a decoder is installed.

### `[sources.copilot]` (D22, D24)

| Key | Meaning |
|---|---|
| `chat_storage` | Mirror written by `import-copilot`. Must be `work/copilot_import/workspaceStorage` (relative to the home) |
| `chat_dirs` | Manually copied VS Code Chat logs: a list of `{ path, cwd }`, where `cwd` is the workspace folder they belong to |
| `agent_state` | Copilot agent sessions (`~/.copilot/session-state`) |
| `vscode_storage` | Chat transcripts kept by a VS Code Server (often lost when its container restarts) |
| `workspace_cwd` | Folder for a workspace hash that has no `workspace.json` |

If the same session appears in several Copilot inputs, one copy is used: the synced mirror, then manual copies, then
agent state, then server transcripts.

## `[project]`

| Key | Meaning |
|---|---|
| `name` | Project name, used in reports |
| `work_dir` | Generated files (condensed sessions, indexes, path data). Safe to delete and rebuild |
| `knowledge_dir` | The curated knowledge base ([knowledge-format.md](knowledge-format.md)) |
| `review_ledger` | Which sessions the knowledge base covers. Default: `reviewed_sessions.jsonl` next to `knowledge_dir` |
| `roots` | Project folders. A session is selected if its working directory is under one, or if its text mentions one |
| `cwd_also` | Extra folders that select a session by working directory only (e.g. the parent of several repos) |
| `exclude_cwd` | Sessions started here are never selected. Include the atlas home, so work on the atlas isn't cited as research (D16). Findings logged from them earlier are not searched either; see [below](#what-excluding-a-session-does) |
| `exclude_ids` | Session ids or id prefixes to skip, with their subagents and forks, e.g. sessions that only tested the atlas (D20). Takes effect at the next search; see [below](#what-excluding-a-session-does) |

Subagents and forks of a selected session are always selected with it.

## `[paths]`

| Key | Meaning |
|---|---|
| `roots` | Absolute paths under these prefixes are harvested from transcripts and verified. List the project folders and the data mounts |
| `verify_timeout_s` | Per-path timeout for the on-disk check. Network mounts can hang; a timeout gives status `unreachable` |
| `max_session_ids` | How many session ids to keep per path in `paths.jsonl` (newest first) |

### Path formats (D37)

`[project]` and `[paths]` roots, `exclude_cwd` and abbreviations may be POSIX paths, Windows drive paths or UNC shares.
Each is compared by its own rules, wherever ResearchAtlas runs:

| Written as | Means | Compared |
|---|---|---|
| `/mnt/data`, `~/research` (POSIX host) | POSIX path | case-sensitive |
| `C:/Users/me/lab`, `'C:\Users\me\lab'`, `"C:\\Users\\me\\lab"` | Windows drive path; shown as `C:/Users/me/lab` | case-insensitive, either slash |
| `//server/share/lab`, `'\\server\share\lab'` | UNC share; shown as `//server/share/lab` | case-insensitive |

- In TOML, prefer forward slashes or single-quoted (literal) strings; in a double-quoted string a backslash is an
  escape (`"C:\Users"` is an error).
- A root never matches a path of another flavor. `C:/lab` and `/mnt/c/lab` are different paths even under WSL;
  there is no automatic drive mapping. List both if transcripts from both sides should count.
- Relative, drive-relative (`C:lab`) and device paths (`\\?\...`) never match. An empty `roots` list matches
  nothing.
- Paths are checked on disk only on a host that can reach them: Windows paths and shares on Windows, POSIX paths
  elsewhere. A path of the other flavor gets status `unreachable` ("cannot be checked from this host"), not
  `missing`.

### What excluding a session does

Excluding hides a session from the commands. **It is not a deletion and not a privacy barrier for agents** (D61).

| Text from an excluded session, its subagents and forks | After the rule is added |
|---|---|
| Session text, findings, paths and tool calls, through `find`, `read`, `retrieve`, `instructions`, `observations`, `tool-result` and `paths` | Not shown |
| Findings files in `projects/<project>/findings/` | **Stay on disk.** Any agent that can open the folder can read them |
| Knowledge pages, `CURRENT_STATE.md`, handovers and facts that cite the session | **Still shown** by `find`, `retrieve`, `state` and `facts query`, and readable on disk |
| Notes that use the session without citing it | **Still shown, and not listed.** Nothing marks where they came from |
| Findings of a session that left the index before `departed.jsonl` existed, or whose record was lost | A rule for its own id works. A folder rule, or a rule for its parent, does not: its folder and parent are unknown |
| Provider transcripts, saved `refresh` reports, Git history, backups | Not touched |

If the session index is missing or damaged while a rule is active, `find` does not search sessions or stored paths, and says
so. Run `refresh` to rebuild it. Findings whose session cannot be judged after that stay held back, with a warning.

When an exclusion withholds something known to the atlas, a `find` without a match says "in what this search covers" and
does not suggest searching the filesystem. The wording does not depend on whether withheld text contains the words. An
excluded session that was never indexed or cited leaves no record, so `find` then prints the usual hint.

To remove the content:

1. Run `refresh`. "Kept text of excluded sessions" lists files and `file:line` places.
2. Delete those findings files, and edit the listed lines. A curated line may rest on other sources too.
3. Look for findings marked `[source no longer indexed]`, and exclude those sessions by id if they belong to the
   excluded work.
4. If the atlas is in Git, the text also remains in its history.

## `[limits]`

Truncation limits, in characters, for the condensed transcripts. Longer text is cut and marked.

| Key | Applies to |
|---|---|
| `user_text` | Each user message |
| `agent_final` | The agent's final answer in a turn |
| `agent_commentary` | Intermediate agent messages |
| `tool_input` | Each tool-call input (commands, arguments) |
| `subagent_result` | Each subagent result |

## `[knowledge]`

| Key | Meaning |
|---|---|
| `abbreviations` | Short prefixes for long paths in the knowledge files, e.g. `DP/experiments/run_01/`. `refresh` expands them before checking cited paths |
| `new_path_min_sessions` | `refresh` reports uncited new paths used in at least this many sessions |

## Restrict session selection

Set `include_mentions = false` under `[project]` to disable selection by text alone. The default is true for
compatibility. For a single isolated project also set `cwd_also = []`, specify only its roots and use a unique
work directory. Parent and fork inheritance still apply. Refresh after changing scope. A transcript mixing several
projects can contain other material even when its working directory qualifies.

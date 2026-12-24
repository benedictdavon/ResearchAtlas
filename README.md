# ResearchAtlas

[![CI](https://github.com/benedictdavon/ResearchAtlas/actions/workflows/ci.yml/badge.svg)](https://github.com/benedictdavon/ResearchAtlas/actions/workflows/ci.yml)
![Python 3.11 | 3.12 | 3.13](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)
![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen)
[![Ruff](https://img.shields.io/badge/code%20style-ruff-261230)](https://github.com/astral-sh/ruff)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**Give your coding agents a memory of your research.** ResearchAtlas mines past OpenAI Codex, Claude Code and
GitHub Copilot sessions, verifies every path they mention against the filesystem, and keeps a small, cited
knowledge base that new agent sessions read before guessing where your data is.

Long-running research leaves its context scattered across hundreds of agent transcripts: which dataset lives where,
which experiment produced which result, why a decision was made. A fresh session knows none of it, so it searches
the disk, guesses paths or asks you. In a benchmark on one real research project (November 2026, 9 questions), a
one-line pointer to the atlas **halved token use, cut wall time by more than half and raised the pass rate** for both
Claude Code and Codex ([results and limits](#does-it-help)).

## Contents

- [Try the demo](#try-the-demo)
- [How it works](#how-it-works)
- [Installation and usage](#installation-and-usage)
- [Does it help?](#does-it-help)
- [Scope](#scope)
- [Documentation](#documentation)
- [Development](#development)

## Try the demo

The demo builds a fictional bird-song project in a temp folder, with four synthetic sessions from all three agents,
and runs the whole workflow. No configuration needed:

```bash
git clone https://github.com/benedictdavon/ResearchAtlas.git && cd ResearchAtlas
python examples/demo/run_demo.py --dir /tmp/atlas-demo
```

A new session asks where the labels are. `find` answers from the curated knowledge first, with verification marks
(`✓`/`✗`) and citations back to the sessions, then from verified paths, then from raw transcripts:

```text
$ researchatlas find labels
== knowledge: 5 matching sections (best first)
  projects/birdsong/knowledge/datasets.md:9  Species labels
      :10  - **Current:** `BS/data/labels/v2/labels.csv` ✓ 2026-03-16, columns `clip,species`. [claude:8d2f4c1a 2026-03-09]
      :11  - **Superseded:** `BS/data/labels/v1/labels.csv` ✗ 2026-03-16, removed after the `site_b` relabel.
  ...
== paths.jsonl: 2 matching paths (existing at the last check first, then most sessions)
  /tmp/atlas-demo/research/birdsong/data/labels/v2/labels.csv  status=exists checked=2026-03-16T09:00:00Z n_sessions=1
  /tmp/atlas-demo/research/birdsong/data/labels/v1/labels.csv  status=missing checked=2026-03-16T09:00:00Z n_sessions=1
== sessions: 2 matching transcripts (leads, not verified; most matches first)
  ...
```

A week later the raw recordings move to an archive share. `refresh` catches the new session, the cited path that
broke, and the new location:

```text
$ researchatlas refresh
New sessions (not reviewed): 1
  codex:019c5f72-0a4d  2026-03-20 16:40  root  sha=f7b165410cde  The repo disk is full. Move the March raw recordings to the archive share.

Cited paths no longer OK (missing or unreachable): 1
  missing  /tmp/atlas-demo/research/birdsong/data/raw/2026-03-field  <- INDEX.md:12, datasets.md:5

New paths not yet in knowledge/ (exists, n_sessions >= 1, not in paths.jsonl before this refresh): 1; showing 1
     1 sess  last 2026-03-20 16:40  /tmp/atlas-demo/archive/birdsong/2026-03-field
```

See [examples/demo](examples/demo/) for the generated knowledge base and a walkthrough.

## How it works

```mermaid
flowchart LR
    T["Agent transcripts<br/>Codex · Claude Code · Copilot"] -->|extract| S["Condensed sessions<br/>+ path hits"]
    S -->|paths| P[("paths.jsonl<br/>verified on disk")]
    S --> L{{"Coding agent<br/>(logging)"}}
    L --> F["findings/*.md<br/>one cited record per session"]
    F --> A{{"Coding agent<br/>(synthesis)"}}
    P --> A
    A --> K["knowledge/*.md<br/>cited, curated"]
    K -->|find| N["New agent sessions"]
    F -->|find| N
    T -.->|"refresh: new sessions,<br/>broken and new paths"| A
```

1. **`extract`** selects the sessions that belong to your project (by working directory, parent session or path
   mention), condenses each to Markdown and harvests the absolute paths it mentions. It is incremental: unchanged
   transcripts are reused.
2. **`paths`** aggregates those paths and checks each one on disk, with per-path timeouts so a hung network mount
   can't stall the run.
3. **Logging and synthesis.** A coding agent first logs each session once in its own file in `findings/`: decisions with
   reasons, results, failures and settings, each with the transcript line it came from (D59). From these and the verified
   paths it writes the short `knowledge/` files (datasets, experiments, decisions), following
   [docs/knowledge-format.md](docs/knowledge-format.md). Every claim must cite its source.
4. **`refresh`** reports what changed since the last review: new or changed sessions, cited paths that broke, and
   frequently used new paths. An agent applies the report, then **`mark-reviewed`** records the covered sessions in
   a review ledger.
5. **`find`** gives agents one search over knowledge sections, logged findings, verified paths and condensed sessions.
   A *finding* is listed when it holds at least one search word, not counting filler words such as "the". Rare words rank
   it higher, and the words it lacks are named (D60). The other three groups still need every word. Matching is by
   spelling, not by meaning: a finding that uses other words is not found.
6. Optional **working memory** for work that moves between agents, models or providers: a coordinator-owned
   `CURRENT_STATE.md` and one handover per task, checked by **`state`** ([docs/working-memory.md](docs/working-memory.md)).

**Sources.** Codex, Claude Code and GitHub Copilot sessions, and Google Antigravity with limits (D56): `extract`, `paths`,
`find`, `read`, `refresh` and reviews cover it, but `retrieve`, `instructions`, `observations` and `tool-result` do not
read it. None of the evaluations below included Antigravity sessions.

The deterministic steps use no LLM, and everything is plain Markdown and JSONL: no database, no service, no
dependencies.

### Design highlights

- **Transcripts are leads, not truth.** "The data is at X" in a past session counts only after a timeout-guarded
  check confirms X exists. A stored check carries its time and describes that moment, not the present, so look again
  before you rely on it.
- **Every claim cites its source**: `[codex:<id13> <date>]`, `[claude:<id8> <date>]`, `[copilot:<id8> <date>]` or
  `[file:<path>]`, so you can trace it back and re-verify it.
- **Review state is explicit.** The ledger stores a content hash per reviewed session, so a session that grows after
  review shows up again, and `mark-reviewed` only accepts sessions listed in the report you worked from.
- **Self-correcting.** `refresh` flags sessions that consulted the atlas and then called something in it wrong or
  stale, so those get reviewed first.
- **Excluding is not deleting, and not a privacy barrier.** After you exclude a session, the commands no longer show its
  messages, findings, paths or tool calls. Knowledge pages, state, handovers and facts that cite it are still shown, and
  `refresh` lists them. Text taken from it without a citation is still shown and cannot be listed. Everything already
  written stays on disk, where an agent can open the files directly
  ([details](docs/configuration.md#what-excluding-a-session-does), D61).
- **Replay is not new evidence.** History that T3 Code carries into a new provider thread is separated from the
  user's new message, so a correction survives and repeated history is not indexed again (D35).
- **Every choice is documented.** 61 numbered [design decisions](docs/design-decisions.md) record the alternatives
  and the reasons, and the code cites them.

## Installation and usage

Requires Python 3.11 or newer; there are no runtime dependencies.

```bash
pip install git+https://github.com/benedictdavon/ResearchAtlas.git
researchatlas init                        # writes ~/.researchatlas/config.toml (or $RESEARCHATLAS_HOME)
$EDITOR ~/.researchatlas/config.toml      # transcript locations, project roots, data mounts
researchatlas extract                     # condense + index matching sessions into work/
researchatlas paths                       # verify harvested paths → work/<project>/paths.jsonl
researchatlas find "dataset" "train"      # search (findings match any word, the rest all words)
researchatlas state                       # optional working memory: current state and task handovers
```

Working from a clone instead? `python atlas.py <command>` runs the same CLI, and the checkout itself is the atlas
home, so `config.toml`, `work/` and `projects/` sit next to the code (all gitignored).

Then have an agent write `projects/<project>/knowledge/` in the atlas home from the condensed sessions and verified
paths, using the [initial-build prompt](docs/prompts/initial-build.md); the format is in
[docs/knowledge-format.md](docs/knowledge-format.md). [Getting started](docs/getting-started.md) walks through the
whole setup. Once the knowledge exists, keep it current:

```bash
researchatlas refresh | tee work/<project>/refresh_$(date +%Y%m%d).txt   # sessions to review, broken cited paths, new paths
# an agent applies the report to knowledge/ (docs/prompts/incremental-update.md), then:
researchatlas mark-reviewed --report work/<project>/refresh_<YYYYMMDD>.txt
```

See the [refresh guide](docs/refresh-guide.md) for the full workflow.

### Point your agents at it

Add a few lines to your global agent instructions (`~/.codex/AGENTS.md`, `~/.claude/CLAUDE.md`) or to the research
repo's `AGENTS.md`:

```markdown
For <project> data locations and research history, read
~/.researchatlas/projects/<project>/knowledge/INDEX.md before guessing paths or asking the user.
Search with: researchatlas find <words>
Start with a few exact words. If that finds nothing useful, search again with related words added: logged findings
match any of the words, the other groups need all of them.
```

### Copilot chats from a Windows PC (optional)

VS Code Chat logs live on the client machine. [tools/copilot_sync.py](tools/copilot_sync.py) (Python 3.9+, stdlib)
previews and uploads only the chat logs of the workspaces under `--root` over SSH. The server side receives them
with `researchatlas import-copilot`. Preview is the default:

```bash
python tools/copilot_sync.py --root /home/user/research/demo_project
python tools/copilot_sync.py --root /home/user/research/demo_project --upload --host user@server --atlas-dir /home/user/.researchatlas
```

## Does it help?

A sandboxed four-arm benchmark ([full report](docs/benchmark.md)) ran Claude Code and
Codex non-interactively on 9 research questions about a real project, plus 2 control questions. The arms were:

- `none`: no atlas
- `atlas`: the pointer line
- `dump`: read the whole knowledge dir
- `hint`: a user-typed folder hint

Ratios are relative to `none`: the geometric mean over questions, with bootstrap 95% CIs.

| agent | arm | tokens × none | cost × none | wall time × none | pass rate | cost per pass |
|---|---|---|---|---|---|---|
| Claude Code | none | – | – | – | 19/26 | $0.50 |
| Claude Code | **atlas** | **0.49** (0.41–0.58) | **0.65** (0.56–0.75) | 0.41 | **26/27** | **$0.24** |
| Claude Code | dump | 1.57 | 2.62 | 0.47 | 17/18 | $0.95 |
| Claude Code | hint | 1.05 | 1.07 | 0.73 | 13/18 | $0.58 |
| Codex | none | – | – | – | 13/15 | $0.45 |
| Codex | **atlas** | **0.42** (0.34–0.53) | **0.59** (0.50–0.68) | 0.43 | **14/15** | **$0.24** |
| Codex | dump | 3.74 | 2.35 | 1.87 | 11/13 | $1.08 |
| Codex | hint | 0.92 | 0.98 | 0.99 | 10/15 | $0.54 |

- The atlas pointer roughly **halved token use** and **cut wall time by more than half**, with the same or better
  answer quality.
- On control questions that don't need the atlas, the pointer cost nothing measurable (0.96× and 1.00× tokens).
- Dumping the whole knowledge base into context gave similar quality at 1.6–3.7× the tokens.
- A folder hint did not substitute for the atlas.

A follow-up with smaller models (Claude Haiku 5.5 and gpt-6-luna, `none` and `atlas` arms only) showed a larger
quality gain: pass rates rose from 17/27 to 26/27 for both agents, at 0.55× and 0.37× the tokens, and cost per
passing answer fell to $0.05 and $0.02.

A second follow-up reran all four models at low reasoning effort. With the atlas, Claude Opus 5.5, gpt-6.1-sol
and Claude Haiku 5.5 still passed 25 or 26 of 27; without it, pass rates fell to between 10/27 and 21/27. Claude
Haiku 5.5 at low effort with the atlas matched Claude Opus 5.5 at high effort (26/27) at an eighth of the cost per
pass. gpt-6-luna needed more effort: 18/27 with the atlas at low, 26/27 at max.

These numbers are from one project with 9 questions, so treat them as indicative. The runs date from November 2026 and
measured the pointer to the knowledge files, before findings files and their search existed. They cost $120.20 in
billed API spend; the [report](docs/benchmark.md) has the questions, isolation, grading, per-question results and
limitations. The questions concern private research data, so this benchmark cannot be rerun from the repository.

### Does the newer findings search help?

Two small tests, December 2026:

- **Reading test** (24 private questions, one run each, the *old* findings search): adding findings files did not make
  answers better. Claude Haiku 5.5 scored 16.5 of 24 with and without them, Claude Sonnet 5.5 21 against 20 (D60).
- **Pilot of the new search** ([report](docs/findings-downstream-evaluation.md)): 11 invented memory tasks in three
  synthetic projects, once per arm, Claude Haiku 5.5. **Exploratory**, not representative of real use.

| | Old search | New search (D60) |
|---|---|---|
| Correct and supported | 8/11 | 10/11 |
| Tokens per task | 1 | 0.78 (0.61–0.98) |

The new search did better on 2 tasks and worse on none, which is **not statistically significant** (p = 0.5). The token
ratio is the geometric mean over tasks. A third arm added search advice to the agent instructions, a proposal that is
still open. It got identical marks on these tasks, which is not proof that it has no effect. Every answer is published, and
`python -m evaluation.findings_downstream.results.verify` scores them again without a model.

## Scope

ResearchAtlas was built for one long-running research project: a single repository of dated experiment folders
on shared data mounts, worked on daily with several coding agents, where the same datasets and decisions come up
across hundreds of sessions. It has been in use there since October 2026, built from 261 sessions. It has not yet
been tried on several projects at once, on knowledge shared across projects, on teams, or on very different
project shapes. [Background and scope](docs/background.md) says what it assumes and what is untested.

## Documentation

| Document | What it covers |
|---|---|
| [Getting started](docs/getting-started.md) | Install, configure, build the first knowledge base, connect your agents |
| [Refresh guide](docs/refresh-guide.md) | Keeping a knowledge base current as new sessions arrive |
| [CLI](docs/cli.md) · [Configuration](docs/configuration.md) · [Knowledge format](docs/knowledge-format.md) | Reference for commands, `config.toml` and the knowledge files |
| [Transcript formats](docs/transcript-formats.md) | How Codex, Claude Code, Copilot and Antigravity store sessions, and how each is parsed |
| [Background and scope](docs/background.md) | Why it exists, what it assumes, what hasn't been tested |
| [Working memory](docs/working-memory.md) | Current state and task handovers for multi-agent and cross-provider work |
| [Architecture](docs/architecture.md) · [Design decisions](docs/design-decisions.md) · [Roadmap](docs/roadmap.md) | Internals, D1–D61 with alternatives and reasons, deferred features |
| [Benchmark](docs/benchmark.md) | The November 2026 benchmark: setup, results, cost, limitations |
| [Findings search pilot](docs/findings-downstream-evaluation.md) | Exploratory pilot of the newer search, with every session |
| [Case study](docs/case-study.md) | How a better search score was tested against what agents decide |
| [Project memory evaluation](docs/project-memory-evaluation.md) | Offline four-arm comparison of the working-memory, current-lookup and ingestion changes |
| [Agent prompts](docs/prompts/) | Building the first knowledge base and applying refresh reports |

## Development

```bash
pip install -e . ruff==0.17.4
python -m unittest discover -s tests      # 650 tests on synthetic transcripts, about 1 to 4 minutes
ruff check . && ruff format --check .
```

CI runs the tests on Ubuntu and macOS with Python 3.11 to 3.13, and on Windows with Python 3.12 (D37). See [CONTRIBUTING.md](CONTRIBUTING.md) for the
guidelines and [CHANGELOG.md](CHANGELOG.md) for release notes.

| Path | What |
|---|---|
| `atlaslib/` | CLI and library: `sources/` (Codex, Claude Code, Copilot and Antigravity parsers, T3 handoffs), `extract`, `paths`, `path_text`, `refresh`, `review`, `find`, `state` |
| `tools/copilot_sync.py` | Client-side Copilot chat uploader |
| `examples/demo/` | End-to-end demo on a fictional project |
| `tests/` | Unit tests and a demo smoke test, synthetic data only |
| `evaluation/` | Evaluation harnesses, protocols and published results; not part of the installed package |
| `docs/` | Guides, references, design, benchmark and agent prompts ([index](docs/README.md)) |

## License

[MIT](LICENSE) © 2026 Benedict Davon M

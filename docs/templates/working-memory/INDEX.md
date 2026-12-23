# <project>: research atlas

<One sentence: what the project is trying to accomplish.> Read this, then [CURRENT_STATE.md](CURRENT_STATE.md),
before guessing paths or asking the user.

| File | What it holds |
|---|---|
| [CURRENT_STATE.md](CURRENT_STATE.md) | Objective, constraints, active tasks, blockers, next safe action |
| [decisions.md](decisions.md) | Current, superseded and rejected decisions, one heading each |
| [experiments.md](experiments.md) | Experiments with status first, results and sources |
| [datasets.md](datasets.md) | Datasets with verified paths and caveats |
| [open_questions.md](open_questions.md) | Questions for the user and unresolved conflicts |

Task handovers are in `handovers/<task-id>.md`; open only the one you are assigned.

**At a glance**
- <main dataset>: `<ABBR>/<path>` ✓ <date>

Abbreviations: `<ABBR>` = <what it stands for> (see `config.toml`).
Search: `researchatlas find <words>` and open the section before applying a decision
(experimental: `researchatlas find --current <words>` lists only labelled current entries).
Start with a few exact words. If that finds nothing useful, search again with related words added: logged findings
match any of the words, the other groups need all of them.
Check working state: `researchatlas state`.

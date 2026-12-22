# birdsong: research atlas

Species classification from field recordings. Read this, then [CURRENT_STATE.md](CURRENT_STATE.md), before
guessing paths or asking the user.

| File | What it holds |
|---|---|
| [CURRENT_STATE.md](CURRENT_STATE.md) | Objective, active tasks, blockers and the next safe action |
| [datasets.md](datasets.md) | Recordings, labels and splits, with verified paths and caveats |
| [experiments.md](experiments.md) | Experiments, results and their current status |
| [decisions.md](decisions.md) | Current, superseded and rejected decisions, one heading each |
| [open_questions.md](open_questions.md) | Questions for the user and unresolved conflicts |

**At a glance**
- Raw recordings (March field campaign): `BS/data/raw/2026-03-field` ✓ 2026-03-16
- Current labels: `BS/data/labels/v2/labels.csv` ✓ 2026-03-16 (v1 is superseded)
- Evaluation split: `BS/data/splits/site_folds.json` ✓ 2026-03-16 (leave one site out)

Abbreviations: `BS` = the birdsong repo, `ARCH` = the archive share (see `config.toml`).
Task handovers: `handovers/<task-id>.md` (open only your own). Search: `researchatlas find <words>`, then open
the section (experimental: `researchatlas find --current <words>`). Working state: `researchatlas state`.
Paths marked ✓ were verified on disk on that date; `refresh` re-checks them.

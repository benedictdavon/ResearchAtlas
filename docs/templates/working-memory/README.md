# Working-memory templates

Copy into `projects/<project>/knowledge/` of a private atlas home and replace every `<…>` placeholder. Rules,
ownership and the merge procedure: [working-memory.md](../../working-memory.md). Format of the durable pages:
[knowledge-format.md](../../knowledge-format.md). Write `unknown` for a value you do not have; never invent one.

| Template | Becomes | Owner |
|---|---|---|
| [INDEX.md](INDEX.md) | `INDEX.md` | coordinator |
| [CURRENT_STATE.md](CURRENT_STATE.md) | `CURRENT_STATE.md` | coordinator |
| [handovers/task-id.md](handovers/task-id.md) | `handovers/<task-id>.md`, one per task | the task owner |
| [decisions.md](decisions.md) | `decisions.md` | coordinator (curator) |
| [experiments.md](experiments.md) | `experiments.md` or `experiments_<track>.md` | coordinator (curator) |
| [architecture.md](architecture.md) | `architecture.md`, only with verified material | coordinator (curator) |
| [failures.md](failures.md) | `failures.md`, only for failures repeated across runs | coordinator (curator) |
| [open_questions.md](open_questions.md) | `open_questions.md` | coordinator; anyone may propose |

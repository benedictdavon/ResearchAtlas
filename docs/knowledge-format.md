# Knowledge format

The knowledge base is a folder of Markdown files, `projects/<project>/knowledge/` in the atlas home. It is the
product: coding agents read it, and `refresh` and `find` parse it. A coding agent writes and updates it, following
the [agent prompts](prompts/); this page is the format those prompts produce. A complete small example is in
[examples/demo/knowledge/](../examples/demo/knowledge/).

## Files

Agents read the short `INDEX.md` first and open topic files only as needed (D10). One large file would cost every
session context and tends to be skipped.

| File | Contents |
|---|---|
| `INDEX.md` | At most ~60 lines: what each file holds, the main datasets at a glance, path abbreviations, how to search (`researchatlas find`, `grep -n`), when to run `refresh` |
| `datasets.md` | One section per logical dataset: name and aliases, type, verified paths with their roles (raw data, references, labels, configs), database tables if any, caveats, sources |
| `experiments.md` | Conventions, where the authoritative logs are, and an index of the track files |
| `experiments_<track>.md` | One `###` entry per experiment that matters: status, purpose, data, method, result, sources (D27) |
| `decisions.md` | Accepted and rejected hypotheses, baselines and rules, dated, with superseded markers |
| `recipes.md` | Short loaders for the main datasets. Each code block was run read-only before it was added and says which interpreter to use (D27) |
| `open_questions.md` | §1 questions for the user, §3 conflicts between sources; other sections as the project needs |
| `CURRENT_STATE.md` | Working memory (optional): objective, constraints, active tasks, blockers, next safe action. One coordinator writes it ([working-memory.md](working-memory.md)) |
| `handovers/<task-id>.md` | Working memory (optional): one page per task, written only by its owner. Outside `find` and cited-path checks |
| `architecture.md` | Optional: verified current structure agents keep needing |
| `failures.md` | Optional: failures seen across several runs and how to avoid them; a one-off failure stays in its experiment entry |

A small project can keep all experiments in `experiments.md`; split into track files when entries for one topic
start to scatter. Templates for every file: [templates/working-memory/](templates/working-memory/).

### Findings (D59)

`projects/<project>/findings/<source>_<id>.md`, beside `knowledge/`, holds everything worth keeping from one session:
decisions with reasons, user requests, results, failures, settings, changes and open questions, one per line with the
transcript line it came from. A session that grew gets a second file, `<source>_<id>_2.md`; the newer file wins.

Agents do not read these files at the start. They read `knowledge/`, and `find` searches the findings when they need
detail. A finding is what a session said, so check it against the files before relying on it. The status behind a path
(`✓existed 2026-03-16T09:15:00Z`) is the result of a check at that time, written by `check-claims` (D61).

## Entries

```markdown
## Species labels
- **Current:** `BS/data/labels/v2/labels.csv` ✓ 2026-03-16, columns `clip,species`. [claude:8d2f4c1a 2026-03-09]
- **Superseded:** `BS/data/labels/v1/labels.csv` ✗ 2026-03-16, removed after the `site_b` relabel.
  [claude:8d2f4c1a 2026-03-09]
```

- **One entry per thing.** Each dataset and each experiment has exactly one section. New evidence updates it.
- **Current status first.** When a result or path is replaced, keep the old one, mark it **superseded** with the
  date and by what, and don't delete it. Agents then see both the answer and why an older one is wrong.
- **Specific and exact.** Copy numbers, dates and paths exactly from the source; don't round or merge.
- **Unsure means open.** Anything unclear, or two sources that disagree, goes to `open_questions.md` instead of
  being guessed.

## Status labels

`find --current` (D34) treats a line as a decision's status only when it starts, after optional indentation and one
list marker, with one of these labels followed by a colon, plain or bold: `Current:`, `**Current:**`,
`**Current**:` (any case). Prose that mentions "current" is never a label, nor is a label inside a code fence, a
heading or a quote.

| Label | Meaning | Shown by `--current` as |
|---|---|---|
| `Current` | the answer that applies now | the answer (one per heading) |
| `Superseded` | an earlier answer, with date and replacement | history, never the answer |
| `Rejected` | an alternative that was considered and refused | history |
| `Proposed` | not accepted yet (branch-only proposals stay in the task handover) | history |
| `Uncertain` | a claim with unresolved evidence | history |

```markdown
## Benchmark validation split
- **Current:** Use split B with seed 937. Verified 2026-12-11. [file:config/eval.toml]
- **Superseded:** Split A was replaced by B on 2026-12-11. [file:reports/change.md]
- **Rejected:** Split C overlaps the evaluation set. [file:reports/leakage.md]
```

- One heading per decision that can change independently; the current one-line answer first, with its citation on
  that line (an indented continuation line of the same bullet counts as part of it).
- A label describes only its own entry; it never carries over to later lines. Unlabelled lines stay searchable with
  ordinary `find` but are never a current answer.
- Two `Current` lines under one heading are a conflict and are reported as such. Split independent decisions into
  separate headings, or move a real conflict to `open_questions.md` §3.
- A `Current` line without a citation is reported as unverified. A citation is not proof that its target exists or
  supports the claim.
- Older files without labels keep working; there is no need for a bulk rewrite.

## Citations

Every claim ends with at least one source:

| Form | Source |
|---|---|
| `[codex:0190abcd-1234 2026-01-02]` | Codex session, 13-character id (D15), date of the message that says it |
| `[claude:1a2b3c4d 2026-01-02]` | Claude Code session, 8-character id |
| `[copilot:5e6f7a8b 2026-01-02]` | GitHub Copilot session, 8-character id (D22) |
| `[antigravity:7a8b9c0d 2026-01-02]` | Google Antigravity session, 8-character id (D56) |
| `[file:experiments/run_01/README.md]` | A file in the research repo |

The condensed transcript for a session citation is `work/<project>/sessions/<source>_<id>.md`;
`researchatlas find <id>` locates it too.

When sources disagree, higher-ranked evidence wins (D13), and within a rank the newer one:

1. The current filesystem or project database (verified facts)
2. Recent transcripts and the experiment folders' own files (results, READMEs, logs)
3. Handoff or summary documents maintained in the research repo
4. Older transcripts
5. Documents known to be outdated

## Temporal facts (D46)

The optional `researchatlas facts` view answers what a reviewed project fact said at one effective time and what
was recorded by a separate knowledge-time cutoff. It reads only `temporal-facts.jsonl` in the configured project's
`knowledge_dir`. It does not parse Markdown, scan transcripts, or promote free-form user, assistant, tool, or
handoff text into facts. A curator can record a reviewed decision from a knowledge page or indexed user section by
supplying its citation. Recording is a manual trust decision: the citation is stored verbatim, and the CLI does not
verify or open its target. A citation is a source reference, not a live directive or proof that the assertion is
correct.

Each JSONL row is one immutable event. A claim has this shape:

    {
      "schema": "researchatlas.temporal-facts.v1",
      "kind": "claim",
      "id": "detector-status-1",
      "subject": "detector",
      "predicate": "status",
      "value": "calibrated",
      "scope": {"task": null, "branch": null},
      "recorded_at": "2026-03-16T09:15:00Z",
      "validity": {"from": "2026-03-16T09:00:00Z", "until": null},
      "evidence": {
        "id": "decision:detector-status",
        "citation": "[file:decisions.md#detector-status]"
      },
      "supersedes": []
    }

`recorded_at` says when this assertion entered the ledger. `validity.from` is inclusive and
`validity.until` is exclusive; `null` means no declared end. Every timestamp needs seconds and an explicit timezone
(`Z` or an offset), and is normalized to UTC. Date-only, timezone-free, and unknown-offset (`-00:00`) values are
rejected. Missing dates, evidence IDs or citations are errors.

Project scope is exactly `task: null, branch: null`. Task and branch scopes are exact pairs: a task-only fact does
not flow into a task-plus-branch query, and project facts are not silently inherited into narrower scopes. Query
the desired scope explicitly to keep parallel tasks and branches independent.

A correction is a new claim that lists the old fact ID in `supersedes`. This ends the old assertion at the new
claim's effective start for knowledge cutoffs that include the correction; earlier `known_at` queries still see
the old assertion. A retraction is a separate `kind: "retract"` event with a target, its own recorded time,
inclusive effective time and cited evidence. Both preserve the old row. A query with no surviving claim reports
`withdrawn` when a cited retraction applies, and `unknown` when no assertion covers the requested instant.

Two differing claims that overlap in one exact scope remain `conflict`, regardless of recording time. Duplicate
event IDs with identical content are idempotent; reuse with different content is rejected. Equivalent claims
coalesce their evidence references. Competing changes, missing targets and supersession cycles are surfaced or
rejected; there is no latest-writer rule.

API and CLI writes share an exclusive-create lock file around the entire read-modify-publish operation and
atomically replace the ledger. A busy writer fails visibly. The lock coordinates cooperating writers using the
same path on shared local filesystems with atomic exclusive creation, including Windows and WSL. Network or
redirected filesystems, direct ledger edits and other non-cooperating writers are outside the guarantee. A
forcibly terminated writer may leave the lock file; after confirming no writer remains, remove
`.temporal-facts.jsonl.lock` from the knowledge directory. Queries validate events at or before their `known_at`
cutoff, so a later event cannot alter an earlier answer or introduce a future-only relationship error. Visible
records reject duplicate JSON keys and invalid Unicode scalar values; the whole ledger must decode as UTF-8 before
a cutoff can be applied. Malformed JSON or a missing/ambiguous `recorded_at` also stops the query because that row
cannot be safely classified by the cutoff. Atomic replacement does not promise recovery from power loss.

## Paths

| Mark | Meaning |
|---|---|
| `` `path` ✓ 2026-03-16 `` | Checked on disk on that date |
| `` `path` ✗ 2026-03-16 `` | Known to be gone since that date (kept so agents don't rediscover it) |
| `` `path` ? lead `` | Mentioned in a session, not verified |

Write paths in backticks. `refresh` re-checks every backticked path in `knowledge/*.md` and reports those that
broke, except `✗` ones ([cli.md](cli.md#refresh) has the exact rules). Long prefixes can be abbreviated, e.g.
`DP/experiments/run_01/`, with `DP` defined in `[knowledge].abbreviations`
([configuration.md](configuration.md#knowledge)); list the abbreviations in `INDEX.md` too.

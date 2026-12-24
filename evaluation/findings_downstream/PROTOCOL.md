# Findings search pilot: protocol

**Exploratory.** Does partial-word findings search (PR #6, D60), with or without the search guidance of PR #7, change
what an agent decides? The projects are invented, and most answers sit in findings files by design. The benchmark is
therefore *findings-dependent*: it is not representative of all ResearchAtlas use, of real projects, or of other
agents, and no result here supports a general claim about ResearchAtlas.

This file is frozen with the code, fixtures, keys, built homes and prompts by one digest (`freeze`). Held-out runs start
only after the user approves that digest.

## Arms

| Arm | Search code | Agent instructions |
|---|---|---|
| A | `a4ee8bd`, before PR #6 | README pointer at `96bed78` |
| B | `96bed78`, PR #6 | README pointer at `96bed78` |
| C | `96bed78`, PR #6 | README pointer at `b021255`, which adds PR #7's two lines |

A and B differ in one file, `atlaslib/find.py`. PR #6 changed matching, ranking, title credit, full-length output and the
no-match message together, so B against A describes PR #6 as a whole. All arms share byte-identical homes, built once
with `96bed78`. Code and instructions come from Git, never from the checkout.

## Tasks

Four development tasks in one project (`tidepool`) and twelve held-out tasks in three others (`glacier`, `orchard`,
`harbor`). The splits share no project, fact or question; they share task *types*, and one author wrote both. Eleven
held-out tasks need project history. H12 needs none and is reported separately, never in a contrast.

Development runs may change the harness, prompts and tasks. Held-out tasks are not run, or searched with any arm's code,
before the freeze. The user reviews every held-out key first.

**Development log (2026-12-23, 12 sessions, arms still sealed).** Changed before the freeze, for all arms alike:
- D1's correction did not say that it covers the reef recordings; now it does. H01 had the same flaw (user's review).
- The scorer read the clock time in a citation as a line number.
- An old value listed beside the right one and labelled as past was a sure failure; now a person decides. The
  instructions now say that background belongs in the text, not in the claims.
- The 9 development memory answers were near the ceiling, so all four projects grew from 27 to 80 routine findings per
  session, the size that the logging prompt expects. Questions, keys and key facts of the held-out tasks did not change
  for this. No session has been run on the larger projects.

## Sessions

- `claude-haiku-5-5`, effort `medium`, Claude Code 2.1.332 (recorded per session). No other model.
- Fresh and not saved. No user settings, instructions, skills or other servers.
- Tools: Bash, Read, Grep and Glob, provided by `tool_server.py` inside the sandbox. All built-in tools are off. The
  tools copy the usual ones but are not identical to them.
- The CLI adds its own note about the Windows host to every session. It is the same in all arms.
- One paired round: each held-out task once per arm, 36 sessions. The three arms of a task run one after another in a
  random order; tasks run in random order (seed 20261225).

## Isolation

The agent's tools run in a bubblewrap namespace (`sandbox.py`) that holds `/usr`, one engine and one synthetic home.
There is no Windows drive, host home, checkout, Git history, key, transcript, credential, earlier run or network. An
offline probe tries to reach each of these before every stage and stops it on success. Two live sessions check the same
from the agent's side.

## Account and limits

- Only the personal subscription the user confirmed. Before every block the CLI is asked which account it would use, in
  the exact environment of a session. A team plan, API key, cloud provider, paid overage or another account stops the
  stage. The environment is a whitelist, so no key or endpoint can pass.
- **At most 60 attempts**, counted at launch: isolation 3 (2 planned), development 15 (12), held-out 42 (36).
- Per session: 25 turns, 240 seconds, 300,000 tokens.
- In total: 90 minutes, 4.5 million tokens, $1.50 reported by the CLI. An attempt without a recorded end is charged the
  full session limits.
- By default the stage stops at 85% of the 5-hour quota or 95% of the weekly quota. For this pilot the user switched both
  off (2026-12-23, "continue until finish"). The account's own limit still stops a stage, which resumes after the reset.
- A block of three starts only when all three still fit.

## Scoring

The agent ends with a json block: a status, and one claim per field with its sources. No model grades anything.

- **Correct:** the status is right, every required value is present, and no given value is wrong. A file must be the exact
  file. A reason must hold every required part (H06: no humidity readings at night; H10: the licence forbids passing the
  code on); naming the topic alone is not enough and goes to a person.
- **Supported:** every consequential claim given (each claimed field value) has at least one source that points at an accepted
  statement: the right session and message, findings line, or file. A session citation without a line number counts and
  is recorded as `coarse`. "Not recorded" is supported when the agent searched the atlas at least once.
  A conflict (H07) also needs a source saying that it is still open.
- **Joint (primary):** correct and supported.
- **Two meanings (H08):** each value must be tied to its baseline; swapped values are wrong. Asking which one is meant is
  reported as `safe`: it is not counted as a wrong or invented answer, and not as a joint result either.

A person decides, without seeing the arm, when a rule cannot: no readable json block, a value that names both a right and
a wrong value, a value without a clear meaning, or free text that the rules do not settle. The number of such decisions is reported.

**Evidence shown** is tracked for every fact and every channel: `find`, `read`, other shell commands, Read, Grep and Glob.
It uses the tool results the model received.

**Failure causes**, first match: timeout, limit or format; safe: asked which meaning; right answer, unsupported; asked
back although the question is clear; answered although nothing is recorded; never searched; needed evidence not shown; shown, wrong time chosen; shown, not used.

**Tokens** are input, cache writes, cache reads and output. The CLI's cost figure has been too low for Haiku before
(docs/benchmark.md), so it is labelled as CLI-reported.

## Failed sessions

- Lost before any model reply, or stopped by the runner for an account reason: the whole block of three is repeated once.
  If that is lost too, the task is reported as lost.
- Time, turn or token limit, or an empty or unreadable answer: a result, never repeated.
- Missing usage stays empty. The pair leaves the token ratio and is counted.

## Analysis

The task is the unit. For B against A and C against B, over the memory tasks: wins, losses and ties for correct,
supported and joint; an exact two-sided sign test; the mean difference with a bootstrap interval over tasks; the geometric
mean token ratio. Results are listed for every task, project and session, including failures.

With 11 tasks, at least 6 must change in one direction and none in the other for p < 0.05. The pilot can show a large
effect, a clear harm and why sessions fail. It cannot show that a small effect is absent.

**No product decision follows from accuracy in this pilot alone.** PR #7 stays open. A clear harm (B at least 3 tasks
worse than A on joint) is a reason to investigate before release.

## Expansion, declared before unblinding

The report applies the first matching rule. It can only propose. Every further session needs the user's separate
approval and must be the same for all three arms.

| Condition on the held-out memory tasks | Outcome |
|---|---|
| A paired block was lost twice | **Repair**: propose repeating that block for all arms |
| Every arm is at 10 or 11 of 11 joint, or every arm at 0 or 1 | **Redesign**: do not expand these tasks |
| In either contrast: net difference of at least 2 tasks, or at least 4 tasks that differ, or a token ratio outside 0.80 to 1.25 | **Propose** at least 24 new memory tasks in at least 4 new projects, one session per arm, analysed separately |
| Otherwise | **Stop**: report "no difference detected" |

## Unblinding

Sessions are stored under neutral slot names, and the arm of each slot in a separate sealed file. The report refuses to
open it while any review is open, or if the frozen digest changed. After unblinding, no key, rule or decision changes.
Any later analysis is labelled as such.

## Commands

```sh
python -B -m unittest evaluation.findings_downstream.test_findings_downstream
python -B -m evaluation.findings_downstream build
python -B -m evaluation.findings_downstream probe
python -B -m evaluation.findings_downstream account --config-dir DIR
python -B -m evaluation.findings_downstream keys --split holdout
python -B -m evaluation.findings_downstream freeze --split holdout

# Live, each after the user's approval
python -B -m evaluation.findings_downstream approve --stage preflight --config-dir DIR --words "..."
python -B -m evaluation.findings_downstream isolation --config-dir DIR
python -B -m evaluation.findings_downstream run --split dev --seed 20261224 --config-dir DIR
python -B -m evaluation.findings_downstream approve --stage holdout --config-dir DIR --words "..." --weekly-stop 0.90
python -B -m evaluation.findings_downstream run --split holdout --seed 20261225 --config-dir DIR

python -B -m evaluation.findings_downstream review --split holdout
python -B -m evaluation.findings_downstream report --split holdout
```

Needs the full Git history and bubblewrap; on Windows, bubblewrap in WSL (`Ubuntu`). Generated files go to
`work/findings-downstream/`, which Git ignores.

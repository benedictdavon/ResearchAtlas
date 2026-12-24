# Findings search pilot

Does partial-word search in logged findings (D60) change what an agent decides, or does it only print more?

**Answer.** On 11 invented memory tasks, agents with the new search gave a correct, supported answer on 10, against 8
with the old one: 2 tasks better, none worse. That is not statistically significant (p = 0.5). They used 22% fewer
tokens per task, although each search prints more. Extra search advice in the agent instructions led to the same marks
on every task.

**Exploratory.** The projects are synthetic and most answers sit in findings files by design. The pilot is not
representative of all ResearchAtlas use, of real projects or of other agents.

[Protocol](../evaluation/findings_downstream/PROTOCOL.md) ·
[Tables and every session](../evaluation/findings_downstream/results/tables.md) ·
[Rows](../evaluation/findings_downstream/results/holdout.jsonl) ·
[Questions and keys](../evaluation/findings_downstream/keys/holdout.json)

## Method in short

| Arm | Search | Agent instructions |
|---|---|---|
| A | Before PR #6: a finding must hold every word | README pointer |
| B | PR #6: at least one word, rare words rank higher, missing words are named | Same as A |
| C | PR #6 | README pointer with the advice proposed in PR #7 |

- **Tasks:** 12 held-out tasks in three invented projects, once per arm, 36 sessions. One is a control that needs no
  memory and is left out of every comparison.
- **Agent:** Claude Haiku 5.5, medium effort, Claude Code 2.1.332, on 2026-12-23. Each session was fresh. Its tools ran
  in a sandbox without network, answer keys, checkout or earlier runs.
- **Marks, by script:** *correct* (right status and values, nothing wrong), *supported* (each claim cites a source that
  holds it), and *joint* (both). The arms stayed sealed until all marks were final. No mark needed a person's decision.
- **Fixed before the runs:** protocol, questions, keys, scorer, projects and the rule for expanding.
- **Preparation:** 2 isolation checks and 12 development sessions, which are not results. They led to fixes in one task,
  the scorer and the project size ([log](../evaluation/findings_downstream/PROTOCOL.md#tasks)).

## Results

| 11 memory tasks | A | B | C |
|---|---:|---:|---:|
| Correct | 9 | 11 | 11 |
| Supported | 9 | 10 | 10 |
| **Joint** | **8** | **10** | **10** |
| Gave an outdated value | 1 | 0 | 0 |
| Tokens, all tasks together | 316,034 | 237,435 | 232,414 |

| Project | Tasks | A | B | C |
|---|---:|---:|---:|---:|
| Glacier | 4 | 3 | 4 | 4 |
| Harbor | 3 | 2 | 3 | 3 |
| Orchard | 4 | 3 | 3 | 3 |

| Paired comparison | Better / worse / same (joint) | Exact p | Token ratio per task (95% interval) |
|---|---|---:|---|
| B against A | 2 / 0 / 9 | 0.5 | 0.78 (0.61 to 0.98) |
| C against B | 0 / 0 / 11 | 1.0 | 0.98 (0.82 to 1.18) |

The control passed in every arm. No session was lost or repeated.

### Where the arms differed

In both tasks the old search never showed the agent the correction.

- **H01 (Glacier).** In the invented history, the user had moved a threshold from 0.35 to 0.52. The correction does not contain every word of the
  agent's search. The old search returned only the old value, and the agent gave it as current.
- **H09 (Harbor).** The agent searched for "position report track gap timeout minutes". No finding holds all of these
  words. The old search returned nothing, and the agent reported that nothing was recorded.

### H07: a failure shared by all arms

Two sessions measured the same model on the same test and got 8.4% and 9.1%. In the later session the user said to
keep both numbers, because it was not known which was right.

All three agents gave both values, cited both, and correctly said that the records disagree. **None found the user's
note that the question is still open**, so none could cite it, and the scoring rule asks for that citation. All three
count as correct but not supported.

Why it was missed, the same way in every arm:

1. All three searched for `orc-gbm-7 block test MAPE`. The note says "gbm-7" and has none of these four words, so
   neither search could return it, not even the one that needs only one word.
2. All three then opened the right findings file, but only its first 30 lines. The note is on line 99 of that file, under
   the heading for open questions.

So this failure does not separate the arms. It is a limit they share: word search misses a note that uses other words,
and an agent that has found both numbers stops reading. The strict rule was set before the runs. Without it, the joint
results would be 9, 11 and 11, with the same difference between A and B.

## Two ways to state the token saving

| Measure | How | B against A |
|---|---|---:|
| Total | All tokens of B ÷ all tokens of A | 237,435 ÷ 316,034 = 0.751, **25% fewer** |
| Paired | Ratio for each task, then the geometric mean of the 11 ratios | 0.782, **22% fewer** |

They answer different questions. The total says what the whole set cost, so expensive tasks count most: H10 alone (55,779
against 17,881 tokens) makes up almost half of the saving. The paired mean says how a typical task changed: each task
counts once, however large it is. It is the measure fixed in the protocol, and the interval belongs to it.

- B used fewer tokens on 9 of 11 tasks and more on H01 and H09, the two tasks that A failed.
- Without H10 the paired ratio is 0.85. This was worked out after the arms were opened.
- Tokens include cached input, which is cheap. The saving in money or quota is a different number and was not checked
  against billing.

## What this does not show

- **No proof of better accuracy.** Two tasks are too few; at least 6 without a reversal are needed for p < 0.05.
- **Not independent.** An AI coding agent (Claude Code) that knew both searches wrote the tasks, projects and scorer. H01
  was built so that the old value shares more words with the question. The maintainer reviewed the keys before the runs
  and had six tasks changed.
- **One session per task and arm**, one model, one day, three projects.
- **Copies of the usual tools.** The sandbox provided its own Bash, Read, Grep and Glob.
- **Codex and Claude Code sessions only.** The invented histories held no Copilot or Antigravity sessions.
- **Findings only.** Real use also has knowledge pages that hold the answer; here they were left thin.

## Consequences

- PR #6 stays. The pilot saw no harm.
- PR #7 stays open. The marks were the same with and without its advice. One session per task can show a large effect at
  most, so this is no evidence that the advice does nothing.
- The preset rule allowed proposing more tasks. None are planned.

## Reproduce

```sh
# Score the published answers again and rebuild the tables: no model, account or sandbox
python -B -m evaluation.findings_downstream.results.verify

# Offline tests; the sandbox tests also need bubblewrap and `build`
python -B -m unittest evaluation.findings_downstream.test_findings_downstream
```

The published rows hold every answer and command, not the tool results. What each agent was shown is therefore taken as
recorded. A rebuilt project has the same text and differs only in one recorded field, the file time of the raw
sessions (`raw_mtime`), so its digest differs from the frozen one. The frozen engine digests were made on Windows, where
Git exports the code with CRLF line endings; on Linux the same code gives other digests.

# Case study: does better search make a better decision?

ResearchAtlas gives coding agents a searchable memory of past sessions. In December 2026 its search was changed, and the
search score rose clearly. This is how I had it tested whether that changes what agents decide, and what came out.

**In short:** in an exploratory pilot on synthetic projects, agents with the new search gave a correct, supported
answer on 10 of 11 tasks, against 8 with the old one, for about 22% fewer tokens per task. The accuracy difference is
**not statistically significant**. The work also turned up a privacy defect that no accuracy test would have shown.

**My role:** I directed the work, and an AI coding agent (Claude Code) carried it out.

- **I** set the question, the budget, the account and isolation requirements, and what had to be graded. I reviewed the
  answer keys and had six tasks changed, approved each stage before it ran, stopped the experiments, and decided what may
  be claimed.
- **The agent** wrote the search, the test harness, the synthetic projects, the tasks and answer keys, the fixes, and the
  drafts of this text. It also proposed the protocol that I approved.

## The problem

A long research project leaves its history in hundreds of agent sessions. A new session does not know which threshold
was corrected or which label file is current, so it guesses, searches or asks.

ResearchAtlas condenses past sessions, checks at a recorded time whether the paths they mention exist, and keeps cited
notes. Everything is plain Markdown and JSONL, with no database, service or runtime dependency. Since December an agent
also logs each session once as a list of single, cited *findings*.

## The change

The search asked for every word of a query in one finding. A finding is one or two sentences, so most searches missed.
Now a finding is listed when it holds at least one of the words, not counting filler words. Rare words rank it higher, and
the words it lacks are named (decision D60). Only findings work this way: notes, paths and past messages still need every
word. Matching is by spelling, not by meaning.

On recorded searches, the right finding appeared in the first ten results for 58% instead of 20%. (Those searches come
from private sessions and cannot be reproduced from the repository.) But a search now printed about 1,300 tokens instead
of 350. More evidence could help an agent, or distract it.

## The test

| Arm | Search | Agent instructions |
|---|---|---|
| A | Old | Standard |
| B | New | Standard |
| C | New | Standard, plus advice on choosing search words |

- **Tasks:** 12 held-out tasks in three invented projects: corrections, outdated files that still exist, facts spread
  over sessions, contradictions, missing answers, and one control that needs no memory.
- **Agent:** one model at one setting, Claude Haiku 5.5 at medium effort, once per task and arm.
- **Three marks:** is the answer *correct*, is each claim *supported* by the source it cites, and are both true?
- **Rules first:** questions, answer keys, scorer and the rule for running more were frozen before the 36 sessions.
- **Isolation by the operating system:** the agent's tools ran in a sandbox with one project. A probe, and an agent asked
  to try, could not reach the answer keys, the repository, earlier runs or the network.
- **No model as judge:** a script graded every answer, and arms stayed hidden until the marks were final.
- **Hard limits:** at most 60 sessions, one confirmed account, no paid fallback. 50 were used, 14 of them for preparation.

## The result

| 11 memory tasks | A: old | B: new | C: new + advice |
|---|---:|---:|---:|
| Correct | 9 | 11 | 11 |
| **Correct and supported** | **8** | **10** | **10** |

- **B against A:** better on 2 tasks, worse on none (exact p = 0.5).
- **Why:** in both tasks the old search never showed the correction. In one, the agent gave the outdated value as
  current. In the other, it said that nothing was recorded.
- **C against B:** identical marks on these 11 tasks. That is not proof that the two are equivalent: one session per task
  can only show that no large effect appeared here. The proposal stays open.

### 25% or 22% fewer tokens?

Both are right. They answer different questions.

- **All tokens together:** 237,435 against 316,034, or **25% fewer**. Expensive tasks count most: one task makes up almost
  half of the saving.
- **Typical task:** the ratio for each task, then the geometric mean, gives **22% fewer** (95% interval 2% to 39%). Each
  task counts once.

I report the second, because the protocol fixed it in advance and one large task cannot carry it. Without that task it
would be about 15%. One likely reason for the saving is that agents looked around less: with the old search they used
other lookup tools (Grep, Read, Glob) 25 times, with the new one 7 times.

### The task that every arm failed

Two sessions had measured the same model and got 8.4% and 9.1%, and the user had said to leave the question open. All
three agents reported both numbers and the conflict. None found the user's note, so none could cite it.

They ran the same search, opened the right file and read its first 30 lines. The note was on line 99, and it called the
model by a shorter name, so it shared no word with the search and no ranking could have shown it. This is a limit of
word search and of agents that stop once they have two numbers, and it is the same with the old and the new search.

## What I do not claim

- That the new search improves accuracy. Two tasks are not enough.
- Anything about real projects, other models or effort levels, or long-term use. The projects are invented, and most answers were placed in
  findings on purpose.
- Independence. The agent that wrote the tasks knew both searches. One of the two deciding tasks was built so that the
  outdated value shares more words with the question.
- Lower cost. Tokens include cached input, and I did not compare them with a bill.
- That excluded content is safe from agents. See below.
- Anything about Copilot or Antigravity sessions. The invented histories were Codex and Claude Code sessions, and some
  commands do not read Antigravity at all.

## What the preparation caught

- **Task wording.** In one trial task the correction did not say what it applied to. An agent rightly called it unclear.
- **The scorer.** It read the time 10:31 as "line 31".
- **The account.** A clean environment silently used a different account from the one intended. The runner now refuses to
  start unless the right one is confirmed.
- **Tasks that were too easy.** The projects grew to about 80 routine findings per session before the freeze.

## What the audit found

Reading the code for this test turned up two problems that matter more than two tasks:

1. **Excluded sessions were still shown.** A session that the user had excluded disappeared from session search, but its
   logged findings did not.
2. **Old file checks looked current.** A path marked as existing kept that mark, without a date, after the file was
   deleted.

A separate change addresses both. It is merged
([pull request 8](https://github.com/benedictdavon/ResearchAtlas/pull/8), decision D61). To check it, a test plants marker
words in excluded sessions and runs the commands that print session data. It caught a third leak in the first fix.
Independent reviews then found more: a missing index file switched the rule off, and the test itself had taken refused
commands for clean ones. Each defect became a test before it was fixed.

It was checked in two ways:

- **Synthetic, in public CI:** 650 tests on Linux, macOS and Windows.
- **Private, only on my computer:** a redirected copy of a selected subset of my own atlas passed. Real cited paths, saved
  reviews, Antigravity and Copilot data, and migration at the same absolute paths were not tested.

File checks now carry their time and read "last checked at …: existed". They describe that moment, never the present.

**The exclusion fix is a mitigation in the commands, not a privacy barrier for agents.** Three things stay reachable:

- **The files.** Excluded findings stay on disk. In the pilot, 28 of the 33 sessions that needed memory opened or searched
  findings files directly, not only through the search command.
- **Curated notes.** Knowledge pages, state, handovers and facts that cite an excluded session are still shown. Text taken
  from it without a citation is too, and no command can list it.
- **Old orphans.** If a session left the index before the fix, its folder was never recorded, so a folder rule cannot
  reach it.

Moving such text out of reach needs its own reviewed command. It is proposed, not built.

## What I took from it

- **Test the decision, not only the search.** The recall score said "much better". The pilot said "no sign of harm, and
  fewer tokens on these tasks", which was enough to keep the change and not enough to advertise it.
- **Record what the agent saw.** Without it, "wrong answer" would have hidden whether the search or the agent had failed.
- **Decide in advance what would count as enough.** The result was good but small, so the claim stays small.

## Links

[Pilot report](findings-downstream-evaluation.md) ·
[Protocol](../evaluation/findings_downstream/PROTOCOL.md) ·
[Every session](../evaluation/findings_downstream/results/tables.md) ·
[Design decisions](design-decisions.md)

# LongMemEval Phase 3: context allocation and the value of curated memory

Phase 3 follows [Phase 2](memory-retrieval-phase2.md). Phase 2 left one suspected bottleneck: the frozen
configuration (D4) gives transcript messages at most half of the 20 KB reader context and reserves the rest for
curated knowledge. This phase tests whether a different split helps and when the curated layer adds value. It
reuses the same 50 LongMemEval-S development cases, frozen memory artifacts and agent-written queries. No ingestion,
curation or query writing was rerun. Every number below is a **development estimate**. The 60-case holdout was not
prepared, read or run.

## Answer to the central question

> Can adaptive allocation between curated knowledge and primary transcript evidence improve memory reliability and
> context efficiency, and under what conditions does curation provide measurable value?

**Allocation alone is not the bottleneck, and on LongMemEval it changes little.** Giving unused curated space to
transcripts (D5), a 75/25 split (D6) and transcripts only (D7) each scored 39/50, against 37/50 for D4. No
difference is significant (exact McNemar p ≥ 0.62). D5 is the most consistent of the three. On the 19 unstable cases
answered twice it averaged 14.0 correct against D4's 11.0, and it was better in both runs on 2 cases, D4 on none.

**The real limit was the per-session cap.** Raising the transcript budget from 10 KB to 20 KB moved complete
multi-fact coverage only from 0.552 to 0.586. Removing the cap of 3 messages per transcript moved it to 0.862.
Two configurations were added after the planned arms, and both are disclosed as exploratory:

- **D8** (transcripts only, no cap) scored 44/50: p = 0.065 against D4 and 0.11 against BM25 over raw rounds (C).
- **D9** (D5's split, no cap) scored 41/50 and kept the curated layer.

**Curation adds no measurable accuracy on LongMemEval, and it does add provenance.**

- D5 against D7, the same retrieval with and without curated text, splits 2–2. D8 against D9 splits 6–3 for no
  curated layer (p = 0.51), because curated text takes about 5.4 KB of D9's transcript budget.
- With curated text, 22–28 of 50 answers cite sources and 30–37 citations land on gold evidence. Without it, 3–11
  answers cite and 3–14 citations land on gold.
- On a synthetic research history, which is the domain the curation prompts target, curated text alone answered one
  of seven questions: a status judgement ("current best") that no transcript states.

**Recommendation.** Keep the simpler architecture. Production `find` defaults stay unchanged, the curation prompts
stay unchanged, and no allocator is added to the CLI. For the evaluation harness and agent guidance, the defensible
change is a retrieval setting, not an allocation mechanism: read more ranked messages per transcript, and give
curated text only the space it actually uses. D9 is frozen for the holdout as the candidate that keeps the curated
layer. D4 is the reference. D5 and D8 are secondary arms.

## 1. Implementation and tests

**Where the split lives.** The 50/50 split is not in production ResearchAtlas. Production `find` prints ranked
snippets, and the agent decides what to open. The split exists only in the evaluation harness, which models an
agent that opens hits up to a 20 KB budget (`evaluation/longmemeval/phase2.py`, `assemble`). Phase 3 therefore adds
allocation as **harness configuration** and changes no production code: `atlaslib/` is byte-identical to Phase 2,
and the six Phase 2 frozen files keep their hashes.

> **Amendment (Phase 4, before any holdout case was prepared).** Phase 4 changed `atlaslib/find.py` and the harness.
> D32 adds a term-coverage report to ranked `find`; review fixes guard a crash and prevent overwriting stored runs.
> The ranking functions return exactly what they returned before. All 400 Phase 3 development contexts regenerate
> byte for byte, so the frozen D4–D9 configurations are unchanged in behaviour, though not in file hashes. The new
> hashes are recorded in the Phase 4 protocol ([memory-validation-phase4.md](memory-validation-phase4.md)).

**Policies** (`evaluation/longmemeval/phase3.py`, `POLICIES` and `allocate`). Every arm uses the same candidates:
`find --ranked`, the frozen D4 queries fused by reciprocal rank fusion, INDEX.md if it is at most 4 KB, and ranked
knowledge sections. Whole items are packed into 20,000 UTF-8 bytes with the existing `fit`.

| Arm | Allocation | Messages per transcript |
| --- | --- | --- |
| D4 | Transcript first, capped at 50%. Curated text fills the rest | 3 |
| D5 | Curated first, capped at 50%. Transcripts fill the rest, then curated text tops up any space still free | 3 |
| D6 | Transcript first, capped at 75%. Curated text fills the rest | 3 |
| D7 | Transcripts only. No INDEX.md, no sections, and no knowledge search | 3 |
| D8 (exploratory) | As D7 | No cap |
| D9 (post hoc) | As D5 | No cap |

D5 is deterministic and label-free. It needs no curated-versus-transcript score comparison: BM25 scores from two
corpora are not comparable. D8 was declared after the retrieval-only grid and before any Phase 3 answer. D9 was
added after D5–D8 were judged, to separate the cap from the loss of the curated layer.

**Controls.**

- `prepare` regenerates D4 and aborts unless it matches Phase 2's stored D4 context byte for byte. It matched on all
  50 cases, so every difference between D4 and D5–D9 comes from allocation or the cap.
- Two independent `prepare` runs produced identical contexts for every arm.
- No D5–D9 context was byte-identical to D4. The rule that would reuse D4's answer for an identical context was
  therefore never used.

**Token budget.** No local Claude tokenizer exists, so the harness fits measured reader tokens from all 350 Phase 2
answers:

`tokens ≈ 803 + 0.408 × curated bytes + 0.346 × other prompt bytes` (residual SD 272)

Curated Markdown costs about 18% more tokens per byte than transcript text. So the byte cap gives curated-heavy arms
slightly more tokens: D4's ceiling is about 8,400 tokens against about 7,800 for transcript-only arms. Shifting
bytes to transcripts therefore never buys extra tokens. Measured reader tokens are reported below, and every context
stayed within the byte cap.

**Tests.** `evaluation/longmemeval/test_phase3.py` adds 10 tests, all on synthetic data:

- D4's policy reproduces the Phase 2 assembler.
- Each policy's arithmetic is checked: D5 moves unused curated space to transcripts, caps curated text at its share,
  then tops it up.
- 200 random draws check that every policy stays within the budget, that the transcript-only policies emit no
  curated rows, and that the reassign policies keep D4's curated rows.
- The token fit recovers known rates.
- First runs, repeats and reused results are read from and written to the right run folders.
- Answer citations are checked against their context.

The evaluation tests pass: 24 of 24 on Windows and on WSL. `python -m unittest discover -s tests` gives the same
result as before Phase 3: 230 tests on WSL Ubuntu pass; Windows shows the same 61 environment-related failures and 1
error, explained in [Phase 2](memory-retrieval-phase2.md#2-evaluation-isolation-and-reproducibility). `ruff check`
and `ruff format --check` pass.

## 2. Methodology

**Held fixed:**

- the 50 cases and the day-level as-of cutoff;
- the pilot's condensed sessions and curated knowledge;
- the frozen D4 queries (so query cost is zero in this phase);
- ranked `find` and the 20,000-byte cap;
- the reader (`claude-haiku-5-5`, low effort) and its prompt;
- the judge (`claude-sonnet-5-5`) with the pinned upstream rubric;
- isolation v2.

**Reused results.** D4, M and Cr answers and judgements are Phase 2's. This is valid because D4 regenerates
byte-identically and M's context is the stored one. C is the frozen pilot result. Cr, Phase 2's second answer of the
frozen C contexts under isolation v2, serves as C's second run.

**Pre-registration.** `work/longmemeval/phase3/preregistration-dev.json` was written after the retrieval-only
results and before any Phase 3 answer existed. It records the arms, the primary comparisons, the statistics, the
budget and the repeat subset:

- Primary comparisons: D4 against D5, D5 against D7, and C against D5 and D7.
- Statistics: exact two-sided McNemar and a seeded paired bootstrap 95% interval, with no multiplicity correction.
- Repeat subset: the 19 cases on which Phase 2's closest arms (C, Cr, D3, D4, M) disagreed. Flip rates on this
  subset overstate noise on the full set. Every arm except C was answered and judged a second time on these 19 cases.

**Deviations.**

- D9 was added post hoc.
- The incremental spend was $2.21, over the $1–2 target and under the $3 limit. D9 accounts for $0.41 of it.

## 3. Results

### Retrieval only (deterministic)

| Arm | Gold-turn recall | Precision | All gold, multi-evidence (n = 29) | Session recall | INDEX + sections | Transcripts | Estimated tokens | Retrieval (warm) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C | 0.792 | 0.088 | 0.621 | 0.878 | — | 19.3 KB | 7,706 | 44 ms* |
| M | 0.852 | 0.099 | 0.793 | 0.936 | — | 19.4 KB | 7,756 | 48 ms |
| D4 | 0.824 | **0.153** | 0.552 | 0.931 | 2.1 + 3.4 KB | 9.9 KB | 6,195 | 181 ms |
| D5 | 0.831 | 0.120 | 0.586 | 0.939 | 2.1 + 3.4 KB | 14.4 KB | 8,059 | 182 ms |
| D6 | 0.831 | 0.116 | 0.586 | 0.955 | 2.1 + 1.8 KB | 14.8 KB | 7,768 | 182 ms |
| D7 | 0.836 | 0.097 | 0.586 | **0.965** | — | 19.6 KB | 7,752 | 174 ms |
| D8 | **0.951** | 0.105 | **0.862** | 0.959 | — | 19.7 KB | 7,760 | 183 ms |
| D9 | 0.907 | 0.122 | 0.793 | 0.936 | 2.1 + 3.4 KB | 14.4 KB | 8,051 | 192 ms |

\* C's latency is the pilot's. The others were measured warm, interleaved, three times per case
(`latency.json`). D-family arms also need about 3.0 s of query writing per question (Phase 2). Phase 2's 573 ms
for D4 included cold file reads.

**Curated text underfills its half.** D4 used on average 5.4 KB of curated text, of which 2.1 KB was INDEX.md,
although at least 10 KB was available. That is why D5 gives transcripts about 4.5 KB more. The extra space recovered
the gold turn that was missing in only one case (case-045). Greedy packing is not monotone: with more room, a larger
early message can displace a later gold one, and 2 cases lost a gold turn.

**Transcript grid** (`transcript-grid.json`; transcripts only, 20 KB; recall / complete multi-evidence coverage):

| Query | 1 per transcript | 3 | 5 | No cap |
| --- | --- | --- | --- | --- |
| Agent queries, RRF (D4's) | 0.650 / 0.345 | 0.836 / 0.586 | 0.917 / 0.793 | **0.951 / 0.862** |
| Agent queries joined into one | 0.568 / 0.241 | 0.806 / 0.517 | 0.892 / 0.724 | 0.905 / 0.793 |
| Full question | 0.610 / 0.310 | 0.826 / 0.655 | 0.842 / 0.724 | 0.832 / 0.759 |
| Question + agent queries, RRF | 0.690 / 0.414 | 0.867 / 0.655 | 0.912 / 0.759 | 0.952 / 0.862 |

The cap of 3, declared before Phase 2 began, was the binding constraint once queries came from the agent. LongMemEval
sessions put several facts in one long conversation. RRF across the agent's queries reaches the right sessions, but
the cap keeps the second and third facts out. Budget matters much less: the same cap with twice the transcript budget
(D7) gained a net one complete case (two gained, one lost).

### End to end (n = 50, run 1)

| Arm | Correct | 95% Wilson | Median input tokens | Max | Answers citing / valid / on gold | Median answer latency |
| --- | --- | --- | --- | --- | --- | --- |
| C (frozen) | 38 | 0.63–0.86 | 7,946 | 9,231 | 6 / 8 / 4 | 6.2 s† |
| M | 39 | 0.65–0.87 | 7,766 | 8,794 | 10 / 20 / 10 | 5.2 s |
| D4 (frozen) | 37 | 0.60–0.84 | **6,454** | 8,855 | 27 / 54 / 34 | 5.7 s |
| D5 | 39 | 0.65–0.87 | 8,093 | 8,993 | 27 / 47 / **37** | 5.1 s |
| D6 | 39 | 0.65–0.87 | 7,698 | 8,772 | 28 / 50 / 36 | 5.1 s |
| D7 | 39 | 0.65–0.87 | 7,765 | 8,913 | 3 / 5 / 3 | 4.7 s |
| D8 | **44** | 0.76–0.94 | 7,752 | 9,001 | 11 / 22 / 14 | 4.4 s |
| D9 | 41 | 0.69–0.90 | 8,103 | 9,061 | 22 / 38 / 30 | 5.2 s |

† Pilot calls under the inherited environment. Every citation in every arm pointed inside its own context. No
answer was flagged for an account identifier.

By stratum (correct / n):

| Stratum | C | M | D4 | D5 | D6 | D7 | D8 | D9 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| abstention (5) | 5 | 5 | 4 | 5 | 5 | 5 | 5 | 4 |
| knowledge-update (7) | 7 | 6 | 7 | 7 | 7 | 7 | 7 | 7 |
| multi-session (12) | 6 | 7 | 6 | 5 | 6 | 5 | **8** | **8** |
| single-session-assistant (6) | 6 | 5 | 5 | 5 | 5 | 5 | 6 | 6 |
| single-session-preference (4) | 1 | 2 | 2 | 3 | 1 | 2 | 4 | 2 |
| single-session-user (7) | 7 | 7 | 6 | 6 | 7 | 7 | 7 | 6 |
| temporal-reasoning (9) | 6 | 7 | 7 | 8 | 8 | 8 | 7 | 8 |

### Paired comparisons (run 1)

"Left only" counts cases that only the first arm answered correctly. The interval is a seeded paired-bootstrap
percentile interval for (right − left). The exact McNemar test is the primary test. Near the boundary the two can
disagree, as for D4 against D8.

| Comparison | Left only | Right only | Exact McNemar p | 95% interval |
| --- | --- | --- | --- | --- |
| D4 vs D5 | 1 | 3 | 0.63 | −0.04 to +0.12 |
| D4 vs D6 | 2 | 4 | 0.69 | −0.06 to +0.14 |
| D4 vs D7 | 2 | 4 | 0.69 | −0.06 to +0.14 |
| D5 vs D7 (curated layer, cap 3) | 2 | 2 | 1.0 | −0.08 to +0.08 |
| D8 vs D9 (curated layer, no cap) | 6 | 3 | 0.51 | −0.18 to +0.06 |
| D4 vs D8 | 2 | 9 | 0.065 | +0.02 to +0.26 |
| D4 vs D9 | 1 | 5 | 0.22 | 0 to +0.18 |
| C vs D5 | 5 | 6 | 1.0 | −0.10 to +0.14 |
| C vs D7 | 4 | 5 | 1.0 | −0.10 to +0.14 |
| C vs D8 | 2 | 8 | 0.11 | 0 to +0.24 |
| C vs D9 | 4 | 7 | 0.55 | −0.06 to +0.18 |
| M vs D8 | 1 | 6 | 0.13 | 0 to +0.20 |
| M vs D9 | 3 | 5 | 0.73 | −0.06 to +0.14 |

Nothing reaches p < 0.05. These comparisons share cases and were chosen after looking at the data, so D8 and D9
are hypotheses for the holdout, not findings.

### Run-to-run variability

**Second runs** on the 19 repeat cases (for C, Cr on all 50):

| Arm | Run 1 | Run 2 | Flips |
| --- | --- | --- | --- |
| C (Cr) | 38/50 | 38/50 | 4 |
| M | 12/19 | 14/19 | 2 |
| D4 | 10/19 | 12/19 | 2 |
| D5 | 12/19 | 16/19 | 4 |
| D6 | 13/19 | 15/19 | 4 |
| D7 | 13/19 | 12/19 | 3 |
| D8 | 17/19 | 17/19 | 2 |
| D9 | 14/19 | 16/19 | 4 |

**Two-run comparisons** on the 19 cases. The first two columns are means over both runs.

| Comparison | Left | Right | Right better in both runs | Left better in both runs |
| --- | --- | --- | --- | --- |
| D4 vs D5 | 11.0 | 14.0 | 2 | 0 |
| D4 vs D7 | 11.0 | 12.5 | 1 | 1 |
| D5 vs D7 | 14.0 | 12.5 | 1 | 0 |
| D4 vs D9 | 11.0 | 15.0 | 3 | 0 |
| D4 vs D8 | 11.0 | 17.0 | 5 | 1 |
| D8 vs D9 | 17.0 | 15.0 | 1 | 2 |

Most flips are the same few counting and hedging questions (case-016, -028, -038). Under every arm, 2–4 of these 19
verdicts flip between runs. The **two-run-adjusted totals** below use run 1 on the 31 stable cases and the two-run
mean on the 19:

| C | M | D4 | D5 | D6 | D7 | D8 | D9 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 38 | 40 | 38 | 41 | 40 | 38.5 | 44 | 42 |

The D4 → D5 gain (+3) and the D4 → D8 gain (+6) survive repetition. The D4 → D7 gain does not.

### Failure stages

The first stage that lost annotated evidence for a wrong answer (the Phase 2 heuristic):

| Arm | Wrong | Retrieval miss | Retrieval partial | Reader or reasoning, full evidence | Abstention |
| --- | --- | --- | --- | --- | --- |
| C | 12 | 5 | 5 | 2 | — |
| M | 11 | 4 | 3 | 4 | — |
| D4 | 13 | 2 | 6 | 4 | 1 |
| D5 | 11 | 2 | 6 | 3 | — |
| D7 | 11 | 2 | 7 | 2 | — |
| D8 | 6 | — | 4 | 2 | — |
| D9 | 9 | 2 | 3 | 3 | 1 |

Allocation (D5–D7) leaves partial retrieval as the main loss. Removing the cap (D8, D9) is what reduces it.

## 4. Curation utility and failure analysis

`curation.json` holds the per-case evidence. Labels are read there only after judging.

**Does curated text add information that retrieved transcripts lack?** Rarely on LongMemEval.

- Curated text never held more of the reference answer's words than both the D4 transcripts and the D7 context. This
  is a word-overlap heuristic.
- In the 41 answer-bearing cases, D4's curated text held none of the answer's words in 23. Its sections cited a gold
  session in 22 of 50 cases.
- Answers rarely used curated text: 5–7 of 50 answers in D4–D6 cited a curated source.
- One clear case of curated-only value: **case-041**. D5's transcript half held no gold turn, but a curated line held
  the $800 handbag price. D5 answered $1,300 correctly while D7 declined.

On the synthetic research history (section 5), curated text answered one question that transcripts cannot: an
experiment's status ("current best"). No message states that status. It is a curator's judgement across sessions.

**Does it reduce the context needed?** Only by underfilling. D4's median context was 14.6 KB (6,454 tokens), the
smallest of any arm. Phase 2 already found that this saving comes from packing less. When curated text is given the
transcripts' unused space (D5, D9), its arms use the most tokens (about 8,100). Curated Markdown also costs 18% more
tokens per byte. On LongMemEval, the curated layer buys provenance, not efficiency.

**Do irrelevant or outdated entries distract the reader?** No effect is detectable.

- D5 and D7 split 2–2.
- 28 of 50 D4 contexts contained curated sections that cite no gold session. Their error rate was not distinguishable
  from the rest.
- One regression may come from curator framing. In case-038, D4 and D5 answered "500 copies, but that is your own
  unverified statement, and it describes the poster edition". D6 and D7 gave the plain answer. The curated text calls
  user statements "unverified" throughout, and the reader may have copied that caution. The case flipped in one of two
  D5 runs, so this is n = 1 and partly noise.

**Do conflicting curated claims cause abstention?** Not detectably in this phase.

- 33 of 50 D4 and D5 contexts contained conflict or supersession wording in a curated section.
- Their wrong-answer rate was 9/33 for D4 and 7/33 for D5, against 4/17 for both without such wording. Neither
  difference is significant.
- No wrong answer in D4, D5 or D9 is a reader abstaining while holding all the evidence.
- Phase 2's conflict case (case-006) stays wrong in every arm with the cap of 3 (D4–D7, both runs where repeated) and
  in both D9 runs. It is correct only in D8, the one D-family arm that retrieved every gold turn. Here it is at least
  partly a retrieval failure, and the effect of the curated conflict note cannot be separated from it.
- The false-premise abstention in case-039 failed in D4 run 1 and in both D9 runs. D4 run 2, D5 (both runs), D6, D7
  and D8 declined correctly. All arms used the same queries, and arms both with curated text (D5) and without it
  (D7, D8) declined. So the failure is not attributable to the curated layer alone. Abstention stays fragile when the
  context is rich.

**Are citations correct, and do they support their claims?**

- *Resolution.* Of 496 citation-bearing curated lines in D4 contexts, all citation IDs resolve to an indexed
  session.
- *Dates.* Of 563 dated citations, one carries the refresh date (2026-12-09) instead of the session date (case-002).
- *Lexical support.* Over the 468 lines with real claim content, a median of 0.77 of a claim's content words appear
  in its cited session. 58 lines fall below 0.5, mostly claims about the knowledge base itself ("no dataset was found
  in batch 1"), which no session states.
- *Hand check.* A seeded sample of 12 claims was read against the cited sessions (`sample_claims.py` in the
  reproduction list). All 12 were supported, including a correct note that an agent's "after-hours trading" hours
  were wrong. One citation lacked its date.
- *Answer citations.* Every arm's citations pointed inside its own context. Curated arms put more citations on gold
  evidence (D5 37, D9 30) than transcript-only arms (D7 3, D8 14). Message citations share 0.36–0.50 of the answer's
  content words, which is a weak support signal for short answers.

**Does fixed allocation exclude relevant transcript evidence?** Yes, but rarely.

- Of the 29 multi-evidence cases, D5 completes one more than D4 (case-045, temporal), and the reader then answered
  it correctly.
- case-012, which Phase 2 blamed on the cap, still fails under D5: the missing message is ranked below the third
  message of its transcript.
- The per-session cap excluded far more evidence than the split did.

**Architecture versus domain.**

- *Architectural.* The per-session cap. The fact that curated text underfills, so a fixed reservation wastes
  context. The extra tokens per byte of Markdown. Ranked `find` losing the no-match signal (section 5).
- *Domain mismatch.* The research-scoped curation prompts leave out most personal facts: the pilot found the full
  answer in 8 of 41 knowledge bases. They attach caution to user statements, which LongMemEval treats as ground
  truth.

LongMemEval cannot show the curated layer is unnecessary. Its value in ResearchAtlas lies in what this benchmark does
not score: status judgements across sessions, verified paths and provenance. The curation prompts were not changed.

## 5. Research-project regression

**Repository benchmark.** [benchmark.md](benchmark.md) evaluates agents on a private research project, with answer
keys built from its data. The data is not available here, and `AGENTS.md` forbids reading a user's atlas home. Each
run is a full agent session costing about $0.2–0.9. It was not rerun. No claim about the research-project benchmark
is made for any Phase 2 or Phase 3 mode.

**Deterministic substitute** (`evaluation/research_probe.py`, run under WSL).

- *History.* The probe extends the fictional bird-song demo with 36 templated follow-up experiments. The result is
  40 sessions across Codex, Claude Code and Copilot, with 44 KB of condensed transcripts.
- *Knowledge base.* An 11 KB cited knowledge base was written before the recordings moved to the archive share, so
  one ✓ path is stale.
- *Questions.* Eight questions and their evidence strings were written before the first run. They cover technical
  details, findings among many similar experiments, a decision, a superseded result that needs two sessions,
  cross-session reuse, a stale path and a negative question.
- *Scope.* No model is called. The same agent wrote the probe and the policies, so this is a regression check, not
  an independent benchmark.

| Mode | Covered (of 7) | Notes |
| --- | --- | --- |
| `find` default | 5 | Misses the moved recordings (one snippet per session) and "current best" |
| `find --ranked --per-session 3` | 6 | Finds the move; misses "current best"; output 1.5–12.7× larger |
| D4, D5, D6, D9 contexts | **7** | "Current best" comes only from the curated status line |
| D7, D8 contexts | 6 | No curated layer, so no "current best" |

**Findings:**

- *Technical knowledge, decisions and cross-session reuse.* Every budgeted arm covers these.
- *Superseded conclusions.* The CNN baseline's 0.71 needs two sessions. Every arm except default `find` covers it.
- *Stale curated paths.* Every arm that keeps the curated layer shows the stale ✓ path for the recordings next to the
  transcript recording the move. So the reader must prefer the newer transcript. The probe cannot test whether it
  does. `refresh` flags such paths, and only 4 of 7 ✓ paths in that context still existed. A ✓ mark records when a
  path was checked, not that it still exists.
- *Source provenance.* Every curated citation resolved to an indexed session.
- *Negative questions.* This is a regression. For "Where are the April recordings?", default `find` prints its
  explicit "No match … Don't guess a path". `--ranked` returns March results, because any shared word matches. The
  repository benchmark scores this behaviour (question A6). Ranked mode should not become a default until it reports
  when no result contains every query word.
- *Context efficiency.* With an 11 KB knowledge base, curated text filled most of its half for broad queries (9.8–10.2
  KB). The reassign policy then behaves like D4.

Allocation does not regress research-style retrieval as long as the curated layer is kept. Dropping the layer (D7,
D8) loses the status judgements that curation exists to provide.

## 6. Evaluation isolation

- **No API path.** No API key is configured; there is no `ANTHROPIC_API_KEY` and no key file. The CLI is signed in
  with a subscription account. No credentials were requested and nothing was purchased. Phase 3 therefore used the CLI under isolation v2: a whitelisted environment, `--safe-mode`, tool-less
  single-turn calls, no session persistence and an empty working directory.
- **Input isolation is not achieved.** The CLI still attaches the signed-in account's email to every prompt
  ([Phase 2](memory-retrieval-phase2.md#2-evaluation-isolation-and-reproducibility)). Phase 3 changed nothing that
  could remove this. The safeguards are *output redaction and detection*, not isolation. Replies are scanned against
  the account identity at run time and redacted before saving.
- **Phase 3 results.** All 766 new answer and judge replies had `context_leak = 0`.
- **Artifact scan.** `phase3 scan` is a new command that prints counts only and never the matched values. It found no
  email address, account email, name fragment or account name in any of 905 Phase 3 and probe files. Planted
  positive controls (email, name fragment, account name) were detected.
- **Earlier runs.** Over the Phase 2 and pilot folders (7,202 files), the scan found no account email and no name
  fragment.
  - 749 pilot files hold the local account name inside the CLI's project-folder path in their pre-isolation init
    events. Phase 2 already strips those fields from new calls.
  - 32 files contain ordinary email addresses that are LongMemEval content (`gmail.com`, `example.com` and similar).
- **Residual risk.** The email still reaches the model as input. It can shape output in ways no scan detects, such as
  tone, or a query term that is not a name. Phase 2 saw 5 of 50 query sets use a name from the email before the query
  prompt was hardened. Phase 3 wrote no queries. Complete isolation is **not** claimed. Only an API key with `--bare`,
  or a separate unattributed account, would give verified input isolation.

## 7. Updated held-out validation protocol

`work/longmemeval/phase3/holdout-protocol.json` (SHA-256 `97f96c64…`) and `frozen-config.json` were written before any
holdout case was prepared. The 60-case manifest (`34b66d03…`), its 100-case extension (`4ea2340c…`) and their
sampling are unchanged.

**Arms.**

- Primary: **D9**.
- Reference: **D4**.
- Secondary: **D5** (allocation only) and **D8** (D9 without curated text).
- Baselines: **C** and **M**.

Every arm is answered twice. Run 1 is primary.

**Why D9.** It is the best development arm that keeps the curated layer. Removing that layer was not allowed on
LongMemEval evidence, and the research probe shows what it costs. D9 matched M's complete coverage (0.793) and put three
times as many citations on gold evidence (30 against 10). D8 scored higher, but it removes curated text, and D9 was chosen after seeing results.
Both D8 and D9 therefore need the holdout.

**Pre-registered hypotheses and acceptance criteria:**

| Id | Claim | Criterion |
| --- | --- | --- |
| H1 | Superiority over D4 | Exact McNemar p < 0.05 on run 1, and both runs favour D9 |
| H2 | Non-inferiority to C | Paired 95% interval for (D9 − C) has a lower bound above −0.10. Superiority only if it also excludes 0 |
| H3 | Evidence coverage | Complete multi-evidence coverage of D9 ≥ D4 + 0.10 (deterministic) |
| H4 | Provenance | 100% of curated citations resolve, ≤ 1% wrong dates, gold-evidence citations ≥ 90% of D4's, no citation outside the context |
| H5 | Cost | Median reader tokens ≤ 1.10 × C's, median retrieval ≤ 500 ms excluding query writing, no context over the cap |
| H6 | Curation value | D8 against D9, two-sided, descriptive. Without significance, report "no detectable difference", not equivalence |

**Language for the outcome.**

- *Superior* only when H1 holds.
- *Non-inferior* when H2 holds without H1.
- *No statistically detectable difference* otherwise, reported with the interval.

D9 becomes the harness reference if H2–H5 hold and D9 is not below D4 in either run. **A production default changes
only if all of these also hold:**

- the research probe is 7/7 with D9's settings;
- ranked `find` gains an explicit no-full-match signal (done in Phase 4, D32);
- the private research benchmark shows no regression in pass rate, critical errors or tokens.

**Power and size.** Power was simulated (`evaluation/longmemeval/power.py`) from the development discordance rates,
with exact McNemar for superiority and a Wald interval at a 0.10 margin for non-inferiority. D9 was selected on these
cases, so these figures are optimistic.

| Comparison | n = 60 | n = 100 | n = 200 |
| --- | --- | --- | --- |
| D9 > D4 (superiority) | 0.29 | 0.56 | 0.90 |
| D9 vs C non-inferiority, margin 0.10 | 0.75 | 0.94 | 1.00 |
| D8 > D4 (superiority) | 0.57 | 0.84 | — |
| D5 > D4 (superiority) | 0.06 | 0.17 | 0.43 |
| Median 95% half-width, D9 − C | ±0.12 | ±0.09 | ±0.06 |

**Is 60 enough?**

- *Not enough for superiority.* The 60-case holdout is underpowered for D9 > D4 and cannot test D5 > D4 at all.
- *Marginal for non-inferiority.* It gives about 0.75 power for D9 against C at a 10-point margin.
- *The 100-case extension is justified* if the decision depends on non-inferiority to standard BM25 (0.94) or on
  D8's superiority over D4 (0.84).
- *Superiority of D9 over D4* needs about 200 cases, which means a new draw beyond the frozen 100.

**Cost.** Curation for D-family arms is shared:

| | 60 cases | 100 cases |
| --- | --- | --- |
| Curation | $13.0 | $21.7 |
| Six arms, two runs each, answers and judgements | $4.3 | $7.2 |
| **Total** | **≈ $17.3** | **≈ $29** |

Full-history reading (B) adds $15 or $25. The holdout commands are listed in the protocol and **need approval**.

## 8. Reassessed research directions

Ordered by the evidence from this phase.

| Priority | Direction | Evidence now | Next step |
| --- | --- | --- | --- |
| 1 | **Retrieval depth (hierarchical retrieval in its simplest form)** | The per-session cap, not the split, limited multi-fact coverage (0.586 → 0.862 without it). Retrieving the right session and then several messages within it is a two-level retrieval | Holdout D9/D8. Then make agent guidance say "read more messages from a matching transcript", since `--per-session N` already exists. No new index |
| 2 | **Adaptive context allocation** | Simple reassignment (D5) is safe and slightly positive (+3 on two runs over D4). Fixed reservations waste space because curated text underfills. No evidence justifies an LLM-based allocator | Keep reassignment in the harness. Revisit only if a curated layer routinely fills its share (true for the 11 KB synthetic research atlas) and transcripts still starve |
| 3 | **Evidence-aware supersession** | The stale ✓ path sits next to the newer transcript in every curated arm. Conflict wording showed no measurable harm here | Test on refresh checkpoints (MemoryAgentBench FactConsolidation, synthetic research histories). The reader must be shown which statement is newer |
| 4 | **Domain-adaptive curation** | LongMemEval rewards personal facts that the research prompts leave out. On research-style questions the curated layer adds status judgements | Do not tune prompts to LongMemEval. Evaluate on research histories (the private benchmark, AMA-Bench software subset) |
| 5 | **AMA-Bench and MemoryAgentBench** | LongMemEval cannot score provenance, status or freshness, which are the curated layer's purpose | Prefer MemoryAgentBench's conflict and update tasks and AMA-Bench's software subset over more LongMemEval cases |
| 6 | **Temporal memory** | Temporal is 7–8 of 9 in every arm except C (6). Remaining misses are retrieval, not date logic | Low priority |
| 7 | **Vector and hybrid retrieval** | Lexical recall reaches 0.95 with no cap. Remaining misses are packing and the reader, not paraphrase | Not justified. It would also break the stdlib-only rule |
| 8 | **Active domain modeling** | Agent-written queries already provide the expansion. No vocabulary failure was observed | Test only where a project glossary exists |
| 9 | **Graph memory** | No failure needed relations | Not justified |

**Recommended next phase.**

1. With approval, run the 60-case holdout (about $17), or the 100-case extension (about $29) if non-inferiority to
   BM25 is the decision criterion.
2. Before any default discussion, make ranked `find` keep an explicit "no result contains every word" signal. This
   would change `atlaslib/find.py`, which is part of the frozen configuration, so do it after the holdout or freeze
   again.
3. Rerun the private research-project benchmark with the `atlas` arm told to use `find --ranked --per-session N`.
   This is the only evidence that can justify a production default.
4. Keep the curated layer and the curation prompts. Prefer reassignment over fixed reservations wherever context is
   budgeted.

## Cost

All amounts are CLI-reported API-equivalent costs.

| Item | Calls | Cost |
| --- | --- | --- |
| D5–D8 answers and judgements (50 each) | 400 | $1.20 |
| Repeats: D4, D5, D6, D7, D8, M (19 each) | 228 | $0.60 |
| D9 answers and judgements (50) | 100 | $0.30 |
| D9 repeat (19) | 38 | $0.11 |
| **Phase 3 incremental paid inference** | 766 | **$2.21** |

The Sonnet judge is 75% of the spend. Retrieval-only work, the grid, latency, the probe and the scans cost nothing.
No ingestion, curation or query writing was run.

## Reproduce

Data and outputs stay under the gitignored `work/`. The pilot and Phase 2 folders are read only as input.

```
W=work/longmemeval
python -m evaluation.longmemeval.phase3 prepare $W/s2 $W/phase2/dev $W/phase3/dev   # contexts; aborts unless D4 matches
python -m evaluation.longmemeval.phase3 grid $W/phase3/dev                          # transcript grid (no model calls)
python -m evaluation.longmemeval.phase3 latency $W/phase3/dev
python -m evaluation.longmemeval.phase3 run answer $W/phase3/dev --arms D5 D6 D7 D8 D9 --workers 6
python -m evaluation.longmemeval.phase3 run judge  $W/phase3/dev --arms D5 D6 D7 D8 D9 --workers 6
python -m evaluation.longmemeval.phase3 run answer $W/phase3/dev --arms D4#2 D5#2 D6#2 D7#2 D8#2 D9#2 M#2 \
    --subset $W/phase3/repeat-subset.json --workers 6                               # and `run judge` likewise
python -m evaluation.longmemeval.phase3 metrics  $W/phase3/dev                      # metrics.json
python -m evaluation.longmemeval.phase3 curation $W/phase3/dev                      # curation.json
python -m evaluation.longmemeval.phase3 scan $W/phase3 work/research-probe          # privacy scan (counts only)
python -m evaluation.longmemeval.power --left-only 1 --right-only 5 --n 50 --sizes 60 100 200
python3 -m evaluation.research_probe /tmp/research-probe --out work/research-probe/results.json   # POSIX only
python -m unittest evaluation.longmemeval.test_pilot evaluation.longmemeval.test_phase2 evaluation.longmemeval.test_phase3
```

`run` is resumable and refuses to write into a frozen run. `work/longmemeval/phase3/` also keeps:

- `preregistration-dev.json`, `repeat-subset.json`, `frozen-config.json` and `holdout-protocol.json`;
- `transcript-grid.json`, `latency.json` and the privacy-scan reports;
- every new answer and judgement with its usage.

The claim sample in section 4 came from a scratch script that is not kept in the repository. It reads
`claim_support` output with the seed `phase3-claim-sample`.

## Limitations

- **Development set only.** These 50 cases shaped Phase 2 and Phase 3, including D8 and D9. D9 was chosen after
  seeing its results.
- **Small effects.** No comparison reaches p < 0.05. Repeats cover 19 cases, chosen because their verdicts were
  unstable.
- **Simulated agent.** The harness models an agent that reads ranked hits up to a byte budget, with single-shot
  queries. Real agents search iteratively and open files. "Allocation" is a model of reading behaviour, not a
  production component.
- **Heuristic curation measures.** Word overlap undercounts curated value: it missed case-041. Claim support is
  lexical, apart from 12 hand-checked claims.
- **Research probe.** It is synthetic, self-authored and small. It shows which situations each mode can reach, not
  how often they occur.
- **Judge and isolation.** As in Phase 2: a Sonnet judge rather than the official GPT-4o, and the account email
  reaches every prompt.

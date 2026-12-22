# LongMemEval Phase 2: retrieval optimisation and controlled ablation

Phase 2 follows the [pilot](memory-benchmark-pilot.md) and the [architecture audit](memory-architecture-audit.md). The pilot found that ResearchAtlas lost most of its gap to standard retrieval at the `find` step. This phase tests whether fixing that step closes the gap without losing ResearchAtlas's smaller contexts and its provenance. It uses the pilot's 50 LongMemEval-S cases as a **development set**. These cases shaped the changes, so every result below is a development estimate, not a validation. A held-out set is frozen but has not been run (section 7).

## Answer to the central question

> Can ResearchAtlas's condensed, provenance-aware memory outperform conventional retrieval once its retrieval bottlenecks are resolved, while keeping its context-efficiency advantages?

**On this development set it matches conventional retrieval. It does not outperform it.** With ranked, multi-hit `find` (D3), and the same plus agent-written queries (D4), the ResearchAtlas pipeline scored 37/50. The frozen pipeline (D) scored 29/50, BM25 over raw rounds (C) 38/50, and full-history reading (B) 46/50. Both D3 and D4 beat D (exact McNemar p = 0.022 and 0.039). Neither differs from C (p = 1.0, paired 95% interval for the difference −0.16 to +0.12). They reached this with 19–31% fewer median reader input tokens than C (5,455 and 6,454 against 7,946). They also cited sources more often: 20 and 27 answers carried citations, against 6 for C.

Three qualifications matter as much as the headline:

1. **The token saving comes from packing less, not from condensation.** The D-family arms reserve half of the 20 KB budget for curated knowledge, which is often underfilled. The arm that ranks condensed messages with BM25 over the full budget (M, 39/50) uses about as many tokens as C (7,766). Condensation is not harmful (M recovered more evidence than C: 0.852 against 0.792), but it does not make contexts smaller by itself.
2. **Better recall did not reliably buy accuracy.** D4 recovered far more gold evidence than D3 (0.824 against 0.704) but answered the same number of questions. D1 recovered no more evidence than D (0.570 against 0.577) but answered 5 more. Most remaining errors with complete evidence are reader hedging or reasoning, and those vary from run to run. Rerunning C on identical contexts flipped 4 of 50 verdicts.
3. **Part of the pilot's gap was a harness artifact, not production `find`.** The pilot harness silently dropped any session whose best `find` line was in the transcript header. That cost D0 about 0.10 of gold-turn recall (0.599 → 0.694 once fixed) and cost D about 0.06 (0.577 → 0.638). See section 1.

## 1. Retrieval implementation audit

| Component | Observed behaviour (release 0.1.2, unchanged default) | Consequence |
| --- | --- | --- |
| Match rule | Every query word must be a lowercase **substring** of one message (sessions) or one section (knowledge) | A message missing one word is invisible. Two-fact questions fail when the facts are worded separately. Substrings also over-match (`run` in `running`, `paris` in `comparison`) |
| Hits per session | `find_sessions` returns one best line per transcript and counts the other matching messages | The second evidence message from one session is never shown |
| Session ranking | By the number of lines containing every word, then the number of matching messages. No term weighting | Common words rank as highly as rare ones |
| Header block | Text before a transcript's first `### ` heading is scored as a message. Its title repeats the first user message (truncated) | In production this is a usable lead. In the pilot harness it mapped to no message, so the session was dropped. 107 of 798 session hits taken by D0 (13%) were header-best, and in 26 of 50 cases such a dropped hit was a gold session |
| Paths | All words as substrings of the path | Exact path lookups work, and they are not changed by this phase |

**Changes (backward compatible; [D30](design-decisions.md), [CLI](cli.md#find)).** Legacy `find_knowledge` and `find_sessions` are untouched, and the default CLI path still calls them, so default output is unchanged. The inherited `FindTests` pin that output. With the header block counted, the new unranked search reproduced `find_sessions` on all 346 real searches over the 50 cases. Two options were added:

- `--per-session N` shows up to N matching messages per transcript, best first.
- `--ranked` scores session messages and knowledge sections with Okapi BM25 (k1 = 1.2, b = 0.75). It uses word tokens split on `_`, a short function-word stoplist, and IDF over the group searched. Any message or section with a positive score matches, so the all-words rule is gone for these two groups. Paths keep the all-words rule.
- Both new modes skip the header block, so it does not take a per-session slot.

BM25 was chosen over embeddings because it needs no model, index or dependency (the runtime is stdlib-only). It was also the best-performing retriever in the pilot's deterministic ablation, and it is the conventional baseline that ResearchAtlas has to match. It has no stemming: `hamster` does not match `hamsters` (a test pins this).

## 2. Evaluation isolation and reproducibility

**Frozen baseline.** `work/longmemeval/{s2,oracle2,s-minute}` are now read-only, and `work/longmemeval/baseline-pilot.sha256.json` records a SHA-256 for every file plus the dataset hashes. Phase 2 reads these directories and writes only under `work/longmemeval/phase2/`. These checks passed before any change:

- **Post-pilot fixes.** The current verdict parser differs from the strict yes/no parser on exactly 2 of 300 judge replies (case-015 D, case-028 B, both "No."). It agrees with the official `'yes' in response` rule on all 300.
- **Deterministic contexts.** The current code regenerates all 50 stored C, B20, D0 and D contexts byte for byte from the raw dataset. Gold labels also regenerate identically.
- **Run-to-run control.** The frozen D and C contexts were answered again under the new isolation (Dr, Cr). D against Dr: 1 discordant case (29 → 30). C against Cr: 4 discordant (38 → 38). The isolation change does not shift scores beyond run-to-run noise, and frozen and new arms remain comparable.

**Account-context leakage (pilot finding, now explained).** Every Claude CLI call made by the harness inherited the parent agent session's environment. The CLI then added that session's environment notes (working directory, scratchpad and similar) to the prompt. Independently of the environment, **the CLI attaches the signed-in account's email address to every prompt**. This is in the CLI's own user-context code. The only switches that skip it are `--bare`, which needs an API key (none is available), or a socket-transport variable that would break calls. It cannot be removed in this setup. Effects observed:

- One pilot curator reply quoted the account identifier: `s2/case-044/atlas/curation-calls/claims-1.json`. It was deleted without being displayed. A tombstone (`claims-1.removed.json`) keeps its hash, usage and the labels derived from it before removal, so `failures.json` reproduces identically. A rescan of every pilot model reply found no other identifier, and none reached a knowledge file or a reader context.
- In Phase 2's first D4 query batch, 5 of 50 query sets used a name taken from the account email as a search term. That batch ($0.017) was deleted and regenerated (see below).

**Isolation v2 (`evaluation/longmemeval/models.py`).**

- Calls run with a whitelisted environment (`PATH`, profile and temp variables only) and `--safe-mode`. A probe showed this removes the parent-session environment block (about 290 prompt tokens), but not the account email.
- Stored events drop the CLI init event's path and configuration fields.
- Every reply is scanned for email addresses, the local account name, and name-like fragments of the account email that the input did not contain. The scan reads the email from `claude auth status` at run time and never stores it. Matches are redacted before saving and counted as `context_leak`.
- The D4 query writer is told to ignore identity details. After regeneration, 2 of 50 query replies still echoed an identifier. Both were redacted, and the redacted term never reached a query. No stored Phase 2 file contains the identifier, and no reader answer was flagged.

**Cross-case isolation.**

- Each case has its own atlas home built only from its own row.
- Every call is tool-less, single-turn and has `--no-session-persistence`, run from an empty directory. No CLI project or memory directory exists for that directory, so nothing persisted between calls.
- Gold labels are read only by the judge step and by metrics, after answering.
- The D4 query writer receives only the question text, the question date and the case's own INDEX.md. A unit test pins the prompt.
- Of 455 distinct D4 query tokens, 229 come from the question and 39 from INDEX.md. The remaining 187 are the writer's own vocabulary. 17 of these also occur in a reference answer: 9 tokens in 4 cases whose reference is a long preference rubric, and 8 tokens in 5 cases. The 8 are generic expansions, for example `instagram tiktok youtube`, `faucet toaster sink microwave` and `isp broadband mbps`. Nothing indicates label access.

**Test failures.** On Windows, `python -m unittest discover -s tests` gives 61 failures and 1 error, identical before and after this phase. Grouped by cause, after reading every traceback:

| Cause | Count | Relevance to this investigation |
| --- | --- | --- |
| POSIX path harvesting: `Path` renders `/mnt/...` with backslashes on Windows (`PathHarvestTests`, Copilot and condense path assertions) | 57 | Environmental. Affects `paths.jsonl`, not session search |
| Tests that fake the home directory through `HOME`, which Windows ignores (`USERPROFILE` wins) | 3 | Environmental |
| The demo writes a Windows path unescaped into a TOML basic string (`Invalid hex value`) | 1 | A real Windows bug in the demo's config writing. Unrelated to retrieval; not fixed |
| Symlink creation needs a privilege | 1 error | Environmental |

On WSL Ubuntu (Python 3.14.4), the same checkout passes all 230 tests and all 14 evaluation tests. CI runs only Ubuntu and macOS. No failure touches `find`, and none blocked this investigation.

**Environment.**

- Windows 11, Python 3.12.9 (Anaconda), Claude Code CLI 2.1.332, ruff 0.15.17.
- Reader `claude-haiku-5-5` (effort low), judge `claude-sonnet-5-5` with the pinned upstream rubric (SHA-256 `5085eb9a…`).
- Dataset `longmemeval_s_cleaned.json` (SHA-256 `d6f21ea9…`).
- `work/longmemeval/phase2/frozen-config.json` records the code hashes of every file that defines the selected configuration. The Phase 2 changes are uncommitted on branch `research/long-term-memory-baseline` at `fa9aca4`.

## 3. Controlled ablation methodology

**Fixed across arms:** the 50 cases, the day-level as-of cutoff, the condensed sessions and curated knowledge built in the pilot (no new ingestion or curation), the 20,000-byte context cap, the answer prompt and reader, the judge and rubric, and chronological rendering after ranking.

| Arm | Retrieval | Query | Context |
| --- | --- | --- | --- |
| C | BM25 over raw user/assistant rounds (frozen pilot answers) | Full question | 20 KB |
| D | Legacy `find`, 1 line per session, top 5 sessions and 4 sections per search (frozen) | Pilot heuristic: the 4 longest question terms, as one AND search on the first two and one search per term | INDEX.md + curated sections, raw sessions ≤ 10 KB |
| Dr, Cr | Frozen D and C contexts answered again under isolation v2 | — | — |
| D1 | `find --ranked`, 1 message per session | The same 4 terms as one ranked query | As D |
| D2 | `find --per-session 3`, legacy matching, top 5 sessions per search | As D | As D |
| D3 | `find --ranked --per-session 3` | As D1 | As D |
| D4 | As D3, with one ranked search per query and reciprocal rank fusion (k = 60) | Up to 3 queries written by the reader model from the question, its date and INDEX.md | As D |
| M (diagnostic) | BM25 over condensed messages, as in the pilot ablation | Full question | 20 KB, no curated layer |

**Design notes.**

- Ranked arms take hits in rank order until the budget is full. The legacy-match arms keep D's per-search caps. The retrieval-only grid reports the alternatives.
- The per-session depth of 3 was declared before any Phase 2 result. Other depths appear only in the retrieval-only grid.
- The header fix was found by a failing unit test after the first retrieval-only pass and before any answering. That pass is kept as `metrics-retrieval-pass1-header-counted.json`. The fix moved D3's recall from 0.693 to 0.704.
- D3 isolates the retrieval implementation, because the query information is held at D's terms. D4 adds the realistic query: production leaves the query to an agent, which reads INDEX.md first.
- D4 query generation is a single shot. A real agent can search again after reading results, so D4 is a lower bound on agent querying.
- Query-generation cost is reported separately.
- The generalized assembler reproduces the frozen D and D0 contexts exactly on all 50 cases, so every D-family difference comes from the retrieval change.

**Metrics.**

- Judge accuracy, overall and by stratum, with 95% Wilson intervals.
- Gold-turn recall, and precision (gold turns among the session turns in context; curated text is not counted).
- Complete evidence coverage on the 29 cases with two or more gold turns.
- Paired wins and losses, the exact two-sided McNemar test, and a seeded paired bootstrap 95% interval for the accuracy difference.
- Median context bytes, reader input tokens, retrieval and answer latency, and CLI-reported API-equivalent cost.
- Citations: cited IDs, IDs present in the context, and IDs on gold evidence.

## 4. Results

### Retrieval only (deterministic, no model calls)

| Arm | Gold-turn recall | Precision | All gold, multi-evidence (n = 29) | Session recall | Median context | Median retrieval |
| --- | --- | --- | --- | --- | --- | --- |
| C | 0.792 | 0.088 | 0.621 | 0.878 | 19.8 KB | 44 ms |
| D (frozen) | 0.577 | 0.160 | 0.379 | 0.760 | 12.6 KB | 81 ms |
| D1 | 0.570 | 0.115 | 0.276 | 0.916 | 12.4 KB | 58 ms |
| D2 | 0.633 | 0.148 | 0.552 | 0.802 | 13.2 KB | 84 ms |
| D3 | 0.704 | 0.147 | 0.552 | 0.861 | 12.7 KB | 63 ms |
| D4 | **0.824** | 0.153 | 0.552 | 0.931 | 14.6 KB | 573 ms (3 queries) |
| M | **0.852** | 0.099 | **0.793** | 0.936 | 19.9 KB | 47 ms |

The grid below has no curated layer, a 20 KB budget for messages, and recall for each setting (all gold turns in parentheses):

| Per-session depth | AND, 5 sessions per search | AND, uncapped | Ranked, D's 4 terms | Ranked, full question |
| --- | --- | --- | --- | --- |
| 1 | 0.694 (0.556) | 0.646 | 0.579 | 0.610 |
| 2 | 0.709 | 0.709 | 0.658 | 0.770 |
| 3 | 0.727 (0.622) | 0.700 | 0.742 | 0.826 (0.711) |
| 5 | 0.722 | 0.707 | 0.798 | 0.842 (0.778) |
| all | 0.691 | 0.698 | 0.791 | 0.832 (0.778) |

Pilot D0 (AND, depth 1, header artifact) scored 0.599. With the curated layer, ranked depth 3 with the full question scored 0.784, and legacy D without the header artifact scored 0.638.

What the grid shows:

- Ranking alone does not help, because a ranked retriever showing one message per session loses the same second facts.
- Several messages per session help under either match rule. They help most when combined with ranking.
- The query matters as much as the retriever. The 4-longest-terms heuristic caps ranked recall about 0.08 below the full question.
- The curated half costs session recall. Ranked depth 3 with the full question gives 0.826 without curation and 0.784 with it, because session messages are then limited to 10 KB. This limit is why complete multi-evidence coverage stays at 0.552 for D2–D4, against 0.793 for M.

### End to end (n = 50, one run per arm)

| Arm | Correct | 95% Wilson | Median input tokens | Median answer latency | Answers citing / valid / on gold |
| --- | --- | --- | --- | --- | --- |
| B full history (frozen) | 46 | 0.81–0.97 | 175,954 | 7.3 s | 18 / 40 / 21 |
| C (frozen) | 38 | 0.63–0.86 | 7,946 | 6.2 s* | 6 / 8 / 4 |
| Cr | 38 | 0.63–0.86 | 7,661 | 5.2 s | 6 / 9 / 6 |
| D (frozen) | 29 | 0.44–0.71 | 5,712 | 5.7 s* | 19 / 31 / 26 |
| Dr | 30 | 0.46–0.72 | 5,423 | 5.3 s | 23 / 37 / 29 |
| D0 (frozen) | 26 | 0.39–0.65 | 7,070 | 5.6 s* | 12 / 18 / 13 |
| D1 | 34 | 0.54–0.79 | 5,268 | 5.6 s | 16 / 26 / 19 |
| D2 | 33 | 0.52–0.78 | 5,809 | 5.7 s | 23 / 41 / 25 |
| **D3** | **37** | 0.60–0.84 | **5,455** | 5.4 s | 20 / 35 / 20 |
| **D4** | **37** | 0.60–0.84 | 6,454 | 5.7 s + 3.0 s query | **27 / 54 / 34** |
| M | 39 | 0.65–0.87 | 7,766 | 5.2 s | 10 / 20 / 10 |

\* Pilot calls under the inherited environment. Phase 2 calls are hermetic. Every citation in every arm pointed inside its own context.

By stratum (correct / n):

| Stratum | B | C | Cr | D | Dr | D1 | D2 | D3 | D4 | M |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| abstention (5) | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | **4** | 5 |
| knowledge-update (7) | 7 | 7 | 7 | 6 | 6 | 6 | 7 | 7 | 7 | 6 |
| multi-session (12) | 9 | 6 | 5 | 7 | 7 | 5 | 7 | 7 | 6 | 7 |
| single-session-assistant (6) | 6 | 6 | 6 | 1 | 1 | 3 | 1 | 4 | 5 | 5 |
| single-session-preference (4) | 3 | 1 | 2 | 2 | 2 | 2 | 2 | 3 | 2 | 2 |
| single-session-user (7) | 7 | 7 | 7 | 6 | 7 | 7 | 7 | 6 | 6 | 7 |
| temporal-reasoning (9) | 9 | 6 | 6 | 2 | 2 | 6 | 4 | 5 | 7 | 7 |

## 5. Statistical comparisons and failure analysis

Paired against the frozen D and C. "Left only" counts cases that only the first arm answered correctly. The interval is for (arm − baseline).

| Comparison | Left only | Right only | Exact McNemar p | 95% interval for the difference |
| --- | --- | --- | --- | --- |
| D vs C | 4 | 13 | 0.049 | +0.02 to +0.34 (C better) |
| D vs Dr | 0 | 1 | 1.0 | 0 to +0.06 |
| C vs Cr | 2 | 2 | 1.0 | −0.08 to +0.08 |
| D vs D1 | 3 | 8 | 0.23 | −0.02 to +0.22 |
| D vs D2 | 1 | 5 | 0.22 | 0 to +0.18 |
| D vs D3 | 1 | 9 | **0.022** | +0.04 to +0.28 |
| D vs D4 | 2 | 10 | **0.039** | +0.04 to +0.28 |
| D vs M | 2 | 12 | **0.013** | +0.06 to +0.34 |
| C vs D3 | 6 | 5 | 1.0 | −0.16 to +0.12 |
| C vs D4 | 7 | 6 | 1.0 | −0.16 to +0.12 |
| C vs M | 4 | 5 | 1.0 | −0.10 to +0.14 |

There are many comparisons and a single run per arm, so p-values near 0.05 are fragile. Read the D3, D4 and M improvements over D as consistent evidence across three related arms, not as three independent discoveries. Nothing here shows any ResearchAtlas arm better than C.

**Failure stages** for wrong answers, using the same triage heuristic as `failures.py` on the first stage that lost annotated evidence:

| Arm | Wrong | Retrieval miss | Retrieval partial | Reader or reasoning, full evidence | Abstention |
| --- | --- | --- | --- | --- | --- |
| C | 12 | 5 | 5 | 2 | — |
| D | 21 | 10 | 9 | 2 | — |
| D3 | 13 | 7 | 4 | 2 | — |
| D4 | 13 | 2 | 6 | 4 | 1 |
| M | 11 | 4 | 3 | 4 | — |
| B | 4 | — | — | 4 | — |

D4 removed most outright misses. Its residual errors divide between partial evidence (the 10 KB session cap; see below) and the reader.

**Temporal reasoning.** D answered 2/9. D3 answered 5/9 and D4 7/9, matching M (7/9) and above C (6/9). Temporal recall rose from 0.356 to 0.633 (D3) and 0.856 (D4). The pilot's mechanism was that only one of two dated facts was retrieved. Multi-hit ranked retrieval fixed it in case-026, -033 and -050, and agent queries added -027 and -044, which every 4-term arm missed.

Two temporal cases still fail in every D-family arm:

- case-045: the Farmers' Market fact was not retrieved within the 10 KB session half, although M and C found it.
- case-049: needs 5 gold turns.

Temporal gains came from retrieval, not from any temporal mechanism. No arm has date-aware retrieval.

**Assistant-information questions.** D answered 1/6. D3 answered 4/6 and D4 5/6, against C 6/6 and M 5/6. The pilot's diagnosis holds. The 4-longest-terms heuristic picks conversational words ("discussed provided seniors earlier", "recommended previous portland through"), and ranking cannot rescue a query without the content words. D3's two remaining misses (case-008, -037) are exactly such queries. Agent-written queries fixed both. D4's remaining miss is case-012 (Roscioli). The agent's queries were reasonable, but the answer message did not make it into the 10 KB session half, although M's 20 KB context contained it.

**Representative improvements (D → D4).**

- case-027 and -044 (temporal): the agent's queries reached evidence no 4-term search could.
- case-008 and -037 (single-session-assistant): a list item recovered once the query named the topic.
- case-029 (knowledge-update, D 6/7 → 7/7): D retrieved the older Hawaii-trip turn and answered with the outdated value. D4's queries retrieved the newer turn saying the Paris trip had happened. Each arm had one of the two gold turns, but D4 had the current one.

**Representative regressions.**

- **case-039 (abstention, D4 only).** "How many fish are in my 30-gallon tank?" The INDEX.md led the agent to query the user's 20-gallon tank. Given that rich evidence, the reader answered "16 fish" instead of declining the false premise. Better retrieval can make a false-premise question harder for the reader. This is the only abstention failure in Phase 2.
- **case-006, -016, -028, -031, -038.** Full evidence was retrieved, and C answered correctly where D3 or D4 hedged ("two confirmed, a third possible"; "the history doesn't give a percentage"). Most are reader choices on the same evidence, and their size matches the C–Cr run-to-run difference. case-006 is different. The curated knowledge recorded an unresolved conflict between two sessions (20 against 100 leadership positions), as the curation prompts require, and the reader declined to choose. Preserving conflicts is a design feature for research memory, but here it cost an answer.
- **case-045 (temporal) and case-012 (single-session-assistant).** The evidence did not fit in the 10 KB session half.

**Recall versus accuracy.** Pairs of arms show that recall gains do not map linearly onto accuracy:

- D4 against D3: +0.12 recall, no accuracy change.
- D1 against D: about the same recall, +5 correct. D1's ranking redistributed evidence towards temporal questions (temporal recall 0.36 → 0.56) and away from multi-session ones (0.74 → 0.31).
- Mean gold-turn recall is a poor proxy when one missing turn decides a count or a date difference. Complete coverage on multi-evidence cases tracks the residual errors better. It is the metric on which every D-family arm still trails M and C.

## 6. Computational and monetary cost

All amounts are CLI-reported API-equivalent costs.

| Item | Calls | Cost |
| --- | --- | --- |
| Isolation probes | 6 | ≈ $0.004 |
| D4 query generation, discarded contaminated batch | 50 | $0.017 |
| D4 query generation, kept (median 1,682 tokens, 3.0 s) | 50 | $0.018 |
| Answers, 7 arms × 50 | 350 | $0.519 |
| Judge, 7 arms × 50 | 350 | $1.444 |
| **Phase 2 total incremental paid inference** | 806 | **≈ $2.00** |

This exceeds the ~$1 target and stays below the $3 reporting threshold. 72% of the spend is the Sonnet judge (about $0.0042 per verdict). Per 50 questions, answering costs $0.067–0.087 for any budgeted arm and $12.37 for full-history reading (B, pilot). D4 adds $0.018 of query writing per 50 questions and about 3.6 s per question (query writing plus three searches). Retrieval itself costs 47–84 ms per question for the other arms, against 573 ms for D4.

No ingestion or curation was rerun. Deterministic preparation and the retrieval-only grid took about 90 s for 50 cases.

## 7. Held-out validation plan (prepared, not executed)

**Frozen configuration.** D4 is `find --ranked --per-session 3`, with up to three agent-written queries fused by RRF, using D's context assembly. `work/longmemeval/phase2/frozen-config.json` records:

- the parameters;
- the query-writer prompt hash (`3193ef4d…`);
- the reader and judge prompts;
- the isolation version;
- the SHA-256 of every defining source file.

D4 was chosen over D3 because their accuracy is tied and D4's queries are what production does. In production an agent writes the query; D3's 4-term heuristic exists only in the harness. D3, M, C and D are secondary arms.

**Holdout.** `work/longmemeval/phase2/holdout-manifest.json` (SHA-256 `34b66d03…`) holds 60 LongMemEval-S questions:

- strata: 8 single-session-user, 7 single-session-assistant, 5 single-session-preference, 14 multi-session, 12 temporal-reasoning, 9 knowledge-update, 5 abstention;
- seed `researchatlas-lme-phase2-holdout-20261210-v1`;
- no overlap with any question family in the pilot's Oracle or S manifests;
- abstention twins kept in the same split.

The manifest contains IDs and strata only. No holdout answer, history or label has been prepared, read or scored. `holdout-manifest-100.json` is a 100-case extension with the same seed and contains all 60.

**Execution plan.** Each command waits for approval:

```
W=work/longmemeval
python -m evaluation.longmemeval prepare s $W/inputs/longmemeval_s_cleaned.json $W/holdout \
    --oracle-manifest $W/oracle2/manifest.json --cases $W/phase2/holdout-manifest.json   # ingestion only, no model calls
python -m evaluation.longmemeval run answer $W/holdout --arms C D --workers 6            # D runs curation
python -m evaluation.longmemeval run judge  $W/holdout --arms C D --workers 6
python -m evaluation.longmemeval.phase2 prepare $W/holdout $W/phase2/holdout
python -m evaluation.longmemeval.phase2 queries $W/phase2/holdout
python -m evaluation.longmemeval.phase2 run answer $W/phase2/holdout --arms D4 D3 M --workers 6
python -m evaluation.longmemeval.phase2 run judge  $W/phase2/holdout --arms D4 D3 M --workers 6
python -m evaluation.longmemeval.phase2 metrics $W/phase2/holdout
# optional: python -m evaluation.longmemeval run answer $W/holdout --arms B   (full history)
```

**Cost estimate** from measured unit costs:

| Component | 60 cases | 100 cases |
| --- | --- | --- |
| Ingestion (`refresh`, about 2.5 s per case) | $0 | $0 |
| Curation for D and D4 (one shared build, $0.217 per case) | $13.0 | $21.7 |
| Answers: C, D, D3, D4, M | $0.5 | $0.8 |
| D4 query writing | $0.02 | $0.04 |
| Judge, 5 arms | $1.3 | $2.1 |
| **Core total** | **≈ $15** | **≈ $25** |
| Optional B (full history) plus its judge | +$15.1 | +$25.3 |

Wall time is about 20 minutes of curation at 6 workers plus about 20 minutes of answering and judging, with resumable restarts after usage-limit pauses.

**Pre-registered analysis.**

- **Primary:** D4 against D, exact McNemar, α = 0.05.
- **Secondary:** D4 − C with a paired 95% interval, reported without a superiority claim unless the interval excludes 0. Also tokens, complete-evidence coverage, temporal and assistant strata, and abstention.
- **Precision:** at n = 60, the paired interval half-width is about ±0.13. The holdout can confirm the D4 > D direction and bound the D4–C difference, but it cannot show equivalence to C within 5 points. Running 100 cases narrows the interval to about ±0.10.
- **Default change:** recommend changing the `find` default only if D4 beats D on the holdout, its point estimate is not below C, and the modes also pass the repository's research-project benchmark ([benchmark.md](benchmark.md)), because LongMemEval does not test research memory.

## 8. Remaining hypotheses and the recommended next phase

These hypotheses are ordered by the failures observed in this phase, not by architectural preference. None was implemented.

| # | Hypothesis | Evidence now | Next test |
| --- | --- | --- | --- |
| 1 | **Budget allocation:** the fixed 50/50 split starves session evidence when curated knowledge holds no answer | Complete multi-evidence coverage is 0.552 for D2–D4 against 0.793 for M. Curated ranked recall is 0.784 against 0.826 uncurated. case-045 and -012 were lost to the cap. In case-006 a curated conflict note made the reader decline | A D4 variant with an adaptive split (curated sections only while they outrank messages, or a raw-first fallback). Pre-register it and test on the holdout and on research histories |
| 2 | **Temporal retrieval** (date-anchored expansion, as-of filtering) | Mostly addressed by retrieval: D4 temporal 7/9 against D 2/9. Residual temporal misses are budget or multi-fact misses, not date logic | Lower priority on LongMemEval. Revisit on a benchmark with dense same-topic updates |
| 3 | **Evidence-aware supersession and legacy memory management** | case-029 was fixed by retrieving the newer statement, not by any supersession logic. In case-006 a recorded but unresolved conflict made the reader decline, which is evidence that conflict *presentation* matters | Keep for MemoryAgentBench FactConsolidation with refresh checkpoints. LongMemEval's update rubric accepts answers that mention both values |
| 4 | **Domain-adaptive curation** | Curated knowledge still rarely holds personal-chat answers. It contributed one misleading denominator and no measured benefit (D vs D0 in the pilot) | Test on research and software histories, where the curation prompts are in domain. LongMemEval cannot show the layer is unnecessary in production. Its value there is artifact provenance and status, which this benchmark does not measure |
| 5 | **Vector and hybrid retrieval** | The lexical ceiling is not yet binding. BM25 over condensed messages leads C. Remaining retrieval misses are budget and phrasing, not paraphrase. The query writer already does lexical expansion | Revisit only if lexical misses dominate on the holdout or on research histories. It would violate the stdlib-only runtime rule |
| 6 | **Graph memory** | No observed failure needed relations | Not justified by current evidence |
| 7 | **Active domain modeling** (glossary, aliases) | Query phrasing matters a lot (the 4-terms heuristic against agent queries), but here it was fixed by the agent, not a glossary | Test where a project vocabulary exists (AMA-Bench software subset, private research histories) |
| — | **Reader behaviour on rich evidence** (not architectural) | Hedging with full evidence, and one false-premise abstention lost under D4 | Control in the evaluation through repeated runs. Do not tune the reader to the benchmark |

Phase 3 tested hypothesis 1. The split mattered less than the per-session depth. See
[memory-allocation-phase3.md](memory-allocation-phase3.md).

**Recommended next phase.**

1. With approval, run the holdout plan in section 7: the 60-case core, about $15.
2. In parallel at no paid cost, run `find --ranked --per-session 3` on the repository's research-project benchmark questions to check exact path and ID lookups and research-style queries.
3. Pre-register and test hypothesis 1 (adaptive budget split) as the only architectural change. It is the failure mode the dev set points to.
4. Keep the defaults unchanged until steps 1 and 2 agree.
5. Add repeated runs (2–3 seeds per arm) for any claim near the noise floor. C against Cr already flips 4 of 50 verdicts.

## Reproduce

Data and outputs stay under the gitignored `work/longmemeval/`. The pilot directories are read-only. Restore write access only to regenerate them (`attrib -R work\longmemeval\s2\* /S`).

```
W=work/longmemeval
python -m evaluation.longmemeval.phase2 prepare $W/s2 $W/phase2/dev          # deterministic contexts + retrieval grid
python -m evaluation.longmemeval.phase2 queries $W/phase2/dev --workers 4    # D4 query writing (paid, cached)
python -m evaluation.longmemeval.phase2 run answer $W/phase2/dev --arms D4 D3 M Dr --workers 6
python -m evaluation.longmemeval.phase2 run judge  $W/phase2/dev --arms D4 D3 M Dr --workers 6
python -m evaluation.longmemeval.phase2 run answer $W/phase2/dev --arms D1 D2 Cr --workers 4
python -m evaluation.longmemeval.phase2 run judge  $W/phase2/dev --arms D1 D2 Cr --workers 4
python -m evaluation.longmemeval.phase2 metrics  $W/phase2/dev               # metrics.json: summary, comparisons, grid
python -m evaluation.longmemeval.phase2 analysis $W/phase2/dev               # analysis.json: failure stages, transitions
python -m evaluation.longmemeval.phase2 holdout $W/inputs/longmemeval_s_cleaned.json $W/phase2/holdout-manifest.json \
    --exclude $W/oracle/manifest.json $W/oracle2/manifest.json $W/s/manifest.json $W/s2/manifest.json \
              $W/s-minute/manifest.json --seed researchatlas-lme-phase2-holdout-20261210-v1 --quotas 8 7 5 14 12 9 5
# failures.py reproduced the frozen failures.json (JSON-equal) after the tombstone change; rerunning it now needs
# write access to the read-only s2 (it rewrites failures.json in place)
python -m unittest evaluation.longmemeval.test_pilot evaluation.longmemeval.test_phase2
python -m unittest discover -s tests
```

`run` is resumable. Each case directory under `phase2/dev/` keeps `contexts.json` (every arm's context, turns, query terms and retrieval time), `sensitivity.json` (the retrieval grid), `queries-D4.json`, and every answer and judge reply with usage. Configuration files record the models, rubric hash, isolation version and CLI version for every run.

## Limitations

- **Development set only.** The 50 cases informed the changes, including the header fix and the choice of D4. No holdout result exists.
- **One run per arm.** The C/Cr and D/Dr controls put run-to-run noise at about 1–4 verdicts in 50. Differences of that size are not interpretable.
- **Judge.** The judge is Sonnet with the official rubric text, not the official GPT-4o, so absolute scores are not comparable with published results.
- **Account context.** The CLI attaches the account email to every call, and this cannot be removed without an API key. Replies are scanned and redacted, but the context still reached prompts. It visibly changed 5 of 50 queries in the discarded first D4 batch. Its effect on answers was not measured beyond finding no leaked identifiers in them.
- **Single-shot query writer.** D4 does not model iterative agent search, and its queries depend on INDEX.md. Here INDEX.md came from research-scoped curation of personal chat, which led the writer astray once (case-039).
- **Domain.** LongMemEval is personal-assistant chat. It says nothing about artifact provenance, experiment status or code and data recovery, which are ResearchAtlas's purpose. The provenance signal measured here (citations to gold evidence) is a weak proxy.

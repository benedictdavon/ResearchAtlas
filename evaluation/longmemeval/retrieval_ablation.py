"""Deterministic retrieval ablation: session-level `find` hits against message-level hits.

Production `find_sessions` returns one best line per session, so a session holding several relevant messages
contributes one. The message-level variant keeps D0's query terms, match rule (every term a substring of one
message) and 20 KB budget, and changes only the granularity of hits. Two further variants separate the query
heuristic and the ranking from the corpus: the four rarest in-corpus question terms instead of the four longest
under the same AND rule, and BM25 over the same condensed messages. No model is called. Gold labels are read
after retrieval.

    python -m evaluation.longmemeval.retrieval_ablation work/longmemeval/s2
"""

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

from .atlas import TURN_HEADING
from .data import BUDGET, assert_not_frozen, bm25, fit, read, words


def messages(home, metadata):
    """(citation, lowercased text, rendered text) for every mapped message in the condensed sessions."""
    rows = []
    for path in sorted((home / "work/sessions").glob("*.md")):
        lines = path.read_text(encoding="utf-8").split("\n")
        starts = [i + 1 for i, text in enumerate(lines) if TURN_HEADING.match(text)]
        mapping = metadata["messages"].get(path.name, {})
        for start, end in zip(starts, [*starts[1:], len(lines) + 1], strict=True):
            cid = mapping.get(str(start))
            if cid:
                body = "\n".join(lines[start - 1 : end - 1]).strip()
                rows.append((cid, body.lower(), f"[{cid}] {body}"))
    return rows


def query_terms(question, rows=None):
    """D0's harness rule (longest four terms), or with `rows` the four rarest terms that occur in the case corpus."""
    candidates = list(dict.fromkeys(words(question)))
    if rows is None:
        return sorted(candidates, key=lambda term: (-len(term), candidates.index(term)))[:4]
    df = {term: sum(term in low for _, low, _ in rows) for term in candidates}
    return sorted((term for term in candidates if df[term]), key=lambda term: (df[term], candidates.index(term)))[:4]


def message_level(home, metadata, question, rare=False):
    rows = messages(home, metadata)
    terms = query_terms(question, rows if rare else None)
    searches = [terms[:2], *([term] for term in terms)] if terms else []
    ranked = {}
    for search in searches:
        hits = [
            (sum(low.count(w) for w in search), cid, text) for cid, low, text in rows if all(w in low for w in search)
        ]
        # Keep D0's search order; rank inside each search by term frequency.
        for _, cid, text in sorted(hits, key=lambda hit: -hit[0]):
            ranked.setdefault(cid, text)
    chosen = fit(((text, cid) for cid, text in ranked.items()), BUDGET)
    return [cid for _, cid in chosen]


def message_bm25(home, metadata, question):
    """Same condensed messages and budget as message-level find, ranked by BM25 instead of AND-substring."""
    rows = messages(home, metadata)
    values = [[SimpleNamespace(text=low, cid=cid, rendered=text)] for cid, low, text in rows]
    chosen = fit(((value[0].rendered, value[0].cid) for value in bm25(question, values)), BUDGET)
    return [cid for _, cid in chosen]


def recall(found, gold):
    return len(set(found) & set(gold)) / len(gold) if gold else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    out = defaultdict(lambda: defaultdict(list))
    chosen_terms = {}
    assert_not_frozen(args.run)
    for case in sorted(args.run.glob("case-*")):
        ref = read(case / "reference.json")
        gold = ref["eligible_turns"]
        if not gold:
            continue
        contexts = read(case / "contexts.json")
        home, metadata, question = case / "atlas", read(case / "atlas.json"), read(case / "question.json")["text"]
        variants = {
            "C bm25 rounds": contexts["C"]["turns"],
            "D0 find (session hits)": contexts["D0"]["turns"],
            "D0 find (message hits)": message_level(home, metadata, question),
            "find (message hits, rarest 4 terms)": message_level(home, metadata, question, rare=True),
            "bm25 condensed messages": message_bm25(home, metadata, question),
        }
        chosen_terms[case.name] = {
            "stratum": ref["stratum"],
            "longest": query_terms(question),
            "rarest": query_terms(question, messages(home, metadata)),
        }
        for name, found in variants.items():
            r = recall(found, gold)
            out[name]["recall"].append(r)
            out[name]["all"].append(r == 1)
            out[name]["by_stratum"].append((ref["stratum"], r))
    summary = {}
    for name, values in out.items():
        strata = defaultdict(list)
        for stratum, r in values["by_stratum"]:
            strata[stratum].append(r)
        summary[name] = {
            "cases": len(values["recall"]),
            "turn_recall": round(statistics.mean(values["recall"]), 3),
            "all_gold_turns": round(statistics.mean(values["all"]), 3),
            "by_stratum": {k: round(statistics.mean(v), 3) for k, v in sorted(strata.items())},
        }
    report = {"summary": summary, "query_terms": chosen_terms}
    (args.run / "retrieval-ablation.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()

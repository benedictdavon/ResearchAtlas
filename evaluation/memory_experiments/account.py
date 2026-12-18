"""Reader payloads and historical usage. Excludes provider-added framing from offline counts."""

import gzip
import json
import sys

from evaluation.amabench import __main__ as ama
from evaluation.longmemeval import phase3
from evaluation.longmemeval.data import read, write
from evaluation.longmemeval.phase2 import token_sum
from evaluation.memorycode import __main__ as mc

from .baseline import ROOT, A, L, M, P

ARMS = {
    L: "D8 D9 routedTime5000 routedTime10000 routedTime20000 datedTime20000 derived20000",
    A: "R9n C F reserve20000 focus20000 hybrid ledger",
    M: "R9 K F priority20000 sentences20000 sentences10000 rules20000 ordered10000",
}


def payload(d, key, arm, text):
    if d.parent == L:
        return phase3.ANSWER_SYSTEM, phase3.prompt_text(read(d / "question.json"), text)
    info = read(d / "case.json")
    if d.parent == A:
        q = next(q for q in info["questions"] if q["uuid"] == key)
        return ama.ANSWER_SYSTEM, ama.answer_prompt(info, q, text)
    task = next(t for t in info["tasks"] if str(t["index"]) == key)
    return mc.preamble(info["context"]), mc.task_prompt(info["context"], arm, text, task["text"])


def main():
    out = ROOT / sys.argv[1]
    usage = {}
    with gzip.open(out / "requests.gz", "xt", encoding="utf8") as stream:
        for p, arms in ARMS.items():
            label = p.parent.name
            usage[label] = {}

            def add(stage, source, label=label):
                calls = usage[label].setdefault(stage, [])
                u = source["usage"]
                calls.append([token_sum(u), u["output_tokens"], source["elapsed_ms"]])

            for case in sorted((out / label).glob("case-*")):
                d = p / case.name
                home = d / ("atlas-native" if p == A else "atlas")
                for call in sorted((home / "curation-calls").glob("*.json")):
                    add("curation", read(call))
                with gzip.open(case / "contexts.gz", "rt", encoding="utf8") as f:
                    tasks = json.load(f)
                for key, variants in tasks.items():
                    if p == L:
                        query = L.parent / "phase2/holdout100" / d.name / "queries-D4.json"
                        reader = phase3.locate(P, dict(case=d.name), "D9", "answer")
                        judge = phase3.locate(P, dict(case=d.name), "D9", "judge")
                    else:
                        arm = "R9n" if p == A else "R9"
                        query = d / f"queries{'-native' if p == A else ''}-{key}.json"
                        reader = d / f"answer-{arm}-{key}.json"
                        judge = d / f"judge-{arm}-{key}.json"
                    add("query", read(query))
                    add("reader", read(reader))
                    if p != M:
                        add("judge", read(judge))
                    for arm in arms.split():
                        text = variants[arm]["context"]
                        stream.write(
                            json.dumps([label + "/" + d.name, key, arm, text, *payload(d, key, arm, text)]) + "\n"
                        )
    write(out / "usage.json", usage)


if __name__ == "__main__":
    main()

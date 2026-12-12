"""Rebuild only public development inputs. Always write to a new tree."""

import hashlib
import platform
import re
import shutil
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from evaluation.amabench import __main__ as ama
from evaluation.longmemeval import atlas, phase3
from evaluation.longmemeval.data import digest, isolate, read, write
from evaluation.memorycode import __main__ as mc
from evaluation.replay import atlas_context

ROOT = Path("work/memory_experiments")
L = Path("work/longmemeval/holdout100")
P = L.parent / "phase3/holdout100"
A = Path("work/amabench/pilot")
M = Path("work/memorycode/pilot")
DATA = M.parent / "upstream/MemoryCode/dataset"
LM = L.parent / "inputs/longmemeval_s_cleaned.json"
AM = A.parent / "data/open_end_qa_set.jsonl"


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def freeze(out):
    if out.parent.resolve() != ROOT.resolve() or out.name in ("..", "."):
        raise ValueError("invalid experiment name")
    out.mkdir(parents=True, exist_ok=False)
    paths = [
        p
        for d in ("atlaslib", "evaluation", "tests", "docs/prompts")
        for p in Path(d).rglob("*")
        if p.suffix in (".py", ".md", ".toml")
    ]
    paths.append(Path("atlas.py"))
    write(
        out / "freeze.json",
        dict(
            files={p.as_posix(): digest(p) for p in sorted(paths)},
            python=sys.version,
            os=platform.platform(),
            head=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            seed="ra-memory-v1",
            budget=20000,
        ),
    )
    (out / "tree.diff").write_bytes(
        subprocess.check_output(["git", "diff", "HEAD", "--", "atlaslib", "evaluation", "tests", "docs/prompts"])
    )


def jobs(out):
    manifests = {d: read(d / "manifest.json") for d in (L, A, M)}
    hashes = [digest(LM), digest(AM), sha("".join(digest(p) for p in sorted(DATA.glob("dialogue_*.json"))))]
    if hashes != [manifests[L]["dataset_sha256"], manifests[A]["dataset_sha256"], manifests[M]["dataset_files_sha256"]]:
        raise ValueError(hashes)
    write(out / "datasets.json", hashes)
    for d, count, field in [(M, 35, "dialogue"), (A, 50, "episode_id"), (L, 100, "id")]:
        cases = manifests[d]["cases"]
        if (
            len(cases) != count
            or len({x[field] for x in cases}) != count
            or [x["case"] for x in cases] != [f"case-{i + 1:03}" for i in range(count)]
        ):
            raise ValueError("invalid development manifest")
        if d == L:
            rows = {r["question_id"]: r for r in read(LM)}
        for c in cases:
            yield out, d, c["case"], isolate(rows[c[field]])[0] if d == L else None


def normalized(text):
    return re.sub(r"\s", "", re.sub(r"(?m)^(\[codex_[\da-f-]+):\d+\]", r"\1]", text))


def rebuild(job):
    out, d, name, turns = job
    src = d / name
    dest = out / d.parent.name / name
    old = read(((P if d == L else d) / name) / "contexts.json")
    results = {}

    def check(key, arm, new):
        before = (old[key] if key else old)[arm]
        text = new["context"]
        if before.get("turns") != new.get("turns"):
            raise ValueError((name, arm, "order"))
        results[key + arm] = [sha(text), sha(before["context"]), len(text.encode()), len(before["context"].encode())]
        if text != before["context"]:
            if d != A or normalized(text) != normalized(before["context"]):
                raise ValueError((name, arm, "unexplained historical drift"))
            write(dest / f"drift-{key}{arm}.json", dict(old=before["context"], new=text))

    def copy(home, meta, expected):
        if meta["ids"] != expected["ids"]:
            raise ValueError((home, "id drift"))
        k = src / home.name / "projects/case/knowledge"
        if k.exists():
            shutil.copytree(k, home / "projects/case/knowledge")
        elif d != A or not any(
            r["case"] == name and home.name == "atlas-" + r["mapping"]
            for r in read(Path("work/phase4/ama-curation-refusals.json"))["refusals"]
        ):
            raise ValueError("unexplained missing curation")
        write(home / "meta.json", meta)
        return len(meta["ids"])

    n = 0
    if d == L:
        home = dest / "atlas"
        meta = atlas.ingest(home, turns)
        n += copy(home, meta, read(src / "atlas.json"))
        for arm in ("D8", "D9"):
            check(
                "", arm, phase3.assemble(home, read(home / "meta.json"), old[arm]["query_terms"], phase3.POLICIES[arm])
            )
    else:
        info = read(src / "case.json")
        for suffix, mapping in ama.MAPPINGS.items() if d == A else [("", "")]:
            tag = "-" + mapping if mapping else ""
            home = dest / ("atlas" + tag)
            if d == A:
                meta = ama.ingest(home, info["task"], read(src / "steps.json"), mapping)
                expected = info["atlas"][mapping]
            else:
                meta = mc.ingest(
                    home, dict(context=info["context"], sessions=[dict(text=t) for t in read(src / "sessions.json")])
                )
                expected = info["atlas"]
            n += copy(home, meta, expected)
            for key in old:
                searches = read(src / f"queries{tag}-{key}.json")["queries"]
                for arm in ("8", "9"):
                    check(key, "R" + arm + suffix, atlas_context(home, searches, phase3.POLICIES["D" + arm]))
                if d == M:
                    check(key, "K", dict(context=mc.knowledge_only(home)))
    write(dest / "parity.json", results)
    return n, len(results), sum(a != b for a, b, *_ in results.values())


def main():
    out = ROOT / sys.argv[1]
    freeze(out)
    with ProcessPoolExecutor(5) as pool:
        counts = []
        for row in pool.map(rebuild, jobs(out)):
            counts.append(row)
            if len(counts) % 10 == 0:
                print(len(counts), list(map(sum, zip(*counts, strict=True))), flush=True)
    totals = list(map(sum, zip(*counts, strict=True)))
    write(out / "counts.json", totals)
    print(totals)


if __name__ == "__main__":
    main()

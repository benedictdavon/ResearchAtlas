"""Shared pieces of the agent-memory benchmark harnesses (AMA-Bench, MemoryCode): Codex rollout records, curation
replay with the production prompts, ranked context assembly with the Phase 3 allocation policies, query parsing and a
worker pool. The LongMemEval harness keeps its own frozen copies (protocol v4)."""

import hashlib
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from atlaslib.core import read_jsonl
from atlaslib.find import rank_knowledge, search_sessions

from .longmemeval.atlas import CITE, CLAIM_CITE, DIGEST_TASK, FILE, LIMITS, PROMPTS, claim_task, file_bytes
from .longmemeval.data import BUDGET, read, words, write
from .longmemeval.models import ANSWER, ISOLATION, REDACTED
from .longmemeval.phase2 import fuse, section_at
from .longmemeval.phase3 import allocate, size

MAX_QUERIES = 3


def message(role, text):
    part = "input_text" if role == "user" else "output_text"
    return {"type": "message", "role": role, "phase": "final_answer", "content": [{"type": part, "text": text}]}


def item(stamp, payload):
    return {"type": "response_item", "timestamp": stamp, "payload": payload}


def write_config(home, raw, cwd):
    """config.toml for a case-local atlas home over Codex rollouts in `raw` (the LongMemEval harness layout)."""
    raw, cwd = raw.resolve(), Path(cwd).resolve().as_posix()
    (home / "config.toml").write_text(
        f"[sources]\ncodex_sessions = {json.dumps(raw.as_posix(), ensure_ascii=False)}\n"
        f'[project]\nname = "case"\nwork_dir = "work"\nknowledge_dir = "projects/case/knowledge"\n'
        f"roots = [{json.dumps(cwd, ensure_ascii=False)}]\ncwd_also = []\nexclude_cwd = []\n"
        f"[paths]\nroots = [{json.dumps(cwd, ensure_ascii=False)}]\nverify_timeout_s = 5\nmax_session_ids = 20\n"
        "[limits]\n"
        + "".join(f"{key} = {value}\n" for key, value in LIMITS.items())
        + "[knowledge]\nnew_path_min_sessions = 2\n",
        encoding="utf-8",
    )


def curate_one(home, ids, model, context):
    """The production curation prompts (docs/prompts) through text I/O, as the LongMemEval harness replays them."""
    directory = home / "projects/case/knowledge"
    result_path = home / "curation.json"
    index = sorted(read_jsonl(home / "work/sessions.jsonl"), key=lambda r: r["start"] or "")
    sources = [
        (r["short_id"], (home / r["condensed_path"]).read_text(encoding="utf-8")) for r in index if r["condensed_path"]
    ]
    report = (home / "refresh.txt").read_text(encoding="utf-8")
    # A legacy cache without provenance remains readable by historical metrics only.
    identity = [
        ANSWER,
        ISOLATION,
        "low",
        "0.80",
        context,
        ids,
        sources,
        report,
        [(p.name, hashlib.sha256(p.read_bytes()).hexdigest()) for p in sorted(PROMPTS.glob("*.md"))],
        [
            hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (
                Path(__file__),
                Path(__file__).parent / "longmemeval/models.py",
                Path(__file__).parent / "longmemeval/atlas.py",
            )
        ],
    ]
    fingerprint = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()

    def cached(path):
        value = read(path)
        if value.get("input_sha256") != fingerprint:
            raise ValueError("unverified or changed curation inputs; use a new run directory")
        return value

    if result_path.exists():
        previous = cached(result_path)
        if previous.get("outputs") != {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.glob("*.md")
        }:
            raise ValueError("changed curation outputs")
        return previous
    calls, flags = [], []

    def run(stage, system, content):
        key = home / "curation-calls" / f"{stage}.json"
        prompt = hashlib.sha256(json.dumps([system, content]).encode()).hexdigest()
        if key.exists():
            response = cached(key)
            if response.get("prompt_sha256") != prompt:
                raise ValueError("curation stage input changed")
        else:
            response = dict(model(system, content), input_sha256=fingerprint, prompt_sha256=prompt)
            write(key, response)
        calls.append(
            {
                "stage": stage,
                "usage": response["usage"],
                "cost_usd": response["cost_usd"],
                "elapsed_ms": response["elapsed_ms"],
            }
        )
        return response["result"]

    history = "\n\n".join(text for _, text in sources)
    if len(sources) > 10 or len(history.encode("utf-8")) > 300_000:
        batches, current, used = [], [], 0
        for short, text in sources:
            nbytes = len(text.encode("utf-8"))
            if current and used + nbytes > 300_000:
                batches.append(current)
                current, used = [], 0
            current.append((short, text))
            used += nbytes
        if current:
            batches.append(current)
        claim_prompt = (PROMPTS / "claim-extraction.md").read_text(encoding="utf-8")
        claims = []
        for n, batch in enumerate(batches, 1):
            names = [f"work/case/sessions/codex_{short}.md" for short, _ in batch]
            content = "\n\n".join(f"=== {name} ===\n{text}" for name, (_, text) in zip(names, batch, strict=True))
            text = run(f"claims-{n}", claim_prompt + claim_task(n, names), content)
            if "# Claims" not in text or not CLAIM_CITE.search(text):
                flags.append(f"claims-{n}: no claims header or no session citation")
            claims.append(text)
        history = "\n\n".join(claims)
        if len(batches) >= 3:
            history = run("digest", (PROMPTS / "digest.md").read_text(encoding="utf-8") + DIGEST_TASK, history)
    prompt = (PROMPTS / "initial-build.md").read_text(encoding="utf-8")
    output = run(
        "initial-build",
        context + prompt,
        f"=== Refresh report ===\n{report}\n=== Historical input ===\n{history}",
    )
    files = dict(FILE.findall(output))
    if "INDEX.md" not in files or not files["INDEX.md"].strip():
        raise ValueError("curator did not return an INDEX.md file")
    directory.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (directory / name).write_text(text.rstrip() + "\n", encoding="utf-8")
    result = {
        "input_sha256": fingerprint,
        "outputs": {name: hashlib.sha256((directory / name).read_bytes()).hexdigest() for name in files},
        "calls": calls,
        "flags": flags,
        "files": sorted(files),
        "bytes": file_bytes(directory),
        "citations": sorted(set(CITE.findall(output)) & ids.keys()),
        "unknown_citations": sorted(set(CITE.findall(output)) - ids.keys()),
    }
    write(result_path, result)
    return result


def empty_dir(out):
    directory = (out.parent / "inference-empty").resolve()
    directory.mkdir(exist_ok=True)
    return directory


def index_text(home):
    path = home / "projects/case/knowledge/INDEX.md"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    return text if len(text.encode("utf-8")) <= 4000 else ""


def parse_queries(text):
    text = text.replace(REDACTED, " ")
    lines = [re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", line).strip().strip('"`') for line in text.splitlines()]
    return [words(line) for line in lines if words(line)][:MAX_QUERIES]


def atlas_context(home, searches, policy):
    """D8/D9-style context from the CLI's ranked search: messages and knowledge sections fused across queries."""
    start = time.perf_counter()
    sdir, kdir = home / "work/sessions", home / "projects/case/knowledge"
    curated_layer = policy["kind"] != "transcript-only"
    session_lists, knowledge_lists = [], []
    for search in searches:
        hits = search_sessions(sdir, search, home, ranked=True, per_session=policy.get("per_session", 3))
        session_lists.append([(rel, n) for _, rel, _, _, lines in hits for _, n, _ in lines])
        if curated_layer:
            knowledge_lists.append([(rel, line) for _, rel, line, _, _ in rank_knowledge(kdir, search, home)])

    def merge(lists):
        return fuse(lists) if len(searches) > 1 else list(dict.fromkeys(k for x in lists for k in x))

    messages = {}
    for rel, line in merge(session_lists):
        number, body = section_at(home, rel, line, sdir)
        messages.setdefault((rel, number), f"[{Path(rel).stem}:{number}] {body}")
    curated = []
    if curated_layer:
        index = index_text(home)
        curated = [("=== ResearchAtlas INDEX.md ===\n" + index, "INDEX")] if index else []
        for rel, line in merge(knowledge_lists):
            _, body = section_at(home, rel, line, sdir)
            curated.append((f"=== {Path(rel).name}:{line} ===\n{body}", f"{rel}:{line}"))
    curated_rows, raw = allocate(curated, [(text, key) for key, text in messages.items()], BUDGET, policy)
    raw.sort(key=lambda row: (row[1][0], row[1][1]))
    return {
        "context": "\n\n".join(text for text, _ in [*curated_rows, *raw]),
        "curated_bytes": size(curated_rows),
        "transcript_bytes": size(raw),
        "retrieval_ms": 1000 * (time.perf_counter() - start),
    }


def pool_run(workers, jobs, fn, log):
    failures, started = [], time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fn, *job): job for job in jobs}
        for future in as_completed(futures):
            if error := future.exception():
                job = futures[future]
                failures.append(
                    {"job": str(job[0].get("case") if isinstance(job[0], dict) else job[0]), "error": str(error)[:500]}
                )
                print(f"ERROR {failures[-1]}", file=sys.stderr, flush=True)
    write(log, {"elapsed_s": time.perf_counter() - started, "jobs": len(jobs), "failures": failures})
    print(json.dumps({"jobs": len(jobs), "failures": len(failures)}))
    if failures:
        raise SystemExit(1)

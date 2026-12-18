"""On-demand lookup in synthetic public Codex exports only."""

import json
import re
from collections import defaultdict

from atlaslib.find import BM25, query_tokens, tokens
from evaluation.longmemeval.data import digest, fit, words


def pairs(events):
    calls, results = defaultdict(list), defaultdict(list)
    for event in events:
        if event.get("type") != "response_item":
            continue
        p = event["payload"]
        if p.get("type") == "function_call":
            calls[p["call_id"]].append(p)
        elif p.get("type") == "function_call_output":
            results[p["call_id"]].append(p["output"])
    if set(calls) != set(results):
        raise ValueError("unpaired output")
    for key, items in calls.items():
        if not key or len(items) != 1 or len(results[key]) != 1:
            raise ValueError("ambiguous call")
        yield items[0], results[key][0]


def load_steps(home, ids):
    steps = {}
    sources = {}
    for path in sorted((home / "raw").glob("rollout-*.jsonl")):
        pin = digest(path)
        events = [json.loads(line) for line in path.read_bytes().splitlines()]
        meta = events[0]["payload"]
        session = meta["id"]
        if (
            session[:13] not in ids
            or path.name != f"rollout-{session}.jsonl"
            or meta["cwd"] != (home.resolve() / "project").as_posix()
            or digest(path) != pin
        ):
            raise ValueError("wrong or changed source")
        for call, result in pairs(events):
            if call["name"] != "exec_command":
                raise ValueError("unexpected tool")
            header, action = json.loads(call["arguments"])["cmd"].split(": ", 1)
            n = int(header.removeprefix("step "))
            if n in steps:
                raise ValueError("duplicate step")
            steps[n] = (action, result)
            sources[n] = (session, call["call_id"], pin, len(result.encode()))
    return steps, sources


def requested(text):
    ids = set()
    for m in re.finditer(
        r"\b(?:steps?|turns?)\s*#?(\d+)\b(?:\s*(to|through|[-\u2013]|and)\s*(?:(?:step|turn)\s*)?(\d+)\b)?",
        re.sub(r"```.*?```", "", text.lower(), flags=re.S),
    ):
        a = int(m[1])
        ids.add(a)
        if m[3]:
            b = int(m[3])
            ids.add(b)
            if (m[2] != "and" or "between" in text.lower()[max(0, m.start() - 12) : m.start()]) and 0 < b - a < 500:
                ids.update(range(a, b + 1))
    return ids


def clip(text, limit):
    raw = text.encode()
    if len(raw) <= limit:
        return text
    if limit < 24:
        return "[omitted]" if limit >= 9 else ""
    half = (limit - 16) // 2
    return raw[:half].decode(errors="ignore") + "\n[omitted]\n" + raw[-half:].decode(errors="ignore")


def select(steps, question, cap, limit=None, group=1, priority=False, neighbor=False, compact=False):
    wanted = requested(question) if priority else set()
    rows = []
    ids = sorted(steps)
    for i in range(0, len(ids), group):
        keys = ids[i : i + group]
        parts = []
        for n in keys:
            action, result = steps[n]
            s = f"Step {n}:\nAction: {action}"
            if limit != 0:
                bound = limit
                if compact and n not in wanted:
                    bound = 512
                s += "\nObservation: " + (clip(result, bound) if bound else result)
            parts.append(s)
        rows.append(("\n\n".join(parts), keys))
    index = BM25([tokens(t) for t, _ in rows])
    terms = query_tokens(words(question))

    def score(i):
        n = rows[i][1][0]
        return (
            index.score(i, terms) + 100000 * (n in wanted) + 50000 * (neighbor and (n + 1 in wanted or n - 1 in wanted))
        )

    ranked = sorted([(score(i), i) for i in range(len(rows))], key=lambda pair: -pair[0])
    chosen = fit([rows[i] for s, i in ranked if s], cap)
    chosen.sort(key=lambda r: r[1])
    return (
        "\n\n".join(t for t, _ in chosen),
        [k for _, keys in chosen for k in keys],
        [rows[i][1][0] for s, i in ranked if s],
    )


def focus(steps, question, cap):
    """For precise lookups return a local window. Share space across oversized ranges."""
    wanted = requested(question)
    if not wanted or not wanted.issubset(steps):
        text, ids, _ = select(steps, question, cap)
        return text, ids

    def render(n, budget):
        action, output = steps[n]
        head = f"Step {n}:\nAction: "
        if len(head.encode()) + 40 > budget:
            return ""
        limit = budget - len(head.encode()) - 16
        action = clip(action, max(limit // 2, limit - len(output.encode())))
        return head + action + "\nObservation: " + clip(output, limit - len(action.encode()))

    chosen = {}
    remaining = cap
    for n in sorted(wanted, key=lambda k: sum(len(t.encode()) for t in steps[k])):
        share = remaining // (len(wanted) - len(chosen))
        s = render(n, share - 2)
        if not s:
            break
        remaining -= len(s.encode()) + 2
        chosen[n] = s
    near = {n + i for n in wanted for i in (-1, 1)} & steps.keys() - wanted
    for n in sorted(near):
        s = render(n, min(remaining - 2, 3000))
        if s:
            chosen[n] = s
            remaining -= len(s.encode()) + 2
    return "\n\n".join(chosen[n] for n in sorted(chosen)), sorted(chosen)


def ledger(steps, question, cap):
    """Reserve exact requested pairs, then an action timeline, then upgrade ranked outputs."""
    wanted = requested(question)
    _, _, order = select(steps, question, cap, priority=True)
    chosen = {}
    remaining = cap

    def put(n, body):
        nonlocal remaining
        cost = len(body.encode()) + 2
        if n in chosen:
            cost -= len(chosen[n].encode()) + 2
        if cost > remaining:
            return False
        remaining -= cost
        chosen[n] = body
        return True

    def full(n):
        action, result = steps[n]
        return f"Step {n}:\nAction: {action}\nObservation: {result}"

    for n in sorted(wanted):
        if n not in steps or not put(n, full(n)):
            return focus(steps, question, cap)
    allowance = remaining // 2
    for n in sorted(steps.keys() - wanted):
        action, _ = steps[n]
        limit = min(240, max(32, allowance // (len(steps) - len(wanted)) - 32))
        put(n, f"Step {n}:\nAction: {clip(action, limit)}")
    for n in order:
        if n not in wanted:
            put(n, full(n))
    return "\n\n".join(chosen[n] for n in sorted(chosen)), sorted(chosen)

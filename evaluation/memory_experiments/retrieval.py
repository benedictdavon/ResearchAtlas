"""Label-free evidence selection. Inputs are scoped to one public history."""

import re
from collections import defaultdict
from datetime import timedelta

from atlaslib.find import BM25, query_tokens, tokens
from evaluation.longmemeval.data import date, fit, words
from evaluation.longmemeval.phase3 import allocate, chronological

FOLLOW = re.compile(
    r"\b(?:you (?:told|said|mentioned|wrote|recommended|suggested)|previous (?:chat|conversation)|"
    r"remind me|your (?:advice|answer|recommendation))\b",
    re.I,
)
MULTI = re.compile(r"\b(?:how many|total|before|after|earlier|first|compare|between|which|how long)\b", re.I)


def history_rows(home, meta):
    rows = {}
    for filename, mapping in sorted(meta["messages"].items()):
        lines = (home / "work/sessions" / filename).read_text(encoding="utf8").split("\n")
        starts = sorted(map(int, mapping))
        for n, end in zip(starts, starts[1:] + [len(lines) + 1], strict=True):
            cid = mapping[str(n)]
            rows[cid] = f"[{cid}] " + "\n".join(lines[n - 1 : end - 1]).strip()
    return rows


def anchor(question):
    match = re.search(
        r"\b(\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten) (days?|weeks?) ago\b", question["text"].lower()
    )
    if not match:
        return ""
    num, unit = match.groups()
    count = int(num) if num.isdigit() else "_ one two three four five six seven eight nine ten".split().index(num)
    return str(date(question["date"]).date() - timedelta(days=count * (7 if unit.startswith("week") else 1)))


def rank(rows, question, searches):
    ids = sorted(rows)
    index = BM25([tokens(rows[k].partition("\n")[2]) for k in ids])
    scores = []
    for query in searches:
        terms = query_tokens(query)
        values = [index.score(i, terms) for i in range(len(ids))]
        peak = max(values, default=0) or 1
        scores.append([v / peak for v in values])
    return {k: [s[i] for s in scores] for i, k in enumerate(ids)}


def prioritize(rows, question, scores, role=True, propagate=True, dates=True, temporal=False):
    # Preserve direct matches, spread some weight to neighboring turns within each session.
    previous = FOLLOW.search(question["text"])
    target = anchor(question) if dates else ""
    weights = {k: max(v, default=0) + 0.35 * sum(v) for k, v in scores.items()}
    peaks = defaultdict(float)
    for k, w in weights.items():
        session = k.split(".")[0]
        peaks[session] = max(peaks[session], w)
    priorities = {}
    for k, w in weights.items():
        session, pos = k.split(".")
        heading = rows[k].partition("\n")[0]
        if propagate:
            near = max(weights.get(f"{session}.{int(pos) + i}", 0) for i in (-2, -1, 1, 2))
            w += 0.42 * near + 0.30 * peaks[session]
        if target and target in heading:
            w += 2
        if temporal and re.search(
            r"\b(?:recent\w*|when|earliest|latest|how long|how many days|first|last)\b", question["text"], re.I
        ):
            if re.search(
                r"\b(?:last|this|next|past|\d+)\s+(?:day|week|month|year)s?\b|\b(?:since|yesterday|today|tomorrow)\b",
                rows[k],
                re.I,
            ):
                w += 0.48
        if role and ((" USER" in heading) == bool(previous)):
            w *= 0.22
        if w:
            priorities[k] = w
    return [(rows[k], k) for k in sorted(priorities, key=lambda k: (-priorities[k], k))]


def contexts(rows, question, queries, legacy, notes, cap):
    def pack(ranked, share):
        cur, raw = (
            allocate(notes, ranked, cap, dict(kind="reassign", curated_share=share))
            if share
            else ([], fit(ranked, cap))
        )
        raw = chronological(raw)
        return "\n\n".join(t for t, _ in cur + raw), [k for _, k in raw]

    for pct in (0, 10, 25, 50):
        yield f"fixed{pct}", pack(legacy, pct / 100)
    adaptive = 0.1 if MULTI.search(question["text"]) else 0.25
    yield "adaptive", pack(legacy, adaptive)
    scores = rank(rows, question, [words(question["text"]), *queries])
    plain = {k: v[:1] for k, v in scores.items()}
    extra = []
    for term in words(question["text"]):
        if len(term) > 3:
            extra.extend(
                [
                    term.removesuffix("s") if term.endswith("s") else term + "s",
                    term.removesuffix("ed").removesuffix("ing"),
                ]
            )
    if re.search(r"\bhow long\b", question["text"], re.I):
        extra.extend("started duration days weeks months years since".split())
    variants = rank(rows, question, [extra])
    derived = {k: v + variants[k] for k, v in plain.items()}
    yield "derived", pack(prioritize(rows, question, derived, temporal=True), 0)
    for name, values, role, spread, dates in [
        ("literal", plain, False, False, False),
        ("speaker", plain, True, False, False),
        ("local", plain, True, True, False),
        ("dated", plain, True, True, True),
        ("expanded", scores, False, False, False),
        ("routed", scores, True, True, True),
    ]:
        if dates:
            timed = prioritize(rows, question, values, temporal=True)
            yield name + "Time", pack(timed, 0)
        ordered = prioritize(rows, question, values, role, spread, dates)
        yield name, pack(ordered, 0)
        if dates:
            yield name + "Notes", pack(ordered, adaptive)

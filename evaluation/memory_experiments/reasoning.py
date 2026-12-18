"""Development-only reader aids. No access to reference data or saved queries."""

import re
from datetime import date, timedelta

from atlaslib.find import query_tokens, tokens
from evaluation.longmemeval.data import fit, words
from evaluation.longmemeval.phase3 import chronological

from . import observations as obs
from . import retrieval as ret

TIME = re.compile(r"\b(?:most recent\w*|latest|earliest|how long|when|first|last|ago|before|after)\b", re.I)
DAY = re.compile(r"\b(yesterday|today|tomorrow|(\d{1,3}|one|two|three|four|five|six|seven) (days?|weeks?) ago)\b", re.I)
UNITS = "day days week weeks month months year years ago".split()


def local(rows, question, plural=True, units=True):
    """Expand inflections and time units without a secondary model."""
    terms = words(question["text"])
    extra = []
    for word in terms:
        if len(word) > 3:
            extra.extend(
                [
                    word.removesuffix("s") if word.endswith("s") else word + "s",
                    word.removesuffix("ed").removesuffix("ing"),
                ]
            )
            if plural and word.endswith(("sses", "shes", "ches", "xes", "zes")):
                extra.append(word[:-2])
            if plural and word.endswith("ies"):
                extra.append(word[:-3] + "y")
    if re.search(r"\bhow long\b", question["text"], re.I):
        extra.extend("started duration days weeks months years since".split())
    if units and TIME.search(question["text"]):
        extra.extend(UNITS)
    scores = ret.rank(rows, question, [terms, extra])
    return ret.prioritize(rows, question, scores, temporal=True)


def conversation(ranked, cap, lead=0):
    pool = fit(ranked, cap)
    first = fit(pool, lead) if lead else []
    front = {k for _, k in first}
    chosen = chronological(first) + chronological([row for row in pool if row[1] not in front])
    return "\n\n".join(t for t, _ in chosen), [k for _, k in chosen]


def calendar(text):
    """Only attach day arithmetic to actual source headings. Preserve raw text and reference dates."""

    def shift(m):
        day = date.fromisoformat(m[2])
        hints = {}
        for hit in DAY.finditer(m[3]):
            phrase, count, unit = hit.groups()
            if count:
                n = (
                    int(count)
                    if count.isdecimal()
                    else "_ one two three four five six seven".split().index(count.lower())
                )
                delta = -n * (7 if unit.lower().startswith("week") else 1)
            else:
                delta = {"yesterday": -1, "today": 0, "tomorrow": 1}[phrase.lower()]
            hints[phrase.lower()] = str(day + timedelta(days=delta))
        return (
            m[1]
            + (" | relative to message: " + ", ".join(f"{k}={v}" for k, v in hints.items()) if hints else "")
            + "\n"
            + m[3]
        )

    return re.sub(
        r"(?ms)^(\[S\d+\.\d+\] ### (\d{4}-\d\d-\d\d) \d\d:\d\d USER)\n(.*?)(?=\n\n\[S\d+\.\d+\] ### |\Z)", shift, text
    )


def advice(question, trajectory):
    """Short reader protocol. Only choose instructions by question intent."""
    if trajectory:
        lines = [
            "Trace the relevant actions to their actual results. Distinguish attempts, errors and "
            "successes. Excerpts marked [omitted] have gaps."
        ]
        if re.search(r"\b(?:before|first|last|led|why|how|precondition\w*|sequence|earl\w*)\b", question, re.I):
            lines.append(
                "Check earlier prerequisites, first discovery versus later reuse, and the final state. "
                "Support each necessary link with its step."
            )
        if re.search(r"\b(?:count|many|between|gap|consecutive|range)\b", question, re.I):
            lines.append(
                "List the relevant indices privately. State endpoints for ranges and distinguish "
                "intervening actions from the index difference."
            )
    else:
        lines = [
            "Check all relevant dated statements privately. Separate reported events from plans and "
            "suggestions. Resolve updates by subject and time. Use only the level of detail "
            "established, including descriptions when names are unknown."
        ]
        if TIME.search(question):
            lines.append(
                "Distinguish message and event dates. Resolve relative dates from their own message, "
                "checking the arithmetic. Give calendar dates where possible. Label estimates or alternate "
                "interpretations when material."
            )
        if re.search(r"\b(?:many|total|much|more|most|number|difference|long)\b", question, re.I):
            lines.append(
                "List distinct qualifying items, units and time windows privately. Check duplicates, "
                "exclusions and arithmetic."
            )
        if re.search(r"\b(?:advice|tips|recommend\w*|suggest\w*|should|prefer\w*)\b", question, re.I):
            lines.append(
                "Apply the user's specific interests and constraints to concrete suggestions without "
                "inventing local details."
            )
        lines.append("Cite supporting turn IDs on the final Sources: line.")
    return " ".join(lines) + " Lead with the answer. Include only material qualifications."


def excerpt(text, cap, terms):
    """Choose a contiguous UTF-8 window around the most distinctive matching fragment."""
    raw = text.encode()
    if len(raw) <= cap or cap < 96:
        return obs.clip(text, cap)
    width = cap - 24
    offsets = range(0, len(raw), max(1, width // 2))

    def score(i):
        found = set(tokens(raw[i : i + width].decode(errors="ignore"))) & terms
        return (sum(min(len(w), 12) for w in found), -i)

    start = max(offsets, key=score)
    if not score(start)[0]:
        return obs.clip(text, cap)
    start = min(start, len(raw) - width)
    return (
        ("\n[omitted]\n" if start else "")
        + raw[start : start + width].decode(errors="ignore")
        + ("\n[omitted]" if start + width < len(raw) else "")
    )


def timeline(steps, question, cap, match=True, selective=False, *, protect=0, origin=True, changes=True, links=None):
    """Exact requested pairs first, spread remaining space across the trajectory, then upgrade."""
    wanted = obs.requested(question) & steps.keys()
    _, _, order = obs.select(steps, question, cap, priority=True)
    terms = set(query_tokens(words(question))) - {"turn", "step", "agent", "steps", "turns"}

    def render(n, space=None):
        a, b = steps[n]
        head = f"Step {n}:\nAction: "
        middle = "\nObservation: "
        if space is not None:
            room = space - len(head) - len(middle)
            if room < 48:
                return ""
            a = obs.clip(a, max(room // 2, room - len(b.encode())))
            limit = room - len(a.encode())
            b = excerpt(b, limit, terms) if match else obs.clip(b, limit)
        return head + a + middle + b

    chosen = {}
    remaining = cap

    def put(n, text):
        nonlocal remaining
        cost = len(text.encode()) + 2 - (len(chosen[n].encode()) + 2 if n in chosen else 0)
        if not text or cost > remaining:
            return False
        chosen[n] = text
        remaining -= cost
        return True

    full = {n: render(n) for n in steps}

    def spread(keys, amount):
        for i, n in enumerate(sorted(keys, key=lambda k: (len(full[k].encode()), k))):
            share = amount // (len(keys) - i)
            row = full[n] if len(full[n].encode()) + 2 <= share else render(n, share - 2)
            if put(n, row):
                amount -= len(row.encode()) + 2

    spread(wanted, remaining)
    rest = steps.keys() - wanted
    if not selective:
        spread(rest, remaining * 2 // 3)
    else:
        limit = max(24, min(180, remaining // (2 * max(len(rest), 1)) - 20))
        for n in sorted(rest):
            put(n, f"Step {n}:\nAction: " + obs.clip(steps[n][0], limit))
        # A literal supplied by the user can originate well before the action that reused it.
        quoted = re.findall(r"(?<!\w)['\"`]([^'\n\"`]{3,80})['\"`](?!\w)", question.lower())
        origins = {min(found) for word in quoted if (found := [n for n in rest if word in steps[n][1].lower()])}
        near = {n + i for n in wanted for i in (-1, 1)} & rest
        rank = {n: i for i, n in enumerate(order)}

        last = max(steps, default=None)
        leading = {n for n in order if n in rest and rank[n] < protect + len(wanted)}

        def value(n):
            action = steps[n][0]
            changed = bool(
                re.search(
                    r"\b(?:edit|create|replace|write|delete|move|take|put|open|close|stop|submit|save|apply|update|insert)\b",
                    action,
                    re.I,
                )
            )
            return (
                origin and n in origins,
                n in leading,
                (
                    1 / (4 + rank.get(n, len(steps)))
                    + 0.15 * (changes and changed)
                    + 0.12 * (n in near)
                    + 0.1 * (n == last)
                    + 0.04
                )
                / (500 + len(full[n].encode())) ** 0.5,
                -n,
            )

        for n in sorted(rest, key=value, reverse=True):
            put(n, full[n])
    for n in [*order, *sorted(rest, reverse=True)]:
        if n not in wanted:
            put(n, full[n])
    if selective:
        for n in order:
            if n in rest and chosen.get(n) != full[n]:
                space = min(remaining, 800) + len(chosen.get(n, "").encode())
                if space >= len(steps[n][0].encode()) + 140:
                    put(n, render(n, space))
    if links is not None:
        compact_results(chosen, steps, wanted, links)
    return "\n\n".join(chosen[n] for n in sorted(chosen)), sorted(chosen)


def compact_results(chosen, steps, wanted, links):
    """Only link complete byte-identical observations to a visible earlier literal. No chains."""
    if links:
        raise ValueError("expected empty output map")
    originals = {}
    for n in sorted(chosen):
        action, result = steps[n]
        head = f"Step {n}:\nAction: {action}\nObservation: "
        if not result or chosen[n] != head + result:
            continue
        first = originals.setdefault(result, n)
        if first == n or n in wanted:
            continue
        marker = f"[identical to observation at step {first}]"
        if len(marker.encode()) < len(result.encode()):
            chosen[n] = head + marker
            links[n] = first

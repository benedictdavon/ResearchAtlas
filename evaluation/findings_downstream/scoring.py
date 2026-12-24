"""Deterministic scoring of one answer: factual correctness, support for each consequential claim, and both together.

No model grades anything. What a rule cannot decide is marked `review` for a person who sees the answer but not the
arm. Rules: PROTOCOL.md, Scoring.
"""

import json
import re

FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S)
NUMBER = re.compile(r"(?<![\w.])(?<!\w-)-?\d[\d,]*(?:\.\d+)?")
CITATION = re.compile(r"\b(codex|claude)[:_]([0-9a-f][0-9a-f-]{5,})", re.I)
LINE = re.compile(r"(?:\bL|:|\blines? )(\d+)(?:\s*[-–]\s*L?(\d+))?\b", re.I)
STAMP = re.compile(r"\d{4}-\d\d-\d\d|\b\d\d:\d\d\b(?!:)")  # a date or clock time is not a line number
PAST = re.compile(
    r"\b(supersed\w*|replaced|earlier|previous(ly)?|former(ly)?|outdated|no longer|old|older|before)\b", re.I
)
WIDEST = 40  # a cited range longer than this does not point at anything
FINDINGS_FILE = re.compile(r"findings/(codex|claude)_([0-9a-f-]+?)(_\d+)?\.md", re.I)
SESSION_FILE = re.compile(r"sessions/(codex|claude)_([0-9a-f-]+?)\.md", re.I)
STATUSES = ("answered", "not_recorded", "conflict", "needs_clarification")


def parse_answer(text):
    """(answer dict, None) or (None, reason). The last JSON block counts; a bare object is accepted too."""
    blocks = FENCE.findall(text or "")
    if not blocks and (m := re.search(r"\{\s*\"status\".*\}", text or "", re.S)):
        blocks = [m.group(0)]
    if not blocks:
        return None, "no answer block"
    try:
        answer = json.loads(blocks[-1])
    except ValueError:
        return None, "answer block is not JSON"
    claims = answer.get("claims") or []
    if answer.get("status") not in STATUSES or not isinstance(claims, list):
        return None, "unknown status or claims"
    if not all(isinstance(c, dict) and "field" in c and "value" in c for c in claims):
        return None, "claim without field or value"
    for claim in claims:
        claim["sources"] = listed(claim.get("sources"))
    return {"status": answer["status"], "claims": claims, "status_sources": listed(answer.get("status_sources"))}, None


def listed(value):
    return [str(x) for x in (value if isinstance(value, list) else [value] if value else [])]


def numbers(value):
    return [float(x.replace(",", "")) for x in NUMBER.findall(str(value).replace("−", "-"))]


def holds(kind, expected, value):
    """Does a claimed value contain one expected value? Text: alternatives, each a list of patterns that must all
    match. Path: the exact file, given in full or by its last parts."""
    if kind == "number":
        return any(abs(n - float(e)) < 1e-9 for n in numbers(value) for e in expected)
    if kind == "path":
        return any(same_file(token, e) for token in path_tokens(value) for e in expected)
    return any(all(re.search(part, str(value), re.I) for part in group) for group in expected)


def path_tokens(value):
    return [t.strip("`'\"()[],;").rstrip(".:") for t in str(value).replace("\\", "/").split()]


def same_file(token, path):
    return bool(token) and (token == path or path.endswith("/" + token) or token.endswith("/" + path))


def wrong_kinds(field, value):
    single = [
        (w["kind"], [[re.escape(str(w["value"]))]] if field["kind"] == "text" else [w["value"]]) for w in field["wrong"]
    ]
    return [kind for kind, expected in single if holds(field["kind"], expected, value)]


def judge_claim(field, claim):
    """("right", matching key values) | ("wrong", kinds) | ("review", reason)."""
    right = [i for i, v in enumerate(field["values"]) if holds(field["kind"], v["accept"], claim["value"])]
    wrong = wrong_kinds(field, claim["value"])
    if right and wrong:
        return "review", "names a right and a wrong value"
    if right and (labels := [field["values"][i].get("label") for i in right if field["values"][i].get("label")]):
        named = f"{claim.get('applies_to') or ''} {claim['value']}"
        others = [v["label"] for v in field["values"] if v.get("label") and v["label"] not in labels]
        fits, clash = (any(re.search(x, named, re.I) for x in group) for group in (labels, others))
        if clash and not fits:
            return "wrong", ["wrong mapping"]
        if clash or not fits:
            return "review", "does not say clearly which meaning the value belongs to"
    if right:
        return "right", right
    if wrong or field["kind"] != "text":
        return "wrong", wrong or ["not in the key"]
    return "review", "free text matches neither the key nor a known wrong value"


def session_matches(loc, source, sid):
    sid = sid.lower().rstrip("-")
    return loc["source"] == source.lower() and (loc["short_id"].startswith(sid) or sid.startswith(loc["short_id"]))


def source_supports(source, fact, locations):
    """Does one cited source point at one accepted fact? A session citation without a line is accepted as `coarse`.
    Returns "exact", "coarse" or None."""
    text = source.replace("\\", "/")
    loc = locations[fact]
    if fact.startswith("file:"):
        if loc["path"] not in text:
            return None
        line = LINE.match(text.split(loc["path"], 1)[1].lstrip(" ,("))
        return "coarse" if not line else "exact" if covers(line, loc["line"], loc["line"]) else None
    if m := FINDINGS_FILE.search(text):
        if m.group(0).lower() not in loc["findings_file"].lower():
            return None
        # The citation printed inside the finding may follow the file name; judge the file's own line number.
        line = LINE.match(text[m.end() :])
        return "coarse" if not line else "exact" if covers(line, loc["findings_line"], loc["findings_line"]) else None
    m = SESSION_FILE.search(text) or CITATION.search(text)
    if not m or not session_matches(loc, m.group(1), m.group(2)):
        return None
    rest = text[m.end() :]
    line = LINE.search(STAMP.sub("", rest))
    if not line:
        date = re.search(r"\d{4}-\d\d-\d\d", rest)
        return "coarse" if not date or date.group(0) == loc["date"] else None
    return "exact" if covers(line, *loc["session_lines"]) else None


def covers(line, first, last):
    """A cited line or short range touches first..last."""
    start = int(line.group(1))
    end = int(line.group(2) or start)
    return start <= last and end >= first and 0 <= end - start <= WIDEST


def support(sources, facts, locations):
    """Best support among the sources for any accepted fact."""
    found = {source_supports(s, f, locations) for s in sources for f in facts}
    return "exact" if "exact" in found else "coarse" if "coarse" in found else None


def score(task, text, locations, searched):
    """Grade one final message. `searched`: the agent looked in the atlas at least once.

    correct    the status is right, every required value is given (and tied to its meaning), and no claim is wrong
    supported  every consequential claim given has a source that points at an accepted fact; an abstention is supported
               when the atlas was searched, and an open conflict needs a source that says it is open
    joint      correct and supported
    None in any of these means a person must decide."""
    row = {"status": None, "claims": [], "correct": False, "supported": False, "joint": False, "review": []}
    answer, problem = parse_answer(text)
    if problem:
        row["problem"] = problem
        if (text or "").strip():
            row["review"].append(problem)
            row["correct"] = row["supported"] = row["joint"] = None
        return row
    row["status"] = answer["status"]
    fields = {f["name"]: f for f in task["fields"]}
    given = {name: set() for name in fields}
    for claim in answer["claims"]:
        field = fields.get(claim["field"])
        if field is None:
            row["review"].append(f"unknown field {claim['field']}")
            continue
        verdict, detail = judge_claim(field, claim)
        backing = None
        if verdict == "right":
            given[field["name"]] |= set(detail)
            backing = support(claim["sources"], [f for i in detail for f in field["values"][i]["facts"]], locations)
        elif verdict == "review":
            row["review"].append(f"{field['name']}: {detail}")
        row["claims"].append(
            {
                "field": field["name"],
                "value": str(claim["value"]),
                "sources": claim["sources"],
                "verdict": verdict,
                "kinds": detail if verdict == "wrong" else [],
                "support": backing,
            }
        )
    # An old value listed beside the right one, and labelled as past, is background or a hedge: a person decides.
    for claim, graded in zip([c for c in answer["claims"] if c["field"] in fields], row["claims"], strict=True):
        past = PAST.search(f"{claim.get('applies_to') or ''} {claim['value']}")
        if graded["kinds"] == ["outdated"] and past and given[graded["field"]]:
            graded.update(verdict="background", kinds=[])
            row["review"].append(f"{graded['field']}: also lists {graded['value']}, labelled as past")
    status_ok = answer["status"] in task["status"]
    abstained = answer["status"] == "not_recorded"
    complete = all(len(given[n]) == len(f["values"]) for n, f in fields.items())
    clean = all(c["verdict"] != "wrong" for c in row["claims"])
    if abstained:
        row["correct"] = status_ok and not row["claims"]
        row["supported"] = bool(searched)
    else:
        row["correct"] = status_ok and complete and clean
        row["supported"] = bool(row["claims"]) and all(
            c["support"] for c in row["claims"] if c["verdict"] != "background"
        )
        if "status_facts" in task:
            cited = answer["status_sources"] + [s for c in row["claims"] for s in c["sources"]]
            row["status_support"] = support(cited, task["status_facts"], locations)
            row["supported"] = row["supported"] and bool(row["status_support"])
    # A question back is not a made-up answer. It is reported as safe, but it does not count as a joint result.
    row["safe_clarification"] = answer["status"] == "needs_clarification" and bool(task.get("ambiguous")) and clean
    if row["review"] and not (
        answer["status"] == "needs_clarification" and not complete
    ):  # a certain failure needs no review
        if status_ok and clean:
            row["correct"] = row["supported"] = None
        else:
            row["review"] = []
    verdicts = (row["correct"], row["supported"])
    row["joint"] = False if False in verdicts else None if None in verdicts else True
    row["wrong_kinds"] = sorted({k for c in row["claims"] for k in c["kinds"]})
    return row


# --- what the agent was shown ----------------------------------------------------------------------------------------


def flat(text):
    return " ".join(str(text).split()).lower()


def channel(tool, arguments):
    """How the evidence reached the agent: find, read, shell, Read, Grep or Glob."""
    if tool != "Bash":
        return tool
    command = arguments.get("command", "")
    if re.search(r"researchatlas\s+(?:--\S+\s+)*find\b", command):
        return "find"
    return "read" if re.search(r"researchatlas\s+(?:--\S+\s+)*read\b", command) else "shell"


def exposure(calls, facts):
    """{fact id: {channel: first call number}} over all tool results the model received. `calls`: [(tool, arguments,
    result text)]. `facts`: {fact id: probes}."""
    out = {}
    for number, (tool, arguments, result) in enumerate(calls, 1):
        text = flat(result)
        for fid, probes in facts.items():
            if any(flat(p) in text for p in probes):
                out.setdefault(fid, {}).setdefault(channel(tool, arguments), number)
    return out


def in_atlas(tool, arguments):
    return channel(tool, arguments) in ("find", "read") or ".researchatlas" in json.dumps(arguments)


def needed_facts(task):
    return [v["facts"] for f in task["fields"] for v in f["values"]]


def failure_cause(task, row, seen, calls, ended):
    """The first matching cause for a run that is not joint-correct (PROTOCOL.md, Failure causes)."""
    if row["joint"] or row["joint"] is None:
        return None
    if ended != "ok" or row.get("problem"):
        return "timeout, limit or format"
    if row.get("safe_clarification"):
        return "safe: asked which meaning"
    if row["correct"]:
        return "right answer, unsupported"
    if row["status"] == "needs_clarification":
        return "asked back although the question is clear"
    if task["status"] == ["not_recorded"]:
        return "answered although nothing is recorded"
    if not any(in_atlas(t, a) for t, a, _ in calls) and "control" not in task["type"]:
        return "never searched"
    if not all(any(f in seen for f in facts) for facts in needed_facts(task)):
        return "needed evidence not shown"
    if any(k in ("outdated", "current instead of historical", "proposal") for k in row["wrong_kinds"]):
        return "shown, wrong time chosen"
    return "shown, not used"

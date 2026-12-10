"""Freeze pilot cases and prepare chronology-safe, label-free histories."""

import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

SEED = "researchatlas-lme-pilot-20261209-v1"
STRATA = (
    "single-session-user",
    "single-session-assistant",
    "single-session-preference",
    "multi-session",
    "temporal-reasoning",
    "knowledge-update",
    "abstention",
)
QUOTAS = {"oracle": (2, 1, 1, 2, 1, 2, 1), "s": (7, 6, 4, 12, 9, 7, 5)}
BUDGET = 20_000
WORD = re.compile(r"[^\W_]+", re.UNICODE)
STOP = frozenset(
    "a an and are as at be been but by did do does for from had has have how i if in is it its me "
    "my of on or our so than that the their them there these they this to up was were what when "
    "where which who why will with would you your".split()
)


@dataclass(frozen=True)
class Turn:
    session: str
    position: int
    date: datetime
    role: str
    text: str

    @property
    def citation(self):
        return f"{self.session}.{self.position + 1}"

    def render(self):
        return f"[{self.citation}] {self.date:%Y-%m-%d %H:%M} {self.role}: {self.text}"


def date(value):
    return datetime.strptime(re.sub(r" \([^)]*\)", "", value), "%Y/%m/%d %H:%M")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def assert_not_frozen(run):
    """Refuse to write into a run that a sibling baseline-*.sha256.json freezes (the pilot runs, D30 report)."""
    run = Path(run).resolve()
    for baseline in run.parent.glob("baseline-*.sha256.json"):
        if run.name in json.loads(baseline.read_text(encoding="utf-8")).get("runs", {}):
            raise SystemExit(f"{run} is a frozen baseline ({baseline.name}); write elsewhere")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def stratum(row):
    return "abstention" if row["question_id"].endswith("_abs") else row["question_type"]


def select(rows, variant, excluded=()):
    grouped = defaultdict(list)
    used = {qid.removesuffix("_abs") for qid in excluded}
    for row in rows:
        grouped[stratum(row)].append(row)
    selected = []
    # Choose abstention families first so the matching answerable question cannot cross splits.
    allocation = dict(zip(STRATA, QUOTAS[variant], strict=True))
    for group in ("abstention", *STRATA[:-1]):
        ranked = sorted(
            grouped[group], key=lambda row: hashlib.sha256(f"{SEED}/{variant}/{row['question_id']}".encode()).digest()
        )
        start = len(selected)
        for row in ranked:
            qid = row["question_id"].removesuffix("_abs")
            if qid not in used:
                used.add(qid)
                selected.append(row)
            if len(selected) - start == allocation[group]:
                break
        if len(selected) - start != allocation[group]:
            raise ValueError(f"insufficient rows for {variant}/{group}")
    return sorted(selected, key=lambda row: row["question_id"])


def isolate(row, cutoff="day"):
    """Only this boundary sees original session IDs or turn labels.

    ``day`` admits sessions dated on or before the question day, matching the release ordering: no session in the
    cleaned S or Oracle files falls on a later day, but many same-day sessions carry a later clock time. ``minute``
    is the stricter sensitivity setting.
    """
    if cutoff not in ("day", "minute"):
        raise ValueError(f"unknown cutoff {cutoff}")
    qdate = date(row["question_date"])
    entries = sorted(
        zip(row["haystack_dates"], row["haystack_session_ids"], row["haystack_sessions"], strict=True),
        key=lambda item: date(item[0]),
    )
    gold_sessions, gold_turns, admitted_sessions, admitted_turns = set(), set(), set(), set()
    raw_gold = set(row["answer_session_ids"])
    repeats = Counter(session for _, session, _ in entries)
    if any(repeats[session] > 1 for session in raw_gold):
        raise ValueError("ambiguous annotated evidence session id")
    turns = []
    future = 0
    for n, (stamp, original, messages) in enumerate(entries, 1):
        session = f"S{n:03}"
        time = date(stamp)
        eligible = time <= qdate if cutoff == "minute" else time.date() <= qdate.date()
        future += not eligible
        if original in raw_gold:
            gold_sessions.add(session)
            if eligible:
                admitted_sessions.add(session)
        for position, msg in enumerate(messages):
            turn = Turn(session, position, time, msg["role"], msg["content"])
            if turn.role not in ("user", "assistant"):
                raise ValueError(f"unexpected role {turn.role}")
            if msg.get("has_answer") is True:
                gold_turns.add(turn.citation)
                if eligible:
                    admitted_turns.add(turn.citation)
            if eligible:
                turns.append(turn)
    return turns, {
        "sessions": sorted(gold_sessions),
        "turns": sorted(gold_turns),
        "eligible_sessions": sorted(admitted_sessions),
        "eligible_turns": sorted(admitted_turns),
        "cutoff": cutoff,
        "removed_future_sessions": future,
        "original_sessions": len(entries),
        "duplicate_distractor_occurrences": sum(count - 1 for count in repeats.values()),
        "missing_annotated_sessions": sorted(raw_gold - {session for _, session, _ in entries}),
    }


def words(text):
    return [word for word in WORD.findall(text.lower()) if word not in STOP]


def rounds(turns):
    result = []
    for turn in turns:
        if not result or turn.role == "user" or result[-1][-1].session != turn.session:
            result.append([])
        result[-1].append(turn)
    return result


def bm25(query, values):
    counts = [Counter(words(" ".join(turn.text for turn in value))) for value in values]
    df = Counter(word for count in counts for word in count)
    avg = sum(count.total() for count in counts) / max(1, len(counts)) or 1
    terms = set(words(query)) & df.keys()
    scores = []
    for index, count in enumerate(counts):
        norm = 1.2 * (0.25 + 0.75 * count.total() / avg)
        score = sum(
            math.log1p((len(counts) - df[word] + 0.5) / (df[word] + 0.5)) * (count[word] * 2.2 / (count[word] + norm))
            for word in sorted(terms)
        )
        if score > 0:
            scores.append((-score, index))
    return [values[index] for _, index in sorted(scores)]


def fit(items, budget=BUDGET, contiguous=False):
    """Pack complete items under a common UTF-8 byte cap (``None`` means uncapped), reserving separators."""
    budget = math.inf if budget is None else budget
    chosen = []
    for text, metadata in items:
        size = len(text.encode("utf-8")) + 2
        if size <= budget:
            chosen.append((text, metadata))
            budget -= size
        elif contiguous:
            break
    return chosen


def raw_context(values, contiguous=False, budget=BUDGET):
    rendered = (("\n".join(turn.render() for turn in value), value) for value in values)
    items = fit(rendered, budget, contiguous=contiguous)
    items.sort(key=lambda item: (item[1][0].session, item[1][0].position))
    return {
        "context": "\n\n".join(text for text, _ in items),
        "turns": [turn.citation for _, value in items for turn in value],
    }


def hypothesis_path(case: Path, arm: str):
    return case / f"answer-{arm}.json"

"""Frozen D46 synthetic review protocol. No Atlas configuration, personal data or model access."""

import json
import statistics
import tempfile
import time
from dataclasses import replace
from pathlib import Path

from atlaslib.temporal import Fact, Retraction, TemporalError, append_event, query_facts, read_ledger, render_query

# Effective day, knowledge day, expected value. Frozen before inspecting the implementation.
CHECKS = (
    (1, 3, "blue"),
    (9, 3, "blue"),
    (10, 3, "blue"),
    (9, 11, "blue"),
    (10, 11, "green"),
    (11, 11, "green"),
    (9, 12, "blue"),
    (10, 12, "amber"),
    (11, 12, "amber"),
    (15, 12, "amber"),
    (14, 16, "amber"),
    (15, 16, None),
    (16, 16, None),
)


def day(number):
    return f"2026-01-{number:02d}T00:00:00Z"


def claim(value, recorded, effective, *targets):
    return Fact(
        id=value,
        subject="release",
        predicate="channel",
        value=value,
        recorded_at=day(recorded),
        valid_from=day(effective),
        evidence_id=f"source-{value}",
        citation=f"[file:decisions.md#{value}]",
        supersedes=targets,
    )


def audit():
    blue = claim("blue", 1, 1)
    history = [
        blue,
        claim("green", 4, 10, "blue"),
        claim("amber", 12, 10, "green"),
        Retraction("off", "amber", day(16), day(15), "source-off", "[file:decisions.md#off]"),
    ]
    branch = replace(claim("violet", 1, 1), branch="experiment")
    metrics = dict(queries=len(CHECKS), latest=0, temporal=0, output_bytes=0)
    query_ms = []
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "temporal-facts.jsonl"
        start = time.perf_counter()
        for event in history:
            if not append_event(path, event):
                raise ValueError("event unexpectedly rejected")
        metrics["write_ms"] = (time.perf_counter() - start) * 1000
        metrics["ledger_bytes"] = path.stat().st_size
        for effective, known, expected in CHECKS:
            query = dict(as_of=day(effective), known_at=day(known), subject="release", predicate="channel")
            start = time.perf_counter()
            encoded = render_query(query_facts(read_ledger(path), **query)).encode()
            query_ms.append((time.perf_counter() - start) * 1000)
            metrics["output_bytes"] += len(encoded)
            visible = [event for event in history if event.recorded_at <= day(known)]
            latest = max(visible, key=lambda event: event.recorded_at)
            metrics["latest"] += getattr(latest, "value", None) == expected
            for variant in (visible, list(reversed(history)), [*history, blue, branch]):
                if render_query(query_facts(variant, **query)).encode() != encoded:
                    raise ValueError(f"unexpected dependence on order, hidden events or duplicates at {query}")
            group = json.loads(encoded)["groups"][0]
            if expected is None:
                # A cited withdrawal is stronger than merely returning no value.
                correct = group["status"] == "withdrawn" and not group["alternatives"] and bool(group["withdrawn"])
            else:
                correct = group["status"] == "resolved" and [a["value"] for a in group["alternatives"]] == [expected]
            metrics["temporal"] += int(correct)
    metrics["median_read_query_render_ms"] = statistics.median(query_ms)
    offset = "2025-12-31T16:00:00-08:00"
    if query_facts(history, as_of=offset) != query_facts(history, as_of=day(1)):
        raise ValueError("equivalent instants disagree")
    conflict = query_facts([blue, claim("gray", 1, 1)], as_of=day(1))
    if conflict["groups"][0]["status"] != "conflict":
        raise ValueError("equal-time contradiction was hidden")
    try:
        render_query(conflict, 256)
    except TemporalError:
        pass
    else:
        raise ValueError("tiny budget silently lost a conflicting claim")
    return metrics


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2))

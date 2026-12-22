"""Localize evidence loss on the original public MemoryCode development histories.

Literal presence cannot establish which rule applies or how a reader will follow it.
Reference labels are read only after constructing each history's views.
"""

import json
import re
import statistics
import time
from collections import Counter

from atlaslib.core import load_config
from atlaslib.instructions import NOTICE, select, user_turns
from atlaslib.standing import collect_standing, render_standing
from evaluation.memory_experiments.baseline import ROOT, M, read


def audit(base="b3"):
    if not re.fullmatch(r"[\w-]+", base):
        raise ValueError("expected a local experiment name")
    cases = sorted(M.glob("case-*"))
    if len(cases) != 35:
        raise ValueError("expected the original development pilot")
    totals = Counter()
    times = []
    for case in cases:
        home = ROOT / base / "memorycode" / case.name / "atlas"
        cfg = load_config(home / "config.toml")
        if cfg["project"]["work_dir"].resolve() != (home / "work").resolve():
            raise ValueError("unexpected public work directory")
        turns = list(user_turns(cfg))
        views = {"eligible": "\n".join(text for _, text in turns)}
        start = time.perf_counter()
        report = collect_standing(cfg)
        times.append(1000 * (time.perf_counter() - start))
        totals.update(report["counts"])
        versions = [
            (node["text"], node["id"] == group["current_id"])
            for group in report["groups"]
            for node in group["versions"]
        ]
        views["detected"] = "\n".join(text for text, _ in versions)
        views["current"] = "\n".join(text for text, current in versions if current)
        for budget in (5000, 10000, 20000):
            historical, _ = select(turns, budget - len(NOTICE.encode()) - 4)
            views[f"history_{budget}"] = "\n".join(line.partition("] ")[2] for line in historical.splitlines())
            rendered = render_standing(report, budget)
            size = len((rendered + "\n").replace("\n", "\r\n").encode())
            if size > budget:
                raise ValueError(f"over budget on {case.name}")
            totals[f"windows_bytes_{budget}"] += size
            # Restrict the check to whole rule texts, never metadata, citations or hash IDs.
            visible = [(text, active) for text, active in versions if json.dumps(text, ensure_ascii=False) in rendered]
            views[f"standing_{budget}"] = "\n".join(text for text, _ in visible)
            views[f"active_{budget}"] = "\n".join(text for text, active in visible if active)
        rules = read(case / "reference.json")["history_regex"]
        literals = [value[0] for _, value in rules if isinstance(value, list)]
        totals["histories"] += 1
        totals["parameters"] += len(literals)
        for label, body in views.items():
            found = sum(bool(re.search(r"(?<!\w)" + re.escape(value) + r"(?!\w)", body)) for value in literals)
            totals[label + "_hits"] += found
            totals[label + "_complete"] += found == len(literals)
    return dict(totals, median_collect_ms=statistics.median(times), max_collect_ms=max(times))


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2))

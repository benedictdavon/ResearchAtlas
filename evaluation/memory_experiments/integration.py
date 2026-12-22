"""Offline selector parity and CLI coverage against existing development exports."""

import gzip
import json
import re
import subprocess
import sys

from atlaslib.core import load_config
from atlaslib.instructions import select
from evaluation.longmemeval.data import read
from evaluation.memorycode import __main__ as mc

from .baseline import ROOT, M


def check(base, study):
    for name in (base, study):
        if not re.fullmatch(r"[\w-]+", name):
            raise ValueError("expected local experiment name")
    total = missing = size = complete = matched = 0
    cases = sorted(M.glob("case-*"))
    if len(cases) != 35:
        raise ValueError("expected the original development pilot")
    for d in cases:
        info = read(d / "case.json")
        turns = [
            (f"{i}.{j}", b)
            for i, t in enumerate(read(d / "sessions.json"))
            for j, (role, b) in enumerate(mc.turns(t, info["context"]))
            if role == "user"
        ]
        with gzip.open(ROOT / study / "memorycode" / d.name / "contexts.gz") as stream:
            variants = next(iter(json.load(stream).values()))
        for cap in (5000, 10000, 20000):
            if select(turns, cap)[0] != variants[f"ordered{cap}"]["context"]:
                raise ValueError(f"{d.name} selector drift at {cap}")
            matched += 1
        home = ROOT / base / "memorycode" / d.name / "atlas"
        config = home / "config.toml"
        if load_config(config)["project"]["work_dir"].resolve() != (home / "work").resolve():
            raise ValueError("unexpected work directory")
        raw = subprocess.check_output([sys.executable, "atlas.py", "--config", str(config), "instructions"])
        if len(raw) > 10000:
            raise ValueError(f"{d.name} over budget")
        size += len(raw)
        body = "\n".join(line.partition("] ")[2] for line in raw.decode("utf8").splitlines()[1:])
        labels = [v[0] for _, v in read(d / "reference.json")["history_regex"] if isinstance(v, list)]
        misses = [v for v in labels if not re.search(r"(?<!\w)" + re.escape(v) + r"(?!\w)", body)]
        total += len(labels)
        missing += len(misses)
        complete += not misses
        if misses:
            print(d.name, len(misses), "missing")
    print(f"{matched} matches, {total - missing}/{total} literals, {complete}/{len(cases)} complete, {size} bytes")


if __name__ == "__main__":
    check(*sys.argv[1:])

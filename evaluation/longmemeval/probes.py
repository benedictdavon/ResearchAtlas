"""Run deterministic architecture probes on synthetic records and primary artifacts."""

import argparse
import json
from datetime import datetime
from pathlib import Path

from atlaslib.core import read_jsonl
from atlaslib.paths import verify_paths

from .atlas import export, run_atlas
from .data import Turn, write


def probe(home):
    if home.exists():
        raise FileExistsError("choose a fresh probe directory")
    home = home.resolve()
    old = datetime(2024, 1, 1, 12)
    new = datetime(2024, 1, 2, 12)
    turns = [
        Turn("S001", 0, old, "user", "Use dataset version alpha and the fern pipeline."),
        Turn("S002", 0, new, "user", "Use dataset version beta. It supersedes alpha."),
        Turn("S002", 1, new, "user", "x" * 8100 + " TAIL-DET-17"),
    ]
    ids, _ = export(home, turns)
    new_short = next(key for key, value in ids.items() if value == "S002")
    rollout = next(path for path in (home / "raw").glob("*.jsonl") if new_short in path.name)
    artifact = home / "primary-evidence.txt"
    artifact.write_text("Synthetic primary artifact. The validated measurement is 73.125 ms.\n", encoding="utf-8")
    tool_record = {
        "timestamp": new.isoformat() + "Z",
        "type": "response_item",
        "payload": {
            "type": "function_call_output",
            "output": f"validated latency = 73.125 ms; saved {artifact.as_posix()}",
        },
    }
    with rollout.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(tool_record) + "\n")
    before = run_atlas(home, "extract")
    index_path = home / "work/sessions.jsonl"
    item = next(record for record in read_jsonl(index_path) if record["short_id"] == new_short)
    excerpt = home / item["condensed_path"]
    text = excerpt.read_text(encoding="utf-8")
    config = home / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace("user_text = 8000", "user_text = 10000"), encoding="utf-8"
    )
    replay = run_atlas(home, "extract")
    cached = excerpt.read_text(encoding="utf-8")
    forced = run_atlas(home, "extract", "--force")
    rerendered = excerpt.read_text(encoding="utf-8")
    try:
        verification = verify_paths([str(artifact)], 5)
    except (OSError, ValueError) as error:
        verification = {"error": f"{type(error).__name__}: {error}"}
    knowledge = home / "projects/case/knowledge/decisions.md"
    knowledge.parent.mkdir(parents=True)
    old_short = next(key for key, value in ids.items() if value == "S001")
    seed_note = f"# Decisions\n\n## Dataset version\n\nAlpha is current. [codex:{old_short} 2024-01-01]\n"
    knowledge.write_text(seed_note, encoding="utf-8")
    report = run_atlas(home, "refresh")
    (home / "refresh.txt").write_text(report, encoding="utf-8")
    ledger = run_atlas(home, "mark-reviewed", "--report", str(home / "refresh.txt"))
    review = run_atlas(home, "refresh")
    find = run_atlas(home, "find", "dataset", "version")
    rollout.replace(home / "archived-rollout.jsonl")
    archive = run_atlas(home, "extract")
    hits = read_jsonl(index_path)
    results = {
        "tool_only_number_preserved_in_raw": "73.125" in (home / "archived-rollout.jsonl").read_text(encoding="utf-8"),
        "tool_only_number_in_condensed": "73.125" in text,
        "raw_pointer_resolved_before_archive": Path(item["raw_path"]).name == rollout.name and not rollout.exists(),
        "default_tail_present": "TAIL-DET-17" in text,
        "tail_present_after_config_change": "TAIL-DET-17" in cached,
        "tail_present_after_force": "TAIL-DET-17" in rerendered,
        "curated_alpha_unchanged_after_beta_and_review": knowledge.read_text(encoding="utf-8") == seed_note,
        "reviewed_beta_still_in_search_as_lead": "beta" in find.lower(),
        "removed_raw_still_indexed": any(record["short_id"] == new_short for record in hits),
        "removed_raw_still_condensed": excerpt.exists(),
        "curated_alpha_survives_removal": knowledge.exists(),
        "path_verification": verification,
        "logs": {
            "first_extract": before,
            "cache_extract": replay,
            "forced_extract": forced,
            "mark": ledger,
            "review_refresh": review,
            "find": find,
            "archive_extract": archive,
        },
    }
    write(home / "results.json", results)
    print(json.dumps({key: value for key, value in results.items() if key != "logs"}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    probe(parser.parse_args().out)

from pathlib import Path


def validate_sessions(home, ids, rows):
    home = home.resolve()
    raw = home / "raw"
    if (
        not ids
        or sorted(r["short_id"] for r in rows) != sorted(ids)
        or len(list(raw.glob("rollout-*.jsonl"))) != len(ids)
    ):
        raise ValueError("missing, duplicate or unexpected benchmark sessions")
    for row in rows:
        path = raw / f"rollout-{row['id']}.jsonl"
        if (
            row["id"][:13] != row["short_id"]
            or row["source"] != "codex"
            or Path(row["cwd"]) != home / "project"
            or Path(row["raw_path"]).resolve() != path
            or path.parent != raw
            or not path.is_file()
        ):
            raise ValueError("wrong benchmark session source")

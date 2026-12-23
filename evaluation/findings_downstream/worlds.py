"""Build one synthetic research home from a world specification. Runs inside the sandbox, where /home/lab is real.

Standalone (standard library plus the engine's own CLI): transcripts -> `extract` -> `paths` -> findings files with real
line citations -> `check-claims`. The result is the same frozen home for every arm. It also writes locations.json, which
says where each fact of the answer key ended up; that file goes to the scorer and never into the agent's home.

    python3 worlds.py < spec.json     (home in $HOME, locations on stdout)
"""

import json
import os
import random
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

ORDER = ("DECISIONS", "USER", "RESULTS", "FAILED", "SETTINGS", "CHANGES", "DATA", "STATE", "OPEN")
FILLER_PER_SESSION = 80  # session-findings.md expects 40-120 findings from a long session


def filler(spec, rng):
    """Distinct routine statements from the world's templates: [(heading, text)]."""
    seen, out = set(), []
    while len(out) < FILLER_PER_SESSION * len(spec["sessions"]):
        heading, template = rng.choice(spec["filler"])
        text = re.sub(r"\{(\w+)\}", lambda m: str(rng.choice(spec["pools"][m.group(1)])), template)
        text = re.sub(r"<(\d+)-(\d+)>", lambda m: str(rng.randint(int(m.group(1)), int(m.group(2)))), text)
        if text not in seen:
            seen.add(text)
            out.append((heading, text))
    return out


def session_ids(spec, rng):
    ids = {}
    for name, s in spec["sessions"].items():
        head = f"01a2{rng.getrandbits(16):04x}-{rng.getrandbits(16):04x}"
        ids[name] = (
            f"{head}-7000-8000-{rng.getrandbits(48):012x}"
            if s["provider"] == "codex"
            else str(uuid.UUID(int=rng.getrandbits(128), version=4))
        )
    return ids


def records(provider, sid, cwd, messages):
    if provider == "claude":
        for i, (role, text, stamp) in enumerate(messages):
            base = {"timestamp": stamp, "cwd": cwd, "version": "2.0.1", "sessionId": sid}
            if role == "user":
                yield {
                    **base,
                    "type": "user",
                    "origin": {"kind": "human"},
                    "message": {"role": "user", "content": text},
                }
            else:
                body = [{"type": "text", "text": text}]
                message = {"id": f"m{i}", "role": "assistant", "stop_reason": "end_turn", "content": body}
                yield {**base, "type": "assistant", "apiBlockIndex": 0, "message": message}
        return
    stamp = messages[0][2]
    meta = {"id": sid, "cwd": cwd, "cli_version": "0.161.0", "source": "cli", "timestamp": stamp}
    yield {"timestamp": stamp, "type": "session_meta", "payload": meta}
    for role, text, stamp in messages:
        kind = "input_text" if role == "user" else "output_text"
        payload = {"type": "message", "role": role, "content": [{"type": kind, "text": text}]}
        if role == "assistant":
            payload["phase"] = "final_answer"
        yield {"timestamp": stamp, "type": "response_item", "payload": payload}


def part_messages(opening, statements, facts, day):
    """Two turns of one session part. User facts are typed by the user; the rest is reported by the agent."""
    typed = [f["said"] for f in facts if f["who"] == "USER"]
    half = len(statements) // 2
    return [
        ("user", opening, f"{day}T10:00:00Z"),
        ("assistant", "Done. Summary:\n" + "\n".join(f"- {x}" for x in statements[:half]), f"{day}T10:20:00Z"),
        ("user", "\n".join([*typed, "Carry on with the rest."]), f"{day}T10:31:00Z"),
        ("assistant", "Finished. Summary:\n" + "\n".join(f"- {x}" for x in statements[half:]), f"{day}T11:05:00Z"),
    ]


def config(project, lab):
    q = json.dumps
    return "\n".join(
        [
            "[sources]",
            f"codex_sessions = {q(f'{lab}/.codex/sessions')}",
            f"claude_projects = {q(f'{lab}/.claude/projects')}",
            "[project]",
            f"name = {q(project)}",
            f"work_dir = {q(f'work/{project}')}",
            f"knowledge_dir = {q(f'projects/{project}/knowledge')}",
            f"roots = [{q(f'{lab}/{project}')}]",
            "cwd_also = []",
            "exclude_cwd = []",
            "exclude_ids = []",
            "[paths]",
            f"roots = [{q(f'{lab}/{project}')}]",
            "verify_timeout_s = 5",
            "max_session_ids = 20",
            "[limits]",
            "user_text = 8000",
            "agent_final = 40000",
            "agent_commentary = 2000",
            "tool_input = 400",
            "subagent_result = 3000",
            "[knowledge]",
            "abbreviations = {}",
            "new_path_min_sessions = 1",
            "",
        ]
    )


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def cli(*argv):
    proc = subprocess.run(["researchatlas", *argv], capture_output=True)
    if proc.returncode:
        raise SystemExit(f"researchatlas {argv[0]} failed: " + (proc.stdout + proc.stderr).decode("utf-8", "replace"))
    return proc.stdout.decode("utf-8")


def cite(line, sessions_line, source, short):
    """(date, line number, first and last line of the message) of the one session line that says it."""
    hits = [n for n, text in enumerate(sessions_line, 1) if text in (line, f"- {line}")]
    if len(hits) != 1:
        raise SystemExit(f"{source}:{short}: expected one line, found {len(hits)}: {line[:60]}")
    n = hits[0]
    heads = [i for i, text in enumerate(sessions_line, 1) if text.startswith("### ")]
    first = max(i for i in heads if i <= n)
    last = min((i for i in heads if i > n), default=len(sessions_line) + 1) - 1
    return sessions_line[first - 1][4:14], n, first, last


def build(spec, lab):
    """Write the home under `lab`. Returns {fact id: location}."""
    rng = random.Random(spec["seed"])
    project, lab = spec["project"], Path(lab)
    atlas = lab / ".researchatlas"
    for rel, text in spec["files"].items():
        write(lab / project / rel, text)
    write(atlas / "config.toml", config(project, lab.as_posix()))
    kdir = atlas / "projects" / project / "knowledge"
    for name, text in spec["knowledge"].items():
        write(kdir / name, text)

    routine, ids, plan = filler(spec, rng), session_ids(spec, rng), {}
    for name, s in spec["sessions"].items():
        parts, messages = [], []
        for number, (day, opening) in enumerate(s["parts"], 1):
            facts = [f for f in spec["facts"] if f["session"] == name and f.get("part", 1) == number]
            share = [routine.pop() for _ in range(FILLER_PER_SESSION // len(s["parts"]))]
            rows = [(h, t, t, "AGENT", None) for h, t in share]
            rows += [(f["heading"], f["finding"], f["said"], f["who"], f) for f in facts]
            rng.shuffle(rows)
            parts.append(rows)
            messages += part_messages(opening, [said for _, _, said, who, _ in rows if who != "USER"], facts, day)
        plan[name] = parts
        sid, cwd = ids[name], f"{lab.as_posix()}/{project}"
        raw = "".join(json.dumps(r) + "\n" for r in records(s["provider"], sid, cwd, messages))
        day = s["parts"][0][0]
        write(
            lab / ".codex/sessions" / day.replace("-", "/") / f"rollout-{day}T10-00-00-{sid}.jsonl"
            if s["provider"] == "codex"
            else lab / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", cwd) / f"{sid}.jsonl",
            raw,
        )

    cli("extract")
    cli("paths")
    index = [json.loads(x) for x in (atlas / f"work/{project}/sessions.jsonl").read_text(encoding="utf-8").splitlines()]
    where = {}
    for name, parts in plan.items():
        rec = next(r for r in index if r["id"] == ids[name])
        label = f"{rec['source']}_{rec['short_id']}"
        lines = (atlas / f"work/{project}/sessions/{label}.md").read_text(encoding="utf-8").split("\n")
        for number, rows in enumerate(parts, 1):
            day, opening = spec["sessions"][name]["parts"][number - 1]
            ref = f"{rec['source']}:{rec['short_id']}"
            out = [f"# Findings: {ref} — {opening[:80]}", f"- covers: lines 1-{len(lines)}", f"- dates: {day}..{day}"]
            out += [f"- summary: {opening[:150]}", ""]
            rel = f"projects/{project}/findings/{label}{'' if number == 1 else f'_{number}'}.md"
            for heading in ORDER:
                group = [r for r in rows if r[0] == heading]
                if group:
                    out.append(f"## {heading}")
                for _, text, said, who, fact in group:
                    date, n, first, last = cite(said, lines, rec["source"], rec["short_id"])
                    paths = f" | paths: {fact['paths']}" if fact and fact.get("paths") else ""
                    out.append(f"- {text}{paths} | who: {who} | [{ref} {date} L{n}]")
                    if fact:
                        where[fact["id"]] = {
                            "source": rec["source"],
                            "short_id": rec["short_id"],
                            "date": date,
                            "session_file": f"work/{project}/sessions/{label}.md",
                            "session_lines": [first, last],
                            "session_line": n,
                            "findings_file": rel,
                            "findings_line": len(out),
                        }
                if group:
                    out.append("")
            write(atlas / rel, "\n".join(out))
            cli("check-claims", str(atlas / rel))
    for folder in (".codex", ".claude"):  # the agent gets the atlas, not the raw transcripts
        shutil.rmtree(lab / folder, ignore_errors=True)
    return where


if __name__ == "__main__":
    print(json.dumps(build(json.load(sys.stdin), os.environ["HOME"])))

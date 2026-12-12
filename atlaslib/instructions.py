"""D41. Bounded historical coding guidance from indexed project user turns."""

import json
import re
import sys
from pathlib import Path

from atlaslib.core import under, work_paths
from atlaslib.extract import extract_fingerprint

SUBJECT = re.compile(
    r"\b(?:imports?|modules?|decorators?|classes|class|functions?|methods?|attributes?|arguments?|variables?|parameters?|"
    r"annotations?|comments?|docstrings?|assert\w*|exceptions?|try|prefix\w*|suffix\w*|names?|naming|indent\w*|style|guidelines?|conventions?|standards?)\b",
    re.I,
)
DIRECTIVE = re.compile(
    r"\b(?:must|always|never|avoid|ensure|want|like|need|please|remember|should|"
    r"going forward|from now|use|add|include|start|end|make sure|instead|no longer|require\w*)\b",
    re.I,
)
SPECIFIC = re.compile(
    r"[@`_]|['\"][\w.]+['\"]|\b(?:import\w*|decorators?|prefix|suffix|docstring\w*|assert\w*|annotat\w*)\b", re.I
)
QUALIFIER = re.compile(r"[@`_]|\b(?:instead|unless|except|no longer)\b")
HEADING = re.compile(r"^### (\d{4}-\d\d-\d\d \d\d:\d\d|----) (.+)$", re.M)
NOTICE = "Historical user excerpts. Verify scope, exceptions and later changes before use."


def select(turns, budget):
    """Rank whole sentences by specificity, directive wording and recency. Restore source order."""
    candidates = []
    for source, text in turns:
        if not SUBJECT.search(text):
            continue
        for number, sentence in enumerate(re.split(r"(?<=[.!?])\s+", text)):
            if SUBJECT.search(sentence) or QUALIFIER.search(sentence):
                weight = 2 * bool(SPECIFIC.search(sentence)) + bool(DIRECTIVE.search(sentence))
                candidates.append((weight, source, f"[{source}:{number}] {sentence}"))
    selected = []
    for i in sorted(range(len(candidates)), key=lambda i: (candidates[i][0], i), reverse=True):
        _, source, line = candidates[i]
        cost = len(line.encode()) + 2
        if cost <= budget:
            selected.append((i, source, line))
            budget -= cost
    selected.sort()
    return "\n\n".join(line for _, _, line in selected), [source for _, source, _ in selected]


def user_turns(cfg):
    """Read the active index only. Never follow a raw path or an arbitrary condensed_path."""
    wp = work_paths(cfg)
    index, folder = wp["sessions_index"], wp["sessions_dir"]
    if not index.is_file() or index.is_symlink() or folder.is_symlink() or (wp["work"] / ".publishing").exists():
        raise ValueError("missing or unavailable index; run researchatlas extract")
    project = cfg["project"]
    expected = extract_fingerprint(cfg)
    seen = set()
    turns = []
    with index.open(encoding="utf8") as stream:
        for line in stream:
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("invalid session index")
            source = row.get("source")
            if (
                source not in ("codex", "claude")
                or row.get("kind") != "root"
                or row.get("selected_by") != "cwd"
                or not under(row.get("cwd"), project["roots"])
            ):
                continue
            if row.get("stale") or row.get("fingerprint") != expected:
                raise ValueError("stale or incompatible index; run researchatlas extract")
            if not row.get("n_user_msgs"):
                continue
            short = row.get("short_id")
            if not isinstance(short, str) or not re.fullmatch(r"[\w-]+", short):
                raise ValueError("invalid session alias")
            path = folder / f"{source}_{short}.md"
            name = path.name.casefold()
            if (
                name in seen
                or path.is_symlink()
                or path.resolve().parent != wp["work"].resolve() / "sessions"
                or not row.get("condensed_path")
                or Path(row["condensed_path"]).name != path.name
            ):
                raise ValueError("ambiguous or redirected session")
            seen.add(name)
            text = path.read_text(encoding="utf8")
            lines = text.split("\n", 7)
            if (
                len(lines) < 8
                or not lines[0].startswith(f"# {source}:{short} ")
                or not lines[2].startswith(f"- id: {row.get('id')} ")
                or lines[3] != f"- cwd: {row['cwd']}"
                or lines[6]
            ):
                raise ValueError("session header mismatch; refresh the index")
            count = 0
            headings = list(HEADING.finditer(text))
            for i, match in enumerate(headings):
                stamp, label = match.groups()
                if label != "USER":
                    continue
                count += 1
                end = headings[i + 1].start() if i + 1 < len(headings) else len(text)
                body = text[match.end() : end].strip()
                # Skip incomplete turns, quotations and fenced examples as a unit.
                if (
                    stamp == "----"
                    or "[truncated " in body
                    or re.search(r"(?m)^\s*(?:>|~~~|```)", body)
                    or any(ord(c) < 32 and c not in "\n\t" for c in body)
                ):
                    continue
                turns.append((stamp, row.get("start") or "", source, short, i + 1, " ".join(body.split())))
            if count != row["n_user_msgs"]:
                raise ValueError("user heading count mismatch; refresh the index")
    for _, _, source, short, position, text in sorted(turns):
        provider = "X" if source == "codex" else "C"
        yield f"{provider}{short}#{position}", text


def cmd_instructions(cfg, args):
    if args.budget < 128:
        print("instructions: --budget must be at least 128 UTF-8 bytes", file=sys.stderr)
        return 2
    try:
        text, _ = select(user_turns(cfg), args.budget - len(NOTICE.encode()) - 4)
    except (OSError, ValueError) as exc:
        print(f"INCOMPLETE instructions: {exc}", file=sys.stderr)
        return 1
    # One separator fits the two bytes charged by select even on CRLF streams.
    print(NOTICE + "\n" + (text.replace("\n\n", "\n") or "No eligible excerpts fit."))
    return 0

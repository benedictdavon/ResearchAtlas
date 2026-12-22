"""D41. Bounded historical coding guidance from indexed project user turns."""

import json
import re
import sys
from pathlib import Path

from atlaslib.core import USER_LABELS, under, work_paths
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


def _write_utf8_line(text):
    """Write standing output as UTF-8 bytes on CLI pipes, including Windows pipes (D45)."""
    line = text + "\n"
    binary = getattr(sys.stdout, "buffer", None)
    if binary is None:
        sys.stdout.write(line)
    else:
        binary.write(line.encode("utf-8"))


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


def indexed_user_sections(
    cfg,
    *,
    include_copilot=False,
    include_cwd_also=False,
    apply_exclusions=False,
    strict=False,
    return_exclusions=False,
):
    """Read user sections from the generated index and condensed files, never arbitrary source paths.

    The default D41 view keeps its original Codex/Claude root selection. The standing view opts into Copilot's
    provider-authored USER sections while applying current exclusions. D35's condensed USER headings already mark
    attributed live suffixes; replayed, ambiguous and unattributed material has no USER heading. Session diagnostics
    are retained as provenance rather than used to discard unrelated USER sections. No raw source reader is involved.
    """
    wp = work_paths(cfg)
    index, folder = wp["sessions_index"], wp["sessions_dir"]
    if not index.is_file() or index.is_symlink() or folder.is_symlink() or (wp["work"] / ".publishing").exists():
        raise ValueError("missing or unavailable index; run researchatlas extract")
    project = cfg["project"]
    expected = extract_fingerprint(cfg)
    roots = list(project["roots"])
    if include_cwd_also:
        roots.extend(project.get("cwd_also", []))
    excluded_roots = project.get("exclude_cwd", []) if apply_exclusions else []
    excluded_ids = project.get("exclude_ids", []) if apply_exclusions else []
    providers = ("codex", "claude", "copilot") if include_copilot else ("codex", "claude")
    seen = set()
    turns = []
    exclusions = {"handoff_sessions": 0, "truncated_turns": 0, "quoted_or_fenced_turns": 0}
    with index.open(encoding="utf8") as stream:
        for line in stream:
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("invalid session index")
            source = row.get("source")
            allowed_kind = (
                row.get("kind") == "root"
                if source in ("codex", "claude")
                else (source == "copilot" and row.get("kind") in ("chat", "agent", "transcript"))
            )
            if (
                source not in providers
                or not allowed_kind
                or row.get("selected_by") != "cwd"
                or not under(row.get("cwd"), roots)
                or any(under(row.get("cwd"), (excluded,)) for excluded in excluded_roots)
                or any(isinstance(row.get("id"), str) and row["id"].startswith(prefix) for prefix in excluded_ids)
            ):
                continue
            if row.get("stale") or row.get("fingerprint") != expected:
                raise ValueError("stale or incompatible index; run researchatlas extract")
            n_user = row.get("n_user_msgs")
            if isinstance(n_user, bool) or not isinstance(n_user, int) or n_user < 0:
                raise ValueError("invalid user heading count; refresh the index")
            if not n_user:
                continue
            short = row.get("short_id")
            sid = row.get("id")
            if (
                not isinstance(short, str)
                or not re.fullmatch(r"[\w-]+", short)
                or (strict and (not isinstance(sid, str) or not sid))
            ):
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
            diagnostics = row.get("diagnostics") if isinstance(row.get("diagnostics"), dict) else {}
            handoff = {
                key: value
                for key, value in (
                    ("inline", diagnostics.get("t3_inline", 0)),
                    ("replayed", diagnostics.get("t3_replayed_items", 0)),
                    ("ambiguous", diagnostics.get("t3_ambiguous", 0)),
                    ("unattributed", diagnostics.get("t3_unattributed", 0)),
                )
                if isinstance(value, int) and not isinstance(value, bool) and value > 0
            }
            if handoff:
                exclusions["handoff_sessions"] += 1
            text = path.read_text(encoding="utf8")
            lines = text.split("\n", 7)
            if (
                len(lines) < 8
                or not lines[0].startswith(f"# {source}:{short} ")
                or not lines[2].startswith(f"- id: {sid} ")
                or lines[3] != f"- cwd: {row.get('cwd') or '—'}"
                or lines[6]
            ):
                raise ValueError("session header mismatch; refresh the index")
            if strict:
                cli = row.get("cli_version") or "—"
                kind = row.get("kind")
                parent = row.get("parent_id") or "—"
                start = row.get("start") or "—"
                end = row.get("end") or "—"
                raw_path = row.get("raw_path")
                raw_size = row.get("raw_size")
                if (
                    not isinstance(raw_path, str)
                    or not raw_path
                    or isinstance(raw_size, bool)
                    or not isinstance(raw_size, int)
                    or raw_size < 0
                ):
                    raise ValueError("session source provenance is missing; refresh the index")
                raw = f"- raw: {raw_path} ({raw_size / 1048576:.2f} MB)"
                if (
                    lines[1] != f"- kind: {kind} · source: {source} · cli: {cli}"
                    or lines[2] != f"- id: {sid} · parent: {parent}"
                    or lines[4] != f"- start: {start} · end: {end}"
                    or lines[5] != raw
                ):
                    raise ValueError("session provenance mismatch; refresh the index")
            count = 0
            headings = list(HEADING.finditer(text))
            for i, match in enumerate(headings):
                stamp, label = match.groups()
                if label not in USER_LABELS:
                    continue
                count += 1
                end = headings[i + 1].start() if i + 1 < len(headings) else len(text)
                body = text[match.end() : end].strip()
                # Skip incomplete turns, quotations and fenced examples as a unit.
                if stamp == "----":
                    continue
                if "[truncated " in body:
                    exclusions["truncated_turns"] += 1
                    continue
                if re.search(r"(?m)^\s*(?:>|~~~|```)", body):
                    exclusions["quoted_or_fenced_turns"] += 1
                    continue
                if any(ord(c) < 32 and c not in "\n\t" for c in body):
                    continue
                turns.append(
                    {
                        "stamp": stamp,
                        "start": row.get("start") or "",
                        "provider": source,
                        "session": short,
                        "session_id": sid,
                        "section": i + 1,
                        "end": row.get("end") or "",
                        "source_role": label,
                        "boundary": "D35",
                        "handoff": handoff,
                        "text": body,
                    }
                )
            if count != n_user:
                raise ValueError("user heading count mismatch; refresh the index")
    turns = sorted(
        turns, key=lambda turn: (turn["stamp"], turn["start"], turn["provider"], turn["session"], turn["section"])
    )
    return (turns, exclusions) if return_exclusions else turns


def user_turns(cfg):
    """D41-compatible chronological excerpts from indexed Codex and Claude root user sections."""
    turns = indexed_user_sections(cfg)
    for turn in turns:
        source, short = turn["provider"], turn["session"]
        provider = "X" if source == "codex" else "C"
        yield f"{provider}{short}#{turn['section']}", " ".join(turn["text"].split())


def cmd_instructions(cfg, args):
    if args.budget < 128:
        print("instructions: --budget must be at least 128 UTF-8 bytes", file=sys.stderr)
        return 2
    if getattr(args, "standing", False):
        from atlaslib.standing import collect_standing, render_standing

        try:
            result = collect_standing(cfg)
        except (OSError, ValueError) as exc:
            print(f"INCOMPLETE standing instructions: {exc}", file=sys.stderr)
            return 1
        _write_utf8_line(render_standing(result, args.budget))
        return 0
    try:
        text, _ = select(user_turns(cfg), args.budget - len(NOTICE.encode()) - 4)
    except (OSError, ValueError) as exc:
        print(f"INCOMPLETE instructions: {exc}", file=sys.stderr)
        return 1
    # One separator fits the two bytes charged by select even on CRLF streams.
    print(NOTICE + "\n" + (text.replace("\n\n", "\n") or "No eligible excerpts fit."))
    return 0

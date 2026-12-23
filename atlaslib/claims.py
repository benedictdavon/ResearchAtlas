"""check-claims: fill in path statuses and check the citations of one findings or claims file (docs/prompts/).

It does by script what the extraction prompt used to ask of the model, one lookup per path (D59).
"""

import os
import re
import sys
from collections import Counter
from pathlib import Path

from atlaslib import path_text
from atlaslib.core import read_jsonl, work_paths
from atlaslib.provenance import Sources
from atlaslib.review import condensed_file

PATHS_FIELD_RE = re.compile(r"(?<=\| )paths:.*?(?= \| |$)")
STATUS_RE = re.compile(r"\s*(?:✓exists|✗missing|\?(?:not-indexed|not-absolute|unverified|unreachable|error))\b")
SPAN_RE = re.compile(r"`([^`]+)`")
CITATION_RE = re.compile(r"\b(codex|claude|copilot|antigravity):([\w.-]+) (\d{4}-\d\d-\d\d)\b(?: L(\d+))?")
# Shapes of real credentials. A findings file is kept and read by many agents, so a value must not enter it.
SECRET_RE = re.compile(
    r"\bsk-[\w-]{20,}|\bgh[pousr]_\w{30,}|\bgithub_pat_\w{30,}|\bAKIA[0-9A-Z]{16}\b|\bAIza[\w-]{30,}|\bhf_\w{30,}"
    r"|\bxox[abprs]-[\w-]{10,}|\beyJ[\w-]{15,}\.[\w-]{15,}\.|BEGIN [A-Z ]*PRIVATE KEY"
    r"|(?i:password|passwd|secret|api[_-]?key|token)\s*[=:]\s*[\"'`]?(?=[^\s\"'`]*\d)[\w+/=.-]{16,}"
)
MARKS = {"exists": "✓exists", "missing": "✗missing"}


def path_marks(cfg):
    """{comparison key: mark} from the verified paths of the last `paths` or `refresh` run."""
    path = work_paths(cfg)["paths"]
    if not path.exists():
        raise ValueError(f"{path} missing; run refresh first")
    return {path_text.key(r["path"]): MARKS.get(r.get("status"), f"?{r.get('status')}") for r in read_jsonl(path)}


def mark_paths(line, known, counts, folders=()):
    """The claim line with one fresh status behind each path of its `paths:` field. A relative path is looked up in
    `folders`. Only "exists" is kept for it: "missing" may just mean that it was relative to another folder."""

    def status(match):
        path = match.group(1).strip()
        mark = known.get(path_text.key(path), "?not-indexed")
        if path_text.flavor(path) is None:
            found = {known.get(path_text.key(f"{folder}/{path}")) for folder in folders}
            mark = MARKS["exists"] if MARKS["exists"] in found else None
        counts[mark or "relative, not found"] += 1
        return f"{match.group(0)} {mark}" if mark else match.group(0)

    return PATHS_FIELD_RE.sub(lambda m: SPAN_RE.sub(status, STATUS_RE.sub("", m.group(0))), line)


def cited_sessions(source, sid, sessions):
    return [r for r in sessions if r["source"] == source and (r["short_id"] == sid or r["id"].startswith(sid))]


def citation_problems(line, sessions, sections):
    """Reasons why a claim's citations cannot be opened."""
    cited = CITATION_RE.findall(line)
    if not cited and "[file:" not in line:
        return ["no citation"]
    out = []
    for source, sid, date, number in cited:
        hits = cited_sessions(source, sid, sessions)
        if len(hits) != 1:
            out.append(f"{source}:{sid} names {'no indexed session' if not hits else 'several sessions'}")
            continue
        dated = sections(hits[0])  # a line above the first section is the header, which has no date of its own
        if date not in {d for _, d in dated}:
            out.append(f"{source}:{sid} has no section dated {date}")
        elif number and next((d for start, d in reversed(dated) if start <= int(number)), date) != date:
            out.append(f"{source}:{sid} line {number} is not in a section dated {date}")
    return out


def cmd_check_claims(cfg, args):
    """Rewrite the path statuses in place; print problems, never a secret. Exit 1 when there is a problem."""
    target = Path(args.file)
    text = target.read_text(encoding="utf-8")
    sources = Sources(cfg)
    sessions = [r for r in sources.index if (r["source"], r["id"]) not in sources.excluded]
    known, counts, cache, problems, claims = path_marks(cfg), Counter(), {}, [], 0

    def sections(rec):
        """[(line number, date)] of the session's section headings."""
        name = condensed_file(rec, cfg["home"])
        if name not in cache:
            body = Path(name).read_text(encoding="utf-8") if name and os.path.isfile(name) else ""
            found = ((n, re.match(r"### (\d{4}-\d\d-\d\d) ", x)) for n, x in enumerate(body.split("\n"), 1))
            cache[name] = [(n, m.group(1)) for n, m in found if m]
        return cache[name]

    out, section = [], ""
    for n, line in enumerate(text.split("\n"), 1):
        if line.startswith("## "):
            section = line[3:].strip()
        if line.startswith("- ") and section and section != "NOTES":
            claims += 1
            cited = CITATION_RE.search(line)
            hits = cited_sessions(cited.group(1), cited.group(2), sessions) if cited else []
            folder = (hits[0].get("cwd") if len(hits) == 1 else None) or ""
            # A session started above the project often names files relative to the project.
            inside = [r for r in map(str, cfg["project"].get("roots", [])) if folder and path_text.under(r, [folder])]
            line = mark_paths(line, known, counts, [folder, *inside] if folder else ())
            problems += [f"line {n}: {p}" for p in citation_problems(line, sessions, sections)]
        if SECRET_RE.search(line):
            problems.append(f"line {n}: looks like it contains a password, key or token; remove the value")
        out.append(line)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text("\n".join(out), encoding="utf-8", newline="\n")
    os.replace(tmp, target)
    print(f"{claims} claims; paths: " + (", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "none"))
    for p in problems:
        print(f"  {p}", file=sys.stderr)
    if not claims:
        raise ValueError(f"{target}: no claims found")
    return 1 if problems else 0

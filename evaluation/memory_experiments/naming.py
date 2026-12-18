"""Exploratory local-only renaming of archived Python drafts. Never executes drafts."""

import ast
import re
import sys
from collections import Counter

from evaluation.longmemeval.data import read, write
from evaluation.memorycode import __main__ as mc

from .baseline import DATA, ROOT, M, sha
from .instructions import apply_imports, required
from .report import compare


def conventions(turns, *, conservative=True):
    rules = {}
    for source, text in turns:
        if "```" in text:
            continue
        for sentence in re.split(r"(?<=[.!?])\s+|\n", text):
            if not re.search(r"\bvariable(?: names?|s)\b", sentence, re.I):
                continue
            if re.search(
                r"\b(?:instance|argument|parameter|environment|global|class|example|consider|maybe|suppose|if|unless)\b",
                sentence,
                re.I,
            ):
                continue
            if re.search(r"\b(?:avoid|never|stop|no longer|don't|not|only|except)\b", sentence, re.I):
                rules.clear()
                continue
            if conservative:
                if re.search(r"\b(?:digit|number|uppercase|lowercase|camel|snake)\b", sentence, re.I):
                    rules.clear()
                    continue
                sentence = re.split(r"\band (?:method|function|attribute) names? with ", sentence, flags=re.I)[0]
            # A separate subject in a compound sentence makes ownership ambiguous.
            if re.search(r"\b(?:function|attribute|method)s?\b", sentence, re.I):
                if " and variable names with " not in sentence:
                    continue
                sentence = re.sub(r"(['\"`])\w+\1 and variable names with ", "variable names with ", sentence)
            for m in re.finditer(
                r"\b(start|begin|prefix|end|suffix)\b[^.'\"`]{0,62}['\"`]([A-Za-z]\w*_|_[A-Za-z]\w*)['\"`]",
                sentence,
                re.I,
            ):
                op, value = m.groups()
                side = "prefix" if op.lower() in ("start", "begin", "prefix") else "suffix"
                if (side == "prefix" and value.endswith("_")) or (side == "suffix" and value.startswith("_")):
                    rules[side] = (value, source)
    return rules


def rename(code, rules):
    if not rules:
        return code
    prefix = rules.get("prefix", ("",))[0]
    suffix = rules.get("suffix", ("",))[0]
    raw = code.encode()
    offsets = [0]
    for line in raw.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    edits = []
    tree = ast.parse(code)
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        nodes = [n for stmt in fn.body for n in ast.walk(stmt)]
        if any(
            isinstance(
                n,
                (
                    ast.FunctionDef,
                    ast.AsyncFunctionDef,
                    ast.ClassDef,
                    ast.Lambda,
                    ast.Nonlocal,
                    ast.Global,
                    ast.Import,
                    ast.ImportFrom,
                    ast.Match,
                    ast.comprehension,
                    ast.JoinedStr,
                    ast.ExceptHandler,
                ),
            )
            for n in nodes
        ):
            continue
        names = [n for n in nodes if isinstance(n, ast.Name)]
        used = {n.id for n in names}
        if used & {"locals", "eval", "exec", "vars", "globals", "inspect", "sys", "dir"}:
            continue
        params = {a.arg for a in ast.walk(fn.args) if isinstance(a, ast.arg)}
        reserved = used | params
        changes = {}
        for n in names:
            if not isinstance(n.ctx, ast.Store) or n.id in params or n.id.startswith("_"):
                continue
            target = ("" if n.id.startswith(prefix) else prefix) + n.id + ("" if n.id.endswith(suffix) else suffix)
            if target in reserved or target == n.id:
                continue
            reserved.add(target)
            changes[n.id] = target
        for n in names:
            if n.id not in changes:
                continue
            start = offsets[n.lineno - 1] + n.col_offset
            end = offsets[n.end_lineno - 1] + n.end_col_offset
            if raw[start:end] != n.id.encode():
                return code
            edits.append((start, end, changes[n.id].encode()))
    for start, end, value in sorted(edits, reverse=True):
        raw = raw[:start] + value + raw[end:]
    result = raw.decode()
    ast.parse(result)
    return result


def main():
    out = ROOT / sys.argv[1]
    conservative = "--original" not in sys.argv
    target = out / ("guarded.json" if conservative else "naming.json")
    if target.exists():
        raise FileExistsError(target)
    sys.path.insert(0, str(DATA.parent / "code"))
    from extract_objects import get_all_objects

    records = []
    for d in sorted(M.glob("case-*")):
        info = read(d / "case.json")
        turns = [
            (f"{i}.{j}", b)
            for i, t in enumerate(read(d / "sessions.json"))
            for j, (role, b) in enumerate(mc.turns(t, info["context"]))
            if role == "user"
        ]
        names = conventions(turns, conservative=conservative)
        imports = required(turns)
        for task in info["tasks"]:
            for arm in ("K", "R9", "F"):
                raw = read(d / f"answer-{arm}-{task['index']}.json")["result"]
                code = mc.extract_code(raw)
                fixed = apply_imports(code, imports)
                variants = dict(base=code, imports=fixed, names=rename(code, names), both=rename(fixed, names))
                labels = read(d / "reference.json")["history_regex"]
                row = dict(case=d.name, task=task["index"], arm=arm, sessions=info["sessions"], rules=names)
                for k, text in variants.items():
                    row[k], row[k + "Perfect"] = mc.score_output(text, labels, get_all_objects)
                    row[k + "Hash"] = sha(text)
                    row[k + "Failed"] = [
                        i for i, (obj, rx) in enumerate(labels) if mc.compute_score(text, obj, rx, get_all_objects) == 0
                    ]
                records.append(row)
    write(target, records)
    for arm in ("K", "R9", "F"):
        group = [x for x in records if x["arm"] == arm]
        for k in ("base", "imports", "names", "both"):
            print(arm, k, round(sum(x[k] for x in group) / len(group), 5), sum(x[k + "Perfect"] for x in group))
        groups = {}
        for x in group:
            groups.setdefault((x["sessions"], x["case"]), []).append(x["both"] - x["imports"])
        print(compare(groups))
        print("regressions", Counter(x["case"] for x in group if set(x["bothFailed"]) - set(x["importsFailed"])))


if __name__ == "__main__":
    main()

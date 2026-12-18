"""Experimental extractive memory and narrow Python draft verification. No code execution."""

import ast
import re
import sys

from atlaslib.instructions import DIRECTIVE, SUBJECT, select
from evaluation.longmemeval.data import fit

IMPORT = re.compile(r"\b(?:always import(?:ing)?|import(?:ing)?)\s+(?:the\s+)?['\"`]?([a-z][a-z0-9_]*)\b", re.I)
BLOCK = re.compile(
    r"\b(?:not|never|avoid|except|unless|only|instead|stop|remove|no longer|don't always|don't import|do not)\b", re.I
)


def extracts(turns, budget, mode="rules"):
    if mode == "ordered":
        return select(turns, budget)
    rows = []
    for source, text in reversed(turns):
        if mode != "all" and not SUBJECT.search(text):
            continue
        if mode == "rules" and not DIRECTIVE.search(text) and not re.search(r"[@`_]", text):
            continue
        if mode == "sentences":
            for j, sentence in reversed(list(enumerate(re.split(r"(?<=[.!?])\s+", text)))):
                if SUBJECT.search(sentence) or re.search(r"[@`_]|\b(?:instead|unless|except|no longer)\b", sentence):
                    rows.append((f"[{source}:{j}] {sentence}", source))
        else:
            rows.append((f"[{source}] {text}", source))
    if mode in ("priority", "sentences"):
        positions = {k: i for i, (k, _) in enumerate(turns)}

        def weight(row):
            text = row[0].partition("] ")[2]
            specific = bool(
                re.search(
                    r"[@`_]|['\"][\w.]+['\"]|\b(?:import\w*|decorators?|prefix|suffix|docstring\w*|assert\w*|annotat\w*)\b",
                    text,
                    re.I,
                )
            )
            return 2 * specific + bool(DIRECTIVE.search(text))

        chosen = sorted(fit(sorted(rows, key=weight, reverse=True), budget)[::-1], key=lambda row: positions[row[1]])
    else:
        chosen = fit(rows, budget)[::-1]
    return "\n\n".join(t for t, _ in chosen), [k for _, k in chosen]


def required(turns):
    allowed = {}
    disputed = set()
    for source, text in turns:
        if any(mark in text for mark in ("```", "~~~", "<system>", "BEGIN HANDOFF")):
            continue
        for s in re.split(r"(?<=[.!?])\s+|\n", text):
            if re.search(r"\b(?:stop|remove|no longer|never|avoid|instead|unless|only)\b", s, re.I):
                disputed.update(set(re.findall(r"\w+", s)) & sys.stdlib_module_names)
                continue
            if "import" not in s.lower():
                continue
            if re.search(r"\b(?:example|imagine|if you use|unless|might import|could import|instead|only)\b", s, re.I):
                continue
            s = re.sub(r"even if (?:it.s|it is) not (?:explicitly )?used", "", s, flags=re.I)
            s = re.sub(r"even if you (?:think you )?might not need", "", s, flags=re.I)
            if BLOCK.search(s):
                disputed.update(set(re.findall(r"\w+", s)) & sys.stdlib_module_names)
                continue
            if re.search(r"\b(always import|even if|from now on|going forward)\b", s, re.I) and not re.search(
                r"\b(?:example|imagine|might import|could import)\b", s, re.I
            ):
                for name in IMPORT.findall(s) + re.findall(r"['\"]([a-z]\w*)['\"] module.*always import it\b", s):
                    if name in sys.stdlib_module_names and not name.startswith("_"):
                        allowed[name] = source
    return {k: v for k, v in allowed.items() if k not in disputed}


def apply_imports(code, rules):
    tree = ast.parse(code)
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    used.update(a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names)
    wanted = sorted(set(rules) - used)
    if any(k not in sys.stdlib_module_names or k.startswith("_") for k in wanted):
        raise ValueError("invalid import")
    if not wanted:
        return code
    offset = 0
    for node in tree.body:
        if (isinstance(node, ast.ImportFrom) and node.module == "__future__") or (
            node is tree.body[0]
            and isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            offset = node.end_lineno
        else:
            break
    lines = code.splitlines(keepends=True)
    prefix = "".join(lines[:offset])
    if prefix and not prefix.endswith("\n"):
        prefix += "\n"
    result = prefix + "".join(f"import {name}\n" for name in wanted) + "".join(lines[offset:])
    ast.parse(result)
    return result

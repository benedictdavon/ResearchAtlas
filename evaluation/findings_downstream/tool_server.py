"""The evaluated agent's only tools: Bash, Read, Grep and Glob over MCP stdio. Runs *inside* the sandbox (sandbox.py),
so every file access and command is confined by the operating system, not by a permission prompt.

Standalone on purpose: the sandbox holds this file, one ResearchAtlas engine and one synthetic home, nothing else.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

MAX_OUTPUT = 30_000  # characters, as Claude Code's own Bash tool
READ_LINES = 2000


def schema(required, **props):
    return {
        "type": "object",
        "properties": {k: {"type": t, "description": d} for k, (t, d) in props.items()},
        "required": required,
    }


TOOLS = [
    {
        "name": "Bash",
        "description": "Run a bash command in the project folder and return its output.",
        "inputSchema": schema(["command"], command=("string", "The command to run")),
    },
    {
        "name": "Read",
        "description": "Read a text file with line numbers.",
        "inputSchema": schema(
            ["file_path"],
            file_path=("string", "Absolute path, or relative to the project folder"),
            offset=("integer", "First line to read, from 1"),
            limit=("integer", f"Number of lines, default {READ_LINES}"),
        ),
    },
    {
        "name": "Grep",
        "description": "Search file contents with a regular expression. Prints path:line:text.",
        "inputSchema": schema(
            ["pattern"],
            pattern=("string", "Python-style regular expression"),
            path=("string", "File or folder, default the project folder"),
            glob=("string", "Only files whose name matches, such as *.md"),
            ignore_case=("boolean", "Ignore case"),
            head_limit=("integer", "Maximum matching lines, default 100"),
        ),
    },
    {
        "name": "Glob",
        "description": "List files matching a glob pattern such as **/*.py.",
        "inputSchema": schema(
            ["pattern"], pattern=("string", "Glob pattern"), path=("string", "Folder, default the project folder")
        ),
    },
]


def resolve(path):
    return Path(os.path.expanduser(path or "."))


def bash(command):
    try:
        proc = subprocess.run(["bash", "-c", command], capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return "error: the command took longer than 60 seconds"
    out = (proc.stdout + proc.stderr).decode("utf-8", "replace")
    return out + (f"\n[exit {proc.returncode}]" if proc.returncode else "")


def read(file_path, offset=1, limit=READ_LINES):
    lines = resolve(file_path).read_text(encoding="utf-8", errors="replace").split("\n")
    first = max(1, int(offset))
    return "\n".join(f"{n}\t{t}" for n, t in enumerate(lines[first - 1 : first - 1 + int(limit)], first))


def grep(pattern, path=".", glob="*", ignore_case=False, head_limit=100):
    rx, root, hits = re.compile(pattern, re.I if ignore_case else 0), resolve(path), []
    if not root.exists():
        return f"error: {path} does not exist"
    for file in [root] if root.is_file() else sorted(p for p in root.rglob(glob) if p.is_file()):
        for n, line in enumerate(file.read_text(encoding="utf-8", errors="replace").split("\n"), 1):
            if rx.search(line):
                hits.append(f"{file}:{n}:{line}")
    more = len(hits) - int(head_limit)
    return "\n".join(hits[: int(head_limit)] + ([f"({more} more lines)"] if more > 0 else [])) or "No matches"


def glob(pattern, path="."):
    return "\n".join(str(p) for p in sorted(resolve(path).glob(pattern))[:500]) or "No files"


CALLS = {"Bash": bash, "Read": read, "Grep": grep, "Glob": glob}


def call(name, arguments):
    try:
        text, failed = CALLS[name](**arguments), False
    except (OSError, TypeError, ValueError, KeyError, re.error, NotImplementedError) as exc:
        text, failed = f"error: {type(exc).__name__}: {exc}", True
    if len(text) > MAX_OUTPUT:
        text = text[:MAX_OUTPUT] + f"\n[output cut at {MAX_OUTPUT} characters]"
    return {"content": [{"type": "text", "text": text or "(no output)"}], "isError": failed}


def answer(message):
    method, params = message.get("method"), message.get("params") or {}
    if method == "initialize":
        return {
            "protocolVersion": params.get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "lab", "version": "1"},
        }
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        return call(params.get("name"), params.get("arguments") or {})
    return {} if method == "ping" else None


def main():
    for raw in sys.stdin.buffer:
        message = json.loads(raw)
        if "id" not in message:
            continue  # a notification
        result = answer(message)
        reply = {"jsonrpc": "2.0", "id": message["id"]}
        if result is None:
            reply["error"] = {"code": -32601, "message": f"unknown method {message.get('method')}"}
        else:
            reply["result"] = result
        sys.stdout.buffer.write(json.dumps(reply, ensure_ascii=False).encode() + b"\n")
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()

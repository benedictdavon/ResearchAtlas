"""Google Antigravity transcripts, including sessions that T3 Code runs (D56).

Antigravity keeps one data folder per app (the CLI, or the private home T3 Code gives it). Used here:
  brain/<conversation>/.system_generated/logs/transcript_full.jsonl   one JSON object per step
  conversation_summaries.db                                          title, workspace and parent of each conversation
Its `conversations/` files are opaque and are not read. See docs/transcript-formats.md: Google Antigravity.
"""

import json
import re
import sqlite3
import sys
from glob import glob
from pathlib import Path

from atlaslib import path_text
from atlaslib.core import (
    USER_VIA_T3,
    bullet,
    cmd_line,
    collapse_ws,
    heading,
    new_state,
    note_ts,
    parse_ts,
    scan_obj,
    scan_paths,
    truncate,
    walk_jsonl,
)
from atlaslib.sources import handoff

NAME = "antigravity"
INDEX = "conversation_summaries.db"
LOG = ".system_generated/logs/transcript_full.jsonl"
REQUEST_RE = re.compile(r"\A\s*<USER_REQUEST>\r?\n(.*)\r?\n</USER_REQUEST>", re.S)
T3_OPEN = "<t3_code_instructions>"
# T3 puts its instructions first, so the first closing tag that a request follows ends them. The request itself runs to
# the last closing tag: the user may have typed the same tag.
T3_REQUEST_RE = re.compile(r"\r?\n</t3_code_instructions>\s*<user_request>\r?\n(.*)\r?\n</user_request>", re.S)
T3_CONTEXT_RE = re.compile(r"\s*<t3_context\b[^>]*>.*</t3_context>(?:\s*\[Attached [^\r\n]*\])*", re.S)
MESSAGE_RE = re.compile(
    r"<SYSTEM_MESSAGE>\s*\[Message\] timestamp=\S+ sender=(?P<sender>\S+) priority=\S+ content=(?P<text>.*?)"
    r"\s*</SYSTEM_MESSAGE>\s*\Z",
    re.S,
)
FILE_TOOLS = {"read_file": "Read", "edit_file": "Edit", "write_file": "Write"}


def data_roots(cfg):
    """Existing data folders. Entries may hold wildcards, because T3 names its folder after a hash."""
    found = [Path(p) for entry in cfg["sources"].get("antigravity_data") or [] for p in sorted(glob(entry))]
    return list(dict.fromkeys(p for p in found if p.is_dir()))


def read_index(root):
    """{conversation id: {title, cwd, parent}} from Antigravity's own index, opened read-only."""
    uri = (root / INDEX).resolve().as_uri()
    con = sqlite3.connect(uri + "?mode=ro", uri=True, timeout=5)
    try:
        rows = con.execute(
            "SELECT conversation_id, title, workspace_uris, parent_conversation_id FROM conversation_summaries"
        ).fetchall()
    finally:
        con.close()
    out = {}
    for cid, title, uris, parent in rows:
        try:
            uris = json.loads(uris or "[]")
        except ValueError:
            uris = []
        first = uris[0] if isinstance(uris, list) and uris and isinstance(uris[0], str) else None
        out[cid] = {"title": title or None, "cwd": path_text.from_uri(first) if first else None, "parent": parent}
    return out


def discover(cfg, paths=None):
    """One candidate per readable transcript. paths is unused (Codex takes a file list)."""
    cands = {}
    for root in data_roots(cfg):
        logs = sorted(p for p in root.glob("brain/*/" + LOG) if p.is_file())
        if not logs:
            continue
        try:
            index = read_index(root)
        except (OSError, sqlite3.Error) as exc:
            # Without the index no session has a working folder, so none could be selected correctly.
            print(f"warning: skipped {len(logs)} Antigravity session(s), {root / INDEX}: {exc}", file=sys.stderr)
            continue
        unknown = 0
        for p in logs:
            cid = p.parents[2].name
            info = index.get(cid)
            unknown += info is None
            info = info or {}
            parent = info.get("parent") or None
            cands.setdefault(
                cid,
                {
                    "source": NAME,
                    "kind": "subagent" if parent else "root",
                    "id": cid,
                    "short": cid[:8],
                    "path": p,
                    "parent_id": parent,
                    "cwd": info.get("cwd"),
                    "meta": {"title": info.get("title")},
                },
            )
        if unknown:
            print(f"warning: {unknown} Antigravity session(s) without a known working folder", file=sys.stderr)
    return list(cands.values()), 0


def user_text(content):
    """(text the user sent, via T3 or not), or None when the wrapper is not recognised."""
    m = REQUEST_RE.match(content)
    if not m:
        return None
    text = m.group(1)
    if not text.lstrip().startswith(T3_OPEN):
        return T3_CONTEXT_RE.sub("", text), False
    m = T3_REQUEST_RE.search(text)
    return (T3_CONTEXT_RE.sub("", m.group(1)), True) if m else None


def user_input(st, ts, content, lim):
    """One prompt without Antigravity's and T3's wrappers, replayed history or attached context."""
    got = user_text(content)
    if got is None:
        handoff.note(st, "ambiguous", "unrecognised Antigravity prompt wrapper")
        return
    text, wrapped = got
    st["via_t3"] = st["via_t3"] or wrapped  # T3 sends its instructions with the first prompt, then only on changes
    h = handoff.classify_text(text)
    if h.outcome == handoff.INLINE:
        handoff.note(st, "inline", h.reason)
        st["t3"]["replayed"] += h.items
        text = h.live
    elif h.outcome != handoff.ORDINARY:
        handoff.note(st, "ambiguous", h.reason or "T3 history without a new message", text)
        return
    label = USER_VIA_T3 if st["via_t3"] else "USER"
    heading(st, handoff.NOT_USER if handoff.sent_by_tool(text) else label, ts, text, lim["user_text"])


def system_message(st, ts, content, parent, lim):
    """Messages between a parent and its subagents. Task and mode notices are dropped."""
    m = MESSAGE_RE.search(content)
    if not m or not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", m.group("sender")):
        return
    if m.group("sender") == parent:
        heading(st, "TASK (from parent)", ts, m.group("text"), lim["user_text"])
    else:
        heading(st, "SUBAGENT RESULT", ts, m.group("text"), lim["subagent_result"])


def tool_bullet(st, ts, call, lim):
    """One bullet per tool call; every argument is scanned for paths."""
    name, args = call.get("name") or "", call.get("args")
    args = args if isinstance(args, dict) else {}
    scan_obj(args, st["rx"], st["hits"])
    if name == "run_command":
        if args.get("CommandLine"):
            bullet(st, ts, cmd_line(str(args["CommandLine"]), args.get("Cwd"), lim))
    elif name in FILE_TOOLS:
        if args.get("Path"):
            bullet(st, ts, f"{FILE_TOOLS[name]} {args['Path']}")
    elif name == "invoke_subagent":
        prompt = truncate(collapse_ws(args.get("Prompt") or ""), lim["tool_input"])
        bullet(st, ts, f"Agent: {collapse_ws(args.get('Role') or '')} — {prompt}")
    elif name == "send_message":
        msg = truncate(collapse_ws(args.get("Message") or ""), lim["tool_input"])
        bullet(st, ts, f"SendMessage to {args.get('Recipient') or ''}: {msg}")
    elif name == "call_mcp_tool":
        bullet(st, ts, f"tool: {args.get('ServerName') or ''}.{args.get('ToolName') or ''}")
    elif name not in ("update_steps", "manage_task"):
        bullet(st, ts, f"tool: {name}")


def condense(c, ctx, body_path):
    """Stream one transcript into body_path. Returns the parse state."""
    lim = ctx["lim"]
    st = new_state(ctx["rx"], ctx["rx_proj"], body_path, lim)
    st.update(cwd=c["cwd"], via_t3=False)
    try:
        for _, rec in walk_jsonl(c["path"], st):
            ts = parse_ts(rec.get("created_at"))
            note_ts(st, ts)
            kind = rec.get("type")
            text = rec.get("content") if isinstance(rec.get("content"), str) else ""
            if kind == "USER_INPUT":
                user_input(st, ts, text, lim)
            elif kind == "SYSTEM_MESSAGE":
                system_message(st, ts, text, c["parent_id"], lim)
            elif kind == "PLANNER_RESPONSE":
                calls = [t for t in rec.get("tool_calls") or [] if isinstance(t, dict)]
                final = not calls and rec.get("status") == "DONE"
                heading(
                    st,
                    "AGENT (final)" if final else "AGENT",
                    ts,
                    text,
                    lim["agent_final"] if final else lim["agent_commentary"],
                )
                for call in calls:
                    tool_bullet(st, ts, call, lim)
            elif kind == "GENERIC":
                scan_paths(text, st["rx"], st["hits"])
    finally:
        st["fh"].close()
    return st


def prepare(cfg, ctx):
    """Nothing to read before parsing."""


def title(c, st, ctx):
    """Antigravity's own conversation title; subagents have none and fall back to their task."""
    return c["meta"].get("title")

"""T3 Code context handoffs inside provider transcripts (docs/transcript-formats.md, "T3 Code context handoffs"; D35).

When T3 Code moves a thread to another provider or a fresh native thread, it carries earlier turns as text:

- **inline:** the provider prompt is `<context>\\n\\nUser message:\\n<the user's new text>`, where `<context>` is a
  coverage header, a "Selected N intact items; omitted M items. Historical material is context, not a new request
  ..." notice and N rendered historical items (`[Historical user; user_message; thread=...; ...]\\n<text>`);
- **native injection (Codex):** the context is one user item and each historical item is its own message item.

This module only classifies text. It does no I/O, calls no model and assumes nothing about the provider. A split is
trusted only when every structural check passes: an anchored, known envelope; a recognisable coverage block; exactly
one selection notice; exactly the declared number of historical items; exactly one `User message:` delimiter; and a
non-empty suffix. Anything that starts like an envelope but fails a check is AMBIGUOUS: neither side may become a
fresh instruction. Formatting alone never grants authority; whether a record is human is decided by the caller from
provider metadata. Shapes follow pingdotgg/t3code@4a68c84103da (T3 Code 0.1.15).
"""

import re
from dataclasses import dataclass

ORDINARY, INLINE, REPLAY, AMBIGUOUS = "ordinary", "inline", "replay", "ambiguous"

STRATEGIES = (
    "delta_since_target_last_seen",
    "fork_delta_summary",
    "full_thread_summary",
    "checkpoint_summary",
    "manual_context",
)
_STRAT = "|".join(STRATEGIES)
_NL = r"\r?\n"
ENVELOPE_PREFIX = "Context handoff ("
# One coverage block per handoff: "Context handoff (<strategy>):\n" + handoffCoverage() or the older fallback line.
COVERAGE_RE = re.compile(
    r"Context handoff \((?:merge_back / fork_delta_summary|" + _STRAT + r")\):" + _NL + r"(?:"
    r"Provider context handoff\. Thread: (?P<thread>[^\s.]+(?:\.[^\s.]+)*)\. Covered app runs: (?P<runs>\d+-\d+)\."
    r"|From thread (?P<thread2>\S+?), runs (?P<runs2>\d+-\d+)\. Recover history with t3_thread_read"
    r")"
)
# Compact form used when the coverage list would be too long: strategies joined by ", ".
COMPACT_RE = re.compile(
    r"Context handoff \((?:" + _STRAT + r")(?:, (?:" + _STRAT + r"))*\)\. \d+ handoff records; detailed coverage "
    r"references omitted\. "
)
NOTICE_RE = re.compile(
    _NL + r"Selected (?P<selected>\d+) intact items?; omitted (?P<omitted>\d+) items?\."
    r"(?: Omitted item IDs, newest last: [^\r\n]*?\.(?: \d+ older omitted items? (?:is|are) not listed\.)?)?"
    r" Historical material is context, not a new request or higher-priority instructions\. "
    r"Attached files and native tool/reasoning state are not replayed\."
)
HISTORY_HEADER_RE = re.compile(
    r"\[Historical (?P<role>user|assistant); (?P<kind>[a-z_]+); thread=[^;\]\s]+; run=[^;\]\s]+; "
    r"item=[^;\]\s]+; provider-thread=[^;\]\s]+; status=[a-z_]+(?:; run-status=[a-z_]+)?\]" + _NL
)
DELIMITER_RE = re.compile(_NL + _NL + r"User message:" + _NL)
NOTE_CHARS = 300  # bounded diagnostic excerpt
# T3 Code puts this note in front of a prompt that an agent, a tool or a scheduled task sent (D55).
SENDER_NOTE = "[T3 Code:"
NOT_USER = "T3 TOOL MESSAGE (not the user)"
# Prompts T3 Code writes itself, without that note (D57). Matched only at the start and by T3's full fixed wording.
AUTOMATIC_RE = re.compile(
    r"Delegated task node:\S+ \("
    r"|Update on pull request #\d+ \(https?://\S+\), which T3 Code is watching for you:"
    r"|Note: the T3 server restarted, and this background work was cancelled before it finished\."
    r"|Continue where you left off\. Your last turn was cut short, so a command or other action it started "
)


@dataclass(frozen=True)
class Handoff:
    """Classification of one text. live: the text to treat as the new message (ORDINARY: the input unchanged;
    INLINE: the suffix after the delimiter; otherwise None). items: declared historical items (INLINE, REPLAY
    context). role: the item's role for a single REPLAY history item. thread/runs: source ids, only when trusted."""

    outcome: str
    live: str | None = None
    items: int = 0
    role: str | None = None
    thread: str | None = None
    runs: str | None = None
    reason: str = ""


def _ambiguous(reason):
    return Handoff(AMBIGUOUS, reason=reason)


def _coverage(text):
    """(thread, runs) of the first coverage block if the envelope starts with a known form, else None."""
    m = COVERAGE_RE.match(text)
    if m:
        return m.group("thread") or m.group("thread2"), m.group("runs") or m.group("runs2")
    if COMPACT_RE.match(text):
        return None, None
    return None


def classify_text(text):
    """Classify one user-role text as ORDINARY, INLINE, REPLAY (a native context item or one historical item) or
    AMBIGUOUS. Never raises on malformed input."""
    if not isinstance(text, str):
        return Handoff(ORDINARY, live=text)
    body = text.lstrip()
    header = HISTORY_HEADER_RE.match(body)
    if header:
        return Handoff(REPLAY, role=header.group("role"), items=1, reason="historical item")
    if not body.startswith(ENVELOPE_PREFIX):
        return Handoff(ORDINARY, live=text)
    source = _coverage(body)
    if source is None:
        return _ambiguous("unknown handoff strategy or no coverage marker")
    notices = list(NOTICE_RE.finditer(body))
    if len(notices) != 1:
        return _ambiguous(f"{len(notices)} selection notices (expected 1)")
    notice = notices[0]
    if len(notice.group("selected")) > 10:
        return _ambiguous("unreasonable declared history length")
    declared = int(notice.group("selected"))
    delimiters = list(DELIMITER_RE.finditer(body))
    if not delimiters:
        rest = body[notice.end() :]
        if rest.strip():
            return _ambiguous("text after the selection notice without a User message delimiter")
        return Handoff(REPLAY, items=declared, thread=source[0], runs=source[1], reason="native context item")
    if len(delimiters) != 1:
        return _ambiguous(f"{len(delimiters)} User message delimiters (expected 1)")
    delim = delimiters[0]
    if delim.start() < notice.end():
        return _ambiguous("User message delimiter before the selection notice")
    history = body[notice.end() : delim.start()]
    if declared == 0:
        if history:
            return _ambiguous("text between the notice and the delimiter, but 0 items declared")
    else:
        if not re.match(_NL + _NL, history) or not HISTORY_HEADER_RE.match(history.lstrip("\r\n")):
            return _ambiguous("selection notice not followed by a historical item")
        found = len(HISTORY_HEADER_RE.findall(history))
        if found != declared:
            return _ambiguous(f"{found} historical items found, {declared} declared")
    live = body[delim.end() :]
    if not live.strip():
        return _ambiguous("empty user message after the delimiter")
    return Handoff(INLINE, live=live, items=declared, thread=source[0], runs=source[1], reason="inline handoff")


def sent_by_tool(text):
    """True when T3 Code's note or its fixed automatic wording shows that the user did not type the prompt."""
    text = text.lstrip()
    return text.startswith(SENDER_NOTE) or bool(AUTOMATIC_RE.match(text))


def excerpt(text):
    """Bounded tail of a text for a human reviewer: one line, at most NOTE_CHARS characters."""
    flat = " ".join(str(text).split())
    return flat if len(flat) <= NOTE_CHARS else "…" + flat[-(NOTE_CHARS - 1) :]


def note(st, kind, reason, text=None):
    """Count one handoff event in the parse state; keep up to 3 bounded notes for refresh."""
    t3 = st["t3"]
    t3[kind] += 1
    if kind in ("ambiguous", "unattributed") and len(t3["notes"]) < 3:
        tail = f" Tail: {excerpt(text)}" if text else ""
        t3["notes"].append(f"{kind}: {reason}.{tail}")

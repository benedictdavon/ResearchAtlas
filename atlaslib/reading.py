"""read: print one condensed session for consolidation, without its routine steps (D58).

The condensed file never changes. A step is hidden only when every part of it is known to be routine (reading,
searching, listing, status); anything unrecognised stays visible. Each hidden run leaves its line numbers.
"""

import re
import sys

from atlaslib.core import read_jsonl, work_paths
from atlaslib.provenance import Sources
from atlaslib.review import (
    condensed_body,
    condensed_file,
    load_ledger,
    load_read_marks,
    reviewed_body_length,
    session_key,
)

READ_PART_CHARS = 30_000  # a Read tool adds line numbers and refuses more than about 25,000 tokens
PART_CHARS = 28_000  # Claude Code shows about 30,000 characters of a command's output
SHOWN_COMMAND = 200  # characters of a visible command; the rest is one `--lines` away
# `keep`: steps that carry a message; they are part of the step block but always shown.
STEP_RE = re.compile(
    r"- (?:(?P<cmd>`\$ .*)|Read (?:[A-Za-z]:[\\/]|[\\/]).*|(?:Edit|Write) (?P<edit>(?:[A-Za-z]:[\\/]|[\\/]).*)"
    r"|patch: (?P<patch>\S.*)|tool: ?\S*(?: \S+)?"
    r"|(?P<keep>(?:Agent: |SendMessage to |(?:spawn_agent|send_message|followup_task) → |request_user_input).*))"
)
COMMAND_RE = re.compile(r"`\$ (?P<text>.*?)`?(?: \(in (?P<dir>[^()]*)\))?$")

READ_ONLY = frozenset(
    "cd pushd popd pwd ls dir tree cat head tail less more grep egrep fgrep rg ag fd wc sort uniq cut tr nl diff cmp "
    "stat file du df which where type echo printf true date sleep whoami hostname uname basename dirname realpath "
    "readlink test [ jq md5sum sha256sum ps "
    "get-content get-childitem select-string set-location push-location pop-location get-location test-path "
    "resolve-path get-item get-itemproperty get-command get-date get-process get-filehash measure-object "
    "select-object where-object sort-object format-table format-list out-string out-null write-output write-host "
    "start-sleep convertfrom-json convertto-json compare-object get-member split-path join-path gc gci sls".split()
)
GIT_READ = frozenset(
    "status diff log show rev-parse ls-files ls-tree ls-remote blame grep describe shortlog merge-base cat-file "
    "rev-list check-ignore fetch".split()
)
GH_READ = {
    "pr": {"view", "list", "checks", "diff", "status"},
    "run": {"view", "list", "watch"},
    "issue": {"view", "list"},
}
# Anything here can write, or can run something the classifier does not see.
UNSAFE_RE = re.compile(r"\$\(|<\(|<<|`")
REDIRECT_RE = re.compile(r"\d?>&\d|(?:\d|&|\*)?>{1,2}\s*(?:/dev/null|\$null|nul)\b", re.I)
WRITING_OPTION = {
    "find": re.compile(r"\s-(?:exec|execdir|ok|delete|fprint)"),
    "sed": re.compile(r"\s(?:-[a-zA-Z]*i|--in-place)|\bw\s"),
    "sort": re.compile(r"\s(?:-o|--output)"),
}


# Line breaks are lost in condensed files, so a second command can follow a harmless one inside the same part.
LATER_COMMAND_RE = re.compile(
    r"\s(?:rm|rmdir|del|mv|cp|mkdir|touch|chmod|chown|ln|tee|kill|xargs|python[\d.]*|py|node|npm|npx|pnpm|pnpx|yarn|uv|"
    r"uvx|pip|wsl|docker|make|cargo|bash|sh|pwsh|powershell|curl|wget|claude|codex)(?:\.exe|\.cmd)?(?=\s|$)"
    r"|\s(?:git|gh|ruff)(?:\.exe)?\s",
    re.I,
)
CMDLET_RE = re.compile(r"(?<![\w-])[A-Z][a-z]+-[A-Z]\w+")


def segments(command, escapes):
    """[(part, part with quoted text blanked)] split at unquoted ; | & and line breaks, or None when a quote stays
    open. `escapes`: a backslash escapes a double quote (POSIX shells); in PowerShell it does not."""
    out, cur, bare, quote, skip = [], "", "", "", False
    for ch in command:
        if skip:
            skip = False
        elif escapes and ch == "\\" and quote != "'":
            skip = True
        elif quote:
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
            bare += ch
        elif ch in ";|&\n":
            out.append((cur.strip(), bare.strip()))
            cur = bare = ""
            continue
        else:
            bare += ch
        cur += ch
    if quote:
        return None
    return [part for part in [*out, (cur.strip(), bare.strip())] if part[0]]


def routine_segment(seg, bare):
    if ">" in bare or LATER_COMMAND_RE.search(bare):
        return False
    if any(c.lower() not in READ_ONLY for c in CMDLET_RE.findall(bare)):
        return False
    if re.fullmatch(r"\$\w+(?:\[[\d.,]+\])?", seg):
        return True  # PowerShell prints or pipes a variable
    value = re.sub(r"^(?:\$(?:env:)?[\w:]+|[A-Za-z_]\w*)\s*=\s*", "", seg)  # VAR=value or $var = command
    if value != seg and re.fullmatch(r"\"[^\"]*\"|'[^']*'|[^\s'\"&]*", value):
        return True  # only a literal was assigned
    seg = value
    words = seg.split()
    name = words[0].lower().rsplit("/", 1)[-1].removesuffix(".exe")
    if name in WRITING_OPTION and WRITING_OPTION[name].search(seg):
        return False
    if name in READ_ONLY or name in ("find", "sed"):
        return True
    args = [w for w in words[1:] if not w.startswith("-")]
    if name == "git":
        rest = re.sub(
            r"^\s*git(?:\.exe)?(?:\s+-C\s+(?:\"[^\"]*\"|\S+)|\s+-c\s+\S+|\s+--no-pager)*\s*", "", seg, flags=re.I
        )
        return rest.split(" ", 1)[0] in GIT_READ
    if name == "gh":
        return len(args) > 1 and args[1] in GH_READ.get(args[0], ())
    if name == "ruff":
        return "--fix" not in seg and "check" in seg
    return False


def routine_command(command):
    """True when every part of the visible command only reads, searches, lists or checks status."""
    text = REDIRECT_RE.sub(" ", re.sub(r"\s*…\[truncated \d+ chars\]$", "", command))
    if UNSAFE_RE.search(text):
        return False
    # The shell is unknown, so the command must be routine under every reading in which its quotes close. A command
    # cut in the middle of a quote has none, and stays visible.
    readings = [parts for parts in (segments(text, True), segments(text, False)) if parts]
    return bool(readings) and all(routine_segment(*part) for parts in readings for part in parts)


def shorten(line, cwd):
    """A visible command: capped, and without the working folder when it is the session's own."""
    m = COMMAND_RE.match(line[2:])
    if not m:
        return line, False
    text, folder = m.group("text"), m.group("dir")
    cut = len(text) > SHOWN_COMMAND
    text = text[:SHOWN_COMMAND] + "…" if cut else text
    where = f" (in {folder})" if folder and folder.rstrip("\\/").lower() != (cwd or "").rstrip("\\/").lower() else ""
    return f"- `$ {text}`{where}", cut


def step_lines(lines, start, end):
    """Index where the trailing block of tool steps of lines[start:end] begins. Steps always end an AGENT section,
    so a list item in the agent's own text above them is never taken for one."""
    i = end
    while i > start and not lines[i - 1].strip():
        i -= 1
    while i > start and STEP_RE.fullmatch(lines[i - 1]):
        i -= 1
    return i


def compact(lines, first=1, cwd=None):
    """Lines of the shorter view. `first` is the file line number of lines[0]."""
    out, n = [], len(lines)
    starts = [i for i, line in enumerate(lines) if line.startswith("### ")] + [n]
    out += lines[: starts[0]]
    for start, end in zip(starts, starts[1:], strict=False):
        if "AGENT" not in lines[start].split(" ", 3)[-1]:
            out += lines[start:end]
            continue
        steps = step_lines(lines, start + 1, end)
        out += lines[start:steps]
        hidden, changed, opened = 0, [], None

        def flush(last, out=out):
            nonlocal hidden, changed, opened
            if opened is not None:
                where = f"line {opened}" if opened == last else f"lines {opened}-{last}"
                files = f"; changed: {', '.join(dict.fromkeys(changed))}" if changed else ""
                count = f"{hidden} routine step{'s' * (hidden != 1)} hidden, " if hidden else ""
                out.append(f"- [{count}{where}{files}]")
            hidden, changed, opened = 0, [], None

        for i in range(steps, end):
            m = STEP_RE.fullmatch(lines[i])
            number = first + i
            if not m or m.group("keep"):
                flush(number - 1)
                out.append(lines[i])
                continue
            command = COMMAND_RE.match(lines[i][2:]).group("text") if m.group("cmd") else None
            if command is not None and not routine_command(command):
                flush(number - 1)
                line, cut = shorten(lines[i], cwd)
                out.append(f"{line} [full: line {number}]" if cut else line)
                continue
            opened = number if opened is None else opened
            path = m.group("edit") or m.group("patch")
            if path:
                changed.append(relative(path, cwd))
            else:
                hidden += 1
        flush(first + end - 1)
    return out


def relative(path, cwd):
    a, b = path.replace("\\", "/"), (cwd or "").replace("\\", "/").rstrip("/")
    return a[len(b) + 1 :] if b and a.lower().startswith(b.lower() + "/") else a


def find_session(cfg, term):
    """The one indexed session a citation or id prefix names."""
    index = work_paths(cfg)["sessions_index"]
    if not index.exists():
        raise ValueError("no session index; run extract first")
    source, _, prefix = term.rpartition(":")
    rows = [r for r in read_jsonl(index) if (not source or r["source"] == source)]
    hits = [r for r in rows if r["id"].startswith(prefix)]
    hits = [r for r in hits if prefix in (r["short_id"], r["id"])] or hits
    if len(hits) != 1:
        raise ValueError(f"{term}: {'no indexed session' if not hits else f'{len(hits)} sessions match'}")
    if hits[0].get("stale"):
        raise ValueError(f"{term}: stale evidence; run extract again")
    if not hits[0].get("condensed_path"):
        raise ValueError(f"{term}: the session has no text")
    return hits[0]


def new_part(lines, body_start, keep):
    """(line index where the unreviewed part starts, context line indexes before it). The part starts at a section
    heading. Context is the last user message and the last final answer before it."""
    offset, i = 0, body_start
    while i < len(lines) and offset < keep:
        offset += len(lines[i].encode("utf-8")) + 1
        i += 1
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i >= len(lines):
        return None, []
    while i > body_start and not lines[i].startswith("### "):
        i -= 1  # new steps under an old heading: show that section again
    context = []
    for label in ("USER", "AGENT (final)"):
        for j in range(i - 1, body_start - 1, -1):
            if lines[j].startswith("### ") and lines[j].split(" ", 3)[-1].startswith(label):
                context.append(j)
                break
    return i, sorted(context)


def split_parts(lines, limit=PART_CHARS):
    """Parts of at most `limit` characters, split at section headings; a longer section splits between lines."""
    parts, size, heading = [[]], 0, 0
    for line in lines:
        if line.startswith("### "):
            heading = len(parts[-1])
        if parts[-1] and size + len(line) + 1 > limit:
            carried = parts[-1][heading:] if heading else []  # move the unfinished section to the next part
            if heading:
                parts[-1] = parts[-1][:heading]
            parts.append(carried)
            size, heading = sum(len(x) + 1 for x in carried), 0
        parts[-1].append(line)
        size += len(line) + 1
    return parts


def cmd_read(cfg, args):
    """Print one session: the shorter view, the full text, a line range or only what a review has not covered."""
    rec = find_session(cfg, args.session)
    sources = Sources(cfg)
    if sources.blind:
        raise ValueError("the session index is damaged, so the exclusion rules cannot be applied; run refresh")
    if (rec["source"], rec["id"]) in sources.newly_excluded:
        raise ValueError(f"{args.session} is excluded by the configuration; run refresh to remove it from the index")
    with open(condensed_file(rec, cfg["home"]), encoding="utf-8", newline="") as fh:
        text = fh.read()
    lines = text.split("\n")
    if args.lines:
        m = re.fullmatch(r"([1-9]\d*)(?:-([1-9]\d*))?", args.lines)
        if not m or int(m.group(2) or m.group(1)) < int(m.group(1)):
            raise ValueError("--lines needs N or FIRST-LAST")
        first, last = int(m.group(1)), int(m.group(2) or m.group(1))
        print("\n".join(lines[first - 1 : last]))
        return 0
    body_start = lines.index("") + 1 if "" in lines else 0
    header, start, context = lines[:body_start], body_start, []
    if args.new:
        row = load_ledger(cfg["project"]["review_ledger"]).get(session_key(rec))
        mark = load_read_marks(work_paths(cfg)["work"]).get((session_key(rec), row.get("sha"))) if row else None
        keep = reviewed_body_length(condensed_body(rec, cfg["home"]), mark)
        if keep is None:
            reason = "it was never reviewed" if row is None else "its reviewed part changed or was not recorded"
            print(f"showing all of {args.session}: {reason}", file=sys.stderr)
        else:
            found, context = new_part(lines, body_start, keep)
            if found is None:
                print(f"{args.session}: nothing new since the review of {row.get('reviewed')}")
                return 0
            start = found
            header = [*header, f"[reviewed {row.get('reviewed')}; lines {body_start + 1}-{start} are not repeated]", ""]

    def view(a, b):
        part = lines[a:b]
        return part if args.full else compact(part, a + 1, rec.get("cwd"))

    if args.parts:
        first = min([start, *context]) if args.new else 0
        number, path = first + 1, condensed_file(rec, cfg["home"])
        for part in split_parts(lines[first:], READ_PART_CHARS):
            print(f"{path} offset {number} limit {len(part)}")
            number += len(part)
        return 0

    out = list(header)
    for j in context:
        end = next((k for k in range(j + 1, start) if lines[k].startswith("### ")), start)
        out += [f"[context, already reviewed, line {j + 1}]", *view(j, end)]
    if context:
        out += ["[new since the review]"]
    out += view(start, len(lines))
    parts = split_parts(out)
    if args.part is not None:
        if not 1 <= args.part <= len(parts):
            raise ValueError(f"--part must be 1 to {len(parts)}")
        print(f"[{args.session}, part {args.part} of {len(parts)}]")
        out = parts[args.part - 1]
    elif len(parts) > 1:
        size = sum(len(line) + 1 for line in out)
        print(f"[{size} characters; if your tool cuts long output, use --part 1 to --part {len(parts)}]")
    print("\n".join(out).rstrip("\n"))
    return 0

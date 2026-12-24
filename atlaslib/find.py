"""find: case-insensitive search over knowledge/, paths.jsonl and condensed sessions (docs/cli.md, find; D26).

Knowledge files are matched per section (a heading through the next heading), so the words may sit on
different lines of one entry; the heading path counts as part of the section. Sessions are matched per
message and summarised per file. Results are ranked; --limit counts sections / paths / session files.

The default match rule is all words as substrings of one section or message, with one line shown per session.
Logged findings (D59) are the exception: any word can match, rare words count more, and the rest are named (D60).
`--per-session N` shows up to N matching messages per session. `--ranked` (experimental, D30) drops the
all-words rule for knowledge and sessions: sections and messages are scored with BM25 over word tokens, and any
section or message sharing a non-stopword token with the query can match. Paths keep the all-words rule. Because
partial matches are accepted, ranked output names query words that occur nowhere in the atlas and labels each hit
with the words it lacks (D32).
"""

import math
import os
import re
import sys
from collections import Counter
from pathlib import Path

from atlaslib.claims import citation_date, claim_folders, dated_paths, stored_checks
from atlaslib.core import read_jsonl, work_paths
from atlaslib.provenance import Sources

FIND_WIDTH = 200  # max chars of one matched line shown
LINES_PER_SECTION = 3  # best matching lines shown under a knowledge section
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
FENCE_RE = re.compile(r"^\s*(```|~~~)")


def snippet(line, words):
    """Stripped line cut to FIND_WIDTH chars, windowed so the first match stays in view."""
    text = line.strip()
    if len(text) <= FIND_WIDTH:
        return text
    low = text.lower()
    found = [i for i in (low.find(w) for w in words) if i >= 0]
    pos = min(found) if found else 0
    start = max(0, min(pos - 60, len(text) - FIND_WIDTH))
    body = text[start : start + FIND_WIDTH]
    if start > 0:
        body = "…" + body[1:]
    if start + FIND_WIDTH < len(text):
        body = body[:-1] + "…"
    return body


def md_sections(lines):
    """Markdown sections as (start line, heading path list, [(line no, text)]); `#` inside code fences is text."""
    sections, stack, fence = [], [], None
    cur = (1, [], [])
    for n, line in enumerate(lines, 1):
        if FENCE_RE.match(line):
            mark = FENCE_RE.match(line).group(1)
            fence = None if fence == mark else (fence or mark)
        m = None if fence or FENCE_RE.match(line) else HEADING_RE.match(line)
        if m:
            sections.append(cur)
            level = len(m.group(1))
            stack = [h for h in stack if h[0] < level] + [(level, m.group(2))]
            cur = (n, [t for _, t in stack], [])
        cur[2].append((n, line.rstrip("\n")))
    sections.append(cur)
    return [s for s in sections if s[2]]


def score_lines(body, words):
    """(lines containing every word, [(n words on line, line no, text)] for lines with any word)."""
    full, partial = 0, []
    for n, text in body:
        low = text.lower()
        k = sum(w in low for w in words)
        if k:
            partial.append((k, n, text))
            full += k == len(words)
    return full, partial


def find_knowledge(kdir, words, home):
    """Ranked knowledge sections: (rank key, file label, start line, heading path, best lines)."""
    hits = []
    for md in sorted(kdir.glob("*.md"), key=lambda p: p.name):
        with open(md, encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
        rel = os.path.relpath(md, home)
        for start, path, body in md_sections(lines):
            text = (" ".join(path) + "\n" + "".join(t + "\n" for _, t in body)).lower()
            if not all(w in text for w in words):
                continue
            full, partial = score_lines(body, words)
            best = sorted(partial, key=lambda x: (-x[0], x[1]))[:LINES_PER_SECTION]
            hits.append(
                (
                    (-full, -sum(k for k, _, _ in partial), rel, start),
                    rel,
                    start,
                    path,
                    sorted(best, key=lambda x: x[1]),
                )
            )
    hits.sort(key=lambda h: h[0])
    return hits


def findings_dir(cfg):
    """Per-session findings files, beside the knowledge folder (D59)."""
    return Path(cfg["project"]["knowledge_dir"]).parent / "findings"


def stem(word):
    """The word without a common English ending, so `deliverables` finds `deliverable`; matching is by substring."""
    for end in ("ing", "ied", "ies", "ed", "es", "s"):
        if word.endswith(end) and len(word) - len(end) >= 4:
            return word[: -len(end)]
    return word


TITLE_CREDIT = 0.3  # for a word that only the session title has
SOURCE_LABELS = {"stale": "source stale", "gone": "source no longer indexed"}
HIDDEN = {"excluded", "unknown"}  # states of a cited session whose findings are never shown (D61)


def withheld_findings(folder, sources):
    """(findings held back only because the exclusion rules cannot be applied to them yet, any finding is left out)"""
    count, left_out = 0, False
    for md in folder.glob("*.md") if folder.is_dir() and not sources.sure else []:
        whole = sources.file_state(md.name)
        left_out |= whole in HIDDEN
        lines = md.read_text(encoding="utf-8", errors="replace").splitlines() if whole != "excluded" else []
        for line in lines:
            if line.startswith("- ") and "[" in line:
                states = sources.line_states(line) | {whole}
                left_out |= bool(states & HIDDEN)
                count += "unknown" in states and "excluded" not in states
    return count, left_out


def no_match_words(withheld):
    """(where was searched, what to do) for a search without a match. The filesystem holds the text that an exclusion
    withholds from this search, so the advice then ends with the user (D61)."""
    if withheld:
        return "what this search covers", "Don't guess a path; ask the user."
    return "the atlas", "Don't guess a path; ask the user or search the filesystem."


def find_findings(folder, words, home, sources=None):
    """Logged findings that contain any of the words, best first: (rank key, file label, line, heading, text, words it
    lacks). A finding is one or two sentences, so asking for every word hides most answers (D60). Each word counts by
    how rare it is among the findings; ties go to the newest citation, undated ones last. A word in the session title is
    not lacking. With `sources`, findings of excluded sessions are left out before anything is counted (D61)."""
    words = list(dict.fromkeys(words))
    stems = {w: stem(w) for w in words if w not in STOPWORDS} or {w: w for w in words}
    rows = []
    for md in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        if sources and sources.file_state(md.name) in HIDDEN:
            continue
        title = heading = ""
        for n, line in enumerate(md.read_text(encoding="utf-8", errors="replace").split("\n"), 1):
            if line.startswith("# "):
                title = line.lower()
            elif line.startswith("## "):
                heading = line[3:].strip()
            elif line.startswith("- ") and heading and not (sources and sources.line_states(line) & HIDDEN):
                low = line.lower()
                rows.append((md, n, heading, line, title, {w for w, s in stems.items() if s in low}))
    df = Counter(w for row in rows for w in row[-1])
    idf = {w: math.log1p((len(rows) - df[w] + 0.5) / (df[w] + 0.5)) for w in stems}
    hits = []
    for md, n, heading, line, title, own in rows:
        if own:
            in_title = {w for w, s in stems.items() if w not in own and s in title}
            score = sum(idf[w] for w in stems if w in own) + TITLE_CREDIT * sum(idf[w] for w in stems if w in in_title)
            date = citation_date(line)
            key = (-round(score, 6), not date, [-ord(c) for c in date], md.name, n)
            lacks = [w for w in stems if w not in own | in_title]
            hits.append((key, os.path.relpath(md, home), n, heading, line, lacks))
    hits.sort(key=lambda h: h[0])
    return hits


def find_paths(path, words):
    """paths.jsonl records whose path contains every word: existing first, then most sessions."""
    if not path.is_file():
        return []
    hits = [r for r in read_jsonl(path) if all(w in (r.get("path") or "").lower() for w in words)]
    hits.sort(key=lambda r: (r.get("status") != "exists", -(r.get("n_sessions") or 0), r.get("path") or ""))
    return hits


def source_label(sources, name, line):
    """Say when the session behind a finding cannot be opened as it was."""
    states = {sources.file_state(name), *sources.line_states(line)}
    return "".join(f"  [{text}]" for state, text in SOURCE_LABELS.items() if state in states)


def published_files(sdir, hidden=frozenset()):
    """Only indexed, non-stale sessions, without the `hidden` names. Hand-built pre-index demo folders still work."""
    index = sdir.parent / "sessions.jsonl"
    if not index.exists():
        return sorted(sdir.glob("*.md"))
    names = {
        Path(r["condensed_path"]).name for r in read_jsonl(index) if r.get("condensed_path") and not r.get("stale")
    }
    return sorted(sdir / name for name in names - set(hidden) if (sdir / name).is_file())


def lead_label(md, line):
    """Keep the trust label even when the match is in the body of an unverified lead."""
    heading = ""
    with md.open(encoding="utf-8", errors="replace") as fh:
        for n, text in enumerate(fh, 1):
            if n > line:
                break
            if text.startswith("### "):
                heading = text
    return "[UNVERIFIED LEAD] " if "UNVERIFIED LEAD" in heading else ""


def find_sessions(sdir, words, home, hidden=frozenset()):
    """Condensed sessions with a message (### section) containing every word, most matching messages first.
    Each hit: (rank key, file label, title, n matching messages, (line no, text) of the best line)."""
    hits = []
    for md in published_files(sdir, hidden):
        with open(md, encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
        title = lines[0].strip()[2:] if lines and lines[0].startswith("# ") else md.stem
        n_msgs, n_full, best = 0, 0, None
        msg = []
        for n, line in enumerate(lines + ["### end\n"], 1):
            if line.startswith("### "):
                text = "".join(t for _, t in msg).lower()
                full, partial = score_lines(msg, words) if msg and all(w in text for w in words) else (0, [])
                # Lines are joined without a separator, so a word can match only across a line break. Such a
                # message has no matching line and is skipped; it used to crash on max() of an empty list.
                if partial:
                    n_msgs += 1
                    n_full += full
                    top = max(partial, key=lambda x: (x[0], -x[1]))
                    if best is None or top[0] > best[0]:
                        best = top
                msg = []
            msg.append((n, line.rstrip("\n")))
        if n_msgs:
            rel = os.path.relpath(md, home)
            hits.append(((-n_full, -n_msgs, rel), rel, title, n_msgs, (best[1], best[2])))
    hits.sort(key=lambda h: h[0])
    return hits


# ---------------------------------------------------------------------------------------------------------------
# Experimental modes (D30): several messages per session, and BM25-ranked matching. The legacy functions above are
# left unchanged so the default output stays byte-identical.
# ---------------------------------------------------------------------------------------------------------------

TOKEN_RE = re.compile(r"[^\W_]+")
# Function words only; the ranker's IDF already discounts frequent content words.
STOPWORDS = frozenset(
    "a an and are as at be been but by did do does for from had has have how i if in is it its me "
    "my of on or our so than that the their them there these they this to up was were what when "
    "where which who why will with would you your".split()
)
BM25_K1, BM25_B = 1.2, 0.75


def tokens(text):
    """Lowercased word tokens; `_` separates tokens so `rec_export_0920` matches `export` and `0920`."""
    return TOKEN_RE.findall(text.lower())


def query_tokens(words):
    """Distinct non-stopword tokens of the query, in order; all tokens if every one is a stopword."""
    found = list(dict.fromkeys(t for w in words for t in tokens(w)))
    return [t for t in found if t not in STOPWORDS] or found


class BM25:
    """Okapi BM25 over a fixed list of token lists (k1=1.2, b=0.75, non-negative IDF)."""

    def __init__(self, docs):
        self.counts = [Counter(doc) for doc in docs]
        self.df = Counter(t for c in self.counts for t in c)
        self.n = len(self.counts)
        self.avg = (sum(c.total() for c in self.counts) / self.n) if self.n else 0.0

    def idf(self, term):
        df = self.df.get(term, 0)
        return math.log1p((self.n - df + 0.5) / (df + 0.5))

    def score(self, i, terms):
        count = self.counts[i]
        norm = BM25_K1 * (1 - BM25_B + BM25_B * count.total() / (self.avg or 1))
        return sum(self.idf(t) * count[t] * (BM25_K1 + 1) / (count[t] + norm) for t in terms if count[t])


def session_messages(sdir, home, header=False, hidden=frozenset()):
    """(file label, title, [(start line, [(line no, text)])]) per condensed session. By default the header block
    before the first `### ` heading is not a message: it holds metadata and a title that repeats the first user
    message, and would take one of the per-session slots. `header=True` keeps it, as find_sessions does."""
    for md in published_files(sdir, hidden):
        with open(md, encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
        title = lines[0].strip()[2:] if lines and lines[0].startswith("# ") else md.stem
        msgs, msg = [], []
        for n, line in enumerate(lines + ["### end\n"], 1):
            if line.startswith("### "):
                if msg and (header or msg[0][1].startswith("### ")):
                    msgs.append((msg[0][0], msg))
                msg = []
            msg.append((n, line.rstrip("\n")))
        yield os.path.relpath(md, home), title, msgs


def best_line(body, terms, substring):
    """(line no, text) of the line matching most query terms (first on ties), else the message's first line."""
    best, top = None, 0
    for n, text in body:
        low = text.lower()
        k = sum(w in low for w in terms) if substring else len(set(tokens(text)) & set(terms))
        if k > top:
            best, top = (n, text), k
    return best or body[0]


def record_coverage(stats, docs, terms):
    """Note which query terms the searched group contains at all (`stats["vocabulary"]`), so a ranked search can say
    that a word occurs nowhere instead of silently ranking partial matches (D32)."""
    if stats is not None:
        present = set(terms) & {t for doc in docs for t in doc}
        stats["vocabulary"] = stats.get("vocabulary", set()) | present


def search_sessions(sdir, words, home, ranked=False, per_session=1, header=False, stats=None, hidden=frozenset()):
    """Sessions with up to `per_session` matching messages each, best first.

    Each hit: (rank key, file label, title, n matching messages, [(score, line no, text)] best messages first).
    Unranked: a message matches when it contains every word as a substring and sessions rank as in find_sessions;
    messages rank by the most words on one line, then position. Ranked: BM25 over every message of every session
    (the corpus for IDF), any message with a positive score matches, and sessions rank by their best message.
    `header=True` treats the header block as a message, which reproduces find_sessions exactly when unranked.
    Ranked only: a `stats` dict receives the query terms present anywhere in the sessions (`vocabulary`) and, per
    shown message as (file label, line no), the query terms that message contains (`terms`)."""
    per_session = max(1, per_session)
    sessions = list(session_messages(sdir, home, header, hidden))
    hits = []
    if ranked:
        terms = query_tokens(words)
        flat = [(s, m) for s, (_, _, msgs) in enumerate(sessions) for m in range(len(msgs))]
        docs = [tokens("\n".join(t for _, t in sessions[s][2][m][1])) for s, m in flat]
        record_coverage(stats, docs, terms)
        index = BM25(docs)
        scored = {}
        for i, (s, m) in enumerate(flat):
            score = index.score(i, terms)
            if score > 0:
                scored.setdefault(s, []).append((score, m, i))
                if stats is not None and set(terms) <= set(docs[i]):
                    stats["complete"] = True
        for s, found in scored.items():
            rel, title, msgs = sessions[s]
            found.sort(key=lambda x: (-x[0], x[1]))
            shown = [(score, *best_line(msgs[m][1], terms, False)) for score, m, _ in found[:per_session]]
            if stats is not None:
                for (_, n, _), (_, _, i) in zip(shown, found, strict=False):
                    stats.setdefault("terms", {})[(rel, n)] = set(terms) & set(docs[i])
            hits.append(((-found[0][0], rel), rel, title, len(found), shown))
    else:
        for rel, title, msgs in sessions:
            found, n_full = [], 0
            for m, (_, body) in enumerate(msgs):
                text = "".join(t for _, t in body).lower()
                if all(w in text for w in words):
                    full, partial = score_lines(body, words)
                    if not partial:  # matched only across a line break, as in find_sessions
                        continue
                    n_full += full
                    top = max(partial, key=lambda x: (x[0], -x[1]))
                    found.append((top[0], m, top[1], top[2]))
            if found:
                found.sort(key=lambda x: (-x[0], x[1]))
                shown = [(k, n, text) for k, _, n, text in found[:per_session]]
                hits.append(((-n_full, -len(found), rel), rel, title, len(found), shown))
    hits.sort(key=lambda h: h[0])
    return hits


def rank_knowledge(kdir, words, home, stats=None):
    """Knowledge sections ranked by BM25 over heading path plus body; any positive score matches.
    Same hit shape as find_knowledge: (rank key, file label, start line, heading path, best lines).
    A `stats` dict receives the query terms present anywhere in knowledge (`vocabulary`) and, per hit as
    (file label, start line), the query terms that section contains (`terms`)."""
    terms = query_tokens(words)
    sections = []
    for md in sorted(kdir.glob("*.md"), key=lambda p: p.name):
        with open(md, encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
        rel = os.path.relpath(md, home)
        sections.extend((rel, start, path, body) for start, path, body in md_sections(lines))
    docs = [tokens(" ".join(path) + "\n" + "\n".join(t for _, t in body)) for _, _, path, body in sections]
    record_coverage(stats, docs, terms)
    index = BM25(docs)
    hits = []
    for i, (rel, start, path, body) in enumerate(sections):
        score = index.score(i, terms)
        if score > 0:
            partial = [(k, n, t) for n, t in body if (k := len(set(tokens(t)) & set(terms)))]
            best = sorted(partial, key=lambda x: (-x[0], x[1]))[:LINES_PER_SECTION]
            if stats is not None:
                stats.setdefault("terms", {})[(rel, start)] = set(terms) & set(docs[i])
                stats["complete"] = stats.get("complete", False) or set(terms) <= set(docs[i])
            hits.append(((-score, rel, start), rel, start, path, sorted(best, key=lambda x: x[1])))
    hits.sort(key=lambda h: h[0])
    return hits


def more(n, limit):
    if n > limit:
        print(f"  ({n - limit} more; raise --limit)")


def cmd_find(cfg, args):
    """Case-insensitive search: all words must occur in one section, path or message (docs/cli.md, find).
    `--ranked` and `--per-session` select the experimental modes (D30); without them the output is unchanged."""
    words = [w.lower() for t in args.term for w in t.split()]
    if not words:
        print("error: empty search term", file=sys.stderr)
        return 2
    expand = getattr(args, "open", False)
    if expand and getattr(args, "current", False):
        print("error: --open cannot be combined with --current", file=sys.stderr)
        return 2
    if getattr(args, "current", False):
        return cmd_find_current(cfg, args, words)
    ranked = getattr(args, "ranked", False)
    per_session = getattr(args, "per_session", 1)
    if per_session < 1:
        print("error: --per-session must be at least 1", file=sys.stderr)
        return 2
    legacy = not ranked and per_session == 1
    wp = work_paths(cfg)
    kdir = cfg["project"]["knowledge_dir"]
    stats = {} if ranked else None
    know = rank_knowledge(kdir, words, cfg["home"], stats) if ranked else find_knowledge(kdir, words, cfg["home"])
    sources, folder = Sources(cfg), findings_dir(cfg)
    hidden = sources.hidden_files()
    new_atlas = sources.blind and not (wp["work"].is_dir() and any(wp["work"].iterdir()))
    if new_atlas:
        print("note: this atlas has no session index yet. Sessions and stored paths are not searched; run refresh.")
    elif sources.blind:
        print(
            "note: the session index is missing or damaged, so the exclusion rules cannot be applied. Sessions and "
            "stored paths are not searched; run refresh."
        )
    elif sources.newly_excluded:
        print("note: the exclusion rules changed after the last extract; run refresh. Stored paths are not searched.")
    held, left_out = withheld_findings(folder, sources)
    if held:
        print(
            f"note: {held} findings are not searched until the exclusion rules can be checked; run refresh and see its "
            "warnings."
        )
    # Never derived from a match in withheld text: the wording would give the match away.
    withheld = left_out or bool(sources.excluded) or (sources.blind and not new_atlas)
    where, advice = no_match_words(withheld)
    # A successful paths rebuild clears this marker. Do not surface old paths during recovery, or paths that may come
    # from a session excluded since.
    current = not ((wp["work"] / ".paths-dirty").exists() or sources.newly_excluded or sources.blind)
    paths_file = wp["paths"] if current else None
    paths = find_paths(paths_file, words) if paths_file else []
    if sources.blind:
        sess = []
    elif legacy:
        sess = find_sessions(wp["sessions_dir"], words, cfg["home"], hidden)
    else:
        sess = search_sessions(
            wp["sessions_dir"], words, cfg["home"], ranked=ranked, per_session=per_session, stats=stats, hidden=hidden
        )
    logged = find_findings(folder, words, cfg["home"], sources)
    complete = sum(not lacks for *_, lacks in logged)
    if not (know or paths or sess or complete):
        print(f"No match for {'all of ' if logged else ''}'{' '.join(args.term)}' in {where}. {advice}")
        if not logged:
            return 0
    shown_words = query_tokens(words) if ranked else words
    lacks = coverage_report(stats, query_tokens(words), paths_file, bool(paths), withheld) if ranked else no_label
    if know:
        order = "BM25, best first" if ranked else "best first"
        print(f"== knowledge: {len(know)} matching sections ({order})")
        for _, rel, start, path, best in know[: args.limit]:
            shown = path[1:] if len(path) > 1 else path  # the file's title heading is implied by the file name
            print(f"  {rel}:{start}  {' > '.join(shown) or '(top of file)'}{lacks((rel, start))}")
            if expand:
                expand = False
                with (cfg["home"] / rel).open(encoding="utf-8", errors="replace") as fh:
                    body = next(body for line, _, body in md_sections(fh) if line == start)
                section = "\n".join(text for _, text in body)
                print(section[:2000])
                if len(section) > 2000:
                    print("[truncated; open the cited section before deciding]")
                continue
            for _, n, text in best:
                print(f"      :{n}  {snippet(text, shown_words)}")
        more(len(know), args.limit)
    if logged:
        # The whole finding is printed: a cut one means opening the file for the rest.
        print(
            f"== findings: {complete} with every word, {len(logged) - complete} with some (from past sessions, best "
            "first; check files before relying on them)"
        )
        known = stored_checks(cfg)
        for _, rel, n, heading, text, missing in logged[: args.limit]:
            label = f"  [lacks: {', '.join(missing)}]" if missing else ""
            shown = dated_paths(text[2:].strip(), known, claim_folders(cfg, text, sources.rows))
            print(f"  {rel}:{n}  [{heading}]  {shown}{source_label(sources, Path(rel).name, text)}{label}")
        more(len(logged), args.limit)
    if paths:
        print(f"== paths.jsonl: {len(paths)} matching paths (existing at the last check first, then most sessions)")
        for r in paths[: args.limit]:
            checked = r.get("checked_at") or "never"  # the status is what that check found, not what is there now
            print(f"  {r.get('path')}  status={r.get('status')} checked={checked} n_sessions={r.get('n_sessions')}")
        more(len(paths), args.limit)
    if sess:
        order = "BM25, best message first" if ranked else "most matches first"
        print(f"== sessions: {len(sess)} matching transcripts (leads, not verified; {order})")
        for hit in sess[: args.limit]:
            _, rel, title, n_msgs, lines = hit
            print(f"  {title}  [{n_msgs} msg]")
            for _, n, text in [(None, *lines)] if legacy else lines:
                label = lead_label(cfg["home"] / rel, n)
                print(f"      {rel}:{n}  {label}{snippet(text, shown_words)}{lacks((rel, n))}")
        more(len(sess), args.limit)
    return 0


def no_label(key):
    return ""


def path_vocabulary(path, terms):
    """Query terms that occur as a token of any path in paths.jsonl."""
    if path is None or not path.is_file():
        return set()
    return set(terms) & {t for r in read_jsonl(path) for t in tokens(r.get("path") or "")}


def coverage_report(stats, terms, paths_file, full_path_hit, withheld=False):
    """Ranked mode: say which query words occur nowhere in the atlas and whether any single result holds them all,
    and return a function that labels each printed hit with the words it lacks (D32).

    Ranked matching accepts a section or message that shares any word with the query, so a search for something the
    atlas never recorded still returns hits that only share its common words. Without this report those partial
    matches look like an answer; with it, the legacy "No match … don't guess a path" signal survives ranking."""
    found = stats.get("terms", {})
    vocabulary = stats.get("vocabulary", set()) | path_vocabulary(paths_file, terms)
    absent = [t for t in terms if t not in vocabulary]
    complete = full_path_hit or stats.get("complete", False)
    if absent:
        where, advice = no_match_words(withheld)
        print(
            f"Not in {where}: {', '.join(absent)} (no knowledge section, path or session message contains "
            f"{'it' if len(absent) == 1 else 'them'}). The results below match only the other words, so they are "
            f"probably not what you asked for. {advice}"
        )
    elif not complete:
        print(
            f"No single section, path or message contains all of: {', '.join(terms)}. "
            "Each result below lists the words it lacks."
        )

    def lacks(key):
        missing = [t for t in terms if t not in found.get(key, set(terms))]
        return f"  [lacks: {', '.join(missing)}]" if missing else ""

    return lacks


# ---------------------------------------------------------------------------------------------------------------
# Current-decision lookup (D34): `find --current`. Separate from the legacy and ranked paths above, which are
# unchanged. Only explicitly labelled lines can be current; ordinary prose never is.
# ---------------------------------------------------------------------------------------------------------------

STATUS_LABELS = ("current", "superseded", "rejected", "proposed", "uncertain")
_LABEL_ALT = "|".join(STATUS_LABELS)
# A label sits at the start of a line after optional indentation and at most one list marker, as `Label:`,
# `**Label:**`, `**Label**:` or the `__` variants. Anything else, including "current" inside prose, is not a label.
STATUS_RE = re.compile(
    r"^\s*(?:[-*+]\s+|\d{1,3}[.)]\s+)?"
    r"(?:(\*\*|__)(" + _LABEL_ALT + r")(?::\1|\1:)|(" + _LABEL_ALT + r"):)"
    r"(?=\s|$)\s*(.*)$",
    re.I,
)
LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d{1,3}[.)])\s")
CITATION_RE = re.compile(r"\[(?:file|codex|claude|copilot|antigravity):[^\]\s]+[^\]]*\]")


def classify_status(line):
    """(label, payload) for a status-labelled line (docs/knowledge-format.md, Status labels), else None."""
    m = STATUS_RE.match(line)
    if not m:
        return None
    return (m.group(2) or m.group(3)).lower(), m.group(4).strip()


def labelled_lines(body):
    """Status of each non-heading line outside code fences in one md_sections body.

    Returns [(line no, label or None, payload or text)] in order. An indented, non-list line right after a
    labelled line continues that entry (a wrapped bullet) and is appended to its payload, not listed itself; a
    label never carries over to the next list item."""
    out, fence = [], None
    for n, text in body:
        m = FENCE_RE.match(text)
        if m:
            mark = m.group(1)
            fence = None if fence == mark else (fence or mark)
            continue
        if fence or HEADING_RE.match(text) or not text.strip():
            continue
        status = classify_status(text)
        if status:
            out.append((n, status[0], status[1]))
        elif out and out[-1][1] and text[:1] in " \t" and not LIST_ITEM_RE.match(text):
            n0, label, payload = out[-1]
            out[-1] = (n0, label, payload + " " + text.strip())
        else:
            out.append((n, None, text.strip()))
    return out


def find_current(kdir, words, home):
    """Sections of top-level knowledge/*.md with a declared current entry for the query (D34).

    exact: one `Current` line whose heading path plus payload contains every word; status labels are not scored
        and no other line can supply a missing word.
    conflicts: sections with two or more `Current` lines, one of which matches.
    partial: sections that contain every word only when superseded, rejected, proposed, uncertain or unmarked lines
        are included; each carries its current entries as context and the words a single current entry lacks.
    Each hit: {rel, start, path, current: [(line, payload, cited)]}; exact adds line, payload, cited; partial adds
    matched: [(line, label)] and lacks: [words]. Groups are sorted by file and line."""
    exact, conflicts, partial = [], [], []
    for md in sorted(Path(kdir).glob("*.md"), key=lambda p: p.name):
        with open(md, encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
        rel = os.path.relpath(md, home)
        for start, path, body in md_sections(lines):
            heading_text = " ".join(path).lower()
            entries = labelled_lines(body)
            current = [(n, p, bool(CITATION_RE.search(p))) for n, label, p in entries if label == "current"]
            matching = [c for c in current if all(w in heading_text + "\n" + c[1].lower() for w in words)]
            hit = {"rel": rel, "start": start, "path": path, "current": current}
            if len(current) > 1 and matching:
                conflicts.append(hit)
                continue
            if matching:
                n, payload, cited = matching[0]
                exact.append({**hit, "line": n, "payload": payload, "cited": cited})
                continue
            everything = heading_text + "\n" + "\n".join(p.lower() for _, _, p in entries)
            if all(w in everything for w in words):
                matched = [(n, label or "unmarked") for n, label, p in entries if any(w in p.lower() for w in words)]
                own = current[0][1].lower() if len(current) == 1 else ""
                lacks = [w for w in words if w not in heading_text + "\n" + own]
                partial.append({**hit, "matched": matched, "lacks": lacks})
    return {"exact": exact, "conflicts": conflicts, "partial": partial}


def _cite_label(cited):
    return "citation present, not checked" if cited else "unverified: no citation"


def _section_name(hit):
    shown = hit["path"][1:] if len(hit["path"]) > 1 else hit["path"]
    return " > ".join(shown) or "(top of file)"


def cmd_find_current(cfg, args, words):
    """`find --current` output: exact answers, conflicts, then partial matches, each sorted by file and line."""
    if getattr(args, "ranked", False) or getattr(args, "per_session", 1) != 1:
        print("error: --current cannot be combined with --ranked or --per-session", file=sys.stderr)
        return 2
    if args.limit < 1:
        print("error: --limit must be at least 1", file=sys.stderr)
        return 2
    res = find_current(cfg["project"]["knowledge_dir"], words, cfg["home"])
    exact, conflicts, partial = res["exact"], res["conflicts"], res["partial"]
    query = " ".join(args.term)
    if exact:
        print(f"== current: {len(exact)} sections with a declared current entry containing every word")
        for h in exact[: args.limit]:
            print(f"  {h['rel']}:{h['line']}  {_section_name(h)}  [current; {_cite_label(h['cited'])}]")
            print(f"      {snippet(h['payload'], words)}")
        more(len(exact), args.limit)
        if len(exact) > 1:
            print(
                f"  note: {len(exact)} sections declare a current entry for this query. If they describe the same "
                "decision, they conflict: open each before applying one."
            )
    if conflicts:
        print(f"== conflict: {len(conflicts)} sections with more than one current entry (resolve before applying)")
        for h in conflicts[: args.limit]:
            print(f"  {h['rel']}:{h['start']}  {_section_name(h)}")
            for n, payload, cited in h["current"]:
                print(f"      {h['rel']}:{n}  [current; {_cite_label(cited)}]  {snippet(payload, words)}")
        more(len(conflicts), args.limit)
    if partial:
        print(
            f"== partial — verify section: {len(partial)} sections contain every word only together with "
            "superseded, rejected, proposed, uncertain or unmarked lines"
        )
        for h in partial[: args.limit]:
            print(f"  {h['rel']}:{h['start']}  {_section_name(h)}")
            print("      matched in: " + ", ".join(f":{n} {label}" for n, label in h["matched"]))
            if len(h["current"]) == 1:
                n, payload, cited = h["current"][0]
                lacks = f"; it does not contain: {', '.join(h['lacks'])}" if h["lacks"] else ""
                print(f"      current entry {h['rel']}:{n}  [{_cite_label(cited)}]{lacks}")
                print(f"          {snippet(payload, words)}")
            elif h["current"]:
                print("      conflict: " + ", ".join(f"{h['rel']}:{n}" for n, _, _ in h["current"]))
            else:
                print("      no declared current entry in this section")
        more(len(partial), args.limit)
    if not exact:
        print(
            f"No declared current entry matches every word of '{query}'. Don't treat a historical line as current; "
            f"open the sections above or search the history with: researchatlas find {query}"
        )
    print("Current entries are declared by the knowledge files; open the section before applying one.")
    return 0

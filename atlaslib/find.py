"""find: case-insensitive search over knowledge/, paths.jsonl and condensed sessions (docs/cli.md, find; D26).

Knowledge files are matched per section (a heading through the next heading), so the words may sit on
different lines of one entry; the heading path counts as part of the section. Sessions are matched per
message and summarised per file. Results are ranked; --limit counts sections / paths / session files.

The default match rule is all words as substrings of one section or message, with one line shown per session.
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

from atlaslib.core import read_jsonl, work_paths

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
    for md in sorted(kdir.glob("*.md")):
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


def find_paths(path, words):
    """paths.jsonl records whose path contains every word: existing first, then most sessions."""
    if not path.is_file():
        return []
    hits = [r for r in read_jsonl(path) if all(w in (r.get("path") or "").lower() for w in words)]
    hits.sort(key=lambda r: (r.get("status") != "exists", -(r.get("n_sessions") or 0), r.get("path") or ""))
    return hits


def find_sessions(sdir, words, home):
    """Condensed sessions with a message (### section) containing every word, most matching messages first.
    Each hit: (rank key, file label, title, n matching messages, (line no, text) of the best line)."""
    hits = []
    for md in sorted(sdir.glob("*.md")):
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


def session_messages(sdir, home, header=False):
    """(file label, title, [(start line, [(line no, text)])]) per condensed session. By default the header block
    before the first `### ` heading is not a message: it holds metadata and a title that repeats the first user
    message, and would take one of the per-session slots. `header=True` keeps it, as find_sessions does."""
    for md in sorted(sdir.glob("*.md")):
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


def search_sessions(sdir, words, home, ranked=False, per_session=1, header=False, stats=None):
    """Sessions with up to `per_session` matching messages each, best first.

    Each hit: (rank key, file label, title, n matching messages, [(score, line no, text)] best messages first).
    Unranked: a message matches when it contains every word as a substring and sessions rank as in find_sessions;
    messages rank by the most words on one line, then position. Ranked: BM25 over every message of every session
    (the corpus for IDF), any message with a positive score matches, and sessions rank by their best message.
    `header=True` treats the header block as a message, which reproduces find_sessions exactly when unranked.
    Ranked only: a `stats` dict receives the query terms present anywhere in the sessions (`vocabulary`) and, per
    shown message as (file label, line no), the query terms that message contains (`terms`)."""
    per_session = max(1, per_session)
    sessions = list(session_messages(sdir, home, header))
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
    for md in sorted(kdir.glob("*.md")):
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
    paths = find_paths(wp["paths"], words)
    if legacy:
        sess = find_sessions(wp["sessions_dir"], words, cfg["home"])
    else:
        sess = search_sessions(
            wp["sessions_dir"], words, cfg["home"], ranked=ranked, per_session=per_session, stats=stats
        )
    if not (know or paths or sess):
        print(
            f"No match for '{' '.join(args.term)}' in the atlas. "
            "Don't guess a path; ask the user or search the filesystem."
        )
        return 0
    shown_words = query_tokens(words) if ranked else words
    lacks = coverage_report(stats, query_tokens(words), wp["paths"], bool(paths)) if ranked else no_label
    if know:
        order = "BM25, best first" if ranked else "best first"
        print(f"== knowledge: {len(know)} matching sections ({order})")
        for _, rel, start, path, best in know[: args.limit]:
            shown = path[1:] if len(path) > 1 else path  # the file's title heading is implied by the file name
            print(f"  {rel}:{start}  {' > '.join(shown) or '(top of file)'}{lacks((rel, start))}")
            for _, n, text in best:
                print(f"      :{n}  {snippet(text, shown_words)}")
        more(len(know), args.limit)
    if paths:
        print(f"== paths.jsonl: {len(paths)} matching paths (existing first, most sessions first)")
        for r in paths[: args.limit]:
            print(f"  {r.get('path')}  status={r.get('status')} n_sessions={r.get('n_sessions')}")
        more(len(paths), args.limit)
    if sess:
        order = "BM25, best message first" if ranked else "most matches first"
        print(f"== sessions: {len(sess)} matching transcripts (leads, not verified; {order})")
        for hit in sess[: args.limit]:
            _, rel, title, n_msgs, lines = hit
            print(f"  {title}  [{n_msgs} msg]")
            for _, n, text in [(None, *lines)] if legacy else lines:
                print(f"      {rel}:{n}  {snippet(text, shown_words)}{lacks((rel, n))}")
        more(len(sess), args.limit)
    return 0


def no_label(key):
    return ""


def path_vocabulary(path, terms):
    """Query terms that occur as a token of any path in paths.jsonl."""
    if not path.is_file():
        return set()
    return set(terms) & {t for r in read_jsonl(path) for t in tokens(r.get("path") or "")}


def coverage_report(stats, terms, paths_file, full_path_hit):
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
        print(
            f"Not in the atlas: {', '.join(absent)} (no knowledge section, path or session message contains "
            f"{'it' if len(absent) == 1 else 'them'}). The results below match only the other words, so they are "
            "probably not what you asked for. Don't guess a path; ask the user or search the filesystem."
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

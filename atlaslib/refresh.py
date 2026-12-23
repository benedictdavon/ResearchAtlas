"""refresh: run extract + paths, then report sessions to review, broken cited paths, and new uncited paths.

refresh only reports. Sessions become "reviewed" through `researchatlas mark-reviewed` (review ledger, D25).
"""

import argparse
import contextlib
import io
import os
import re
import time
from collections import Counter

from atlaslib import path_text
from atlaslib.claims import FINDING_PATHS, MARKED_RE, PATHS_FIELD_RE, claim_folders, reported_checks, resolve
from atlaslib.core import read_jsonl, work_paths, write_jsonl
from atlaslib.extract import cmd_extract
from atlaslib.paths import _paths_now_iso, cmd_paths, verify_paths
from atlaslib.provenance import Sources, kept_text
from atlaslib.review import condensed_file, load_ledger, pending_sessions, save_read_marks, session_key

CITE_SPAN_RE = re.compile(r"`([^`\n]+)`")  # inline code spans in knowledge/*.md
CITE_TEMPLATE_CHARS = "<>{}*"
CITE_TEMPLATE_TOKENS = ("HH:MM:SS", "YYYY", "HHMMSS")
FREQ_CAP = 30
FREQ_SKIP_PARTS = {".agents", ".git", "__pycache__"}  # path components never reported
FREQ_SKIP_NAMES = {"SKILL.md"}

# Atlas feedback (D25): a pending session that consulted the atlas and says something in it is wrong or stale.
ATLAS_USED_RE = re.compile(r"ResearchAtlas/projects/|(?:atlas\.py|researchatlas|-m atlaslib) find", re.I)
ATLAS_WORD_RE = re.compile(r"atlas", re.I)  # also "ResearchAtlas"
ATLAS_CORRECTION_RE = re.compile(
    r"\b(?:differ\w*|stale|outdated|out of date|wrong|incorrect|inaccurate|newer than|mismatch\w*|"
    r"contradict\w*|not (?:in|listed in|covered by|mentioned in) (?:the )?(?:research)?atlas|"
    r"missing from (?:the )?(?:research)?atlas|atlas correction|should be updated)\b",
    re.I,
)
FEEDBACK_CAP = 5  # lines shown per session


def run_quiet(fn, cfg, args):
    """Run an existing subcommand with its stdout captured. Returns (rc, captured text)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = fn(cfg, args)
    return rc, buf.getvalue()


CITE_PATH_END_RE = re.compile(r"(?:[^ ]|(?<=\d-\d\d) \d\d[:_]\d\d[:_]\d\d)+")


def expand_cited(span, abbrev):
    """Absolute path for one backtick span from knowledge/*.md, or None (docs/cli.md, refresh part 2)."""
    s = span.split(" (", 1)[0].strip()
    if len(s) > 2 and s[0] == s[-1] == '"':
        s = s[1:-1]  # a quoted span is one path, spaces included (D37)
    elif s.startswith('"'):
        return None
    else:
        # A path ends at the first space unless the space starts a recording time (same rule as harvesting, D17),
        # so command spans like "/opt/conda/bin/python atlas.py refresh" yield just the executable.
        m = CITE_PATH_END_RE.match(s)
        s = m.group(0) if m else s
    if not s or any(c in s for c in CITE_TEMPLATE_CHARS) or any(t in s for t in CITE_TEMPLATE_TOKENS):
        return None
    kind = path_text.flavor(s)
    if kind is None:
        key, sep, rest = s.partition("/")
        if not sep or key not in abbrev:
            return None
        s = abbrev[key] + "/" + rest
        kind = path_text.flavor(s)
    if kind in (path_text.WINDOWS, path_text.UNC):
        return path_text.normalize(s)  # display form, C:/dir/file
    return s.rstrip("/") or None


def cited_paths(cfg):
    """(path, knowledge file name, line number) for every cited path in knowledge/*.md.

    Spans followed by a ✗ mark (documented as missing) are skipped.
    """
    abbrev = cfg["knowledge"]["abbreviations"]
    out = []
    for md in sorted(cfg["project"]["knowledge_dir"].glob("*.md"), key=lambda p: p.name):
        with open(md, encoding="utf-8", errors="replace") as fh:
            for n, line in enumerate(fh, 1):
                for m in CITE_SPAN_RE.finditer(line):
                    if line[m.end() :].lstrip().startswith("✗"):
                        continue  # cited as known-missing; only paths that change status are reported
                    p = expand_cited(m.group(1), abbrev)
                    if p:
                        out.append((p, md.name, n))
    return out


def excluded_mentions(cfg, sources):
    """`file` or `file:line` in findings/ and knowledge/, with handovers and facts, that come from, or cite, an excluded
    session (D61). Text that names no session cannot be found this way."""
    out = []
    for path, by_session in kept_text(cfg["project"]["knowledge_dir"]):
        name = os.path.relpath(path, cfg["home"])
        if by_session and sources.file_state(path.name) == "excluded":
            out.append(name)
            continue
        lines = path.read_text(encoding="utf-8", errors="replace").split("\n")
        out += [f"{name}:{n}" for n, line in enumerate(lines, 1) if "excluded" in sources.line_states(line)]
    return out


def finding_paths(cfg, sources):
    """[((it is relative, *paths it may mean), it was seen when logged, `file:line`)] for each path in a finding's
    `paths:` field, without the findings of excluded sessions."""
    folder, out = cfg["project"]["knowledge_dir"].parent / "findings", []
    for md in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        if sources.file_state(md.name) in ("excluded", "unknown"):
            continue
        for n, line in enumerate(md.read_text(encoding="utf-8", errors="replace").split("\n"), 1):
            field = PATHS_FIELD_RE.search(line) if line.startswith("- ") else None
            if not field or sources.line_states(line) & {"excluded", "unknown"}:
                continue
            for path, mark, _ in MARKED_RE.findall(field.group(0)):
                path = path.strip()
                full, relative = [path], path_text.flavor(path) is None
                if relative:
                    folders = dict.fromkeys(f.rstrip("/") for f in claim_folders(cfg, line, sources.rows))
                    full = [f"{f}/{path}" for f in folders]
                if full:
                    out.append(((relative, *full), mark.startswith("✓"), f"{md.name}:{n}"))
    return out


def check_findings(cfg, sources, rows, before):
    """Check every path of the findings, reusing what this refresh has just verified (`rows`), and store the results.
    `before`: what the last refresh knew. Prints counts, and the paths that were there and no longer are."""
    wanted = finding_paths(cfg, sources)
    fresh = {path_text.key(r["path"]): r for r in rows}
    rest = sorted({p for (_, *full), _, _ in wanted for p in full if path_text.key(p) not in fresh})
    checked = verify_paths(rest, cfg["paths"]["verify_timeout_s"])
    now = {**{path_text.key(p): r for p, r in checked.items()}, **fresh}
    stored = []
    for p in dict.fromkeys(p for (_, *full), _, _ in wanted for p in full):
        r = now[path_text.key(p)]
        sighted = r["checked_at"] if r["status"] == "exists" else before.get(path_text.key(p), (None,) * 3)[2]
        stored.append({"path": p, **{k: r.get(k) for k in ("status", "checked_at", "error")}, "last_seen": sighted})
    write_jsonl(work_paths(cfg)["work"] / FINDING_PATHS, stored)
    counts, lost = Counter(), {}
    for (relative, *full), places in _by_meaning(wanted).items():
        # The same rule for then and now. Then: over the places that were looked at, so that a new one changes nothing.
        then = [before[key] for p in full if (key := path_text.key(p)) in before]
        earlier = resolve(c[0] for c in then)
        status = resolve(now[path_text.key(p)]["status"] for p in full)
        seen = any(c[2] for c in then) or any(was for was, _ in places)
        counts["not found (relative)" if relative and status == "missing" and not seen else status] += 1
        if status in ("missing", "unreachable") and seen:
            path = next(p for p in full if now[path_text.key(p)]["status"] == status)
            _, is_new, listed = lost.get(path, (status, False, []))
            lost[path] = (status, is_new or status != earlier, listed + [place for _, place in places])
    new = {p: v for p, v in lost.items() if v[1]}
    print(f"Paths in findings: {sum(counts.values())}; " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    print(f"Findings paths that were there and are no longer OK: {len(lost)}; new since the last refresh: {len(new)}")
    for path, (status, _, places) in sorted(new.items())[:FREQ_CAP]:
        print(f"  {status}  {path}  <- {', '.join(places)}")
    if len(new) > FREQ_CAP:
        print(f"  ({len(new) - FREQ_CAP} more)")


def _by_meaning(wanted):
    out = {}
    for full, was, place in wanted:
        out.setdefault(full, []).append((was, place))
    return out


def check_cited(cited, timeout_s):
    """Re-verify every cited path. Returns (unique count, status counts, [(path, status, error, locations)])."""
    locs = {}
    for path, fname, n in cited:
        locs.setdefault(path, []).append(f"{fname}:{n}")
    results = verify_paths(sorted(locs), timeout_s)
    bad = [
        (p, results[p]["status"], results[p]["error"], locs[p])
        for p in sorted(locs)
        if results[p]["status"] != "exists"
    ]
    return len(locs), Counter(r["status"] for r in results.values()), bad


def new_frequent_paths(rows, cited, roots, min_sessions, old_paths):
    """Verified paths that were not in paths.jsonl before this refresh (new since the last run), used in
    at least min_sessions sessions, and not covered by a cited path. Returns (count, top FREQ_CAP rows).

    Comparing against the previous path set (not last_seen) keeps one live session from re-surfacing
    every path it ever touched, and still catches new paths inside long-running sessions.

    A cited path covers itself and everything under it, except the abbreviation roots (DP, RIG, EXP),
    which cover only themselves; otherwise one root would hide every path below it.
    """
    # Compared by flavor-aware keys (D37): Windows spellings differing in case or slashes are one path.
    root_keys = {path_text.key(r) for r in roots}
    cited_keys = {k for k in map(path_text.key, cited) if k}
    covering = [k for k in cited_keys if k not in root_keys]
    old_keys = {path_text.key(p) for p in old_paths}
    out = []
    for r in rows:
        p = r["path"]
        k = path_text.key(p)
        if r.get("status") != "exists" or r.get("n_sessions", 0) < min_sessions:
            continue
        if p in old_paths or (k is not None and k in old_keys):
            continue
        if any(part in FREQ_SKIP_PARTS for part in p.split("/")) or os.path.basename(p) in FREQ_SKIP_NAMES:
            continue
        if p in cited or k in cited_keys or any(path_text.key_under(k, c) for c in covering):
            continue
        out.append(r)
    out.sort(key=lambda r: (-r["n_sessions"], -r.get("n_mentions", 0), r["path"]))
    return len(out), out[:FREQ_CAP]


def print_sessions(title, items, home=None):
    """One line per session; `sha=` is what mark-reviewed --report records (docs/refresh-guide.md step 5)."""
    print(f"{title}: {len(items)}")
    for rec, sha, size, row in items:
        start = (rec.get("start") or "—")[:16].replace("T", " ")
        extra = ""
        if row is not None:
            delta = (size or 0) - (row.get("bytes") or 0)
            extra = (
                f"  (reviewed {row.get('reviewed')}, {delta:+,} B)"
                if row.get("bytes") is not None
                else f"  (reviewed {row.get('reviewed')})"
            )
        print(
            f"  {rec['source']}:{rec['short_id']}  {start}  {rec['kind']}  sha={sha or '-'}  "
            f"{rec.get('title') or '(no title)'}{extra}"
        )
        print(f"      {condensed_file(rec, home) or '(no condensed file)'}")


def atlas_feedback(path):
    """[(line no, text)] where a condensed session that consulted the atlas says the atlas is wrong or stale."""
    if not path or not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines()
    if not any(ATLAS_USED_RE.search(line) for line in lines):
        return []
    hits = []
    for n, line in enumerate(lines, 1):
        s = line.strip()
        if s.startswith("- `$") or not ATLAS_WORD_RE.search(s) or not ATLAS_CORRECTION_RE.search(s):
            continue  # tool commands mention the atlas path, not a finding about it
        hits.append((n, s if len(s) <= 220 else s[:219] + "…"))
    return hits


def cmd_refresh(cfg, args):
    """Run extract + paths, then report what needs review (docs/cli.md, refresh). Exit 0 unless an internal error."""
    wp = work_paths(cfg)
    rc, out = run_quiet(cmd_extract, cfg, argparse.Namespace(force=False))
    if rc:
        # No session list on purpose: this output must not be usable as a report for mark-reviewed (D36).
        print(
            "INCOMPLETE refresh: extract failed for at least one transcript (warnings on stderr). The last good "
            "output of each failed session was kept and flagged stale in sessions.jsonl. This is not a review "
            "report; fix the cause and run refresh again before mark-reviewed."
        )
        print(out, end="")
        return 1
    index = list(read_jsonl(wp["sessions_index"]))
    ledger_path = cfg["project"]["review_ledger"]
    unresolved_legacy = []
    new, changed = pending_sessions(index, load_ledger(ledger_path), cfg["home"], unresolved_legacy)
    save_read_marks(wp["work"], [rec for rec, *_ in new + changed], cfg["home"])
    print(
        f"extract: {len(index)} sessions indexed; {len(index) - len(new) - len(changed)} reviewed, "
        f"{len(new)} new, {len(changed)} changed since review "
        f"(ledger {os.path.relpath(ledger_path, cfg['home'])})"
    )

    old_paths = {r["path"] for r in read_jsonl(wp["paths"])} if wp["paths"].exists() else None
    before = reported_checks(cfg)
    t0 = time.monotonic()
    rc, out = run_quiet(cmd_paths, cfg, argparse.Namespace(no_verify=False))
    if rc:
        print(out, end="")
        return 1
    rows = list(read_jsonl(wp["paths"]))
    print(f"paths: {len(rows)} unique paths aggregated and verified ({time.monotonic() - t0:.1f} s)")
    print(f"report time: {_paths_now_iso()}")
    print()

    # Step 3a: sessions to review, then atlas feedback found in them.
    print_sessions("New sessions (not reviewed)", new, cfg["home"])
    print_sessions("Changed since review (condensed text differs)", changed, cfg["home"])
    if unresolved_legacy:
        print(f"Legacy Claude reviews not assigned (no unique digest match): {len(unresolved_legacy)}")
    print()
    feedback = [(rec, atlas_feedback(condensed_file(rec, cfg["home"]))) for rec, *_ in new + changed]
    feedback = [(rec, hits) for rec, hits in feedback if hits]
    print(
        f"Atlas feedback in these sessions (consulted the atlas, then called something in it wrong or stale; "
        f"check first): {len(feedback)}"
    )
    for rec, hits in feedback:
        print(f"  {session_key(rec)}  {os.path.relpath(condensed_file(rec, cfg['home']), cfg['home'])}")
        for n, text in hits[:FEEDBACK_CAP]:
            print(f"      :{n}  {text}")
        if len(hits) > FEEDBACK_CAP:
            print(f"      ({len(hits) - FEEDBACK_CAP} more)")

    # Transcript diagnostics (D35): ambiguous or unattributed T3 handoffs. Shown on every refresh, reviewed or not,
    # because a session whose only content is a diagnostic has no condensed text, so its review digest cannot change.
    diag = [
        r
        for r in index
        if (r.get("diagnostics") or {}).get("t3_ambiguous") or (r.get("diagnostics") or {}).get("t3_unattributed")
    ]
    print()
    print(
        f"Transcript diagnostics (shown on every refresh): {len(diag)}"
        + (
            " — T3 handoff text that could not be attributed; nothing from it entered the condensed files"
            if diag
            else ""
        )
    )
    for rec in diag:
        d = rec["diagnostics"]
        print(
            f"  {session_key(rec)}  T3 handoff: {d['t3_ambiguous']} ambiguous, {d['t3_unattributed']} unverified "
            f"lead(s), {d['t3_inline']} trusted inline, {d['t3_replayed_items']} replayed item(s) not indexed"
        )
        for text in d.get("notes", []):
            print(f"      {text}")

    # Text kept from sessions that are excluded now. Reported, never deleted.
    sources = Sources(cfg)
    kept = excluded_mentions(cfg, sources)
    print()
    print(
        "Kept text of excluded sessions, still readable on disk (find skips the findings; knowledge, handovers "
        f"and facts are still shown; nothing is deleted): {len(kept)}"
    )
    for place in kept:
        print(f"  {place}")

    # Step 3b: cited paths.
    cited = cited_paths(cfg)
    abbrev_roots = {v.rstrip("/") for v in cfg["knowledge"]["abbreviations"].values()}
    print()
    if args.no_verify_cited:
        print("Cited paths in knowledge/*.md and findings: verification skipped (--no-verify-cited)")
    else:
        n_unique, counts, bad = check_cited(cited, cfg["paths"]["verify_timeout_s"])
        print(
            f"Cited paths in knowledge/*.md: {n_unique} unique; "
            + ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
        )
        print(f"Cited paths no longer OK (missing or unreachable): {len(bad)}")
        for p, status, err, where in bad:
            print(f"  {status}  {p}  <- {', '.join(where)}" + (f"  ({err})" if err else ""))
        check_findings(cfg, sources, rows, before)

    # Step 3c: frequent paths not yet cited.
    print()
    if old_paths is None:
        print("New paths not yet in knowledge/: skipped (no previous paths.jsonl)")
    else:
        n_cand, shown = new_frequent_paths(
            rows, {p for p, _, _ in cited}, abbrev_roots, cfg["knowledge"]["new_path_min_sessions"], old_paths
        )
        print(
            f"New paths not yet in knowledge/ (exists, n_sessions >= "
            f"{cfg['knowledge']['new_path_min_sessions']}, not in paths.jsonl before this refresh): "
            f"{n_cand}; showing {len(shown)}"
        )
        for r in shown:
            print(f"  {r['n_sessions']:4d} sess  last {r['last_seen'][:16].replace('T', ' ')}  {r['path']}")

    print()
    print(
        f"Next: update {cfg['project']['knowledge_dir']}/ from this report (docs/prompts/incremental-update.md), "
        "then: researchatlas mark-reviewed --report <this report>"
    )
    return 0

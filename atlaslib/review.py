"""Review ledger: which sessions the knowledge files already cover, and at which condensed content (D25).

One row per reviewed session in `[project].review_ledger` (committed next to knowledge/):
  {"session": "<source>:<full id>", "reviewed": "YYYY-MM-DD", "sha": "<12 hex>"|null, "bytes": int|null, "note": "..."}
`sha`/`bytes` describe the condensed transcript that was reviewed (null: the session had no condensed text).
A session is pending when it has no row, or its condensed text no longer matches the reviewed sha.
"""

import hashlib
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from atlaslib.core import read_jsonl, work_paths, write_jsonl

SHA_LEN = 12
# Session lines printed by refresh (print_sessions); mark-reviewed --report parses them back.
REPORT_LINE_RE = re.compile(r"^  ([a-z]+):(\S+)\s.*\bsha=(\w+|-)")


READ_MARKS = "reviewed_bodies.jsonl"
MARKS_KEPT = 5  # per session


def session_key(rec):
    return f"{rec['source']}:{rec['id']}"


def condensed_file(rec, home=None):
    """Condensed transcript path; index paths are relative to the atlas home."""
    cp = rec.get("condensed_path")
    return os.path.normpath(Path(home or "") / cp) if cp else None


def _condensed_bytes(rec, home):
    path = condensed_file(rec, home)
    if not path or not os.path.isfile(path):
        return None
    with open(path, "rb") as fh:
        return fh.read()


def _digest(data):
    return (hashlib.sha256(data).hexdigest()[:SHA_LEN], len(data)) if data is not None else (None, None)


def condensed_digest(rec, home=None):
    """(sha, bytes) of a session's condensed transcript, or (None, None) when it has none."""
    return _digest(_condensed_bytes(rec, home))


def condensed_body(rec, home=None):
    """Condensed text after its header, or None. The header changes whenever a session grows; the body only gains
    text at the end."""
    data = _condensed_bytes(rec, home)
    head, sep, body = (data or b"").partition(b"\n\n")
    return body if sep else None


def load_read_marks(work):
    """{(session key, condensed sha): how far the body reached at that sha}."""
    path = work / READ_MARKS
    return {(r["session"], r.get("sha")): r for r in read_jsonl(path) if r.get("session")} if path.exists() else {}


def save_read_marks(work, records, home):
    """Remember how far these sessions reach now (D58). `refresh` records what its report lists, so a session that
    grows before `mark-reviewed` keeps its place. Generated data beside the index: losing it only means reading in
    full, so the ledger, which people commit, keeps its format."""
    marks = load_read_marks(work)
    for rec in records:
        body = condensed_body(rec, home)
        if body:
            key = (session_key(rec), condensed_digest(rec, home)[0])
            sha, size = _digest(body)
            marks.pop(key, None)  # keep the newest last
            marks[key] = {"session": key[0], "sha": key[1], "body_sha": sha, "body_bytes": size}
    kept = {}
    for mark in marks.values():
        kept[mark["session"]] = [*kept.get(mark["session"], []), mark][-MARKS_KEPT:]
    write_jsonl(work / READ_MARKS, [mark for session in sorted(kept) for mark in kept[session]])


def reviewed_body_length(body, row):
    """Bytes at the start of `body` that the review covered, or None when that cannot be proved (D58)."""
    size = (row or {}).get("body_bytes")
    if body is None or not isinstance(size, int) or not 0 < size <= len(body):
        return None
    return size if _digest(body[:size])[0] == row.get("body_sha") else None


def _variant_matches(data, row):
    return row.get("bytes") in (None, len(data)) and _digest(data)[0] == row.get("sha")


def _line_endings_match(data, row):
    """Reconstruct the old universal-newline writer's LF or CRLF output (D51)."""
    if data is None or not row.get("sha"):
        return False
    lf = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    if lf != data and _variant_matches(lf, row):
        return True
    crlf = lf.replace(b"\n", b"\r\n")
    return crlf != lf and crlf != data and _variant_matches(crlf, row)


def _uncompressed_review_matches(rec, data, row):
    """The review predates Codex compressing the same rollout: only the `- raw:` header line differs (D53)."""
    raw, size = rec.get("raw_path"), rec.get("raw_content_size")
    if data is None or rec.get("stale") or not row.get("sha") or not isinstance(size, int):
        return False
    if not isinstance(raw, str) or not raw.endswith(".zst"):
        return False
    lines = data.split(b"\n", 6)
    if len(lines) != 7 or lines[5] != f"- raw: {raw} ({rec['raw_size'] / 1048576:.2f} MB)".encode():
        return False
    lines[5] = f"- raw: {raw[: -len('.zst')]} ({size / 1048576:.2f} MB)".encode()
    original = b"\n".join(lines)
    return _variant_matches(original, row) or _line_endings_match(original, row)


def load_ledger(path):
    """{session key: row}. Missing file = nothing reviewed yet."""
    path = Path(path)
    return {r["session"]: r for r in read_jsonl(path) if r.get("session")} if path.exists() else {}


def save_ledger(path, ledger):
    """Sorted by session key (stable git diffs); temp file + os.replace."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        for key in sorted(ledger):
            fh.write(json.dumps(ledger[key], ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def _legacy_review_matches(rec, row, home):
    """Check the old on-disk format, including its short ID and native parent ID (D49)."""
    if rec.get("stale") or not row.get("sha"):
        return False
    data = _condensed_bytes(rec, home)
    if data is None:
        return False
    agent = rec["agent_id"]
    owner = rec["owner_session_id"]
    parent = rec["parent_id"]
    lines = data.split(b"\n", 3)
    heading = f"# claude:{rec['short_id']} ".encode()
    identity = f"- id: {rec['id']} · parent: {parent}".encode()
    if len(lines) != 4 or not lines[0].startswith(heading) or lines[2] != identity:
        return False
    native_parent = parent.removesuffix("." + owner) if parent != owner else owner
    lines[2] = f"- id: {agent} · parent: {native_parent}".encode()
    title = lines[0][len(heading) :]
    for alias in {agent[:8], agent}:
        lines[0] = f"# claude:{alias} ".encode() + title
        legacy = b"\n".join(lines)
        if _variant_matches(legacy, row) or _line_endings_match(legacy, row):
            return True
    return False


def pending_sessions(index_rows, ledger, home=None, unresolved_legacy=None):
    """Split indexed sessions into (new, changed). Each item is (record, sha, bytes, reviewed row or None)."""
    legacy_matches = {}
    legacy_present = set()
    index_rows = list(index_rows)
    for rec in index_rows:
        if rec["source"] != "claude" or "agent_id" not in rec:
            continue
        key = f"claude:{rec['agent_id']}"
        if key in ledger:
            legacy_present.add(key)
            if _legacy_review_matches(rec, ledger[key], home):
                legacy_matches.setdefault(key, []).append(session_key(rec))
    legacy_reviewed = {matches[0] for matches in legacy_matches.values() if len(matches) == 1}
    if unresolved_legacy is not None:
        pending_legacy = {
            f"claude:{rec['agent_id']}"
            for rec in index_rows
            if rec["source"] == "claude" and "agent_id" in rec and session_key(rec) not in ledger
        }
        unresolved_legacy.extend(
            sorted(key for key in legacy_present & pending_legacy if len(legacy_matches.get(key, ())) != 1)
        )
    new, changed = [], []
    for rec in index_rows:
        data = _condensed_bytes(rec, home)
        sha, size = _digest(data)
        key = session_key(rec)
        row = ledger.get(key)
        if row is None:
            if key not in legacy_reviewed:
                new.append((rec, sha, size, None))
        elif (
            row.get("sha") != sha
            and not _line_endings_match(data, row)
            and not _uncompressed_review_matches(rec, data, row)
        ):
            changed.append((rec, sha, size, row))
    return new, changed


def parse_report(path):
    """{session key prefix ("source:short_id"): sha or None} for every session line in a refresh report."""
    out = {}
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            m = REPORT_LINE_RE.match(line)
            if m:
                out[f"{m.group(1)}:{m.group(2)}"] = None if m.group(3) == "-" else m.group(3)
    return out


def resolve(term, index):
    """Index keys matching one id term: "<source>:<prefix>" or a bare id prefix."""
    if ":" in term:
        src, _, pre = term.partition(":")
        return [k for k, r in index.items() if r["source"] == src and r["id"].startswith(pre)]
    return [k for k, r in index.items() if r["id"].startswith(term)]


def cmd_mark_reviewed(cfg, args):
    """Record sessions as covered by knowledge/ (docs/refresh-guide.md step 5). Writes nothing on any error."""
    wp = work_paths(cfg)
    if not wp["sessions_index"].exists():
        print(f"error: {wp['sessions_index']} missing; run refresh first", file=sys.stderr)
        return 2
    index = {session_key(r): r for r in read_jsonl(wp["sessions_index"])}
    report = parse_report(args.report) if args.report else None
    terms = list(args.ids)
    if not terms:
        if report is None:
            print(
                "error: give session ids, or --report <refresh report> to mark every session it lists", file=sys.stderr
            )
            return 2
        terms = list(report)

    chosen, errors = {}, []
    for term in terms:
        keys = resolve(term, index)
        if len(keys) != 1:
            errors.append(f"{term}: {'no indexed session' if not keys else 'ambiguous: ' + ', '.join(sorted(keys))}")
            continue
        rec = index[keys[0]]
        if rec.get("stale") or (rec.get("condensed_path") and not Path(condensed_file(rec, cfg["home"])).is_file()):
            errors.append(f"{term}: stale or unavailable evidence; refresh successfully before review")
            continue
        chosen[keys[0]] = term
    reported_sha = {}
    if report is not None:
        for key in chosen:
            rec = index[key]
            hit = [s for t, s in report.items() if t == f"{rec['source']}:{rec['short_id']}"]
            if not hit:
                errors.append(f"{key}: not listed in {args.report}")
            else:
                reported_sha[key] = hit[0]
    if errors:
        print("error: nothing marked.\n  " + "\n  ".join(errors), file=sys.stderr)
        return 2

    ledger_path = cfg["project"]["review_ledger"]
    ledger = load_ledger(ledger_path)
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    stale, unchanged = [], 0
    for key in sorted(chosen):
        sha, size = condensed_digest(index[key], cfg["home"])
        if key in reported_sha and reported_sha[key] != sha:
            # The session changed after the report was written: record what was reviewed, so it stays pending.
            stale.append(key)
            sha, size = reported_sha[key], None
        old = ledger.get(key)
        if old and old.get("sha") == sha and not args.note:
            unchanged += 1
            continue
        ledger[key] = {
            "session": key,
            "reviewed": today,
            "sha": sha,
            "bytes": size,
            "note": args.note or (old or {}).get("note", ""),
        }
    save_ledger(ledger_path, ledger)
    save_read_marks(wp["work"], [index[k] for k in sorted(chosen) if k not in stale], cfg["home"])
    print(
        f"marked {len(chosen) - unchanged} session(s) reviewed ({unchanged} already up to date) "
        f"in {os.path.relpath(ledger_path, cfg['home'])}"
    )
    for key in stale:
        print(f"  note: {key} changed after the report was written; it stays pending for its new content")
    return 0

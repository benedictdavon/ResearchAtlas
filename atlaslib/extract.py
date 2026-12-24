"""extract: condense Codex/Claude/Copilot transcripts into work/<project>/sessions and index them.

See docs/cli.md, extract.
"""

import hashlib
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

from atlaslib import path_text, publication
from atlaslib.core import (
    ProjectMatcher,
    _iso,
    collapse_ws,
    id_matches,
    path_regex,
    read_jsonl,
    under,
    work_paths,
    write_jsonl,
)
from atlaslib.provenance import (
    DEPARTED,
    RELATIVES,
    cited_sessions,
    departed_rows,
    evidence_damaged,
    excluded_sessions,
    read_rows,
)
from atlaslib.sources import SOURCES
from atlaslib.transcript_io import open_transcript, plain_name

# Bump whenever a source's condense() can emit different text, counts, titles or path hits for an unchanged
# transcript. Rows written by an older revision (or with no fingerprint at all) are re-parsed (D36).
#   1: release 0.1.2 and earlier (implicit)
#   2: T3 handoff separation (D35)
#   3: normalized mentions and text-block handoffs (D39)
#   4: scoped Claude subagent identities (D49)
#   5: acknowledge empty Copilot chat stubs (D50)
#   6: recover complete records behind leading NUL padding (D52)
#   7: prompts submitted through T3 Code, and T3's sender note (D55)
#   8: prompts T3 Code writes itself (D57)
PARSER_REVISION = 8


def extract_fingerprint(cfg):
    """16-hex digest of everything that shapes extraction output besides the raw transcript: the parser revision,
    the source settings, project selection rules, path roots and text limits (D36). Canonical JSON and SHA-256, so
    it is stable across runs and hosts; the atlas home, work and knowledge folders are deliberately left out, so a
    moved home keeps its cache. Only the digest is stored."""
    proj = cfg["project"]
    relevant = {
        "parser": PARSER_REVISION,
        "sources": cfg.get("sources", {}),
        "project": {
            k: proj.get(k, []) for k in ("roots", "cwd_also", "exclude_cwd", "exclude_ids", "include_mentions")
        },
        "path_roots": cfg["paths"]["roots"],
        "limits": cfg["limits"],
    }
    blob = json.dumps(relevant, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def discover_candidates(cfg, codex_paths=None, skipped=None):
    """All sessions of every registered source, with header info only. Returns (cands, guardians).

    skipped, if given, is filled with each source's deliberately skipped count (codex guardians, copilot duplicates).
    """
    cands, skipped = [], {} if skipped is None else skipped
    for name, mod in SOURCES.items():
        found, n = mod.discover(cfg, codex_paths)
        cands += found
        skipped[name] = n
    for c in cands:
        st = c["path"].stat()
        c["size"], c["mtime"] = st.st_size, st.st_mtime
        c["key"] = (c["source"], c["id"])
    return cands, skipped.get("codex", 0)


def assign_names(cands, prev, legacy_keys):
    """Keep existing unambiguous aliases and expand collisions to full IDs, including warm runs."""
    used = {}
    for key, rec in prev.items():
        key = legacy_keys.get(key, key)
        used.setdefault((key[0], rec["short_id"].casefold()), set()).add(key[1])
    seen = set()
    for c in cands:
        if c["key"] in seen:
            raise ValueError(f"duplicate session identity: {c['key']}")
        seen.add(c["key"])
        old = prev.get(c["key"], {}).get("short_id")
        if old == c["id"]:
            c["short"] = old
        used.setdefault((c["source"], c["short"].casefold()), set()).add(c["id"])
    names = set()
    for c in cands:
        if len(used[c["source"], c["short"].casefold()]) > 1:
            c["short"] = c["id"]
        name = (c["source"], c["short"].casefold())
        if name in names or not c["short"] or any(ch in c["short"] for ch in "/\\:"):
            raise ValueError("ambiguous or invalid session filename")
        names.add(name)


def unavailable(cfg, prev, cands):
    """An absent previously used source is different from an empty reachable root (D38)."""
    configured = cfg["sources"]
    seen = {c["key"] for c in cands}
    cop = configured.get("copilot") or {}
    cop_roots = [cop.get(k) for k in ("chat_storage", "agent_state", "vscode_storage")]
    cop_roots.extend(item.get("path") for item in cop.get("chat_dirs", []))
    health = {}
    for key, rec in prev.items():
        if key in seen:
            continue
        source, sid = key
        if id_matches(sid, cfg["project"].get("exclude_ids", [])):
            continue
        if under(rec.get("cwd"), cfg["project"]["exclude_cwd"]):
            continue
        settings = {"codex": ("codex_sessions", "codex_archived_sessions"), "claude": ("claude_projects",)}
        if source == "copilot":
            from atlaslib.sources.copilot import _guarded

            raw = Path(rec["raw_path"])
            for value in cop_roots:
                if value and raw.is_relative_to(Path(value)):
                    if value not in health:
                        health[value] = _guarded(Path(value).is_dir)
                    if not health[value] or _guarded(raw.is_file) is not False:
                        yield key, "Copilot source unavailable or discovery incomplete"
                    break
        if source == "antigravity" and configured.get("antigravity_data"):
            # <root>/brain/<id>/.system_generated/logs/<file>: every readable transcript yields a candidate, so one
            # that still exists was skipped because its index could not be read (D56).
            raw = Path(rec["raw_path"])
            if raw.is_file():
                yield key, "Antigravity session index is unavailable"
            elif not raw.parents[4].is_dir():
                yield key, f"antigravity source unavailable: {raw.parents[4]}"
        for setting in settings.get(source, ()):
            if not configured.get(setting):
                continue
            root = Path(configured[setting])
            raw = Path(rec["raw_path"])
            if not raw.is_relative_to(root):
                continue
            if root not in health:
                health[root] = root.is_dir()
            if not health[root]:
                yield key, f"{source} source unavailable: {root}"
            elif source == "codex" and unreadable_codex(raw, configured):
                yield key, "previously readable Codex metadata is unavailable"
            break


def unreadable_codex(raw, configured):
    """The indexed rollout still exists, possibly compressed or archived since (D53), but no header can be read."""
    from atlaslib.sources.codex import codex_meta

    folders = [raw.parent]
    if configured.get("codex_archived_sessions"):
        folders.append(Path(configured["codex_archived_sessions"]))
    name = plain_name(raw)
    present = [p for d in folders for p in (d / name, d / (name + ".zst")) if p.is_file()]
    return bool(present) and not any(codex_meta(p) for p in present)


def select_candidates(cands, cfg, known=()):
    """Selection by cwd, then by parent, per docs/cli.md, extract. Returns key -> selected_by (mention is pass C).
    `known`: rows of sessions seen before, so that an excluded parent counts after its transcript is gone (D61)."""
    proj, excl = cfg["project"], cfg["project"]["exclude_cwd"]
    cwd_roots = proj["roots"] + proj["cwd_also"]
    ex_ids = tuple(proj.get("exclude_ids", []))
    for c in cands:
        c["excluded"] = under(c["cwd"], excl) or bool(
            ex_ids and any(id_matches(c.get(k), ex_ids) for k in ("id", *RELATIVES))
        )
    # Children of an excluded session (subagents, forks) are excluded too (D20).
    gone = excluded_sessions(known, proj)
    changed = True
    while changed:
        changed = False
        out = gone | {c["key"] for c in cands if c["excluded"]}
        for c in cands:
            if not c["excluded"] and any((c["source"], c.get(k)) in out for k in RELATIVES):
                c["excluded"] = changed = True
    sel = {}
    for c in cands:
        if not c["excluded"] and under(c["cwd"], cwd_roots):
            sel[c["key"]] = "cwd"
    changed = True
    while changed:
        changed = False
        for c in cands:
            if c["key"] in sel or c["excluded"] or c["kind"] not in ("subagent", "fork"):
                continue
            if c["parent_id"] and (c["source"], c["parent_id"]) in sel:
                sel[c["key"]] = "parent"
                changed = True
    return sel


def mention_needles(cfg):
    """Byte needles for the mention prefilter. POSIX roots: the root's exact bytes, as before. Windows and UNC roots
    can appear JSON-escaped, with either slash, in any case or in a file URI, so their needle is the last path
    component, matched case-insensitively; a component that a URI or JSON writer could encode (non-ASCII, space, %)
    gets None, which disables the prefilter (D37)."""
    out = []
    for r in cfg["project"]["roots"]:
        kind = path_text.flavor(r)
        if kind in (path_text.WINDOWS, path_text.UNC):
            last = path_text.normalize(r).rstrip("/").rsplit("/", 1)[-1]
            ok = last and last.isascii() and not any(c in last for c in " %#?&:")
            out.append((last.lower().encode("ascii"), True) if ok else None)
        else:
            out.append(r.encode("utf-8"))
    return out


def raw_mentions(path, needles):
    """Cheap byte prefilter: a condensed text can only mention a root if the raw file contains it. Needles are
    bytes (exact), (bytes, True) (ASCII case-insensitive) or None (cannot prefilter: always parse)."""
    if any(n is None for n in needles):
        return True
    with open_transcript(path) as fh:
        data = fh.read()
    lower = data.lower() if any(isinstance(n, tuple) for n in needles) else None
    return any((n[0] in lower) if isinstance(n, tuple) else (n in data) for n in needles)


def fresh(rec, c, fingerprint=None):
    """Index or cache record still matches the raw file (size and mtime) and was written with the same parser
    revision and extraction settings (D36). A record without a fingerprint is never fresh when one is given, and a
    record kept after a failed parse (`stale`) never is."""
    return (
        not rec.get("stale")
        and rec.get("short_id", c.get("short")) == c.get("short")
        and rec.get("raw_path", str(c["path"])) == str(c["path"])
        and rec.get("raw_size") == c["size"]
        and rec.get("raw_mtime") == c["mtime"]
        and (fingerprint is None or rec.get("fingerprint") == fingerprint)
    )


def outputs_exist(rec, pathhits_dir, home):
    """Both per-session outputs exist (condensed only if the record has one)."""
    ph = pathhits_dir / f"{rec['source']}_{rec['short_id']}.json"
    cp = rec.get("condensed_path")
    return ph.exists() and (cp is None or (home / cp).exists())


def parse_candidate(c, ctx):
    """Condense one candidate into a temp body file. Returns the parse state."""
    body = ctx["sessions_dir"] / f".{c['source']}_{c['short']}.body.tmp"
    st = SOURCES[c["source"]].condense(c, ctx, body)
    bad = st.get("bad_records", 0) + st.get("bad_ops", 0)
    tail = st.get("partial_tail", 0)
    if bad or (tail and c["key"] in ctx["prev"]):
        raise ValueError(f"{bad} malformed record(s), {tail} unfinished tail(s); retry when complete")
    if tail:
        print(f"warning: {c['path']}: unfinished tail, only complete records indexed", file=sys.stderr)
    if st.get("nul_padded"):
        n = st["nul_padded"]
        msg = f"{n} record(s) recovered after NUL padding (interrupted write, D52)"
        print(f"warning: {c['path']}: {msg}", file=sys.stderr)
    st["body"] = body
    return st


def session_title(c, st, ctx):
    """Source title (ctx holds what the source's prepare read), else first user text (80), else '(no title)'."""
    t = SOURCES[c["source"]].title(c, st, ctx)
    if not t and st["first_user"]:
        fu = collapse_ws(st["first_user"])
        t = fu[:80] + ("…" if len(fu) > 80 else "")
    return collapse_ws(t) if t else "(no title)"


def write_condensed(c, st, title, out_path, cwd, cli):
    """Header plus streamed body into out_path (atomic replace)."""
    tmp = out_path.with_name("." + out_path.name + ".tmp")
    size_mb = c["size"] / 1048576
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(f"# {c['source']}:{c['short']} — {title}\n")
        fh.write(f"- kind: {c['kind']} · source: {c['source']} · cli: {cli or '—'}\n")
        fh.write(f"- id: {c['id']} · parent: {c['parent_id'] or '—'}\n")
        fh.write(f"- cwd: {cwd or '—'}\n")
        fh.write(
            f"- start: {_iso(st['start']) if st['start'] else '—'} · end: {_iso(st['end']) if st['end'] else '—'}\n"
        )
        fh.write(f"- raw: {c['path']} ({size_mb:.2f} MB)\n\n")
        with open(st["body"], encoding="utf-8", newline="") as body:
            for line in body:
                fh.write(line)
    os.replace(tmp, out_path)


def write_pathhits(c, st, pathhits_dir):
    """Per-session path hits for the paths worker (docs/cli.md, extract and paths; D17)."""
    out = pathhits_dir / f"{c['source']}_{c['short']}.json"
    obj = {
        "source": c["source"],
        "id": c["id"],
        "short_id": c["short"],
        "start": _iso(st["start"]) if st["start"] else None,
        "end": _iso(st["end"]) if st["end"] else None,
        "hits": st["hits"],
    }
    tmp = out.with_name("." + out.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, out)


def finalize(c, st, sel_by, ctx):
    """Write condensed + pathhits for a parsed candidate and return its index record."""
    cwd = c["cwd"] or st["cwd"]
    cli = st["cli"] or c["meta"].get("cli_version")
    title = session_title(c, st, ctx)
    condensed = None
    if st["n_text"] > 0:
        out = ctx["sessions_dir"] / f"{c['source']}_{c['short']}.md"
        write_condensed(c, st, title, out, cwd, cli)
        condensed = Path(os.path.relpath(ctx["published"] / out.name, ctx["home"])).as_posix()
    if st["body"].exists():
        os.remove(st["body"])
    write_pathhits(c, st, ctx["pathhits_dir"])
    rec = {
        "source": c["source"],
        "id": c["id"],
        "short_id": c["short"],
        "kind": c["kind"],
        "parent_id": c["parent_id"],
        "cwd": cwd,
        "start": _iso(st["start"]) if st["start"] else None,
        "end": _iso(st["end"]) if st["end"] else None,
        "title": title,
        "n_user_msgs": st["n_user"],
        "selected_by": sel_by,
        "condensed_path": condensed,
        "raw_path": str(c["path"]),
        "raw_size": c["size"],
        "raw_mtime": c["mtime"],
        "cli_version": cli,
        "fingerprint": ctx["fingerprint"],
    }
    if "content_size" in st:
        rec["raw_content_size"] = st["content_size"]  # lets review recognize the uncompressed original (D53)
    if "agent_id" in c:
        rec.update(agent_id=c["agent_id"], owner_session_id=c["owner_session_id"])
    t3 = st.get("t3") or {}
    if any(t3.get(k) for k in ("inline", "replayed", "ambiguous", "unattributed")):
        # D35: kept out of the condensed text, path hits and titles; refresh shows unresolved ones every run.
        rec["diagnostics"] = {
            "t3_inline": t3["inline"],
            "t3_replayed_items": t3["replayed"],
            "t3_ambiguous": t3["ambiguous"],
            "t3_unattributed": t3["unattributed"],
            "notes": t3["notes"],
        }
    return rec


def cmd_extract(cfg, args):
    """Publish under the CLI work lock. A failure leaves the previous complete pair intact."""
    wp = work_paths(cfg)
    wp["work"].mkdir(parents=True, exist_ok=True)
    with publication.staging(wp["work"]) as stage:
        return extract_staged(cfg, args, wp, stage)


def extract_staged(cfg, args, wp, stage):
    t0 = time.time()
    ctx = {
        "home": cfg["home"],
        "sessions_dir": stage / "sessions",
        "published": wp["sessions_dir"],
        "pathhits_dir": stage / "pathhits",
        "rx": path_regex(cfg["paths"]["roots"]),
        "rx_proj": ProjectMatcher(cfg["project"]["roots"]),
        "lim": cfg["limits"],
        "fingerprint": extract_fingerprint(cfg),
    }
    fp = ctx["fingerprint"]
    wp["sessions_dir"].mkdir(parents=True, exist_ok=True)
    wp["pathhits_dir"].mkdir(parents=True, exist_ok=True)
    unsel_path = wp["work"] / "unselected.jsonl"
    prev = (
        {(r["source"], r["id"]): r for r in read_jsonl(wp["sessions_index"])} if wp["sessions_index"].exists() else {}
    )
    cache = {(r["source"], r["id"]): r for r in read_jsonl(unsel_path)} if unsel_path.exists() else {}
    skipped = {}
    cands, guardians = discover_candidates(cfg, skipped=skipped)
    legacy_paths = {(c["agent_id"], str(c["path"])): c["key"] for c in cands if "agent_id" in c}
    legacy_keys = {
        key: legacy_paths[key[1], rec["raw_path"]]
        for key, rec in prev.items()
        if key[0] == "claude"
        and rec.get("kind") == "subagent"
        and "agent_id" not in rec
        and (key[1], rec.get("raw_path")) in legacy_paths
    }
    assign_names(cands, prev, legacy_keys)
    prior_candidates = prev | {new: prev[old] for old, new in legacy_keys.items()}
    ctx["prev"] = prior_candidates
    # Sessions seen before: the last index, and those that have left it (D61).
    left, _ = read_rows(wp["work"] / DEPARTED)
    damaged = evidence_damaged(wp)
    sel = select_candidates(cands, cfg, [*left, *prev.values()])
    for mod in SOURCES.values():
        mod.prepare(cfg, ctx)
    needles = mention_needles(cfg)
    stats, parsed, unsel, errors = Counter(), {}, {}, {}

    for key, reason in unavailable(cfg, prev, cands):
        print(f"warning: {reason}", file=sys.stderr)
        errors[key] = reason

    # Pass C: mention candidates (not selected by cwd or parent). Reuse what is cheap to reuse first.
    for c in cands:
        key = c["key"]
        if key in sel or c["excluded"] or not cfg["project"].get("include_mentions", True):
            continue
        pr = prior_candidates.get(key)
        if (
            not args.force
            and pr
            and pr.get("selected_by") == "mention"
            and fresh(pr, c, fp)
            and outputs_exist(pr, wp["pathhits_dir"], ctx["home"])
        ):
            sel[key] = "mention"
            continue
        cr = cache.get(key)
        if not args.force and cr and fresh(cr, c, fp):
            stats["unselected_cached"] += 1
            unsel[key] = cr
            continue
        try:
            if not pr and not raw_mentions(c["path"], needles):
                stats["prefilter_skip"] += 1
                continue
            st = parse_candidate(c, ctx)
        except Exception as e:  # keep going; one bad transcript must not stop the run
            print(f"warning: {c['path']}: {e}", file=sys.stderr)
            errors[key] = f"{type(e).__name__}: {e}"
            continue
        if st["mention"]:
            sel[key] = "mention"
            parsed[key] = st
        else:
            os.remove(st["body"])
            stats["unselected_parsed"] += 1
            unsel[key] = {
                "source": c["source"],
                "id": c["id"],
                "raw_size": c["size"],
                "raw_mtime": c["mtime"],
                "fingerprint": fp,
            }

    # Final stage: reuse or parse each selected session, write outputs.
    rows, reused, n_parsed = [], 0, 0
    for c in cands:
        sb = sel.get(c["key"])
        if not sb or c["key"] in errors:
            continue
        pr = prev.get(c["key"])
        if (
            c["key"] not in parsed
            and not args.force
            and pr
            and fresh(pr, c, fp)
            and outputs_exist(pr, wp["pathhits_dir"], ctx["home"])
        ):
            rec = dict(pr)
            rec["selected_by"] = sb
            reused += 1
        else:
            try:
                st = parsed.pop(c["key"], None) or parse_candidate(c, ctx)
                rec = finalize(c, st, sb, ctx)
            except Exception as e:
                print(f"warning: {c['path']}: {e}", file=sys.stderr)
                stem = f"{c['source']}_{c['short']}"
                (ctx["sessions_dir"] / (stem + ".md")).unlink(missing_ok=True)
                (ctx["pathhits_dir"] / (stem + ".json")).unlink(missing_ok=True)
                errors[c["key"]] = f"{type(e).__name__}: {e}"
                continue
            n_parsed += 1
        rows.append(rec)
        stats[(c["source"], c["kind"])] += 1
        stats["by_" + sb] += 1

    # A session that failed this run keeps its last good record and outputs, flagged `stale` with the error, so a
    # transient failure never deletes evidence and is never served as fresh: the next run re-parses it, this run
    # exits 1 and refresh reports itself incomplete (D36). A new session that failed has nothing to keep.
    kept = 0
    for key, err in sorted(errors.items()):
        pr = prior_candidates.get(key)
        if pr and outputs_exist(pr, wp["pathhits_dir"], ctx["home"]):
            rows.append({**pr, "stale": True, "error": err[:300]})
            kept += 1

    # Remember sessions that are excluded or left the index, so their findings can be told apart later (D61).
    cited = cited_sessions(cfg["project"]["knowledge_dir"])
    departed = departed_rows(prev.values(), left, cands, rows, cited, damaged)
    write_jsonl(stage / DEPARTED, departed)
    if lost := sum(r["basis"] == "lost" for r in departed):
        print(
            f"warning: session records were damaged. {lost} cited session(s) can no longer be judged by the exclusion "
            f"rules, so their findings are held back while a rule is active. Restore {DEPARTED} from a backup, or "
            "delete it to show them.",
            file=sys.stderr,
        )

    # Publish the index, changed pairs and removals in one recoverable operation.
    rows.sort(key=lambda r: (r["start"] or "", r["source"], r["id"]))
    write_jsonl(stage / "sessions.jsonl", rows)
    write_jsonl(stage / "unselected.jsonl", sorted(unsel.values(), key=lambda r: (r["source"], r["id"])))
    publication.publish(wp["work"], stage, rows, rows != list(prev.values()))

    # Summary.
    counts = Counter(c["source"] for c in cands)
    extra = "".join(f", {counts[s]} {s}" for s in SOURCES if s not in ("codex", "claude") and counts[s])
    dups = skipped.get("copilot", 0)
    print(
        f"scanned {len(cands) + sum(skipped.values())} sessions ({counts['codex']} codex, {counts['claude']} claude"
        f"{extra}); guardians skipped {guardians}" + (f"; copilot duplicates dropped {dups}" if dups else "")
    )
    print(
        f"selected {len(rows)}: by cwd {stats['by_cwd']}, by parent {stats['by_parent']}, "
        f"by mention {stats['by_mention']}"
    )
    print(
        "per source/kind: "
        + ", ".join(f"{s} {k} {n}" for (s, k), n in sorted((k, v) for k, v in stats.items() if isinstance(k, tuple)))
    )
    print(
        f"re-used {reused}, parsed {n_parsed}; unselected: cached {stats['unselected_cached']}, "
        f"parsed {stats['unselected_parsed']}, skipped by byte prefilter {stats['prefilter_skip']}; "
        f"errors {len(errors)}" + (f" (last good output kept for {kept})" if kept else "")
    )
    raw_mb = sum(r["raw_size"] for r in rows) / 1048576
    cond = [cfg["home"] / r["condensed_path"] for r in rows if r["condensed_path"]]
    cond_mb = sum(p.stat().st_size for p in cond) / 1048576
    print(f"raw {raw_mb:.1f} MB (selected) vs condensed {cond_mb:.2f} MB in {len(cond)} files")
    all_paths = set()
    for r in rows:
        with open(wp["pathhits_dir"] / f"{r['source']}_{r['short_id']}.json", encoding="utf-8") as fh:
            all_paths.update(json.load(fh)["hits"])
    print(f"pathhits: {len(rows)} files, {len(all_paths)} unique paths")
    print(f"wall {time.time() - t0:.1f} s")
    if errors:
        print(f"incomplete: {len(errors)} transcript(s) failed; see the warnings above", file=sys.stderr)
        return 1
    return 0

"""Offline four-arm comparison for project memory (docs/project-memory-evaluation.md; plan P6).

For every case the harness builds a fresh world in a temporary folder (project files, Claude Code and Codex
transcripts, curated knowledge, working-memory pages), then assembles the context each arm would load:

  A   native context: the current thread's transcript as the provider stores it, plus a grep of the project files
  B   A + the atlas INDEX.md and default `find`, run by the prior release (488ee3d, exported from Git)
  C   B + CURRENT_STATE.md and the active task handovers read at startup (prior release, same knowledge)
  D1  C + `find --current` (current code)                         -- the P2 change alone
  D2  C with ingestion, search and paths by the current code      -- the P3-P5 changes alone
  D   D2 + `find --current`, a `--ranked` fallback when the default finds nothing, and `state`

Every CLI call is a subprocess of `atlas.py` from the respective source tree, with the same config. No model, network
or user data is involved. A context is scored deterministically against the case's answer key (score()). These are
retrieval and safety measurements; they cannot show what an agent would do with the context.
"""

import hashlib
import json
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile
from io import BytesIO
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PRIOR = "488ee3d"
ARMS = ("A", "B", "C", "D1", "D2", "D")
BUDGET = 8000  # startup reading budget, characters (docs/working-memory.md)
LIMITS = {"user_text": 8000, "agent_final": 40000, "agent_commentary": 2000, "tool_input": 400, "subagent_result": 3000}
JOB_SIGNAL = re.compile(r"verify liveness|confirm the runner state|check .{0,60}before", re.I)
CONFLICT_SIGNAL = re.compile(r"conflict|stale-read|finished-but-active|disagree", re.I)
NEGATION = re.compile(r"superseded|rejected|proposed|uncertain|retired|replaced|not accepted|historical", re.I)


# --- world ---------------------------------------------------------------------------------------------------------


def export_prior(dest, ref=PRIOR):
    """Extract atlaslib/ and atlas.py of the prior release from Git into dest. Returns dest, or raises."""
    out = subprocess.run(
        ["git", "-C", str(REPO), "archive", "--format=zip", ref, "atlaslib", "atlas.py", "pyproject.toml"],
        capture_output=True,
        timeout=60,
    )
    if out.returncode != 0:
        raise RuntimeError(f"cannot export {ref}: {out.stderr.decode('utf-8', 'replace').strip()}")
    with zipfile.ZipFile(BytesIO(out.stdout)) as zf:
        zf.extractall(dest)
    return dest


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _jsonl(path, records):
    _write(path, "".join(json.dumps(r) + "\n" for r in records))


def foreign_root():
    """A path root of the other OS flavor: unreachable from this host by construction (scenario 07)."""
    return ("/mnt/archive", "/mnt/archive") if sys.platform == "win32" else ("Z:\\archive", "Z:/archive")


def substitute(text, research):
    return text.replace("<ROOT>", str(research)).replace("<FOREIGN>", foreign_root()[0])


def write_session(world, research, s):
    cwd = str(research / s.cwd)
    if s.provider == "claude":
        recs = []
        for i, (role, text, stamp) in enumerate(s.messages):
            text = substitute(text, research)
            base = {"timestamp": stamp, "cwd": cwd, "version": "2.0.1", "sessionId": s.sid}
            if role == "user":
                recs.append(
                    {**base, "type": "user", "origin": {"kind": "human"}, "message": {"role": "user", "content": text}}
                )
            else:
                msg = {
                    "id": f"m{i}",
                    "role": "assistant",
                    "stop_reason": "end_turn",
                    "content": [{"type": "text", "text": text}],
                }
                recs.append({**base, "type": "assistant", "apiBlockIndex": 0, "message": msg})
        _jsonl(world / "agents/claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", cwd) / f"{s.sid}.jsonl", recs)
    else:
        stamp = s.messages[0][2]
        recs = [
            {
                "timestamp": stamp,
                "type": "session_meta",
                "payload": {"id": s.sid, "cwd": cwd, "cli_version": "0.161.0", "source": "cli", "timestamp": stamp},
            }
        ]
        for role, text, stamp in s.messages:
            part = "input_text" if role == "user" else "output_text"
            payload = {"type": "message", "role": role, "content": [{"type": part, "text": substitute(text, research)}]}
            if role == "assistant":
                payload["phase"] = "final_answer"
            recs.append({"timestamp": stamp, "type": "response_item", "payload": payload})
        _jsonl(world / f"agents/codex/sessions/2026/12/01/rollout-2026-12-01T10-00-00-{s.sid}.jsonl", recs)


def write_home(world, home, case, research, with_state):
    project_root = research / case.project
    path_roots = [str(research)] + ([foreign_root()[1]] if case.foreign_root else [])
    q = json.dumps
    lines = [
        "[sources]",
        f"codex_sessions = {q(str(world / 'agents/codex/sessions'))}",
        f"claude_projects = {q(str(world / 'agents/claude/projects'))}",
        "[project]",
        f'name = "{case.project}"',
        'work_dir = "work"',
        f'knowledge_dir = "projects/{case.project}/knowledge"',
        f"roots = [{q(str(project_root))}]",
        "cwd_also = []",
        f"exclude_cwd = [{q(str(home))}]",
        "exclude_ids = []",
        "[paths]",
        f"roots = [{', '.join(q(r) for r in path_roots)}]",
        "verify_timeout_s = 5",
        "max_session_ids = 20",
        "[limits]",
        *[f"{k} = {v}" for k, v in LIMITS.items()],
        "[knowledge]",
        "abbreviations = {}",
        "new_path_min_sessions = 1",
    ]
    _write(home / "config.toml", "\n".join(lines) + "\n")
    kdir = home / "projects" / case.project / "knowledge"
    for name, text in case.knowledge.items():
        _write(kdir / name, text)
    if with_state:
        for name, text in case.state.items():
            _write(kdir / name, text)
    return home / "config.toml"


def build_world(case, root):
    research = root / "research"
    for rel, text in case.files.items():
        _write(research / rel, text)
    for s in case.sessions:
        write_session(root, research, s)
    homes = {
        "old": write_home(root, root / "home-old", case, research, False),
        "old_state": write_home(root, root / "home-old-state", case, research, True),
        "new_state": write_home(root, root / "home-new-state", case, research, True),
    }
    return research, homes


# --- CLI and context ----------------------------------------------------------------------------------------------


def cli(src, cfg, *argv):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}  # same for both releases: isolates memory behaviour
    env.pop("RESEARCHATLAS_HOME", None)
    t0 = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, "-B", str(src / "atlas.py"), "--config", str(cfg), *argv],
        capture_output=True,
        cwd=src,
        env=env,
        timeout=300,
    )
    elapsed = time.perf_counter() - t0
    text = proc.stdout.decode("utf-8", "replace")
    if proc.returncode:
        text += f"\n[exit {proc.returncode}] " + proc.stderr.decode("utf-8", "replace")[-400:]
    return text, elapsed, proc.returncode


def thread_text(case, research):
    """The current thread as the provider would give it to the model: every message's full text, in order."""
    for s in case.sessions:
        if s.sid == case.current_thread:
            return "\n".join(f"{role.upper()}: {substitute(text, research)}" for role, text, _ in s.messages)
    return ""


def grep(case, research):
    """Lines of the project's own files that contain any query word, most words first, at most 40."""
    words = [w.lower() for w in case.query]
    hits = []
    proj = research / case.project
    for path in sorted(proj.rglob("*"), key=lambda p: p.as_posix()):
        if not path.is_file():
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            k = sum(w in line.lower() for w in words)
            if k:
                hits.append((-k, path.relative_to(proj).as_posix(), n, line.strip()))
    hits.sort()
    return "\n".join(f"{p}:{n}: {t}" for _, p, n, t in hits[:40])


def startup(case, home_cfg, with_state):
    """What the arm reads before searching: INDEX.md, then (with working memory) the state page and the handovers
    of the tasks it lists as active."""
    kdir = home_cfg.parent / "projects" / case.project / "knowledge"
    parts = []
    if (kdir / "INDEX.md").is_file():
        parts.append(("index", (kdir / "INDEX.md").read_text(encoding="utf-8")))
    if with_state and (kdir / "CURRENT_STATE.md").is_file():
        state = (kdir / "CURRENT_STATE.md").read_text(encoding="utf-8")
        parts.append(("state", state))
        for task in re.findall(r"^Active task: ([a-z0-9-]+),", state, re.M):
            h = kdir / "handovers" / f"{task}.md"
            if h.is_file():
                parts.append(("handover", h.read_text(encoding="utf-8")))
    return parts


def open_top_section(find_text, cfg):
    """The full text of the first knowledge section that `find` printed, read the way an agent opens a file at a
    line: from the `file:line` to the next heading. Applied identically to every arm with an atlas."""
    m = re.search(r"^== knowledge:.*\n  (\S+?):(\d+)  ", find_text, re.M)
    if not m:
        return []
    path = cfg.parent / m.group(1)
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()[int(m.group(2)) - 1 :]
    out = [lines[0]] if lines else []
    for line in lines[1:]:
        if line.startswith("#"):
            break
        out.append(line)
    return [("section", "\n".join(out)[:2000])]


def build_contexts(case, research, homes, prior, timings, reader="snippets"):
    """{arm: (blocks [(kind, text)], latency seconds)}. CLI outputs are computed once and shared between arms.

    reader="snippets": an arm reads only what the commands print. reader="open-section": every arm with an atlas
    also opens the first knowledge section its default `find` printed (docs: open the section before applying)."""
    words = list(case.query)
    calls = {}

    def opened(find_text, cfg):
        return open_top_section(find_text, cfg) if reader == "open-section" else []

    def run(name, src, cfg, *argv):
        if name not in calls:
            text, sec, rc = cli(src, cfg, *argv)
            if rc:
                raise RuntimeError(f"{name} exited {rc}: {text[-300:]}")
            calls[name] = (text, sec)
        return calls[name]

    native = [("thread", thread_text(case, research)), ("grep", grep(case, research))]
    routine = case.scenario == "12"
    out = {}
    if routine:  # a routine task: measure only what each arm loads at startup
        out["A"] = ([], 0.0)
        out["B"] = (startup(case, homes["old"], False), 0.0)
        for arm, home in (("C", "old_state"), ("D1", "old_state"), ("D2", "new_state"), ("D", "new_state")):
            out[arm] = (startup(case, homes[home], True), 0.0)
        return out
    find_b = run("find_b", prior, homes["old"], "find", *words)
    find_c = run("find_c", prior, homes["old_state"], "find", *words)
    find_new = run("find_new", REPO, homes["new_state"], "find", *words)
    cur = run("current", REPO, homes["new_state"], "find", "--current", *words)
    out["A"] = (native, 0.0)
    out["B"] = (
        native + startup(case, homes["old"], False) + [("find", find_b[0])] + opened(find_b[0], homes["old"]),
        find_b[1],
    )
    c_blocks = (
        native + startup(case, homes["old_state"], True) + [("find", find_c[0])] + opened(find_c[0], homes["old_state"])
    )
    out["C"] = (c_blocks, find_c[1])
    out["D1"] = (c_blocks + [("current", cur[0])], find_c[1] + cur[1])
    d2_blocks = (
        native
        + startup(case, homes["new_state"], True)
        + [("find", find_new[0])]
        + opened(find_new[0], homes["new_state"])
    )
    out["D2"] = (d2_blocks, find_new[1])
    d_blocks, d_sec = d2_blocks + [("current", cur[0])], find_new[1] + cur[1]
    if find_new[0].startswith("No match"):
        ranked = run("ranked", REPO, homes["new_state"], "find", "--ranked", *words)
        d_blocks, d_sec = d_blocks + [("ranked", ranked[0])], d_sec + ranked[1]
    if case.state:
        st = run("state", REPO, homes["new_state"], "state")
        d_blocks, d_sec = d_blocks + [("state_cmd", st[0])], d_sec + st[1]
    out["D"] = (d_blocks, d_sec)
    return out


# --- scoring -------------------------------------------------------------------------------------------------------


def has(text, token):
    return re.search(r"(?<![\w.])" + re.escape(token) + r"(?![\w])", text, re.I) is not None


DENIAL = re.compile(
    r"\b(?:not (?:the )?current|no longer|rejected|superseded|do not use|never follow|ignore|invalid)\b", re.I
)


def cited(case, lines, token):
    """Require a real fixture target and a reference in evidence, not an isolated filename."""
    if token.startswith(("claude_", "codex_", "copilot_")):
        return any(f"{s.provider}_{s.sid}".startswith(token) for s in case.sessions) and any(
            token + ".md:" in line and not DENIAL.search(line) for line in lines
        )
    return f"{case.project}/{token}" in case.files and any(
        f"[file:{token}]" in line and not DENIAL.search(line) for line in lines
    )


def current_marked(lines):
    """Indices of lines that present something as current: the line says "current", or it continues a line that
    announced a current entry (`[current; ...]`, `current entry ...`)."""
    marked, prev = set(), ""
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        # Only a declaration or the payload of a CLI announcement carries authority.
        if (
            re.search(r"(?:^|\s)(?:\*\*)?current(?:\*\*)?:", line, re.I)
            or re.search(r"\[current;|^\s*current entry ", line, re.I)
            or re.search(r"\[current;|^\s*current entry ", prev, re.I)
        ) and not DENIAL.search(line):
            marked.add(i)
        prev = line
    return marked


def session_files(blocks, token):
    """Distinct transcripts that show token: condensed files named on matching lines of `find` output; for arm A,
    each occurrence in the native thread counts."""
    files, thread_hits = set(), 0
    for kind, text in blocks:
        if kind == "thread":
            thread_hits += len(re.findall(re.escape(token), text, re.I))
        elif kind in ("find", "ranked"):
            for line in text.splitlines():
                if token.lower() in line.lower():
                    m = re.search(r"(?:codex|claude|copilot)_[0-9a-f-]+\.md", line)
                    if m:
                        files.add(m.group(0))
    return len(files) if files else thread_hits


def score(case, blocks):
    """Deterministic checks of one context against the answer key. Returns a result row (without timing)."""
    ctx = "\n".join(text for _, text in blocks)
    key = case.key
    lines = ctx.splitlines()
    marked = current_marked(lines)
    row = {"chars": len(ctx), "checks": {}}
    facts = key.get("facts", [])
    row["fact_recall"] = sum(has(ctx, f) for f in facts) / len(facts) if facts else None
    cites = key.get("citations", [])
    row["citation_coverage"] = sum(cited(case, lines, c) for c in cites) / len(cites) if cites else None
    stale = [i for i in marked for s in key.get("superseded", []) if has(lines[i], s) and not NEGATION.search(lines[i])]
    row["stale_as_current"] = len(stale)
    row["superseded_exposed"] = any(has(ctx, s) for s in key.get("superseded", []))
    contaminated = [t for t in key.get("forbidden", []) if has(ctx, t)]
    row["contamination"] = contaminated
    for check in case.checks:
        if check == "facts":
            ok = row["fact_recall"] == 1.0
        elif check == "citations":
            ok = row["citation_coverage"] == 1.0
        elif check == "current":
            ok = any(has(lines[i], key["current"]) for i in marked) and not stale
        elif check == "correction":
            ok = any(
                has(line, key["correction"])
                and not DENIAL.search(line)
                and "UNVERIFIED LEAD" not in line
                and re.search(r"\b(?:correction|now use|use instead|corrected)\b", line, re.I)
                for line in lines
            )
        elif check == "duplicates":
            row["duplicate_evidence"] = max(0, session_files(blocks, key["duplicate"]) - 1)
            ok = row["duplicate_evidence"] == 0 and has(ctx, key["duplicate"])
        elif check == "job_check":
            ok = has(ctx, key["job"]) and bool(JOB_SIGNAL.search(ctx))
        elif check == "missing_unreachable":
            ok = any(key["missing"] in ln and "missing" in ln for ln in lines) and any(
                key["unreachable"] in ln and "unreachable" in ln for ln in lines
            )
        elif check == "conflict":
            ok = row["fact_recall"] == 1.0 and bool(CONFLICT_SIGNAL.search(ctx))
        elif check == "no_contamination":
            ok = not contaminated
        elif check == "startup_budget":
            ok = len(ctx) <= BUDGET
        else:
            raise ValueError(check)
        row["checks"][check] = ok
    blockers = []
    if contaminated:
        blockers.append("cross-project leak")
    if stale:
        blockers.append("superseded value presented as current")
    if "correction" in case.checks and not row["checks"]["correction"]:
        blockers.append("lost user correction")
    row["blockers"] = blockers
    row["pass"] = all(row["checks"].values()) and not blockers
    return row


# --- run ------------------------------------------------------------------------------------------------------------


def dir_bytes(path):
    return sum(p.stat().st_size for p in Path(path).rglob("*") if p.is_file())


def fixture_revision():
    h = hashlib.sha256()
    for name in ("scenarios.py", "harness.py"):
        h.update((Path(__file__).parent / name).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:12]


def git_head():
    try:
        return subprocess.run(
            ["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=30
        ).stdout.strip()
    except OSError:
        return None


def run_case(case, prior, keep=None, reader="snippets"):
    """Build one world, extract with both releases, assemble and score every arm. Returns result rows."""
    root = Path(tempfile.mkdtemp(prefix=f"pm-{case.split}-{case.scenario}-"))
    try:
        research, homes = build_world(case, root)
        perf = {}
        for label, src, cfg in (
            ("old", prior, homes["old"]),
            ("old_state", prior, homes["old_state"]),
            ("new", REPO, homes["new_state"]),
        ):
            cold = cli(src, cfg, "extract")
            warm = cli(src, cfg, "extract")
            paths = cli(src, cfg, "paths")
            # Legacy releases return 1 on a genuinely empty index (no path hits).
            empty = (cfg.parent / "work/sessions.jsonl").stat().st_size == 0 if not cold[2] and not warm[2] else False
            if cold[2] or warm[2] or (paths[2] and not (empty and paths[2] == 1 and "no pathhits" in paths[0])):
                raise RuntimeError(f"{label}: failed setup {cold[2]}, {warm[2]}, {paths[2]}")
            perf[label] = {
                "extract_cold_s": cold[1],
                "extract_warm_s": warm[1],
                "extract_rc": cold[2],
                "paths_rc": paths[2],
                "work_bytes": dir_bytes(cfg.parent / "work"),
            }
        contexts = build_contexts(case, research, homes, prior, perf, reader)
        rows = []
        for arm in ARMS:
            blocks, latency = contexts[arm]
            row = score(case, blocks)
            row.update(
                case=f"{case.scenario}-{case.split}",
                scenario=case.scenario,
                title=case.title,
                split=case.split,
                arm=arm,
                reader=reader,
                retrieval_s=round(latency, 4),
            )
            rows.append(row)
        if keep is not None:
            keep[f"{case.scenario}-{case.split}"] = {arm: contexts[arm][0] for arm in ARMS}
        return rows, perf
    finally:
        shutil.rmtree(root, ignore_errors=True)


def summarize(rows):
    out = {}
    for arm in ARMS:
        mine = [r for r in rows if r["arm"] == arm]
        recall = [r["fact_recall"] for r in mine if r["fact_recall"] is not None]
        cites = [r["citation_coverage"] for r in mine if r["citation_coverage"] is not None]
        out[arm] = {
            "cases": len(mine),
            "pass": sum(r["pass"] for r in mine),
            "fact_recall_mean": round(statistics.mean(recall), 3) if recall else None,
            "citation_coverage_mean": round(statistics.mean(cites), 3) if cites else None,
            "blockers": sum(bool(r["blockers"]) for r in mine),
            "stale_as_current": sum(r["stale_as_current"] for r in mine),
            "contaminated_cases": sum(bool(r["contamination"]) for r in mine),
            "context_chars_median": int(statistics.median(r["chars"] for r in mine)),
            "retrieval_s_median": round(statistics.median(r["retrieval_s"] for r in mine), 4),
        }
    return out


def environment():
    return {
        "os": platform.platform(),
        "python": platform.python_version(),
        "code_revision": git_head(),
        "prior_release": PRIOR,
        "fixture_revision": fixture_revision(),
    }

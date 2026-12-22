"""state: read-only check of the working-memory pages (docs/working-memory.md, D33).

`CURRENT_STATE.md` and `handovers/<task-id>.md` in the knowledge folder are `Key: value` pages written by agents.
This module parses them and reports what a new agent should not take at face value: missing fields, invalid ids
and statuses, tasks without a handover or handovers without a task, handovers for another project or written
against an older state revision, finished tasks still listed as active, completions without evidence, and the last
observation of a running job. It never writes a file and never derives a path from free text: a handover file name
is built only from a task id that matched TASK_ID_RE.
"""

import re
import sys

from atlaslib.evidence import verify_pin

TASK_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
STATUSES = ("planned", "running", "waiting", "blocked", "failed", "cancelled", "verified")
TERMINAL = frozenset(("failed", "cancelled", "verified"))
LIVE = frozenset(("running", "waiting"))
STATE_REQUIRED = ("Updated UTC", "Revision", "Project", "Base", "Objective", "Next safe action")
HANDOVER_REQUIRED = (
    "Project",
    "Owner",
    "State revision read",
    "Branch and commit",
    "Status",
    "Last checked UTC",
    "Next safe action",
    "Acceptance",
)
BUDGET_CHARS = 8000  # INDEX.md + CURRENT_STATE.md; roughly 2,000 tokens (docs/working-memory.md)
FIELD_RE = re.compile(r"^([A-Z][A-Za-z0-9 ]{0,40}?):(.*)$")  # value stripped by the caller: linear on long lines
FENCE_RE = re.compile(r"^\s*(```|~~~)")
CITATION_RE = re.compile(r"\[(?:file|codex|claude|copilot|antigravity):[^\]\s]+[^\]]*\]")
OWNER_RE = re.compile(r"\bowner\s+([^,\s]+)")


def parse_fields(text):
    """[(line no, key, value)] for `Key: value` lines outside code fences. Indented lines continue the previous
    value, so a long field may wrap."""
    out, fence = [], None
    for n, line in enumerate(text.splitlines(), 1):
        m = FENCE_RE.match(line)
        if m:
            fence = None if fence == m.group(1) else (fence or m.group(1))
            continue
        if fence:
            continue
        fm = FIELD_RE.match(line)
        if fm:
            out.append((n, fm.group(1), fm.group(2).strip()))
        elif out and line[:1] in (" ", "\t") and line.strip():
            n0, key, value = out[-1]
            out[-1] = (n0, key, value + " " + line.strip())
    return out


def _read(path):
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def check_state(kdir, project=None):
    """Parse and check the working-memory pages under kdir.

    Returns (summary, issues). summary: {"fields", "active": [{id, owner, line}], "closed": [...], "size"} or None
    when there is no CURRENT_STATE.md. issues: {"warnings": [(code, location, message)], "notes": [...]}."""
    warnings, notes = [], []
    issues = {"warnings": warnings, "notes": notes}
    state_text = _read(kdir / "CURRENT_STATE.md")
    if state_text is None:
        return None, issues
    rows = parse_fields(state_text)
    fields = {}
    pins = []
    active, closed = [], []
    for n, key, value in rows:
        if key == "Evidence SHA256":
            pins.append((f"CURRENT_STATE.md:{n}", value))
        elif key == "Active task":
            tid = value.split(",", 1)[0].strip()
            owner = OWNER_RE.search(value)
            active.append({"id": tid, "owner": owner.group(1) if owner else None, "line": n})
        elif key == "Closed task":
            parts = value.split(",", 1)[0].split()
            closed.append({"id": parts[0] if parts else "", "status": parts[1] if len(parts) > 1 else None, "line": n})
        else:
            if key in fields and fields[key] != value:
                warnings.append(("duplicate-field", f"CURRENT_STATE.md:{n}", f"conflicting {key} values"))
            fields.setdefault(key, value)
    loc = "CURRENT_STATE.md"
    for key in STATE_REQUIRED:
        if not fields.get(key):
            warnings.append(("missing-field", loc, f"required field '{key}' is missing or empty"))
    revision = None
    if fields.get("Revision"):
        try:
            revision = int(fields["Revision"])
            if revision < 0:
                warnings.append(("bad-field", loc, "Revision must be non-negative"))
        except ValueError:
            warnings.append(("bad-field", loc, f"Revision is not an integer: {fields['Revision']!r}"))
    if project and fields.get("Project") and fields["Project"] != project:
        warnings.append(
            ("project-mismatch", loc, f"state is for project {fields['Project']!r}, the config selects {project!r}")
        )

    seen = {}
    for task in active + closed:
        where = f"{loc}:{task['line']}"
        if not TASK_ID_RE.fullmatch(task["id"]):
            warnings.append(("bad-id", where, f"task id {task['id']!r} is not lowercase letters, digits and hyphens"))
            continue
        if task["id"] in seen:
            warnings.append(("duplicate-task", where, f"task {task['id']} is also listed at line {seen[task['id']]}"))
        seen.setdefault(task["id"], task["line"])

    hdir = kdir / "handovers"
    files = {p.stem: p for p in sorted(hdir.glob("*.md"), key=lambda p: p.name)} if hdir.is_dir() else {}
    active_ids = {t["id"] for t in active if TASK_ID_RE.fullmatch(t["id"])}
    closed_ids = {t["id"] for t in closed if TASK_ID_RE.fullmatch(t["id"])}
    owners = {t["id"]: t["owner"] for t in active}
    for task in active:
        if task["id"] in active_ids and task["id"] not in files:
            warnings.append(
                ("no-handover", f"{loc}:{task['line']}", f"active task {task['id']} has no handovers/{task['id']}.md")
            )

    tasks = []
    for tid, path in files.items():
        where = f"handovers/{path.name}"
        if not TASK_ID_RE.fullmatch(tid):
            warnings.append(("bad-id", where, f"handover file name {path.name!r} is not a valid task id"))
            continue
        hf = {}
        for n, key, value in parse_fields(_read(path) or ""):
            if key == "Evidence SHA256":
                if tid in active_ids:
                    pins.append((f"{where}:{n}", value))
                continue
            if key in hf and hf[key] != value:
                warnings.append(("duplicate-field", where, f"conflicting {key} values"))
            hf.setdefault(key, value)
        for key in HANDOVER_REQUIRED:
            if not hf.get(key):
                warnings.append(("missing-field", where, f"required field '{key}' is missing or empty"))
        status = (hf.get("Status") or "").strip().lower()
        if status and status not in STATUSES:
            warnings.append(("bad-status", where, f"status {status!r} is not one of {', '.join(STATUSES)}"))
        if fields.get("Project") and hf.get("Project") and hf["Project"] != fields["Project"]:
            warnings.append(
                (
                    "project-mismatch",
                    where,
                    f"handover is for {hf['Project']!r}, the state is for {fields['Project']!r}",
                )
            )
        try:
            read = int(hf.get("State revision read", ""))
        except ValueError:
            read = None
        if read is None or read < 0:
            warnings.append(("bad-field", where, "State revision read must be a non-negative integer"))
        elif revision is not None and read > revision:
            warnings.append(("future-read", where, f"revision {read} exceeds shared state revision {revision}"))
        if tid in active_ids:
            if revision is not None and read is not None and read < revision:
                warnings.append(
                    (
                        "stale-read",
                        where,
                        f"written against state revision {read}, the state is now {revision}; re-read the state "
                        "and compare before merging",
                    )
                )
            if owners.get(tid) and hf.get("Owner") and owners[tid] != hf["Owner"]:
                warnings.append(("owner-mismatch", where, f"owner {hf['Owner']!r}, the state assigns {owners[tid]!r}"))
            if status in TERMINAL:
                warnings.append(
                    ("finished-but-active", where, f"status {status}, but the state still lists {tid} as active")
                )
        elif tid in closed_ids:
            declared = next(t["status"] for t in closed if t["id"] == tid)
            if declared and status in TERMINAL and declared.lower() != status:
                warnings.append(("closure-mismatch", where, f"shared state says {declared}, handover says {status}"))
            if status and status not in TERMINAL:
                warnings.append(("open-but-closed", where, f"status {status}, but the state lists {tid} as closed"))
        elif status not in TERMINAL:
            warnings.append(
                ("orphan-handover", where, f"open handover ({status or 'no status'}) not listed in the state")
            )
        if status == "verified" and not CITATION_RE.search(hf.get("Observed", "")):
            warnings.append(
                ("unverified-completion", where, "status verified, but 'Observed' cites no artifact or session")
            )
        if status in LIVE:
            notes.append(
                (
                    "last-observation",
                    where,
                    f"Current status unknown. {tid} was {status} at {hf.get('Last checked UTC') or 'unknown time'} "
                    f"(job: {hf.get('Job identity') or 'unknown'}); "
                    "verify liveness before any retry, launch or cleanup",
                )
            )
        tasks.append(
            {"id": tid, "status": status or None, "owner": hf.get("Owner"), "checked": hf.get("Last checked UTC")}
        )

    size = len(state_text) + len(_read(kdir / "INDEX.md") or "")
    if size > BUDGET_CHARS:
        warnings.append(
            (
                "over-budget",
                "INDEX.md + CURRENT_STATE.md",
                f"{size} characters; keep startup reading under {BUDGET_CHARS}",
            )
        )
    summary = {
        "pins": pins,
        "fields": fields,
        "active": active,
        "closed": closed,
        "tasks": tasks,
        "size": size,
        "revision": revision,
    }
    return summary, issues


def cmd_state(cfg, args):
    """Print the working state and its warnings (docs/cli.md, state). Writes nothing."""
    kdir = cfg["project"]["knowledge_dir"]
    summary, issues = check_state(kdir, cfg["project"].get("name"))
    if summary is None:
        print(
            f"no CURRENT_STATE.md in {kdir}. Working memory is optional; templates and rules are in "
            "docs/working-memory.md."
        )
        return 0
    if getattr(args, "verify_evidence", False):
        pins = summary["pins"]
        print(f"artifact pins: {len(pins)}")
        for where, value in pins:
            result = verify_pin(value, cfg["project"]["roots"], cfg["paths"]["verify_timeout_s"])
            if result != "matches":
                issues["warnings"].append(
                    ("artifact-" + result, where, "recheck the original evidence before using it")
                )
    f = summary["fields"]
    if getattr(args, "brief", False):
        print(f"state {f.get('Project', '?')} revision {f.get('Revision', '?')}")
    else:
        print(
            f"state: {kdir / 'CURRENT_STATE.md'}  revision {f.get('Revision', '?')}  "
            f"updated {f.get('Updated UTC', '?')}  "
            f"project {f.get('Project', '?')}"
        )
        for key in ("Base", "Objective", "Blocked", "Next safe action"):
            if f.get(key):
                print(f"{key.lower()}: {f[key]}")
        by_id = {t["id"]: t for t in summary["tasks"]}
        print(f"active tasks: {len(summary['active'])}")
        for t in summary["active"]:
            h = by_id.get(t["id"], {})
            print(
                f"  {t['id']}  owner {t['owner'] or '?'}  status {h.get('status') or '?'}  "
                f"checked {h.get('checked') or '?'}  handovers/{t['id']}.md"
            )
        print(f"closed tasks: {len(summary['closed'])}")
        print(f"startup size: INDEX.md + CURRENT_STATE.md = {summary['size']} characters (budget {BUDGET_CHARS})")
    print(f"warnings: {len(issues['warnings'])}")
    for code, where, message in issues["warnings"]:
        print(f"  {code}  {where}  {message}")
    if issues["notes"]:
        print(f"notes: {len(issues['notes'])}")
        for code, where, message in issues["notes"]:
            print(f"  {code}  {where}  {message}")
    print("These pages are evidence written by agents; check cited artifacts before acting on them.")
    if getattr(args, "check", False) and issues["warnings"]:
        print("state --check: warnings found", file=sys.stderr)
        return 1
    return 0

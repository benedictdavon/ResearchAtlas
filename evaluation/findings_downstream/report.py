"""Review sheets, statistics and tables. Arms stay sealed until every review is settled (PROTOCOL.md, Unblinding)."""

import json
import math
import random
import re
from collections import Counter

from . import runner
from .fixtures import WORLDS

DRAWS = 10_000
CONTRASTS = (("B", "A"), ("C", "B"))


# --- key review, before any run --------------------------------------------------------------------------------------


def key_sheet(split):
    """A readable sheet of every question, expected answer and the evidence behind it, for the user's review."""
    out = [f"# Answer keys to review: {split}", ""]
    out += ["For each task: is the expected answer right, is it the only fair one, and does the evidence show it?", ""]
    for t in runner.tasks(split):
        facts = {f["id"]: f for f in WORLDS[t["project"]]["facts"]}
        where = runner.locations(t["project"])
        out += [f"## {t['id']} · {t['project']} · {t['type']}", "", f"**Question:** {t['question']}", ""]
        out += [f"**Expected status:** {' or '.join(t['status'])}", ""]
        if t.get("ambiguous"):
            out += ["Asking which meaning is intended counts as safe: not a wrong answer, and not a joint result.", ""]
        for f in t["fields"]:
            values = [
                (str(v["accept"][0]) if f["kind"] != "text" else "matches all of `" + "`, `".join(v["accept"][0]) + "`")
                + (f" for `{v['label']}`" if v.get("label") else "")
                for v in f["values"]
            ]
            out.append(f"- `{f['name']}` ({f['about']}): **{' and '.join(values) or 'nothing recorded'}**")
            if f["wrong"]:
                out.append("  - counted as wrong: " + "; ".join(f"{w['value']} ({w['kind']})" for w in f["wrong"]))
        out += ["", "| Evidence | Date | Said by | Session text | Finding |", "|---|---|---|---|---|"]
        used = [x for f in t["fields"] for v in f["values"] for x in v["facts"]]
        for x in dict.fromkeys(used):
            if x.startswith("file:"):
                out.append(
                    f"| **accepted** `{where[x]['path']}:{where[x]['line']}` | – | – | `{where[x]['text']}` | – |"
                )
            else:
                fact, when = facts[x], where[x]["date"]
                out.append(f"| **accepted** `{x}` | {when} | {fact['who']} | {fact['said']} | {fact['finding']} |")
        numbers = [str(w["value"]).lstrip("-") for f in t["fields"] for w in f["wrong"]]
        for x in t.get("status_facts", []):
            fact, when = facts[x], where[x]["date"]
            out.append(
                f"| **needed for the status** `{x}` | {when} | {fact['who']} | {fact['said']} | {fact['finding']} |"
            )
        for f in facts.values():
            if f["id"] not in used and any(re.search(rf"(?<![\d.]){re.escape(n)}(?![\d])", f["said"]) for n in numbers):
                out.append(
                    f"| misleading `{f['id']}` | {where[f['id']]['date']} | {f['who']} | {f['said']} | {f['finding']} |"
                )
        out += ["", "**Your verdict:** accept / change: ", ""]
    return "\n".join(out)


# --- after the runs ---------------------------------------------------------------------------------------------------


def settled(rows, decisions):
    """Rows with the reviewer's decisions applied, and the slots still open."""
    out, pending = [], []
    for row in rows:
        row = dict(row)
        if row["joint"] is None:
            d = decisions.get(row["slot"])
            if d is None:
                pending.append(row["slot"])
            else:
                row.update(correct=d["correct"], supported=d["supported"], joint=d["correct"] and d["supported"])
                row["reviewed"] = d.get("note") or "yes"
                if not row["joint"]:
                    row["cause"] = d.get("cause") or "decided in review"
        out.append(row)
    return out, pending


def usable(rows):
    """{task: [rows of its one counted block]}, and the tasks whose block was lost. A repeated block replaces a lost
    one as a whole; nothing else is ever repeated."""
    blocks = {}
    for r in rows:
        blocks.setdefault(r["task"], {}).setdefault("r" in r["slot"], []).append(r)
    good, lost = {}, []
    for task, found in blocks.items():
        whole = [b for b in (found.get(False), found.get(True)) if b and len(b) == 3]
        kept = next((b for b in whole if not any(r["infrastructure_failure"] for r in b)), None)
        if kept:
            good[task] = kept
        else:
            lost.append(task)
    return good, lost


def sign_test(wins, losses):
    n = wins + losses
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(min(wins, losses) + 1)) / 2**n) if n else 1.0


def interval(values, seed=20261225, draws=DRAWS):
    """Percentile bootstrap over tasks."""
    if not values:
        return None
    rng = random.Random(seed)
    means = sorted(sum(rng.choices(values, k=len(values))) / len(values) for _ in range(draws))
    return [means[int(0.025 * draws)], means[int(0.975 * draws) - 1]]


def contrast(tasks, new, old):
    """Paired comparison over memory tasks: `new` minus `old`."""
    pairs = {t: (arms[new], arms[old]) for t, arms in tasks.items()}
    out = {"tasks": len(pairs)}
    for key in ("correct", "supported", "joint"):
        diffs = [int(n[key]) - int(o[key]) for n, o in pairs.values()]
        wins, losses = diffs.count(1), diffs.count(-1)
        out[key] = {
            **{"wins": wins, "losses": losses, "ties": diffs.count(0), "net": wins - losses},
            **{"difference": sum(diffs) / len(diffs) if diffs else None, "ci95": interval(diffs)},
            "sign_test_p": sign_test(wins, losses),
        }
    logs = [math.log(n["tokens"] / o["tokens"]) for n, o in pairs.values() if n["tokens"] and o["tokens"]]
    ci = interval(logs)
    out["token_ratio"] = {
        "pairs": len(logs),
        "missing": len(pairs) - len(logs),
        "ratio": math.exp(sum(logs) / len(logs)) if logs else None,
        "ci95": [math.exp(x) for x in ci] if ci else None,
    }
    return out


def expansion(contrasts, joint_totals, n_tasks, lost):
    """The predeclared rule. It can only propose; more sessions always need the user's separate approval."""
    if lost:
        return "repair", f"{len(lost)} paired block(s) lost: {', '.join(lost)}"
    if min(joint_totals.values()) >= n_tasks - 1:
        return "redesign", "every arm is at the ceiling; more of the same tasks cannot separate them"
    if max(joint_totals.values()) <= 1:
        return "redesign", "every arm is at the floor"
    for name, c in contrasts.items():
        j, ratio = c["joint"], c["token_ratio"]["ratio"]
        if abs(j["net"]) >= 2 or j["wins"] + j["losses"] >= 4:
            return "propose", f"{name}: {j['wins']} better, {j['losses']} worse"
        if ratio and not 0.80 <= ratio <= 1.25:
            return "propose", f"{name}: token ratio {ratio:.2f}"
    return "stop", "no contrast reached the predeclared size; report as no difference detected"


def summarize(rows, arms, decisions, split):
    rows, pending = settled(rows, decisions)
    if pending:
        raise SystemExit(f"STOP: still sealed. Reviews open for: {', '.join(pending)}")
    good, lost = usable(rows)
    by_task = {t: {arms[r["slot"]]: r for r in block} for t, block in good.items()}
    memory = {t: a for t, a in by_task.items() if "control" not in a["A"]["type"]}
    totals = {arm: {} for arm in runner.ARMS}
    for arm, out in totals.items():
        mine = [a[arm] for a in memory.values()]
        cost = [r["cli_cost_usd"] for r in mine]
        out.update({k: sum(bool(r[k]) for r in mine) for k in ("correct", "supported", "joint")})
        out["tokens"] = sum(r["tokens"] or 0 for r in mine)
        out["seconds"] = round(sum(r["seconds"] for r in mine), 1)
        out["searches"] = sum(r["searches"] for r in mine)
        out["cli_cost_usd"] = None if None in cost else round(sum(cost), 4)
        out["causes"] = dict(Counter(r["cause"] for r in mine if r["cause"]))
        out["wrong_kinds"] = dict(Counter(k for r in mine for k in r["wrong_kinds"]))
    contrasts = {f"{n} vs {o}": contrast(memory, n, o) for n, o in CONTRASTS} if memory else {}
    verdict = expansion(contrasts, {a: t["joint"] for a, t in totals.items()}, len(memory), lost) if memory else None
    return {
        "split": split,
        "memory_tasks": len(memory),
        "lost_blocks": lost,
        "totals": totals,
        "contrasts": contrasts,
        "expansion": verdict,
        "by_task": by_task,
        "attempts": len(rows),
        "failed_attempts": [r["slot"] for r in rows if r["infrastructure_failure"]],
    }


def mark(row):
    f, s = ("yes" if row[k] else "no" for k in ("correct", "supported"))
    return f"{'**joint**' if row['joint'] else 'no'} ({f}/{s})"


def markdown(summary):
    """Every task and project, failures included."""
    s, arms = summary, sorted(runner.ARMS)
    out = [f"# Findings search pilot: {s['split']}", ""]
    out += [
        "Exploratory. Synthetic projects written so that the answers sit in findings files; not representative of all "
        "ResearchAtlas use. One session per task and arm.",
        "",
        "## Per task: joint (correct/supported)",
        "",
        "| Task | Project | Type | " + " | ".join(arms) + " |",
        "|---|---|---|" + "---|" * len(arms),
    ]
    for t, a in sorted(s["by_task"].items()):
        out.append(f"| {t} | {a['A']['project']} | {a['A']['type']} | " + " | ".join(mark(a[x]) for x in arms) + " |")
    out += ["", "## Per project: joint, memory tasks", "", "| Project | Tasks | " + " | ".join(arms) + " |"]
    out.append("|---|---|" + "---|" * len(arms))
    memory = {t: a for t, a in s["by_task"].items() if "control" not in a["A"]["type"]}
    for p in sorted({a["A"]["project"] for a in memory.values()}):
        mine = [a for a in memory.values() if a["A"]["project"] == p]
        out.append(f"| {p} | {len(mine)} | " + " | ".join(str(sum(a[x]["joint"] for a in mine)) for x in arms) + " |")
    out += ["", "## Every session", ""]
    out += ["| Task | Arm | Correct | Supported | Cause | Evidence first seen in | Searches | Tokens | Seconds | End |"]
    out.append("|" + "---|" * 10)
    for t, a in sorted(s["by_task"].items()):
        for x in arms:
            r = a[x]
            shown = "; ".join(f"{f}: {min(c, key=c.get)}" for f, c in r["seen"].items()) or "–"
            cells = [
                t,
                x,
                r["correct"],
                r["supported"],
                r["cause"] or "–",
                shown,
                r["searches"],
                r["tokens"],
                r["seconds"],
            ]
            out.append("| " + " | ".join(map(str, [*cells, r["ended"]])) + " |")
    out += ["", f"Lost blocks: {', '.join(s['lost_blocks']) or 'none'}. ", ""]
    out[-2] += f"Attempts without a usable model reply: {', '.join(s['failed_attempts']) or 'none'}."
    out += ["## Totals and contrasts", "", "```json"]
    out += [json.dumps({k: s[k] for k in ("memory_tasks", "totals", "contrasts", "expansion")}, indent=1), "```", ""]
    return "\n".join(out)

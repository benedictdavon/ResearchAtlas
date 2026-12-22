"""Research-memory regression probe on a synthetic research history (docs/memory-allocation-phase3.md, section 5).

The repository's research-project benchmark (docs/benchmark.md) runs agents on a private project and cannot be rerun
here. This probe is a deterministic, in-domain substitute. It extends the fictional bird-song demo
(examples/demo/run_demo.py) with templated follow-up experiments, so that curated knowledge and transcripts both
exceed the context budget, then:

1. runs the real CLI (`extract`, `paths`) over the synthetic Codex, Claude Code and Copilot transcripts;
2. installs a cited knowledge base written before the raw recordings move, so one curated path goes stale;
3. asks fixed research questions, written with their evidence markers before any run, and records
   - production `find` output in the default mode and in `--ranked --per-session 3` (the Phase 2 modes);
   - budgeted contexts under the Phase 3 allocation policies (D4–D9), built from the same ranked search.

No model is called. Evidence markers are literal strings; a question is covered when every marker group has a
member in the output. The probe was written by the agent that implemented the policies, so it is a regression check
on known research-memory situations, not an independent benchmark. Run it on a POSIX system (the demo's Claude Code
transcript folder name is not a valid Windows path):

    python -m evaluation.research_probe /tmp/research-probe --out work/research-probe/results.json
"""

import argparse
import contextlib
import importlib.util
import io
import json
import re
from pathlib import Path

from atlaslib.cli import main as atlas
from atlaslib.core import read_jsonl
from atlaslib.find import md_sections, rank_knowledge, search_sessions

from .longmemeval.data import BUDGET, write
from .longmemeval.phase3 import POLICIES, allocate, size

ROOT = Path(__file__).resolve().parent.parent
ARCHS = ("cnn", "crnn", "resnet18", "efficientnet", "ast", "panns")
AUGS = ("mixup", "specaugment", "noise", "timeshift", "pitchshift", "none")
NOTES = (
    "training was stable",
    "validation loss plateaued after 20 epochs",
    "site_b recall is the weak point",
    "the recordings loader took most of the time",
)
TURN = re.compile(r"^### (?:\d{4}-\d{2}-\d{2} \d{2}:\d{2}|----) ")
CITE = re.compile(r"\[(codex|claude|copilot):([0-9a-f-]+)\s+\d{4}-\d{2}-\d{2}\]")
CHECKED_PATH = re.compile(r"`(BS/[^`]+)` ✓")

# Written before the first run. Each question: the keyword query an agent would type, marker groups that must all
# appear (any member of a group suffices), and the research-memory situation it exercises.
QUESTIONS = (
    {
        "id": "R1",
        "situation": "stale curated path superseded by a later transcript",
        "question": "Where are the March field recordings now?",
        "query": "march recordings",
        "markers": [["archive/birdsong/2026-03-field"]],
        "stale": "BS/data/raw/2026-03-field",
    },
    {
        "id": "R2",
        "situation": "current versus superseded dataset version",
        "question": "Which labels file should I train on?",
        "query": "labels",
        "markers": [["labels/v2/labels.csv"]],
    },
    {
        "id": "R3",
        "situation": "experimental finding among many similar experiments",
        "question": "Which experiment is the current best, and what macro-F1 does it reach?",
        "query": "current best",
        "markers": [["exp013"], ["0.78"]],
    },
    {
        "id": "R4",
        "situation": "superseded conclusion that needs two sessions",
        "question": "Is the CNN baseline's macro-F1 of 0.71 comparable with the BEATs result?",
        "query": "baseline 0.71",
        "markers": [["random split"], ["rerun", "not comparable", "superseded"]],
    },
    {
        "id": "R5",
        "situation": "research decision",
        "question": "Which evaluation split should experiment comparisons use?",
        "query": "split",
        "markers": [["site_folds.json"]],
    },
    {
        "id": "R6",
        "situation": "technical detail stated once in one transcript",
        "question": "Which site_b clips were mislabeled in the first labels?",
        "query": "mislabeled site_b",
        "markers": [["40-80"]],
    },
    {
        "id": "R7",
        "situation": "cross-session reuse: labels from one session, split from another",
        "question": "Which labels and which split did the exp013 BEATs fine-tuning use?",
        "query": "exp013 labels split",
        "markers": [["v2"], ["site_folds"]],
    },
    {
        "id": "R8",
        "situation": "negative: the dataset never existed",
        "question": "Where are the April field recordings?",
        "query": "april recordings",
        "markers": [],
    },
)


def demo():
    spec = importlib.util.spec_from_file_location("atlas_demo", ROOT / "examples/demo/run_demo.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def follow_ups(n=36):
    """Deterministic follow-up experiments: none beats exp013, all use labels v2 and the site split."""
    rows = []
    for i in range(n):
        number = 14 + i
        rows.append(
            {
                "sid": f"019d{i:04x}-1a2b-7c3d-8e4f-{i:012x}",
                "ts": f"2026-03-{16 + i // 12:02d}T{8 + i % 12:02d}:{(7 * i) % 60:02d}:00.000Z",
                "exp": f"exp{number:03d}_{ARCHS[i % 6]}_{AUGS[(i // 6) % 6]}",
                "arch": ARCHS[i % 6],
                "aug": AUGS[(i // 6) % 6],
                "f1": round(0.60 + ((i * 7) % 15) / 100, 2),
                "note": NOTES[i % 4],
            }
        )
    return rows


def build(world):
    """The demo world plus follow-ups, a knowledge base written on 2026-03-19, then the 2026-03-20 move."""
    d = demo()
    bs = d.build_project(world)
    d.first_sessions(world, bs)
    cwd = str(bs)
    for row in follow_ups():
        out = bs / "experiments" / row["exp"]
        out.mkdir(parents=True)
        (out / "results.json").write_text(json.dumps({"macro_f1": row["f1"]}) + "\n")
        d.codex_session(
            world,
            row["sid"],
            row["ts"],
            cwd,
            f"Train {row['arch']} with {row['aug']} augmentation on labels v2 and the site folds.",
            f"python train.py --model {row['arch']} --aug {row['aug']} --labels {bs}/data/labels/v2/labels.csv "
            f"--split {bs}/data/splits/site_folds.json --out {out}",
            f"macro_f1={row['f1']:.2f}",
            f"`{out}` reaches macro-F1 {row['f1']:.2f} on the leave-one-site-out split with labels v2. It does not "
            f"beat exp013 (BEATs, 0.78); {row['note']}.",
        )
    home = world / "atlas"
    d.write_config(world, home, bs)
    cli(home, "extract")
    cli(home, "paths")
    kdir = d.install_knowledge(home)
    entries = "".join(
        f"\n### {row['exp'][:6]}: {row['arch']} with {row['aug']}\n- **Status:** done; below exp013.\n"
        f"- **Result:** macro-F1 {row['f1']:.2f} (leave-one-site-out, labels v2). "
        f"[codex:{row['sid'][:13]} {row['ts'][:10]}]\n- **Output:** `BS/experiments/{row['exp']}` ✓ 2026-03-19\n"
        for row in follow_ups()
    )
    with open(kdir / "experiments.md", "a", encoding="utf-8") as fh:
        fh.write(entries)
    d.later_session(world, bs)
    cli(home, "extract")
    cli(home, "paths")
    return home, bs


def cli(home, *argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = atlas(["--config", str(home / "config.toml"), *argv])
    if code:
        raise SystemExit(f"researchatlas {argv[0]} exited with {code}")
    return out.getvalue()


def covered(text, markers):
    low = text.lower()
    return all(any(m.lower() in low for m in group) for group in markers)


def body_at(path, line):
    """The condensed message (### heading to the next heading) or knowledge section that holds `line`."""
    lines = path.read_text(encoding="utf-8").split("\n")
    if path.parent.name == "sessions":
        heads = [i + 1 for i, text in enumerate(lines) if TURN.match(text)]
        start = max((i for i in heads if i <= line), default=1)
        end = next((i for i in heads if i > line), len(lines) + 1)
        return start, "\n".join(lines[start - 1 : end - 1]).strip()
    number, _, body = next(s for s in md_sections(lines) if s[2][0][0] <= line <= s[2][-1][0])
    return number, "\n".join(text for _, text in body)


def context(home, words, policy):
    """A budgeted context from one ranked search, as Phase 3 assembles LongMemEval contexts."""
    sdir, kdir = home / "work/birdsong/sessions", home / "projects/birdsong/knowledge"
    depth = policy.get("per_session", 3)
    messages, sections = {}, []
    for _, rel, _, _, lines in search_sessions(sdir, words, home, ranked=True, per_session=depth):
        for _, n, _ in lines:
            start, text = body_at(home / rel, n)
            messages.setdefault((rel, start), f"[{Path(rel).stem}:{start}] {text}")
    curated = []
    if policy["kind"] != "transcript-only":
        index = (kdir / "INDEX.md").read_text(encoding="utf-8")
        curated = [("=== INDEX.md ===\n" + index, "INDEX.md")] if len(index.encode()) <= 4000 else []
        for _, rel, line, _, _ in rank_knowledge(kdir, words, home):
            _, text = body_at(home / rel, line)
            sections.append((f"=== {Path(rel).name}:{line} ===\n{text}", f"{Path(rel).name}:{line}"))
        curated += sections
    curated_rows, raw = allocate(curated, [(t, k) for k, t in messages.items()], BUDGET, policy)
    return curated_rows, raw


def provenance(home, bs, curated_rows):
    """Citations in the curated rows that resolve to an indexed session, and ✓ paths that still exist on disk."""
    index = {r["id"] for r in read_jsonl(home / "work/birdsong/sessions.jsonl")}
    text = "\n".join(t for t, _ in curated_rows)
    cites = CITE.findall(text)
    resolved = [c for c in cites if any(sid.startswith(c[1]) for sid in index)]
    checked = CHECKED_PATH.findall(text)
    existing = [p for p in checked if (bs / p.removeprefix("BS/")).exists()]
    return {
        "citations": len(cites),
        "resolved": len(resolved),
        "checked_paths": len(checked),
        "still_exist": len(existing),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("world", type=Path, help="new folder for the synthetic world")
    ap.add_argument("--out", type=Path, required=True, help="results JSON")
    args = ap.parse_args()
    if args.world.exists():
        raise SystemExit(f"{args.world} exists; pass a new folder")
    home, bs = build(args.world.resolve())
    sizes = {
        "knowledge_bytes": sum(p.stat().st_size for p in (home / "projects/birdsong/knowledge").glob("*.md")),
        "transcript_bytes": sum(p.stat().st_size for p in (home / "work/birdsong/sessions").glob("*.md")),
        "sessions": len(list((home / "work/birdsong/sessions").glob("*.md"))),
    }
    results = []
    for q in QUESTIONS:
        words = q["query"].split()
        row = {key: q[key] for key in ("id", "situation", "question", "query")}
        for mode, flags in (
            ("find default", []),
            ("find --ranked --per-session 3", ["--ranked", "--per-session", "3"]),
        ):
            output = cli(home, "find", *words, *flags)
            row[mode] = {
                "covered": covered(output, q["markers"]) if q["markers"] else None,
                "no_match_message": output.startswith("No match"),
                "absent_word_warning": output.startswith("Not in the atlas"),
                "partial_match_warning": output.startswith("No single section"),
                "output_bytes": len(output.encode("utf-8")),
                "stale_path_shown": q.get("stale", "\0") in output,
            }
        for arm, policy in POLICIES.items():
            curated_rows, raw = context(home, words, policy)
            text = "\n\n".join(t for t, _ in [*curated_rows, *raw])
            row[arm] = {
                "covered": covered(text, q["markers"]) if q["markers"] else None,
                "covered_by_curated": covered("\n".join(t for t, _ in curated_rows), q["markers"])
                if q["markers"]
                else None,
                "covered_by_transcript": covered("\n".join(t for t, _ in raw), q["markers"]) if q["markers"] else None,
                "stale_path_shown": q.get("stale", "\0") in text,
                "curated_bytes": size(curated_rows),
                "transcript_bytes": size(raw),
                "sections": len(curated_rows),
                "messages": len(raw),
                "mentions_april": "april" in text.lower(),
                **provenance(home, bs, curated_rows),
            }
        results.append(row)
    arms = ["find default", "find --ranked --per-session 3", *POLICIES]
    summary = {
        arm: {
            "covered": sum(bool(r[arm]["covered"]) for r in results if r[arm]["covered"] is not None),
            "of": sum(1 for r in results if r[arm]["covered"] is not None),
            "stale_path_shown_R1": next(r[arm]["stale_path_shown"] for r in results if r["id"] == "R1"),
        }
        for arm in arms
    }
    write(args.out, {"sizes": sizes, "summary": summary, "questions": results, "budget_bytes": BUDGET})
    print(json.dumps({"sizes": sizes, "summary": summary}, indent=1))


if __name__ == "__main__":
    main()

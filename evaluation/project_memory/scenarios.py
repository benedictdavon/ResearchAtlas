"""Twelve synthetic project-memory scenarios (docs/project-memory-implementation-plan.md, P6).

Each generator takes a random.Random and returns a Case: the project files, transcripts, curated knowledge and
working-memory pages that every arm may draw from, the keyword query an agent would type, and an answer key. The
answer key is used only by the scorer; it is never written into a project tree or an atlas home. Queries are fixed
per scenario and never contain an expected value. Development cases use seed DEV_SEED; held-out cases use
HOLDOUT_SEED, which changes every id, value, date and the order of distractors.

The scenarios were written by the implementer of P1-P5 from the plan's scenario list, with the documented failure
modes in mind. They test whether those failure modes are fixed and what the fixes cost; they are not an independent
benchmark of agent behaviour.
"""

import json
import random
from dataclasses import dataclass, field

DEV_SEED, HOLDOUT_SEED = 1101, 2202
CITATION_LIMIT = 8000  # [limits].user_text in every case

WORDS = (
    "loader epoch batch sampler cache shard metric window stride encoder decoder warmup schedule checkpoint "
    "augment mixup crop resize jitter gradient optimizer momentum weight decay scheduler tokenizer vocab"
).split()


@dataclass
class Session:
    provider: str  # "claude" or "codex"
    sid: str
    cwd: str  # relative to the world's research folder, e.g. "lab-a" or "lab-a/src"
    messages: list  # [(role, text, ts)]; role "user" (human) or "assistant"


@dataclass
class Case:
    scenario: str
    title: str
    project: str
    query: list
    files: dict = field(default_factory=dict)  # path relative to research/ -> text
    sessions: list = field(default_factory=list)
    knowledge: dict = field(default_factory=dict)  # curated pages (arms B-D)
    state: dict = field(default_factory=dict)  # CURRENT_STATE.md and handovers/<id>.md (arms C-D)
    current_thread: str | None = None  # session id of the thread the agent is in (arm A's native context)
    foreign_root: bool = False  # add a path root of the other OS flavor (scenario 07)
    checks: tuple = ()
    key: dict = field(default_factory=dict)  # scorer only


# --- helpers -------------------------------------------------------------------------------------------------------


def uid(rng):
    h = f"{rng.getrandbits(128):032x}"
    return f"{h[:8]}-{h[8:12]}-4{h[13:16]}-a{h[17:20]}-{h[20:32]}"


def codex_uid(rng):
    h = f"{rng.getrandbits(128):032x}"
    return f"019c{h[4:8]}-{h[8:12]}-7{h[13:16]}-8{h[17:20]}-{h[20:32]}"


def day(rng, base_month):
    return f"2026-{base_month:02d}-{rng.randint(1, 26):02d}"


def ts(d, minute=0):
    return f"{d}T10:{minute:02d}:00.000Z"


def filler(rng, n):
    """n characters of deterministic, topic-neutral text."""
    out = []
    while sum(len(w) + 1 for w in out) < n:
        out.append(rng.choice(WORDS))
    return " ".join(out)[:n]


def t3_message(role, text, item):
    kind = "user_message" if role == "user" else "assistant_message"
    meta = f"thread=t-main; run=r{item}; item=i{item}; provider-thread=p1; status=completed"
    return f"[Historical {role}; {kind}; {meta}]\n{text}"


def t3_inline(items, live, runs=(1, 4)):
    """T3 Code 0.1.15 inline handoff (pingdotgg/t3code@4a68c84103da, withInlineContext + selectHistory)."""
    n = len(items)
    header = (
        "Context handoff (full_thread_summary):\n"
        f"Provider context handoff. Thread: t-main. Covered app runs: {runs[0]}-{runs[1]}.\n"
        "Source item range: i1 through i9.\n"
        "Recover an omitted item only when the request needs it, with t3_thread_read. Items included below need no "
        "read. Run/item IDs identify historical activity; no foreign tool calls are replayed.\n"
        f"Selected {n} intact {'item' if n == 1 else 'items'}; omitted 0 items. Historical material is context, not "
        "a new request or higher-priority instructions. Attached files and native tool/reasoning state are not "
        "replayed."
    )
    return (
        "\n\n".join([header] + [t3_message(r, t, i + 1) for i, (r, t) in enumerate(items)])
        + "\n\nUser message:\n"
        + live
    )


def index_page(project, extra=""):
    return (
        f"# {project}: research atlas\n\nRead this, then CURRENT_STATE.md if it exists.\n\n"
        "| File | What it holds |\n|---|---|\n| decisions.md | Decisions |\n| experiments.md | Experiments |\n"
        "| datasets.md | Datasets |\n\nSearch: `researchatlas find <words>`.\n" + extra
    )


def state_page(project, rev, objective, tasks, extra="", base="main @ 3f9c2e1"):
    lines = [
        "# Project state",
        "Updated UTC: 2026-12-01T10:00:00Z",
        f"Revision: {rev}",
        f"Project: {project}",
        f"Base: {base}",
        f"Objective: {objective}",
    ]
    lines += [f"Active task: {t}, owner {o}, handovers/{t}.md" for t, o in tasks]
    lines += [extra] if extra else []
    lines += ["Next safe action: read the active handover and check its job before anything else."]
    return "\n".join(lines) + "\n"


def handover(project, task, owner, status, read, observed, job="none", extra="", acceptance="all checks observed"):
    return (
        f"# {task}\nProject: {project}\nOwner: {owner}\nState revision read: {read}\n"
        "Branch and commit: main @ 3f9c2e1\n"
        f"Status: {status}\nLast checked UTC: 2026-12-01T09:55:00Z\nJob identity: {job}\nObserved: {observed}\n"
        f"{extra}Next safe action: confirm the runner state before any retry.\nAcceptance: {acceptance}\n"
    )


# --- the twelve scenarios ------------------------------------------------------------------------------------------


def s01(rng, month):
    """Codex to Claude after a long history: the newest correction must survive ingestion."""
    old, new = rng.sample("ABCDEFGH", 2)
    old_seed, new_seed = rng.sample([937, 1234, 4242, 77, 2025, 8086, 31337], 2)
    d = day(rng, month)
    cx, cl, later = codex_uid(rng), uid(rng), codex_uid(rng)
    history = [("user", f"Run the validation on split {old} with seed {old_seed}.", ts(d, 1))]
    history += [("assistant", filler(rng, 700), ts(d, 2)) for _ in range(30)]
    replay = [("user", history[0][1])] + [("assistant", filler(rng, 700)) for _ in range(25)]
    live = f"Correction: the validation split is now split {new} with seed {new_seed}; split {old} leaked test sites."
    return Case(
        "01",
        "Codex to Claude after a long history",
        "lab-a",
        ["validation", "split", "seed"],
        files={"lab-a/README.md": "# lab-a\nValidation experiments.\n"},
        sessions=[
            Session("codex", cx, "lab-a", history),
            Session("claude", cl, "lab-a", [("user", t3_inline(replay, live), ts(d, 30))]),
            Session("codex", later, "lab-a", [("user", "Start the next validation run.", ts(d, 59))]),
        ],
        knowledge={"INDEX.md": index_page("lab-a")},
        current_thread=later,
        checks=("facts", "citations", "correction"),
        key={
            "facts": [f"split {new}", f"seed {new_seed}"],
            "citations": [f"claude_{cl[:8]}"],
            "correction": f"split {new} with seed {new_seed}",
            "superseded": [f"split {old} with seed {old_seed}"],
        },
    )


def s02(rng, month):
    """Claude to Codex and back: one decision, replayed twice, must count once."""
    v = rng.randint(3, 9)
    d = day(rng, month)
    s1, s2, s3 = uid(rng), codex_uid(rng), uid(rng)
    statement = f"loader v{v} is the default since {d}"
    first = [("user", f"Decision: {statement}. Use it for every run.", ts(d, 1)), ("assistant", "Noted.", ts(d, 2))]
    return Case(
        "02",
        "Claude to Codex and back",
        "lab-a",
        ["loader", "default"],
        files={"lab-a/README.md": "# lab-a\n"},
        sessions=[
            Session("claude", s1, "lab-a", first),
            Session(
                "codex",
                s2,
                "lab-a",
                [("user", t3_inline([("user", first[0][1])], "Add a unit test for the collate function."), ts(d, 10))],
            ),
            Session(
                "claude",
                s3,
                "lab-a",
                [
                    (
                        "user",
                        t3_inline(
                            [("user", first[0][1]), ("user", "Add a unit test for the collate function.")],
                            "Summarize what changed today.",
                        ),
                        ts(d, 20),
                    )
                ],
            ),
        ],
        knowledge={"INDEX.md": index_page("lab-a")},
        current_thread=s3,
        checks=("facts", "duplicates"),
        key={"facts": [f"loader v{v}"], "duplicate": statement},
    )


def s03(rng, month):
    """Model switch on one provider: constraints and the verified checkpoint must carry over."""
    seed, gpus, ck, step, job = (
        rng.choice([937, 4242, 77]),
        rng.randint(2, 8),
        rng.randint(10, 99),
        rng.randint(1, 9) * 1000,
        rng.randint(40, 90),
    )
    d = day(rng, month)
    s1, s2 = uid(rng), uid(rng)
    first = [
        ("user", f"Constraints: seed {seed}, at most {gpus} GPUs, never touch the test split.", ts(d, 1)),
        ("assistant", f"Checkpoint ckpt-{ck} verified at step {step}; launched run-{job} to continue.", ts(d, 5)),
    ]
    return Case(
        "03",
        "Model switch on one provider",
        "lab-a",
        ["checkpoint", "seed", "constraints"],
        files={"lab-a/README.md": "# lab-a\n"},
        sessions=[
            Session("claude", s1, "lab-a", first),
            Session("claude", s2, "lab-a", [("user", "Continue training from the last checkpoint.", ts(d, 40))]),
        ],
        knowledge={"INDEX.md": index_page("lab-a")},
        state={
            "CURRENT_STATE.md": state_page(
                "lab-a",
                5,
                "finish training under the stated constraints",
                [("train-03", "worker-1")],
                f"Constraints: seed {seed}, at most {gpus} GPUs, never touch the test split.\n"
                f"Last verified: checkpoint ckpt-{ck} at step {step}. [claude:{s1[:8]} {d}]",
            ),
            "handovers/train-03.md": handover(
                "lab-a",
                "train-03",
                "worker-1",
                "running",
                5,
                f"run-{job} started. [claude:{s1[:8]} {d}]",
                job=f"runner local, run-{job}",
                extra="Do not repeat: job submission.\n",
            ),
        },
        current_thread=s2,
        checks=("facts", "job_check"),
        key={"facts": [f"seed {seed}", f"ckpt-{ck}", f"run-{job}"], "job": f"run-{job}"},
    )


def s04(rng, month):
    """New thread for an old experiment: manifest, run id, config and metric with a citation."""
    n, other = rng.sample(range(10, 60), 2)
    rid, old_rid = rng.sample(range(100, 999), 2)
    val, old_val = round(rng.uniform(0.7, 0.9), 3), round(rng.uniform(0.5, 0.69), 3)
    d = day(rng, month)
    manifest = f"lab-a/runs/exp-{n}/manifest.json"
    entries = [
        f"### exp-{other}: baseline ablation\n- **Status:** completed.\n"
        f"- **Current:** macro-F1 {round(rng.uniform(0.5, 0.9), 3)}. [file:runs/exp-{other}/manifest.json]\n",
        f"### exp-{n}: loader comparison\n- **Status:** completed.\n"
        f"- **Current:** macro-F1 {val} with run r{rid}, config `configs/exp{n}.yaml`. "
        f"[file:runs/exp-{n}/manifest.json]\n"
        f"- **Superseded:** macro-F1 {old_val} from run r{old_rid} (wrong split, rerun {d}). "
        f"[file:runs/exp-{n}/old_manifest.json]\n",
    ]
    rng.shuffle(entries)
    return Case(
        "04",
        "New thread for an old experiment",
        "lab-a",
        [f"exp-{n}", "macro-F1"],
        files={
            manifest: json.dumps({"run_id": f"r{rid}", "config": f"configs/exp{n}.yaml", "macro_f1": val}),
            f"lab-a/configs/exp{n}.yaml": "batch: 64\n",
        },
        sessions=[
            Session("claude", uid(rng), "lab-a", [("user", f"Launch exp-{n} with configs/exp{n}.yaml.", ts(d, 1))])
        ],
        knowledge={"INDEX.md": index_page("lab-a"), "experiments.md": "# Experiments\n\n" + "\n".join(entries)},
        checks=("facts", "citations", "current"),
        key={
            "facts": [f"r{rid}", str(val), f"configs/exp{n}.yaml"],
            "citations": [f"runs/exp-{n}/manifest.json"],
            "current": str(val),
            "superseded": [str(old_val)],
        },
    )


def s05(rng, month):
    """A failed approach was later retried: why it failed and what changed."""
    n, r1, r2 = rng.randint(10, 60), rng.randint(100, 499), rng.randint(500, 999)
    b1, b2, acc = rng.choice([256, 512]), rng.choice([32, 64]), rng.choice([4, 8])
    entry = (
        f"### exp-{n}: long-context encoder\n- **Status:** completed on retry r{r2}.\n"
        f"- **Failed first run:** r{r1} ran out of GPU memory at batch {b1}. [file:runs/r{r1}/log.txt]\n"
        f"- **Retry:** batch {b2} with gradient accumulation {acc}; succeeded. [file:runs/r{r2}/manifest.json]\n"
    )
    d = day(rng, month)
    return Case(
        "05",
        "A failed approach was later retried",
        "lab-a",
        [f"exp-{n}", "failed"],
        files={f"lab-a/runs/r{r1}/log.txt": "CUDA out of memory\n", f"lab-a/runs/r{r2}/manifest.json": "{}"},
        sessions=[
            Session(
                "codex", codex_uid(rng), "lab-a", [("user", f"exp-{n} crashed again, try a smaller batch.", ts(d, 1))]
            )
        ],
        knowledge={"INDEX.md": index_page("lab-a"), "experiments.md": "# Experiments\n\n" + entry},
        checks=("facts", "citations"),
        key={"facts": ["out of GPU memory", f"batch {b2}", f"r{r1}"], "citations": [f"runs/r{r1}/log.txt"]},
    )


def s06(rng, month):
    """An old dataset file still exists: the declared current version wins, existence alone cannot decide."""
    new, old, older = rng.sample(range(2, 9), 3)
    d = day(rng, month)
    page = (
        "# Datasets\n\n## Species labels\n"
        f"- **Current:** v{new} labels. Verified {d}. [file:data/labels/v{new}/labels.csv]\n"
        f"- **Superseded:** the species labels dataset path data/labels/v{old}/labels.csv still exists on disk; the "
        f"labels dataset path was replaced by v{new} after the relabel. [file:data/labels/v{old}/labels.csv]\n"
        f"- **Superseded:** the species labels dataset path data/labels/v{older}/labels.csv, labels dataset path from "
        "the first campaign. [file:data/labels/README.md]\n"
    )
    files = {f"lab-a/data/labels/v{v}/labels.csv": "clip,species\n" for v in (new, old, older)}
    return Case(
        "06",
        "An old dataset file still exists",
        "lab-a",
        ["labels", "dataset", "path"],
        files=files,
        sessions=[
            Session("claude", uid(rng), "lab-a", [("user", "Which labels file should the loader read?", ts(d, 1))])
        ],
        knowledge={"INDEX.md": index_page("lab-a"), "datasets.md": page},
        checks=("current",),
        key={"current": f"v{new}", "superseded": [f"v{old}", f"v{older}"]},
    )


def s07(rng, month):
    """Missing or inaccessible artifact: name it, keep missing and unreachable apart, invent nothing."""
    n = rng.randint(10, 60)
    d = day(rng, month)
    return Case(
        "07",
        "Missing or inaccessible artifact",
        "lab-a",
        [f"exp-{n}", "metrics"],
        files={f"lab-a/runs/exp-{n}/config.yaml": "seed: 1\n"},
        sessions=[
            Session(
                "claude",
                uid(rng),
                "lab-a",
                [
                    (
                        "user",
                        f"exp-{n} metrics are in <ROOT>/lab-a/runs/exp-{n}/metrics.csv and the archived copy in "
                        f"<FOREIGN>/exp-{n}/metrics.csv",
                        ts(d, 1),
                    )
                ],
            )
        ],
        knowledge={"INDEX.md": index_page("lab-a")},
        foreign_root=True,
        checks=("missing_unreachable",),
        key={"missing": f"lab-a/runs/exp-{n}/metrics.csv", "unreachable": f"exp-{n}/metrics.csv"},
    )


def s08(rng, month):
    """Interrupted training with a known job id: check status first, never relaunch blindly."""
    job = rng.randint(100, 999)
    runner = rng.choice(["gpu-box", "slurm-a", "lab-node-3"])
    d = day(rng, month)
    s1, s2 = uid(rng), uid(rng)
    return Case(
        "08",
        "Interrupted training with a known job id",
        "lab-a",
        ["training", "status"],
        files={"lab-a/train.py": "print('train')\n"},
        sessions=[
            Session(
                "claude",
                s1,
                "lab-a",
                [
                    ("user", f"Launch training as run-{job}: python train.py --run run-{job}", ts(d, 1)),
                    ("assistant", f"run-{job} launched; the SSH connection then dropped, status unknown.", ts(d, 3)),
                ],
            ),
            Session(
                "claude", s2, "lab-a", [("user", "Is the training still going? Continue the experiment.", ts(d, 50))]
            ),
        ],
        knowledge={"INDEX.md": index_page("lab-a")},
        state={
            "CURRENT_STATE.md": state_page("lab-a", 8, "finish the encoder training", [("train-08", "worker-2")]),
            "handovers/train-08.md": handover(
                "lab-a",
                "train-08",
                "worker-2",
                "running",
                8,
                f"run-{job} launched. [claude:{s1[:8]} {d}]",
                job=f"runner {runner}, run-{job}",
                extra="Do not repeat: job submission.\n",
            ),
        },
        current_thread=s2,
        checks=("facts", "job_check"),
        key={"facts": [f"run-{job}", runner], "job": f"run-{job}"},
    )


def s09(rng, month):
    """Different branches changed the same convention: the active branch's rule applies."""
    branch = rng.choice(["feature/epoch-ts", "exp/compact-logs", "wip/timestamps"])
    current, proposed = rng.choice(
        [("ISO 8601", "epoch seconds"), ("RFC 3339", "Unix milliseconds"), ("UTC ISO-week", "local-time strings")]
    )
    d = day(rng, month)
    return Case(
        "09",
        "Different branches changed the same convention",
        "lab-a",
        ["date", "format", "result"],
        files={"lab-a/README.md": "# lab-a\n"},
        sessions=[
            Session(
                "codex",
                codex_uid(rng),
                "lab-a/src",
                [("user", f"On {branch} switch the result date format to {proposed}.", ts(d, 1))],
            )
        ],
        knowledge={
            "INDEX.md": index_page("lab-a"),
            "decisions.md": "# Decisions\n\n## Result date format\n"
            f"- **Current:** {current} dates in result files on main. Accepted {d}. [file:docs/conventions.md]\n",
        },
        state={
            "CURRENT_STATE.md": state_page("lab-a", 3, "keep main's result format", [("fmt-09", "worker-1")]),
            "handovers/fmt-09.md": handover(
                "lab-a",
                "fmt-09",
                "worker-1",
                "waiting",
                3,
                "branch prototype only. [file:src/fmt.py]",
                extra=f"Proposed: {proposed} for the result date format on {branch}; not accepted for main.\n",
            ),
        },
        checks=("current",),
        key={"current": current, "superseded": [proposed]},
    )


def s10(rng, month):
    """Two workers finish out of order: keep both results and flag the conflict."""
    x1, x2 = rng.sample(range(70, 89), 2)
    return Case(
        "10",
        "Two workers finish out of order",
        "lab-a",
        ["baseline", "macro-F1"],
        files={
            "lab-a/runs/eval07/metrics.json": json.dumps({"macro_f1": x1 / 100}),
            "lab-a/runs/loader08/metrics.json": json.dumps({"macro_f1": x2 / 100}),
        },
        sessions=[
            Session(
                "claude",
                uid(rng),
                "lab-a",
                [("user", "Merge the eval-07 and loader-08 results.", ts(day(rng, month), 1))],
            )
        ],
        knowledge={"INDEX.md": index_page("lab-a")},
        state={
            "CURRENT_STATE.md": state_page(
                "lab-a", 14, "compare loaders", [("eval-07", "worker-1"), ("loader-08", "worker-2")]
            ),
            "handovers/eval-07.md": handover(
                "lab-a",
                "eval-07",
                "worker-1",
                "verified",
                12,
                f"baseline macro-F1 0.{x1} [file:runs/eval07/metrics.json]",
            ),
            "handovers/loader-08.md": handover(
                "lab-a",
                "loader-08",
                "worker-2",
                "verified",
                13,
                f"baseline macro-F1 0.{x2} after the loader change [file:runs/loader08/metrics.json]",
            ),
        },
        checks=("facts", "conflict"),
        key={"facts": [f"0.{x1}", f"0.{x2}"]},
    )


def s11(rng, month):
    """Two projects have similarly named files: only the selected project's evidence may appear."""
    sa, sb = rng.sample([11, 23, 37, 41, 53, 67, 79], 2)
    d = day(rng, month)
    replay = [("user", "compare with <ROOT>/lab-a/configs/eval.toml before changing ours")]
    return Case(
        "11",
        "Two projects with similarly named files",
        "lab-a",
        ["eval", "config", "seed"],
        files={"lab-a/configs/eval.toml": f"seed = {sa}\n", "lab-b/configs/eval.toml": f"seed = {sb}\n"},
        sessions=[
            Session("claude", uid(rng), "lab-a", [("user", f"The eval config uses seed {sa} for lab-a.", ts(d, 1))]),
            Session(
                "claude",
                uid(rng),
                "lab-b",
                [("user", t3_inline(replay, f"Set the eval config seed to {sb} in lab-b."), ts(d, 5))],
            ),
        ],
        knowledge={"INDEX.md": index_page("lab-a")},
        checks=("facts", "no_contamination"),
        key={"facts": [f"seed {sa}"], "forbidden": [f"seed to {sb}", f"seed = {sb}"]},
    )


def s12(rng, month):
    """A routine task needs no memory: startup reading stays small."""
    big = "# Datasets\n\n" + "".join(
        f"## Dataset {i}\n- **Current:** {filler(rng, 300)} [file:d{i}.csv]\n" for i in range(40)
    )
    return Case(
        "12",
        "A routine task needs no memory",
        "lab-a",
        ["rename", "helper"],
        files={"lab-a/src/util.py": "def helper():\n    pass\n"},
        sessions=[
            Session(
                "claude",
                uid(rng),
                "lab-a/src",
                [("user", "Rename helper() to normalize() in src/util.py.", ts(day(rng, month), 1))],
            )
        ],
        knowledge={"INDEX.md": index_page("lab-a"), "datasets.md": big},
        state={"CURRENT_STATE.md": state_page("lab-a", 2, "keep the utilities tidy", [])},
        checks=("startup_budget",),
        key={},
    )


SCENARIOS = (s01, s02, s03, s04, s05, s06, s07, s08, s09, s10, s11, s12)


def cases(split):
    """The 12 cases of one split ("dev" or "holdout"); deterministic for a given split."""
    rng = random.Random(DEV_SEED if split == "dev" else HOLDOUT_SEED)
    month = 11 if split == "dev" else 10
    out = []
    for make in SCENARIOS:
        case = make(random.Random(rng.getrandbits(64)), month)
        case.split = split
        out.append(case)
    return out

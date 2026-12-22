"""Data-only adapters for prepared public development cases from three workflows."""

import json
import re
from pathlib import Path

from evaluation.memory_experiments.observations import requested as requested_steps

from .controlled import _identifier, _unique_object

COHORT = "public-development"
CASE_ID = re.compile(r"^case-\d{3}$")
LME_TURN = re.compile(
    r"^\[(S\d{3,}\.\d+)\] (\d{4}-\d\d-\d\d \d\d:\d\d) (user|assistant): (.*)$",
    re.MULTILINE,
)


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=_unique_object)


def _check_dev_input(benchmark, directory, *, scoring=False):
    directory = Path(directory).resolve()
    if not directory.is_dir():
        raise ValueError(f"prepared development directory does not exist: {directory}")
    forbidden = ("holdout", "confirm", "unseen", "reserve")
    if any(word in part.casefold() for part in directory.parts for word in forbidden):
        raise ValueError("sealed holdout/confirmation inputs are not accepted")
    allowed = ("pilot", "dev", "s2") if benchmark == "longmemeval" else ("pilot", "dev")
    if directory.name not in allowed:
        raise ValueError(f"{benchmark} export expects a prepared development pilot or S directory")
    manifest_path = directory / "manifest.json"
    try:
        resolved_manifest = manifest_path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError("prepared development directory must contain a local manifest.json") from exc
    if (
        manifest_path.is_symlink()
        or not manifest_path.is_file()
        or resolved_manifest.parent != directory
        or resolved_manifest.name != "manifest.json"
    ):
        raise ValueError("prepared development directory must contain a local manifest.json")
    manifest = _read(manifest_path)
    if not isinstance(manifest, dict):
        raise ValueError("prepared manifest must be a JSON object")
    if benchmark == "longmemeval":
        if manifest.get("variant") not in (None, "s"):
            raise ValueError("LongMemEval export accepts only the S development sample")
        if manifest.get("case_manifest"):
            raise ValueError("LongMemEval case-manifest runs are not accepted as development inputs")
    cases = manifest.get("cases")
    if not isinstance(cases, list) or not cases or any(not isinstance(case, dict) for case in cases):
        raise ValueError("prepared manifest has no cases")
    names = [case.get("case") for case in cases]
    if any(not isinstance(name, str) or not CASE_ID.fullmatch(name) for name in names):
        raise ValueError("prepared manifest contains an invalid case directory")
    if len(names) != len(set(names)):
        raise ValueError("prepared manifest contains duplicate cases")
    if benchmark == "longmemeval":
        files = ("question.json", "contexts.json", "reference.json") if scoring else ("question.json", "contexts.json")
    elif benchmark == "amabench":
        files = ("case.json", "steps.json")
    else:
        files = ("case.json", "sessions.json")
    for name in names:
        case_dir = directory / name
        try:
            resolved_case = case_dir.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise ValueError(f"prepared case directory is unavailable: {name}") from exc
        if (
            case_dir.is_symlink()
            or not case_dir.is_dir()
            or resolved_case.parent != directory
            or resolved_case.name != name
        ):
            raise ValueError(f"prepared case must be a direct, non-linked child: {name}")
        for filename in files:
            path = case_dir / filename
            try:
                resolved_file = path.resolve(strict=True)
            except (OSError, RuntimeError) as exc:
                raise ValueError(f"prepared artifact is unavailable: {name}/{filename}") from exc
            if (
                path.is_symlink()
                or not path.is_file()
                or resolved_file.parent != resolved_case
                or resolved_file.name != filename
            ):
                raise ValueError(f"prepared artifact must be a regular file in its case: {name}/{filename}")
    return directory, cases


def _history(scope, history, evidence):
    return {"cohort": COHORT, "scope_id": scope, "history_id": history, "evidence": evidence}


def _query(scope, history, question, query):
    return {
        "cohort": COHORT,
        "scope_id": scope,
        "history_id": history,
        "question_id": _identifier(str(question), "question_id"),
        "query": query,
    }


def _longmemeval_inputs(directory, cases):
    histories, queries = [], []
    for item in cases:
        case = item["case"]
        base = directory / case
        question = _read(base / "question.json")
        context = _read(base / "contexts.json").get("B", {}).get("context")
        if not isinstance(context, str):
            raise ValueError(f"{case}: prepared LongMemEval B context is missing")
        matches = list(LME_TURN.finditer(context))
        if not matches:
            raise ValueError(f"{case}: no stable turn citations found in B context")
        evidence = []
        for order, match in enumerate(matches):
            end = matches[order + 1].start() if order + 1 < len(matches) else len(context)
            body = (match.group(4) + context[match.end() : end]).strip()
            if not body:
                raise ValueError(f"{case}: empty turn body for {match.group(1)}")
            evidence.append(
                {
                    "source_id": match.group(1),
                    "order": order,
                    "role": match.group(3),
                    "timestamp": match.group(2),
                    "text": body,
                }
            )
        scope, history = f"longmemeval-{case}", f"history-{case}"
        histories.append(_history(scope, history, evidence))
        query = question["text"]
        if question.get("date"):
            query = f"{question['date']}\n{query}"
        queries.append(_query(scope, history, item.get("id", case), query))
    return histories, queries


def _ama_step_text(step):
    return f"Step {step['turn_idx']}:\nAction: {step.get('action') or ''}\nObservation: {step.get('observation') or ''}"


def _amabench_inputs(directory, cases):
    histories, queries = [], []
    for item in cases:
        case = item["case"]
        base = directory / case
        info, steps = _read(base / "case.json"), _read(base / "steps.json")
        scope, history = f"amabench-{case}", f"history-{case}"
        evidence = [
            {
                "source_id": f"step-{step['turn_idx']}",
                "order": order,
                "role": "other",
                "text": _ama_step_text(step),
            }
            for order, step in enumerate(steps)
        ]
        histories.append(_history(scope, history, evidence))
        queries.extend(
            _query(scope, history, question["uuid"], question["text"]) for question in info.get("questions", [])
        )
    return histories, queries


def _split_memorycode(text, context):
    speakers = {context["mentor"]: "user", context["mentee"]: "assistant"}
    pattern = re.compile(r"^(" + "|".join(re.escape(name) for name in speakers) + r"):\s*", re.M)
    found, cuts = [], list(pattern.finditer(text))
    for number, match in enumerate(cuts):
        end = cuts[number + 1].start() if number + 1 < len(cuts) else len(text)
        body = text[match.end() : end].strip()
        if body:
            found.append((speakers[match.group(1)], body))
    return found or [("user", text.strip())]


def _memorycode_inputs(directory, cases):
    histories, queries = [], []
    for item in cases:
        case = item["case"]
        base = directory / case
        info, sessions = _read(base / "case.json"), _read(base / "sessions.json")
        scope, history, evidence = f"memorycode-{case}", f"history-{case}", []
        order = 0
        for session_index, text in enumerate(sessions):
            for turn_index, (role, body) in enumerate(_split_memorycode(text, info["context"])):
                evidence.append(
                    {
                        "source_id": f"session-{session_index + 1:03}-turn-{turn_index + 1:03}",
                        "order": order,
                        "role": role,
                        "speaker": info["context"]["mentor"] if role == "user" else info["context"]["mentee"],
                        "text": body,
                    }
                )
                order += 1
        histories.append(_history(scope, history, evidence))
        queries.extend(_query(scope, history, task["index"], task["text"]) for task in info.get("tasks", []))
    return histories, queries


def export_inputs(benchmark, input_dir):
    if benchmark not in ("longmemeval", "amabench", "memorycode"):
        raise ValueError(f"unsupported benchmark: {benchmark}")
    directory, cases = _check_dev_input(benchmark, input_dir)
    exporters = {
        "longmemeval": _longmemeval_inputs,
        "amabench": _amabench_inputs,
        "memorycode": _memorycode_inputs,
    }
    return exporters[benchmark](directory, cases)


def export_scoring(benchmark, input_dir):
    directory, cases = _check_dev_input(benchmark, input_dir, scoring=True)
    labels = {}
    if benchmark == "memorycode":
        for item in cases:
            info = _read(directory / item["case"] / "case.json")
            scope, history = f"memorycode-{item['case']}", f"history-{item['case']}"
            for task in info.get("tasks", []):
                labels[(scope, history, str(task["index"]))] = {
                    "scorable": False,
                    "expected_source_ids": None,
                    "diagnostic": "MemoryCode labels evaluate generated code, not annotated source turns",
                }
    elif benchmark == "longmemeval":
        for item in cases:
            case = item["case"]
            scope, history = f"longmemeval-{case}", f"history-{case}"
            reference = _read(directory / case / "reference.json")
            targets = reference.get("eligible_turns")
            if not isinstance(targets, list):
                raise ValueError(f"{case}: eligible_turns is missing from LongMemEval reference")
            question = str(item.get("id", case))
            labels[(scope, history, question)] = {
                "scorable": bool(targets),
                "expected_source_ids": sorted(set(targets)) if targets else None,
                "diagnostic": "LongMemEval eligible annotated turns",
            }
    elif benchmark == "amabench":
        for item in cases:
            case = item["case"]
            scope, history = f"amabench-{case}", f"history-{case}"
            info, steps = _read(directory / case / "case.json"), _read(directory / case / "steps.json")
            step_ids = {int(step["turn_idx"]): f"step-{step['turn_idx']}" for step in steps}
            for question in info.get("questions", []):
                requested = requested_steps(question["text"]) & step_ids.keys()
                targets = sorted(step_ids[number] for number in requested)
                labels[(scope, history, str(question["uuid"]))] = {
                    "scorable": bool(targets),
                    "expected_source_ids": targets or None,
                    "diagnostic": "AMA explicit step references in question only",
                }
    else:
        raise ValueError(f"unsupported benchmark: {benchmark}")
    return [
        {"scope_id": scope, "history_id": history, "question_id": question, **label}
        for (scope, history, question), label in sorted(labels.items())
    ]

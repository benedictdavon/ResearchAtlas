"""D44. Deterministic, read-only standing guidance derived from indexed provider USER sections."""

import hashlib
import json
import re
from collections import defaultdict

from atlaslib.instructions import indexed_user_sections

RULE_ID_RE = r"g-[0-9a-f]{16}"
REPLACE_RE = re.compile(
    rf"^\s*replace\s+(?:standing\s+rule\s+)?(?P<target>{RULE_ID_RE})(?:\s+with)?\s*:\s*(?P<text>.+)$", re.I
)
RETRACT_RE = re.compile(
    rf"^\s*(?:retract|withdraw|remove)\s+(?:standing\s+rule\s+)?(?P<target>{RULE_ID_RE})(?:\s*:\s*(?P<reason>.*))?$",
    re.I,
)
EXCEPTION_RE = re.compile(
    rf"^\s*exception(?:\s+to)?\s+(?:standing\s+rule\s+)?(?P<target>{RULE_ID_RE})\s+"
    r"(?:when|for)\s+(?P<condition>.+?)\s*:\s*(?P<text>.+)$",
    re.I,
)
TENTATIVE_RE = re.compile(r"^\s*tentative\s+standing(?:\s+instruction|\s+rule)?\s*:\s*(?P<text>.+)$", re.I)
TASK_RE = re.compile(r"^\s*(?:task[- ]local|this[- ]task[- ]only)\s*:\s*(?P<text>.+)$", re.I)
STANDING_RE = re.compile(
    r"^\s*(?:standing(?:\s+instruction|\s+rule)?(?:\s*\(project(?:-wide)?\))?|"
    r"project(?:-wide)?(?:\s+instruction|\s+rule)?)\s*:\s*(?P<text>.+)$",
    re.I,
)
PROJECT_SCOPE_RE = re.compile(
    r"\b(?:for this project|in this (?:project|repo(?:sitory)?|codebase)|project[- ]wide|"
    r"across this project|for (?:all )?future (?:tasks?|requests?))\b",
    re.I,
)
TASK_SCOPE_RE = re.compile(
    r"\b(?:for|in) (?:this|the current) "
    r"(?:task|request|change|patch|pull request|pr|commit|test|command|run|session)\b|"
    r"\b(?:for|in) (?:task|issue|ticket|pr|pull request|commit)\s+#?[\w.-]+\b|"
    r"\bfor (?:the )?(?:specific )?(?:task|issue|ticket|pr|pull request|commit)\s+[\"'][^\"']+[\"']|"
    r"\bfor this specific (?:task|request|change|patch|pr|pull request)\b|"
    r"\bthis time only\b|\bjust this once\b|"
    r"\bfor\s+(?:the\s+)?(?:(?:[\w.-]+|['\"][^'\"]+['\"])\s+){0,5}"
    r"(?:task|issue|ticket|pr|pull request|commit|change)\s+only\b",
    re.I,
)
NARROW_SCOPE_RE = re.compile(
    r"^\s*(?:for|when|only for|except for)\s+(?!this project\b|this repo\b|this repository\b|"
    r"this codebase\b|(?:all )?future (?:tasks?|requests?)\b)[^,;:]+[,;:]",
    re.I,
)
DIRECTIVE_RE = re.compile(
    r"^\s*(?:please\b|(?:can|could|would) you\b|i'd like you to\b|i need you to\b|"
    r"always\b|never\b|avoid\b|use\b|prefer\b|preserve\b|keep\b|ensure\b|"
    r"make sure\b|do not\b|don't\b|add\b|include\b|remove\b|delete\b|drop\b|start\b|stop\b|run\b|check\b|require\b|"
    r"remember\b|write\b|document\b|implement\b|create\b|fix\b|change\b|rename\b|follow\b|verify\b|"
    r"test\b|read\b|skip\b|replace\b|retract\b|withdraw\b|no longer\b|instead\b|"
    r"from now on\b|going forward\b|for this project\b|for this task\b|for all future tasks\b|"
    r"for (?!this project\b|this repo\b|this repository\b|this codebase\b)[^,;:]+[,;:]\s*(?:use|avoid|"
    r"prefer|keep|require|add|include|run|check|test|write|skip|never|always)\b|"
    r"in this (?:repo|repository|codebase)\b|"
    r"we should\b|you should\b|let's\b|i (?:prefer|generally prefer|expect|need|want|like)\b|"
    r"we (?:use|prefer|avoid|keep|require|want)\b|our project (?:uses|requires|prefers)\b|"
    r"(?:in general|generally|usually)\s+(?:prefer|use|avoid|keep|require)\b)|"
    r"\b(?:must|should|need to|want you to|i'd like|i would like|i prefer|i expect|always|never|avoid|prefer)\b",
    re.I,
)
EXCEPTION_START_RE = re.compile(r"^\s*(?:unless|except(?: when| for)?|only when)\b", re.I)
IMPLICIT_EXCEPTION_RE = re.compile(
    r"^\s*(?:except(?:\s+when|\s+for)?|unless|only when)\s+"
    r"(?P<condition>[^,;:]+)[,;:]\s*(?P<text>.+)$",
    re.I,
)
EXAMPLE_RE = re.compile(
    r"^\s*(?:example\s*:|example\s+(?:from|in|by)\s+(?:another|a different|the other)\b|"
    r"for example\b|e\.g\.(?:\s|$)|hypothetical\s*:)",
    re.I,
)
EXAMPLE_MARKER_RE = re.compile(r"\b(?:example|hypothetical)\s*:", re.I)
DIALOGUE_RE = re.compile(
    r"(?m)^\s*(?:(?:user|assistant|developer|system|human|copilot|codex|claude)"
    r"(?:\s+(?:message|response|text|instruction))?|"
    r"tool(?:\s+(?:output|result|call|content|response))?|"
    r"(?:browser|terminal|shell|function|file|transcript)\s+"
    r"(?:output|result|content|response|message|instruction))\s*:",
    re.I,
)
UNTRUSTED_CONTEXT_RE = re.compile(
    r"\b(?:for example|as an example|e\.g\.|quoted (?:text|prompt|message|dialogue|conversation|instructions)|"
    r"pasted (?:text|prompt|message|dialogue|conversation|instructions|context)|"
    r"copied (?:text|prompt|message|dialogue|conversation|instructions|context)|"
    r"(?:the )?(?:user|assistant|agent|author|speaker) (?:said|wrote|asked|replied)\b|"
    r"(?:someone|they|the document|the example) (?:said|wrote|asked|replied)\b|"
    r"(?:the )?(?:(?:old|previous|prior) )?(?:manual|document|guide|policy|readme|specification) "
    r"(?:says|said|states|stated|recommends|recommended|instructs|instructed|asks|asked)\b|"
    r"example\s+(?:from|in|by)\s+(?:another|a different|the other)\b)",
    re.I,
)
TRANSFER_RE = re.compile(
    r"(?:context handoff\s*\(|provider context handoff\.|historical material is context|"
    r"transferred context|previous conversation follows|replayed history|copied conversation|"
    r"T3 Code:\s*(?:the )?agent\b|sent this message, not the user|"
    r"(?:pasted|copied|quoted) (?:text|prompt|message|dialogue|conversation|instructions)|"
    r"(?:the )?(?:user|assistant|agent) said\s*:)",
    re.I,
)
ADVICE_QUESTION_RE = re.compile(r"^\s*(?:should|can|could|would)\s+(?:i|we)\b|\bshould we\b", re.I)
ANAPHORIC_CHANGE_RE = re.compile(
    r"^\s*(?:(?:from now on|going forward|now)[,;:]?\s+)?"
    r"(?:(?:i (?:want|need) you to|please)\s+)?(?:stop|avoid|don't|do not|no longer|quit)\s+"
    r"(?:(?:doing|using|adding|removing|use|do)\s+)?(?:that|this|it|them|those|so)\b",
    re.I,
)
AFFIX_RE = re.compile(
    r"^(?:(?:want you to|need you to|always|please)\s+)?"
    r"(?:(?P<action>start|begin|end|finish)\s+(?P<object>[^,;:]{1,100}?)|"
    r"(?P<subject>[^,;:]{1,100}?)\s+(?:must|should|shall)\s+(?P<verb>start|begin|end|finish))"
    r"\s+with\s+(?P<quote>[`'\"])(?P<value>[^\n]{1,128}?)(?P=quote)",
    re.I,
)
SENTENCE_RE = re.compile(r"(?<=[.!?])[\"'’”)]*\s+")
WORD_RE = re.compile(r"[^\W_]+(?:[+#][^\W_]+)*", re.UNICODE)
STOP_WORDS = frozenset(
    "a an and are as at be because been before being but by can could did do does doing done for from had has have "
    "having he her here hers him his how i if in into is it its just me more most my of on once only or our ours "
    "please same she should so than that the their theirs them then there these they this those through to too us "
    "very was we were what when where which while who why will with would you your yours all any each every future "
    "project repo repository codebase task current this now going forward generally usually always never must need "
    "should use using avoid ensure keep make sure add include start stop run check require remember prefer like want "
    "expect do not dont no longer instead rather".split()
)
NEGATION_RE = re.compile(r"\b(?:never|not|don't|dont|do not|avoid|no longer|without)\b", re.I)
GENERIC_CONTEXT_TOKENS = frozenset(
    "test tests file files function functions code project repository repo task request run session path result "
    "documentation doc docs change instruction rule command name names naming public private async simple safe "
    "generated new old default general specific existing current".split()
)
DOMAIN_ANCHORS = frozenset(
    "test tests function functions method methods class classes variable variables parameter parameters attribute "
    "attributes module modules import imports export exports output path paths file files comment comments "
    "configuration config command documentation docs name names encoding indentation format prefix suffix".split()
)
DOMAIN_QUALIFIERS = frozenset("unit integration smoke acceptance system browser api end-to-end e2e".split())
DOMAIN_KINDS = frozenset(
    "test function method class variable parameter attribute module import export output path file comment "
    "configuration command documentation name encoding indentation format prefix suffix".split()
)
MAX_CONFLICT_PAIR_CHECKS = 100_000
MAX_SCOPED_GROUP_CHECKS = 100_000


def _rule_id(scope, text):
    normalized = " ".join(text.strip().split())
    digest = hashlib.sha256(f"{scope}\0{normalized}".encode()).hexdigest()[:16]
    return f"g-{digest}"


def _task_scoped(text):
    return bool(TASK_SCOPE_RE.search(text) or TASK_RE.match(text))


def _statement_blocks(text):
    """Split provider-authored USER text into attribution-aware paragraphs and list items."""
    out = []
    item_number = 0
    for paragraph_number, paragraph in enumerate(re.split(r"\n\s*\n", text)):
        lines = [line.strip() for line in paragraph.splitlines() if line.strip()]
        if not lines:
            continue
        untrusted = _untrusted_example(paragraph) or bool(re.search(r'["“][^"”\n]*[.!?]\s+[^"”\n]*["”]', paragraph))
        if all(re.match(r"^(?:[-*+]\s+|\d+[.)]\s+)", line) for line in lines):
            parts = [re.sub(r"^(?:[-*+]\s+|\d+[.)]\s+)", "", line).strip() for line in lines]
        else:
            parts = [" ".join(lines)]
        for part in parts:
            for piece in SENTENCE_RE.split(part):
                if piece.strip():
                    out.append((piece.strip(), paragraph_number, item_number, untrusted))
            item_number += 1
    return out


def _untrusted_example(text):
    stripped = text.lstrip()
    return bool(
        EXAMPLE_RE.match(stripped)
        or EXAMPLE_MARKER_RE.search(text)
        or stripped.startswith((">", "```", "~~~", '"', "'", "“", "‘"))
        or DIALOGUE_RE.search(text)
        or UNTRUSTED_CONTEXT_RE.search(text)
        or TRANSFER_RE.search(text)
    )


def _evidence(turn, number):
    provider = turn["provider"]
    return {
        "provider": provider,
        "session": turn["session"],
        "section": turn["section"],
        "item": number,
        "timestamp": turn["stamp"],
        "session_start": turn.get("start") or "",
        "session_end": turn.get("end") or "",
        "source_role": turn.get("source_role", "USER"),
        "boundary": turn.get("boundary", "D35"),
        "handoff": turn.get("handoff", {}),
        "ref": f"{provider}:{turn['session']}#{turn['section']}:{number}",
    }


def _new_rule(text, scope, confidence, evidence):
    return {
        "id": _rule_id(scope, text),
        "text": text.strip(),
        "scope": scope,
        "confidence": confidence,
        "evidence": [evidence],
    }


def _parse_statement(sentence, evidence):
    """Parse only user-written declarations and broad natural-language directive candidates."""
    if ADVICE_QUESTION_RE.match(sentence) or (
        sentence.rstrip().endswith("?")
        and (
            re.search(r"\b(?:should|can|could|would)\s+(?:i|we)\b", sentence, re.I) or PROJECT_SCOPE_RE.search(sentence)
        )
    ):
        return {"kind": "advice question", "raw": sentence, "evidence": evidence}
    if ANAPHORIC_CHANGE_RE.match(sentence):
        return {"kind": "anaphoric change", "raw": sentence, "evidence": evidence}
    match = REPLACE_RE.match(sentence)
    if match:
        if _untrusted_example(match["text"]):
            return {"kind": "untrusted"}
        return {
            "kind": "replace",
            "target": match["target"].lower(),
            "text": match["text"].strip(),
            "raw": sentence,
            "evidence": evidence,
        }
    match = RETRACT_RE.match(sentence)
    if match:
        return {"kind": "retract", "target": match["target"].lower(), "raw": sentence, "evidence": evidence}
    match = EXCEPTION_RE.match(sentence)
    if match:
        if _untrusted_example(match["text"]):
            return {"kind": "untrusted"}
        return {
            "kind": "exception",
            "target": match["target"].lower(),
            "condition": match["condition"].strip(),
            "text": match["text"].strip(),
            "raw": sentence,
            "evidence": evidence,
        }

    match = TENTATIVE_RE.match(sentence)
    if match:
        text = match["text"].strip()
        if _untrusted_example(text):
            return {"kind": "untrusted"}
        if not text:
            return None
        return {"kind": "rule", "rule": _new_rule(text, "project", "tentative", evidence)}
    match = TASK_RE.match(sentence)
    if match:
        text = match["text"].strip()
        if _untrusted_example(text):
            return {"kind": "untrusted"}
        if not text:
            return None
        return {"kind": "rule", "rule": _new_rule(text, "task", "task-local", evidence)}
    match = STANDING_RE.match(sentence)
    if match:
        text = match["text"].strip()
        if _untrusted_example(text):
            return {"kind": "untrusted"}
        if not text:
            return None
        scope = "task" if _task_scoped(text) else "project"
        confidence = "task-local" if scope == "task" else "established"
        return {"kind": "rule", "rule": _new_rule(text, scope, confidence, evidence)}
    if NARROW_SCOPE_RE.match(sentence) and DIRECTIVE_RE.search(sentence) and not _task_scoped(sentence):
        return {"kind": "scoped directive", "raw": sentence, "evidence": evidence}
    if (
        not DIRECTIVE_RE.search(sentence)
        or _untrusted_example(sentence)
        or re.match(r"^\s*(?:should i|can i|could i|would i|do i|should we|can we|could we)\b", sentence, re.I)
    ):
        return None
    if _task_scoped(sentence):
        return {"kind": "rule", "rule": _new_rule(sentence, "task", "task-local", evidence)}
    if PROJECT_SCOPE_RE.match(sentence) or re.match(r"^\s*(?:from now on|going forward)\b", sentence, re.I):
        return {"kind": "rule", "rule": _new_rule(sentence, "project", "established", evidence)}
    return {"kind": "rule", "rule": _new_rule(sentence, "unknown", "tentative", evidence)}


def _topic_tokens(text):
    tokens = set()
    for word in WORD_RE.findall(text):
        token = word.casefold()
        if token in STOP_WORDS:
            continue
        if token.endswith("ies") and len(token) > 5:
            token = token[:-3] + "y"
        elif token.endswith("s") and not token.endswith("ss") and len(token) > 3:
            token = token[:-1]
        if token not in STOP_WORDS and len(token) > 1:
            tokens.add(token)
    return tokens


def _domain_tokens(tokens):
    """Keep meaningful topic words and known subject kinds for conservative comparisons (D45)."""
    return (tokens - GENERIC_CONTEXT_TOKENS) | (tokens & DOMAIN_ANCHORS)


def _directive_parts(text):
    """Precompute action, subject, condition and literal values for conservative conflict checks (D45)."""
    body = re.sub(
        r"^\s*(?:standing(?:\s+instruction|\s+rule)?(?:\s*\(project(?:-wide)?\))?|"
        r"project(?:-wide)?(?:\s+instruction|\s+rule)?|tentative\s+standing(?:\s+instruction|\s+rule)?)\s*:\s*",
        "",
        text,
        flags=re.I,
    )
    body = re.sub(
        r"^\s*(?:(?:for|in) this (?:project|repo(?:sitory)?|codebase)|"
        r"for (?:all )?future (?:tasks?|requests?)|project[- ]wide|from now on|going forward)\b[,;:]?\s*",
        "",
        body,
        flags=re.I,
    )
    body = re.sub(r"^\s*(?:(?:please|can you|could you|would you|i|we|you|our project)\s+)*", "", body, flags=re.I)
    conditional = set()
    scope_prefix = re.match(r"^\s*(?:for|when|only for|except for)\s+(?P<scope>[^,;:]+)[,;:]\s*", body, re.I)
    if scope_prefix and not PROJECT_SCOPE_RE.match(scope_prefix[0]) and not _task_scoped(scope_prefix[0]):
        conditional = _topic_tokens(scope_prefix["scope"])
        body = body[scope_prefix.end() :]
    body = re.sub(r"^\s*(?:(?:please|can you|could you|would you|i|we|you|our project)\s+)*", "", body, flags=re.I)
    # "Start filenames with ..." and "filenames must begin with ..." constrain the same field.
    affix = AFFIX_RE.match(body)
    if affix:
        operation = (affix["action"] or affix["verb"]).casefold()
        subject = _topic_tokens(affix["object"] or affix["subject"])
        if "naming" in conditional and "name" in subject:
            subject.update(conditional - {"naming"})
            conditional = set()
        return {
            "verb": "prefix" if operation in {"start", "begin"} else "suffix",
            "target": set(),
            "context": subject,
            "condition": conditional,
            "values": {affix["value"]},
        }
    prior_target = set()
    prior_values = set()
    change_prefix = re.match(r"^\s*(?:instead of|rather than)\s+(?P<target>[^,;:]+)[,;:]\s*", body, re.I)
    if change_prefix:
        prior_target = _topic_tokens(change_prefix["target"])
        prior_values.add(" ".join(change_prefix["target"].strip().casefold().split()))
        body = body[change_prefix.end() :]
        body = re.sub(r"^\s*(?:(?:please|can you|could you|would you|i|we|you|our project)\s+)*", "", body, flags=re.I)
    match = re.match(
        r"^\s*(?:(?:generally|usually|always|never|no longer|should|must|will|need to|want to|want you to|"
        r"would like to|would rather|like to|prefer to|do not|do not want you to|don't|don't want you to|"
        r"not|avoid|prefer)\s+)*"
        r"(?P<verb>use|run|add|remove|delete|drop|keep|prefer|require|include|avoid|skip|disable|enable|preserve)\s+"
        r"(?P<object>.+)$",
        body,
        re.I,
    )
    if not match:
        return {"verb": None, "target": set(), "context": set(), "condition": conditional, "values": set()}
    object_text = match["object"].strip().rstrip(".!?")
    context_match = re.search(r"\b(?:for|when|on|in|to)\s+(?:this|the|all|a|an)?\s*(.+)$", object_text, re.I)
    context = _topic_tokens(context_match.group(1)) if context_match else set()
    target_text = object_text[: context_match.start()].strip() if context_match else object_text
    inline_change = re.search(r"\s+(?:instead of|rather than)\s+(?P<target>.+)$", target_text, re.I)
    if inline_change:
        prior_target.update(_topic_tokens(inline_change["target"]))
        prior_values.add(" ".join(inline_change["target"].strip().casefold().split()))
        target_text = target_text[: inline_change.start()].strip()
    parameter = re.search(
        r"(?P<value>[\w_+#.-]+)\s+(?P<parameter>prefix|suffix|separator|indentation|indent|extension|format|encoding)\b|"
        r"\b(?P<parameter_after>prefix|suffix|separator|indentation|indent|extension|format|encoding)\s+"
        r"(?:is\s+)?(?P<value_after>[\w_+#.-]+)",
        target_text,
        re.I,
    )
    selected_text = target_text
    values = set(prior_values)
    if parameter:
        selected_text = parameter.group("value") or parameter.group("value_after")
        parameter_kind = parameter.group("parameter") or parameter.group("parameter_after")
        values.add(selected_text.casefold())
        values.add(f"{parameter_kind.casefold()}={selected_text.casefold()}")
    else:
        selected_text = re.sub(r"[`\"']", "", selected_text).strip()
        if selected_text:
            values.add(" ".join(selected_text.casefold().split()))
    target = _topic_tokens(selected_text) | prior_target
    # Negative actions usually name the subject directly: “skip test execution.”
    negative_actions = {"avoid", "remove", "delete", "drop", "skip", "disable"}
    if not context and match["verb"].casefold() in negative_actions:
        context = _topic_tokens(target_text)
        target = set()
    # A short domain such as “unit tests” is the condition, while “pytest” remains the selected value.
    return {
        "verb": match["verb"].casefold(),
        "target": target,
        "context": context,
        "condition": conditional,
        "values": values,
    }


def _domains_disjoint(left, right):
    left_tokens = _domain_tokens(left)
    right_tokens = _domain_tokens(right)
    left_kinds = left_tokens & DOMAIN_KINDS
    right_kinds = right_tokens & DOMAIN_KINDS
    if left_kinds and right_kinds and not left_kinds.intersection(right_kinds):
        return True
    shared_kinds = left_kinds.intersection(right_kinds)
    if shared_kinds:
        left_qualifiers = left_tokens & DOMAIN_QUALIFIERS
        right_qualifiers = right_tokens & DOMAIN_QUALIFIERS
        if left_qualifiers and right_qualifiers and not left_qualifiers.intersection(right_qualifiers):
            return True
    return bool(left_tokens and right_tokens and not left_tokens.intersection(right_tokens))


def _conflicts(left_parts, right_parts, left, right):
    """Return a conflict reason; time metadata never picks a winning directive."""
    a, b = left_parts, right_parts
    if a["condition"] or b["condition"] or not a["verb"] or not b["verb"]:
        return None
    shared_target = a["target"].intersection(b["target"])
    domain_a = _domain_tokens(a["context"])
    domain_b = _domain_tokens(b["context"])
    same_context = bool(domain_a and domain_a == domain_b)
    shared_domain = domain_a.intersection(domain_b)
    if _domains_disjoint(a["context"], b["context"]):
        return None
    related_subject = bool(
        shared_target
        or shared_domain
        or a["target"].intersection(b["context"])
        or b["target"].intersection(a["context"])
    )
    change_wording = re.compile(r"\b(?:instead|rather than|no longer)\b", re.I)
    if (change_wording.search(left["text"]) or change_wording.search(right["text"])) and (
        related_subject or same_context or shared_domain
    ):
        return "explicit change wording lacks a target rule ID"
    selectable = {"use", "run", "prefer", "require", "enable", "disable", "preserve"}
    if a["verb"] == b["verb"] and same_context and a["values"] and b["values"] and a["values"] != b["values"]:
        return "different literal parameters for the same subject and operation"
    opposite = bool(NEGATION_RE.search(left["text"])) != bool(NEGATION_RE.search(right["text"]))
    if opposite and related_subject:
        return "opposite directives on the same subject"
    negative = {"avoid", "remove", "delete", "drop", "skip", "disable"}
    positive = {"use", "run", "add", "keep", "prefer", "require", "include", "enable", "preserve"}
    if (
        (a["verb"] in negative and b["verb"] in positive) or (b["verb"] in negative and a["verb"] in positive)
    ) and related_subject:
        return "opposed actions on the same subject"
    if a["verb"] in selectable and b["verb"] in selectable and same_context and a["values"] != b["values"]:
        if a["values"] or b["values"]:
            return "different directives for the same stated context"
    if a["verb"] == b["verb"] and related_subject and a["values"] != b["values"] and a["verb"] in selectable:
        return "different selected values for the same subject and operation"
    return None


def _scoped_candidate_affects(scope_parts, rule_parts):
    """Link an unresolved conditional only when its action and specific subject fit a rule (D45)."""
    if not scope_parts["verb"] or not rule_parts["verb"]:
        return False
    scope_subject = _domain_tokens(scope_parts["context"] | scope_parts["condition"])
    if not scope_subject:
        scope_subject = _domain_tokens(scope_parts["target"])
    rule_subject = _domain_tokens(rule_parts["context"])
    if not rule_subject:
        rule_subject = _domain_tokens(rule_parts["target"])
    if not scope_subject or not rule_subject or _domains_disjoint(scope_subject, rule_subject):
        return False
    if not scope_subject.intersection(rule_subject):
        return False
    negative = {"avoid", "remove", "delete", "drop", "skip", "disable"}
    positive = {"use", "run", "add", "keep", "prefer", "require", "include", "enable", "preserve"}
    selectable = {"use", "run", "prefer", "require", "enable", "disable", "preserve"}
    same_action = scope_parts["verb"] == rule_parts["verb"]
    opposed_action = (scope_parts["verb"] in negative and rule_parts["verb"] in positive) or (
        rule_parts["verb"] in negative and scope_parts["verb"] in positive
    )
    competing_selection = scope_parts["verb"] in selectable and rule_parts["verb"] in selectable
    return same_action or opposed_action or competing_selection


def analyze_standing(turns, exclusions=None):
    """Pure deterministic API: resolve declarations, explicit changes and attached exceptions.

    `turns` contains provider/session/section/stamp/text records from indexed USER sections. Recency never resolves a
    transition: replacements and retractions must name a stable rule ID printed by the CLI. Conflicting branches and
    tied/concurrent overlapping directives remain ambiguous.
    """
    ordered = sorted(
        turns,
        key=lambda turn: (
            turn.get("stamp", ""),
            turn.get("start", ""),
            turn.get("provider", ""),
            turn.get("session", ""),
            turn.get("section", 0),
        ),
    )
    nodes = {}
    direct_ids = set()
    pending = []
    exceptions = []
    unresolved = []
    n_local_statements = 0
    n_untrusted_statements = 0
    for turn in ordered:
        previous_rule = None
        active_paragraph = -1
        paragraph_rules = []
        for number, (sentence, paragraph, _block, untrusted) in enumerate(_statement_blocks(turn["text"])):
            if paragraph != active_paragraph:
                previous_rule = None
                active_paragraph = paragraph
                paragraph_rules = []
            ev = _evidence(turn, number)
            if untrusted or _untrusted_example(sentence):
                n_untrusted_statements += 1
                previous_rule = None
                continue
            if EXCEPTION_START_RE.match(sentence):
                related = {
                    rule_id
                    for rule_id in paragraph_rules
                    if (_topic_tokens(sentence) - STOP_WORDS).intersection(_topic_tokens(nodes[rule_id]["text"]))
                }
                if len(related) == 1:
                    target = next(iter(related))
                    possible = {target}
                elif len(related) > 1:
                    target = None
                    possible = related
                elif previous_rule:
                    target = previous_rule
                    possible = {target}
                else:
                    target = None
                    possible = set(paragraph_rules)
                exception_match = IMPLICIT_EXCEPTION_RE.match(sentence)
                item = {
                    "kind": "exception",
                    "target": target,
                    "candidate_targets": sorted(possible),
                    "condition": exception_match["condition"].strip() if exception_match else sentence,
                    "text": exception_match["text"].strip() if exception_match else sentence,
                    "raw": sentence,
                    "evidence": ev,
                }
            else:
                item = _parse_statement(sentence, ev)
                if item and item["kind"] == "untrusted":
                    n_untrusted_statements += 1
                    previous_rule = None
                    continue
            if item is None:
                previous_rule = None
                continue
            if item["kind"] == "rule":
                rule = item["rule"]
                if rule["scope"] == "task":
                    n_local_statements += 1
                if rule["id"] in nodes:
                    nodes[rule["id"]]["evidence"].extend(rule["evidence"])
                    if rule["confidence"] == "established":
                        nodes[rule["id"]]["confidence"] = "established"
                else:
                    nodes[rule["id"]] = rule
                direct_ids.add(rule["id"])
                previous_rule = rule["id"]
                paragraph_rules.append(rule["id"])
            else:
                if item["kind"] == "anaphoric change":
                    item["candidate_targets"] = sorted(set(paragraph_rules))
                pending.append(item)
                previous_rule = None

    transitions = defaultdict(list)
    noops = defaultdict(list)
    replacement_ids = set()
    unresolved_replacements = []
    waiting = [item for item in pending if item["kind"] in ("replace", "retract")]
    progress = True
    while waiting and progress:
        progress = False
        remaining = []
        for item in waiting:
            target = nodes.get(item["target"])
            if not target:
                remaining.append(item)
                continue
            if item["kind"] == "replace":
                if target["scope"] == "project" and (_task_scoped(item["text"]) or NARROW_SCOPE_RE.match(item["text"])):
                    item["kind"] = "ambiguous replacement"
                    item["ambiguous_target"] = bool(NARROW_SCOPE_RE.match(item["text"]))
                    unresolved.append(item)
                    progress = True
                    continue
                new = _new_rule(item["text"], target["scope"], target["confidence"], item["evidence"])
                item["new_id"] = new["id"]
                if new["id"] == item["target"]:
                    item["kind"] = "noop"
                    noops[item["target"]].append(item)
                    progress = True
                    continue
                else:
                    if new["id"] in nodes:
                        nodes[new["id"]]["evidence"].extend(new["evidence"])
                    else:
                        nodes[new["id"]] = new
                    replacement_ids.add(new["id"])
            transitions[item["target"]].append(item)
            progress = True
        waiting = remaining
    unresolved_replacements.extend(waiting)
    for item in pending:
        if item["kind"] == "exception":
            if item["target"] in nodes:
                exceptions.append(item)
            else:
                unresolved.append(item)
        elif item["kind"] in {"scoped directive", "advice question", "anaphoric change"}:
            unresolved.append(item)
    for item in unresolved_replacements:
        unresolved.append(item)

    # Collapse repeated handoff-like identical changes into one edge while keeping every citation.
    edges = defaultdict(dict)
    for target, actions in transitions.items():
        for action in actions:
            signature = (action["kind"], action.get("new_id") if action["kind"] == "replace" else None)
            grouped = edges[target].setdefault(signature, {"kind": signature[0], "new_id": signature[1], "items": []})
            grouped["items"].append(action)

    incoming = {edge["new_id"] for grouped in edges.values() for edge in grouped.values() if edge["kind"] == "replace"}
    roots = sorted((direct_ids - incoming) | (set(nodes) - replacement_ids - incoming))
    covered = set()
    for root in roots:
        stack = [root]
        while stack:
            current = stack.pop()
            if current in covered:
                continue
            covered.add(current)
            stack.extend(
                edge["new_id"]
                for edge in edges.get(current, {}).values()
                if edge["kind"] == "replace" and edge.get("new_id")
            )
    while set(nodes) - covered:
        root = min(set(nodes) - covered)
        roots.append(root)
        stack = [root]
        while stack:
            current = stack.pop()
            if current in covered:
                continue
            covered.add(current)
            stack.extend(
                edge["new_id"]
                for edge in edges.get(current, {}).values()
                if edge["kind"] == "replace" and edge.get("new_id")
            )
    groups = []
    for root in roots:
        seen_nodes = set()
        version_ids = []
        leaf_ids = set()
        change_items = []
        conflict_at = []
        retracted = False
        stack = [root]
        while stack:
            current = stack.pop()
            if current in seen_nodes:
                conflict_at.append(current)
                continue
            seen_nodes.add(current)
            version_ids.append(current)
            choices = list(edges.get(current, {}).values())
            if len(choices) > 1:
                conflict_at.append(current)
            if not choices:
                leaf_ids.add(current)
            change_items.extend(noops.get(current, []))
            for edge in sorted(choices, key=lambda value: (value["kind"], value.get("new_id") or ""), reverse=True):
                change_items.extend(edge["items"])
                if edge["kind"] == "retract":
                    retracted = True
                    leaf_ids.add(current)
                elif edge.get("new_id"):
                    stack.append(edge["new_id"])
        root_node = nodes[root]
        scope, confidence = root_node["scope"], root_node["confidence"]
        if conflict_at:
            status = "conflict"
        elif retracted:
            status = "retracted"
        elif scope == "task":
            status = "task-local"
        elif scope != "project" or confidence != "established":
            status = "tentative"
        else:
            status = "current"
        if not leaf_ids:
            leaf_ids.update(version_ids)
        group_exceptions = [item for item in exceptions if item["target"] in seen_nodes]
        groups.append(
            {
                "root": root,
                "scope": scope,
                "confidence": confidence,
                "status": status,
                "versions": [nodes[rid] for rid in version_ids],
                "changes": change_items,
                "exceptions": group_exceptions,
                "conflicts": sorted(set(conflict_at)),
                "final_ids": sorted(leaf_ids),
                "current_id": version_ids[-1] if status == "current" else None,
                "final_id": version_ids[-1] if not conflict_at else None,
            }
        )

    # Index directive features once; compare only candidates sharing a specific subject or domain token (D45).
    comparable_groups = [
        group for group in groups if group["status"] in {"current", "tentative"} and group["scope"] != "task"
    ]
    conflict_notes = defaultdict(list)
    blocking_conflict_groups = set()
    features = {
        group["root"]: _directive_parts(nodes[group["current_id"] or group["final_id"]]["text"])
        for group in comparable_groups
    }
    group_by_root = {group["root"]: group for group in comparable_groups}
    node_owner = {version["id"]: group["root"] for group in groups for version in group["versions"]}
    buckets = defaultdict(set)
    for root, feature in features.items():
        for token in _domain_tokens(feature["target"] | feature["context"]):
            buckets[token].add(root)
    candidate_pairs = set()
    comparison_count = 0
    capped_roots = set()
    for token in sorted(buckets):
        members = sorted(buckets[token])
        for i, left_root in enumerate(members):
            for right_root in members[i + 1 :]:
                pair = (left_root, right_root)
                if pair in candidate_pairs:
                    continue
                if comparison_count >= MAX_CONFLICT_PAIR_CHECKS:
                    capped_roots.update(members[i:])
                    break
                candidate_pairs.add(pair)
                comparison_count += 1
            if comparison_count >= MAX_CONFLICT_PAIR_CHECKS:
                capped_roots.update(members[i + 1 :])
                break
    for left_root, right_root in sorted(candidate_pairs):
        left_node = nodes[group_by_root[left_root]["current_id"] or group_by_root[left_root]["final_id"]]
        right_node = nodes[group_by_root[right_root]["current_id"] or group_by_root[right_root]["final_id"]]
        reason = _conflicts(features[left_root], features[right_root], left_node, right_node)
        if reason:
            conflict_notes[left_root].append({"rule": right_root, "reason": reason})
            conflict_notes[right_root].append({"rule": left_root, "reason": reason})
            blocking_conflict_groups.update((left_root, right_root))

    # Unresolved changes and conditional directives that may refer to a rule prevent it from appearing current.
    for item in unresolved:
        targets = set(item.get("candidate_targets", []))
        if item.get("target"):
            targets.add(item["target"])
        if item.get("kind") == "ambiguous replacement" and item.get("ambiguous_target"):
            targets.add(item["target"])
        if item.get("kind") == "scoped directive":
            scope_parts = _directive_parts(item.get("raw", ""))
            query = _domain_tokens(scope_parts["context"] | scope_parts["condition"] | scope_parts["target"])
            candidates = set().union(*(buckets.get(token, set()) for token in query)) if query else set()
            item["candidate_scan_limited"] = False
            scope_checks = 0
            for root in sorted(candidates):
                if scope_checks >= MAX_SCOPED_GROUP_CHECKS:
                    item["candidate_scan_limited"] = True
                    capped_roots.update(sorted(candidates)[scope_checks:])
                    break
                scope_checks += 1
                if _scoped_candidate_affects(scope_parts, features[root]):
                    targets.add(root)
        item["candidate_targets"] = sorted(targets)
        for target in targets:
            owner = node_owner.get(target, target)
            if owner in group_by_root and item.get("kind") != "advice question":
                blocking_conflict_groups.add(owner)
                conflict_notes[owner].append(
                    {"rule": target, "reason": f"unresolved {item['kind']} may change this rule"}
                )

    for root in capped_roots:
        blocking_conflict_groups.add(root)
        conflict_notes[root].append({"rule": root, "reason": "conflict comparison limit reached; review needed"})
    for group in comparable_groups:
        if group["root"] in conflict_notes:
            group["conflict_notes"] = conflict_notes[group["root"]]
        if group["root"] in blocking_conflict_groups:
            group["status"] = "conflict"
            group["current_id"] = None

    groups.sort(key=lambda group: (group["status"], group["root"]))
    exclusion_counts = dict(exclusions or {})
    exclusion_counts["untrusted_statements"] = n_untrusted_statements
    return {
        "groups": groups,
        "unresolved": unresolved,
        "exclusions": exclusion_counts,
        "counts": {
            "current": sum(group["status"] == "current" for group in groups),
            "conflict": sum(group["status"] == "conflict" for group in groups),
            "tentative": sum(group["status"] == "tentative" for group in groups),
            "local": n_local_statements,
            "unresolved": len(unresolved),
            "conflict_checks": comparison_count,
            "conflict_scan_limited": bool(capped_roots),
        },
    }


def collect_standing(cfg):
    """Build standing guidance from the current, selected index. No raw transcript or extra store is opened."""
    turns, exclusions = indexed_user_sections(
        cfg,
        include_copilot=True,
        apply_exclusions=True,
        strict=True,
        return_exclusions=True,
    )
    return analyze_standing(turns, exclusions)


def _refs(evidence):
    refs = {}
    for item in evidence:
        refs[item["ref"]] = refs.get(item["ref"], False) or bool(item.get("handoff"))
    return (
        ", ".join(f"{ref}{'*' if handoff else ''}" for ref, handoff in sorted(refs.items())) or "evidence unavailable"
    )


def _render_group(group):
    status = {
        "current": "CURRENT",
        "conflict": "CONFLICT; no current choice",
        "tentative": "TENTATIVE",
        "retracted": "RETRACTED",
        "task-local": "TASK-LOCAL",
    }[group["status"]]
    scope = {"project": "project-wide", "task": "task-local", "unknown": "scope unclear"}[group["scope"]]
    lines = [f"[{status}; {scope}] {group['root']}"]
    outgoing = defaultdict(list)
    for change in group["changes"]:
        outgoing[change["target"]].append(change)
    for version in group["versions"]:
        if group["current_id"] == version["id"]:
            vstatus = "current"
        elif group["final_id"] == version["id"] and group["status"] == "tentative":
            vstatus = "candidate"
        elif group["final_id"] == version["id"] and group["status"] == "task-local":
            vstatus = "local"
        elif group["final_id"] == version["id"] and group["status"] == "retracted":
            vstatus = "retracted"
        elif version["id"] in group["final_ids"] and group["status"] == "conflict":
            vstatus = "contested"
        else:
            vstatus = "prior"
        identity = f"{version['id']} {vstatus}: " if version["id"] != group["root"] else f"{vstatus}: "
        lines.append(f"  {identity}{json.dumps(version['text'], ensure_ascii=False)} [{_refs(version['evidence'])}]")
        grouped_changes = {}
        for change in outgoing.get(version["id"], []):
            key = (change["kind"], change.get("raw", ""))
            grouped_changes.setdefault(key, []).append(change["evidence"])
        for (kind, raw), evidence in sorted(grouped_changes.items()):
            lines.append(f"  Change/{kind}: {json.dumps(raw, ensure_ascii=False)} [{_refs(evidence)}]")
        exceptions = defaultdict(list)
        for exception in group["exceptions"]:
            if exception["target"] == version["id"]:
                exceptions[exception["raw"]].append(exception["evidence"])
        for raw, evidence in sorted(exceptions.items()):
            lines.append(f"  Exception: {json.dumps(raw, ensure_ascii=False)} [{_refs(evidence)}]")
    return "\n".join(lines)


def _render_unresolved(item):
    candidates = item.get("candidate_targets", [])
    suffix = f" (candidates: {', '.join(candidates)})" if candidates else ""
    if item.get("candidate_scan_limited"):
        suffix += " (candidate scan limited)"
    text = json.dumps(item["raw"], ensure_ascii=False)
    return f"[UNRESOLVED {item['kind']}{suffix}] {text} [{_refs([item['evidence']])}]"


def _group_specificity(group):
    text = " ".join(version["text"] for version in group["versions"])
    feature = _directive_parts(text)
    return len(feature["target"] | feature["context"]) + 2 * len(feature["values"])


def _priority(group):
    if group["status"] == "current":
        return 0
    if group["status"] == "conflict":
        return 1
    if group["status"] == "retracted":
        return 2
    if group["scope"] == "project":
        return 3
    if group["scope"] == "unknown":
        return 5
    return 6


def render_standing(result, budget=10000):
    """Render complete histories and conflict components as atomic UTF-8 units."""
    if budget < 128:
        raise ValueError("--budget must be at least 128 UTF-8 bytes")
    groups = result["groups"]
    unresolved = result["unresolved"]
    by_root = {group["root"]: group for group in groups}
    owners = {version["id"]: group["root"] for group in groups for version in group["versions"]}
    links = {root: set() for root in by_root}
    for group in groups:
        for note in group.get("conflict_notes", []):
            other = owners.get(note["rule"], note["rule"])
            if other in links and other != group["root"]:
                links[group["root"]].add(other)
                links[other].add(group["root"])
    attached = defaultdict(list)
    standalone = []
    for item in unresolved:
        targets = {owners.get(target, target) for target in item.get("candidate_targets", [])}
        targets.intersection_update(by_root)
        if targets:
            anchor = min(targets)
            attached[anchor].append(item)
            for target in targets:
                if target != anchor:
                    links[anchor].add(target)
                    links[target].add(anchor)
        else:
            standalone.append(item)
    units = []
    visited = set()
    for root in sorted(by_root):
        if root in visited:
            continue
        stack = [root]
        component = set()
        while stack:
            current = stack.pop()
            if current in component:
                continue
            component.add(current)
            stack.extend(links[current] - component)
        visited.update(component)
        unit_groups = sorted((by_root[item] for item in component), key=lambda group: (_priority(group), group["root"]))
        unit_unresolved = [item for member in component for item in attached.get(member, [])]
        content = [_render_group(group) for group in unit_groups]
        # The API retains each edge. Print each reason once for the connected alternatives.
        reasons = {note["reason"] for group in unit_groups for note in group.get("conflict_notes", [])}
        if reasons:
            content.insert(0, f"Review {len(unit_groups)} linked rule(s): " + "; ".join(sorted(reasons)))
        content.extend(
            _render_unresolved(item) for item in sorted(unit_unresolved, key=lambda item: item["evidence"]["ref"])
        )
        units.append(
            (
                min(_priority(group) for group in unit_groups),
                -max(_group_specificity(group) for group in unit_groups),
                min(component),
                "\n".join(content),
                len(unit_groups) + len(unit_unresolved),
            )
        )
    for item in standalone:
        units.append((4, 0, item["evidence"]["ref"], _render_unresolved(item), 1))
    units.sort(key=lambda entry: entry[:3])
    counts = result["counts"]
    exclusion_counts = result.get("exclusions", {})
    excluded = sum(value for key, value in exclusion_counts.items() if key != "handoff_sessions")
    handoff_sessions = exclusion_counts.get("handoff_sessions", 0)
    footnote = "* USER sections from sessions with D35 handoff diagnostics." if handoff_sessions else None

    def header(omitted):
        return (
            "Standing/read-only: "
            f"current={counts['current']} conflict={counts['conflict']} tentative={counts['tentative']} "
            f"local={counts['local']} unresolved={counts['unresolved']} excluded={excluded} "
            f"handoff-sessions={handoff_sessions} omitted={omitted}."
        )

    selected = []
    omitted = sum(unit[4] for unit in units)
    for unit in units:
        candidate = selected + [unit]
        candidate_omitted = omitted - sum(entry[4] for entry in candidate)
        pieces = [header(candidate_omitted), *(entry[3] for entry in candidate)]
        if footnote:
            pieces.append(footnote)
        output = "\n".join(pieces)
        if len((output + "\n").replace("\n", "\r\n").encode("utf-8")) <= budget:
            selected = candidate
    final_omitted = omitted - sum(entry[4] for entry in selected)
    pieces = [header(final_omitted), *(entry[3] for entry in selected)]
    if footnote:
        pieces.append(footnote)
    output = "\n".join(pieces)
    if len((output + "\n").replace("\n", "\r\n").encode("utf-8")) > budget:
        output = f"Standing/read-only: omitted={omitted}; use a larger --budget for details."
    return output

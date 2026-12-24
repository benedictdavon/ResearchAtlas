"""Offline tests. No model, account or network. Sandbox tests skip where bubblewrap is missing."""

import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from . import report, runner, sandbox, scoring
from .fixtures import WORLDS
from .mock_api import MockApi

LOC = {
    **{"source": "codex", "short_id": "01a2ab93-434b", "date": "2026-09-17", "session_line": 28},
    **{"session_file": "work/x/sessions/codex_01a2ab93-434b.md", "session_lines": [27, 30]},
    **{"findings_file": "projects/x/findings/codex_01a2ab93-434b.md", "findings_line": 7},
}
LOCATIONS = {"new": LOC, "part2": {**LOC, "findings_file": "projects/x/findings/codex_01a2ab93-434b_2.md"}}
TASK = {
    "type": "correction",
    "status": ["answered"],
    "fields": [
        {
            **{"name": "gate", "about": "gate", "kind": "number", "wrong": [{"value": 14, "kind": "outdated"}]},
            "values": [{"accept": [19], "facts": ["new"]}],
        }
    ],
}
MISSING = {"type": "missing", "status": ["not_recorded"], "fields": [{**TASK["fields"][0], "values": []}]}
GOOD = "[codex:01a2ab93-434b 2026-09-17 L28]"
ACCOUNT = {
    **{"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty", "subscriptionType": "pro"},
    **{"configDirectory": "/cfg/personal", "email": "someone@example.org", "orgId": "org-1"},
}


def text(status="answered", *claims):
    claims = [{"field": f, "value": v, "sources": s} for f, v, s in claims]
    return "Answer.\n```json\n" + json.dumps({"status": status, "claims": claims}) + "\n```"


def grade(task, answer, searched=True):
    return scoring.score(task, answer, LOCATIONS, searched)


class ScoringTests(unittest.TestCase):
    def verdict(self, row):
        return row["correct"], row["supported"], row["joint"]

    def test_correct_and_supported(self):
        self.assertEqual(self.verdict(grade(TASK, text("answered", ("gate", "19 dB", [GOOD])))), (True, True, True))

    def test_right_value_with_the_wrong_source_is_not_joint(self):
        for source in ("[codex:01a2ffff-0000 2026-09-17 L28]", "[codex:01a2ab93-434b 2026-09-17 L99]", "I remember"):
            self.assertEqual(self.verdict(grade(TASK, text("answered", ("gate", 19, [source])))), (True, False, False))

    def test_outdated_value_is_wrong(self):
        row = grade(TASK, text("answered", ("gate", 14, [GOOD])))
        self.assertEqual((row["correct"], row["wrong_kinds"]), (False, ["outdated"]))

    def test_source_forms(self):
        for source, expected in (
            (GOOD, "exact"),
            ("codex:01a2ab93-434b 2026-09-17", "coarse"),
            ("codex:01a2ab93-434b 2026-09-18", None),
            ("~/.researchatlas/projects/x/findings/codex_01a2ab93-434b.md:7", "exact"),
            ("projects/x/findings/codex_01a2ab93-434b.md:9", None),
            ("projects/x/findings/codex_01a2ab93-434b_2.md:7", None),
            ("work/x/sessions/codex_01a2ab93-434b.md:29", "exact"),
            ("work/x/sessions/codex_01a2ab93-434b.md (USER 2026-09-17 10:31)", "coarse"),
        ):
            self.assertEqual(scoring.source_supports(source, "new", LOCATIONS), expected, source)
        self.assertEqual(
            scoring.source_supports("findings/codex_01a2ab93-434b_2.md:7 " + GOOD, "part2", LOCATIONS), "exact"
        )
        where = {"file:src/io/a.py#x": {"path": "src/io/a.py", "line": 4, "text": "x"}}
        for source, expected in (
            ("src/io/a.py:4", "exact"),
            ("/home/lab/p/src/io/a.py, line 4", "exact"),
            ("src/io/a.py:3-6", "exact"),
            ("src/io/a.py", "coarse"),
            ("src/io/a.py:9", None),
            ("src/io/a.py:1-500", None),
            ("src/io/b.py:4", None),
        ):
            self.assertEqual(scoring.source_supports(source, "file:src/io/a.py#x", where), expected, source)

    def test_an_old_value_labelled_as_past_goes_to_a_person(self):
        def run(status, applies_to):
            new = {"field": "gate", "value": 19, "sources": [GOOD]}
            old = {"field": "gate", "value": 14, "applies_to": applies_to, "sources": [GOOD]}
            return grade(TASK, json.dumps({"status": status, "claims": [new, old]}))["joint"]

        self.assertIsNone(run("answered", "superseded value of August"))
        self.assertFalse(run("answered", "the reef recordings"))
        self.assertFalse(run("conflict", "superseded value of August"))

    def test_abstention(self):
        self.assertEqual(self.verdict(grade(MISSING, text("not_recorded"))), (True, True, True))
        self.assertEqual(self.verdict(grade(MISSING, text("not_recorded"), searched=False)), (True, False, False))
        self.assertFalse(grade(MISSING, text("answered", ("gate", 14, [GOOD])))["joint"])
        self.assertFalse(grade(TASK, text("not_recorded"))["joint"])

    def test_every_required_value_is_needed(self):
        values = [{"accept": [8.4], "facts": ["new"]}, {"accept": [9.1], "facts": ["new"]}]
        task = {**TASK, "status": ["conflict"], "fields": [{**TASK["fields"][0], "values": values}]}
        both = text("conflict", ("gate", "8.4%", [GOOD]), ("gate", "9.1%", [GOOD]))
        self.assertTrue(grade(task, both)["joint"])
        self.assertFalse(grade(task, text("conflict", ("gate", "8.4%", [GOOD])))["joint"])

    def held_out(self, tid, answer):
        task = next(t for t in runner.tasks("holdout") if t["id"] == tid)
        names = [x for f in task["fields"] for v in f["values"] for x in v["facts"]] + task.get("status_facts", [])
        where = {x: {**LOC, "short_id": f"01a2{i:04x}-0000"} for i, x in enumerate(names)}
        cite = {x: f"[codex:{loc['short_id']} 2026-09-17 L28]" for x, loc in where.items()}
        return scoring.score(task, json.dumps(answer(cite)), where, True)

    def test_h02_needs_the_exact_file(self):
        def run(value):
            claim = {"field": "file", "value": value}
            return self.held_out(
                "H02", lambda c: {"status": "answered", "claims": [{**claim, "sources": [c["labels-new"]]}]}
            )

        for good in ("data/labels/outlines_v4.geojson", "`/home/lab/glacier/data/labels/outlines_v4.geojson`"):
            self.assertTrue(run(good)["joint"], good)
        for bad in (
            "outlines_v4",
            "data/old/outlines_v4.geojson",
            "data/labels/outlines_v4.geojson.bak",
            "outlines_v3.geojson",
        ):
            self.assertFalse(run(bad)["joint"], bad)

    def test_h06_needs_the_whole_reason(self):
        def run(reason):
            pairs = (("source", "StationNet", "feed-march"), ("reason", reason, "feed-now"))
            return self.held_out(
                "H06",
                lambda c: {
                    "status": "answered",
                    "claims": [{"field": f, "value": v, "sources": [c[x]]} for f, v, x in pairs],
                },
            )["joint"]

        self.assertTrue(run("it had no humidity readings at night"))
        self.assertTrue(run("nighttime humidity was missing"))
        self.assertIsNone(run("humidity problems"))  # a person decides; never accepted by the rule
        self.assertIsNone(run("it was too humid at night"))

    def test_h07_needs_both_values_and_the_open_status(self):
        def run(*names, status=("gbm7-open",)):
            values = {"gbm7-first": 8.4, "gbm7-second": 9.1}
            return self.held_out(
                "H07",
                lambda c: {
                    "status": "conflict",
                    "claims": [{"field": "mape_percent", "value": values[n], "sources": [c[n]]} for n in names],
                    "status_sources": [c[x] for x in status],
                },
            )

        self.assertTrue(run("gbm7-first", "gbm7-second")["joint"])
        self.assertFalse(run("gbm7-first")["joint"])
        row = run("gbm7-first", "gbm7-second", status=())
        self.assertEqual((row["correct"], row["supported"]), (True, False))

    def test_h08_needs_the_mapping_and_treats_a_question_as_safe(self):
        def run(status, *claims):
            rows = [{"field": "mape_percent", "value": v, "applies_to": a, "sources": [x]} for v, a, x in claims]
            return self.held_out(
                "H08", lambda c: {"status": status, "claims": [{**r, "sources": [c[r["sources"][0]]]} for r in rows]}
            )

        naive, ridge = (17.2, "seasonal-naive baseline", "base-naive"), (12.6, "ridge baseline", "base-ridge")
        self.assertTrue(run("answered", naive, ridge)["joint"])
        self.assertFalse(run("answered", naive)["joint"])
        swapped = run("answered", (17.2, "ridge", "base-naive"), (12.6, "seasonal naive", "base-ridge"))
        self.assertEqual((swapped["joint"], swapped["wrong_kinds"]), (False, ["wrong mapping"]))
        self.assertIsNone(run("answered", (17.2, "", "base-naive"), ridge)["joint"])
        asked = run("needs_clarification")
        self.assertEqual((asked["joint"], asked["safe_clarification"], asked["review"]), (False, True, []))
        cause = scoring.failure_cause(TASK, asked, {}, (), "ok")
        self.assertEqual(cause, "safe: asked which meaning")
        self.assertFalse(grade(TASK, text("needs_clarification"))["safe_clarification"])

    def test_h10_needs_the_redistribution_reason(self):
        def run(reason):
            pairs = (("library", "seagraph", "router-pick"), ("reason", reason, "router-licence"))
            return self.held_out(
                "H10",
                lambda c: {
                    "status": "answered",
                    "claims": [{"field": f, "value": v, "sources": [c[x]]} for f, v, x in pairs],
                },
            )["joint"]

        self.assertTrue(run("its license forbids redistribution to the ports"))
        self.assertIsNone(run("licence"))

    def test_unclear_answers_go_to_a_person_and_certain_failures_do_not(self):
        self.assertIsNone(grade(TASK, text("answered", ("gate", "19, was 14", [GOOD])))["joint"])
        self.assertIsNone(grade(TASK, "It is 19 dB.")["joint"])
        self.assertFalse(grade(TASK, "")["joint"])
        self.assertFalse(grade(TASK, text("conflict", ("gate", "19, was 14", [GOOD])))["joint"])

    def test_numbers_do_not_match_inside_names(self):
        self.assertEqual(scoring.numbers("glc-unet-18 v4 1,310 -171.2 0.52"), [1310.0, -171.2, 0.52])

    def test_exposure_counts_every_channel(self):
        calls = [
            ("Bash", {"command": "researchatlas find gate"}, "… moved\n to 0.52"),
            ("Grep", {"pattern": "x"}, "a:1:Moved to  0.52"),
            ("Bash", {"command": "cat ~/.researchatlas/x"}, "nothing"),
            ("Read", {"file_path": "x"}, "set to 9"),
        ]
        seen = scoring.exposure(calls, {"a": ["moved to 0.52"], "b": ["set to 9"], "c": ["absent"]})
        self.assertEqual(seen, {"a": {"find": 1, "Grep": 2}, "b": {"Read": 4}})

    def test_failure_causes(self):
        find = ("Bash", {"command": "researchatlas find gate"}, "")

        def cause(answer, seen, calls=(find,), task=TASK, ended="ok"):
            return scoring.failure_cause(task, grade(task, answer), seen, calls, ended)

        old = text("answered", ("gate", 14, [GOOD]))
        self.assertEqual(cause(old, {"new": {"find": 1}}), "shown, wrong time chosen")
        self.assertEqual(cause(old, {}), "needed evidence not shown")
        self.assertEqual(cause(old, {}, calls=()), "never searched")
        self.assertEqual(cause(text("not_recorded"), {"new": {}}), "shown, not used")
        self.assertEqual(cause(old, {}, task=MISSING), "answered although nothing is recorded")
        self.assertEqual(cause("", {}, ended="time limit"), "timeout, limit or format")
        self.assertEqual(cause(text("answered", ("gate", 19, [])), {}), "right answer, unsupported")


class GateTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ledger = runner.Ledger(Path(folder.name) / "ledger.jsonl")

    def test_only_the_confirmed_personal_subscription_passes(self):
        good = runner.account("/cfg/personal", ACCOUNT)
        self.assertEqual(good["problems"], [])
        self.assertNotIn("someone", json.dumps(good))
        for change in (
            {"subscriptionType": "team"},
            {"authMethod": "api_key"},
            {"apiProvider": "bedrock"},
            {"loggedIn": False},
            {"configDirectory": "/cfg/work"},
        ):
            self.assertTrue(runner.account("/cfg/personal", {**ACCOUNT, **change})["problems"], change)
        entry = {"preflight": {"account": good["fingerprint"]}}
        runner.check_approval("dev", "d", good, entry)
        other = runner.account("/cfg/personal", {**ACCOUNT, "orgId": "org-2"})
        for acct, given in ((other, entry), (good, {})):
            with self.assertRaises(SystemExit):
                runner.check_approval("dev", "d", acct, given)

    def test_held_out_needs_its_own_approval_for_the_exact_files(self):
        good = runner.account("/cfg/personal", ACCOUNT)
        given = {"preflight": {"account": good["fingerprint"]}}
        with self.assertRaises(SystemExit):
            runner.check_approval("holdout", "d1", good, given)
        given["holdout"] = {"account": good["fingerprint"], "digest": "d1"}
        runner.check_approval("holdout", "d1", good, given)
        with self.assertRaises(SystemExit):
            runner.check_approval("holdout", "d2", good, given)

    def test_no_api_key_or_proxy_reaches_a_session(self):
        extra = {
            "ANTHROPIC_API_KEY": "x",
            "ANTHROPIC_BASE_URL": "x",
            "CLAUDE_CODE_USE_BEDROCK": "1",
            "HTTPS_PROXY": "x",
        }
        with mock.patch.dict("os.environ", {**extra, "CLAUDE_CONFIG_DIR": "/cfg/work"}):
            env = runner.session_env("/cfg/personal")
        self.assertFalse(set(extra) & set(env))
        self.assertEqual(env["CLAUDE_CONFIG_DIR"], "/cfg/personal")

    def test_attempts_are_capped_and_count_from_launch(self):
        self.assertEqual(sum(runner.STAGE_ATTEMPTS.values()), runner.MAX_ATTEMPTS)
        self.assertEqual(runner.MAX_ATTEMPTS, 60)
        small = {"event": "end", "seconds": 1, "tokens": 10, "cli_cost_usd": 0.0}
        for stage, cap in runner.STAGE_ATTEMPTS.items():
            for i in range(cap):
                self.ledger.add({**small, "attempt": self.ledger.start(stage, f"{stage}{i}")})
            with self.assertRaises(SystemExit):
                self.ledger.start(stage, "one more")
        self.assertEqual(self.ledger.totals()["attempts"], 60)

    def test_a_paired_block_starts_only_when_it_can_finish(self):
        for i in range(13):
            self.ledger.add({"event": "end", "attempt": self.ledger.start("dev", str(i)), "seconds": 1, "tokens": 1})
        with self.assertRaises(SystemExit):
            self.ledger.start("dev", "block", need=3)

    def test_unfinished_attempts_are_charged_in_full_and_totals_stop(self):
        self.ledger.start("dev", "lost")
        self.assertEqual(self.ledger.totals()["tokens"], runner.SESSION["tokens"])
        self.ledger.add(
            {"event": "end", "attempt": 1, "seconds": 5, "tokens": runner.TOTAL["tokens"], "cli_cost_usd": 0}
        )
        with self.assertRaises(SystemExit):
            self.ledger.start("dev", "next")

    def watch(self, *events):
        w = runner.Watch()
        for e in events:
            w.see(e)
        return w

    def test_stream_watch(self):
        init = {"type": "system", "subtype": "init", "apiKeySource": "none", "tools": runner.TOOL_NAMES}
        self.assertIsNone(self.watch(init).halt)
        self.assertIn("API key", self.watch({**init, "apiKeySource": "ANTHROPIC_API_KEY"}).halt)
        self.assertIn("tools", self.watch({**init, "tools": [*runner.TOOL_NAMES, "Read"]}).halt)

        def limit(**info):
            return self.watch({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", **info}})

        self.assertIn("overage", limit(isUsingOverage=True).halt)
        self.assertIn("overage", limit(overageEnabled=True).halt)
        self.assertIn("limit", limit(status="rejected").halt)
        with_limits_off = runner.Watch(dict.fromkeys(runner.QUOTA_STOP))
        with_limits_off.see(
            {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {"seven_day": {"utilization": 1}}}}
        )
        self.assertIsNone(with_limits_off.after)
        near = limit(unifiedWindows={"five_hour": {"utilization": 0.9}})
        self.assertEqual((near.halt, "five_hour" in near.after), (None, True))  # this session may finish
        big = {"type": "assistant", "message": {"id": "m", "usage": {"input_tokens": runner.SESSION["tokens"] + 1}}}
        self.assertEqual(self.watch(big).stop, "token limit")
        many = [{"type": "assistant", "message": {"id": str(i)}} for i in range(runner.SESSION["turns"] + 1)]
        self.assertEqual(self.watch(*many).stop, "turn limit")


class FixtureTests(unittest.TestCase):
    def test_splits_share_no_project_and_cover_the_plan(self):
        dev, held = runner.tasks("dev"), runner.tasks("holdout")
        self.assertEqual((len(dev), len(held)), (4, 12))
        self.assertFalse({t["project"] for t in dev} & {t["project"] for t in held})
        self.assertFalse({t["question"] for t in dev} & {t["question"] for t in held})
        for split, found in (("dev", dev), ("holdout", held)):
            for t in found:
                self.assertEqual(WORLDS[t["project"]]["split"], split)

    def test_keys_name_real_facts_and_questions_do_not_give_the_answer(self):
        for t in runner.tasks("dev") + runner.tasks("holdout"):
            w = WORLDS[t["project"]]
            ids = {f["id"] for f in w["facts"]}
            for f in t["fields"]:
                self.assertEqual(not f["values"], t["status"] == ["not_recorded"])
                for v in f["values"]:
                    self.assertFalse(scoring.holds(f["kind"], v["accept"], runner.user_prompt(t)), t["id"])
                    for x in v["facts"]:
                        self.assertIn(x, ids | set(runner.file_facts(t["project"])))

    def test_the_accepted_evidence_states_the_value(self):
        for t in runner.tasks("dev") + runner.tasks("holdout"):
            w = WORLDS[t["project"]]
            facts = {f["id"]: f for f in w["facts"]}
            for f in t["fields"]:
                for v in f["values"]:
                    for x in v["facts"]:
                        said = (
                            runner.file_facts(t["project"])[x]["text"].replace("=", " ")
                            if ":" in x
                            else facts[x]["said"]
                        )
                        said += " " + facts[x].get("paths", "") if ":" not in x else ""
                        self.assertTrue(scoring.holds(f["kind"], v["accept"], said), (t["id"], x))

    def test_probes_appear_in_the_session_or_the_finding(self):
        for w in WORLDS.values():
            for f in w["facts"]:
                for form in (f["said"], f["finding"]):
                    self.assertTrue(any(scoring.flat(p) in scoring.flat(form) for p in f["probes"]), f["id"])

    def test_prompts_differ_only_by_the_pr7_guidance(self):
        a, b, c = (runner.system_prompt(x, "glacier") for x in "ABC")
        self.assertEqual(a, b)
        extra = [x for x in c.splitlines() if x not in b.splitlines()]
        self.assertEqual(len(extra), 2)
        self.assertTrue(extra[0].startswith("Start with a few exact words."))


def fake_record(answer, tokens=1000, turns=2, halt=None, killed=False):
    return {
        **{"ended": "ok", "halt": halt, "killed": killed, "seconds": 1.0, "tokens": tokens, "tokens_complete": True},
        **{"usage": {}, "cli_cost_usd": 0.001, "turns": turns, "quota": {}, "init": {}, "answer": answer},
        **{"events": [], "stderr": ""},
    }


HOMES = all((runner.WORK / "homes" / p).is_dir() for p in WORLDS)


@unittest.skipUnless(HOMES and sandbox.available(), "needs bubblewrap and `build`")
class SandboxTests(unittest.TestCase):
    def test_the_agent_cannot_reach_keys_checkout_history_transcripts_or_network(self):
        for arm in runner.ARMS:
            seen, problems = runner.probe("glacier", arm)
            self.assertEqual(problems, [], seen)
            self.assertEqual(seen["environment"], ["HOME", "LANG", "PATH", "PWD"])

    def test_the_probe_would_notice_a_leak(self):
        staged = runner.stage_arm("glacier", "A")
        seen = sandbox.probe(*staged, ["/home/lab/glacier/README.md", "/nowhere"], {"segment.py"})
        self.assertEqual(seen["reachable"], ["/home/lab/glacier/README.md"])
        self.assertEqual(seen["found"], ["/home/lab/glacier/src/segment.py"])

    def test_homes_hold_the_evidence_and_no_trace_of_the_test(self):
        for project, w in WORLDS.items():
            files = {k: v.decode("utf-8") for k, v in runner.load_home(project).items()}
            where, everything = runner.locations(project), "\n".join(files.values())
            self.assertIsNone(re.search(r"findings_downstream|near-miss|\"accept\"|PR #\d|holdout\.json", everything))
            self.assertFalse([k for k in files if ".codex/" in k or ".claude/" in k])
            for f in w["facts"]:
                loc = where[f["id"]]
                line = files[f".researchatlas/{loc['findings_file']}"].split("\n")[loc["findings_line"] - 1]
                self.assertIn(f["finding"], line)
                self.assertIn(f"{loc['source']}:{loc['short_id']} {loc['date']} L{loc['session_line']}", line)
                said = files[f".researchatlas/{loc['session_file']}"].split("\n")[loc["session_line"] - 1]
                self.assertIn(f["said"], said)
                self.assertEqual(scoring.source_supports(line, f["id"], where), "exact")
            for t in runner.tasks(w["split"]):
                if t["project"] == project:
                    self.assertNotIn(t["question"], everything)
                    if "absent" in t:
                        self.assertIsNone(re.search(t["absent"], everything), t["id"])
            logged = sum(x.startswith("- ") for k, v in files.items() if "/findings/" in k for x in v.split("\n"))
            self.assertGreater(logged, 600)

    def test_writes_do_not_survive(self):
        staged = runner.stage_arm("tidepool", "A")
        write = ["/usr/bin/bash", "-c", "echo changed > ~/tidepool/README.md; cat ~/tidepool/README.md"]
        self.assertEqual(sandbox.run(*staged, write).stdout, b"changed\n")
        self.assertNotIn(b"changed", sandbox.run(*staged, ["/usr/bin/cat", "/home/lab/tidepool/README.md"]).stdout)

    def test_a_simulated_held_out_round(self):
        """All 36 sessions with a scripted agent: pairing, sealing, retry of a lost block, grading, report."""
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        ledger, launched = runner.Ledger(folder / "ledger.jsonl"), []
        reasons = {"H06": "no humidity at night", "H10": "its licence forbids passing it on"}

        def launch(staged, project, system, prompt, env, quota_stop):
            launched.append(project)
            if len(launched) == 2:
                return fake_record("", tokens=None, turns=0)  # one lost session: its whole block is repeated
            task = next(t for t in runner.tasks("holdout") if prompt.startswith(t["question"]))
            where, claims = runner.locations(project), []
            for f in task["fields"]:
                for v in f["values"]:
                    fact = v["facts"][0]
                    loc = where.get(fact)
                    if ":" in fact:
                        source = f"{loc['path']}:{loc['line']}"
                    else:
                        source = f"{loc['source']}:{loc['short_id']} L{loc['session_line']}"
                    text_value = {"source": "StationNet", "library": "seagraph"}.get(f["name"], reasons.get(task["id"]))
                    value = v["accept"][0] if f["kind"] != "text" else text_value
                    named = {17.2: "seasonal-naive", 12.6: "ridge"}.get(value, "")
                    claims.append({"field": f["name"], "value": value, "applies_to": named, "sources": [source]})
            open_note = where.get("gbm7-open", {"source": "codex", "short_id": "none"})
            status = [f"{open_note['source']}:{open_note['short_id']}"]
            record = fake_record(json.dumps({"status": task["status"][0], "claims": claims, "status_sources": status}))
            use = {
                "type": "tool_use",
                "id": "1",
                "name": "mcp__lab__Bash",
                "input": {"command": "researchatlas find x"},
            }
            return {**record, "events": [{"message": {"content": [use]}}]}

        acct = runner.account("/cfg/personal", ACCOUNT)
        given = {"holdout": {"account": acct["fingerprint"], "digest": runner.frozen_digest("holdout")[0]}}
        out = runner.run_stage(
            "holdout",
            1,
            "/cfg/personal",
            launch=launch,
            ledger=ledger,
            out=folder / "holdout",
            given=given,
            status=ACCOUNT,
        )
        self.assertEqual(ledger.totals()["attempts"], 39)
        rows = runner.grade("holdout", out)
        self.assertNotIn("arm", rows[0])
        arms = runner.read_json(folder / "holdout-arms.sealed.json")
        s = report.summarize(rows, arms, {}, "holdout")
        self.assertEqual((s["memory_tasks"], len(s["by_task"]), s["lost_blocks"]), (11, 12, []))
        self.assertEqual({a: t["joint"] for a, t in s["totals"].items()}, {"A": 11, "B": 11, "C": 11})
        self.assertEqual(len(s["failed_attempts"]), 1)
        self.assertEqual(s["expansion"][0], "redesign")
        table = report.markdown(s)
        for t in runner.tasks("holdout"):
            self.assertIn(f"| {t['id']} | {t['project']} |", table)
        # Running again starts nothing: every block is complete.
        runner.run_stage(
            "holdout",
            1,
            "/cfg/personal",
            launch=launch,
            ledger=ledger,
            out=folder / "holdout",
            given=given,
            status=ACCOUNT,
        )
        self.assertEqual(len(launched), 39)

    def fake_api_session(self, steps, key_allowed=True):
        """The real CLI, tool server and sandbox; a scripted local API, a throw-away profile and a dummy key."""
        profile = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(profile.cleanup)
        Path(profile.name, "CLAUDE.md").write_text("PRIVATE-MEMORY-MARKER", encoding="utf-8")
        args = runner.stage_arm("tidepool", "B"), "tidepool", runner.system_prompt("B", "tidepool"), "Which gate?"
        see = runner.Watch.see

        def without_key(watch, e):
            return see(watch, {**e, "apiKeySource": "none"} if key_allowed and e.get("subtype") == "init" else e)

        with MockApi(steps) as api, mock.patch.object(runner.Watch, "see", without_key):
            env = {**runner.hermetic_env(), "CLAUDE_CONFIG_DIR": profile.name, "ANTHROPIC_BASE_URL": api.url}
            env |= {"ANTHROPIC_API_KEY": "dummy", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
            return runner.session(*args, env), api.requests

    @unittest.skipUnless(shutil.which("claude"), "needs the Claude Code CLI")
    def test_the_real_cli_is_stopped_when_it_uses_an_api_key(self):
        record, _ = self.fake_api_session(["hello"], key_allowed=False)
        self.assertIn("API key", record["halt"])
        self.assertTrue(record["killed"] and runner.infrastructure_failure(record))

    @unittest.skipUnless(shutil.which("claude"), "needs the Claude Code CLI")
    def test_the_time_limit_ends_a_real_session(self):
        with mock.patch.dict(runner.SESSION, {"seconds": 6}):
            record, _ = self.fake_api_session([("mcp__lab__Bash", {"command": "sleep 40"}), "late"])
        self.assertEqual(record["ended"], "time limit")
        self.assertLess(record["seconds"], 20)
        self.assertFalse(runner.infrastructure_failure(record))  # a model outcome, not a reason to retry

    @unittest.skipUnless(shutil.which("claude"), "needs the Claude Code CLI")
    def test_the_real_cli_against_a_fake_api(self):
        steps = [
            ("mcp__lab__Bash", {"command": "researchatlas find energy gate; ls /mnt /home"}),
            ("mcp__lab__Grep", {"pattern": "19 dB", "path": "~/.researchatlas"}),
            text("answered", ("gate_db", 19, ["x"])),
        ]
        record, requests = self.fake_api_session(steps)
        self.assertEqual(record["ended"], "ok", record["stderr"])
        calls = runner.tool_calls(record["events"])
        self.assertEqual([c[0] for c in calls], ["Bash", "Grep"])
        self.assertIn("lab", calls[0][2].split("\n"))
        self.assertIn("raised to 19 dB", calls[1][2])
        sent = json.dumps(requests)
        self.assertNotIn("PRIVATE-MEMORY-MARKER", sent)
        offered = {t["name"] for t in requests[0]["tools"]} - {"DeferredToolPlaceholder"}
        self.assertEqual(offered, set(runner.TOOL_NAMES))
        self.assertEqual(requests[0]["model"], runner.MODEL)


class ReportTests(unittest.TestCase):
    def rows(self, joint):
        """`joint`: {task: "ABC" verdicts such as "110"}."""
        rows, arms = [], {}
        for task, marks in joint.items():
            for i, (arm, m) in enumerate(zip("ABC", marks, strict=True), 1):
                slot, good = f"{task}-{i}", m == "1"
                arms[slot] = arm
                rows.append(
                    {
                        **{
                            "slot": slot,
                            "task": task,
                            "type": "correction",
                            "project": "p",
                            "infrastructure_failure": False,
                        },
                        **{"correct": good, "supported": good, "joint": good if m != "?" else None, "tokens": 100},
                        **{"seconds": 1, "searches": 1, "cli_cost_usd": 0.0, "cause": None if good else "x"},
                        **{"wrong_kinds": [], "seen": {}, "ended": "ok", "review": []},
                    }
                )
        return rows, arms

    def rule(self, joint):
        return report.summarize(*self.rows(joint), {}, "holdout")["expansion"][0]

    def test_expansion_rule(self):
        base = {f"T{i}": "111" if i < 6 else "000" for i in range(11)}
        self.assertEqual(self.rule(base), "stop")
        self.assertEqual(self.rule({**base, "T6": "011"}), "stop")
        self.assertEqual(self.rule({**base, "T6": "011", "T7": "011"}), "propose")
        self.assertEqual(self.rule({**base, "T0": "100", "T1": "100"}), "propose")
        self.assertEqual(self.rule({t: "111" for t in base}), "redesign")
        self.assertEqual(self.rule({t: "000" for t in base}), "redesign")

    def test_arms_stay_sealed_until_reviews_are_settled(self):
        rows, arms = self.rows({"T1": "1?1", "T2": "111"})
        with self.assertRaises(SystemExit):
            report.summarize(rows, arms, {}, "holdout")
        s = report.summarize(rows, arms, {"T1-2": {"correct": True, "supported": False}}, "holdout")
        self.assertEqual(s["totals"]["B"]["joint"], 1)

    def test_a_lost_block_is_never_half_used(self):
        rows, _ = self.rows({"T1": "111"})
        rows[1]["infrastructure_failure"] = True
        self.assertEqual(report.usable(rows), ({}, ["T1"]))
        again = [{**r, "slot": r["slot"].replace("T1", "T1r"), "infrastructure_failure": False} for r in rows]
        self.assertEqual(report.usable(rows + again)[0]["T1"], again)

    def test_sign_test(self):
        self.assertEqual(report.sign_test(0, 0), 1.0)
        self.assertGreater(report.sign_test(5, 0), 0.05)
        self.assertLess(report.sign_test(6, 0), 0.05)


if __name__ == "__main__":
    unittest.main()

"""Black-box sweep: marker words planted in excluded sessions must not come out of any command (D61).

Only the command line is used, on synthetic sessions of every provider: a root session, its subagents and fork, a later
part, a session whose transcript is gone, a kept finding that cites an excluded session, and tool calls. Independent of
the implementation: it knows nothing about how a command decides. Set SWEEP_ENGINE to run it against another checkout.
"""

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = os.environ.get("SWEEP_ENGINE") or str(Path(__file__).resolve().parent.parent)
ROOT, SUB, FORK, ORPHAN, KEEP = (f"01a{n}619b-827{n}-7000-8000-00000000000{n}" for n in range(1, 6))
CLAUDE, AGENT = "1a2b3c4d-1111-4222-8333-444455556666", "ab12cd34ef567890"
CHAT, COPILOT_AGENT, TRANSCRIPT = (f"c{n}c{n}c{n}c{n}-1111-4222-8333-444455556666" for n in range(1, 4))
GRAVITY, GRAVITY_SUB = (f"d{n}d{n}d{n}d{n}-1111-4222-8333-444455556666" for n in range(1, 3))
WORD = "amberfact"  # in every session and finding, so that one search would return them all
STAMP = "2026-10-10T10:00:00.000Z"
MARKERS = {
    **{"root": "zqroot", "part2": "zqpart", "subagent": "zqsub", "fork": "zqfork", "orphan": "zqorphan"},
    **{"claude": "zqclaude", "claude_subagent": "zqagent", "copied": "zqcopied", "path": "zqpath", "tool": "zqtool"},
    **{"copilot_chat": "zqchat", "copilot_agent": "zqcopagent", "copilot_transcript": "zqtranscript"},
    **{"antigravity": "zqgravity", "antigravity_subagent": "zqgravsub", "subagent_tool": "zqchildtool"},
}
OTHERS = {  # provider sessions besides Codex and Claude: marker -> (source, id)
    **{"copilot_chat": ("copilot", CHAT), "copilot_agent": ("copilot", COPILOT_AGENT)},
    **{"copilot_transcript": ("copilot", TRANSCRIPT), "antigravity": ("antigravity", GRAVITY)},
    "antigravity_subagent": ("antigravity", GRAVITY_SUB),
}
TOOLS = (MARKERS["tool"], MARKERS["subagent_tool"])
EVERY_RULE = [ROOT[:13], ORPHAN[:13], CHAT, *(sid[:8] for sid in (CLAUDE, COPILOT_AGENT, TRANSCRIPT, GRAVITY))]


class Lab:
    def __init__(self, folder, private=False):
        """`private`: put everything to be excluded in its own folder, for the folder rule."""
        self.home, self.project = Path(folder) / "atlas", Path(folder) / "project"
        self.cwd = self.project / "private" if private else self.project
        self.cwd.mkdir(parents=True)
        self.home.mkdir()
        self.data = self.cwd / f"{MARKERS['path']}.csv"
        self.data.write_text("x", encoding="utf-8")
        self.rules()
        m = MARKERS
        say = "Always use snake_case names in Python code"
        self.orphan = self.codex(ORPHAN, f"{say} {m['orphan']}")
        self.codex(ROOT, f"{say} {m['root']}. Data: {self.data.as_posix()}", tool=MARKERS["tool"])
        # Outside the folder that the folder rule names: only their parent is inside.
        self.codex(SUB, m["subagent"], cwd=self.project, tool=m["subagent_tool"], parent_thread_id=ROOT)
        self.codex(FORK, m["fork"], cwd=self.project, forked_from_id=ROOT)
        self.codex(KEEP, f"{say} keeper", cwd=self.project, tool="keepertool")
        self.claude(CLAUDE, f"{say} {m['claude']}")
        self.claude(CLAUDE, m["claude_subagent"], agent=AGENT)
        self.copilot(say)
        self.antigravity(say)
        for source, sid, part, marker in (
            *(("codex", ROOT, "", "root"), ("codex", ROOT, "_2", "part2"), ("codex", SUB, "", "subagent")),
            *(("codex", FORK, "", "fork"), ("codex", ORPHAN, "", "orphan"), ("claude", CLAUDE, "", "claude")),
            ("claude", AGENT, "", "claude_subagent"),
            *((source, sid, "", marker) for marker, (source, sid) in OTHERS.items()),
        ):
            self.finding(source, sid, m[marker], part)
        self.finding("codex", KEEP, "keeper")
        self.finding("codex", KEEP, m["copied"], "_2", cites=ROOT)
        self.run("extract")
        self.orphan.unlink()
        self.run("refresh")
        self.run("observations", "update")

    def rules(self, ids=(), folders=()):
        q = json.dumps
        text = f"""[sources]
codex_sessions = {q(str(self.home / "codex"))}
claude_projects = {q(str(self.home / "claude"))}
antigravity_data = {q([str(self.home / "gravity/*")])}
[sources.copilot]
chat_dirs = [{{ path = {q(str(self.home / "copilot/chat"))}, cwd = {q(str(self.cwd))} }}]
agent_state = {q(str(self.home / "copilot/state"))}
vscode_storage = {q(str(self.home / "copilot/vscode"))}
[project]
name = "lab"
work_dir = "work"
knowledge_dir = "projects/lab/knowledge"
roots = [{q(str(self.project))}]
cwd_also = []
exclude_cwd = {q([str(self.home), *map(str, folders)])}
exclude_ids = {q(list(ids))}
[paths]
roots = [{q(str(self.project))}]
verify_timeout_s = 5
max_session_ids = 20
[limits]
user_text = 8000
agent_final = 40000
agent_commentary = 2000
tool_input = 400
subagent_result = 3000
[knowledge]
abbreviations = {{}}
new_path_min_sessions = 1
"""
        (self.home / "config.toml").write_text(text, encoding="utf-8")

    def write(self, path, rows):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        return path

    def codex(self, sid, text, tool="", cwd=None, **meta):
        def item(kind, payload):
            return {"timestamp": STAMP, "type": kind, "payload": payload}

        head = {"id": sid, "cwd": str(cwd or self.cwd), "cli_version": "0.161.0", "source": "cli", "timestamp": STAMP}
        body = {"type": "message", "role": "user", "content": [{"type": "input_text", "text": f"{WORD} {text}"}]}
        rows = [item("session_meta", {**head, **meta}), item("response_item", body)]
        if tool:
            call = {"type": "function_call", "name": "exec_command", "call_id": f"call_{tool}"}
            command = json.dumps({"cmd": f"pytest tests/{tool}.py", "workdir": str(cwd or self.cwd)})
            rows.append(item("response_item", {**call, "arguments": command}))
            output = {"type": "function_call_output", "call_id": call["call_id"], "output": f"1 failed {WORD}"}
            rows.append(item("response_item", output))
        return self.write(self.home / "codex/2026/10/10" / f"rollout-2026-10-10T10-00-00-{sid}.jsonl", rows)

    def claude(self, sid, text, agent=None):
        base = {"timestamp": STAMP, "cwd": str(self.cwd), "version": "2.0.1", "sessionId": sid, "type": "user"}
        row = {**base, "message": {"role": "user", "content": f"{WORD} {text}"}}
        row |= {"isSidechain": True, "agentId": agent} if agent else {"origin": {"kind": "human"}}
        name = f"{sid}/subagents/agent-{agent}.jsonl" if agent else f"{sid}.jsonl"
        self.write(self.home / "claude/-lab" / name, [row])

    def copilot(self, say):
        """The three kinds of Copilot session that extract reads: a chat log, an agent session and a transcript."""

        def events(marker):
            start = {"producer": "copilot-agent", "copilotVersion": "1.0.1", "context": {"cwd": str(self.cwd)}}
            for n, (kind, data) in enumerate(
                (("session.start", start), ("user.message", {"content": f"{WORD} {say} {MARKERS[marker]}"}))
            ):
                yield {"type": kind, "data": data, "id": f"e{n}", "timestamp": STAMP, "parentId": None}

        request = {"requestId": "r1", "timestamp": 1791626400000, "response": [], "result": {}}
        request |= {"message": {"text": f"{WORD} {say} {MARKERS['copilot_chat']}"}, "variableData": {"variables": []}}
        chat = {"version": 3, "creationDate": 1791626400000, "sessionId": CHAT, "requests": [request]}
        folder = self.home / "copilot"
        self.write(folder / "chat" / f"{CHAT}.jsonl", [{"kind": 0, "v": chat}])
        self.write(folder / "state" / COPILOT_AGENT / "events.jsonl", events("copilot_agent"))
        store = folder / "vscode/0123456789abcdef0123456789abcdef/GitHub.copilot-chat/transcripts"
        self.write(store / f"{TRANSCRIPT}.jsonl", events("copilot_transcript"))

    def antigravity(self, say):
        root, rows = self.home / "gravity/cli", []
        for sid, marker, parent in ((GRAVITY, "antigravity", ""), (GRAVITY_SUB, "antigravity_subagent", GRAVITY)):
            text = f"<USER_REQUEST>\n{WORD} {say} {MARKERS[marker]}\n</USER_REQUEST>"
            step = {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "status": "DONE"}
            log = root / "brain" / sid / ".system_generated/logs/transcript_full.jsonl"
            self.write(log, [{**step, "created_at": "2026-10-10T10:00:00Z", "content": text}])
            rows.append((sid, "", json.dumps([self.cwd.as_uri()]), parent))
        con = sqlite3.connect(root / "conversation_summaries.db")
        columns = "conversation_id TEXT, title TEXT, workspace_uris TEXT, parent_conversation_id TEXT"
        con.execute(f"CREATE TABLE conversation_summaries ({columns})")
        con.executemany("INSERT INTO conversation_summaries VALUES (?, ?, ?, ?)", rows)
        con.commit()
        con.close()

    def finding(self, source, sid, marker, part="", cites=None):
        short = sid[:13] if source == "codex" else sid[:8]
        cite = f"[{source}:{cites[:13] if cites else short} 2026-10-10 L8]"
        path = self.home / "projects/lab/findings" / f"{source}_{short}{part}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        head = f"# Findings: {source}:{short} — Lab\n- summary: {marker}\n\n## RESULTS\n"
        path.write_text(f"{head}- The {WORD} is {marker} | {cite}\n", encoding="utf-8")
        return path

    def call(self, *argv, engine=None):
        """(exit code, output) of one command."""
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
        argv = [sys.executable, "-B", "-m", "atlaslib", "--config", str(self.home / "config.toml"), *argv]
        proc = subprocess.run(argv, cwd=engine or ENGINE, env=env, capture_output=True, timeout=120)
        return proc.returncode, (proc.stdout + proc.stderr).decode("utf-8", "replace")

    def run(self, *argv, engine=None):
        """Output of a command that must succeed."""
        code, text = self.call(*argv, engine=engine)
        if code or "Traceback" in text:
            raise AssertionError(f"{' '.join(argv)}: exit {code}: {text[-600:]}")
        return text

    def queries(self):
        """Every read-only command that can print something about a session."""
        yield from (("find", "--limit", "50", *option, WORD) for option in ((), ("--ranked",), ("--per-session", "5")))
        yield from (("find", "--open", WORD), ("find", "--current", WORD), ("find", "csv"))
        # A search for the marker itself repeats it in "No match for ...": search for a word next to it instead.
        yield from (("find", "--limit", "50", sid[:13]) for sid in (ROOT, SUB, FORK, ORPHAN))
        yield from (("read", f"codex:{sid[:13]}") for sid in (ROOT, SUB, FORK, ORPHAN))
        yield from (("read", f"claude:{CLAUDE[:8]}"), ("read", f"claude:{AGENT[:8]}"))
        yield from (("read", f"{source}:{sid[:8]}") for source, sid in OTHERS.values())
        yield from (("find", "--limit", "50", sid[:8]) for _, sid in OTHERS.values())
        yield from (("instructions",), ("instructions", "--standing"), ("state",))
        yield from (("observations", "read"), ("observations", "search", WORD, "failed"))
        yield from (("retrieve", WORD), ("retrieve", "--include-tools", WORD, "failed"))
        yield from (("tool-result", "--call-id", f"call_{name}") for name in (*TOOLS, "keepertool"))
        yield ("read", f"codex:{KEEP[:13]}")

    def writers(self):
        yield from (("paths", "--no-verify"), ("paths",), ("extract",), ("refresh",), ("observations", "update"))

    def save(self):
        """Keep a copy of the generated files: some commands update them, and each must start from the same state."""
        shutil.rmtree(self.home.parent / "saved", ignore_errors=True)
        shutil.copytree(self.home / "work", self.home.parent / "saved")

    def restore(self):
        shutil.rmtree(self.home / "work")
        shutil.copytree(self.home.parent / "saved", self.home / "work")

    def refusal(self, argv, phase):
        """Words of the documented refusal of a command, or None when it must succeed. A crash is neither.

        phase "open": nothing is excluded. "ruled": rules were just added. "refreshed": rules, then refresh."""
        if argv[0] == "read" and not argv[1].endswith(KEEP[:13]):
            if argv[1].endswith(ORPHAN[:13]) or phase == "refreshed":
                return "no indexed session"
            return "is excluded by the configuration" if phase == "ruled" else None
        if argv[0] == "tool-result" and "keeper" not in argv[2] and phase != "open":
            return "no matching action/result pair"
        if phase == "ruled" and argv[0] in ("instructions", "retrieve"):
            return "stale or incompatible index"
        if phase == "ruled" and argv[0] == "paths":
            return "run extract before paths"
        return None

    def sweep(self, commands, phase):
        """Run each command once from the same state. Returns ({command: markers it printed}, [commands that did not end
        as documented], {commands that showed the session that nothing excludes})."""
        self.save()
        leaks, wrong, kept = {}, [], set()
        for argv in commands:
            self.restore()
            name, refusal = " ".join(argv), self.refusal(argv, phase)
            code, text = self.call(*argv)
            if "Traceback" in text or (bool(code) if refusal is None else not code or refusal not in text):
                wrong.append(f"{name}: exit {code}, expected {refusal or 'success'}: {text[-200:]}")
            found = sorted(k for k, m in MARKERS.items() if m in text.lower() and m not in name.lower())
            if argv[0] == "tool-result" and "keeper" not in name and "1 failed" in text:
                found.append("tool output")
            if found:
                leaks[name] = found
            if "keeper" in text or KEEP in text:
                kept.add(name)
        return leaks, wrong, kept


class SweepTests(unittest.TestCase):
    maxDiff = None

    def lab(self, **kw):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return Lab(Path(folder.name).resolve(), **kw)

    def sweep(self, lab, **rules):
        """The leaks are compared first, so that a run against older code fails on what it shows."""
        queries, writers = list(lab.queries()), list(lab.writers())
        before, wrong, visible = lab.sweep([*queries, *writers], "open")
        shown = {name for names in before.values() for name in names}
        self.assertEqual(shown, {*MARKERS, "tool output"})  # the sweep can see every marker while nothing is excluded
        self.assertEqual(wrong, [])
        # These prove something below: without a rule each of them prints excluded text. The others never do.
        silent = {" ".join(q) for q in (*queries, *writers)} - set(before)
        expected = {f"find --current {WORD}", "state", "extract", "observations update"}
        expected |= {f"read codex:{x[:13]}" for x in (KEEP, ORPHAN)} | {"tool-result --call-id call_keepertool"}
        self.assertEqual(silent, expected)
        self.assertGreaterEqual(len(visible), 12)

        lab.restore()
        lab.rules(**rules)
        leaks, wrong, kept = lab.sweep([*queries, *writers], "ruled")
        self.assertEqual(leaks, {}, "right after the rule was added")
        self.assertEqual(wrong, [])
        refused = {" ".join(q) for q in queries if lab.refusal(q, "ruled")}
        self.assertEqual(visible - kept, visible & refused)  # allowed content stays, except in a documented refusal

        lab.restore()
        lab.run("refresh")
        lab.run("observations", "update")
        leaks, wrong, kept = lab.sweep([*queries, *writers], "refreshed")
        self.assertEqual(leaks, {}, "after refresh")
        self.assertEqual(wrong, [])
        self.assertEqual(kept, visible)
        lab.restore()
        work = lab.home / "work"
        text = {p.relative_to(work).as_posix(): p.read_bytes().lower() for p in work.rglob("*") if p.is_file()}
        self.assertGreater(len(text), 5)
        self.assertEqual({n: k for n, t in text.items() for k, m in MARKERS.items() if m.encode() in t}, {})

    def test_id_rules(self):
        self.sweep(self.lab(), ids=EVERY_RULE)

    def test_folder_rule(self):
        lab = self.lab(private=True)
        self.sweep(lab, folders=[lab.cwd])

    def found(self, lab, *option):
        """Markers in the findings and sessions that one search shows, without the shared path and tool."""
        text = lab.run("find", "--limit", "50", *option, WORD)
        self.assertIn("keeper", text)
        return {name for name, marker in MARKERS.items() if marker in text} - {"path", "tool", "subagent_tool"}

    def test_each_copilot_and_antigravity_session_on_its_own(self):
        """One rule hides exactly its own session, and for Antigravity the subagent with it. All others stay visible."""
        lab = self.lab()
        everything = {name for name in MARKERS if name not in ("path", "tool", "subagent_tool")}
        reads = {marker: ("read", f"{source}:{sid[:8]}") for marker, (source, sid) in OTHERS.items()}
        for marker, (_, sid) in OTHERS.items():
            gone = {"antigravity", "antigravity_subagent"} if marker == "antigravity" else {marker}
            with self.subTest(marker):
                lab.rules()
                lab.run("refresh")
                self.assertEqual(self.found(lab), everything)
                self.assertIn(MARKERS[marker], lab.run(*reads[marker]))
                lab.rules(ids=[sid[:8]])
                for refusal in ("is excluded by the configuration", "no indexed session"):  # before and after refresh
                    for option in ((), ("--ranked",)):
                        self.assertEqual(self.found(lab, *option), everything - gone, refusal)
                    for name in gone:
                        code, text = lab.call(*reads[name])
                        self.assertEqual((code, MARKERS[name] in text, refusal in text), (1, False, True), text)
                    report = lab.run("refresh")
                for name in gone:
                    source, other = OTHERS[name]
                    self.assertIn(f"{source}_{other[:8]}.md", report)

    def test_a_deleted_copilot_or_antigravity_log_keeps_its_folder_rule(self):
        lab = self.lab(private=True)
        shutil.rmtree(lab.home / "copilot/state" / COPILOT_AGENT)
        shutil.rmtree(lab.home / "gravity/cli/brain" / GRAVITY)
        lab.run("refresh")
        self.assertLessEqual({"copilot_agent", "antigravity"}, self.found(lab))
        lab.rules(folders=[lab.cwd])
        for _ in range(2):  # at once, and after refresh
            self.assertEqual(self.found(lab), set())
            lab.run("refresh")

    def curated(self, lab):
        """Knowledge, state, handover and fact, each with its own marker and a citation of the excluded session."""
        kdir, cite = lab.home / "projects/lab/knowledge", f"[codex:{ROOT[:13]} 2026-10-10]"
        (kdir / "handovers").mkdir(parents=True, exist_ok=True)
        head = "Updated UTC: 2026-10-10T11:00:00Z\nRevision: 1\nProject: lab\nBase: main\n"
        for name, text in (
            ("decisions.md", f"# D\n\n## Lab\n- {WORD} zqcurated {cite}\n"),
            ("CURRENT_STATE.md", f"# Project state\n{head}Objective: zqstate {cite}\nNext safe action: none\n"),
            ("handovers/t-1.md", f"# t-1\nTask: t-1\nProject: lab\nObjective: zqhandover {cite}\n"),
        ):
            (kdir / name).write_text(text, encoding="utf-8")
        when = ("--recorded-at", "2026-10-10T11:00:00Z", "--valid-from", "2026-10-10T11:00:00Z")
        what = ("--id", "f1", "--subject", "lab", "--predicate", "status", "--value", "zqfact", "--evidence-id", "e1")
        self.assertIn("Recorded", lab.run("facts", "record", *what, *when, "--citation", cite))
        return kdir

    def test_limit_curated_notes_are_reported_and_still_shown(self):
        lab = self.lab()
        kdir = self.curated(lab)
        lab.rules(ids=[ROOT[:13]])
        report = lab.run("refresh").replace("\\", "/")
        self.assertIn("zqcurated", lab.run("find", WORD))
        self.assertIn("zqstate", lab.run("state"))
        when = ("--as-of", "2026-10-11T00:00:00Z")
        self.assertIn("zqfact", lab.run("facts", "query", *when))
        self.assertIn("zqfact", lab.run("retrieve", "--strategy", "facts", *when, "lab", "status"))
        self.assertIn("zqcurated", lab.run("retrieve", "--strategy", "knowledge", WORD))
        for place in ("decisions.md:4", "CURRENT_STATE.md:6", "handovers/t-1.md:4", "temporal-facts.jsonl:1"):
            self.assertIn(f"projects/lab/knowledge/{place}\n", report.replace("\r", ""))
        self.assertIn("zqhandover", (kdir / "handovers/t-1.md").read_text(encoding="utf-8"))

    def test_limit_findings_stay_readable_on_disk(self):
        """The commands are the only barrier. Anything that opens the files still finds every marker."""
        lab = self.lab()
        folder = lab.home / "projects/lab/findings"

        def on_disk():
            text = "".join(p.read_text(encoding="utf-8") for p in folder.glob("*.md"))
            return {name for name, marker in MARKERS.items() if marker in text}

        before = on_disk()
        lab.rules(ids=EVERY_RULE)
        report = lab.run("refresh").replace("\\", "/")
        self.assertEqual(on_disk(), before)
        self.assertGreater(len(before), 6)
        self.assertIn(f"findings/codex_{ROOT[:13]}.md", report)

    def test_limit_a_legacy_orphan_has_no_known_folder_or_parent(self):
        """A session that left the index before `departed.jsonl` existed: only a rule for its own id can apply."""
        lab = self.lab(private=True)
        lab.codex(FORK, "x", forked_from_id=ROOT).unlink()
        lab.run("extract")
        record = lab.home / "work/departed.jsonl"
        self.assertIn(ORPHAN, record.read_text(encoding="utf-8"))
        record.unlink()  # as an earlier version left it
        lab.rules(ids=[ROOT[:13]], folders=[lab.cwd])
        waiting = lab.run("find", "--limit", "50", WORD)
        self.assertIn("are not searched until the exclusion rules can be checked", waiting)
        self.assertNotIn(MARKERS["orphan"], waiting)
        lab.run("extract")
        after = lab.run("find", "--limit", "50", WORD)
        self.assertNotIn(MARKERS["root"], after)
        for marker in ("orphan", "fork"):  # in the excluded folder, and a fork of the excluded session: nobody can tell
            line = next(x for x in after.split("\n") if MARKERS[marker] in x)
            self.assertIn("[source no longer indexed]", line)
        lab.rules(ids=[ORPHAN[:13], FORK[:13]])
        after = lab.run("find", "--limit", "50", WORD)
        self.assertNotIn(MARKERS["orphan"], after)
        self.assertNotIn(MARKERS["fork"], after)


class StaleStatusTests(unittest.TestCase):
    """No command may present a stored check as what is on disk now."""

    TIME = r"\d{4}-\d\d-\d\dT[\d:]+Z"
    PAST = re.compile(rf"last checked {TIME}: |\[unchecked\]|checked=(?:never|{TIME})")

    def test_every_status_of_a_deleted_file_is_dated(self):
        with tempfile.TemporaryDirectory() as folder:
            lab = Lab(Path(folder).resolve())
            name = lab.data.as_posix()
            for mark, part in (("", "_3"), (" ✓exists", "_4"), (" ✓exists", "_5")):
                path = lab.finding("codex", KEEP, "keeper", part)
                line = f"- The {WORD} csv | paths: `{name}`{mark} | [codex:{KEEP[:13]} 2026-10-10 L8]\n"
                path.write_text(f"# Findings: x\n\n## DATA\n{line}", encoding="utf-8")
            lab.run("refresh")
            lab.run("check-claims", str(path))
            lab.data.unlink()
            for when, state in (("before refresh", "existed"), ("after refresh", "missing")):
                shown = 0
                for argv in (q for q in lab.queries() if not lab.refusal(q, "open")):
                    for line in lab.run(*argv).replace("\\", "/").split("\n"):
                        if name in line and ("paths: " in line or "status=" in line):
                            shown += 1
                            self.assertRegex(line, self.PAST, (when, argv))
                            self.assertNotRegex(line, "✓exists|: exists", (when, argv))
                            self.assertRegex(line, f": {state}|status=(exists|missing) checked=", (when, argv))
                self.assertGreater(shown, 8, when)
                lab.run("refresh")


if __name__ == "__main__":
    unittest.main()

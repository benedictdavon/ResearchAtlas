"""Black-box sweep: marker words planted in excluded sessions must not come out of any command (D61).

Only the command line is used, on synthetic Codex and Claude sessions: a root session, its subagents and fork, a later
part, a session whose transcript is gone, a kept finding that cites an excluded session, and tool calls. Independent of
the implementation: it knows nothing about how a command decides. Set SWEEP_ENGINE to run it against another checkout.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = os.environ.get("SWEEP_ENGINE") or str(Path(__file__).resolve().parent.parent)
ROOT, SUB, FORK, ORPHAN, KEEP = (f"01a{n}619b-827{n}-7000-8000-00000000000{n}" for n in range(1, 6))
CLAUDE, AGENT = "1a2b3c4d-1111-4222-8333-444455556666", "ab12cd34ef567890"
WORD = "amberfact"  # in every session and finding, so that one search would return them all
STAMP = "2026-10-10T10:00:00.000Z"
MARKERS = {
    **{"root": "zqroot", "part2": "zqpart", "subagent": "zqsub", "fork": "zqfork", "orphan": "zqorphan"},
    **{"claude": "zqclaude", "claude_subagent": "zqagent", "copied": "zqcopied", "path": "zqpath", "tool": "zqtool"},
}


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
        self.codex(ROOT, f"{say} {m['root']}. Data: {self.data.as_posix()}", tool=True)
        self.codex(SUB, m["subagent"], parent_thread_id=ROOT)
        self.codex(FORK, m["fork"], forked_from_id=ROOT)
        self.codex(KEEP, f"{say} keeper", cwd=self.project)
        self.claude(CLAUDE, f"{say} {m['claude']}")
        self.claude(CLAUDE, m["claude_subagent"], agent=AGENT)
        for source, sid, part, marker in (
            *(("codex", ROOT, "", "root"), ("codex", ROOT, "_2", "part2"), ("codex", SUB, "", "subagent")),
            *(("codex", FORK, "", "fork"), ("codex", ORPHAN, "", "orphan"), ("claude", CLAUDE, "", "claude")),
            ("claude", AGENT, "", "claude_subagent"),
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

    def codex(self, sid, text, tool=False, cwd=None, **meta):
        def item(kind, payload):
            return {"timestamp": STAMP, "type": kind, "payload": payload}

        head = {"id": sid, "cwd": str(cwd or self.cwd), "cli_version": "0.161.0", "source": "cli", "timestamp": STAMP}
        body = {"type": "message", "role": "user", "content": [{"type": "input_text", "text": f"{WORD} {text}"}]}
        rows = [item("session_meta", {**head, **meta}), item("response_item", body)]
        if tool:
            call = {"type": "function_call", "name": "exec_command", "call_id": f"call_{MARKERS['tool']}"}
            command = json.dumps({"cmd": f"pytest tests/{MARKERS['tool']}.py", "workdir": str(self.cwd)})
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

    def finding(self, source, sid, marker, part="", cites=None):
        short = sid[:13] if source == "codex" else sid[:8]
        cite = f"[{source}:{cites[:13] if cites else short} 2026-10-10 L8]"
        path = self.home / "projects/lab/findings" / f"{source}_{short}{part}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        head = f"# Findings: {source}:{short} — Lab\n- summary: {marker}\n\n## RESULTS\n"
        path.write_text(f"{head}- The {WORD} is {marker} | {cite}\n", encoding="utf-8")
        return path

    def run(self, *argv):
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
        argv = [sys.executable, "-B", "-m", "atlaslib", "--config", str(self.home / "config.toml"), *argv]
        proc = subprocess.run(argv, cwd=ENGINE, env=env, capture_output=True, timeout=120)
        return (proc.stdout + proc.stderr).decode("utf-8", "replace")

    def queries(self):
        """Every read-only command that can print something about a session."""
        yield from (("find", "--limit", "50", *option, WORD) for option in ((), ("--ranked",), ("--per-session", "5")))
        yield from (("find", "--open", WORD), ("find", "--current", WORD), ("find", "csv"))
        # A search for the marker itself repeats it in "No match for ...": search for a word next to it instead.
        yield from (("find", "--limit", "50", sid[:13]) for sid in (ROOT, SUB, FORK, ORPHAN))
        yield from (("read", f"codex:{sid[:13]}") for sid in (ROOT, SUB, FORK, ORPHAN))
        yield from (("read", f"claude:{CLAUDE[:8]}"), ("read", f"claude:{AGENT[:8]}"))
        yield from (("instructions",), ("instructions", "--standing"), ("state",))
        yield from (("observations", "read"), ("observations", "search", WORD, "failed"))
        yield from (("retrieve", WORD), ("retrieve", "--include-tools", WORD, "failed"))
        yield ("tool-result", "--call-id", f"call_{MARKERS['tool']}")

    def writers(self):
        yield from (("paths", "--no-verify"), ("paths",), ("extract",), ("refresh",), ("observations", "update"))

    def save(self):
        """Keep a copy of the generated files: some commands update them, and each must start from the same state."""
        shutil.rmtree(self.home.parent / "saved", ignore_errors=True)
        shutil.copytree(self.home / "work", self.home.parent / "saved")

    def restore(self):
        shutil.rmtree(self.home / "work")
        shutil.copytree(self.home.parent / "saved", self.home / "work")

    def leaks(self, commands):
        """{command: markers it printed}. The tool-result query contains its own marker, so that one is not counted."""
        self.save()
        out = {}
        for argv in commands:
            self.restore()
            text, asked = self.run(*argv).lower(), " ".join(argv).lower()
            found = sorted(name for name, marker in MARKERS.items() if marker in text and marker not in asked)
            if argv[0] == "tool-result" and "1 failed" in text:
                found.append("tool output")
            if found:
                out[" ".join(argv)] = found
        return out


class SweepTests(unittest.TestCase):
    maxDiff = None

    def lab(self, **kw):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return Lab(Path(folder.name).resolve(), **kw)

    def sweep(self, lab, **rules):
        before = lab.leaks(lab.queries())
        shown = {name for names in before.values() for name in names}
        self.assertEqual(shown, {*MARKERS, "tool output"})  # the sweep can see every marker while nothing is excluded
        lab.rules(**rules)
        self.assertEqual(lab.leaks(lab.queries()), {}, "right after the rule was added")
        self.assertEqual(lab.leaks(lab.writers()), {}, "commands that update the atlas, each run first")
        lab.restore()
        lab.run("refresh")
        lab.run("observations", "update")
        self.assertEqual(lab.leaks([*lab.queries(), *lab.writers()]), {}, "after refresh")
        self.assertIn("keeper", lab.run("find", WORD))
        kept = [p for p in (lab.home / "work").rglob("*") if p.is_file()]
        text = {p.name: p.read_text(encoding="utf-8", errors="replace").lower() for p in kept}
        stored = {n: [k for k, m in MARKERS.items() if m in t] for n, t in text.items()}
        self.assertEqual({n: k for n, k in stored.items() if k}, {}, "generated files")

    def test_id_rules(self):
        self.sweep(self.lab(), ids=[ROOT[:13], ORPHAN[:13], CLAUDE[:8]])

    def test_folder_rule(self):
        lab = self.lab(private=True)
        self.sweep(lab, folders=[lab.cwd])

    def test_what_exclusion_does_not_do(self):
        """Known limits, stated in D61: kept files stay on disk, and curated knowledge pages stay searchable."""
        lab = self.lab()
        page = lab.home / "projects/lab/knowledge/decisions.md"
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(f"# D\n\n## Lab\n- {WORD} zqcurated [codex:{ROOT[:13]} 2026-10-10]\n", encoding="utf-8")
        lab.rules(ids=[ROOT[:13]])
        report = lab.run("refresh").replace("\\", "/")
        self.assertIn("zqcurated", lab.run("find", WORD))
        self.assertIn("knowledge/decisions.md:4", report)
        kept = lab.home / f"projects/lab/findings/codex_{ROOT[:13]}.md"
        self.assertIn(MARKERS["root"], kept.read_text(encoding="utf-8"))
        self.assertIn(f"findings/{kept.name}", report)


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
                for argv in lab.queries():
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

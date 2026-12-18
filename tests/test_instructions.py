"""Only synthetic projects and transcripts."""

import unittest

from test_atlas import CX_ROOT, ROOT_DP, TS2, cl_tool_result, cl_user, cx_meta, cx_msg, dump_jsonl, make_config
from test_cache import CL, CL2, CacheCase
from test_handoff import t3_inline, t3_message

from atlaslib.core import work_paths
from atlaslib.instructions import select


class GuidanceTests(CacheCase):
    def test_order_and_sources(self):
        self.session(
            CL,
            ROOT_DP,
            [
                cl_user("Always import math. Now use snake_case for variable names.", ts=TS2),
                cl_tool_result("Always import TOOL_CANARY."),
            ],
        )
        dump_jsonl(
            self.tmp / "codex/sessions" / f"rollout-2026-10-10T00-00-00-{CX_ROOT}.jsonl",
            [
                cx_meta(CX_ROOT),
                cx_msg("user", "Use the old_prefix for variable names."),
                cx_msg("assistant", "Always import ASSISTANT_CANARY.", phase="final_answer"),
            ],
        )
        self.assertEqual(self.run_cli("extract")[0], 0)
        index = work_paths(self.cfg)["sessions_index"]
        before = index.read_bytes()
        rc, text = self.run_cli("instructions")
        self.assertEqual(rc, 0, text)
        self.assertIn(f"[X{CX_ROOT[:13]}#", text)
        self.assertIn(f"[C{CL[:8]}#", text)
        self.assertLess(text.index("old_prefix"), text.index("math"))
        self.assertLess(text.index("math"), text.index("snake_case"))
        self.assertNotIn("CANARY", text)
        self.assertEqual(self.run_cli("instructions")[1], text)
        self.assertEqual(index.read_bytes(), before)

    def test_eligibility(self):
        self.session(
            CL,
            ROOT_DP,
            [
                cl_user(t3_inline([t3_message("user", "Always import OLD_CANARY.")], "Always import json.")),
                cl_user("> Always import QUOTE_CANARY."),
                cl_user("```python\nimport CODE_CANARY\n```"),
            ],
        )
        self.session(CL2, ROOT_DP + "_other", [cl_user("Always import EXTRA_CANARY.")])
        self.assertEqual(self.run_cli("extract")[0], 0)
        rc, text = self.run_cli("instructions")
        self.assertEqual(rc, 0, text)
        self.assertIn("import json", text)
        self.assertNotIn("CANARY", text)

    def test_missing_stale_and_changed(self):
        self.assertEqual(self.run_cli("instructions")[0], 1)
        self.session(CL, ROOT_DP, [cl_user("Always import SECRET_CANARY.")])
        self.assertEqual(self.run_cli("extract")[0], 0)
        idx = work_paths(self.cfg)["sessions_index"]
        original = self.index()[CL]
        for row in (
            dict(original, stale=True),
            dict(original, fingerprint="old"),
            dict(original, short_id="../escape"),
            dict(original, n_user_msgs=3),
            dict(original, id=CL2),
        ):
            dump_jsonl(idx, [row])
            rc, text = self.run_cli("instructions")
            self.assertEqual(rc, 1, text)
            self.assertNotIn("SECRET_CANARY", text)
        dump_jsonl(idx, [original])
        _, cfg_path = make_config(self.tmp, roots=(ROOT_DP + "/sibling",))
        self.assertNotIn("SECRET_CANARY", self.run_cli("instructions", cfg_path=cfg_path)[1])

    def test_budget(self):
        self.session(CL, ROOT_DP, [cl_user("Always import " + chr(0x754C) * 15 + ". Always import json.")])
        self.assertEqual(self.run_cli("extract")[0], 0)
        self.assertEqual(self.run_cli("instructions", "--budget", "127")[0], 2)
        for cap in (128, 180, 246, 500):
            rc, text = self.run_cli("instructions", "--budget", str(cap))
            self.assertEqual(rc, 0, text)
            self.assertLessEqual(len(text.replace("\n", "\r\n").encode()), cap)
        self.assertIn(chr(0x754C) * 15, text)


class SelectionTests(unittest.TestCase):
    def test_whole_sentences(self):
        turns = [("a", "Always import math."), ("b", "Always import json.")]
        text, ids = select(turns, 28)
        self.assertEqual(ids, ["b"])
        self.assertEqual(text, "[b:0] Always import json.")
        self.assertEqual(select(turns, 1), ("", []))

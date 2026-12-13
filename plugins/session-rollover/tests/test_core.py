import json, os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import rollover_core as rc


class T(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["CLAUDE_PLUGIN_DATA"] = self.tmp.name
        self.addCleanup(self.tmp.cleanup)

    def fields(self, **kw):
        d = {"project": "p", "topic": "t", "meta_prompt": "Goal: x", "goal": "g", "next_steps": ["(Claude) a"]}
        d.update(kw)
        return d

    def test_sanitize(self):
        self.assertEqual(rc.sanitize("C:\\a b/../x"), "C--a-b----x")
        self.assertEqual(rc.sanitize("..."), "x")

    def test_claim_once_and_deleted(self):
        rc.note_path("C:/w").write_text(json.dumps({"handoff": "h", "ts": time.time()}))
        self.assertEqual(rc.claim_note("C:/w")["handoff"], "h")
        self.assertIsNone(rc.claim_note("C:/w"))
        self.assertEqual(list((Path(self.tmp.name) / "notes").iterdir()), [])

    def test_stale_dropped(self):
        rc.note_path("C:/w").write_text(json.dumps({"handoff": "h", "ts": time.time() - 7 * 3600}))
        self.assertIsNone(rc.claim_note("C:/w"))

    def test_other_cwd_untouched(self):
        rc.note_path("C:/a").write_text(json.dumps({"handoff": "h", "ts": time.time()}))
        self.assertIsNone(rc.claim_note("C:/b"))
        self.assertTrue(rc.note_path("C:/a").exists())

    def test_session_start_records_and_injects(self):
        rc.note_path("C:/w").write_text(json.dumps({"handoff": "H.md", "at": "now", "ts": time.time()}))
        out = rc.session_start(json.dumps({"session_id": "../evil", "cwd": "C:/w", "transcript_path": "t"}))
        self.assertIn("H.md", out["hookSpecificOutput"]["additionalContext"])
        self.assertTrue((Path(self.tmp.name) / "sessions" / "evil.json").exists())
        self.assertIsNone(rc.session_start(json.dumps({"session_id": "s", "cwd": "C:/w"})))

    def test_bad_stdin(self):
        self.assertIsNone(rc.session_start("not json"))

    def test_handoff_moves_old_and_requires_fields(self):
        base = Path(self.tmp.name) / "h"
        a = rc.write_handoff(self.fields(), base)
        time.sleep(0.01)
        b = rc.write_handoff(self.fields(topic="t2"), base)
        self.assertTrue((base / "completed" / a.name).exists() and b.exists())
        with self.assertRaises(ValueError):
            rc.write_handoff(self.fields(meta_prompt=" "), base)

    def test_launch_refuses_empty_and_launches_full(self):
        base = Path(self.tmp.name) / "h"
        p = rc.write_handoff(self.fields(), base)
        urls = []
        self.assertIsNone(rc.launch(str(p), "C:/w", urls.append))
        self.assertTrue(urls[0].startswith("vscode://anthropic.claude-code/open?prompt="))
        self.assertEqual(rc.claim_note("C:/w")["handoff"], str(p))
        empty = Path(self.tmp.name) / "e.md"
        empty.write_text("## Meta-prompt for the next session\n\n## Goal\n\n## Next steps\n1. none\n")
        self.assertIn("refused", rc.launch(str(empty), "C:/w", urls.append))
        self.assertEqual(len(urls), 1)

    def test_second_launch_refused_while_note_pending(self):
        p = rc.write_handoff(self.fields(), Path(self.tmp.name) / "h")
        urls = []
        self.assertIsNone(rc.launch(str(p), "C:/w", urls.append))
        self.assertIn("refused", rc.launch(str(p), "C:/w", urls.append))
        self.assertEqual(len(urls), 1)
        rc.claim_note("C:/w")
        self.assertIsNone(rc.launch(str(p), "C:/w", urls.append))
        rc.note_path("C:/w").write_text(json.dumps({"handoff": "h", "ts": time.time() - 7 * 3600}))
        self.assertIsNone(rc.launch(str(p), "C:/w", urls.append))

    def test_hook_log_records_claim_result(self):
        rc.note_path("C:/w").write_text(json.dumps({"handoff": "H.md", "ts": time.time()}))
        rc.session_start(json.dumps({"session_id": "s1", "cwd": "C:/w"}))
        rc.session_start(json.dumps({"session_id": "s2", "cwd": "C:/w"}))
        log = (Path(self.tmp.name) / "hook.log").read_text(encoding="utf-8")
        self.assertIn("sid=s1 cwd=C:/w claimed=True", log)
        self.assertIn("sid=s2 cwd=C:/w claimed=False", log)

    def test_session_cwd_from_record(self):
        os.environ["CLAUDE_CODE_SESSION_ID"] = "abc"
        rc.session_start(json.dumps({"session_id": "abc", "cwd": "C:/home"}))
        self.assertEqual(rc.session_cwd(), "C:/home")
        os.environ["CLAUDE_CODE_SESSION_ID"] = "none"
        self.assertEqual(rc.session_cwd(), os.getcwd())


    def test_failed_open_drops_note_and_keys_do_not_collide(self):
        self.assertNotEqual(rc.note_path("C:\\a\\b"), rc.note_path("C:\\a-b"))
        h = rc.write_handoff(self.fields(), Path(self.tmp.name) / "handoffs")
        def boom(url):
            raise OSError("no handler")
        res = rc.launch(str(h), "C:\\a\\b", boom)
        self.assertTrue(res.startswith("refused: could not open"))
        self.assertFalse(rc.note_path("C:\\a\\b").exists())

    def test_data_dir_flag(self):
        os.environ.pop("CLAUDE_PLUGIN_DATA")
        self.assertEqual(rc.main(["x", "--data-dir", self.tmp.name, "current"]), 0)
        self.assertEqual(os.environ["CLAUDE_PLUGIN_DATA"], self.tmp.name)
        self.assertEqual(rc.main(["x", "current", "--data-dir", ""]), 0)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Tests for tools/first_boot.py. Run: python3 -m unittest tools.test_first_boot
or from repo root: python3 -m unittest discover -s tools -p 'test_*.py'"""
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import first_boot as fb

class FirstBoot(unittest.TestCase):
    def test_twelve_steps_in_order(self):
        self.assertEqual([s.id for s in fb.STEPS], [f"T{i}" for i in range(12)])
        # motion only from T6 on; T0-T5 must never move the dog via code
        self.assertTrue(all(s.mode != "motion" for s in fb.STEPS[:6]))
        self.assertTrue(all(s.mode == "motion" for s in fb.STEPS[6:]))
    def test_every_step_has_pass_abort_log_failure(self):
        for s in fb.STEPS:
            self.assertTrue(s.pass_criteria and s.abort_if and s.on_failure, s.id)
            self.assertGreaterEqual(len(s.log_fields), 3, s.id)
    def test_mock_passes_all_no_motion(self):
        ok, recs = fb.run_mock()
        self.assertTrue(ok); self.assertEqual(len(recs), 12)
        self.assertTrue(all(r["motion_sent"] is False for r in recs))
        self.assertTrue(all(r["source"] == "mock-simulation" for r in recs))
    def test_mock_failure_stops_sequence(self):
        ok, recs = fb.run_mock(fail_at="T5")
        self.assertFalse(ok); self.assertEqual(recs[-1]["step"], "T5")
        self.assertEqual(len(recs), 6)  # T6+ motion steps never reached
    def test_live_refused(self):
        for flag in ("--live", "--real", "--motion"):
            self.assertEqual(fb.main([flag]), 2, flag)
    def test_mock_cli_and_log(self):
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "fb.jsonl")
            self.assertEqual(fb.main(["--mock", "--log", log]), 0)
            rows = [json.loads(l) for l in open(log)]
            self.assertEqual(len(rows), 12)
            self.assertEqual(fb.main(["--mock", "--fail-at", "T8"]), 1)
            self.assertEqual(fb.main(["--mock", "--fail-at", "T99"]), 2)
    def test_guided_abort_and_secret_scrub(self):
        answers = iter(["pass",
                        "UNITREE_AES_128_KEY=abc123 password is hunter2"]
                       + ["1.1.15", "true", "true", "true"]
                       + ["abort", "battery at 50%"])
        ok, recs = fb.run_guided(input_fn=lambda _p: next(answers))
        self.assertFalse(ok); self.assertEqual(len(recs), 2)
        self.assertNotIn("abc123", recs[0]["note"])
        self.assertNotIn("hunter2", recs[0]["note"])
        self.assertIn("<redacted>", recs[0]["note"])
        # abort prompts for and records a note
        self.assertEqual(recs[1]["result"], "abort")
        self.assertEqual(recs[1]["note"], "battery at 50%")
    def test_scrub_hex_key(self):
        self.assertNotIn("a" * 32, fb.scrub("key " + "a" * 32))
    def test_t5_handoff_fields_and_no_simultaneous_client(self):
        t5 = fb.STEPS[5]
        for f in ("appearance_p95_s", "clearing_p95_s", "ghost_max_s",
                  "pose_continuity_ok", "moving_drift_status"):
            self.assertIn(f, t5.log_fields)
        self.assertIn("NEVER hold it together", t5.do)
        self.assertIn("wirelesscontroller", t5.do)  # forbidden, named
        self.assertEqual(t5.mode, "read-only")
    def test_t9_dashboard_blocked_per_browser(self):
        t9 = fb.STEPS[9]
        self.assertIn("estop_latch_scope", t9.log_fields)
        self.assertIn("per-browser", t9.do)
        self.assertIn("BLOCKED", t9.do)
    def test_guided_blocked_stops_and_never_passes(self):
        answers = iter(["blocked", "T6 needs Gate A decision"])
        ok, recs = fb.run_guided(input_fn=lambda _p: next(answers))
        self.assertFalse(ok); self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["result"], "blocked")
        self.assertIs(recs[0]["motion_sent"], False)

if __name__ == "__main__":
    unittest.main()


class ReviewerDayOne(unittest.TestCase):
    def test_scrub_env_and_prose_secret_forms(self):
        for text, secret in [
                ("UNITREE_AES_128_KEY=abc123", "abc123"),
                ("UNITREE_AES_128_KEY = abc123 rest", "abc123"),
                ("password is hunter2", "hunter2"),
                ("password_is_hunter2", "hunter2"),
                ("AES key is abc123", "abc123"),
                ("wifi psk is xyz123", "xyz123"),
                ("my_token=xyz123", "xyz123"),
                ("x-api-key: xyz123", "xyz123")]:
            self.assertNotIn(secret, fb.scrub(text), text)
        # legitimate schema strings are not mangled
        self.assertEqual(fb.scrub("aes_path=aes_key_stored_0600"),
                         "aes_path=aes_key_stored_0600")

    def test_guided_type_validation_reprompts(self):
        # placeholder / wrong-type / blank answers never pass;
        # the operator is re-prompted for the same field.
        answers = iter(["pass", "note", "x", "", "1.1.15",
                        "maybe", "true", "true", "true",
                        "blocked", "Gate A"])
        ok, recs = fb.run_guided(input_fn=lambda _p: next(answers))
        self.assertFalse(ok)
        self.assertEqual(recs[0]["result"], "pass")
        self.assertEqual(recs[0]["measurements"]["firmware"],
                         "1.1.15")
        self.assertIs(recs[0]["measurements"]["update_declined"],
                      True)

    def test_guided_incremental_write_and_eof_abort_note(self):
        answers = iter(["pass", "note", "1.1.15", "true", "true",
                        "true"])
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "g.jsonl")
            seen = []
            def inp(_prompt):
                if os.path.exists(log):
                    seen.append(open(log).read())
                try:
                    return next(answers)
                except StopIteration:
                    raise EOFError
            ok, recs = fb.run_guided(log_path=log, input_fn=inp)
            self.assertFalse(ok)
            # T0 was on disk before T1 finished (incremental)
            self.assertTrue(any('"step": "T0"' in x for x in seen))
            # EOF at T1 leaves an abort record with a note, on disk
            self.assertEqual(recs[-1]["step"], "T1")
            self.assertEqual(recs[-1]["result"], "abort")
            self.assertIn("operator abort", recs[-1]["note"])
            rows = [json.loads(l) for l in open(log)]
            self.assertEqual([r["step"] for r in rows], ["T0", "T1"])
            # a non-empty guided log is evidence: never clobbered
            with self.assertRaises(ValueError):
                fb.run_guided(log_path=log,
                              input_fn=lambda _p: "abort")

    def test_t5_t9_t11_criteria_text(self):
        t5, t9, t11 = fb.STEPS[5], fb.STEPS[9], fb.STEPS[11]
        for needle in ("appearance p95 <=1.0s", "clearing p95 <=2s",
                       "ghost max <=5s", "600s"):
            self.assertIn(needle, t5.pass_criteria)
        self.assertIn("paths (b) AND (c) are BLOCKED", t9.do)
        self.assertIn("<=0.2 m/s", t11.do)
        self.assertNotIn("0.2-0.3", t11.do)
        self.assertIn("moving_drift_status=measured", t11.do)
        self.assertIn("battery >50%", t11.do)

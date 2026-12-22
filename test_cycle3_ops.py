#!/usr/bin/env python3
"""Cycle 3 Lane E: T5 client-handoff resolution + BLOCKED staging invariants.

Mock/static only. Encodes: one WebRTC client at a time (no app-drive
while code streams anywhere), appearance/clearing/ghosting measured
stationary, moving drift only via proven pose continuity, T6-T11 and
T9b BLOCKED with named reasons, runbook/protocol/first_boot consistent.
"""
import os, re, sys, unittest

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import first_boot as fb  # noqa: E402

def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()

RUNBOOK = read("docs/RUNBOOK-FIRST-BOOT.md")
PROTOCOL = read("docs/research/t0-t5-measurement-protocol.md")

class T5Handoff(unittest.TestCase):
    def test_no_simultaneous_app_and_code_anywhere(self):
        for name, text in (("runbook", RUNBOOK), ("protocol", PROTOCOL)):
            self.assertIn("one", text.lower(), name)
            # the old impossible instruction must not reappear as a step
            self.assertNotIn("Walk dog by app", text, name)
            self.assertNotRegex(text, r"drive by app while\s+streaming(?!.*no )",
                                name)
        self.assertIn("never simultaneous", RUNBOOK)
        self.assertIn("sequential handoff", PROTOCOL)
    def test_joystick_publishing_forbidden_named(self):
        self.assertIn("rt/wirelesscontroller", RUNBOOK)
        self.assertIn("forbidden", RUNBOOK)
        self.assertIn("forbidden", PROTOCOL)
    def test_appearance_clearing_ghosting_stationary_thresholds(self):
        for token in ("appearance p95", "clearing", "ghost",
                      "human moves the", "0.25/0.5/1.0/1.5/2.0"):
            self.assertIn(token, RUNBOOK + PROTOCOL, token)
        self.assertIn("≥20 trials", PROTOCOL)
        self.assertIn("censored", PROTOCOL)  # >30s ghost never averaged
    def test_moving_drift_gated_on_continuity(self):
        self.assertIn("pose_continuity_ok", RUNBOOK)
        self.assertIn("moving_drift_status=blocked", RUNBOOK)
        self.assertIn("Continuity fail", PROTOCOL)
        self.assertIn("blocks T11", RUNBOOK)
    def test_t5_fields_match_tool(self):
        sec = re.search(r"### T5 .*?(?=### T6)", RUNBOOK, re.S).group(0)
        log = re.search(r"Log: `([^`]+)`", sec).group(1)
        self.assertEqual(tuple(x.strip() for x in log.split(",")),
                         fb.STEPS[5].log_fields)
        for marker in ("Pass:", "Abort:", "Failure"):
            self.assertIn(marker, sec)

class BlockedStaging(unittest.TestCase):
    def test_t6_t11_circularity_named_not_substituted(self):
        self.assertIn("BLOCKED staging", RUNBOOK)
        self.assertIn("Circular", RUNBOOK)
        self.assertIn("Gate A", RUNBOOK)
        self.assertIn("driver examples are not a", RUNBOOK.lower())
        self.assertIn("does\nnot enact Gate A/B", RUNBOOK)
    def test_t9b_per_browser_latch_blocked(self):
        sec = re.search(r"### T9 .*?(?=### T10)", RUNBOOK, re.S).group(0)
        self.assertIn("per-browser", sec)
        self.assertIn("BLOCKED", sec)
        self.assertIn("estop_latch_scope", sec)
        log = re.search(r"Log: `([^`]+)`", sec).group(1)
        self.assertEqual(tuple(x.strip() for x in log.split(",")),
                         fb.STEPS[9].log_fields)
    def test_mock_walk_still_no_motion(self):
        ok, recs = fb.run_mock()
        self.assertTrue(ok); self.assertEqual(len(recs), 12)
        self.assertTrue(all(r["motion_sent"] is False for r in recs))
        ok, recs = fb.run_mock(fail_at="T5")
        self.assertFalse(ok); self.assertEqual(len(recs), 6)

if __name__ == "__main__":
    unittest.main()

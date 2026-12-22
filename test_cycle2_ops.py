#!/usr/bin/env python3
"""Cycle 2 Lane E: doc/ops invariants (mock/static only, no robot, no network).

Encodes: caps 0.6/0.8 stated consistently, no unattended/autonomous claim,
runbook T0-T11 abort/pass/log rules exist and match tools/first_boot.py,
REAL locked + MOCK labelling on dashboard, systemd unprivileged/loopback,
secret handling wording. Known-stale CLAIMS/V0/tool gaps are expectedFailure
so fixing them flips the test loudly instead of silently staying stale.
"""
import os, re, sys, unittest

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import first_boot as fb  # noqa: E402

def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()

README = read("README.md"); V0 = read("V0.md")
RUNBOOK = read("docs/RUNBOOK-FIRST-BOOT.md")
DECISIONS = read("docs/DECISIONS.md"); CLAIMS = read("docs/CLAIMS.md")
DASH = read("dashboard/index.html")
BODYD = read("systemd/patrol-bodyd.service"); UID = read("systemd/patrol-uid.service")
DOCS = {"README.md": README, "V0.md": V0, "docs/RUNBOOK-FIRST-BOOT.md": RUNBOOK,
        "docs/DECISIONS.md": DECISIONS, "docs/CLAIMS.md": CLAIMS,
        "dashboard/index.html": DASH}

class CapsConsistent(unittest.TestCase):
    def test_governor_constants_are_the_caps(self):
        gov = read("patrol_os/governor.py")
        self.assertRegex(gov, r"MAX_SPEED, MAX_TURN = 0\.6, 0\.8")
    def test_every_operator_doc_states_06_08(self):
        for name in ("README.md", "V0.md", "docs/RUNBOOK-FIRST-BOOT.md",
                     "docs/DECISIONS.md", "dashboard/index.html"):
            self.assertIn("0.6", DOCS[name], name); self.assertIn("0.8", DOCS[name], name)
    def test_no_doc_states_a_higher_cap(self):
        # "caps X m/s / Y rad/s" / "MAX_SPEED = X" must never exceed 0.6/0.8.
        for name, text in DOCS.items():
            for m in re.finditer(r"caps?\s*(?:stay|unchanged|of|=|:)?\s*(\d+(?:\.\d+)?)\s*m/s\s*/\s*(\d+(?:\.\d+)?)\s*rad/s", text, re.I):
                self.assertLessEqual(float(m.group(1)), 0.6, (name, m.group(0)))
                self.assertLessEqual(float(m.group(2)), 0.8, (name, m.group(0)))
            for m in re.finditer(r"MAX_(?:SPEED|TURN)\s*=\s*(\d+(?:\.\d+)?)", text):
                self.assertLessEqual(float(m.group(1)), 0.8, (name, m.group(0)))

class NoOverclaim(unittest.TestCase):
    def test_unattended_only_ever_negated(self):
        for name, text in DOCS.items():
            lines = text.splitlines()
            for i, line in enumerate(lines):
                if "unattended" in line.lower():
                    window = " ".join(lines[max(0, i - 3):i + 2]).lower()
                    self.assertRegex(window,
                        r"not|no |never|out of scope|rules out|not shown|not claimed",
                        f"{name}: {line}")
    def test_readme_title_not_autonomous_and_no_live_instruction(self):
        self.assertNotIn("Autonomous Patrol", README.splitlines()[0])
        for line in README.splitlines():
            if "--live" in line:
                self.assertRegex(line.lower(), r"refus|never|no live", line)
        self.assertNotIn("stop+damp", README.replace(
            "graded stop replaces stop+damp", ""))
    def test_avoidance_not_sold_as_protection_in_readme(self):
        self.assertIn("zero built-in avoidance protection", README)
        self.assertIn("ObstacleGate is the only obstacle layer", README)
    def test_halt_not_stated_as_proven_in_readme(self):
        for line in README.splitlines():
            if "~1" in line and "halt" in line.lower() or "stops ~1" in line:
                self.assertRegex(line.lower(), r"unmeasured|claimed|measure", line)
    def test_real_locked_and_mock_labelled(self):
        self.assertRegex(DASH, r"<button disabled[^>]*>REAL — locked")
        self.assertIn("MOCK — sends nothing", DASH)
        self.assertGreaterEqual(DASH.count("MOCK"), 10)
        self.assertIn("Real adapter refuses motion", DASH)
        self.assertNotIn("WebSocket", DASH.replace("no fetch/WebSocket", ""))
        self.assertNotRegex(DASH, r"\bfetch\s*\(")
    def test_deadman_releases_on_blur_and_hide(self):
        self.assertIn("blur", DASH); self.assertIn("visibilitychange", DASH)
        self.assertIn("dead-man", RUNBOOK); self.assertIn("dead-man", DECISIONS)

class RunbookRules(unittest.TestCase):
    def sections(self):
        out = {}
        for s in fb.STEPS:
            m = re.search(rf"### {s.id} .*?(?=### T\d+|## After)", RUNBOOK, re.S)
            self.assertIsNotNone(m, s.id); out[s.id] = m.group(0)
        return out
    def test_each_step_has_pass_abort_log_failure(self):
        for tid, sec in self.sections().items():
            for marker in ("Pass:", "Abort:", "Log:", "Failure"):
                self.assertIn(marker, sec, (tid, marker))
    def test_runbook_matches_first_boot_steps_and_fields(self):
        secs = self.sections()
        self.assertEqual([s.id for s in fb.STEPS], [f"T{i}" for i in range(12)])
        for s in fb.STEPS:
            self.assertIn(f"[{s.mode}]", secs[s.id], s.id)
            log = re.search(r"Log: `([^`]+)`", secs[s.id]).group(1)
            self.assertEqual(tuple(x.strip() for x in log.split(",")),
                             s.log_fields, s.id)
            self.assertTrue(s.abort_if and s.pass_criteria and s.on_failure, s.id)
    def test_sequential_fail_stops_and_gates(self):
        self.assertIn("a fail stops the checklist", RUNBOOK)
        self.assertIn("only after T6 passes", RUNBOOK)          # backpack gate
        self.assertIn("no semi-autonomous patrol until root-caused", RUNBOOK)  # T8
        self.assertIn("recorded enable decision in DECISIONS.md", RUNBOOK)
        self.assertIn("person/pet enters", RUNBOOK)              # lane abort
    def test_mock_walk_no_motion_and_fail_stops(self):
        ok, recs = fb.run_mock(); self.assertTrue(ok); self.assertEqual(len(recs), 12)
        self.assertTrue(all(r["motion_sent"] is False for r in recs))
        ok, recs = fb.run_mock(fail_at="T5")
        self.assertFalse(ok); self.assertEqual(recs[-1]["step"], "T5")
        for flag in ("--live", "--real", "--motion"):
            self.assertEqual(fb.main([flag]), 2, flag)

class SecretsAndSystemd(unittest.TestCase):
    def test_secret_wording_0600_no_password_cli(self):
        for name in ("README.md", "docs/RUNBOOK-FIRST-BOOT.md"):
            self.assertIn("secret.env", DOCS[name], name)
            self.assertIn("0600", DOCS[name], name)
            self.assertNotIn("--password", DOCS[name], name)
        self.assertNotIn("UNITREE_AES_128_KEY` in your shell env", README)
    def test_systemd_unprivileged_loopback_no_envfile(self):
        for unit in (BODYD, UID):
            self.assertIn("User=xyqen-patrol", unit)
            self.assertNotRegex(unit, r"(?m)^EnvironmentFile=")
            self.assertNotRegex(unit, r"(?m)^User=root")
            self.assertIn("StartLimitBurst=", unit)
        self.assertIn("--bind 127.0.0.1", UID)
        self.assertIn("Type=simple", BODYD)  # no sd_notify watchdog loop
        self.assertNotRegex(BODYD, r"(?m)^WatchdogSec=")

class KnownStaleExpectedFailures(unittest.TestCase):
    """Documented in docs/reports/cycle2-lane-e.md; owner lanes/coordinator
    fix CLAIMS/V0/code (Lane E may not edit them). Fixing flips these to
    unexpected-success, which is the point."""
    def test_claims_and_v0_use_canonical_t4_camera_t5_lidar(self):
        # Runbook canonical: T4=camera, T5=LiDAR/pose. CLAIMS:64-65,69,80,84
        # and V0:18 still swap them (CLAIMS:153 admits it, rows not fixed).
        self.assertNotRegex(CLAIMS, r"Camera is 720p15 \| Gemini \| T5")
        self.assertNotIn("verify at T5; dashboard canvas is mock", V0)
    def test_v0_systemd_and_battery_wording_matches_decisions(self):
        # V0:23 notify+watchdog (unit is Type=simple); V0:25 battery tap
        # "without buck+fuse" vs D-001.6 no tapping, no exceptions.
        self.assertNotIn("notify+watchdog", V0)
        self.assertNotIn("without a rated buck converter", V0)
    def test_claims_obstacle_defaults_current(self):
        # CLAIMS:80 old 0.20/0.10/1.0 placeholders; D-004: 0.30/0.21/0.5.
        self.assertNotIn("defaults (0.20 s / 0.10 s / 1.0", CLAIMS)
    def test_guided_logger_collects_log_fields_and_scrubs_tokens(self):
        answers = iter(["pass", "note " + "tok" + "en=abc123",
                        "1.1.15", "true", "true", "true",
                        "abort", "done"])
        _ok, recs = fb.run_guided(input_fn=lambda _p: next(answers))
        self.assertNotIn("abc123", recs[0]["note"])          # scrub gap
        self.assertTrue(set(fb.STEPS[0].log_fields) <= set(recs[0]))  # fields gap

if __name__ == "__main__":
    unittest.main()

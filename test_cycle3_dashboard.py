#!/usr/bin/env python3
"""Cycle 3 Lane B: dashboard disconnect latch + token/source trust.

Static analysis of dashboard/* + BodyD unit tests (mock only, no
network, no robot). Governor is read-only for this lane; residuals that
live in governor defaults are asserted as DOCUMENTED behaviour here so
flipping them (coordinator migration) flips these tests loudly.
"""
import os, re, unittest

from patrol_os.bodyd import (BodyD, generate_motion_token,
                             token_is_predictable)
from patrol_os.port import Intent, MockAdapter, Pose

ROOT = os.path.dirname(os.path.abspath(__file__))
def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()
DASH = read("dashboard/index.html"); SW = read("dashboard/sw.js")
BODYD = read("patrol_os/bodyd.py"); GOV = read("patrol_os/governor.py")
FENCE = [(-5, -5), (5, -5), (5, 5), (-5, 5)]
TOK = "local-only"  # explicit test token; predictable, see tests below

def make(**kw):
    a = MockAdapter(); b = BodyD(a, geofence=FENCE, motion_token=kw.pop("motion_token", TOK), **kw)
    b.set_deadman(True); return a, b

def fresh(b, t):
    b.heartbeat(t); b.update_voxels([], t); b.update_pose(Pose(1, 1), t)

def drive(b, t, source="brain", token=TOK, kind="move"):
    fresh(b, t)
    ok = b.submit(Intent(kind, vx=0.4, source=source, token=token), t)
    return ok, b.tick(t)

class TestSourceTrust(unittest.TestCase):
    def test_dashboard_tunnel_unknown_never_move_even_with_token(self):
        for src in ("dashboard", "tunnel", "Tunnel", " tunnel ", "evil",
                    "", None, 123, b"brain", "Brain", " brain", "nav2x"):
            a, b = make()
            ok, _ = drive(b, 0.0, source=src)
            self.assertFalse(ok, src)
            self.assertNotIn("Move", a.names(), src)
    def test_local_sources_still_move(self):
        for src in ("brain", "nav2", "schedule"):
            a, b = make()
            ok, state = drive(b, 0.0, source=src)
            self.assertTrue(ok, src); self.assertIn("Move", a.names(), src)
    def test_untrusted_stand_trick_sit_rejected(self):
        for kind in ("stand", "trick", "sit"):
            for src in ("dashboard", "evil", None):
                a, b = make()
                self.assertFalse(b.submit(Intent(
                    kind, trick="hello", source=src, token=TOK), 0.0),
                    (kind, src))
                b.tick(0.0)
                self.assertEqual(a.names(), [], (kind, src))
    def test_anyone_can_stop_but_no_heartbeat_impersonation(self):
        a, b = make(); drive(b, 0.0); self.assertIn("Move", a.names())
        hb = b.governor._heartbeat_t
        self.assertTrue(b.submit(Intent("stop", source="dashboard"), 0.25))
        self.assertEqual(b.governor._heartbeat_t, hb)  # not refreshed
        a2, b2 = make(); drive(b2, 0.0)
        self.assertTrue(b2.submit(Intent("hold", source="evil"), 0.1))
        self.assertEqual(a2.names()[-1], "StopMove")
        self.assertEqual(b2.governor._heartbeat_t, 0.0)
    def test_spoofed_brain_label_is_documented_residual(self):
        # Source is self-declared in-process: a caller that lies and
        # says "brain" with the token moves. BodyD cannot fix this;
        # transport wiring must never let dashboard choose source/token.
        a, b = make(); ok, _ = drive(b, 0.0, source="brain")
        self.assertTrue(ok); self.assertIn("Move", a.names())
        self.assertIn("self-declared", BODYD)

class TestTokenTrust(unittest.TestCase):
    def test_default_token_is_generated_strong_not_predictable(self):
        # CHANGED Cycle 3 closing: default used to be the repo-known
        # predictable token, flagged in state(). Now BodyD/Governor
        # generate a fresh strong token when none is supplied;
        # explicit TOK (this file's helper) is still predictable
        # and flagged, and the dashboard still holds no token.
        a = MockAdapter(); b = BodyD(a, geofence=FENCE)
        b.set_deadman(True)
        self.assertFalse(b.state()["motion_token_predictable"])
        self.assertNotEqual(b.governor.motion_token, TOK)
        self.assertTrue(token_is_predictable(TOK))
        a2, b2 = make()  # helper passes explicit TOK
        self.assertTrue(b2.state()["motion_token_predictable"])
        self.assertNotIn(TOK, DASH)  # dashboard must never hold it
    def test_require_strong_token(self):
        with self.assertRaises(ValueError):
            BodyD(MockAdapter(), require_strong_token=True)
        with self.assertRaises(ValueError):
            BodyD(MockAdapter(), require_strong_token=True,
                  motion_token=TOK)
        with self.assertRaises(ValueError):
            BodyD(MockAdapter(), require_strong_token=True,
                  motion_token="short-but-not-known")
        tok = generate_motion_token()
        self.assertGreaterEqual(len(tok), 32)
        self.assertNotEqual(tok, generate_motion_token())
        a = MockAdapter()
        b = BodyD(a, geofence=FENCE, require_strong_token=True,
                  motion_token=tok)
        b.set_deadman(True)
        ok, _ = drive(b, 0.0, token=TOK)   # known default now useless
        self.assertFalse(ok); self.assertNotIn("Move", a.names())
        ok, _ = drive(b, 0.1, token=tok)
        self.assertTrue(ok); self.assertIn("Move", a.names())
        self.assertFalse(b.state()["motion_token_predictable"])
        self.assertNotIn(tok, str(b.state()))  # value never exposed

class TestDisconnectLatch(unittest.TestCase):
    def test_disconnect_latches_across_reconnect_until_ack(self):
        a, b = make(supervised=True)
        drive(b, 0.0); self.assertIn("Move", a.names())
        b.set_dashboard(False)
        self.assertEqual(b.tick(0.05), "STOPPING")
        for t in (0.2, 2.2, 2.8): b.tick(t)  # graded stop -> Damp, IDLE
        self.assertEqual(b.governor.state, "IDLE")
        self.assertTrue(b.state()["dashboard_latched"])
        # New browser / auto-reconnect: reconnect alone must not re-arm.
        b.set_dashboard(True)
        self.assertTrue(b.state()["dashboard_reconnected_pending_ack"])
        ok, _ = drive(b, 3.0, kind="stand")
        self.assertFalse(ok)
        ok, _ = drive(b, 3.0)
        self.assertFalse(ok); self.assertEqual(a.names().count("Move"), 1)
        # Human ack after reconnect clears; stand then move works.
        self.assertTrue(b.acknowledge(3.1))
        self.assertFalse(b.state()["dashboard_latched"])
        ok, _ = drive(b, 3.2, kind="stand"); self.assertTrue(ok)
        ok, _ = drive(b, 3.3); self.assertTrue(ok)
        self.assertEqual(a.names().count("Move"), 2)
    def test_idle_disconnect_also_latches(self):
        a, b = make(supervised=True)
        b.set_dashboard(False); b.tick(0.0)
        b.set_dashboard(True)
        ok, _ = drive(b, 0.1); self.assertFalse(ok)
        self.assertNotIn("Move", a.names())
        self.assertTrue(b.acknowledge(0.2))
        ok, _ = drive(b, 0.3); self.assertTrue(ok)
    def test_ack_while_disconnected_or_stopping_clears_nothing(self):
        a, b = make(supervised=True)
        drive(b, 0.0); b.set_dashboard(False); b.tick(0.05)
        self.assertFalse(b.acknowledge(0.1))       # mid-STOPPING, down
        b.set_dashboard(True)
        self.assertFalse(b.acknowledge(0.15))      # still STOPPING
        self.assertTrue(b.state()["dashboard_latched"])
        for t in (0.2, 2.2, 2.8): b.tick(t)
        self.assertTrue(b.acknowledge(2.9))
    def test_direct_governor_tamper_does_not_unlatch(self):
        a, b = make(supervised=True)
        b.set_dashboard(False); b.set_dashboard(True)
        b.governor.set_dashboard(True)  # bypass attempt
        ok, _ = drive(b, 0.0); self.assertFalse(ok)  # submit gate holds
        b.tick(0.0)
        self.assertFalse(b.governor._dashboard_ok)   # tick re-asserts
    def test_autonomous_disconnect_does_not_latch(self):
        a, b = make(supervised=False)
        b.set_dashboard(False)
        ok, _ = drive(b, 0.0); self.assertTrue(ok)
        self.assertIn("Move", a.names())
        self.assertFalse(b.state()["dashboard_latched"])
    def test_dashboard_must_connect_fails_closed_at_boot(self):
        a, b = make(supervised=True, dashboard_must_connect=True)
        ok, _ = drive(b, 0.0); self.assertFalse(ok)
        self.assertFalse(b.acknowledge(0.05))  # ack before connect: no
        b.set_dashboard(True)
        ok, _ = drive(b, 0.1); self.assertFalse(ok)  # ack still required
        self.assertTrue(b.acknowledge(0.2))
        ok, _ = drive(b, 0.3); self.assertTrue(ok)
    def test_never_connected_default_is_documented_residual(self):
        # Governor boots dashboard_ok=True: supervised motion before any
        # dashboard connects. Compat default; strict mode above closes
        # it. Flipping the default must flip this test loudly.
        a, b = make(supervised=True)
        self.assertFalse(b.state()["dashboard_seen"])
        ok, _ = drive(b, 0.0); self.assertTrue(ok)
    def test_latch_survives_crash_restart(self):
        a, b = make(supervised=True)
        b.set_dashboard(False); b.set_dashboard(True)
        b.crash(); b.restart(1.0)
        self.assertTrue(b.state()["dashboard_latched"])
        self.assertFalse(b.state()["dashboard_reconnected_pending_ack"])
        b.acknowledge(1.1)  # restart ack alone: dashboard not re-confirmed
        ok, _ = drive(b, 1.2, kind="stand"); self.assertFalse(ok)
        b.set_dashboard(True); self.assertTrue(b.acknowledge(1.3))
        ok, _ = drive(b, 2.4, kind="stand"); self.assertTrue(ok)

class TestCorpseGuards(unittest.TestCase):
    def test_inputs_into_crashed_bodyd_are_dropped(self):
        a, b = make(); drive(b, 0.0); b.crash()
        self.assertFalse(b.heartbeat(5.0))
        self.assertFalse(b.set_deadman(False))
        self.assertFalse(b.set_dashboard(False))
        self.assertFalse(b.update_voxels([(0, 0, 0)], 5.0))
        self.assertFalse(b.update_pose(Pose(9, 9), 5.0))
        self.assertNotEqual(b.governor._heartbeat_t, 5.0)
        self.assertTrue(b.governor._deadman)  # pre-crash value, not set
        self.assertFalse(b.state()["dashboard_latched"])

class TestDashboardStatic(unittest.TestCase):
    def test_mock_labelling_real_locked_estop_sends_nothing(self):
        self.assertGreaterEqual(DASH.count("MOCK"), 10)
        self.assertRegex(DASH, r"<button disabled[^>]*>REAL — locked")
        self.assertIn("MOCK — sends nothing", DASH)
        self.assertNotRegex(DASH, r"\bfetch\s*\(")
        self.assertNotIn("WebSocket", DASH.replace("no fetch/WebSocket", ""))
        self.assertNotIn("motion_token", DASH)
        self.assertNotIn(TOK, DASH)
    def test_per_browser_latch_weakness_is_labelled(self):
        self.assertIn("PER-BROWSER ONLY", DASH)
        self.assertIn("new browser/profile", DASH)
        self.assertIn("not a safety latch", DASH)
        self.assertIn("bodyd/governor", DASH)
        self.assertIn("this browser only", DASH)
    def test_cross_tab_sync_and_storage_failure_fallback(self):
        self.assertIn("addEventListener('storage'", DASH)
        self.assertIn("syncLatch", DASH)
        self.assertIn("storage unavailable, latch will not persist", DASH)
        self.assertNotRegex(DASH, r"(?<!try\{)localStorage\.getItem\('patrol")
    def test_deadman_release_paths(self):
        for ev in ("pointerup", "pointercancel", "lostpointercapture",
                   "blur", "pagehide", "visibilitychange"):
            self.assertIn(ev, DASH, ev)
    def test_sw_network_first_offline_honest_versioned(self):
        # WS6 bumped v3->v4: cache allowlist + ok-only responses.
        self.assertIn("patrol-os-v5", SW)
        self.assertIn("network-first", SW)
        self.assertIn("Offline — MOCK dashboard unavailable", SW)
        self.assertIn("nothing was sent", SW)
        self.assertIn("method!=='GET'", SW)
        self.assertIn("c.put('index.html'", SW)  # offline copy refreshed

if __name__ == "__main__":
    unittest.main()

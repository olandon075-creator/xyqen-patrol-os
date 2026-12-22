#!/usr/bin/env python3
"""Cycle 4 Lane B: ack/reanchor/resume authentication boundary.

Prod = strong (distinct) ack token: only source="operator" + token
may ack/reanchor; dashboard/tunnel/brain/nav2/schedule never, even
with the token. Sim = predictable token fixtures: bare ack kept,
declared dashboard/tunnel source still refused, tamper/reanchor
always token-gated. Anyone-can-stop preserved throughout.
Mock/sim only; nothing proven on a real Air.
"""
import os, sqlite3, tempfile, unittest

from patrol_os.bodyd import BodyD
from patrol_os.governor import AuditLog, Governor
from patrol_os.port import Intent, MockAdapter, Pose

FENCE = [(-5, -5), (5, -5), (5, 5), (-5, 5)]
MOTION = "Motion-9f27c1a4b8d3e6f05a2c7d9b1e4f6a8c3d5"   # strong fixture
ACK = "AckOp-4d8b2f6a91c3e7d05b9a2f4c6e8d1a3b5c7"      # distinct fixture
SIM = "local-only"  # predictable sim fixture


def prod_body(**kw):
    a = MockAdapter()
    b = BodyD(a, geofence=FENCE, motion_token=MOTION, ack_token=ACK,
              require_strong_token=True, **kw)
    b.set_deadman(True)
    return a, b


def sim_body(**kw):
    a = MockAdapter()
    b = BodyD(a, geofence=FENCE, motion_token=SIM, **kw)
    b.set_deadman(True)
    return a, b


def latched_prod():
    a, b = prod_body()
    b.estop(0.0)
    assert b.governor.state == "ESTOP"
    return a, b


class TestProdAckAuth(unittest.TestCase):
    def test_only_operator_with_ack_token_acks(self):
        for src, tok in [(None, None), (None, ACK), ("operator", None),
                         ("operator", "wrong"), ("operator", MOTION),
                         ("dashboard", ACK), ("tunnel", ACK),
                         ("brain", ACK), ("nav2", ACK),
                         ("schedule", ACK), ("Operator", ACK),
                         (" operator", ACK), (123, ACK), (["operator"], ACK)]:
            a, b = latched_prod()
            self.assertFalse(b.acknowledge(1.0, token=tok, source=src),
                             (src, tok))
            self.assertEqual(b.governor.state, "ESTOP")
        a, b = latched_prod()
        self.assertTrue(b.acknowledge(1.0, token=ACK, source="operator"))
        self.assertEqual(b.governor.state, "IDLE")

    def test_governor_direct_same_boundary(self):
        g = Governor(MockAdapter(), motion_token=MOTION, ack_token=ACK)
        self.assertTrue(g.ack_auth_required)  # strong token => auto
        g.estop(0.0)
        self.assertFalse(g.acknowledge(1.0))
        self.assertFalse(g.acknowledge(1.0, token=ACK, source="dashboard"))
        self.assertTrue(g.acknowledge(1.0, token=ACK, source="operator"))

    def test_generated_default_token_requires_ack_auth(self):
        g = Governor(MockAdapter())  # generated strong motion=ack token
        self.assertTrue(g.ack_auth_required)
        g.estop(0.0)
        self.assertFalse(g.acknowledge(1.0))
        self.assertTrue(g.acknowledge(1.0, token=g.ack_token,
                                       source="operator"))

    def test_predictable_ack_token_refused_in_prod(self):
        with self.assertRaises(ValueError):
            Governor(MockAdapter(), motion_token=MOTION, ack_token=SIM,
                     ack_auth_required=True)
        with self.assertRaises(ValueError):
            BodyD(MockAdapter(), motion_token=MOTION, ack_token=SIM,
                  require_strong_token=True)
        with self.assertRaises(ValueError):  # prod cannot disable auth
            BodyD(MockAdapter(), motion_token=MOTION, ack_token=ACK,
                  require_strong_token=True, ack_auth_required=False)

    def test_state_flags_no_token_values(self):
        a, b = prod_body()
        s = b.state()
        self.assertTrue(s["ack_auth_required"])
        self.assertFalse(s["ack_token_predictable"])
        self.assertTrue(s["ack_token_distinct_from_motion"])
        self.assertNotIn(ACK, str(s)); self.assertNotIn(MOTION, str(s))


class TestRateLimitAndAudit(unittest.TestCase):
    def test_failures_audited_rate_limited_stop_unaffected(self):
        a, b = latched_prod()
        for i in range(5):
            self.assertFalse(b.acknowledge(1.0 + i, token="guess%d" % i,
                                           source="operator"))
        # Locked out: even the correct operator ack is refused.
        self.assertFalse(b.acknowledge(6.0, token=ACK, source="operator"))
        self.assertEqual(b.governor.state, "ESTOP")
        self.assertEqual(b.governor.ack_lockouts_total, 1)
        # Anyone-can-stop still works during lockout, no token.
        self.assertTrue(b.submit(Intent("stop", source="tunnel"), 6.5))
        self.assertTrue(b.submit(Intent("hold", source="dashboard"), 6.6))
        b.estop(6.7)
        # After lockout window (sim clock) operator ack works again.
        b.tick(10.0)  # let any graded-stop steps finish
        self.assertTrue(b.acknowledge(70.0, token=ACK, source="operator"))
        # Failures audited, token guesses never in the audit.
        refused = [e for e in b.governor.audit.entries
                   if e["kind"] == "ack-refused"]
        self.assertGreaterEqual(len(refused), 6)
        blob = str(b.governor.audit.entries)
        self.assertNotIn("guess0", blob); self.assertNotIn(ACK, blob)

    def test_success_resets_failure_window(self):
        a, b = latched_prod()
        for i in range(4):
            self.assertFalse(b.acknowledge(1.0 + i, token="x",
                                           source="operator"))
        self.assertTrue(b.acknowledge(5.0, token=ACK, source="operator"))
        b.estop(6.0)
        for i in range(4):  # fresh window: 4 more do not lock
            self.assertFalse(b.acknowledge(7.0 + i, token="x",
                                           source="operator"))
        self.assertTrue(b.acknowledge(11.0, token=ACK, source="operator"))


class TestSimLegacy(unittest.TestCase):
    def test_bare_ack_kept_but_declared_sources_checked(self):
        a, b = sim_body()
        self.assertFalse(b.state()["ack_auth_required"])
        b.estop(0.0)
        # Dashboard/tunnel/brain-labelled ack refused even in sim.
        for src in ("dashboard", "tunnel", "brain"):
            self.assertFalse(b.acknowledge(1.0, token=SIM, source=src))
        self.assertFalse(b.acknowledge(1.0, token="wrong",
                                       source="operator"))
        self.assertTrue(b.acknowledge(1.0))  # legacy bare sim ack
        self.assertEqual(b.governor.state, "IDLE")


class TestDashboardLatchAuth(unittest.TestCase):
    def test_prod_unauth_ack_does_not_clear_dash_latch(self):
        a, b = prod_body(supervised=True, dashboard_must_connect=True)
        b.set_dashboard(True)  # reconnect alone never clears
        self.assertTrue(b.state()["dashboard_latched"])
        self.assertFalse(b.acknowledge(1.0))  # bare: no
        self.assertFalse(b.acknowledge(1.0, token=ACK, source="dashboard"))
        self.assertTrue(b.state()["dashboard_latched"])
        self.assertTrue(b.acknowledge(1.0, token=ACK, source="operator"))
        self.assertFalse(b.state()["dashboard_latched"])


def tampered_body(tmp, **kw):
    db = os.path.join(tmp, "audit.db")
    cp = os.path.join(tmp, "checkpoint.json")
    log = AuditLog(db, checkpoint_path=cp, checkpoint_every=5,
                   checkpoint_min_interval_s=0.0)
    for i in range(10):
        log.add(float(i), "intent", "m%d" % i)
    log.flush_checkpoint()
    con = sqlite3.connect(db)
    con.execute("DELETE FROM audit WHERE rowid > 6")
    con.commit(); con.close()
    log2 = AuditLog(db, checkpoint_path=cp, checkpoint_every=5,
                    checkpoint_min_interval_s=0.0)
    assert log2.tamper_detected
    a = MockAdapter()
    b = BodyD(a, geofence=FENCE, audit=log2, **kw)
    b.set_deadman(True)
    return a, b, log2, cp


class TestTamperAckReanchor(unittest.TestCase):
    def test_prod_tamper_ack_and_reanchor(self):
        with tempfile.TemporaryDirectory() as d:
            a, b, log, cp = tampered_body(
                d, motion_token=MOTION, ack_token=ACK,
                require_strong_token=True)
            self.assertEqual(b.governor.state, "HELD")
            self.assertFalse(b.acknowledge(1.0))  # bare
            self.assertFalse(b.acknowledge(1.0, token=ACK,
                                           source="tunnel"))
            self.assertFalse(b.reanchor_checkpoint(token=ACK,
                                                   source="dashboard",
                                                   now=1.0))
            self.assertTrue(log.tamper_detected)
            self.assertTrue(b.reanchor_checkpoint(token=ACK,
                                                  source="operator",
                                                  now=2.0))
            self.assertFalse(log.tamper_detected)
            self.assertTrue(b.acknowledge(3.0, token=ACK,
                                          source="operator"))

    def test_sim_tamper_still_token_gated(self):
        with tempfile.TemporaryDirectory() as d:
            a, b, log, cp = tampered_body(d, motion_token=SIM)
            self.assertFalse(b.acknowledge(1.0))          # no token
            self.assertFalse(b.reanchor_checkpoint())     # no token
            self.assertFalse(b.reanchor_checkpoint(token=SIM,
                                                   source="dashboard"))
            self.assertTrue(b.reanchor_checkpoint(token=SIM))  # sim legacy
            self.assertTrue(b.acknowledge(1.0))  # normal sim ack again

    def test_reanchor_write_failure_keeps_tamper(self):
        with tempfile.TemporaryDirectory() as d:
            a, b, log, cp = tampered_body(
                d, motion_token=MOTION, ack_token=ACK,
                require_strong_token=True)
            os.remove(cp); os.mkdir(cp)  # write will fail
            self.assertFalse(b.reanchor_checkpoint(token=ACK,
                                                   source="operator",
                                                   now=1.0))
            self.assertTrue(log.tamper_detected)  # not laundered
            self.assertFalse(log.flush_checkpoint())

    def test_reanchor_no_checkpoint_configured_refused(self):
        log = AuditLog()
        log.tamper_detected = True
        self.assertFalse(log.reanchor_checkpoint())
        self.assertTrue(log.tamper_detected)


class TestAnyoneCanStopProd(unittest.TestCase):
    def test_dashboard_tunnel_stop_hold_estop_no_auth(self):
        a, b = prod_body()
        b.heartbeat(0.0); b.update_voxels([], 0.0)
        b.update_pose(Pose(1, 1), 0.0)
        self.assertTrue(b.submit(
            Intent("move", vx=0.4, source="brain", token=MOTION), 0.0))
        b.tick(0.0); self.assertIn("Move", a.names())
        self.assertTrue(b.submit(Intent("stop", source="tunnel"), 0.1))
        b.tick(3.0)
        self.assertTrue(b.submit(Intent("hold", source="dashboard"), 3.1))
        b.estop(3.2)  # no auth, ever


class TestConstantTimeCompare(unittest.TestCase):
    def test_compare_digest_used_no_token_equality(self):
        root = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(root, "patrol_os/governor.py")) as f:
            gov = f.read()
        self.assertIn("secrets.compare_digest", gov)
        self.assertNotIn("token != self.motion_token", gov)
        self.assertNotIn("token != self.ack_token", gov)


if __name__ == "__main__":
    unittest.main()

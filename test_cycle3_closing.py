"""Deep Cycle 3 closing: coordinator-queue items not covered by the
reviewer/soak repro files. Mock/sim only; caps 0.6/0.8 untouched."""
import os
import tempfile
import unittest

from patrol_os.bodyd import BodyD
from patrol_os.governor import AuditLog, Governor
from patrol_os.obstacle import ObstacleGate, synthetic_wall
from patrol_os.port import Intent, MockAdapter, Pose

TOK = "local-only"  # explicit test token
FENCE = [(-1, -1), (3, -1), (3, 3), (-1, 3)]


def drive(b, t, vx=0.4):
    b.heartbeat(t)
    b.update_voxels([], t)
    b.update_pose(Pose(1, 1), t)
    r = b.submit(Intent("move", vx=vx, token=TOK), t)
    b.tick(t)
    return r


class TestBodyDCheckpointWiring(unittest.TestCase):
    def test_checkpoint_params_wired_and_disconnect_alert_safe(self):
        # Queue: BodyD gains checkpoint_path/key params wired to
        # AuditLog; a supervised disconnect alert (unknown-time
        # sentinel) must not brick checkpointing (reviewer A1).
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "audit.db")
            cp = os.path.join(d, "checkpoint.json")
            a = MockAdapter()
            b = BodyD(a, geofence=FENCE, audit_db=db,
                      audit_checkpoint_path=cp,
                      audit_checkpoint_key=b"k" * 32,
                      audit_checkpoint_every=5, motion_token=TOK)
            b.set_deadman(True)
            self.assertTrue(drive(b, 0.0))
            b.set_dashboard(False)  # alert entry, no clock
            b.tick(0.05)  # graded stop begins
            b.set_dashboard(True)
            b.tick(3.0)   # graded steps finish (Damp)
            self.assertTrue(b.acknowledge(3.1))
            for i in range(10):
                b.governor.audit.add(float(i + 1), "intent", f"m{i}")
            self.assertTrue(b.governor.audit.flush_checkpoint())
            self.assertTrue(os.path.exists(cp))
            # Restart over same store: no false tamper latch.
            b2 = BodyD(MockAdapter(), geofence=FENCE, audit_db=db,
                       audit_checkpoint_path=cp,
                       audit_checkpoint_key=b"k" * 32,
                       audit_checkpoint_every=5, motion_token=TOK)
            self.assertFalse(b2.governor.audit.tamper_detected)
            self.assertNotEqual(b2.governor.state, "HELD")


class TestAckReanchorAuth(unittest.TestCase):
    def test_reanchor_requires_token_at_governor_bodyd(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "audit.db")
            cp = os.path.join(d, "checkpoint.json")
            log = AuditLog(db, checkpoint_path=cp, checkpoint_every=5,
                           checkpoint_min_interval_s=0.0)
            for i in range(10):
                log.add(float(i), "intent", f"m{i}")
            log.flush_checkpoint()
            import sqlite3
            con = sqlite3.connect(db)
            con.execute("DELETE FROM audit WHERE rowid > 6")
            con.commit(); con.close()
            log2 = AuditLog(db, checkpoint_path=cp, checkpoint_every=5,
                            checkpoint_min_interval_s=0.0)
            self.assertTrue(log2.tamper_detected)
            a = MockAdapter()
            b = BodyD(a, geofence=FENCE, audit=log2, motion_token=TOK)
            b.set_deadman(True)
            self.assertFalse(b.acknowledge(0.0))          # no token
            self.assertFalse(b.reanchor_checkpoint())     # no token
            self.assertFalse(b.reanchor_checkpoint(token="wrong"))
            self.assertTrue(log2.tamper_detected)
            self.assertTrue(b.reanchor_checkpoint(token=TOK))
            self.assertFalse(log2.tamper_detected)
            self.assertTrue(b.acknowledge(0.1))  # normal ack again


class TestSupervisedFlipConverse(unittest.TestCase):
    def test_disconnect_autonomous_flip_supervised_latches(self):
        # Reviewer B4 converse: disconnect while autonomous, flip to
        # supervised while still down -> latch engages; reconnect
        # alone does not clear; ack does.
        a = MockAdapter()
        b = BodyD(a, geofence=FENCE, supervised=False, motion_token=TOK)
        b.set_deadman(True)
        self.assertTrue(drive(b, 0.0))
        b.set_dashboard(False)
        self.assertTrue(drive(b, 0.1))  # autonomous: no latch yet
        b.governor.supervised = True
        self.assertTrue(b.state()["dashboard_latched"])
        moves = a.names().count("Move")
        drive(b, 3.0)
        self.assertEqual(a.names().count("Move"), moves)
        b.set_dashboard(True)
        self.assertTrue(b.state()["dashboard_latched"])
        b.tick(6.0)  # graded-stop steps from latch tick finish
        self.assertTrue(b.acknowledge(6.1))
        self.assertFalse(b.state()["dashboard_latched"])


class TestGovernorAnyoneCanStop(unittest.TestCase):
    def test_dashboard_stop_works_no_heartbeat_refresh(self):
        a = MockAdapter()
        g = Governor(a, motion_token=TOK)
        g.set_deadman(True)
        g.heartbeat(0.0); g.update_voxels([], 0.0)
        g.update_pose(Pose(1, 1), 0.0)
        g.submit_intent(Intent("move", vx=0.4, token=TOK), 0.0)
        g.tick(0.0)
        self.assertIn("Move", a.names())
        hb = g._heartbeat_t
        # Anyone-can-stop preserved at governor layer...
        self.assertTrue(g.submit_intent(
            Intent("stop", source="dashboard"), 0.1))
        self.assertIn("StopMove", a.names())
        # ...but it must not impersonate the brain heartbeat.
        self.assertEqual(g._heartbeat_t, hb)
        # Sit from dashboard: rejected even with token.
        self.assertFalse(g.submit_intent(
            Intent("sit", source="dashboard", token=TOK), 0.2))


class TestGateBoundedDecay(unittest.TestCase):
    def test_vanish_latch_decays_bounded_never_full_speed(self):
        # No forever-deadlock: after hold+creep frames of thinner
        # absence, memory+latch drop at capped slow (never a
        # full-speed clear on decay alone); next coherent frame
        # may clear.
        g = ObstacleGate(memory_hold_frames=5, memory_creep_frames=5)
        sides = [(x, y, 0.3) for x in (-1, 0, 1, 2)
                  for y in (-1.5, -1, 1, 1.5)] * 4
        for _ in range(10):
            g.evaluate(synthetic_wall(0.5) + sides, 0.6)
        actions = [g.evaluate(list(sides), 0.6) for _ in range(30)]
        self.assertNotIn(("clear", 1.0),
                         [(x[0], x[1]) for x in actions[:11]])
        self.assertFalse(g.diagnostics()["vanish_latched"])
        self.assertEqual(actions[-1][0], "clear")


class TestAuditClone(unittest.TestCase):
    def test_clone_independent_new_lock(self):
        log = AuditLog()
        for i in range(5):
            log.add(float(i), "intent", f"m{i}")
        c = log.clone()
        self.assertIsNot(c._lock, log._lock)
        c.add(99.0, "intent", "branch")
        self.assertEqual(len(log.entries), 5)
        self.assertEqual(len(c.entries), 6)
        self.assertTrue(c.verify_chain())
        self.assertTrue(log.verify_chain())


if __name__ == "__main__":
    unittest.main(verbosity=2)

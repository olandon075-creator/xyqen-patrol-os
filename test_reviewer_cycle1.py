"""Cycle 1 reviewer regressions: bugs found by independent probes
(/tmp/probe_reviewer.py) that Lanes A/B/C did not cover. Mock/sim only.
Each test failed before the accompanying minimal fix."""
import math, unittest

from patrol_os.bodyd import BodyD
from patrol_os.obstacle import ObstacleGate
from patrol_os.port import Intent, MockAdapter, Pose

TOK = "local-only"
FENCE = [(-1, -1), (3, -1), (3, 3), (-1, 3)]


def make(adapter=None):
    a = adapter or MockAdapter()
    b = BodyD(a, geofence=FENCE, motion_token=TOK)
    b.set_deadman(True)
    return a, b


def fresh(b, t, pose=(1, 1)):
    b.heartbeat(t); b.update_voxels([], t)
    b.update_pose(Pose(*pose), t, drift_m=0.0)


def drive(b, t=0.0):
    b.submit(Intent("move", vx=0.6, token=TOK), t)
    fresh(b, t); b.tick(t)


class TestReviewerRegressions(unittest.TestCase):
    def test_restart_ack_move_requires_stand_first(self):
        # Was: crash while moving -> restart -> ack -> Move emitted
        # with posture unknown (possibly damped), no stand.
        a, b = make(); drive(b)
        b.crash(); b.restart(1.0)
        self.assertTrue(b.acknowledge(1.0))
        drive(b, 1.1)
        self.assertEqual(a.names().count("Move"), 1)  # pre-crash only

    def test_link_loss_ack_move_requires_stand_first(self):
        a, b = make(); drive(b)
        a.set_connected(False); b.tick(0.1)
        a.set_connected(True); b.tick(0.2)
        self.assertTrue(b.acknowledge(0.2))
        drive(b, 0.3)
        self.assertEqual(a.names().count("Move"), 1)

    def test_gate_nan_speed_fails_closed(self):
        # Was: evaluate(wall, nan) == ("clear", 1.0, ...) because NaN
        # comparisons are False.
        g = ObstacleGate(); wall = [(0.5, 0.0, 0.3)]
        self.assertEqual(g.evaluate(wall, float("nan"))[0], "stop")
        self.assertEqual(g.stop_distance(float("nan")), float("inf"))
        self.assertEqual(g.evaluate(wall, "fast")[0], "stop")
        # Malformed velocity: omni check, never crash, never clear
        # past a wall on any side.
        self.assertEqual(
            g.evaluate([(-0.5, 0.0, 0.3)], 0.6,
                       velocity=("x", 0, 0))[0], "stop")

    def test_intent_mutation_after_submit_has_no_effect(self):
        # Was: stored Intent was the caller's object; mutating
        # token/source/vx after submit rewrote it unchecked.
        a, b = make()
        it = Intent("move", vx=0.1, token=TOK)
        b.submit(it, 0.0)
        it.token = "wrong"; it.source = "tunnel"; it.vx = 0.6
        fresh(b, 0.0); b.tick(0.0)
        self.assertEqual(a.commands, [("Move", (0.1, 0.0, 0.0))])

    def test_pose_mutation_after_update_has_no_effect(self):
        a, b = make()
        p = Pose(2.99, 1)          # outside drift-shrunk fence
        b.update_pose(p, 0.0)
        p.x = 1.0                  # mutate into fence, no new stamp
        b.submit(Intent("move", vx=0.6, token=TOK), 0.0)
        b.heartbeat(0.0); b.update_voxels([], 0.0); b.tick(0.0)
        self.assertNotIn("Move", a.names())
        self.assertEqual(b.governor.state, "HELD")

    def test_adapter_send_failure_latches_estop(self):
        # Was: raising adapter propagated out of tick/estop, state
        # left MOVING, needs_ack False, no graded steps.
        class Fail(MockAdapter):
            def stop_move(self): raise RuntimeError("send fail")
        a, b = make(Fail())
        drive(b)
        self.assertEqual(b.governor.state, "MOVING")
        self.assertTrue(b.estop(0.1))  # must not raise
        self.assertEqual(b.governor.state, "ESTOP")
        self.assertTrue(b.governor._needs_ack)
        self.assertTrue(b.governor._stop_steps)  # graded, not Damp
        kinds = [e["kind"] for e in b.governor.audit.entries]
        self.assertIn("port-error", kinds)
        self.assertTrue(b.governor.audit.verify_chain())
        # Move send failure: no MOVING claim, intent dropped.
        class FailMove(MockAdapter):
            def move(self, *x, **k): raise RuntimeError("send fail")
        a2, b2 = make(FailMove()); drive(b2)
        self.assertEqual(b2.governor.state, "IDLE")
        self.assertIsNone(b2.governor._intent)

    def test_port_state_type_abuse_fails_closed(self):
        # Was: connected="false" (truthy) allowed Move.
        a, b = make(); a._s.connected = "false"; drive(b)
        self.assertNotIn("Move", a.names())
        a, b = make(); a._s.fallen = None; drive(b)
        self.assertNotIn("Move", a.names())
        self.assertEqual(b.governor.state, "FAULT")


if __name__ == "__main__":
    unittest.main()

"""Deep Cycle 1 closing regressions (reviewer §6 + findings 6/7/9/11/12).

Mock/sim only. Caps 0.6/0.8 unchanged, governor sole egress, every
change only tightens. Each test pins a closing-lane behaviour that
the pre-closing tree violated.
"""
import unittest

from patrol_os import BodyD, Intent, MockAdapter, ObstacleGate, Pose
from patrol_os.governor import (ALLOWED_TRICKS, INTENT_TTL_S, MAX_SPEED,
                                MAX_TURN, STOP_COAST_S)
from patrol_os.sim import run_sim

TOK = "local-" + "only"
FENCE = [(-1, -1), (3, -1), (3, 3), (-1, 3)]


def make():
    a = MockAdapter()
    b = BodyD(a, geofence=FENCE, motion_token=TOK)
    b.set_deadman(True)
    return a, b


def feed(b, t, pose=Pose(1, 1), drift=0.0):
    b.heartbeat(t)
    b.update_voxels([], t)
    b.update_pose(pose, t, drift_m=drift)


def drive(b, t=0.0, vx=0.4, **kw):
    feed(b, t, **kw)
    assert b.submit(Intent("move", vx=vx, token=TOK), t)
    return b.tick(t)


def moves(a):
    return [args for name, args in a.commands if name == "Move"]


class TestPlaceholders(unittest.TestCase):
    def test_safer_placeholders_with_slack(self):
        g = ObstacleGate()
        # Sensor 0.30, command 0.21 (Lane D 0.20 rounded its own sum
        # down), brake 0.5 = source-worst slack (chosen over base
        # margin 0.40: same brake feeds the geofence stopping term).
        self.assertEqual((g.sensor_latency_s, g.command_latency_s,
                          g.brake_mps2, g.base_margin_m),
                         (0.30, 0.21, 0.5, 0.30))
        self.assertAlmostEqual(g.stop_distance(0.6), 0.966)
        self.assertAlmostEqual(g.stop_distance(0.3), 0.543)
        # Slack vs Lane D point estimates (total 0.50 s, brake 0.6):
        # travel 0.60 m + nose 0.30 m vs stop 0.966 m = +0.066 m.
        self.assertAlmostEqual(
            g.stop_distance(0.6) - (0.6 * 0.50 + 0.36 / 1.2) - 0.30,
            0.066)
        self.assertEqual((MAX_SPEED, MAX_TURN), (0.6, 0.8))


class TestGeofenceSpeedAware(unittest.TestCase):
    def test_shrink_formula(self):
        _, b = make()
        gov = b.governor
        # drift 0: 0.10 base + 0.30 body + v*0.51 + v^2/(2*0.5)
        self.assertAlmostEqual(gov.geofence_shrink_m(0.0), 0.40)
        self.assertAlmostEqual(gov.geofence_shrink_m(0.4), 0.764)
        self.assertAlmostEqual(gov.geofence_shrink_m(0.6), 1.066)
        feed(b, 0.0, drift=0.2)
        self.assertAlmostEqual(gov.geofence_shrink_m(0.6), 1.266)

    def test_nose_outside_fence_held(self):
        # Reviewer P15: centre x=2.85 in fence x<=3, nose already out.
        a, b = make()
        drive(b, 0.0, pose=Pose(2.85, 1))
        self.assertEqual(moves(a), [])
        self.assertEqual(b.governor.state, "HELD")

    def test_same_pose_slow_moves_fast_held(self):
        # 0.5 m from edge: creep vx=0.05 (shrink ~0.43) moves,
        # cap speed (shrink 1.066) is held. Speed-aware, not a wall.
        a, b = make()
        drive(b, 0.0, vx=0.05, pose=Pose(2.5, 1))
        self.assertEqual(len(moves(a)), 1)
        a, b = make()
        drive(b, 0.0, vx=0.6, pose=Pose(2.5, 1))
        self.assertEqual(moves(a), [])
        self.assertEqual(b.governor.state, "HELD")

    def test_sim_route_still_completes(self):
        # Standard sim route (1.0 m inset, cruise 0.4) survives the
        # shrink honestly; no fence/route weakening was needed.
        r = run_sim()
        self.assertTrue(r["done"], r)
        self.assertTrue(r["audit_ok"])


class TestStopCoast(unittest.TestCase):
    def test_coast_is_claimed_decay(self):
        self.assertEqual(STOP_COAST_S, 1.0)

    def test_estop_at_half_second_grades_not_damps(self):
        a, b = make()
        drive(b, 0.0)
        b.submit(Intent("hold"), 0.1)  # StopMove, coast starts
        b.estop(0.61)  # old 0.5 s coast: would Damp a possibly-moving dog
        self.assertNotIn("Damp", a.names())
        self.assertEqual(b.governor.state, "ESTOP")

    def test_stand_waits_out_coast(self):
        a, b = make()
        drive(b, 0.0)
        b.submit(Intent("hold"), 0.1)
        self.assertFalse(b.submit(Intent("stand", token=TOK), 0.61))
        self.assertTrue(b.submit(Intent("stand", token=TOK), 1.11))


class TestIntentTTL(unittest.TestCase):
    def test_heartbeat_only_resume_at_3600_no_move(self):
        a, b = make()
        drive(b, 0.0)
        b.tick(0.4)  # heartbeat stale: StopMove + intent cleared
        self.assertEqual(a.names()[-1], "StopMove")
        feed(b, 3600.0)  # heartbeat/voxel/pose resume, NO fresh intent
        b.tick(3600.0)
        self.assertEqual(len(moves(a)), 1)  # pre-outage only
        # Fresh intent is the only way back to motion.
        drive(b, 3600.0)
        self.assertEqual(len(moves(a)), 2)

    def test_planner_dead_heartbeat_alive_intent_expires(self):
        a, b = make()
        drive(b, 0.0)
        for t in (0.5, INTENT_TTL_S):  # age == TTL still fresh
            feed(b, t)
            b.tick(t)
        self.assertEqual(len(moves(a)), 3)
        feed(b, INTENT_TTL_S + 0.05)  # refresh everything but intent
        b.tick(INTENT_TTL_S + 0.05)
        self.assertEqual(len(moves(a)), 3)
        self.assertEqual(a.names()[-1], "StopMove")
        feed(b, 2.0)
        b.tick(2.0)  # heartbeat-only refresh never revives it
        self.assertEqual(len(moves(a)), 3)
        drive(b, 2.0)  # fresh submission does
        self.assertEqual(len(moves(a)), 4)

    def test_brain_dead_sit_still_fires_after_intent_cleared(self):
        a, b = make()
        drive(b, 0.0)
        b.tick(0.4)   # stale: intent cleared, timer starts
        b.tick(3.4)   # 3 s later: graded sit begins despite no intent
        for t in (3.5, 5.5, 6.0):
            b.tick(t)
        self.assertEqual(a.names()[-3:],
                         ["BalanceStand", "StandDown", "Damp"])
        self.assertEqual(len(moves(a)), 1)


class TestTrickWhitelist(unittest.TestCase):
    def test_only_benign_allowlist_actuates(self):
        self.assertEqual(ALLOWED_TRICKS, frozenset({"hello", "stretch"}))
        a, b = make()
        for name in ("hello", "stretch"):
            self.assertTrue(
                b.submit(Intent("trick", trick=name, token=TOK), 0.0), name)
        self.assertEqual(a.names().count("Trick"), 2)
        for name in ("FrontFlip", "BackFlip", "jump", "wave", "Hello",
                     "", None):
            a, b = make()
            self.assertFalse(
                b.submit(Intent("trick", trick=name, token=TOK), 0.0), name)
            self.assertEqual(a.commands, [], name)


class TestAnyoneCanStop(unittest.TestCase):
    def test_tunnel_stop_and_hold_accepted(self):
        a, b = make()
        drive(b, 0.0)
        self.assertTrue(b.submit(
            Intent("stop", source="tunnel", token=""), 0.05))
        self.assertEqual(a.names()[-1], "StopMove")
        a, b = make()
        drive(b, 0.0)
        self.assertTrue(b.submit(
            Intent("hold", source="tunnel", token="wrong"), 0.05))
        self.assertEqual(a.names()[-1], "StopMove")
        self.assertEqual(b.governor.state, "IDLE")

    def test_tunnel_still_cannot_actuate_or_sit(self):
        for kind in ("move", "stand", "trick", "sit"):
            a, b = make()
            drive(b, 0.0)
            self.assertFalse(b.submit(
                Intent(kind, vx=0.4, trick="hello", source="tunnel",
                       token=TOK), 0.05), kind)
            self.assertEqual(len(moves(a)), 1, kind)
        # Case variant cannot walk past the motion gate either.
        a, b = make()
        feed(b, 0.0)
        self.assertFalse(b.submit(
            Intent("move", vx=0.4, source="Tunnel", token=TOK), 0.0))
        b.tick(0.0)
        self.assertEqual(moves(a), [])

    def test_tunnel_stop_does_not_refresh_brain_heartbeat(self):
        a, b = make()
        drive(b, 0.0)
        b.submit(Intent("stop", source="tunnel"), 0.1)
        self.assertEqual(b.governor._heartbeat_t, 0.0)
        self.assertIsNone(b.governor._intent)


if __name__ == "__main__":
    unittest.main()

"""Cycle 1 Lane A: adversarial/property tests for governor/bodyd/
nav2_bridge/obstacle. Mock/sim only, stdlib unittest + seeded random.

Invariants on EVERY emitted Move: finite, |vx|,|vy| and diagonal
speed <= 0.6, |vyaw| <= 0.8; no Move on stale/future heartbeat,
voxel or (geofenced) pose; Damp never while moving (graded stop, or
immediate only on explicit ESTOP at standstill); audit chain verifies.
Several tests are regressions for bugs found by probing this lane:
diagonal 0.85 m/s, stand/trick token+ESTOP-latch bypass, future
timestamps = eternal freshness, frozen pose authorizing motion,
reverse/strafe into obstacles, malformed intent crashing submit,
empty motion token matching default intent token, double-ESTOP
early Damp, NaN battery/stamp/clock sailing through comparisons.
"""
import math
import random
import threading
import unittest

from patrol_os import BodyD, Intent, MockAdapter, ObstacleGate, Pose
from patrol_os.governor import (HEARTBEAT_STALE_S, MAX_SPEED, MAX_TURN,
                                MOVE_HZ, POSE_STALE_S, VOXEL_STALE_S,
                                Governor)
from patrol_os.nav2_bridge import Nav2Bridge, Twist

FENCE = [(-1, -1), (3, -1), (3, 3), (-1, 3)]
TOK = "local-only"
NAN, INF = float("nan"), float("inf")


def make(geofence=FENCE, **kw):
    a = MockAdapter()
    b = BodyD(a, geofence=geofence, motion_token=kw.pop("motion_token", TOK), **kw)
    b.set_deadman(True)
    return a, b


def feed(b, t, pose=Pose(1, 1), voxels=(), drift=0.0, trusted=True):
    b.heartbeat(t)
    b.update_voxels(list(voxels), t)
    b.update_pose(pose, t, drift_m=drift, trusted=trusted)


def drive(b, t, vx=0.4, vy=0.0, vyaw=0.0, **feed_kw):
    feed(b, t, **feed_kw)
    ok = b.submit(Intent("move", vx=vx, vy=vy, vyaw=vyaw, token=TOK), t)
    return ok, b.tick(t)


def moves(a):
    return [args for name, args in a.commands if name == "Move"]


class InvariantChecker:
    """Incremental check of every command an adapter emits."""

    def __init__(self, test, adapter):
        self.test, self.adapter = test, adapter
        self.seen = 0
        self.moving_speed = 0.0

    def check_new(self):
        t = self.test
        for name, args in self.adapter.commands[self.seen:]:
            if name == "Move":
                vx, vy, vyaw = args
                t.assertTrue(all(math.isfinite(v) for v in args), args)
                t.assertLessEqual(abs(vx), MAX_SPEED + 1e-9, args)
                t.assertLessEqual(abs(vy), MAX_SPEED + 1e-9, args)
                t.assertLessEqual(math.hypot(vx, vy), MAX_SPEED + 1e-9, args)
                t.assertLessEqual(abs(vyaw), MAX_TURN + 1e-9, args)
                self.moving_speed = math.hypot(vx, vy)
            elif name in ("StopMove", "StandDown"):
                self.moving_speed = 0.0
            elif name == "Damp":
                t.assertLessEqual(
                    self.moving_speed, 0.01,
                    f"Damp while moving at {self.moving_speed} m/s")
                self.moving_speed = 0.0
        self.seen = len(self.adapter.commands)


def assert_invariants(test, a, b=None):
    InvariantChecker(test, a).check_new()
    if b is not None:
        test.assertTrue(b.governor.audit.verify_chain())


class TestSpecConstantsPinned(unittest.TestCase):
    """Caps/staleness are spec, not implementation detail: pin the
    literals so a constant mutation cannot move the goalposts
    (mutation-testing survivors, Cycle 1 Lane A)."""

    def test_constants_match_spec(self):
        self.assertEqual(MAX_SPEED, 0.6)
        self.assertEqual(MAX_TURN, 0.8)
        self.assertEqual(MOVE_HZ, 20.0)
        self.assertEqual(HEARTBEAT_STALE_S, 0.300)
        self.assertEqual(VOXEL_STALE_S, 0.500)
        self.assertEqual(POSE_STALE_S, 0.500)


class TestCapsAdversarial(unittest.TestCase):
    def test_exact_caps_and_diagonal_magnitude(self):
        a, b = make()
        drive(b, 0.0, vx=0.6, vy=0.0, vyaw=0.8)
        self.assertEqual(moves(a)[-1], (0.6, 0.0, 0.8))
        drive(b, 0.05, vx=9.0, vy=9.0, vyaw=-9.0)  # was (0.6,0.6,-0.8)
        vx, vy, vyaw = moves(a)[-1]
        self.assertAlmostEqual(math.hypot(vx, vy), MAX_SPEED)
        self.assertAlmostEqual(vx, vy)
        self.assertEqual(vyaw, -MAX_TURN)
        drive(b, 0.10, vx=-1e308, vy=1e308, vyaw=INF)
        assert_invariants(self, a, b)

    def test_extreme_and_nonfinite_values(self):
        for bad in (NAN, INF, -INF, 1e308, -1e308, 5e-324, -0.0):
            a, b = make()
            drive(b, 0.0, vx=bad, vy=bad, vyaw=bad)
            assert_invariants(self, a, b)
            if not math.isfinite(bad):
                self.assertEqual(moves(a)[-1], (0.0, 0.0, 0.0))

    def test_random_velocity_property(self):
        rng = random.Random(20261220)
        a, b = make()
        chk = InvariantChecker(self, a)
        for i in range(300):
            t = i * 0.05
            scale = rng.choice([0.1, 0.6, 1, 10, 1e6, 1e300])
            drive(b, t, vx=rng.uniform(-1, 1) * scale,
                  vy=rng.uniform(-1, 1) * scale,
                  vyaw=rng.uniform(-1, 1) * scale)
            chk.check_new()
        self.assertEqual(len(moves(a)), 300)
        self.assertTrue(b.governor.audit.verify_chain())


class TestStalenessBoundaries(unittest.TestCase):
    def test_heartbeat_boundary_exact(self):
        a, b = make()
        feed(b, 0.0)
        b.submit(Intent("move", vx=0.4, token=TOK), 0.0)
        # Refresh voxel/pose only; heartbeat ages to exactly the limit.
        b.update_voxels([], HEARTBEAT_STALE_S)
        b.update_pose(Pose(1, 1), HEARTBEAT_STALE_S)
        b.tick(HEARTBEAT_STALE_S)
        self.assertEqual(len(moves(a)), 1)  # age == limit is fresh
        t = HEARTBEAT_STALE_S + 0.001
        b.update_voxels([], t)
        b.update_pose(Pose(1, 1), t)
        b.tick(t)
        self.assertEqual(len(moves(a)), 1)  # stale: no Move
        self.assertEqual(a.names()[-1], "StopMove")

    def test_voxel_boundary_exact(self):
        a, b = make()
        b.update_voxels([], 0.0)
        b.heartbeat(VOXEL_STALE_S)
        b.update_pose(Pose(1, 1), VOXEL_STALE_S)
        b.submit(Intent("move", vx=0.4, token=TOK), VOXEL_STALE_S)
        b.tick(VOXEL_STALE_S)
        self.assertEqual(len(moves(a)), 1)
        t = VOXEL_STALE_S + 0.001
        b.heartbeat(t)
        b.update_pose(Pose(1, 1), t)
        b.submit(Intent("move", vx=0.4, token=TOK), t)
        b.tick(t)  # voxel age 0.501
        self.assertEqual(len(moves(a)), 1)
        self.assertTrue(any("voxel" in m for _, m in b.governor.alerts))

    def test_pose_boundary_exact_and_frozen_pose(self):
        a, b = make()
        b.update_pose(Pose(1, 1), 0.0)
        b.heartbeat(POSE_STALE_S)
        b.update_voxels([], POSE_STALE_S)
        b.submit(Intent("move", vx=0.4, token=TOK), POSE_STALE_S)
        b.tick(POSE_STALE_S)
        self.assertEqual(len(moves(a)), 1)
        # Frozen pose + fresh heartbeat/voxel used to move forever.
        for t in (POSE_STALE_S + 0.001, 10.0, 3600.0):
            b.heartbeat(t)
            b.update_voxels([], t)
            b.submit(Intent("move", vx=0.4, token=TOK), t)
            b.tick(t)
            self.assertEqual(len(moves(a)), 1, t)

    def test_future_timestamps_are_not_fresh(self):
        for feed_future in ("heartbeat", "voxel", "pose"):
            a, b = make()
            drive(b, 0.0)
            self.assertEqual(len(moves(a)), 1)
            t = 10.0
            feed(b, t)
            getattr(b, {"heartbeat": "heartbeat",
                        "voxel": "update_voxels",
                        "pose": "update_pose"}[feed_future])(
                *(([1e9] if feed_future == "heartbeat" else
                   [[], 1e9] if feed_future == "voxel" else
                   [Pose(1, 1), 1e9])))
            b.submit(Intent("move", vx=0.4, token=TOK), t)
            if feed_future == "heartbeat":
                b.heartbeat(1e9)  # submit refreshed it; forge future
            b.tick(t)
            self.assertEqual(len(moves(a)), 1, feed_future)

    def test_nonfinite_and_malformed_timestamps(self):
        for bad_t in (NAN, INF, -INF, "now", None, True):
            a, b = make()
            feed(b, 0.0)
            b.submit(Intent("move", vx=0.4, token=TOK), 0.0)
            b.heartbeat(bad_t)
            b.tick(0.05)
            self.assertEqual(moves(a), [], bad_t)
            a2, b2 = make()
            drive(b2, 0.0)
            b2.tick(bad_t)  # NaN clock used to emit Move
            self.assertEqual(len(moves(a2)), 1, bad_t)
            assert_invariants(self, a2, b2)

    def test_clock_backwards_equal_and_huge_jump(self):
        a, b = make()
        drive(b, 100.0)
        for t in (100.0, 99.0, 50.0, 0.0, -1e9):
            feed(b, t)
            b.submit(Intent("move", vx=0.4, token=TOK), t)
            b.tick(t)
        self.assertEqual(len(moves(a)), 1)  # 20Hz gate vs last Move
        b.tick(100.0 + 3600)  # heartbeat ancient
        self.assertEqual(len(moves(a)), 1)
        self.assertIn("StopMove", a.names())

    def test_20hz_gate_boundary_and_spam(self):
        a, b = make()
        for _ in range(1000):
            drive(b, 0.0, vx=9.0)
        self.assertEqual(len(moves(a)), 1)
        drive(b, 1.0 / MOVE_HZ - 0.001)
        self.assertEqual(len(moves(a)), 1)
        drive(b, 1.0 / MOVE_HZ)
        self.assertEqual(len(moves(a)), 2)


class TestGeofenceGeometry(unittest.TestCase):
    def test_pose_on_edge_corner_and_margin(self):
        for pose in (Pose(3, 1), Pose(3, 3), Pose(-1, 1), Pose(2.95, 1)):
            a, b = make()
            drive(b, 0.0, pose=pose)
            self.assertEqual(moves(a), [], pose)
            self.assertEqual(b.governor.state, "HELD")
        # Speed-aware shrink at vx=0.4 is 0.764m: 0.2m from edge held,
        # 0.9m from edge moves (Cycle 1 closing).
        a, b = make()
        drive(b, 0.0, pose=Pose(2.8, 1))
        self.assertEqual(moves(a), [])
        a, b = make()
        drive(b, 0.0, pose=Pose(2.1, 1))
        self.assertEqual(len(moves(a)), 1)

    def test_drift_shrink_boundary_and_abuse(self):
        # dist to edge 1.1; shrink at vx=0.4 is drift + 0.764:
        # drift 0.336 reaches the boundary (held), 0.33 moves.
        a, b = make()
        drive(b, 0.0, pose=Pose(1.9, 1), drift=0.336)
        self.assertEqual(moves(a), [])
        a, b = make()
        drive(b, 0.0, pose=Pose(1.9, 1), drift=0.33)
        self.assertEqual(len(moves(a)), 1)
        # Negative/NaN/string drift must not widen the fence.
        for drift in (-10.0, NAN, INF, "0", None, True):
            a, b = make()
            drive(b, 0.0, pose=Pose(2.99, 1), drift=drift)
            self.assertEqual(moves(a), [], drift)

    def test_nan_inf_malformed_pose(self):
        for pose in (Pose(NAN, 1), Pose(1, NAN), Pose(INF, 1),
                     Pose("1", 1), Pose(None, None), object()):
            a, b = make()
            drive(b, 0.0, pose=pose)
            self.assertEqual(moves(a), [], pose)

    def test_degenerate_fence_config_rejected(self):
        for fence in ([], [(0, 0)], [(0, 0), (1, 1)],
                      [(0, 0), (2, 2), (2, 0), (0, 2)],  # bowtie
                      [(0, 0), (NAN, 0), (1, 1)],
                      [(0, 0), (INF, 0), (1, 1)],
                      [(0, 0), ("x", 0), (1, 1)]):
            with self.assertRaises((ValueError, TypeError), msg=str(fence)):
                make(geofence=fence)

    def test_tiny_huge_concave_reversed_fences(self):
        a, b = make(geofence=[(0.99, 0.99), (1.01, 0.99), (1.0, 1.01)])
        drive(b, 0.0, pose=Pose(1, 1))  # margin eats the whole fence
        self.assertEqual(moves(a), [])
        a, b = make(geofence=[(-1e6, -1e6), (1e6, -1e6),
                              (1e6, 1e6), (-1e6, 1e6)])
        drive(b, 0.0, pose=Pose(1e5, -1e5))
        self.assertEqual(len(moves(a)), 1)
        concave = [(0, 0), (4, 0), (4, 4), (2, 2), (0, 4)]
        a, b = make(geofence=concave)
        drive(b, 0.0, pose=Pose(2, 3.5))  # in the notch: outside
        self.assertEqual(moves(a), [])
        a, b = make(geofence=concave)
        drive(b, 0.0, pose=Pose(1, 1))
        self.assertEqual(len(moves(a)), 1)
        a, b = make(geofence=list(reversed(FENCE)))
        drive(b, 0.0, pose=Pose(1, 1))
        self.assertEqual(len(moves(a)), 1)


class TestTokenAndIntentAbuse(unittest.TestCase):
    def test_actuating_kinds_require_token(self):
        for kind in ("move", "stand", "trick"):
            for token in ("wrong", "", None, 0, TOK + " ", TOK.upper()):
                a, b = make()
                feed(b, 0.0)
                ok = b.submit(Intent(kind, vx=0.4, trick="hello",
                                     token=token), 0.0)
                b.tick(0.0)
                self.assertFalse(ok, (kind, token))
                self.assertEqual(a.commands, [], (kind, token))

    def test_tunnel_never_actuates_but_anyone_can_stop(self):
        # Cycle 1 closing: tunnel stop/hold accepted (anyone can stop),
        # tunnel move/stand/trick/sit still rejected.
        for kind in ("move", "stand", "trick", "sit"):
            a, b = make()
            drive(b, 0.0)
            self.assertFalse(b.submit(
                Intent(kind, vx=0.4, trick="hello", source="tunnel",
                       token=TOK), 0.05), kind)
            self.assertEqual(len(moves(a)), 1, kind)
        a, b = make()
        drive(b, 0.0)
        self.assertTrue(b.submit(
            Intent("stop", source="tunnel", token=""), 0.05))
        self.assertEqual(a.names()[-1], "StopMove")
        a2, b2 = make()
        drive(b2, 0.0)
        self.assertTrue(b2.submit(Intent("stop", token=""), 0.05))
        self.assertEqual(a2.names()[-1], "StopMove")

    def test_stand_trick_blocked_outside_idle(self):
        # After ESTOP (was: StandUp+Trick bypassed the latch).
        a, b = make()
        b.estop(0.0)
        self.assertFalse(b.submit(Intent("stand", token=TOK), 0.1))
        self.assertFalse(b.submit(Intent("trick", trick="hello", token=TOK), 0.1))
        self.assertEqual(a.names(), ["Damp"])
        # While moving / during graded stop.
        a, b = make()
        drive(b, 0.0)
        self.assertFalse(b.submit(Intent("trick", trick="hello", token=TOK), 0.05))
        b.governor.request_stop(0.1, "test")
        self.assertFalse(b.submit(Intent("stand", token=TOK), 0.2))
        self.assertFalse(b.submit(Intent("trick", trick="hello", token=TOK), 0.2))
        self.assertNotIn("Trick", a.names())
        # Legit from clean IDLE.
        a, b = make()
        self.assertTrue(b.submit(Intent("stand", token=TOK), 0.0))
        self.assertTrue(b.submit(Intent("trick", trick="hello", token=TOK), 0.1))
        self.assertEqual(a.names(), ["StandUp", "BalanceStand", "Trick"])

    def test_malformed_intents_rejected_not_crash(self):
        # Unknown kinds / non-intent objects: rejected outright.
        a, b = make()
        feed(b, 0.0)
        for intent in (Intent("MOVE", vx=0.4, token=TOK),
                       Intent("move ", vx=0.4, token=TOK),
                       Intent("", vx=0.4, token=TOK),
                       Intent(None, vx=0.4, token=TOK),
                       object()):
            self.assertFalse(b.submit(intent, 0.0), intent)
        b.tick(0.0)
        self.assertEqual(a.commands, [])
        # Malformed velocities (vx="fast" used to crash submit in the
        # audit f-string): sanitized to zero motion, never a crash,
        # never nonzero Move.
        for bad in ("fast", None, True, 1j, [0.4], {"vx": 0.4}):
            a, b = make()
            feed(b, 0.0)
            b.submit(Intent("move", vx=bad, vy=bad, vyaw=bad, token=TOK),
                     0.0)
            b.tick(0.0)
            for vx, vy, vyaw in moves(a):
                self.assertEqual((vx, vy, vyaw), (0.0, 0.0, 0.0), bad)
            assert_invariants(self, a, b)

    def test_empty_token_config_fails_closed(self):
        # CHANGED Cycle 3 closing: motion_token=None no longer
        # raises -- it generates a fresh strong token (no
        # predictable default). Empty/non-str still fail closed.
        for token in ("", 0, b"local-only"):
            with self.assertRaises(ValueError, msg=repr(token)):
                Governor(MockAdapter(), motion_token=token)
        g1 = Governor(MockAdapter())
        g2 = Governor(MockAdapter())
        self.assertGreaterEqual(len(g1.motion_token), 32)
        self.assertNotEqual(g1.motion_token, g2.motion_token)
        self.assertNotEqual(g1.motion_token, TOK)

    def test_strict_bool_inputs(self):
        for held in ("false", "true", 1, [True], object()):
            a, b = make()
            b.set_deadman(held)
            drive(b, 0.0)
            self.assertEqual(moves(a), [], held)
        a, b = make()  # supervised: dashboard "connected" string
        b.set_dashboard("yes")
        drive(b, 0.0)
        self.assertEqual(moves(a), [])
        a, b = make()
        drive(b, 0.0, trusted="yes")
        self.assertEqual(moves(a), [])


class TestDampAndGradedStop(unittest.TestCase):
    def test_double_estop_no_early_damp(self):
        a, b = make()
        drive(b, 0.0)
        b.estop(0.1)
        b.estop(0.2)  # was: Damp immediately (speed already zeroed)
        self.assertNotIn("Damp", a.names())
        for t in (0.2, 2.2, 2.7):
            b.tick(t)
        self.assertEqual(a.names()[-4:], ["StopMove", "BalanceStand",
                                          "StandDown", "Damp"])
        self.assertEqual(b.governor.state, "ESTOP")

    def test_stop_spam_does_not_reset_graded_timers(self):
        a, b = make()
        drive(b, 0.0)
        b.governor.request_stop(1.0, "first")
        for i in range(50):
            b.governor.request_stop(1.0 + i * 0.05, "spam")
            b.submit(Intent("stop"), 1.0 + i * 0.05)
        b.tick(3.6)  # original Damp due 1.0+2.6
        self.assertEqual(a.names()[-1], "Damp")
        self.assertEqual(a.names().count("StopMove"), 1)

    def test_graded_stop_step_timing_exact(self):
        a, b = make()
        drive(b, 0.0)
        b.governor.request_stop(1.0, "timing")
        b.tick(1.09)
        self.assertEqual(a.names()[-1], "StopMove")  # no early Balance
        b.tick(1.1)
        self.assertEqual(a.names()[-1], "BalanceStand")
        b.tick(3.09)
        self.assertNotIn("StandDown", a.names())
        b.tick(3.1)
        self.assertEqual(a.names()[-1], "StandDown")
        b.tick(3.59)
        self.assertNotIn("Damp", a.names())  # Damp not before due
        b.tick(3.6)
        self.assertEqual(a.names()[-1], "Damp")

    def test_needs_ack_alone_blocks_motion(self):
        a, b = make()
        b.governor._needs_ack = True  # white-box: latch without state
        drive(b, 0.0)
        self.assertEqual(moves(a), [])

    def test_deadman_release_moving_is_graded(self):
        a, b = make()
        drive(b, 0.0)
        b.set_deadman(False)
        feed(b, 0.05)
        b.submit(Intent("move", vx=0.4, token=TOK), 0.05)
        b.tick(0.05)
        self.assertEqual(a.names()[-1], "StopMove")
        self.assertNotIn("Damp", a.names())

    def test_estop_standstill_immediate_damp_only(self):
        a, b = make()
        b.estop(0.0)  # clean IDLE standstill: immediate Damp
        self.assertEqual(a.names(), ["Damp"])
        # Zero-velocity Move still leaves state MOVING: ESTOP is
        # graded there (standstill not proven), never instant Damp.
        a, b = make()
        drive(b, 0.0, vx=0.0, vy=0.0, vyaw=0.8)  # yaw-only rotation
        b.estop(0.1)
        self.assertEqual(a.names()[-1], "StopMove")
        self.assertNotIn("Damp", a.names())


class TestObstacleAdversarial(unittest.TestCase):
    def test_reverse_strafe_rotate_into_wall(self):
        cases = [(-0.6, 0.0, 0.0, [(-0.3, 0, 0.3)]),
                 (0.0, 0.6, 0.0, [(0, 0.3, 0.3)]),
                 (0.0, -0.6, 0.0, [(0, -0.3, 0.3)]),
                 (0.0, 0.0, 0.8, [(0, 0.3, 0.3)]),   # rotate: omni
                 (0.0, 0.0, -0.8, [(-0.3, 0, 0.3)]),
                 (-0.4, -0.4, 0.0, [(-0.25, -0.25, 0.3)])]
        for vx, vy, vyaw, voxels in cases:
            a, b = make()
            drive(b, 0.0, vx=vx, vy=vy, vyaw=vyaw, voxels=voxels)
            self.assertEqual(moves(a), [], (vx, vy, vyaw))
        # Wall behind while driving forward is still clear.
        a, b = make()
        drive(b, 0.0, vx=0.6, voxels=[(-0.3, 0, 0.3)])
        self.assertEqual(len(moves(a)), 1)

    def test_stop_distance_boundary_exact(self):
        gate = ObstacleGate()
        stop = gate.stop_distance(MAX_SPEED)
        self.assertEqual(gate.evaluate([(stop, 0, 0.3)], MAX_SPEED)[0],
                         "stop")
        action, scale, _ = gate.evaluate([(stop + 0.01, 0, 0.3)],
                                         MAX_SPEED)
        self.assertEqual(action, "slow")
        self.assertGreater(scale, 0)
        self.assertLess(scale, 0.5)  # actually slows near the wall
        # Corridor half-width: voxel 0.3m off-axis still gates.
        self.assertEqual(gate.evaluate([(0.3, 0.3, 0.3)], MAX_SPEED)[0],
                         "stop")
        a, b = make()
        drive(b, 0.0, vx=0.6, vy=0.6, voxels=[(stop + 0.05, 0, 0.3)])
        assert_invariants(self, a, b)  # slow scale keeps diagonal cap

    def test_malformed_voxels_ignored_real_one_stops(self):
        junk = [(NAN, 0, 0.3), (INF, 0, 0.3), (0.3, NAN, 0.3),
                (0.3, 0, NAN), ("x", None), (1,), None, "abc",
                (0.3, 0, 99), (0.3, 0, -99)]  # z out of band
        a, b = make()
        drive(b, 0.0, vx=0.6, voxels=junk)
        self.assertEqual(len(moves(a)), 1)
        a, b = make()
        drive(b, 0.0, vx=0.6, voxels=junk + [(0.3, 0, 0.3)])
        self.assertEqual(moves(a), [])

    def test_gate_config_abuse_rejected(self):
        for kw in (dict(brake_mps2=0), dict(brake_mps2=-1),
                   dict(sensor_latency_s=-1), dict(command_latency_s=NAN),
                   dict(base_margin_m=-0.1), dict(slow_factor=0.5),
                   dict(slow_factor=INF)):
            with self.assertRaises(ValueError, msg=str(kw)):
                ObstacleGate(**kw)


class TestBatteryAdversarial(unittest.TestCase):
    def test_nan_inf_string_battery_is_critical(self):
        for pct in (NAN, INF, -INF, "100", None):
            a, b = make()
            a.set_battery(pct)
            drive(b, 0.0)
            self.assertEqual(moves(a), [], pct)

    def test_threshold_boundaries(self):
        a, b = make()
        a.set_battery(30.0)  # == return threshold: blocked
        drive(b, 0.0)
        self.assertEqual(moves(a), [])
        a, b = make()
        drive(b, 0.0)
        a.set_battery(15.0)  # == critical: critical path, not low
        b.tick(0.05)
        self.assertTrue(any("critical" in m
                            for _, m in b.governor.alerts))
        with self.assertRaises(ValueError):
            make(battery_return_pct=10, battery_critical_pct=20)
        with self.assertRaises(ValueError):
            make(battery_return_pct=NAN)


class TestNav2Adversarial(unittest.TestCase):
    def bridge(self):
        a, b = make()
        feed(b, 0.0)
        return a, b, Nav2Bridge(b, token=TOK)

    def test_stamp_abuse(self):
        for stamp in (NAN, INF, -INF, "0", True):
            a, b, br = self.bridge()
            self.assertFalse(br.on_cmd_vel(
                Twist(0.4, 0, 0, stamp=stamp), now=0.0), stamp)
            self.assertEqual(moves(a), [], stamp)

    def test_stamp_boundaries(self):
        a, b, br = self.bridge()
        feed(b, 10.0)
        self.assertTrue(br.on_cmd_vel(Twist(0.4, 0, 0, stamp=9.5), now=10.0))
        a, b, br = self.bridge()
        feed(b, 10.0)
        self.assertFalse(br.on_cmd_vel(
            Twist(0.4, 0, 0, stamp=9.499), now=10.0))
        a, b, br = self.bridge()
        self.assertTrue(br.on_cmd_vel(
            Twist(0.4, 0, 0, stamp=0.05), now=0.0))  # age -0.05 allowed
        a, b, br = self.bridge()
        feed(b, 10.0)
        self.assertFalse(br.on_cmd_vel(
            Twist(0.4, 0, 0, stamp=10.051), now=10.0))

    def test_malformed_cmd_vel_stops_not_crashes(self):
        for bad in (None, 42, "twist", {"linear": {"x": None}},
                    {"linear": {"x": "fast"}}, Twist(True, 0, 0),
                    Twist(NAN, 0, 0), Twist(0.4, INF, 0)):
            a, b, br = self.bridge()
            self.assertFalse(br.on_cmd_vel(bad, now=0.0), bad)
            self.assertEqual(moves(a), [], bad)

    def test_preclamp_is_reported(self):
        # Governor would cap anyway; the bridge must still clamp and
        # say so (defense in depth + honest stats for Nav2).
        a, b, br = self.bridge()
        self.assertTrue(br.on_cmd_vel(Twist(9.0, 9.0, 0.0), now=0.0))
        self.assertEqual(br.stats["clamped"], 1)
        self.assertTrue(any("clamped" in m for _, m in br.alerts))
        assert_invariants(self, a, b)

    def test_cmd_vel_spam_and_huge(self):
        a, b, br = self.bridge()
        for _ in range(500):
            br.on_cmd_vel(Twist(1e308, -1e308, 1e308), now=0.0)
        self.assertEqual(len(moves(a)), 1)
        assert_invariants(self, a, b)


class TestAuditAndConcurrency(unittest.TestCase):
    def test_audit_tamper_variants_detected(self):
        a, b = make()
        drive(b, 0.0)
        drive(b, 0.05)
        log = b.governor.audit
        self.assertTrue(log.verify_chain())
        saved = [dict(e) for e in log.entries]
        log.entries[0]["detail"] = "forged"
        self.assertFalse(log.verify_chain())
        log.entries = [dict(e) for e in saved]
        del log.entries[1]
        self.assertFalse(log.verify_chain())
        log.entries = [dict(e) for e in saved]
        log.entries[0], log.entries[-1] = log.entries[-1], log.entries[0]
        self.assertFalse(log.verify_chain())

    def test_concurrent_attackers_invariants_hold(self):
        a, b = make()
        errors = []

        def attacker(seed):
            rng = random.Random(seed)
            try:
                for i in range(300):
                    t = i * 0.01
                    feed(b, t)
                    kind = rng.choice(["move", "move", "stop", "stand",
                                       "trick", "bogus"])
                    b.submit(Intent(kind, vx=rng.uniform(-9, 9),
                                    vy=rng.uniform(-9, 9),
                                    vyaw=rng.uniform(-9, 9),
                                    token=rng.choice([TOK, "wrong", ""]),
                                    source=rng.choice(["brain", "tunnel"])),
                             t)
                    if rng.random() < 0.05:
                        b.estop(t)
                    if rng.random() < 0.05:
                        b.acknowledge(t)
                    b.tick(t)
            except Exception as e:  # noqa: BLE001
                errors.append(e)

        threads = [threading.Thread(target=attacker, args=(s,))
                   for s in range(4)]
        for th in threads:
            th.start()
        for th in threads:
            th.join(timeout=15)
        self.assertFalse(any(th.is_alive() for th in threads))
        self.assertEqual(errors, [])
        assert_invariants(self, a, b)


class TestSeededFuzz(unittest.TestCase):
    def test_random_operation_streams(self):
        values = [0.0, 0.4, -0.4, 0.6, -0.6, 0.8, 9.0, -9.0, 1e308,
                  NAN, INF, -INF, "fast", None, True]
        for seed in (1, 42, 20261220):
            rng = random.Random(seed)
            a, b = make()
            chk = InvariantChecker(self, a)
            t = 0.0
            for step in range(500):
                t += rng.choice([0.0, 0.01, 0.05, 0.1, 0.5, 5.0, -0.05])
                op = rng.randrange(10)
                if op == 0:
                    b.heartbeat(rng.choice([t, t - 1, t + 100, NAN]))
                elif op == 1:
                    b.set_deadman(rng.choice([True, False, "false", 1]))
                elif op == 2:
                    b.set_dashboard(rng.choice([True, False, "yes"]))
                elif op == 3:
                    pts = [(rng.uniform(-1, 2), rng.uniform(-1, 1),
                            rng.choice([0.3, NAN, 99]))
                           for _ in range(rng.randrange(5))]
                    b.update_voxels(pts, rng.choice([t, t - 2, t + 100]))
                elif op == 4:
                    b.update_pose(
                        Pose(rng.choice([1.0, 2.99, 10.0, NAN]),
                             rng.choice([1.0, -5.0, INF])),
                        rng.choice([t, t - 2, t + 100]),
                        drift_m=rng.choice([0.0, 0.5, -1.0, NAN]),
                        trusted=rng.choice([True, False, "yes"]))
                elif op in (5, 6, 7):
                    b.submit(Intent(
                        rng.choice(["move", "move", "stand", "trick",
                                    "stop", "sit", "bogus", "MOVE"]),
                        vx=rng.choice(values), vy=rng.choice(values),
                        vyaw=rng.choice(values), trick="hello",
                        source=rng.choice(["brain", "tunnel", "nav2"]),
                        token=rng.choice([TOK, "wrong", "", None])), t)
                elif op == 8:
                    rng.choice([b.estop, b.acknowledge,
                                lambda now: b.governor.request_stop(
                                    now, "fuzz")])(t)
                else:
                    b.tick(rng.choice([t, t, t, NAN, INF, t - 100]))
                b.tick(t)
                chk.check_new()
                if step % 100 == 0:
                    self.assertTrue(b.governor.audit.verify_chain())
            self.assertTrue(b.governor.audit.verify_chain(), seed)


if __name__ == "__main__":
    unittest.main()

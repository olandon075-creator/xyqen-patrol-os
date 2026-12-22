#!/usr/bin/env python3
"""Cycle 5 Lane A: adversarial governor round 2 / hand-mutation.

Boundary pins for branches earlier cycles left thin: ack lockout
total-cap window, clock-domain rate limit, geofence shrink edges,
battery thresholds (there is NO hysteresis -- pinned as such),
intent TTL, graded-stop transitions, plus seeded property fuzz
asserting invariants on every emitted Move.

Two real bugs found by probing this lane, fixed in governor.py and
regression-pinned here:
 1. Gate verdict trusted raw: scale=2 emitted Move at 1.2 m/s
    (cap 0.6), scale=-1 reversed the intent, scale=NaN/inf emitted
    NaN/inf velocity, non-numeric scale / evaluate() raising
    crashed tick with no StopMove. Malformed verdict now stops.
 2. Negative gate latency (mutable attrs) made geofence shrink
    negative, so a pose on the fence line read geofence-ok.
    Per-component latency validation now fails closed (inf).

Mock/sim only; nothing proven on a real Air. Caps 0.6/0.8 pinned,
not changed.
"""
import math
import random
import time
import unittest

from patrol_os.governor import Governor, MAX_SPEED, MAX_TURN
from patrol_os.port import Intent, MockAdapter, Pose

FENCE = [(-5, -5), (5, -5), (5, 5), (-5, 5)]
TOK = "local-only"  # predictable sim fixture
MOTION = "Motion-9f27c1a4b8d3e6f05a2c7d9b1e4f6a8c3d5"
ACK = "AckOp-4d8b2f6a91c3e7d05b9a2f4c6e8d1a3b5c7"
NAN, INF = float("nan"), float("inf")


def sim_gov(geofence=FENCE, **kw):
    a = MockAdapter()
    g = Governor(a, geofence=geofence, motion_token=TOK, **kw)
    g.set_deadman(True)
    return a, g


def prod_gov(**kw):
    a = MockAdapter()
    g = Governor(a, geofence=FENCE, motion_token=MOTION,
                 ack_token=ACK, **kw)
    g.set_deadman(True)
    return a, g


def feed(g, t, pose=Pose(0, 0), drift=0.0):
    g.heartbeat(t)
    g.update_voxels([], t)
    g.update_pose(pose, t, drift_m=drift)


def drive(a, g, t, vx=0.4, vy=0.0, vyaw=0.0, **feed_kw):
    feed(g, t, **feed_kw)
    g.submit_intent(Intent("move", vx=vx, vy=vy, vyaw=vyaw,
                           source="brain", token=TOK), t)
    return g.tick(t)


def moves(a):
    return [args for name, args in a.commands if name == "Move"]


def wrong_acks(g, t, n=5):
    for _ in range(n):
        assert not g.acknowledge(t, token="wrong-guess",
                                 source="operator")


class StubGate:
    """Fault-injection gate: verdict is whatever the test says."""
    sensor_latency_s = 0.30
    command_latency_s = 0.21
    brake_mps2 = 0.5

    def __init__(self, verdict=("clear", 1.0, None), raises=False,
                 stop_dist=1.0):
        self.verdict = verdict
        self.raises = raises
        self._stop_dist = stop_dist

    def evaluate(self, points, speed, velocity=None, now_s=None):
        if self.raises:
            raise RuntimeError("gate boom")
        return self.verdict

    def stop_distance(self, speed):
        if isinstance(self._stop_dist, Exception):
            raise self._stop_dist
        return self._stop_dist

    def operator_ack(self):
        pass


class TestGateVerdictValidation(unittest.TestCase):
    """Bug 1 regression: sole egress must not trust the gate raw."""

    def test_malformed_scale_stops_never_moves(self):
        for scale in (2.0, 1.0000001, -1.0, -0.1, NAN, INF, -INF,
                      "0.5", None, True, [0.5]):
            a, g = sim_gov(gate=StubGate(("slow", scale, 2.0)))
            drive(a, g, 0.0, vx=0.6)
            self.assertEqual(moves(a), [], scale)
            self.assertIn("StopMove", a.names(), scale)
            self.assertEqual(g.state, "IDLE", scale)
            self.assertIsNone(g._intent, scale)

    def test_unknown_action_and_raising_gate_stop(self):
        for gate in (StubGate(("go", 1.0, None)),
                     StubGate(("CLEAR", 1.0, None)),
                     StubGate((None, 1.0, None)),
                     StubGate(("clear", 1.0)),          # short tuple
                     StubGate(None),
                     StubGate("clear"),
                     StubGate(raises=True)):
            a, g = sim_gov(gate=gate)
            drive(a, g, 0.0, vx=0.6)  # must not raise
            self.assertEqual(moves(a), [], gate.verdict)
            self.assertIn("StopMove", a.names(), gate.verdict)
            self.assertEqual(g.state, "IDLE", gate.verdict)

    def test_stop_verdict_malformed_nearest_no_crash(self):
        for nearest in (None, "near", NAN, INF, [1]):
            a, g = sim_gov(gate=StubGate(("stop", 0.0, nearest),
                                         stop_dist=RuntimeError("x")))
            drive(a, g, 0.0, vx=0.6)  # alert formatting must not raise
            self.assertEqual(moves(a), [], nearest)
            self.assertIn("StopMove", a.names(), nearest)

    def test_valid_scale_scales_translation_not_turn(self):
        # Pin: slow scale applies to vx/vy only; vyaw passes capped
        # but unscaled (turn-in-place is not slowed by the gate).
        a, g = sim_gov(gate=StubGate(("slow", 0.5, 2.0)))
        drive(a, g, 0.0, vx=0.6, vy=0.0, vyaw=0.8)
        self.assertEqual(moves(a)[-1], (0.3, 0.0, 0.8))
        a, g = sim_gov(gate=StubGate(("slow", 0.0, 2.0)))
        drive(a, g, 0.0, vx=0.6, vyaw=0.8)
        self.assertEqual(moves(a)[-1], (0.0, 0.0, 0.8))
        a, g = sim_gov(gate=StubGate(("clear", 1, None)))  # int scale ok
        drive(a, g, 0.0, vx=0.6)
        self.assertEqual(moves(a)[-1], (0.6, 0.0, 0.0))

    def test_stub_gate_fuzz_caps_invariant(self):
        rng = random.Random(20261221)
        emitted = 0
        for i in range(400):
            action = rng.choice(["clear", "slow", "stop", "go", None])
            scale = rng.choice([rng.uniform(-2, 3), NAN, INF, 0.0,
                                0.5, 1.0, "x", None, True])
            a, g = sim_gov(gate=StubGate((action, scale, 1.0)))
            drive(a, g, 0.0, vx=rng.uniform(-9, 9),
                  vy=rng.uniform(-9, 9), vyaw=rng.uniform(-9, 9))
            for vx, vy, vyaw in moves(a):
                emitted += 1
                self.assertTrue(all(math.isfinite(v)
                                    for v in (vx, vy, vyaw)))
                self.assertLessEqual(math.hypot(vx, vy),
                                     MAX_SPEED + 1e-9)
                self.assertLessEqual(abs(vyaw), MAX_TURN + 1e-9)
        self.assertGreater(emitted, 20)  # fuzz is not vacuous


class TestAckLockoutCapWindow(unittest.TestCase):
    def test_partial_cap_grant(self):
        # cap 90, lockout 60: second lockout is truncated to 30.
        a, g = prod_gov(ack_lockout_total_cap_s=90.0)
        g.estop(0.0)
        wrong_acks(g, 0.0)
        self.assertEqual(g.ack_lockouts_total, 1)
        self.assertFalse(g.acknowledge(59.999, token=ACK,
                                       source="operator"))
        wrong_acks(g, 61.0)  # first lockout expired at 60
        self.assertEqual(g.ack_lockouts_total, 2)
        self.assertAlmostEqual(sum(gr[2] for gr in
                                   g._ack_lockout_grants), 90.0)
        self.assertFalse(g.acknowledge(90.999, token=ACK,
                                       source="operator"))
        # Exact expiry instant: t == until is no longer locked.
        self.assertTrue(g.acknowledge(91.0, token=ACK,
                                      source="operator"))

    def test_cap_spent_no_relock_correct_ack_succeeds(self):
        a, g = prod_gov()  # default cap = one 60 s lockout / hour
        g.estop(0.0)
        wrong_acks(g, 0.0)
        wrong_acks(g, 61.0)  # cap spent: audited, but no new lockout
        self.assertEqual(g.ack_lockouts_total, 1)
        self.assertTrue(g.acknowledge(61.0, token=ACK,
                                      source="operator"))

    def test_cap_window_boundary_exact(self):
        # Grant at t=0, cap window 100: at t=100 the grant still
        # counts (age <= window); one more failure just past the
        # window prunes it and a fresh lockout is granted.
        a, g = prod_gov(ack_lockout_cap_window_s=100.0)
        g.estop(0.0)
        wrong_acks(g, 0.0)
        wrong_acks(g, 100.0)
        self.assertEqual(g.ack_lockouts_total, 1)
        self.assertFalse(g.acknowledge(100.001, token="wrong-guess",
                                       source="operator"))
        self.assertEqual(g.ack_lockouts_total, 2)
        self.assertFalse(g.acknowledge(100.002, token=ACK,
                                       source="operator"))
        self.assertTrue(g.acknowledge(160.001, token=ACK,
                                      source="operator"))

    def test_successful_ack_resets_cap(self):
        a, g = prod_gov()
        g.estop(0.0)
        wrong_acks(g, 0.0)
        self.assertTrue(g.acknowledge(61.0, token=ACK,
                                      source="operator"))
        g.estop(62.0)
        wrong_acks(g, 62.0)
        self.assertEqual(g.ack_lockouts_total, 2)
        self.assertFalse(g.acknowledge(63.0, token=ACK,
                                       source="operator"))

    def test_failures_during_lockout_do_not_renew(self):
        a, g = prod_gov(ack_lockout_total_cap_s=600.0)
        g.estop(0.0)
        wrong_acks(g, 0.0)
        wrong_acks(g, 59.0, n=10)  # during lockout: no renewal
        self.assertEqual(g.ack_lockouts_total, 1)
        self.assertTrue(g.acknowledge(60.0, token=ACK,
                                      source="operator"))

    def test_degenerate_lockout_configs_never_lock(self):
        for kw in ({"ack_lockout_s": 0.0},
                   {"ack_lockout_total_cap_s": 0.0}):
            a, g = prod_gov(**kw)
            g.estop(0.0)
            wrong_acks(g, 0.0, n=10)
            self.assertEqual(g.ack_lockouts_total, 0, kw)
            self.assertTrue(g.acknowledge(0.0, token=ACK,
                                          source="operator"), kw)

    def test_max_failures_one_locks_on_first_failure(self):
        a, g = prod_gov(ack_max_failures=1)
        g.estop(0.0)
        wrong_acks(g, 0.0, n=1)
        self.assertEqual(g.ack_lockouts_total, 1)
        self.assertFalse(g.acknowledge(1.0, token=ACK,
                                       source="operator"))

    def test_auth_success_resets_window_even_if_ack_state_refused(self):
        # Pin: correct-token auth resets the failure window even
        # when the ack itself is then refused (still fallen). The
        # credential was proven; the rate limit is anti-guessing.
        a, g = prod_gov()
        g.estop(0.0)
        wrong_acks(g, 0.0, n=4)
        a.set_fallen(True)
        self.assertFalse(g.acknowledge(1.0, token=ACK,
                                       source="operator"))
        a.set_fallen(False)
        wrong_acks(g, 2.0, n=4)
        self.assertEqual(g.ack_lockouts_total, 0)
        wrong_acks(g, 2.0, n=1)
        self.assertEqual(g.ack_lockouts_total, 1)


class TestAckClockDomains(unittest.TestCase):
    def test_separate_windows_lock_blocks_both(self):
        # 4 sim + 4 mono failures: no lockout (windows are per
        # domain, neither wipes the other). 5th sim failure locks;
        # the lockout then blocks the mono domain too.
        a, g = prod_gov()
        g.estop(0.0)
        for _ in range(4):
            self.assertFalse(g.check_ack_auth(0.0, "operator",
                                              "wrong", "acknowledge"))
            self.assertFalse(g.check_ack_auth(None, "operator",
                                              "wrong", "acknowledge"))
        self.assertEqual(g.ack_lockouts_total, 0)
        self.assertFalse(g.check_ack_auth(0.0, "operator", "wrong",
                                          "acknowledge"))
        self.assertEqual(g.ack_lockouts_total, 1)
        self.assertFalse(g.check_ack_auth(None, "operator", ACK,
                                          "acknowledge"))
        self.assertTrue(g.acknowledge(61.0, token=ACK,
                                      source="operator"))

    def test_expiry_clears_only_own_domain_failures(self):
        a, g = prod_gov(ack_lockout_total_cap_s=600.0)
        g.estop(0.0)
        for _ in range(4):  # mono window: 4 failures banked
            g.check_ack_auth(None, "operator", "wrong", "acknowledge")
        wrong_acks(g, 0.0)  # sim lockout
        self.assertEqual(g.ack_lockouts_total, 1)
        # Sim-domain expiry clears sim failures only...
        wrong_acks(g, 61.0, n=1)
        # ...so one more mono failure is the mono window's 5th.
        g.check_ack_auth(None, "operator", "wrong", "acknowledge")
        self.assertEqual(g.ack_lockouts_total, 2)
        self.assertFalse(g.check_ack_auth(None, "operator", ACK,
                                          "acknowledge"))

    def test_mono_expiry_clears_sim_earned_lockout(self):
        # Judged by the attempting clock's expiry (Cycle 4 closing):
        # real time passing unlocks even if sim time never advances.
        a, g = prod_gov(ack_lockout_s=0.05,
                        ack_lockout_total_cap_s=0.05)
        g.estop(1000.0)
        wrong_acks(g, 1000.0)
        self.assertFalse(g.check_ack_auth(None, "operator", ACK,
                                          "acknowledge"))
        time.sleep(0.08)
        self.assertTrue(g.check_ack_auth(None, "operator", ACK,
                                         "acknowledge"))

    def test_mono_earned_lockout_sim_expiry_is_wall_epoch(self):
        # Pin (Cycle 4 closing design): a mono-earned lockout's
        # sim-domain expiry is wall-clock epoch, the prod meaning
        # of injected `now`. A small deterministic sim clock can
        # therefore never ack past it; the mono domain unlocks in
        # real time. Mixing domains in sims is a known trap.
        a, g = prod_gov()
        g.estop(0.0)
        for _ in range(5):
            g.check_ack_auth(None, "operator", "wrong", "acknowledge")
        self.assertEqual(g.ack_lockouts_total, 1)
        self.assertFalse(g.acknowledge(1000.0, token=ACK,
                                       source="operator"))
        self.assertFalse(g.check_ack_auth(None, "operator", ACK,
                                          "acknowledge"))

    def test_invalid_now_is_mono_domain_for_auth(self):
        a, g = prod_gov()
        g.estop(0.0)
        for bad in (NAN, INF, "now", 1e308, None):
            self.assertFalse(g.check_ack_auth(bad, "operator",
                                              "wrong", "acknowledge"))
        self.assertEqual(g.ack_lockouts_total, 1)

    def test_acknowledge_invalid_clock_counts_no_failure(self):
        a, g = prod_gov()
        g.estop(0.0)
        for bad in (NAN, INF, "now", 1e308):
            self.assertFalse(g.acknowledge(bad, token=ACK,
                                           source="operator"))
        self.assertEqual(g.ack_auth_failures_total, 0)
        self.assertTrue(g.acknowledge(1.0, token=ACK,
                                      source="operator"))

    def test_failure_window_boundary_exact(self):
        a, g = prod_gov()
        g.estop(0.0)
        wrong_acks(g, 0.0, n=4)
        wrong_acks(g, 60.0, n=1)  # age == window still counts
        self.assertEqual(g.ack_lockouts_total, 1)
        a, g = prod_gov()
        g.estop(0.0)
        wrong_acks(g, 0.0, n=4)
        wrong_acks(g, 60.001, n=1)  # aged out: window restarted
        self.assertEqual(g.ack_lockouts_total, 0)
        wrong_acks(g, 60.001, n=4)
        self.assertEqual(g.ack_lockouts_total, 1)

    def test_backwards_sim_clock_failures_never_age_out(self):
        # Residual pin: a caller who controls `now` in-process is
        # inside the trust boundary (Cycle 4 closing). Rewinding
        # sim time keeps failures in-window and the lockout live.
        a, g = prod_gov()
        g.estop(0.0)
        wrong_acks(g, 100.0, n=4)
        wrong_acks(g, 0.0, n=1)
        self.assertEqual(g.ack_lockouts_total, 1)
        self.assertFalse(g.acknowledge(59.0, token=ACK,
                                       source="operator"))


class TestGeofenceShrinkEdges(unittest.TestCase):
    def test_shrink_formula_exact(self):
        a, g = sim_gov()
        self.assertAlmostEqual(g.geofence_shrink_m(0.0), 0.40)
        self.assertAlmostEqual(g.geofence_shrink_m(0.3), 0.643)
        self.assertAlmostEqual(g.geofence_shrink_m(0.6), 1.066)
        self.assertAlmostEqual(g.geofence_shrink_m(9.0), 1.066)  # clamp
        self.assertAlmostEqual(g.geofence_shrink_m(-0.6), 1.066)  # abs
        feed(g, 0.0, drift=0.25)
        self.assertAlmostEqual(g.geofence_shrink_m(0.0), 0.65)
        for bad in (NAN, INF, -INF, "fast", None, True):
            self.assertEqual(g.geofence_shrink_m(bad), INF, bad)

    def test_negative_or_invalid_gate_params_fail_closed(self):
        # Bug 2 regression: mutable gate attrs, per-component check.
        for attr, val in (("sensor_latency_s", -100.0),
                          ("sensor_latency_s", -0.001),
                          ("command_latency_s", -0.5),
                          ("sensor_latency_s", NAN),
                          ("command_latency_s", True),
                          ("brake_mps2", 0.0),
                          ("brake_mps2", -1.0),
                          ("brake_mps2", NAN)):
            a, g = sim_gov()
            setattr(g.gate, attr, val)
            self.assertEqual(g.geofence_shrink_m(0.6), INF, (attr, val))
            g.update_pose(Pose(4.99, 0), 0.0)
            self.assertFalse(g._geofence_ok(0.6), (attr, val))
        a, g = sim_gov(gate=object())  # no latency attrs at all
        self.assertEqual(g.geofence_shrink_m(0.6), INF)

    def test_strictly_greater_than_shrink(self):
        fence = [(0, -4), (8, -4), (8, 4), (0, 4)]
        a, g = sim_gov(geofence=fence)
        shrink = g.geofence_shrink_m(0.0)
        g.update_pose(Pose(shrink, 0), 0.0)  # dist == shrink exactly
        self.assertFalse(g._geofence_ok(0.0))
        g.update_pose(Pose(math.nextafter(shrink, INF), 0), 0.0)
        self.assertTrue(g._geofence_ok(0.0))
        g.update_pose(Pose(math.nextafter(shrink, -INF), 0), 0.0)
        self.assertFalse(g._geofence_ok(0.0))

    def test_speed_aware_shrink_in_tick(self):
        # 0.8 m from the edge: fine at 0.1 m/s, breach at cap.
        a, g = sim_gov()
        drive(a, g, 0.0, vx=0.1, pose=Pose(4.2, 0))
        self.assertEqual(len(moves(a)), 1)
        a, g = sim_gov()
        drive(a, g, 0.0, vx=0.6, pose=Pose(4.2, 0))
        self.assertEqual(moves(a), [])
        self.assertEqual(g.state, "HELD")  # breach latches, ack req
        self.assertTrue(g._needs_ack)

    def test_turn_only_uses_minimum_shrink(self):
        # Pin: vyaw is not translational speed for shrink purposes;
        # body extent (0.30) is the rotation allowance.
        a, g = sim_gov()
        drive(a, g, 0.0, vx=0.0, vyaw=0.8, pose=Pose(4.5, 0))
        self.assertEqual(moves(a)[-1], (0.0, 0.0, 0.8))

    def test_corner_concave_and_on_edge(self):
        a, g = sim_gov(geofence=[(-4, -4), (4, -4), (4, 4), (-4, 4)])
        for pose, ok in ((Pose(3.59, 3.59), True),    # 0.41 from edges
                         (Pose(3.65, 3.65), False),   # 0.35 < shrink
                         (Pose(4.0, 0.0), False),     # on edge
                         (Pose(4.0, 4.0), False),     # on vertex
                         (Pose(4.2, 4.2), False)):    # outside corner
            g.update_pose(pose, 0.0)
            self.assertEqual(g._geofence_ok(0.0), ok, pose)
        # Concave L: notch point is outside however far from edges.
        ell = [(0, 0), (6, 0), (6, 2), (2, 2), (2, 6), (0, 6)]
        a, g = sim_gov(geofence=ell)
        g.update_pose(Pose(4, 4), 0.0)
        self.assertFalse(g._geofence_ok(0.0))
        g.update_pose(Pose(1, 4), 0.0)
        self.assertTrue(g._geofence_ok(0.0))

    def test_degenerate_fences_fail_closed_or_reject(self):
        # Collinear zero-area fence is accepted at config but can
        # never authorize motion (fail closed, pinned).
        a, g = sim_gov(geofence=[(0, 0), (1, 0), (2, 0)])
        g.update_pose(Pose(1, 0), 0.0)
        self.assertFalse(g._geofence_ok(0.0))
        # Duplicate consecutive vertex: harmless, fence still works.
        a, g = sim_gov(geofence=[(-4, -4), (4, -4), (4, -4),
                                 (4, 4), (-4, 4)])
        g.update_pose(Pose(0, 0), 0.0)
        self.assertTrue(g._geofence_ok(0.0))
        # Bowtie rejected at config.
        with self.assertRaises(ValueError):
            sim_gov(geofence=[(-4, -4), (4, 4), (4, -4), (-4, 4)])

    def test_invalid_drift_breaches(self):
        for drift in (-1.0, NAN, INF, "x"):
            a, g = sim_gov()
            drive(a, g, 0.0, vx=0.1, drift=drift)
            self.assertEqual(moves(a), [], drift)
            self.assertEqual(g.state, "HELD", drift)


class TestBatteryBoundaries(unittest.TestCase):
    def test_critical_exact_sits_epsilon_above_does_not(self):
        a, g = sim_gov()
        a.set_battery(15.0)
        g.tick(0.0)
        self.assertEqual(g.state, "STOPPING")
        a, g = sim_gov()
        a.set_battery(15.0 + 1e-9)
        g.tick(0.0)  # no intent: no sit, no commands
        self.assertEqual(g.state, "IDLE")
        self.assertEqual(a.commands, [])

    def test_return_exact_blocks_epsilon_above_moves(self):
        a, g = sim_gov()
        a.set_battery(30.0)
        drive(a, g, 0.0)
        self.assertEqual(moves(a), [])
        self.assertEqual(g.state, "STOPPING")  # graded, not latched
        a, g = sim_gov()
        a.set_battery(30.0 + 1e-9)
        drive(a, g, 0.0)
        self.assertEqual(len(moves(a)), 1)

    def test_no_hysteresis_recovery_is_immediate(self):
        # Pin: thresholds are memoryless. After the battery-low
        # graded stop completes, 30%+epsilon + stand + fresh intent
        # moves again; nothing latches the low-battery episode.
        a, g = sim_gov()
        a.set_battery(30.0)
        drive(a, g, 0.0)
        g.tick(2.6)  # Damp, IDLE, not standing
        self.assertEqual(g.state, "IDLE")
        a.set_battery(30.0 + 1e-9)
        feed(g, 3.0)
        self.assertTrue(g.submit_intent(
            Intent("stand", source="brain", token=TOK), 3.0))
        drive(a, g, 3.05)
        self.assertEqual(len(moves(a)), 1)

    def test_battery_recovery_does_not_cancel_graded_stop(self):
        a, g = sim_gov()
        drive(a, g, 0.0)
        a.set_battery(10.0)
        feed(g, 0.05)
        g.tick(0.05)
        self.assertEqual(g.state, "STOPPING")
        a.set_battery(100.0)
        g.tick(2.65)
        self.assertEqual(a.names()[-3:],
                         ["BalanceStand", "StandDown", "Damp"])
        self.assertEqual(g.state, "IDLE")

    def test_stand_trick_critical_boundary(self):
        for batt, ok in ((15.0, False), (15.0 + 1e-9, True),
                         (20.0, True)):  # below return, above critical
            a, g = sim_gov()
            a.set_battery(batt)
            feed(g, 0.0)
            self.assertEqual(g.submit_intent(
                Intent("stand", source="brain", token=TOK), 0.0),
                ok, batt)
            a, g = sim_gov()
            a.set_battery(batt)
            feed(g, 0.0)
            self.assertEqual(g.submit_intent(
                Intent("trick", trick="hello", source="brain",
                       token=TOK), 0.0), ok, batt)

    def test_invalid_battery_reads_critical_overrange_moves(self):
        for batt in (NAN, INF, -INF, "full", True, None, -5.0):
            a, g = sim_gov()
            a.set_battery(batt)
            g.tick(0.0)
            self.assertEqual(g.state, "STOPPING", batt)
        a, g = sim_gov()
        a.set_battery(150.0)  # pin: no upper clamp, treated as full
        drive(a, g, 0.0)
        self.assertEqual(len(moves(a)), 1)

    def test_geofence_authority_over_battery_low(self):
        a, g = sim_gov()
        a.set_battery(20.0)
        drive(a, g, 0.0, vx=0.6, pose=Pose(4.9, 0))
        self.assertEqual(g.state, "HELD")  # not battery STOPPING
        self.assertEqual(moves(a), [])

    def test_critical_while_moving_grades_not_damps(self):
        a, g = sim_gov()
        drive(a, g, 0.0)
        a.set_battery(15.0)
        feed(g, 0.05)
        g.tick(0.05)
        self.assertNotIn("Damp", a.names())
        self.assertEqual(g.state, "STOPPING")
        g.tick(2.65)
        self.assertEqual(a.names()[-1], "Damp")


class TestIntentTTLAndFreshness(unittest.TestCase):
    def test_ttl_exact_boundary(self):
        a, g = sim_gov()
        feed(g, 0.0)
        g.submit_intent(Intent("move", vx=0.4, source="brain",
                               token=TOK), 0.0)
        feed(g, 1.0)  # heartbeat/voxel/pose fresh, intent age == TTL
        g.tick(1.0)
        self.assertEqual(len(moves(a)), 1)
        a, g = sim_gov()
        feed(g, 0.0)
        g.submit_intent(Intent("move", vx=0.4, source="brain",
                               token=TOK), 0.0)
        feed(g, 1.000001)
        g.tick(1.000001)
        self.assertEqual(moves(a), [])
        self.assertIn("StopMove", a.names())
        self.assertEqual(g.state, "IDLE")
        self.assertIsNone(g._intent)
        # Heartbeat-only resume does not revive the expired intent.
        feed(g, 1.05)
        g.tick(1.05)
        self.assertEqual(moves(a), [])
        drive(a, g, 1.10)  # fresh intent does
        self.assertEqual(len(moves(a)), 1)

    def test_refresh_does_not_extend_ttl_resubmit_does(self):
        a, g = sim_gov()
        drive(a, g, 0.0)
        for t in (0.25, 0.5, 0.75, 1.0):
            feed(g, t)
            g.tick(t)
        self.assertEqual(len(moves(a)), 5)
        feed(g, 1.05)
        g.tick(1.05)  # intent age 1.05 despite fresh everything else
        self.assertEqual(len(moves(a)), 5)
        self.assertEqual(g.state, "IDLE")
        # Resubmission is the only extension.
        a, g = sim_gov()
        drive(a, g, 0.0)
        drive(a, g, 0.95)
        feed(g, 1.90)
        g.tick(1.90)  # age 0.95 from resubmit
        self.assertEqual(len(moves(a)), 3)

    def test_future_intent_not_fresh(self):
        a, g = sim_gov()
        feed(g, 5.0)
        g.submit_intent(Intent("move", vx=0.4, source="brain",
                               token=TOK), 5.0)
        feed(g, 4.9)
        g.tick(4.95)  # intent timestamp is in the future
        self.assertEqual(moves(a), [])
        self.assertIsNone(g._intent)

    def test_heartbeat_and_voxel_exact_boundaries(self):
        a, g = sim_gov()
        drive(a, g, 0.0)
        g.update_voxels([], 0.3)
        g.update_pose(Pose(0, 0), 0.3)
        g.tick(0.3)  # heartbeat age exactly 0.300: fresh
        self.assertEqual(len(moves(a)), 2)
        a, g = sim_gov()
        drive(a, g, 0.0)
        g.update_voxels([], 0.301)
        g.update_pose(Pose(0, 0), 0.301)
        g.tick(0.301)
        self.assertEqual(len(moves(a)), 1)
        self.assertEqual(g.state, "IDLE")
        # Voxel age exactly 0.500 fresh, epsilon past stops.
        a, g = sim_gov()
        drive(a, g, 0.0)
        g.heartbeat(0.5)
        g.update_pose(Pose(0, 0), 0.5)
        g.tick(0.5)
        self.assertEqual(len(moves(a)), 2)
        a, g = sim_gov()
        drive(a, g, 0.0)
        g.heartbeat(0.500001)
        g.update_pose(Pose(0, 0), 0.500001)
        g.tick(0.500001)
        self.assertEqual(len(moves(a)), 1)

    def test_brain_dead_sit_timing_from_detection(self):
        # 3 s runs from the first stale-heartbeat tick, not from
        # the last heartbeat (pin; detection latency is additive).
        a, g = sim_gov()
        drive(a, g, 0.0)
        g.tick(2.0)  # heartbeat stale detected here
        self.assertEqual(g.state, "IDLE")
        g.tick(4.999)
        self.assertEqual(g.state, "IDLE")
        self.assertNotIn("BalanceStand", a.names())
        g.tick(5.0)
        self.assertEqual(g.state, "STOPPING")

    def test_20hz_gate_exact_and_suppressed_tick_keeps_intent(self):
        a, g = sim_gov()
        drive(a, g, 0.0)
        feed(g, 0.049)
        g.tick(0.049)
        self.assertEqual(len(moves(a)), 1)  # suppressed, not dropped
        self.assertIsNotNone(g._intent)
        feed(g, 0.05)
        g.tick(0.05)  # exactly 1/20 s: emits (suppression did not
        self.assertEqual(len(moves(a)), 2)  # move _last_move_t)


class TestGradedStopTransitions(unittest.TestCase):
    def test_step_due_times_exact_and_order(self):
        a, g = sim_gov()
        drive(a, g, 0.0)
        g.request_stop(1.0, "test")
        self.assertEqual(g.state, "STOPPING")
        g.tick(1.099)
        self.assertNotIn("BalanceStand", a.names())
        g.tick(1.1)
        self.assertEqual(a.names()[-1], "BalanceStand")
        g.tick(3.099)
        self.assertNotIn("StandDown", a.names())
        g.tick(3.1)
        self.assertEqual(a.names()[-1], "StandDown")
        g.tick(3.599)
        self.assertNotIn("Damp", a.names())
        g.tick(3.6)
        self.assertEqual(a.names()[-1], "Damp")
        self.assertEqual(g.state, "IDLE")
        self.assertFalse(g._standing)

    def test_time_jump_runs_all_steps_no_move_same_tick(self):
        a, g = sim_gov()
        drive(a, g, 0.0)
        g.request_stop(1.0, "test")
        g.tick(100.0)
        self.assertEqual(a.names()[-3:],
                         ["BalanceStand", "StandDown", "Damp"])
        self.assertEqual(len(moves(a)), 1)
        self.assertEqual(g.state, "IDLE")

    def test_estop_during_stopping_keeps_steps_and_latch(self):
        a, g = sim_gov()
        drive(a, g, 0.0)
        g.request_stop(1.0, "test")
        g.estop(1.5)
        self.assertEqual(g.state, "ESTOP")
        self.assertFalse(g.acknowledge(2.0))  # steps still pending
        g.tick(3.599)
        self.assertNotIn("Damp", a.names())  # timers not reset/early
        g.tick(3.6)
        self.assertEqual(a.names()[-1], "Damp")
        self.assertEqual(g.state, "ESTOP")  # Damp does not clear latch
        self.assertTrue(g.acknowledge(3.7))
        self.assertEqual(g.state, "IDLE")

    def test_stop_spam_does_not_defer_damp(self):
        a, g = sim_gov()
        drive(a, g, 0.0)
        g.request_stop(1.0, "test")
        for t in (1.5, 2.0, 2.5, 3.0):
            g.request_stop(t, "spam")
        g.tick(3.6)
        self.assertEqual(a.names()[-1], "Damp")

    def test_estop_coast_boundary(self):
        # Hold StopMoves at t=0; coast until t=1.0. ESTOP inside
        # coast grades; ESTOP at exactly coast end Damps at once.
        a, g = sim_gov()
        drive(a, g, 0.0)
        g.submit_intent(Intent("hold", source="brain", token=TOK), 0.0)
        g.estop(0.999)
        self.assertNotIn("Damp", a.names())
        self.assertEqual(g.state, "ESTOP")
        a, g = sim_gov()
        drive(a, g, 0.0)
        g.submit_intent(Intent("hold", source="brain", token=TOK), 0.0)
        g.estop(1.0)
        self.assertEqual(a.names()[-1], "Damp")
        self.assertEqual(g.state, "ESTOP")

    def test_fall_and_link_cancel_pending_steps(self):
        a, g = sim_gov()
        drive(a, g, 0.0)
        g.request_stop(1.0, "test")
        a.set_fallen(True)
        g.tick(1.2)
        self.assertEqual(g.state, "FAULT")
        g.tick(10.0)
        self.assertNotIn("BalanceStand", a.names())
        self.assertNotIn("Damp", a.names())
        self.assertFalse(g.acknowledge(10.0))  # still fallen
        a.set_fallen(False)
        self.assertTrue(g.acknowledge(10.0))
        self.assertFalse(g._standing)  # ack alone does not re-stand

        a, g = sim_gov()
        drive(a, g, 0.0)
        g.request_stop(1.0, "test")
        a.set_connected(False)
        g.tick(1.2)
        self.assertEqual(g.state, "LINK_LOST")
        a.set_connected(True)
        g.tick(1.3)
        self.assertEqual(g.state, "HELD")  # reconnect holds for ack
        g.tick(10.0)
        self.assertNotIn("Damp", a.names())
        self.assertTrue(g.acknowledge(10.0))

    def test_damp_send_failure_still_ends_stopping_not_standing(self):
        class DampFails(MockAdapter):
            def damp(self):
                raise RuntimeError("send failed")
        a = DampFails()
        g = Governor(a, geofence=FENCE, motion_token=TOK)
        g.set_deadman(True)
        drive(a, g, 0.0)
        g.request_stop(1.0, "test")
        g.tick(3.6)  # must not raise
        self.assertEqual(g.state, "IDLE")
        self.assertFalse(g._standing)
        drive(a, g, 3.7)  # move blocked until stand
        self.assertEqual(len(moves(a)), 1)

    def test_deadman_and_dashboard_stop_classes(self):
        # Deadman release while moving: ESTOP latch, graded.
        a, g = sim_gov()
        drive(a, g, 0.0)
        g.set_deadman(False)
        feed(g, 0.05)
        g.tick(0.05)
        self.assertEqual(g.state, "ESTOP")
        self.assertNotIn("Damp", a.names())
        # Deadman never held at standstill: blocked, no latch/Damp.
        a, g = sim_gov()
        g.set_deadman(False)
        drive(a, g, 0.0)
        self.assertEqual(moves(a), [])
        self.assertEqual(g.state, "IDLE")
        self.assertNotIn("Damp", a.names())
        # Dashboard loss supervised: plain graded stop, no ack latch.
        a, g = sim_gov()
        drive(a, g, 0.0)
        g.set_dashboard(False)
        feed(g, 0.05)
        g.tick(0.05)
        self.assertEqual(g.state, "STOPPING")
        self.assertFalse(g._needs_ack)
        # Unsupervised: dashboard state does not block motion.
        a, g = sim_gov(supervised=False)
        g.set_dashboard(False)
        drive(a, g, 0.0)
        self.assertEqual(len(moves(a)), 1)

    def test_latched_tick_is_inert_even_battery_critical(self):
        # HELD (geofence breach) + standing + critical battery:
        # tick must not fall through to the battery-sit path
        # (alert/audit spam, stop attempts against the latch).
        a, g = sim_gov()
        drive(a, g, 0.0, vx=0.6, pose=Pose(4.9, 0))
        self.assertEqual(g.state, "HELD")
        self.assertTrue(g._standing)
        a.set_battery(10.0)
        cmds, alerts = list(a.commands), len(g.alerts)
        for t in (0.05, 0.10, 0.15):
            feed(g, t)
            self.assertEqual(g.tick(t), "HELD")
        self.assertEqual(a.commands, cmds)
        self.assertEqual(len(g.alerts), alerts)

    def test_move_in_latched_state_dropped_not_stored(self):
        a, g = sim_gov()
        g.estop(0.0)
        feed(g, 0.1)
        self.assertTrue(g.submit_intent(
            Intent("move", vx=0.4, source="brain", token=TOK), 0.1))
        self.assertIsNone(g._intent)
        self.assertTrue(g.acknowledge(0.2))
        feed(g, 0.25)
        g.tick(0.25)  # no stale resume after ack
        self.assertEqual(moves(a), [])
        # Ack is not a general latch-clear outside latched states.
        self.assertFalse(g.acknowledge(0.3))


class TestSeededFuzzProperty(unittest.TestCase):
    def test_random_ops_move_invariants(self):
        total_moves = total_damps = 0
        for seed in range(12):
            rng = random.Random(77000 + seed)
            a, g = sim_gov()
            t = 0.0
            seen = 0
            last_move_t = None
            for _ in range(400):
                t += rng.choice([0.0, 0.01, 0.05, 0.1, 0.25, 0.6])
                op = rng.random()
                pre = None
                if op < 0.40:  # drive; mostly with operator recovery
                    if rng.random() < 0.75:
                        a.set_fallen(False)
                        a.set_connected(True)
                        a.set_battery(100.0)
                        g.set_deadman(True)
                        g.set_dashboard(True)
                        if g.state in ("HELD", "ESTOP", "FAULT",
                                       "LINK_LOST"):
                            g.tick(t)  # LINK_LOST -> HELD on reconnect
                            g.acknowledge(t)
                        if not g._standing and g.state == "IDLE" \
                                and not g._stop_steps:
                            feed(g, t)
                            g.submit_intent(Intent(
                                "stand", source="brain", token=TOK), t)
                    feed(g, t, drift=rng.choice([0.0, 0.1]))
                    g.submit_intent(Intent(
                        "move", vx=rng.uniform(-2, 2),
                        vy=rng.uniform(-2, 2),
                        vyaw=rng.uniform(-2, 2),
                        source="brain", token=TOK), t)
                    pre = (g.state, g._needs_ack, g._deadman,
                           g._heartbeat_t, g._intent_t,
                           a.state().battery_pct)
                    g.tick(t)
                elif op < 0.55:  # bare tick (maybe stale everything)
                    pre = (g.state, g._needs_ack, g._deadman,
                           g._heartbeat_t, g._intent_t,
                           a.state().battery_pct)
                    g.tick(t)
                elif op < 0.65:  # random intent, any source/token
                    g.submit_intent(Intent(
                        rng.choice(["move", "stand", "stop", "sit",
                                    "hold", "trick", "bogus"]),
                        vx=rng.choice([0.4, NAN, INF, 99.0]),
                        vyaw=rng.choice([0.0, 9.0, NAN]),
                        trick=rng.choice(["hello", "frontflip", ""]),
                        source=rng.choice(["brain", "nav2", "tunnel",
                                           "dashboard", None]),
                        token=rng.choice([TOK, "wrong", ""])), t)
                elif op < 0.72:
                    g.estop(t)
                elif op < 0.79:
                    g.request_stop(t, "fuzz")
                elif op < 0.86:
                    g.acknowledge(t)
                elif op < 0.93:
                    g.set_deadman(rng.random() < 0.8)
                    g.set_dashboard(rng.random() < 0.9)
                    a.set_battery(rng.choice([100.0, 100.0, 25.0,
                                              10.0, NAN]))
                else:
                    a.set_fallen(rng.random() < 0.3)
                    a.set_connected(rng.random() < 0.8)
                    feed(g, t)
                # Invariants on every newly emitted command.
                for name, args in a.commands[seen:]:
                    if name == "Move":
                        total_moves += 1
                        vx, vy, vyaw = args
                        self.assertTrue(all(math.isfinite(v)
                                            for v in args), args)
                        self.assertLessEqual(math.hypot(vx, vy),
                                             MAX_SPEED + 1e-9, args)
                        self.assertLessEqual(abs(vyaw),
                                             MAX_TURN + 1e-9, args)
                        # Move only ever comes out of tick, and
                        # only from an unlatched, acked, deadman-
                        # held, heartbeat/intent-fresh, battery-ok
                        # pre-tick state.
                        self.assertIsNotNone(pre, "Move outside tick")
                        state, needs_ack, deadman, hb_t, int_t, \
                            batt = pre
                        self.assertNotIn(state, ("ESTOP", "FAULT",
                                                 "LINK_LOST", "HELD",
                                                 "STOPPING"))
                        self.assertFalse(needs_ack)
                        self.assertTrue(deadman)
                        self.assertIsNotNone(hb_t)
                        self.assertTrue(0.0 <= t - hb_t <= 0.300)
                        self.assertIsNotNone(int_t)
                        self.assertTrue(0.0 <= t - int_t <= 1.0)
                        self.assertGreater(batt, 30.0)
                        last_move_t = t
                    elif name == "Damp":
                        total_damps += 1
                        if last_move_t is not None:
                            # Never Damp inside the coast window of
                            # the last emitted Move.
                            self.assertGreaterEqual(
                                t - last_move_t, 1.0 - 1e-9,
                                f"Damp {t - last_move_t}s after Move")
                seen = len(a.commands)
                self.assertIn(g.state, ("IDLE", "MOVING", "STOPPING",
                                        "HELD", "ESTOP", "LINK_LOST",
                                        "FAULT"))
            self.assertTrue(g.audit.verify_chain())
            self.assertLessEqual(len(g.alerts), g.ALERT_CAP)
        self.assertGreater(total_moves, 300)  # not vacuous
        self.assertGreater(total_damps, 0)

    def test_ack_auth_fuzz_success_only_operator_token(self):
        rng = random.Random(424242)
        a, g = prod_gov()
        # Prod clock domain: injected `now` is wall epoch, which is
        # what a mono-earned lockout records as its sim expiry.
        # (With small deterministic sim times instead, one
        # mono-earned lockout would block sim ack until epoch --
        # pinned in test_mono_expiry_clears_sim_earned_lockout's
        # mirror; deterministic sims must not mix domains lightly.)
        t = 1_800_000_000.0
        g.estop(t)
        attempts = failures = successes = 0
        for _ in range(2000):
            t += rng.choice([0.0, 0.1, 1.0, 10.0, 70.0])
            source = rng.choice(["operator", "dashboard", "tunnel",
                                 "brain", None, "Operator", 7])
            token = rng.choice([ACK, MOTION, "wrong", None, ""])
            now = rng.choice([t, None, NAN])
            ok = g.check_ack_auth(now, source, token, "acknowledge")
            attempts += 1
            if ok:
                successes += 1
                self.assertEqual(source, "operator")
                self.assertEqual(token, ACK)
            else:
                failures += 1
            # Total granted lockout in the cap window never exceeds
            # the cap, whatever the domain mix.
            self.assertLessEqual(
                sum(gr[2] for gr in g._ack_lockout_grants),
                60.0 + 1e-9)
        self.assertEqual(g.ack_auth_failures_total, failures)
        self.assertGreater(successes, 0)
        self.assertGreater(g.ack_lockouts_total, 0)


if __name__ == "__main__":
    unittest.main()

"""Deep Cycle 5 Lane E: Nav2 boundary replay corpus hardening.

Recorded-style cmd_vel sequences (jitter, burst, clock step fwd/back,
sustained delay, duplicate/out-of-order stamps, NaN/inf, diagonal
over-cap, stall-then-flood, cancel-then-delayed-stream) replayed
deterministically through the real BodyD/governor + MockAdapter.
Every replayed event is checked against governor-intent invariants:
Move magnitude <= 0.6 / |yaw| <= 0.8, never Move(0,0,0), no new Move
while the bridge is BLOCKED, |clock_offset_s| <= 2.25 always,
seen-set/alert caps hold, and the corrected watermark only ever
moves backwards on a confirmed host-clock rebase.

Bugs found by this corpus and fixed in nav2_bridge.py:
1. Stamps first presented out-of-window / malformed / during a
   clock anomaly were not remembered, so the same packet replayed
   later (fresh-looking age, fixed velocity) was accepted.
2. A delayed pre-cancel stream was learned as a clock offset after
   a zero cancel and resumed motion on pre-cancel commands.
Residuals pinned, not hidden: sustained delay without a cancel is
still learned as offset (indistinguishable), and the 8192-stamp
seen horizon counts presentations, so a junk flood can evict a
future-dated stamp that then replays once fresh.
SIM-ONLY (rclpy absent is fine); caps unchanged; no network.
"""
import math
import random
import unittest

from patrol_os import BodyD, MockAdapter, Pose
from patrol_os.governor import MAX_SPEED, MAX_TURN
from patrol_os.nav2_bridge import (
    ALERT_CAP, MAX_CLOCK_OFFSET_S, SEEN_STAMP_CAP, Nav2Bridge, Twist)

FENCE = [(-1, -1), (3, -1), (3, 3), (-1, 3)]


def make(**bridge_kw):
    a = MockAdapter()
    b = BodyD(a, geofence=FENCE, motion_token="local-only")
    b.set_deadman(True)
    return a, b, Nav2Bridge(b, token=b.governor.motion_token, **bridge_kw)


def cmd(b, br, twist, t):
    b.update_voxels([], t)
    b.update_pose(Pose(1, 1), t)
    return br.on_cmd_vel(twist, now=t)


def moves(a):
    return [c for c in a.commands if c[0] == "Move"]


class Corpus:
    """Deterministic replay with per-event invariant checks."""

    def __init__(self, **bridge_kw):
        self.a, self.b, self.br = make(**bridge_kw)
        self.events = 0

    def play(self, twist, t):
        a, b, br = self.a, self.b, self.br
        n_moves = len(moves(a))
        blocked_before = br.blocked
        wm_before = br._stamp_watermark
        host_rebases_before = br.stats["host_clock_rebases"]
        result = cmd(b, br, twist, t)
        self.events += 1
        for _, (vx, vy, vyaw) in moves(a)[n_moves:]:
            assert math.hypot(vx, vy) <= MAX_SPEED + 1e-9, (vx, vy)
            assert abs(vyaw) <= MAX_TURN + 1e-9, vyaw
            assert (vx, vy, vyaw) != (0.0, 0.0, 0.0)
            assert not blocked_before, "Move emitted while BLOCKED"
        assert abs(br.clock_offset_s) <= MAX_CLOCK_OFFSET_S + 1e-9, \
            br.clock_offset_s
        assert br.clock_uncertainty_s <= 0.05 + 1e-9
        assert len(br._seen_stamps) <= SEEN_STAMP_CAP
        assert len(br.alerts) <= ALERT_CAP
        if (wm_before is not None and br._stamp_watermark is not None
                and br._stamp_watermark < wm_before - 1e-9):
            assert br.stats["host_clock_rebases"] > host_rebases_before, \
                "watermark moved backwards without host rebase"
        return result

    def stream(self, offset, t0=10.0, n=40, dt=0.05, vx=0.4):
        return [self.play(Twist(vx, 0, 0, stamp=t0 + i * dt + offset),
                          t0 + i * dt) for i in range(n)]


class FakeBody:
    """Governor-interface double for heartbeat/submit/latch counts."""

    def __init__(self):
        self.hb = 0
        self.subs = []
        self.gov = "IDLE"
        self.alerts = []

    def heartbeat(self, now):
        self.hb += 1

    def submit(self, intent, now):
        self.subs.append(intent.kind)
        return self.gov not in ("HELD", "ESTOP", "FAULT", "LINK_LOST")

    def tick(self, now):
        pass

    def state(self):
        return {"governor": self.gov, "alerts": self.alerts}


class TestPresentedStampMemory(unittest.TestCase):
    """Bug 1: first presentation in any verdict must be remembered."""

    def test_future_probe_replayed_when_fresh_dropped(self):
        c = Corpus()
        self.assertFalse(c.play(Twist(0.4, 0, 0, stamp=13.0), 10.0))
        self.assertFalse(c.play(Twist(0.4, 0, 0, stamp=13.0), 13.0))
        self.assertEqual(moves(c.a), [])
        self.assertEqual(c.br.stats["rejected_replay"], 1)
        # A genuinely new stamp at the same instant still drives.
        self.assertTrue(c.play(Twist(0.4, 0, 0, stamp=13.05), 13.05))
        self.assertEqual(len(moves(c.a)), 1)

    def test_beyond_bound_stream_stamps_replay_dropped(self):
        c = Corpus()
        res = c.stream(3.0, n=20)          # stamps 13.0..13.95 at t=10..
        self.assertFalse(any(res))
        self.assertEqual(c.br.stats["clock_rebases"], 0)
        self.assertFalse(c.play(Twist(0.4, 0, 0, stamp=13.5), 13.5))
        self.assertEqual(moves(c.a), [])
        self.assertTrue(c.play(Twist(0.4, 0, 0, stamp=14.0), 14.0))

    def test_nan_velocity_stamp_fixed_replay_dropped(self):
        c = Corpus()
        self.assertTrue(c.play(Twist(0.4, 0, 0, stamp=10.0), 10.0))
        self.assertFalse(
            c.play(Twist(float("nan"), 0, 0, stamp=10.1), 10.1))
        self.assertEqual(c.b.governor.state, "STOPPING")  # graded stop
        self.assertFalse(c.play(Twist(0.4, 0, 0, stamp=10.1), 10.15))
        # Fresh stamp is forwarded by the bridge, but the governor's
        # graded stop (Damp sequence) wins: no Move from cmd_vel alone.
        self.assertTrue(c.play(Twist(0.4, 0, 0, stamp=10.2), 10.2))
        self.assertEqual(len(moves(c.a)), 1)

    def test_frame_invalid_stamp_fixed_replay_dropped(self):
        c = Corpus()
        self.assertFalse(c.play(
            Twist(0.4, 0, 0, stamp=10.0, frame_id="map"), 10.0))
        self.assertFalse(c.play(Twist(0.4, 0, 0, stamp=10.0), 10.05))
        self.assertEqual(moves(c.a), [])
        self.assertTrue(c.play(Twist(0.4, 0, 0, stamp=10.1), 10.1))

    def test_malformed_dict_stamp_fixed_replay_dropped(self):
        c = Corpus()
        bad = {"header": {"stamp": {"sec": 10, "nanosec": 0},
                          "frame_id": "base_link"},
               "twist": {"linear": {"x": True}, "angular": {}}}
        self.assertFalse(c.play(bad, 10.0))
        self.assertFalse(c.play(Twist(0.4, 0, 0, stamp=10.0), 10.05))
        bad_cov = {"header": {"stamp": {"sec": 10, "nanosec": 500000000},
                              "frame_id": "base_link"},
                   "twist": {"twist": {"linear": {"x": 0.4},
                                       "angular": {}},
                             "covariance": [0.0] * 35}}
        self.assertFalse(c.play(bad_cov, 10.5))
        self.assertFalse(c.play(Twist(0.4, 0, 0, stamp=10.5), 10.55))
        self.assertEqual(moves(c.a), [])

    def test_clock_anomaly_presentation_remembered(self):
        c = Corpus()
        for i in range(20):
            c.play(Twist(0.4, 0, 0, stamp=10 + i * 0.05), 10 + i * 0.05)
        res = []
        for i in range(40):                # host steps back 1 s
            ts = 11.0 + i * 0.05
            res.append(c.play(Twist(0.4, 0, 0, stamp=ts), ts - 1.0))
        self.assertEqual(res.index(True), 15)
        self.assertEqual(c.br.stats["host_clock_rebases"], 1)
        self.assertIn(11.5, c.br._seen_stamps)   # shown during anomaly
        n = len(moves(c.a))
        self.assertFalse(c.play(Twist(0.4, 0, 0, stamp=11.5), 11.95))
        self.assertEqual(len(moves(c.a)), n)

    def test_nonfinite_now_presentation_remembered(self):
        c = Corpus()
        self.assertFalse(
            c.br.on_cmd_vel(Twist(0.4, 0, 0, stamp=10.0), now=float("nan")))
        self.assertFalse(c.play(Twist(0.4, 0, 0, stamp=10.0), 10.0))
        self.assertEqual(moves(c.a), [])
        self.assertTrue(c.play(Twist(0.4, 0, 0, stamp=10.05), 10.05))


class TestCancelFloor(unittest.TestCase):
    """Bug 2: delayed pre-cancel stream must not undo a zero cancel."""

    def _cancel_then_delayed(self, stamped_zero):
        c = Corpus()
        for i in range(20):
            c.play(Twist(0.4, 0, 0, stamp=10 + i * 0.05), 10 + i * 0.05)
        zero = Twist(0, 0, 0, stamp=11.0) if stamped_zero else Twist(0, 0, 0)
        self.assertTrue(c.play(zero, 11.0))
        n = len(moves(c.a))
        res = []
        for i in range(28):                # generated 9.6..10.95, +1.5 s
            gen = 9.6 + i * 0.05
            res.append(c.play(Twist(0.4, 0, 0, stamp=gen), gen + 1.5))
        return c, res, n

    def test_stamped_zero_cancel_not_undone_by_delayed_stream(self):
        c, res, n = self._cancel_then_delayed(True)
        self.assertFalse(any(res))
        self.assertEqual(c.br.stats["clock_rebases"], 0)
        self.assertEqual(c.br.clock_offset_s, 0.0)
        self.assertEqual(len(moves(c.a)), n)
        self.assertEqual(c.b.governor.state, "IDLE")

    def test_unstamped_zero_cancel_not_undone_by_delayed_stream(self):
        c, res, n = self._cancel_then_delayed(False)
        self.assertFalse(any(res))
        self.assertEqual(c.br.stats["clock_rebases"], 0)
        self.assertEqual(len(moves(c.a)), n)
        self.assertEqual(c.b.governor.state, "IDLE")

    def test_replayed_older_zero_does_not_lower_cancel_floor(self):
        c, res, n = self._cancel_then_delayed(True)
        self.assertFalse(any(res))
        # Fresh rig: cancel at stamp 11.0, replay an older zero
        # (stamp 10.6, still inside the stale window), then the
        # delayed pre-cancel stream must still not be learned.
        c = Corpus()
        for i in range(20):
            c.play(Twist(0.4, 0, 0, stamp=10 + i * 0.05), 10 + i * 0.05)
        self.assertTrue(c.play(Twist(0, 0, 0, stamp=11.0), 11.0))
        self.assertTrue(c.play(Twist(0, 0, 0, stamp=10.6), 11.05))
        n = len(moves(c.a))
        res = []
        for i in range(28):
            gen = 9.6 + i * 0.05
            res.append(c.play(Twist(0.4, 0, 0, stamp=gen), gen + 1.5))
        self.assertFalse(any(res))
        self.assertEqual(c.br.stats["clock_rebases"], 0)
        self.assertEqual(len(moves(c.a)), n)

    def test_legit_step_back_after_cancel_crosses_floor_and_resumes(self):
        c = Corpus()
        for i in range(20):
            c.play(Twist(0.4, 0, 0, stamp=10 + i * 0.05), 10 + i * 0.05)
        self.assertTrue(c.play(Twist(0, 0, 0, stamp=11.0), 11.0))
        # Sender clock steps back 1 s after the cancel: raw stamps
        # restart at 10.05. Reviewer 5b: floor is arrival+offset
        # bound (13.25), not the cancel stamp, so resume is at
        # i=75 (~3.75 s bounded extra stop, safety>availability).
        res = [c.play(Twist(0.4, 0, 0, stamp=10.05 + i * 0.05),
                      11.05 + i * 0.05) for i in range(90)]
        self.assertEqual(res.index(True), 75)   # bounded extra stop
        self.assertEqual(c.br.stats["clock_rebases"], 1)
        self.assertAlmostEqual(c.br.clock_offset_s, -0.98, delta=0.03)
        self.assertEqual(c.b.governor.state, "MOVING")

    def test_sustained_delay_without_cancel_still_learned_residual(self):
        # Documented equivalence: no cancel, constant 0.8 s delay is
        # indistinguishable from a -0.8 s sender offset and is learned.
        c = Corpus()
        for i in range(20):
            c.play(Twist(0.4, 0, 0, stamp=10 + i * 0.05), 10 + i * 0.05)
        res = []
        for i in range(60):
            gen = 11.0 + i * 0.05
            res.append(c.play(Twist(0.4, 0, 0, stamp=gen), gen + 0.8))
        self.assertEqual(res.index(True), 15)
        self.assertEqual(sum(res), 45)
        self.assertEqual(c.br.stats["clock_rebases"], 1)
        self.assertAlmostEqual(c.br.clock_offset_s, -0.78, delta=0.03)
        self.assertEqual(c.b.governor.state, "MOVING")


class TestCumulativeOffsetBound(unittest.TestCase):
    def test_host_back_steps_half_second_cumulative(self):
        c = Corpus()
        for i in range(20):
            c.play(Twist(0.4, 0, 0, stamp=10 + i * 0.05), 10 + i * 0.05)
        host, sender = 11.0, 11.0
        accepted_per_step = []
        for _ in range(8):
            host -= 0.5
            acc = 0
            for _ in range(40):
                acc += c.play(Twist(0.4, 0, 0, stamp=sender), host)
                sender += 0.05
                host += 0.05
            accepted_per_step.append(acc)
            self.assertLessEqual(abs(c.br.clock_offset_s),
                                 MAX_CLOCK_OFFSET_S)
        # Four 0.5 s steps absorbed (offset +2.02); the fifth would
        # cross the cumulative bound and every later step stays stopped.
        self.assertEqual(accepted_per_step, [17, 17, 17, 17, 0, 0, 0, 0])
        self.assertAlmostEqual(c.br.clock_offset_s, 2.02, delta=0.03)
        self.assertEqual(c.b.governor.state, "IDLE")

    def test_sender_slow_drift_incremental_rebases_bounded(self):
        c = Corpus()
        acc = 0
        for i in range(1600):              # offset drifts to -3.5 s
            t = i * 0.05
            acc += c.play(Twist(0.4, 0, 0, stamp=t + max(-0.05 * t, -3.5)), t)
        self.assertEqual(acc, 965)
        self.assertEqual(c.br.stats["clock_rebases"], 4)
        self.assertAlmostEqual(c.br.clock_offset_s, -2.046, delta=0.03)
        self.assertLessEqual(abs(c.br.clock_offset_s), MAX_CLOCK_OFFSET_S)
        self.assertEqual(c.b.governor.state, "IDLE")   # beyond bound: stopped

    def test_mixed_sender_host_walk_and_replay_sweep(self):
        c = Corpus()
        res = c.stream(-2.0, n=40)
        self.assertEqual(res.index(True), 15)
        self.assertAlmostEqual(c.br.clock_offset_s, -1.98, delta=0.03)
        # Host steps back 2 s: cumulative offset -1.98 + 2 = +0.02.
        res = [c.play(Twist(0.4, 0, 0, stamp=10.0 + i * 0.05),
                      10.0 + i * 0.05) for i in range(40)]
        self.assertEqual(res.index(True), 15)
        self.assertEqual(c.br.stats["host_clock_rebases"], 1)
        self.assertAlmostEqual(c.br.clock_offset_s, -0.03, delta=0.03)
        # Host back another 2 s: cumulative +2.02, still in bound.
        res = [c.play(Twist(0.4, 0, 0, stamp=12.0 + i * 0.05),
                      10.0 + i * 0.05) for i in range(60)]
        self.assertEqual(res.index(True), 30)
        self.assertEqual(c.br.stats["host_clock_rebases"], 2)
        self.assertAlmostEqual(c.br.clock_offset_s, 2.02, delta=0.03)
        # Host back 0.5 s more would cross the bound: refused, stopped.
        res = [c.play(Twist(0.4, 0, 0, stamp=15.0 + i * 0.05),
                      12.5 + i * 0.05) for i in range(40)]
        self.assertFalse(any(res))
        self.assertAlmostEqual(c.br.clock_offset_s, 2.02, delta=0.03)
        # Replay sweep of pre-walk stamps: none accepted.
        acc = sum(c.play(Twist(0.4, 0, 0, stamp=8.0 + k * 0.05),
                         14.5 + k * 0.05) for k in range(40))
        self.assertEqual(acc, 0)

    def test_sender_repeated_forward_step_beyond_bound(self):
        c = Corpus()
        res = c.stream(2.0, n=40)
        self.assertEqual(res.index(True), 15)
        self.assertAlmostEqual(c.br.clock_offset_s, 2.02, delta=0.03)
        res = c.stream(4.0, t0=12.0, n=60)     # another +2 s step
        self.assertFalse(any(res))
        self.assertAlmostEqual(c.br.clock_offset_s, 2.02, delta=0.03)
        self.assertEqual(c.br.stats["clock_rebases"], 1)

    def test_declared_offset_at_bound_host_step_refused(self):
        c = Corpus(clock_offset_s=2.25)
        res = c.stream(2.25, n=20)
        self.assertTrue(all(res))
        res = []
        for i in range(40):                # host back 0.5, sender same
            t = 11.0 + i * 0.05
            res.append(c.play(Twist(0.4, 0, 0, stamp=t + 2.25), t - 0.5))
        self.assertFalse(any(res))
        self.assertEqual(c.br.clock_offset_s, 2.25)

    def test_max_offset_config_clamped_not_honoured(self):
        c = Corpus(max_clock_offset_s=30.0)
        self.assertEqual(c.br.max_clock_offset_s, MAX_CLOCK_OFFSET_S)
        res = c.stream(3.0, n=60)
        self.assertFalse(any(res))
        self.assertEqual(moves(c.a), [])
        with self.assertRaises(ValueError):
            make(max_clock_offset_s=30.0, clock_offset_s=2.3)


class TestCorpusSequences(unittest.TestCase):
    def _jitter(self, sigma, seed=7, n=200):
        rng = random.Random(seed)
        c = Corpus()
        samples = []
        for i in range(n):
            g = i * 0.05
            delay = max(0.001, 0.02 + rng.gauss(0.0, sigma))
            samples.append((g + delay, g))
        samples.sort()
        acc = stale = 0
        max_age = 0.0
        for arrival, g in samples:
            if c.play(Twist(0.4, 0, 0, stamp=g), arrival):
                acc += 1
                stale += arrival - g > 0.55
                max_age = max(max_age, arrival - g)
        return c, acc, stale, max_age

    def test_jitter_sigma10ms(self):
        c, acc, stale, max_age = self._jitter(0.01)
        self.assertEqual((acc, stale), (195, 0))
        self.assertAlmostEqual(max_age, 0.047, delta=0.002)
        self.assertEqual(c.br.stats["rejected_replay"], 0)
        self.assertEqual(c.br.stats["rejected_rate"], 5)
        self.assertEqual(c.b.governor.state, "MOVING")

    def test_jitter_sigma50ms_out_of_order(self):
        c, acc, stale, max_age = self._jitter(0.05)
        self.assertEqual((acc, stale), (147, 0))
        self.assertAlmostEqual(max_age, 0.100, delta=0.002)
        self.assertEqual(c.br.stats["rejected_replay"], 28)
        self.assertEqual(c.br.stats["rejected_rate"], 25)
        self.assertEqual(c.b.governor.state, "MOVING")

    def test_burst_delay_no_rebase_recovers(self):
        c = Corpus()
        samples = []
        for i in range(160):
            g = i * 0.05
            delay = 0.02 + (0.8 if 2.0 <= g < 2.4 else 0.0)
            samples.append((g + delay, g))
        samples.sort()
        acc = stale = 0
        for arrival, g in samples:
            if c.play(Twist(0.4, 0, 0, stamp=g), arrival):
                acc += 1
                stale += arrival - g > 0.55
        self.assertEqual(stale, 0)
        self.assertEqual(c.br.stats["clock_rebases"], 0)
        self.assertEqual(c.b.governor.state, "MOVING")
        self.assertGreater(acc, 140)

    def test_delay_ramp_learned_in_steps_residual(self):
        # Delay ramping 0 -> 1.2 s is a slow drift: learned in steps,
        # truly-old commands accepted after the first rebase. Pinned.
        c = Corpus()
        samples = []
        for i in range(600):
            g = i * 0.05
            samples.append((g + min(1.2, 0.05 * g), g))
        samples.sort()
        acc = stale = 0
        for arrival, g in samples:
            if c.play(Twist(0.4, 0, 0, stamp=g), arrival):
                acc += 1
                stale += arrival - g > 0.55
        self.assertEqual((acc, stale), (570, 365))
        self.assertEqual(c.br.stats["clock_rebases"], 2)
        self.assertAlmostEqual(c.br.clock_offset_s, -1.016, delta=0.03)
        self.assertEqual(c.b.governor.state, "MOVING")

    def test_stall_then_flood(self):
        c = Corpus()
        for i in range(20):
            c.play(Twist(0.4, 0, 0, stamp=i * 0.05), i * 0.05)
        self.assertTrue(c.br.watchdog(2.5))
        self.assertEqual(c.br.stats["stalls"], 1)
        res = [c.play(Twist(0.4, 0, 0, stamp=2.5 + i * 0.001), 2.5)
               for i in range(100)]
        self.assertEqual(sum(res), 1)
        self.assertEqual(c.br.stats["rejected_rate"], 50)
        self.assertEqual(c.br.stats["rejected_stale"], 49)
        self.assertEqual(len(moves(c.a)), 20)   # flood emitted no Move
        # Fresh legit stream: bridge forwards, governor graded-stop
        # sequence (Damp) wins — cmd_vel alone never re-Moves the dog.
        acc = sum(c.play(Twist(0.4, 0, 0, stamp=2.65 + i * 0.05),
                         2.65 + i * 0.05) for i in range(200))
        self.assertGreater(acc, 150)
        self.assertEqual(len(moves(c.a)), 20)
        self.assertIn("Damp", c.a.names())
        self.assertEqual(c.b.governor.state, "IDLE")

    def test_diagonal_over_cap_corpus(self):
        c = Corpus()
        cases = [(9.0, 9.0, 9.0), (-9.0, 3.0, -9.0),
                 (0.0, -9.0, 0.1), (3.0, -4.0, 0.0)]
        for i, (vx, vy, vyaw) in enumerate(cases):
            t = 10.0 + i * 0.05
            self.assertTrue(c.play(Twist(vx, vy, vyaw, stamp=t), t))
            name, (mvx, mvy, mvyaw) = c.a.commands[-1]
            self.assertEqual(name, "Move")
            self.assertAlmostEqual(math.hypot(mvx, mvy), MAX_SPEED,
                                   delta=1e-9)
            if vx and vy:      # direction preserved under clamp
                self.assertAlmostEqual(mvx / mvy, vx / vy, delta=1e-9)
        self.assertEqual(c.br.stats["clamped"], 4)
        yaws = [m[1][2] for m in moves(c.a)]
        self.assertEqual(yaws, [MAX_TURN, -MAX_TURN, 0.1, 0.0])

    def test_nan_inf_corpus_mid_stream(self):
        c = Corpus()
        for i in range(10):
            c.play(Twist(0.4, 0, 0, stamp=10 + i * 0.05), 10 + i * 0.05)
        bad = [Twist(float("nan"), 0, 0, stamp=10.5),
               Twist(0.4, float("inf"), 0, stamp=10.55),
               Twist(0.4, 0, float("-inf"), stamp=10.6),
               Twist(0.4, 0, 0, stamp=float("nan")),
               Twist(0.4, 0, 0, stamp=float("inf"))]
        for i, tw in enumerate(bad):
            self.assertFalse(c.play(tw, 10.5 + i * 0.05))
        self.assertFalse(
            c.br.on_cmd_vel(Twist(0.4, 0, 0, stamp=10.75), now=float("inf")))
        self.assertEqual(len(moves(c.a)), 10)
        self.assertEqual(c.br.stats["rejected_invalid"], 4)
        self.assertEqual(c.br.stats["rejected_stale"], 2)
        # Every finite stamp shown above is burned for replay.
        for stamp in (10.5, 10.55, 10.6, 10.75):
            self.assertFalse(c.play(Twist(0.4, 0, 0, stamp=stamp), 11.0))
        self.assertEqual(len(moves(c.a)), 10)

    def test_duplicate_out_of_order_heartbeat_fake(self):
        f = FakeBody()
        br = Nav2Bridge(f, token="t")
        seq = [(Twist(0.4, 0, 0, stamp=1.0), 1.0, True),
               (Twist(0.4, 0, 0, stamp=1.0), 1.05, False),   # duplicate
               (Twist(-0.4, 0, 0, stamp=0.95), 1.1, False),  # out of order
               (Twist(0.4, 0, 0, stamp=1.05), 1.15, True),
               (Twist(0, 0, 0, stamp=1.05), 1.2, True),      # zero wins
               (Twist(0.4, 0, 0, stamp=1.05), 1.25, False)]  # burned stamp
        for tw, t, expected in seq:
            self.assertEqual(br.on_cmd_vel(tw, t), expected, t)
        self.assertEqual(f.hb, 2)               # only accepted moves
        self.assertEqual(f.subs, ["move", "move", "hold"])
        self.assertEqual(br.stats["rejected_replay"], 3)

    def test_replayed_old_zero_still_stops_fail_safe(self):
        c = Corpus()
        for i in range(20):
            c.play(Twist(0.4, 0, 0, stamp=10 + i * 0.05), 10 + i * 0.05)
        self.assertEqual(c.b.governor.state, "MOVING")
        # Zero stamped 0.4 s ago (inside stale window): anyone-can-stop
        # direction, accepted as hold even though older than last move.
        self.assertTrue(c.play(Twist(0, 0, 0, stamp=10.6), 11.0))
        self.assertEqual(c.a.names()[-1], "StopMove")
        self.assertNotEqual(c.b.governor.state, "MOVING")

    def test_zero_move_alternation_flood(self):
        c = Corpus()
        acc = 0
        for i in range(50):
            t = 10 + i * 0.005
            tw = Twist(0.4, 0, 0, stamp=t) if i % 2 == 0 \
                else Twist(0, 0, 0, stamp=t)
            acc += c.play(tw, t)
        self.assertEqual(acc, 34)
        self.assertEqual(len(moves(c.a)), 5)
        self.assertEqual(c.br.stats["zero_stops"], 9)
        self.assertEqual(c.a.names()[-1], "StopMove")

    def test_burst_same_instant_in_window_stamps(self):
        c = Corpus()
        res = [c.play(Twist(0.4, 0, 0, stamp=10.0 + i * 0.0004), 10.0)
               for i in range(100)]
        self.assertEqual(sum(res), 1)
        self.assertEqual(c.br.stats["rejected_rate"], 99)
        self.assertEqual(len(c.br._seen_stamps), 100)
        # Watermark lead is bounded by the future tolerance: legit
        # stream resumes 50 ms later.
        self.assertTrue(c.play(Twist(0.4, 0, 0, stamp=10.05), 10.05))

    def test_two_publishers_both_out_of_window_never_learns(self):
        c = Corpus()
        acc = 0
        for i in range(80):
            t = 10 + i * 0.05
            acc += c.play(Twist(0.4, 0, 0,
                                stamp=t + (-1.0 if i % 2 else -1.4)), t)
        self.assertEqual(acc, 0)
        self.assertEqual(c.br.stats["clock_rebases"], 0)
        self.assertEqual(moves(c.a), [])

    def test_healthy_plus_unseen_delayed_duplicate_never_learns(self):
        c = Corpus()
        healthy = delayed = 0
        for i in range(40):
            t = 10 + i * 0.05
            healthy += c.play(Twist(0.4, 0, 0, stamp=t), t)
            delayed += c.play(Twist(0.4, 0, 0, stamp=t - 0.8 + 0.001), t)
        self.assertEqual(delayed, 0)
        self.assertGreater(healthy, 30)
        self.assertEqual(c.br.stats["clock_rebases"], 0)
        self.assertEqual(c.br.clock_offset_s, 0.0)

    def test_uncertainty_widening_capped(self):
        c = Corpus()
        for i in range(30):                # offset -1, age 1.0 ± 0.06
            t = 10 + i * 0.05
            c.play(Twist(0.4, 0, 0, stamp=t - (1.06 if i % 2 else 0.94)), t)
        self.assertEqual(c.br.stats["clock_rebases"], 1)
        self.assertAlmostEqual(c.br.clock_offset_s, -0.98, delta=0.03)
        self.assertAlmostEqual(c.br.clock_uncertainty_s, 0.05, delta=1e-9)
        off = c.br.clock_offset_s
        # Corrected age stale+0.04 inside widened window; +0.06 outside.
        self.assertTrue(c.play(Twist(0.4, 0, 0, stamp=12.0 - 0.54 + off),
                               12.0))
        self.assertFalse(c.play(Twist(0.4, 0, 0, stamp=12.05 - 0.56 + off),
                                12.05))
        # Future side widened by the same cap: age -0.09 accepted.
        self.assertTrue(c.play(Twist(0.4, 0, 0, stamp=12.1 + 0.09 + off),
                               12.1))

    def test_seen_eviction_flood_bounded_and_watermark_backstop(self):
        # Cycle 5 closing: presentation budget (256 new stamps per
        # host second) means a same-instant junk flood cannot evict
        # a future-dated stamp; replayed once fresh it still drops.
        # Residual: spreading 8192 presentations over >=32 s of host
        # time can still evict (far-future stamp replay).
        c = Corpus()
        self.assertFalse(c.play(Twist(0.4, 0, 0, stamp=13.0), 10.0))
        for i in range(9000):
            c.br.on_cmd_vel(Twist(0.4, 0, 0, stamp=1000.0 + i), 10.0)
        self.assertLessEqual(len(c.br._seen_stamps), 256)
        self.assertEqual(len(c.br.alerts), ALERT_CAP)
        self.assertIn(13.0, c.br._seen_stamps)
        self.assertFalse(c.play(Twist(0.4, 0, 0, stamp=13.0), 13.0))
        self.assertEqual(moves(c.a), [])
        # Backstop: an OLD accepted stamp still fails the
        # watermark, eviction or not.
        c = Corpus()
        self.assertTrue(c.play(Twist(0.4, 0, 0, stamp=10.0), 10.0))
        for i in range(9000):
            c.br.on_cmd_vel(Twist(0.4, 0, 0, stamp=1000.0 + i), 10.0)
        self.assertFalse(c.play(Twist(0.4, 0, 0, stamp=10.0), 10.05))
        self.assertEqual(len(moves(c.a)), 1)


class TestBlockedLatchSemantics(unittest.TestCase):
    def test_latch_heartbeat_submit_and_learner_while_blocked(self):
        f = FakeBody()
        br = Nav2Bridge(f, token="t")
        self.assertTrue(br.on_cmd_vel(Twist(0.4, 0, 0, stamp=0.0), 0.0))
        f.gov = "ESTOP"
        self.assertFalse(br.on_cmd_vel(Twist(0.4, 0, 0, stamp=0.05), 0.05))
        self.assertTrue(br.blocked)
        hb, subs = f.hb, list(f.subs)
        self.assertFalse(br.on_cmd_vel(Twist(0.4, 0, 0, stamp=0.1), 0.1))
        self.assertEqual((f.hb, f.subs), (hb, subs))   # nothing forwarded
        self.assertEqual(br.stats["rejected_blocked"], 1)
        # Zero still submits a hold and does not clear the latch.
        br.on_cmd_vel(Twist(0, 0, 0, stamp=0.15), 0.15)
        self.assertTrue(br.blocked)
        self.assertEqual(f.subs[-1], "hold")
        self.assertEqual(f.hb, hb)
        # Offset learner may rebase while blocked; it cannot unblock
        # or heartbeat, and human reset discards the learned offset.
        res = [br.on_cmd_vel(Twist(0.4, 0, 0, stamp=0.2 + i * 0.05 - 1.0),
                             0.2 + i * 0.05) for i in range(30)]
        self.assertFalse(any(res))
        self.assertEqual(br.stats["clock_rebases"], 1)
        self.assertTrue(br.blocked)
        self.assertEqual(f.hb, hb)
        br.reset(2.0)
        self.assertEqual(br.clock_offset_s, 0.0)
        self.assertFalse(br.blocked)
        # Reset alone re-latches while governor still hard.
        self.assertFalse(br.on_cmd_vel(Twist(0.4, 0, 0, stamp=2.0), 2.0))
        self.assertTrue(br.blocked)
        f.gov = "IDLE"
        br.reset(2.05)
        self.assertTrue(br.on_cmd_vel(Twist(0.4, 0, 0, stamp=2.05), 2.05))

    def test_estop_mid_stream_real_governor(self):
        c = Corpus()
        for i in range(20):
            c.play(Twist(0.4, 0, 0, stamp=10 + i * 0.05), 10 + i * 0.05)
        c.b.estop(11.0)
        res = [c.play(Twist(0.4, 0, 0, stamp=11.05 + i * 0.05),
                      11.05 + i * 0.05) for i in range(20)]
        # Lane C: BodyD's server-side e-stop latch rejects the
        # first sample at submit (return False, not forwarded);
        # previously it was forwarded and governor ESTOP won.
        # Either way: no Move, bridge latches, remaining 19 are
        # refused at the bridge.
        self.assertEqual(res, [False] * 20)
        self.assertTrue(c.br.blocked)
        self.assertEqual(c.br.stats["rejected_blocked"], 19)
        self.assertEqual(len(moves(c.a)), 20)
        c.play(Twist(0, 0, 0, stamp=12.1), 12.1)
        self.assertTrue(c.br.blocked)      # zero does not clear latch
        self.assertEqual(len(moves(c.a)), 20)

    def test_soft_disagreement_does_not_latch(self):
        c = Corpus()
        self.assertTrue(c.play(Twist(0.4, 0, 0, stamp=10.0), 10.0))
        c.b.update_pose(Pose(1, 1), 11.0)  # voxels go stale
        # Forwarded to governor (True), governor soft-stops: StopMove.
        self.assertTrue(c.br.on_cmd_vel(Twist(0.4, 0, 0, stamp=11.0), 11.0))
        self.assertEqual(c.a.names()[-1], "StopMove")
        self.assertFalse(c.br.blocked)
        self.assertIsNotNone(c.br.last_disagreement)
        self.assertTrue(c.play(Twist(0.4, 0, 0, stamp=11.1), 11.1))
        self.assertEqual(c.a.names()[-1], "Move")


if __name__ == "__main__":
    unittest.main()

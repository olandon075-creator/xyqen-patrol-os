"""Deep Cycle 4 Lane D: Nav2/bodyd clock offset + DDS jitter.

Attacks: constant sender offset -2..+2 s, jitter bursts / out-of-order
arrival, NTP step (sender and host) mid-motion, replay after a clock
step (incl. paused-stream replay and exact-grid crossing), delayed
duplicate stream interleaved with a healthy one, beyond-bound offset.
Invariant: stale/future handling fails closed (hold/stop, no Move)
while observing, recovery is bounded (no forever-deadlock), and the
watermark/seen-set are never poisoned into accepting old commands.
Mock/sim only; rclpy absent => SIM-ONLY. Caps 0.6/0.8 untouched.
"""
import math
import random
import unittest

from patrol_os import BodyD, MockAdapter, Pose
from patrol_os.governor import MAX_SPEED, MAX_TURN
from patrol_os.nav2_bridge import (
    SEEN_STAMP_CAP, Nav2Bridge, Twist, estimate_clock_offset,
    ros2_available)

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


def stream(b, br, offset, t0=10.0, n=40, dt=0.05, vx=0.4):
    """Clean stamped stream at constant sender offset; returns results."""
    return [cmd(b, br, Twist(vx, 0, 0, stamp=t0 + i * dt + offset),
                t0 + i * dt) for i in range(n)]


class TestOffsetLearning(unittest.TestCase):
    def test_constant_offset_minus2_to_plus2_recovers_bounded(self):
        for offset in (-2.0, -1.0, -0.51, 0.06, 0.5, 1.0, 2.0):
            a, b, br = make()
            res = stream(b, br, offset)
            first = res.index(True)
            # Stopped observation: >=0.75 s span at 20 Hz => idx >= 15,
            # and no Move before the rebase sample.
            self.assertGreaterEqual(first, 15, offset)
            self.assertLessEqual(first, 17, offset)
            self.assertEqual(br.stats["clock_rebases"], 1, offset)
            self.assertAlmostEqual(br.clock_offset_s, offset + 0.02,
                                   delta=0.03, msg=str(offset))
            self.assertTrue(moves(a), offset)
            self.assertEqual(b.governor.state, "MOVING", offset)
            self.assertNotIn("Damp", a.names(), offset)
            for _, (vx, vy, vyaw) in moves(a):
                self.assertLessEqual(math.hypot(vx, vy), MAX_SPEED + 1e-9)
                self.assertLessEqual(abs(vyaw), MAX_TURN)

    def test_offset_within_window_no_learning_no_stop(self):
        for offset in (-0.4, 0.0, 0.04):
            a, b, br = make()
            res = stream(b, br, offset, n=10)
            self.assertTrue(all(res), offset)
            self.assertEqual(br.stats["clock_rebases"], 0, offset)

    def test_beyond_bound_offset_stays_stopped(self):
        for offset in (-3.0, 3.0, -100.0):
            a, b, br = make()
            res = stream(b, br, offset, n=60)
            self.assertFalse(any(res), offset)
            self.assertEqual(moves(a), [], offset)
            self.assertEqual(br.stats["clock_rebases"], 0, offset)
            # Never moved; hold from IDLE emits nothing (already stopped).
            self.assertEqual(b.governor.state, "IDLE", offset)

    def test_learn_disabled_restores_reject_forever(self):
        a, b, br = make(learn_clock_offset=False)
        res = stream(b, br, -1.0, n=60)
        self.assertFalse(any(res))
        self.assertEqual(moves(a), [])

    def test_declared_offset_accepts_immediately(self):
        a, b, br = make(clock_offset_s=-1.0)
        res = stream(b, br, -1.0, n=5)
        self.assertTrue(all(res))
        self.assertEqual(br.stats["clock_rebases"], 0)

    def test_bad_clock_config_rejected(self):
        a, b, _ = make()
        tok = b.governor.motion_token
        for kw in ({"learn_clock_offset": "yes"},
                    {"clock_offset_s": float("nan")},
                    {"clock_offset_s": 3.0},
                    {"max_clock_offset_s": 0},
                    {"max_clock_offset_s": float("inf")},
                    {"max_clock_offset_s": 1000}):
            with self.assertRaises(ValueError, msg=str(kw)):
                Nav2Bridge(b, token=tok, **kw)

    def test_estimator_pure(self):
        samples = [(9.0 + i * 0.05, 10.0 + i * 0.05) for i in range(16)]
        offset, unc, median_age, mad = estimate_clock_offset(samples)
        self.assertAlmostEqual(offset, -0.98)   # -1 offset + 0.02 transit
        self.assertAlmostEqual(median_age, 1.0)
        self.assertAlmostEqual(mad, 0.0)
        self.assertEqual(unc, 0.0)

    def test_inconsistent_stream_never_learns(self):
        # Alternating offsets (two publishers / bimodal delay): age
        # range gate restarts the candidate forever; dog stays stopped.
        a, b, br = make()
        res = []
        for i in range(80):
            t = 10.0 + i * 0.05
            off = -1.0 if i % 2 else -1.4
            res.append(cmd(b, br, Twist(0.4, 0, 0, stamp=t + off), t))
        self.assertFalse(any(res))
        self.assertEqual(moves(a), [])
        self.assertEqual(br.stats["clock_rebases"], 0)

    def test_delayed_duplicate_interleaved_with_healthy_never_learns(self):
        a, b, br = make()
        healthy = delayed_accepted = 0
        for i in range(40):
            t = 10.0 + i * 0.05
            if cmd(b, br, Twist(0.4, 0, 0, stamp=t), t):
                healthy += 1
            # Duplicate of the command from 1 s ago, arriving after the
            # healthy sample at the same instant.
            if cmd(b, br, Twist(0.4, 0, 0, stamp=t - 1.0), t):
                delayed_accepted += 1
        self.assertEqual(delayed_accepted, 0)
        self.assertGreater(healthy, 30)
        self.assertEqual(br.stats["clock_rebases"], 0)
        self.assertEqual(br.clock_offset_s, 0.0)


class TestNtpSteps(unittest.TestCase):
    def _moving(self):
        a, b, br = make()
        for i in range(20):
            self.assertTrue(cmd(b, br, Twist(0.4, 0, 0, stamp=i * 0.05),
                                i * 0.05))
        return a, b, br

    def test_sender_step_back_mid_motion_stops_then_recovers(self):
        a, b, br = self._moving()
        n_moves = len(moves(a))
        res = [cmd(b, br, Twist(0.4, 0, 0, stamp=1.0 + i * 0.05 - 1.013),
                   1.0 + i * 0.05) for i in range(40)]
        first = res.index(True)
        self.assertGreaterEqual(first, 15)          # stopped observing
        # No new Move was emitted during observation: moves only resume
        # at/after the rebase sample (governor emission may lag a tick).
        self.assertEqual(br.stats["clock_rebases"], 1)
        self.assertAlmostEqual(br.clock_offset_s, -0.993, delta=0.03)
        self.assertGreater(len(moves(a)), n_moves)
        self.assertNotIn("Damp", a.names())         # hold, not graded sit
        self.assertEqual(b.governor.state, "MOVING")

    def test_sender_step_forward_mid_motion_stops_then_recovers(self):
        a, b, br = self._moving()
        res = [cmd(b, br, Twist(0.4, 0, 0, stamp=1.0 + i * 0.05 + 1.013),
                   1.0 + i * 0.05) for i in range(40)]
        self.assertGreaterEqual(res.index(True), 15)
        self.assertAlmostEqual(br.clock_offset_s, 1.033, delta=0.03)
        self.assertEqual(b.governor.state, "MOVING")
        self.assertNotIn("Damp", a.names())

    def test_replay_after_step_back_paused_stream_rejected(self):
        # The hole a naive watermark rebase opens: learn the new epoch,
        # stream pauses, then a pre-step stamp is replayed at the
        # moment its corrected age looks fresh. Seen-set must drop it.
        a, b, br = self._moving()   # stamps 0.00..0.95 accepted
        pre_step_stamp = 0.90
        for i in range(20):          # step -1.013, learn, resume
            cmd(b, br, Twist(0.4, 0, 0, stamp=1.0 + i * 0.05 - 1.013),
                1.0 + i * 0.05)
        self.assertEqual(br.stats["clock_rebases"], 1)
        n_moves = len(moves(a))
        # Pause, then replay pre-step stamp repeatedly as corrected
        # age sweeps through the fresh window.
        accepted = 0
        for k in range(30):
            t = 2.0 + k * 0.05
            if cmd(b, br, Twist(0.4, 0, 0, stamp=pre_step_stamp), t):
                accepted += 1
        self.assertEqual(accepted, 0)
        self.assertEqual(len(moves(a)), n_moves)

    def test_replay_of_candidate_stamps_after_rebase_rejected(self):
        a, b, br = make()
        stream(b, br, -1.0, n=20)   # learns at idx 15, moves after
        n_moves = len(moves(a))
        # Replay an observation-window stamp (never forwarded) and an
        # accepted stamp; both must drop.
        for stamp in (10.2 - 1.0, 10.9 - 1.0):
            self.assertFalse(cmd(b, br, Twist(0.4, 0, 0, stamp=stamp),
                                 11.0))
        self.assertEqual(len(moves(a)), n_moves)

    def test_exact_grid_step_back_bounded_extra_stop_then_resume(self):
        # Step of exactly -1.0 on a 0.05 stamp grid: new-epoch stamps
        # exactly equal old-epoch stamps, so seen-set drops them until
        # they cross the old watermark. Bounded stop, never motion on
        # a replayed value, then resume without human help.
        a, b, br = make()
        for i in range(40):          # stamps 0..1.95
            cmd(b, br, Twist(0.4, 0, 0, stamp=i * 0.05), i * 0.05)
        res = [cmd(b, br, Twist(0.4, 0, 0, stamp=2.0 + i * 0.05 - 1.0),
                   2.0 + i * 0.05) for i in range(80)]
        self.assertEqual(br.stats["clock_rebases"], 1)
        first = res.index(True)
        # Learn at 15, crossing drops until stamp > 1.95 (i > 35).
        self.assertGreater(first, 15)
        self.assertLess(first, 45)
        self.assertEqual(b.governor.state, "MOVING")

    def test_host_step_back_bounded_recovers(self):
        a, b, br = make()
        for i in range(20):
            cmd(b, br, Twist(0.4, 0, 0, stamp=10.0 + i * 0.05),
                10.0 + i * 0.05)
        # Bodyd clock steps -1 s; sender stamps continue in sender time.
        res = []
        for i in range(80):
            ts = 11.0 + i * 0.05
            res.append(cmd(b, br, Twist(0.4, 0, 0, stamp=ts), ts - 1.0))
        self.assertIn(True, res)
        self.assertLess(res.index(True), 60)   # bounded, no human reset
        self.assertGreaterEqual(br.stats["host_clock_rebases"], 1)
        self.assertEqual(b.governor.state, "MOVING")

    def test_host_step_back_beyond_bound_latches_until_reset(self):
        a, b, br = make()
        for i in range(20):
            cmd(b, br, Twist(0.4, 0, 0, stamp=10.0 + i * 0.05),
                10.0 + i * 0.05)
        res = [cmd(b, br, Twist(0.4, 0, 0, stamp=11.0 + i * 0.05),
                   6.0 + i * 0.05) for i in range(40)]  # host -5 s
        self.assertFalse(any(res))
        self.assertEqual(br.stats["host_clock_rebases"], 0)
        self.assertIn("StopMove", a.names())   # hold submitted, stopped
        br.reset(8.0)                          # human recovery path
        self.assertTrue(cmd(b, br, Twist(0.4, 0, 0, stamp=8.0), 8.0))

    def test_zero_stream_teaches_offset_and_stops(self):
        a, b, br = make()
        for i in range(20):
            cmd(b, br, Twist(0.4, 0, 0, stamp=i * 0.05), i * 0.05)
        # Sender steps -1 and Nav2 cancels (zero) in the new epoch.
        for i in range(20):
            t = 1.0 + i * 0.05
            cmd(b, br, Twist(0, 0, 0, stamp=t - 1.013), t)
        self.assertEqual(a.names()[-1], "StopMove")
        self.assertEqual(br.stats["clock_rebases"], 1)
        # Reviewer 5c: nonzero below the cancel floor after a
        # zero-taught rebase is indistinguishable from a delayed
        # pre-cancel stream, so it stays dropped until sender
        # stamps cross the floor (bounded, safety>availability).
        self.assertFalse(cmd(b, br, Twist(0.4, 0, 0, stamp=2.0 - 1.013),
                             2.0))
        self.assertTrue(cmd(b, br, Twist(0.4, 0, 0, stamp=6.0 - 1.013),
                            6.0))

    def test_unstamped_zero_with_learned_offset_resumes_promptly(self):
        a, b, br = make()
        stream(b, br, -1.0, n=25)    # learned offset -0.98, moving
        self.assertTrue(cmd(b, br, Twist(0, 0, 0), 11.25))
        self.assertEqual(a.names()[-1], "StopMove")
        # Pre-cancel replay still dropped...
        self.assertFalse(cmd(b, br, Twist(0.4, 0, 0, stamp=11.2 - 1.0),
                             11.3))
        # ...but legit sender-behind stamps resume within ~transit,
        # not after waiting out the whole 1 s offset (old poisoning).
        self.assertTrue(cmd(b, br, Twist(0.4, 0, 0, stamp=11.35 - 1.0),
                            11.35))


class TestSeenSetAndWatermark(unittest.TestCase):
    def test_seen_set_bounded(self):
        a, b, br = make()
        for i in range(SEEN_STAMP_CAP + 500):
            br._remember_stamp(float(i))
        self.assertLessEqual(len(br._seen_stamps), SEEN_STAMP_CAP)
        self.assertNotIn(0.0, br._seen_stamps)       # oldest evicted
        self.assertIn(float(SEEN_STAMP_CAP + 499), br._seen_stamps)

    def test_reset_clears_learned_offset_and_relearns(self):
        a, b, br = make()
        stream(b, br, -1.0, n=25)
        self.assertAlmostEqual(br.clock_offset_s, -0.98, delta=0.03)
        br.reset(11.25)
        self.assertEqual(br.clock_offset_s, 0.0)
        res = stream(b, br, -1.0, t0=20.0, n=25)
        self.assertGreaterEqual(res.index(True), 15)  # re-observes
        self.assertEqual(br.stats["clock_rebases"], 2)

# --- Seeded jitter / transit sim (also generates the report table) ---

def simulate(offset=0.0, sigma=0.01, transit=0.02, duration=6.0,
             seed=4, step_at=None, step=0.0, burst=None, dt=0.05):
    """20 Hz cmd_vel, sender clock = host + offset (+step after step_at),
    per-sample transit delay = transit + gauss(0, sigma) clipped >=1 ms
    (burst=(t_start, t_end, extra_delay) adds constant delay to samples
    generated in that window). Arrivals sorted => out-of-order possible.
    Returns metrics dict; true_age is generation->arrival delay."""
    rng = random.Random(seed)
    a, b, br = make()
    samples = []
    n = int(duration / dt)
    for i in range(n):
        g = i * dt
        off = offset + (step if step_at is not None and g >= step_at
                        else 0.0)
        delay = max(0.001, transit + rng.gauss(0.0, sigma))
        if burst and burst[0] <= g < burst[1]:
            delay += burst[2]
        samples.append((g + delay, g, g + off))
    samples.sort()
    accepted = 0
    first_accept_t = None
    max_true_age = 0.0
    accepted_stale_true = 0     # true_age > 0.5 s (stale_s) accepted
    for arrival, g, stamp in samples:
        if cmd(b, br, Twist(0.4, 0, 0, stamp=stamp), arrival):
            accepted += 1
            if first_accept_t is None:
                first_accept_t = arrival
            max_true_age = max(max_true_age, arrival - g)
            if arrival - g > 0.5:
                accepted_stale_true += 1
    return {
        "sent": n, "accepted": accepted,
        "first_accept_t": first_accept_t,
        "max_true_age_accepted": round(max_true_age, 3),
        "accepted_true_stale": accepted_stale_true,
        "moves": len(moves(a)),
        "rebases": br.stats["clock_rebases"],
        "offset_est": round(br.clock_offset_s, 3),
        "rejected_stale": br.stats["rejected_stale"],
        "rejected_replay": br.stats["rejected_replay"],
        "final_state": b.governor.state,
        "damped": "Damp" in a.names(),
    }


class TestSeededJitterSim(unittest.TestCase):
    def test_offset_sweep_jitter(self):
        for offset in (-2.0, -1.0, -0.6, 0.0, 0.6, 1.0, 2.0):
            m = simulate(offset=offset)
            self.assertEqual(m["rebases"], 0 if offset == 0.0 else 1,
                             (offset, m))
            self.assertGreater(m["accepted"], 80, (offset, m))
            # No accepted command was truly stale: jitter sigma 10 ms
            # around 20 ms transit, corrected-age window does its job.
            self.assertEqual(m["accepted_true_stale"], 0, (offset, m))
            self.assertLess(m["max_true_age_accepted"], 0.15, (offset, m))
            self.assertFalse(m["damped"], (offset, m))
            if offset != 0.0:
                self.assertGreaterEqual(m["first_accept_t"], 0.75,
                                        (offset, m))

    def test_heavy_jitter_sigma50ms(self):
        m = simulate(offset=-1.0, sigma=0.05, duration=10.0)
        # Age-range gate may restart observation; recovery still bounded
        # and nothing truly stale is accepted.
        self.assertGreater(m["accepted"], 50, m)
        self.assertEqual(m["accepted_true_stale"], 0, m)
        self.assertFalse(m["damped"], m)

    def test_jitter_burst_short_no_rebase_recovers(self):
        # 0.8 s extra delay for 0.4 s of generations: arrivals bunch,
        # ages inconsistent => no rebase; healthy stream resumes.
        m = simulate(offset=0.0, burst=(2.0, 2.4, 0.8), duration=6.0)
        self.assertEqual(m["rebases"], 0, m)
        self.assertEqual(m["accepted_true_stale"], 0, m)
        self.assertEqual(m["final_state"], "MOVING", m)

    def test_sustained_constant_delay_learned_residual_pinned(self):
        # DOCUMENTED RESIDUAL: a sustained constant extra delay is
        # indistinguishable from a clock offset. After stopped
        # observation it is learned and truly-old commands are
        # accepted as fresh. Pinned so the limitation is explicit.
        m = simulate(offset=0.0, burst=(2.0, 6.0, 0.8), duration=8.0)
        self.assertGreaterEqual(m["rebases"], 1, m)
        self.assertGreater(m["accepted_true_stale"], 0, m)

    def test_sender_steps_in_sim(self):
        for step in (-1.0, 1.0):
            m = simulate(offset=0.0, step_at=3.0, step=step, duration=7.0)
            self.assertEqual(m["rebases"], 1, (step, m))
            self.assertEqual(m["accepted_true_stale"], 0, (step, m))
            self.assertEqual(m["final_state"], "MOVING", (step, m))
            self.assertFalse(m["damped"], (step, m))

    def test_beyond_bound_in_sim(self):
        m = simulate(offset=-3.0, duration=4.0)
        self.assertEqual(m["accepted"], 0, m)
        self.assertEqual(m["moves"], 0, m)
        self.assertEqual(m["rebases"], 0, m)


if __name__ == "__main__":
    unittest.main()

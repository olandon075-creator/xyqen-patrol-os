"""Deep Cycle 4 Lane A: time-based clear-confirmation.

SIM-ONLY. The Cycle 3 sweep's worst mode was coherent-partial
dropout confirming a false clear after 3 frames (0.3 s at 10 Hz).
Cycle 3 closing added density-consistency, which covers a vanish
that thins the scene; it does NOT cover a vanish whose points are
<10% of the scene or are replaced. These tests pin the Cycle 4
fix: with injected time, clear must persist clear_confirm_s
(default 3.0 s) AND clear_confirm_frames, at any rate 3-10 Hz,
under clock abuse, flicker, and frozen clocks -- with bounded
decay (no forever-deadlock), ghost never auto-expiring, and creep
caps preserved. Caps 0.6/0.8 untouched; no motion claim.
"""
import math
import unittest

from patrol_os.obstacle import ObstacleGate, synthetic_wall

SPEED = 0.6


def bg(jitter=0.0, n=200):
    """Dense lateral background, never in the front corridor."""
    return [(-2.0 + (i % 25) * 0.2 + jitter,
             1.5 if i % 2 else -1.5, 0.3) for i in range(n)]


def scene(wall_d=None, jitter=0.0, n_bg=200):
    pts = bg(jitter, n_bg)
    if wall_d is not None:
        pts = pts + synthetic_wall(wall_d)  # 13 pts: ~6% of scene
    return pts


def primed(wall_d=0.5, frames=10, **kw):
    """Dense baseline + near wall that is a small scene fraction,
    so its vanish is density-consistent (the Cycle 4 hole)."""
    g = ObstacleGate(**kw)
    for f in range(frames):
        g.evaluate(scene(wall_d, jitter=f * 0.001), SPEED,
                   now_s=-10.0 + f * 0.2)
    return g


def absent_run(g, hz, t_end, t0=0.0):
    """Absent frames from t0 at hz; returns [(t, action, scale)]."""
    out, k = [], 0
    while t0 + k / hz <= t_end + 1e-9:
        t = t0 + k / hz
        a, s, _ = g.evaluate(scene(jitter=0.1 + k * 0.001), SPEED,
                             now_s=t)
        out.append((t, a, s))
        k += 1
    return out


class TestDurationAcrossRates(unittest.TestCase):
    def test_no_clear_before_duration_any_rate(self):
        for hz in (3, 5, 7, 10):
            g = primed()
            run = absent_run(g, hz, 3.5)
            for t, a, s in run:
                if t < 3.0 - 1e-9:
                    self.assertNotEqual(a, "clear", (hz, t))
                    self.assertLessEqual(s, 0.1 + 1e-9, (hz, t))
            first_clear = next(t for t, a, _ in run if a == "clear")
            # First frame at/after 2.0 s (frame phase adds <1 period).
            self.assertGreaterEqual(first_clear, 3.0 - 1e-9)
            self.assertLess(first_clear, 3.0 + 1.0 / hz + 1e-9)

    def test_resume_delay_availability_cost(self):
        # Added delay vs legacy frame-only (clear_confirm_s=0):
        # measured, asserted -- this is the availability price.
        expected = {3: (2 / 3, 3.0), 5: (0.4, 3.0),
                    7: (2 / 7, 3.0), 10: (0.2, 3.0)}
        for hz, (legacy_t, timed_t) in expected.items():
            g0 = primed(clear_confirm_s=0.0)
            run0 = absent_run(g0, hz, 3.5)
            self.assertAlmostEqual(
                next(t for t, a, _ in run0 if a == "clear"),
                legacy_t, places=6)
            g = primed()
            run = absent_run(g, hz, 3.5)
            self.assertAlmostEqual(
                next(t for t, a, _ in run if a == "clear"),
                timed_t, places=6)

    def test_dropout_shorter_than_duration_never_clears(self):
        for dur in (0.3, 0.9, 1.9, 2.9):
            g = primed()
            run = absent_run(g, 10, dur)
            self.assertNotIn("clear", [a for _, a, _ in run], dur)
            # Wall returns: still stopped/slowed, timer reset.
            a, _, _ = g.evaluate(scene(0.5, jitter=0.5), SPEED,
                                 now_s=dur + 0.1)
            self.assertNotEqual(a, "clear")

    def test_dropout_longer_than_duration_still_clears_residual(self):
        # Honest residual: a >3 s density-consistent dropout is
        # indistinguishable from recession and DOES confirm. The
        # fix shrinks the vulnerable dropout window, not removes it.
        g = primed()
        run = absent_run(g, 10, 3.5)
        self.assertIn("clear", [a for t, a, _ in run if t >= 3.0])

    def test_custom_duration(self):
        g = primed(clear_confirm_s=0.5)
        run = absent_run(g, 10, 1.0)
        self.assertAlmostEqual(
            next(t for t, a, _ in run if a == "clear"), 0.5, places=6)


class TestFlickerResets(unittest.TestCase):
    def test_occupied_flicker_resets_timer(self):
        g = primed()
        absent_run(g, 10, 2.9)
        g.evaluate(scene(0.5, jitter=0.5), SPEED, now_s=3.0)
        run = absent_run(g, 10, 6.2, t0=3.1)
        for t, a, _ in run:
            if t < 6.1 - 1e-9:
                self.assertNotEqual(a, "clear", t)
        self.assertIn("clear", [a for t, a, _ in run if t >= 6.1])

    def test_thinner_flicker_resets_timer(self):
        g = primed()
        absent_run(g, 10, 1.5)
        # Coherent but density-thinner (150/213): ineligible.
        a, s, _ = g.evaluate(scene(jitter=0.6, n_bg=150), SPEED,
                             now_s=1.6)
        self.assertNotEqual(a, "clear")
        run = absent_run(g, 10, 4.8, t0=1.7)
        for t, a, _ in run:
            if t < 4.7 - 1e-9:
                self.assertNotEqual(a, "clear", t)

    def test_collapsed_flicker_resets_timer(self):
        g = primed()
        absent_run(g, 10, 1.5)
        a, _, _ = g.evaluate([], SPEED, now_s=1.6)
        self.assertNotEqual(a, "clear")
        run = absent_run(g, 10, 4.8, t0=1.7)
        for t, a, _ in run:
            if t < 4.7 - 1e-9:
                self.assertNotEqual(a, "clear", t)


class TestClockAbuse(unittest.TestCase):
    def test_backwards_clock_voids_credit(self):
        g = primed()
        absent_run(g, 10, 2.9, t0=100.0)
        # Clock jumps back, then forward past start+2: no credit.
        a, _, _ = g.evaluate(scene(jitter=0.7), SPEED, now_s=0.0)
        self.assertNotEqual(a, "clear")
        a, _, _ = g.evaluate(scene(jitter=0.701), SPEED, now_s=103.1)
        self.assertNotEqual(a, "clear")  # gap also voids

    def test_forward_jump_gap_voids_credit(self):
        g = primed()
        absent_run(g, 10, 0.5)
        a, _, _ = g.evaluate(scene(jitter=0.7), SPEED, now_s=100.0)
        self.assertNotEqual(a, "clear")
        # Persistence must re-observe for the full duration.
        run = absent_run(g, 10, 103.2, t0=100.1)
        for t, a, _ in run:
            if t < 103.0 - 1e-9:
                self.assertNotEqual(a, "clear", t)

    def test_burst_same_timestamp_then_jump(self):
        g = primed()
        for k in range(30):
            a, _, _ = g.evaluate(scene(jitter=0.1 + k * 0.001),
                                 SPEED, now_s=5.0)
            self.assertNotEqual(a, "clear")
        a, _, _ = g.evaluate(scene(jitter=0.2), SPEED, now_s=7.5)
        self.assertNotEqual(a, "clear")  # gap voids burst credit

    def test_invalid_clock_never_confirms(self):
        for bad in (float("nan"), float("inf"), "now", True, 10 ** 20):
            g = primed()
            for k in range(10):
                a, _, _ = g.evaluate(scene(jitter=0.1 + k * 0.001),
                                     SPEED, now_s=bad)
                self.assertNotEqual(a, "clear", bad)

    def test_dropping_now_mid_streak_cannot_bypass(self):
        g = primed()
        absent_run(g, 10, 0.5)
        for k in range(10):
            a, _, _ = g.evaluate(scene(jitter=0.3 + k * 0.001), SPEED)
            self.assertNotEqual(a, "clear")
        # Timed frames within the gap bound: duration from streak
        # start still governs (2.4 s no, 3.0 s yes).
        a, _, _ = g.evaluate(scene(jitter=0.4), SPEED, now_s=1.4)
        self.assertNotEqual(a, "clear")
        a, _, _ = g.evaluate(scene(jitter=0.401), SPEED, now_s=2.4)
        self.assertNotEqual(a, "clear")
        a, _, _ = g.evaluate(scene(jitter=0.402), SPEED, now_s=3.0)
        self.assertEqual(a, "clear")

    def test_same_frame_reevaluation_never_confirms(self):
        g = primed()
        frame = scene(jitter=0.1)
        for t in (0.0, 0.5, 1.0, 2.0, 5.0, 100.0):
            a, _, _ = g.evaluate(frame, SPEED, now_s=t)
            self.assertNotEqual(a, "clear", t)
        self.assertEqual(g.diagnostics()["clear_streak"], 1)

    def test_stale_frame_after_streak_cannot_complete(self):
        g = primed()
        absent_run(g, 10, 0.2)          # streak = 3 frames
        frame = scene(jitter=0.9)
        g.evaluate(frame, SPEED, now_s=0.3)
        a, _, _ = g.evaluate(frame, SPEED, now_s=5.0)  # same object
        self.assertNotEqual(a, "clear")


class TestBoundedDecayAndGhost(unittest.TestCase):
    def test_frozen_clock_decays_bounded_never_full_speed(self):
        g = primed(memory_hold_frames=5, memory_creep_frames=5)
        actions = []
        for k in range(30):
            actions.append(g.evaluate(
                scene(jitter=0.1 + k * 0.001), SPEED, now_s=5.0))
        # No clear until after the decay bound; decay frame capped.
        first_clear = next(i for i, (a, _, _) in enumerate(actions)
                           if a == "clear")
        self.assertGreater(first_clear, 10)
        decay = actions[first_clear - 1]
        self.assertEqual(decay[0], "slow")
        self.assertLessEqual(decay[1], 0.15 / SPEED + 1e-9)
        self.assertFalse(g.diagnostics()["vanish_latched"])

    def test_turn_away_latch_decays_bounded(self):
        g = primed(memory_hold_frames=5, memory_creep_frames=5)
        g.evaluate(scene(jitter=0.1), SPEED, now_s=0.0)  # latch
        actions = []
        for k in range(30):
            actions.append(g.evaluate(
                scene(jitter=0.2 + k * 0.001), SPEED,
                velocity=(-SPEED, 0.0, 0.0), now_s=0.1 * (k + 1))[0])
        self.assertIn("clear", actions)  # not creep-capped forever

    def test_ghost_never_auto_expires_with_time(self):
        g = primed(wall_d=0.25)
        for k in range(200):
            a, s, _ = g.evaluate(scene(0.25, jitter=k * 0.001),
                                 SPEED, now_s=k * 0.5)
            self.assertEqual((a, s), ("stop", 0.0))
        self.assertGreater(
            g.diagnostics()["persistent_near_frames"], 100)

    def test_ack_does_not_waive_duration(self):
        # Thinner vanish latches; ack arms; duration still applies.
        g = ObstacleGate()
        for f in range(10):
            g.evaluate(scene(0.5, jitter=f * 0.001, n_bg=34), SPEED,
                       now_s=-10.0 + f * 0.2)
        for k in range(3):
            g.evaluate(scene(jitter=0.1 + k * 0.001, n_bg=34),
                       SPEED, now_s=k * 0.1)
        self.assertTrue(g.diagnostics()["vanish_latched"])
        g.operator_ack()
        run = []
        for k in range(40):
            t = 1.0 + k * 0.1
            run.append((t, g.evaluate(
                scene(jitter=0.2 + k * 0.001, n_bg=34), SPEED,
                now_s=t)[0]))
        for t, a in run:
            if t < 4.0 - 1e-9:
                self.assertNotEqual(a, "clear", t)
        self.assertIn("clear", [a for t, a in run if t >= 4.0])


class TestCapsConfigSnapshot(unittest.TestCase):
    def test_creep_caps_preserved_during_wait(self):
        g = primed(wall_d=0.5)
        a, s, _ = g.evaluate(scene(jitter=0.1), SPEED, now_s=0.0)
        self.assertEqual(a, "slow")
        self.assertAlmostEqual(s, 0.1)       # creep_scale, unchanged
        g2 = primed(wall_d=0.25)
        a, s, _ = g2.evaluate(scene(jitter=0.1), SPEED, now_s=0.0)
        self.assertEqual((a, s), ("stop", 0.0))  # nose-close stops

    def test_config_abuse_fails_closed(self):
        for bad in (-1.0, float("nan"), float("inf"), 31.0, "2", True):
            with self.assertRaises(ValueError):
                ObstacleGate(clear_confirm_s=bad)

    def test_snapshot_restore_preserves_timer(self):
        g = primed()
        absent_run(g, 10, 2.5)
        g2 = ObstacleGate()
        g2.restore(g.snapshot())
        a, _, _ = g2.evaluate(scene(jitter=0.8), SPEED, now_s=2.9)
        self.assertNotEqual(a, "clear")
        a, _, _ = g2.evaluate(scene(jitter=0.801), SPEED, now_s=3.0)
        self.assertEqual(a, "clear")

    def test_legacy_untimed_caller_frame_only_documented(self):
        # Residual, pinned deliberately: a caller that never injects
        # time gets 3-frame confirmation. Governor must pass now_s.
        g = ObstacleGate()
        for f in range(10):
            g.evaluate(scene(0.5, jitter=f * 0.001), SPEED)
        actions = [g.evaluate(scene(jitter=0.1 + k * 0.001),
                              SPEED)[0] for k in range(3)]
        self.assertEqual(actions[-1], "clear")


if __name__ == "__main__":
    unittest.main(verbosity=2)

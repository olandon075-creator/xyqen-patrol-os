"""Deep Cycle 2 Lane A: fresh-but-empty / ghosting voxel mitigation.

Adversarial tests for the stateful ObstacleGate: density collapse,
occupancy memory with decay, clear-confirmation hysteresis, pop-in
margin, ghost persistence. Mock/synthetic only; no motion claim.
Frame counts assume the claimed 5-7 Hz voxel rate (UNVERIFIED, T4).
"""
import math
import unittest

from patrol_os import BodyD, Intent, MockAdapter, Pose
from patrol_os.obstacle import ObstacleGate, synthetic_wall

SPEED = 0.6  # governor cap; gate stop distance here is 0.966 m


def sides(n=34):
    """Coherent background density outside the front corridor."""
    pts = []
    for i in range(n // 2):
        x = -2.0 + 0.25 * i
        pts.append((x, 1.5, 0.3))
        pts.append((x, -1.5, 0.3))
    return pts


def scene(wall_d=None):
    pts = sides()
    if wall_d is not None:
        pts = pts + synthetic_wall(wall_d)
    return pts


def feed(gate, frames, speed=SPEED, velocity=None):
    return [gate.evaluate(list(f), speed, velocity=velocity)
            for f in frames]


def primed(wall_d=0.5, frames=10, **kw):
    """Gate with an established dense baseline and a near wall."""
    g = ObstacleGate(**kw)
    feed(g, [scene(wall_d)] * frames)
    return g


class TestFreshButEmpty(unittest.TestCase):
    def test_empty_after_dense_wall_holds_stop(self):
        g = primed(0.5)
        action, scale, nearest = g.evaluate([], SPEED)
        self.assertEqual(action, "stop")
        self.assertEqual(scale, 0.0)
        self.assertAlmostEqual(nearest, 0.5, places=2)
        self.assertTrue(g.diagnostics()["collapsed"])

    def test_alternating_empty_full_never_clears(self):
        g = primed(0.5)
        for _ in range(20):
            self.assertEqual(g.evaluate([], SPEED)[0], "stop")
            self.assertEqual(g.evaluate(scene(0.5), SPEED)[0], "stop")

    def test_sudden_density_drop_at_speed_without_memory_slows(self):
        # Dense scene, obstacle far: clear. Then fresh-but-empty at
        # cap speed: speed-capped slow, never clear (pop-in risk).
        g = primed(2.5)
        self.assertEqual(g.evaluate(scene(2.5), SPEED)[0], "clear")
        action, scale, _ = g.evaluate([], SPEED)
        self.assertEqual(action, "slow")
        self.assertAlmostEqual(scale, 0.15 / SPEED)  # cap 0.15 m/s
        # Still collapsed next frame: still capped, not clear.
        self.assertEqual(g.evaluate([], SPEED)[0], "slow")

    def test_always_empty_stream_is_clear_not_deadlocked(self):
        # Open space / sim: empty is only suspicious vs a dense past.
        g = ObstacleGate()
        for _ in range(100):
            self.assertEqual(g.evaluate([], SPEED), ("clear", 1.0, None))

    def test_malformed_and_none_frames_fail_closed(self):
        g = primed(0.5)
        self.assertEqual(g.evaluate(None, SPEED)[0], "stop")
        g2 = primed(0.5)
        self.assertEqual(g2.evaluate(5, SPEED)[0], "stop")
        # Even at boot, no frame != empty frame.
        self.assertNotEqual(ObstacleGate().evaluate(None, SPEED)[0],
                            "clear")

    def test_nan_speed_absent_obstacle_stops_with_numeric_nearest(self):
        # Governor formats nearest on stop; it must be numeric.
        action, scale, nearest = ObstacleGate().evaluate(
            [], float("nan"))
        self.assertEqual((action, scale), ("stop", 0.0))
        self.assertIsInstance(nearest, float)

    def test_reverse_away_from_remembered_wall_creeps_not_stops(self):
        g = primed(0.5)
        action, scale, _ = g.evaluate([], SPEED,
                                       velocity=(-SPEED, 0.0, 0.0))
        self.assertEqual(action, "slow")  # collapsed cap, can back off
        self.assertLess(scale, 1.0)


class TestClearConfirmation(unittest.TestCase):
    def test_vanished_wall_thinner_frames_never_clear(self):
        # CHANGED Cycle 3 closing (Lane D): sides-only scene is
        # coherent (34/47 = 72%) but density-thinner than baseline;
        # three such frames used to confirm clear -- that was the
        # false-clear bug. Now: bounded creep latch, ack + 3
        # coherent frames clears.
        g = primed(0.5)
        for _ in range(3):
            action, scale, _ = g.evaluate(scene(), SPEED)
            self.assertEqual(action, "slow")
            self.assertLessEqual(scale, 0.1)
        self.assertTrue(g.diagnostics()["vanish_latched"])
        g.operator_ack()
        for _ in range(2):
            self.assertEqual(g.evaluate(scene(), SPEED)[0], "slow")
        self.assertEqual(g.evaluate(scene(), SPEED)[0], "clear")

    def test_nose_close_vanish_stops_during_confirmation(self):
        # CHANGED Cycle 3 closing: thinner vanish never confirms;
        # nose-close memory stops until ack + confirmation.
        g = primed(0.25)
        for _ in range(3):
            self.assertEqual(g.evaluate(scene(), SPEED)[0], "stop")
        g.operator_ack()
        self.assertEqual(g.evaluate(scene(), SPEED)[0], "stop")
        self.assertEqual(g.evaluate(scene(), SPEED)[0], "stop")
        self.assertEqual(g.evaluate(scene(), SPEED)[0], "clear")

    def test_coherent_recession_needs_confirmation(self):
        # CHANGED Cycle 2 closing (reviewer R2): this test used to
        # pin one-frame clear on same-count near->far replacement.
        # That expectation was the bug -- coherent partial dropout
        # (near points gone, far scene intact) is indistinguishable
        # from one-frame recession. Recession must repeat through
        # clear-confirmation (3 coherent far frames), not teleport.
        g = ObstacleGate()
        self.assertEqual(g.evaluate(synthetic_wall(0.4), SPEED)[0],
                         "stop")
        # CHANGED Cycle 3 closing: frozen identical far frames do
        # not advance confirmation; varied far frames do.
        self.assertNotEqual(g.evaluate(synthetic_wall(5.0), SPEED)[0],
                            "clear")
        self.assertNotEqual(g.evaluate(synthetic_wall(5.0), SPEED)[0],
                            "clear")
        self.assertNotEqual(g.evaluate(synthetic_wall(5.0), SPEED)[0],
                            "clear")
        g.evaluate(synthetic_wall(4.9), SPEED)
        self.assertEqual(g.evaluate(synthetic_wall(4.8), SPEED)[0],
                         "clear")

    def test_degraded_disappearance_never_confirms_clear(self):
        g = primed(0.5)
        degraded = sides(20)  # ~0.42 of baseline: incoherent
        for _ in range(10):
            self.assertEqual(g.evaluate(list(degraded), SPEED)[0],
                             "stop")
        self.assertEqual(g.diagnostics()["clear_streak"], 0)

    def test_same_frame_reevaluation_does_not_confirm(self):
        # Governor ticks at 20 Hz on one delivered frame: re-evaluating
        # the identical list object must not advance confirmation.
        g = primed(0.5)
        frame = scene()
        for _ in range(10):
            self.assertEqual(g.evaluate(frame, SPEED)[0], "slow")
        # CHANGED Cycle 3 closing: sides-only vanish is
        # density-thinner, so no confirmation streak at all;
        # same-object re-evaluation still does not burn decay.
        self.assertEqual(g.diagnostics()["clear_streak"], 0)
        self.assertTrue(g.diagnostics()["vanish_latched"])
        self.assertEqual(g.diagnostics()["vanish_frames"], 1)
        g.operator_ack()
        self.assertEqual(g.evaluate(scene(), SPEED)[0], "slow")
        self.assertEqual(g.evaluate(scene(), SPEED)[0], "slow")
        self.assertEqual(g.evaluate(scene(), SPEED)[0], "clear")

    def test_same_empty_frame_does_not_burn_decay_budget(self):
        g = primed(0.5)
        empty = []
        for _ in range(10):
            g.evaluate(empty, SPEED)
        self.assertEqual(g.diagnostics()["collapse_streak"], 1)


class TestMemoryDecayNoDeadlock(unittest.TestCase):
    def test_collapsed_memory_decays_stop_creep_capped(self):
        g = primed(0.5, memory_hold_frames=5, memory_creep_frames=5)
        actions = [g.evaluate([], SPEED)[0] for _ in range(30)]
        self.assertEqual(actions[:5], ["stop"] * 5)       # hold
        self.assertIn("slow", actions[5:10])              # creep stage
        # After expiry: never stop forever, never full-speed clear
        # on collapsed data -- speed-capped slow until recovery.
        self.assertNotIn("stop", actions[10:])
        self.assertNotIn("clear", actions)
        # Density recovery + coherent absence clears fully.
        results = feed(g, [scene()] * 3)
        self.assertEqual(results[-1][0], "clear")

    def test_default_decay_bound_is_finite(self):
        g = ObstacleGate()
        bound = g.memory_hold_frames + g.memory_creep_frames
        self.assertEqual(bound, 100)  # ~14-20 s at claimed 5-7 Hz

    def test_degraded_memory_expires_by_ttl(self):
        g = primed(0.5, memory_ttl_frames=5)
        degraded = sides(20)
        actions = [g.evaluate(list(degraded), SPEED)[0]
                   for _ in range(12)]
        self.assertEqual(actions[0], "stop")
        self.assertNotIn("stop", actions[6:])  # TTL expiry, no deadlock
        self.assertNotIn("clear", actions)     # degraded still caps


class TestGhostAndPopin(unittest.TestCase):
    def test_ghost_never_auto_clears_but_is_diagnosable(self):
        # Reported obstacle <0.3 m never clearing: indistinguishable
        # from a real wall, so it stops forever until operator reset.
        g = ObstacleGate()
        for _ in range(200):
            self.assertEqual(
                g.evaluate(synthetic_wall(0.25), SPEED)[0], "stop")
        self.assertGreaterEqual(
            g.diagnostics()["persistent_near_frames"], 200)
        g.reset()
        self.assertEqual(g.evaluate([], SPEED)[0], "clear")

    def test_popin_inside_slow_zone_stops_then_relaxes(self):
        g = ObstacleGate()
        feed(g, [scene()] * 10)  # coherent, corridor empty
        # Wall appears at 1.1 m: inside slow zone (1.93), outside
        # stop (0.966), inside pop-in-expanded stop (1.21).
        self.assertEqual(g.evaluate(scene(1.1), SPEED)[0], "stop")
        actions = [g.evaluate(scene(1.1), SPEED)[0] for _ in range(6)]
        self.assertEqual(actions[-1], "slow")  # hold expires

    def test_gradual_approach_is_slow_not_popin_stop(self):
        g = ObstacleGate()
        feed(g, [scene()] * 10)
        actions = [g.evaluate(scene(d), SPEED)[0]
                   for d in (1.9, 1.7, 1.5, 1.3, 1.1)]
        self.assertNotIn("stop", actions)
        self.assertEqual(actions[-1], "slow")


class TestSlowFade(unittest.TestCase):
    def test_slow_fade_never_clears(self):
        # Density and wall fade together over ~30 frames: nearest
        # recedes as near points vanish. Memory + collapse must keep
        # the gate out of "clear" for the whole fade.
        g = primed(0.5)
        actions = []
        for i in range(1, 31):
            frac = 1.0 - i / 30.0
            pts = sides(max(0, int(34 * frac)))
            if frac > 0.15:
                pts = pts + synthetic_wall(0.5 + i * 0.04)
            actions.append(g.evaluate(pts, SPEED)[0])
        self.assertNotIn("clear", actions)
        self.assertIn(actions[-1], ("stop", "slow"))


class TestConfigAndState(unittest.TestCase):
    def test_new_config_abuse_rejected(self):
        for kw in (dict(clear_confirm_frames=0),
                   dict(clear_confirm_frames=True),
                   dict(memory_ttl_frames=0),
                   dict(collapse_ratio=0.0),
                   dict(collapse_ratio=0.9, coherent_ratio=0.5),
                   dict(coherent_ratio=1.5),
                   dict(popin_factor=0.5),
                   dict(creep_scale=0.0),
                   dict(creep_scale=float("nan")),
                   dict(memory_range_m=-1.0),
                   dict(min_baseline_points=0)):
            with self.assertRaises(ValueError, msg=str(kw)):
                ObstacleGate(**kw)

    def test_snapshot_restore_isolates_branches(self):
        # Harness clones must not share gate state (Cycle 1 BFS
        # shared it as "stateless"; it is stateful now).
        g = primed(0.5)
        snap = g.snapshot()
        self.assertEqual(g.evaluate([], SPEED)[0], "stop")
        g.restore(snap)
        self.assertEqual(g.diagnostics()["collapse_streak"], 0)
        self.assertEqual(g.evaluate(scene(), SPEED)[0], "slow")

    def test_identical_content_new_lists_are_new_frames(self):
        # id() reuse after the previous list is freed must not make
        # a genuinely new (identical) frame look like a re-evaluation:
        # ghost frames are identical by definition.
        g = ObstacleGate()
        for _ in range(10):
            g.evaluate(synthetic_wall(0.25), SPEED)
        self.assertEqual(g.diagnostics()["frames"], 10)
        self.assertEqual(
            g.diagnostics()["persistent_near_frames"], 10)

    def test_generator_frame_accepted(self):
        g = ObstacleGate()
        action = g.evaluate((p for p in synthetic_wall(0.4)),
                            SPEED)[0]
        self.assertEqual(action, "stop")


class TestGovernorIntegration(unittest.TestCase):
    def _body(self):
        a = MockAdapter()
        b = BodyD(a, geofence=[(-1, -1), (3, -1), (3, 3), (-1, 3)], motion_token="local-only")
        b.set_deadman(True)
        return a, b

    def _drive(self, b, t, voxels):
        b.heartbeat(t)
        b.update_voxels(list(voxels), t)
        b.update_pose(Pose(1, 1), t)
        b.submit(Intent("move", vx=SPEED, token="local-only"), t)
        return b.tick(t)

    def test_fresh_but_empty_frames_do_not_move_dog(self):
        a, b = self._body()
        t = 0.0
        for _ in range(10):  # dense scene, wall at 0.5 m: stopped
            self._drive(b, t, scene(0.5)); t += 0.2
        moves_before = a.names().count("Move")
        for _ in range(5):   # fresh-but-empty: still no Move
            self._drive(b, t, []); t += 0.2
        self.assertEqual(a.names().count("Move"), moves_before)
        # Coherent absent frames confirm clear; motion resumes.
        for _ in range(4):
            self._drive(b, t, scene()); t += 0.2
        self.assertGreater(a.names().count("Move"), moves_before)


if __name__ == "__main__":
    unittest.main()

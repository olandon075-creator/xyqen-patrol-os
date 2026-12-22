"""Monte Carlo harness tests (tools/monte_carlo.py). SIM-ONLY.

Small seeded runs: determinism, cap invariant (incl. the diagonal-speed
regression: governor per-axis caps alone emitted Move(0.6,0.6)=0.85 m/s),
and margin-math sanity against the gate's placeholder formula.
"""
import json, math, os, random, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "tools"))
import monte_carlo as mc
from patrol_os import BodyD, Intent, MockAdapter, Pose
from patrol_os.governor import MAX_SPEED, MAX_TURN
from patrol_os.obstacle import ObstacleGate

FENCE = [(-1, -1), (3, -1), (3, 3), (-1, 3)]


class TestCapInvariant(unittest.TestCase):
    def test_diagonal_intent_magnitude_capped(self):
        a = MockAdapter(); b = BodyD(a, geofence=FENCE, motion_token="local-only"); b.set_deadman(True)
        b.heartbeat(0); b.update_voxels([], 0); b.update_pose(Pose(1, 1), 0)
        b.submit(Intent("move", vx=9.0, vy=9.0, vyaw=9.0,
                        token="local-only"), 0)
        b.tick(0)
        name, (vx, vy, vyaw) = a.commands[-1]
        self.assertEqual(name, "Move")
        self.assertLessEqual(math.hypot(vx, vy), MAX_SPEED + 1e-9)
        self.assertLessEqual(abs(vyaw), MAX_TURN + 1e-9)
        self.assertAlmostEqual(vx, vy)  # direction preserved

    def test_mc_runs_never_emit_over_cap(self):
        res = mc.run_all(runs=60, seed=7, include_sensitivity=False)
        inv = res["invariants"]
        self.assertEqual(inv["speed_cap_violations"], 0)
        self.assertEqual(inv["yaw_cap_violations"], 0)
        self.assertLessEqual(inv["max_emitted_speed_mps"], MAX_SPEED + 1e-9)


class TestMarginMath(unittest.TestCase):
    def test_analytic_margin_zero_at_placeholders(self):
        # Cycle 1 closing placeholders: sensor 0.30 + command 0.21,
        # brake 0.5 (source-worst slack), base margin 0.30.
        # pop-in at assumed stop distance, true values = placeholders:
        # nose margin is exactly zero by construction; slack is vs
        # Lane D estimates (total 0.50 / brake 0.6 -> +0.066 m).
        self.assertAlmostEqual(mc.analytic_margin(0.6, 0.51, 0.5), 0.0)
        self.assertAlmostEqual(mc.analytic_margin(0.6, 0.50, 0.6), 0.066)
        self.assertAlmostEqual(
            ObstacleGate().stop_distance(0.6), 0.30 + 0.306 + 0.36)

    def test_analytic_margin_worse_latency_and_brake(self):
        self.assertLess(mc.analytic_margin(0.6, 0.80, 0.5), -0.17)
        self.assertLess(mc.analytic_margin(0.6, 0.51, 0.3), -0.23)
        self.assertGreater(mc.analytic_margin(0.6, 0.14, 2.0), 0.15)
        # error sensitivity grows with speed
        self.assertLess(mc.analytic_margin(0.6, 0.80, 0.5),
                        mc.analytic_margin(0.3, 0.80, 0.5))

    def test_sim_popin_defaults_thin_and_bad_latency_collides(self):
        rng = random.Random(3)
        base = dict(mode="popin", kind="wall", voxel_hz=50.0,
                    frame_phase=0.0, start_dist=2.0,
                    popin_dist=ObstacleGate().stop_distance(0.6))
        ok = mc.obstacle_run(base, rng)
        # True body at OLD placeholder values (0.20/0.10/1.0) now stops
        # with ~0.29 m margin: the closing placeholders bought slack.
        self.assertGreater(ok["margin_m"], 0.20)
        self.assertFalse(ok["collision"])
        bad = mc.obstacle_run(dict(base, sensor_latency=0.70,
                                   command_latency=0.10), rng)
        self.assertTrue(bad["collision"])
        gradual = mc.obstacle_run(dict(base, mode="gradual"), rng)
        self.assertGreater(gradual["margin_m"], 0.20)  # slow zone helps

    def test_fence_excursion_math(self):
        # Speed-aware shrink (drift+0.10+body+stopping travel) now
        # covers stopping travel at cap even at brake 0.3 / cmd 0.3.
        self.assertEqual(mc.analytic_fence_excursion(0.6, 0.10, 1.0, 0.0), 0.0)
        self.assertEqual(mc.analytic_fence_excursion(0.6, 0.30, 0.3, 0.0), 0.0)
        r = mc.fence_approach_run({}, random.Random(1))
        self.assertEqual(r["excursion_m"], 0.0)

    def test_summarize_and_spearman_sane(self):
        s = mc.summarize([1.0, 2.0, 3.0, 4.0], worst="max")
        self.assertEqual((s["n"], s["p50"], s["worst"]), (4, 2.5, 4.0))
        self.assertAlmostEqual(mc.spearman([1, 2, 3, 4, 5, 6, 7, 8],
                                           [8, 7, 6, 5, 4, 3, 2, 1]), -1.0)


class TestDropoutModes(unittest.TestCase):
    def test_voxel_empty_is_false_clear_not_stale(self):
        r = mc.dropout_run(dict(trigger="voxel_empty", voxel_dur=3.0),
                           random.Random(1))
        self.assertFalse(r["halted"])          # gate sees clear, keeps going
        self.assertGreater(r["travel_after_drop_m"], 2.0)
        r2 = mc.dropout_run(dict(trigger="voxel_stale", voxel_dur=3.0),
                            random.Random(1))
        self.assertTrue(r2["halted"])          # stale rule stops it
        self.assertLess(r2["travel_after_drop_m"], 1.0)

    def test_stop_latency_nonnegative(self):
        r = mc.obstacle_run(dict(mode="gradual"), random.Random(1))
        self.assertIsNotNone(r["stop_latency_s"])
        self.assertGreaterEqual(r["stop_latency_s"], 0.0)


class TestDeterminismAndCli(unittest.TestCase):
    def test_seeded_run_deterministic(self):
        a = mc.run_all(runs=60, seed=42, include_sensitivity=False)
        b = mc.run_all(runs=60, seed=42, include_sensitivity=False)
        a.pop("wall_seconds"); b.pop("wall_seconds")
        self.assertEqual(a, b)
        c = mc.run_all(runs=60, seed=43, include_sensitivity=False)
        c.pop("wall_seconds")
        self.assertNotEqual(a["obstacle"]["margin_m"],
                            c["obstacle"]["margin_m"])

    def test_cli_writes_small_json(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "mc.json")
            rc = mc.main(["--runs", "30", "--seed", "5", "--out", out,
                          "--no-sensitivity"])
            self.assertEqual(rc, 0)
            self.assertLess(os.path.getsize(out), 200_000)
            res = json.load(open(out))  # noqa
            for key in ("obstacle", "route", "dropout", "invariants",
                        "flags", "label"):
                self.assertIn(key, res)
            self.assertIn("SIM-ONLY", res["label"])


if __name__ == "__main__":
    unittest.main()

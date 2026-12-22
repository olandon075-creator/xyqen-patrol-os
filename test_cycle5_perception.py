"""Deep Cycle 5 Lane D: perception pipeline bench harness + budgets.

SIM-ONLY. Pins: percentile/summarize math, seeded determinism, exact
frame-drop behaviour (latest mailbox vs FIFO) under overload,
stale/future fail-closed through the real PerceptionPolicy, watchdog
stale-stop timing, ESTIMATE error-bar/sensitivity arithmetic, and
characterization pins for bugs reported in docs/reports/cycle5-lane-d.md
(a fix should flip those pins deliberately, not silently).
No timing assertions: wall-clock stub numbers are sandbox-only and
are never asserted, only their shape/labelling/determinism of checksum.
"""
import json
import math
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "hardware", "bench"))
import perception_pipeline as pp
from patrol_os.perception import (Detection, Frame, PerceptionPolicy,
                                  YoloHarness, stop_margin_model)

ROOT = os.path.dirname(os.path.abspath(__file__))


def const_stage(ms, name="infer"):
    return pp.StageSpec(name, ms, sigma=0.0)


def person(dist=1.0):
    return Detection("person", 0.9, (0.4, 0.2, 0.2, 0.1), distance_m=dist)


class TestPercentileMath(unittest.TestCase):
    def test_exact_linear_interpolation(self):
        data = list(range(1, 11))  # 1..10
        self.assertEqual(pp.percentile(data, 0), 1)
        self.assertEqual(pp.percentile(data, 50), 5.5)
        self.assertAlmostEqual(pp.percentile(data, 90), 9.1)
        self.assertAlmostEqual(pp.percentile(data, 95), 9.55)
        self.assertAlmostEqual(pp.percentile(data, 99), 9.91)
        self.assertEqual(pp.percentile(data, 100), 10)

    def test_single_and_unsorted_not_mutated(self):
        self.assertEqual(pp.percentile([7.5], 95), 7.5)
        data = [9, 1, 5, 3]
        self.assertEqual(pp.percentile(data, 50), 4.0)
        self.assertEqual(data, [9, 1, 5, 3])  # input untouched

    def test_percentile_refuses_garbage(self):
        for data, p in (([], 50), ([1, float("nan")], 50),
                        ([1, float("inf")], 50), ([True, 2], 50),
                        ([1, 2], -1), ([1, 2], 101), ([1, 2], float("nan")),
                        (None, 50), ("abc", 50)):
            with self.assertRaises(ValueError, msg=str((data, p))):
                pp.percentile(data, p)

    def test_summarize_exact(self):
        s = pp.summarize([2, 4, 4, 4, 5, 5, 7, 9])
        self.assertEqual(s["n"], 8)
        self.assertEqual(s["mean"], 5.0)
        self.assertEqual(s["pstdev"], 2.0)  # population, documented
        self.assertEqual((s["min"], s["max"]), (2, 9))
        self.assertLessEqual(s["p50"], s["p90"])
        self.assertLessEqual(s["p95"], s["p99"])
        with self.assertRaises(ValueError):
            pp.summarize([])


class TestStageSpecsAndBudgets(unittest.TestCase):
    def test_stage_validation(self):
        for kw in (dict(name="", median_ms=1), dict(name="x", median_ms=0),
                   dict(name="x", median_ms=float("nan")),
                   dict(name="x", median_ms=1, sigma=-0.1),
                   dict(name="x", median_ms=1, low_ms=2),
                   dict(name="x", median_ms=1, high_ms=0.5)):
            with self.assertRaises(ValueError, msg=str(kw)):
                pp.StageSpec(**kw)

    def test_preset_error_bars_ordered_and_labelled(self):
        for name in pp.PRESETS:
            b = pp.budget_error_bars(name)
            self.assertIn("NOT hardware fps", b["label"])
            t = b["total_corner_ms"]
            self.assertLess(t["low_ms"], t["median_sum_ms"])
            self.assertLess(t["median_sum_ms"], t["high_ms"])
            f = b["implied_serial_fps_estimate"]
            self.assertLess(f["low"], f["at_median_sum"])
            self.assertLess(f["at_median_sum"], f["high"])
            for s in b["stages"]:
                self.assertLessEqual(s["low_ms"], s["median_ms"])
                self.assertLessEqual(s["median_ms"], s["high_ms"])
        with self.assertRaises(ValueError):
            pp.budget_error_bars("nope")

    def test_claimed_infer_fps_is_not_pipeline_fps(self):
        # Even at the optimistic corner, decode/resize/post ESTIMATEs
        # pull the Hailo preset below the claimed 60-80 infer fps
        # band's top; at median-sum it is far below the band.
        f = pp.budget_error_bars("hailo_claimed")[
            "implied_serial_fps_estimate"]
        self.assertLess(f["at_median_sum"], 60.0)
        # Pi-CPU preset brackets the claimed 5-8 fps only at corners.
        f = pp.budget_error_bars("pi_cpu_claimed")[
            "implied_serial_fps_estimate"]
        self.assertLess(f["low"], 5.0)
        self.assertLess(f["high"], 8.0)


class TestPipelineSim(unittest.TestCase):
    def test_determinism_same_seed_identical(self):
        stages = pp.PRESETS["pi_cpu_claimed"]
        a = pp.simulate_pipeline(15, stages, n_frames=300, seed=42)
        b = pp.simulate_pipeline(15, stages, n_frames=300, seed=42)
        self.assertEqual(a, b)
        c = pp.simulate_pipeline(15, stages, n_frames=300, seed=43)
        self.assertNotEqual(a["age_at_decision_ms"], c["age_at_decision_ms"])

    def test_keeps_up_no_drops_exact_age(self):
        # 10 fps camera, constant 50 ms service: no queueing ever.
        r = pp.simulate_pipeline(10, [const_stage(50)], n_frames=20, seed=0)
        self.assertEqual((r["processed"], r["dropped"]), (20, 0))
        self.assertEqual(r["effective_fps_sim"], 10.0)
        self.assertAlmostEqual(r["age_at_decision_ms"]["p50"], 50.0)
        self.assertAlmostEqual(r["age_at_decision_ms"]["max"], 50.0)
        self.assertAlmostEqual(r["queue_wait_ms"]["max"], 0.0)
        self.assertEqual(r["stale_decisions"], 0)
        self.assertEqual(r["policy_actions_empty_scene"], {"clear": 20})
        self.assertIn("NOT hardware fps", r["label"])

    def test_latest_mailbox_exact_drops_and_ages(self):
        # 10 fps, 250 ms service, 5 frames: hand-traced in report.
        r = pp.simulate_pipeline(10, [const_stage(250)], n_frames=5,
                                 queue_policy="latest", queue_depth=1)
        self.assertEqual(r["processed_frame_ids"], [0, 2, 4])
        self.assertEqual((r["dropped_replaced"], r["dropped_overflow"]),
                         (2, 0))
        self.assertAlmostEqual(r["age_at_decision_ms"]["min"], 250.0)
        self.assertAlmostEqual(r["age_at_decision_ms"]["max"], 350.0)
        self.assertEqual(r["stale_decisions"], 0)

    def test_fifo_exact_drops_ages_and_stale(self):
        r = pp.simulate_pipeline(10, [const_stage(250)], n_frames=5,
                                 queue_policy="fifo", queue_depth=1)
        self.assertEqual(r["processed_frame_ids"], [0, 1, 3])
        self.assertEqual((r["dropped_replaced"], r["dropped_overflow"]),
                         (0, 2))
        # ages 250/400/450 ms: depth-1 FIFO ages frames but this
        # burst is too short to cross stale_s; sustained load does
        # (test_latest_bounds_age_fifo_does_not_under_sustained_load).
        self.assertAlmostEqual(r["age_at_decision_ms"]["max"], 450.0)
        self.assertEqual(r["stale_decisions"], 0)
        self.assertEqual(r["policy_actions_empty_scene"], {"clear": 3})

    def test_fifo_unbounded_ages_everything_stale(self):
        r = pp.simulate_pipeline(10, [const_stage(250)], n_frames=5,
                                 queue_policy="fifo", queue_depth=None)
        self.assertEqual((r["processed"], r["dropped"]), (5, 0))
        # ages 250/400/550/700/850 ms: queueing converts overload
        # into stale decisions instead of drops.
        self.assertAlmostEqual(r["age_at_decision_ms"]["max"], 850.0)
        self.assertEqual(r["stale_decisions"], 3)

    def test_latest_bounds_age_fifo_does_not_under_sustained_load(self):
        stages = pp.PRESETS["pi_cpu_claimed"]
        latest = pp.simulate_pipeline(15, stages, n_frames=600, seed=0,
                                      queue_policy="latest", queue_depth=1)
        fifo = pp.simulate_pipeline(15, stages, n_frames=600, seed=0,
                                    queue_policy="fifo", queue_depth=4)
        self.assertEqual(latest["stale_decisions"], 0)
        self.assertLess(latest["age_at_decision_ms"]["p95"],
                        fifo["age_at_decision_ms"]["p50"])
        self.assertGreater(fifo["stale_fraction"], 0.9)
        self.assertGreater(fifo["blind_s"], 10 * max(latest["blind_s"], 0.1))
        # Decision rate, not camera rate, is what confirm_frames sees.
        self.assertLess(latest["effective_fps_sim"], 8.0)
        self.assertGreater(latest["drop_rate"], 0.5)

    def test_blind_time_exact(self):
        # 1 fps, 100 ms service, stale 0.5: fresh [0.1,0.5],[1.1,1.5],
        # [2.1,2.5] clipped at last finish 2.1 -> blind 0.1+0.6+0.6.
        r = pp.simulate_pipeline(1, [const_stage(100)], n_frames=3)
        self.assertAlmostEqual(r["blind_s"], 1.3)
        self.assertAlmostEqual(r["longest_blind_s"], 0.6)

    def test_sim_validation_refuses_garbage(self):
        s = [const_stage(10)]
        for kw in (dict(camera_fps=0), dict(camera_fps=float("nan")),
                   dict(camera_fps=10, n_frames=0),
                   dict(camera_fps=10, n_frames=200_001),
                   dict(camera_fps=10, seed=True),
                   dict(camera_fps=10, queue_policy="random"),
                   dict(camera_fps=10, queue_depth=0),
                   dict(camera_fps=10, queue_policy="latest",
                        queue_depth=None),
                   dict(camera_fps=10, stale_s=0),
                   dict(camera_fps=10, stages=[]),
                   dict(camera_fps=10, stages=[const_stage(1, "a"),
                                                const_stage(1, "a")])):
            kw.setdefault("stages", s)
            with self.assertRaises(ValueError, msg=str(kw)):
                pp.simulate_pipeline(**kw)


class TestStaleFutureFailClosed(unittest.TestCase):
    def test_stale_and_future_frames_stop(self):
        pol = PerceptionPolicy()  # stale_s=0.5, future tol 0.05
        self.assertEqual(pol.decide([], 0.0, 0.5).action, "clear")
        self.assertEqual(PerceptionPolicy().decide([], 0.0, 0.500001).action,
                         "stop")
        self.assertEqual(PerceptionPolicy().decide([], 1.0, 0.9).action,
                         "stop")   # 100 ms in the future
        self.assertEqual(PerceptionPolicy().decide([], 0.05, 0.0).action,
                         "clear")  # exactly at 50 ms tolerance, t~0
        for ft, now in ((float("nan"), 0.0), (0.0, float("inf")),
                        (None, 0.0), (0.0, "now")):
            self.assertEqual(PerceptionPolicy().decide([], ft, now).action,
                             "stop", (ft, now))

    def test_slow_pipeline_every_decision_stale_stops(self):
        # 600 ms constant service: age always > stale_s, policy stops
        # on every frame even in an empty scene (blind != clear).
        r = pp.simulate_pipeline(5, [const_stage(600)], n_frames=10,
                                 queue_policy="latest", queue_depth=1)
        self.assertEqual(r["stale_fraction"], 1.0)
        self.assertEqual(set(r["policy_actions_empty_scene"]), {"stop"})

    def test_watchdog_stop_timing(self):
        w = pp.watchdog_stop_time(10.0, stale_s=0.5, tick_hz=20.0)
        self.assertEqual(w["stale_deadline_t"], 10.5)
        self.assertAlmostEqual(w["stop_t"], 10.55)  # tick at 10.5: age
        # == stale_s is still fresh, so stop is the *next* tick.
        self.assertAlmostEqual(w["delay_past_deadline_s"], 0.05)
        self.assertEqual(w["worst_delay_s"], 0.05)
        w = pp.watchdog_stop_time(0.0, stale_s=0.5, tick_hz=5.0,
                                  first_tick_t=0.1)
        self.assertAlmostEqual(w["stop_t"], 0.7)
        for kw in (dict(tick_hz=0), dict(stale_s=-1),
                   dict(last_frame_t=float("nan"))):
            args = dict(last_frame_t=0.0)
            args.update(kw)
            with self.assertRaises(ValueError, msg=str(kw)):
                pp.watchdog_stop_time(**args)


class TestSensitivity(unittest.TestCase):
    def test_table_matches_margin_model_and_monotonic(self):
        t = pp.stop_zone_sensitivity()
        rows = {r["fps"]: r["required_zone_m"] for r in t["rows"]}
        self.assertAlmostEqual(rows[5.0]["0.5"], 4.14)   # Cycle 4 anchor
        self.assertAlmostEqual(rows[5.0]["0.21"], 3.56)
        for lat in ("0.0", "0.21", "0.5"):
            zones = [rows[f][lat] for f in sorted(rows)]
            self.assertEqual(zones, sorted(zones, reverse=True))
        for f in rows:  # latency 0 -> 0.5 adds closing*0.5 = 1.0 m
            self.assertAlmostEqual(rows[f]["0.5"] - rows[f]["0.0"], 1.0)

    def test_derivatives_match_finite_difference(self):
        d = pp.stop_zone_sensitivity()["derivatives"]
        eps = 1e-4
        fd = (stop_margin_model(5 + eps, 2, 2.0, 0.6).required_stop_zone_m
              - stop_margin_model(5 - eps, 2, 2.0, 0.6)
              .required_stop_zone_m) / (2 * eps)
        self.assertAlmostEqual(d["d_zone_d_fps_at_5fps_m_per_fps"], fd,
                               places=4)
        self.assertEqual(d["d_zone_d_latency_m_per_s"], 2.0)

    def test_zone_floor_brake_dominated(self):
        # Infinite fps + zero latency still needs base + brake terms:
        # 0.30 + 0.36 + 1.68 = 2.34 m at closing 2 / dog 0.6.
        m = stop_margin_model(1e9, 2, 2.0, 0.6, latency_s=0.0)
        self.assertAlmostEqual(m.required_stop_zone_m, 2.34, places=6)


class TestWallclockStubsAndCli(unittest.TestCase):
    def test_stub_shape_labelling_checksum_determinism(self):
        a = pp.time_synthetic_stages(frames=5, width=64, height=48,
                                     detections=3)
        b = pp.time_synthetic_stages(frames=5, width=64, height=48,
                                     detections=3)
        self.assertEqual(a["checksum"], b["checksum"])
        self.assertIn("NOT hardware fps", a["label"])
        self.assertEqual(set(a["stage_ms"]),
                         {"decode_stub", "resize_stub", "infer_stub",
                          "postprocess_real"})
        for s in a["stage_ms"].values():
            self.assertLessEqual(s["p50"], s["p95"])
            self.assertLessEqual(s["p95"], s["max"])
        with self.assertRaises(ValueError):
            pp.time_synthetic_stages(frames=0)

    def test_cli_mock_exit0_real_exit1(self):
        script = os.path.join(ROOT, "hardware", "bench",
                              "perception_pipeline.py")
        out = subprocess.run([sys.executable, script, "--mock",
                              "--frames", "60"], capture_output=True,
                             text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        d = json.loads(out.stdout)
        self.assertTrue(d["pass"])
        self.assertIn("NOT hardware fps", d["label"])
        out = subprocess.run([sys.executable, script, "--real"],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 1)
        self.assertFalse(json.loads(out.stdout)["pass"])


class TestPinnedKnownBugsCycle5(unittest.TestCase):
    """Was characterization pins for cycle5-lane-d.md bugs B2/B3/B5;
    Cycle 5 closing fixed them and flipped these pins in the same
    change, as the original docstring required."""

    def test_low_fps_person_now_confirms(self):
        # B2 fixed: confirmation is frame-count based, so at 0.5 fps
        # effective a close person confirms on the second sighting
        # instead of alerting+creeping forever.
        pol = PerceptionPolicy()
        actions = [pol.decide([person(1.0)], t, t).action
                   for t in (0.0, 2.0, 4.0, 6.0)]
        self.assertEqual(actions, ["alert", "stop", "stop", "stop"])
        # Same at 1 fps with one empty frame between sightings
        # (2-of-3 frames).
        pol = PerceptionPolicy()
        actions = [pol.decide(x, t, t).action for x, t in
                   (([person(1.0)], 0.0), ([], 1.0), ([person(1.0)], 2.0))]
        self.assertEqual(actions, ["alert", "clear", "stop"])

    def test_dict_backend_raises_not_clear(self):
        # B3 fixed: wrong-type backend return is a backend failure,
        # never [] = clear.
        h = YoloHarness(backend=lambda f: {"person": 0.9})
        with self.assertRaises(RuntimeError):
            h.detect(Frame(1, 0.0))

    def test_held_stop_downgraded_after_far_alert(self):
        # B5 fixed: confirmed far alert downgrades the held stop, so
        # a later empty frame clears instead of re-arming the stop.
        pol = PerceptionPolicy()
        seq = (([person(1.0)], 0.0), ([person(1.0)], 0.1),
               ([person(8.0)], 0.2), ([person(8.0)], 0.3),
               ([], 0.4), ([], 0.5))
        self.assertEqual([pol.decide(x, t, t).action for x, t in seq],
                         ["alert", "stop", "alert", "alert", "clear",
                          "clear"])


if __name__ == "__main__":
    unittest.main()

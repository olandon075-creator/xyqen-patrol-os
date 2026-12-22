"""Deep Cycle 4 Lane C: closing-speed person-stop margin model.

ESTIMATE model only -- no real YOLO/camera/Pi fps exists yet. Pins:
model arithmetic, speed-cap solver inverse, dynamic zones expand-only
(no fail-open vs legacy across a grid), single-frame FP still only
alerts, close unconfirmed slows harder in dynamic mode, and a pop-in
approach sim legacy vs dynamic. Mock/sim only.
"""
import math
import unittest

from patrol_os.perception import (Detection, PerceptionPolicy,
                                  max_dog_speed_mps, required_stop_zone_m,
                                  simulate_approach, stop_margin_model)


def person(dist=None, h=0.1, conf=0.9):
    return Detection("person", conf, (0.4, 0.2, 0.2, h), distance_m=dist)


class TestMarginModel(unittest.TestCase):
    def test_claims_anchor_2frame_closing(self):
        # CLAIMS Cycle 2: 2-frame confirm at claimed Pi-CPU 5-8 fps
        # closes 0.5-0.8 m at 2 m/s. With latency=0 the model's
        # decision-closing term must reproduce exactly that.
        for fps, want in ((5, 0.8), (8, 0.5)):
            m = stop_margin_model(fps, 2, 2.0, 0.6, latency_s=0.0)
            self.assertAlmostEqual(m.closing_during_decision_m, want)
            self.assertAlmostEqual(m.t_decision_s, 2 / fps)

    def test_required_zone_components(self):
        m = stop_margin_model(5, 2, 2.0, 0.6)  # defaults lat .21 brake .5
        self.assertAlmostEqual(m.person_speed_mps, 1.4)
        self.assertAlmostEqual(m.t_decision_s, 0.61)
        self.assertAlmostEqual(m.closing_during_decision_m, 1.22)
        self.assertAlmostEqual(m.dog_brake_travel_m, 0.36)
        self.assertAlmostEqual(m.person_during_brake_m, 1.68)
        self.assertAlmostEqual(m.required_stop_zone_m, 3.56)
        # legacy 1.5 m zone leaves negative gap at standstill (pop-in
        # at zone edge, person keeps walking): the quantified problem.
        self.assertAlmostEqual(m.gap_at_standstill_m(1.5), -1.76)
        self.assertAlmostEqual(
            m.gap_at_standstill_m(m.required_stop_zone_m), 0.30)

    def test_monotonic_in_fps_and_closing(self):
        zones = [required_stop_zone_m(f, 2, 2.0, 0.6)
                 for f in (3, 5, 8, 15, 30)]
        self.assertEqual(zones, sorted(zones, reverse=True))
        zones = [required_stop_zone_m(5, 2, c, 0.6)
                 for c in (0.5, 1.0, 2.0, 3.0)]
        self.assertEqual(zones, sorted(zones))
        # fps is a weak lever once latency+brake terms dominate:
        # 5->15 fps cuts required zone by <0.6 m at closing 2.
        self.assertLess(required_stop_zone_m(5, 2, 2.0, 0.6)
                        - required_stop_zone_m(15, 2, 2.0, 0.6), 0.6)

    def test_bad_inputs_refused(self):
        for kw in (dict(fps=0), dict(fps=float("nan")), dict(fps=True),
                   dict(confirm_frames=0), dict(closing_mps=-1),
                   dict(dog_speed_mps=float("inf")),
                   dict(latency_s=-0.1), dict(brake_mps2=0),
                   dict(base_margin_m=-1)):
            args = dict(fps=5, confirm_frames=2, closing_mps=2.0,
                        dog_speed_mps=0.6)
            args.update(kw)
            with self.assertRaises(ValueError, msg=str(kw)):
                stop_margin_model(**args)

    def test_speed_cap_solver_inverse(self):
        # Solving then re-evaluating required zone must fit the zone.
        for fps in (3, 5, 8, 15):
            for p in (0.0, 0.5, 1.4):
                v = max_dog_speed_mps(1.5, fps, 2, p)
                self.assertGreaterEqual(v, 0.0)
                self.assertLessEqual(v, 0.6)
                if v > 0:
                    req = required_stop_zone_m(fps, 2, v + p, v)
                    self.assertLessEqual(req, 1.5 + 1e-9, (fps, p, v))
        # Walking person 1.4 m/s, 5 fps, 1.5 m zone: cap is a crawl.
        self.assertLess(max_dog_speed_mps(1.5, 5, 2, 1.4), 0.15)
        # Person alone closes more than the zone during confirmation:
        # no dog speed works, solver says 0 rather than inventing one.
        self.assertEqual(max_dog_speed_mps(1.5, 3, 2, 2.4), 0.0)
        # Generous zone + stationary person: cap binds at governor 0.6.
        self.assertEqual(max_dog_speed_mps(10.0, 15, 2, 0.0), 0.6)


class TestDynamicZonesNoFailOpen(unittest.TestCase):
    def test_default_is_legacy(self):
        pol = PerceptionPolicy()
        self.assertIsNone(pol.margin)
        self.assertEqual((pol.stop_m_eff, pol.slow_m_eff), (1.5, 3.0))
        self.assertEqual((pol.stop_bbox_h_eff, pol.slow_bbox_h_eff),
                         (0.6, 0.3))

    def test_zones_only_expand(self):
        for fps in (3, 5, 8, 15):
            for closing in (0.5, 1.0, 2.0, 3.0):
                pol = PerceptionPolicy(assumed_fps=fps,
                                       assumed_closing_mps=closing)
                self.assertGreaterEqual(pol.stop_m_eff, pol.stop_m)
                self.assertGreaterEqual(pol.slow_m_eff, pol.slow_m)
                self.assertGreater(pol.slow_m_eff, pol.stop_m_eff)
                self.assertLessEqual(pol.stop_bbox_h_eff, pol.stop_bbox_h)
                self.assertLessEqual(pol.slow_bbox_h_eff, pol.slow_bbox_h)
                self.assertLessEqual(pol.slow_bbox_h_eff,
                                     pol.stop_bbox_h_eff)

    def test_dynamic_never_faster_than_legacy_grid(self):
        # Property: same 1-frame and 2-frame sequences, dynamic scale
        # <= legacy scale and action severity >= legacy, everywhere.
        rank = {"clear": 0, "alert": 1, "slow": 2, "stop": 3}
        for fps in (3, 5, 8, 15):
            for closing in (0.5, 2.0, 3.0):
                for dist in [x / 4 for x in range(0, 33)]:  # 0..8 m
                    for h in (0.05, 0.2, 0.4, 0.7):
                        for frames in (1, 2):
                            got = []
                            for kw in ({}, dict(
                                    assumed_fps=fps,
                                    assumed_closing_mps=closing)):
                                pol = PerceptionPolicy(**kw)
                                d = None
                                for i in range(frames):
                                    d = pol.decide([person(dist, h=h)],
                                                   i * 0.1, i * 0.1)
                                got.append(d)
                            legacy, dyn = got
                            self.assertLessEqual(
                                dyn.scale, legacy.scale + 1e-12,
                                (fps, closing, dist, h, frames))
                            self.assertGreaterEqual(
                                rank[dyn.action], rank[legacy.action],
                                (fps, closing, dist, h, frames))

    def test_single_frame_fp_still_only_alerts(self):
        pol = PerceptionPolicy(assumed_fps=5, assumed_closing_mps=2.0)
        far = pol.decide([person(8.0)], 0.0, 0.0)
        self.assertEqual((far.action, far.scale), ("alert", 1.0))
        # FP inside expanded stop zone: alert + hard slow, never stop.
        pol = PerceptionPolicy(assumed_fps=5, assumed_closing_mps=2.0)
        close = pol.decide([person(2.0)], 0.0, 0.0)  # legacy: slow zone
        self.assertEqual(close.action, "alert")
        self.assertEqual(close.scale, pol.unconfirmed_close_scale)
        self.assertLess(close.scale, pol.slow_scale)
        # Second frame confirms -> stop at expanded zone.
        self.assertEqual(pol.decide([person(2.0)], 0.2, 0.2).action,
                         "stop")

    def test_bbox_only_expanded(self):
        # No range: h=0.3 was legacy slow threshold; dynamic stop
        # threshold drops to ~0.25, so confirmed h=0.3 stops.
        pol = PerceptionPolicy(assumed_fps=5, assumed_closing_mps=2.0)
        pol.decide([person(None, h=0.3)], 0.0, 0.0)
        self.assertEqual(pol.decide([person(None, h=0.3)], 0.2, 0.2)
                         .action, "stop")

    def test_bad_dynamic_config_refused(self):
        for kw in (dict(assumed_fps=0), dict(assumed_fps=float("nan")),
                   dict(assumed_fps=5, assumed_closing_mps=-1),
                   dict(assumed_fps=5, assumed_dog_speed_mps=0.61),
                   dict(assumed_fps=5, brake_mps2=0),
                   dict(assumed_fps=5, pipeline_latency_s=-1)):
            with self.assertRaises(ValueError, msg=str(kw)):
                PerceptionPolicy(**kw)
        # unconfirmed_close_scale clamped to <= slow_scale, never faster
        pol = PerceptionPolicy(assumed_fps=5, unconfirmed_close_scale=9)
        self.assertLessEqual(pol.unconfirmed_close_scale, pol.slow_scale)


class TestApproachSim(unittest.TestCase):
    def test_popin_legacy_vs_dynamic(self):
        # Pop-in at 3.0 m (occlusion exit), 5 fps, closing 2.0.
        legacy = simulate_approach(PerceptionPolicy(), 5, 2.0, 3.0)
        dyn = simulate_approach(
            PerceptionPolicy(assumed_fps=5, assumed_closing_mps=2.0),
            5, 2.0, 3.0)
        self.assertEqual(legacy["outcome"], "dog_stopped")
        self.assertEqual(dyn["outcome"], "dog_stopped")
        # Dynamic decides stop one frame sooner, but gap at standstill
        # is ~identical here: brake-limited slew (1.2 s to halt from
        # cap at 0.5 m/s^2) swallows the harder-slow benefit. Pin the
        # honest result, not the hoped-for one.
        self.assertLess(dyn["stop_decided_t"], legacy["stop_decided_t"])
        self.assertGreaterEqual(dyn["gap_m"], legacy["gap_m"] - 0.01)
        # Pop-in beyond the legacy slow zone is where expansion pays:
        # dynamic is already slowing/stopping while legacy is at alert.
        legacy = simulate_approach(PerceptionPolicy(), 5, 2.0, 4.5)
        dyn = simulate_approach(
            PerceptionPolicy(assumed_fps=5, assumed_closing_mps=2.0),
            5, 2.0, 4.5)
        self.assertGreater(dyn["gap_m"], legacy["gap_m"] + 0.5)

    def test_popin_close_legacy_contact_dynamic_stops(self):
        # Pop-in at 1.2 m: legacy cannot keep the gap; dynamic zones
        # do not help either if pop-in is already inside every zone --
        # both are bounded by physics, assert sim honesty: dynamic
        # gap at standstill/contact is no worse than legacy.
        legacy = simulate_approach(PerceptionPolicy(), 5, 2.0, 1.2)
        dyn = simulate_approach(
            PerceptionPolicy(assumed_fps=5, assumed_closing_mps=2.0),
            5, 2.0, 1.2)
        self.assertGreaterEqual(dyn["min_gap_m"], legacy["min_gap_m"])
        self.assertLessEqual(dyn["stop_decided_t"] or 99,
                             legacy["stop_decided_t"] or 99)

    def test_gradual_approach_both_stop_with_gap(self):
        for kw in ({}, dict(assumed_fps=5, assumed_closing_mps=2.0)):
            r = simulate_approach(PerceptionPolicy(**kw), 5, 2.0, 8.0)
            self.assertEqual(r["outcome"], "dog_stopped")
            self.assertGreater(r["gap_m"], 0.0)

    def test_sim_bad_inputs_refused(self):
        with self.assertRaises(ValueError):
            simulate_approach(PerceptionPolicy(), 0, 2.0, 3.0)
        with self.assertRaises(ValueError):
            simulate_approach(PerceptionPolicy(), 5, float("nan"), 3.0)


if __name__ == "__main__":
    unittest.main()

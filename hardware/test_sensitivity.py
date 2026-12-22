"""Tests for sensitivity.py. These prove arithmetic/monotonicity and
calibration against repo-doc figures — NOT hardware behaviour. Every
model output remains an ESTIMATE until bench/T6/T10 measurements exist.
Run: python3 -m pytest hardware/test_sensitivity.py -q
 or: python3 -m unittest hardware.test_sensitivity (from repo root)
 or: cd hardware && python3 -m unittest test_sensitivity -v
"""
import math
import unittest

import sensitivity as s


class TestEstimateInvariant(unittest.TestCase):
    def test_out_of_order_rejected(self):
        with self.assertRaises(ValueError):
            s.Estimate(2.0, 1.0, 3.0, "h", "x")

    def test_nonfinite_rejected(self):
        for bad in (math.nan, math.inf, -math.inf):
            with self.assertRaises(ValueError):
                s.Estimate(0.0, bad, 1.0, "h", "x")

    def test_all_report_estimates_ordered_and_labeled(self):
        def walk(x):
            if isinstance(x, dict):
                if "low" in x and "center" in x:
                    self.assertLessEqual(x["low"], x["center"])
                    self.assertLessEqual(x["center"], x["high"])
                    self.assertEqual(x["kind"], "ESTIMATE")
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)
        walk(s.report())


class TestDogRuntime(unittest.TestCase):
    def test_reserve_shorter_than_critical_shorter_than_empty(self):
        r = s.dog_runtime_h(stop_at="reserve")
        c = s.dog_runtime_h(stop_at="critical")
        e = s.dog_runtime_h(stop_at="empty")
        self.assertLess(r.center, c.center)
        self.assertLess(c.center, e.center)
        # spendable fractions 0.70/0.85/1.00 of same pack+draw
        self.assertAlmostEqual(r.center / e.center, 0.70, places=6)
        self.assertAlmostEqual(c.center / e.center, 0.85, places=6)

    def test_full_duty_center_inside_claimed_1_to_2h_band(self):
        # CLAIMS: BT2-05 1-2 h. Model empty-center must land in band;
        # reserve-center is the planning number and sits below it.
        e = s.dog_runtime_h(stop_at="empty")
        self.assertTrue(1.0 <= e.center <= 2.0, e)
        r = s.dog_runtime_h(stop_at="reserve")
        self.assertTrue(0.7 <= r.center <= 1.4, r)

    def test_duty_cycle_extends_runtime_monotonically(self):
        centers = [s.dog_runtime_h(duty=d).center
                   for d in (1.0, 0.75, 0.5, 0.25)]
        self.assertEqual(centers, sorted(centers))

    def test_backpack_mass_costs_runtime_monotonically(self):
        centers = [s.dog_runtime_h(backpack_kg=m).center
                   for m in (0.0, 0.7, 1.05, 1.5, 3.0)]
        self.assertEqual(centers, sorted(centers, reverse=True))
        # 1.05 kg at k=1 on 15 kg dog = 7% draw penalty, ~6.5% runtime
        bare = s.dog_runtime_h(backpack_kg=0.0).center
        loaded = s.dog_runtime_h(backpack_kg=1.05).center
        self.assertAlmostEqual(loaded / bare, 1.0 / 1.07, places=3)

    def test_cold_derates_warm_does_not_credit(self):
        cold = s.dog_runtime_h(ambient_c=5.0).center
        mild = s.dog_runtime_h(ambient_c=25.0).center
        hot = s.dog_runtime_h(ambient_c=35.0).center
        self.assertLess(cold, mild)
        self.assertEqual(mild, hot)  # heat risk is flags, not Wh credit

    def test_bt2_06_scales_by_claimed_energy(self):
        a = s.dog_runtime_h("BT2-05").center
        b = s.dog_runtime_h("BT2-06").center
        self.assertAlmostEqual(b / a, 432.0 / 236.8, places=6)

    def test_invalid_inputs_rejected(self):
        for kw in ({"duty": 1.5}, {"duty": math.nan}, {"backpack_kg": -1},
                   {"pack": "BT2-99"}, {"stop_at": "whenever"},
                   {"moving_w": (180.0, 150.0, 120.0)}):
            with self.assertRaises(ValueError, msg=str(kw)):
                s.dog_runtime_h(**kw)


class TestCompanionAndBrownout(unittest.TestCase):
    def test_bank_center_inside_spec_real_range(self):
        # HARDWARE-SPEC: 37Wh bank, ~8W avg, 2.5-3.5 h real.
        r = s.companion_runtime_h()
        self.assertTrue(2.5 <= r.center <= 3.5, r)

    def test_companion_outlasts_dog_reserve_at_center(self):
        # Spec claim: bank outlasts dog 1-2 h. Center-vs-center only.
        self.assertGreater(s.companion_runtime_h().center,
                           s.dog_runtime_h().center)

    def test_brownout_current_vs_bank_class(self):
        b12 = s.brownout_headroom(12.0)
        self.assertAlmostEqual(b12["amps_at_5v"], 2.4)
        self.assertGreater(b12["current_headroom_a"], 0)
        b15 = s.brownout_headroom(15.0)  # exactly 3A class ceiling
        self.assertAlmostEqual(b15["current_headroom_a"], 0.0)
        self.assertLess(s.brownout_headroom(25.0)["current_headroom_a"], 0)

    def test_brownout_cable_resistance_can_break_pass_bar(self):
        # Center case passes 4.75V at 8W; worst-case cable+bank fails
        # even at 8W, and at 12W the low end is well under the bar.
        self.assertGreaterEqual(
            s.brownout_headroom(8.0)["volts_at_pi"]["center"], 4.75)
        self.assertLess(s.brownout_headroom(8.0)["volts_at_pi"]["low"], 4.75)
        self.assertLess(s.brownout_headroom(12.0)["volts_at_pi"]["low"], 4.75)

    def test_brownout_invalid_rejected(self):
        with self.assertRaises(ValueError):
            s.brownout_headroom(0.0)
        with self.assertRaises(ValueError):
            s.brownout_headroom(math.inf)


class TestThermal(unittest.TestCase):
    def test_margin_shrinks_with_ambient(self):
        margins = [s.thermal_headroom(t)["margin_to_80c"]["center"]
                   for t in (25.0, 30.0, 33.7, 35.0, 37.8)]
        self.assertEqual(margins, sorted(margins, reverse=True))

    def test_manual_ceiling_flags(self):
        self.assertFalse(s.thermal_headroom(35.0)["over_manual_ambient_max"])
        # Columbia July mean max 100.1F = 37.8C is over the manual max.
        self.assertTrue(s.thermal_headroom(37.8)["over_manual_ambient_max"])
        self.assertTrue(s.thermal_headroom(0.0)["under_manual_ambient_min"])

    def test_worst_case_delta_breaks_bar_before_manual_ceiling(self):
        # At 33.7C (July avg high) the high-delta SoC estimate exceeds
        # 80C: bench delta measurement decides summer patrol window.
        t = s.thermal_headroom(33.7)
        self.assertLess(t["margin_to_80c"]["low"], 0)
        self.assertGreater(t["margin_to_80c"]["high"], 0)


class TestSolar(unittest.TestCase):
    def test_reproduces_solar_dock_table_centers(self):
        # solar-dock.md: 200W annual 707, Dec 517, June 775;
        # 400W annual 1414, Dec 1034, June 1550 Wh/day.
        for w, season, want in ((200, "annual", 707), (200, "december", 517),
                                (200, "june", 775), (400, "annual", 1414),
                                (400, "december", 1034), (400, "june", 1550)):
            got = s.solar_wh_day(w, season).center
            self.assertAlmostEqual(got, want, delta=2.0,
                                   msg=f"{w}W {season}")

    def test_season_ordering_and_panel_scaling(self):
        dec = s.solar_wh_day(300, "december").center
        ann = s.solar_wh_day(300, "annual").center
        jun = s.solar_wh_day(300, "june").center
        self.assertLess(dec, ann)
        self.assertLess(ann, jun)
        self.assertAlmostEqual(s.solar_wh_day(400).center,
                               2 * s.solar_wh_day(200).center, places=6)

    def test_charges_day_matches_doc(self):
        # solar-dock.md: 400W ~6.0 BT2-05 charges/day annual, 4.4 Dec;
        # ~3.3 BT2-06 annual (fit unproven).
        self.assertAlmostEqual(
            s.solar_charges_day(400, "annual").center, 6.0, delta=0.1)
        self.assertAlmostEqual(
            s.solar_charges_day(400, "december").center, 4.4, delta=0.1)
        self.assertAlmostEqual(
            s.solar_charges_day(400, "annual", "BT2-06").center, 3.3,
            delta=0.1)

    def test_solar_invalid_rejected(self):
        with self.assertRaises(ValueError):
            s.solar_wh_day(200, "monsoon")
        with self.assertRaises(ValueError):
            s.solar_wh_day(-200)


class TestCyclesAndRotation(unittest.TestCase):
    def test_cycles_scale_with_patrol_hours(self):
        a = s.charge_cycles_day(2.0).center
        b = s.charge_cycles_day(4.0).center
        self.assertAlmostEqual(b, 2 * a, places=6)
        self.assertGreater(b, 2.0)  # 4h/day is >2 full packs/day

    def test_days_to_cycles_inverts(self):
        cpd = s.charge_cycles_day(4.0)
        d = s.days_to_cycles(200, cpd)
        self.assertAlmostEqual(d.center * cpd.center, 200.0, places=6)
        self.assertLess(d.low, d.center)
        self.assertLess(d.center, d.high)

    def test_rotation_bt2_05_needs_at_least_3_packs_center(self):
        # ~2h claimed charge vs ~1.1h reserve runtime -> pipeline >2.
        rot = s.rotation_packs_needed("BT2-05")
        self.assertGreaterEqual(rot["packs_center"], 3)
        self.assertLessEqual(rot["packs_low"], rot["packs_center"])
        self.assertLessEqual(rot["packs_center"], rot["packs_high"])

    def test_rotation_bt2_06_fewer_or_equal(self):
        self.assertLessEqual(s.rotation_packs_needed("BT2-06")["packs_center"],
                             s.rotation_packs_needed("BT2-05")["packs_center"])

    def test_cycles_invalid_rejected(self):
        with self.assertRaises(ValueError):
            s.charge_cycles_day(25.0)
        with self.assertRaises(ValueError):
            s.days_to_cycles(200, s.Estimate(0.0, 0.0, 0.0, "x", "y"))


class TestCli(unittest.TestCase):
    def test_main_text_and_json(self):
        self.assertEqual(s.main([]), 0)
        self.assertEqual(s.main(["--json"]), 0)


if __name__ == "__main__":
    unittest.main()

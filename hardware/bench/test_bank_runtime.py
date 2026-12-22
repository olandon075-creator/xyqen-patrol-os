#!/usr/bin/env python3
"""Tests for bank_runtime bench. Mock/synthetic only; no hardware,
no bank, no measurement is claimed by any test here. Run from repo
root: python3 -m unittest hardware.bench.test_bank_runtime -v
or:    python3 -m unittest discover -s hardware/bench -p 'test_*.py' -v
"""
import csv, io, json, os, sys, tempfile, unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import bank_runtime as br
import sensitivity as sens


def run_main(argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = br.main(argv)
    return rc, json.loads(buf.getvalue())


class Thresholds(unittest.TestCase):
    def test_thresholds_come_from_sensitivity(self):
        th = br.thresholds(37.0, 8.0)
        rt = sens.companion_runtime_h(37.0, draw_w=(8.0, 8.0, 8.0))
        self.assertAlmostEqual(th["runtime_h"]["center"], rt.center)
        self.assertAlmostEqual(th["runtime_h"]["low"], rt.low)
        self.assertAlmostEqual(th["delivered_wh"]["center"],
                               37.0 * sens.ASSUMPTION_BANK_USABLE[1])
        self.assertEqual(th["brownout_min_v"], sens.BROWNOUT_MIN_V)
        self.assertEqual(th["soc_limit_c"], sens.SOC_LIMIT_C)
        self.assertIn("ESTIMATE", th["kind"])


class MockProfile(unittest.TestCase):
    def test_default_mock_passes_center_and_is_labelled(self):
        rc, out = run_main(["--mock"])
        self.assertEqual(rc, 0)
        self.assertEqual(out["verdict"], "PASS_CENTER")
        self.assertEqual(out["source"], "mock-synthetic")
        self.assertIn("NOT a measurement", out["note"])
        # Synthetic arithmetic: 37 Wh x 0.70 usable / 8 W avg.
        self.assertAlmostEqual(out["delivered_wh"], 25.9, delta=0.3)
        self.assertAlmostEqual(out["runtime_h"], 3.2375, delta=0.05)
        self.assertAlmostEqual(out["avg_load_w"], 8.0, delta=0.1)
        self.assertGreaterEqual(out["min_live_volts"], 4.75)
        self.assertEqual(out["brownout_s_below_bar"], 0.0)
        self.assertFalse(out["thermal_cutoff"])
        self.assertEqual(out["cutoff_event"], "cutoff")
        self.assertIsNotNone(out["cutoff_sag_v"])

    def test_profile_mean_is_draw_and_phases_span_sensitivity(self):
        mults = [m for _, m in br.PHASES]
        self.assertAlmostEqual(sum(mults) / len(mults), 1.0)
        self.assertEqual([8.0 * m for m in mults], [5.0, 8.0, 12.0, 7.0])

    def test_low_usable_is_pass_low_only_not_pass(self):
        rc, out = run_main(["--mock", "--usable-frac", "0.60"])
        self.assertEqual(rc, 1)               # only PASS_CENTER exits 0
        self.assertEqual(out["verdict"], "PASS_LOW_ONLY")
        self.assertFalse(out["pass"])

    def test_below_low_usable_fails(self):
        rc, out = run_main(["--mock", "--usable-frac", "0.50"])
        self.assertEqual((rc, out["verdict"]), (1, "FAIL"))

    def test_high_cable_resistance_brownout_fails(self):
        rc, out = run_main(["--mock", "--cable-ohm", "0.20"])
        self.assertEqual((rc, out["verdict"]), (1, "FAIL"))
        self.assertGreater(out["brownout_s_below_bar"], 600)
        self.assertLess(out["min_live_volts"], 4.75)

    def test_voltage_collapse_cuts_off_early(self):
        rc, out = run_main(["--mock", "--cable-ohm", "0.30"])
        self.assertEqual(out["verdict"], "FAIL")
        self.assertLess(out["runtime_h"], 0.5)

    def test_thermal_cutoff_before_energy_cutoff_fails(self):
        # Sensitivity high delta at manual-ceiling ambient: 35+50 > 80.
        rc, out = run_main(["--mock", "--ambient-c", "35",
                            "--soc-delta-c", "50"])
        self.assertEqual((rc, out["verdict"]), (1, "FAIL"))
        self.assertTrue(out["thermal_cutoff"])
        self.assertEqual(out["cutoff_event"], "thermal_cutoff")
        self.assertGreaterEqual(out["peak_soc_temp_c"], 80.0)
        self.assertIsNone(out["cutoff_sag_v"])   # not a voltage cutoff

    def test_fine_step_knee_is_not_brownout(self):
        rc, out = run_main(["--mock", "--step-s", "10"])
        self.assertEqual(out["verdict"], "PASS_CENTER")
        self.assertEqual(out["brownout_s_below_bar"], 0.0)

    def test_deterministic(self):
        self.assertEqual(br.mock_samples(), br.mock_samples())

    def test_invalid_inputs_rejected(self):
        for argv in (["--mock", "--draw-w", "12"],      # burst > 15 W class
                     ["--mock", "--draw-w", "nan"],
                     ["--mock", "--usable-frac", "1.5"],
                     ["--mock", "--bank-wh", "-37"],
                     ["--mock", "--cable-ohm", "-0.1"]):
            rc, out = run_main(argv)
            self.assertEqual(rc, 2, argv)
            self.assertFalse(out["pass"])


class CsvSchema(unittest.TestCase):
    def test_csv_out_matches_documented_schema(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "log.csv")
            rc, _ = run_main(["--mock", "--csv-out", path])
            self.assertEqual(rc, 0)
            with open(path, newline="") as f:
                rows = list(csv.DictReader(f))
                self.assertEqual(rows[0].keys() and
                                 list(rows[0].keys()), br.CSV_FIELDS)
            self.assertTrue(all(r["source"] == "mock-synthetic"
                                for r in rows))
            self.assertEqual(rows[-1]["event"], "cutoff")
            ts = [float(r["t_s"]) for r in rows]
            self.assertEqual(ts, sorted(ts))


class RealMode(unittest.TestCase):
    def test_real_without_meter_fails_honestly(self):
        rc, out = run_main(["--real"])
        self.assertEqual(rc, 1)
        self.assertEqual(out["source"], "real-unavailable")
        self.assertFalse(out["pass"])
        self.assertTrue(any("meter" in m for m in out["missing"]))

    def _meter_csv(self, d, hours, volts=5.0, amps=1.6, event="cutoff",
                   source="meter", temp="60"):
        path = os.path.join(d, "meter.csv")
        n = int(hours * 60)
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=br.CSV_FIELDS)
            w.writeheader()
            for i in range(n + 1):
                w.writerow({"t_s": i * 60, "source": source,
                            "phase": "patrol", "volts": volts,
                            "amps": amps, "watts": volts * amps,
                            "soc_temp_c": temp,
                            "event": event if i == n else ""})
        return path

    def test_meter_csv_ingest_pass_and_fail(self):
        with tempfile.TemporaryDirectory() as d:
            # 8 W for 3.25 h = 26 Wh >= center ESTIMATE 25.9 Wh.
            rc, out = run_main(["--real", "--meter-csv",
                                self._meter_csv(d, 3.25)])
            self.assertEqual((rc, out["verdict"]), (0, "PASS_CENTER"))
            self.assertEqual(out["source"], "meter-csv")
            self.assertAlmostEqual(out["delivered_wh"], 26.0, delta=0.1)
            # 8 W for 2 h = 16 Wh: below low ESTIMATE.
            rc, out = run_main(["--real", "--meter-csv",
                                self._meter_csv(d, 2.0)])
            self.assertEqual((rc, out["verdict"]), (1, "FAIL"))

    def test_meter_csv_thermal_and_brownout_fail(self):
        with tempfile.TemporaryDirectory() as d:
            rc, out = run_main(["--real", "--meter-csv",
                                self._meter_csv(d, 3.25, temp="85")])
            self.assertEqual(out["verdict"], "FAIL")
            self.assertTrue(out["thermal_cutoff"])
            rc, out = run_main(["--real", "--meter-csv",
                                self._meter_csv(d, 3.25, volts=4.6,
                                                amps=8.0 / 4.6)])
            self.assertEqual(out["verdict"], "FAIL")
            self.assertGreater(out["brownout_s_below_bar"], 600)

    def test_mock_rows_refused_as_real_and_bad_csv_honest(self):
        with tempfile.TemporaryDirectory() as d:
            rc, out = run_main(["--real", "--meter-csv",
                                self._meter_csv(d, 3.25,
                                                source="mock-synthetic")])
            self.assertEqual(rc, 1)
            self.assertIn("mock-synthetic", out["error"])
            bad = os.path.join(d, "bad.csv")
            with open(bad, "w") as f:
                f.write("t_s,volts\n0,5.0\n")
            rc, out = run_main(["--real", "--meter-csv", bad])
            self.assertEqual(rc, 1)
            self.assertIn("missing columns", out["error"])
            rc, out = run_main(["--real", "--meter-csv",
                                os.path.join(d, "nope.csv")])
            self.assertEqual(rc, 1)
            self.assertFalse(out["pass"])


class EvaluateGuards(unittest.TestCase):
    def test_evaluate_rejects_degenerate_samples(self):
        with self.assertRaises(ValueError):
            br.evaluate([{"t_s": 0, "volts": 5.0, "watts": 8.0}])
        with self.assertRaises(ValueError):
            br.evaluate([{"t_s": 0, "volts": 5.0, "watts": 8.0},
                         {"t_s": 0, "volts": 5.0, "watts": 8.0}])
        with self.assertRaises(ValueError):
            br.evaluate([{"t_s": 0, "volts": float("nan"), "watts": 8.0},
                         {"t_s": 60, "volts": 5.0, "watts": 8.0}])


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Mock-mode tests for bench scripts. Run from repo root:
python3 -m unittest discover -s hardware/bench -p 'test_*.py' -v"""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import brownout, soak, thermal, yolo_bench

class BenchMock(unittest.TestCase):
    def test_soak_mock_passes(self):
        ok, out = soak.run(2); self.assertTrue(ok)
        self.assertEqual(out["source"], "mock-simulation")
    def test_brownout_mock_pass_and_fail(self):
        self.assertEqual(brownout.main(["--mock", "--seconds", "5"]), 0)
        self.assertEqual(brownout.main(["--mock", "--seconds", "30", "--sag-v", "4.5"]), 1)
    def test_thermal_mock_pass_and_fail(self):
        self.assertEqual(thermal.main(["--mock", "--seconds", "5"]), 0)
        self.assertEqual(thermal.main(["--mock", "--seconds", "60", "--peak-c", "85"]), 1)
    def test_yolo_mock_is_labeled_not_fps(self):
        out = yolo_bench.mock(10)
        self.assertIn("NOT a YOLO fps", out["note"]); self.assertTrue(out["pass"])
    def test_real_modes_fail_honestly_off_pi(self):
        # On this VM there is no vcgencmd/Hailo: must report, not fake pass.
        # (Thermal zones may exist on some hosts, so only check brownout/yolo.)
        self.assertEqual(brownout.main(["--real", "--seconds", "0"]), 1)
        self.assertEqual(yolo_bench.main(["--real"]), 1)

if __name__ == "__main__":
    unittest.main()

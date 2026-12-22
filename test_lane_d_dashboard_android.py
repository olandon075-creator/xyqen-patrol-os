"""Lane D: dashboard v2 panels + Android companion stub (mock only).

Static checks: every new panel is MOCK-labelled, weather is manual
entry only (page stays network-silent), and the Android stub declares
no permissions at all (no INTERNET => cannot send anything).
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


DASH = read("dashboard/index.html")
MANIFEST = read("android/app/src/main/AndroidManifest.xml")
MAIN = read("android/app/src/main/java/com/xyqen/patrol/MainActivity.java")
SPEC = read("android/SPEC.md")


class TestDashboardV2Panels(unittest.TestCase):
    def test_feature_panels_present_and_mock_labelled(self):
        for panel in ("Governor", "Planner", "Detection", "Camera",
                      "LiDAR voxels", "Battery", "Weather gate",
                      "Timeline", "Event log"):
            self.assertRegex(
                DASH,
                r'<div class="card"><h3>' + re.escape(panel)
                + r' <span class="mock">MOCK</span>',
                panel)

    def test_true_black(self):
        self.assertIn("body{background:#000", DASH)
        self.assertIn('name="theme-color" content="#000000"', DASH)

    def test_weather_manual_entry_only_no_live_claim(self):
        self.assertIn("manual entry only — no live weather", DASH)
        self.assertIn("cannot fetch live weather", DASH)
        self.assertIn("(manual, not live)", DASH)
        self.assertIn("connect-src 'none'", DASH)
        self.assertNotRegex(DASH, r"\bfetch\s*\(")

    def test_battery_and_planner_are_simulated(self):
        self.assertIn("MOCK discharge curve — no telemetry", DASH)
        self.assertIn("return ≤40% · governor floor 30% · sit ≤15%",
                      DASH)
        self.assertIn("MOCK geofence 8x6 m (layout only)", DASH)
        self.assertIn("unchecked vs geofence", DASH)

    def test_detection_no_face_recognition(self):
        self.assertIn("face recognition <b>never</b>", DASH)
        self.assertIn("detector <b>unavailable (no YOLO wired)</b>", DASH)

    def test_clear_route_handler_not_trapped_in_estop(self):
        # Regression: v1 assigned clear-route inside estop onclick, so
        # delete only worked after an e-stop tap.
        self.assertRegex(
            DASH,
            r"(?m)^document\.getElementById\('clear-route'\)\.onclick")


class TestAndroidCompanionStub(unittest.TestCase):
    def test_no_permissions_at_all(self):
        self.assertNotIn("<uses-permission", MANIFEST)
        self.assertNotIn("INTERNET", MANIFEST.replace(
            "no INTERNET", "").replace("NO permissions", ""))

    def test_mock_labelling_and_no_token(self):
        self.assertIn("SIM/MOCK ONLY", MAIN)
        self.assertIn("never holds", MAIN)
        self.assertIn("0.6 m/s / 0.8 rad/s", MAIN)
        self.assertIn("no face ID", MAIN)
        self.assertIn("Weather gate: manual", MAIN)
        code = re.sub(r"//[^\n]*", "", MAIN)
        code = re.sub(r"/\*.*?\*/", "", code, flags=re.S)
        for pat in (r"java\.net", r"HttpURLConnection", r"Socket",
                    r"motion[_-]?token", r"Authorization"):
            self.assertNotRegex(code, pat, pat)

    def test_spec_gates_future_transport(self):
        self.assertIn("No `INTERNET` permission", SPEC)
        self.assertIn("Not phone-tested", SPEC)
        self.assertIn("T0–T5", SPEC)
        self.assertIn("governor is sole motion egress", SPEC)


if __name__ == "__main__":
    unittest.main()

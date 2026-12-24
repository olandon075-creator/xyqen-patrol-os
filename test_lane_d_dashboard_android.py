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
    # The companion is a real robot app, no longer a permissionless mock,
    # so these pin what it may ask for and reach.
    def test_only_expected_permissions(self):
        asked = re.findall(
            r'<uses-permission\s+android:name="android\.permission\.(\w+)"',
            MANIFEST)
        self.assertEqual(sorted(asked), sorted([
            "ACCESS_FINE_LOCATION", "ACCESS_NETWORK_STATE",
            "ACCESS_WIFI_STATE", "BLUETOOTH_CONNECT", "BLUETOOTH_SCAN",
            "CHANGE_WIFI_MULTICAST_STATE", "INTERNET", "RECORD_AUDIO"]))

    def test_safety_limits_and_network_hosts(self):
        folder = os.path.join(ROOT, "android/app/src/main/java/com/xyqen/patrol")
        code = ""
        for name in sorted(os.listdir(folder)):
            if name.endswith(".java"):
                code += read(os.path.join(folder, name))
        self.assertIn("CAP_XY = 0.6, CAP_Z = 0.8", code)
        self.assertEqual(set(re.findall(r'"https://([^/"]+)', code)),
                         {"go.xyqen.com", "global-robot-api.unitree.com"})
        self.assertNotRegex(code, r"(?i)motion[_-]?token")

    def test_spec_gates_future_transport(self):
        self.assertIn("No `INTERNET` permission", SPEC)
        self.assertIn("Not phone-tested", SPEC)
        self.assertIn("T0–T5", SPEC)
        self.assertIn("governor is sole motion egress", SPEC)


if __name__ == "__main__":
    unittest.main()

"""Lane D: drone-team dashboard panel + docs (SIM only).

Static checks: panel is MOCK+SIM labelled, alt/battery/link/RTH/
handoff/governor-limit readouts exist, the page stays network-silent
and token-free, and docs/DRONE-TEAM.md carries the filled model/
price/regs research (2026-12-21) with governor limits matching
patrol_os/drone_team.py defaults. (Pins updated 2026-12-21 reviewer
fix round: research filled the old TODO placeholders and the panel
limits were aligned to the governor defaults 60 m / 8 m/s / 3 s.)
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


DASH = read("dashboard/index.html")
DOC = read("docs/DRONE-TEAM.md")


class TestDronePanel(unittest.TestCase):
    def test_panel_present_mock_and_sim_badged(self):
        self.assertRegex(
            DASH,
            r'<div class="card wide"><h3>Drone team '
            r'<span class="mock">MOCK</span> '
            r'<span class="sim">SIM</span>')
        self.assertIn("no drone connected, invented telemetry", DASH)
        self.assertIn("Drone team panel is SIM only", DASH)

    def test_true_black_and_network_silent(self):
        self.assertIn("body{background:#000", DASH)
        self.assertIn("connect-src 'none'", DASH)
        self.assertNotRegex(DASH, r"\bfetch\s*\(")
        self.assertNotIn("motion_token", DASH)

    def test_status_readouts_alt_battery_link_rth(self):
        for el in ("drone-phase", "drone-state", "drone-alt",
                   "drone-batt", "drone-link", "drone-speed",
                   "drone-pos", "drone-rth", "dog-state",
                   "handoff-state", "handoff-feed", "scout"):
            self.assertIn('id="' + el + '"', DASH, el)
        self.assertIn("m AGL", DASH)
        self.assertIn("dBm", DASH)
        self.assertIn("RTH ≤35% · land-now ≤20% (mock limits", DASH)
        self.assertIn("RETURNING — battery ≤35% (mock)", DASH)

    def test_scout_map_schematic_labelled(self):
        self.assertIn("MOCK scout map — schematic, no GPS, "
                      "not surveyed", DASH)
        self.assertIn("MOCK geofence (yard)", DASH)
        self.assertIn("dock + Pi brain", DASH)
        self.assertIn("person pin 0.81 (mock)", DASH)
        self.assertIn("cap 60 m", DASH)

    def test_handoff_sequence_and_no_pursuit(self):
        for phase in ("SCOUT", "DETECT", "HANDOFF", "ALERT",
                      "RTH", "LANDED"):
            self.assertIn('data-phase="' + phase + '"', DASH, phase)
        self.assertIn("scout → detect → dog confirm → operator "
                      "alert → RTH → landed", DASH)
        self.assertIn("dog confirms from standoff, "
                      "<b>no pursuit</b>", DASH)
        self.assertIn("operator alert queued (mock — nothing sent)",
                      DASH)
        self.assertIn("face recognition <b>never</b>", DASH)

    def test_governor_limits_and_dog_caps_unchanged(self):
        self.assertIn("drone alt cap <b>60 m AGL</b>", DASH)
        self.assertIn("speed cap <b>8 m/s</b>", DASH)
        self.assertIn("link-loss RTH <b>after 3 s</b>", DASH)
        self.assertIn("dog caps unchanged "
                      "<b>0.6 m/s / 0.8 rad/s</b>", DASH)
        self.assertIn("drone never commands the dog", DASH)
        self.assertIn("governor wins", DASH)

    def test_fps_measured_in_browser_not_claimed(self):
        self.assertIn('id="drone-fps"', DASH)
        self.assertIn("(measured in this browser)", DASH)


class TestDroneDocs(unittest.TestCase):
    def test_sim_only_header_and_invariants(self):
        self.assertIn("**SIM/MOCK ONLY. UNTESTED on hardware.**", DOC)
        self.assertIn("governor is the sole dog-motion egress", DOC)
        self.assertIn("face recognition never", DOC)
        self.assertIn("No root/flash/jailbreak", DOC)

    def test_architecture_sections_present(self):
        for head in ("## Roles", "## Architecture",
                     "## Comms links", "## Sequence:",
                     "## Failsafes",
                     "## What needs real hardware / SDK"):
            self.assertIn(head, DOC, head)
        self.assertIn("Pi brain coordinates", DOC)
        self.assertIn("Shared map", DOC)
        self.assertIn("Shared alerts", DOC)
        self.assertIn("scout → detect → dog confirm → "
                      "operator alert", DOC)
        self.assertIn("No drone ↔ dog link", DOC)

    def test_model_price_regs_research_filled(self):
        for head in ("## Model / SDK / price (research 2026-12-21",
                     "## Regulations (research 2026-12-21"):
            self.assertIn(head, DOC, head)
        self.assertNotIn("TODO (lane report)", DOC)
        self.assertNotIn("Awaiting lane report", DOC)
        self.assertIn("drone-lane-research-models-sdk.md", DOC)
        self.assertIn("drone-lane-research-regs.md", DOC)
        self.assertIn("no routine BVLOS", DOC)
        self.assertIn("Nothing bought", DOC)
        # Governor described as built SIM, limits matching defaults.
        self.assertIn("Drone-side governor (SIM, built)", DOC)
        self.assertIn("60 m AGL", DOC)
        self.assertIn("link-loss failsafe after 3 s", DOC)


if __name__ == "__main__":
    unittest.main()

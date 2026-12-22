#!/usr/bin/env python3
"""Cycle 5 Lane F: ops dashboard walk + systemd hardening floor (static).

Static checks only: reads dashboard/index.html, systemd/*.service,
hardware/bom-final.csv, docs/research/cycle5-thermal-fmea.md and
docs/reports/cycle5-lane-f.md as text. No network, no browser, no
robot, no motion path is exercised -- the point is that none exists
in the dashboard and the units cannot quietly widen. Thermal table
spot values are recomputed from the documented ESTIMATE formula so
doc arithmetic cannot drift silently; that proves arithmetic, not
hardware (nothing is proven on a real Air).
"""
import csv
import io
import os
import re
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


DASH = read("dashboard/index.html")
BODYD_UNIT = read("systemd/patrol-bodyd.service")
UID_UNIT = read("systemd/patrol-uid.service")
THERMAL = read("docs/research/cycle5-thermal-fmea.md")
LANE = read("docs/reports/cycle5-lane-f.md")


def unit_directives(text):
    """systemd unit -> {key: [values]}; comments/section headers dropped."""
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", ";", "[")) or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out.setdefault(k.strip(), []).append(v.strip())
    return out


class DashboardMockLabelling(unittest.TestCase):
    def test_every_card_tile_is_mock_labelled(self):
        cards = re.findall(r'<div class="card"><h3>(.*?)</h3>', DASH, re.S)
        self.assertGreaterEqual(len(cards), 6)
        for h in cards:
            self.assertIn('<span class="mock">MOCK</span>', h, h)

    def test_header_estop_status_all_say_mock_untested(self):
        self.assertIn("MOCK — UNTESTED ON AIR", DASH)
        self.assertIn("no robot connected", DASH)
        self.assertIn("E-STOP (MOCK — sends nothing", DASH)
        self.assertIn("source: <b>MOCK</b>", DASH)

    def test_canvas_tiles_labelled_in_draw_not_just_heading(self):
        self.assertIn("MOCK person box — no real camera", DASH)
        self.assertIn("MOCK voxels — no real LiDAR", DASH)
        self.assertIn("detector <b>unavailable (no YOLO wired)</b>", DASH)

    def test_source_selector_real_locked_all_disabled(self):
        sel = re.search(r"source selector:(.*?)</p>", DASH, re.S).group(1)
        buttons = re.findall(r"<button([^>]*)>(.*?)</button>", sel)
        self.assertEqual(len(buttons), 3)
        for attrs, label in buttons:
            self.assertIn("disabled", attrs, label)
        self.assertIn("REAL — locked (T0–T11)", sel)
        self.assertIn("Real adapter refuses motion", sel)

    def test_caps_and_sole_egress_stated(self):
        self.assertIn("0.6 m/s / 0.8 rad/s", DASH)
        self.assertIn("Governor is sole motion egress", DASH)
        self.assertIn("face recognition <b>never</b>", DASH)


class DashboardNoRealMotionPath(unittest.TestCase):
    def test_no_network_egress_primitives(self):
        # Strip comments first: the header comment legitimately NAMES
        # fetch/WebSocket while saying none exist.
        code = re.sub(r"//[^\n]*", "", DASH)
        for pat in (r"\bfetch\s*\(", r"new\s+WebSocket", r"XMLHttpRequest",
                    r"sendBeacon", r"new\s+EventSource", r"\.submit\s*\("):
            self.assertNotRegex(code, pat, pat)

    def test_no_token_held_or_sent(self):
        self.assertIn("holds no motion token and must never be given one",
                      DASH)
        code = re.sub(r"//[^\n]*", "", DASH)
        for pat in (r"motion[_-]?token", r"ack[_-]?token",
                    r"Authorization", r"Bearer\s"):
            self.assertNotRegex(code, pat, pat)

    def test_no_external_resources(self):
        for pat in (r'src="http', r'href="http', r"url\(http"):
            self.assertNotRegex(DASH, pat, pat)


class DashboardEstopLatch(unittest.TestCase):
    def test_latch_persists_per_browser_and_says_so(self):
        self.assertIn("patrol-estop-latched", DASH)
        self.assertIn("PER-BROWSER ONLY (localStorage)", DASH)
        self.assertIn("starts UNLATCHED", DASH)
        self.assertIn("not a safety latch", DASH)
        self.assertIn("real latch must live in bodyd/governor", DASH)

    def test_reset_is_two_step_within_5s(self):
        self.assertIn("Date.now()-resetArm<5000", DASH)
        self.assertIn("Tap again within 5 s to confirm reset", DASH)

    def test_latch_syncs_across_tabs_and_focus(self):
        self.assertIn("addEventListener('storage'", DASH)
        self.assertIn("addEventListener('focus',syncLatch)", DASH)
        self.assertIn("visibilitychange", DASH)

    def test_storage_failure_degrades_loudly_not_fatally(self):
        self.assertIn("catch(e){this.ok=false", DASH)
        self.assertIn("storage unavailable, latch will not persist", DASH)

    def test_deadman_gated_by_latch_and_releases_on_every_exit(self):
        self.assertIn("held=held&&!latched", DASH)
        for ev in ("pointerup", "pointerleave", "pointercancel",
                   "lostpointercapture", "contextmenu"):
            self.assertIn(ev, DASH, ev)
        for ev in ("'blur'", "'pagehide'"):
            self.assertIn(ev, DASH, ev)
        self.assertIn("if(document.hidden)dmSet(false)", DASH)

    def test_route_save_validated_and_labelled_unchecked(self):
        self.assertIn("Number.isFinite(v)", DASH)
        self.assertIn("unchecked vs geofence", DASH)


class SystemdHardeningFloor(unittest.TestCase):
    UNITS = (("bodyd", BODYD_UNIT), ("uid", UID_UNIT))

    def test_unprivileged_user_never_root(self):
        for name, text in self.UNITS:
            d = unit_directives(text)
            self.assertEqual(d["User"], ["xyqen-patrol"], name)
            self.assertEqual(d["Group"], ["xyqen-patrol"], name)

    def test_sandbox_floor_both_units(self):
        for name, text in self.UNITS:
            d = unit_directives(text)
            self.assertEqual(d["NoNewPrivileges"], ["true"], name)
            self.assertEqual(d["ProtectSystem"], ["strict"], name)
            self.assertEqual(d["ProtectHome"], ["true"], name)
            self.assertEqual(d["PrivateTmp"], ["true"], name)

    def test_restart_loop_guards(self):
        for name, text in self.UNITS:
            d = unit_directives(text)
            self.assertIn("StartLimitIntervalSec", d, name)
            self.assertIn("StartLimitBurst", d, name)
            self.assertEqual(d["Restart"], ["on-failure"], name)
            self.assertIn("RestartSec", d, name)

    def test_no_environment_file_secret_leak(self):
        for name, text in self.UNITS:
            self.assertNotIn("EnvironmentFile=", text, name)
            self.assertNotIn("Environment=", text, name)

    def test_bodyd_is_mock_sim_with_single_writable_state_path(self):
        d = unit_directives(BODYD_UNIT)
        self.assertIn("v0 mock", BODYD_UNIT)
        self.assertEqual(d["ExecStart"],
                         ["/usr/bin/python3 -m patrol_os.sim"])
        self.assertEqual(d["ReadWritePaths"], ["/opt/xyqen-patrol/state"])
        self.assertIn("no auto-stand", BODYD_UNIT)

    def test_uid_loopback_only_explicit_directory_no_writable_paths(self):
        d = unit_directives(UID_UNIT)
        (cmd,) = d["ExecStart"]
        self.assertIn("--bind 127.0.0.1", cmd)
        self.assertIn("--directory /opt/xyqen-patrol/dashboard", cmd)
        self.assertNotIn("0.0.0.0", UID_UNIT)
        self.assertNotIn("ReadWritePaths", d)
        self.assertIn("never bind non-loopback", UID_UNIT)

    def test_known_hardening_gaps_documented_in_lane_report(self):
        # Floor above is what exists; these do NOT exist yet and must
        # stay named as defects until a lane adds them (then flip this
        # test loudly rather than silently dropping the record).
        for gap in ("CapabilityBoundingSet", "PrivateDevices",
                    "ProtectKernelTunables", "RestrictAddressFamilies",
                    "WatchdogSec", "aria-pressed", "icons"):
            self.assertIn(gap, LANE, gap)


class BomStalePriceDiscipline(unittest.TestCase):
    def test_every_bom_row_stale_flagged_and_bt206_gated(self):
        rows = list(csv.DictReader(io.StringIO(
            read("hardware/bom-final.csv"))))
        self.assertGreaterEqual(len(rows), 15)
        for r in rows:
            self.assertTrue(r["stale_flag"].strip(), r["item"])
            self.assertNotEqual(r["stale_flag"].strip(), "OK", r["item"])
        bt206 = [r for r in rows if "BT2-06" in r["item"]]
        self.assertEqual(len(bt206), 1)
        self.assertIn("WRITTEN FIT REQUIREMENT", bt206[0]["fit_requirement"])
        self.assertIn("do not buy", bt206[0]["fit_requirement"])


class ThermalDocHonesty(unittest.TestCase):
    def test_estimate_labelling_and_no_air_claims(self):
        self.assertIn("ESTIMATE throughout", THERMAL)
        self.assertIn("Nothing here is proven on a real", THERMAL)
        self.assertIn("stale-flagged", THERMAL)
        for bad in ("proven on the Air", "measured on the Air",
                    "will patrol", "guaranteed"):
            self.assertNotIn(bad, THERMAL, bad)

    def test_fmea_rows_and_mitigations_present(self):
        for row in ("F1", "F2", "F6", "F10", "F13", "F14", "F15",
                    "F16", "F17"):
            self.assertIn(row, THERMAL, row)
        self.assertIn("clear_confirm_s", THERMAL)
        self.assertIn("distinct\n  ack token", THERMAL.replace("\r", ""))
        self.assertIn("neither mitigation reduces occurrence", THERMAL)

    def test_bench_thresholds_present(self):
        for token in ("Thermal solar", "Bank case temp",
                      "PASS_CENTER", "throttled flag `0x0`",
                      "45 °C", "55 °C"):
            self.assertIn(token, THERMAL, token)

    def test_table_spot_values_match_documented_formula(self):
        # SoC = amb + delta_ref*(P/8)^0.7 + delta_solar; ESTIMATE only.
        ref, solar800 = (35, 42, 50), (4, 8, 14)

        def soc(amb, p, solar):
            return tuple(round(amb + ref[i] * (p / 8) ** 0.7 + solar[i], 1)
                         for i in range(3))

        self.assertEqual(soc(35, 8, (0, 0, 0)), (70.0, 77.0, 85.0))
        self.assertEqual(soc(30, 8, solar800), (69.0, 80.0, 94.0))
        self.assertEqual(soc(25, 12, (0, 0, 0)), (71.5, 80.8, 91.4))
        for cell in ("70.0/77.0/85.0", "69.0/80.0/94.0", "71.5/80.8/91.4"):
            self.assertIn(cell, THERMAL, cell)

    def test_duty_derating_caveats_present(self):
        self.assertIn("thermal time constant (UNKNOWN", THERMAL)
        self.assertIn("perception must run while the", THERMAL)
        self.assertIn("Above 35 °C ambient the", THERMAL)


if __name__ == "__main__":
    unittest.main()

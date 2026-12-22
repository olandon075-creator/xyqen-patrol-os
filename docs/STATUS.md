# Patrol OS — status (2026-12-21)

**SIM/MOCK ONLY. Nothing proven on a real Go2 Air. No robot bought,
connected, or commanded in this repo's record; nothing spent.**
Unit described as brand new/sealed, shipped firmware unknown;
purchase/possession not recorded here. Real adapter refuses motion.

## Exists

- `patrol_os/` governor (sole motion egress, caps 0.6 m/s /
  0.8 rad/s, 20 Hz), obstacle gate, bodyd, Nav2 bridge (SIM-ONLY),
  perception/behaviors, audit checkpoint; legacy `patrol_air.py`
  (`--live` refuses); mock/idle systemd units.
- Feature lanes A–D (2026-12-21, SIM/MOCK): route planner/
  scheduler + battery-aware + Columbia weather gate; intruder
  pipeline (anonymous, no face ID) + night mode + voice
  (anyone-can-stop, actuating needs wake+session+confirm);
  event timeline/report + 5 sim scenarios; dashboard v2
  (true-black, MOCK-badged, REAL locked, screenshot-checked) +
  Android companion stub (zero permissions, not phone-tested,
  `~/workspace/your_files/xyqen-patrol.apk`).
- Runbook T0–T11 + `tools/first_boot.py` (`--mock`/`--guided`
  logger only, never sends robot commands); hardware spec/BOM,
  bench scripts, sensitivity model; research + cycle reports.
- Drone teaming SIM (2026-12-21): `patrol_os/drone_team.py` scout-ahead planner, anonymous track handoff dog<->drone, DroneGovernor (120m hard cap, geofence, RTH, Part107/RID/VLOS/night/over-people attestation gates), RealDJIAdapter refuses all flight; dashboard drone card screenshot-checked; research `docs/DRONE-TEAM.md` + lane reports. No drone bought/flown.
- Suite count: `tools/count_tests.py` (D-006 authority) reported **1196 total** (1095 prior, reviewer breaks fixed) at feature-lane integration 2026-12-21 (root 965 + tools 80 + hardware 28 + bench 22; all 1095 green; re-run the script, counts move). 969/889/900 earlier that day and the old 778 hand formula are historical
  only (D-006).

## Proven (mock/sim/source only)

Governor/gate/Nav2/perception fail stopped under adversarial fault
injection in sim (Deep Cycles 1–5, reviewer breaks fixed with
regression pins); caps unchanged; `RealWebRTCAdapter` refuses all
motion calls. Feature lanes fail closed in sim: planner/weather
hold on unknown/malformed input, intruder/voice/night can only
alert/hold/slow, timeline reports are SIM-labelled + secret-safe.
Low-battery layers (D-007): return trigger 40% > dock-arrival
reserve 35% > governor floor 30% (sit ≤15%); margin buys a return
window, arrival not guaranteed, thresholds uncalibrated. Conditional sim risk quantified (coherent-partial
voxel dropout + pop-in distance worst). Ledger: `CLAIMS.md`.
**Not proven:** any hardware behaviour — latency, brake, voxel
rate/ghosting, drift, fps, halt/link-loss, shipped firmware,
forced update, WebRTC-on-this-Air. All UNKNOWN until T0–T11.

- `go2_pair/` BLE WiFi provisioning (2026-12-21): original module,
  mock-tested, STA/LAN only, no cloud/OTA, research+mismatches in
  `docs/GO2-PAIR-RESEARCH.md`. Real pairing UNTESTED on Air.
- XYQEN Go v1.1 LiDAR tab (2026-12-21): mock 3D point-cloud viewer,
  voxel/occupancy/overlays/stats, stale/empty warnings, 56 JVM
  checks, signed APK 112,951 B. NO real LiDAR data/claim; pipeline
  design in `docs/LIDAR-MAPPING.md`, real stream gated T5.

## Next

1. Landon confirms (or not) T0–T5 read-only first boot — his
   Dec 21 "I'll appeove" named no object, so approval is **not**
   established. Needs him present; no motion, no spending.
2. T6–T11 are BLOCKED as written (runbook): needs a recorded
   gate-split decision before any governor motion test.
3. Money/hardware picks (backpack tier, BT2-06 written Air-fit,
   insurance/legal) — nothing ordered; prices rechecked first.

## Decisions

D-001 safety override (no root/flash/jailbreak, no disabling
safety/avoidance, governor sole egress, real adapter refuses,
no spending, no battery tapping) · D-002 Nav2 intent-only,
local-only perception · D-003 legacy live path closed ·
D-004 safer gate defaults (placeholders) · D-005 pasted
"Rule 4" provenance (refused, not followed) · D-006 test counts
have one authority (`tools/count_tests.py`) · D-007 low-battery
return reserve margin (trigger 40% above governor floor 30%, no
corridor exception). See `DECISIONS.md`.
Index + stale flags: `INDEX.md`.

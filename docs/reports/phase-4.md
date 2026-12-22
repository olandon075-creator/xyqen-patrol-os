# Phase 4 report — hardware spec, BOM, bench, first-boot runbook, solar dock

Date: 2026-12-20 (EST). Written in Phase 5 synthesis from the existing
Phase 4 deliverables. **Nothing ordered, printed, or spent. No robot
connected.** Governor caps 0.6/0.8 unchanged; real adapter refuses.

## Deliverables

- `hardware/HARDWARE-SPEC.md` — Option A (Pi 5 8GB + Hailo, ~1.05 kg
  backpack, own power bank, WebRTC over Wi-Fi) recommended over
  Option B Jetson Orin Nano Super (more power/heat on dog). Air has
  no expansion power/Ethernet/SBUS/voice/UWB — brain rides on back.
- `hardware/bom-final.csv` (20 line items) + `hardware/MOUNT-WIRING-NOTES.md`
  — tier ranges (backpack only): Lean $336–450 (no Hailo, bench/
  handheld only), Recommended $522–683, Full $723–904. Every price
  flagged RECHECK_BEFORE_ORDER / NO_SOURCE / CONFLICTING; none
  re-verified live. Dog accessories + solar dock excluded from tiers.
- `hardware/bench/` — `soak.py`, `brownout.py`, `thermal.py`,
  `yolo_bench.py` + `test_bench.py` (5 tests). All default mock,
  exit 0; `--real` probes Pi hardware and fails honestly, never
  fabricates a pass. Pass bars: brownout throttled flag `0x0` /
  ≥4.75 V; thermal peak <80 °C no throttling; YOLO measured fps vs
  claimed 60–80 Hailo / 5–8 CPU; 24 h soak + fault injection.
  Order on hardware day: brownout → thermal → YOLO → soak.
- `docs/RUNBOOK-FIRST-BOOT.md` + `tools/first_boot.py` (+ 8 tests) —
  canonical T0–T11: bind/record/decline update → AES + internet
  lockdown → AP/LAN read-only → state → camera → voxel/pose (T5
  odometry verdict) → stand/graded stop → 0.2 m/s halt timing (T7) →
  link-kill (T8) → e-stop paths → cardboard obstacle → 3 m/10 m loop.
  Script is mock/logger only; `--live/--real/--motion` refused;
  secrets scrubbed from logs. Sequential: a fail stops the checklist.
  Backpack mounts only after T6 passes handheld/laptop first.
- `docs/research/solar-dock.md` — solar at the dock, never on the dog
  (onboard ≈ +9 min per 90 min patrol, rejected). Columbia ~5.2 peak
  sun hours/day annual (Dec ~3.6–4.1, Jun ~5.7, sourced NREL-based);
  chain efficiency ~0.68; 200 W ≈ 707 Wh/day annual, 400 W ≈
  1,414 Wh/day. Recommended 200 W + ~1 kWh station lean, 300–400 W
  for 4–6 h/day duty-cycled patrol. Official charger only between
  station and pack. $500–900 is an unsourced estimate — recheck.
- `hardware/index.html` + screenshots — hardware page, desktop/mobile
  shot-verified.

## Hard gates recorded

- **BT2-06 fit:** resellers conflict on Air fit. No payment until the
  seller confirms in writing (bay + connector + firmware/BMS
  recognition + returnable if rejected). Same written-confirmation
  rule: 9A fast charger SKU/compatibility, controller Air SKU (check
  box first), Hailo 26 TOPS (not 13 TOPS 8L) SKU.
- No battery tapping (28.8 V), ever; companion power = own bank;
  exact bank+cable must pass brownout under load before dog use.
- PETG/ASA mount, never PLA (SC summer heat); LiDAR/camera/vents
  clear; battery swap without removing backpack.
- No ordering without Landon's explicit approval naming item+amount.

## Tests (at Phase 4, re-verified Phase 5)

Tools 8/8, bench 5/5, root 68/68 — 81/81 total, all mock/sim.
`first_boot.py --mock` passes 12/12 steps, `motion_sent=False`.

## Not proven

No Pi, no Hailo, no mount, no dog. Power/thermal/YOLO numbers are
claimed budgets and mock logic only; prices stale-flagged; BT2-06
Air fit unproven; solar yields are typical-year estimates, not a
guarantee for any given week.

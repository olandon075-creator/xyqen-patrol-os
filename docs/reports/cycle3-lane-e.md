# Deep Cycle 3 Lane E — ops/runbook: T5 method conflict resolved on paper

No robot, no network, no spend, no commit. Governor/dashboard/bodyd
untouched. Safety unchanged: avoidance stays ON, real adapter refuses
motion, supervised only, no root/flash.

## Resolution: sequential client handoff, never simultaneous

The old T5 ("walk by app in a taped square while streaming voxels") was
impossible: one WebRTC client, app vs code (`RobotBusyError`). New T5:

- **T5a static, code sole client** (app closed/verified, dog
  stationary): voxel rate/points/axes, appearance/clearing/ghosting
  trials — human moves the box, dog never moves, so no driving is
  needed to measure ghosting at all. Stationary pose 600 s + 3
  reconnect-continuity cycles (dog untouched, tape-verified).
- **T5b app sole client** (code disconnected): supervised app-drive
  taped 2 m square ×3 back to start mark/heading. No stream during
  drive — expected.
- **T5c code sole client again**: moving drift = pose_end − pose_start
  (60 s medians), **valid only if T5a continuity passed**
  (≤0.10 m/≤5° every cycle). Continuity fail ⇒
  `moving_drift_status=blocked`, no number computed from a reset
  frame; T5 can still pass, but T11 + all odometry/autonomy claims
  stay blocked. T6–T10 supervised tests unaffected.
- **T5e optional** physical-controller probe, only if a controller was
  in the box (T0 inventory added; presence/override UNKNOWN): the sole
  simultaneous drive+stream method. Stream gap >500 ms / unclear stop
  / speed >~0.3 m/s aborts T5e only, fallback T5b/T5c, no penalty,
  never required, never buy one (D-001.5).
- **Forbidden method, named in both docs:** code publishing simulated
  joystick to `rt/wirelesscontroller` — ungoverned egress, unknown
  value→speed scale, only claimed avoidance intercept; bypasses
  governor (D-001.3) like the closed legacy live path.

## Appearance/clearing/ghosting design (protocol §9)

Box slid in/out by hand at host-timestamped instants,
0.25/0.5/1.0/1.5/2.0 m, ≥20 trials/distance, randomised, plus
empty-room point-count baseline and 10 slow-slide (fade) trials.
Definitions tied to gate constants: appearance = slide-in → 2
consecutive corridor frames within ±0.3 m of tape; clearing =
slide-out → 3 consecutive coherent clear frames (= `clear_confirm_frames`);
ghost = slide-out → last reporting frame, 30 s cap, censored trials
logged `>30` never averaged. Proposed paper thresholds: appearance
p95 ≤1.0 s, clearing p95 ≤2 s, ghost max ≤5 s at ≥0.5 m; 0.25 m
never-clearing is claimed behaviour → near-field inspection-reset
rule, not a lone fail. Calibration rules: `sensor_latency_s :=
max(0.30, appearance_p95)`; frame-count constants (25/50/50) rescale
to same seconds at measured Hz, never fewer; collapse/coherent ratios
(0.35/0.65) checked vs empty/occupied point-count distributions,
movable only toward conservative on static data.

## What stays BLOCKED, and why

1. **T6–T11 (structural circularity):** D-001.4 adapter refuses until
   T0–T11 pass; T6–T11 governor motion needs the adapter; driver
   examples would bypass sole egress. Recommended unblock: recorded
   Landon Gate A decision after T0–T5 (supervised adapter test mode
   ≤0.2 m/s, code review) for T6–T10, Gate B after T11 for patrol.
   Runbook explicitly does not enact this; until recorded, T6 =
   `blocked`. Coordinator/Landon decision needed — this is the
   plan-invalidating item from Cycle 2 UNKNOWNs, now with a concrete
   proposed split.
2. **T9b dashboard e-stop:** latch is per-browser `localStorage`,
   sends nothing. Pass requires server-side bodyd/governor latch +
   two-browser/close/restart test matrix (now in runbook).
   `estop_latch_scope` log field added; per-browser = abort.
3. **Walking voxel rate / appearance-while-moving:** no stream exists
   while the dog moves under the handoff method (unless T5e works).
   Gate A/T10 measurements, not T5 claims.
4. **Moving drift** if continuity fails (above).

## Changes

- `docs/RUNBOOK-FIRST-BOOT.md`: client-ownership + BLOCKED-staging
  ground rules, T5 rewritten T5a–T5e with pass/abort/log/failure, T6
  blocked banner, T9b matrix, After-T11 gate split, T0 controller
  inventory, stale header/guided-logging lines fixed.
- `docs/research/t0-t5-measurement-protocol.md`: intro method note,
  new §9 (handoff, ghosting design, continuity/drift, calibration
  rules), not-resolvable list updated.
- `tools/first_boot.py` (minimal): T5/T9 step text + log fields
  (`appearance_p95_s, clearing_p95_s, ghost_max_s,
  pose_stationary_drift_m, pose_continuity_ok, moving_drift_m/deg,
  moving_drift_status`; T9 `estop_latch_scope`), T0 inventory, guided
  logger accepts `blocked` (stops sequence, never a pass).
- Tests: `tools/test_first_boot.py` +3, new root `test_cycle3_ops.py`
  (8 tests). One Cycle 2 invariant initially failed on my After-T11
  wording; fixed wording, not the test.

## Verification (honest counts)

- `python3 -m unittest discover -s tools -p 'test_*.py'`: **11/11 OK**
  (was 8).
- `python3 -m unittest test_cycle2_ops test_cycle3_ops`: **27/27 OK**
  (19 + 8).
- Mock walk: 12/12 PASS, all `motion_sent=False`; `--fail-at T5`
  stops at T5, exit 1. Caveat: mock simulates checklist flow only —
  a mock T6–T11 "pass" does not unblock them; guided `blocked` is
  the real-world path today.
- Full root suite not run (lane scope: tools + ops tests only).

# Phase 2 report — ROS2/Nav2 bridge (SIM-ONLY)

Date: 2026-12-20 (EST). Scope: Nav2 cmd_vel bridge through the
governor only, ROS2 integration design doc, tests. No hardware, no
spending, caps/deadman/geofence unchanged. Baseline before: 29/29.

## Built

- `docs/ROS2-INTEGRATION.md` — Pi vs home-server vs split compute
  budget (estimates labelled, no purchase), governor boundary diagram
  + forbidden wirings, disagreement rule (governor wins: hard latch /
  soft fresh-cmd_vel), latency budget table (design budgets, not
  measurements), failure-mode table mapped to tests, future rclpy
  node sketch + prerequisites.
- `patrol_os/nav2_bridge.py` — pure-Python `Nav2Bridge` + `Twist`
  (ROS2 dict shape accepted). Forwards ONLY through the
  BodyD/governor interface (`submit`/`heartbeat`/`tick`/`state`);
  holds no adapter, never calls move (asserted by test incl. source
  scan). Pre-clamps to governor caps 0.6 m/s / 0.8 rad/s
  magnitude-aware (diagonal ≤0.6 total, stricter than governor);
  rejects NaN/inf and stale (>0.5 s) / future-stamped cmd_vel with a
  stop; Nav2-stall watchdog (>1.0 s silence → stop via governor);
  heartbeat forwarded only with fresh cmd_vel so bridge/Nav2 death
  still trips the governor's 300 ms stop. Disagreement: hard states
  (HELD/ESTOP/FAULT/LINK_LOST) latch bridge BLOCKED until human
  reset + separate governor ack; soft stops (obstacle/voxel-stale)
  recorded, fresh cmd_vel required, no latch, no replay.
- **SIM-ONLY check:** `ros2_available()` probes `rclpy` via
  importlib — absent in this environment (verified: import fails),
  so bridge mode is `SIM-ONLY (rclpy unavailable)` and
  `require_ros2=True` raises instead of pretending a live
  subscription exists. `python3 -m patrol_os.nav2_bridge` prints mode.
- `test_nav2_bridge.py` — 11 tests: SIM-ONLY, no-adapter/source scan,
  dict shape, over-cap clamp (fwd/diag/negative/yaw), NaN/inf,
  stale/future stamp, deadman not bridge's to fake, geofence-edge
  latch + reset≠ack, stale-voxel soft disagreement + recovery,
  e-stop latch, Nav2 stall watchdog + governor heartbeat backstop.

## Diff explanation (safety-relevant)

- `governor.py`: caps/deadman/geofence/graded-stop untouched.
  Two hardening fixes only (see phase-3.md): `_cap` non-finite→0,
  audit DB failure isolation. `MAX_SPEED/MAX_TURN` still defined
  once in `governor.py`; bridge imports them (grep-verified).
- `patrol_os/__init__.py`: exports added. Nothing removed.
- DECISIONS D-002 appended (Nav2 = intent source, governor wins).

## Tests

`python3 -m unittest test_nav2_bridge` → 11/11. Full suite in
phase-3.md: 68/68 root + 8/8 tools.

## Not proven / next

No ROS2 node, no Nav2 run, no Pi/server benchmark, no robot. Real
node is transport-only sketch in ROS2-INTEGRATION.md, gated on
T0–T11 + Landon's recorded real-adapter enable (D-001).

# Phase 3 report — perception, behaviors, fault injection, dashboard v1

Date: 2026-12-20 (EST). Scope: fake-camera YOLO harness, behaviors,
fault-injection v1, dashboard v1. Mock/sim only, no hardware, no
spending, caps/deadman/geofence unchanged.

## Built

- `patrol_os/perception.py` — `FakeCamera` (scripted schedule),
  `YoloHarness` (local callable backend only; URL/cloud backend and
  remote model path refused; no backend + no ultralytics →
  status `unavailable`, zero fabricated detections),
  `Detection` (label/confidence/bbox/range — no identity field;
  face/person_id/identity labels dropped + counted: **no face
  recognition**), `PerceptionPolicy` (confirmed person → alert /
  slow 0.4× ≤3 m / stop ≤1.5 m, bbox-height fallback, 2-of-3-frame
  confirmation so single-frame false positives only alert, stale
  frame >0.5 s → stop), `apply_to_intent` (can only slow/stop,
  scale clamped ≤1 even if policy bugs). Local only.
- `patrol_os/behaviors.py` — `DutyCycleScheduler` (daily/overnight
  windows, patrol/rest cycle, battery veto), `BatteryBehavior`
  (return ≤30%, sit ≤15% — asserted equal to governor defaults —
  with resume hysteresis 80%/50%, NaN battery → sit),
  `AprilTagRelocalizer` (known-tag fix, unknown/low-conf rejected
  untrusted, >1 m jump rejected pending consistent repeat, then
  accepted), `RecordingRetention` (local-only prune planner:
  age/size, pinned incident segments never deleted, disk-full →
  stop recording), `ThermalGuard` (warn 70 / throttle 80 / stop
  90 °C, dead sensor → stop), `arbitrate`
  (sit > stop > return > rest > slow > patrol).
- `test_faults_v1.py` — 14 unit-level fault simulations: link loss,
  brownout (battery sag graded stop + heartbeat gaps), thermal
  throttle→stop, SLAM pose jump/drift-eaten geofence, false-positive
  person, clock jump forward/backward, disk full, dashboard
  disconnect (supervised vs autonomous), bodyd crash/restart/ack,
  concurrent Nav2+brain thread hammering (caps + audit chain hold),
  audit tamper/delete/reorder, simultaneous obstacle+heartbeat
  loss, NaN/inf direct-to-governor regression, intent spam +
  degenerate voxels.
- `test_perception_behaviors.py` — 14 tests incl. end-to-end
  perception stop through the real governor path.
- `dashboard/index.html` v1 — true-black, **MOCK badge on every
  tile**, governor tile (state/caps 0.6/0.8/20 Hz/dead-man/Nav2
  SIM-ONLY/disagreement), perception/behaviors tile (fake camera,
  detector unavailable, face recognition never, return 30/sit 15,
  local recording), press-and-hold dead-man (mock), latched e-stop
  retained, source selector MOCK active / REPLAY disabled / **REAL
  locked (T0–T11)**. Screenshot-verified desktop + mobile:
  `dashboard/shot-v1-desktop.png`, `dashboard/shot-v1-mobile.png`
  (headless Chromium; service-worker console error under `file://`
  only, pre-existing, fine over http).

## Faults found in existing code (fixed, both strengthen safety)

1. **`_cap(NaN)` returned 0.6** — a NaN intent value became full
   speed (`max(-lim, min(lim, nan)) == lim`). Fixed: non-finite →
   0.0. Regression: faults `test_13`. Caps themselves unchanged.
2. **Audit DB failure could block a stop** — `submit_intent` audits
   before stop handling, so a disk-full SQLite error would raise
   before `request_stop`. Fixed: DB write isolated in try/except,
   in-memory hash chain kept, `audit.db_error` recorded. Test:
   faults `test_07` (closed DB → e-stop still StopMoves, chain
   verifies). No other governor logic touched: caps 0.6/0.8,
   dead-man, geofence, heartbeat/voxel staleness, graded stop all
   byte-identical behaviour, baseline tests still pass.

## Tests (full suite)

```bash
cd ~/workspace/go2-air-patrol
python3 -m unittest discover -p 'test_*.py'          # Ran 68, OK
python3 -m unittest discover -s tools -p 'test_*.py' # Ran 8, OK
```

68 root = 29 baseline (8 legacy + 21 v0) + 11 nav2 + 14
perception/behaviors + 14 faults. 76 total with tools. 0 failures.
Sim still completes (483 ticks, final drift 0.008 m, sim numbers).

## Docs updated

- `docs/CLAIMS.md` — Phase 2+3 PROVEN rows with test evidence;
  new UNKNOWNs (Nav2/YOLO Pi-vs-server performance, real detection
  accuracy, real tag accuracy, end-to-end latency/clock sync).
- `docs/DECISIONS.md` — D-002 appended (intent sources only,
  governor wins, local-only perception/no face recognition,
  local recording, SIM-ONLY). D-001 untouched.
- `docs/ROS2-INTEGRATION.md`, `docs/reports/phase-2.md`, this file.

## Not proven / next

Everything mock/sim. No YOLO weights run, no real camera/tag/Nav2,
no robot. Thresholds (conf 0.5, 1.5/3.0 m, thermal, retention) are
uncalibrated placeholders until T0–T11 + on-hardware tests.

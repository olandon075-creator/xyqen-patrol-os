# Deep Cycle 2 — 2026-12-20 21:43–22:33 EST

Window: hard stop Mon 2026-12-21 06:00 EST; 497 min remained at
start, 447 min at close. Silent per Landon; this report is the record.

## What was attacked
Cycle 1's #1 residual (fresh-but-empty/ghosting voxels) plus rotated
tracks: Nav2 replay, perception/compute budgets, hardware/power/
thermal/FMEA, ops/runbook walk, route-completion envelope + audit
truncation/growth.

## Lanes
- A voxel ghosting: stateless gate cleared one frame after a wall;
  now collapse detection + occupancy memory + clear-confirmation +
  bounded decay + pop-in margin. 25 tests.
- B Nav2: replay-after-zero, duplicate-stamp heartbeat refresh,
  zero-never-StopMove, frame/covariance/clock/flood — all fixed
  bridge-side. 35 tests.
- C perception: 14 fail-opens fixed; sandbox-measured policy cost
  121–172 µs/frame; Pi budgets ESTIMATE with error bars. 24 tests.
- D hardware: sensitivity model 28 tests; ~1 h/pack to reserve,
  brownout = cable problem, 3–4 packs continuous, FMEA 12 rows.
- E ops: mock walk 12/12, README/runbook overclaims fixed, T5/T9
  steps flagged BLOCKED as written. 19 tests.
- F envelope+audit: 3,440 sim runs, completion cliff at
  inset=shrink, dock-at-cap HELD find; audit checkpoint module
  (unwired) + growth guard. 18 tests.
- Coordinator closing: legacy decide(None) fail-open, CLAIMS/V0
  stale T-numbering/defaults, perception 2-frame clear-hold,
  guided-logger log-fields/scrub.
- Reviewer: broke 16/21 probes (ack-reset re-armed full speed on
  collapsed empty — coordinator's own wiring; coherent partial
  dropout one-frame clear; Nav2 replay variants; CPU/audit DoS).
- Closing lane: all R1–R13 fixed, reviewer 21/21, 2 pinned tests
  updated where the pin was the bug.

## Verification (coordinator re-run)
Root 298 OK, tools 8 OK, envelope 7/7 direct, hardware 28 OK,
bench 5 OK = **346 total**. BFS 1,272 states / 44,520 transitions /
frontier 0 (gate now cloned per branch). Caps 0.6/0.8 unchanged
(governor.py:14). Real adapter still refuses motion. Nothing
purchased, no root/flash, no safety disabled, no network price claims.

## Still UNKNOWN (next cycle targets)
Real voxel density/ghosting + gate threshold calibration (T5),
audit-checkpoint governor wiring + rollback anchor, range_obstacle
mapping, dashboard disconnect latch / default token trust, Pi
inference bench, T5 method conflict decision, business/legal
informational track.

## Self-audit
Envelope fractions are conditional sim estimates (20 reps/cell,
Wilson [0.84,1.00] on 20/20), not proven completion rates.
Sensitivity/budget numbers are ESTIMATE ranges calibrated to repo
claims, not measurements. Audit truncation claim qualified:
rollback to older valid checkpoint needs external anchor. Token
ledger entries are estimates, not measured.

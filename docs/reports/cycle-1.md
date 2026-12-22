# Deep Cycle 1 — 2026-12-20 20:43–21:11 EST

Window: hard stop Mon 2026-12-21 06:00 EST; 557 min remained at
start, ~529 min at cycle close. Hourly cron
`patrol-os-8h-autonomous` continues Deep Cycles. No chat updates
per Landon (full compute, silent); this report is the record.

## What was attacked
Highest-risk UNKNOWNs (Move halt, avoidance-vs-Move, voxel latency)
+ weakest PROVEN (governor invariants under adversarial inputs,
state machine, stop-distance/geofence margins).

## Lanes
- A adversarial: 42 tests, fuzz/property/concurrent/boundary,
  mutation 39/39 hand-mutants round 2. Found diagonal 0.85 m/s,
  stand/trick bypass, future-timestamp freshness, frozen pose,
  reverse-into-obstacle clear, NaN/string/token abuse, races.
- B Monte Carlo: 8,000 runs/127 s. Fresh-but-empty voxels worst
  (45.4% collision subset), pop-in zero slack, brake/latency
  break-evens, geofence missing stopping term.
- C state machine: BFS fixpoint 1,368 states/47,880 transitions
  pre-reviewer; 11 unsafe classes fixed (stale intent resume,
  ESTOP dead, Damp fall-through, posture, crashed BodyD...).
- D research: Move decay ~1 s CLAIMED; sport Move NOT
  avoidance-filtered, FreeAvoid gated off on Air; voxel 5–7 Hz.
- Reviewer: re-ran 165/165, broke 5 more classes (posture after
  ack, adapter failure latch, gate NaN, aliasing, strict bools),
  flagged overclaims in CLAIMS/lane reports (corrected).
- Closing: placeholders 0.30/0.21/0.5, geofence stopping term +
  body extent, STOP_COAST 1.0, intent TTL, trick whitelist,
  anyone-can-stop. MC-after: margin 0.323 m, collision 11.6%,
  excursion-any 0.3%, completion 21.7% (availability cost plain).

## Verification (coordinator re-run)
Root 174 OK, tools 8 OK, bench 5 OK = **187/187**. BFS 1,272
states / 44,520 transitions / frontier 0. Caps 0.6/0.8 unchanged
(governor.py:14). Real adapter still refuses motion. Nothing
purchased, no root/flash, no safety disabled.

## Still UNKNOWN (next cycle targets)
Fresh-but-empty/ghosting voxels (#1), Air halt/brake/latency
(T4/T7), range_obstacle mapping, audit truncation/growth,
200k-voxel tick cost, route-completion envelope under shrink,
dashboard disconnect latch, default token/source trust.

## Self-audit
Overclaims corrected in CLAIMS.md header + Cycle 1 section:
mutation scope, BFS abstraction scope, MC conditional fractions
(no CIs), Lane D provenance (Pro→Air, single-author families).

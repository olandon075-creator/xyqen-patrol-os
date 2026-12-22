# Deep Cycle 5 Lane A — adversarial governor round 2 / mutation

SIM-ONLY, mock only. Caps `MAX_SPEED, MAX_TURN = 0.6, 0.8`
unchanged. No network, spend, or commit. Owned files only:
`patrol_os/governor.py` (two fixes), NEW `test_cycle5_governor.py`
(55 tests), this report.

## Real bugs found by probing, fixed minimally

1. **Gate verdict trusted raw at the sole egress.** A stub gate
   returning scale=2.0 emitted `Move(1.2, 0, 0)` — past the 0.6
   cap; scale=-1 reversed the intent; scale=NaN/inf emitted
   NaN/inf velocity; non-numeric scale, malformed verdict tuple,
   or `evaluate()` raising crashed `tick` with no StopMove and
   the intent retained. A `stop` verdict with malformed
   `nearest` crashed alert formatting after the StopMove.
   Fix: verdict validated in `tick` — action must be
   clear/slow/stop and scale finite numeric in [0, 1], else
   obstacle-stop (StopMove, IDLE, intent cleared, alert);
   `evaluate()`/`stop_distance()` exceptions caught; alert-only
   values sanitised. The real `ObstacleGate` is not known to
   return such verdicts today; this is fault-injection defence
   of the cap invariant, not a claim it was reachable in prod
   wiring.
2. **Negative gate latency collapsed the geofence shrink.**
   Gate attributes are mutable post-construction;
   `sensor_latency_s=-100` made `geofence_shrink_m(0.6)` =
   -59.1 m, so a pose at x=4.99 in a ±5 fence read geofence-ok.
   Only the latency *sum* and brake were validated. Fix:
   per-component validation (each latency finite numeric >= 0,
   brake > 0); invalid = infinite shrink = fail closed.

## Boundary pins added (intentional behaviour, now mutant-killing)

- **Ack lockout cap window:** partial cap grant (cap 90 =
  60 + truncated 30), exact expiry instant unlocks, cap-spent
  no-relock, cap-window boundary (grant age == window still
  counts, +1 ms prunes and relocks), success resets cap,
  failures during lockout never renew, degenerate configs
  (lockout 0 / cap 0 never lock, max_failures=1), auth success
  resets the failure window even when the ack is then
  state-refused (still fallen).
- **Clock domains:** separate sim/mono failure windows (4+4 no
  lock, 5th in either locks both), expiry clears only its own
  domain's failures, mono expiry clears a sim-earned lockout,
  invalid `now` is mono domain for auth but `acknowledge()`
  refuses it without counting a failure, failure-window exact
  boundary, backwards sim clock never ages failures out
  (residual: in-process `now` caller is inside the trust
  boundary), mono-earned lockout's sim expiry is wall epoch —
  a small deterministic sim clock can never ack past it
  (documented trap when mixing domains in sims).
- **Geofence shrink:** exact formula (0.40 / 0.643 / 1.066 m at
  0 / 0.3 / 0.6 m/s), speed clamp + abs, invalid speed/drift/
  gate params = inf, strict `>` shrink (dist == shrink is a
  breach, nextafter inside is ok), speed-aware breach latches
  HELD, turn-only intent uses minimum shrink (body extent is
  the rotation allowance), corner/concave/on-edge/on-vertex,
  collinear fence accepted but never authorizes (fail closed),
  duplicate vertex harmless, bowtie rejected.
- **Battery:** there is **no hysteresis** — thresholds are
  memoryless and recovery is immediate after the graded stop;
  pinned as such. Exact 15.0 sits / 15+ε does not; exact 30.0
  blocks / 30+ε moves; recovery does not cancel a running
  graded stop; stand/trick boundary at critical; invalid
  battery reads critical; 150% treated as full (no upper
  clamp, pinned); geofence authority over battery-low;
  critical while moving grades, never Damps.
- **Intent TTL / freshness:** exact 1.0 s age moves, +ε stops
  and clears, heartbeat-only resume does not revive, refresh
  does not extend, resubmission does, future intent timestamp
  not fresh, heartbeat 0.300 / voxel 0.500 exact boundaries,
  brain-dead 3 s runs from detection tick not last heartbeat,
  20 Hz gate exact 0.05 s emits and a suppressed tick neither
  drops the intent nor moves `_last_move_t`.
- **Graded stop:** step due times exact (0.1 / 2.1 / 2.6 s),
  time-jump runs all steps in order with no Move that tick,
  ESTOP during STOPPING keeps timers + latch (Damp does not
  clear ESTOP), stop spam does not defer Damp, coast boundary
  (ESTOP at coast-ε grades, at exactly coast end Damps),
  fall/link cancel pending steps, Damp send failure ends
  STOPPING not-standing without raising, deadman/dashboard
  stop classes, move-in-latch dropped not stored, latched
  tick is inert even at critical battery.

## Property / fuzz (seeded, deterministic)

- Random ops: 12 seeds × 400 ops (drive/tick/random intents/
  estop/stop/ack/toggles/fall/link/battery). Every emitted
  Move asserted: finite, magnitude <= 0.6, |vyaw| <= 0.8, and
  pre-tick state unlatched, ack not needed, deadman held,
  heartbeat age <= 0.300, intent age <= 1.0, battery > 30;
  Move only ever out of `tick`; Damp never within 1.0 s coast
  of the last Move; state always in the known set; audit chain
  verifies; alerts bounded. Asserted >300 Moves emitted
  (not vacuous).
- Ack auth fuzz: 2000 attempts, mixed sources/tokens/domains
  on a prod-epoch clock; success only for operator + correct
  token; granted lockout sum never exceeds the cap;
  failure counter exact.
- Stub-gate fuzz: 400 random verdicts; cap invariant on every
  emitted Move.

## Hand-mutation results

32 hand mutants applied one at a time to a /tmp copy of
`patrol_os/` + this test file (repo untouched by the harness),
each run against `test_cycle5_governor.py` only:
magnitude-cap-removed, vyaw-cap-swap, fresh-strict-lt,
fresh-future-ok, intent-ttl-removed, heartbeat-stale-removed,
geofence-ge, shrink-no-body, shrink-no-stopping,
shrink-no-latency, battery-critical-lt, battery-return-lt,
ack-window-prune-lt, ack-cap-ignored, lockout-renew,
cap-window-prune-lt, graded-damp-early, estop-damps-moving,
ack-during-steps, deadman-removed, latched-tick-return-removed,
20hz-gate-removed, brain-sit-gt, coast-le, ack-source-removed,
move-stored-in-latch, gate-scale-validation-removed,
latency-validation-removed, lockout-expiry-le,
success-no-reset-grants, expiry-clears-all-failures,
step-order-swap.

**32/32 killed, 0 survived** against the final 55-test file.
Honest note: first pass was 31/32 — latched-tick-return-removed
survived as near-equivalent (intent is always cleared before
latching, so the fall-through only spammed battery alerts);
the inert-latched-tick pin above was added to kill it, then
the full mutant set was re-run: 32/32.

## Verification (exact counts, as observed)

- `test_cycle5_governor`: **55 tests OK**.
- Related governor set (cycle5 + cycle4_ack +
  adversarial_governor + cycle4_gate + state_machine_exhaustive
  + reviewer_cycle4 + patrol_os_v0 + faults_v1 +
  legacy_hardening): **233 tests OK** (run before the final
  inert-tick pin was added; that pin is in the 55 above).
- Full root discover at that point: **592 tests OK** — includes
  concurrent lanes' in-flight test files, so not a Lane-A-only
  number; coordinator should re-verify at close. (A later
  re-run attempt hit a transient `IndentationError` in
  `patrol_os/nav2_bridge.py` line 977 from a concurrent lane's
  in-flight edit — not a Lane A file; left untouched.)

## Residuals / honest limits

- Gate-verdict and latency fixes are fault-injection defence;
  no evidence the real gate misbehaves this way, and nothing
  here is proven on a real Air.
- Battery has no hysteresis by design-as-built; if oscillation
  around 30% matters on hardware (voltage sag under load),
  that is a policy change, not pinned as correct — only as
  current behaviour. Same for 150% battery reading as full.
- Turn-in-place near the fence relies on the 0.30 m body
  extent ESTIMATE; unmeasured on the real dog.
- Backwards/mixed clock-domain ack semantics remain as pinned
  above; transport must still construct source server-side and
  never hold the ack token (Cycle 4 residual, unchanged).
- Mutation coverage is 32 hand-picked mutants in the areas
  named, not exhaustive mutation of the 1700-line governor;
  AuditLog internals were out of this lane's scope.

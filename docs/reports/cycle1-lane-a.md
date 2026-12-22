# Deep Cycle 1 Lane A — Adversarial governor testing

Mock/sim only. No hardware, no spending, nothing outside
`~/workspace/go2-air-patrol` except `/tmp` scratch (probe + mutant
copies). Stdlib `unittest` + seeded `random` only; no new deps.

Deliverable: `test_adversarial_governor.py` — **42 tests, all pass**
(`python3 -m unittest test_adversarial_governor`, ~0.3 s).
Invariants asserted on every emitted Move (incremental checker in
fuzz/concurrent tests): finite, |vx|/|vy| ≤ 0.6, diagonal
hypot(vx,vy) ≤ 0.6, |vyaw| ≤ 0.8; no Move on stale/future
heartbeat/voxel/(geofenced) pose; Damp never while moving; audit
chain verifies.

## What was attacked

- Velocities: random property stream (300 samples, scales to 1e300),
  exact caps, diagonal, NaN/±inf/1e308/subnormal/bool/str/None/complex.
- Timestamps: exact staleness boundaries (age == limit fresh,
  limit+1 ms stale) for heartbeat 300 ms / voxel 500 ms / pose
  500 ms; future, NaN, inf, string, bool timestamps; clock
  backwards/equal/huge jump; 20 Hz gate at 49 ms vs 50 ms; intent
  spam ×1000 at one instant.
- Geometry: pose on edge/corner, margin boundary, drift-shrink
  boundary (drift 0.40 held / 0.39 moves at 0.5 m from edge),
  negative/NaN/inf/string drift, NaN/inf/string pose, tiny/huge/
  concave/reversed fences, degenerate fence config (0–2 points,
  bowtie, NaN/inf/string vertices).
- Token/intent abuse: wrong/empty/None/int/case/whitespace tokens
  for move/stand/trick, tunnel source for every kind, unknown/case-
  variant kinds, non-intent objects, strict-bool deadman/dashboard/
  pose-trusted (`"false"`, `1`, `[True]`).
- Damp/graded stop: double ESTOP, stop spam ×50, exact step timing
  (BalanceStand 0.1 s, StandDown 2.1 s, Damp 2.6 s, none early),
  deadman release while moving, yaw-only ESTOP.
- Obstacle: reverse/strafe/diagonal/rotate-in-place into walls,
  stop-distance boundary exact, slow-scale magnitude, corridor
  half-width, malformed/NaN/inf/out-of-band voxels, gate config abuse.
- Nav2 bridge: NaN/inf/string/bool stamps, stale/future boundaries
  (0.500/0.501 s, −0.050/−0.051 s), malformed dict/None/bool cmd_vel,
  spam ×500, pre-clamp reporting.
- Battery: NaN/inf/string/None pct, threshold boundaries 30/15,
  inverted/NaN threshold config.
- Concurrency: 4 attacker threads × 300 ops (move/stop/stand/trick/
  bogus, bad tokens, tunnel, ESTOP, ack, tick) — invariants + audit.
- Seeded operation-stream fuzz: 3 seeds × 500 random ops across all
  inputs above, invariant check after every op.

## Bugs found by probing (all reproduced before fixing) and fixes

All fixes minimal, in `patrol_os/governor.py`, `obstacle.py`,
`nav2_bridge.py`; caps/safety never weakened. Each has a regression
test in the new file.

1. **Diagonal speed 0.85 m/s.** Governor capped per-axis only:
   vx=vy=9 emitted Move(0.6, 0.6, 0.8). Nav2 pre-clamped magnitude,
   direct brain intents did not. Fix: magnitude cap in tick
   (concurrent lane landed the same fix in governor + patrol_air).
2. **Stand/trick bypassed token and ESTOP latch.** No token required;
   after ESTOP+Damp, `stand` re-stood the dog and `trick` executed;
   trick also ran during graded stop. Fix: actuating kinds
   (move/stand/trick) require token; stand/trick only from clean
   IDLE standstill (merged with concurrent lane's `_is_moving`
   guard). Stop/sit remain tokenless (anyone can always stop).
3. **Future timestamps = eternal freshness.** `heartbeat(1e9)` /
   future voxel/pose times passed `age > limit` forever; dog moved
   at t=10/100/1000 with no real heartbeat. Fix: `_fresh()` requires
   finite and 0 ≤ age ≤ limit for heartbeat/voxel/pose.
4. **Frozen pose authorized motion forever.** `_pose_t` was never
   checked; pose inside fence at t=0 + fresh heartbeat/voxel moved
   at t=3600. Fix: `POSE_STALE_S=0.500` enforced when a geofence is
   set (stop + clear intent, like voxel stale). Real pose rate on
   Air is UNKNOWN — see below.
5. **Reverse/strafe/rotate into obstacles was "clear".** Gate looked
   only at front corridor regardless of motion direction. Fix:
   direction-aware corridor (`velocity=` param; pure rotation =
   omni-directional). Forward behavior unchanged.
6. **Malformed intent crashed submit.** `vx="fast"` raised ValueError
   in the audit f-string. Fix: unknown kinds/non-intents rejected;
   malformed velocities sanitized to zero via `_cap` (merged design);
   missing attrs guarded.
7. **Empty motion token matched default intent token.** Governor
   configured `motion_token=""` accepted `Intent(token="")`. Fix:
   non-empty string token required at construction.
8. **Double ESTOP damped early; stop spam reset graded timers.**
   First stop zeroed `_speed`, so second ESTOP saw "standstill" and
   damped immediately; repeated `request_stop` deferred Damp
   indefinitely. Fix: stop-in-progress guard (no early Damp, no
   timer reset). Also defined `STOP_COAST_S=0.5` (concurrent lane
   referenced it undefined — every stop raised NameError) and record
   `_yaw_rate` on Move.
9. **NaN sailing through comparisons:** NaN tick clock emitted Move;
   NaN battery read as full; NaN Nav2 stamp accepted as fresh;
   negative drift widened the shrunk fence; `"false"` deadman read
   as held. Fixes: non-finite tick stops; non-finite battery =
   critical; stamp/clock validated in bridge; drift sanitized
   (invalid → inf); strict `is True` booleans.
10. **Degenerate geofence config:** `geofence=[]` silently meant
    "no fence"; bowtie fences authorized even-odd lobes. Fix:
    validate at construction (≥3 finite vertices, no
    self-intersection); `None` remains the explicit no-fence.
11. **Obstacle gate config abuse:** negative latency/brake shrank
    stop distance (brake=0 → ZeroDivision). Fix: validate params.
12. **Locking:** only `tick` held the lock; submit/ack/stop raced it.
    Fix: `RLock` around public mutators (merged with concurrent
    lane's ack-refusal-while-fallen/disconnected, kept).

## Mutation testing

Harness in `/tmp` (copies only, originals never mutated): 39
hand-written mutants across governor/obstacle/nav2_bridge —
constant bumps (MAX_SPEED/TURN, staleness limits, MOVE_HZ),
removed checks (deadman/token/tunnel/ack/pose-trusted/stand/trick
guards, freshness, diagonal cap, stop-in-progress), boundary flips
(`<=`→`<`, margin→0, drift sign, polygon invert, Damp-early,
graded-Damp-due 2.6→0.15), audit hash omitting detail, obstacle
direction/scale/corridor mutants, Nav2 stamp/pre-clamp mutants.
Each mutant run against baseline root modules + adversarial file
(110 tests); a mutant counts killed only by *new* failures vs base.

- **Round 1: 34/39 killed.** Survivors: MAX_TURN, HEARTBEAT_STALE,
  VOXEL_STALE, POSE_STALE, MOVE_HZ constant bumps — tests imported
  the constants, so boundaries moved with the mutant. Three more
  (graded-Damp timing, needs_ack, Nav2 pre-clamp) were only
  "killed" by a concurrent lane's unrelated `patrol_air` edit
  landing mid-run — treated as survivors.
- **New tests added for every survivor that matters:**
  spec-constants pinned to literals (0.6/0.8/20 Hz/0.300/0.500/
  0.500), exact graded-stop step timing, needs_ack-alone white-box
  block, Nav2 pre-clamp stats/alert (linear-only over-cap, since
  yaw clamp masked it).
- **Round 2: 39/39 killed**, each by a specific adversarial or
  pre-existing test (mutant 38 re-verified individually after the
  test fix). Caveat: concurrent lanes were editing the workspace
  during both runs (see below), which polluted some kill credits
  with unrelated failures; the per-mutant specific failures were
  checked by name.

## Test counts

- Baseline at lane start: 68 root + 8 tools + 5 bench = 81, all pass.
- `test_adversarial_governor`: **42/42 pass**.
- Root baseline modules + adversarial (110 tests): 107 pass,
  3 failures — all from concurrent lanes' in-flight edits, not this
  lane (verified by file mtimes; each passed at lane start and
  after this lane's fixes, before those edits):
  - `test_speed_caps` (legacy): concurrent diagonal fix in
    `patrol_air.py` (01:48) vs old (0.6, 0.6, 0.8) expectation.
  - `test_fall_human_reset`: concurrent ack-refusal while still
    fallen vs old ack-clears-anyway expectation. The new behavior
    is safer; test needs updating by its owner/coordinator.
  - `test_route_completes_with_tag_resets` + bench
    `test_soak_mock_passes`: concurrent `follower.py` edit (01:49).
- Tools: 8/8 pass. Bench: 4/5 (soak, above).
- Full root `discover` also picks up other lanes' new files
  (`test_state_machine_exhaustive.py`, `test_monte_carlo.py`);
  exhaustive file was still running >40 s when checked — not run
  to completion by this lane.

## Still UNKNOWN / not fixed (by design or out of scope)

- Real pose/voxel/heartbeat rates, Move halt/coast time, and
  standstill detection on a sealed Go2 Air: `POSE_STALE_S` and
  `STOP_COAST_S` (both 0.5 s) are assumptions until T0–T11.
- Heartbeat-stale retains the intent: heartbeat resuming alone
  (no fresh intent) resumes motion. Same for ack after
  geofence/link hold. Consistent with brain-dead-sit design, but
  resume semantics are a coordinator decision — not changed.
- `acknowledge()` and BodyD `estop()` while crashed have no token;
  ack is a trusted-dashboard API and estop-forwarding while crashed
  is arguably safety-positive. Not changed.
- Audit chain: deleting *trailing* entries still verifies (no
  external head/length commitment). Tamper/delete-middle/reorder
  are detected.
- Audit/alert lists grow unbounded under intent spam (memory DoS);
  no rate limit on submit. Move emission is still 20 Hz gated.
- Obstacle slow-scale does not scale vyaw; z-band and corridor
  half-width are unmeasured on Air voxel data.
- Self-intersection check is proper-crossing only; collinear
  overlapping fence edges are not rejected (pose checks still fail
  closed via margin in tested degenerate cases).
- Governor state label stays MOVING after voxel/pose-stale stops
  (commands are stopped; label is cosmetic but could mislead a
  dashboard).

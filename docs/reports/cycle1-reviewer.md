# Deep Cycle 1 REVIEWER — adversarial review of Lanes A/B/C/D

Mock/sim only. No hardware, no spend, nothing outside
`~/workspace/go2-air-patrol` except `/tmp` probes. Caps 0.6/0.8 and
governor sole egress untouched; every fix below only tightens.
CLAIMS/DECISIONS/ROADMAP/budget not edited (coordinator owns).

Verdict: lanes did real work and their headline numbers reproduce,
but the merged tree still had breakable invariants none of them
owned. Five bug classes found by my own probes are fixed +
regression-tested; the rest are ranked unresolved below. Do not
read "165 tests green" (pre-review) as "governor proven": the
invariant sets in A/C did not include posture-after-restart,
adapter send failure, object aliasing, or intent age.

## 1. Suite re-run (real counts)

Pre-review tree, re-run by me:

- Root `unittest discover`: **152 tests OK** (adversarial 42,
  state-machine exhaustive 11, monte-carlo 11, legacy hardening 20,
  faults 14, nav2 11, patrol_air 8, patrol_os_v0 21,
  perception/behaviors 14), ~7 s. BFS printed 1,368 abstract
  states / 47,880 transitions / frontier 0, as Lane C claimed.
- Tools: **8 OK**. Bench: **5 OK**. Total **165/165**.
- MC spot-check: `tools/monte_carlo.py --runs 800` reproduces
  scenario split and zero cap violations (~18 s). Full 8,000 not
  re-run; JSON has no code hash, so which exact governor tree
  produced it is unverifiable after the fact (see §5).

Post-fix tree: root **159 OK** (152 + 7 reviewer regressions),
tools 8, bench 5 = **172/172**. BFS now 1,272 states / 44,520
transitions / frontier 0 / 0 violations / 1,262 recovery probes —
space shrank because ack→Move-with-unknown-posture states became
unreachable; Lane C's count guards lowered with an explicit
comment, not silently.

Concurrent A/C merge check: `governor.py` compiles, no duplicate
definitions, diagonal magnitude cap + `_is_moving` + ack-refusal +
`STOP_COAST_S` definition all coexist; `patrol_air.cap_velocity`
has the vector cap; follower token path passes sim. Merge is
mechanically clean. Semantically, the gaps below sit exactly on
lane boundaries (C's posture model × A's ack, C's stale-intent
principle × heartbeat path nobody owned).

## 2. Findings, ranked

Severity = worst credible outcome if this code ever drove a real
dog as-is. Evidence = my probe (`/tmp/probe_reviewer.py`, P-numbers)
unless noted. All probes run against the pre-fix tree.

### Fixed by reviewer (minimal fix + `test_reviewer_cycle1.py`, 7 tests)

1. **HIGH — Move after restart/link-loss ack with posture unknown.**
   P1/P2: move → crash → restart → ack → fresh move intent emitted
   `Move` with no stand; same after link loss/reconnect/ack.
   `_standing` survived restart and link loss, so Lane C's
   damped-posture fix did not cover the two paths where posture is
   genuinely unknown (dog may have sat/damped/fallen unobserved).
   Three pre-existing tests encoded ack→Move as expected; updated
   to ack→stand→Move. Fix: `_standing=False` on restart and on
   link-loss entry; `acknowledge()` now issues a real `StopMove`
   when motion was unconfirmed (ack is only reachable connected +
   not fallen), so stand waits out the coast instead of trusting
   the ack as standstill proof. **Resolved.**
2. **HIGH — Adapter send failure crashed the safety machine.**
   P7: raising adapter propagated out of `tick`/`estop`; state
   left `MOVING`, `needs_ack=False`, no graded steps. On the real
   WebRTC path send failures are expected, not exceptional. Fix:
   `_port_call` wrapper — failures audited as `port-error`, ESTOP
   still latches, graded steps still scheduled, failed Move drops
   intent and does not claim MOVING, failed StopMove leaves
   `_unconfirmed_motion=True`. **Resolved** (mock behaviour
   unchanged; BFS still 0 violations).
3. **MED — ObstacleGate fail-open on NaN speed.** P5:
   `evaluate(wall, nan)` returned `("clear", 1.0, …)` (NaN
   comparisons are False); string velocity raised `TypeError`.
   Governor sanitizes, but the gate is a safety component and must
   fail closed standalone. Fix: non-finite/non-numeric speed →
   `stop_distance=inf` → stop; malformed velocity → omni check.
   **Resolved.**
4. **MED — Intent/pose/voxel aliasing.** P3: mutating a submitted
   `Intent` (token→wrong, source→tunnel, vx 0.1→0.6) after submit
   rewrote the stored intent unchecked; P4: mutating the delivered
   `Pose` moved the geofence pose with no new timestamp. Fix:
   snapshot copies on submit/update. **Resolved.**
5. **MED — Port-state type abuse.** P24: `connected="false"`
   (truthy string) allowed Move; Lane A's strict-bool work covered
   deadman/dashboard/pose-trusted but not adapter state. Fix:
   connected must be exactly `True`, fallen exactly `False`,
   else LINK_LOST/FAULT. **Resolved.**

### Unresolved (coordinator decisions / next cycle)

6. **HIGH — Heartbeat-stale retains intent; intent age unbounded.**
   P8: heartbeat outage → StopMove; heartbeat-only resume (no
   fresh intent) re-emits the old velocity. Worse, submit once +
   heartbeat/voxel/pose refresh only → still `Move` at t=3600 s.
   There is no intent TTL, so a brain whose planner died but whose
   heartbeat thread lives drives forever at the last velocity.
   This contradicts Lane C's own stale-intent principle (fixed for
   ack paths, left here) and is asymmetric with voxel/pose-stale,
   which clear intent. Recommend: clear intent on heartbeat-stale
   (fresh intent required, follower already resubmits per tick)
   and/or intent TTL ~1 s. Not changed by me: A/C both flagged
   resume semantics as a coordinator decision. **Unresolved.**
7. **HIGH — Geofence has no stopping term and no body extent.**
   Lane B #5 plus P15: centre at x=2.85 in fence x≤3, drift 0 →
   Move allowed while the nose (~0.30 m assumed) is already
   outside the fence. Allowance is `drift+0.10` vs stopping travel
   at cap 0.24 m (placeholder command latency/brake) to 0.42 m
   (Lane D command 0.20/brake 0.6), before pose latency.
   **Unresolved** — recommendation §6.
8. **HIGH — Fresh-but-empty voxel frames (Lane B #1) still
   invisible.** Timestamp freshness is the only stream check;
   `update_voxels([], now)` is indistinguishable from a clear
   room. No plausibility/sequence/point-count check exists.
   **Unresolved**, correctly ranked #1 by Lane B.
9. **MED — Trick has no whitelist; stand gate is partial.** P6:
   `Intent("trick", trick="FrontFlip", token)` actuates; legacy
   `patrol_air` whitelists hello/stretch, governor passes any
   string to the adapter. Stand also actuates with battery 20%
   (below return), no heartbeat, no voxels, pose outside fence.
   Stand-as-recovery may justify some of that; trick does not.
   Recommend whitelist = legacy set until Air trick availability
   is measured. Not changed: Lane A tests use trick="jump"/"j" as
   valid, so this is a semantics decision. **Unresolved.**
10. **MED — Token/source are self-declared; defaults fail open.**
    P20/P21: `source="Tunnel"` (capital) with the repo-published
    default token `"local-only"` moves; any in-process caller can
    label itself `brain`. `BodyD(adapter)` defaults to no geofence
    (pose-stale then unchecked). In-process API is not a security
    boundary — fine if stated, but CLAIMS "tunnel/bad-token
    intents rejected" overstates it. Recommend: warn/refuse
    default token outside sim, require explicit geofence or
    explicit `geofence=None` acknowledgement at deployment wiring.
    **Unresolved.**
11. **MED — `STOP_COAST_S=0.5` vs claimed ~1 s Move decay.** P10:
    ESTOP at StopMove+0.51 s Damps immediately; stand actuates at
    +0.51 s. If StopMove was delivered, halt is claimed crisp; if
    it was lost, decay carries the dog ~1 s (Lane D) and Damp/
    StandUp lands on a still-moving dog. 0.5 s is an unmeasured
    assumption sitting under "never Damp a moving dog".
    **Unresolved** — recommendation §6.
12. **MED — Tunnel-labelled stop is rejected.** P28: moving dog +
    `Intent("stop", source="tunnel")` → rejected, dog keeps
    moving until heartbeat-stale. Lane A report says "anyone can
    always stop"; its own test asserts tunnel stop/sit rejection.
    If tunnel is ever the remote-operator path, the remote user
    cannot stop the dog. Compromise: allow tunnel `hold`
    (StopMove only, no graded Damp DoS). **Unresolved.**
13. **MED — Dashboard disconnect does not latch; deadman does.**
    P9: supervised dashboard loss → graded stop → IDLE, no ack;
    reconnect + stand + move with no human reset. Deadman release
    → ESTOP + ack. Supervisor-presence loss being weaker than
    deadman release is inconsistent. Also deadman release during
    a heartbeat outage latches ESTOP on resume via the coast
    window even though the governor already stopped the dog.
    **Unresolved.**
14. **MED — Audit/alert growth in normal operation, not just
    spam.** Obstacle-blocked + brain resubmitting (follower does)
    = StopMove + alert + 2 audit entries every tick, 20 Hz,
    unbounded lists, SQLite commit per audit entry. 200k-voxel
    tick measured 89 ms (P23) — over the 50 ms tick budget before
    decode; tick-thread starvation delays heartbeat checks.
    Recommend alert/audit rate-limiting or edge-triggering, voxel
    count cap/downsample before gate. **Unresolved.**
15. **MED — Config validation stops at sign checks.** P5/P22:
    `ObstacleGate(0,0,1e9,0)` → stop distance ~0 accepted;
    battery thresholds 0/0 → patrol at 1% accepted. Lane A
    rejected negative/NaN config; arbitrarily unsafe positive
    config still passes. Recommend floors tied to placeholder
    policy. **Unresolved.**
16. **LOW/MED — Gate geometry assumptions.** P12: voxel at
    longitudinal ≤0.05 m is excluded (point-blank blind zone —
    safe only if frame origin is body centre, which is
    undocumented); nearest is radial distance, so a voxel at
    (0.60, 0.35) reads 0.69 m and only slows; slow scale does not
    scale vyaw (known); corridor half-width fixed 0.35 m at all
    speeds/yaw rates. **Unresolved.**
17. **LOW — Clock and ack edges.** Forward clock jump during
    graded stop fires BalanceStand+StandDown+Damp in one tick
    (P11); governor `now` monotonic requirement is documented in
    Lane C's report, not in the governor API. Ack succeeds while
    still outside fence / pose untrusted (P13), then re-HELDs on
    next move — ack checks fall/link/steps only. Battery-critical
    while HELD never sits (P30). Crashed BodyD still accepts
    deadman/dashboard/pose-trusted mutations that persist through
    restart (P14). Zero-velocity Move sets state MOVING (P26).
    **Unresolved**, individually minor.

## 3. Diagonal clamp, pose-stale, direction gate, ack (asked items)

- Diagonal clamp: correct post-merge in governor and legacy;
  diagonal + obstacle slow still caps magnitude and leaves vyaw
  at 0.8 (P31) — caps hold, yaw-in-slow-zone is the residual.
- Pose-stale: enforced only when a geofence is set; default
  BodyD has none (finding 10). Stand/trick ignore pose staleness.
- Direction-aware gate: covers reverse/strafe/rotate (Lane B
  geometry probes reproduce directionally); residuals in 16.
- Ack semantics: refused while fallen/disconnected/steps pending
  (good), succeeds while geofence/pose condition persists (17),
  now closes unconfirmed motion with a real StopMove (fix 1).
- Heartbeat-resume: finding 6, the worst unresolved semantics.

## 4. Docs audit — claims stronger than evidence

- **CLAIMS.md** (stale, coordinator-owned, but currently
  misleading): header 81/81 predates Cycle 1; "caps Move at
  0.6" was false for diagonal until Lane A/B found 0.85 m/s;
  "only Move emitter" ignores legacy direct egress history and
  the unreachable-but-present `WebRTCRobot` sport code below its
  refusal raise; "tunnel/bad-token rejected" (finding 10);
  "graded stop never Damps a moving dog" rests on unmeasured
  coast/bookkeeping, and pure-turn Damp existed pre-cycle;
  "heartbeat stale stops" omits retained-intent resume;
  "geofence breach → hold" omits centre/nose excursion before
  breach triggers; "audit verifies" omits trailing-deletion
  (Lane A disclosed) and 2-decimal audit precision; "fall →
  FAULT" reads as capability while the ledger's own correction
  admits no fallen signal exists on the Air; dashboard
  "screenshot-verified" is mock tiles, not function.
- **Lane A**: "invariants on every emitted Move" is true of its
  invariant set, which excluded posture-after-restart, adapter
  failure, aliasing, intent age, stand/trick conditions beyond
  its list. Mutation 39/39 is hand-written mutants by the test
  author, kill credit admittedly polluted by concurrent edits,
  and constant-pin tests make several kills near-tautological.
  "Anyone can always stop" is false for tunnel-labelled stop.
- **Lane B**: percentages without confidence intervals (empty-
  frame 45.4% n=621 is ±3.9 pp; pop-in <0.5 m 66% n=220 is
  ±6.2 pp); "sim tracks analytic within 0.01 m" is the same
  formula agreeing with itself, with sensitivity probes at
  voxel_hz=50/phase 0 removing frame phase; "never halt" means
  within an 8 s/4.8 m window cap; route excursion worst 1.005 m
  is the break cap, so worst/mean are truncated, not measured.
- **Lane C**: "exhaustive" is over an abstraction — input buckets
  excluded from the dedup key, discrete dt alphabet, no clock
  jumps, no adapter exceptions, no aliasing, strict config only,
  posture derived from emissions (which is why restart posture
  was invisible). Fixpoint is real but scoped; title oversells.
- **Lane D**: "converged" oversells provenance (see §5).

## 5. Lane B methodology + Lane D source quality

Lane B flaws, by direction of bias:

- *Flatters the gate*: voxel points exact/continuous (no 0.05 m
  quantization, noise, false positives, z-band misses, ghosting);
  cluster margin measured to cluster centre, not surface
  (~+0.1 m); tag fixes perfect; pose fed at 20 Hz in route runs;
  governor tick exactly 20 Hz, no jitter; brain resubmits every
  tick so StopMove retransmits automatically while brain lives;
  sensitivity probes remove frame phase.
- *Dooms the gate*: halt-persist weighted 50% despite Lane D's
  claimed ~1 s decay; packet drop iid up to p=0.5 (correlated
  burst loss, the realistic mode, unmodelled — iid at 20 Hz
  almost never starves refresh, so dropout tails are driven by
  the single-shot-stop corner); empty-frame dropout assumed in
  17.5% of obstacle runs with no evidence it occurs; voxel
  delivery timestamped at arrival, so stale rule cannot see
  sensor latency; wall clearance is an infinite plane while wall
  points are finite (angled approaches can "collide" beside the
  wall end); decay modelled as full-velocity persist then brake,
  not the claimed ramp.
- *Neutral but limiting*: distributions are chosen sweeps, not
  priors (disclosed); single seed; no CIs; voxel_hz sampled
  independently of sensor_latency (physically inconsistent
  combos included); route completion judged on estimated pose
  and HELD breaks the run with no ack recovery, understating
  completion; body is a 0.30 m circle (rotating elongated body
  sweeps more); obstacles static (no closing-speed person);
  yaw rate instant, target velocity fixed in world frame at
  delivery. Break-even algebra is the durable output; fractions
  are conditional illustrations. Lane B mostly says this — the
  headline table format invites quoting them as probabilities
  anyway.

Lane D source quality: directionally the best research in the
cycle, but "≥2 independent sources" is asserted, not shown.
Dinno docs/tutorial are one author; GRID/Cerulion/legion1581
docs may all echo the same SDK-wiki lineage (legion1581 is the
audited code's own author, not independent of it); Cerulion used
no hardware; the measured paper is via a mirror with stripped
table headers and column assignment guessed; PawAI ghosting and
voxel rates are single-unit Pro blog data; Cyberwave page
contains a known false claim (ultrasonic) yet is used for
architecture; avoidance-not-filtering rests on a GitHub issue +
vendor routing docs + API shape. Almost everything is Pro/EDU/
unspecified firmware extrapolated to a sealed Air. Labels
CLAIMED/UNKNOWN are honest; "converged" in the verdict is one
notch stronger than the provenance supports. Two internal
inconsistencies: brake 0.6 is not the conservative end of its own
source (0.5–1.0 s decel from ~0.5 m/s ⇒ 0.5–1.0 m/s², worst 0.5);
command 0.20 rounds down its own sum (0.15 gait + 0.05 tick +
~0.01 RTT ≈ 0.21); sensor 0.30 allows zero dropped frames at
5 Hz walking.

## 6. Recommendation: apply placeholders + geofence term now?

**Apply now, sim-only, as one coordinator change with MC re-run —
but not exactly as written.** Reasoning: the real adapter refuses
motion, so defaults today only affect sim/tests/planning;
deferring leaves known-indefensible numbers in code for a future
lane to copy onto hardware. Applying is strictly more
conservative (stop distance at cap 0.66 → 0.90 m). Caveats that
must ride along:

1. Lane D placeholders are point estimates, so if they are
   exactly true the margin is still exactly zero at pop-in
   (verified: stop 0.90 = travel 0.60 + nose 0.30). Placeholders
   move the zero point; they do not create slack. Create slack
   explicitly: brake 0.5 (source worst) instead of 0.6
   (stop 0.96 m), or base margin 0.30 → 0.40 (stop 1.00 m).
   Expect slow zone ~2 m and more nuisance stops in sim; that
   is the honest price, measure it in the MC re-run.
2. Geofence shrink += stopping term, speed-aware:
   `drift + 0.10 + body_extent + v·(pose_L + command_L) +
   v²/(2·brake)`, v = commanded intent speed magnitude (not
   current speed — acceleration toward the fence counts),
   body_extent 0.30 m if the fence is a property line for the
   whole dog (coordinator must decide centre-vs-body semantics;
   Lane B measured centre excursion only). At cap with Lane D
   numbers that is drift + ~0.82 m: standard 1.0 m-inset routes
   barely survive, 0.4 m boundary routes correctly die until
   drift reporting is proven conservative. HELD+ack on breach
   makes over-shrink an availability cost, not a safety one.
3. Raise `STOP_COAST_S` 0.5 → 1.0 in the same package (claimed
   decay), accepting more deadman-release ESTOP latching within
   1 s after a stop; or decouple deadman latch from coast.
   Keep `VOXEL_STALE_S=0.5` and `POSE_STALE_S=0.5` — do not
   loosen either before T4/T5 inter-arrival data.
4. Same change must update CLAIMS, Lane B JSON (re-run 8,000,
   record code hash in JSON), and the placeholder-pinned tests
   (`test_monte_carlo` stop-distance assertion). Until T4/T7
   measurements replace them, every number remains CLAIMED.

Defer only the egress re-route through `obstacles_avoid` Move
(Lane D option 2): unknown decay, forward-only, fights route
following — needs its own T-step series, not a defaults change.

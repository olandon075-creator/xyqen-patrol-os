# Deep Cycle 5 — closing (verified 2026-12-21 04:43 EST run)

SIM/MOCK ONLY. Nothing proven on a real Go2 Air. Caps 0.6/0.8
unchanged (`MAX_SPEED, MAX_TURN = 0.6, 0.8`); RealWebRTCAdapter
still refuses motion; no spend/root/flash/signups.

Closing code fixes were already in the working tree when the
04:43 EST run started (uncommitted, no closing report); this run
verified them independently rather than re-deriving them:
reviewer file 31/31 plain pins (17 former expected-failures now
pass as regression pins, decorators removed), cycle5 lane files
55+11+26+36+27 green, full root discover 671 OK.

Reviewer breaks fixed (see cycle5-reviewer.md for repros):
- P1 gate params validated in stop_distance/evaluate (mutated
  latency/brake/margin/NaN can no longer collapse stop distance);
  Nav2 cancel floor arms on external resumable stops, future- and
  stale-stamped zeros (floor = max(stamp, arrival estimate));
  perception watchdog wired stop-only into BodyD (optional policy,
  latest-frame only, no queue) together with confirm-horizon fix
  — B1 not shipped without B2. Zero is still not ESTOP: a publisher
  generating fresh post-cancel stamps resumes by design.
- P2 presentation budget on new Nav2 stamps (seen-set eviction no
  longer ~0.1 s of junk); stamp-representation normalisation
  (Twist dict stamp, header.stamp); MC margin-censor dead code
  removed and collision definition (centre-disc, ±0.10 m points,
  no person radius, 50 ms sampling) travels with fractions; MC
  inputs bounded (voxel_hz/max_t/frame_phase, unknown keys
  rejected, runs not silently truncated); ack-failure storage
  bounded (no quadratic flood); perception backend type allowlist,
  simulate_approach dt/max_t validated, held-stop downgrade.
- P3 exact-type/coercion at egress (evil float subclass, hostile
  repr); thermal planning corrected (high-bar75 full-duty sun
  ≤~11 °C, 25 °C is centre-bar ceiling; solar coupling
  inconsistency flagged for bench); voxel span back to counted
  ~5–7 Hz (DeepWiki derivative not counted), AES retrieval
  caveat kept; queue-depth-1 qualifier; ops-test hardening pins.

Residuals, not hidden: perception producer/camera/model still
unwired (watchdog only holds); slow/alert scaling not wired into
intents; in-process trust boundary (whoever controls `now`/source
controls expiry/auth); coherent-partial + pop-in sim collision
fractions remain the worst modes; every placeholder (latency,
brake, voxel rate, drift, fps) unmeasured until T5/T7/bench.

## Closing-5b (independent re-review, same run)
Reviewer 5b attacked the closing fixes: 20 probes, 11 breaks.
Worst: perception watchdog/stop hold was one-shot — resubmitted
move drove blind. All 11 fixed + pins plain (`test_reviewer_
cycle5b.py`): perception gates move intents while stale/absent/
stop (fresh non-stop frame resumes; slow/alert don't gate),
future frame_t stored as absent, crashing decide()/mutated
stale_s/string detections read blind; gate plausibility bounds
(sensor/command ≥0.05 s, base ≥0.10 m, brake ≤2.0 m/s²) +
deleted-attr fail-closed; Nav2 floor arms on stale zeros too
and always inflates to arrival+offset-bound (legit step-back
resume now ~3.75 s bounded, pin updated; zero samples may teach
offset, blocked-latch learning exempt as reset discards it);
budget-overflow presentations poison stamps at/below their max
until crossed or human reset (availability cost, fail closed).
Suite after 5b: root 691 OK, total 744 (formula in cycle-5.md).

## Closing-5c (second re-review)
17 probes, 8 breaks, all fixed (`test_reviewer_cycle5c.py`):
zero-taught offset no longer lets delayed pre-cancel nonzero
drive (below-floor nonzero dropped after rebase; floor epoch
ends only on accepted unblocked move; floor survives bridge
reset and re-arms; below-floor learner evidence discarded);
perception params validated in decide() (conf/confirm/zones
mutation reads blind), stale horizon can only shrink from
configured, trick gated like move while perception blocked
(stand = recovery carve-out); gate int params validated,
deleted attrs fail closed in evaluate(). Legit zero-stream
resume now waits for stamps to cross the cancel floor —
indistinguishable from delayed stream, safety>availability.
Suite: root 708 OK, total 761.

## Closing-5d (third re-review)
17 probes, 9 breaks, all fixed (`test_reviewer_cycle5d.py`):
cancel epoch ends only on actual MOVING (soft-stopped accepted
move keeps floor; guards key on floor, not kind); reset(NaN)
cannot leave floor_offset at a discarded learned offset;
perception + gate configured-value capture — post-construction
mutation may only tighten (conf/confirm/zones/bbox/stale, gate
latency/brake/base/int frames), in-range loosening reads blind/
stop; sit gated like trick while perception blocked (stand
remains recovery carve-out). Suite: root 725 OK, total 778.

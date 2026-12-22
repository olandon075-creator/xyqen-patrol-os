# Deep Cycle 2 Lane A — fresh-but-empty / ghosting voxel mitigation

Scope owned: `patrol_os/obstacle.py`, `test_cycle2_voxel.py`, this
report. Governor read-only; no commit. Sim/mock only, no motion claim,
caps 0.6/0.8 untouched (they live in the governor).

## Attack summary (Cycle 1 #1 residual risk)

Before: `ObstacleGate.evaluate()` was stateless. A fresh-but-empty
frame (passes the governor's 500 ms staleness rule, contains nothing)
returned `("clear", 1.0, None)` at any speed, even one frame after a
wall at 0.4 m. The stale rule cannot see this failure. Same for a
density-collapsed frame, a vanished obstacle, and `None`/malformed
frames at boot; NaN speed with no obstacle in view also cleared.

## Fixes in obstacle.py (API unchanged: evaluate(points, speed, velocity=None))

The gate is now stateful across frames. All thresholds are frame
counts because the governor passes no timestamp; at the claimed
5–7 Hz voxel rate (UNVERIFIED, T4) 3 frames ≈ 0.43–0.60 s,
25 ≈ 3.6–5 s, 100 ≈ 14–20 s. Rescale if T4 measures otherwise.

1. **Frame dedupe.** Governor re-evaluates the same voxel list at
   20 Hz between voxel updates, so evaluate() calls ≠ frames.
   Counters/memory advance only on a new frame (new list object —
   governor copies per `update_voxels` — or changed content
   fingerprint). A strong reference to the last frame prevents
   `id()` reuse after freeing from faking a same-frame (found by a
   failing test: identical ghost frames were being deduped).
2. **Density-collapse detection.** Valid-point count vs a baseline
   that rises toward sustained density (EMA 0.25) and decays
   0.5%/frame. Count < 0.35×baseline (baseline ≥ 8) = collapsed;
   < 0.65× = degraded. An always-empty stream has ~zero baseline
   and is never flagged (open space / sim must not deadlock).
   Collapsed frames never return clear: remembered obstacle sets
   stop/slow; with no memory, speed is capped to 0.15 m/s
   (scale 0.25 at cap) against pop-in.
3. **Occupancy memory with decay.** Near points (≤2.0 m) remembered
   in 0.1 m body-frame cells, TTL 25 frames, capped 4,000 cells.
   Memory is a fallback for missing data only: it overrides when
   the corridor obstacle vanishes, density collapses/degrades, or
   the nearest jumps beyond the slow zone incoherently. A coherent
   frame showing recession is trusted immediately (preserves the
   pre-existing wall-0.4→wall-5.0 clear contract; no hysteresis tax
   on positive evidence).
4. **Clear-confirmation hysteresis.** Vanished near obstacle needs
   3 consecutive coherent absent frames before clear; meanwhile
   creep (scale 0.1), or stop if remembered ≤ base margin (0.30 m).
   Collapsed/degraded frames never confirm a clear.
5. **Bounded decay — no forever-deadlock, no full-speed expiry.**
   Persistent collapse: memory hold 50 frames → creep 50 frames →
   memory dropped, but collapsed data still speed-caps (0.15 m/s)
   until density recovers. Degraded disappearance expires by TTL.
   Expiry can never launch the dog at full speed into a
   possibly-real wall.
6. **Pop-in margin.** Corridor obstacle suddenly inside the slow
   zone after absent/far (appearance delay): stop distance ×1.25
   for 3 frames. Gradual approach is unaffected (slow, not stop).
7. **Ghost never auto-expires.** A currently-reported obstacle is
   indistinguishable from a real wall; 200 frames of wall at
   0.25 m stop 200 times. `diagnostics()` exposes
   `persistent_near_frames`, baseline, collapse streak, memory
   nearest; `reset()` is the operator-ack path.
8. **Fail-closed edges.** `None`/non-iterable frame = collapsed,
   not empty. NaN/non-numeric speed stops even with nothing in
   view, and a stop always carries a numeric nearest (governor
   formats it with `:.2f`). New config params validated like the
   old ones (bool/non-finite/out-of-range rejected).
9. **`snapshot()`/`restore()`** for harnesses that clone governors.

## Governor patch needed (documented, NOT applied — governor not owned)

1. **BFS clone shares the gate as "stateless"**
   (`test_state_machine_exhaustive.py` clone(): "gate/geofence
   shared (stateless / never mutated)"). The gate is stateful now;
   branches leak memory/baseline into each other. The suite still
   passes (extra stops don't violate safety invariants), but the
   abstraction no longer covers gate state and visited-state counts
   may shift. Patch: in `clone()`, after copying governor fields,
   `gov.gate = copy.deepcopy(node.body.governor.gate)` (or
   snapshot/restore), and add gate buckets (collapsed, memory-near,
   clear_streak>0) to `capture_env` if exhaustive coverage of the
   new state is wanted.
2. **Operator reset wiring:** call `self.gate.reset()` in
   `Governor.acknowledge()` and `on_restart()` so a human ack after
   inspecting a ghost/collapse actually clears gate memory;
   otherwise memory survives ack (bounded by decay, but surprising).
3. **Alerting:** governor's obstacle-stop alert prints the
   remembered nearest during a memory hold — accurate enough — but
   collapse/degraded slow-caps are silent. Patch: when
   `gate.diagnostics()["collapsed"]` transitions, `_alert` once
   ("voxel density collapse: speed capped, sensor suspect").
4. **Optional timestamp:** passing `now` to evaluate would let
   thresholds be seconds instead of frames; not required for the
   mitigations above. Also optional: skip re-evaluate when
   `_voxel_t` and intent velocity are unchanged (see perf below).

## Availability cost (measured in tests, frame counts)

- Coherent vanish: clear delayed 3 frames (~0.43–0.60 s claimed
  rate), creeping at 0.06 m/s meanwhile (stop if nose-close).
- Coherent recession: zero delay (immediate clear).
- Fresh-but-empty after near wall: stop up to 50 frames
  (~7–10 s), creep 50 more, then 0.15 m/s cap until density
  recovers. This is the big cost if the wall legitimately left
  and the room is genuinely empty — indistinguishable from dropout
  without another channel (e.g. `range_obstacle[4]`, T5/T9).
- Density collapse with no near memory: speed cut 0.6 → 0.15 m/s
  until density recovers (e.g. driving garage → open yard).
- Pop-in: stop instead of slow for ≤3 frames when an obstacle
  appears inside 1.21 m at cap speed.
- Ghost: patrol stopped until operator reset — deliberate.
- Always-empty stream: zero cost (never flagged).

## Tests

`test_cycle2_voxel.py`: 25 tests, all passing. Covers alternating
empty/full (never clears), slow fade over 30 frames (never clears),
sudden density drop at cap speed, memory expiry bounds (stop →
creep → capped, recovery clears), degraded TTL expiry, ghost
persistence + reset, pop-in vs gradual approach, clear-confirmation
(incl. same-frame re-evaluation not confirming, identical-content
new frames counting), reverse-away creep, malformed/None/NaN,
config abuse, snapshot isolation, and governor integration
(fresh-but-empty frames emit no Move; coherent absence resumes).

Full root suite during this lane: other lanes were landing tests
concurrently (174 → 277 root tests across my runs). Final run:
277 tests, 1 failure, 4 expected failures. The one failure
(`test_legacy_hardening.test_future_and_nan_frame_is_stop`,
`PerceptionPolicy.decide(None, ...)` now stops vs old expectation
of clear) is in `patrol_os/perception.py`, modified by a concurrent
lane; it does not import ObstacleGate. My relevant subset
(cycle2_voxel + v0 + adversarial + reviewer + cycle1_closing +
state_machine + monte_carlo + faults + nav2_bridge): 157/157 OK.

Perf (sandbox): 50k-point frame evaluates in ~78 ms; governor
re-evaluates per 20 Hz tick, so a dense real frame could cost
~4× that per voxel frame. Real compressed-voxel counts are
UNKNOWN (T4); if large, apply governor patch 4 or cache by frame.

## Residual UNKNOWNs

- Real voxel rate, frame density distribution, and whether
  fresh-but-empty/ghosting occur on this Air/firmware at all (T4
  appearance/clearing test still essential; single-source claim).
- Baseline ratios (0.35/0.65), TTL/hold/creep frame counts, pop-in
  factor: chosen, not measured. A legit scene thinning faster than
  baseline decay will false-collapse (availability); a fade slower
  than 0.5%/frame evades density detection (memory TTL still
  bounds the vanish case, but a very slow fade to far-and-coherent
  can clear — indistinguishable from the obstacle leaving).
- Body-frame memory is not odometry-compensated: turning/moving
  during a hold misplaces remembered cells. Short TTL + stopped/
  slowed dog mitigates; pose-compensated memory needs governor to
  pass pose (patch, future cycle).
- In-place mutation of the same list object preserving
  len/count/coordinate sums evades new-frame detection (governor
  path copies, so unreachable there).
- Collapse cap assumes creep at 0.15 m/s is survivable if the wall
  is real and frames stay empty forever; contact at creep speed is
  still contact. The alternative (stop forever) was rejected only
  via the bounded-decay requirement; Landon may prefer stop-forever
  + operator reset — one-line config change
  (`memory_hold_frames` large) if so.
- Gate state is not thread-safe standalone; governor lock
  serializes evaluate in the real path.

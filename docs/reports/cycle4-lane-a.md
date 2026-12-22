# Deep Cycle 4 Lane A — time-based clear-confirmation

**SIM-ONLY / ESTIMATE.** Caps 0.6/0.8 unchanged (max emitted speed
in sweep 0.6); no motion/hardware claim; placeholders unmeasured.
All fractions below are **conditional** on the Cycle 3 sweep's
assumed distributions, not prevalence and not robot numbers.

## What was already fixed, what was not

Cycle 3 closing's density-consistency latch already covers the
sweep's exact scene (wall 17/65 points, vanish thins scene to
74%): in the paired subset below, standard-scene coherent-partial
conditional collision is 0.065 at `clear_confirm_s=0`, not the
0.408 measured pre-latch. The remaining hole: a vanish whose
points are <10% of the scene (or are replaced by other points)
is density-consistent, so 3 frames — 0.3 s at 10 Hz, 1.0 s at
3 Hz — still confirmed a false clear. That is the worst mode
reproduced in the dense scene below (0.418 at D=0).

## Change (`patrol_os/obstacle.py` only)

- New `clear_confirm_s=3.0` (config-validated 0–30 s; 0 = legacy
  frame-only, for before/after comparison). When the caller
  injects time via `evaluate(..., now_s=...)`, clear requires
  **both** `clear_confirm_frames` (3) eligible frames **and**
  3.0 s persistence from the first eligible absent/far frame,
  rate-invariant across 3–10 Hz. Completion requires a new
  frame (20 Hz same-frame re-evaluation at t≥start+D does not
  complete on stale evidence).
- Persistence breaks (streak+timer reset together) on: occupied
  flicker, collapsed/degraded frame, density-ineligible/frozen
  frame, backwards clock, >1.0 s gap between counted frames
  (stream pause / clock jump / burst-then-jump), invalid clock
  (NaN/inf/bool/str/huge). A timed streak cannot be completed by
  dropping `now_s` mid-confirmation. Frozen clock never
  completes.
- Waiting frames latch bounded creep (scale 0.1; stop if memory
  ≤0.30 m — caps preserved) and count toward the existing
  bounded decay (hold+creep = 100 frames), so a broken/frozen
  clock cannot deadlock forever: decay releases at capped slow
  (≤0.15 m/s), never full-speed clear; next coherent frame may
  clear. Turn-away latch path now also decay-counts. Operator
  ack arms confirmation but does **not** waive the duration.
  Ghost (currently reported obstacle) still never auto-expires.
  Snapshot/restore/diagnostics carry the timer.
- **INTEGRATION REQUIREMENT (coordinator):** the governor does
  not yet pass time. One line in `patrol_os/governor.py` tick:
  `self.gate.evaluate(self._voxels, speed, velocity=(vx, vy, vyaw), now_s=now)`.
  Until then the governor path is legacy frame-count-only
  (pinned by an explicit test) — the sweep numbers below inject
  virtual time through the harness. Deliberately no wall-clock
  fallback: virtual-time sims and the governor's own timebase
  must agree.

## Duration choice — seeded sweep subset (paired)

`tools/stop_distance_sweep.py` read-only; harness monkeypatched
`make_governor` to install `ObstacleGate(clear_confirm_s=D)` at
`gov.governor.gate` and inject tick time as `now_s`. (First
attempt installed the gate on the wrong object and produced
identical D rows; discarded, rerun — identical-row check is
what caught it.) Seed 20261221, paired cases per D, current
working tree. Dense scene = background 192 pts, wall vanish
drops density only 17/209 = 8.1% (density-consistent hole);
standard = sweep's 48-pt background.

| Scene / mode | n | D=0 | D=1 | D=2 | D=3 |
|---|---|---|---|---|---|
| dense coherent-partial collision | 600 | 0.418 [0.380,0.458] | 0.303 [0.268,0.341] | 0.122 [0.098,0.150] | **0.058 [0.042,0.080]** |
| dense severe | 600 | 0.332 | 0.225 | 0.073 | 0.032 |
| standard coherent-partial collision | 600 | 0.065 [0.048,0.088] | — | 0.060 [0.044,0.082] | — |
| standard gradual collision | 300 | 0.000 | — | 0.000 (identical) | — |

Dense by dropout duration at D=3: 0.2–0.5 s 0.000 (n=74),
0.5–1 s 0.000 (110), 1–2 s 0.029 (208), 2–3 s 0.139 (208) —
residual is creep-into-wall during the wait at close trigger
distance, the same floor as the standard scene (~0.06), not
false-clear resume. D=3 chosen over D=2: conditional collision
halves again to that floor; 3 s matches the claimed 1–3 s
ghosting timescale (single source, UNVERIFIED); cost is only
on the rare sudden-vanish path (gradual recession is trusted
and unaffected — gradual rows identical). Caveat: sampled
dropout was U(0.2,3.0) s by assumption, so D=3 covering the
sampled max is partly fitting the assumption; a >3 s
density-consistent dropout still false-clears (pinned in
tests). Revisit when T5 measures dropout/ghost durations.

## Availability cost (measured, unit scenario)

Legit sudden vanish → clear time, legacy (D=0) vs D=3:

| Voxel rate | Legacy | D=3 | Added delay |
|---|---|---|---|
| 3 Hz | 0.67 s | 3.0 s | +2.33 s |
| 5 Hz | 0.40 s | 3.0 s | +2.60 s |
| 7 Hz | 0.29 s | 3.0 s | +2.71 s |
| 10 Hz | 0.20 s | 3.0 s | +2.80 s |

During the wait: stop if remembered obstacle ≤0.30 m, else
creep scale 0.1 (≤0.06 m/s at cap → ≤0.18 m travel over 3 s;
that creep is the residual floor above). Deadlock bound:
confirmation needs ≤10 frames at 3 Hz, far under the 100-frame
decay bound; frozen/broken clock releases via decay after
100 frames (~33 s at 3 Hz, ~10 s at 10 Hz) at capped slow.
Residuals: sparse frames with gaps ≤1.0 s accumulate duration
credit (governor 500 ms voxel-staleness stop still gates
motion); at sustained rates ≳33 Hz the 100-frame decay would
pre-empt a 3 s confirmation (outside the claimed 3–10 Hz;
rescale decay frames if T4/T5 shows a faster stream).

## Tests

`test_cycle4_gate.py`: 23 tests — duration across 3/5/7/10 Hz,
dropout durations 0.3–2.9 s never clear / >3 s residual,
occupied/thinner/collapsed flicker resets, clock abuse
(backwards, jump, burst, invalid, dropped `now_s`, same-frame
stale completion), frozen-clock bounded decay, turn-away
decay, ghost never expires over 100 s, ack does not waive
duration, creep caps, config abuse, snapshot/restore timer,
legacy untimed residual pinned. Full root suite at lane close:
452 tests OK (current tree, incl. other lanes' files).

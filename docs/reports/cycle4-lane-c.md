# Cycle 4 Lane C — closing-speed person-stop margin model

Date: 2026-12-21. **ESTIMATE model + sim only. No real YOLO, camera,
Pi, or fps measurement exists** (CLAIMS.md Cycle 2 UNKNOWN stands:
claimed Pi-CPU 5–8 fps unverified). Caps unchanged (0.6/0.8), governor
untouched, no commit. Owned files only: `patrol_os/perception.py`,
`test_cycle4_perception.py` (new, 15 tests), this report.

## Model (`stop_margin_model`, `required_stop_zone_m`, `max_dog_speed_mps`)

Worst case: person pops into the zone just after a frame (occlusion
exit), stop decision lands `confirm_frames/fps + latency_s` later,
person keeps walking at `person = max(0, closing − dog)` through the
dog's braking (oblivious-person bound). Required zone = separation at
zone entry leaving `base_margin_m` when the dog reaches standstill:

```
required = base + closing·(confirm/fps + latency)
         + dog²/(2·brake) + person·dog/brake
```

Defaults are repo placeholders, all ESTIMATE/unmeasured: latency
0.21 s (command, obstacle.py; pipeline beyond frame intervals — serial
inference is already inside 1/fps, do not double-count), brake
0.5 m/s², base 0.30 m, dog at cap 0.6, confirm 2. Anchor check: with
latency=0 the decision-closing term reproduces CLAIMS exactly
(5 fps → 0.80 m, 8 fps → 0.50 m at 2 m/s). A person who keeps walking
after the dog halts still arrives — stopping removes the dog's
contribution, it cannot create distance. Invalid/NaN inputs raise.

### Required stop zone (m), dog 0.6, confirm 2, defaults above

| fps \ closing m/s | 0.5 | 1.0 | 1.5 | 2.0 | 2.5 | 3.0 |
|---|---|---|---|---|---|---|
| 3 | 1.10 | 2.02 | 3.06 | 4.09 | 5.13 | 6.17 |
| 5 | 0.96 | 1.75 | 2.66 | **3.56** | 4.46 | 5.37 |
| 8 | 0.89 | 1.60 | 2.43 | **3.26** | 4.09 | 4.92 |
| 10 | 0.86 | 1.55 | 2.35 | 3.16 | 3.96 | 4.77 |
| 15 | 0.83 | 1.48 | 2.25 | **3.03** | 3.80 | 4.57 |

Read: legacy `stop_m=1.5` only covers closing ≲1 m/s at any fps in
this bound; pop-in at the 1.5 m edge, 5 fps, closing 2.0 leaves
gap-at-standstill **−1.76 m** (components: decision closing 1.22 +
dog brake 0.36 + person-during-brake 1.68 + base 0.30 = 3.56).
**fps is a weak lever**: 5→15 fps cuts required zone only
3.56→3.03 m at closing 2, because latency + person-during-brake
dominate. Brake rate and dog speed are stronger levers.

### Speed cap that fits the legacy 1.5 m zone (`max_dog_speed_mps`)

Person speed held fixed; 0 = even a stationary dog does not fit
(person closes base+person·T during confirmation alone).

| person m/s | 3 fps | 5 fps | 8 fps | 15 fps |
|---|---|---|---|---|
| 0.0 | 0.60 | 0.60 | 0.60 | 0.60 |
| 0.4 | 0.41 | 0.50 | 0.56 | 0.60 |
| 0.9 | 0.15 | 0.25 | 0.31 | 0.36 |
| 1.4 (walk) | 0.00 | 0.10 | 0.16 | 0.21 |
| 1.9 | 0.00 | 0.01 | 0.08 | 0.13 |
| 2.4 | 0.00 | 0.00 | 0.02 | 0.07 |

So "keep 1.5 m zone, cap speed instead" means crawling at ~0.1 m/s
around walking people at claimed Pi-CPU fps. Zone expansion is the
usable lever; speed cap is the fallback where space forbids it.

## Policy adjustment (opt-in, expand-only)

`PerceptionPolicy(assumed_fps=..., assumed_closing_mps=2.0, ...)`:
default `assumed_fps=None` = legacy fixed zones, behaviour identical
(pinned by test + Cycle 2 suite green). When set:

- `stop_m_eff = max(stop_m, required_zone)`;
  `slow_m_eff = max(slow_m, stop_m_eff + closing·confirm/fps)`
  (a confirmed-slow phase exists before stop is required).
  At 5 fps/closing 2.0: stop 1.5→**3.56 m**, slow 3.0→**4.36 m**.
- Bbox thresholds shrink by zone ratio (h ∝ 1/distance ESTIMATE):
  stop_h 0.60→0.253, slow_h 0.30→0.206 at the same settings, so the
  range-unknown path expands too instead of staying the weak path.
- Unconfirmed person inside effective stop zone: still **alert only**
  (single-frame FP guard intact), but scale 0.15 instead of
  slow_scale 0.4. FP at distance (> slow_m_eff) still alert @ 1.0.
- `assumed_fps` is a declared worst-case assumption to set from bench
  results, not a measurement. If real fps < assumed, zones are
  undersized; `stale_s=0.5` still bounds blindness. Availability cost:
  people/FPs between 1.5–3.56 m now stop the dog (confirmed) instead
  of slowing — in a crowd that is near-constant stopping. That is the
  honest price of the bound at 5 fps; revisit with measured fps/brake.

No-fail-open proof: grid property test (fps 3/5/8/15 × closing
0.5/2/3 × distance 0–8 m × bbox h × 1–2 frames) — dynamic scale ≤
legacy scale and action severity ≥ legacy in every cell; zones and
bbox thresholds expand/shrink monotonically by construction (`max`/
`min` with configured).

## Sim (`simulate_approach`, ESTIMATE)

Person pops in and walks at closing−0.6; dog drives at them, speed
target = 0.6·scale slewing at brake 0.5 m/s² (no instant slow);
frames at fps, worst phase; detection always succeeds when framed
(detection probability NOT modelled); pipeline latency NOT in sim
(model above is the conservative bound). Gap = at dog standstill.

Pop-in at 4.5 m (beyond legacy slow zone), gap at standstill:

| fps | closing 1.0 legacy→dyn | 2.0 | 3.0 |
|---|---|---|---|
| 3 | 1.17→1.60 | 0.46→1.79 | contact→0.26 |
| 5 | 1.24→1.50 | 0.73→2.06 | contact→0.66 |
| 8 | 1.18→1.34 | 0.66→1.71 | contact→0.88 |
| 15 | 1.22→1.22 | 0.73→1.12 | contact→1.06 |

Honest negatives, pinned in tests: pop-in at 3.0 m, 5 fps, closing
2.0 — dynamic decides stop a frame sooner but gap is identical
(0.559 m both): brake-limited slew (1.2 s to halt from cap) swallows
the harder unconfirmed slow. Pop-in at 1.2 m: contact in both —
inside every zone, physics wins; expansion only helps if the person
is first seen beyond the legacy zones. Gradual approach from 8 m:
both stop with gap (legacy 0.63, dynamic 1.96 m).

## Verification

`python3 -m unittest test_cycle4_perception test_cycle2_perception
test_perception_behaviors test_legacy_hardening` → **73 tests OK**
(15 new). Model arithmetic, solver inverse (re-evaluated required
zone fits), monotonicity, bad-input refusal, FP guard, grid
no-fail-open, sim cases above.

## Remaining UNKNOWN

Real fps/latency/brake/detection-range on hardware (bench first);
whether assumed closing 2.0 is the right design point (running child
= 3.0 row); crowd availability cost of a 3.56 m stop zone; bbox
h∝1/d calibration; detection probability vs distance (sim assumes
perfect). Dynamic mode should stay opt-in until bench fps exists to
set `assumed_fps` from.

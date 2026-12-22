# Deep Cycle 1 Lane B — Monte Carlo safety-margin sweep

**SIM-ONLY / ESTIMATE.** Mock governor + simulated body. No robot numbers,
nothing here is measured on the sealed Go2 Air, and collision fractions are
conditional on the sampled distributions below — they are *not* real-world
probabilities. 2026-12-20.

Reproduce:

```
python3 tools/monte_carlo.py --runs 8000 --seed 20261220 \
    --out docs/reports/cycle1-montecarlo.json
```

Actual run: **8,000 MC runs** (3,600 obstacle / 2,800 route / 1,600 dropout)
plus deterministic sensitivity probes, seed 20261220, **wall 127.4 s**,
JSON summary 37,859 bytes (`cycle1-montecarlo.json`, summaries only).
Stdlib only, seeded/deterministic (wall time aside).

## What was swept, and how

The real `Governor` + `RouteFollower` + `SimOdometry` run against a
simulated true body (`tools/monte_carlo.py:TrueBody`) whose physics the
governor does not know: commands take effect after a sampled command
latency and may be dropped; the body decelerates at a sampled brake rate
instead of stopping instantly; voxel frames are captured at a sampled rate,
delivered after a sampled sensor latency, and may drop out as *stale*
(no frames — governor's >500 ms rule fires) or *fresh-but-empty*
(false clear — gate sees nothing); if Move refresh ceases the body may
persist at velocity or self-halt after 0.5/1.0 s (UNKNOWN on Air, swept,
never assumed); odometry drift is proportional and signed, the drift
figure reported to the governor may under-report true error (the sim's
`drift_m` is oracle-true; a real estimator's would not be), and the
initial estimated pose may be wrong by an offset the drift figure does
not include.

The gate keeps its **placeholder defaults throughout** (sensor 0.20 s /
command 0.10 s / brake 1.0 m/s² / base margin 0.30 m). True values are
swept around them: speed to the 0.6 m/s cap (30% of obstacle runs exactly
at cap), sensor+command pipeline total U(0.05, 0.80) s, voxel rate
{3,5,7,7,7,10,15} Hz (7 Hz is the CLAIMED rate ⇒ sensor latency ≥ ~0.14 s),
brake logU(0.3, 2.0) m/s², drift magnitude to 0.30 (30% negative =
odometry under-estimates), wrong initial offset to 1.0 m / yaw to 0.5 rad,
heartbeat and voxel dropout bursts, packet-drop probability to 0.5,
obstacle geometry (wall vs offset cluster, approach angle ±25°,
gradual vs pop-in/occlusion first-seen distance U(0.35, 1.6) m).
Full distributions are in the JSON `distributions_sampled`.

**Margin** = min clearance from body centre to obstacle − 0.30 m assumed
nose/body half-extent (ESTIMATE, set equal to the gate base margin, so
margin ≈ 0 means "stopped exactly at nose-touch if every placeholder
were true"). Margin ≤ 0 = collision, 0 < margin < 0.10 m = thin.
Sim margin is floored near −0.35 m (run ends at contact); analytic margin
extends to the would-be halt point inside the obstacle.

Note on code state: Lane A hardening landed concurrently during this
lane (direction-aware obstacle corridor, freshness checks, coast logic);
the final run above is against that tree, stable during the run.
Geometry probes below therefore measure the *fixed* gate.

## Headline: which UNKNOWN breaks safety first

Ranked by how little error it takes to drive margin negative:

1. **Fresh-but-empty voxel frames (false clear) — breaks everything,
   immediately.** The stale rule cannot see them. In MC, obstacle runs
   with empty-frame dropout collide **45.4%** (n=621) vs 9.9% no dropout
   and 10.8% stale dropout. Deterministic probe: empty frames for just
   0.3 s starting at pop-in (cap speed, placeholders otherwise true)
   gives margin **−0.22 m**; 0.5 s gives contact. In the dropout
   scenario, empty frames **never halt the dog** (0/401 halted, travel
   p50 3.78 m to the 8 s window cap). Whether the real voxel stream can
   deliver empty-but-fresh frames (occlusion, decode drop, FOV gap) is
   UNKNOWN — if it can, no latency/brake measurement saves the gate.
   Needs a plausibility/sequence/age check, not just a timestamp.
2. **Pop-in distance (occlusion / person step-in) — zero slack by
   construction.** The base margin is exactly the nose allowance, so an
   obstacle first acted on at the assumed stop distance (0.66 m at cap)
   stops at margin ≈ −0.01 m in sim even when every placeholder is
   true. MC pop-in collision: **66%** first seen <0.5 m, **48%** at
   0.5–0.66 m, 28% at 0.66–0.9 m, 10% beyond 0.9 m. Gradual approach is
   far more robust (slow zone bleeds speed): 7.2% collision overall vs
   25.1% pop-in, and the deterministic gradual probe still holds
   +0.26 m margin at latency 0.60 s / brake 0.5, only failing
   (−0.08 m) at the 0.80 s / 0.3 m/s² extreme. **Occlusion geometry,
   not cruise approach, is the obstacle risk.**
3. **Brake deceleration — the tightest placeholder.** At cap speed,
   break-even total latency is **0 s if true brake is 0.5 m/s²** and
   negative (impossible at any latency) at 0.3 m/s²; at assumed brake
   1.0 it is exactly the assumed 0.30 s. MC brake bin <0.5 m/s²
   collides 24.3% vs 11.2% above 1.2 m/s². Brake must be measured
   (T7) before the stop distance means anything; if it comes back
   ≤0.5, cap speed or base margin must change, not the latency budget.
4. **Total sensor+command latency.** Every +0.1 s at cap speed costs
   0.06 m of margin. The CLAIMED 7 Hz voxel rate alone floors sensor
   latency at ~0.14 s, leaving ≤0.16 s for frame phase + pipeline +
   command + tick before the placeholder budget is exhausted — at
   assumed brake. MC collision rises 11.9% (latency <0.15 s) →
   21.3% (>0.6 s); runs with sensor latency below the 7 Hz floor
   collide 12.8% vs 17.1% at/above it. Frame phase (up to one voxel
   period, 0.14 s at 7 Hz) is *on top of* pipeline latency in this
   model and is easy to forget in a latency budget.
5. **Geofence has no stopping-distance term.** Allowance past the
   drift-shrunk boundary is only `reported_drift + 0.10 m`, but stopping
   travel at cap speed with placeholder latency/brake is ~0.24 m.
   Driving straight at the fence: excursion **0.15 m even with
   placeholders true** if reported drift is 0, 0.06 m at reported
   drift 0.1, zero only from ~0.2 m reported drift; 0.57 m at
   brake 0.3, 0.27 m at command latency 0.3 s. The fence is safe only
   insofar as reported drift happens to exceed stopping travel.
   Fix direction: shrink by `drift + 0.10 + v·L + v²/(2·brake)` with
   measured/conservative L and brake, or inset routes accordingly.
6. **Drift under-report and negative (under-estimating) drift.**
   Route excursion-any: **10.3%** when drift report factor <0.5,
   4.0% at 0.5–0.9, **0% oracle** (factor ≥0.9) — but oracle reporting
   costs completion (63.0% vs 86.6%) because the shrink eats the fence
   and HELD needs human ack. Negative drift ≤−0.10: excursion 26.0%,
   completion 47.2%. Positive (over-estimating) drift is benign for
   the fence (est pose runs ahead) and mainly costs accuracy.
   Reported drift must be a conservative upper bound, and the current
   sim's oracle `drift_m` flatters every geofence result that uses it.
7. **Packet loss of the stop command when the brain is dead.**
   Brain alive, dropping the first StopMove costs only ~0.03 m margin
   (gate re-stops next tick). Brain dead + first stop dropped:
   travel **0.42 m → 2.25 m**, halt 1.0 s → 4.05 s (next chance is the
   3 s graded sit). MC heartbeat-dead worst travel 3.41 m / halt 6.8 s;
   dead-man worst hits the 4.8 m window cap unhalted (dropped graded
   steps + velocity-persist body). Stop retransmission until
   acknowledged/stopped-state would close most of this.
8. **Halt-on-refresh-cease (UNKNOWN) matters less than expected —
   except when stops are lost.** Obstacle collision is 15.2% (persist)
   vs 17.6% (halt 1.0 s) vs 16.3% (halt 0.5 s): the governor StopMove
   path dominates, and self-halt also truncates slow-zone creep.
   It becomes the whole story only under link loss, which this sweep
   does not model directly (dog behaviour UNMEASURED, T8) — packet
   drop + persist is the proxy, and it is the worst tail above.

Speed itself is not the villain if placeholders are true (pop-in margin
≈0 at every speed by construction), but error sensitivity scales with
speed: latency +0.20 s *and* brake 0.5 gives analytic margin −0.30 m
at 0.6 m/s, −0.19 m at 0.45, −0.11 m at 0.3, −0.06 m at 0.2. Halving
cruise buys real slack against UNKNOWN error; raising base margin buys
it 1:1 at any speed. Nothing else does.

## Obstacle distributions (n=3,600)

| metric | mean | p50 | p95 | p99 | worst |
|---|---|---|---|---|---|
| margin (m) | 0.159 | 0.176 | 0.435 | 0.613 | −0.350 |
| min clearance, centre (m) | 0.459 | 0.476 | 0.735 | 0.913 | −0.050 |
| stop latency, decision→halt (s) | 0.359 | 0.250 | 1.100 | 1.500 | 2.250 |

Collision 16.2%, thin 13.5%, halted before contact/pass 77.7%.
Stop latency p95 of 1.1 s is the low-brake / dropped-stop tail
(brake time alone is v/brake = 2 s at cap speed, 0.3 m/s²).

| subset | n | collision | thin | margin p50 (m) |
|---|---|---|---|---|
| gradual | 1,802 | 7.2% | 11.7% | 0.212 |
| pop-in | 1,798 | 25.1% | 15.2% | 0.138 |
| wall | 2,118 | 21.4% | 18.6% | 0.129 |
| offset cluster | 1,482 | 8.7% | 6.1% | 0.244 |
| voxel dropout: none | 2,360 | 9.9% | 13.3% | 0.197 |
| voxel dropout: stale | 619 | 10.8% | 12.3% | 0.202 |
| voxel dropout: empty | 621 | 45.4% | 15.3% | 0.043 |
| sensor latency < 1/7 s | 795 | 12.8% | 9.6% | 0.226 |
| sensor latency ≥ 1/7 s | 2,805 | 17.1% | 14.6% | 0.167 |

| bin | n | collision | thin | margin p50 | margin p5 |
|---|---|---|---|---|---|
| total latency <0.15 s | 495 | 11.9% | 10.1% | 0.233 | −0.248 |
| 0.15–0.30 s | 711 | 13.1% | 10.4% | 0.214 | −0.186 |
| 0.30–0.45 s | 748 | 15.0% | 11.4% | 0.202 | −0.267 |
| 0.45–0.60 s | 686 | 16.6% | 11.7% | 0.177 | −0.325 |
| 0.60–0.80 s | 960 | 21.3% | 20.4% | 0.126 | −0.326 |
| brake <0.5 m/s² | 899 | 24.3% | 15.7% | 0.139 | −0.328 |
| brake 0.5–0.8 | 902 | 16.3% | 11.5% | 0.191 | −0.321 |
| brake 0.8–1.2 | 786 | 13.2% | 13.1% | 0.196 | −0.265 |
| brake >1.2 | 1,013 | 11.2% | 13.5% | 0.189 | −0.224 |
| speed <0.35 m/s | 963 | 7.2% | 30.6% | 0.121 | −0.046 |
| speed 0.55–0.60 (cap) | 1,364 | 22.6% | 6.3% | 0.238 | −0.329 |
| pop-in <0.5 m | 220 | 66.4% | 15.0% | −0.113 | −0.333 |
| pop-in 0.5–0.66 m | 225 | 47.6% | 20.9% | 0.012 | −0.330 |
| pop-in 0.66–0.9 m | 336 | 28.3% | 16.7% | 0.117 | −0.325 |
| pop-in >0.9 m | 1,017 | 10.2% | 13.6% | 0.191 | −0.175 |

Note the speed rows: higher speed has *higher* median margin (bigger
assumed stop distance, slow zone) but *higher* collision and lower
thin fraction — the distribution goes bimodal, it does not shift.
Spearman vs margin: lateral offset +0.39 (cluster miss distance),
total latency −0.23, speed +0.20 (bimodal artifact above), voxel
dropout duration −0.18, brake +0.13, packet drop −0.07, voxel Hz
+0.06, heartbeat dropout ~0.00 (gate path does not need the brain).

## Sensitivity probes (deterministic, cap speed, pop-in at assumed stop)

One-at-a-time from placeholders; sim margin / analytic margin (m):

| total latency (s) | 0.05 | 0.14 | 0.20 | 0.30 | 0.40 | 0.50 | 0.65 | 0.80 |
|---|---|---|---|---|---|---|---|---|
| margin | +0.14/+0.15 | +0.08/+0.10 | +0.05/+0.06 | −0.01/0.00 | −0.07/−0.06 | −0.13/−0.12 | −0.21/−0.21 | −0.33/−0.30 |

| brake (m/s²) | 0.3 | 0.5 | 0.7 | 1.0 | 1.5 | 2.0 |
|---|---|---|---|---|---|---|
| margin | −0.32/−0.42 | −0.19/−0.18 | −0.09/−0.08 | −0.01/0.00 | +0.05/+0.06 | +0.08/+0.09 |

Sim tracks analytic within ~0.01 m (tick/frame phase) until contact
floors it. Break-even total latency (analytic margin = 0):

| speed \ brake | 0.3 | 0.5 | 0.7 | 1.0 | 1.5 | 2.0 |
|---|---|---|---|---|---|---|
| 0.30 m/s | −0.05 | 0.15 | 0.24 | 0.30 | 0.35 | 0.38 |
| 0.45 m/s | −0.23 | 0.08 | 0.20 | 0.30 | 0.38 | 0.41 |
| 0.60 m/s | −0.40 | 0.00 | 0.17 | 0.30 | 0.40 | 0.45 |

Latency × brake analytic margin grid at cap speed is in the JSON
(`grid_latency_x_brake_cap_speed`); only the corner latency ≤0.14 s
*and* brake ≥1.0 stays positive, and latency 0.45 s needs brake 2.0
just to reach zero.

Dropout probes at pop-in: empty frames 0.3/0.5/1.0 s → margin
−0.22/−0.33/−0.34 m. Stale stream starting 0.3 m before pop-in →
−0.04 m at any duration ≥0.5 s (500 ms stale threshold is itself
longer than the 0.30 s latency budget — the stale rule is a backstop,
not a margin). Heartbeat dropout at pop-in → −0.01 m unchanged
(governor gate stops without the brain). Packet probes in headline #7.

Geometry probes (placeholders true): cluster at corridor edge
y=0.34 pop-in margin +0.09 m (radial-distance trigger); cluster
outside corridor y=0.50 gradual +0.20 m (passes beside); wall at
25° approach pop-in +0.01 m; **strafe into side wall and reverse
into rear wall both stop at +0.34 m margin** — the direction-aware
corridor (Lane A, concurrent) covers motion direction; before that
fix the front-only gate was blind to both.

## Route / geofence (n=2,800)

Completed 75.2% overall. True-fence excursion: mean 0.010 m, p50 0,
p95 0, p99 0.342 m, worst 1.005 m (sim break cap), any-excursion
4.9%. Excursion beyond the *shrunk* fence: p95 0.621 m, worst
1.611 m — the true pose routinely sits outside the boundary the
governor thinks it is enforcing, because reported drift under-states
error and stopping travel is not in the shrink. Final true error
p50 0.288 m, p95 3.185 m (HELD/abandoned routes); completion is
judged on estimated pose, so "completed" ≠ "accurate" (even the
zero-drift deterministic sweep ends 0.25 m from dock: arrive radius
+ latency/brake overshoot).

| subset | n | completed | excursion-any | excursion p95/worst (m) |
|---|---|---|---|---|
| standard route (1.0 m inset) | 1,429 | 92.3% | — | 0 / 0.883 |
| boundary route (0.4 m inset) | 1,371 | 57.5% | — | 0.102 / 1.005 |
| tags on | 2,109 | 82.7% | — | 0 / 1.001 |
| tags off | 691 | 52.5% | — | 0.187 / 1.005 |
| drift ≤−0.10 | 362 | 47.2% | 26.0% | 0.390 / 1.005 |
| drift −0.02..+0.02 | 454 | 89.7% | 2.0% | 0 / 0.414 |
| drift +0.10..+0.30 | 799 | 67.2% | 0.6% | 0 / 0.329 |
| wrong offset >0.5 m | 873 | 67.4% | 6.0% | 0.043 / 1.005 |
| drift report factor <0.5 | 945 | 86.6% | 10.3% | 0.216 / 1.005 |
| drift report factor ≥0.9 | 870 | 63.0% | 0.0% | 0 / 0 |

Deterministic sweeps: drift −0.30 fails completion at any tag setting
(HELD by shrink, oracle report) with zero excursion — fail-safe but
dead; drift −0.20 completes with 0.46–0.81 m final true error.
Wrong initial offset with tags off: completion 100% → 67% → 0% at
offset 0.25/0.5/1.0 m with oracle drift report (shrink HELD), vs
100%/100%/67% with report factor 0 and up to 1.00 m final error —
the same safety/availability trade. **With the dock tag visible at
start, a 1.0 m wrong initial pose is erased by the first tag fix**
(100% completion, 0.28 m final error): initial-pose risk exists only
if the start tag is missed/unseen, which is a perception UNKNOWN.
Geofence-approach grid: see headline #5 (full grid in JSON).

## Dropout stop (n=1,600; travel/halt from failure, 8 s window)

| trigger | n | halted | travel p50/p95/worst (m) | halt latency p50/p95/worst (s) |
|---|---|---|---|---|
| dead-man release | 402 | 99.2% | 0.219 / 0.659 / 4.800 | 0.75 / 1.91 / 3.65 |
| heartbeat dies | 407 | 100% | 0.371 / 0.934 / 3.409 | 1.10 / 2.45 / 6.80 |
| voxel stale | 390 | 64.4% | 0.597 / 4.789 / 4.800 | 1.15 / 1.88 / 2.75 |
| voxel empty (false clear) | 401 | 0.0% | 3.781 / 4.800 / 4.800 | never |

Voxel-stale "not halted" is mostly short outages: frames resume and
patrol legitimately continues before speed reaches zero — travel then
includes resumed patrol to the window cap. Read halted-fraction and
p50 together. Heartbeat/dead-man tails are packet-dropped stops
(headline #7), not the stale thresholds themselves: at placeholders,
heartbeat-dead travel is 0.42 m, halt 1.0 s.

## Bug found and fixed

Governor capped vx and vy **per axis**, so a diagonal intent emitted
`Move(0.6, 0.6)` = **0.85 m/s**, over the 0.6 cap (CLAIMS lists the cap
as proven; Nav2 bridge clamped magnitude, direct intents did not).
Fixed with a direction-preserving magnitude clamp in
`patrol_os/governor.py`; regression test
`test_diagonal_intent_magnitude_capped` in `test_monte_carlo.py`.
MC invariant over all 8,000 runs: max emitted speed 0.6 m/s, max
|vyaw| 0.8 rad/s, zero violations. No caps/safety weakened anywhere;
gate placeholders untouched.

## Recommendations (decision-ready, still sim-only)

1. Measure brake decel and end-to-end latency first (T4/T7): they set
   whether cap speed is viable at all. Until then, treat 0.6 m/s +
   base margin 0.30 as zero-slack against occlusion.
2. Add voxel-stream plausibility beyond timestamp freshness
   (frame sequence/age from source, empty-frame rate, point-count
   sanity) — false-clear is the #1 breaker and is invisible today.
3. Geofence shrink += stopping travel `v·L + v²/(2·brake)` with
   conservative L/brake; require reported drift to be an upper bound.
4. Retransmit StopMove until stopped-state is observed; single-shot
   stop + brain death is the worst travel tail.
5. If cruise must run before measurements: 0.3 m/s cruise and/or
   larger base margin buy quantified slack (table above); boundary
   routes (0.4 m inset) should wait for drift reporting to be proven
   conservative — completion 57% and excursion p95 0.10 m in sim.
6. Keep dock-tag start fix mandatory (pose trusted only after tag or
   equivalent absolute fix); it erases wrong-initial-pose risk.

## Limitations

Body radius 0.30 m and accel 1.5 m/s² are estimates; drift model is
along-track proportional (no lateral slip/bias except wrong-pose
offset); tag fixes are perfect within radius; resume after a graded
sit assumes the dog re-stands on Move (UNMEASURED); link loss itself
is proxied by packet drop + velocity-persist, not modelled as the
real dog's behaviour; sampled distributions are chosen sweep ranges,
not priors — fractions move with them, break-even algebra does not.

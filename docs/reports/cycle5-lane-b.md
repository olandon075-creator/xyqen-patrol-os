# Deep Cycle 5 Lane B — combined route + obstacle-gate Monte Carlo

SIM-ONLY / ESTIMATE. Caps 0.6/0.8 unchanged, gate placeholders
unchanged (sensor 0.30 s / command 0.21 s / brake 0.5 m/s² / base
margin 0.30 m, stop distance at cap 0.966 m, Cycle 4 clear-confirm
3.0 s + 3 frames). No network, spend, or commit. Owned files only:
NEW `tools/cycle5_route_gate_mc.py`, NEW `test_cycle5_mc.py`
(11 tests, all pass), this report. No `patrol_os/*` edits.
Run against the working tree as it stood during Cycle 5 (other
lanes were editing `governor.py`/`nav2_bridge.py` concurrently;
numbers are conditional on that tree).

Reproduce:
`python3 tools/cycle5_route_gate_mc.py --runs 5000 --seed 20261221 --workers 4`
Seeded, deterministic, worker-count invariant (pre-sampled tasks,
per-run seeds; pinned by test). Audit log stubbed for speed with a
test pinning identical motion outcomes under the real `AuditLog`.
Wall time 236 s at 4 workers on this VM (1.5-CPU quota, concurrent
lanes; ~67 ms CPU/run) — over the 3-minute target on this box,
stated plainly rather than trimmed by cutting runs below 5,000.

## Why combined

Cycle 1/3 measured a straight wall approach (no route); Cycle 1/2
measured the drift/geofence loop (no obstacle). This lane runs both
at once through current code: BodyD → Governor (sole egress) +
RouteFollower + SimOdometry drift vs TrueBody physics whose true
sensor/command latency and brake the gate does not know. Scenario:
2×2 m square loop, tag resets at dock + NE, geofence = route bbox +
sampled inset, 4-point person cluster on leg 2 at
(2.0 + lateral_offset, 1.0) that leaves after a sampled dwell once
the dog starts leg 2 — completion requires stop/creep, re-clear,
resume. Brain intent/pose at 10 Hz; governor tick/gate/heartbeat
20 Hz. No operator ack in sim: HELD ends the run incomplete, as do
75 sim-s timeout and 15 s no-progress stall after the obstacle
leaves (decay bound is 100 frames = 10–20 s at 5–10 Hz, so
"completed" means completes without a 15 s stall).

Modes stratified equal weights (comparison design, NOT prevalence):
gradual / popin (first seen at sampled appearance distance) /
fresh_empty (empty frames for sampled dropout) / coherent_partial
(cluster vanishes, far scene stays). Far scene is a synthetic ring
at 2.8 m; ring size {8,16,32,64} is sampled so the scene-density
share assumption (cluster share crosses the gate's 0.90
clear-density ratio between ring 32 and 64) is visible, not baked
in. All sampled distributions are ASSUMED (placeholder-centred with
worse-than-placeholder tails, inherited from the Cycle 3 sweep;
drift/inset/dwell/offset are ESTIMATEs, drift on Air UNKNOWN).
Margin = min centre distance to cluster centre − 0.30 m assumed
body half-extent, tracked only while the cluster is physical;
≤0 collision, 0–0.10 near-miss, <−0.10 severe. Fractions are
CONDITIONAL on these distributions. Nothing here is a robot number.

## Results (5,000 runs, 1,250/mode, seed 20261221)

Invariants: max emitted speed 0.600, max yaw 0.800, cap violations
0/0, non-finite margins 0. Excursion (centre outside fence)
0/5000, Wilson [0.000, 0.001]; fence margin min 0.406 m — the
drift-shrunk geofence protects the fence in sim, and the cost is
paid in HELD/completion, below.

| mode | margin p5 / p50 (m) | collision [Wilson95] | near-miss | completed | clean completed |
|---|---|---|---|---|---|
| gradual | 0.067 / 0.385 | 0.026 [0.019, 0.037] | 0.045 | 0.658 | 0.650 |
| popin | −0.145 / 0.316 | 0.138 [0.120, 0.158] | 0.079 | 0.591 | 0.536 |
| fresh_empty | 0.135 / 0.457 | 0.018 [0.012, 0.027] | 0.018 | 0.734 | 0.723 |
| coherent_partial | −0.209 / 0.285 | 0.223 [0.201, 0.247] | 0.080 | 0.620 | 0.480 |
| overall (equal weights) | −0.117 / 0.369 | 0.101 [0.093, 0.110] | 0.056 | 0.651 [0.637, 0.664] | 0.597 [0.584, 0.611] |

Encountered (started leg 2 within 1.5 m) 92.9% overall; the rest
were HELD on leg 1 and never met the obstacle, so their margin is
not an encounter margin (encountered-only margin p5 −0.125,
p50 0.351). End reasons overall: completed 3,254 / held 1,376
(27.5%) / stuck 370 (7.4%). Severe penetration: coherent_partial
0.132, popin 0.078, gradual 0.005, fresh_empty 0.006.

Findings, conditional on the assumed distributions:

1. **Completion is geofence-bound, not gate-bound.** Clean
   completion by cruise: <0.40 m/s 0.905, 0.40–0.50 0.795,
   0.50–0.55 0.596, >0.55 0.382. By inset: 1.0–1.2 m 0.345,
   1.2–1.4 0.641, 1.4–1.6 0.798. This is the Cycle 2 shrink cliff
   (shrink at cap 1.066 m + drift) now measured with an obstacle
   in the loop; the gate modes move completion by ~±0.07 around
   it, cruise/inset move it by ~0.5. Operating point, not gate
   tuning, is the availability lever (sim only).
2. **Coherent-partial false clear is still the worst gate mode**
   (collision 0.223) despite Cycle 4's 3 s time-based confirmation.
   Dropout-duration bins (both dropout modes): <1 s collision
   0.036, 1–2 s 0.058, 2–3 s 0.187, 3–4.5 s 0.165 — the jump is
   already at 2–3 s, i.e. creep-into-cluster during the latch
   window plus confirmation at 3 s, not only dropout >3 s. Fresh-
   empty remains the best-defended mode (0.018 collision, highest
   completion 0.734): density-collapse capping works combined too.
3. **Pop-in cliff sits at the gate stop distance.** Appearance
   <0.5 m: collision 0.438; 0.5–0.8: 0.276; 0.8–0.966: 0.119;
   0.966–1.2: 0.012; >1.2: 0.019. First-seen distance (T5
   appearance/ghosting measurement) is the single strongest margin
   sensitivity (Spearman 0.35 within popin).
4. **Gradual is not zero here** (0.026 collision vs 0.000 in the
   Cycle 3 straight sweep): turn-into-leg-2 steering, drift, and
   the centre-disc margin definition all differ from the sweep.
   Do not compare the two fractions directly; do note the route
   context eats margin the straight approach had.
5. **Scene-density share did not drive outcomes** at the sampled
   shares: ring_points margin Spearman 0.01, collision flat across
   ring bins (0.083–0.112). The density-consistent vs latch/creep
   branch difference washes out against dwell/creep/decay in this
   scenario — robustness of the headline fractions to that
   assumption, within this sim's other assumptions.

## Sensitivity ranking

Margin (mean |Spearman| over modes where the parameter is live):
appearance_dist 0.35, obstacle_dwell 0.32, dropout_trigger 0.27,
inset 0.26, drift_rate 0.23, sensor_latency_eff 0.17,
dropout_dur 0.14, brake 0.14, total_latency 0.13, cruise 0.05,
lateral_offset 0.04, yaw_drift 0.03, drift_report_factor 0.03,
command_latency 0.02, voxel_hz 0.02, ring_points 0.01.
Confounds, named: inset and drift_rate correlate with margin
mostly through HELD-before-encounter censoring (larger inset /
smaller drift → dog actually reaches the obstacle → margin can be
small); dwell is partly genuine (longer dwell = longer creep
toward the cluster) and partly margin-tracking window. Sensor
latency (−0.17 overall) and brake (+0.14) are the clean placeholder
sensitivities; command latency is ~inert in this harness
(Spearman 0.02, wrong sign) — Move and StopMove queue through the
same TrueBody delay and the governor re-emits at 20 Hz, so do not
read this as "command latency doesn't matter" on hardware.
Clean completion (|Spearman|): cruise 0.42, inset 0.39, dwell
0.16, brake 0.13, drift_rate 0.11, then ≤0.08 for everything else.

## Bugs / residuals reported, not fixed (outside owned files)

- No new `patrol_os/*` bug found by this lane; cap/egress
  invariants held in all 5,000 runs. (Lane A found governor
  gate-verdict issues concurrently; this MC's real gate never
  emitted such verdicts.)
- Residual, known: coherent-partial creep during latch/confirmation
  closes real distance to a still-present obstacle (finding 2);
  stuck runs (7.4%) are mostly post-collision ghost-memory stops
  awaiting decay/ack that this sim does not provide.
- Harness limits: synthetic ring far-scene (density only, no
  geometry), cluster = 4 points, brain 10 Hz, audit stubbed
  (equivalence pinned), margin = centre distance − 0.30 ≥ −0.30
  by geometry (Cycle 5 closing correction: the −0.35 m censor
  was dead code, low percentiles are geometric-floor values;
  collision = centre-disc contact, cluster points ±0.10 m, no
  person radius, 50 ms tick sampling — point-overlap contact
  understated, definition must travel with fractions), 3 Hz voxel
  rate excluded (Cycle 3 sweep covered it), no packet loss /
  heartbeat dropout in this lane (Cycle 1 covered those apart).

## Placeholders still unmeasured (T5/T7)

Sensor latency, command latency, brake deceleration, voxel rate
and density/share, appearance (ghosting) distance/duration,
dropout duration/prevalence, odometry drift rate and report
accuracy, body half-extent 0.30 m. Every fraction above moves when
these are measured; the ranking says measure appearance distance
and sensor latency first, and pick cruise/inset from the envelope
before blaming the gate for completion.

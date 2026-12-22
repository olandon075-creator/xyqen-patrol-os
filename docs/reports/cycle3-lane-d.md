# Deep Cycle 3 Lane D — stop-distance sweep distributions

**SIM-ONLY / ESTIMATE.** 8,000 seeded runs (seed 20261221, 2,000 per
mode, wall 229 s) through the current `ObstacleGate` (Cycle 2
ghosting mitigation) + `Governor` stop path in sim
(`tools/stop_distance_sweep.py`, raw summary
`docs/reports/cycle3-stopsweep.json`). Gate placeholders unchanged
(sensor 0.30 s / command 0.21 s / brake 0.5 m/s² / base 0.30 m, stop
distance at cap 0.966 m); caps 0.6/0.8 untouched — every speed cap
below is a recommendation only. Nothing here is a robot number:
latency, brake, voxel rate and ghosting behaviour are unmeasured
placeholders/claims (T5/T7), and all fractions are **conditional**
on the sampled distributions and on equal mode weights (stratified
comparison design, not prevalence).

## Setup

True physics the gate cannot see: sensor pipeline latency
70% U(0.05,0.30) / 30% U(0.30,0.65) s plus frame phase at voxel
rate {3,5,5,7,7,10} Hz (effective sensor latency p50 0.324 s,
p95 0.694 s); command latency 70% U(0.03,0.21) / 30% U(0.21,0.45) s
(p50 0.161, p95 0.410); brake logU(0.25,1.5) m/s² (claimed
0.5–1.0, placeholder 0.5 is the claimed-worst end; the sub-0.5 tail
is the unmeasured risk; sampled p5 0.275); cruise 30% at cap 0.6
else U(0.2,0.6). Scene: wall + 48 lateral background points, so
fresh-empty (0 points, density collapse) and coherent-partial
(48/65 = 74% density, above the 0.65 coherent ratio) are
distinguishable. Dropout duration U(0.2,3.0) s triggered at centre
clearance U(0.6,1.8) m; pop-in first-seen distance U(0.35,1.6) m.
Margin = min centre clearance − 0.30 m assumed body radius;
≤0 collision, 0–0.10 near-miss, <−0.10 severe. Margin is censored
near −0.65 m (runs break at clearance ≤−0.35), so p1/p5 in bad
modes are floor values; severe fractions are exact.

## Distributions by mode (n=2,000 each)

| Mode | Margin p5 / p25 / p50 / p75 / p95 (m) | Collision [Wilson 95%] | Near-miss | Severe |
|---|---|---|---|---|
| gradual | 0.157 / 0.275 / 0.451 / 0.616 / 0.642 | 0.000 [0.000, 0.002] | 0.001 | 0.000 |
| fresh_empty | −0.203 / 0.159 / 0.297 / 0.490 / 0.637 | 0.116 [0.102, 0.130] | 0.051 | 0.077 |
| coherent_partial | −0.669 / −0.349 / 0.129 / 0.326 / 0.636 | 0.408 [0.387, 0.430] | 0.071 | 0.349 |
| popin | −0.666 / −0.103 / 0.155 / 0.299 / 0.540 | 0.334 [0.313, 0.354] | 0.086 | 0.253 |

Equal-weight overall (conditional, not prevalence): collision
0.214 [0.205, 0.223], near-miss 0.052, severe 0.170. Speed-cap
violations 0/8,000; max emitted speed 0.6.

Findings:

1. **Gradual approach is robust in sim**: 0/2,000 collisions, 1
   near-miss, margin p1 0.136 m — even in the total-latency
   >0.95 s bin (0/95). The slow zone absorbs placeholder error
   when the obstacle is seen from afar. Placeholder accuracy is
   *not* what protects the gradual case; the slow zone is.
2. **Coherent-partial dropout is the worst mode (40.8%
   collision)**, far worse than fresh-empty (11.6%). Mechanism:
   density stays coherent, so only occupancy memory +
   3-frame clear-confirmation defends, and a dropout longer than
   3 frames (~0.3–1.0 s depending on voxel rate) confirms a false
   clear and resumes full speed into the invisible wall.
   Collision by dropout duration (both dropout modes pooled):
   <0.5 s 0.002, 0.5–1 s 0.027, 1–2 s 0.222, 2–3 s 0.495.
   OAT at placeholder base, coherent-partial margin: dropout
   0.5 s → +0.630 m, 1.0 s → +0.078, 2.0 s → −0.663 (censored).
   This is by design indistinguishable from obstacle recession —
   a gate-policy question for the coordinator (e.g. time-based,
   longer clear-confirmation), not fixable by placeholder tuning.
3. **Fresh-empty mitigation works relatively, not absolutely**:
   density-collapse capping cuts collision ~3.5× vs
   coherent-partial, but 11.6% still collide — close trigger
   distance plus creep at the 0.15 m/s collapse cap over a long
   dropout still reaches the wall.
4. **Pop-in risk is first-seen-distance risk**: collision
   0.966 [0.934, 0.983] when first seen <0.5 m, 0.642 at
   0.5–0.8 m, 0.287 at 0.8–0.966 m (inside gate stop distance),
   0.087 at 0.966–1.2 m, 0.017 beyond 1.2 m.
5. Cruise raises collision where it matters: coherent-partial
   0.210 (≤0.3 m/s) → 0.462 (0.55–0.6); pop-in 0.111 → 0.470.
   (Margin-vs-cruise Spearman is positive in gradual/fresh-empty
   only because higher cruise ⇒ larger gate stop distance ⇒
   stops farther away; that geometry confound is why sensitivity
   below is per-mode.) Travel-after-first-stop and
   halt-latency distributions are bimodal (median travel
   0.01–0.25 m, p90 ≈2.2 m) because the gate stops, speed drops,
   stop distance shrinks, and the dog creeps — first stop is not
   final halt. Do not quote their means.

## Sensitivity ranking — which placeholder dominates

Mean |Spearman vs margin| across modes where the parameter is
live (overall Spearman mixes inert parameters and the cruise
geometry confound; full table in JSON):

| Rank | Parameter | mean \|ρ\| | Note |
|---|---|---|---|
| 1 | pop-in first-seen distance | 0.80 (pop-in only) | appearance-delay ghosting |
| 2 | dropout duration | 0.45 (dropout modes) | ρ=−0.59 coherent, −0.30 fresh-empty |
| 3 | dropout trigger distance | 0.19 | |
| 4 | sensor latency (effective) | 0.13 | ρ −0.11…−0.17 per mode |
| 5 | brake deceleration | 0.13 | ρ +0.03 gradual … +0.22 pop-in |
| 6 | command latency | 0.11 | |
| 7 | voxel rate | 0.05 | sign flips: higher rate confirms false clears faster (frame-count thresholds) |

**Ghosting parameters dominate; the gate placeholders are
second-order in distribution** — but OAT probes show brake is a
cliff, not a slope: at placeholder base, brake 0.5→0.25 m/s²
takes pop-in margin +0.049 → −0.674 and coherent-partial
+0.078 → −0.663, while gradual stays +0.560. Sensor latency
0.30→0.80 s effective: pop-in +0.049 → −0.320, gradual
+0.630 → +0.489. Command latency 0.21→0.50 s: pop-in → −0.147.
Voxel-rate OAT exposes a frame-count artefact: coherent-partial
margin at 3 Hz +0.331 vs 10 Hz +0.048 (3-frame confirmation is
1.0 s at 3 Hz, 0.3 s at 10 Hz) — thresholds are in frames, so a
faster real stream weakens this defence unless rescaled.

## Speed cap implied if worst-case placeholders are true

Analytic pop-in margin (first acted on exactly at gate stop
distance, pop-in factor ignored = conservative):
margin = v·(0.51−L) + v²·(1−1/(2b)), base margin cancelling body
radius. **If true total latency L > 0.51 s and true brake
b < 0.5 m/s², margin < 0 for every v > 0 — no positive cruise
cap fixes pop-in-at-stop-distance; slowing only shrinks
penetration.** Penetration-≤0.05 m caps under those sets are
absurdly low (below), which is the point: the fix is measuring
L/b (T5/T7) and appearance behaviour, not a cap.

| Worst-case set (conditional) | L (s) | b | Margin @0.6/0.3 | Cap: pen ≤0.05 | Cap: first-seen 0.8 m, margin ≥0 / ≥0.10 | Cap: first-seen 1.2 m, margin ≥0 |
|---|---|---|---|---|---|---|
| placeholder-true | 0.51 | 0.50 | 0.000 / 0.000 | 0.60 | 0.50 / 0.43 | 0.60+ |
| claimed-worst, one dropped frame | 0.71 | 0.50 | −0.120 / −0.060 | 0.25 | 0.44 / 0.37 | 0.66 |
| sampled p95 latency + p5 brake | 1.10 | 0.275 | −0.650 / −0.252 | 0.076 | 0.30 / 0.26 | 0.46 |
| sampled p99 latency + p1 brake | 1.24 | 0.255 | −0.784 / −0.305 | 0.063 | 0.28 / 0.23 | 0.43 |
| ghost appearance 1 s (claimed, 1 source) | 1.51 | 0.50 | −0.600 / −0.300 | 0.05 | 0.28 / 0.23 | 0.46 |
| ghost appearance 3 s (claimed, 1 source) | 3.51 | 0.50 | −1.800 / −0.900 | 0.017 | 0.14 / 0.11 | 0.24 |

**Recommendation only (caps 0.6/0.8 unchanged): operating cruise
≤0.30 m/s until T5/T7 measure latency, brake and appearance
behaviour.** That is the fixed-first-seen-0.8 m cap under the
sampled-p95/p5 worst case and the ghost-1 s set, and it roughly
halves sampled collision vs cap cruise in coherent-partial/pop-in
bins — but it does not eliminate it (≤0.3 m/s bin still 0.210
coherent-partial, 0.111 pop-in, conditional). If T5 shows
appearance delay ≥1 s is real on this Air, even 0.30 is not
defensible near occlusions; if T5/T7 confirm placeholders, the
0.6 cap's gradual/pop-in margins stand as simulated.

## Caveats

Sim-only; wall + synthetic background, head-on, no avoidance
layer (CLAIMED absent for sport Move), no packet loss/heartbeat
faults (Cycle 1 covered those), body radius = base margin by
assumption, capture pose approximated at tick grid, sampled
distributions assumed — changing the tails changes every
fraction. Coherent-partial at 74% density is one point in a
space; a real partial dropout nearer the 0.65 coherent ratio
would degrade/cap instead. Reproduce:
`python3 tools/stop_distance_sweep.py --runs 8000 --seed 20261221
--out docs/reports/cycle3-stopsweep.json`;
tests `python3 tools/test_stop_distance_sweep.py` (13, fast).

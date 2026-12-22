# Cycle 5 Lane D — perception bench harness + budget error bars

Date: 2026-12-21. **SIM-ONLY. No camera, Pi, Hailo, YOLO weights, or
robot involved; every fps/latency below is arithmetic on ESTIMATE/
CLAIMED ranges or a synthetic stub on this sandbox CPU — NOT hardware
fps, never quote it as a measured detection rate.** Caps unchanged
(0.6/0.8), `patrol_os/perception.py` read-only (bugs reported §7, not
fixed), no network/downloads/spend/commit. Owned files only:
`hardware/bench/perception_pipeline.py` (new), `test_cycle5_perception.py`
(new, **26 tests**), this report. Bench layout was suitable, so the
harness follows it: mock default exit 0, `--real` exit 1 refusing to
fabricate fps (no wired camera/model path exists).

## 1. Harness (`hardware/bench/perception_pipeline.py`)

- `percentile` (type-7 linear interpolation, refuses empty/NaN/bool/
  out-of-range, never mutates input) + `summarize`
  (n/mean/min/p50/p90/p95/p99/max/population-stdev).
- `StageSpec`: lognormal stage latency. Presets are built from
  [low, high] ESTIMATE ranges (median = geometric mean, sigma makes
  [low, high] ≈ [p5, p95]) so the sampled distribution and the error
  bar are the same assumption. Ranges from
  `docs/research/cycle2-perception-budgets.md` A1–A4; the
  decode/resize split of its "+2–15 ms pre/post" is this lane's
  declared ESTIMATE split.
- `simulate_pipeline`: deterministic discrete-event sim, serial
  single worker, frames captured at `i/camera_fps`, seeded
  (`random.Random(seed)`, sampling in start order; same seed ⇒
  byte-identical result dict, pinned by test). Queue policies:
  `latest` (mailbox, new frame replaces oldest queued) vs `fifo`
  (bounded/unbounded, overflow drops new). Tie-break: completion,
  then start queued, then arrival. Every processed frame (empty
  scene) goes through the **real** `PerceptionPolicy.decide` at
  (capture, finish), so stale-stop counts are the policy's verdict.
  `blind_s` = time in [first capture, last finish] where the newest
  decision's frame was already older than `stale_s` (or none existed).
  `effective_fps_sim` = decisions per offered window, so keeping up
  reads exactly camera fps, never above.
- `watchdog_stop_time`: first tick strictly after
  `last_frame + stale_s` (age == stale_s is still fresh).
- `stop_zone_sensitivity`: Cycle-4 margin model over fps × latency
  with analytic derivatives.
- `time_synthetic_stages`: wall-clock stubs (byte-scan "decode",
  stride-slice "resize", arithmetic-loop "infer" — all labelled
  stand-ins) + **real** `YoloHarness.detect` + `PerceptionPolicy.decide`
  postprocess. Sandbox CPU only.

## 2. Budget error bars (ESTIMATE/CLAIMED, serial stages)

Total low/high are corner sums (all stages at low/high at once),
wider than a simulated total's p5/p95. Implied fps = 1000/total_ms,
assuming no cross-frame pipelining/overlap.

| Preset | Stage medians ms (decode/resize/infer/post) | Total low / median-sum / high ms | Implied serial fps low / median / high |
|---|---|---|---|
| hailo_claimed | 4.0 / 2.7 / 14.5 / 1.7 | 15.9 / 22.9 / 39.7 | 25.2 / 43.6 / 62.9 |
| pi_cpu_claimed | 4.0 / 2.7 / 158.1 / 1.7 | 128.4 / 166.6 / 223.0 | 4.5 / 6.0 / 7.8 |
| server_split_estimate | 12.3 encode / 12.6 RTT / 24.5 / 0.8 | 17.4 / 50.2 / 171.7 | 5.8 / 19.9 / 57.6 |

Read: **claimed infer fps is not pipeline fps.** Hailo's claimed
60–80 fps infer becomes 43.6 fps at median-sum once decode/resize/
post ESTIMATEs are added, and only the optimistic corner (62.9)
re-enters the claimed band. Pi-CPU brackets its claimed 5–8 fps only
at corners (4.5–7.8). Server-split's error bar spans 10×, driven by
the RTT range — and it conflicts with DECISIONS D-002 (local only);
priced here, not recommended. Widest relative bars are postprocess
(0.4–7.5 ms, NMS share unknown) and resize (1–7.5 ms): both are
cheap to measure on hardware and currently pure assumption.

## 3. Sim results (camera 15 fps CLAIMED, n=600 = 40 s offered, seed 0)

| Preset / queue | Processed | Dropped | Eff. decision fps (sim) | Age at decision p50/p95/max ms | Stale decisions | Blind s |
|---|---|---|---|---|---|---|
| hailo / latest-1 | 600 | 0 | 15.00 | 24 / 32 / 43 | 0 | 0.02 |
| hailo / fifo-4 | 600 | 0 | 15.00 | 24 / 32 / 43 | 0 | 0.02 |
| pi_cpu / latest-1 | 234 | 366 replaced (61%) | 5.85 | 204 / 260 / 284 | 0 | 0.18 |
| pi_cpu / fifo-4 | 237 | 363 overflow | 5.92* | 821 / 921 / 1067 | **234/237** | **40.3** |
| server / latest-1 | 534 | 66 replaced (11%) | 13.35 | 75 / 157 / 345 | 0 | 0.06 |
| server / fifo-4 | 576 | 24 overflow | 14.40* | 196 / 386 / 542 | 5 | 0.74 |

\* FIFO "throughput" includes draining stale backlog after the last
arrival — decisions about a world up to ~1 s old. Not useful fps.

**Queue policy is safety-critical, and it is currently unspecified
anywhere in the repo.** Under sustained overload a FIFO converts
overload into stale decisions: pi_cpu/fifo-4 spends 40.3 s blind
(of a ~40.7 s first-capture-to-last-finish span) and the policy (correctly) stale-stops on 99% of
frames — fail-closed but the dog never moves; without the stale
check the same queue would be driving on ~0.9 s-old frames. A
latest-frame mailbox (depth 1, replace queued) bounds age at
~one service time + one frame interval (p95 260 ms) with zero stale
decisions across seeds 0–4 (age p95 244–260 ms, max 274–335 ms,
eff. 5.85–6.00 fps; fifo stale 234–239/237ish, blind 40.2–40.4 s
every seed — not a seed artifact). Requirement for any real wiring:
**latest-mailbox depth 1 (or drop-oldest), never FIFO.**

Camera-rate sweep, pi_cpu/latest, seed 0: decision rate saturates at
~5.85 fps for camera 8/15/30 fps (drops 27%/61%/81%); higher camera
fps still buys fresher decisions (age p95 305→260→230 ms) because
the mailbox holds a newer frame. At camera 5 fps there are no drops
but decision-gap p95 is 255 ms (vs 216 ms at 15 fps) — confirmation
span is worse despite "no drops". Hailo preset keeps up at camera
15/30 fps, saturates ~40.5 fps at camera 60 (195 dropped).

Thermal-throttle scenario (pi_cpu infer median ×2, ESTIMATE, 15 fps,
latest): eff. 3.02 fps, age p50/p95/max 366/470/519 ms, only 1/121
decisions stale — but **blind 24.3 s** (longest gap 0.37 s): the
fresh-knowledge window per decision (stale_s − age ≈ 0.13 s) no
longer covers the ~0.33 s decision gap. Availability collapses via
blind coverage *before* stale decisions appear; a watchdog would
stop the dog most of the time. `stale_decisions` alone is the wrong
health metric — track blind fraction / decision-gap p95.

## 4. Stale-frame stop timing

Policy rule: age > `stale_s` (0.5 s) stops; age == 0.5 is fresh;
future > 50 ms stops (both pinned by test, incl. NaN/inf/None/str
timestamps). But `decide()` only runs when called — see bug B1.
With a watchdog ticking `decide` (last frame t=0, stale 0.5):

| Tick Hz | 5 | 10 | 20 | 50 |
|---|---|---|---|---|
| Stop at s | 0.60 | 0.60 | 0.55 | 0.52 |
| Delay past deadline | 0.10 | 0.10 | 0.05 | 0.02 |

Worst delay = one tick period; phase matters (a tick landing exactly
on the deadline does not stop). A 20 Hz tick (governor rate) bounds
extra blindness to ≤50 ms = ≤0.10 m at 2 m/s closing — inside the
latency error bar, but only if the tick exists.

## 5. Stop-zone sensitivity (ESTIMATE model, closing 2.0, dog 0.6, confirm 2)

Required zone m; latency is beyond frame intervals (0.5 row =
stale-age-corrected sizing, Cycle 4 closing):

| fps | latency 0 | 0.21 | 0.5 |
|---|---|---|---|
| 2 | 4.34 | 4.76 | 5.34 |
| 3 | 3.67 | 4.09 | 4.67 |
| 5 | 3.14 | 3.56 | 4.14 |
| 8 | 2.84 | 3.26 | 3.84 |
| 10 | 2.74 | 3.16 | 3.74 |
| 15 | 2.61 | 3.03 | 3.61 |
| 30 | 2.47 | 2.89 | 3.47 |

Derivatives (exact, finite-difference-checked in tests):
∂zone/∂latency = closing = 2.0 m per second of latency uncertainty;
∂zone/∂fps = −closing·confirm/fps² = −0.16 m/fps at 5 fps,
−0.018 m/fps at 15 fps. So **latency uncertainty dominates fps
uncertainty**: the 0.21→0.5 s latency correction (+0.58 m) is worth
more than the whole claimed Pi-CPU fps range 5→8 (−0.30 m). Zone
floor at infinite fps/zero latency is 2.34 m (base 0.30 + dog brake
0.36 + person-during-brake 1.68) — brake rate and dog speed, both
unmeasured, bound everything.

Wiring guidance: `PerceptionPolicy(assumed_fps=...)` must be set from
**decision rate, not camera or infer fps**. In the pi_cpu sim the
camera is 15 fps but decisions arrive at 5.85 fps mean / 4.63 fps at
gap-p95 (216 ms); sizing at 15 fps gives zone 3.61 m vs 4.02 m
(mean-rate) or 4.20 m (gap-p95 rate) at latency 0.5 — a 0.4–0.6 m
undersize from using the wrong fps. Use 1/gap_p95 from bench.

## 6. Wall-clock stubs (sandbox only)

AMD EPYC 9D25 x86_64, Python 3.12.3, 120 frames 640×480, 20
detections, two runs, µs p50/p95: decode_stub (byte scan, NOT decode)
1955–1991 / 2769–2964; resize_stub (stride slice) 42–43 / 51–80;
infer_stub (arithmetic loop, NOT YOLO) 163–168 / 186–289;
**postprocess_real (real harness+policy) 117–126 / 149–287**,
consistent with Cycle 2's measured full policy path (median
121–172 µs at n=20) — the only number here that describes real code,
and it describes this CPU, not a Pi (Cycle 2 A1: ×3–10 ESTIMATE).
Checksum deterministic across runs (44472); timings are not asserted
in tests.

## 7. Bugs / gaps found (reported, not fixed — perception.py read-only)

- **B1 (wiring, highest): no production caller.** `PerceptionPolicy`
  and `YoloHarness` are referenced only by `patrol_os/__init__.py`
  exports and tests; `behaviors.arbitrate` consumes a decision
  nothing produces. If frames stop, the policy never fires a stale
  stop by itself — it needs a watchdog tick calling `decide` (or an
  explicit frame-age check in the brain loop). Governor
  heartbeat/voxel staleness are different streams and do not cover a
  hung camera/inference with a live brain.
- **B2: low effective fps never confirms a person.** Confirm horizon
  is `stale_s × confirm_window` = 1.5 s of frame_t. At 0.5 fps
  effective, a close person alerts+slows forever, never stops; at
  1 fps with one empty frame between sightings, same. Reachable via
  thermal throttle (×2 infer ⇒ 3 fps; ×6 ⇒ ~1 fps) or a slow camera
  mode. Pinned in `TestPinnedKnownBugsCycle5`. Fix direction (owner):
  horizon from measured decision gap, or confirm on sighting count
  with a much longer horizon + stale check doing the time bounding.
- **B3: dict backend reads as clear.** `YoloHarness` backend returning
  `{"person": 0.9}` iterates keys, drops them invalid, returns `[]`
  (clear) instead of raising like None/str/non-iterable do. Any
  mapping/bytes-like wrong-type return with ≤300 items is a silent
  clear. Pinned by test.
- **B4: `simulate_approach(dt<=0)` hangs.** `dt`/`max_t` are the only
  unvalidated inputs; dt=0 with stationary dog+person and dt<0 both
  loop forever (verified with `timeout`, exit 124). Sim-only, but a
  hung sim in a sweep stalls the lane.
- **B5: held stop re-armed after far alert.** Confirmed close stop →
  confirmed far alert → one empty frame returns the held stop again
  (held action is never downgraded by a confirmed alert; stale/None/
  flood branches also leave it set). Fail-safe direction, real
  availability cost in crowds. Pinned by test.
- Minor: `confirm_frames=None` raises TypeError not ValueError (both
  policy and margin model); `stale_s=1e9` and `confirm_window=100000`
  accepted (sightings 40000 s apart confirm — config footgun);
  `Detection.valid` accepts bbox x+w>1; future-tolerance boundary is
  float-magnitude-dependent (frame 10.0/now 9.95 stops, frame 0.0/
  now −0.05 clears); `apply_to_intent` clear/alert with scale 0
  yields a move intent at vx=0 rather than a stop intent.

## 8. What the hardware bench must record (replaces each ESTIMATE)

Per run: exact Pi/accelerator/camera, frame size+format, model +
weights hash, ambient, throttled flag, clip set. Per stage
(decode/resize/infer/postprocess incl. NMS): p50/p95/p99/max over
≥600 frames after warmup, plus end-to-end capture→decision age
percentiles, decision-gap p95, drop counts by policy (latest-1),
blind fraction, and a frames-stop watchdog test (kill camera,
measure stop latency vs §4). Then: `assumed_fps := 1/gap_p95`,
latency := age_p95 beyond frame intervals, re-derive zone from §5.
Until then every number above stays ESTIMATE/CLAIMED.

## Verification

`python3 -m unittest test_cycle5_perception` → **26 tests OK** (new).
Regression: `test_cycle5_perception test_cycle4_perception
test_cycle2_perception test_perception_behaviors
test_legacy_hardening` → **99 tests OK** (26 new + 73 prior).
`python3 -m unittest discover -s hardware/bench -p 'test_*.py'` →
**22 tests OK**. CLI: `--mock` exit 0, `--real` exit 1.
`patrol_os/perception.py` untouched.

## Remaining UNKNOWN

Real stage latencies/fps/age on Pi+Hailo or Pi-CPU (bench, §8);
camera format/rate (decode bar is a guess until then); NMS share of
postprocess; whether latest-mailbox + watchdog get wired (B1) and
confirm horizon fixed for throttled rates (B2); brake/latency inputs
to §5 still placeholders. Dynamic zones stay opt-in until bench
decision-gap exists to set `assumed_fps` from.

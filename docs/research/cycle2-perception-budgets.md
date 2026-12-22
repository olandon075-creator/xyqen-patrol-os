# Cycle 2 — Perception/compute budgets (Lane C)

Date: 2026-12-20. **Nothing here is a Pi, Hailo, YOLO, or camera
measurement.** Three kinds of numbers, never mixed:

- **MEASURED (this sandbox only)** — Python policy path timed locally.
- **CLAIMED** — external/repo claims, unverified on Landon's Air or any
  Pi (see `docs/CLAIMS.md`, `hardware/bench/README.md`).
- **ESTIMATE** — planning assumption with an explicit range. The range
  is the error bar; it is not a confidence interval and must be
  replaced by `hardware/bench/` results on real parts before any
  purchase or safety decision depends on it.

## 1. Measured: policy path on this sandbox

Machine: AMD EPYC 9D25 (x86_64, 4 vCPU visible, shared/noisy),
Python 3.12.3, Linux 7.0. Method: synthetic detections, batches
calibrated to ≥20 ms, 15 batches, median of batch means; two full
runs, reported as the range across runs. "p95batch" = 95th percentile
of batch means, **not** per-call p95. Inference, decode, and camera
are not in these numbers at all.

| Path | n detections | Median (2 runs) | p95batch |
|---|---|---|---|
| `PerceptionPolicy.decide` | 0 | 2.6–2.7 µs | 2.8–5.6 µs |
| | 1 | 8.5–11.3 µs | ~29 µs |
| | 5 | ~28 µs | 30–33 µs |
| | 20 | 53–54 µs | 110–113 µs |
| | 100 | 234–397 µs | 239–474 µs |
| | 300 (cap) | 702–939 µs | 1.38–2.05 ms |
| | 301 / 1k / 10k (flood → stop) | 1.8–2.9 µs | 1.9–5.4 µs |
| `YoloHarness.detect` (validate+filter) | 1 | ~6.8 µs | ~9 µs |
| | 20 | 62–101 µs | 110–232 µs |
| | 100 | 293–512 µs | 302–705 µs |
| | 300 | 875–986 µs | 0.97–1.59 ms |
| Full path harness+decide+apply+arbitrate+battery+thermal | 20 | 121–172 µs | 284–346 µs |
| `Detection()` + `valid()` | 1 | ~2.8 µs | 2.8–5.2 µs |

Pre-fix flood cost for contrast (single probe): `decide` with
100,000 detections took ~251 ms — half the 0.5 s stale budget on this
fast CPU, before any Pi slowdown. Post-fix it is ~3 µs (cap check
first, stop). Validation is ~2–3 µs/detection and dominates the
policy path; the decision logic itself is noise.

Frame-size proxy (memcpy of a raw RGB buffer, **not** decode or
inference): 640×480 (0.92 MB) 24–33 µs; 1280×720 (2.76 MB)
105–147 µs; 1920×1080 (6.22 MB) 246–400 µs. A naive Python
per-pixel pass extrapolates to ESTIMATE ~5–10 ms (480p) / ~15 ms
(720p) / ~34–85 ms (1080p) per frame on this CPU — the policy must
never touch pixels in Python; it doesn't (label+conf+bbox only).

## 2. ESTIMATE: Pi-class vs home-server split

Assumptions (each is a placeholder to bench, not a spec):

- **A1 Pi slowdown:** Pi-class single-core Python ESTIMATE 3–10×
  slower than this EPYC core (covers older Pi + thermal throttling).
- **A2 Inference:** CLAIMED Hailo-8 YOLO ~60–80 fps ⇒ 12.5–16.7
  ms/frame arithmetic; CLAIMED Pi-CPU fallback ~5–8 fps ⇒ 125–200
  ms/frame. Both from `hardware/bench/README.md`, unverified.
  Pre/post-processing ESTIMATE +2–15 ms/frame either way.
- **A3 Camera:** CLAIMED 720p15, and CLAIMS.md notes even that is
  weak (1280×720 was an example window size). Frame interval at
  15 fps = 66.7 ms arithmetic; at 5 fps = 200 ms.
- **A4 Split link:** LAN RTT ESTIMATE 2–20 ms wired, 10–80 ms Wi-Fi
  (jitter tails worse); JPEG encode on Pi ESTIMATE 5–30 ms/frame at
  720p; server decode+infer ESTIMATE 10–60 ms/frame depending on
  GPU/CPU — all unmeasured.
- **A5 Power/thermal:** Pi+accelerator under load ESTIMATE 8–18 W,
  idle ESTIMATE 3–6 W, from the power bank (no dock power, D-001).
  Enclosed-backpack thermals UNKNOWN; ThermalGuard warn/throttle/
  stop at 70/80/90 °C is policy, not a measured curve. Bench order
  per `hardware/bench/README.md`: brownout → thermal → YOLO → soak.

| Budget line | Pi-class local | Server split (Pi = camera+policy) |
|---|---|---|
| Policy path/frame, n=20 | ESTIMATE 0.36–1.7 ms (A1 × measured) | same, stays local |
| Policy path/frame, n=300 cap | ESTIMATE 2.1–9.4 ms | same, stays local |
| Policy CPU at 15 fps, n=20 | ESTIMATE ~0.5–2.6% of one core | same |
| Inference/frame | CLAIMED 12.5–16.7 ms (Hailo) or 125–200 ms (CPU) + ESTIMATE 2–15 ms pre/post | ESTIMATE 10–60 ms server + encode 5–30 ms + RTT 2–80 ms |
| Frame bandwidth | 0 (local) | arithmetic: raw 720p15 RGB = 332 Mbps; JPEG ESTIMATE 30–200 KB/frame ⇒ 3.6–24 Mbps at 15 fps; 480p raw = 111 Mbps |
| Extra failure modes | thermal throttle, brownout | + link loss/jitter = stale frames = policy stop (fail-closed, availability loss), clock sync |
| Battery cost | ESTIMATE 8–18 W load (A5) | ESTIMATE lower Pi load, server on wall power; radio TX cost unmeasured |

Read: **the policy path is never the bottleneck** — even at the
300-detection cap and 10× Pi slowdown it fits in a 15 fps frame
interval with ~7× headroom. Inference rate and the 2-frame
confirmation rule dominate stop latency. Split-compute only wins if
local inference is CPU-only *and* the link is wired/low-jitter; it
buys inference speed with a new stale-frame failure mode. If the
Hailo claim is even half true, local wins on latency, bandwidth,
privacy (D-002 local-only), and failure modes. All conditional on
bench results that do not exist yet.

## 3. Stop-latency arithmetic (inputs labelled, math exact)

Worst case: person enters the stop zone just after a frame. First
sighting = alert+slow (Cycle 2 fix; was full speed), second =
confirmed stop. Distance closed before the stop *decision* (excludes
governor tick ≤50 ms at proven 20 Hz, and CLAIMED ~1 s Move decay —
both add more):

| Effective fps | 1 frame @2.0 m/s closing* | 2 frames @2.0 m/s | 2 frames @3.0 m/s |
|---|---|---|---|
| 2 | 1.00 m | 2.00 m | 3.00 m |
| 5 (CLAIMED Pi-CPU low end) | 0.40 m | 0.80 m | 1.20 m |
| 8 (CLAIMED Pi-CPU high end) | 0.25 m | 0.50 m | 0.75 m |
| 15 (CLAIMED camera) | 0.13 m | 0.27 m | 0.40 m |
| 30 | 0.07 m | 0.13 m | 0.20 m |

\* Closing speed ESTIMATE: dog at 0.6 m/s cap + walking person
~1.4 m/s = 2.0 m/s; 3.0 m/s = running child/dog lunging. Unmeasured.

Against `stop_m=1.5` / `slow_m=3.0` (uncalibrated, CLAIMS.md): at
CLAIMED Pi-CPU rates the confirmation delay alone eats 0.5–0.8 m of
the 1.5 m stop zone at walking closing speed — thin, before Move
decay. Mitigations already in: unconfirmed-close slows immediately
(closing speed drops once slowed), slow zone starts at 3.0 m.
Options if bench confirms CPU-only rates: raise slow_m, lower cruise
speed when perception fps is low, or confirm_frames=1 for the stop
zone only (trades false-positive stops). Decision needs real fps +
real detection range; do not tune blind.

## 4. What would replace each ESTIMATE

- A1/A2/A5: `hardware/bench/{yolo_bench,thermal,brownout}.py --real`
  on the exact Pi+accelerator+bank+cable+mount (purchase approval
  first). Record ambient, clip set, throttled flag with every result.
- A3: T4/T5 camera measurement per
  `docs/research/t0-t5-measurement-protocol.md`.
- A4: only if split is seriously considered — ping/iperf + encode
  timing on the actual LAN, jitter percentiles not means.
- Policy path on Pi: rerun §1 method on-device; expect A1 range,
  investigate if outside it.

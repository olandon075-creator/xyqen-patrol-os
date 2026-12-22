# Deep Cycle 2, Lane C — perception budgets + adversarial perception

Scope honoured: only `patrol_os/perception.py`, `patrol_os/behaviors.py`,
new `test_cycle2_perception.py`, this report,
`docs/research/cycle2-perception-budgets.md`. No commit. No network,
downloads, spending, face ID. Mock/sim only; no Pi/YOLO fps claimed.

## Benchmark (measured, this sandbox only)

AMD EPYC 9D25 x86_64, 4 vCPU, Python 3.12.3; synthetic detections,
2 runs, ranges reported. Full table + ESTIMATE budget (Pi vs server,
assumptions A1–A5, error-bar ranges) in
`docs/research/cycle2-perception-budgets.md`. Headlines:

- Full policy path (harness+decide+apply+arbitrate) at 20 detections:
  121–172 µs/frame. At the 300 cap: decide 0.70–0.94 ms.
- Pre-fix flood: 100k detections = ~251 ms in `decide` alone.
  Post-fix: ~3 µs (cap → stop).
- Policy is never the bottleneck (ESTIMATE ≤9.4 ms/frame on Pi-class
  at cap, 3–10× slowdown assumption); inference rate + 2-frame
  confirmation dominate stop latency. At CLAIMED Pi-CPU 5–8 fps,
  confirmation delay closes 0.5–0.8 m at 2.0 m/s closing speed
  against a 1.5 m stop zone — thin. Hailo/server numbers remain
  CLAIMED/ESTIMATE, bench-gated.

## Adversarial findings — all fixed fail-closed, each pinned by a test

Perception (`patrol_os/perception.py`):

1. **Unconfirmed close person = full speed.** First sighting at
   0.3 m returned alert scale 1.0 until frame 2 confirmed. Now
   unconfirmed slow/stop-zone sightings slow immediately
   (scale=slow_scale, still alert — FP guard blocks stop, not slow).
2. **Far range overrode huge bbox** (8 m + bbox h=0.95 → alert).
   Closeness is now worst-of range-based and bbox-based.
3. **Detection flood DoS** (100k → 251 ms). `MAX_DETECTIONS=300`:
   policy stops above cap; harness truncates at 301 and counts
   truncated calls, so validation CPU is bounded and policy sees it.
4. **Out-of-order/replayed frame could confirm** (t=10.0 then 9.9).
   Non-monotonic `frame_t` → stop, history cleared; recovery needs
   two fresh monotonic frames. (Genuine camera clock reset needs a
   fresh policy — documented in code.)
5. **`decide(None)` = clear.** None is backend failure, not an empty
   scene → stop. ⚠️ Breaks one legacy assertion, see below.
6. **Backend crash/None/str return read as clear** via `[]`.
   `YoloHarness.detect` now raises RuntimeError + sets `last_error`;
   caller must stop (or brain death → heartbeat stop).
7. **Bad config silently disabled perception** (`conf_min=2` → never
   sees a person; inverted stop/slow; `stale_s=0`). Constructor now
   validates ranges/order, confirm counts are real ints.
8. **`apply_to_intent` passed unknown actions at full speed**;
   bool scale passed. Unknown action / bool / NaN scale → stop.

Behaviors (`patrol_os/behaviors.py`):

9. **NaN battery thresholds = patrol**; implausible pct (999/−5/bool)
   patrolled. Config validated; out-of-range pct → sit.
10. **Arbitrate crashed** on None perception / short thermal tuple,
    and **patrolled** on unknown perception/thermal actions. All
    malformed → stop. (NaN scale → slow-at-0.0 kept: legacy-pinned
    label, speed identical to stop.)
11. Thermal inverted thresholds / bool temp (`True`=1 °C → clear):
    config validated, bool temp → stop.
12. Duty cycle wrapped corrupt clocks (−60 min → 23:00 patrol);
    NaN windows accepted. Minute must be in [0,1440), windows
    validated.
13. Retention with NaN `now`/segment metadata planned nothing and
    kept recording into a full disk. Malformed → stop recording,
    prune refused.
14. AprilTag: implied pose 100 m from the tag it "saw" was accepted
    if it agreed with the estimate; confidence >1 accepted. Added
    `max_range_m=15` ESTIMATE sighting-range cap + confidence/tag
    validation. Uncalibrated until T5, wide on purpose.

Attacked, already held (no change): conf flicker 0.51/0.49/0.51
confirms via 2-of-3; conf exactly 0.5 counts; same-frame burst
cannot confirm; stale-then-fresh needs two fresh frames; bbox
scale jump small→huge stops once confirmed; thermal+person+battery
arbitration matrix (12 combos) correct incl. return slowed by
person/thermal, sit > stop > return > rest > slow > patrol.

## Residuals (not fixed, deliberate)

- **Single-frame dropout clears a confirmed stop instantly**
  (stop → clear → stop lurch under flicker). A clear-hold would
  break `test_perception_behaviors.test_stale_frame_stops_and_
  clear_when_gone`, which pins immediate clear; that file is outside
  this lane. Recommend coordinator decide: 2-frame clear-hold +
  update that test, or accept lurch (governor graded stop softens
  the stop side, not the resume side).
- Stuck-at-100% battery / stuck-cool thermal sensor: undetectable
  at this layer; needs cross-checks (runtime vs pct, load vs temp)
  on hardware.
- Duplicate detections of one person inflate `persons` count;
  action unaffected. NMS is the backend's job.
- Detection at frame edge / partial bbox: closeness uses height
  only; no bearing. Governor obstacle gate is the spatial layer.

## Tests — honest counts

- New `test_cycle2_perception.py`: **24 tests, all pass.**
- `test_perception_behaviors.py` (existing): 14/14 pass.
- `test_legacy_hardening.py`: 19/20 — **1 intentional break**:
  `test_future_and_nan_frame_is_stop` line 159 pins
  `decide(None, 10, 10).action == "clear"`. Finding 5 changes this
  to `"stop"` on purpose; coordinator should update that assertion
  (one line) rather than revert the fix.
- Full root discover during lane (other lanes editing concurrently):
  217 ran, 2 failures at that moment — one was the legacy line
  above, the other (NaN-scale label) since reverted to legacy
  behaviour. Coordinator to re-verify at cycle close; do not quote
  217 as this lane's count.

# Deep Cycle 5 — close (2026-12-21, final cycle before 06:00 hard stop)

SIM/MOCK ONLY. Nothing proven on a real Go2 Air; no robot bought,
connected, or commanded. Caps 0.6/0.8 unchanged;
RealWebRTCAdapter still refuses; no spend/root/flash/signups.

## Suite at close (coordinator re-verified, 04:43 EST run)
Root discover 725 OK + bench 22 + tools/first_boot 11 +
route-envelope 7 (direct) + stop-sweep 13 (direct) = **778 total**
(same consistent formula as Cycles 3–4), 0 expected failures.
Hardware sensitivity 28 also green, outside that formula.
Cycle 5 added 240 root tests (lanes 155 + reviewer 31 + 5b 20 + 5c 17 + 5d 17).

## Lanes
- A adversarial governor round 2: gate verdict validated at sole
  egress (scale 2.0/NaN/malformed/raising gate now obstacle-stops,
  was Move past cap / crash); per-component gate-latency
  validation for geofence shrink.
- B combined route+gate Monte Carlo, 5,000 runs seed 20261221
  (conditional, assumed distributions, centre-disc collision
  definition): overall collision 0.101 [0.093,0.110], excursion
  0/5000, clean completion 0.597. Coherent-partial worst (0.223),
  pop-in 0.138, gradual 0.026, fresh-empty 0.018. Completion is
  cruise/inset-bound, not gate-bound. Measure appearance distance
  + sensor latency first (T5).
- C firmware/AES research: AES key needs app bind + bound account
  (not root), Unitree cloud holds a copy — fetch once, 0600, then
  internet-block dog; forced update unproven (UNKNOWN, T1);
  single-client stands with a legacy conflict flagged; sport
  1008 unfiltered remains inference, assume zero avoidance
  protection; voxel rate UNKNOWN, counted families ~5–7 Hz.
- D perception bench harness (ESTIMATE only): claimed infer fps
  is not pipeline fps (Hailo 43.6 median-sum, Pi-CPU 4.5–7.8);
  latest-mailbox depth-1 is safety-critical, FIFO = stale
  decisions/blindness; latency uncertainty dominates fps for
  stop-zone sizing; size from decision rate (1/gap_p95).
- E Nav2 replay corpus: unremembered first presentations replayed
  later (fixed: remember every finite stamp); delayed pre-cancel
  stream undid zero cancel (fixed: monotonic cancel floor).
- F thermal/FMEA/ops: centre-case sun patrol fails ≥30 °C,
  high-bar75 full-duty sun only ≤~11 °C; Columbia July midday sun
  not supported, shade/morning/evening is; FMEA F13–F17 added;
  dashboard/systemd floor pinned statically.

## Reviewer + closing
Reviewer: 31 probes, 17 breaks (3 P1). Closing fixed all 17;
see cycle5-closing.md. This 04:43 run found closing code in-tree
uncommitted with docs missing, verified full suite, and wrote
the closing/cycle/final docs + commit. No new track started
(05:15 stop-new-work rule).

## Self-audit / overclaims check
Sim fractions conditional, definitions attached. Perception
watchdog is stop-only and producer-unwired — not "perception
integrated". AES/voxel/avoidance claims keep source-family
caveats. Thermal/solar numbers ESTIMATE with an unresolved
coupling inconsistency. Nothing here is a robot number; T0–T11
+ Landon's recorded enable still gate any real motion.

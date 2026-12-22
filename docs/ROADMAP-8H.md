# XYQEN Patrol OS — 8-hour roadmap

> **Historical plan (2026-12-20/21), stale as a plan** — hour
> checkboxes were never ticked; the addendum at the end is the run
> log. Current state: `STATUS.md`; counts: `tools/count_tests.py`
> (D-006, 900 total on 2026-12-21); decisions: `decisions/`.

One focused 8-hour block. Mock-first: everything that can be proven
without the dog gets proven without the dog. Hardware steps are
read-only/measurement until the T0–T11 gates say otherwise.

**Binding constraints (DECISIONS.md D-001, safety override):**
NO root/flash/jailbreak · NO disabling safety/avoidance for patrol ·
governor sole motion egress, caps 0.6 m/s / 0.8 rad/s unchanged ·
real adapter refuses motion until T0–T11 + Landon's recorded enable ·
no spending · no battery tapping (companion power = own USB bank).

**Starting point (Phase 0, done):** v0 mock-complete, 29/29 tests pass,
governor/port/obstacle read and verified against D-001, CLAIMS.md
ledger written. Real adapter is a refusing stub. Nothing proven on a
real Air.

## Hour 0–1 — Lock the baseline
- [ ] Re-run full suite; record count/pass in `docs/reports/`.
      (`python3 -m unittest test_patrol_air test_patrol_os_v0 -v`)
- [ ] Grep audit: no code path outside governor/bodyd holds an adapter
      or calls `move`; no cap constants anywhere except `governor.py`.
- [ ] Confirm `RealWebRTCAdapter` still refuses all motion calls;
      add a regression test if any call is untested.
- Gate: suite green + audit clean, or stop and fix before new work.

## Hour 1–3 — Harden the governor in sim (no hardware)
- [ ] Fault-injection gaps: simultaneous faults (obstacle + heartbeat
      loss), intent spam, clock going backwards, NaN/inf intent values,
      empty/degenerate geofence polygon, voxel points with bad types.
- [ ] Property checks: emitted Move never exceeds 0.6/0.8 for any
      intent; Damp never emitted while speed > 0.01 except standstill
      ESTOP; no Move after ESTOP/FAULT/HELD without ack.
- [ ] Audit log: tamper-detection test (mutate an entry, chain fails).
- Gate: new tests pass; caps and stop semantics unchanged.

## Hour 3–4 — Replay + dashboard truthfulness
- [ ] Build a synthetic recorded session (JSONL) exercising obstacle
      stop, geofence hold, link loss; replay through governor and
      assert command sequence.
- [ ] Dashboard: every tile labelled MOCK/REPLAY/REAL from
      `RobotState.source`; latched e-stop sends intent only (never a
      direct adapter call); no tile shows invented robot numbers.
- Gate: dashboard cannot display mock data as real.

## Hour 4–5 — First-test prep (paper only, dog still sealed/off)
- [ ] Write T0–T11 checklist as a runnable doc: exact steps, expected
      observation, pass/fail, abort condition per step. Order:
      bind → record firmware → NO update → block dog internet/MAC at
      router → log AP IP → read-only driver examples → camera →
      voxel → pose → sport (only if all prior pass).
- [ ] Measurement sheets ready: voxel rate, video latency, pose
      drift, Move halt time, link-loss behaviour — blank tables, no
      pre-filled "expected" numbers passed off as results.
- [ ] Abort rules written down: forced firmware update, any step
      requiring root/flash, avoidance-off, or battery tapping = stop,
      record in DECISIONS.md, do not improvise around D-001.
- Gate: checklist reviewed; Landon present for any hardware step.

## Hour 5–7 — Hardware T0–T5, read-only (only with Landon + real Air)
- [ ] T0/T1: unbox/bind, record shipped firmware, decline/disable
      auto-update, note any forced-update prompt verbatim.
- [ ] T2: LAN-only setup, block dog internet at router, log actual
      AP IP (claimed 192.168.12.1 — verify, don't assume).
- [ ] T3/T4: read-only WebRTC connect (unofficial route); measure
      voxel rate/latency; confirm voxel-map-not-raw-cloud claim.
- [ ] T5: camera resolution/rate/latency; pose topic existence and
      stationary drift.
- [ ] Move every verified item in CLAIMS.md CLAIMED → PROVEN (with
      firmware version + date) or → UNKNOWN/failed. No silent upgrades.
- Gate: any D-001 conflict = stop hardware work, finish in sim.
  **No motion commands in this block.** Real adapter stays refusing.

## Hour 7–8 — Report and decide next block
- [ ] `docs/reports/` entry: tests run, measurements taken (raw
      numbers + conditions), claims moved, blockers.
- [ ] Update CLAIMS.md and DECISIONS.md; list exactly what T6–T11
      (sport control, halt/link-loss, graded stop, cardboard obstacle)
      still needs before the real adapter may be implemented.
- [ ] Explicit go/no-go for implementing `RealWebRTCAdapter` behind
      the same RobotPort — governor unchanged either way. Default is
      no-go until T0–T11 pass and Landon records the enable decision.
- Gate: report written; nothing claimed beyond evidence.

## Explicitly out of scope for these 8 hours
- Root/flash/jailbreak or any firmware modification (D-001).
- Disabling safety/avoidance, raising caps, bypassing the governor.
- Implementing/enabling real motion before T0–T11 + recorded enable.
- Purchases of any kind; tapping the dog's battery for power.
- Unattended patrol/guard claims.

## Extended heavy-compute addendum — Deep Cycles (started 2026-12-20)

- Hard stop: Mon 2026-12-21 06:00 America/New_York. Stop new work
  05:15, final report + wrap-up by 05:50. Hourly cron
  `patrol-os-8h-autonomous` continues cycles after Deep Cycle 1.
- Deep Cycle 1 start: Sun 2026-12-20 20:43:49 EST (01:43:49 UTC).
  Remaining at start: 557 minutes to hard stop.
- Token budget: 500,000,000 (addendum). Tracked in
  `docs/reports/budget-ledger.md`; exact per-agent token counts are
  not exposed to the coordinator, so ledger records ESTIMATE ranges
  and what each cycle bought — never invented precision.
- Cycle 1 lanes: A adversarial governor fuzz/property/mutation,
  B Monte Carlo (drift/latency/dropout/brake), C graded-stop
  state-machine exhaustive exploration, D source convergence on
  Move-halt / avoidance-vs-Move / voxel latency UNKNOWNs.
  Independent reviewer lane after A–D land.

- Deep Cycle 2: Sun 2026-12-20 21:43 EST start (497 min to hard
  stop), 22:33 EST close (447 min remaining). Lanes: A voxel
  ghosting, B Nav2 replay, C perception budgets, D hardware/FMEA,
  E ops/runbook, F route envelope + audit checkpoint; independent
  reviewer broke 16/21 probes, closing lane fixed all (21/21).
  Suite 346 total coordinator-verified. Next cycle targets:
  audit-checkpoint governor wiring, research track (range_obstacle
  / avoidance state), business/legal informational last, dashboard
  disconnect latch + default token/source trust.

- Deep Cycle 3: Sun 2026-12-20 23:43 EST start (377 min to hard
  stop 06:00; 05:15 stop new work). Baseline re-verified before
  lanes: root 298 + tools 8 + hardware 28 + bench 5 + envelope 7
  = 346 total, caps 0.6/0.8. Lanes: A audit-checkpoint governor
  wiring, B dashboard disconnect latch + default token/source
  trust, C range_obstacle/avoidance-state research, D stop-distance
  sweep Monte Carlo, E T5 method-conflict runbook fix, F fault-soup
  soak >=100k ticks. Independent reviewer after lanes land.

- Deep Cycle 3 close: 2026-12-21 ~00:55 EST (305 min to hard stop;
  05:15 stop new work). 436 tests coordinator-verified, committed.
  Reviewer breaks + soak repros all fixed. Next (Cycle 4) targets:
  coherent-partial clear-confirmation gate policy (time-based),
  ack/reanchor auth boundary, person-stop closing-speed margin,
  Nav2 clock/jitter, bank runtime bench, business/legal info last.
- Deep Cycle 4: 2026-12-21 ~00:55 EST start (305 min remaining).
- Deep Cycle 4 close: 2026-12-21 ~01:45 EST (255 min to hard stop). 538 tests coordinator-verified, committed. Next (Cycle 5): adversarial governor round 2 (mutation), heavy sim route+gate combined, protocol research (firmware/AES), perception bench harness, ROS2 replay corpus, hardware thermal/FMEA update, ops dashboard walk. Business/legal track dropped after 1 informational cycle (no decision pending).
- Deep Cycle 5 close: 2026-12-21 04:43 EST run verified closing
  code already in tree (17/17 reviewer breaks fixed), full suite
  778 total green (incl. reviewer-5b/5c fixes), caps 0.6/0.8, real adapter refusing. Final
  report addendum written; no new work after 05:15, hard stop
  06:00. Next step is Landon's: T0–T5 read-only first boot
  approval (no motion/spend), then T6–T11 before any real
  adapter enable decision.
- Final wrap-up run: Mon 2026-12-21 05:43 EST (~17 min to hard
  stop, past 05:15 stop-new-work; no new track started).
  Independently re-verified: root 725 OK + bench 22 + first_boot
  11 + route-envelope 7 + stop-sweep 13 = 778 total green, plus
  hardware sensitivity 28 green outside formula; caps 0.6/0.8,
  MOVE_HZ 20.0; git clean at 7ff752d before this note. Final
  report = docs/FINAL-REPORT-8H.md (incl. Deep Cycles 1-5
  addendum). SIM/MOCK ONLY; nothing proven on a real Air.
  Cron patrol-os-8h-autonomous removed at wrap-up per body
  instruction; nothing runs after 06:00 hard stop.

# Deep Cycle 5 Lane E — ROS2/Nav2 boundary replay corpus hardening

SIM-ONLY (rclpy absent, bridge mode asserted elsewhere); caps
0.6/0.8 unchanged; no network, spend, or commit. Owned files only:
`patrol_os/nav2_bridge.py` (two minimal fixes),
`test_cycle5_nav2.py` (new, 36 tests), this report.

## Corpus

Deterministic recorded-style sequences replayed through the real
BodyD/governor + MockAdapter, with per-event invariant checks
(`Corpus.play`): every new Move has hypot(vx,vy) <= 0.6 and
|vyaw| <= 0.8, never Move(0,0,0), no new Move while bridge
BLOCKED, |clock_offset_s| <= 2.25 and uncertainty <= 0.05 at all
times, seen-set <= 8192, alerts <= 200, corrected watermark moves
backwards only on a confirmed host-clock rebase. Sequences:
seeded jitter (sigma 10/50 ms, sorted arrivals = out-of-order),
burst delay, sustained delay, delay ramp, sender/host clock steps
fwd/back, slow drift, duplicate/out-of-order stamps, NaN/inf
axes/stamp/now, diagonal over-cap, stall-then-flood, zero/move
alternation flood, same-instant burst, two-publisher interleave,
healthy + unseen delayed duplicate, cancel-then-delayed-stream,
seen-set eviction flood, ESTOP/soft-disagreement latch semantics
(real governor + fake-body heartbeat/submit counts).

## Bugs found and fixed (both reproduced before the fix)

1. **Unremembered first presentations replayed later.**
   Only validated in-window stamps entered the seen-set. A packet
   stamped +3 s future was rejected at t=10 and **accepted with
   Move** when replayed at t=13; same class for stamps first
   shown with NaN velocity (then "fixed"), wrong frame, malformed
   dict (bool axis / bad covariance), during a host-clock-back
   anomaly, or with non-finite `now`. Fix: every finite raw stamp
   presented is remembered on first sight (best-effort extraction
   mirrors `Twist.from_dict` stamp precedence); the current sample
   is judged by seen-before-this-presentation, so first
   presentations are unaffected. All six variants now drop as
   replay; a genuinely new stamp still drives.
2. **Delayed pre-cancel stream undid a zero cancel.**
   Moving, zero cancel at stamp 11.0, then a never-seen stream
   generated 9.6–10.95 arriving with constant 1.5 s delay was
   learned as a −1.48 s clock offset after ~0.85 s stopped
   observation and **resumed motion (Move, MOVING) on pre-cancel
   commands**; same with an unstamped zero. Fix: a forwarded zero
   arms a monotonic raw-stamp floor (cancel stamp, or sender-clock
   estimate for unstamped zero); while that zero is the last
   forward, the learner cannot complete a rebase at/below the
   floor. A replayed older zero cannot lower the floor. Legit
   sender step-back after a cancel resumes stopped until raw
   stamps cross the cancel stamp (pinned: step −1 s, first accept
   at sample 20 vs 15 without the floor — bounded by the step).

## Cumulative clock-offset bound attacks (all held, exact counts)

- Host back-steps 0.5 s × 8: accepted per step
  [17,17,17,17,0,0,0,0], offset pinned at +2.02, then stopped.
  (Small host steps are absorbed by the sender-offset learner
  once `now` re-enters tolerance; the absolute estimate bound is
  what refuses step 5.)
- Sender slow drift −0.05 s/s to −3.5 s (1600 samples): 965
  accepted, 4 incremental rebases, offset −2.046, final IDLE —
  incremental rebasing cannot walk past the bound because the
  estimate is absolute.
- Mixed walk: sender −2 learn (first accept 15, offset −1.98) →
  host back 2 (host rebase 1, offset −0.03) → host back 2 (host
  rebase 2, offset +2.02) → host back 0.5 refused (0 accepted) →
  40-stamp pre-walk replay sweep: 0 accepted.
- Sender +2 learn then another +2 step: 0 accepted, offset stays
  +2.02, 1 rebase total.
- Declared offset at bound (+2.25) + host back 0.5: 0 accepted,
  offset unchanged. `max_clock_offset_s=30` clamped to 2.25
  (Cycle 4 closing item 5 re-pinned); +3 s stream never learned.
- Uncertainty widening: alternating age 1.0±0.06 learns offset
  −0.98 with uncertainty exactly at the 0.05 cap; corrected age
  0.54 accepted, 0.56 rejected, future age −0.09 accepted.

## Corpus results (exact, seeded)

- Jitter sigma 10 ms, 200 samples: 195 accepted, 0 truly stale
  (true age > 0.55), max accepted true age 0.047, replay-rej 0,
  rate-rej 5, MOVING. Sigma 50 ms: 147 accepted, 0 truly stale,
  max age 0.100, replay-rej 28, rate-rej 25, MOVING.
- Burst +0.8 s delay for 0.4 s of generations: 0 rebases, 0 truly
  stale accepted, recovers MOVING.
- Stall-then-flood: watchdog fires once; 100-sample flood at one
  instant: 1 forwarded, 50 rate-rejected, 49 future-rejected, no
  new Move; fresh stream afterwards is forwarded by the bridge
  (>150/200 accepted) but governor graded-stop Damp wins — no
  Move from cmd_vel alone, final IDLE. Same after NaN graded
  stop: bridge acceptance is not motion; operator stand required
  (governor-owned, bridge cannot stand the dog).
- Diagonal over-cap (9,9,9), (−9,3,−9), (0,−9,0.1), (3,−4,0):
  all clamped, hypot exactly 0.6, direction ratio preserved,
  yaws [0.8, −0.8, 0.1, 0.0], clamped count 4.
- NaN/inf corpus mid-stream (NaN vx, +inf vy, −inf yaw, NaN
  stamp, inf stamp, inf now): 0 new Moves, rejected_invalid 4,
  rejected_stale 2; every finite stamp shown is burned for replay.
- Duplicate/out-of-order (fake body): heartbeat only on the 2
  accepted moves, submits exactly [move, move, hold],
  rejected_replay 3; same-stamp zero stops, same-stamp move after
  it drops. Replayed old zero (age 0.4) still stops — fail-safe
  anyone-can-stop direction, pinned.
- Zero/move alternation at 5 ms × 50: 34 accepted, 5 Moves,
  9 zero stops, last command StopMove.
- Same-instant burst, 100 in-window stamps: 1 accepted, 99
  rate-rejected, watermark lead bounded by future tolerance,
  legit stamp resumes 50 ms later.
- Two publishers at −1.0/−1.4 s interleaved: 0 accepted, 0
  rebases. Healthy + unseen delayed duplicate (−0.8 s): delayed
  0 accepted, 0 rebases, offset stays 0.
- BLOCKED latch: ESTOP mid-stream — first sample forwarded
  (return True = submitted, not motion), governor wins, no Move,
  latch set; next 19 refused at bridge (rejected_blocked 19, no
  heartbeat/submit while blocked, fake-body exact); zero submits
  hold and does not clear latch; learner may rebase while blocked
  (1 rebase, 0 heartbeat) but cannot unblock, and human reset
  discards the learned offset; reset alone re-latches while
  governor hard; ack + reset resumes. Soft voxel-stale
  disagreement does not latch and recovers on fresh cmd_vel.

## Residuals (pinned, not hidden)

- **Sustained-delay ≡ offset equivalence unchanged** when there
  is no outstanding cancel: constant 0.8 s delay mid-motion
  learned at sample 15, 45/60 accepted, offset −0.78, MOVING —
  truly-old commands drive. Delay ramp 0→1.2 s: 570/600 accepted,
  365 truly stale, 2 rebases, offset −1.016. A cancel now breaks
  the equivalence for pre-cancel stamps only; post-cancel or
  no-cancel delayed streams remain indistinguishable from clock
  offset within the ±2.25 s bound. Governor dead-man/geofence/
  heartbeat remain the backstop.
- **Seen horizon counts presentations**: 9000 junk future stamps
  evict a future-dated stamp (seen exactly 8192, alerts 200),
  which then replays once fresh and is accepted — raising attack
  cost from 1 packet to 8192+, not eliminating it. Evicted old
  accepted stamps still fail the watermark (pinned).
- Non-numeric stamp representations (bool/str) are never valid
  stamps and are not remembered; a corrected retransmission is a
  new packet. Human reset clears seen-set/floor/offset by design
  (documented recovery; replay after reset is the human's call).
- Bridge return True means submitted to governor, not motion
  (ESTOP/soft-stop/graded-stop cases pinned). Malformed input
  graded-stops and Damps the dog; cmd_vel alone cannot resume —
  operator stand/ack required. Availability cost is deliberate.
- Nothing here is proven on a real Air or a live ROS2 graph;
  rclpy absent, SIM-ONLY, DDS behaviour is modelled, not measured.

## Verification

- `test_cycle5_nav2.py`: **36 tests OK**.
- Nav2 files together (`test_nav2_bridge`, `test_cycle2_nav2`,
  `test_cycle4_nav2`, `test_cycle5_nav2`): **109 tests OK**.
- Full root suite `python3 -m unittest discover -p 'test_*.py'`:
  **629 tests OK** (includes other Cycle 5 lanes' files present
  in the tree at run time).

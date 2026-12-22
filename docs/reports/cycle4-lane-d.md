# Deep Cycle 4 Lane D — Nav2/bodyd clock offset + DDS jitter

SIM-ONLY. `rclpy` absent (checked), bridge remains SIM-ONLY and
`require_ros2=True` still refuses. No robot, no network, caps
0.6/0.8 unchanged, governor still sole Move egress. Owned files only:
`patrol_os/nav2_bridge.py`, `test_cycle4_nav2.py` (27 tests, new),
this report. Full root suite after change: **452 tests OK**
(`python3 -m unittest discover -p 'test_*.py'`).

## Findings (all reproduced before fixing)

1. **Permanent deadlock on any real clock offset.** Stamp age was
   `now - stamp` with window [-0.05, +0.5] s. Constant sender offset
   -2/-1/-0.51/+0.06/+0.5/+2 s: **0/40 accepted, 0 Moves**, forever.
   Human `reset()` did not help (age itself stays out of window).
   Same for an NTP step mid-motion on the sender: 0/60 after a -1 s
   step, dog graded-sits. CLAIMS UNKNOWN "clock sync between Nav2
   host and bodyd host" was therefore a hard availability cliff, not
   a tuning issue.
2. **Graded stop made clock recovery impossible even in principle.**
   Stamp-age rejection submitted graded `stop`: StopMove →
   BalanceStand → StandDown → Damp, move intents refused in
   STOPPING, and the bridge cannot stand the dog up. First fix
   attempt learned the offset and "accepted" commands that emitted
   **0 Moves** (state STOPPING). Stamp-age rejection now submits a
   resumable **hold** (StopMove, intent cleared, IDLE, resumable
   after arbitrarily long pause — verified). Malformed/NaN/frame/
   covariance input keeps the graded stop: broken sender ≠ skewed
   clock. Immediate stop promptness is identical (StopMove first).
3. **Unstamped-zero watermark poisoning scaled with offset.** With
   sender -0.4 s, an unstamped zero poisoned the raw watermark to
   host `now` and legit stamps replay-dropped for the whole offset
   (8/10 dropped). Watermark is now in corrected time; with a
   learned offset, resume is ~transit, pre-cancel replay still
   dropped (tested).
4. **Naive jitter gates never learn.** First learner version
   (max-min age range ≤0.10 s, strictly increasing stamps) learned
   **never** at jitter σ=50 ms / 20 Hz in sim: age range over the
   window is ~0.17 s and arrivals reorder constantly. Replaced with
   median/MAD estimation, MAD ≤0.08 s + first/second-half median
   drift ≤0.05 s consistency, bounded stamp reorder (≤0.5 s
   regression). MAD still rejects bimodal/alternating-delay streams
   (tested, stays stopped).

## Mechanism

- Corrected stamp = `stamp - clock_offset_s`; corrected age =
  `now - stamp + clock_offset_s`. Offset starts at declared
  `clock_offset_s` (default 0). Watermark and age window live in
  corrected time; uncertainty (MAD-based σ estimate, capped
  0.05 s) widens the window by at most that cap.
- Out-of-window stamps feed a bounded learner **while stopped**
  (hold submitted, no heartbeat refresh, nothing forwarded).
  Rebase requires ≥8 samples spanning ≥0.75 s, gap ≤0.5 s, MAD and
  drift gates above, implied |offset| ≤2.25 s (design range ±2 s
  plus median-transit headroom; estimator assumes 20 ms median
  transit, so estimate = true offset + transit - 0.02). Candidate
  restarts on epoch regression/gap, and at 3 s span if still
  inconsistent or watermark-blocked (bounded memory; samples
  thinned to ≥10 ms).
- Any in-window sample clears the candidate: a delayed duplicate
  stream interleaved with a healthy one can never accumulate a
  rebase (tested: 0 delayed accepted, offset stays 0).
- **Replay after step:** every validated raw stamp is remembered
  (bounded seen-set, 8192 ≈ 410 s at 20 Hz, FIFO eviction). A
  nonzero stamp seen before drops even if a rebase makes it look
  fresh and above the corrected watermark — this closes the
  paused-stream replay hole a naive watermark rebase opens
  (tested: pre-step stamp replayed as corrected age sweeps the
  fresh window, 0 accepted). Candidate-window stamps are also
  remembered at rebase. Cost, pinned by test: after an exact-grid
  -1.0 s step, legit new-epoch stamps equal old-epoch values and
  drop until they cross the old watermark (bounded extra stop,
  ~1 s, then resume unaided).
- **Host (bodyd) clock step back** within the same bound auto-
  rebases after ≥0.75 s of consistent progression while held:
  stored host times and corrected watermark shift by the step
  (frozen at first observation), sender offset adjusts
  arithmetically, residual corrected by the learner if needed.
  Beyond-bound host steps still latch until clock return / human
  reset (tested -5 s). Governor emission gate may still delay Move
  until host time catches up — fail-closed, bounded by the step.
- `learn_clock_offset=False` restores reject-forever behaviour.
  Human `reset()` clears learned offset/seen/watermark; a still-
  offset sender re-enters stopped observation and re-learns
  (tested). Zero stream in a new epoch teaches the offset and
  stops; fresh nonzero then resumes without reset (tested).
- Sender clock drift 0.5 % fast over 60 s sim: 4 relearn cycles,
  1140/1200 accepted, stopped during each, no Damp. 0.5 % slow:
  age grows into the stale window, no relearn needed, 1200/1200.

## Seeded jitter sim (test_cycle4_nav2.simulate, seed 4)

20 Hz cmd_vel, transit 20 ms + gauss jitter σ, arrivals sorted
(out-of-order possible). True age = generation→arrival delay.

| Scenario | Accepted | First accept (s) | Max true age accepted (s) | Accepted truly stale (>0.5 s) | Rebases | Offset est. | Replay drops | Final |
|---|---|---|---|---|---|---|---|---|
| offset -2.0 σ10ms | 104/120 | 0.79 | 0.055 | 0 | 1 | -2.003 | 0 | MOVING |
| offset -1.0 σ10ms | 104/120 | 0.79 | 0.055 | 0 | 1 | -1.003 | 0 | MOVING |
| offset -0.6 σ10ms | 104/120 | 0.79 | 0.055 | 0 | 1 | -0.603 | 0 | MOVING |
| offset 0 σ10ms | 119/120 | 0.02 | 0.055 | 0 | 0 | +0.000 | 0 | MOVING |
| offset +0.6 σ10ms | 104/120 | 0.79 | 0.055 | 0 | 1 | +0.597 | 0 | MOVING |
| offset +1.0 σ10ms | 104/120 | 0.79 | 0.055 | 0 | 1 | +0.997 | 0 | MOVING |
| offset +2.0 σ10ms | 104/120 | 0.79 | 0.055 | 0 | 1 | +1.997 | 0 | MOVING |
| offset -1 σ50ms, 10 s | 135/200 | 0.85 | 0.087 | 0 | 1 | -1.011 | 31 | MOVING |
| offset -1 σ100ms, 10 s | 120/200 | 0.85 | 0.123 | 0 | 1 | -1.007 | 52 | MOVING |
| burst +0.8 s delay, 0.4 s | 111/120 | 0.02 | 0.055 | 0 | 0 | +0.000 | 0 | MOVING |
| sustained +0.8 s delay (residual) | 113/160 | 0.02 | 0.855 | 64 | 2 | -0.003 | 0 | MOVING |
| sender step -1 s @3 s | 120/140 | 0.02 | 0.055 | 0 | 1 | -1.004 | 5 | MOVING |
| sender step +1 s @3 s | 124/140 | 0.02 | 0.055 | 0 | 1 | +0.996 | 0 | MOVING |
| offset -3 s (beyond bound) | 0/80 | — | — | 0 | 0 | +0.000 | 0 | IDLE (stopped) |

Notes: σ50–100 ms jitter costs availability (out-of-order replay
drops + corrected-age window chatter with hold stops), never safety
in these runs: max true age accepted stays ≪0.5 s. Short burst:
no rebase, nothing truly stale accepted, resumes. Step scenarios:
stopped ~0.75 s observation at the step, then MOVING, no Damp.

## Residuals / honest limits

- **Sustained constant delay ≡ clock offset.** A stream delayed a
  constant 0.8 s for >~0.75 s is learned as offset -0.78 and
  truly-old commands are accepted as fresh (64 in sim, pinned by
  test). Same for a real-time replay with never-seen stamps delayed
  within the 2.25 s bound. This is information-theoretically
  indistinguishable from offset at this boundary; mitigations are
  the stopped observation window, the bound (old recordings stay
  rejected), seen-set for previously seen stamps, interleaved-
  healthy clearing, and governor dead-man/geofence/heartbeat.
  If that residual is unacceptable for the real deployment, set
  `learn_clock_offset=False` + declared offset / disciplined NTP
  and accept the deadlock-until-sync behaviour instead — that is a
  deployment decision for Landon, not hidden in code.
- Estimator bias = median transit - 20 ms. Constant 300 ms transit
  on synced clocks learns offset ≈ -0.28 and understates true age
  by ~0.28 s thereafter. Bounded by the stale window + uncertainty
  cap in corrected time, not in true time.
- Positive offset inside the future tolerance (+0.04 s) never
  triggers learning and understates age by that offset (max true
  age accepted ≈ stale + offset). Small, pre-existing.
- Seen-set horizon 8192 stamps; replay of a stamp evicted from the
  set relies on age/watermark checks. Human reset clears it
  (documented recovery, replay-after-reset is the human's call).
- Learning requires a reasonably regular stream (gap ≤0.5 s,
  ≥8 samples/0.75 s). A 1 Hz cmd_vel with offset stays stopped —
  fail-closed; Nav2 controller rates are normally ≥10 Hz
  (CLAIMED, ROS2-INTEGRATION.md, unmeasured).
- Real DDS jitter, real NTP behaviour, and real cmd_vel→Move
  latency remain UNKNOWN (CLAIMS) until a ROS2 node exists on real
  hardware. Nothing here is proven on a real Air.

## Suggested CLAIMS update (coordinator-owned, not edited here)

PROVEN (mock/sim): Nav2 bridge learns bounded sender clock offset
±2 s / recovers from sender+host NTP steps after ~0.75 s stopped
observation, hold-not-graded-stop on stamp-age rejection, replay-
after-step seen-set guard; evidence `test_cycle4_nav2.py` (27).
UNKNOWN sharpened: sustained constant DDS delay within 2.25 s is
indistinguishable from offset and will be learned; real jitter/
transit distribution unmeasured.

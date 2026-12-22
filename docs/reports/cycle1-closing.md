# Deep Cycle 1 closing — reviewer §6 + findings 6/7/9/11/12

Mock/sim only. No hardware, no spend, no root/flash/safety-disable.
Caps 0.6/0.8 unchanged, governor still sole egress, every change
only tightens (except anyone-can-stop, which only ever stops).
CLAIMS/DECISIONS/ROADMAP/budget not edited (coordinator owns).
All numbers below are CLAIMED placeholders / sim estimates, nothing
measured on the sealed Air.

## What changed

1. **ObstacleGate placeholders with slack** (`patrol_os/obstacle.py`):
   sensor 0.20 → **0.30 s**, command 0.10 → **0.21 s** (reviewer:
   Lane D's 0.20 rounded down its own 0.15 gait + 0.05 tick + ~0.01
   RTT sum), brake 1.0 → **0.5 m/s²**, base margin stays 0.30 m.
   Slack choice: brake 0.5 (source-worst end of the claimed
   0.5–1.0 range) over base margin 0.40, because the same brake
   value feeds the geofence stopping term — slack lands in both.
   Stop distance at cap: **0.966 m** (was 0.66 m); at 0.3 m/s
   0.543 m. Slack vs Lane D point estimates (total 0.50 s, brake
   0.6) is +0.066 m at cap pop-in; if the new placeholders are
   exactly true, margin is still zero by construction, and sensor
   0.30 allows zero dropped frames at 5 Hz walking. T4/T7 measured
   p95 values must replace these before any hardware reliance.
2. **Geofence speed-aware shrink** (`Governor.geofence_shrink_m`):
   centre must stay inside by `drift + 0.10 + 0.30 body extent +
   v·total_latency + v²/(2·brake)`, v = commanded intent speed
   magnitude (capped), total_latency = gate sensor+command
   (0.51 s; sensor latency doubles as pose-feed latency proxy —
   pose latency itself is UNKNOWN). Shrink at drift 0: 0.40 m at
   v=0, 0.764 m at 0.4, **1.066 m at cap**. Fence semantics are now
   whole-dog (property line), not centre. Reviewer P15 (centre
   2.85 in fence x≤3, nose out) is HELD. Standard sim route
   (1.0 m inset, cruise 0.4) still completes unchanged
   (`run_sim` done, audit ok, identical ticks) — no fence/route
   weakening was needed or done. MC route completion cost is real
   and reported below, not hidden.
3. **STOP_COAST_S 0.5 → 1.0 s**, labelled CLAIMED ~1 s Move decay,
   still UNKNOWN on Air until T7. ESTOP at StopMove+0.51 s now
   grades instead of Damping; stand waits out the full coast.
   Three pre-existing tests that stood at +0.6 s were moved past
   the new coast, not weakened.
4. **Intent TTL + heartbeat-stale clears intent**
   (`INTENT_TTL_S = 1.0`): a move intent expires >1.0 s after its
   last submission; heartbeat/voxel/pose refresh do not extend it,
   only a fresh submission does (follower/Nav2 resubmit per tick).
   Heartbeat-stale clears the stored intent immediately, so
   heartbeat-only resume at t=3600 emits no Move until a fresh
   intent arrives (regression-tested exactly that). The 3 s
   brain-dead graded sit still fires after the intent is cleared
   (timer processed independently; any graded stop clears the
   timer so it cannot re-stand a damped dog).
5. **Trick whitelist**: `ALLOWED_TRICKS = {hello, stretch}` (legacy
   benign set, per reviewer) until Air trick availability is
   measured. FrontFlip/BackFlip/jump/wave/case-variants/empty/None
   are refused before the adapter, never passed through. Existing
   tests that used jump/j/wave as a valid trick now use hello, so
   the actuating trick path stays covered (BFS state count
   unchanged, see below).
6. **Anyone-can-stop**: `stop`/`hold` intents accepted from any
   source label with no token (tunnel-labelled stop was false
   safety). Tunnel stop/hold does not store an intent and does
   not refresh the brain heartbeat. Tunnel `move`/`stand`/`trick`/
   `sit` stay rejected (sit excluded deliberately: graded-Damp
   DoS), and tunnel matching is case-insensitive (`Tunnel` cannot
   walk past the motion gate). Move remains token+gated as before.

`tools/monte_carlo.py` analytic fence excursion + shrunk-boundary
accounting updated to the new shrink; header placeholder values
updated. Historical reports/JSON left as-is.

## Tests

New `test_cycle1_closing.py`: **15 tests**, one or more per item
above (placeholder values + slack arithmetic, shrink formula,
nose-outside HELD, slow-moves/fast-held same pose, sim route
completion, coast ESTOP/stand timing, t=3600 heartbeat resume,
planner-dead TTL, brain-dead sit, trick allow/deny list, tunnel
stop/hold vs actuate/sit, heartbeat non-refresh).

Full suites, re-run after all changes:

- Root `unittest discover`: **174 OK** (159 pre-closing + 15 new).
  Lane C BFS: 1,272 states / 44,520 transitions / frontier 0 /
  0 violations / 1,262 recovery probes — same as post-reviewer.
- Tools: **8 OK**. Bench: **5 OK**. Total **187/187**.

11 pre-existing tests failed on first run, all from the intended
semantics changes (pinned 0.66 m stop distance, drift+0.10 fence
boundary, tunnel-stop rejection, valid jump/wave tricks, 0.5 s
coast stand timing); each was updated to the new honest value,
none deleted or loosened.

## Monte Carlo re-run (small)

`python3 tools/monte_carlo.py --runs 1000 --seed 20261220 --out
docs/reports/cycle1-montecarlo-after.json` (12.0 s wall;
`cycle1-montecarlo.json` untouched, md5 verified). Comparison vs
the 8,000-run before-JSON is directional only — different n
(450/350/200 vs 3600/2800/1600), same seed/distributions:

- Obstacle margin mean **0.159 → 0.323 m**, p50 0.176 → 0.332 m;
  collision **16.2% → 11.6%**, thin 13.5% → 5.1%, halted
  77.7% → 80.7%. Gradual collision 7.2% → 3.5%, pop-in
  25.1% → 19.9%. Fresh-but-empty voxel frames remain the worst
  subset (26.2% collision, n=61, vs 9.2% no dropout) — finding 8
  is untouched by this lane and still ranked first.
- Route excursion-any **4.9% → 0.3%**, worst excursion
  1.005 → 0.243 m; geofence-approach sensitivity grid is now
  0.0 m excursion in every cell (was up to 0.69 m). Break-even
  total latency at cap/brake 0.5: 0.0 → 0.51 s.
- **Availability cost, plainly:** route completion
  **75.2% → 21.7%**. The stacked shrink (body + stopping travel +
  reported drift) plus HELD-needs-ack means standard 1.0 m-inset
  routes at cruise ≳0.4 with growing drift, and all 0.4 m boundary
  routes, mostly HELD before finishing. That is the honest price
  reviewer §6 predicted; the shrink was not weakened to buy
  completion back. Real routes need a wider fence, slower cruise
  near edges, proven-conservative drift reporting, or an
  ack-recovery path — coordinator decision, not a defaults tweak.
- Invariants: max emitted speed 0.6 m/s, max |vyaw| 0.8, zero
  cap violations.

## Still open (not this lane)

Fresh-but-empty voxel plausibility (finding 8, #1), token/source
self-declaration + default-token/deployment geofence (10),
dashboard-disconnect latch asymmetry (13), audit/alert growth +
voxel tick cost (14), config floors (15), gate geometry residuals
(16), clock/ack edges (17). CLAIMS.md still needs the coordinator
update reviewer §6.4 lists, now including these closing values.

# Deep Cycle 3 Lane F — adversarial fault-soup soak

Files: `test_cycle3_soak.py` (new), this report. No governor/obstacle
code touched (Lane A owns governor this cycle), no commit, no network.
Soak in sim proves sim invariants only — nothing here is a motion,
hardware, or real-Air claim. Caps unchanged 0.6/0.8.

## What ran

Seeded random fault soup through `BodyD`+`Governor`+`MockAdapter`,
8 seeds × 16,000 iterations (16,768–16,826 actual `tick()` calls each
with extra same-t ticks), configs varied: supervised on/off (2 seeds
autonomous), geofence on/off (1 seed none). Deterministic replay test
(3,000 ticks ×2, identical command hash) included.

Mixed per tick: intents incl. NaN/inf/diagonal/huge/string/None/bool
velocities, tunnel/bad-token, spam bursts; heartbeat loss episodes +
stale/future heartbeat stamps; voxel clear/near/ghost/empty/sparse/
NaN-mix/malformed (None/str/dict/int/bytes)/stale/flood (21k points);
pose inside/outside/edge/NaN-inf/untrusted/stale + drift abuse;
battery drain/sag to ≤30/≤15 incl. NaN/inf/string/None battery;
link loss/reconnect, fall, dashboard disconnect, dead-man release
(strict-bool abuse values); ack/estop spam; bodyd crash/restart;
finite clock jumps fwd (+2…+3600 s) and back (−0.2…−60 s).

Invariants asserted on **every emitted command** (adapter drained
after every op, 575,268 ops): Move finite, per-axis + diagonal
magnitude ≤0.6, |vyaw| ≤0.8, ≤20 Hz; no Move from
ESTOP/FAULT/HELD/LINK_LOST/STOPPING or while `needs_ack` (ack is the
only reset path — 530 recovery Moves after a latch, all via ack);
Move only with fresh heartbeat (≤0.300 s), fresh voxels (≤0.500 s),
fresh trusted pose inside fence (geofenced seeds), dead-man held,
dashboard up when supervised, battery >30%, link up, not fallen,
standing; never Damp while moving (last Move fast ⇒ StopMove ≥1.0 s
progression earlier or graded ≥2.6 s; elapsed judged by sequence
progression, not absolute stamps, so backward clock jumps don't
false-flag legitimate graded stops); StandUp/Trick only from IDLE
unlatched with dead-man/dashboard/link/battery/pose gates, Trick
whitelisted; no commands while bodyd crashed; audit chain verifies
at every seed end; no exception escapes any call.

## Numbers (final run, deterministic)

- **134,404 governor ticks**, 135,655 intents, 27,585 commands:
  7,419 Move, 11,150 StopMove, 1,861 Damp, 1,557 StandUp, 36 Trick.
- **135,183 invariant assertions** on emitted commands, 0 violations.
- All 7 states visited on every seed. Per-seed Moves 566–1,388,
  Damps 206–261, ack successes 135–422 (total 2,408 of 16,889 ack
  calls incl. spam + dashboard-latch acks).
- Faults exercised: heartbeat-loss 513 episodes, link-loss 236,
  fall 158, dashboard-loss 385, dead-man release 390, battery-low
  6,555 ticks / critical 2,754, voxel empty 4,032 frames, ghost
  2,063, pop-in 49, stale 8,134 ticks, malformed 1,881, flood 70,
  pose jump 128 mode entries, untrusted 39, clock fwd 252 / back
  235, crash/restart 85, estop 193, intent spam bursts 2,391,
  NaN/inf-valued intents 54,492, diagonal-valued 77,962,
  tunnel/bad-token 23,642.
- Audit: 152,401 entries (~1.13/tick), 6,870 alerts across seeds —
  growth under spam remains as flagged in Cycle 1/2 UNKNOWNs.
- Wall time 13.0 s for the file (10 tests) in this sandbox;
  soak portion 12.5 s. CPU-sane but not free — coordinator may
  want it in the deep-cycle suite rather than every quick run.
- Result: `OK (expected failures=8)` — 2 soak tests pass, 8 known-
  bug repros expected-fail (below).

Neighbouring suites at time of writing: adversarial + state-machine
+ cycle2-voxel = 77/78, one error in BFS clone
(`AuditLog object has no attribute _lock`) from concurrent Lane A
audit changes in the working tree — not Lane F, coordinator/Lane A
to close. Governor/bodyd were being edited by Lanes A/B during this
lane; harness was adapted to Lane B semantics (crashed-bodyd input
drop, dashboard disconnect latch, source allowlist heartbeat rules)
without weakening invariants.

## Real bugs found (isolated, NOT fixed — for Lane A / coordinator)

Each is a smallest repro in `TestCycle3LaneFKnownBugs`, asserting
the safe behaviour, marked `@unittest.expectedFailure` with reason.
Main soak uses finite clock jumps + reliable adapter precisely
because these paths are known-broken; they are covered by the
repros, not hidden. Remove each marker when fixed (unexpected
success will flag it).

1. **Non-finite `now` actuates at non-tick entry points** (family,
   medium). Tick guards NaN, other entries don't:
   `estop(NaN)` after Move+hold Damps immediately during the 1.0 s
   coast (`_is_moving`: `nan < coast_until` is False);
   `stand`/`trick` at NaN/inf emit StandUp/Trick during coast;
   probed also `acknowledge(NaN)` after link loss sets
   `coast_until=NaN`, stand immediately after. Fix direction:
   validate `now` finite (and bounded) at every entry, treat
   unknown time as moving/fail-stopped.
2. **`request_stop(NaN)` permanently bricks the latch** (medium,
   fail-safe direction): graded steps due at NaN never fire, ack
   refused forever (steps pending), STOPPING with no recovery.
3. **`tick(NaN)` bypasses coast** (medium-low): sends StopMove but
   sets no `coast_until`/`unconfirmed_motion`, so `estop` 0.06 s
   after a 0.4 m/s Move Damps immediately; stand likewise.
4. **Huge finite clock collapses graded stop** (low, absurd clock):
   at `now=1e308`, `now+2.6 == now`, all steps due same tick, Damp
   0 s after StopMove at 0.6 m/s. Same family: `now` magnitude
   unvalidated.
5. **Unhashable trick raises** (low-medium): `trick=["hello"]`
   raises `TypeError` out of `submit_intent` (frozenset membership)
   instead of rejecting. Only malformed-intent crash found.
6. **Restart clears coast** (suspected, medium-low): stop at 0.05
   (coast to 1.05), restart 0.06 clears `coast_until` and
   `unconfirmed_motion` stays False (was STOPPING), ack+stand at
   0.08 actuates 0.08 s after a 0.4 m/s Move. Fall/link ack path
   re-StopMoves; restart path doesn't. Soak observation (not
   asserted): 226 StandUp emissions within 1.0 s progression of
   the last fast Move across 85 crash/restarts (repeated stand
   spam inflates the count; full attribution not done — graded
   BalanceStand is exempt by design and not counted).
7. **Move send failure then immediate Damp** (medium): failed Move
   send resets `_speed`, sets no coast/unconfirmed, attempts no
   StopMove; `estop` 0.06 s after last successful 0.4 m/s Move
   Damps immediately while the dog may still be decaying
   (claimed ~1 s, UNKNOWN on Air). Real-adapter send failures are
   plausible, unlike the NaN-clock family.

## Honest limits

- Mock adapter, synthetic voxels, invented timing: proves governor
  sim invariants under fault soup, nothing about a real Go2 Air,
  WebRTC, voxel density/ghosting on hardware, or stop distances.
- Checker input model replicates governor semantics for heartbeat
  refresh (accepted local-source submits) and strict-bool inputs;
  where the model is unsure it errs weaker, not false-positive.
  Geofence check is inside-polygon only, not the full shrink.
- Adapter send-failure, non-finite-time, and huge-clock paths are
  excluded from the main soak and covered only by the repros above
  (bug 7 / family 1–4); a soak including them would correctly fail
  today. Re-include after Lane A fixes.
- Move rate is low (7,419/134,404 ticks ≈ 5.5%): the soup is
  hostile and the system spends most ticks latched/stopping/
  recovering, which is the point — but nominal-path coverage is
  correspondingly thinner than a clean-patrol soak would give.

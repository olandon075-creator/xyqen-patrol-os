# Cycle 1 Lane C — Graded-stop / governor state-machine exhaustive model

Mock/sim only. Nothing here is proven on a real Go2 Air; dog behaviour
on link loss / crash / Damp remains UNMEASURED (T7/T8/T9).

## Method

`test_state_machine_exhaustive.py` (stdlib `unittest` only) drives
BodyD/Governor + MockAdapter through BFS over event sequences from two
roots (operator-ready: deadman held + fresh heartbeat/voxels/pose;
pristine defaults), geofence `[(-1,-1),(3,-1),(3,3),(-1,3)]`,
supervised, voxel required.

- Alphabet (35 events): ticks with dt ∈ {0, 0.06, 0.35, 0.6, 2.2, 3.2}s
  (crosses heartbeat 300 ms, voxel/pose 500 ms, BalanceStand 2 s,
  brain-sit 3 s boundaries), refresh-all / heartbeat / voxels /
  obstacle-wall / pose-in / pose-out / pose-lost, move / pure-turn /
  diagonal-over-cap intents, stop / sit / stand / trick,
  deadman on/off, dashboard on/off, fall on/off, link down/up,
  battery 100/25/10%, estop, ack, bodyd crash, restart. Fault setters
  do not tick, so pre-tick submit paths are explored; every event's
  emissions are checked against the environment captured just before
  the actuating call.
- Abstract state for dedup: governor state + moving flag (Move emitted,
  no StopMove since; pure turn counts) + latch flags (needs_ack,
  pending graded-stop steps, stored intent class) + posture
  (unknown/standing/down/damped), bodyd alive, fallen, connected,
  battery bucket, governor speed > 0. Input buckets (deadman,
  dashboard, pose, stream freshness) are deliberately not in the key —
  including them exploded to ~78k states by depth 5; they are
  re-created by setter/tick events from any visited node. Caveat:
  saturation below is over this abstraction, not the concrete state
  space; but all 47,880 concrete transitions expanded were
  invariant-checked, including transitions into already-visited
  abstract states.
- Invariants on every emission/state: no Damp while motion active
  (explicit ESTOP at standstill is the only immediate Damp); no Move
  in fault/latched/stopping states, fallen, disconnected, ack pending,
  dashboard down (supervised), battery ≤ 30%, pose
  untrusted/out-of-fence/stale, or damped/stand-down posture; caps
  |vx|,|vy| ≤ 0.6, hypot(vx,vy) ≤ 0.6, |vyaw| ≤ 0.8; no Move without
  deadman + heartbeat ≤ 300 ms + voxels ≤ 500 ms; StandUp/Trick only
  from clean IDLE standstill with deadman, dashboard, trusted pose,
  battery > 15%, link up, not fallen; graded BalanceStand/StandDown
  never while fallen/disconnected or outside STOPPING/ESTOP; no
  emission while bodyd crashed; latch hygiene (needs_ack only in
  HELD/LINK_LOST/FAULT/ESTOP, stop steps only in STOPPING/ESTOP, no
  stored move intent in latched/stopping states, MOVING ⇒ motion
  active, governor speed > 0 ⇒ motion active); a tick observing a
  blocking condition with a move intent in IDLE/MOVING leaves motion
  inactive (fall/link ticks exempt: no StopMove can be confirmed,
  motion stays honestly unconfirmed until operator recovery).
- Liveness: from every interesting visited abstract state (1,358
  recovery probes) a scripted operator recovery — restart if crashed,
  stop, clear fall/link/battery/dashboard/deadman/pose, refresh, tick,
  ack, finish graded steps, ack, stop if motion still unconfirmed,
  stand, fresh move — must reach stopped IDLE and then Move again.

## Exploration size (post-fix)

| depth | abstract states | transitions checked | frontier | wall |
|---|---|---|---|---|
| 7 | 1,273 | 39,270 | 151 | 3.6 s |
| 8 | 1,345 | 44,555 | 72 | 3.9 s |
| 9 | 1,366 | 47,075 | 21 | 4.1 s |
| 10 | 1,368 | 47,810 | 2 | 4.0 s |
| 11 | 1,368 | 47,880 | **0 (fixpoint)** | 3.8–4.0 s |

Default `MAX_DEPTH=11`; the test asserts frontier == 0 plus minimum
state/transition counts, so coverage cannot silently shrink.
All 7 governor states reachable (IDLE, MOVING, STOPPING, HELD, ESTOP,
LINK_LOST, FAULT); all 35 events were applied from every governor
state. Zero invariant violations, zero recovery failures.

Pre-fix (same explorer, depth 7, code as found mid-Lane-A): 8,734
abstract states, 222,530 transitions, 174,891 violation instances
(counted per transition, so the same bug recurs). The abstract space
shrank post-fix because whole classes of states (stored intent in
latches, stop steps in HELD/FAULT, MOVING-but-inactive, …) became
unreachable.

## Unsafe reachable states found and fixed

Lane A (parallel) had already fixed several finds from my initial
probes of the original code — pure-turn ESTOP Damping a turning dog
(`_speed` ignored vyaw), diagonal 0.85 m/s, stand/trick token + state
gate, future timestamps reading as eternally fresh, frozen pose
authorizing motion, NaN battery/clock. Credited there; regressions
for pure-turn and pose-stale are also in my file.

Remaining finds, fixed in `patrol_os/governor.py` / `bodyd.py`
(minimal, safety only ever tightened), each with a minimal regression
in `TestLaneCRegressions`:

1. **STOPPING → Damp → Move in one tick.** Move intent submitted
   during STOPPING was stored; the tick that emitted Damp fell
   through and emitted Move immediately. Fix: move intents submitted
   into HELD/LINK_LOST/FAULT/ESTOP/STOPPING or ack-pending are dropped
   (audited, fresh intent required after reset), and a tick that
   emits Damp returns without considering Move.
2. **Stale intent resume after ack.** Link-loss/geofence/pose holds
   retained the move intent; ack + fresh streams resumed it with no
   fresh intent. Fix: entering FAULT/LINK_LOST/HELD (pose/geofence)
   clears the stored intent (plus fix 1).
3. **Stop intent cleared ESTOP.** `stop` after ESTOP ran the graded
   sequence (BalanceStand revival) back to IDLE with no ack. Fix:
   plain stop/sit is blocked in latched states; ack is the only reset.
4. **ESTOP was a dead state.** `acknowledge()` did not clear ESTOP;
   the only exits were the stop-intent revival (3), fall, link loss,
   or restart. Fix: ack clears ESTOP → IDLE, refused while graded
   steps are pending, while fallen/disconnected, or outside latched
   states. ESTOP (incl. deadman-release) now sets needs_ack.
5. **Deadman never held at standstill → Damp + ESTOP latch.**
   Submitting a move without deadman Damped a standing dog and
   latched ESTOP (then dead, per 4). Fix: deadman-off while moving
   still graded-stops + ESTOP-latches; at standstill it just blocks
   motion, no Damp, no latch.
6. **Graded-stop steps emitted into fall/link-loss.** Tick ran due
   steps before fault checks: BalanceStand/StandDown into a fallen
   dog or dead link, steps surviving into FAULT/LINK_LOST/HELD
   (incl. after bodyd restart, which also kept speed and pre-crash
   stream freshness). Fix: fall/link checked first, entering either
   cancels steps + intent + speed/yaw; restart does the same plus
   clears heartbeat/voxel/pose timestamps.
7. **Stand/trick emitted with fault present pre-tick.** From IDLE
   with fallen/link-down/dashboard-off/battery-critical/pose-lost/
   deadman-off (fault not yet tick-detected, or pose-HELD which had
   needs_ack=False), stand/trick actuated immediately. Fix: full
   present-condition gate at submit; pose-lost HELD now sets
   needs_ack and clears intent.
8. **Move from damped posture.** After Damp/StandDown + ack, a move
   intent emitted Move with no StandUp. Fix: governor tracks known
   posture (`_standing`, assumed standing at boot until
   Damp/StandDown/fall proves otherwise); Move and Trick require it.
9. **Unconfirmed motion after fall/link/restart.** Speed was reset
   (or stale) with no StopMove ever confirmed, so a later ESTOP could
   Damp immediately while the dog might still be moving, and
   stand/trick could actuate. Fix: `_unconfirmed_motion` latch set
   when fall/link/restart interrupts actual motion, cleared by a
   confirmed StopMove/Damp; ESTOP grades and stand/trick wait while
   it is set.
10. **Emission from crashed bodyd.** `BodyD.estop/acknowledge`
    ignored `alive`: estop Damped, ack cleared latches, from a
    crashed bodyd. Fix: both refuse while crashed.
11. **Label/latch hygiene.** MOVING persisted after heartbeat/voxel/
    obstacle/pose-stale stops; battery-critical never sat an IDLE
    standing dog; `hold` intent left state MOVING with motion live;
    needs_ack tick path did not stop motion. Fix: those stops return
    to IDLE via a confirmed-StopMove helper (also starts the coast
    window), battery-critical sits from IDLE standing (posture gate
    prevents re-sit loops), hold emits StopMove.

## Unreachable / dead states

- No governor state is unreachable; no visited abstract state is dead
  (1,358/1,358 recovery probes regained stopped IDLE then Move).
- Unreachable-by-invariant abstract combos (zero occurrences):
  needs_ack outside HELD/LINK_LOST/FAULT/ESTOP; pending stop steps
  outside STOPPING/ESTOP; stored move intent in a latched/stopping
  state; MOVING with motion inactive; governor speed > 0 with motion
  inactive.
- Pre-fix dead states: ESTOP (no ack reset) and deadman-at-standstill
  ESTOP — both now ack-recoverable after steps complete.

## Residuals / assumptions (not fixed, by design or out of scope)

- Heartbeat-stale window (< 3 s): intent is retained and motion
  resumes if heartbeat returns, still requiring deadman + fresh
  voxels/pose at that tick. After 3 s the graded brain-sit clears it.
- Boot posture is assumed standing; if the real dog boots damped,
  the first Move assumes the adapter/body handles it. First-boot
  checklist must establish true initial posture.
- `acknowledge()` / deadman / dashboard inputs are unauthenticated
  at the BodyD API; the dashboard layer must gate who can ack.
  Stop/sit remain tokenless by design (anyone can stop).
- Config relaxations are outside the explored model: supervised=False
  (dashboard gate off), require_voxel=False, geofence=None (pose
  staleness then unchecked). Explorer ran the strict defaults.
- Obstacle slow-down scales vx/vy but not vyaw; caps still hold.
- Step timers assume a monotonic clock; future stream timestamps
  read as stale (Lane A), but a backward clock jump delays graded
  steps after StopMove has already been sent.

## Verification

- `python3 -m unittest test_state_machine_exhaustive` — 11 tests
  (1 BFS + 10 regressions), BFS wall ~3.8 s, 1,368 abstract states,
  47,880 transitions, frontier 0, 1,358 recovery probes, 0 violations.
- Full root suite: `python3 -m unittest discover -p 'test_*.py'` —
  152 tests OK (~9.7 s; includes Lane A adversarial, monte-carlo,
  legacy hardening). Tools suite: 8 tests OK.
- Two root failures seen mid-cycle (`test_fall_human_reset`,
  `test_route_completes_with_tag_resets`) pre-dated Lane C edits
  (Lane A ack semantics / follower token) and were fixed by their
  lanes; final run is green.
- No CLAIMS/DECISIONS/ROADMAP edits. Local mock only, no spending,
  root, or flashing.

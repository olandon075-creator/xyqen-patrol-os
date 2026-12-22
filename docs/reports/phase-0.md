# Phase 0 report — XYQEN Patrol OS

Date: 2026-12-20 (EST). Scope: re-run v0 tests, read
governor/port/obstacle, write roadmap/claims/decisions docs.
No code changed, nothing weakened, no hardware touched, nothing spent.

## Tests re-run

Command (from `~/workspace/go2-air-patrol/`):

```bash
python3 -m unittest test_patrol_air test_patrol_os_v0 -v
```

Result: **29 tests ran, 29 passed, 0 failed** (`OK`, 0.057 s).

- `test_patrol_air.py` — 8 tests: deadman ESTOP, full route,
  obstacle stop, person alert, route validation, speed caps,
  perception clear/out-of-sector, front obstacle.
- `test_patrol_os_v0.py` — 21 tests: audit chain + SQLite WAL,
  battery low/critical, bodyd crash/restart ack, brain-crash
  heartbeat→sit, caps + 20 Hz, dashboard disconnect
  supervised vs autonomous, deadman release, ESTOP moving (graded)
  vs standstill (Damp), fall reset, geofence + drift shrink,
  graded stop never damps moving, link lost/reconnect hold,
  obstacle gate latency, pose-lost hold, secret-env perms,
  tunnel/bad-token rejection, voxel-stale stop, mock/replay/real-stub,
  sim route with tag resets, tags bound drift.

All mock/sim. **Nothing is proven on a real Air** — the real adapter
is a stub and no robot was connected.

## Code read

- `patrol_os/governor.py` (240 lines) — sole motion egress.
  `MAX_SPEED, MAX_TURN = 0.6, 0.8`; `MOVE_HZ = 20.0`;
  heartbeat stale 300 ms → Move stopped, 3 s → graded sit;
  voxel stale >500 ms → stop; dead-man, geofence (drift-shrunk),
  battery 30%/15%, fall/link/pose/dashboard/tunnel-token rows;
  graded stop StopMove → BalanceStand 2 s → StandDown → Damp,
  Damp immediate only on explicit ESTOP at standstill;
  hash-chained audit (+ optional SQLite WAL). Authority order:
  ESTOP > geofence > obstacle > deadman/heartbeat > caps > intents.
- `patrol_os/port.py` (137 lines) — `RobotPort` with Mock
  (pose-integrating), Replay (JSONL session), and
  `RealWebRTCAdapter` **stub refusing every motion call**
  (`stand_up`, `balance_stand`, `move`, `stop_move`, `stand_down`,
  `damp`, `trick` all raise `NotImplementedError`).
  `RobotState.source` distinguishes mock/replay/real-stub.
- `patrol_os/obstacle.py` (52 lines) — voxel-corridor gate
  (|y| ≤ 0.35 m, x > 0.05, z band −0.2…1.2 m), latency-parameterized
  stop distance `base + v·(sensor+command latency) + v²/(2·brake)`
  (defaults 0.30 m / 0.20 s / 0.10 s / 1.0 m/s² — placeholders until
  measured), slow zone at 2× stop distance. Can only slow/stop.

Code matches the safety override as written; no changes needed or made.

## Files created

- `docs/ROADMAP-8H.md` — 8-hour block plan, mock-first, T0–T5
  read-only hardware only with Landon, explicit gates/abort rules.
- `docs/CLAIMS.md` — PROVEN (mock/sim, with test evidence) /
  CLAIMED (external research, unverified on this unit) / UNKNOWN
  (must measure at T0–T11) ledger.
- `docs/DECISIONS.md` — initial entry D-001, safety override:
  NO root/flash/jailbreak; NO disabling safety/avoidance for patrol;
  governor sole egress, caps 0.6/0.8 unchanged; real adapter refuses
  motion; no spending; no battery tapping.
- `docs/reports/phase-0.md` — this report.

## Blockers / next

- Real motion stays blocked until T0–T11 passes on the actual
  unit/firmware and Landon records an enable decision in
  `docs/DECISIONS.md`.
- Biggest unknowns: shipped firmware on the sealed unit + forced
  update risk at first bind; whether WebRTC sport control works on
  Air without root/flash; real voxel rate/latency, Move halt time,
  and link-loss behaviour (see CLAIMS.md UNKNOWN).

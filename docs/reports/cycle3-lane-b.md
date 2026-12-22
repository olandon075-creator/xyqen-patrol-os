# Cycle 3 Lane B — dashboard disconnect latch + token/source trust

Scope honoured: only `dashboard/*`, `patrol_os/bodyd.py`,
`test_cycle3_dashboard.py` (new), this report. Governor read-only.
No commit. Dashboard stays MOCK-labelled, e-stop sends nothing,
REAL locked. Mock/sim only; nothing proven on a real Air.

## Answers to the three questions (probed before fixing)

1. **Default/predictable token: YES.** Governor default
   `motion_token="local-only"` (governor.py, read-only this lane),
   hardcoded across sim/tools/tests — anyone who has read the repo
   knows it. Dashboard itself held no token (verified, still none).
2. **Dashboard/tunnel source carrying motion: tunnel no, dashboard
   YES (was).** Governor blocked only exact `tunnel`
   (strip/case-insensitive) for non-stop kinds. Probed pre-fix:
   `source="dashboard"`, `"evil"`, `None`, `123`, `""` all MOVED with
   the known default token; `sit` from dashboard/unknown was accepted
   with NO token (graded-stop/Damp DoS); dashboard `stop` refreshed
   the brain heartbeat (impersonation, delays brain-dead sit).
3. **Supervised disconnect latch: NO (was).** Governor boots
   `_dashboard_ok=True` (supervised motion before any dashboard ever
   connects). Disconnect while moving graded-stopped to Damp with
   `_needs_ack=False`; reconnect + stand + move resumed with no ack.
   Idle disconnect latched nothing. Dashboard e-stop latch was
   per-browser `localStorage` only: new browser/profile/incognito/
   cleared storage starts unlatched, other tabs/devices never saw it,
   closing the tab signalled nothing (no fetch/WebSocket at all —
   `set_dashboard` was called only by tests/sim, no server wiring
   exists).

## Fixed

### `patrol_os/bodyd.py`
- **Source allowlist:** move/stand/trick/sit accepted only from exact
  local labels `{brain, nav2, schedule}`, even with a correct token.
  Dashboard/tunnel/unknown/None/non-str are stop-only. Anyone-can-stop
  preserved; untrusted stop/hold relabelled `tunnel` so it cannot
  refresh the brain heartbeat.
- **Disconnect latch:** supervised `set_dashboard(False)` latches in
  bodyd; reconnect alone never clears it (new tab/auto-reconnect
  cannot re-arm); human `acknowledge()` after reconnect AND after any
  graded stop finishes clears it. Ack while disconnected or
  mid-STOPPING clears nothing. Actuating/sit submits blocked while
  latched; tick re-asserts governor dashboard-down (direct
  `governor.set_dashboard(True)` tamper does not un-latch). Latch
  survives crash/restart and then needs dashboard re-confirm + ack.
  Autonomous mode unchanged (no latch).
- **Corpse guards:** heartbeat/deadman/dashboard/voxels/pose into a
  crashed bodyd are dropped (were mutating governor state).
- **Strict opt-ins for real wiring:** `require_strong_token=True`
  (explicit ≥32-char non-predictable token or refuse to construct),
  `generate_motion_token()` (secrets, never logged/exposed),
  `dashboard_must_connect=True` (fail-closed at boot until connect +
  ack). `state()` exposes `dashboard_seen/latched/
  reconnected_pending_ack` and `motion_token_predictable` (boolean
  only, never the value).

### `dashboard/index.html` + `dashboard/sw.js`
- Per-browser latch weakness now labelled in-page ("PER-BROWSER ONLY…
  not a safety latch; real latch must live in bodyd/governor… holds
  no motion token and must never be given one"); latched button/status
  say "this browser only".
- Cross-tab `storage` sync + re-read on focus/visibility (same
  browser only — still cannot see other browsers/devices).
- localStorage failure (private mode/disabled) no longer kills the
  whole script incl. e-stop; in-memory fallback + visible
  "storage unavailable, latch will not persist" warning.
- Dead-man also releases on `pagehide`/`lostpointercapture`/
  `contextmenu`; reset-arm text reverts after 5 s.
- SW v3: network-first navigate now caches the fresh copy (v2 cached
  only manifest.json, so offline navigate resolved `undefined`);
  offline-no-copy returns explicit "Offline — MOCK… nothing was
  sent" page; non-GET/cross-origin never intercepted.

## Documented-only residuals (not fixed; coordinator migration)

- **Predictable default token + dashboard-assumed-ok boot remain the
  compat defaults.** Flipping either in bodyd breaks every existing
  consumer/test helper hardcoding `"local-only"` / never calling
  `set_dashboard(True)` (sim, monte_carlo, most test helpers — other
  lanes' files). Strict opt-ins above close both; real wiring MUST
  use them, and coordinator should flip defaults + update helpers.
  Asserted as documented behaviour in tests so flipping flips loudly.
- **Source spoofing:** source is self-declared in-process; a caller
  lying `"brain"` with the token still moves. BodyD cannot fix this.
  Transport wiring (not built) must construct intents server-side
  with `source="dashboard"` and never let the dashboard choose
  source or hold/forward the token.
- **Dead-man/dashboard state persists across crash/restart**
  (pre-crash held dead-man still held after restart; ack+stand still
  required). Clearing it breaks v0/faults restart tests encoding the
  old assumption; corpse-set is now blocked, persistence is not.
- **No dashboard↔bodyd transport exists.** Closing the tab still
  signals nothing in the real system until a server wires disconnect
  detection (heartbeat/websocket close) into `set_dashboard(False)`.
  The bodyd latch is ready for that wiring; the browser latch remains
  mock cosmetics, now labelled as such.

## Tests

- New `test_cycle3_dashboard.py`: **21/21 pass** (source trust, token
  trust, disconnect latch incl. idle/tamper/must-connect/restart,
  corpse guards, dashboard/SW static analysis). JS syntax checked
  with `node --check` (index inline script + sw.js).
- Root suite: 327 ran, **1 failure + 1 error**, neither hidden:
  - `test_patrol_os_v0.test_dashboard_disconnect_supervised_vs_autonomous`
    FAILS by design change: its `drive()` asserts `submit()` returns
    True while dashboard-disconnected; latched actuating submits now
    honestly return False (motion was and is blocked; the Move-absent
    assertion is the real one). Coordinator: update that helper/test.
  - `test_state_machine_exhaustive` BFS ERROR is a parallel lane's
    in-flight governor edit (AuditLog gained `_lock`, BFS clone now
    hits `AttributeError: 'AuditLog' object has no attribute '_lock'`;
    governor.py +389 lines uncommitted by another lane). Not caused
    by this lane; re-run at cycle close.
- Tools suite 11/11, hardware/bench 5/5 (includes other lanes' new
  tests present in tree at run time).

## CLAIMS suggestions for coordinator

- PROVEN (mock): dashboard/tunnel/unknown sources stop-only at bodyd
  even with token; supervised disconnect latches until reconnect +
  human ack; strict token/dashboard-must-connect modes fail closed.
- UNKNOWN/sharpened: real dashboard transport disconnect detection
  does not exist yet; per-browser e-stop latch is not a safety latch;
  default token predictable + dashboard-assumed-ok until defaults flip.

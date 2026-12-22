# Patrol OS Lane C — security fixes (2026-12-21)

Scope: fixable items from `docs/SECURITY-REVIEW.md` (Day-One/WS6)
inside the workspace only. No systemd touched/installed, nothing
outside workspace, no safety loosened, caps 0.6/0.8 unchanged,
anyone-can-stop / graded stop / real-adapter refusal unchanged.
CLAIMS.md / STATUS.md not edited. Mock/sim only; **no server was
built and no LAN surface exists** — dashboard is still
network-silent (`connect-src 'none'`), phone e-stop is still not
reachable today, physical controller/spotter remains the real
stop. What changed is that the §6 transport gates now exist as
tested logic a future server must sit behind, instead of prose.

## Implemented

### 1. Transport gateway (`patrol_os/transport.py`, new)
Pure request logic, no sockets. `dispatch(method, path, headers,
body, now, remote) -> (status, headers, payload)`; never raises
on hostile input; stop works with an invalid clock.
- Route classification: `/api/stop` + `/api/hold` unauthenticated
  (anyone-can-stop, never rate-limited/sequence-blocked);
  `/api/state` reader/operator; `/api/heartbeat|deadman|pose|
  voxels` producer only; `/api/ack` + `/api/dashboard/heartbeat`
  operator only. **No move/stand/trick/sit/route/reanchor route
  exists** (404 for every role) — dashboard stays stop-only,
  reanchor stays local-operator-only.
- Separate strong reader/producer/operator credentials, refused
  at boot if weak, shared, or equal to motion/ack tokens. Login
  exchanges a credential for a session (HttpOnly, SameSite=Strict,
  Secure cookie, Path=/api; only SHA-256 digests stored) + CSRF
  token. Session expiry/logout/cap; login failures rate-limited
  per remote (hashed in audit), stop exempt.
- CSRF/rebinding: POST-only mutations, GET never mutates, Host
  allowlist on every route, Origin allowlist, Sec-Fetch-Site
  same-origin/none only, per-session CSRF header, JSON content
  type. Stop/hold get Host/Origin/fetch-site checks (CSRF-DoS
  defence) but no auth/CSRF-token/sequence.
- Replay: per-session strictly monotonic sequence + 30 s
  timestamp window on authenticated mutations; replay = 409,
  stale = 400. Stop exempt by design.
- Source labels constructed server-side; client-supplied
  `source/token/ack_token/motion_token/...` fields rejected.
  Ack token never leaves the process; motion token never
  accepted/used here. Strict payload schemas (exact keys, exact
  bool, bounded finite numbers, voxel wire cap; pose `trusted`
  defaults False).
- `tick(now)` drives dashboard-heartbeat timeout (default 2 s →
  supervised disconnect latch; reconnect alone never clears) and
  dead-man refresh timeout (default 1 s → released), then
  BodyD.tick. Future server loop must call it.
- Security headers on every response: CSP `default-src 'none'`
  + frame-ancestors none, nosniff, no-referrer, no-store,
  COOP/CORP same-origin.
- Still required before LAN (unchanged blockers): real server
  with TLS-on-LAN or loopback+authenticated tunnel, duplicate-
  header rejection, body-size cap before JSON parse, Landon's
  auth-method choice (passkey/password/cert — role credentials
  are the interim machine credential), §6 acceptance tests on
  hardware, physical stop path.

### 2. Server-side persistent e-stop latch (`patrol_os/bodyd.py`)
- In-memory latch always; `estop_latch_path=` persists it (0600,
  atomic rename, fsync, symlink-refusing). Pre-existing /
  corrupt / symlinked / unreadable latch file boots **latched**
  (ESTOP + ack required), never ignored.
- Actuating/sit intents rejected at BodyD while latched (this
  flipped one cycle5 nav2 pin: first post-estop sample now
  returns False at submit instead of forwarding to governor;
  no-Move/blocked assertions unchanged).
- Cleared only by authenticated operator ack after governor is
  IDLE with no graded-stop steps; latch-file removal failure
  (symlink/IO) keeps the latch and ack reports failure.
- E-stop while bodyd crashed still cannot emit (returns False)
  but now engages+persists the latch for restart; restart
  re-engages ESTOP, no auto-resume. Tick re-asserts latch
  against governor-only ack/tamper. `state()` exposes
  `estop_latched/estop_latch_persisted/estop_latch_error`
  (never the path).
- Default `estop_latch_path=None` = previous in-process-only
  behaviour; real wiring MUST pass a state-dir path.

### 3. Log redaction (`patrol_os/redact.py`, new)
One redactor shared by audit, governor alerts, perception
errors, nav2 alerts, transport audit. WS6 gaps closed, each
probed failing before the fix:
- `Authorization: Basic/Digest ...` persisted verbatim (WS6
  caught Bearer only); bare `key=...`; JSON quoted
  `{"password": "..."}`; PEM private-key blocks.
- Perception backend `repr(e)` in `last_error`/RuntimeError
  (now sanitized, `from None` so tracebacks don't re-print the
  raw exception); nav2 `_alert` was completely unsanitized;
  audit `db_error`/`checkpoint_error` stored raw exception text;
  audit `_bounded` str()'d arbitrary objects (hostile `__str__`).
- `Intent.redacted_dict()` is the only sanctioned Intent
  serialization (token presence only). Residual unchanged:
  `dataclasses.asdict/vars/pickle` of Intent/BodyD/Governor
  still carry secrets — never serialize them.
- Prose guard kept: "unauthorized move ack auth failed" unmangled.

### 4. Dashboard (`dashboard/sw.js`, `index.html`)
- SW v4→v5: exact scope-relative path allowlist. v4 matched the
  last path segment, so any same-origin `/anything/index.html`
  or navigation to `/anything/` could poison the offline
  dashboard copy; query strings never match now. Version pins in
  `test_ws6_security.py` / `test_cycle3_dashboard.py` updated.
- Clear-saved-route button (route = home layout in localStorage
  with no expiry, §8). Page still sends nothing, holds no token.

### 5. Dependency pinning / SBOM (`tools/check_supply_chain.py`, new)
Read-only gate, fails closed: every installable
`requirements.txt` line must be exact `name==version
--hash=sha256:<64hex>` (ranges/URLs/editable/index options
rejected); SBOM must be CycloneDX 1.6 with licenses, installed
non-stdlib components pinned + hash-pinned in requirements,
optional components not claiming installed; `patrol_os` imports
must be stdlib or SBOM-declared. SBOM pretty-printed, timestamp
refreshed, Lane C note added. Current tree: 0 pinned
requirements, 5 components, stdlib-only — checker passes.
License/pin choices themselves remain Landon's (§10.5).

## Tests
- New `test_lane_c_security.py`: 26 tests (gateway auth/roles,
  CSRF/replay/rebinding, anyone-can-stop, heartbeat/dead-man
  timeouts, persistent latch incl. symlink + crashed-estop,
  redaction gaps, supply-chain gate, SW exact-path).
- Root discover: 823 tests, 1 failure (the nav2 pin above,
  since fixed and re-verified singly); targeted re-run
  lane-C + WS6 + dashboard + ack + cycle5-nav2: 127 OK.
  Parallel lanes were adding tests concurrently (count moved
  900 -> 969 during this lane), so re-run count_tests.py for
  the current authority.
- hardware 28 OK, hardware/bench 22 OK.
- tools suite: 1 failure in `test_first_boot.py`
  scrub (`aes_path=aes_key_stored_0600` over-redacted) — in
  `tools/first_boot_schema.py`, modified by a parallel lane,
  untouched by Lane C; not fixed here to avoid colliding.
- Not done: no browser render check of SW v5 (static tests
  only), no real server/TLS, no systemd, no packet capture,
  no dependency install.

## Remaining / Landon list
Unchanged from SECURITY-REVIEW §10: LAN auth method + TLS/tunnel
choice, physical e-stop hardware, VLAN/WAN-block, Unitree
account/MFA, dependency pins + AGPL/LICENSE decisions, recording
policy, companion disk encryption/SSH, token storage split +
rotation. Plus wiring TODOs when a server is approved: pass
`estop_latch_path`, call `gateway.tick()` in the server loop,
dashboard heartbeat/dead-man refresh at >1 Hz, producer
credential provisioning (0600, never in dashboard code).

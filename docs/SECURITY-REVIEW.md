# Patrol OS — Security & Privacy Review (WS6, 2026-12-21)

Scope: `dashboard/` + `patrol_os/bodyd.py`/governor on a home LAN.
Mock/sim only. No robot, no spend, no live systemd, nothing outside
this workspace was touched. No safety rule was loosened; caps
0.6/0.8, anyone-can-stop, graded stop, real-adapter refusal all
unchanged. Regression tests: `test_ws6_security.py` (29 tests).

## Bottom line

There is **no LAN control surface today** — and that is the only
reason the current state is acceptable:

- Dashboard is a static MOCK page. It sends nothing, holds no
  token, and its e-stop latch is per-browser localStorage.
- `patrol-uid.service` serves it with unauthenticated
  `http.server`, loopback-only. `patrol-bodyd.service` runs the
  mock sim. Neither is installed/run by this review.
- BodyD/governor are an **in-process** API. Source labels and
  tokens assume a trusted process boundary; there is no wire
  protocol, session, CSRF defence, or replay protection yet.

So: **do not put this on the LAN as-is.** The day a dashboard
server or bodyd socket exists, the gates in §6 are blockers, not
nice-to-haves. E-stop reachability from a phone on the LAN does
not exist today (§3) — the physical controller / spotter remains
the real stop until a server-side latch is wired and tested.

## 1. Assets and actors

Assets: motion authority (15 kg dog), e-stop/resume authority,
AES-128 robot key, motion token, ack token, audit HMAC key,
Wi-Fi PSK, Unitree account, camera frames, LiDAR/pose/home
layout (route + geofence), alert/audit history (occupancy
timing), recordings.

Actors: (a) another device on the home LAN — guest phone,
compromised IoT/TV, malware on a laptop; (b) a malicious website
in Landon's own browser (CSRF / DNS rebinding against loopback
or LAN services); (c) another local user/process on the
companion computer; (d) someone with the SD card / a backup;
(e) Unitree cloud/app (holds a copy of the AES key per
CLAIMS.md; account compromise = robot access via Remote);
(f) supply chain (PyPI packages, model weights, OS image);
(g) household members/guests being recorded (privacy, not just
security).

Home LAN is **not** a trust boundary. Treat every LAN peer as
hostile; treat the browser as a confused deputy.

## 2. Current surface inventory

| Surface | Reachable from | Auth | Notes |
|---|---|---|---|
| dashboard/index.html (mock) | loopback http.server, or file | none | sends nothing; CSP connect-src 'none' (WS6) |
| dashboard SW cache | same browser | n/a | allowlist-only cache (WS6) |
| BodyD methods | in-process only | motion token (intents), ack token (resume), none for stop/heartbeat/deadman/pose/voxels/state | see §4 classification |
| audit DB + checkpoint | local files | filesystem 0600 | hash chain + optional HMAC checkpoint |
| secret.env | local file | filesystem 0600, strict loader (WS6) | AES key / robot IP |
| systemd templates | not installed | unprivileged user | hardened templates (WS6); not run |
| Nav2 bridge | in-process; ROS 2 absent | motion token to governor | future DDS/cmd_vel is unauthenticated without SROS2 |
| Real WebRTC adapter | stub | n/a | refuses every motion call |

## 3. E-stop reachability (the uncomfortable part)

- Dashboard e-stop today **sends nothing**. A phone on the LAN
  cannot reach the loopback dashboard at all; a new
  browser/profile starts unlatched. The page says so, honestly.
- BodyD supervised-disconnect latch is real in-process
  (disconnect → graded stop → reconnect + human ack), but no
  transport signals disconnect/dead-man/estop yet. Phone sleep,
  Wi-Fi drop, tab close currently signal **nothing**.
- Anyone-can-stop is preserved and must stay: stop/hold/ESTOP
  need no auth, and ack lockout never blocks estop (tested).
  Cost: any LAN peer who can reach a future stop endpoint can
  DoS patrol (Damp + ack required). Safety > availability;
  accept it, log it, rate-limit resume attempts (already done),
  never rate-limit stopping.
- Required before supervised LAN operation: server-side estop
  latch in bodyd (survives browser close, second browser,
  bodyd restart; no auto-resume), dead-man + dashboard
  heartbeat with timeout → stop, and a tested physical stop
  path that does not depend on Wi-Fi. Runbook T9 already
  blocks on this; WS6 agrees.

## 4. Auth, CSRF, replay

What exists: exact source allowlists ({brain,nav2,schedule}
move; {operator} ack), distinct strong motion/ack tokens,
constant-time compare, ack failure lockout with capped total
(unauthenticated caller cannot lock resume forever), intent
TTL 1 s, heartbeat/dead-man/voxel/pose freshness gates.

What does not exist, and why it matters on a LAN:

- **Source is self-declared.** In-process that stops accidents;
  on a wire it stops nothing. Transport must construct source
  server-side from the authenticated channel, never from a
  client-supplied field.
- **Unauthenticated producer inputs.** `heartbeat()`,
  `set_deadman()`, `set_dashboard()`, `update_pose()`,
  `update_voxels()`, `update_perception()`, `state()` have no
  auth. Exposed raw, a LAN peer spoofs dead-man held + heartbeat
  fresh + pose inside fence + voxels clear, defeating every
  gate those feeds exist for; `state()` leaks pose/battery/
  alerts (occupancy). Classify routes: stop-only (unauth),
  dashboard-reader, producer, operator — separate credentials.
- **CSRF.** If a future dashboard uses cookies, any website
  Landon visits can POST to the LAN/loopback service from his
  browser. Stop-via-CSRF is a DoS; resume/ack/route-edit via
  CSRF is a safety breach. Require POST-only mutations,
  SameSite=Strict session cookie, per-session CSRF token or
  custom header, and Origin/Host validation on every request.
  GET must never mutate (an `<img>` tag is a GET).
- **DNS rebinding.** Loopback `http.server` has no Host check:
  a rebinding site can read the mock page today; against a
  future API on the same origin it could read state. Validate
  Host against an allowlist; do not rely on bind address alone.
- **Replay.** Intent carries a bearer token, no nonce/sequence/
  expiry. A captured stand/trick/move intent replayed later is
  indistinguishable from fresh at the governor (TTL only bounds
  a stored intent, not a re-submitted capture). Transport needs
  session + nonce or monotonic sequence + short expiry, TLS or
  loopback+authenticated tunnel, never plain-HTTP control.
- **Ack lockout DoS** is bounded (cap window) and never blocks
  stopping; residual is delayed resume, accepted.

## 5. Findings fixed in WS6 (tighten-only, with tests)

1. **Intent repr leaked the motion token.** Dataclass default
   repr included `token=`; any log/exception printing an Intent
   persisted the secret. Now `repr=False`. Residual:
   `dataclasses.asdict(intent)`/pickle/`vars()` still include
   it — never serialize an Intent or Governor/BodyD object.
2. **secret.env loader** followed symlinks (stat→open TOCTOU),
   silently last-won duplicates, ignored malformed lines, and
   accepted empty/quoted/space values (unfilled example loaded
   as configured). Now O_NOFOLLOW+fstat, regular-file, size cap,
   owner check in prod, strict `KEY=value`, duplicates/empty
   (prod) refused, secret line never echoed in errors.
3. **Audit HMAC key loader** had the same symlink/TOCTOU/size
   gaps vs `read_checkpoint`. Now same floor; `generate_key`
   fchmods + fsyncs + writes fully.
4. **Audit log injection + secret persistence.** Detail/alert
   strings carry attacker-influenced source/kind/reason and
   adapter exception text; raw newlines forged audit lines,
   ESC sequences attacked log viewers, bidi spoofed text, and
   `UNITREE_AES_128_KEY=...`/`Bearer ...` in an exception was
   stored verbatim. Central sanitize/redact/bound in
   `AuditLog.add` and `Governor._alert` (prose like
   "unauthorized move"/"ack auth failed" is not mangled).
5. **Audit DB symlink + perms race.** `sqlite3.connect` followed
   symlinks and created the DB umask-readable, chmod after.
   Now pre-created 0600 O_NOFOLLOW, symlinked DB/WAL sidecars
   refused and tamper-latched, victim file untouched (tested).
   Residual: state directory must be 0700 service-owned; a
   same-directory swap race is out of scope for file checks.
6. **Dashboard had no CSP; SW cached anything.** Added meta CSP
   (actual policy in `dashboard/index.html`:
   `default-src 'none'; script-src 'unsafe-inline';
   style-src 'unsafe-inline'; img-src 'self' data:;
   manifest-src 'self'; worker-src 'self'; connect-src 'none';
   object-src 'none'; base-uri 'none'; form-action 'none'`
   + referrer no-referrer). Correction: an earlier draft of this
   review omitted the `unsafe-inline` script/style allowances --
   they are present (inline script/style are the residual, below),
   so the CSP blocks network/external resources, not inline code.
   Service worker
   v4 caches only allowlisted `index.html`/`manifest.json`,
   only `ok` non-redirected responses; a future `/api/state`
   or camera frame can never persist in Cache Storage or be
   served stale as live. Inline script/style remain (meta CSP
   is the only layer `http.server` allows).
7. **Docs served dashboard unbound.** V0.md's
   `http.server 8787 --directory dashboard` bound all
   interfaces: unauthenticated LAN server + directory listing.
   Now `--bind 127.0.0.1` with warning. (Historical
   FINAL-REPORT-8H.md still contains the old command — do not
   copy it; see Landon list.)
8. **systemd templates** lacked the usual sandbox floor. Both
   units: no caps/devices/kernel surface, `UMask=0077`,
   `LimitCORE=0` (tokens in memory), namespace/realtime/SUID
   restrictions. Bodyd mock: `PrivateNetwork=true` +
   `IPAddressDeny=any` (sim cannot phone home or be reached).
   UID: loopback bind + `IPAddressAllow=localhost` second lock.
   Templates only — not installed or run.
9. **Unpinned dependency install.** `requirements.txt` installed
   latest `unitree_webrtc_connect` (future holder of AES key +
   robot link) with no version/hash/license check. File now
   installs nothing; pinning format documented. SBOM added at
   `docs/sbom.cdx.json` (CycloneDX 1.6).
10. **YOLO weights loaded unpinned.** `.pt` is pickle-shaped =
    code execution on load. Legacy perception now requires
    `YOLO_WEIGHTS_SHA256` matching the exact file or stays
    honestly unavailable; still never downloads.
11. **.gitignore gaps.** Added `.env`, `*.pem/key/p12`, audit
    checkpoint, weights (`*.pt/onnx`), recordings/media.
12. **Transport gates written into bodyd docstring** (§4/§6) so
    a future server cannot be wired naively by accident.

**Fixed in the Day-One closing lane** (was: observed, parallel-
owned): `tools/first_boot_schema.py` `scrub()` now redacts
env-style labels with secret components
(`UNITREE_AES_128_KEY=...`, `*_TOKEN=`, `x-api-key:`) and prose
forms (`password is <value>`), and forbidden-key matching is by
key component (`unitree_aes_128_key`, `my_password_value`,
`apiKey` refused), with regression tests in
`tools/test_first_boot.py` / `tools/test_analyze_first_boot.py`.

## 6. Gates before any LAN transport (blockers)

1. Authenticated dashboard session (Landon chooses: passkey/
   password/client cert — see list), SameSite=Strict, CSRF
   token/custom header, Origin + Host allowlist, POST-only
   mutations, GET never mutates.
2. Separate producer credential for heartbeat/dead-man/pose/
   voxels/perception; operator credential for ack/reanchor
   (ack token never in browser, never in dashboard code);
   dashboard-reader credential for state. Source labels
   constructed server-side only.
3. Replay: nonce/monotonic sequence + short expiry per
   session; TLS on LAN or loopback + authenticated tunnel;
   no port-forwarding, no plain-HTTP control.
4. Server-side estop latch + dead-man/dashboard heartbeat
   timeout, tested: browser close, second browser, phone
   sleep, Wi-Fi drop, bodyd restart — all stop, none auto-resume.
5. Rate limits + audit on auth failures; stop endpoint exempt
   from rate limiting (anyone-can-stop), resume not.
6. Security headers from the real server (CSP without
   unsafe-inline, frame-ancestors, nosniff, no-store on API),
   SW cache allowlist kept, API responses never cached.
7. Acceptance tests for CSRF (cross-origin POST rejected),
   rebinding (bad Host rejected), replay (captured request
   rejected), unauth state/pose read rejected, spoofed
   heartbeat/dead-man rejected — before REAL source unlocks.

## 7. No-cloud / no-ambient-audio: verified how, limits

Verified for **current mock code** by test, not assertion
(`test_ws6_security.TestNoCloudNoAmbientAudio`):

- AST scan: no socket/urllib/requests/http.client/ftp/smtp/
  subprocess/websocket or audio imports in `patrol_os/`,
  `patrol_air.py`, `perception.py`.
- Runtime: sim runs with `socket.socket/getaddrinfo/
  create_connection` rigged to fail — zero calls.
- Import: `import patrol_os` pulls no unitree/ultralytics/
  rclpy/audio/requests SDKs.
- Dashboard: no fetch/XHR/WebSocket/beacon/EventSource,
  no getUserMedia/MediaRecorder/AudioContext/microphone,
  no external resources; CSP `connect-src 'none'`.
- Perception schema: Detection = label/confidence/bbox/range
  only; Frame has no audio/identity fields; identity labels
  dropped; cloud backend/model URL refused.
- Bodyd mock unit: `PrivateNetwork=true` at OS level.

Limits — **not** proven, do not claim: the real WebRTC driver
(audio track? TURN/Remote? telemetry?), the Unitree app/cloud
(AES key copy, account), ultralytics runtime behaviour, ROS 2
DDS discovery traffic, companion OS. Before live use: LocalSTA
only, Remote/TURN off, dog blocked from WAN at router, packet
capture during T2/T4 proving LAN-only flows and no audio track,
driver pinned + source-reviewed for audio/cloud paths.
Ambient audio: no mic code exists; Air has no voice per spec
table (claimed). Any future mic/recording is a new decision:
household/guest notice, retention cap, local-only storage,
SC recording law checked with counsel — not legal advice here.

## 8. Privacy notes

Camera/pose/route/alerts are home-layout + occupancy data.
Route waypoints persist in browser localStorage indefinitely;
audit DB retains velocity/alert timing (20k entries, 0600);
http.server access logs (IP/path/time) go to journald if the
unit is ever installed; SW cache holds only the mock page.
Recording retention planner is local-only with pinned-incident
exception — pinned segments need a manual review/delete habit
or they accumulate forever. Face recognition: never (D-002).
Person detection is label-only; keep it that way.

## 9. Dependencies, pinning, licenses, SBOM

- Mock runtime: Python stdlib only. `requirements.txt` now
  installs nothing (finding 9).
- `docs/sbom.cdx.json`: CycloneDX 1.6, hand-authored.
  unitree_webrtc_connect MIT (upstream, verify at pin time;
  PyPI releases observed without provenance), ultralytics
  AGPL-3.0-or-later (copyleft or paid Enterprise — Landon
  decision before distribution/network use; transitive
  torch/opencv tree uninventoried until pinned), rclpy/ROS 2
  Apache-2.0 core (per-package verify), YOLO weights
  NOASSERTION + SHA-256 pin, CPython PSF-2.0.
- Repo itself has **no LICENSE file** = all rights reserved
  by default. Choosing one is Landon's call, especially before
  any public GitHub push of Patrol OS.
- Pinning rule: exact version + `--hash=sha256:` for every
  direct and transitive dep, `pip --require-hashes`, reviewed
  changelog, SBOM regenerated in the same change. Same for
  OS image / Python version on the companion.

## 10. Landon list (unfixable here / your decisions)

1. **LAN transport design**: auth method for dashboard
   (passkey/password/cert), tunnel vs TLS-on-LAN, who else in
   the house gets stop-only vs operator access. Blocks §6.
2. **E-stop hardware**: physical stop that works with Wi-Fi
   down (controller in hand? companion hardware button?) and
   whether phone e-stop is required before supervised patrol.
3. **Network layout**: dog + companion on isolated VLAN/SSID,
   dog MAC blocked from WAN, guest/IoT devices unable to reach
   companion. Router config is yours; verify by scan from a
   guest device.
4. **Unitree account/cloud**: strong unique password + MFA if
   offered, Remote mode off, AES key rotation/revocation
   unknown — ask Unitree; treat key as compromised if the
   account is.
5. **Dependency pins + licenses**: approve exact
   unitree_webrtc_connect/ultralytics versions + hashes;
   AGPL vs Enterprise vs drop ultralytics; choose repo LICENSE
   before public push.
6. **Recording policy**: whether camera recording is on at
   all, retention days, pinned-incident review habit,
   household/guest notice, no-ambient-audio confirmation.
7. ~~**first_boot scrub fix**~~ Done in the Day-One closing
   lane (§5 note); guided logs still get a human read before
   sharing (scrubbing is defence in depth, not a guarantee).
8. **Historical doc errata**: FINAL-REPORT-8H.md unbound
   http.server command; add errata or leave as history with
   this review as the correction.
9. **Companion hardening when hardware exists**: disk
   encryption (SD-card theft), state dir 0700 service-owned,
   SSH key-only, auto security updates for OS (not dog
   firmware), backup encryption for audit/route data.
10. **Token storage split**: motion token (brain), ack token
    (operator), AES key, checkpoint HMAC key in separate
    0600 files/owners where the wiring allows; rotation plan
    for each (all currently manual).

## 11. Test evidence

- `python3 -m unittest test_ws6_security` — 29 tests, OK
  (16 failures + 2 errors before fixes, same file).
- Existing dashboard/ops suites updated only where WS6
  intentionally flipped a pin (SW cache v3→v4).
- Targeted suites (dashboard/ops/ack/audit/perception/legacy
  + WS6): 214 tests OK. Full root discover run during WS6:
  778 tests OK (historical; parallel workstreams were editing
  concurrently). Current count authority is
  `tools/count_tests.py` (D-006): `tools/count_tests.py` (D-006 authority) reported **900 total** on 2026-12-21 (root 797 + tools 53 + hardware 28 + bench 22; re-run the script, counts move).
- Not done: no browser render check of CSP/SW (static tests
  only), no systemd-analyze (templates not installed/run),
  no packet capture (no robot/driver), no dependency install.

## 12. Lane C addendum (2026-12-21, continue lane)

Implemented, mock/sim only, still **no server and no LAN surface**
(dashboard remains network-silent, `connect-src 'none'`; nothing
here makes phone e-stop reachable today):

- `patrol_os/transport.py` `TransportGateway`: pure-logic route
  classification (stop/hold unauthenticated anyone-can-stop;
  reader/producer/operator sessions; **no move/route/reanchor
  route**), server-side source construction, client
  source/token fields rejected, Host/Origin/Sec-Fetch-Site
  validation, POST-only mutations, CSRF token, per-session
  monotonic sequence + timestamp replay window, login rate limit
  (stop exempt), security headers, dashboard-heartbeat and
  dead-man refresh timeouts via `tick()`. A future server must
  still provide TLS/tunnel, duplicate-header rejection, body-size
  caps, and the s6 acceptance tests before any LAN use; auth
  method choice (passkey/password/cert) remains Landon's (s10.1)
  -- role credentials here are the interim machine credential.
- BodyD server-side e-stop latch, optionally persisted
  (`estop_latch_path`, 0600 atomic, symlink/corrupt boots
  latched, ack-only clear, stop-while-crashed persists).
  Real wiring must pass a path; default remains in-process only.
- `patrol_os/redact.py`: one redactor for audit/alerts/perception/
  nav2; closes Authorization Basic/Digest, bare `key=`, JSON
  quoted secrets, PEM blocks; perception/nav2/audit error text
  sanitized. `Intent.redacted_dict()` is the only sanctioned
  Intent serialization (asdict residual unchanged).
- Dashboard SW v5 exact scope-path cache allowlist (v4 last-
  segment match could be poisoned by /anything/index.html);
  clear-saved-route button.
- `tools/check_supply_chain.py` gates requirements pinning, SBOM
  consistency, and patrol_os imports; SBOM pretty-printed.
- Tests: `test_lane_c_security.py` (26). Report:
  `docs/reports/continue-lane-c-security.md`.

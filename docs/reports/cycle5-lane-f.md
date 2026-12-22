# Deep Cycle 5 Lane F — thermal/FMEA + ops dashboard walk

2026-12-21. Owned: `docs/research/cycle5-thermal-fmea.md` (new),
`test_cycle5_ops.py` (new, static only), this report. Read-only:
`docs/research/cycle2-fmea.md`, `hardware/` (listing, `bom-final.csv`,
`HARDWARE-SPEC.md`, `MOUNT-WIRING-NOTES.md`, `sensitivity.py`,
`bench/`), `dashboard/index.html` (+ `sw.js`/`manifest.json`),
`systemd/*.service`, Cycle 4 Lane A/B reports. No dashboard/hardware
files edited, no purchases, no network (all BOM prices remain
stale-flagged as of 2026-12-20), no commit. **ESTIMATE throughout;
nothing proven on a real Air.**

## Thermal/power findings (detail: cycle5-thermal-fmea.md)

- Model: SoC = ambient + (35/42/50 °C)·(P/8 W)^0.7 + solar rise
  (800 W/m²: +4/8/14 °C), all ASSUMPTION-anchored, error bars in doc.
  Solar net heat into enclosure at 800 W/m² ESTIMATE 1.6/6.7/17.3 W
  — centre-case sun ≈ a second companion load. This term was missing
  from Cycle 2.
- Centre-case 8 W patrol passes shade to the 35 °C manual ceiling
  (77 °C centre) but fails centre-case in full sun at ≥30 °C ambient
  (80.0 °C at 30 °C, 85 °C at 35 °C); high bar fails sun ≥25 °C.
  Sustained 12 W fails centre-case in shade ≥25 °C. Columbia July
  (33.7 °C avg high) midday sun patrol is not supported; shade /
  morning / evening is.
- Duty derating table (steady-state avg-power bound, caveats in doc:
  unknown thermal tau, perception cannot duty-cycle while moving):
  plan on high-bar75 column — full duty in sun only ≤~11 °C
  (corrected Cycle 5 closing: 25 °C is the centre-bar75 ceiling,
  high-bar75 duty at 25 °C/800 W/m² is 0.46); at
  33.7 °C sun supported duty ~0.16, i.e. don't.
- Cold (5 °C): SoC fine at all loads; binding risk is energy —
  companion centre runtime ESTIMATE 3.24 h → ~2.75–3.04 h.
- Bank case ESTIMATE peaks 38.4/41.8/47.4 °C at 35 °C + sun vs an
  UNKNOWN manufacturer cutoff; proposed bench warn 45 °C / fail
  55 °C (proposed thresholds, not specs).

## FMEA re-score (honest)

Ack auth (Cycle 4B) and gate time-confirm (Cycle 4A) reduce
**occurrence of zero hardware rows F1–F12** — they close two
software rows Cycle 2 excluded, now F13 unauthorised resume
(medium in mock, UNKNOWN in real deployment: `source` still
caller-declared, token custody procedure doesn't exist) and F14
false-clear (sim-improved; persistently-blind sensor still confirms
after 3 s). New rows F15 ack-lockout/token-loss, F16 solar-heated
enclosure/bank cutoff (High in summer sun), F17 ops surface.
F5 consequence improves for transient false-clear only; F2/F3 gain a
small stationary-dwell exposure from clear-confirm/lockout.
`bank_runtime.py` closes F6's missing-script gap; still no measured
Wh. Bench thresholds added: thermal shade/solar/duty, bank runtime
at temperature extremes, bank case temp, brownout-hot, mount heat
creep — pass/warn/fail in the research doc §3.

## Ops dashboard walk (defects reported, not fixed — not my files)

What is right, verified statically and now pinned by
`test_cycle5_ops.py`: all 6 card tiles carry MOCK badges, header
says MOCK/UNTESTED ON AIR/no robot, e-stop and status say mock,
canvas tiles label themselves in-draw, source selector has REAL
disabled/locked (T0–T11), no fetch/WebSocket/XHR/beacon/EventSource,
no token held or sent, no external resources, caps 0.6/0.8 and
sole-egress stated, face recognition "never". E-stop latch:
per-browser localStorage, honestly labelled not-a-safety-latch with
the real latch assigned to bodyd/governor, two-step 5 s reset,
cross-tab/focus/visibility sync, storage-failure degrades loudly.
Dead-man: gated by latch, releases on pointerup/leave/cancel/
lost-capture/contextmenu/blur/pagehide/tab-hide. Route save:
finite/bounded validation, labelled "unchecked vs geofence".
`sw.js`: network-first HTML, versioned cache, offline fallback is an
explicit MOCK page. systemd floor: unprivileged user, NoNewPrivileges,
ProtectSystem=strict, ProtectHome, PrivateTmp, start-limit guards,
no EnvironmentFile, bodyd ExecStart is the mock sim with one
writable state path, uid binds 127.0.0.1 only with explicit
directory and no writable paths.

Defects / gaps for the owning lanes (none fixed here):

1. **systemd hardening is a floor, not finished:** no
   `CapabilityBoundingSet=`, `PrivateDevices=true`,
   `ProtectKernelTunables/Modules/Logs`, `RestrictAddressFamilies=`,
   `SystemCallFilter=`, `MemoryMax=`/`CPUQuota=`, or
   `IPAddressAllow/Deny` on either unit. uid's unauthenticated
   `http.server` is safe only while loopback-only — one bind edit
   exposes directory listing; `IPAddressDeny=any` +
   `IPAddressAllow=localhost` would make the unit itself enforce it.
2. **Spec/unit drift:** HARDWARE-SPEC architecture says
   `Restart=always, WatchdogSec`; units use `Restart=on-failure` and
   no `WatchdogSec` (bodyd comment explains notify/watchdog would
   restart-loop the sim — correct for v0, but the spec should say
   so, and a real bodyd needs sd_notify + latched-estop persistence
   + human re-arm before either is enabled). uid has
   `After=patrol-bodyd.service` with no `Wants=`/`Requires=`, so
   ordering only — uid starts happily with bodyd dead (acceptable
   for a mock page, wrong once it shows live state).
3. **Dashboard accessibility:** e-stop/dead-man have no
   `aria-pressed`, status/log have no `aria-live`, canvases have no
   text fallback, route textarea has no `<label>`, and keyboard
   hold-to-run for the dead-man is unhandled (button keyboard
   activation is a click, not a hold — a keyboard-only operator
   cannot hold it, and key-repeat behaviour is undefined). Touch
   path is the designed one; say so or fix it before real use.
4. **PWA installability:** `manifest.json` has `"icons": []` — not
   installable as-is on most browsers; no CSP header possible from
   `http.server` (inline script/style throughout). Fine for mock
   loopback; both must be revisited the day uid serves anything
   real or non-loopback.
5. **Stale-state presentation risk (future):** tiles show static
   values (IDLE, caps, policies) inside MOCK badges — honest today.
   When live data lands, each tile needs a per-tile source/freshness
   stamp or the MOCK badge removal will silently upgrade static
   text to apparent telemetry. Flagged now so the wiring lane
   inherits it as a requirement, not a surprise.

## Tests

`test_cycle5_ops.py` — static only (dashboard MOCK labelling,
no-motion-path, e-stop latch, dead-man release set, systemd floor,
BOM stale-flag/BT2-06 gate, thermal-doc honesty + table arithmetic
recomputed from the documented formula). **27/27 pass**
(`python3 -m unittest test_cycle5_ops`); arithmetic checks prove
doc consistency, not hardware.

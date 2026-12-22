# Lane D — dashboard v2 + Android companion (2026-12-21)

**SIM/MOCK ONLY. Nothing proven on a real Go2 Air; Android stub not
phone-tested. No commit made (per lane instruction).**

## Dashboard v2 (`dashboard/index.html`)

True-black (`#000`) redesign, screenshot-checked desktop
(`dashboard/shot-v2-desktop.png`, 1400×2400) and mobile
(`dashboard/shot-v2-mobile.png`, 412×3400) via headless Chromium;
both viewed, label clipping fixed, re-shot.

Panels (every card MOCK-badged, pinned by tests): Governor,
**Planner** (top-down route canvas + dashed mock 8×6 m geofence,
dock marker, route length/loop-time mock math, schedule table),
**Detection** (mock feed, thresholds, person alert/slow/stop, face
recognition never, detector unavailable), Camera, LiDAR voxels,
**Battery** (mock discharge curve + meter, return ≤30% / sit ≤15%),
**Weather gate** (manual entry only — page stays network-silent,
CSP `connect-src 'none'` unchanged, explicitly "no live weather",
mock go/no-go rules), **Timeline** (invented mock history), Event
log. Source selector REAL stays disabled/locked (T0–T11).

Preserved: e-stop per-browser latch + two-step reset, dead-man
release semantics, route validation/save/clear, all prior test pins.
Fixed: clear-route handler was assigned inside e-stop `onclick`
(delete only worked after an e-stop tap) — now top-level, with a
regression test. SW untouched (`patrol-os-v5` pin; network-first
HTML delivers v2 to installed PWAs).

## Android companion (`android/`)

- `android/SPEC.md` — companion role, safety invariants, gated
  future LAN-to-bodyd transport (intents only, governor wins,
  dead-man + heartbeat, stale-data labeling, privacy), T0–T11 gates.
- Native stub `com.xyqen.patrol` v0.1-mock (Java, minSdk 26 /
  targetSdk 34, no Gradle): true-black native panels mirroring
  dashboard v2 (planner/battery canvases drawn natively), local
  e-stop latch (two-step reset, sends nothing), dead-man hold
  (releases on pause), manual weather gate, mock
  detection/timeline/log.
- **Zero permissions** — no `INTERNET`: provably cannot open a
  socket, fetch weather, or send motion
  (`aapt2 dump permissions` → package line only).
- Built + signed (v2/v3 verify OK): `android/build/patrol.apk`
  (84,279 B, sha256
  `975fbef13e6e8a42813730de8d81c9bb21bfb76db5d9d0eb5338630db7aad228`),
  copied to `~/workspace/your_files/xyqen-patrol.apk`.
  `./android/build.sh` rebuilds (JDK/SDK symlinked from
  xyqen-travel-android tools, same as Kinly). Keystore/password
  generated locally, gitignored. **Not phone-tested** — install/
  launch verdict is Landon's.

## Tests

New `test_lane_d_dashboard_android.py` (9 tests): panel presence +
MOCK badges, true black, weather manual-only/no-fetch, simulated
battery/planner labels, no face recognition, clear-route
regression, Android zero-permissions, no network/token code in
stub, spec gates.

Run: lane D + cycle2/cycle3/cycle5 ops + WS6 + lane C security =
**131 tests OK**. (One unrelated failure seen in
`test_reviewer_cycle5` perception-watchdog pin while other lanes
were concurrently adding `patrol_os/{planner,timeline,scenarios,
voice,night}.py` — not this lane's files; integrator to re-check.)
Suite total moves; `tools/count_tests.py` remains the authority.


## Integration update (2026-12-21, D-007)

Battery panels now read return ≤40% / governor floor 30% /
sit ≤15% in dashboard + Android; dashboard re-screenshot-
checked, APK rebuilt (84,279 B, sha256
`7906d026012cd00790e62dc726351bd23b284543f0d2cc85dfb25061093994c3`,
zero permissions, not phone-tested). See
`features-reviewer-integration.md`.

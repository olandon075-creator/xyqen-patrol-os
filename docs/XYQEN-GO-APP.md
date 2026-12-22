# XYQEN Go v1.1 — companion app

Original XYQEN companion for a Go2 Air patrol setup. Clean-room:
**no Unitree code, assets, UI, icons, or text** are used or copied.

> **Blunt status:** XYQEN Go v1.1 is **not phone-tested yet**, and
> pairing and drive are **NOT claimed to work** until they pass
> supervised T0–T5 testing on the real Go2 Air, with its actual
> shipped firmware, in hand. Until then every robot-facing path in
> this document is a gated implementation waiting for proof, not a
> working feature. Do not rely on this app to move, stop, pair with,
> or recover a real robot.

## What it is / is not

- **Is:** a local, single-operator companion — Pair, Drive, Camera,
  LiDAR (mock point mapping), Patrol, and Settings — built around a dead-man control, a hard
  speed governor, and an e-stop latch.
- **Is not:** a cloud app. There is **no account, no cloud binding,
  no OTA/update trigger, no remote-over-internet control, and no
  location tracking**.
- **Is not** a safety device. The in-app e-stop is a local latch; it
  is not a substitute for the robot's own stop, a physical
  controller stop (if one is in the box), keeping clear of the
  robot, or a spotter.

## Features

### Pair — BLE discovery and provisioning

- Scans for nearby BLE advertisements and lists candidates with
  signal strength so the operator picks the intended robot instead
  of the app guessing.
- Connects over BLE (GATT) for the provisioning exchange only.
  BLE is a setup channel, not the drive/video transport.
- Provisioning payloads are encrypted with **AES in CFB mode**
  using a **key and IV entered by the user**. Nothing is hardcoded,
  derived from a serial number, fetched from a server, or shipped
  in the APK.
- The entered key/IV are stored **encrypted under an Android
  Keystore key** in app-private storage. They are never written to
  logs, never shown back in full after entry, and can be wiped
  from Settings (see *Settings*).
- A wrong key/IV, a truncated entry, or a failed decrypt is a hard
  stop with an error state — the app does not retry with guesses,
  fall back to plaintext, or try default keys. There are no
  default keys.
- Pairing in XYQEN Go does **not** create or change any vendor
  account binding. First bind of a sealed unit still happens in
  the official app at T0, as the sole client, per the runbook.

### Wi-Fi handoff and LAN probe

- After provisioning, the app hands off to Wi-Fi: the phone joins
  the robot's AP network, or both phone and robot sit on the same
  local LAN (STA), per the mode chosen in Settings.
- The app then runs a **LAN probe** against the configured robot
  address: is something answering on the local network, at the
  expected address, within a short timeout? The probe result
  (reachable / unreachable / timed out, with the address probed)
  is shown plainly.
- Probe success proves only that a host answered on the LAN. It
  does **not** prove the host is the robot, that a session will
  open, that state will stream, or that drive works. Those are
  T2–T5 questions.
- All traffic is local-network only. The app has no cloud endpoint
  to fall back to, and a failed probe never triggers one.

### WebRTC — gated stub

- The WebRTC session layer exists as a **gated stub**: the shape of
  the handshake (local AP / local STA) is present, but session
  establishment stays gated off until the supervised gates allow
  it. Remote/public-network mode is refused by design.
- While gated, the app opens no peer connection, sends no session
  description, and accepts no media. UI state says so; it does not
  fake a "connected" state.
- Only one client may talk to the robot at a time. XYQEN Go must
  never run a session while the official app is connected, or
  vice versa (app XOR code, never both).

### Drive — dead-man + governor

- Drive requires a **continuous dead-man hold** plus joystick
  input. Release the hold, lift the finger, background the app,
  lock the screen, or lose the link, and the commanded intent
  goes to zero.
- Every intent passes the **governor**, which hard-caps speed at
  **0.6 m/s linear / 0.8 rad/s angular**. Settings can lower the
  caps; nothing in the app can raise them above 0.6/0.8.
- While the WebRTC gate is closed, the e-stop is latched, the
  dead-man is released, or no session exists, drive intents are
  **discarded — not queued, not buffered, not replayed** when a
  gate later opens. A stale intent must never move the robot.
- First real-motion tests, if the gates ever open, start at
  ≤0.2 m/s under supervision (Gate A / T6–T9 territory). v1.0
  drive is not approved for unsupervised or unattended use, ever,
  under this document.

### Camera — placeholder, stream-ready

- The Camera tab is a **placeholder surface that is stream-ready**:
  layout, aspect handling, and status overlays (no-feed / gated /
  error) exist so a real stream can drop in after T4 measures the
  actual resolution, frame rate, and latency.
- v1.0 shows **no live feed and claims none**. No recording, no
  photo capture, no cloud upload. A black/placeholder frame is
  labelled as no-feed, never dressed up as video.

### LiDAR — point mapping (mock, v1.1)

- True-black 3D point-cloud viewer over a **deterministic synthetic
  room** (walls, floor, obstacle boxes, anonymous person blob),
  labeled MOCK in header, viewer, stats, and export. **No sensor
  source; no real LiDAR claim.**
- 0.10 m voxel downsample, 0.25 m top-down occupancy, amber
  geofence + cyan route + dog-marker overlays, density/nearest/
  frame-age stats, rate shown claimed/unmeasured.
- Drag rotate, pinch/button zoom, top-down/3D, clear/regen,
  stale/empty simulation. Stale (>500 ms), empty, future-stamped,
  or missing frames are hard red warnings — fresh-but-empty is the
  false-clear worst case, never an all-clear.
- Mock PLY export prepared in memory only (header labeled MOCK);
  nothing written/uploaded. Pipeline design + proven/claimed/
  unknown: `docs/LIDAR-MAPPING.md`. Real stream gated behind T5.

### Patrol

- Patrol tab holds route/status presentation and patrol-window
  intents (start/stop request, route selection) as **intents
  only**. The governor and the supervised gates decide; the app
  does not autonomously drive a route.
- Patrol stays gated behind T0–T5, the motion gates, and a
  recorded patrol enable. Until then patrol controls produce
  discarded intents and a plain "gated" state, same as Drive.
- Detection, if shown, is anonymous presence only. **No facial
  recognition, no identity tracking, no cloud upload of frames.**

### Settings

- Robot address (IP) and connection mode (AP / STA-LAN).
- Speed caps, adjustable **downward only** from 0.6/0.8.
- Key/IV entry and **wipe** (deletes the Keystore-encrypted
  material; re-entry required before any new provisioning).
- Local reset: clears address, mode, caps, and stored key
  material. There is no account to sign out of and nothing
  server-side to delete.

### E-stop latch

- One obvious e-stop control, reachable from Drive and Patrol.
  Pressing it **latches**: drive and patrol intents are discarded
  until the operator deliberately resets it with a two-step
  confirm. It does not auto-reset on reconnect, app restart, or
  gate change.
- The latch is **local to the app**. Until a real session path is
  proven at the gates, it stops nothing on the robot and is
  labelled that way. Even after proof, it never replaces the
  robot's own stop or a spotter.

## Permissions audit

Every permission the app requests, why, and what happens if it is
denied. If a build requests anything not in this table, that build
does not match this document — stop and audit before installing.

| Permission | Scope / flags | Why it exists | If denied |
|---|---|---|---|
| `BLUETOOTH_SCAN` | `neverForLocation` | BLE discovery of the robot during Pair. Declared never-for-location: scan results are not used to derive location. | Pair cannot scan; rest of app still opens. |
| `BLUETOOTH_CONNECT` | Runtime (Android 12+) | Connect to the chosen BLE device for the provisioning exchange. | Pair cannot connect; no provisioning. |
| `ACCESS_FINE_LOCATION` | `maxSdkVersion 30` only | Legacy requirement: Android ≤11 (API 30) refuses BLE scan results without it. Not requested at all on Android 12+. Never used for tracking, maps, or geofencing. | On Android ≤11, BLE scan returns nothing. On Android 12+, permission does not exist for this app. |
| `INTERNET` | Normal | Opens sockets **to the local network only**: LAN probe and, once ungated, the local WebRTC session. No cloud endpoint, analytics, ads, or account server exists to talk to. | LAN probe and any session fail; app stays in gated/offline states. |
| `ACCESS_NETWORK_STATE` | Normal | Detect whether the phone is on Wi-Fi at all, and react when the network drops mid-handoff instead of hanging. | Handoff state may be stale; probe still times out safely. |
| `ACCESS_WIFI_STATE` | Normal | Read current Wi-Fi connection state during the AP/LAN handoff so the UI can show which network the phone actually joined. Read-only; the app does not scan for or join networks by itself. | Handoff screen cannot confirm the joined network; operator verifies manually in system settings. |

Explicitly **not** requested and **not** done:

- No `ACCESS_BACKGROUND_LOCATION`, no location tracking, no
  geofence-by-GPS. The one legacy location permission above is
  capped at API 30 and exists only because old Android demands it
  for BLE scans.
- No camera or microphone permission — the Camera tab displays a
  (future) robot feed; the phone camera/mic are never used.
- No contacts, storage/media, SMS, phone, or notification access.
- No cloud binding, account sign-in, OTA trigger, analytics, or
  advertising identifier. Nothing leaves the local network.

## Install and use

### Install

1. Get the XYQEN Go v1.1 APK from the builder through the usual
   XYQEN channel. There is no Play Store listing and no account
   to create.
2. On the phone, allow installs from that source when Android
   prompts (Settings → Apps → Special access → Install unknown
   apps, for the browser/file app you used). Turn it back off
   after installing if you prefer.
3. Install and open the app. **First launch is a phone test, not
   a robot test** — v1.1 has not been phone-tested yet, so report
   crashes, layout breakage, and permission-prompt weirdness
   before connecting anything.
4. Grant Bluetooth (Nearby devices) permission when asked, if you
   intend to use Pair. On Android 11 or older, also grant the
   legacy location permission or BLE scans will return nothing;
   the app explains this at the prompt.

### Use — supervised order of operations

1. **Settings first.** Set connection mode (AP or STA-LAN) and the
   robot address. Confirm caps read 0.6/0.8 or lower.
2. **Enter key/IV** (Pair or Settings) exactly as provided for
   this unit. It is stored Keystore-encrypted. Never paste it into
   chat, logs, or screenshots.
3. **Pair.** Start the BLE scan, pick the intended robot from the
   list (check signal strength; if two candidates look alike,
   stop and disambiguate physically), connect, and run
   provisioning. Read the result state before touching Wi-Fi.
4. **Wi-Fi handoff.** Join the robot AP or the shared LAN in
   system Wi-Fi settings as directed, return to the app, and run
   the LAN probe. Reachable ≠ session-ready; it only means a host
   answered.
5. **Drive / Camera / Patrol** remain gated until the supervised
   gates open them. Expect "gated" states and discarded intents;
   that is the app working as specified, not a bug to work
   around.
6. **E-stop** any time something looks wrong, then use the
   robot's own stop and keep clear. Reset the latch only with
   the two-step confirm, only when the area is clear and a
   spotter is present.

## T0–T5 supervised test checklist

Two people (operator + spotter), clear flat floor ≥3×3 m, no kids
or pets, battery >50% before every step, painter tape and tape
measure on hand. **A fail, abort, or blocked result stops the
checklist.** One client at a time: official app XOR XYQEN Go/code,
never both. Decline every firmware update. Secrets (key/IV,
serial) never go in logs, chat, or photos. This checklist
summarises the runbook card (`docs/CARD-T0-T5.md`); the runbook
wins on any conflict.

- [ ] **T0 — Bind (official app, sole client).** Inventory the box
  (handheld controller? Y/N), inspect, charge per manual,
  screenshot every prompt before tapping, bind to the operator's
  own account, record firmware + serial privately, decline the
  update, auto-update OFF with screenshot proof. Brief supervised
  stand/walk in the official app. XYQEN Go stays closed.
  *Pass:* app control OK, firmware recorded, no update taken.
- [ ] **T1 — AES + lockdown.** If firmware ≥1.1.15, obtain the
  unit's key through the operator's own account only; enter it
  into XYQEN Go (Keystore-encrypted storage) and confirm the app
  neither displays it back nor logs it. Firmware <1.1.15: log
  AES as N/A. Router: block the robot MAC from WAN, static DHCP
  lease, isolated SSID if STA-L. Then close the official app
  completely and wait 30 s.
  *Abort:* key would pass through chat/log, or the robot cannot
  stay offline.
- [ ] **T2 — Connect, send nothing (XYQEN Go/code, sole client).**
  BLE scan finds the robot; provisioning exchange completes or
  fails cleanly with a named error; Wi-Fi handoff done; LAN probe
  answers at the logged address. Hold 2 min. No motion intents
  are sent — Drive stays gated and intents are discarded.
  *Pass:* pairing + probe succeed (or fail cleanly and stop the
  card), address logged, no "robot busy", stable hold. Max 5
  attempts total, then stop with the verbatim error (secrets
  scrubbed).
- [ ] **T3 — State stream.** If standing is needed, stand via the
  official app first, close it fully (30 s), then XYQEN Go/code
  as sole client. Stream state 2 min; send no sport/motion
  commands. *Pass:* continuous updates, battery/mode plausible,
  zero disconnects. Frozen or wild values = fail, stop.
- [ ] **T4 — Camera.** Stream 2 min; log **actual** width/height/
  fps; clap/wave latency check; save one frame locally, no cloud
  upload. Only now may the Camera placeholder be wired to the
  measured stream. *Abort:* no video, or latency >1 s sustained.
- [ ] **T5 — LiDAR/pose.** Stationary voxel rate/axes; box trials
  at taped 0.25/0.5/1.0/1.5/2.0 m; empty-room baseline; 600 s
  stationary pose; A/B continuity handoffs (code at A → official
  app drive → code at B, Δ within ±0.10 m, ×3); taped 2 m square
  ×3 at ≤0.2 m/s with avoidance ON verified, code handoff between
  repeats. *Pass:* per runbook thresholds (box range ±0.3 m,
  appearance/clearing p95 limits, drift limits, or drift logged
  `blocked`). Blocked drift passes T5 but blocks autonomy claims.

**After T5: STOP.** File the logs, send the T0–T5 analysis for
review, and do not start motion gates (T6–T11) or ungate Drive
without a recorded decision. Passing T0–T5 proves pairing, probe,
state, camera, and sensing on this unit/firmware — it still does
not prove XYQEN Go drive; that is what the later motion gates are
for.

## Error states

Every failure is a named, visible state. The app never silently
retries forever, fakes success, or falls back to a cloud path.

| State | Meaning | Operator action |
|---|---|---|
| Bluetooth off / permission denied | Scan or connect cannot start. | Enable Bluetooth, grant Nearby devices (and legacy location on Android ≤11), retry Pair. |
| No BLE candidates | Scan finished, robot not seen. | Move closer, confirm robot is powered and in pairing state, rescan. Do not pick a look-alike device. |
| BLE connect failed / dropped | GATT connection refused or lost mid-provisioning. | Retry once from a clean state; repeated drops = stop, log verbatim error, end the session. |
| Key/IV missing or malformed | Entry empty, wrong length, or not valid input. | Re-enter carefully. No defaults exist; do not guess. |
| Decrypt / provisioning rejected | Wrong key/IV or robot refused the payload. | Hard stop. Verify the key/IV source privately; never brute-force or try other units' keys. |
| Wi-Fi handoff incomplete | Phone not on the robot AP / shared LAN. | Join the correct network in system settings; confirm the SSID the app reports. |
| LAN probe unreachable / timeout | Nothing answered at the configured address. | Check address, mode (AP vs STA), router isolation/WAN-block rules, and that the robot is awake. Probe success is required before any session attempt. |
| Robot busy | Another client holds the session. | Close the official app completely (force-stop, wait 30 s) or close XYQEN Go — one client only. |
| WebRTC gated | Session layer intentionally closed pending gates. | Expected in v1.1. Not an error to bypass; wait for a recorded gate decision. |
| E-stop latched | Operator stop is active; intents discarded. | Clear the area, spotter present, two-step reset only when safe. |
| Dead-man released / link lost | Intent zeroed by design. | Re-hold to drive (once ungated); investigate repeated link loss before continuing. |
| Camera no-feed | Placeholder shown; no stream proven yet. | Expected until T4. After T4, treat as stream failure: check session, then stop. |
| Caps locked | Attempt to raise caps above 0.6/0.8 refused. | Working as designed. Caps only go down. |

## Accessibility

- All controls have text labels, not icon-only or colour-only
  meaning; gated/latched/error states are written in words, with
  colour as a redundant cue only.
- Touch targets are sized for gloved/field use (≥48 dp), and the
  dead-man and e-stop are reachable without precision gestures.
  No function requires multi-finger gestures, shaking, or timing
  tricks.
- True-black UI with high-contrast text; status text stays
  legible in bright light as far as the phone allows, and the app
  respects system font-size scaling instead of clipping labels.
- Screen-reader (TalkBack) labels on every control, including
  joystick direction, latch state, and probe result; state
  changes (latched, gated, probe reachable) are announced, not
  only shown.
- No flashing animations; motion in the UI is minimal and never
  required to understand state.
- Accessibility here is a design requirement, **not a tested
  claim** — it joins the phone-test list below and must be
  verified on the actual phone with TalkBack and large fonts
  before anyone relies on it.

## Proven / claimed / unknown

### Proven

- Nothing about pairing, provisioning, probe, state, camera, or
  drive on a real Go2 Air. The unit's shipped firmware behaviour
  is unobserved until T0.
- The design constraints in this document: governor caps
  0.6/0.8, discarded (never queued) intents while gated/latched,
  local e-stop latch, user-entered AES-CFB key/IV with
  Keystore-encrypted storage, no account/cloud/OTA/tracking, and
  the permission set in the audit table. These are properties of
  the app as specified; verify them against the actual build's
  manifest and behaviour at install time.

### Claimed

- That BLE discovery/provisioning with AES-CFB, the Wi-Fi handoff,
  and the LAN probe will work against this Air on its shipped
  firmware. Plausible from public research; **unproven** until
  T1–T2 on the real unit.
- That the gated WebRTC stub can be ungated into a working local
  session. Unproven until T2–T3.
- Camera stream parameters (resolution/fps/latency) from public
  sources. Unproven until T4 measures them.

### Unknown

- Shipped firmware version and forced-update behaviour at first
  bind (the main T0 risk).
- Whether this Air/firmware exposes the expected BLE
  provisioning, state, camera, and LiDAR/pose paths at all, and
  at what rates/quality (T2–T5).
- Whether drive through XYQEN Go is achievable within the
  governor/dead-man rules without rooting, flashing, or disabling
  safety systems — all of which are refused. If it requires any
  of those, the answer is stop, not work around.
- Phone behaviour: install, launch, permissions flow, layout,
  TalkBack, and battery use on the operator's actual phone.
  **Not phone-tested yet.**

**Bottom line:** treat XYQEN Go v1.1 as a gated, local-only
companion whose robot-facing features are claims awaiting
supervised T0–T5 proof on the real Air — not as a working remote
control. Pairing and drive are not claimed to work until that
proof exists.

## v1.3 Twin embodied mode (2026-12-22)
APK v1.3 (versionCode 15, 133518 B, sha256 4f376426…) + web deployed
go.xyqen.com / go.xyqen.com/web/ verified live (APK hash match).
Twin tab/card: chat/voice, senses line, gated proposals (posture confirm,
drive UNLOCK+dead-man+confirm caps 0.6/0.8, patrol/explore proposal-only,
stop immediate), exploration journal export/share, Mock Explore offline.
Brain: web/twin.js + android TwinAgent.java mirror, on-device deterministic
tool router, no cloud LLM, no consciousness claim, no unattended motion.
Tests: twin.js 38, governor 14, crypto 20, TwinAgentTest 24. Screenshots:
web/twin-web-desktop.png, web/twin-web-mobile.png. Real-dog Twin tools
unproven until T0-T5 + phone test.

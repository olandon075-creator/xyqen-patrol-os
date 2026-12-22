# Patrol OS Android companion — spec + stub status

**SIM/MOCK ONLY. Untested on a real Go2 Air and untested on a phone.**
Nothing here connects to, commands, or proves anything about a robot.
Real adapter refuses motion; caps stay 0.6 m/s / 0.8 rad/s; governor is sole motion egress (D-001/D-002). No purchase/spending implied.

## What exists (Lane D, 2026-12-21)

Native stub app (`com.xyqen.patrol`, minSdk 26 / targetSdk 34, Java,
no Gradle — direct aapt2/javac/d8/apksigner like other XYQEN apps):

- True-black native UI mirroring dashboard v2 panels: Governor,
  Planner (top-down route + mock geofence canvas), Detection (mock
  feed), Battery (mock discharge curve + return/sit thresholds),
  Weather gate (manual entry only), Timeline (mock), Event log.
- E-stop button: **local latch only**, two-step reset, persisted in
  app-private storage. Sends nothing. Not a safety latch — the real
  latch must live in bodyd/governor.
- Dead-man hold button: press-and-hold, releases on up/cancel/pause.
  Mock only; disabled while e-stop latched.
- **No `INTERNET` permission** (and no other permissions): the stub
  provably cannot open a socket, fetch weather, or send motion.
  Verify: `aapt2 dump permissions build/patrol.apk` → none.
- Holds no motion token and must never be given one. No face
  recognition, ever. Detection/recording local-only by design.

Build: `./build.sh` (JDK/SDK symlinked from
`~/workspace/xyqen-travel-android/tools`, same as Kinly). Produces
`build/patrol.apk`, signed with a locally generated keystore
(password file 0600, never committed/shared). APK also copied to
`~/workspace/your_files/xyqen-patrol.apk` for phone install.
**Not phone-tested** — install/launch verdict is Landon's.

## Companion role when hardware exists (future, gated)

The phone is a supervised operator console, never a motion path:

1. Transport (not built): LAN-only to bodyd on the companion Pi,
   paired explicitly, TLS + per-device key, no cloud relay, no
   port-forwarding. Adding `INTERNET` permission is a reviewed
   change, not a stub edit.
2. Intents only: start/stop patrol window, route select, ack alert,
   e-stop *request*. Governor/bodyd decide; governor wins
   disagreements. Dashboard/app e-stop never substitutes for the
   bodyd latch or the robot's own stop.
3. Dead-man: motion windows require continuous hold + heartbeat;
   release, app pause, screen lock, or link loss ⇒ governor stops.
   Heartbeat timeout value is a T6–T11 measurement, not a guess.
4. Telemetry is read-only display (pose, battery, detections,
   timeline from bodyd audit log), each tile labeled with source +
   age; stale data must render stale, never as live.
5. Weather: if live weather is ever added, it is fetched by bodyd
   (or entered manually), shown with source/time, and only gates
   go/no-go — it never moves the robot.
6. Privacy: no face recognition, no cloud upload of frames/audio,
   local retention planner, route/home-layout data stays on device
   + Pi, deletable from the app.

## Gates before any of that is real

T0–T5 read-only first boot (approval not yet established) → T6–T11
(blocked as written; needs gate-split decision) → recorded enable.
Until then this app stays a labeled mock, same as the dashboard.

## v0.2 XYQEN Go (2026-12-21)
Original app, no vendor code/assets/decompilation. True-black 5 tabs
(Home/Drive/Camera/Patrol/Settings), offline WebRTC handshake stub
(LocalAP/LocalSTA/Remote shapes; Remote refused), governor-capped
mock joystick + dead-man + local e-stop latch, camera placeholder,
mock battery, settings IP/mode/caps (hard max 0.6/0.8). Zero
permissions incl. no INTERNET — provably sends nothing. APK
~/workspace/your_files/xyqen-go.apk (88KB, signed v2/v3, sha256 in
build log), mock render xyqen-go-v02-mock.png (not a phone
screenshot). Not phone-tested. Parity: docs/GO-APP-PARITY.md.

## v1.0 XYQEN Go (2026-12-21)
Production-structure build: 6 tabs Home/Pair/Drive/Camera/Patrol/
Settings, true-black native. Pair: BLE scan (ffe0 filter, runtime
perms), GATT provisioning sequence (handshake/serial/STA/SSID/
password/country, AES-CFB user-entered key/IV in Keystore-encrypted
storage, shell-metachar rejection, timeouts/error states), LAN
handoff TCP probe 9991/8081 private-IP only. WebRTC gated stub,
drive intents discarded governor-capped, camera placeholder,
e-stop local latch, offline tabs, accessibility labels/48dp targets.
Permissions: BLUETOOTH_SCAN neverForLocation, BLUETOOTH_CONNECT,
ACCESS_FINE_LOCATION maxSdk30, INTERNET (LAN probe), network/Wi-Fi
state. No cloud/OTA/account/analytics. Signed APK 104,759 B v2/v3,
sha256 0e64a3d0474aa43c1a1e18b0914ab3a2ae039b91b82a270aae5af37d4f47a0e2,
~/workspace/your_files/xyqen-go.apk. Protocol JVM tests 137 PASS.
Renders xyqen-go-v10-{home,pair,drive}.png (not phone screenshots).
NOT phone-tested, pairing/drive NOT claimed working until T0-T5
supervised on real Air. Detail docs/XYQEN-GO-APP.md.

## v1.1 XYQEN Go — LiDAR point mapping (2026-12-21)
New 7th tab LiDAR: true-black 3D point-cloud viewer (synthetic mock
room, labeled MOCK everywhere), 0.10m voxel downsample, 0.25m
top-down occupancy, geofence/route/dog overlays, density/rate/age
stats, drag rotate + pinch zoom + buttons, top-down/3D, clear/
regen, stale/empty simulation with hard warnings (fresh-but-empty
= false-clear, never all-clear), mock PLY export in memory only.
Pure-Java LidarMap core + LidarTest 56 checks (193 JVM total with
protocol). No new permissions, offline. Signed APK 112,951 B v2/v3,
sha256 46114bd4a3f7abb57e58739095aea20259c52c8fc1cccbfc28fb9c122869a50f,
~/workspace/your_files/xyqen-go.apk. Renders xyqen-go-v11-lidar{,-top}.png
(not phone screenshots). NOT phone-tested, NO real LiDAR claim —
real L2 pipeline gated behind T5. Detail docs/LIDAR-MAPPING.md.

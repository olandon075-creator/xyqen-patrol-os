# XYQEN Go Web
Browser control for Go2 Air: WebRTC con_notify signaling (AES-GCM/RSA-PKCS1/AES-ECB
in-page), validation MD5, telemetry, video, LiDAR frame rate, gated drive
(ARMED, caps 0.6/0.8, e-stop). AES key entered locally, never
sent/logged; optional localStorage on-device only.
Live: https://go.xyqen.com/web/ (HTTPS->robot HTTP may be mixed-content blocked;
fallback: `python3 -m http.server 8080` here, open http://<LAN-IP>:8080, or open
xyqen-go-web.html single-file from Files).
Tests: `node test_crypto.js && node test_governor.js && node test_unitree.js` (mock-robot signaling e2e; mock Unitree fetch).

## v2.2 in-app Unitree key fetch (code 21)
Pair tab step 4 (APK) / top card (web): owner types own Unitree email+password,
app logs in to global-robot-api.unitree.com (MD5 password, signed headers from
public open-source connector shape), lists bound devices, saves dev.key via
Keystore (APK) / fills key field (web), masked last-4 only. Password never
stored/logged. Web fetch may CORS-block — APK is the reliable path. Manual
32-hex paste remains as fallback. No real-login test done (owner-only).
Real-dog connection unproven until T0-T5, owner present.

## v1.3 Twin embodied mode (app + web)
Twin tab/card: chat + voice (SpeechRecognition/TTS where available), senses
context (battery/mode/LiDAR fps/video/topics/gate), gated tool proposals
(look/status read; stand/sit/damp confirm; drive ARMED+confirm caps
0.6/0.8; patrol/explore proposal-only), exploration journal (localStorage /
SharedPreferences, export/share), offline Mock Explore (labeled MOCK).
Twin is on-device software (twin.js / TwinAgent.java mirror), no consciousness
claim, no cloud brain, no autonomous unattended motion. Tests:
`node test_twin.js` (38) + TwinAgentTest (24).

data2=2 (fw<1.1.15) static key handled automatically like open-source drivers; key prompt only data2=3 per-device.

## v1.4 Autonomous Twin (app + web)
Supervised autonomy, controlled environment: perception->decision loop
(autonomy.js / Autonomy.java mirror), perimeter watch (observe/alert,
never approach), patrol waypoints, curiosity explore (own target choices,
visited memory), geofence, LiDAR stop-bubble mandatory (FreeAvoid off on
Air), stale-LiDAR stop, battery return/sit, weather 5-35C dry gate,
journal. HARD NONVIOLENCE: never chase/ram/contact people/animals;
yield 2.0m person / 2.5m animal, retreat <1.4m, no aggressive posture
(sport allowlist stand/sit/damp/stop), de-escalate; violent chat commands
refused. First-person curious voice is presentation only — deterministic
on-device software, no consciousness claim, no unattended guard duty.
Supervised only: heartbeat fresh, ARMED + validated + live LiDAR sectors
for real explore (Twin relay connected counts as supervisor); geofence +
10-min limit; DISARM/link-loss/timeout stops. SIM world (web canvas + app)
runs full loop. Tests: node test_autonomy.js + AutonomyTest.java.
v3.0: big ARM/DISARM (no dead-man), night-vision filter (auto/on + gain),
live realtime LiDAR 3D/top-down canvas (fps/points/nearest, SIM labeled),
speed slider, joystick/pad, relay arm/disarm/explore commands.

## v1.5 production app (21.5 MB APK)
Clean UI/controls: icon tab bar, status pill, bundled DejaVu fonts,
hero renders, environment maps (6), training scenarios (12 + previews),
3D robot model viewer (models/go2.obj, drag rotate), sound cues
(start/alert/yield/retreat/waypoint/home/estop/curiosity/scan/battery),
LiDAR replay clouds (4 synthetic, labeled), field manual diagrams (4).
All assets original procedural (android/tools/gen_assets.py), every asset
loaded by the app, no padding. Audit fixes: validated status text,
Patrol buttons run autonomy (no dead mock), Remote mode refused not
persisted. Function audit: autonomy/twin/governor/crypto JS tests +
AutonomyTest.java pass; real motion gated ARMED + validated + live LiDAR + supervisor/Twin. Phone/Air test still Landon's.

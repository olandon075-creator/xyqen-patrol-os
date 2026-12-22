# XYQEN Go Web
Browser control for Go2 Air: WebRTC con_notify signaling (AES-GCM/RSA-PKCS1/AES-ECB
in-page), validation MD5, telemetry, video, LiDAR frame rate, gated drive
(UNLOCK + dead-man, caps 0.6/0.8, e-stop). AES key entered locally, never
sent/logged; optional localStorage on-device only.
Live: https://go.xyqen.com/web/ (HTTPS->robot HTTP may be mixed-content blocked;
fallback: `python3 -m http.server 8080` here, open http://<LAN-IP>:8080, or open
xyqen-go-web.html single-file from Files).
Tests: `node test_crypto.js && node test_governor.js` (mock-robot signaling e2e).
Real-dog connection unproven until T0-T5, owner present.

## v1.3 Twin embodied mode (app + web)
Twin tab/card: chat + voice (SpeechRecognition/TTS where available), senses
context (battery/mode/LiDAR fps/video/topics/gate), gated tool proposals
(look/status read; stand/sit/damp confirm; drive UNLOCK+dead-man+confirm caps
0.6/0.8; patrol/explore proposal-only), exploration journal (localStorage /
SharedPreferences, export/share), offline Mock Explore (labeled MOCK).
Twin is on-device software (twin.js / TwinAgent.java mirror), no consciousness
claim, no cloud brain, no autonomous unattended motion. Tests:
`node test_twin.js` (38) + TwinAgentTest (24).

data2=2 (fw<1.1.15) static key is REDACTED in this public repo — enter it in the AES key field; data2=3 (fw≥1.1.15) uses the per-device key, same field.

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
Supervised only: Landon present, heartbeat fresh, UNLOCK+dead-man real;
real adapter gated until T0-T5 pass AND nearest-obstacle perception
exists (LiDAR decode capture-only today). SIM world (web canvas + app)
runs full loop. Tests: node test_autonomy.js (35 sim scenarios) +
AutonomyTest.java.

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
AutonomyTest.java pass; real motion still gated T0-T5 + obstacle
perception + UNLOCK/dead-man/supervisor. Phone/Air test still Landon's.

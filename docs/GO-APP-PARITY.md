# Unitree Go app (Go2) — feature parity matrix vs XYQEN Patrol v0.2

Research date: 2026-12-21. **Public sources only** (manufacturer
shop/manuals, app-store listing, reseller manuals/docs, support FAQ).
No decompiling, no copying proprietary code/assets/UI, no DRM/account
bypass, no credential handling. This is a clean-room feature inventory
for an original companion app; names below are descriptive, not a
request to clone Unitree's interface.

## Evidence labels

- **PROVEN-DOC** — stated in a primary/public manufacturer source
  (Unitree shop, Go2 user manual, Unitree support FAQ, official app
  listing). Proven *as documented*, **not** proven on Landon's sealed
  Go2 Air / its shipped firmware. Nothing here has been verified on
  that unit; that is what T0–T5 are for.
- **CLAIMED** — reseller/review/spec-table copy, marketing superlative,
  or a primary claim with no model/firmware/region scope. Treat as
  unverified for the Air in hand.
- **UNKNOWN** — no public evidence found, or sources conflict
  (e.g. LiDAR L1 360°×90° in the 2023 manual vs L2 360°×96° on the
  current shop page; camera fps by path). Must be measured/observed
  at T0–T5, not assumed.

XYQEN v0.2 as specified for this matrix: true-black tabs
Dashboard / Drive / Camera / Patrol / Settings; **offline WebRTC
handshake stub, no INTERNET permission**; governor-gated **mock**
joystick, caps **0.6 m/s / 0.8 rad/s**; e-stop **local latch only**;
camera **placeholder**; **mock** battery; Settings for IP/mode.
Real adapter still refuses motion. Vocabulary: `mock` (fake data,
labelled), `stub` (shape only, sends/receives nothing real),
`planned` (post-gate, original implementation), `refused`
(deliberately not building it).

Gates refer to this repo's runbook: T0 bind (official app, sole
client, decline update) · T1 AES/lockdown · T2 connect, send nothing ·
T3 state stream · T4 camera · T5 LiDAR/pose · T6–T11 code motion
(stand/graded stop, halt, link-kill, e-stop paths, obstacle, loop),
which additionally need recorded Gate A (supervised, ≤0.2 m/s first);
patrol needs recorded Gate B after T11. A parity row never overrides
a gate.

## Matrix

| Feature | Go app (evidence) | XYQEN v0.2 (mock/stub/planned/refused) | Gate |
|---|---|---|---|
| Account registration / login | PROVEN-DOC: register by email, log in, then add robot [1][2]. App Store: contact info, user content, identifiers linked to identity; identifiers may be used for tracking [3]. | **refused** — no account, no cloud identity, no INTERNET permission in v0.2. Local settings only. | Never for XYQEN; official-app account is T0-only, Landon's own |
| Robot binding (first use) | PROVEN-DOC: Bluetooth on, phone close to Go2, add robot, customise robot info [1][2]. | **stub** — Settings IP/mode fields only; no Bluetooth binding, no account bind. | T0 in official app; XYQEN never binds |
| Multiple robots bound | PROVEN-DOC: bind additional Go2 units from robot-name menu / "+" [1]. | **planned** (single-robot first; multi-profile is a local list, no account). | After T2–T3 on one unit |
| Unbind / switch account | PROVEN-DOC: Device → Robot Dog Settings → unbind; manual: Settings → Robot Settings → Switch Connection → Unbind, then another user can bind [1][2]. | **refused** — nothing to unbind; clearing local IP/mode is a Settings reset (**planned**). | T0/T1 observation only |
| AP mode (robot hotspot) | PROVEN-DOC: "AP router" mode; set hotspot name `GO2-XXXXXX` + 8-digit password, join it in phone Wi-Fi settings, confirm in app [1]. | **stub** — mode selector + IP field (expected AP address is CLAIMED, log actual at T2); handshake stub sends nothing. | T2 (connect, send nothing) |
| Wi-Fi / STA mode (join existing network) | PROVEN-DOC as "Wi-Fi connection mode": pick existing network, enter password [1][2]. Unitree docs do not use the term "STA" — that is XYQEN's label (STA-L = local LAN, WAN-blocked). | **stub** — mode selector only; no Wi-Fi provisioning, no password entry/storage in v0.2. | T1 router lockdown + T2; provisioning stays in official app |
| Remote (public-network / 4G) connection | CLAIMED/PROVEN-DOC by model: built-in 4G + eSIM "for more stable connection and remote control", **not supported by AIR** [2][4]. Region limits CLAIMED (non-mainland 4G limited to parts of Europe/Asia; US support UNKNOWN) [5]. | **refused** — no public-network remote control, no 4G path, no INTERNET permission. LAN/AP only, ever, unless Landon records a new decision. | Never under current D-001 posture |
| Handheld remote binding | PROVEN-DOC: bind in app — Settings → Remote Control Settings, switch on, enter remote code [2]; reseller doc: EMPLACE → data → Remote Control, enter 6-digit ID from sticker [1]. Handheld is optional on Air/Pro (shop sells Air/Pro with/without controller) [6]. | **refused** as an XYQEN function — physical controller, if in the box, is the independent safety stop, not app-paired by XYQEN. | T0 inventory (in box? Y/N gates T5e/T6+) |
| Companion (accompany) remote / ISS follow toggle | PROVEN-DOC (Pro/EDU): app manipulation interface → settings → motion status adjustment → side-following ON; wear companion remote, double-press M: slow follow max 1.5 m/s, again fast max 3.0 m/s [2]. Reseller: purple headlamp = accompany, double-click L2 enables avoidance in accompany, M exits [1]. **ISS 2.0 not supported by AIR** [2][4]. | **refused** for Air (hardware/feature absent); **planned** only as original vision-based follow on companion compute, governor-capped ≤0.6, never 1.5/3.0. | Vision follow: after T4+T5+T10, Gate B; ISS itself: never on Air |
| Live video (HD image transmission) | PROVEN-DOC: HD/ultra-wide real-time image transmission in app [2][3]; "dual stickers [sticks], real-time monitoring of shooting screen and point cloud map" [3]. Resolution/fps: brochure CLAIMED 1280×720, 120° FOV [7]; support FAQ CLAIMED 1080p30 or 720p60 recording, app 720p60 in ideal conditions [8]. Actual Air app-stream res/fps/latency UNKNOWN. | **stub** — Camera tab placeholder, labelled no-feed. No decoding, no recording. | T4 (measure actual res/fps/latency, save 1 local frame) |
| Photo / video recording, gallery | UNKNOWN: no primary source found describing in-app capture/gallery for Go2; do not assume it exists. | **planned** — local-only frame/clip capture with retention limits, no cloud upload. | After T4; recording/consent rules before patrol use |
| Perspective / view switch | CLAIMED: reseller doc links a "perspective switch" video for adjusting robot view in app [1]; exact views UNKNOWN. | **planned** — original camera/point-cloud/mock-map view toggle; v0.2 tabs are the shell. | After T4/T5 |
| Virtual joysticks (dual-stick drive) | PROVEN-DOC: precise dual-stick touch control + push-button mode switching [3]. Exact app stick mapping UNKNOWN; handheld mapping is documented (left rocker move/strafe, right rocker head pitch/yaw) [1] — do not assume app = remote. | **mock** — Drive tab joystick, governor-gated, caps 0.6/0.8, sends nothing to a real dog. Dead-man behaviour must be explicit before any real use. | Real drive: Gate A + T6–T9; first tests ≤0.2 m/s |
| Stand / sit / stand-down / recover-from-fall | PROVEN-DOC as robot actions (stand lock/low down, stand up from fall) via remote combos; app triggers "more athletic modes" [1]; poses incl. sitting [6]. Which are app buttons on Air: partly UNKNOWN. | **planned** — Dashboard/Drive buttons as governor intents only (stand, graded stop, sit); fall recovery **planned** behind human confirm, never automatic. | T6 (stand/graded stop/damp at standstill) |
| E-stop / damping | PROVEN-DOC on handheld: L2 long-press + B = damping emergency stop, "immediately stops all robot motion" [1]. In-app e-stop button: UNKNOWN from public sources. | **mock/stub** — local latch only in v0.2; it stops nothing real and must be labelled so. Server-side latch + graded stop is **planned**. | T9 (every e-stop path proven, latch scope = server, no auto-resume) |
| Gaits / locomotion modes | PROVEN-DOC (remote): default/normal, classic, free walk, running, endurance (low-energy), pose/erect [1]. App-only CLAIMED: moonwalk, side step, parallel-leg running [2]. Current shop CLAIMED: "Rage Mode", advanced AI gaits (upside-down walking, roll-over, obstacle climbing) [6] — model/firmware scope UNKNOWN. | **planned**: normal/endurance only, governor-capped. **refused**: running/rage/upside-down/flips and any gait that defeats caps or avoidance. | Gate A + T7 halt timing per gait; speed never above caps |
| Athletic / expressive actions | PROVEN-DOC list (remote/app): stretch, shake hands, greet/love (cheer), sit, pounce, jump forward, dance 1/2 [1][6]. **AIR does not support Free Avoid, Cross Step, Bound/Jump, Hand Stand/Erect** [1] (CLAIMED, reseller doc — confirm at T0). Cross-step also listed app-only in manual [2]; Air availability conflict = UNKNOWN until T0. | **planned** (low-risk subset only: sit/stretch/greet, supervised, clear floor); **refused**: flips, handstand, bound/jump, pounce at people, dances on patrol. | After T6; each action individually risk-assessed, spotter present |
| Obstacle avoidance toggle | PROVEN-DOC: intelligent avoidance, LiDAR-based, **forward obstacle avoidance only** per manual [2][4]; default ON, remote X = on, Y long-press 3 s = off [1]. App toggle location UNKNOWN. | **refused** to disable — avoidance stays ON (D-001); XYQEN adds its own obstacle gate on top. Dashboard may display avoidance state (**planned**, read-only). | T5b/T10 with avoidance verified ON; unverifiable = blocked |
| Free Avoid mode | CLAIMED: A double-click enables; **not on AIR** [1]. | **refused** (absent on Air; also not needed — governor + obstacle gate is the patrol path). | Never on Air |
| Body height / leg-lift adjustment | PROVEN-DOC via handheld parameter settings (arrow keys body height; L1+arrows leg lift) [2]. In-app equivalent UNKNOWN. | **planned** read-only display first; adjustment only as bounded governor intent if a safe API path is proven. | After T3/T6 |
| Searchlight / headlamp, status light | PROVEN-DOC: searchlight toggle (remote L2+SELECT, default off) [1]; head indicator colours = status (green on, purple accompany, yellow low-battery crouch warning, red faults, blue calibration/avoidance-off variants — sources differ slightly) [2]. In-app lamp toggle UNKNOWN. | **planned** — lamp control only if proven safe/local; status-light meanings go in Dashboard help text (original wording). | After T3; observe actual colours at T0 |
| Voice interaction (on-robot) | PROVEN-DOC: **not supported by AIR**; Pro/EDU voice interaction + built-in recognition [2][4]. Offline voice Chinese-only; English via app "BenBen/Beben Dog" [2]. Voice function CLAIMED to include offline commands, intercom, music play [7] — Pro/X/EDU scope. | **refused** as a Go-app clone on Air (absent). **planned**: original local voice alerts/commands on companion hardware, no cloud LLM by default, anonymous detection only. | After T4/T5; mic/consent rules before any recording |
| BenBen Dog / LLM ("GPT empowerment") | PROVEN-DOC: FUNCTIONS → BenBen Dog, Automatic vs LongPress talk, tricks/distance/angle/music by voice; **requires robot internet via Wi-Fi** [1]. App listing: AI large-language-model feature [3]; shop: "big model GPT empowerment" [6]. Model/provider/data path UNKNOWN. | **refused** — no cloud LLM, no internet requirement. Any future assistant is local/explicit-opt-in with its own decision record. | Never under offline posture |
| Music / speaker / intercom | CLAIMED (Pro/X/EDU voice scope): speaker music play, intercom microphone [7]. Air scope UNKNOWN/absent with voice. | **planned**: companion-speaker alerts only (original sounds/text), volume-capped; **refused**: two-way intercom recording by default. | After hardware decision; consent/quiet-hours rules |
| LiDAR point-cloud view | PROVEN-DOC: app maps/plots real 3D world, real-time point-cloud monitoring [3]; LiDAR 360°×90° L1 (2023 manual) vs 360°×96° L2, min detection 0.05 m (current shop) [4][6] — shipped sensor UNKNOWN. | **stub/planned** — Patrol tab placeholder in v0.2; original voxel/point-cloud rendering planned from measured stream only. | T5 (rate, axes, range trials, ghosting) |
| 3D LiDAR mapping + specified path (autonomous) | PROVEN-DOC as marketing claim: "construct point cloud map within a certain area, and specify a path for Go2 to move autonomously" with L2 + dedicated app [6]. Air-specific availability, area limits, map persistence, relocalisation quality: UNKNOWN. | **planned** — original patrol routes/geofence on companion compute, governor sole egress; **refused**: trusting vendor map/path as patrol safety evidence. | T5 pose continuity/drift + T11 loop; patrol = Gate B |
| Graphical programming | PROVEN-DOC: FUNCTIONS → Programming, drag/drop/connect command blocks, small simulation preview [1][3]. Spec tables CLAIMED all models incl. Air [5]. | **planned** only as original route/behaviour editor with governor validation; **refused**: arbitrary code execution on the robot, imported/shared programs. | After Gate A; every program passes governor caps/geofence checks |
| Built-in tutorial | PROVEN-DOC: built-in tutorial after binding to learn operation [2]. | **planned** — original first-boot/patrol checklist cards in-app (T0–T5 wording is ours). | Any time (text only); must not instruct bypassing gates |
| Battery / status / diagnostics ("all data viewing") | CLAIMED: app HD transmission + remote control + "all data viewing" [5]. Reseller diagnostics: Device → Data shows alarm + motor information; serial visible in app [9]. Exact battery %/voltage/cycle fields in Go app: UNKNOWN. Robot-side: low-battery yellow flash, auto-crouch within 10 min [2]; Air 8,000 mAh, ~1–2 h CLAIMED [5][6]. | **mock** — Dashboard mock battery, labelled MOCK. **planned**: real SOC/mode/alarms read-only from state stream; thresholds uncalibrated until measured. | T3 (battery/mode plausible, continuous); calibrate vs T6/T10 runtime |
| Firmware version / device info | CLAIMED: serial in app [9]; firmware shown/updated via app (EMPLACE → Update, reseller) [10]. Exact fields UNKNOWN. | **planned** read-only display (recorded privately at T0, never in logs/chat). | T0/T3 |
| OTA firmware update | PROVEN-DOC: with user authorisation robot connects to cloud OTA to upgrade programs [3][6]; all models CLAIMED incl. Air [5]. Forced-update behaviour on a sealed unit UNKNOWN — main first-bind risk. | **refused** — XYQEN never triggers OTA; decline updates, auto-update OFF, pin firmware, WAN-block dog at router. | T0 (decline; auto-update off screenshot) + T1 lockdown |
| Settings: robot / connection / remote / account | PROVEN-DOC pieces: Robot Dog Settings, Switch Connection, Remote Control Settings, motion-status (side-follow), Me → Account and Security → logout [1][2]. Full settings tree UNKNOWN (changes by app version; listing v2.1.0 at research date [3]). | **stub** — Settings tab: IP + mode only in v0.2. **planned**: caps display (read-only), geofence, retention, alert prefs. **refused**: account/cloud/OTA/avoidance-off settings. | Local settings any time; anything motion-affecting = Gate A |
| Calibration (IMU / legs) | PROVEN-DOC (reseller doc): EMPLACE → data → robodog → imu/legs, level surface, pads down, restart to save [1]. | **refused** in XYQEN — calibration stays in official app, only if a fault requires it, never as routine patrol prep. | Only on documented fault, Landon present |
| Cloud services beyond OTA/LLM | UNKNOWN: privacy policy (2023) + App Store labels show account/contact/user-content/identifier collection [3][11]; what telemetry/maps/media leave the robot, retention, region: not established from public sources. Do not claim local-only for the Go app. | **refused** — XYQEN v0.2 has no INTERNET permission; future networking is LAN-only unless a recorded decision says otherwise. | Never by default; T1 WAN-block verifies posture |
| Secondary development / SDK | PROVEN-DOC: only EDU (and partial X CLAIMED) opens secondary development; Air/Pro do not [5][8]. Shop directs EDU/SDK buyers to sales [6]. | **planned** within unofficial-route limits already in CLAIMS.md; **refused**: root/flash/jailbreak or disabling safety to get access (D-001). | T2–T5 prove or kill the route; root-required = stop (Tree D) |

## Air vs Pro / X / EDU — differences that matter for parity

| Capability | Air | Pro | X | EDU | Evidence |
|---|---|---|---|---|---|
| 4G (GPS) + eSIM remote image/control | No | Yes | Yes | Yes | [2][4][5] |
| Voice function (offline/intercom/music) | No | Yes | Yes | Yes | [2][4][5][7] |
| ISS 2.0 side-follow + wireless vector positioning | No | Yes | Yes | Yes | [2][4][5] |
| Free Avoid / Cross Step / Bound / Handstand | No (CLAIMED) | Yes | UNKNOWN | UNKNOWN | [1] |
| Secondary development | No | No | Partial (CLAIMED) | Yes | [5][8] |
| Battery / runtime (CLAIMED) | 8,000 mAh, 1–2 h | 8,000 mAh, 1–2 h | 8,000 mAh, 1–2 h | 15,000 mAh, 2–4 h | [5][6] |
| Top speed (CLAIMED, lab) | 2.5 m/s | 3.5 m/s | 3.7 (≈5 max) | 3.7 (≈5 max) | [5] |
| App, Wi-Fi 6/BT, avoidance, OTA, graphical programming, HD transmission | Yes | Yes | Yes | Yes | [4][5] |
| Foot force sensor / depth camera / Orin compute | No | No | No | Yes (by sub-model) | [4][5] |
| Handheld controller included | Optional | Optional | Included (CLAIMED) | Included (CLAIMED) | [5][6] |

XYQEN caps (0.6/0.8, first real tests 0.2) sit far below every
model's claimed top speed on purpose; parity never means matching
vendor speed, follow speed, or athletic modes.

## Parity verdict for v0.2

- **Parity now (shell only):** tab structure covering the same jobs
  (status, drive, camera, patrol/map, settings), mock joystick with
  stricter caps than the vendor app, local e-stop latch *shape*,
  IP/mode settings. All labelled mock/stub; nothing real is driven,
  streamed, or bound.
- **Not parity, by design (refused):** account/cloud, 4G/public-network
  remote, OTA, BenBen/cloud LLM, avoidance-off, calibration,
  flips/rage/running, arbitrary graphical-program code execution.
  These are the vendor app's consumer/cloud surface; Patrol's point
  is offline, governor-gated, local-only.
- **Not parity yet, gated (planned):** real state/battery (T3), real
  video (T4), point-cloud/pose (T5), stand/graded-stop/sit (T6),
  supervised drive (Gate A + T7–T9), obstacle-gated routes (T10–T11),
  patrol (Gate B), original local voice/follow on companion hardware.
- **Biggest unknowns to close at T0–T5:** shipped firmware + forced
  update behaviour; L1 vs L2 LiDAR and voxel rate; actual camera
  res/fps/latency; which actions/gaits the Air app actually exposes;
  exact battery/status fields; whether LiDAR map/path exists on this
  Air/firmware at all; 4G region scope (irrelevant if refused, but
  do not repeat vendor claims as fact).

## Sources

1. Reseller Go2 manual/docs (binding, AP/Wi-Fi, remote, gaits/actions,
   accompany, BenBen, programming, calibration, unbind/logout):
   https://docs.quadruped.de/projects/go2/html/controller.html
2. Go2 User Manual V1.0 (2023, retailer-hosted PDF; binding, ISS,
   voice, 4G not on Air, remote binding, status lights):
   https://static.generation-robots.com/media/Go2-User-Manual.pdf
3. Unitree Go app listing, Apple App Store (LLM, OTA, HD, avoidance,
   dual-stick + point cloud, graphical programming, data labels):
   https://apps.apple.com/us/app/unitree-go-embodied-ai/id1579283821
4. Go2 manual copy (function table Air/Pro/EDU, forward avoidance,
   ISS/voice/4G not on Air):
   https://koningdrone.nl/wp-content/uploads/2026/04/Unitree-Go2-Pro-User-Manual.pdf
5. Spec-table summary of official datasheet (Air/Pro/X/EDU, 4G/voice/
   ISS, battery, speed, development):
   https://robotique-store.com/en/unitree/go2/
6. Unitree shop, Go2 product page (L2 LiDAR, actions, ISS 2.0, 3D
   mapping/path, OTA, Air/Pro with/without controller):
   https://shop.unitree.com/products/unitree-go2?variant=47259197800681
7. Go2 brochure v1.1 (1280×720/120° camera, voice = offline/intercom/
   music footnote, graphical programming):
   https://lookingglassxr.com/wp-content/uploads/2025/01/Go2-Looking-Glass-XR_v2.pdf
8. Unitree support FAQ (EDU-only development, camera res/fps claims):
   https://support.unitree.com/home/en/developer/FAQ
9. Weston Robot Go2 diagnostics guide (Device → Data alarms/motor,
   serial in app, AP/Wi-Fi):
   https://docs.westonrobot.com/guides/unitree/go2_diag_guide/
10. MYBOTSHOP Go2 manual (EMPLACE → Update, binding summary):
    https://docs.mybotshop.de/go2.html
11. Unitree Go privacy policy (2023):
    https://marketing.unitree.com/go2En/docPrivacy.html

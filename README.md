# Go2 Air Patrol OS + XYQEN Go v4.2 (supervised)

**Status: XYQEN Go v4.2 (code 42) final. Real Go2 Air on fw V1.1.15 validated 2026-12-23: WebRTC signaling (data2=3, per-device AES key), video and LiDAR streaming live, Twin Relay phone bridge connected. Autonomous explore / real drive still need a supervised clear-area run — not claimed proven. See [CHANGES-v4.md](CHANGES-v4.md).**

Public copy is secret-clean: Unitree signing string, older-firmware shared key, and Cloudflare account ID are redacted (in-app key fetch / data2=2 path switch back on when restored); no per-device AES key, login, signing keystore, or relay code is included. Binary assets (APK, images, fonts, LiDAR .bin) are not in this snapshot. One-page status: [docs/STATUS.md](docs/STATUS.md); docs index + stale flags: [docs/INDEX.md](docs/INDEX.md); binding decisions: [docs/DECISIONS.md](docs/DECISIONS.md).

## Clone to green (mock/sim, no robot, stdlib only)

Public repo: https://github.com/olandon075-creator/xyqen-patrol-os Mock needs no
`pip install` (`requirements.txt` is optional live/perception deps).

```bash
git clone https://github.com/olandon075-creator/xyqen-patrol-os.git go2-air-patrol && cd go2-air-patrol
python3 tools/count_tests.py
python3 -m unittest discover -p 'test_*.py' && python3 -m unittest discover -s tools -p 'test_*.py' && python3 -m unittest discover -s hardware -p 'test_*.py' && python3 -m unittest discover -s hardware/bench -p 'test_*.py'
python3 -m patrol_os.sim && python3 tools/first_boot.py --mock
```

Test counts: `tools/count_tests.py` is the single authority (WS2,
2026-12-21) — quote its output with a date or point to it, never a
hand formula. At feature-lane integration 2026-12-21 it reported root
965 + tools 80 + hardware 28 + bench 22 = **1095 total**, 0 expected
failures, 0 skips, all 1095 green (re-run the script; counts move).
The 889/900/969 figures quoted earlier that day are superseded. The old "778 total" formula silently excluded the
24 audit tests in `test_cycle2_audit.py`/`test_cycle3_audit_wiring.py`
(pytest-style, never collected by unittest until WS2 wrapped them)
and the 28 hardware sensitivity tests. Sim audit_ok, first-boot
mock 12/12 `motion_sent=False`.

## The honest verdict

Yes, there is a way — but it is **unofficial**, and it is not the EDU SDK.

- Unitree's own support FAQ: only EDU or above can be developed; PRO and AIR "do not open the secondary development interface," and Go2 development is wired-only. Source: https://support.unitree.com/home/en/developer/FAQ
- The workaround: the Unitree Go app itself talks to every Go2 (Air included) over **WebRTC** — a video track plus a data channel carrying JSON sport commands. The community Python driver `unitree_webrtc_connect` (legion1581, MIT) speaks that same protocol: "no jailbreak or firmware modification required," supported models list Go2 **AIR, PRO, X, EDU**, features include data-channel pub/sub + RPC, sport control, video receive, audio send/receive, LiDAR voxel-map decoding (compressed voxel map, not raw point cloud — see V0.md), VUI (LED/volume), and an obstacle-avoidance API (but see Safety below: sport Move is claimed NOT avoidance-filtered on Air, so this is not patrol protection). Sources: https://pypi.org/project/unitree_webrtc_connect/ and https://github.com/legion1581/unitree_webrtc_connect
- The older fork `go2-webrtc-connect` claims the same (AIR/PRO/EDU, video recvonly, built-in LiDAR decoder) but is stale (firmware 1.1.1–1.1.4 era). Prefer `unitree_webrtc_connect`. Source: https://pypi.org/project/go2-webrtc-connect/

So an "AI patrol" on Air = **your computer is the brain** (camera/LiDAR in over WebRTC, perception + state machine on the laptop/Pi), and the robot is a high-level body: stand, balance, Move(x,y,yaw), stop, tricks. You do **not** get joint-level control, ROS 2, or onboard compute. The robot's own locomotion controller does the walking.

## Proven vs claimed vs unknown (Air specifically)

**Proven (primary docs / multiple independent projects):**
- WebRTC data channel sport commands work on Go2 generally: requests on `rt/api/sport/request` (StandUp, BalanceStand, Move, StopMove, StandDown, Hello...), joystick topic `rt/wirelesscontroller`, VUI on `rt/api/vui/request`. Move must be refreshed at 20 Hz; halt time/distance after refresh stops is claimed ~1 s but **unmeasured on Air** — measure at runbook T7, do not rely on it. Source: https://robotics.dinno.be/tutorial-go2.html and the driver README above.
- Video receive + LiDAR voxel-map decoding exist in the driver with examples (`video/camera_stream/`, `data_channel/lidar/lidar_stream.py`); audio examples exist but Air has no voice/music per V0.md spec table — do not assume Air audio.
- One WebRTC client at a time on Go2: close the Unitree app first or you get `RobotBusyError`.
- Firmware matters twice: (1) **1.1.7 "MCF" changed many sport command IDs** — use the driver's `SPORT_CMD` constants / MCF example, never hardcode IDs from old blog posts. (2) **1.1.15+** wraps the LAN handshake in a **per-device AES-128 key** (`data2=3`); without it the connection never starts. Older firmware (1.0.19–1.0.25, 1.1.1–1.1.14) uses a static key handled automatically. Source: driver README "Supported Firmware" + "AES-128 Key" sections.
- The AES key is fetched with **your own Unitree account** (the account the robot is bound to in the official app). in-app — XYQEN Go guided setup "Fetch key from Unitree" (type login on the phone, no laptop; password never stored/logged, key Keystore-saved, masked last-4 only). Never put the account password or key in chat, logs, git, screenshots, or shell history. Key is per-device and stable across re-pairings (claimed).

**Claimed (driver/community, not independently verified by us):**
- That every feature (LiDAR decode rate, obstacle-avoidance API, audio) behaves identically on **Air** vs Pro/EDU. The driver lists Air as supported, and Air/Pro/EDU share the app protocol, but we have not tested an Air. Treat LiDAR-on-Air and obstacle-avoid-on-Air as "expected, verify in first test."
- Camera frame size/resolution for perception (720p15 claimed; 1280×720 was an example window size, not proven stream resolution — measure at runbook T4).

**Unknown / risks:**
- **Any firmware update can break this.** 1.1.7 renumbered commands; 1.1.15 added per-device auth. Unitree can tighten again. Pin your expectations, check driver releases before updating robot firmware, and don't update mid-project without a reason.
- **Warranty/support:** no firmware modification or jailbreak is involved, which lowers brick risk a lot vs rooting/flashing (do NOT flash custom rootfs — that is where brick/secure-boot Loader-mode horror stories live). But this is still an unsupported use: Unitree support can reasonably say "Air has no secondary development" if something goes wrong. Assume warranty help for software-caused issues is not guaranteed.
- **Safety:** high-level Move is still a 15 kg robot walking. Per Deep Cycle 1 research (CLAIMS.md), sport Move is claimed NOT avoidance-filtered and FreeAvoid is gated off on Air — assume **zero built-in avoidance protection** for governor patrol; ObstacleGate is the only obstacle layer, and it is mock-only until T10. Never disable safety/avoidance (DECISIONS.md D-001). Open-loop timed legs drift. Supervise every run, clear route, dead-man stop in hand. Unattended operation is not claimed.
- **Account security:** the AES-key fetch and Remote mode use your Unitree credentials. Only ever enter them into the official app or the driver's CLI on your own machine; store the fetched key only in `secret.env` mode 0600 (never shell env export, git, or chat). Prefer LocalSTA/LocalAP on your own LAN over Remote/TURN; block the dog from the internet (runbook T1).

## Architecture

Legacy prototype sketch below; current Patrol OS (`patrol_os/`, governor
sole motion egress, Real adapter stub) supersedes it — see V0.md/CLAIMS.md.
Nothing below is connected to a real dog.

```
Go2 Air ──WebRTC (video + data channel + LiDAR topics)──> your computer
                                                              │
   perception.py: LiDAR front-sector nearest range,           │
                  optional camera person detection (YOLO)     │
   patrol_air.py: state machine IDLE→STAND→PATROL⇄SCAN        │
                  OBSTACLE_STOP / PERSON_ALERT / ESTOP        │
   safety: speed caps 0.6 m/s / 0.8 rad/s, Move refresh,      │
           dead-man (hold-to-run file/key), graded stop,      │
           heartbeat/connection-loss = stop                   │
                                                              ▼
                                    sport Move/StopMove back over data channel
```

Waypoint legs reuse the starter-kit route format (`~/workspace/proactivity/go2-starter-kit/patrol_route.example.json`): forward/back/strafe/turn/pause/scan/trick, timed open-loop legs, validation caps. In mock/sim, perception can interrupt a leg: obstacle closer than threshold in the front sector → StopMove + scan; person detected (optional) → stop + alert state (log/photo hook, no chasing people). Not proven on a real Air.

## Run it (mock, no robot)

Full suite: see Clone to green above. Legacy demos:

```bash
cd ~/workspace/go2-air-patrol
python3 patrol_air.py route.example.json --fast          # dry-run patrol
python3 patrol_air.py route.example.json --fast --mock-obstacle-at 3   # obstacle stop demo
python3 -m unittest test_patrol_air -v
```

## First test if Landon gets an Air (exact sequence)

Canonical sequence is **docs/RUNBOOK-FIRST-BOOT.md T0–T11** (T4 = camera,
T5 = LiDAR voxel/pose) with `tools/first_boot.py --mock` dry-run first and
`--guided` as attestation logger only. Do not improvise a shorter path:
decline firmware updates, block the dog from the internet, AES key only in
`secret.env` 0600, one WebRTC client at a time, a fail stops the checklist,
backpack only after T6. Legacy `patrol_air.py --live` **refuses outright**
(DECISIONS.md D-003) and `RealWebRTCAdapter` refuses motion until T0–T11
pass on the actual unit/firmware **and** Landon records an enable decision
in DECISIONS.md (D-001.4). There is no live-patrol command to run before that.

## Files

- `patrol_air.py` — legacy state machine, safety caps, dead-man; `--live` refuses (D-003)
- `patrol_os/` — governor (sole motion egress, caps 0.6/0.8), obstacle gate, follower, bodyd, Nav2 bridge (SIM-ONLY), perception/behaviors, planner/weather gate, intruder/night/voice, timeline/scenarios (all SIM/MOCK); Real adapter stub refuses motion. Battery layers (D-007): return trigger 40% > dock-arrival reserve 35% > governor floor 30% (sit ≤15%)
- `perception.py` — legacy LiDAR front-sector range + optional YOLO person hook + mock perception
- `dashboard/` — MOCK-labelled PWA v2 (planner/detection/battery/weather/timeline panels), REAL source locked, screenshot-checked; `android/` — zero-permission companion stub (not phone-tested); `systemd/` — unprivileged mock/idle units
- `docs/RUNBOOK-FIRST-BOOT.md` + `tools/first_boot.py` — canonical T0–T11, mock/logger only
- `docs/STATUS.md` / `docs/INDEX.md` — one-page status / docs index + stale flags
- `docs/CLAIMS.md` / `docs/DECISIONS.md` — claims ledger (counts: `tools/count_tests.py`) / binding safety decisions D-001…
- `docs/decisions/` — 6 decision packages (2026-12-21, prices dated/stale-flagged, nothing bought); `docs/CARD-T0-T5.md` + `docs/CARD-T6-T11-DO-NOT-START.md` — printable checklists; `docs/SECURITY-REVIEW.md`
- `route.example.json` — starter-kit-compatible example route
- `test_*.py`, `tools/test_*.py`, `hardware/bench/test_*.py` — mock/sim tests only
- `requirements.txt` — optional live/perception deps (mock needs none)

## v0 update (Dec 20, 2026)

Patrol OS v0 mock-complete built per Claude plan s9 + Gemini deltas: see [V0.md](V0.md). Corrections: Move 20 Hz (halt unmeasured), voxel map not raw cloud, odometry pose claimed/drift unknown, Air no voice/UWB, graded stop replaces stop+damp. 29 tests passed at v0 (8 legacy + 21 v0; historical — counts superseded repeatedly since; current authority is `tools/count_tests.py`, see docs/CLAIMS.md WS2 section). Still UNTESTED on a real Air.

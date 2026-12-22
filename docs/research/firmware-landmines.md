# Go2 Air firmware landmines — Phase 1 Lane B+C

**Date:** 2026-12-20 · Research only. No update, flash, root, jailbreak, or
safety-disabling is recommended or performed here. Companion:
[ros2-sdk-audit.md](ros2-sdk-audit.md).
**Evidence tags:** **[S]** source code read at audit · **[D]** project docs/
README · **[W]** web secondary source · **[U]** unverified — measure on unit.

Core rule: **record shipped firmware before binding/updating, pin it, and
treat every OTA as a breaking API change until re-tested.** The Air has no
official secondary development (EDU full, X partial) [1][2]; all patrol
control rides the app WebRTC protocol, which Unitree can and does change
per firmware.

## Landmine table

| # | Trigger / version | What breaks / changes | Symptom | Mitigation (no root/flash) | Ev. |
|---|---|---|---|---|---|
| 1 | First bind / app prompts OTA | App/manual flow pushes "update firmware first"; outdated fw may restrict app use | Update popup before you ever see shipped version | Photograph/record fw + serial in app **before** accepting any update; decide pin vs update deliberately, not by popup | [W][3] |
| 2 | fw <1.0.19 | Outside legion1581 supported range (1.0.19–1.0.25, 1.1.1–1.1.14, 1.1.15+) | Handshake/topic behavior unknown | Don't assume; test read-only first or update once to a known band, then pin | [D][4] |
| 3 | 1.0.19–1.0.25 | Old signaling generation (pre-1.1.x encrypted handshake era) | Modern drivers may need legacy path | Prefer legion1581 driver which lists this band; verify con_notify behavior on unit | [D][4][W] |
| 4 | 1.1.1–1.1.3 | Three motion services (sport/ai/advanced); sport default ≤1.1.3 | Mode-dependent command behavior | Record active motion mode; don't port mode assumptions across bands | [W][5] |
| 5 | 1.1.4–1.1.5 | ai_sport default at 1.1.4; transitions toward unified framework | Default gait/mode after boot changes | Re-check stand/walk/stop semantics after any update | [W][5] |
| 6 | **1.1.6 MCF** | One motion framework (`mcf`) replaces three services; AI + classic modes; remote combos change | Old SelectMode/gait calls no-op or error (7004-class) | Use mcf semantics; SwitchGait/BodyHeight/FootRaiseHeight/TrajectoryFollow/GetState dead on mcf — read `rt/lf/sportmodestate` | [W][5][6] |
| 7 | **1.1.7** | Many WebRTC command ids changed ("MCF" ids, 20xx tricks e.g. BackFlip 2043, FreeWalk 2045); joint states throttled ~1 Hz; lidar voxel ~7 Hz (was ~2 Hz in old stack) | Tricks/gait ids wrong; URDF legs lag; closed-loop joint control impossible | Use per-firmware id table; never joint-servo over WebRTC; budget ≥~0.14 s lidar latency + measure | [D][W][5][6][7] |
| 8 | ≥1.1.8 (code comment) | `con_notify` RSA key wrapped, `data2=2` static AES-GCM key | Plain/legacy handshake fails | Driver must implement data2=2 decrypt (go2_ros2_sdk + legion1581 do) | [S] |
| 9 | **≥1.1.15 `data2=3`** | Per-device AES-128-GCM key wraps RSA key; static key dead | `Failed to load RSA public key: RSA key format is not supported` | Fetch key via Unitree account (`unitree-fetch-aes-key --device-type Go2`), store 0600 secret, pass `aes_key`/`ROBOT_AES_KEY`; key stable across re-pairing, per-device | [S][D][4][8] |
| 10 | >1.1.15 future OTA | Unknown: auth, ids, topic rates, topic removal all precedented | Working patrol silently dead after auto/app update | Pin firmware, disable auto-update if app offers it [U], block dog internet/MAC at router after binding, LAN-only; re-run T0–T11 after any update | [U] + precedent rows 6–9 |
| 11 | App connected | Go2 accepts **one** WebRTC peer; second offer rejected (`RobotBusyError`) | Driver connect fails while phone app open | Close app before driver connect; governor owns the sole session; no app+patrol concurrency | [D][4] |
| 12 | AP vs STA mode | AP hotspot robot at 192.168.12.1; STA = home-LAN DHCP IP (find via app Device→Data→inspection, wlan0) | Wrong IP / subnet, discovery fails | Reserve DHCP lease; log actual IP at first test; AP mode isolates from LAN services | [D][W] |
| 13 | Traffic-saving mode | Lidar stream throttled unless `disable_traffic_saving` rtc_inner_req sent | Voxel rate far below ~7 Hz | Send disable after validation (go2_ros2_sdk does); verify rate by counting | [S] |
| 14 | Heartbeat starvation | Robot answers heartbeat ~2 s; ~7 s silence = dead session; blocked asyncio loop (heavy decode/inference in callback) starves it | Session drops mid-patrol; sends into dead channel look OK in naive stacks | Use driver with watchdog (legion1581); keep decode off event loop; governor treats stale pose/voxel as stop | [D][4] |
| 15 | Move expiry | Move holds only briefly; dog stops ~1 s after last Move [W] | 3 Hz Nav2 / 10 Hz loops with jitter = pulsing motion; zero-Twist-no-send stacks coast ~1 s | Governor re-emits Move at 20 Hz; measure true expiry + halt distance on Air (T7); explicit StopMove on zero | [W][7][U] |
| 16 | Obstacle-avoidance API | Separate topic `rt/api/obstacles_avoid/request`; move api_id 1003 there ≠ StopMove 1003 on sport; enable api_id 1004 with `is_remote_commands_from_api` | Wrong-topic id = wrong action; mode confusion | Namespace ids by topic in code; test avoidance on/off read-only→cardboard before patrol | [S] |
| 17 | Low-level expectations | `rt/lowcmd` not forwarded over WebRTC; only low-rate `rt/lf/lowstate`, `rt/lf/sportmodestate` | No joint torque/position control on Air, ever, via this path | Design patrol at sport-command level only; EDU is the only supported low-level path | [W][6] |
| 18 | Pose/odometry | `rt/utlidar/robot_pose` exists but rate/drift/reset semantics undocumented; no covariance/twist in ROS bridge | SLAM/Nav2 jumps, drift through walls | Measure drift/jumps on taped loop; AprilTag/dock resets; geofence shrunk by measured drift | [S][U] |
| 19 | Account binding | First use requires Unitree Go app binding (Bluetooth); bound-to-other-account blocks rebind; AES key fetch needs the bound account | Secondhand/sealed unit bound elsewhere = no key, no app | Bind to Landon's account first; confirm unbind path; fetch+archive AES key before blocking internet | [W][3][4] |
| 20 | Cloud dependence | Key fetch + Remote/TURN + OTA need Unitree cloud; region (global/cn) + device-type namespace matter | LAN-only dog can't fetch key post-hoc; wrong region login fails | Fetch key while online, then go LAN-only; never depend on Remote for patrol | [D][4] |
| 21 | Security CVEs (context) | Public vulns in Go2 fw bands (e.g. BLE provisioning UniPwn CVE-2025-35027; DDS auth issues on EDU bands) — details not reproduced as instructions | LAN/BLE-adjacent attack surface on an internet-blocked dog is smaller, not zero | Keep dog off internet, isolated VLAN/SSID, strong Wi-Fi PSK; weigh CVE fixes vs API-break risk before OTA — deliberate, tested update only | [W][9] |
| 22 | Battery / thermal / gait | Sport modes, speed level, economic gait etc. vary by fw/mode; Air lacks Pro/EDU extras (voice, UWB, side-follow, foot force on some) | Feature calls silently no-op on Air | Capability-probe at startup, log mode/gait/speed level; don't assume Pro behavior | [S][W][U] |

## Version band summary (Go2)

| Band | Auth | Motion | Rates/notes |
|---|---|---|---|
| 1.0.19–1.0.25 | static GCM `data2=2` [4] | pre-1.1 services | legacy signaling |
| 1.1.1–1.1.14 | static GCM `data2=2` | 1.1.6+ mcf; 1.1.7 id changes | joints ~1 Hz, voxel ~7 Hz claimed at 1.1.7 |
| 1.1.15+ | **per-device AES-128 `data2=3`** | mcf | AES key required for LocalAP/LocalSTA; Remote doesn't use it [4] |

## Pinning checklist (first power-on)

1. Record: serial, shipped firmware, app version, motion mode — before OTA.
2. Bind to Landon's Unitree account; fetch AES key if fw ≥1.1.15; store in
   `secret.env` 0600 (never in repo/chat).
3. Decide: stay on shipped fw vs one deliberate update to a known band.
   Either way, then pin: auto-update off if offered [U], router-block dog
   MAC from internet, DHCP reservation, LAN-only.
4. Read-only probe: connect driver (app closed), count voxel/pose/sport/
   lowstate rates, log `data2`, verify topics present on Air.
5. Motion probe (supervised, clear area): StandUp/BalanceStand, short Move
   bursts, StopMove, graded stop; measure Move expiry + halt distance.
6. Only then: governor + waypoint follower with measured latency/drift.
7. Any future OTA = full re-run of 4–6 before patrol resumes.

## Sources

[1] https://www.goatfarm.team/p/unitree-go2-air
[2] https://antonrobots.com/unitree-go2-review/
[3] https://www.robolero.com/en/blog/2026-10-20-unitree-go2-app-primo-avvio.html
[4] https://github.com/legion1581/unitree_webrtc_connect
[5] https://wiki.robolegion.com/go2/remote-commands
[6] https://legion1581.github.io/unitree_webrtc_sdk/go2/
[7] https://robotics.dinno.be/docs-unitree-go2.html
[8] https://raw.githubusercontent.com/abizovnuralem/go2_ros2_sdk/master/README.md
[9] https://nvd.nist.gov/vuln/search?resultType=records&keyword=Unitree

Local [S] citations: go2_ros2_sdk clone at
`b440609591a249e7bdd4bbc88e056a3660575447` (see ros2-sdk-audit.md).

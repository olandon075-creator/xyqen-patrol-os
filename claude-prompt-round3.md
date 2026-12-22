# Prompt for Claude — Round 3: write the 8-hour Muse command

Paste everything below the line into Claude.

---

You are a senior robotics engineer and software architect. I need you to do ONE thing: write me ONE single command/prompt that I can paste to my AI agent, Muse (nicknamed "Twin"), directing it to spend the next 8 hours autonomously researching and building to maximize this project, acting as a robotics engineer + software developer. 

Your output must be:
1. A brief (max ~10 lines) note on your key strategic choices for the 8 hours — what to prioritize and why.
2. Then ONE self-contained, paste-ready command in a single code block that I copy verbatim into Muse. The command must itself contain all context Muse needs (it will not see this conversation), the scope, phased plan with timeboxes totaling ~8 hours, concrete deliverables per phase, safety constraints, verification standards, and reporting cadence. No placeholders like "[insert X]" — decide everything yourself. If a fact is unverified, the command should order Muse to verify it, not assume it.

Here is the full context. Treat anything marked "claimed/unverified" as unproven until tested on the real unit.

## Who / what

- I'm Landon, 21, Columbia, South Carolina. I run XYQEN (xyqen.com fleet of sites/apps). Muse "Twin" is my autonomous agent: it can research the web, write/run code and tests, build dashboards/APKs, deploy to Cloudflare, and work in background subagents for hours. It reports to me in short, plain messages. It must never spend money, place orders, or make purchases without my explicit approval, and never claim untested things work.
- Project: **XYQEN Patrol OS** — turn a Unitree Go2 Air robot dog into an AI autonomous patrol unit for a residential yard in Columbia, SC (heat, sun, grass/concrete mix). Supervised → semi-autonomous patrol assistant is the goal. Unattended guard duty is NOT shown feasible and must never be claimed.

## The dog

- **Unitree Go2 Air, brand new, still sealed in box**, being bought from a seller (Jenny Guo). No purchase confirmed yet in my records, price not recorded. Shipped firmware unknown — that is the #1 risk.
- Air facts: ~15 kg, 70×31×40 cm, payload ~7 kg (10 max), 8,000 mAh battery = 1–2 h runtime, top speed 2.5 m/s, 30° climb, 4D LiDAR L1, front camera (720p15 claimed), obstacle avoidance.
- **Air has NO official secondary development.** Official SDK is EDU (full) / X (partial). Air/Pro are app + graphical programming only. No expansion power port, no voice/music/UWB tag/ISS side-follow/4G on Air. Controller optional (~$250 bundle / ~$300 separate).
- Unofficial path we are using: **WebRTC computer-as-brain** via the `unitree_webrtc_connect` Python library (legion1581), which claims Air/Pro/X/EDU support for sport commands, video, audio, LiDAR voxel data, obstacle avoidance — no jailbreak/root/flashing. One client at a time (phone app must be closed). LAN preferred.
- Firmware traps: fw 1.1.7 renumbered sport commands; **fw ≥1.1.15 wraps the handshake in a per-device AES-128 key** fetched from my own Unitree account (`unitree-fetch-aes-key --device-type Go2`). Plan: bind in app, record firmware/serial privately, **decline updates, disable auto-update, block the dog's internet/MAC at the router, LAN-only**, AP mode IP 192.168.12.1 (confirmed by prior research, still log actual at first test).

## What is already built: Patrol OS v0 (mock-complete, 29/29 tests)

Location: `~/workspace/go2-air-patrol/` on Muse's machine. **Mock/dry-run only — no robot connected, nothing proven on a real Air. Real adapter is a stub that refuses motion** until a first-test checklist T0–T11 passes on the actual unit/firmware.

- `patrol_os/port.py` — RobotPort with Mock (pose-integrating), Replay (JSONL session), RealWebRTC stub (refuses motion) adapters.
- `patrol_os/governor.py` — **safety governor, sole motion egress** via bodyd: heartbeat gating (stale 300 ms stop, 3 s graded sit), dead-man switch, speed caps **0.6 m/s / 0.8 rad/s**, **20 Hz** Move refresh, geofence polygon shrunk by drift, stale-voxel (>500 ms) stop, graded stop (StopMove → BalanceStand 2 s → StandDown → Damp; Damp immediate only on explicit ESTOP at standstill — damping a walking 15 kg dog drops it), battery/fall/link/pose/dashboard failure handling, hash-chained audit log + SQLite WAL.
- `patrol_os/obstacle.py` — voxel corridor gate, latency-parameterized stop distance (LiDAR voxel map only, raw cloud not forwarded; ~7 Hz claimed on fw ≥1.1.7 ⇒ ≥0.14 s sensor latency), slow zone, synthetic wall generator.
- `patrol_os/follower.py` + `sim.py` — dock-frame waypoint follower, simulated odometry drift, AprilTag pose resets; mock 4-waypoint loop completes, final sim drift 0.008 m (sim numbers, not robot numbers).
- `patrol_os/bodyd.py` — body daemon, sole-egress wrapper, crash/restart + ack, `secret.env` 0600 with prod permission refusal.
- `dashboard/` — true-black OLED PWA: mock camera/LiDAR canvas, route editor, event log, latched e-stop. Mock data only.
- `systemd/` — patrol-bodyd + patrol-uid units (not installed). `test_patrol_os_v0.py` — 21 fault-injection tests + 8 legacy = **29/29 passing**.
- Starter kit also exists: `~/workspace/proactivity/go2-starter-kit.zip` (EDU Ethernet examples, patrol JSON waypoints, same caps, 7 mock tests).
- Odometry: LiDAR pose `rt/utlidar/robot_pose` + sport odometry claimed to exist; Air behavior/drift unknown — T5 in the checklist decides.

## Hardware draft: backpack brain (Option A recommended, not yet ordered)

Spec at `~/workspace/go2-air-patrol/hardware/HARDWARE-SPEC.md` + `bom.csv` + HTML visual, screenshot-verified. **No purchases made. I have not yet approved ordering — Muse must not order anything.**

- **Option A: Raspberry Pi 5 8GB + Hailo AI HAT+ 26 TOPS** mounted on the dog's back as the brain. ~1.05 kg of 7 kg payload. Costs: ~$390 lean / ~$675 recommended / ~$845 full vision. Jetson Orin Nano is Option B only if Hailo is outgrown (more TOPS, more power/heat).
- Pi runs on its **own power bank** (two 10,000 mAh 30W banks for hot swaps, 2.5–3.5 h, outlasts the dog). **Never tap the dog's 28.8 V battery.** Caveat: banks give 5V/3A, Pi wants 5V/5A — bench-test exact bank+cable under load for brownouts.
- Mount: free 3D-printed backpack STLs exist (MakerWorld), print **PETG/ASA not PLA** (SC heat), keep LiDAR/camera/vents clear, battery swappable without disassembly. No official Air mount.
- Peripherals: active cooler (mandatory in SC heat), 64–128 GB A2 microSD, reSpeaker mic (Lite ~$25 or XVF3800 4-mic array ~$55–75 for direction-of-arrival/voice — Air has no usable voice, companion does it), USB speaker ~$13, optional USB GPS u-blox NEO-M9N ~$55–71 (coarse geofence/track log only, metres-level, not navigation), optional outdoor AP TP-Link EAP603 ~$80–100 if yard Wi-Fi is weak at far fence, AprilTags DIY ~$10–40 (15–20 cm yard tags, 25–30 cm dock tag, tag36h11).
- Network: AP mode first → STA-L on home LAN, offline lockdown (dog blocked from internet), Patrol OS systemd boot-to-patrol stack, watchdog.
- Bench tests planned before dog arrives: 24 h mock soak, brownout, thermal, YOLO bench on Hailo.

## Accessories / costumes research (done, nothing bought)

- Must-have official: extra battery, fast charger 33.6V/9A (~$150–194), handheld controller if not in box, spare foot pads ~$56–62/pair (concrete eats them).
- Patrol-safe look: Futurology head shield V2 ~$49.99, TPU leg/thigh shells, Vigo Replication custom logo shells (XYQEN branding in the print), free 3D-print skins (PETG/ASA/TPU). Sensors stay clear — only tier for autonomous patrol.
- Fun/content: XL/XXL real-dog costumes $10–30 (spider, Christmas sweater 5XL–7XL, ghost/lion/shark), supervised only, heat + LiDAR-blocking risk. **Official panda skin ~$1,000**: disables obstacle avoidance, indoor/flat only, no jumps/tumbling/stairs — content/events only, patrol off. Animatronic shells (reindeer/dragon/dino) $1,800+ — skip unless rental revenue.
- Skip list: self-charging pile (**incompatible with Air**, EDU Plus only), Orin expansion dock, D435i/MID-360/XT16, servo arm, LiDAR cover (blinds avoidance), 20k power bank, PLA prints.

## Runtime / solar math (done)

- Stock BT2-05: 8,000 mAh / 236.8 Wh, 1–2 h ⇒ ~118–237 W draw; real patrol ~120–180 W moving.
- **BT2-06 long-endurance 15,000 mAh / 432 Wh, ~$700 official / ~$550–750 resellers**, same bay/connector, +82% energy, believable 2–4 h. Resellers conflict — get Air fit confirmed in writing before paying. Best single upgrade.
- **Swap rotation: 2× BT2-06 + 9A fast charger** (refills BT2-06 ~1.5 h) ⇒ near-continuous patrol with ~2-min swaps if a pack patrols 2 h+.
- **Onboard solar is a trickle**: dog's back ~0.15 m² usable ⇒ ~30 W nameplate, 8–20 W real vs ~150 W draw = ~9 extra minutes per 90-min patrol, minus weight/heat/LiDAR penalties. Solar belongs at the **dock**: 200–400 W panels on a shade structure + ~1 kWh power station (~$500–900) ≈ 780 Wh/day in Columbia (~5.2 peak sun hours, ~375 Wh/day December) ≈ 3 stock charges/day through the official charger.
- Free coverage: **duty-cycling in Patrol OS** (patrol 15 min/hour, lie down between rounds — balance-standing burns motor power, lying is near-idle), speed cap 0.6 m/s, flat routes, return-to-dock at 30%, sit-and-alert at 15%. Maybe +20–40% effective coverage.
- Safety: **no external pack wired into the dog** (bypasses BMS, ~3,000 W peak system, fire/brick risk, warranty gone, manual forbids non-official batteries and requires removing battery to charge; no supported charge-while-operating on Air). Official packs/chargers only, charge 0–45 °C in shade, supervised.

## New lead: go2_ros2_sdk

I just found https://github.com/abizovnuralem/go2_ros2_sdk — unofficial ROS2 SDK, 1,092 stars, BSD-2, Air/PRO/EDU over WebRTC Wi-Fi (also CycloneDDS Ethernet for EDU):
- LiDAR point cloud at **7 Hz**, camera, IMU, joint states, foot force (some models), URDF.
- **SLAM (slam_toolbox) + Nav2 autonomous navigation already built**: mapping, saved/serialized maps, Nav2 goal navigation, pointcloud-to-laserscan, twist_mux, Foxglove bridge, COCO object detection, multi-robot, Docker.
- Firmware ≥1.1.15 AES key support built in (`ROBOT_AES_KEY`), same `unitree-fetch-aes-key` tool.
- Catches: joint states lag at 1 Hz on fw 1.1.7+, Nav2 loop rates set conservative (controller 3 Hz, planner 1 Hz), map distortion / wrong initial pose ⇒ dog routes through walls, ROS2 on a Pi 5 is heavy, open3d/python3.12 install friction, Ubuntu 22.04 + ROS2 humble/iron/rolling tested.
- My agent's current take: **use it as the SLAM/Nav2 layer UNDER the Patrol OS governor** (governor stays sole motion egress), not instead of Patrol OS. This needs a real integration design, not vibes: where does ROS2 run (Pi backpack vs a home server), what crosses the governor boundary, what happens when Nav2 and the governor disagree, latency budget end-to-end, resource budget on Pi 5 + Hailo.

## Alternatives already ruled out (don't re-litigate)

Go2 EDU ~$11,190+ is the no-compromise supported path (full SDK2/ROS2, Jetson Orin) — too expensive for now. DEEP Robotics Lite3 Venture ~$6,480 (official SDK, no IP rating, dry only) is the best non-Unitree contender if this fails. Go2 Pro/X = same code wall, halfway money. Mini Pupper 2 = desk toy for this purpose. Industrial (Spot/X30/Vision 60/ANYmal) = $62k–250k, no.

## Safety / honesty rules the command must enforce

1. **No robot connected = no motion claims.** Everything is mock/sim/bench until T0–T11 passes on the real sealed unit. Real adapter refuses motion until then.
2. Governor is sole motion egress. Nothing — not Nav2, not a demo script, not a dashboard button — bypasses caps (0.6 m/s, 0.8 rad/s), dead-man, heartbeat, geofence, stale-sensor stops, graded stop.
3. No spending, ordering, or account creation. Research + code + docs only. Prices/links for my approval.
4. No rooting/flashing/jailbreaking the dog, no tapping its battery, no DIY power feeds, no disabling safety systems to make a demo work. Panda-skin-style avoidance-off modes are content-only, never patrol.
5. Verify before claiming: run tests, screenshot dashboards, cite sources for external facts, label estimates as estimates, label claimed/unverified firmware behavior as such. Correct overclaims plainly.
6. Secrets (AES key, Unitree account, Wi-Fi) never in chat, logs, git, or plaintext files — `secret.env` 0600 pattern only. Never ask me to paste passwords/keys.
7. Privacy: patrol camera/mic data stays local; no cloud upload of yard video/audio; face/person detection is local inference, alerting me is fine, identifying strangers is not a feature.
8. Legal/common-sense: supervised testing, physical e-stop/controller in hand for first motion tests, cardboard-obstacle tests before yard, neighbors/property lines respected by geofence.

## What "maximize" should cover in the 8 hours (you decide phases/order/timeboxes)

- Deep-verify the WebRTC path: audit `unitree_webrtc_connect` and `go2_ros2_sdk` source (not just READMEs) — command set, data channels, voxel/LiDAR format, pose/odometry topics, AES handshake, failure modes, firmware-version landmines, license compatibility with XYQEN use.
- ROS2 integration design + prototype: governor↔Nav2 boundary, SLAM on Pi vs server, sim-first (Gazebo/URDF or recorded-data replay) so it's testable without the dog, latency/resource budgets measured not guessed.
- Patrol OS v1 hardening: perception pipeline (Hailo YOLO person detection → governor alert/stop behaviors), voice (wake word, TTS warnings via companion speaker), duty-cycle scheduler + battery-aware routing, dock/AprilTag relocalization, event recording/clips local-only, dashboard v1 (live map, route editor, alerts, true-black, phone-first), fault-injection test expansion beyond 29.
- Hardware finalization: freeze Option A BOM with exact SKUs/links/prices for my one-tap approval, mount design files ready to print, wiring diagram, thermal/power bench-test scripts ready to run when parts arrive, solar dock design sized for Columbia.
- First-boot readiness: T0–T11 checklist as a runnable guided script/runbook (bind → firmware record → decline update → AES fetch → AP/LAN → close app → examples sportmodestate→camera→lidar→sport → short leg dead-man → Ctrl+C → cardboard obstacle), with pass/fail criteria and abort conditions at each step.
- Research gaps: Go2 Air real-world patrol/heat/rain limits (IP rating reality), foot-pad wear rates, battery cycle life/fast-charge degradation, insurance/liability notes for a patrol robot in SC, rental/event revenue options (panda skin content) vs patrol — only if time remains after engineering.
- Deliverables: code + tests passing, updated spec/docs, BOM, runbook, dashboard screenshots, and a final report separating **proven / claimed / unknown** with next decisions for me.

## Reporting cadence to specify in the command

- Work quietly in background; message me only on major milestones, blockers, or decisions that genuinely need me — not routine progress. One substantive update per phase completion, plus a final wrap-up. Short, plain, no hype. ETA up front. If something fails verification, say so plainly and what changed because of it.

Now write the brief strategy note + the ONE paste-ready Muse command. Make the command demanding and specific: a robotics engineer who maximizes 8 hours would parallelize research/build/test, kill dead ends fast with evidence, and leave everything runnable, tested, and documented. Do not soften the safety rules to make the plan sound more autonomous than it is.

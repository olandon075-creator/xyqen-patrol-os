# Prompt for Claude — XYQEN Patrol OS for Unitree Go2 Air

You are a senior robotics + systems architect. Figure this out end to end and give me a concrete, buildable plan. No fluff, no generic advice. Be blunt about what is proven, claimed, and unknown, and cite sources for every technical claim about the hardware/protocol.

## Goal
Turn a Unitree Go2 Air robot dog into an autonomous AI patrol unit running our own OS layer, called XYQEN Patrol OS. The Air's stock firmware stays untouched (it runs motor/balance control; flashing custom firmware risks bricking and secure-boot lockout). Our OS runs on a companion computer (Raspberry Pi 5 or small laptop) and owns perception, decisions, UI, and safety. The dog is the body; our OS is the brain.

## Known facts (verify, don't just trust)
- Officially, Go2 Air/Pro have NO secondary development; only EDU (full) / X (partial) get the official SDK, wired only. Unitree support FAQ says Air/Pro don't open the interface.
- Unofficial route: the Unitree Go app talks to every Go2 over WebRTC (video + data-channel JSON sport commands on `rt/api/sport/request`). Community driver `unitree_webrtc_connect` (legion1581) speaks the same protocol, claims Go2 AIR/PRO/X/EDU support, sport control, video receive, audio, LiDAR point-cloud decoding, obstacle-avoidance API, "no jailbreak or firmware modification."
- Sport commands are high-level only: StandUp, BalanceStand, Move (vx/vy/vyaw, refresh ~10Hz, halts ~1s after refresh stops), StopMove, Damp, tricks. No joint-level control, no ROS2 on Air, no onboard compute access.
- One WebRTC client at a time (official app must be closed while code drives).
- Firmware traps: 1.1.7 renumbered sport command IDs (never hardcode IDs); 1.1.15+ requires a per-device AES-128 key for the LAN handshake, fetched with the owner's own Unitree account (`unitree-fetch-aes-key --device-type Go2`). Future updates can break the unofficial route again.
- Robot hotspot default IP 192.168.12.1; LAN mode preferred over Remote/TURN.
- We already have a mock-tested prototype: patrol state machine (IDLE→STAND→PATROL⇄SCAN, OBSTACLE_STOP / PERSON_ALERT / ESTOP interrupts), speed caps 0.6 m/s and 0.8 rad/s, dead-man file, Ctrl+C stop+damp, LiDAR front-sector nearest-range obstacle check, optional YOLO person-detection hook, JSON waypoint routes (forward/back/strafe/turn/pause/scan/trick/stand/down, loops, validation limits). 8/8 mock tests pass. No real robot connected yet.

## What Patrol OS must do
1. Boot straight into patrol mode on the companion computer; auto-reconnect to the dog; watchdog restarts crashed services.
2. Dashboard (web, true-black OLED style, phone-friendly): live camera, LiDAR view/map, battery, state, route editor, event log, e-stop button.
3. AI brain: person detection + alert to phone, follow-me mode, voice commands, greeting mode when someone arrives.
4. Autonomy: scheduled patrols (e.g. yard at night), waypoint routes, obstacle stop + reroute, geofence so it never leaves the property, low-battery return/standby behavior, drift handling for open-loop timed movement (no odometry guarantee — solve or bound this).
5. Safety core: dead-man switch, speed caps, obstacle stop, e-stop that always wins, fail-safe damp on connection loss, audit log of every command.
6. Apps/modes on top: patrol, follow-me, carry/delivery, content filming, standby dock.
7. Updates + config: versioned config, OTA update path for our OS (not the dog), backup/restore, health checks.

## Constraints
- Free/open-source stack preferred; no paid APIs required to run. Optional cloud features must degrade gracefully offline.
- LAN-first: must work with no internet. Remote access only through a secure tunnel we control.
- Credentials/AES key treated like passwords: never in code, never in logs, env/secret file with tight permissions.
- No rooting/flashing the dog, no bypassing account security; only the owner's own account and devices.
- Honest labeling: anything not tested on a real Air is marked untested. Mock/dry-run mode must exist for every subsystem so we can develop without the robot.
- Budget-conscious: Pi 5-class hardware, no exotic sensors unless justified. If extra hardware (GPS, depth camera, UWB) materially improves patrol, say so with price and why.

## Deliverable — give me this exact plan
1. **Feasibility verdict** — can Air + WebRTC actually deliver autonomous patrol? Proven / claimed / unknown table with sources. Top 5 risks and mitigations.
2. **Architecture** — diagram in text: services, data flow (video, LiDAR, commands, alerts), process supervision, IPC, where each AI model runs and its latency budget.
3. **Tech stack choices** — language, WebRTC driver usage, perception models (person detection, obstacle, tracking) sized for Pi 5, dashboard framework, storage. Justify each in one line; name the runner-up.
4. **Autonomy design** — localization/drift strategy without guaranteed odometry, route following, obstacle avoidance policy, geofence, recovery behaviors (stuck, lost connection, low battery, person blocking path).
5. **Safety design** — e-stop path, dead-man, caps, fail-safes, what happens on every failure mode.
6. **Build roadmap** — phased milestones (v0 mock → v1 supervised patrol → v2 scheduled autonomous → v3 AI modes), each with: features, files/modules, tests, and the exact on-robot test that proves it. Estimate effort per phase.
7. **First-test checklist** — exact steps when the Air arrives: bind in app, record firmware, don't update, network setup, driver examples in order (read-only state, camera, LiDAR, sport), AES key step if needed, first short leg, obstacle test, e-stop test. Pass/fail criteria for each.
8. **Open questions** — anything you cannot determine from sources that only a real unit or the owner can answer, and how each answer changes the design.
9. **What you would build first this week** with no robot in hand, in priority order.

Rules: cite sources with URLs for hardware/protocol claims. Flag every assumption. If something in my known facts is wrong, say so plainly and correct it. End with a one-paragraph blunt bottom line: build it, buy EDU instead, or walk away — and why.

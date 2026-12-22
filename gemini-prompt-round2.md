# Gemini — Round 2: XYQEN Patrol OS, Go2 Air (brand new, unopened)

You already gave a build plan (Dec 20, 2026). New fact: the Go2 Air is **brand new, still sealed/unopened** — no seller account bound, no prior firmware updates, no wear, battery never cycled. First bind + first update prompt is the danger moment.

Your lane this round: **hardware + protocol verification deep research**. Claude is separately doing autonomy/architecture. Don't redesign the software; nail down every fact about the dog, the protocol, and the physical setup. Cite sources for every claim; label proven / claimed / unknown; correct my facts plainly if wrong.

## Current state (don't redo)
- Patrol OS v0 built, mock-complete, 29/29 tests: RobotPort (mock/replay/real-stub), safety governor sole motion egress (heartbeat, dead-man, caps 0.6/0.8, 20 Hz Move, geofence, stale-voxel stop, audit log), graded stop (StopMove → hold → StandDown → Damp), voxel obstacle gate, waypoint follower w/ simulated drift + tag resets, OLED dashboard, systemd, secret.env 0600.
- Agreed facts: Air = no official SDK/Ethernet/SBUS/28.8V-out (EDU only); unofficial WebRTC via unitree_webrtc_connect (legion1581), rt/api/sport/request, one client at a time; fw ≥1.1.15 per-device AES-128 key via owner's account (--device-type Go2); AP 192.168.12.1; camera 720p15 claimed; LiDAR voxel map ~7 Hz claimed fw ≥1.1.7; Air no voice/UWB/music; Pi 5 on power bank.

## Research these paths hard
1. **Sealed-unit first boot**: what firmware do new Go2 Air units ship with in late 2026 (any owner reports, serial/date clues)? Does first app bind force a firmware update, or can it be declined/deferred? Exact steps to bind, fetch AES key if needed, and keep the dog off the internet (AP-only, MAC block, disable auto-update — where exactly in app settings?). Battery storage charge on a sealed unit + first-charge procedure.
2. **Protocol verification**: current unitree_webrtc_connect version/status, supported firmware range, known breakages; exact sport command set on Air (which tricks error 3203), Move refresh/halt behavior evidence, obstacle-avoidance API modes, lidar pose/odometry topics, lowstate contents (battery %, IMU) on Air specifically. Any Air-specific logs/issues in GitHub (driver, go2_ros2_sdk, unitree_ui).
3. **Air hardware truth table**: camera (res/fps/FOV/night), LiDAR (rate, range, sunlight behavior), front lamp control over WebRTC?, speaker/mic presence vs usability, battery (capacity, real runtime under patrol load, charge time, cycle life), payload, climb/slope, water resistance, operating temperature, weight with Pi+powerbank mounted, expansion/mounting points, handheld controller compatibility + does it override WebRTC?
4. **Physical build**: mounting a Pi 5 + power bank + speaker/mic on the Air (weight, balance, heat, cable routing, 3D-print/strap options people actually use); power sizing for 2 h patrol; GPS module options if geofence needs it (accuracy real numbers, RTK cost); AprilTag sizes/placement for yard checkpoints; outdoor AP placement for yard coverage (range evidence).
5. **Alternative dogs/paths sanity check**: Go2 Pro / X / EDU price deltas late 2026, what each unlocks for patrol; any other robot dog with open SDK near Air money. Only flag if it changes the decision.
6. **Account/warranty risk**: does unofficial WebRTC use risk account restriction or warranty denial — any documented cases? Return policy implications of unsealing (generic guidance, mark unknown where retailer-specific).
7. **Community projects census**: every real Go2 Air WebRTC project you can find (patrol, SLAM, follow-me, teleop) — what they proved, where they got stuck, links.

## Deliverable
- Per path: findings with sources, proven/claimed/unknown table.
- Sealed-unit first-boot checklist (bind → key → offline lockdown → first connect) with pass/fail + abort points.
- Hardware shopping list with approx prices: must-have / nice / skip, each justified.
- Updated top risks after sealed-unit fact.
- Open questions only the real unit can answer, ranked.
- Blunt bottom line paragraph: anything here change build-it-on-Air?

Rules: no software architecture redesign; facts about dog/protocol/physical setup only. Mark every price/benchmark approx + source. Dead ends stated early.

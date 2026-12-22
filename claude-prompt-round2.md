# Claude — Round 2: XYQEN Patrol OS, Go2 Air (brand new, unopened)

You already gave a build plan (Dec 20, 2026). New fact: the Go2 Air is **brand new, still sealed/unopened** — no seller account bound, no prior firmware updates, no wear. That changes first-boot: whatever firmware ships in the box is what we get, and the first app bind/update prompt is the danger moment.

Your lane this round: **autonomy + architecture deep research**. Gemini is separately verifying hardware/protocol facts. Don't duplicate spec sheets; go deep on how the brain should work. Cite sources for every external claim; label proven / claimed / unknown; flag assumptions; correct my facts plainly if wrong.

## Current state (don't redo)
- Patrol OS v0 built, mock-complete, 29/29 tests: RobotPort (mock/replay/real-stub), safety governor sole motion egress (heartbeat gating, dead-man, caps 0.6 m/s / 0.8 rad/s, 20 Hz Move, drift-shrunk geofence, stale-voxel stop, hash-chained audit + SQLite WAL), graded stop (StopMove → BalanceStand hold → StandDown → Damp; Damp immediate only explicit ESTOP at standstill), voxel obstacle gate (latency-parameterized), waypoint follower with simulated drift + AprilTag resets, true-black dashboard, systemd units, secret.env 0600 loader.
- Agreed facts: Air = no official SDK/Ethernet/SBUS/28.8V-out (EDU only); unofficial WebRTC via unitree_webrtc_connect (legion1581), sport commands rt/api/sport/request, one client at a time; fw ≥1.1.15 needs per-device AES-128 key fetched with owner's account (--device-type Go2); AP IP 192.168.12.1; camera 720p15 claimed; LiDAR voxel map (not raw cloud), ~7 Hz claimed fw ≥1.1.7; lidar odometry pose + sport odometry + obstacle-avoidance goto claimed to exist over WebRTC, Air behavior/drift unknown; Air has no voice/UWB/music — companion speaker/mic + vision follow-me; Pi 5 companion on power bank.

## Research these paths hard
1. **First-boot playbook for a sealed unit**: exact sequence from unboxing to first WebRTC connect that avoids an unwanted firmware update. When does the app force/prompt updates? Can we bind + fetch AES key without updating? Can the dog be kept off the internet from minute one (AP mode only, router MAC block) while still binding? What firmware do sealed units ship with in late 2026 — any evidence? Decision tree: ships <1.1.15 vs ≥1.1.15 vs app forces update.
2. **Localization without guarantees**: compare lidar pose, sport odometry, AprilTag checkpoints, visual odometry/SLAM on Pi 5 (which packages actually run at usable FPS), GPS/RTK, UWB DIY. Drift numbers from any real Go2 WebRTC projects (go2_ros2_sdk SLAM results especially). Design the fusion + degraded-mode logic.
3. **Firmware obstacle-avoidance goto**: everything known about OBSTACLES_AVOID_API modes (velocity/relative/absolute), whether Air honors it, failure modes. If it works, how much nav code does it delete? How do we supervise it safely?
4. **Perception stack on Pi 5**: person detection/tracking model choices with real Pi 5 benchmarks (CPU vs Hailo AI HAT+), night performance with front lamp, false-positive control for alerts, follow-me control law (distance/bearing servoing from bbox + LiDAR range).
5. **Alternative architectures**: ROS2-on-companion (go2_ros2_sdk) vs our ZeroMQ services vs single-process asyncio. Honest trade-offs for a solo builder; migration path if we outgrow v0.
6. **Multi-dog / fleet future**: what in v0 breaks with 2+ dogs, what to abstract now cheaply.
7. **Failure-mode deep dive**: link loss behavior evidence, fall recovery, stuck detection from pose/IMU, battery behavior near empty, thermal limits Pi + dog in summer yard.
8. **Security**: threat model for LAN robot + tunnel access; AES key/account risk; what an attacker on the LAN could do; hardening checklist.

## Deliverable
- Per path: findings with sources, proven/claimed/unknown, and a concrete design decision for Patrol OS (adopt / reject / defer + why).
- Updated risk register (top risks after sealed-unit fact).
- Revised v1–v3 roadmap deltas only (what changes from your first plan).
- The exact first-boot checklist, step by step, with pass/fail and abort points.
- Open questions only a real unit can answer, ranked by design impact.
- Blunt bottom line paragraph.

Rules: no generic robotics advice; everything tied to Go2 Air + WebRTC + Pi 5. Prices/benchmarks marked approx with source. If a path is a dead end, say so early and move on.

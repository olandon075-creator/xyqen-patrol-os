# Phase 1 report — source audits (WebRTC driver, ROS2 SDK, firmware)

Date: 2026-12-20 (EST). Written in Phase 5 synthesis from the existing
Phase 1 deliverables; no new audit work. Research only: no robot
contacted, no credentials used, no root/flash, nothing spent.
Governor caps/dead-man/geofence untouched; real adapter still refuses.

## Deliverables audited-from

- `docs/research/webrtc-audit.md` (204 lines) — Lane A:
  `legion1581/unitree_webrtc_connect` at commit
  `e84d48e040b68b83e069675b3ee56f225a13fd11`, package 2.4.1, MIT
  (with a BSD-2-style LiDAR-decoder header and a `libvoxel.wasm` blob
  "derived from the Unitree Go app" whose redistribution rights are
  NOT established — prefer the native decoder for anything shipped).
- `docs/research/ros2-sdk-audit.md` (305 lines) — Lane B+C:
  `abizovnuralem/go2_ros2_sdk` at HEAD
  `b440609591a249e7bdd4bbc88e056a3660575447`.
- `docs/research/firmware-landmines.md` (78 lines) — Lane B+C firmware
  version-band table + pinning checklist.

## Findings

**WebRTC driver (right transport candidate, CLAIMED on Air).**
PROVEN (source): LocalAP (`192.168.12.1` hardcoded), LocalSTA
(IP/serial multicast discovery), Remote (cloud/TURN) modes; LAN
signaling probes `:9991/con_notify` then `:8081/offer` (legacy
pre-1.1.11 claimed); fw ≥1.1.15 needs per-device AES-128 (`data2=3`);
one WebRTC client at a time (`RobotBusyError` — phone app must be
closed); import monkey-patches aiortc/aioice globals (pin versions
exactly); compressed voxel map, not raw cloud; sport command IDs
renumbered at fw 1.1.7 (MCF). CLAIMED: explicit Go2 Air support,
voxel ~7 Hz on fw ≥1.1.7, pose/odometry topics, avoidance API.
UNKNOWN: everything on Landon's sealed unit/firmware. Issue history
shows firmware updates repeatedly breaking the handshake — pin the
commit, wrap behind our adapter, design for reconnect.

**ROS2 SDK (reference only, NOT a safety layer).** Proves the shape
(WebRTC voxel/pose/sport → ROS 2 odom/point_cloud2/scan → SLAM +
Nav2 → cmd_vel → sport Move) but at HEAD: no velocity/covariance in
odometry, no stop-on-zero, no velocity clamping, DWB limits
3.0 m/s / 3.0 rad/s, broken single-robot aggregation, frame lies,
`pass` CycloneDDS callbacks, mixed BSD-2/BSD-3/Apache-2.0 licensing,
privileged/host-network Docker. Verdict adopted in Phase 2: governor
stays in front; Nav2 is an intent source only (DECISIONS D-002).

**Firmware landmines.** Record shipped firmware before binding,
decline/pin updates, treat every OTA as a breaking API change.
Bands: <1.0.19 unsupported by driver; 1.1.6 MCF unifies motion
framework; 1.1.7 renumbers command IDs + throttles joint state ~1 Hz
+ voxel ~7 Hz claimed; ≥1.1.8 wrapped `con_notify`; ≥1.1.15
per-device AES key. Air has no official secondary development (EDU
full, X partial) — all patrol control rides the unofficial app
WebRTC protocol Unitree can change per firmware.

## Course changes from Phase 1

- Transport = pinned `unitree_webrtc_connect` behind `RobotPort`,
  LAN-only, app closed; Remote/cloud mode rejected for patrol.
- `go2_ros2_sdk` demoted to wiring reference; its 3.0 m/s Nav2 path
  never touches the dog (Phase 2 bridge clamps to 0.6/0.8).
- Firmware pinning + internet lockdown became T0/T1 gates in the
  runbook (Phase 4); first bind/update prompt = #1 risk on the
  sealed unit.

## Not proven

Nothing on a real Air. Every robot-behaviour claim (rates, pose
quality, avoidance, Air-specific behaviour) is CLAIMED until T0–T11
measures it on the actual unit/firmware. See `docs/CLAIMS.md`.

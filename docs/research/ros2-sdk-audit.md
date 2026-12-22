# go2_ros2_sdk audit — Phase 1 Lane B+C

**Date:** 2026-12-20 · **Scope:** source audit only. No robot, no build/run of
cloned code, no spending/root/flash/safety-disabling.
**Repo:** https://github.com/abizovnuralem/go2_ros2_sdk cloned to
`/tmp/go2_ros2_sdk`, branch `master`, HEAD
`b440609591a249e7bdd4bbc88e056a3660575447` (read from `.git/HEAD` +
`refs/heads/master`; commit date not verified).
**Companion:** [firmware-landmines.md](firmware-landmines.md)

## Verdict (blunt)

Useful as a **reference bridge and topic/TF/Nav2 wiring sketch**, not as a
drop-in patrol stack and not as a safety layer. It proves the shape
(WebRTC voxel/pose/sport → ROS 2 `odom`/`point_cloud2`/`scan` → slam_toolbox
+ Nav2 → `cmd_vel` → sport `Move`), but at HEAD it has: no velocity/covariance
in odometry, no stop-on-zero, no velocity clamping, DWB limits of 3.0 m/s /
3.0 rad/s, a broken single-robot aggregation chain, frame lies in the
aggregator, CycloneDDS callbacks that are `pass`, inconsistent licensing
(BSD-2 root vs BSD-3 SPDX vs Apache-2.0 package), and a privileged/host-network
Docker setup. XYQEN Patrol OS governor must stay **in front of** any of this;
never let Nav2/`twist_mux` talk straight to the dog.

Air caveat: README claims AIR/PRO/EDU over WebRTC + CycloneDDS, but Unitree
marks secondary development unavailable on Air/Pro (full on EDU, partial on X)
— this is the unofficial app-protocol path, unsupported by Unitree
[1][2]. Nothing here is verified on Landon's Air/firmware.

## 1. Architecture at HEAD

Packages: `go2_robot_sdk` (driver+launch+URDF/config), `go2_interfaces`
(custom msgs), `lidar_processor` (Python), `lidar_processor_cpp` (PCL),
`coco_detector` (torch), `speech_processor` (TTS). "Clean architecture"
layers under `go2_robot_sdk/go2_robot_sdk/{domain,application,infrastructure,presentation}`.

Connection (`infrastructure/webrtc/go2_connection.py`, forked from
tfoldi/go2-webrtc + legion1581/go2_webrtc_connect per its header):
HTTP signaling to `http://<robot_ip>:9991/con_notify` then
`/con_ing_<path_ending>`, RSA-wrapped SDP; `data2=2` decrypted with a
hardcoded static AES-GCM key (value not reproduced here), `data2=3`
(fw ≥1.1.15) with per-device AES-128 key from `aes_key` param /
`ROBOT_AES_KEY` / `GO2_AES_KEY` env (`presentation/go2_driver_node.py:81-105`).
aiortc peer + data channel id 0, recvonly video transceiver, validation
handshake, then `disableTrafficSaving(True)`. On validation the adapter
subscribes to **every** topic in `RTC_TOPIC.values()`
(`infrastructure/webrtc/webrtc_adapter.py:_on_validated`) — ~30 topics,
including ones it never processes. No heartbeat sender/watchdog found in this
repo (contrast legion1581: robot answers heartbeat every 2 s, dead after ~7 s
[3]); no reconnect logic; control loop is `asyncio.sleep(0.1)` = 10 Hz
(`go2_driver_node.py:run_robot_control_loop`), and that loop only drains the
WebRTC-request queue + joystick buttons — `cmd_vel` is event-driven.

Submodule: `go2_robot_sdk/external_lib/aioice` → legion1581/aioice branch
`go2` (`.gitmodules`); `go2_robot_sdk/__init__.py` prepends the patched
aioice to `sys.path`, else logs "submodule is not initialized". Clone without
`--recurse-submodules` = broken/quietly different ICE. Also bundled:
`external_lib/libvoxel.wasm` (9.5 KB, no source/license notice in tree)
run via wasmtime to decode the compressed voxel map
(`infrastructure/sensors/lidar_decoder.py`).

## 2. WebRTC → ROS 2 topics

Only 4 inbound WebRTC topics are actually processed
(`application/services/robot_data_service.py:process_webrtc_message`);
everything else subscribed is dropped:

| WebRTC topic | Processing | ROS 2 out (single robot) | Type |
|---|---|---|---|
| `rt/utlidar/voxel_map_compressed` | WASM decode → positions/uvs, `*resolution+origin`, intensity=min(uv), dedupe | `point_cloud2` (frame `odom`, best-effort depth 1); optional `/utlidar/voxel_map_compressed` if `publish_raw_voxel` (default false) | `sensor_msgs/PointCloud2` xyz+intensity; `go2_interfaces/VoxelMapCompressed` |
| `rt/utlidar/robot_pose` | pose position+quaternion, finite check only | `odom` + TF `odom→base_link` | `nav_msgs/Odometry` |
| `rt/lf/sportmodestate` | mode/gait/position/velocity/range_obstacle/foot_*/imu_state | `go2_states`, `imu` | `go2_interfaces/Go2State`, custom `IMU` (not `sensor_msgs/Imu`) |
| `rt/lf/lowstate` | `motor_state[i].q` remapped FR/FL/RR/RL→FL/FR/RL/RR | `joint_states` (12 joints, position only) | `sensor_msgs/JointState` |
| video track | aiortc frame → bgr8 | `camera/image_raw`, `camera/camera_info` (frame `front_camera`, best-effort) | `sensor_msgs/Image/CameraInfo` |

Multi-robot: same topics prefixed `robot{i}/…`. QoS: depth-10 reliable for
odom/joints/state/imu; best-effort depth-1 for cloud/camera.

Outbound:

| ROS 2 in | Path | WebRTC out |
|---|---|---|
| `cmd_vel_out` Twist | `RobotControlService.handle_cmd_vel` → `gen_mov_command` | `rt/api/sport/request` api_id **1008 Move** `{x,y,z}`, or if `obstacle_avoidance` param: `rt/api/obstacles_avoid/request` api_id 1003 `{x,y,yaw,mode:0}` |
| `webrtc_req` WebRtcReq | queued, drained at 10 Hz | arbitrary api_id/parameter/topic — **unauthenticated raw command surface** for anyone on the ROS graph |
| `joy` Joy | buttons only in driver (stand up/down); axes via teleop_twist_joy | StandUp 1004+BalanceStand 1002 / StandDown 1005 |
| param `obstacle_avoidance` | set-param callback | obstacles_avoid api_id 1004 `{is_remote_commands_from_api}` |

`twist_mux.yaml`: joy `cmd_vel_joy` priority 10, navigation `cmd_vel`
priority 5, both timeout 0.5 s, output (default) `cmd_vel_out`. No lock/
e-stop topic configured. Joystick scale 0.5 m/s, yaw 1.0 rad/s,
`require_enable_button: false` — dead-man is OFF in teleop config.

### Safety defects in the command path (must fix before any motion)

1. **Zero Twist sends nothing.** `handle_cmd_vel` only sends if any component
   ≠ 0. No `StopMove` (1003) on zero, on timeout, on shutdown, or on
   disconnect. Stopping relies entirely on the robot's own Move expiry
   (~1 s claimed [4] — unmeasured on Air). Nav2 goal-reached / twist_mux
   timeout therefore coasts.
2. **No clamping/slew.** Values rounded to 0.01 and forwarded; DWB can ask
   3.0 m/s (see §5). Patrol caps (0.6 m/s, 0.8 rad/s in v0 governor) must be
   enforced downstream of Nav2, not trusted to params.
3. **No freshness/heartbeat gate** on either side; stale `cmd_vel_out`
   publisher or dead WebRTC session looks healthy.
4. `webrtc_req` + Foxglove bridge (launched by default) + host networking =
   anyone on LAN can command the dog. Default launch also starts RViz, SLAM,
   Nav2, joystick, TTS (ElevenLabs key from env) all at once
   (`launch/robot.launch.py`) — huge blast radius for a first test.

## 3. TF tree

- `map → odom`: slam_toolbox (`transform_publish_period: 0.02` = 50 Hz) in
  mapping/robot launch, or AMCL (`tf_broadcast: true`) in navigation launch.
  Running robot.launch.py (SLAM+Nav2, no AMCL/localization) means Nav2
  global frame depends on slam_toolbox alone.
- `odom → base_link`: driver, per `robot_pose` message, z **+0.07 m magic
  offset** applied to both TF and odom pose (`ros2_publisher.py`). No
  `base_footprint` handling despite URDF having a fixed
  `base_link→base_footprint` joint; Nav2 frames are `base_link` throughout.
- `base_link → …` leg/head/camera links: `robot_state_publisher` + URDF
  (`front_camera` fixed joint xyz 0.045/0/0.03, rpy -1.5708/0/-1.5708).
  Joint states at ~1 Hz on fw 1.1.7 (README) → URDF/TF legs lag badly;
  do not use for foot placement/obstacle reasoning.
- **No lidar frame.** PointCloud2 header is `odom` (points already in the
  robot's odom/world frame via voxel origin), camera is `front_camera`,
  custom IMU has no header/frame at all. `pointcloud_to_laserscan`
  target_frame `base_link` therefore transforms odom-frame points using TF
  at message stamp — stamp is host receipt time (`get_clock().now()`), not
  sensor time, so scan/TF skew is unmeasured.
- Aggregator republishes accumulated odom-frame points with
  `header.frame_id="base_link"` (both Python and C++ versions) — a frame lie:
  as the dog moves, old points are reinterpreted around the new base pose.
  In mapping/navigation launch, `/scan` comes from `/pointcloud/filtered`,
  so this directly corrupts SLAM/Nav2 input. In robot.launch.py, `/scan`
  instead comes straight from `point_cloud2` (max_height 0.5) — different
  pipeline, different bugs. Pick one and fix frames before trusting either.

## 4. Odometry / pose on Air — what exists, what doesn't

- Source is solely `rt/utlidar/robot_pose` (lidar pose). Sport-mode
  `position`/`velocity` are published on `go2_states` but **not** fused into
  odometry. No EKF, no IMU fusion.
- `nav_msgs/Odometry`: pose only. **Twist all zero, covariances all zero** —
  Nav2/AMCL/slam_toolbox consumers that weight by covariance or use velocity
  (DWB progress/oscillation, AMCL omni model alphas) get fiction. AMCL is
  configured `OmniMotionModel` with alpha1-5 = 0.2.
- No pose-rate guarantee in code: publish-on-message. README claims lidar
  2→7 Hz after refactor, joints 1 Hz on fw 1.1.7; pose rate not stated.
  DeepWiki's "~50 Hz odom" [5] is not supported by anything in source —
  treat as unverified. Measure on the Air (T5 in v0 checklist): rate, jitter,
  drift over a taped loop, reset behavior on relocalization/lidar switch,
  behavior when stationary (does pose wander?), z/roll/pitch sanity.
- Origin/reset semantics unknown: pose presumably starts near (0,0) at lidar
  start; code has no re-zero, no dock alignment, no discontinuity detection.
  A pose jump = TF jump = Nav2/slam_toolbox fault (README itself warns about
  spinning/wall routes from bad map/initial pose).
- Air-specific: foot-force may be absent/zero on Air (README: some Pro/EDU);
  `go2_states.foot_force` passed through unchecked. UWB topics defined but
  never processed (Air has no UWB tag per v0 research).

## 5. Nav2 / SLAM params & rates (`config/nav2_params.yaml`, mapper yaml)

| Item | Value | Note |
|---|---|---|
| controller_frequency | 3.0 Hz | README: deliberately conservative; expected_planner_frequency mentioned in README but not in yaml |
| DWB FollowPath | max_vel_x **3.0**, max_vel_y 0.0, max_vel_theta **3.0**, max_speed_xy 3.0, acc 2.5/3.2, sim_time 1.2, vx/vy/vtheta samples 20³ | 3 m/s indoors on a 15 kg dog is reckless; vy=0 wastes lateral Move; no reverse (min_vel_x 0) |
| goal tolerance | xy 0.25 / yaw 0.25 (checker), DWB xy 0.3 | loose — fine for patrol waypoints, not docking |
| local costmap | 20×20 m rolling, 0.05 res, update/publish **1.0 Hz**, voxel layer from `/scan`, inflation 0.55 | 1 Hz costmap + 3 Hz controller + ~7 Hz lidar = stale obstacles; footprint 0.36/-0.45 × ±0.20 |
| global costmap | 500×500 m (!) 0.05 res, 1 Hz, static+voxel+inflation 0.25 | 10k×10k cells; heavy on Pi-class compute |
| planner | SmacPlannerHybrid, REEDS_SHEPP, min turning radius 0.30, max_planning_time 3.5 s, allow_unknown false | car-like model for an omni quadruped that can turn in place; `use_sim_time: True` in planner_server + behavior_server while everything else False — clock bug risk |
| behavior_server | cycle 10 Hz, spin/backup/drive_on_heading/assisted_teleop/wait, max_rotational_vel 1.0 | recoveries can spin/back the dog without governor consent |
| AMCL | 2000–8000 particles, max_beams 180, update_min_d 0.25/a 0.2, transform_tolerance 0.5 | heavy; only in navigation.launch.py |
| slam_toolbox | online async, res 0.05, min travel 0.5 m/0.5 rad, map_update 5 s, scan buffer 10, loop closing on, transform_timeout 0.2 | coarse keyframing; long corridors distort (README admits) |
| bt_navigator | bt_loop_duration 10 ms, default_server_timeout 20 | stock |
| waypoint_follower | loop_rate 20, pause 200 (units per Nav2: ms? verify) | stock-ish |

Rates chain (claimed/configured, none measured here): lidar voxel ~7 Hz →
cloud publish on message → aggregator timer 10 Hz (robot) / 20 Hz (mapping)
 / 30 Hz (navigation) republishing accumulated clouds → laserscan
(scan_time 0.033–0.1 by launch) → costmaps 1 Hz → DWB 3 Hz → twist_mux
timeout 0.5 s → Move per Twist. Aggregator publish_rate > input rate just
re-sends stale accumulated points with fresh stamps — freshness checks
downstream will lie. Python aggregator statistical filter is O(n²)
(all-pairs distances) on up to 1M accumulated points; C++ PCL version is the
only sane one, and both keep "last 10 s" of already-accumulated clouds.

Broken chain: driver single-robot publishes `point_cloud2`, but both
lidar_processor nodes subscribe `/robot0/point_cloud2` unconditionally.
robot.launch.py has no remap → aggregation/filtered/downsampled dead there.
mapping/navigation launch remap `robot0/point_cloud2 → point_cloud2` on the
C++ node (subscription name remapped to the driver's topic) — that direction
works, but it's fragile and undocumented. Also `robot.launch.py`/
`robot_cpp.launch.py` check `conn_type != "cyclonedx"` (typo) vs
`"cyclonedds"` elsewhere, and CycloneDDS callbacks are all `pass` — the
Ethernet/DDS path is a stub in the driver despite README claims. For Air
(no EDU DDS), WebRTC is the only real path anyway.

## 6. open3d / Python friction

- `requirements.txt` is unpinned except `aiortc==1.9.0`, `numpy==1.26.4`:
  aiohttp, paho-mqtt, python-dotenv, wasmtime, **open3d, torch, torchvision**,
  pycryptodome, opencv-python, pydub. One pip install drags CUDA torch +
  open3d even for a headless driver.
- open3d is used **only** to voxel-downsample + write `.ply` every 10 s in
  Python `lidar_to_pointcloud_node.py`, but imported at module top — node
  dies without it even with `map_save=false`. C++ node uses PCL ply_io
  instead. Fix: lazy-import or drop Python node; trivial PLY writer suffices.
- README warns open3d lacked Python 3.12 → use 3.11 venv. That warning is
  stale for x86_64 (Open3D 0.19 added 3.12 + NumPy 2 [6]) but the real
  friction is arch/glibc: official ARM64 Linux wheels were missing in 0.19
  [6] — Pi/Jetson installs are the pain, plus `numpy==1.26.4` pin conflicts
  with newer stacks. ROS distro pins Python anyway: Humble=Ubuntu 22.04/
  Python 3.10 (EOL May 2027), Jazzy=24.04/3.12 (EOL May 2029) [7]. CI builds
  humble+jazzy with `skip-tests: true` (`.github/workflows/ros_build.yaml`)
  — build-only, no tests in repo.
- Other friction: `requests`/`yaml`/`cryptography` used but not in
  requirements (transitive luck); camera_info lookup `self.camera_info[camera.height]`
  KeyErrors on any height ≠720/1080 and calibration matrices contain
  suspicious 1.0 off-diagonals — verify before vision use; coco_detector
  downloads torchvision weights on first run (network + cache); speech TTS
  wants ElevenLabs. Strip coco/speech/TTS/Foxglove/RViz for patrol.

## 7. Docker

`docker/Dockerfile`: `ros:humble-ros-base` (unpinned), apt rviz2 +
rmw-cyclonedds, `pip install numpy<2` then unpinned requirements as root,
`COPY . /ros2_ws/src` (includes 7.6 MB `3d_map.ply`, no .dockerignore seen),
rosdep + colcon build, CMD robot.launch.py (everything on).
`docker-compose.yml`: `network_mode: host`, **`privileged: true`**,
`/dev/input` device, X11 socket + `~/.Xauthority:rw`, `restart: unless-stopped`
(auto-restarting a motion stack is a safety smell), env only ROBOT_IP/
CONN_TYPE/DISPLAY — **no ROBOT_AES_KEY passthrough**, so fw ≥1.1.15 fails in
compose as shipped. `docker/entrypoint.sh` exists but Dockerfile never uses
it. Host+privileged may be convenient for DDS/joystick; for WebRTC-only
patrol it is far more privilege than needed. Pin base by digest, drop
privileged/X11, add aes_key via secret/env file 0600, restart=no.

## 8. License compatibility — BSD-2 + legion1581 (+ the mess)

Not legal advice; engineering read for XYQEN reuse.

| Component | Stated license | Evidence |
|---|---|---|
| go2_ros2_sdk root | **BSD-2-Clause**, © 2024 RoboVerse community | `LICENSE`, README badge/footer |
| most source files | SPDX **BSD-3-Clause** | file headers throughout |
| `go2_robot_sdk` package | **Apache-2.0** | `package.xml` + full Apache text in `go2_robot_sdk/LICENSE`; but its `setup.py` says BSD-3 |
| lidar_processor(_cpp), speech_processor | BSD-3-Clause | package.xml/setup.py |
| go2_interfaces, coco_detector | "TODO: License declaration" | package.xml — **no grant stated** |
| legion1581/unitree_webrtc_connect | **MIT** | GitHub license detection [3]; HEAD `e84d48e…` at audit |
| legion1581/aioice (submodule fork) | upstream aioice BSD-3-Clause [8]; fork terms not verified | `.gitmodules` |
| aiortc | BSD-3-Clause [8] | requirements pin 1.9.0 |
| libvoxel.wasm, URDF/meshes/dae, 3d_map.ply | **no notice in tree** | provenance unknown — treat as unlicensed until clarified |

Compatibility: BSD-2, BSD-3, MIT, Apache-2.0 are all permissive and mutually
combinable in a proprietary/closed product; obligations are notice
retention (source), notice reproduction in docs/materials (binary), Apache
additionally: license copy, mark modified files, NOTICE propagation, patent
grant + retaliation, no trademark grant. BSD-2/BSD-3/MIT have no express
patent grant; BSD-3 adds non-endorsement. None impose copyleft/source
disclosure on XYQEN code [9]. So **BSD-2 (go2_ros2_sdk) + MIT (legion1581)
is compatible** for commercial/closed use *provided* notices ship.

Real risks are not compatibility but **title/consistency**: (a) which license
governs a given file when root BSD-2, SPDX BSD-3, and package Apache-2.0
disagree — safest is comply with all three notice sets; (b) TODO-license
packages and un-noticed wasm/meshes — don't redistribute those bits; rewrite
msgs (they're trivial) or get clarification; (c) code forked from
tfoldi/legion1581 with headers replaced by RoboVerse BSD-3 — keep upstream
notices too; (d) Unitree firmware/protocol/trademark: no license here grants
rights in Unitree IP, and Air secondary development is unsupported [1][2] —
interoperability use on own robot is a different question from selling a
product that depends on it; get counsel before commercializing.
Practical: vendor nothing wholesale. Reimplement the thin bridge in Patrol
OS (topics/ids are facts), depend on legion1581 MIT driver as a library with
its LICENSE in THIRD_PARTY_NOTICES, and if any go2_ros2_sdk file is copied,
keep its header + root LICENSE + Apache text in notices.

## 9. Recommendation for Patrol OS

1. Keep v0 governor as sole motion egress; if ROS 2 is adopted, Nav2 output
   goes to governor, governor emits capped 20 Hz Move + graded stop. Fix
   zero-Twist→StopMove, clamp, dead-man, heartbeat/watchdog first.
2. Prefer legion1581 `unitree_webrtc_connect` (MIT, maintained, heartbeat,
   AES-key tooling [3]) as transport over this repo's forked connection code.
3. Borrow only: topic names, voxel decode approach (replace wasm if
   possible), TF/frame layout (fixed), Nav2/slam params as starting points
   with DWB ≤0.6 m/s / ≤0.8 rad/s, costmap ≥5 Hz, planner/behavior
   use_sim_time=false.
4. Measure before trusting: pose rate/drift/jumps, voxel rate/latency,
   Move expiry/halt distance, scan frame correctness, on the actual Air +
   pinned firmware (see firmware-landmines.md).

## Sources

[1] https://www.goatfarm.team/p/unitree-go2-air
[2] https://antonrobots.com/unitree-go2-review/
[3] https://github.com/legion1581/unitree_webrtc_connect
[4] https://robotics.dinno.be/docs-unitree-go2.html
[5] https://deepwiki.com/abizovnuralem/go2_ros2_sdk/10.2-ros2-topics-and-messages
[6] https://www.open3d.org/2025/01/09/open3d-v0-19-is-out-with-new-features-and-more-gpu-support/
[7] https://huntlab.app/en/ros-2-humble-vs-jazzy-vs-iron-which-distro-before-eol/
[8] https://github.com/aiortc/aiortc
[9] https://legalclarity.org/bsd-2-clause-license-permissions-conditions-and-use/

Local source citations are paths in the clone at HEAD above
(`/tmp/go2_ros2_sdk`, ephemeral — re-clone at that SHA to verify).

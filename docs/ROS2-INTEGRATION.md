# ROS2 / Nav2 integration — design (Phase 2)

> **Partly stale (flagged 2026-12-21):** bridge count (11) still
> matches `tools/count_tests.py`, but "governor per-axis cap"
> wording below predates the Cycle 1 magnitude cap and Cycle 4/5
> Nav2 hardening. The boundary rule (D-002) is still binding;
> current state in `STATUS.md`/`CLAIMS.md`.

Status: **SIM-ONLY.** `rclpy` is not installed in this environment
(checked at runtime by `patrol_os.nav2_bridge.ros2_available()`), no
ROS2 node exists yet, no robot is connected, nothing here is proven on
a real Air. What exists is the pure-Python bridge
(`patrol_os/nav2_bridge.py`) + tests (`test_nav2_bridge.py`, 11 tests)
that pin the boundary a future ROS2 node must obey. Binding
constraints: DECISIONS.md D-001 (safety override) + D-002.

## The one rule

**Nav2 is an intent source, never a motion authority.** Nav2's
`/cmd_vel` (`geometry_msgs/msg/Twist`) goes into `Nav2Bridge`, which
translates it into a governor `Intent` and forwards it ONLY through
the BodyD/governor interface (`submit` / `heartbeat` / `tick` /
`state`). The bridge holds no adapter, cannot call `move`, cannot set
the dead-man, cannot ack the governor. The governor re-checks
everything and is the sole Move emitter:

```
Nav2 planner/controller ──/cmd_vel──▶ Nav2Bridge ──Intent──▶ BodyD/Governor ──Move 20Hz──▶ adapter (mock; real = refusing stub)
dashboard / brain / schedule ──Intent──────────────────────▶        ▲
perception (alert/slow/stop) ──scales intent────────────────┘        │
voxels / pose / battery / fall / link ────────────────────────────────┘
```

Forbidden wirings, permanently (D-001): `/cmd_vel` remapped straight
to a dog driver; a ROS2 node holding the WebRTC adapter; Nav2
velocity limits treated as the safety cap (they are a planner hint —
the governor cap is the cap); disabling the dog's built-in avoidance
so Nav2 "works better"; tunnel/remote ROS2 topics carrying motion.

## Governor boundary — what the bridge does and doesn't do

Bridge does (pre-filter, defence in depth — governor repeats it):
- Clamp to caps **0.6 m/s / 0.8 rad/s**, magnitude-aware (diagonal
  `vx=vy=0.6` is clamped to 0.6 total, stricter than the governor's
  per-axis cap). Over-cap requests are counted + alerted, not hidden.
- Reject non-finite cmd_vel (NaN/inf) and submit a stop instead.
- Reject stale cmd_vel (stamp age > 0.5 s) and future-stamped cmd_vel
  (clock jump) and submit a stop.
- Watchdog: no cmd_vel for > 1.0 s after moving = Nav2 stall →
  stop intent through the governor, reported once.
- Forward heartbeat only with a fresh accepted cmd_vel. If Nav2 (or
  the bridge) dies, heartbeat goes stale and the governor stops Move
  at 300 ms and graded-sits at 3 s on its own.

Bridge never does: emit Move; set/clear dead-man; acknowledge
HELD/FAULT/LINK_LOST; raise caps; touch geofence/voxel/obstacle
inputs; auto-resume after a hard block.

Governor still decides, every tick: ESTOP > geofence (drift-shrunk) >
obstacle gate (latency-parameterized stop distance, stale voxels
>500 ms = obstacle) > dead-man/heartbeat > caps > intent; battery
return ≤40% / governor floor 30% / sit ≤15% (D-007); fall/link/pose/dashboard rows; graded stop
(never Damp a moving dog).

## Disagreement: governor wins

When Nav2 asks to move and the governor refuses, that is a
*disagreement* and the governor's answer is final:

- **Hard** (governor HELD / ESTOP / FAULT / LINK_LOST — geofence
  breach, pose lost, fall, link loss, e-stop): bridge latches
  **BLOCKED**, rejects further cmd_vel, and stays blocked until a
  human resets the bridge *and* separately acks the governor. Bridge
  reset alone does not restore motion (tested).
- **Soft** (obstacle stop, voxel-stale stop, battery): governor
  clears the intent; bridge records `last_disagreement`, does not
  latch, and Nav2 must replan and send a *fresh* cmd_vel. Stale
  intent is never replayed by the bridge.
- Nav2 must treat "commanded but not moving" as normal: replan,
  wait, or escalate to the human. It must never escalate *speed* to
  overcome a governor refusal — over-cap requests are clamped and
  logged, so that path visibly does nothing.

## Pi vs server compute budget

Estimates for planning only — no hardware bought (D-001: no spending
without Landon's explicit approval), nothing benchmarked. Nav2
(planner + controller + costmaps) is the heavy part; the governor /
bridge / behaviors are trivial pure Python (<1% of a core at 20 Hz).

| Option | Runs | Pros | Cons / risks |
|---|---|---|---|
| Companion Pi-class SBC on the dog (own USB power bank, **never** tapped from the 28.8 V pack — D-001) | bodyd+governor+bridge+Nav2+perception | No network hop in the control loop; works if home Wi-Fi dies; latency smallest | CPU/thermal headroom for Nav2+YOLO is tight (thermal guard throttles at 80 °C, stops at 90 °C); weight/power on the dog; SD-card disk-full/wear (retention planner + audit isolation exist for this) |
| Home server / desktop on LAN | Nav2 (+YOLO), Pi or laptop runs bodyd+governor+bridge only | Plenty of CPU; easy maps/logs; nothing extra on the dog | LAN hop adds jitter/loss: cmd_vel staleness (0.5 s) + heartbeat (300 ms) turn Wi-Fi hiccups into stops (safe, but patrol stalls); server down = Nav2 stall stop; ROS2 DDS across LAN must stay LAN-only, never tunnel-exposed for motion |
| Split (recommended shape) | Governor+bridge+perception-policy on companion; Nav2 planning on server; controller rate kept modest | Safety loop local and dumb; heavy planning where CPU is; server loss degrades to stop, not runaway | Two machines to keep clock-synced (future-stamp rejection catches gross skew); more moving parts to test |

Budget guardrails whichever option: governor tick 20 Hz must never
share a process with Nav2/YOLO (a planner GC pause must not delay a
stop); perception inference is off the motion path (it can only
slow/stop, and stale frames stop); recording is local with a
retention cap so the disk cannot fill under bodyd.

## Latency budget

All numbers are design budgets / claimed specs, **not measurements**
(measure at T4–T7; see CLAIMS.md UNKNOWN).

| Stage | Budget | Source / note |
|---|---|---|
| Voxel sensor period | ~140 ms | claimed ~7 Hz LiDAR on fw ≥1.1.7 (Gemini), unverified |
| WebRTC transport dog→companion | unknown | measure T4/T5 |
| Obstacle gate + governor tick | ≤50 ms | 20 Hz tick; gate is O(voxels) pure Python |
| Nav2 cmd_vel period | 50–100 ms typical | controller rate; bridge staleness limit 500 ms |
| Bridge translation | <1 ms | clamp + submit, no I/O |
| Heartbeat stale → Move stopped | 300 ms | governor constant, tested |
| Move refresh to dog | 50 ms (20 Hz) | claimed requirement, verify T6/T7 |
| Stop distance at 0.6 m/s | ~0.66 m | gate formula: 0.30 + 0.6·(0.20+0.10) + 0.6²/2 — placeholder latencies until measured |

Consequence: at the 0.6 m/s cap the dog travels ~8 cm per voxel
period and needs the full latency-parameterized stop distance; Nav2
costmap inflation / controller speed near obstacles must respect the
gate, not fight it. If measured latency is worse, the fix is a lower
cruise speed or bigger margin — never a higher cap.

## Failure modes (each has a unit-level simulation)

| Failure | Behaviour | Test |
|---|---|---|
| Nav2 stall / crash | watchdog stop + governor heartbeat stop (300 ms), graded sit (3 s) | `test_nav2_stall_watchdog_stops_via_governor` |
| cmd_vel over cap (incl. diagonal) | clamped to 0.6/0.8, counted, alerted | `test_over_cap_clamped_magnitude_and_yaw` |
| cmd_vel NaN/inf | rejected + stop; governor `_cap` also maps non-finite→0 | `test_nan_inf_rejected_with_stop`, faults `test_13` |
| cmd_vel stale / future stamp (clock jump) | rejected + stop | `test_stale_and_future_stamp_rejected`, faults `test_06` |
| Geofence edge / breach | HELD, bridge BLOCKED, human reset + ack | `test_geofence_edge_blocks_and_latches` |
| Voxel stream stale | soft disagreement, stop, fresh cmd_vel required | `test_stale_voxels_soft_disagreement_then_recovers` |
| E-stop while Nav2 commanding | BLOCKED latch, no further Move | `test_estop_disagreement_latches` |
| Dead-man released | governor stops; bridge cannot fake dead-man | `test_deadman_still_governors_not_bridges` |
| Link loss / bodyd crash / concurrent clients | HELD/ack; caps + audit chain hold under thread hammering | faults `test_01/09/10` |
| ROS2 absent | SIM-ONLY mode labelled; `require_ros2=True` refuses to start | `test_sim_only_when_ros2_unavailable` |

## Future real ROS2 node (sketch only, not built)

A thin `rclpy` node subscribing `/cmd_vel` (Twist + header stamp),
calling `bridge.on_cmd_vel(...)`, publishing governor state/alerts
for Nav2 to replan against, running `bridge.tick()` at 20 Hz in its
own process next to bodyd. It adds transport only — no new motion
authority. Prerequisites: T0–T11 on the real Air, Landon's recorded
enable for the real adapter (D-001), measured voxel/latency numbers
replacing the placeholders above, and a decision on Pi vs server.
Until then: SIM-ONLY, and the dashboard says so on every tile.

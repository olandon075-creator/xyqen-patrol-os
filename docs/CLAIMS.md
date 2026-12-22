# XYQEN Patrol OS — Claims ledger

Every claim about this system lives in exactly one bucket. Move a claim
up only with evidence named next to it. Mock numbers are never robot
numbers. Test counts: `tools/count_tests.py` is the authority (WS2, 2026-12-21; 1095 total at feature-lane integration 2026-12-21 — root 965 + tools 80 + hardware 28 + bench 22, all green at integration; 969/889/900 earlier that day are superseded; re-run the script, counts move). The Deep Cycle 5 "778 total" below is historical and its formula silently excluded 24 uncollected audit tests + 28 hardware tests (see WS2 section at end). Historical close: Deep Cycle 5, 778 total (see end section;
header below is the historical Phase 5/Cycle 1 framing). Phase 5
synthesis, 2026-12-20 (consolidates
Phase 1 audits, Phase 2+3 builds, Phase 4 hardware/runbook, Phase 5
research gaps; full suite then 81/81). Deep Cycle 1 (2026-12-20
20:43–21:11 EST) supersedes counts: **187/187** — 174 root + 8 tools
+ 5 bench, coordinator re-verified. See Cycle 1 section at end;
earlier rows describing diagonal cap / sole-egress / token / audit
were oversold pre-Cycle-1 (reviewer finding) and are corrected there.

- **PROVEN** — demonstrated by code + tests in this repo (mock/sim only
  unless hardware evidence is cited).
- **CLAIMED** — asserted by external research/docs/community sources;
  not verified on Landon's actual Air/firmware.
- **UNKNOWN** — not established either way; must be measured (T0–T11)
  before anything depends on it.

Safety constraints are not claims — they are decisions. See
`DECISIONS.md` D-001 (no root/flash/jailbreak, no disabling
safety/avoidance, governor sole egress caps 0.6/0.8, real adapter
refuses motion, no spending, no battery tapping).

## PROVEN (in mock/sim; Phase 5 close was 81/81, Deep Cycle 1 close 187/187 — see end section; baseline was 29/29)

| Claim | Evidence |
|---|---|
| Governor caps Move at 0.6 m/s / 0.8 rad/s and emits at 20 Hz | `governor.py` `MAX_SPEED, MAX_TURN = 0.6, 0.8`, `MOVE_HZ = 20.0`; `test_caps_and_20hz` |
| Governor is the only Move emitter in the codebase path brain→dog; intents are requests, tunnel/bad-token intents rejected | `governor.py` `submit_intent`/`_tick`; `test_tunnel_and_bad_token_rejected` |
| Heartbeat stale >300 ms stops Move; 3 s brain-dead → graded sit | `HEARTBEAT_STALE_S = 0.300`, `BRAIN_SIT_AFTER_S = 3.0`; `test_brain_crash_heartbeat_then_sit` |
| Dead-man release stops motion (ESTOP path) | `test_deadman_release`, legacy `test_deadman_release_estops` |
| Graded stop never Damps a moving dog; Damp immediate only on explicit ESTOP at standstill | `request_stop`; `test_graded_stop_never_damps_moving`, `test_estop_moving_graded_not_damp`, `test_estop_standstill_damp_immediate` |
| Voxel stream stale >500 ms is treated as an obstacle and stops | `VOXEL_STALE_S = 0.500`; `test_voxel_stale_stop` |
| Obstacle gate stop distance is latency-parameterized: base + v·(sensor+command latency) + v²/(2·brake), with a slow zone | `obstacle.py` `ObstacleGate.stop_distance/evaluate`; `test_obstacle_gate_latency_parameterized` |
| Geofence breach (polygon shrunk by drift + 0.10 m) → StopMove, hold, ack required | `governor.py` `_geofence_ok`; `test_geofence_breach_and_drift_shrink` |
| Fall → FAULT + human reset; link loss → LINK_LOST, reconnect holds until ack; pose lost → hold; bodyd restart → no auto-stand, ack required | `test_fall_human_reset`, `test_link_lost_and_reconnect_hold`, `test_pose_lost_hold`, `test_bodyd_crash_restart_no_autostand_ack` |
| Battery low (≤30% governor floor) blocks patrol; critical (≤15%) sits; planner return trigger 40% + dock-arrival reserve 35% sit above the floor (D-007, feature-lane section below) | `test_battery_low_and_critical`; `test_reviewer_features.py` |
| Supervised mode: dashboard disconnect stops; autonomous mode does not | `test_dashboard_disconnect_supervised_vs_autonomous` |
| Hash-chained audit log verifies; optional SQLite WAL backing works | `AuditLog`; `test_audit_chain_and_sqlite_wal` |
| `secret.env` loader refuses looser-than-0600 perms in prod | `test_secret_env_perms` |
| Mock adapter integrates Move into pose; Replay adapter replays recorded sessions; **RealWebRTCAdapter refuses every motion call** | `port.py`; `test_mock_replay_real_stub` |
| Sim: 4-waypoint loop completes with AprilTag-style resets bounding drift vs no-tags (sim numbers only: final drift 0.008 m, max 0.129 m, 483 ticks/24.1 sim-s per V0.md) | `patrol_os/sim.py`; `test_route_completes_with_tag_resets`, `test_tags_bound_drift_vs_no_tags` |
| Legacy `patrol_air.py` route/obstacle/person-alert/speed-cap behaviour | `test_patrol_air.py` (8 tests) |

| Nav2 cmd_vel reaches the dog only as a governor Intent; bridge holds no adapter, never calls move; over-cap (incl. diagonal) clamped to 0.6/0.8, NaN/inf + stale/future-stamped cmd_vel rejected with stop | `patrol_os/nav2_bridge.py`; `test_nav2_bridge.py` (11 tests) |
| Governor wins Nav2 disagreements: hard states latch bridge BLOCKED (human reset + separate ack), soft stops (voxel-stale/obstacle) need fresh cmd_vel; Nav2 stall watchdog stops via governor; bridge is SIM-ONLY when rclpy absent and refuses `require_ros2` | `test_geofence_edge_blocks_and_latches`, `test_stale_voxels_soft_disagreement_then_recovers`, `test_nav2_stall_watchdog_stops_via_governor`, `test_sim_only_when_ros2_unavailable` |
| Perception: fake-camera + YOLO-shaped harness, honest "unavailable" with no backend; identity/face labels dropped; cloud backend refused; person alert/slow/stop with 2-frame confirmation (single-frame false positive only alerts); stale frame stops; apply-to-intent can only slow/stop | `patrol_os/perception.py`; `test_perception_behaviors.py` |
| Behaviors: duty-cycle windows + patrol/rest, battery return ≤40% / sit ≤15% with hysteresis (trigger above the 30% governor floor, D-007), AprilTag relocalization jump guard (reject, then accept on consistent repeat), local recording retention (age/size/pinned/disk-full stop-recording), thermal warn/throttle/stop, arbitration priority sit>stop>return>rest>slow>patrol | `patrol_os/behaviors.py`; `test_perception_behaviors.py` |
| Fault injection v1: link loss, brownout (battery sag + heartbeat gaps), thermal, SLAM pose jump, false positive, clock jump fwd/back, disk full (audit DB failure cannot block a stop; in-memory chain still verifies), dashboard disconnect, bodyd crash, concurrent Nav2+brain clients (caps + audit chain hold), audit tamper/delete/reorder detected, simultaneous faults, intent spam | `test_faults_v1.py` (14 tests) |
| Non-finite intent values map to 0.0 speed in governor `_cap` (was: NaN → 0.6 full speed, found Phase 3, fixed + regression test) | `governor.py` `_cap`; faults `test_13_nan_inf_intent_direct_to_governor` |
| Dashboard v1: every tile MOCK-labelled, governor/caps/dead-man/perception tiles, REAL source locked, latched e-stop + press-and-hold dead-man (mock) | `dashboard/index.html`, `dashboard/shot-v1-desktop.png`, `shot-v1-mobile.png` (screenshot-verified) |

**Scope limit on all of the above:** proven against `MockAdapter` /
`ReplayAdapter` and synthetic voxels only. Nothing here is proven on a
real Go2 Air.

## CLAIMED (external sources, unverified on this unit)

| Claim | Source per V0.md | Verify at |
|---|---|---|
| Unofficial WebRTC route (`unitree_webrtc_connect`) can reach an Air at all | prior research | T2–T4 |
| Move must be re-emitted at 20 Hz+ to keep the dog moving | Claude plan / SDK wiki | T6/T7 |
| WebRTC forwards a compressed voxel map, not raw `rt/utlidar/cloud` points | Claude plan | T5 |
| LiDAR/voxel rate ~7 Hz on firmware ≥1.1.7 (⇒ sensor latency ≥~0.14 s) | Gemini | T5 (measure) |
| Lidar pose `rt/utlidar/robot_pose` + sport odometry + avoidance goto exist | Claude plan | T5 |
| Air has no voice/music/UWB tag/ISS side-follow/4G; greeting/follow need companion hardware/vision | Claude spec table | T0/T1 (spec check) |
| AP IP is 192.168.12.1 | Gemini | T2 (log actual IP) |
| WebRTC camera frames 1280×720 (supersedes "720p15 weak/example window"); fps UNKNOWN by path (15/30/60 — budget 15) | Unitree brochure + real-dog frames, `docs/research/lane-b-fall-battery-camera-linkloss.md` §3 | T4 |
| AES key needed on firmware ≥1.1.15, `--device-type Go2`; pin firmware, disable auto-update, block dog internet at router | Gemini | T1/T2 |
| Supervised → semi-autonomous patrol assistant is feasible on Air via unofficial route; EDU is the only *supported* programming path | merged research | whole T0–T11 |
| First bind/update prompt on a sealed unit is the main firmware risk; shipped firmware unknown | Landon, 2026-12-20 (unit brand new/sealed) | T0/T1 |

## UNKNOWN (measure before depending on it)

| Unknown | Why it matters | Measured by |
|---|---|---|
| Shipped firmware version on Landon's sealed Air, and whether first bind forces an update | Decides AES key, voxel rate, whether unofficial route works at all | T0/T1 |
| Whether WebRTC sport control works on this Air/firmware without root/flash (D-001 forbids both) | If it needs either, the real-adapter path stops — no workaround | T3/T4 |
| Actual voxel rate, end-to-end sensor+command latency, brake deceleration | `ObstacleGate` defaults (0.30 s / 0.21 s / 0.5 m/s², D-004) are placeholders; stop distance is wrong until measured | T5/T7 |
| Move halt behaviour: how fast/whether the dog stops when Move refresh ceases (earlier "~1 s halt" was unproven) | Heartbeat-stop safety depends on it | T7 |
| Link-loss behaviour of the dog itself (governor cannot command a stop it cannot send); manual silent, single third-party EDU/ROS warning it may keep moving — command decay does not imply link-loss halt | Worst-case failure mode; alert text flags it UNMEASURED | T8 |
| Pose/odometry drift rate on Air; whether tag resets bound it in a real room | Geofence shrink and waypoint accuracy depend on drift estimate | T5 |
| Camera fps (15/30/60 by path — budget 15 until T4), FOV convention (120° vs 100°×56°), glass-to-decision latency; resolution CLAIMED 1280×720 above | Dashboard + vision follow/person detection | T4 |
| Whether built-in avoidance (which stays ON per D-001) cooperates or fights governor Move commands | Could make routes stall; route must yield, avoidance never disabled | T9/T10 |
| Graded-stop and ESTOP behaviour/timing on the real body (mock timing is invented) | Stop sequence safety on a ~15 kg dog | T9 |
| Battery SOC accuracy, lf rate, cycle semantics, auto-crouch SOC vs governor 30%/15% ordering; real runtime under patrol load (channel CLAIMED below) | 30%/15% thresholds uncalibrated | T6/T10 |
| Derived fall-detector thresholds + lf state rate (no native signal CLAIMED below; unknown ⇒ governor fault, fail-closed in mock) | Governor `fallen` must be derived, never assumed | T5/T9 |
| Expansion-dock power availability (assumed absent; battery tapping forbidden) | Companion compute power plan | spec/T1 — plan assumes power bank |
| Unattended operation safety | Not shown by anything; explicitly not claimed | — (out of scope) |
| Nav2 + YOLO performance/thermals on a Pi-class companion vs home server; DDS/LAN jitter effect on cmd_vel staleness | Decides split-compute shape in ROS2-INTEGRATION.md; budgets there are estimates, not benchmarks | bench on chosen hardware (no purchase without approval) |
| Real YOLO person-detection accuracy/false-positive rate on the Air camera feed; real AprilTag detection range/pose accuracy | Perception thresholds (conf 0.5, 1.5/3.0 m, 2-frame confirm) and tag jump guard are uncalibrated | T5 + on-hardware perception tests |
| Real cmd_vel→Move latency end-to-end and clock sync between Nav2 host and bodyd host | Staleness (0.5 s) and heartbeat (300 ms) budgets assume sane clocks | measure when ROS2 node exists |

## Phase 1/4/5 consolidation (2026-12-20)

### PROVEN additions (source/mock only, still nothing on a real Air)

| Claim | Evidence |
|---|---|
| `unitree_webrtc_connect` @ `e84d48e` implements LocalAP/LocalSTA/Remote, `:9991/con_notify` + `:8081/offer` probe, fw ≥1.1.15 AES path, single-client reject, voxel-map decode; MIT except LiDAR-decoder header + `libvoxel.wasm` blob of unestablished redistribution rights | `docs/research/webrtc-audit.md` (source audit) |
| `go2_ros2_sdk` @ `b440609` has no stop-on-zero, no velocity clamping, DWB 3.0 m/s / 3.0 rad/s, broken aggregation — reference only, never a safety layer | `docs/research/ros2-sdk-audit.md` (source audit) |
| First-boot checklist tooling is mock/logger only: `--mock` passes 12/12 T0–T11 steps with `motion_sent=False`; `--live/--real/--motion` refused; secrets scrubbed from logs | `tools/first_boot.py`, `tools/test_first_boot.py` (8 tests) |
| Bench scripts (soak/brownout/thermal/YOLO) run mock-green and `--real` fails honestly without Pi hardware; mock YOLO output is explicitly NOT an fps number | `hardware/bench/` (5 tests), `hardware/bench/README.md` |
| Governor caps unchanged at Phase 5 close: `MAX_SPEED, MAX_TURN = 0.6, 0.8`, `MOVE_HZ = 20.0`; RealWebRTCAdapter refuses all 7 motion calls (re-verified by direct call, Phase 5) | `patrol_os/governor.py:14-15`, `patrol_os/port.py` |

### CLAIMED additions (external, unverified on this unit)

| Claim | Source | Verify at |
|---|---|---|
| Go2 has NO published IP rating; manual: not waterproof/dustproof, no wet ground/rain/snow/gravel, operate 5–35 °C good weather, ≥2 m from crowds/water | Go2 user manual via `docs/research/gaps-phase5.md` [1–3] | Manual in box at T0; never test by soaking |
| Columbia July avg high 92.7 °F / mean max 100.1 °F, ~81 days ≥90 °F normal — midday summer patrol at/over manual ceiling | 1991–2020 normals, gaps-phase5 [4][5] | Seasonal scheduling, thermal guard |
| Foot end is a consumable (spare in box); replace on abrasion/damage/noise; pads are L/R pairs, full set = 2 pairs | Manual + listing, gaps-phase5 [6–8] | Weekly pad photos from T11 |
| BT2-05 236.8 Wh / 1–2 h / ~2 h std charge; BT2-06 432 Wh / 1.5 h fast (33.6 V/9 A); charge damage outside 0–50 °C; storage self-discharge to 65% after 10 days | Battery manual/resellers, gaps-phase5 [9–11] | T6/T10 runtime; written BT2-06 fit gate |
| Operator-included Go2 event rental: $325–395/1 h, $449–645/2 h (Miami/Bay Area) | Rental listings, gaps-phase5 [17–19] | Columbia demand unknown — local check |
| Solar dock: Columbia ~5.2 PSH/day annual; 200 W ≈ 707 Wh/day, 400 W ≈ 1,414 Wh/day at 0.68 chain efficiency | `docs/research/solar-dock.md` (NREL-based, estimates) | Only if dock approved/built |
| Backpack tiers Lean ~$360–450 / Recommended ~$569–682 (fresh 2026-12-21, `docs/decisions/03-backpack-tier.md`); Full not quoted until GPS/AP/XVF3800 re-verified | `hardware/bom-final.csv`, decisions/03 | Recheck every price before any order; nothing bought |

### UNKNOWN additions

| Unknown | Why it matters | Measured by |
|---|---|---|
| Battery cycle life + fast-charge degradation rate (Unitree publishes neither; "200+ cycles" is one secondary claim); cycle count itself CLAIMED-readable from T0 (below) | Pack replacement budgeting at 1–2 charges/day | Log cycles/runtime per pack from T0 |
| Foot-pad lifespan (hours/km) on concrete patrol | Wear = traction/slip safety input + consumable cost | Pad photos vs logged distance |
| Thermal shutdown / motor temp behaviour near 35 °C ambient + backpack heat | Summer patrol window | Supervised hot-day test, thermal guard |
| SC liability frame for robot-dog injury; homeowners/renters coverage for patrol or paid events; ambient-audio recording exposure (§ 17-30-30 one-party consent) | Informational only in gaps-phase5 — NOT legal advice | SC attorney + insurer in writing before recording patrol/paid work |
| Columbia, SC event-rental demand and achievable rate | Rental-vs-patrol economics | Local market check |
| Pi 5 + Hailo brownout/thermal/YOLO on exact bank+cable+mount | Gates backpack build | `hardware/bench/` on real parts (needs purchase approval) |

## Hourly 2026-12-20 20:43 EST additions (mock/sim only)

### PROVEN additions
| Claim | Evidence |
|---|---|
| Legacy `patrol_air.py --live` / `WebRTCRobot` refuses outright (was: ungoverned second motion egress, dead-man optional); NaN cap = 0, diagonal vector-capped 0.6, dead-man checked before stand/trick/down, future-mtime dead-man never passes, route validation rejects NaN/negative/scan-cost/loops-override abuse, estop attempts every step | `patrol_air.py`; `test_legacy_hardening.py` |
| Root `LivePerception` fail-closed: never-fed/stale/future LiDAR = unknown/stale (patrol stops), never "clear"; YOLO weights local-only, no download; NaN voxel does not poison range; nose-touching obstacle seen | `perception.py`; `test_legacy_hardening.py` |
| Follower: NaN/inf pose or waypoint = stop/reject (was max-rate spin / inf-yaw hang), cruise clamped [0,0.6], no recursion on arrived waypoints, tag re-fix on re-entry | `patrol_os/follower.py`; `test_legacy_hardening.py` |
| Perception policy: future/NaN frame = stop, same frame cannot double-confirm, NaN scale = stop, identity labels dropped case-insensitively, malformed detections dropped not crashed | `patrol_os/perception.py`; `test_legacy_hardening.py` |
| Behaviors: tag NaN-confidence + 180° yaw flip rejected, return-to-dock slowed by person/thermal scale, unknown arbitrate action rests, duplicate segment names refuse prune, duty-cycle zero-cycle rejected | `patrol_os/behaviors.py`; `test_legacy_hardening.py` |
| systemd units: unprivileged user, no EnvironmentFile secret bypass, restart limits, no notify/watchdog restart loop; dashboard e-stop labelled MOCK-sends-nothing, latch persists, two-step reset, dead-man releases on blur/hide, route save schema-validated, SW network-first versioned | `systemd/`, `dashboard/` (static review) |
| Core suite 101/101 green at 20:54 EST (88 root incl. 20 new + 8 tools + 5 bench); sim 483 ticks, drift 0.008 m (sim numbers) | hourly report `docs/reports/hourly-20261220-2043EST.md` |

### Ledger corrections
- Expansion-dock power: UNKNOWN → CLAIMED-absent (HARDWARE-SPEC states
  no expansion power/Ethernet/SBUS on Air; power-bank plan stands).
- Fall flag: no documented fallen field in audited state schemas;
  governor `fallen` input is unsupported on real hardware until a
  derived signal (rpy/body_height/mode — foot_force struck for Air:
  no foot-force sensors, EDU only, lane-b §1.2) is calibrated at T9.
- Camera "720p15" weaker than ledger: 1280×720 was an example window
  size, not stream resolution. Voxel "~7 Hz": no Hz in driver repo;
  rate UNKNOWN, traffic-saving-confounded. Measure per
  `docs/research/t0-t5-measurement-protocol.md`.
- T-numbering: runbook canonical T4=camera, T5=LiDAR/pose (ledger
  verify-at column had them swapped).

## Deep Cycle 1 (2026-12-20 20:43–21:11 EST) — adversarial + Monte Carlo

Suite at cycle close, coordinator re-verified: **187/187**
(174 root + 8 tools + 5 bench). Reports: `docs/reports/cycle-1.md`,
lane A/B/C, reviewer, closing; research `docs/research/cycle1-unknowns.md`.

### PROVEN additions (mock/sim only)

| Claim | Evidence |
|---|---|
| Diagonal speed magnitude-capped 0.6 (was 0.85 m/s per-axis bug, found independently by Lanes A+B) | `test_adversarial_governor.py`, `test_monte_carlo.py` |
| 42 adversarial tests: fuzz/property/concurrent/boundary; invariants on every emitted Move; mutation 39/39 hand-mutants killed round 2 (hand-mutant scope, not exhaustive mutation) | Lane A report |
| State-machine BFS saturated: 1,272 abstract states / 44,520 transitions / frontier 0 / 0 invariant violations post-fixes (abstraction-scoped, not concrete-exhaustive) | `test_state_machine_exhaustive.py`, Lane C |
| Stand/trick token+state gated, trick whitelist {hello, stretch}; future timestamps not freshness; pose-stale 0.5 s when geofenced; direction-aware obstacle corridor; anyone-can-stop incl. tunnel source; intent TTL 1.0 s + heartbeat-stale clears intent | Lanes A/C + closing, `test_cycle1_closing.py` |
| Reviewer breaks fixed: ack→stand→Move posture, adapter send-failure latches, gate NaN fail-closed, intent/pose aliasing, strict port bools | `test_reviewer_cycle1.py` |
| Gate placeholders now sensor 0.30 s / command 0.21 s / brake 0.5 m/s² (stop distance at cap 0.966 m); geofence shrink includes body extent 0.30 + stopping travel; STOP_COAST_S=1.0 | Closing lane; values still placeholders, see CLAIMED |
| Monte Carlo 8,000 runs pre-fix + 1,000 post-fix: margin mean 0.159→0.323 m, collision 16.2%→11.6%, route excursion-any 4.9%→0.3%, completion 75.2%→21.7% (availability cost, shrink not weakened) | Lane B + closing; SIM-ONLY, conditional fractions, no CIs |

### CLAIMED additions (external, unverified on this unit)

| Claim | Source | Verify at |
|---|---|---|
| Move commands decay ~1 s after refresh ceases (ramped halt ~0.24–0.36 m past last command at cap); no client Move watchdog in official/community stacks | 4 sources, cycle1-unknowns (Pro/fw-specific, single-author families noted by reviewer) | T7 |
| Sport Move (1008) is NOT avoidance-filtered; avoidance intercepts sticks / own Move 1003; FreeAvoid/SwitchAvoidMode trick-gated OFF on Air — governor patrol gets zero avoidance protection, ObstacleGate is only layer | cycle1-unknowns | T9/T10 |
| Voxel stream 5–7 Hz, walking at low end; L1 scans 11 Hz (bridge-limited); decode ~6.6 ms vectorized | cycle1-unknowns | T5 |
| Avoidance state readable without disabling: SwitchGet, rt/multiplestate.obstaclesAvoidSwitch, range_obstacle[4] | cycle1-unknowns | T5/T9 |

### UNKNOWN additions / sharpened

| Unknown | Why it matters | Measured by |
|---|---|---|
| Fresh-but-empty voxel frames (false clear) — MC worst subset, stale rule cannot see them; ghosting report: obstacles >0.3 m taking 1–3 s to appear, <0.3 m never clearing (single source) | #1 residual risk; appearance/clearing test essential | T5 |
| Air-specific halt distance, link-loss halt, Move(0) vs StopMove, brake decel with backpack | Placeholders/coast still unmeasured | T7/T10 |
| range_obstacle[4] direction mapping/liveness | Possible independent obstacle channel | T5/T9 |
| Audit trailing-truncation undetectable; audit/alert growth under spam/blocked operation; 200k-voxel tick 89 ms | Ops hardening, next cycles | sim/bench |
| Route completion collapse under stacked shrink (21.7% MC) — inset/speed/drift operating envelope | Availability vs safety trade-off for Landon | sim sweep, then T10 |

## Deep Cycle 2 (2026-12-20 21:43–22:33 EST) — ghosting, Nav2 replay, perception, hardware, ops, envelope

Suite at cycle close, coordinator re-verified: **346 total**
(298 root + 8 tools + 7 route-envelope direct + 28 hardware
sensitivity + 5 bench; envelope tests are function-style, 0 under
unittest discovery — run `python3 tools/test_route_envelope.py`).
Reports: `docs/reports/cycle-2.md`, lanes A–F, reviewer, closing.

### PROVEN additions (mock/sim only)

| Claim | Evidence |
|---|---|
| Fresh-but-empty/coherent-partial-dropout voxels no longer clear: density-collapse detection, occupancy memory, 3-frame clear-confirmation, bounded decay (stop→creep→capped, never full-speed expiry, no forever-deadlock), pop-in margin, ghost never auto-expires; ack/restart preserve baseline+memory (reviewer R1/R2 breaks fixed, 21/21 reviewer tests) | `patrol_os/obstacle.py`, `test_cycle2_voxel.py`, `test_reviewer_cycle2.py` |
| Voxel flood bounded: 20k point cap (overflow = collapsed), same-frame cache; malformed/None frames count toward bounded decay, never clear | Lane A + closing R5/R9 |
| Nav2 replay hardening: stamp watermark on every validated nonzero (incl. rate/blocked drops), unstamped zero poisons watermark, zero→prompt StopMove hold, frame/covariance/axes strict, clock-jump hold, burst coalescing, deterministic session replay | `patrol_os/nav2_bridge.py`, `test_cycle2_nav2.py` (35) |
| Perception: 14 fail-opens fixed (unconfirmed close slows now, worst-of range+bbox, flood cap incl. invalid detections, replay frame stop, None/backend failure stop) + 2-frame clear-hold; policy path 121–172 µs/frame measured sandbox-only | `patrol_os/perception.py`, `test_cycle2_perception.py`, `docs/research/cycle2-perception-budgets.md` |
| Audit checkpoint module: external {count,head} checkpoint detects trailing truncation vs latest checkpoint (rollback to an older valid checkpoint needs an external anchor — qualifier, not solved); HMAC manifest/checkpoint verified, symlink-safe 0600 write, growth guard O(1) eviction + coalescing. **Not yet wired into governor** | `patrol_os/audit_checkpoint.py`, `test_cycle2_audit.py` |
| Route envelope (SIM-ONLY, 3,440 runs, 20 reps/cell, Wilson intervals): completion cliff at inset = shrink; recovery inset ≥1.2 m + cruise ≤0.45, or 1.0 m + ≤0.35 + drift ≤0.10; cruise 0.60 from dock 1.0 m from fence HELDs at every inset; excursion 0 in main cells, adversarial drift under-report can excursion (max 0.236 m) | `tools/route_envelope.py`, lane F |
| Hardware sensitivity model (ESTIMATE ranges, repo-calibrated): ~1.03 h BT2-05 to 30% reserve full-duty center, duty 0.5 → 1.79 h; brownout is cable-resistance-bound; 3–4 packs for continuous patrol; July mean max exceeds 35 °C manual ceiling | `hardware/sensitivity.py` (28 tests), `docs/research/cycle2-fmea.md` |
| Ops: runbook mock walk 12/12 motion_sent=false, README/runbook overclaims fixed, guided logger now collects log_fields + wider secret scrub; T5 drive-while-streaming and T9 dashboard/bodyd steps flagged BLOCKED as written | lane E, `test_cycle2_ops.py` |

### UNKNOWN additions / sharpened

| Unknown | Why it matters | Measured by |
|---|---|---|
| Real voxel density/ghosting/pop-in on this Air; gate thresholds (collapse 0.35, coherent 0.65, TTL/hold frames) uncalibrated; fade slower than baseline decay evades density detection; body-frame memory not odometry-compensated; creep contact if frames stay empty forever | Ghosting mitigation is sim-tuned only | T5 appearance/clearing test |
| Pi-class inference fps/thermals (budget ESTIMATEs only); at claimed Pi-CPU 5–8 fps, 2-frame confirmation closes 0.5–0.8 m at 2 m/s closing vs 1.5 m stop zone | Person-stop margin | bench on chosen hardware |
| Audit checkpoint unwired; ≤25 s undetected tail at checkpoint_every=1000 once wired; rollback needs external anchor | Tamper evidence incomplete | governor integration cycle |
| Backpack mass balance/brake effects; SoC thermal delta; bank runtime-to-cutoff (no bench script yet); BT2-06 fit | Hardware plan gates | bench + written fit gate |
| T5 method conflict (app-drive vs one-client voxel stream), T6–T11 before Real adapter exists, dashboard e-stop per-browser latch | First-boot sequence as written cannot fully pass | decide method before T0 |

## Deep Cycle 3 (2026-12-20 23:43 – 2026-12-21 ~00:55 EST) — audit wiring, token trust, stop sweep, soak

Suite at close, coordinator re-verified: **436 total** (372 root +
11 first_boot + 7 route-envelope direct + 13 stop-sweep direct +
28 hardware + 5 bench), 0 expected-failure markers.
Reports: `docs/reports/cycle-3.md`, lanes A–F, reviewer.

### PROVEN additions (mock/sim only)
| Claim | Evidence |
|---|---|
| Audit checkpoint wired into governor AuditLog: periodic external checkpoint (every 100 entries default, fsync rate-limited 1/s, estop/fault force attempt), verify-on-startup, truncation/tamper/symlink latches HELD; ack does not clear checkpoint suspension | lane A + closing, `test_cycle3_audit_wiring.py`, `test_reviewer_cycle3.py` |
| Source allowlist: dashboard/unknown/None sources cannot move, sit, or refresh brain heartbeat (anyone-can-stop preserved); supervised disconnect latches, resume needs reconnect + ack; predictable default token identified and strong-token path enforced at BodyD boundary | lane B + closing, `test_cycle3_dashboard.py` |
| Fault-soup soak 134,408 ticks / 128,414 invariant checks across 8 seeds: caps, sole-egress, stop paths hold; 8 repros fixed | lane F, `test_cycle3_soak.py` |
| Stop sweep (SIM-ONLY, 8,000 runs, conditional): gradual collision 0.000, fresh-empty 0.116, coherent-partial 0.408, pop-in 0.334; slow zone, not placeholder accuracy, protects gradual case | lane D, `tools/stop_distance_sweep.py`, cycle3-stopsweep.json |
| T5 sequential-handoff method (T5a/T5b/T5c) with continuity gate; guided logger rejects blank evidence | lane E + closing, runbook, `test_cycle3_ops.py` |

### UNKNOWN additions / sharpened
| Unknown | Why it matters | Measured by |
|---|---|---|
| Coherent-partial dropout >3 frames confirms false clear (40.8% sim collision conditional) — clear-confirmation is frame-count, not time-based | Worst sim failure mode; gate policy fix is Cycle 4 Lane A, availability tradeoff unmeasured | sim sweep + T5 ghosting trials |
| range_obstacle[4] direction/liveness/sentinel; not independent of voxel L1 path | Cannot be redundancy; stop-only candidate after T5 | T5/T9 |
| Ack/reanchor unauthenticated in-process; audit rollback-of-both needs external anchor | Dashboard/network boundary not yet a security boundary | design + bench |
| Real dropout duration/prevalence, pop-in first-seen distances on Air | Sweep fractions conditional, not field rates | T5/T10 |

## Deep Cycle 4 (2026-12-21 ~00:55–01:45 EST) — gate policy, ack auth, perception margin, Nav2 clock, bank bench, business/legal

Suite at close, coordinator re-verified: **538 total** (485 root +
22 bench + 11 first_boot + 7 envelope direct + 13 sweep direct),
0 expected failures. Reports: `docs/reports/cycle-4.md`, lanes A–F,
reviewer, closing.

### PROVEN additions (mock/sim only)
| Claim | Evidence |
|---|---|
| Time-based clear-confirmation (3.0 s + 3 frames, governor-wired now_s): density-consistent vanish sim collision 0.418→0.058 paired subset; time-aware decay; turn-away releases ~3 s | lane A + closing, `test_cycle4_gate.py`, `test_reviewer_cycle4.py` |
| Ack/reanchor authenticated (operator + distinct token, prod-enforced), failures audited/rate-limited non-renewable lockout, anyone-can-stop preserved | lane B + closing, `test_cycle4_ack.py` |
| Perception stop-margin model: required zone 4.14 m @5fps/closing2 (stale-age corrected); dynamic expand-only zones, no-fail-open grid; opt-in, unwired | lane C + closing, `test_cycle4_perception.py` |
| Nav2 bounded clock-offset learner (±2.25 s, learns only while stopped, replay seen-set); jitter sims 0 truly-stale accepted | lane D + closing, `test_cycle4_nav2.py` |
| Bank runtime bench mock-labelled, --real needs meter CSV; verdict requires cutoff event + load gate | lane E + closing, `hardware/bench/test_bank_runtime.py` |

### CLAIMED / UNKNOWN additions
| Item | Status |
|---|---|
| Columbia robot-dog rental demand/rate | UNKNOWN — no local listing found; $325–395/1h operator-included band is Miami/Bay Area (lane F, informational) |
| SC paid patrol/security licensing applicability to robot-only service; Unitree commercial/warranty terms | UNKNOWN, informational flags only, not legal advice |
| Dropout >3 s still false-clears gate; creep floor ~0.06 conditional collision remains | sim residual, T5 measures real dropout |
| Ack source self-declared in-process; sustained Nav2 delay ≤2.25 s learnable as offset | residuals pinned in tests |
| Real fps/latency/brake/bank runtime on chosen hardware | UNKNOWN until bench/T5/T7 |

## Deep Cycle 5 (2026-12-21, close verified 04:43 EST) — adversarial round 2, combined MC, AES, perception bench, Nav2 replay, thermal

Suite at close, coordinator re-verified: **778 total** (725 root +
22 bench + 11 first_boot + 7 envelope direct + 13 sweep direct),
0 expected failures; hardware sensitivity 28 also green.
Reports: `docs/reports/cycle-5.md`, lanes A–F, reviewer, closing.

### PROVEN additions (mock/sim only)
| Claim | Evidence |
|---|---|
| Gate verdict validated at sole egress: out-of-range/NaN/malformed/raising gate obstacle-stops, never emits past 0.6/0.8 or crashes tick; mutated gate params cannot collapse stop distance or geofence shrink | lane A + closing, `test_cycle5_governor.py` (55), reviewer pins |
| Nav2: every finite stamp remembered on first presentation (future/NaN-velocity/wrong-frame replays drop); zero-cancel floor monotonic, arms on external/future/stale-stamped stops; presentation budget bounds seen-set eviction | lane E + closing, `test_cycle5_nav2.py` (36) |
| Perception watchdog stop-only in BodyD (optional policy, latest-frame, stale frame holds) + confirm-horizon, backend allowlist, held-stop fixes; producer/camera/model still unwired | closing B1–B5, `test_cycle5_perception.py` (26) |
| Combined route+gate MC 5,000 runs: excursion 0, collision 0.101 conditional (centre-disc definition), coherent-partial 0.223 worst; completion cruise/inset-bound | lane B, `tools/cycle5_route_gate_mc.py` |
| Perception pipeline harness: latest-1 mailbox bounds decision age, FIFO under overload = stale/blind; claimed infer fps ≠ pipeline fps (ESTIMATE) | lane D, `hardware/bench/perception_pipeline.py` |
| Dashboard/systemd static floor pinned; thermal duty table arithmetic verified (ESTIMATE model) | lane F, `test_cycle5_ops.py` (27) |

### CLAIMED / UNKNOWN additions
| Item | Status |
|---|---|
| AES key via app bind + bound account, cloud holds copy; rotation/revocation UNKNOWN | CLAIMED, lane C; fetch once 0600, internet-block dog, T1/T2 |
| First-bind forced update | UNKNOWN — push/restriction claimed, non-skippability unproven, T1 |
| Voxel rate | UNKNOWN; counted families ~5–7 Hz, derivative ~10 Hz not counted, T5 |
| Sport Move avoidance filtering | Inference only, assume zero protection, T9/T10 |
| Summer sun patrol thermal/bank cutoff; solar coupling inconsistency | ESTIMATE/UNKNOWN, bench must settle; shade/morning/evening only |
| Real latency/brake/drift/fps/appearance distance | UNKNOWN until T5/T7/bench; MC fractions conditional |

## WS2 test-suite truth (2026-12-21) — counts, mutation, flakes

Suite authority: `tools/count_tests.py` (unittest-collected counts
per suite/file; flags uncollected pytest-style functions,
expectedFailure/skip). 2026-12-21 continue integration: **969 total** =
root 839 + tools 80 + hardware 28 + bench 22, 0 expected failures,
0 skips, all 969 green at integration (root 839/61s, tools 80,
hardware 28, bench 22). Supersedes 889 (11:43 UTC) and 900
(day-one closing) that day: +42 root (lane A mutation +16,
lane C security +26), +27 tools (analyzer adversarial +27) over 900.
The 889 total included parallel-workstream additions the
same day (test_ws6_security 29, tools/test_analyze_first_boot 19,
test_first_boot 15)
and WS2's own +20 mutation tests, minus 2 deleted subset
duplicates (DECISIONS D-006). Before WS2: 786 collected of 830
test functions — 44 pytest-style tests in test_cycle2_audit (11),
test_cycle3_audit_wiring (13), tools/test_route_envelope (7),
tools/test_stop_distance_sweep (13) were never collected by
unittest discover; WS2 wrapped them in TestCases (same pattern as
test_cycle5_mc) so discover runs them. Historical cycle totals
(187/346/436/538/778) used inconsistent hand formulas and all
excluded the 24 audit tests; treat them as historical only.

Mutation (tools/mutate.py, AST mutants, deterministic stride
sample 120/module, targeted subsets, scratch copies only):
governor 120/120 before (pre-parallel-edit source, 783 mutants)
→ 73/120 after (805 mutants after a parallel governor edit;
samples differ, not directly comparable — audit-checkpoint code
in governor.py is the main survivor cluster for the governor
subset). obstacle 56/120 (46.7%) → 68/120 (56.7%);
nav2_bridge 71/120 (59.2%) → 81/120 (67.5%);
perception 62/120 (51.7%) → 76/120 (63.3%). Improvement is from
test_ws2_mutation.py (20 tests pinning constants, exact bounds,
counters, geometry). Remaining survivors are mostly internal
state-machine/clock-learn branches, stats/alert internals, and
formatting/equivalent mutants — listed by re-running mutate.py;
kill rate is subset-relative, not whole-suite.

Flakes: root suite 20/20 green runs (797 tests each, 4-parallel,
~150-163 s/run under load, 2026-12-21). No vacuous tests found
(1 candidate asserts via helper); no exact-duplicate bodies;
2 subset duplicates deleted (D-006). Wall-clock assert smells
remain in test_reviewer_cycle2 (3), test_reviewer_cycle5b (1),
test_cycle2_audit (1) and one real sleep in test_cycle5_governor;
none flaked in 20 runs, but they are the first suspects under
heavier load. SIM/MOCK ONLY; caps 0.6/0.8 unchanged.


## Continue lanes A–F (2026-12-21) — integration

Reports: `docs/reports/continue-lane-{a-governor-mutation,
b-unknowns,c-security,d-analyzer,e-github,f-docs}.md`.
SIM/MOCK ONLY; caps 0.6/0.8, real adapter refuses motion,
no spend/root/flash, nothing bought/commanded.

### PROVEN additions (mock/sim/source only)

| Claim | Evidence |
|---|---|
| Governor mutation kill 74/120 → 114/120 (95.0%) on identical pinned tagged-source mutant set (805 mutants, stride sample 120); 6 survivors triaged equivalent/unreachable; no real safety bug found, governor not loosened | Lane A; `test_ws2_mutation.py` 20→36 |
| Transport gateway logic (no sockets/server): stop/hold unauthenticated anyone-can-stop, no move/stand/trick/route/reanchor route exists for any role, separate reader/producer/operator credentials, session+CSRF, replay sequence, Host/Origin/fetch-site checks, heartbeat/dead-man timeout latches | Lane C; `patrol_os/transport.py`, `test_lane_c_security.py` (26). **No LAN surface exists today** — dashboard still network-silent, phone e-stop not reachable, physical controller/spotter is the real stop |
| Persistent server-side e-stop latch: corrupt/symlinked/unreadable latch boots latched, cleared only by authenticated ack at IDLE, restart never auto-resumes | Lane C; `patrol_os/bodyd.py` (default path None = in-process only; real wiring MUST pass state-dir path) |
| Shared log redactor closes WS6 gaps (Basic/Digest, bare key=, JSON-quoted secrets, PEM, backend repr leaks); `Intent.redacted_dict()` is only sanctioned Intent serialization | Lane C; `patrol_os/redact.py`. Residual: asdict/vars/pickle of Intent/BodyD/Governor still carry secrets — never serialize |
| Dashboard SW exact-path allowlist (v5), clear-saved-route; supply-chain gate fails closed on unpinned requirements/SBOM drift | Lane C; `dashboard/sw.js`, `tools/check_supply_chain.py` (passes: 0 pinned reqs, 5 SBOM components, stdlib-only) |
| First-boot analyzer hardened adversarially: secret scrub (JSON-quoted, JWT/PEM/URL-userinfo/Unicode evasion, dict keys), malformed-log caps/rejection, timestamp/splicing blockers, per-claim evidence gates, propose-only outputs cannot write CLAIMS/STATUS/input | Lane D; `tools/analyze_first_boot.py`, `tools/first_boot_schema.py`, `tools/test_analyze_first_boot_adversarial.py` (+27). Synthetic fixtures only |
| Full suite 969/969 green at integration; count authority recount matches expected 969 | `tools/count_tests.py` + unittest discover all four suites, 2026-12-21 |

### CLAIMED additions (lane B, unverified on this unit)

| Claim | Source | Verify at |
|---|---|---|
| No native fallen flag/mode in SportModeState (mode 8 = recoveryStand command); governor `fallen` must be derived from rpy/body_height/mode, unknown ⇒ fault | Unitree `unitree_ros2` schema + dev-docs mirror, lane-b research §1.1 | T9 |
| Air has no foot-force sensors (EDU only); `foot_force[4]` meaning on Air unknown, never a safety input | Unitree spec table via 2 compilations, §1.2 | T5 (log only) |
| BmsState over `rt/lf/lowstate` carries integer soc, current, cycle count, cell_vol[], NTC temps — cycle logging from T0 needs no manual count | IDL schema + WebRTC lowstate example + real-unit run, §2.1 | T6 |
| Dog auto-crouches within ~10 min of low-battery warning | Go2 manual, §2.2 | T6/T10 |
| WebRTC camera frames 1280×720 (replaces "720p15 weak") | Unitree brochure + real-dog frames, §3 | T4 |

UNKNOWN amendments applied in place above (camera fps/FOV/latency,
battery accuracy/rate/auto-crouch ordering, fall thresholds/lf rate,
link-loss manual-silent warning, cycle-life note). Perception
planning fps pinned to 15 until T4 (SIM: 2-frame confirm closure
0.27 m @15fps vs 0.07 m @60 at 2.0 m/s closing).

## Feature lanes A–D (2026-12-21) — integration + reviewer red-team

Reports: `docs/reports/lane-a-route-battery-weather.md`,
`docs/LANE-B-INTRUDER-NIGHT-VOICE.md`,
`docs/reports/lane-c-timeline-scenarios.md`,
`docs/reports/continue-lane-d-dashboard-android.md`,
`docs/reports/features-reviewer-integration.md`.
SIM/MOCK ONLY; caps 0.6/0.8, real adapter refuses motion,
no spend/root/flash, nothing bought/commanded/phone-tested.

### PROVEN additions (mock/sim/source only)

| Claim | Evidence |
|---|---|
| Route planner/scheduler: ordering, always-costed dock leg, concave-safe geofence legs, battery shorten-or-return, duty+weather+battery priority sit>return>weather>rest>patrol; holds no adapter, emits no Intent, caps imported never redefined | Lane A; `patrol_os/planner.py`, `test_lane_a_planner.py` (31) |
| Columbia weather gate fail-closed: manual 5–35 °C / dry-only limits, heat caution ≥32 °C, stale/future/missing/malformed (incl. unknown WMO code, non-bool wet-ground, float rain code) hold; no network in module | Lane A + reviewer fixes; `test_lane_a_planner.py`, `test_reviewer_features.py` |
| Low-battery reserve margin (D-007): return trigger 40% > dock-arrival reserve 35% > governor floor 30% (sit ≤15%); unsafe configs refused; at/below floor = sit/retrieval; scenario return leg moves in the 40→30 window (133 Moves), governor still blocks at floor | `patrol_os/behaviors.py`, `planner.py`, `scenarios.py`; `test_reviewer_features.py`, `test_timeline_scenarios.py` |
| Intruder pipeline: anonymous tracklets/zones/armed windows, alert/hold ceiling, never pursuit/identity/face ID, blind/stale/flood/replay/malformed-pose = hold, bounded state, privacy-minimal events | Lane B; `patrol_os/intruder.py`, `test_lane_b_intruder_night_voice.py` (50 with night/voice) |
| Night mode only slows/expands/quiets; unknown fails toward night; override expires; policy factory never delays confirmation (confirm_frames capped at day default) | Lane B + reviewer fix; `patrol_os/night.py` |
| Voice: anyone-can-stop/hold without wake/session (hold beats confirm), actuating needs wake + authenticated session + confirmation, speed/pursuit/safety/identity refused, no token held/minted | Lane B + reviewer fix; `patrol_os/voice.py` |
| Timeline/report: bounded, counted evictions, SIM label not caller-controlled, secret-safe (redact + secret-key drop + no repr), cap-violation check; 5 deterministic scenarios drive BodyD→Governor→MockAdapter, tokens never recorded | Lane C; `patrol_os/timeline.py`, `scenarios.py`, `test_timeline_scenarios.py` (26) |
| Dashboard v2 true-black, every card MOCK-badged, weather manual-only/network-silent, REAL locked, D-007 battery labels; screenshot-checked desktop+mobile after integration text change | Lane D; `dashboard/index.html`, `shot-v2-*.png`, `test_lane_d_dashboard_android.py` (9) |
| Android companion stub: native MOCK panels, zero permissions (no INTERNET — cannot open a socket), signed APK v2/v3 verifies; **not phone-tested** | Lane D; `android/`, APK sha256 in integration report |
| Full suite 1095/1095 green at integration; count authority matches | `tools/count_tests.py` + unittest discover all four suites, 2026-12-21 |

### UNKNOWN additions (unchanged direction)

Real detector accuracy/FP day+night, zone projection from real
pose/range, lux thresholds, ASR/wake performance, speaker/light
hardware, alert delivery, weather-placeholder thresholds,
energy coefficients and 40/35 battery thresholds, dock-leg cost
and gauge accuracy — all UNKNOWN until T0–T11 + recorded enable.
Unattended guard duty is not claimed. Optional weather fields
absent (wet-ground/lightning/gust/probability) pass the gate;
operator/sensor must assert them.

| Drone teaming SIM: governor sole egress, 120m hard cap, attestation gates fail-closed, RealDJIAdapter refuses arm/takeoff/flight, anonymous handoff expiry, deconfliction; research Mini4Pro-only consumer MSDK, Part107/no BVLOS | `patrol_os/drone_team.py`, `test_drone_team.py`, `docs/DRONE-TEAM.md`, lane reports 2026-12-21 |

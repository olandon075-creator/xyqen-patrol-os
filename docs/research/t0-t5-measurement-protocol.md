# T0–T5 read-only measurement protocol (paper design, 2026-12-20)

No-motion only: dog stationary, no sport/Move/avoidance-set commands.
Permitted non-motion messages, each logged: subscribe, `vid on`,
`rt/utlidar/switch on`, `disable_traffic_saving`, read-only queries
(motion-switcher get `1001`, avoidance `SWITCH_GET 1002`). Runbook
T-numbering is canonical (T4=camera, T5=LiDAR/pose); CLAIMS.md
verify-at column had T4/T5 swapped — fix there. **Cycle 3 T5 method:**
one WebRTC client at a time, sequential handoff — code sole client
for all measurements here (dog stationary, human moves targets);
supervised app driving happens only *between* code sessions (runbook
T5b) and is excluded from this protocol, so appearance-while-moving
and walking voxel rate stay UNKNOWN after T0–T5; moving pose drift is
measured between sessions only if reconnect continuity (§9) passes.
Code publishing `rt/wirelesscontroller` joystick packets is forbidden
(ungoverned egress, unknown scale), not a measurement method.

Common log envelope (JSONL, every sample): `rx_mono_ns` (host
monotonic; never wall clock for intervals), `topic`, `session_id`,
`fw`, `driver_commit`, `mode_ap_or_sta`, `robot_ip`, `data2`,
payload bytes, verbatim error (secrets scrubbed; AES key/serial
never logged). Report rates/latencies as p50/p95/p99/max + gap
count, not mean Hz — governor staleness lives in the tail.

## 1. Firmware / forced update (T0–T1)
n=1 bind; screenshot every prompt before tapping; record app version.
Fields: `fw_before, fw_after, update_prompt_type
(none/declinable/forced), update_declined, auto_update_off,
aes_required, aes_stored_0600, wan_blocked_verified,
app_battery_pct_start/end`.
Pass: decline path exists, fw unchanged, auto-update off, WAN block
verified at router. Forced update with no decline = abort, re-plan.
Effect: selects AES path (≥1.1.15) and command table (MCF ≥1.1.7).

## 2. WebRTC transport, no root (T2–T3)
3 cold connect cycles × 300 s hold, app fully closed, ≤5 retries.
Fields: `t_con_notify, t_offer, t_ice_connected, t_dtls,
t_validation_ok, connect_seconds, busy_error, disconnects,
heartbeat_gap_ms[], errors[]`.
Pass: 3/3 validation ≤15 s, 0 disconnects, heartbeat gap p99 <1 s.
Proves read transport only; sport control unproven until T6.
Do not retune `HEARTBEAT_STALE_S=0.300` (brain→governor, local).

## 3. State / battery / fall-signal availability (T3)
Subscribe `rt/sportmodestate`, `rt/lf/sportmodestate`,
`rt/lf/lowstate`, `rt/multiplestate`; 600 s stationary. App battery
read before closing app and after reopening (only cross-check).
Fields/sample: `mode, gait_type, position, velocity, yaw_speed,
body_height, range_obstacle, imu_state{rpy,gyroscope,accelerometer,
temperature}, foot_force, bms_state{soc,current,cycle}, power_v,
motor_state[].temperature/lost`.
Pass: per-topic Hz + gap p50/p95/p99/max; gaps >500 ms = 0; SOC vs
app ±2 pts; no SOC jump >2 pts stationary; |velocity| p99 <0.05 m/s;
`bms_state.cycle` recorded (cycle-count baseline).
Fall: dump full key set per topic. No documented fallen field exists
in audited schemas — governor `fallen` must be derived (rpy +
body_height + foot_force), calibrated at T9; until then
FAULT-on-fall is unsupported on real hardware.
Effect: 30%/15% thresholds unchanged until discharge curve (T6/T10).
Coarse/jumpy SOC → median-of-5 s + 3-sample debounce, never lower
thresholds. Large state p99 gap → state-staleness guard
`clamp(3×p99_gap, 0.5, 2.0)` s.

## 4. Camera (T4)
300 s stream; count frames (track received ≠ frames flowing).
Latency: host-toggled LED/ms-clock in frame, 30 trials/120 s.
Fields/frame: `rx_mono_ns, pts, width, height, codec, keyframe,
bytes`; per-trial `latency_ms`.
Pass: stable stream, fps as measured (720p15 is CLAIMED; audit shows
1280×720 was only an example window size); latency p95 ≤500 ms,
abort >1 s sustained.
Effect: perception stale = max(3 frame periods, p99 gap);
person-stop gains v×latency_p95. fps <10 or marginal latency →
camera alert-only, voxel gate sole stop authority.

## 5. Voxel rate / latency / geometry (T5, static targets)
(a) 300 s empty room; (b) cardboard target taped 0.5/1.0/1.5/2.0/
3.0 m front-centre, 60 s each; (c) front/left/raised, 60 s each
(axis signs); (d) traffic-saving on vs off, 60 s each (rate
confound); (e) event latency: box slid into corridor at
host-timestamped instant, 30 trials, time to threshold crossing.
Human moves box; dog never moves.
Fields/frame: `rx_mono_ns, header{stamp,frame_id,origin,resolution,
src_size,width}, payload_bytes, point_count, decode_ms,
nearest_corridor_m, bbox_min/max_xyz, target_cluster_centroid`.
Pass: p99 gap <500 ms; range bias ±0.3 m of tape, target ±0.10 m;
axes confirmed x-fwd/y-left/z-up or corrected in code.
Effect: `sensor_latency_s := event_latency_p95` (not 1/Hz). Raise
immediately if p95 >0.20 s; if lower, keep 0.20 until T7 measures
brake — never shrink stop distance on sensor data alone. Reference:
stop distance 0.66 m @0.6 m/s, 0.38 m @0.2 m/s today. If ~2 Hz with
traffic saving on: mandate traffic-saving-off; do not raise
`VOXEL_STALE_S`. Caps 0.6/0.8 unchanged (D-001).

## 6. Pose stationary stability (T5)
Same 600 s capture + pose across 3 reconnect cycles. Subscribe
`rt/utlidar/robot_pose` if served; log raw schema either way.
Pass (proposed): drift <0.10 m, yaw <5°/600 s; no jump >0.5 m;
reconnect reset documented. Stationary drift is a floor for
geofence shrink, never a basis to shrink it. Jumps >0.5 m → pose
untrusted, geofence/waypoint autonomy off until tag localisation.

## 7. Mode / avoidance read-only queries (T3–T5)
10× each, ≥5 s apart: motion-switcher get, avoidance `SWITCH_GET`,
optional sport `GetState 1034`. Fields: `query, status_code, value,
rtt_ms`. Pass: avoidance `enable=true` (stays on; if false, enable
via app — protocol never sets it), boot mode known.
Effect: query RTT p95 bounds data-channel latency only;
`command_latency_s ≥ max(0.10, rtt_p95)` until T7.

## 8. Static perception calibration (optional, T4–T5)
AprilTag + consenting person at 0.5–3.0 m, 0.5 m steps, 30
frames/step, local only, no identity/face recognition. Fields:
`distance_m, detected, confidence, pose_error`. Adjust thresholds
only toward more conservative on static data.

## 9. T5 client handoff, appearance/clearing/ghosting, moving drift

Sequence (runbook T5a→T5b→T5c, optional T5e): every transition logs
`client_owner` (`app|code|controller-probe`), disconnect-verified and
connect timestamps; `RobotBusyError` at any handoff = both clients
were up, abort that sub-step, close one, restart it. No measurement
in this section requires or permits a code motion command.

**Appearance / clearing / ghosting (T5a, dog stationary).** Extends
§5(e) from event latency to the distributions the Cycle 2 gate
thresholds need. Box (same cardboard, taped face) slid into the front
corridor (|y| ≤0.35 m) at 0.25/0.5/1.0/1.5/2.0 m, held 10 s, slid
fully out; ≥20 trials/distance, randomised order, ≥10 s empty
between trials; host timestamps slide-in-complete and slide-out-complete
(footswitch/keypress, not eyeballed afterwards). Definitions, per
trial: *appearance* = slide-in → first of 2 consecutive frames with a
corridor cluster whose nearest range is within ±0.3 m of tape;
*clearing* = slide-out → first of 3 consecutive coherent frames with
no corridor cluster within tape+0.3 m (3 = gate `clear_confirm_frames`);
*ghost persistence* = slide-out → last frame still reporting a
cluster within tape+0.3 m, observation capped at 30 s (censored
trials logged as `>30`, never averaged as 30). Also record per-frame
`point_count` for empty vs occupied at each distance (density
baseline distributions), and 10 slow-slide trials at 1.0 m (box
creeping in over ~5 s — the fade case density-collapse detection can
miss). Report p50/p95/max per distance, not means.
Pass (proposed paper thresholds, runbook T5): appearance p95 ≤1.0 s
at ≥0.5 m; clearing p95 ≤2 s and ghost max ≤5 s at ≥0.5 m. At 0.25 m,
never-clearing within 30 s is the claimed ghosting behaviour —
record the fraction, it mandates the near-field rule (reported
near obstacle never auto-expires; operator inspection reset only,
as coded) rather than failing T5 alone. Effect on gate constants
(`patrol_os/obstacle.py`, currently sim-tuned): `sensor_latency_s :=
max(0.30, appearance_p95)`; appearance p95 >1.0 s at ≥0.5 m = T5
static FAIL, T10 blocked until stop distance/speed are re-derived
and T5a re-run. Frame-count constants rescale by measured rate:
`memory_ttl_frames`/`memory_hold_frames`/`memory_creep_frames`
(25/50/50) were tuned at an assumed ~5–7 Hz (≈7–10 s hold+creep);
set them to hold the same *seconds* at measured Hz, never fewer
seconds. `collapse_ratio=0.35`/`coherent_ratio=0.65` are checked
against the empty-vs-occupied point-count distributions: a threshold
may only move toward more conservative (flag collapse sooner) on
static data. Clearing slower than the 3-frame confirmation assumes
means clear-confirmation is not the bottleneck — the stream is;
do not shorten confirmation to compensate.

**Pose continuity + moving drift (T5a→T5b→T5c).** Continuity first,
and it must exclude **reset-to-origin** (Cycle 3 reviewer E1):
same-spot reconnect deltas pass trivially if pose resets to origin
on every connect, and moving drift then reads ~0 regardless of
true drift. Second-known-position method: tape marks A and B
1.0 m apart (second taped mark, heading marks both). Code at A
records `pose_A` (60 s median); code disconnects; app sole client
supervised drive ≤0.2 m/s A→B; app closes; code reconnects —
`pose_B − pose_A` must match the taped 1.0 m displacement within
±0.10 m, direction included (non-trivial pose displacement
evidence; reset-to-origin gives ~0 and fails). App-drive B→A,
code pose returns within ≤0.10 m / ≤5° of `pose_A`. ×3
alternating, same frame_id/schema. Only then: `pose_start`
(60 s median), code disconnects, app drives the taped 2 m square
×3 (CW/CCW/CW, ≤0.2 m/s) back to start mark/heading (tape
alignment error budget ±0.05 m/±5° — drift below that is
indistinguishable from parking error, log it as such), **with a
code handoff between repeats** (`pose_end_i` per repeat,
`pose_start_{i+1} = pose_end_i`; otherwise drift per repeat is
unmeasurable), drift per repeat.
Pass: ≤0.5 m / ≤20°, or larger and quantified. Continuity fail ⇒
`moving_drift_status=blocked`, no drift number computed from a reset
frame; odometry stays UNKNOWN, geofence shrink stays at assumed-worst,
T11 blocked, T6–T10 supervised tests unaffected. Optional T5e
physical-controller probe (only if in box, runbook) is the sole
simultaneous drive+stream method; if it works, walking voxel Hz and
continuous pose drift from that repeat supersede the handoff numbers,
labelled `method=controller-probe`. If absent/fails: no penalty,
handoff numbers stand, walking-rate stays UNKNOWN.

## Not resolvable at T0–T5 (do not imply otherwise)
Brake deceleration, Move halt time/distance, link-loss dog
behaviour, graded-stop/ESTOP timing, avoidance-vs-Move cooperation,
battery runtime under load, appearance-while-moving, walking voxel
rate (unless T5e works), fall reliability, and moving pose drift if
continuity fails. All gated on T6–T11, which are themselves BLOCKED
until a recorded Gate A decision splits D-001.4 (runbook BLOCKED
staging); `RealWebRTCAdapter` keeps refusing motion regardless of
T0–T5 results (D-001). Dashboard e-stop (T9b) additionally blocked
on a server-side latch — per-browser `localStorage` cannot pass.

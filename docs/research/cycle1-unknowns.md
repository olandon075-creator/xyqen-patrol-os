# Deep Cycle 1 Lane D — Source convergence on highest-risk UNKNOWNs

Date: 2026-12-20 (America/New_York). Research only: no robot contacted,
no code run, no logins, nothing edited except this file. Builds on
`webrtc-audit.md` (`unitree_webrtc_connect` @
`e84d48e040b68b83e069675b3ee56f225a13fd11`), `ros2-sdk-audit.md`
(`go2_ros2_sdk` @ `b440609591a249e7bdd4bbc88e056a3660575447`), and
`firmware-landmines.md` — those are not redone here.

Labels: **CLAIMED** = external source asserts it, unverified on Landon's
sealed Air/firmware. **UNKNOWN** = sources conflict or are silent; must
be measured at the named T-step before anything depends on it. Nothing
below is PROVEN on this unit. Convergence rule: ≥2 independent sources,
or 1 primary (manufacturer doc / source code at a commit hash).

## Verdict up front

1. **Move halt: converged CLAIMED ~1 s decay.** When Move refresh stops,
   the dog stops by itself in about one second — four independent
   sources. The one 0.2 s report is a different layer (that team's own
   connection wrapper), documented as a conflict below. Exact halt
   time/distance on this Air/firmware: still UNKNOWN (T7). Decay is a
   backstop, never the stop mechanism: at the 0.6 m/s cap it can carry
   the dog roughly 0.24–0.36 m past the last command.
2. **Avoidance vs sport Move: converged CLAIMED — sport `Move` (1008)
   is NOT filtered by built-in avoidance.** Avoidance lives in a
   separate service (`obstacles_avoid`) that intercepts the remote's
   sticks, or its own `Move` (api_id 1003 on that topic) after
   `UseRemoteCommandFromApi(True)`. The AI-mode avoidance
   (`FreeAvoid` 2048 / `SwitchAvoidMode` 2058) is trick-gated and
   **not available on the Air at all** (answers 3203). So D-001's
   "avoidance stays ON" does **not** protect governor sport-Move
   patrol: our own ObstacleGate is the only obstacle layer on that
   path, unless egress is re-routed through the avoidance planner
   (decision for a later lane, trade-offs in §2.4). Avoidance state
   *is* readable without disabling anything (§2.3).
3. **Voxel rate/latency: converged CLAIMED 5–7 Hz walking, not 10.**
   Current ObstacleGate placeholders (sensor 0.20 s + command 0.10 s,
   brake 1.0 m/s²) are **not defensible** against the measured gait
   delay alone (0.10–0.15 s). Recommended placeholders until T4/T7:
   **sensor 0.30 s, command 0.20 s, brake 0.6 m/s²** (stop distance at
   0.6 m/s: 0.90 m vs current 0.66 m). One alarming single-source
   report says voxel obstacles can take 1–3 s to appear and low
   obstacles never clear — if that reproduces on the Air, no latency
   budget fixes it; T4 must test obstacle appearance/clearing directly.

---

## 1. Move halt behaviour

### 1.1 Converged facts (CLAIMED)

| Fact | Sources |
|---|---|
| A single sport `Move` is a short-lived set-point; without re-issue the controller decays it and the robot stops in **about 1 s** | (a) dinno.be Go2 docs/tutorial: "stops by itself about one second after the last Move… send it again and again (10 times a second is good)" [1][2]. (b) GRID/General Robotics driver docs: "Each command is honoured for roughly one second; without re-issue the controller decays the command and the robot stops… Re-issue at high rate (e.g. 10 Hz)" [3]. (c) Cerulion comparison table for official `unitree_sdk2_python`: "Robot holds latest `Move` for 1 s; no built-in manifest limits or client watchdog" [4]. (d) Measured paper, Go2 **Pro fw 1.1.11**, WebRTC via robot AP: "Since these commands decay in about one second, the laptop re-sent the last one at 50 Hz" [5]. |
| Sustained motion therefore requires continuous re-send; recommended rates cluster at 10–50 Hz | 10 Hz [1][3]; legion1581 WebRTC SDK sport page: "Send it continuously at 20 Hz or faster, like a joystick… When the commands stop, the robot stops" [6]; 50 Hz in the measured paper [5]. Our governor's 20 Hz sits inside this cluster. |
| The command is ramped, not step-held: a single command + long wait covers only **~40–60% of v×t** over a 1 s window | GRID observed figure [3]. Inference (labelled): at the 0.6 m/s cap, worst-case travel after the last refreshed Move ≈ 0.24–0.36 m before standstill, *if* Air/FreeWalk ramps like the unit GRID drove. Halt distance on this Air: UNKNOWN, T7. |
| `StopMove` (1003) is the explicit stop: priority-1 queue, resets move/Euler/pose set-points, returns to AI module `FreeWalk`, returns 0 in every state | legion1581 SDK sport page [6]. Phase 1 already had StopMove as graded-stop core; this adds the priority-queue detail. |
| No client-side Move watchdog exists in the stacks we audited — the ~1 s decay is robot-side | `go2_ros2_sdk` @ `b440609`: zero Twist sends nothing, no StopMove on zero/timeout/shutdown, stopping relies entirely on robot Move expiry (ros2-sdk-audit §2). Official SDK: "no client watchdog" [4]. legion1581 `unitree_webrtc_connect` @ `e84d48e` has a *session* heartbeat (send 2 s, loss declared ~7 s, webrtc-audit §2.5) — that detects a dead session, it does not stop the dog. |

### 1.2 Conflict: the 0.2 s report

AWS Builder post (real Go2, WebRTC, sport `Move` at ~20 Hz): "The
connection stops the robot by itself 0.2 s after the last command, so
if our process stalls, the quadruped stops" [7]. This conflicts with
the four ~1 s sources **if** read as firmware behaviour. The wording
("the connection stops the robot") and their architecture (a walker
process that "sends a zero velocity before it disconnects" on
interrupt) point to their own wrapper enforcing a 0.2 s dead-man, not
a firmware expiry. Resolution: treat 0.2 s as **their watchdog, not
the robot's**; do not budget on it. It remains possible that decay
*starts* well before 1 s (ramp-down) and "stopped" was judged at
different velocity thresholds — another reason T7 must record a
velocity-vs-time curve, not a single stopwatch number. Also from [7],
useful and consistent with [3]: they assumed residual rotation after
a stop command and measured that "on this robot it doesn't" keep
rotating — explicit stop is crisp; decay is the slow path.

A second, weaker conflict: PawAI retrospective (Go2 Pro) reports
"without a new command, the Go2 keeps the last one" and a multiplexer
bug where an old forward command "took over" ~0.5 s after stop logic
stopped publishing [8]. That is consistent with ~1 s decay (the last
command is still being honoured inside its window), not evidence of
indefinite hold — but it is a real warning against any design that
stops publishing and assumes instant halt.

### 1.3 Still UNKNOWN → T7 measurement procedure

- Exact decay profile on Air + shipped firmware, per axis (vx, vy,
  vyaw), in FreeWalk, at 0.3 and 0.6 m/s: time from last Move to
  |v| < 0.05 m/s, and integrated halt distance. Sources are Pro/EDU/
  unspecified; Air gait + payload (backpack) may differ.
- Whether decay differs when the *session* dies (Wi-Fi loss, client
  crash) vs refresh simply ceasing on a live session — i.e. link-loss
  behaviour, the CLAIMS.md worst case. No source found that measured
  RF-loss halt on a Go2. UNKNOWN.
- Whether `Move(0,0,0)` refresh vs `StopMove` differ in halt distance
  (qtvue practitioner note claims StopMove interpolates over ~0.3 s
  and advises repeated `Move(0,0,0)` [9] — single secondary source,
  conflicts in spirit with [6]/[7]; measure both).

**T7 procedure (supervised, clear ≥3 m run-off, cardboard only):**
drive at capped 0.3 then 0.6 m/s for ≥3 s to steady state, then
(a) cease refresh on live session, (b) kill client process,
(c) `Move(0,0,0)` once, (d) `StopMove` once — 5 trials each, log
`rt/lf/sportmodestate` velocity + position at whatever rate it
arrives plus tape-measure halt distance from a floor mark at cutoff.
Report median + worst halt distance; the governor heartbeat (300 ms)
+ explicit StopMove stays primary regardless of outcome. Pass bar to
rely on decay as backstop: worst halt ≤0.5 m at 0.6 m/s in all of
(a)/(b); otherwise link-loss alert text and geofence shrink must
assume the measured worst case.

---

## 2. Built-in avoidance vs sport Move

### 2.1 There are three different things called "avoidance" (CLAIMED)

Conflating them is the trap. Converged picture:

**A. `obstacles_avoid` service planner** (`rt/api/obstacles_avoid/request`).
Primary: Unitree's own `ObstaclesAvoidClient` in
`unitree_sdk2_python` (service name `obstacles_avoid`, API version
1.0.0.2, ids 1001–1004) [10][11], mirrored over WebRTC by legion1581
SDK [12] and already in webrtc-audit §6 at `e84d48e`.

- `SwitchSet(enable)` 1001 / `SwitchGet()` 1002 — the on/off switch.
  CLAIMED on by default (remote `X` hold 3 s = on, `Y` hold 3 s =
  off, "on by default") [13].
- By default the planner takes motion from the **remote's sticks**
  and filters it. `UseRemoteCommandFromApi(True)` 1004 switches its
  input to API `Move*` commands; those "have no effect until this is
  True"; set it back to `False` afterwards so the remote works [12].
- Its `Move(vx,vy,vyaw)` is api_id **1003 on the obstacles_avoid
  topic** (mode 0; mode 1 = increment position, mode 2 = absolute
  position in `robot_pose` odom frame). Official limits x ±1.5 m/s,
  y ±1.0 m/s, yaw ±1.57 rad/s; "the planner slows down and steers
  around obstacles"; no reply; send continuously (example 50 Hz);
  `Move(0,0,0)` to stop [12]. Halt-on-refresh-cease for *this* Move:
  UNKNOWN — no source states its decay; do not assume sport's ~1 s.
- Behaviour at an obstacle (manufacturer FAQ, primary): "the
  algorithm will automatically recognize the width of the obstacle,
  if it is too wide to avoid… it will stop, if it is too narrow, it
  will go around it by itself" [14]. Manual: intelligent avoidance
  is **forward-only** ("only support forward obstacle avoidance"),
  L1 minimum detection 0.05 m [15]. Nothing protects reverse/lateral
  motion — directly relevant to governor vy commands.

**B. AI-mode avoidance** (`FreeAvoid` 2048, `SwitchAvoidMode` 2058,
sport service). "Walking with obstacle avoidance" / "enables obstacle
avoidance inside the AI walking modes… not a toggle: every call
enables it, and mcf has no call that turns it off again" [6].
**Critical for Landon: both are in `SPORT_API_IDS_TRICK_GATED`,
registered only when "the robot is not a Go2 Air" and configured
payload mass ≤1 kg; otherwise they answer 3203** [6]. Independent
corroboration: RoboLegion remote table lists FreeAvoid under "AI
tricks (Pro and EDU) — not available on the Air" [13]. So on this
unit B does not exist, and a >1 kg backpack would gate it even on a
Pro. Any plan that says "enter FreeAvoid and send sport Move" is
dead on the Air. (Verify cheaply at T3/T9: call once, expect 3203 —
that is a read of availability, not disabling anything.)

**C. Sport `Move` (1008) in FreeWalk** — our governor's current path.

### 2.2 Does A filter C? Converged CLAIMED: no

- Direct report: "when using the default cmd_vel interface, the
  native obstacle avoidance of the go2 is not active" — the fix
  proposed was a second subscriber calling the obstacles_avoid move
  instead of `api/sport/request`; maintainer reply treats collision
  on the sport path as expected [16].
- Independent implementation: Cyberwave ROS 2 driver docs state
  velocity commands must be *routed through* the firmware avoidance
  pipeline "instead of the standard Sport API", via `SwitchSet` +
  `UseRemoteCommandFromApi` at startup; with that off, Nav2 costmaps
  are the only layer [17]. (Credibility note: the same page claims
  "ultrasonic and LiDAR" fusion — Go2 has no ultrasonic array in any
  primary source; treat its marketing claims cautiously, but the
  routing architecture matches [12] and [16].)
- Architecture: [12] describes the planner's inputs as exactly two —
  remote sticks, or API `Move*` after `UseRemoteCommandFromApi`.
  Sport `Move` is not listed as an input. webrtc-audit §6 reached
  the same UNKNOWN from source; this lane upgrades it to CLAIMED-no
  on two independent behavioural reports + the API shape.
- The webrtc-audit §6 example behaviour also fits: legion1581's
  avoidance example drives via simulated joystick on
  `rt/wirelesscontroller` at 50 Hz, not sport Move — because the
  joystick is what the planner intercepts.

Residual UNKNOWN: whether `SwitchSet(True)` alone (without
`UseRemoteCommandFromApi`) does anything to sport Move on latest
firmware, and Air-specific behaviour. T9/T10 cardboard test below
settles it; until then design must assume **no filtering**.

### 2.3 Reading avoidance state (never disabling it — D-001)

All read-only, converged CLAIMED:

| Signal | How | Source |
|---|---|---|
| Switch state | `SwitchGet()` api_id 1002 → `(code, bool)` | [11][12] |
| Switch state (passive) | `rt/multiplestate` JSON field `obstaclesAvoidSwitch` (also `speedLevel`, `uwbSwitch`, volume/brightness) | [12][18] |
| Obstacle distances | `range_obstacle` float[4], metres, in `rt/lf/sportmodestate` | [18]; field also in Phase 1 audit §7. **UNKNOWN:** which direction each of the 4 entries faces, update rate, and whether values are live when avoidance is on but planner input is the remote. Measure at T5/T9 against tape-measured cardboard. |
| Current motion mode | `error_code` in `rt/lf/sportmodestate` carries the mcf mode code (`mode` stays 0); e.g. 100 FreeWalk, 2007 FreeAvoid | [6][18] |

D-001 compliance note: `SwitchSet(False)` is never to be sent.
`UseRemoteCommandFromApi(False)` is *not* disabling avoidance — it
hands planner input back to the remote [12] — but it does change who
the planner listens to, so it belongs in the same careful category:
only as part of a deliberate egress design, restored after use,
logged in the audit chain.

### 2.4 Implication / options (no code changed here)

1. **Keep sport Move egress (current governor):** avoidance switch
   stays on for manual/remote driving, but patrol obstacle safety is
   100% ObstacleGate + voxel + `range_obstacle` if it proves live.
   CLAIMS.md wording "whether built-in avoidance cooperates or
   fights governor Move" should be read as: it does neither — it is
   not in the loop.
2. **Re-route governor egress through obstacles_avoid `Move` 1003**
   with `UseRemoteCommandFromApi(True)`: gains planner slow/steer/
   stop (forward only), but the planner will fight route-following
   (steering around things the route intended to pass), its halt
   decay is UNKNOWN, its position modes (1/2) are a second autonomy
   to supervise, and governor caps (0.6/0.8) must still clamp before
   it (planner limits are higher). Needs its own T-step series
   before adoption; not a drop-in.
3. Hybrid (sport Move + read `range_obstacle`/`SwitchGet` as extra
   gate inputs) is option 1 with better telemetry — cheapest.

**T9/T10 procedure:** avoidance switch confirmed on via `SwitchGet`
+ `multiplestate` (never toggled off); cardboard wall ≥0.5 m tall
across path; supervised sport-Move approach at 0.3 m/s with governor
ObstacleGate *logging but the human on dead-man* — does the dog slow/
stop/steer before contact, yes/no, at what distance (tape + log
`range_obstacle[4]`, velocity, mode code). Repeat lateral and
reverse approaches (expect no protection, manual [15]). Then, only
if option 2 is pursued, same wall via obstacles_avoid Move at
0.3 m/s, plus refresh-cease halt for that path.

---

## 3. Voxel/LiDAR rate + end-to-end latency (fw ≥1.1.7)

### 3.1 Rate: converged CLAIMED 5–7 Hz, walking at the low end

| Claim | Source quality |
|---|---|
| Lidar stream ~2 Hz → **7 Hz** with fw 1.1.7; joint states 1 Hz | `go2_ros2_sdk` README (the repo audited at `b440609`; README claim, not a measurement log) [19]; repeated by secondary FAQ/tuning pages that cite the same origin [20][21] — count as **one** source family, not three. |
| Measured on Go2 Pro: voxel **7.3 Hz standing, 5 Hz walking** (April retest; earlier 0.03–0.5 Hz before traffic-saving/decoder fixes) | PawAI retrospective, measured, single unit [8]. |
| Voxel map "about five times a second", 128×128×38 voxels of 5 cm | dinno.be docs (simulator mirrors real format; rate stated for the real topic) [2]. |
| ~10 Hz voxel | z4rtc DeepWiki table [22] — auto-generated wiki, no measurement shown. **Outlier; do not budget on it.** |
| Sensor itself: L1 azimuthal scan **11 Hz**, vertical 180 Hz, 21,600 effective pts/s | Unitree L1 user manual (manufacturer, primary) [23]. This bounds the *sensor*, not the WebRTC voxel stream: 7 Hz voxel < 11 Hz scan is consistent with accumulation/compression/bridge throttling. |
| Traffic saving must be off or the voxel stream is throttled | legion1581 lidar page: `LidarClient.Start` turns bridge traffic saving off, "needed for the voxel map" [24]; Phase 1 landmine #13. PawAI's 0.03 Hz start [8] is what forgetting this (or equivalent) looks like. |

Convergence: **plan on 5 Hz walking (period 0.20 s), 7 Hz standing.**
Anything ≥10 Hz is unsupported. Rate on Landon's Air/firmware, and
whether it sags further under video+audio+state load on one data
channel: UNKNOWN, T4.

### 3.2 Decode cost: the µs claims do not survive contact

- Repo README claims ~20 µs native / ~40–50 µs libvoxel decode
  (webrtc-audit §8 already flagged implausible). Arithmetic: the
  grid is 128×128×38 bits = 77,824 bytes uncompressed [2][8]; LZ4
  decompress + bit-unpack + point extraction of ~78 KB in 20 µs is
  not credible end-to-end in Python.
- Measured: PawAI's first decoder took **hundreds of ms**; rewriting
  to process the whole bit array at once cut it to **~6.6 ms** [8].
  AWS post independently reports voxel floor rendered as a ~20 cm
  thick band with stray points below, objects under ~15 cm invisible
  [7] — consistent with PawAI's low-obstacle findings below.
- Budget: **decode 0.01 s** with a vectorized/native decoder on
  patrol hardware, verified by benchmark at T4; a naive per-voxel
  Python loop blows the entire latency budget by itself. Decode must
  also stay off the asyncio loop (heartbeat starvation, landmine
  #14).

### 3.3 The ghosting report (single source, high impact — UNKNOWN)

PawAI measured on their Pro: boxes at 0.35/0.75/1 m all read
1.1–1.2 m; 99.4% of points stale in an empty room; objects >0.3 m
off floor appear in the voxel map within **1–3 s** and clear 2–6 s
after removal; objects <0.3 m "only accumulate and never clear";
moving people barely enter the map [8]. No second source confirms
or refutes this; possible causes include their decoder/origin
handling (they note grid origin follows odometry) or genuine
accumulation in the bridge's voxel map. Either way it cannot be
ignored: if it reproduces, voxel-based ObstacleGate is a *slow,
high-obstacle* layer only, and `range_obstacle` + avoidance planner
+ speed caps carry the real safety. **T4 must include an
appearance/clearing test** (below), not just a rate count.

### 3.4 Command-side latency: gait delay dominates, RTT is small

- Measured, Pro fw 1.1.11, robot AP, WebRTC: state 20.0 Hz, median
  RTT **18.8 ms**, jitter a few ms, 2–4% late messages [5].
- Identified first-order velocity response (same paper): pure delay
  ≈ **0.15 s forward, 0.15 s lateral, 0.10 s yaw**, plus time
  constants 0.063–0.124 s; effective loop delay up to **0.26 s**
  including state age + zero-order hold [5]. (Table column headers
  are stripped in the fetched rendering; values read as
  gain/time-constant/delay per the surrounding text — treat exact
  assignment as CLAIMED, magnitudes as the takeaway.)
- Conflicting stack-level reports: PawAI measured WebRTC stop-path
  100–300 ms and Go2 deceleration 500–1000 ms in their full system
  (hotspot latency ~700 ms in an early configuration, <1 ms wired
  Ethernet on EDU-style link) [8]. Those are *their stack + network*,
  not the robot's floor — but they show how badly a congested
  hotspot or loaded companion computer inflates command latency.
  Patrol LAN/AP quality is part of the latency budget, not a given.

### 3.5 Defensible ObstacleGate placeholders until T4/T7

Current defaults (`patrol_os/obstacle.py`): sensor 0.20 s, command
0.10 s, brake 1.0 m/s², base margin 0.30 m →
stop distance 0.44 m @0.3 m/s, **0.66 m @0.6 m/s**.

Why current is not defensible: command 0.10 s is less than the
measured gait pure delay alone (0.15 s forward [5]) before RTT,
governor tick (20 Hz = up to 0.05 s), or bridge queueing. Sensor
0.20 s equals one walking voxel period (5 Hz) with zero allowance
for scan accumulation, bridge, decode, or a dropped frame.

Recommended placeholders (recommendation only — no code edited):

| Parameter | Current | Recommended | Basis |
|---|---|---|---|
| `sensor_latency_s` | 0.20 | **0.30** | Walking period 0.20 s [8] + scan/bridge/decode ~0.05–0.10 s [23][8]; still assumes no ghosting (§3.3) |
| `command_latency_s` | 0.10 | **0.20** | Gait delay 0.15 s [5] + RTT/2 ~0.01 s [5] + governor tick ≤0.05 s |
| `brake_mps2` | 1.0 | **0.6** | Deceleration 0.5–1.0 s from ~0.5 m/s [8]; ramped command response [3]; 1.0 assumes the best case |
| `base_margin_m` | 0.30 | 0.30 (keep) | No new evidence; voxel is 0.05 m cells, floor band ~0.20 m thick [7] argues against shrinking it |

Resulting stop distance: **0.53 m @0.3 m/s, 0.90 m @0.6 m/s**
(slow zone at 2× per existing `slow_factor`). Also flag:
`VOXEL_STALE_S = 0.500` in the governor is only 2.5 walking periods
at 5 Hz — one dropped frame + jitter approaches it; expect nuisance
stops or re-derive after T4 measures inter-arrival p95/p99. Do not
loosen it before that data exists.

**T4 procedure:** traffic saving off, lidar on; timestamp every
voxel message ≥120 s standing and ≥120 s walking at 0.3/0.6 m/s
(rate, inter-arrival p50/p95/p99, decode ms on patrol hardware,
`src_size`, point count). Appearance/clearing: 0.5 m cardboard box
placed at tape-measured 1.0 m ahead (then 0.2 m tall box, then a
person standing still, then walking across) — time from placement
to voxel cells appearing in the box volume, and to clearing after
removal; log `range_obstacle[4]` alongside for §2.3. Command
latency: step Move 0→0.3 m/s, time to velocity response in
sportmodestate (note its own rate limits the resolution; 20 Hz
state [5] ⇒ ±0.05 s). Replace placeholders only with measured
p95 values, per firmware version, and re-run after any OTA.

---

## 4. What converged vs what remains UNKNOWN

**Converged CLAIMED (≥2 independent or 1 primary):**
- Move decay ~1 s, re-send 10–50 Hz, ramped halt (~40–60% of v×t).
- No client Move watchdog in official/community stacks; session
  heartbeat ≠ motion watchdog.
- Sport Move not filtered by avoidance; planner intercepts remote
  sticks or its own Move 1003 after `UseRemoteCommandFromApi(True)`.
- FreeAvoid/SwitchAvoidMode gated off on Air (3203); payload >1 kg
  gates them generally.
- Avoidance state readable: `SwitchGet`, `multiplestate.
  obstaclesAvoidSwitch`, `range_obstacle[4]`, mode via `error_code`.
- Avoidance forward-only; stops for wide obstacles, steers around
  narrow ones (manufacturer).
- Voxel 5–7 Hz (walking low end), 128×128×38 @0.05 m, traffic
  saving must be off; L1 sensor scan 11 Hz (manufacturer).
- Decode is ms-scale vectorized (~6.6 ms measured), not µs; naive
  decode is 100s of ms.
- WebRTC RTT ~19 ms median on robot AP; gait pure delay 0.10–0.15 s
  dominates command latency.

**Still UNKNOWN (measure at T-step):**
- Air/firmware-specific halt time + distance, per axis/speed;
  link-loss (RF/client death) halt; Move(0) vs StopMove halt. → T7
- obstacles_avoid Move decay, planner steering/stop distances,
  behaviour vs glass/stairs/low obstacles on Air. → T9/T10 (only if
  egress re-route is pursued)
- `range_obstacle[4]` direction mapping, rate, liveness. → T5/T9
- Voxel rate/jitter/decode on this Air under full load; obstacle
  appearance/clearing latency (ghosting report). → T4
- Brake deceleration on this Air, with backpack payload, on patrol
  surfaces. → T7/T10
- Whether latest firmware changed any of the above (all sources are
  ≤1.1.15-era or unspecified; shipped firmware unknown). → T0/T1,
  then re-verify.

## Sources

[1] https://robotics.dinno.be/tutorial-go2.html
[2] https://robotics.dinno.be/docs-unitree-go2.html
[3] https://docs.generalrobotics.dev/python-api/go2/go2
[4] https://cerulion.com/blog/unitree-go2-python (stand-in robot, no
    hardware; used only for its SDK comparison table)
[5] https://www.paperpeel.com/paper/2612.04944 (arXiv:2612.04944;
    Go2 Pro fw 1.1.11, measured)
[6] https://legion1581.github.io/unitree_webrtc_sdk/go2/sport/
[7] https://builder.aws.com/content/3NWxgVj6ZbboPYSg1K41HrV1cD2/running-nvidias-alpamayo-edge-on-aws
[8] https://blog.roy422.dev/en/blog/pawai-retrospective/ (Go2 Pro,
    measured; single unit)
[9] https://www.qtvue.com/blog/unitree-sdk2-deep-dive
[10] https://github.com/unitreerobotics/unitree_sdk2_python
     (official; obstacles_avoid client ids 1001–1004)
[11] https://deepwiki.com/unitreerobotics/unitree_sdk2_python/3.4-obstacle-avoidance
     (index of [10] source files; corroboration only)
[12] https://legion1581.github.io/unitree_webrtc_sdk/go2/obstacles-avoid/
[13] https://wiki.robolegion.com/go2/remote-commands
[14] https://support.unitree.com/home/en/developer/FAQ (manufacturer)
[15] https://static.generation-robots.com/media/Go2-User-Manual.pdf
     (Go2 User Manual V1.0, manufacturer)
[16] https://github.com/Unitree-Go2-Robot/go2_robot/issues/15
[17] https://docs.cyberwave.com/api-reference/autonomous-navigation-driver
[18] https://legion1581.github.io/unitree_webrtc_sdk/go2/topics/
[19] https://raw.githubusercontent.com/abizovnuralem/go2_ros2_sdk/master/README.md
     (repo audited at `b440609591a249e7bdd4bbc88e056a3660575447`)
[20] https://zhengtaorobot.com/unitree-go2-second-development-the-high-frequency-questions-every-beginner-hits-and-how-to-fix-them/
[21] https://zhengtaorobot.com/tuning-the-unitree-go2-control-loops-communication-and-gait-sensors-that-actually-matter/
[22] https://deepwiki.com/z4ziggy/z4rtc
[23] https://oss-global-cdn.unitree.com/static/f5ca3e9038d44ca29f711f90005a2185.pdf
     (4D LiDAR-L1 User Manual, manufacturer)
[24] https://legion1581.github.io/unitree_webrtc_sdk/go2/lidar/

Local: `docs/research/webrtc-audit.md` (`unitree_webrtc_connect` @
`e84d48e040b68b83e069675b3ee56f225a13fd11`),
`docs/research/ros2-sdk-audit.md` (`go2_ros2_sdk` @
`b440609591a249e7bdd4bbc88e056a3660575447`),
`docs/research/firmware-landmines.md`, `patrol_os/obstacle.py`
(current defaults), `docs/CLAIMS.md` UNKNOWN table.

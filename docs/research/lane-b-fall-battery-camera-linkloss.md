# Lane B (continue) — Fall signal, battery telemetry, camera spec, link loss

2026-12-21. Source research only; no hardware, no purchases/accounts/logins.
Labels: **PROVEN** = in-repo code/tests (mock/sim). **CLAIMED** = external
sources, unverified on Landon's sealed Air/firmware. **UNKNOWN** = sources
conflict or are silent; measure at the named T-step. **SIM** = analytic /
simulated numbers, never robot numbers. Safety unchanged: caps 0.6/0.8,
governor sole egress, real adapter refuses motion, D-001 (no root/flash,
avoidance never disabled).

Targets picked from `docs/CLAIMS.md` UNKNOWN rows not already worked in
cycle1-unknowns / cycle3-range-obstacle / cycle5-firmware-aes: fall
detection signal, battery % reporting, camera resolution/rate, link-loss
behaviour. Each claim below has ≥2 sources with ≥1 primary (Unitree
official repo/docs/manual/brochure) or is explicitly marked single-family.

## 1. Fall detection — no native flag; foot_force is not an Air signal

### 1.1 CLAIMED: SportModeState has no "fallen" field or mode value

Primary: Unitree's official `unitree_ros2` README defines the
SportModeState message in full: `stamp, error_code, imu_state, mode,
progress, gait_type, foot_raise_height, position, body_height, velocity,
yaw_speed, range_obstacle[4], foot_force[4], foot_position_body[12],
foot_speed_body[12]` — no fallen flag [1]. The `mode` enum is
0 idle, 1 balanceStand, 2 pose, 3 locomotion, 5 lieDown, 6 jointLock,
7 damping, 8 recoveryStand, 10 sit, 11–13 flips/jumps [1]. Mode 8
*recoveryStand* is a commanded recovery state, not a fall report; nothing
in the enum means "the dog has fallen." Second source: the same field set
and enum (extended with 9 FreeWalk / 18–20 walk variants on newer
firmware) in Unitree's developer-docs mirror, still with no fallen value
[2]. The WebRTC path exposes this same state at low frequency
(`rt/lf/sportmodestate`) [3][4].

Consequence (already noted in CLAIMS hourly corrections, now with primary
schema evidence): governor `fallen` (`patrol_os/governor.py` `_fallen`,
strict `is not False` ⇒ fault) has **no real-hardware producer**. The real
adapter must *derive* it, and until that derivation is calibrated at T9
the honest real-adapter value is "unknown," which the governor correctly
treats as fallen/fault (fail-closed, PROVEN in mock).

### 1.2 CLAIMED: Air has no foot-force sensors — drop foot_force from the derived-signal plan

The `foot_force[4]` field exists in the schema [1], and a real-unit
`lowstate` example prints plausible contact forces (90–110 N) [5] — but
that unit's variant is unstated. Unitree's specification table, as
republished by two independent resellers/spec compilations, lists
foot-end force sensors as **EDU only; Air/PRO/X: No** [6][7]. So on
Landon's Air the field, if present over WebRTC at all, is zero, stale, or
model-estimated — its meaning is **UNKNOWN** and it must not be a fall or
contact input. This removes one of the three derived signals named in the
CLAIMS hourly correction ("rpy/body_height/foot_force"); the surviving
candidates are IMU rpy and body_height, plus mode transitions.

### 1.3 Derived fall detector — design constraints (analysis; thresholds UNKNOWN until T9)

Available CLAIMED inputs over WebRTC: `imu_state.rpy` and `body_height`
and `mode` from `rt/lf/sportmodestate`, IMU rpy also in `rt/lf/lowstate`
[1][3][4]. Low-frequency state rate is CLAIMED ~10 Hz (one author family
[4]; a second stack republishes at a configurable 10 Hz, which bounds
nothing about the source rate [8]) — rate itself remains UNKNOWN, T5.

SIM/analytic latency: at a claimed 10 Hz lf rate, a 3-sample sustained
confirm takes ~0.30 s, during which a dog at the 0.6 m/s cap travels
~0.18 m; at 5 Hz those become 0.60 s / ~0.36 m. Fall detection therefore
cannot prevent the fall or the first body-length of slide; its job is
only to latch FAULT, stop further Move, and block auto-stand — which is
exactly the governor's existing mock-PROVEN behaviour.

Threshold reasoning (to calibrate, not to ship): Air max slope is
CLAIMED 30° [6], so a sustained |roll| or |pitch| well above slope
(e.g. >50°) separates "on a slope" from "on its side/back" in principle;
body_height collapse toward lie-down height while mode ∈ {locomotion,
balanceStand} is a second, independent-ish channel. Intentional
lieDown/sit (mode 5/10 commanded by governor) must gate the detector or
every graded sit false-faults. Stair gait (gait_type 3/4 [1]) and
backpack-shifted centre of mass are named false-positive risks. All
thresholds, the lf rate, and rpy behaviour during an actual fall on this
Air: **UNKNOWN**, T9 (supervised tip-over onto padding, log rpy +
body_height + mode at full lf rate; never test by dropping from height).

## 2. Battery telemetry — SOC + cycle count are readable; accuracy still UNKNOWN

### 2.1 CLAIMED: BmsState carries soc, current, cycle, cell voltages, temps; reachable via rt/lf/lowstate

Primary schema: `BmsState` = `version_h/l, bms_status, soc (u32),
current (i32), cycle (u32), bq_ntc[], mcu_ntc[], cell_vol[]` [9] (ROS
message mirror of the Unitree IDL). The community WebRTC driver's
lowstate example reads the same fields over the WebRTC data channel —
`soc, current, cycle, version_high/low, bq_ntc, mcu_ntc` — inside
`rt/lf/lowstate`, alongside IMU rpy, motor q/temp, and power voltage
[10]; a real-unit run of that example shows the stream live [5]. The
newer WebRTC SDK docs confirm `rt/lowstate → rt/lf/lowstate` carries
"IMU, motors, battery, foot force (low rate)" over WebRTC [3]. Note
[10] and [3] are one author family (legion1581); [9] is the independent
schema source and [5] an independent real-unit run.

What this resolves:
- **Battery cycle count is observable from T0** — the CLAIMS "log cycles
  per pack from T0" plan does not need manual bookkeeping; read `cycle`
  at every session start/end. Cycle *life* and fast-charge degradation
  remain **UNKNOWN** (no Unitree figure; unchanged).
- `current` + `cell_vol[]` + NTC temps give a second channel to sanity-
  check SOC: a SOC that disagrees with cell voltage under known load is
  detectable in logs even before absolute accuracy is known.
- SOC is an integer percent (u32). SIM/analytic: at the sensitivity
  model's centre estimate (~1.03 h from 100% to the 30% reserve,
  ESTIMATE in `hardware/sensitivity.py`), 1% SOC ≈ 0.88 min of patrol —
  quantization is not the limiting error; accuracy is.

Still **UNKNOWN**: SOC accuracy/linearity under patrol load, lf update
rate on this firmware, whether `cycle` increments per full-equivalent or
per plug-in, and cell_vol scaling. Measure T6/T10: log soc/current/
cell_vol vs elapsed time and distance on a full-to-reserve run; compare
app-displayed % vs `soc` (same source? unknown).

### 2.2 CLAIMED: the dog auto-crouches on low battery — governor thresholds must order against it

Go2 user manual (mirror): low-battery head-light warning, "will
automatically crouch down within 10 minutes" [11]; manual also says stop
and charge at one block remaining "to prevent damage from falling" [11].
Second source: gaps-phase5 battery-manual findings (charge/storage
limits) are consistent with a protective BMS, though they don't state
the crouch [local]. Which SOC triggers the crouch, and whether it
pre-empts or follows the governor's ≤30% return / ≤15% sit thresholds, is
**UNKNOWN** (T6/T10, supervised drain in a clear area — do not drain to
damage; stop at crouch or 10%, whichever first). Design implication:
return-to-dock must complete before the dog's own crouch, so the 30%
reserve is a floor to validate, not a number to relax.

## 3. Camera — 720p transmission CLAIMED-strong; fps conflicts by path, budget at 15

| Claim | Source | Path |
|---|---|---|
| Image transmission resolution 1280×720, FOV 120° | Unitree Go2 brochure (primary) [12] | app transmission |
| Head camera records 1080p30 or 720p60, F2.2, 120° FOV; app HD transmission "smooth 720p60" in non-interference, unobstructed conditions | Unitree developer FAQ (primary) [13] | recording / ideal app |
| Real-dog WebRTC frames are 1280×720 | independent tutorial driving a real Go2 via `unitree_webrtc_connect` [14] | WebRTC |
| Camera multicasts H264 1280×720 at **15 fps**, FOV 100°×56°, citing Unitree Multimedia Services docs | live777 guide [15] | EDU DDS multicast 230.1.1.1:1720, **not** WebRTC |
| ~30 Hz camera in a WebRTC→ROS stack | alexlin2 `unitree_go2_ros` sensor table [8] | WebRTC (republish rate, may duplicate) |
| Reviewer measured 720p30 | Pro review via compilation [local goatfarm] | Pro, path unstated |

Resolution: **CLAIMED 1280×720 over WebRTC** (primary brochure + real-unit
frames; upgrades the old "720p15 weak/example window" ledger row).
Frame rate over WebRTC on an Air: **UNKNOWN** — 15/30/60 figures each
belong to a different path or condition, and the 60 fps figure is
explicitly ideal-conditions marketing-adjacent FAQ text. FOV 120°
(brochure/FAQ) vs 100°×56° (multicast docs) likely diagonal vs H×V;
**UNKNOWN** which the WebRTC frames carry — matters for person-detection
range-from-bbox and AprilTag pose, calibrate at T4 with a tape-measured
target.

SIM/analytic consequence for perception: 2-frame confirmation window is
2/fps. At 15 fps that's 0.133 s ⇒ 0.27 m of closure at 2.0 m/s closing
(dog 0.6 cap + walking person), vs 0.13 m at 30 fps and 0.07 m at 60.
Until T4 measures delivered fps + frame age on this Air, perception
budgets (cycle2/cycle4) must use **15 fps** as the planning rate; using
the FAQ's 60 would understate closure by 4×. Latency (glass-to-decision)
remains **UNKNOWN**, T4.

## 4. Link loss — still UNKNOWN; no source softens it

Searched for any primary or community statement of Go2 behaviour when
the app/WebRTC link or remote is lost mid-motion. The user manual covers
connection errors and interference warnings but states no lost-link
behaviour [11][16]. The only on-point statement found is a single
third-party warning (EDU/ROS context, not Air/WebRTC): "a lost or laggy
connection may leave the robot moving and not stop immediately" [17].
Command-decay (~1 s after Move refresh ceases, cycle1-unknowns CLAIMED)
is about refresh stopping on a live link; whether a dead WebRTC session
decays the same way, holds last velocity, or triggers a dog-side stop is
**UNKNOWN** and must not be inferred from decay. T8 remains a hard gate
before any unsupervised-adjacent claim; alert text flagging it UNMEASURED
stays.

## 5. What converged vs what remains UNKNOWN

Converged to CLAIMED (≥2 sources, ≥1 primary): no native fallen flag/mode
[1][2]; Air has no foot-force sensors [6][7]; BmsState soc/current/cycle/
cell_vol/NTC readable via `rt/lf/lowstate` [9][10][3]; low-battery
auto-crouch exists [11]; WebRTC camera frames 1280×720 [12][14].

Still UNKNOWN (measure): derived-fall thresholds + lf state rate (T5/T9);
foot_force field meaning on Air (T5, log only, never an input); SOC
accuracy/rate/cycle semantics + auto-crouch SOC vs governor thresholds
(T6/T10); WebRTC fps, FOV convention, glass-to-decision latency (T4);
link-loss dog behaviour (T8); battery cycle life / fast-charge
degradation (log from T0 via `cycle`).

## Sources

[1] Unitree official `unitree_ros2` README — SportModeState definition +
mode/gait enums. https://github.com/unitreerobotics/unitree_ros2
[2] Unitree developer docs mirror (SportModeState_, extended mode enum).
http://context7.com/websites/support_unitree_home_en_b2_developer/llms.txt?tokens=10000
[3] legion1581 WebRTC SDK Go2 reference — topic map, lf variants.
https://legion1581.github.io/unitree_webrtc_sdk/go2/
[4] DeepWiki of legion1581/go2_python_sdk — lf ~10 Hz claim (same author
family as [3]/[10]; rate treated as unconfirmed).
https://deepwiki.com/legion1581/go2_python_sdk/7.3-feature-comparison-matrix
[5] Independent real-unit `lowstate` run (variant unstated).
https://mmwaves.de/blogs/go2-robot/
[6] Abra Robotics Air/PRO/EDU comparison from Unitree spec table —
foot force EDU only, Air max slope 30°.
https://abra-robotics.vercel.app/en/blog/unitree-go2-vs-go2-pro.html
[7] RoboLegion Go2 overview spec table — foot force sensor: Air No, EDU Yes.
https://wiki.robolegion.com/go2/about
[8] alexlin2/unitree_go2_ros sensor topics (WebRTC→ROS rates).
https://deepwiki.com/alexlin2/unitree_go2_ros/6.2-sensor-data-topics
[9] BmsState message schema (make87 ROS mirror of Unitree IDL).
https://docs.rs/make87_messages_ros2/latest/make87_messages_ros2/make87_messages_ros2/humble/unitree_ros/msg/struct.BmsState.html
[10] DeepWiki of legion1581/unitree_webrtc_connect lowstate example.
https://deepwiki.com/legion1581/unitree_webrtc_connect/7.2-robot-state-monitoring
[11] Go2 user manual mirror — low-battery crouch, charge warnings.
https://manuals.plus/m/c598e1a60c42ecfa012618489f32cac9302e91be34413843dcf3865c9ace84bb
[12] Unitree Go2 product brochure — 1280×720 transmission, 120° FOV.
https://www.ifixit.com/Document/sjOw1TYvuKYGJKOp/Unitree-Go2-Product-Brochure.pdf
[13] Unitree developer FAQ — camera recording/transmission figures.
https://support.unitree.com/home/en/developer/FAQ
[14] Dinno Go2 tutorial — real-dog WebRTC frames 1280×720.
https://robotics.dinno.be/tutorial-rl-go2-path.html
[15] live777 Go2 guide — DDS multicast 720p15, FOV 100°×56° (not WebRTC).
https://live777.pages.dev/guide/unitree
[16] Go2 user manual PDF (generation-robots mirror).
https://static.generation-robots.com/media/Go2-User-Manual.pdf
[17] MYBOTSHOP Go2 docs — lost/laggy connection warning (single source,
EDU/ROS context). https://docs.mybotshop.de/go2.html

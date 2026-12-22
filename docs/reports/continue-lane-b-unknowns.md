# Lane B (continue) — UNKNOWNs attacked: fall, battery, camera, link loss

2026-12-21. Research doc:
`docs/research/lane-b-fall-battery-camera-linkloss.md` (full sources).
No code, no CLAIMS.md edit (proposals below for coordinator), no
purchases/accounts/logins. Safety unchanged: caps 0.6/0.8, governor sole
egress, real adapter refuses motion, D-001 intact. Labels
PROVEN/CLAIMED/UNKNOWN/SIM as in CLAIMS.md; nothing here is proven on
Landon's Air.

## Picks and verdicts

Highest-risk UNKNOWNs resolvable without hardware and not already worked
(cycle1 halt/avoidance/voxel, cycle3 range_obstacle, cycle5 AES):

1. **Fall detection signal → sharpened, partly resolved.**
   CLAIMED (Unitree official `unitree_ros2` schema + dev-docs mirror):
   SportModeState has no fallen field and no fallen mode value
   (8 = recoveryStand command state). Governor `fallen` has no
   real-hardware producer; it must be derived, and unknown ⇒ fault
   fail-closed already holds in mock (PROVEN).
   CLAIMED (Unitree spec table via 2 independent compilations): Air has
   **no foot-force sensors** (EDU only) — remove foot_force from the
   derived-signal plan; field meaning on Air UNKNOWN, log-only at T5.
   Derived detector = IMU rpy + body_height + mode, gated by commanded
   posture. SIM: 3-sample confirm at claimed ~10 Hz lf rate ≈ 0.30 s /
   ~0.18 m at cap — latching, not fall prevention. Thresholds + lf rate
   UNKNOWN, T5/T9.
2. **Battery % reporting → channel resolved, accuracy not.**
   CLAIMED (IDL schema mirror + WebRTC lowstate example + real-unit
   run): `rt/lf/lowstate` BmsState carries integer `soc`, `current`,
   **`cycle`**, `cell_vol[]`, NTC temps. Cycle count is readable from
   T0 — no manual cycle bookkeeping; cycle life/degradation still
   UNKNOWN. SIM: 1% SOC ≈ 0.88 min at centre runtime estimate, so
   quantization isn't the limit. CLAIMED (manual): dog auto-crouches
   within 10 min of low-battery warning — trigger SOC vs governor
   30%/15% ordering UNKNOWN, T6/T10. SOC accuracy/rate UNKNOWN.
3. **Camera → resolution upgraded, fps budget pinned to worst case.**
   CLAIMED 1280×720 WebRTC frames (Unitree brochure transmission spec +
   real-dog WebRTC frames) — replaces "720p15 weak/example window."
   Fps UNKNOWN: 15 (EDU DDS multicast), ~30 (WebRTC→ROS republish,
   Pro review), 60 (FAQ ideal-conditions app transmission) are different
   paths. SIM: 2-frame confirm closure at 2.0 m/s closing = 0.27 m @15fps
   vs 0.07 m @60 — plan perception at **15 fps** until T4. FOV 120° vs
   100°×56° convention UNKNOWN, T4 tape target.
4. **Link loss → no progress, stays UNKNOWN.** Manual silent; one
   third-party EDU/ROS warning that lost/laggy link "may leave the robot
   moving." Command decay ≠ link-loss behaviour; do not infer. T8 hard
   gate stands.

## Proposed CLAIMS.md changes (coordinator applies)

### CLAIMED additions

| Claim | Source | Verify at |
|---|---|---|
| No native fallen flag/mode in SportModeState (mode 8 = recoveryStand command); governor `fallen` must be derived from rpy/body_height/mode, unknown ⇒ fault | Unitree `unitree_ros2` schema + dev-docs mirror, lane-b research §1.1 | T9 |
| Air has no foot-force sensors (EDU only); `foot_force[4]` field meaning on Air unknown, never a safety input | Unitree spec table via 2 compilations, §1.2 | T5 (log only) |
| BmsState over `rt/lf/lowstate` carries integer soc, current, cycle count, cell_vol[], NTC temps — cycle logging from T0 needs no manual count | IDL schema + WebRTC lowstate example + real-unit run, §2.1 | T6 |
| Dog auto-crouches within ~10 min of low-battery warning | Go2 manual, §2.2 | T6/T10 |
| WebRTC camera frames 1280×720 (replaces "720p15 weak") | Unitree brochure + real-dog frames, §3 | T4 |

### UNKNOWN rows to amend

- "Camera resolution/rate/latency" → resolution CLAIMED 720p; **fps
  UNKNOWN (15/30/60 by path — budget 15), FOV convention and
  glass-to-decision latency UNKNOWN**, T4.
- "Battery % reporting accuracy/rate" → channel CLAIMED (above);
  **accuracy, lf rate, cycle semantics, auto-crouch SOC vs 30%/15%
  UNKNOWN**, T6/T10.
- "Fall detection signal availability/reliability" → no native signal
  CLAIMED; **derived-detector thresholds + lf state rate UNKNOWN**, T5/T9.
- "Battery cycle life" → unchanged UNKNOWN, but note cycle count is
  CLAIMED-readable from T0.
- Link-loss row: unchanged UNKNOWN; add "manual silent; single
  third-party warning it may keep moving (EDU/ROS) — decay does not
  imply link-loss halt," T8.

### Corrections to earlier ledger text

- Hourly correction "derived signal (rpy/body_height/foot_force)":
  strike foot_force for Air (no sensors).
- CLAIMED row "Camera is 720p15 (weak…)": supersede with §3 table.

## Follow-ups for coordinator (not done here, out of lane scope)

- Real-adapter design: `fallen` producer = derived detector spec §1.3;
  until calibrated it must report unknown (governor faults — correct).
- Perception budgets: re-pin planning fps to 15 until T4 (cycle2/cycle4
  numbers used claimed Pi fps, not camera fps — check interaction).
- T6 protocol: add soc/current/cell_vol/cycle logging + auto-crouch SOC
  capture (stop at crouch or 10%, never drain to damage).
- T9 protocol: padded supervised tip-over logging rpy/body_height/mode.

# Lane B — intruder pipeline + night mode + voice commands

**SIM/MOCK ONLY. UNTESTED on hardware.** No camera, detector, depth,
lux sensor, microphone, ASR, speaker, headlamp, or IR illuminator is
wired or measured. Inputs are scripted detections / mock lux /
mock transcripts. Nothing bought, no root/flash, caps unchanged
(0.6 m/s, 0.8 rad/s, governor sole motion egress, D-001/D-002).

## Modules

- `patrol_os/intruder.py` — anonymous person tracklets + dock-frame
  zones (restricted/allowed/public) + armed windows → privacy-minimal
  events (`person_seen/confirmed`, `zone_restricted`, `loitering`,
  `approaching`, `person_left`, `blind`, `clock_invalid`,
  `disarmed_person`). Person position is an ESTIMATE (bbox bearing
  under an assumed FOV + range + pose), uncalibrated; unknown range
  = unknown zone, no escalation. Output is `none|alert|hold` only —
  never pursuit/approach. Blind/stale/flood/replay = hold.
- `patrol_os/night.py` — mock lux (hysteresis) + operator schedule
  (placeholder minutes, not astronomy) → day/dusk/night/unknown
  profile. Darker reading wins; unknown fails toward night. Night
  only slows (scale ≤1), expands person zones, lowers detector
  conf_min, quiets audible alerts (alert-level only), caps voice
  volume, requests light (mock request, no hardware). Manual
  override expires. `night_perception_policy()` builds a new policy;
  it never mutates a live one and never increases confirm frames
  (delaying a stop is the unsafe direction).
- `patrol_os/voice.py` — mock transcript → anyone-can-stop/hold
  Intent (source="voice", no token, no wake/session needed) or a
  short-lived confirmed `VoiceRequest` for the brain. Actuating
  commands need wake phrase + caller-asserted authenticated local
  session + confirmation turn. Voice never holds a motion token and
  never mints a governor Intent; `brain_intent_from_voice()` is the
  brain-side seam (token supplied by brain, result still passes
  every governor gate). Speed-up, pursuit/come/follow, safety
  override, and identity requests are refused; outside-grammar is
  ignored, not reinterpreted. Tricks limited to the governor
  whitelist {hello, stretch}.

## Privacy (binding, D-002)

- **No facial ID, no identity, no biometrics, no voiceprints.**
  Identity-ish detection labels are dropped on sight. Because of
  this the pipeline can never say "intruder identified" or "resident
  recognised" — strongest honest claim is "person in a restricted
  zone while armed", and a household member alerts identically.
- Events store zone name, coarse distance bucket, ephemeral track
  id, count, SIM label — no bbox, frame, image, exact range, or
  transcript. Voice log stores command kinds only. Tracklets expire;
  `purge()` drops all state. Local only; nothing leaves the
  companion computer in this design.

## Tests

`test_lane_b_intruder_night_voice.py` (50 tests): confirmation
false-positive guard, zone/armed/disarm/clock-invalid paths,
cooldown (events deduped, alert state persists), loiter, approach
hold, blind/flood/replay, bounded tracks/events, night hysteresis /
darker-wins / unknown-fails-night / expiring override / slow-only,
voice anyone-stop / wake+session+confirm / refusals / replay /
brain-conversion gates, governor integration (voice stop accepted,
forged voice move rejected even with token, intruder hold accepted,
caps pinned 0.6/0.8/20 Hz).

## UNKNOWN / not claimed

Real detector accuracy/FP rate at day or night, real FOV/range/pose
projection into zones, lux thresholds, ASR accuracy/wake-word
performance, speaker/light hardware, alert delivery to a phone, and
any behaviour on a real Go2 Air. All require hardware gates
(T0–T11) plus recorded enable before any real use. Unattended guard
duty is not claimed.

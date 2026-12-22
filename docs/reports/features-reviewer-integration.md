# Feature lanes A–D integration + reviewer red-team (2026-12-21)

**SIM/MOCK ONLY. Nothing proven on a real Go2 Air; Android stub not
phone-tested. No spend, no root/flash, caps 0.6 m/s / 0.8 rad/s,
governor sole motion egress, `RealWebRTCAdapter` refuses motion.**

Lanes integrated: A route planner/scheduler + battery-aware +
Columbia weather gate (`patrol_os/planner.py`, 31 tests) · B intruder
pipeline + night mode + voice (`intruder.py`/`night.py`/`voice.py`,
50 tests, `docs/LANE-B-INTRUDER-NIGHT-VOICE.md`) · C event
timeline/report + 5 sim scenarios (`timeline.py`/`scenarios.py`,
26 tests) · D dashboard v2 + Android companion stub (9 tests).
Reviewer suite: `test_reviewer_features.py` (10 tests).
Suite: `tools/count_tests.py` = **1095 total** (root 965 + tools 80 +
hardware 28 + bench 22), all green at integration (full discover,
all four suites). 969 (continue integration) is superseded.

## Low-battery return reserve — decision D-007 (implemented)

Lane C found: planner return trigger == governor floor == 30%, so a
return leg starting at the threshold could never move. Consistent
safe margin implemented, governor NOT weakened (no corridor
exception):

- Governor hard floor unchanged: blocks patrol motion ≤30%, sit ≤15%.
- Planner return trigger `RETURN_PCT` 30% → **40%** (10 pts above
  floor for the dock leg); projected dock-arrival reserve
  `RESERVE_PCT` = **35%** (5 pts above floor).
- Unsafe configs refused: `BatteryBehavior(return_pct<=30)` and
  `RoutePlanner(reserve_pct<=30)` raise `ValueError`.
- At/below the floor, planner/scheduler/mid-patrol assessment say
  **sit/retrieval**, not a return leg with a speed scale.
- `low_battery` scenario rewritten: return requested at 39.975%,
  133 Moves after the request inside the 40→30 window, governor
  still blocks at the floor because the arbitrary sim drain
  (1.5%/sim-s) outruns the return. Margin buys a window, not
  arrival; real dock-leg cost/gauge UNKNOWN until T10/T11.
- Dashboard + Android battery panels updated to
  return ≤40% / governor floor 30% / sit ≤15%; dashboard
  re-screenshot-checked desktop+mobile; APK rebuilt (below).

## Reviewer breaks found + fixed (regression-pinned)

1. Planner planned "patrol" at 31% ending ~30.7% (into the floor);
   reserve configurable below the floor. Fixed by D-007 above.
2. Weather gate fail-open: `wet_ground="yes"` and unknown WMO code
   999 read as clear; Open-Meteo float rain code 61.0 was dropped
   to "no code" and malformed gust vanished into "absent". All now
   hold; parser marks present-but-malformed fields so the gate
   holds, and parses `precipitation_probability`.
3. Intruder `observe(pose=object())` raised `AttributeError`
   despite the never-raises contract. Malformed pose is now
   blind/hold. Armed-window init types validated.
4. Voice "wait do it" confirmed a pending patrol (hold word was
   skipped when a confirm word was present). Hold now beats
   confirm in the same utterance.
5. Night policy factory passed `confirm_frames=99` through,
   delaying the night stop. Capped at the day default (2); faster
   (1) still allowed.
6. `patrol_os/__init__.py` did not export Lane C timeline or the
   battery constants; now exported (`scenarios` deliberately not
   re-exported so `python3 -m patrol_os.scenarios` stays clean).
7. `android/tools/` local toolchain symlinks (absolute paths) were
   not gitignored; now ignored, with keystore/password/build.

Checked, no break: timeline secret redaction (token/password/Bearer
in data/facts redacted), intruder/voice/night emit no actuating
intent or token, dashboard network-silent (CSP `connect-src
'none'`, no fetch), Android zero permissions (no INTERNET),
caps/adapter pins.

Residuals (honest): weather optional fields absent (wet-ground,
lightning, gust, precip-probability) still pass — operator/sensor
must assert them; energy coefficients and 40/35 thresholds are SIM
placeholders uncalibrated on any Air (T10/T11); intruder close-
approach hold does not fire while disarmed/clock-invalid (separate
PerceptionPolicy stop path is primary); no live weather fetch,
camera, detector, ASR, lux, or speaker wired anywhere.

## Android APK + dashboard

- APK rebuilt after the battery-text change:
  `android/build/patrol.apk` = `~/workspace/your_files/xyqen-patrol.apk`,
  84,279 B, sha256
  `7906d026012cd00790e62dc726351bd23b284543f0d2cc85dfb25061093994c3`,
  v2/v3 signature verifies, `aapt2 dump permissions` = package line
  only (zero permissions). **Not phone-tested.**
- Dashboard v2 (`dashboard/index.html`, true-black, every card
  MOCK-badged, REAL locked): `dashboard/shot-v2-desktop.png`
  (1400×2400) + `shot-v2-mobile.png` (412×3400) re-shot headless
  after the D-007 text change and viewed; battery labels readable,
  no clipping.

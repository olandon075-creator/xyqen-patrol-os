# Lane A — route planner/scheduler + battery-aware + Columbia weather gate

Date: 2026-12-21. **SIM-ONLY, UNTESTED on a real Go2 Air.** No spend,
no root/flash, no commit (coordinator integrates).

## Files

- `patrol_os/planner.py` (new) — pure decision logic. Holds no
  adapter, emits no Intent, no network: returns plans/decisions for a
  caller to feed RouteFollower -> BodyD -> Governor (sole egress).
  Caps imported from governor (`MAX_SPEED` 0.6 / `MAX_TURN` 0.8),
  cruise/turn clamped to them, never redefined.
- `test_lane_a_planner.py` (new) — 31 tests.
- `patrol_os/__init__.py` — planner exports appended (other lanes'
  exports are in the same file; coordinator merges).

## What it does

- **RoutePlanner**: waypoint ordering (`nearest` greedy NN /
  `given` / `priority`), legs incl. always-costed return-to-dock,
  distance/duration (travel + dwell + turns), max-leg cap, geofence
  check on whole segments with 0.4 m margin (concave-safe: a leg
  whose endpoints are inside but which crosses an L-fence notch is
  infeasible). Infeasible geometry is reported, never routed around
  (no obstacle map here; governor gate owns obstacles).
- **Battery-aware**: unknown/implausible battery -> sit; <=15% sit,
  <=30% return (existing `behaviors` thresholds); a patrol plan must
  project ending >= reserve (default 30%) *after* the dock leg, else
  `shorten=True` drops lowest-priority/farthest waypoints (reported
  in `dropped`) and dropping to nothing is `return`, never an empty
  patrol. Cruise derates by charge (<=50% x0.75, <=30% x0.6).
  `assess_mid_patrol` -> patrol/return/sit from remaining + dock-leg
  cost. Energy coefficients (0.08 %/m, 0.8 %/dwell-min, 0.05 %/rad)
  are **ESTIMATE placeholders, uncalibrated** — calibrate T10/T11.
- **WeatherGate (Columbia, SC)**: manual limits from
  `docs/research/gaps-phase5.md` (CLAIMED): hold outside 5-35 C, any
  precipitation, wet ground, WMO precip/thunder codes; heat caution
  (derate x0.6) >=32 C because normal Columbia July afternoons hit
  the ceiling. SIM-placeholder thresholds: lightning <16 km hold,
  gust >=40 hold / >=30 caution, precip probability >=70% hold /
  >=40% caution, stale >30 min / future / missing temp-or-precip
  hold (fail-closed). `parse_open_meteo_current` reshapes a caller-
  fetched Open-Meteo `current` block (no network/key in module);
  `first_clear_window` scans forecast hours.
- **PatrolScheduler**: duty window (existing `DutyCycleScheduler`,
  latched battery hysteresis) + battery + weather + route + 30-min
  cooldown. Priority sit > battery-return > weather > rest > patrol.
  Bad weather docked -> `weather_hold`; mid-patrol rain/temp/gust ->
  `return`, thunderstorm/lightning -> `sit` (operator retrieves).
  Weather caution derates planned cruise.

## Residuals / honest limits

- Wet-ground unknown (`None`, e.g. Open-Meteo-only feed) does not
  hold; operator/sensor must assert `wet_ground=True` after rain.
  Same for optional lightning/gust/probability fields: present-but-
  bad holds, absent passes. Core temp/precip/age are required.
- No live weather fetch wired (by design: caller fetches; wiring a
  fetcher into bodyd/dashboard is a coordinator decision).
- Energy/weather-placeholder numbers are not measured on any Air;
  plan `source`/`reasons` say SIM estimate.
- Full root suite at lane finish: 1 pre-existing failure NOT from
  this lane — `test_reviewer_cycle5...test_perception_watchdog_wired_b1`
  now sees parallel lanes' `night.py`/`scenarios.py` alongside
  `bodyd.py`. Coordinator: update that pin or scope the watchdog.
  Lane tests: 31/31 green.


## Integration update (2026-12-21, D-007)

Battery thresholds superseded at integration: return trigger
40% (was ≤30%), dock-arrival reserve 35%, governor floor 30%
unchanged; at/below floor = sit. Weather malformed-input
fail-opens fixed. See `features-reviewer-integration.md`.

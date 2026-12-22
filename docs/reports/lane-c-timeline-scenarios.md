# Lane C — event timeline/report generator + sim scenarios (2026-12-21)

**SIM/MOCK ONLY — UNTESTED on a real Go2 Air; no robot was commanded.**
Nothing here is a hardware claim. Caps (0.6 m/s / 0.8 rad/s, 20 Hz)
and `RealWebRTCAdapter` (refuses all motion) are unchanged; scenarios
drive the real BodyD → Governor → `MockAdapter` stack in-process.

## What was added

- `patrol_os/timeline.py` — `EventTimeline` + report generator
  (`build_report`/`generate_report` → `PatrolReport` with
  `render_text()` / `render_markdown()` / `to_json()`).
  - Bounded retention with counted evictions; out-of-order and
    unknown-time events counted, unknown-time sorted last (never
    invented times).
  - Ingests governor audit entries (per-tick intent/Move rows skipped
    by default and counted; malformed entries become visible warn
    events, never crashes) and governor alerts; timelines merge
    without dedupe (repeats are evidence).
  - Secret-safe: detail/source/data/facts go through `redact.py`,
    secret-named data keys are dropped to `<redacted>`, arbitrary
    objects are never `repr()`'d (type name only), data is
    depth/size bounded.
  - Summary checks recorded velocities (incl. scenario
    `motion-peaks`) against the governor caps and counts violations.
  - Every rendering carries the SIM label header + footer; the label
    is not caller-controlled. No identity fields exist (D-002).
- `patrol_os/scenarios.py` — five deterministic 20 Hz scenarios, each
  returning `ScenarioResult` (outcome, sim `expectation_met`, metrics,
  timeline, report). Tokens are generated per run, used in-process
  only, never recorded.
  - Run: `python3 -m patrol_os.scenarios [--all|NAME]
    [--format text|markdown|json] [--seed N]` (exit 1 if any sim
    expectation is unmet).
- `test_timeline_scenarios.py` — 26 tests.
- One existing pin updated: `test_reviewer_cycle5.py`
  `test_perception_watchdog_wired_b1` source-scan now allowlists
  `scenarios.py` (SIM-only scripted producer) and lane B's
  `night.py` (policy factory, substring match) alongside `bodyd.py`,
  with the justification in the test. Still no camera/model producer
  in production code. Full root suite before this pin update:
  955 tests, that 1 failure; after: see coordinator re-run.

## Scenario results (seed 7, sim numbers only)

| Scenario | Outcome | Sim-s | Moves | Timeline events | Audit |
|---|---|---|---|---|---|
| `yard_patrol` | route-complete (4 wp, 3 tag fixes, graded stop → Damp) | 36.5 | 678 | 19 | 1363 entries, chain OK |
| `intruder` | intruder-stop-then-resumed (0 Moves during confirmed stop; route then completed) | 41.85 | 683 | 36 | 1880, OK |
| `rain_abort` | aborted-rain-simulated-signal (0 Moves after signal, no auto-resume on clear) | 14.0 | 100 | 14 | 207, OK |
| `low_battery` | battery-low-stop-return-blocked-by-governor-floor (see gap below) | 10.75 | 134 | 17 | 276, OK |
| `link_loss` | link-lost-held-ack-resumed (0 Moves while down/held; ack + re-stand before resume) | 16.7 | 162 | 29 | 438, OK |

All five: final state IDLE, cap violations 0, peak speed 0.4 m/s
(follower cruise), peak turn ≤ 0.8 rad/s.

Injected signals are labelled as injected in every report: intruder =
scripted `Detection` at 1.0 m (no camera, count/zone only); rain =
external-input stub (**no rain sensor exists in this repo**); battery
drain = arbitrary 1.5 %/sim-s (not a measured pack curve); link loss =
mock `connected` flag (real halt/link-loss behaviour UNMEASURED, T8).

## Finding: low-battery return cannot start at the threshold

`BatteryBehavior` (planner) requests return-to-dock at ≤30 %, and the
governor (enforcer) blocks patrol motion at ≤30 %
(`battery_return_pct`). A return leg that starts at the threshold
therefore cannot move: the scenario shows return requested at
t=6.70 s (29.9 %) and the governor graded-stopping the dog in the same
tick; no Move was ever emitted at ≤30 % (min battery at Move > 30 %).
This is recorded in the scenario outcome/report, not papered over.
**Decision needed before any real use:** reserve margin (planner
returns well above the floor, e.g. 40 %) and/or a governor
return-corridor exception. No policy was changed in this lane.

## Not done / integration notes for coordinator

- Shared docs (`STATUS.md`, `CLAIMS.md`, `INDEX.md`, README) and
  `patrol_os/__init__.py` were deliberately not edited (concurrent
  lanes); coordinator to add index/claims lines and re-run
  `tools/count_tests.py` (D-006) on merge. This lane adds 26 tests.
- Concurrent lane B `patrol_os/intruder.py` appeared during this work;
  the intruder scenario uses `PerceptionPolicy` directly and does not
  depend on it. Coordinator may want the scenario to drive lane B's
  module once it lands.
- UNKNOWN, unchanged: real drift/voxel rate/latency, detector
  fps/range/false positives, rain detection/IP rating/wet traction,
  pack drain/gauge accuracy, link-loss halt behaviour — all T0–T11.


## Integration update (2026-12-21, D-007)

The low-battery finding below was decided at integration:
reserve margin implemented (trigger 40% > reserve 35% >
governor floor 30%, no corridor exception), scenario rewritten
to `battery-return-triggered-above-governor-floor`. The table
and finding above are the pre-decision lane record. See
`features-reviewer-integration.md`.

# Drone team reviewer fixes — 2026-12-21

SIM/MOCK ONLY. UNTESTED on any aircraft. No drone bought, connected,
or flown; `RealDJIAdapter` still refuses every flight call. This round
fixed the adversarial reviewer breaks in `test_reviewer_drone_team.py`
(35 tests: 31 failures + 3 errors before, 1 held pin) without editing
that file or weakening its pins.

Result:

```
python3 -m unittest test_reviewer_drone_team test_drone_team test_lane_d_drone_team
Ran 101 tests — OK
```

Also green: `test_cycle3_dashboard test_lane_d_dashboard_android
test_ws6_security` (59 tests). Dashboard inline JS passes
`node --check`; the panel was not re-screenshot-checked this round.

## What was broken and the fix

### Adapter egress (`patrol_os/drone_team.py`, `DroneGovernor._execute`)
- Adapter error returns (`-1`, `False`, any non-`None`/`True`/numeric-0)
  are now refusals, not success. Exceptions remain refusals, no retry.
- Actuating kinds cross-check adapter state: disconnected/malformed
  adapter state refuses takeoff/goto/hover/orbit. Takeoff additionally
  refuses when the adapter reports airborne or a position >5 m from
  context. Anyone-safe stop and failsafe commands are still attempted
  regardless of state disagreement (a stop must not be blocked).

### Caps, trajectory, VLOS
- Hard caps survive config mutation: `max_alt_m` / `max_speed_mps` /
  `max_climb_mps` are properties that clamp to the hard cap
  (120 m / 15 m/s / 5 m/s); malformed mutation fails closed to 0.
  Same clamping in `TeamPlanner` (incl. dog speed ≤0.6) and track TTL.
- Zero/negative speed with a commanded displacement is refused (no
  teleport). The climb cap bounds the trajectory: `climb_mps=0` with
  an altitude change refuses, unspecified climb defaults to the cap,
  and a leg whose altitude change over its travel distance at the
  commanded speed needs more than the climb cap refuses.
- VLOS is a distance bound, not just a boolean: `MAX_VLOS_M = 500`
  operator→target (or farthest orbit-ring point); unknown operator
  position fails closed for takeoff/goto/orbit. A recovery goto back
  toward the operator/fence is not blocked by the current position.

### Deconfliction is path-based
- Goto segments are checked at closest approach to dog/operator with
  altitude interpolated along the segment; descending segments within
  the no-descent radius of the dog refuse even if the target is clear.
- Orbit rings are analytic: ring distance `|centre distance − radius|`
  catches a dog on the ring between sample points, and ring-in-fence
  is disk containment (centre farther than radius+margin from every
  fence edge), not 16 samples.
- Low hover over the dog/operator exits via failsafe, not plain Hover.
- Explicit RTH into an occupied/unknown home (home_clear not
  explicitly True, dog/operator on the pad, unknown positions) or over
  people holds position with an alert instead of plain RTH;
  `home_clear=False` with link ok still refuses (operator clears it).
- A goto from outside the fence back inside is a recovery leg and is
  allowed (target provably inside with margin; all other checks apply).

### Failsafe precedence
- Stale telemetry no longer masks link loss / critical battery:
  thunder → link loss → battery failsafes run first, for every kind
  including explicit hold/rth/land.
- Explicit land on the dog / RTH with home not clear under link loss
  gets the failsafe alternate (RTH or land-in-place), never a bare
  refusal with no command.
- Thunder always lands now and never transits home, including over
  people and for explicit hold/RTH. Weather-hold airborne (hover
  included) is a failsafe, not a refusal.
- Gate closing mid-flight (attestation expiry, nightfall) refuses the
  intent (`allowed=False`) but still commands a hold so prior motion
  does not simply continue.
- Explicit RTH runs the same energy/GPS/fence decision as link loss
  (`decide_link_loss`): insufficient energy lands instead of RTH.
- Failsafe home/land-site table: base RTH + occupied home → land in
  place if the site is usable, else hold while energy allows, else
  land at critical battery; base land + blocked site → RTH only if
  home is provably clear and energy provably suffices.

### Malformed input never crashes
- `decide_link_loss` with malformed home/fence/thresholds lands.
- `DroneGovernor(home=...)` malformed raises `ValueError` (strict
  pair parsing, no `TypeError`/`IndexError` leak).
- `submit()` catches faults from raising context/intent properties
  and fails closed as a refusal.
- Unknown/malformed weather-gate action or scale fails closed
  (hold commanded airborne, intent refused), never treated as clear.

### Planner and handoff
- Scout feasibility is path-based: route segments and consecutive
  drone-task segments must stay in the fence (concave-safe), and
  orbit rings must stay in the fence — centre-inside is not enough.
  Detection/alert overwatch orbits get the same ring check.
- Identity synonyms rejected: detection/alert events may carry only
  allowlisted fields (`x, y, confidence, t, track_id`); any other key
  (`face_embedding`, `gait_id`, `person_name`, …) rejects the event.
- Zero standoff impossible: `dog_standoff_m < 3` raises at
  construction; mutation clamps to the 3 m floor.
- Track TTL cannot be forever: `ttl_s > 300` raises at construction
  (store and direct track), mutation clamps to 300 s.
- Handoff ping-pong no longer double-decays: decay is computed from
  `base_confidence` at update time + the original clock, so handing
  back at the same instant recomputes the same effective confidence.
  The clock still never resets on handoff.

### Dashboard and docs claims
- Panel limits now mirror governor defaults: 60 m AGL, 8 m/s,
  link-loss after 3 s; altitude gauge cap 60 m.
- Scout loop geometry shrunk to a 48 m perimeter per 10 s lap and the
  displayed speed is the true 4.8 m/s (was 104 m/10 s = 10.4 m/s
  shown as 4.2, above the panel's own cap). House schematic moved so
  the loop does not cross it.
- `docs/DRONE-TEAM.md` no longer describes the governor as future
  work or the regulations section as unfilled; it states the built
  SIM governor, its defaults/hard caps, the 500 m VLOS bound, and
  that attestations are presence/freshness checks only.

## Test-pin changes (reviewer file untouched)

- `test_lane_d_drone_team.py`: superseded pins updated — panel limits
  30 m/5 m/s/5 s → 60 m/8 m/s/3 s, gauge cap 30 → 60 m, and the
  model/price/regs TODO-placeholder test replaced with a filled-
  research test (research lanes landed 2026-12-21). All other static
  pins (MOCK/SIM badges, network-silent, no token, dog caps, no
  pursuit, face recognition never) unchanged.
- `test_drone_team.py`: one scenario-isolation fix — the night-gate
  test reused a governor whose mock was already airborne for a second
  takeoff; with adapter-state cross-check that is now correctly
  refused, so the second takeoff uses a fresh governor. The assertion
  itself is unchanged.

## Caveats

- All values (500 m VLOS, 300 s TTL cap, 3 m standoff floor, energy
  estimate, weather thresholds) are SIM policy placeholders, not
  validated flight limits. Real limits come from the chosen
  airframe's manual, measured behaviour, and Part 107 / RPIC review.
- The mock adapter still sets pose instantly on goto/orbit; the
  governor now refuses trajectories that would require teleporting
  or exceeding the climb cap, but no flight dynamics are simulated.
- No commit made, per task instruction.

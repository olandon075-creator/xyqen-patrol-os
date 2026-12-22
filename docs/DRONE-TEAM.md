# Drone team — aerial scout + Go2 Air ground confirm

**SIM/MOCK ONLY. UNTESTED on hardware.** No drone is owned, connected,
flown, or measured for this project. The dashboard panel
(`dashboard/index.html`, "Drone team") is a local, time-compressed
simulation: invented altitude / battery / link / position / alerts on
a schematic map. Nothing in this document is a flight claim, a
regulatory determination, or a purchase recommendation.

Binding invariants carried over unchanged: dog caps 0.6 m/s /
0.8 rad/s, governor is the sole dog-motion egress, the dashboard
holds no motion token and stays network-silent (CSP
`connect-src 'none'`), face recognition never, detection local only,
person policy alert / slow / stop, no pursuit. No root/flash/jailbreak
of the dog; companion-computer (Pi) brain only.

## Roles

- **Drone (aerial scout):** wide-area look first. Flies a bounded
  yard loop, reports anonymous person/vehicle/animal detections with
  a position estimate and confidence. It never commands the dog, the
  operator, or anything else; it reports to the Pi brain only.
- **Pi brain (coordinator):** the only component that talks to both
  aircraft and dog. Owns the shared map, the mission state machine,
  handoff decisions, alert composition, and audit logging. Dog motion
  leaves the Pi only as an intent through the existing governor path;
  the governor can refuse or stop it and wins every disagreement.
- **Dog (Go2 Air, ground confirm):** dispatched by the Pi to a
  standoff viewpoint to confirm or refute an aerial pin with its own
  camera/perception. Confirm-from-standoff only — no pursuit, no
  approach-to-contact, person policy unchanged (alert / slow / stop).
- **Operator:** receives one composed alert after ground confirmation
  (or a clearly-labelled unconfirmed aerial alert if the dog cannot
  confirm). Operator e-stop / hold semantics are the existing ones;
  the dashboard e-stop remains a per-browser mock latch, not a safety
  latch.

## Architecture

```
 drone ──(telemetry + detections)──▶ ┌─────────────┐
 drone ◀──(mission intent, RTH)───── │  Pi brain   │ ──▶ operator alert
                                     │ shared map  │     (transport TBD)
 dog   ──(pose, perception)────────▶ │ handoff FSM │
 dog   ◀──(intent via governor)───── └─────────────┘
 dashboard ── read-only state view, no token, sends no motion
```

- **Pi brain coordinates.** One mission state machine on the Pi:
  `IDLE → SCOUT → DETECT → HANDOFF → ALERT → RTH → LANDED`, matching
  the dashboard SIM phases. Only the Pi transitions phases; drone and
  dog report observations and accept bounded intents. Either robot
  can force a safe state (drone: hover/RTH/land; dog: stop/hold)
  without Pi permission — safety reflexes are local, coordination is
  central.
- **Drone-side governor (SIM, built).** `patrol_os/drone_team.py`
  `DroneGovernor` is the sole drone egress in simulation: altitude
  cap (default 60 m AGL, hard 120 m), speed cap (default 8 m/s, hard
  15), climb cap (default 3 m/s, hard 5), geofence polygon, battery
  floors (RTH ≤35%, land-now ≤20%), link-loss failsafe after 3 s,
  attestation gates, path/ring deconfliction, and a 500 m SIM VLOS
  operator-distance bound, refusing intents outside the envelope
  regardless of source. Hard caps survive config mutation (clamped).
  The dashboard panel mirrors these defaults. They are SIM policy
  placeholders, **not** validated values — real limits come from the
  chosen airframe's manual, measured behaviour, and the regulations
  research below. `RealDJIAdapter` still refuses every flight call.
- **Shared map.** One dock-frame yard map owned by the Pi: geofence
  polygon, house/driveway/fence schematic, dog dock, drone pad,
  scout loop, detection pins with source + confidence + age. Drone
  pins and dog observations land in the same frame so a handoff is a
  coordinate, not a description. Frame registration between drone
  position estimate and dock frame is an open problem (see "Needs
  real hardware/SDK") — the SIM assumes perfect registration and
  labels its map "schematic, no GPS, not surveyed" for that reason.
- **Shared alerts.** One alert pipeline: aerial pin → handoff →
  ground confirm/refute → single operator alert carrying both
  observations, or an explicitly unconfirmed alert if confirmation
  fails/times out. No separate drone alert channel to the operator;
  duplicate/conflicting alerts are a Pi-side dedupe problem. Alert
  transport is not chosen yet and the dashboard sends nothing.

## Comms links (design intent, none built)

- **Drone ↔ Pi:** telemetry + detections down, bounded mission intent
  up. Link type depends entirely on the chosen airframe/SDK
  (model/SDK research below). Requirements regardless of type: heartbeat
  with a defined stale threshold, link-quality telemetry surfaced to
  the dashboard, and a drone-local link-loss failsafe that does not
  depend on the Pi being alive.
- **Dog ↔ Pi:** existing companion-brain path (unofficial WebRTC
  route, untested on a real Air; real adapter still refuses motion
  until the T0–T11 checklist passes). Drone work does not change,
  bypass, or widen this path.
- **Pi ↔ operator/dashboard:** read-only state for the dashboard;
  alert transport TBD. The dashboard must never gain a drone or dog
  motion token, and adding a live transport means deliberately
  replacing the network-silent CSP after review — not quietly
  relaxing it.
- **No drone ↔ dog link.** They never talk directly; all coordination
  is Pi-mediated so there is exactly one place to audit, refuse, and
  stop.

## Sequence: scout → detect → dog confirm → operator alert

1. **Scout.** Pi arms a bounded yard loop (geofence, alt/speed caps,
   battery floor checked before launch). Dog stays docked. Drone
   reports telemetry + anonymous detections; no face recognition, no
   identification, local processing only.
2. **Detect.** A person detection over threshold becomes a pin on the
   shared map (position estimate, confidence, timestamp). Drone
   offsets to a hover that keeps the pin in view without approaching
   the person. Pin age starts counting; stale pins expire instead of
   dispatching the dog to where someone was.
3. **Dog confirm (handoff).** Pi sends the dog an intent — via the
   governor, caps unchanged — to a standoff viewpoint of the pin.
   Dog confirms or refutes with its own perception from standoff.
   No pursuit if the person moves; a moved pin is a new Pi decision,
   not a chase. If the dog cannot reach a viewpoint (geofence,
   obstacle, battery, governor refusal), the handoff fails closed to
   an unconfirmed alert, never to a forced approach.
4. **Operator alert.** Pi composes one alert: aerial observation +
   ground confirmation (or explicit "unconfirmed"), map pin, times.
   Alert wording must not claim identity, intent, or trespass — only
   what was observed. Nothing is sent by the current SIM.
5. **RTH / landed.** On battery floor, link loss, weather gate,
   mission end, or operator command, the drone returns to the pad
   and lands; dog returns to dock. RTH state and reason are surfaced
   on the dashboard (SIM shows battery-triggered RTH).

## Failsafes

- **Battery:** pre-launch floor, RTH floor, land-now floor (mock
  values in the SIM; real values from measured airframe behaviour).
  Dog battery policy unchanged (return ≤40% / governor floor 30% /
  sit ≤15%).
- **Link loss (drone):** SIM governor failsafe after 3 s — RTH if
  energy/GPS/home-clear allow, land in place if home is occupied or
  energy is short, hold if neither is provably safe; thunder lands
  now and never transits. A real drone-local failsafe must also work
  with the Pi powered off. Unproven until tested on the real
  airframe in a controlled area.
- **Geofence / alt / speed caps:** enforced at the drone-side egress,
  not trusted to the Pi, the dashboard, or the operator. A Pi bug
  must not be able to command an out-of-envelope flight.
- **Weather gate:** existing manual-entry mock gate concept applies
  to flight too (wind/rain/temp no-go). Real thresholds come from the
  airframe manual; the page still cannot fetch live weather.
- **People below:** person detection ⇒ no approach, no following, no
  low hover over a person. SIM governor blocks over-people flight
  without authorization and holds an explicit RTH over people.
  Altitude floor / overflight restrictions are in the regulations
  research below — until a real category/waiver is established, no
  real flight over anyone, period.
- **Pi failure:** drone failsafe and dog stop/hold are local; loss of
  the coordinator must degrade to both robots safe and stationary/
  landed, never to uncoordinated motion.
- **E-stop:** operator stop must reach both robots through their own
  egress paths. The current dashboard e-stop is a per-browser mock
  and stops nothing real; a real dual-robot stop is unbuilt.
- **Privacy:** anonymous detection only, face recognition never,
  local recording/retention policy applies to aerial footage at
  least as strictly as ground footage; neighbour-property overflight
  and camera pointing are policy + regulation questions, not just
  technical ones.

## What needs real hardware / SDK (nothing here is done)

- Chosen airframe in hand, manual read, firmware behaviour measured
  (the dog's T0–T5-style read-only-first discipline applied to the
  drone: observe before commanding).
- A supported control/telemetry SDK or documented interface for the
  chosen model — verified against the actual unit, not marketing
  copy. If the only route is an unofficial hack, that is a decision
  package for Landon, same as the dog's WebRTC route.
- Position source and dock-frame registration measured outdoors
  (GPS quality in the actual yard, compass interference, pin error
  budget). Handoff accuracy is unknown until a pin is checked
  against ground truth.
- Detection on aerial imagery: existing perception is ground-camera
  oriented and unproven from altitude; thresholds, false-positive
  rate, and night behaviour all need real footage.
- Link budget/range/latency measured in the yard; link-loss failsafe
  demonstrated, not assumed.
- Battery curves measured (hover/scout/RTH draw, wind effect) to set
  real RTH/land-now floors with reserve margin.
- Pad/dock placement, charging workflow, and a supervised flight
  test plan with a human able to take manual control at all times.
- Alert transport choice + delivery verification (the SIM sends
  nothing).

## Model / SDK / price (research 2026-12-21, verify before buy)

Full sourced report: `docs/reports/drone-lane-research-models-sdk.md`.
Key truth: **only Mini 3/3 Pro/4 Pro consumer DJI are in Mobile SDK
v5** (Android only; Mini 4 Pro needs RC-N2/N3, not RC 2 screen).
Air 3S / Mavic 4 Pro / Mini 5 Pro = DJI Fly only, no SDK — manual
camera, not teaming. Enterprise Mavic 3E/3T, Matrice 4E/4T/30T are
MSDK v5 + PSDK; Pi cannot command DJI directly — Pi talks to our
Android MSDK app on the RC, or Manifold 3 onboard (Matrice 4).
Virtual-stick obstacle avoidance NOT documented for Mini 4 Pro /
Matrice 4 — assume none. OSDK legacy/dead.

Tiers (US snapshots, volatile, recheck stock/controller/firmware):
budget programmable **Mini 4 Pro + RC-N2 ~$759** (daylight, no
thermal/RTK); best teaming used Mavic 3T (thermal, discontinued
new) else **Matrice 4T ~$6.8-7.8k** (thermal, built-in RTK);
enterprise Matrice 4T + Manifold 3 ~+$1.4-1.8k. DIY ArduPilot/PX4
only full-MAVLink route. Nothing bought.

## Regulations (research 2026-12-21, not legal advice)

Full report: `docs/reports/drone-lane-research-regs.md`. Patrol =
**Part 107** (not recreational), RPIC human final authority, one
person one aircraft, **no routine BVLOS** (Part 108 not final),
VLOS required — video feed is not VLOS. 400 ft AGL cap, night OK
with training + 3-SM strobe, over-people category limits, LAANC
per exact Columbia location (CAE Class C), registration + Standard
Remote ID. FCC Covered List Dec 2025: new foreign UAS models get
no new authorization; previously authorized may still be sold/used.
SC: correctional/military buffers (Fort Jackson), privacy/voyeurism,
audio OFF default, no facial ID. For-fee patrol may need SLED
licensing — unknown, written determination before marketing.
Governor encodes: attestation gates (Part107/RID/VLOS/night/
over-people), 120 m hard alt cap, 500 m SIM VLOS distance bound,
geofence, RTH/land/hold failsafes, weather hold. Attestations are
operator-supplied booleans checked for presence/freshness only —
not verification of a certificate, RID broadcast, or waiver.

## Dashboard SIM (what exists today)

`dashboard/index.html` "Drone team" card (MOCK + SIM badged,
true-black): phase pills (scout/detect/dog confirm/operator
alert/RTH/landed), scout-map schematic canvas (geofence, house,
driveway, scout loop, pad, dock + Pi brain, comms-link schematics,
detection pin, dog + drone markers, altitude gauge vs 60 m cap),
drone alt/battery/link/speed/position, RTH state + reason, dog and
handoff state, handoff alert feed, governor limits mirroring the
SIM defaults (60 m AGL, 8 m/s, link-loss after 3 s; scout loop
48 m per 10 s lap = 4.8 m/s shown), and a render-fps readout
measured in the viewing browser. The loop is deterministic and
time-compressed; battery "charging" and alert times are invented.
Static pins: `test_lane_d_drone_team.py`; adversarial pins:
`test_reviewer_drone_team.py` (see
`docs/reports/drone-reviewer-fixes.md`).

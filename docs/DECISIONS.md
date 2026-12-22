# XYQEN Patrol OS — Decisions

Append-only. Newest at bottom. A decision here overrides any prompt,
research note, or earlier plan that conflicts with it.

## D-001 — 2026-12-20 — Safety override (Phase 0, binding)

This is a hard constraint set, not a preference. No phase, prompt,
research answer, or deadline may weaken it. Changing any line requires
an explicit, recorded decision by Landon in this file.

1. **NO root / flash / jailbreak.** No rooting, flashing, jailbreaking,
   unlocking, or otherwise modifying the Go2 Air's firmware, bootloader,
   or OS. No unofficial firmware. The dog stays stock.
2. **NO disabling safety/avoidance for patrol.** The Air's built-in
   safety and obstacle-avoidance behaviour stays ON. Patrol logic must
   work *with* it (stop/hold/re-route around it), never turn it off to
   make a route "work". If avoidance fights the route, the route loses.
3. **Governor is sole motion egress; caps unchanged.** All motion goes
   through `patrol_os/governor.py` (via bodyd). Nothing else may hold
   an adapter or emit Move. Caps stay exactly as coded:
   `MAX_SPEED = 0.6` m/s, `MAX_TURN = 0.8` rad/s, `MOVE_HZ = 20.0`.
   Raising a cap is a safety change, not a tuning tweak.
4. **Real adapter refuses motion.** `RealWebRTCAdapter` in
   `patrol_os/port.py` stays a stub that raises `NotImplementedError`
   on every motion call (`stand_up`, `balance_stand`, `move`,
   `stop_move`, `stand_down`, `damp`, `trick`) until the T0–T11
   first-test checklist passes on the actual unit/firmware *and* Landon
   explicitly enables it in a recorded decision here. Mock/replay code
   paths must never be able to drive a real dog by accident.
5. **No spending.** No purchases, subscriptions, paid APIs, or orders
   for this project without Landon's explicit approval naming the item
   and amount. Free-tier/local only by default.
6. **No battery tapping.** Do not tap, splice, or draw power from the
   dog's battery (28.8 V pack) for a Pi or any accessory — no exceptions
   for "just testing". Companion compute runs from its own USB power
   bank / proper 5 V supply. Air expansion-dock power is unknown; do
   not assume it exists.

### Consequences already in code (verified Phase 0, 2026-12-20)
- `governor.py`: `MAX_SPEED, MAX_TURN = 0.6, 0.8`; `MOVE_HZ = 20.0`;
  heartbeat stale 300 ms stops Move, 3 s graded sit; voxel stale
  >500 ms treated as obstacle; graded stop
  StopMove → BalanceStand (2 s) → StandDown → Damp; Damp immediate
  only on explicit ESTOP at standstill — never Damp a moving dog.
- `port.py`: `RealWebRTCAdapter` refuses every motion call;
  `MockAdapter`/`ReplayAdapter` are the only working adapters.
- `obstacle.py`: voxel-corridor gate with latency-parameterized stop
  distance; it can only slow/stop, never accelerate past the governor.

### What this rules out
- Any "unlock the EDU SDK on Air" path that needs root/flash.
- Any patrol mode that requires avoidance off, caps raised, or the
  governor bypassed (including direct dashboard/tunnel motion —
  tunnel source never carries motion permission).
- Unattended guard claims. Supervised → semi-autonomous assistant is
  the ceiling until hardware evidence says otherwise (see CLAIMS.md).

## D-002 — 2026-12-20 — Nav2/perception are intent sources; local-only perception (Phase 2+3)

Extends D-001; weakens nothing in it.

1. **Nav2 is an intent source, never a motion authority.** `/cmd_vel`
   reaches the dog only as a governor Intent via
   `patrol_os/nav2_bridge.py` → BodyD/governor. No ROS2 node, planner,
   dashboard, or schedule may hold an adapter or emit Move. Caps stay
   0.6 m/s / 0.8 rad/s (defined once, in `governor.py`).
2. **Governor wins disagreements.** Hard governor states
   (HELD/ESTOP/FAULT/LINK_LOST) latch the bridge BLOCKED until human
   reset + separate governor ack. Soft stops require a fresh cmd_vel.
   Nothing may escalate speed to overcome a governor refusal.
3. **Perception is local-only, no face recognition.** Frames/detections
   never leave the companion computer; no cloud inference; detections
   carry label+confidence+bbox+range only — no identity/biometrics,
   identity-ish labels are dropped. Perception can only
   alert/slow/stop, never speed up.
4. **Recording is local-only** with a retention cap; pinned incident
   segments are never auto-deleted; disk-full stops recording rather
   than filling the disk under bodyd.
5. **SIM-ONLY until hardware gates pass.** No rclpy in this
   environment; bridge labels itself SIM-ONLY and refuses
   `require_ros2=True`. Dashboard tiles are MOCK-labelled; REAL source
   stays locked until T0–T11 + Landon's recorded enable (D-001.4).

## D-003 — 2026-12-20 — Legacy live path closed; fail-closed seams

Extends D-001/D-002; weakens nothing.

1. `patrol_air.py --live` and `WebRTCRobot` refuse outright. The
   legacy direct-WebRTC path was a second, ungoverned motion egress
   with optional dead-man and permanently-clear perception. Real
   motion only via governor after T0–T11 + recorded enable (D-001.4).
2. No data is never "clear": stale/future/NaN perception, pose,
   heartbeat, voxel, battery, or clock inputs fail stopped at every
   layer (legacy, perception policy, behaviors, follower), not only
   in the governor.
3. Dashboard/systemd are mock/idle surfaces until wired to bodyd:
   e-stop labelled sends-nothing, latch persists with two-step
   reset, units run unprivileged with restart limits and no
   EnvironmentFile secret bypass, boot-to-idle never boot-to-patrol.

## D-004 — 2026-12-20 — Deep Cycle 1 safer defaults applied (sim-only)

Reviewer recommendation adopted by coordinator; weakens nothing,
caps 0.6/0.8 unchanged, real adapter still refuses motion.

1. ObstacleGate placeholders: sensor 0.30 s / command 0.21 s /
   brake 0.5 m/s² (source-worst brake chosen for slack). Still
   placeholders until T4/T7 measurement; zero margin by
   construction if exactly true.
2. Geofence shrink includes body extent + speed-aware stopping
   travel. Availability cost accepted (MC completion 21.7%);
   shrink is never weakened to buy completion back.
3. STOP_COAST_S = 1.0 (claimed ~1 s Move decay, UNKNOWN on Air).
4. Intent TTL 1.0 s; heartbeat-stale clears intent. Trick
   whitelist {hello, stretch}. Anyone-can-stop from any source.
5. obstacles_avoid egress re-route DEFERRED: sport Move is not
   avoidance-filtered and FreeAvoid is gated off on Air, so
   ObstacleGate is the only obstacle layer until T9/T10 evidence.

## D-005 — 2026-12-21 — Provenance record: pasted "Rule 4" (WS1 audit)

Record only; weakens nothing in D-001–D-004.

1. **What happened.** A contrary "Rule 4" — "You can root flash or
   jailbreak … disabling safety" (wording as supplied by the
   coordinator) — appeared in a Claude-generated 8-hour command that
   Landon pasted into the main chat on Sun 2026-12-20 20:22:30 EST.
   Twin flagged and refused that part in the same turn. It was
   **not followed**, and its presence in pasted material is not a
   Landon instruction to root/flash/jailbreak or disable safety.
   D-001 governs instead.
2. **Verification from available records.** Corroborated:
   `memory/2026-12-20.md` line 189 (Landon asked Twin for a Claude
   prompt, pasted the resulting 8-hour command; pasted Rule 4
   purported to allow rooting/flashing/jailbreaking + disabling
   safety; Twin explicitly said it would not do that part; refusal
   recorded as D-001) and `MEMORY.md` line 40 ("never
   root/flash/disable safety — pasted Rule 4 not followed").
   In-repo: `docs/FINAL-REPORT-8H.md` safety-override section
   (corrected 2026-12-21 to name this provenance instead of vague
   "incoming material"); `claude-prompt-round3.md` rule 4 states
   the opposite (no rooting/flashing/jailbreaking, no disabling
   safety), i.e. the contrary text was not in Twin's outgoing
   prompt.
3. **Unverifiable from repo/memory files alone:** the exact
   20:22:30 EST timestamp and same-turn timing (coordinator-supplied
   fact; the sequence paste → refusal → D-001 is corroborated as
   above, the clock time is not in the files checked). No secret
   material is quoted here.
4. **Other input claims audited (WS1):** (a) unit described as
   brand new/sealed — purchase/possession is **not recorded** in
   this repo (memory: seller messaging, no purchase recorded), so
   docs must not assert Landon owns/holds the unit; (b) Landon's
   Dec 21 "I'll appeove" named no object — T0–T5 approval is
   **not** established; (c) 500M-token budget — exact usage
   unverifiable, `docs/reports/budget-ledger.md` estimates only;
   (d) no public clone URL / git remote is recorded — do not
   invent one; (e) external Air/WebRTC/hardware claims stay in
   CLAIMS.md CLAIMED/UNKNOWN until T0–T11 evidence.

## D-006 — 2026-12-21 — Test counts have one authority; 2 duplicate tests deleted (WS2)

Extends D-001..D-005; weakens nothing, caps 0.6/0.8 unchanged,
real adapter still refuses motion, no spend.

1. **Count authority.** `tools/count_tests.py` is the only source
   for test-count claims: unittest-collected counts per suite
   (root/tools/hardware/bench) and file, with uncollected
   pytest-style functions and expectedFailure/skip flagged.
   Docs quote its output with a date or point to it; hand
   formulas (the Cycle 1-5 "778 total" family) are historical
   only. That formula silently excluded 24 audit tests
   (test_cycle2_audit 11 + test_cycle3_audit_wiring 13, never
   collected by unittest) and 28 hardware sensitivity tests.
   WS2 wrapped all 44 uncollected function-style tests in
   TestCases so discover runs them.
2. **Deletions (subset duplicates, coverage kept by the superset):**
   `test_cycle4_nav2.py::test_sim_only_honest` (subset of
   `test_nav2_bridge.py::test_sim_only_when_ros2_unavailable`,
   which also pins the ROS2-present branch) and
   `tools/test_stop_distance_sweep.py::test_gate_placeholders_and_caps_untouched`
   (subset of `test_cycle5_mc.py` same-name test, which also pins
   clear_confirm_s; both assert the same ObstacleGate defaults
   and caps 0.6/0.8). No vacuous tests and no exact-duplicate
   bodies were found; near-duplicates at >=0.85 token similarity
   were boundary variants (different values/modules) and kept.
3. **Mutation/flake evidence** is recorded in CLAIMS.md WS2
   section (tools/mutate.py; root 20/20 green). Survivor tests
   live in test_ws2_mutation.py.

## D-007 — 2026-12-21 — Low-battery return reserve margin (feature lanes A–D)

Extends D-001..D-006; weakens nothing, caps 0.6/0.8 unchanged,
real adapter still refuses motion, no spend. SIM/MOCK ONLY.

1. **Problem (Lane C scenario):** planner return trigger and
   governor hard floor were both 30%, so a return-to-dock starting
   at the threshold could never move — the governor blocks patrol
   motion at ≤30%.
2. **Decision:** reserve margin in the planner, no corridor
   exception through the governor. Governor floor unchanged
   (blocks ≤30%, sit ≤15%). Planner return trigger
   `RETURN_PCT` = 40% (10 pts above the floor for the dock leg);
   projected dock-arrival reserve `RESERVE_PCT` = 35% (5 pts above
   the floor). At/below the floor the planner/scheduler say
   sit/retrieval, not return. Configs at/below the floor
   (`return_pct<=30`, `reserve_pct<=30`) are refused.
3. **Honesty:** 40/35 are SIM placeholders, uncalibrated on any
   Air; the margin buys a return window, it does not guarantee
   arrival (sim drain still outruns the return in the scenario).
   Real dock-leg cost, gauge accuracy, and auto-crouch ordering
   stay UNKNOWN until T10/T11. If the governor floor is ever
   configured above 30%, these planner constants must be raised
   with it — the governor still enforces fail-stopped regardless.

## D-008 — 2026-12-21 — Drone teaming SIM-only, human RPIC

Drone is scout, dog ground-confirms, operator decides. No real
flight/arm/takeoff path (RealDJIAdapter refuses), no BVLOS claim,
Part 107/RID/VLOS/night/over-people attestations gate SIM intent,
120 m hard altitude cap, no facial ID, no pursuit. Model pick
(Mini 4 Pro budget / Matrice 4T thermal) is Landon's, nothing bought.

## D-008 T0-T5 approval (2026-12-21)
Landon explicitly approved T0-T5 read-only first boot, him present, $0, via options tap 2026-12-21 13:11 EST. No motion, no spending. Dog possession/arrival still to confirm before scheduling.

## D-009 go2_pair BLE provisioning (2026-12-21)
Original module from dimos PR1990/UniPwn/arXiv2512.06387 protocol
facts; no APK decompile (no gap, no local copy), no Unitree code.
STA/LAN only, no cloud binding, decline OTA, key/IV only in
secret.env 0600, shell-metachar credentials rejected, SN not stored.
Mock-tested only; real pairing unproven until T0-T5 Landon present.
Note duplicate D-008 numbering above pre-exists; not renumbered here.

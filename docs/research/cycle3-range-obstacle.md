# Deep Cycle 3 Lane C — `range_obstacle[4]` + avoidance-state readback

Date: 2026-12-20 (America/New_York), late evening. Research only: no robot
contacted, no code changed, no logins, no downloads. Question: can
`range_obstacle[4]` serve as an independent obstacle channel on the Air via
unofficial WebRTC without root/flash/disabling avoidance, and how reliable
is avoidance-state readback (`SwitchGet`, `rt/multiplestate.
obstaclesAvoidSwitch`, FreeAvoid/SwitchAvoidMode gating)?

Labels as in `cycle1-unknowns.md`: **CLAIMED** = external source asserts,
unverified on Landon's sealed Air/firmware. **UNKNOWN** = sources silent or
conflicting; measure at named T-step. Convergence rule: ≥2 independent
sources or 1 primary (manufacturer doc / source code). Nothing here is
PROVEN on this unit, and nothing below upgrades a CLAIMS.md row.

## Verdict up front

1. **`range_obstacle[4]` direction mapping, liveness, sentinel values, and
   update rate remain UNKNOWN.** Every source found defines the field and
   stops there: "obstacle distances, m" / "obstacle avoidance data" — no
   index→direction table, no sector width, no height band, no origin
   (body centre vs nose), no no-obstacle sentinel, no conditions under
   which it is live vs frozen/zero. The only directional claim anywhere
   is a single secondary source saying index `[0]` is "the free distance
   ahead", in a **simulator exercise hint** — not a real-robot
   measurement, and indices `[1..3]` are never mentioned. Do not build a
   directional gate on it.
2. **Even if live at T5, it is not an *independent* channel in the
   common-mode sense.** No source identifies a separate sensor feeding
   it; Go2 has no ultrasonic array in any primary source (the one
   "ultrasonic + LiDAR fusion" claim, Cyberwave, was already flagged
   not credible in Cycle 1). The only plausible source is the same L1
   LiDAR / avoidance planner that feeds the voxel map — so LiDAR-off,
   glass, ghosting/accumulation, and bridge failures are shared. At best
   it is a *diverse processing path* (firmware-computed ranges vs our
   voxel decode), useful as a fail-closed extra stop trigger, never as
   clear-to-go evidence.
3. **Avoidance-state readback exists on paper via two channels, but
   reliability is UNKNOWN, and the two channels are one author family.**
   `SwitchGet()` (api_id 1002 → `(code, bool)`) and
   `rt/multiplestate.obstaclesAvoidSwitch` are both documented by the
   legion1581/RoboLegion family; DeepWiki pages indexing legion1581 repos
   are the same family again, not corroboration. The official
   `unitree_sdk2_python` does ship an obstacles-avoid switch example
   (DDS/EDU path), which independently confirms the *service* exists, not
   that WebRTC readback on an Air is timely, persistent, or truthful.
   Critically, **no getter was found for `UseRemoteCommandFromApi`
   state** — `SwitchGet == True` alone cannot tell the governor whether
   the planner is listening to the remote, to API Move, or to neither.
4. **FreeAvoid/SwitchAvoidMode gating on Air: no new evidence this
   cycle.** Targeted searches returned nothing usable; Cycle 1's CLAIMED
   (trick-gated, answers 3203 on Air, payload >1 kg gates generally)
   stands unchanged, neither strengthened nor weakened.

Safe design posture until T5/T9 (recommendation, no code changed):
direction-agnostic `min(range_obstacle)` may only ever *add* a stop
(fresh, finite, below threshold), never clear one; `0`, NaN, stale, or
missing = unknown/stop, because 0 is ambiguous between "touching" and
"no data" until the sentinel is measured. Avoidance readback may only be
logged/alerted, never used to assert "avoidance is protecting us" —
Cycle 1 already established sport Move is not avoidance-filtered.

---

## 1. `range_obstacle[4]` — what sources actually say

### 1.1 Field existence and type (CLAIMED, converged)

| Fact | Sources |
|---|---|
| `float32[4] range_obstacle` is a field of `SportModeState`, between `yaw_speed` and `foot_force`; subscribable via `lf/sportmodestate` or `sportmodestate` (DDS/ROS2 description) | unitree_ros2 README (fork of official repo; message definition reproduced verbatim, no semantics given) [1] |
| Over WebRTC, subscribe `rt/sportmodestate`, bridge forwards low-rate `rt/lf/sportmodestate`; `range_obstacle` is `float[4]`, "Obstacle distances, m"; full-rate `rt/sportmodestate` is **not** forwarded | legion1581 WebRTC SDK topics page [2]; consistent with Phase 1 audit of `unitree_webrtc_connect` @ `e84d48e` (example prints the field; no rate stated) |
| Legacy Go1 `HighState.rangeObstacle[4]` = "Obstacle avoidance data", no units/directions, sitting next to `footForce[4]` whose per-leg order *is* documented in the same table | Go1 SDK docs (readthedocs mirror of Unitree Go1 material) [3] |

The Go1 lineage matters: the field predates Go2/L1, from a platform with
stereo depth + ultrasonic sensing. Its presence in Go2 `SportModeState`
may be genuine L1-derived ranges, a planner by-product, or a vestigial
field carried for message compatibility. **No source distinguishes
these.** That is the central liveness risk: a field that exists in the
schema is not evidence it is populated on an Air.

### 1.2 Direction mapping (UNKNOWN; one weak claim for `[0]`)

- dinno.be Go2 WebRTC tutorial, exercise table: "`range_obstacle[0]` is
  the free distance ahead" [4]. Context is a simulator exercise
  ("Stop in front of a wall"); the same page says real-robot state is
  exposed separately, and it never states the hint was validated on
  hardware, nor what `[1..3]` mean. Single secondary source, sim-first.
  Note also this is the same author family Cycle 1 used for Move-decay
  and voxel-rate claims — it cannot corroborate itself.
- A Context7 index of Unitree's **B2** developer docs describes
  `rangeObstacle` as "Distances to obstacles in different directions"
  with example `[1.0, 1.0, 1.0, 1.0]` [5]. B2 ≠ Go2 Air; the example
  values look like placeholders; Context7 is an auto-generated index,
  not a primary source. It supports only "different directions"
  generically — which the array shape already implied.
- Searches for consuming code (`range_obstacle[0]`, `[1]`, github usage)
  found **no project that reads this field to drive/stop a real Go2**.
  Absence of consumers is weak evidence, but it means there is no
  field-tested mapping to copy.

Plausible mappings (front/back/left/right; front-left/front-right/
rear-left/rear-right quadrants; four forward sectors) are all guesses.
**UNKNOWN. T5 settles it** (§4).

### 1.3 Liveness conditions, sentinel, rate (all UNKNOWN)

No source states:

- whether values update when avoidance switch is on but planner input is
  the remote (our patrol configuration), vs only under
  `UseRemoteCommandFromApi(True)`, vs only in FreeAvoid (unavailable on
  Air), vs always;
- whether LiDAR must be switched on / traffic-saving off (as the voxel
  stream requires, Cycle 1 §3.1) for the field to move;
- the no-obstacle sentinel: `0`, `1.0` (cf. B2 example [5] — if that is
  a saturation cap rather than a placeholder, the channel is useless
  beyond 1 m and "clear" reads identically to "wall at 1 m"), a large
  float, or inf;
- min/max range, height band, sector angular width, origin point, or
  whether the floor/legs/backpack self-trigger it;
- behaviour for low (<0.3 m), glass, dark, or moving obstacles — the
  exact cases where the voxel map is weakest (Cycle 1 §3.3 ghosting
  report). If `range_obstacle` shares the voxel accumulation pipeline,
  it inherits those failures; if it is planner-internal, it might not.
  UNKNOWN either way.

Rate: the field rides `rt/lf/sportmodestate`. DeepWiki's index of
legion1581's `go2_python_sdk` claims lf ≈ 10–20 Hz, mf ≈ 50 Hz,
full ≈ 100 Hz [6] — auto-generated, same author family, "typical rate"
with no measurement shown. Cycle 1's measured paper had state at
20.0 Hz on a Pro. Plan on **≤20 Hz, possibly ~10 Hz**, i.e. 50–100 ms
quantisation before any sensor latency — better than walking voxel
period (0.20 s) *if* the values are fresh each message, which is itself
unproven (a 20 Hz topic can carry a 2 Hz field). Measure value-change
rate separately from message rate at T5.

### 1.4 Independence assessment

For `range_obstacle` to be an *independent* obstacle channel it would
need a sensing path that fails differently from the voxel map. Evidence
against assuming that:

- No primary source lists a second ranging sensor on Go2 Air (L1 LiDAR +
  front camera + IMU). Cyberwave's "ultrasonic and LiDAR" fusion claim
  [7] remains the only ultrasonic assertion and was flagged in Cycle 1
  as not credible; nothing this cycle rehabilitates it.
- The field lives in sport state, produced by the same motion/avoidance
  stack that consumes L1 data for the planner.
- Therefore shared failure modes must be assumed: LiDAR off/blocked,
  glass/mirror, accumulation ghosting, bridge/session loss (same
  WebRTC data channel as voxels — a dead session kills both, though
  heartbeat-stop covers that path).

What it could still add, if T5 shows it live and sane: firmware-side
range computation that does not depend on our voxel decode, traffic-
saving setting, or density-collapse heuristics — i.e. diversity against
*our* processing bugs and voxel-specific artefacts, at possibly higher
rate. That is worth having as a stop-only input. It is not redundancy
against sensor-level blindness, and CLAIMS.md must not describe it as
an independent channel.

## 2. Avoidance-state readback reliability

### 2.1 What is documented (CLAIMED)

| Signal | Documented behaviour | Source |
|---|---|---|
| `SwitchGet()` api_id 1002 on `rt/api/obstacles_avoid/request` | Returns `(code, bool)`; example prints `(0, True)` after `SwitchSet(True)` | legion1581 obstacles-avoid page [8] |
| `rt/multiplestate` JSON `obstaclesAvoidSwitch` | Boolean, example payload `true`, alongside bodyHeight/brightness/speedLevel/uwbSwitch/volume; set via `SwitchSet` | legion1581 topics page [2]; DeepWiki index of legion1581 multiplestate example [9] (same family) |
| Official service existence | `unitree_sdk2_python` ships `example/obstacles_avoid_switch/` that "cycles obstacle avoidance on and off" over DDS; README points to Unitree's ObstaclesAvoidClient doc | PyPI page for the package [10] (the fetched page does not itself establish official authorship) |
| Service lifecycle | "Selecting the motion mode `mcf` starts this service"; every request returns code 0; robot must be standing in a walking mode for `Move*` to take effect | legion1581 [8] |
| Mode readback | `error_code` in `rt/lf/sportmodestate` carries mcf mode code; `mode` stays 0 | legion1581 topics [2] (Cycle 1 §2.3) |

Unitree's own support pages for Sports Services and ObstaclesAvoidClient
exist but are JS-rendered; text fetch returned only the shell (title +
last-updated dates), no body content [11][12]. They therefore confirm
the docs exist and are maintained, but contributed **no verifiable
claims** this cycle. Do not cite them for semantics.

### 2.2 Reliability gaps (UNKNOWN)

- **Single-author-family convergence trap.** [2], [8], [9], the
  RoboLegion wiki, and DeepWiki indexes of legion1581 repos all trace
  to one reverse-engineering effort. Their mutual agreement is one
  observation, not four. The only independent leg is [10] (official
  DDS example), which says nothing about WebRTC, Air, or readback
  timing. Confidence in *existence* of the two readback channels:
  moderate-high. Confidence in their *behaviour on Landon's Air*:
  low until T9.
- **No `UseRemoteCommandFromApi` getter found** in any source. The
  governor cannot read back who the planner listens to. If anything
  (app, remote, crashed prior session) left it `True`, remote sticks
  may be dead and API Move live, with `SwitchGet` still happily
  `True`. Mitigation is procedural (explicitly set + log at session
  start/end, per Cycle 1 §2.3), not readback-verified.
- **Switch ≠ protection.** `SwitchGet == True` does not imply the
  planner filters sport Move (Cycle 1: it does not), does not imply
  FreeAvoid is active (gated off on Air), and does not imply
  `range_obstacle` is live. Any dashboard tile must say "avoidance
  switch: on (remote/planner path only; patrol Move unfiltered)".
- **Freshness/persistence unknown:** `rt/multiplestate` publish rate,
  on-change vs periodic, staleness after session reconnect, whether
  switch state persists across reboot/mode switches/app connections,
  and whether `SwitchGet` and `multiplestate` can disagree (and which
  wins) — all unmeasured. `SwitchGet` failure modes (timeout, nonzero
  code when service not started pre-`mcf`, Air-specific rejection) are
  undocumented; [8]'s "every request returns code 0" is exactly the
  kind of claim that needs a negative test.
- **Default state:** Cycle 1 CLAIMED on-by-default (remote X/Y hold).
  Not re-verified this cycle; T9 must read before assuming.

### 2.3 FreeAvoid / SwitchAvoidMode gating

No new usable sources found this cycle (targeted search returned
unrelated results). Cycle 1 position unchanged: CLAIMED trick-gated,
unavailable on Air (3203), payload >1 kg gates generally; corroborated
then by RoboLegion remote table (same family as [2]/[8] — noted then,
still applies). The cheap T3/T9 probe (call once, expect 3203, log code)
remains the settler. Note the probe is a *write-shaped* call
(`FreeAvoid(True)` enables where available): on the Air it should
reject; if it unexpectedly succeeds, that is a mode change to log and
exit deliberately, not a surprise to discover mid-patrol. Do the probe
standing, supervised, before any patrol logic depends on the answer.

## 3. Claims table (confidence + settler)

| # | Claim | Status | Confidence | Settled by |
|---|---|---|---|---|
| C1 | `range_obstacle` float[4] present in `rt/lf/sportmodestate` over WebRTC on Go2 | CLAIMED | Medium (schema in 2 families: one is a fork reproducing the official message definition [1], the other legion [2]/audit; neither proves the field is populated on an Air firmware, which is the claim that matters — downgraded Cycle 3 closing) | T5 log raw messages on Air |
| C2 | Units are metres | CLAIMED | Medium (only [2] states units; [1]/[3] silent) | T5 tape-measured wall |
| C3 | `[0]` = free distance ahead | CLAIMED (weak) | Low (single secondary, sim exercise [4]) | T5 four-side cardboard |
| C4 | `[1..3]` direction mapping | UNKNOWN | — | T5 four-side cardboard |
| C5 | Values live on Air with avoidance on, planner input = remote, sport-Move patrol | UNKNOWN | — | T5/T9 (§4) |
| C6 | No-obstacle sentinel / saturation cap (0? 1.0? large? inf?) | UNKNOWN | — | T5 empty-room + far wall |
| C7 | Field update rate (value-change, not message rate) | UNKNOWN | — | T5 timestamped log |
| C8 | Independent of voxel/LiDAR failure modes | **Not claimable** — assume shared L1/planner path | Medium that it is *not* sensor-independent (inference from absence of a second sensor in primary sources; no primary spec source cited for the sensor list, so the label stays at Medium — downgraded Cycle 3 closing) | T5 lidar-off/glass/low-box tests can only downgrade further |
| C9 | `SwitchGet` 1002 → `(code, bool)` over WebRTC | CLAIMED | Medium (one family [8] + official service existence [10]) | T9 read + negative tests |
| C10 | `multiplestate.obstaclesAvoidSwitch` mirrors switch | CLAIMED | Medium (one family [2][9]) | T9 cross-check vs SwitchGet + app/remote toggle by Landon |
| C11 | Readback freshness/persistence/disagreement behaviour | UNKNOWN | — | T9 (§4) |
| C12 | `UseRemoteCommandFromApi` state readable | UNKNOWN — no getter found; assume **not readable** | Medium | T9 API probe / docs; design must not require it |
| C13 | FreeAvoid/SwitchAvoidMode gated off on Air (3203) | CLAIMED (Cycle 1, unchanged) | Medium | T3/T9 single probe, supervised |

## 4. T5/T9 measurements that settle each claim

All supervised, cardboard only, avoidance never switched off (D-001).
Log raw `rt/lf/sportmodestate` + `rt/multiplestate` with receive
timestamps throughout; record firmware version with every result.

**T5 (stationary/standing, no patrol motion):**
1. Empty room ≥4 m clear all sides, 120 s: baseline values per index
   (settles C6 sentinel/cap; if all read `1.0`, cap hypothesis wins and
   channel range is ≤1 m). Message rate + per-index value-change rate
   (C7). Repeat with LiDAR switch off, then on; traffic-saving on/off
   if controllable (C5/C8 liveness dependencies).
2. Cardboard wall ≥0.5 m tall, tape-measured at 0.3 / 0.5 / 1.0 / 2.0 m,
   placed front, back, left, right in turn (dog stationary, wall moved,
   not dog driven): which index responds, value vs tape distance
   (offset = origin), sector width by sliding wall laterally until
   response drops (C2/C3/C4). Repeat front wall at heights 0.15 / 0.3 /
   0.6 m (height band; low-obstacle visibility vs voxel ghosting).
3. Appearance/clearing: wall inserted/removed at 1.0 m front, time to
   value change both ways, ≥5 trials (latency + ghosting comparison
   against voxel appearance test from Cycle 1 §3.3).
4. Self-trigger check: backpack fitted vs not, legs in stand vs sit —
   any index pinned low by own body/payload.
5. Glass pane front at 0.5 m (if available, padded, supervised):
   does it read through like LiDAR (C8 common-mode confirmation).

**T9 (avoidance interaction, supervised, dead-man):**
1. Read `SwitchGet` + `multiplestate` at boot, after app connect/
   disconnect, after mode switch, after session reconnect: agreement,
   freshness (toggle via remote X/Y hold by Landon, time both channels
   to reflect it), persistence (C9/C10/C11). Negative test: `SwitchGet`
   before `mcf` selection / while sitting — code/timeout behaviour.
2. `range_obstacle` during Cycle 1 T9 wall approach (sport Move
   0.3 m/s, gate logging): does front index track closing distance
   smoothly, saturate, or freeze (C5 under actual patrol egress)?
   Lateral/reverse approaches likewise (C4 under motion).
3. FreeAvoid probe once, standing (C13); log code; if it succeeds,
   stop and reassess before any further motion.
4. Confirm no `UseRemoteCommandFromApi` getter exists in the pinned
   driver version; document procedural set/restore + audit logging as
   the only control (C12).

Pass bar to use `range_obstacle` as a stop-only gate input: C3/C4
mapping repeatable across ≥5 placements per side, C6 sentinel
unambiguous, appearance latency p95 ≤ voxel latency, no self-trigger
with backpack, and value-change rate ≥5 Hz walking. Anything less:
log-only telemetry. Even on pass: stop-only, direction-matched to
commanded velocity, never clear-to-go, and never described as
independent redundancy (C8).

## Sources

[1] https://raw.githubusercontent.com/jliphard/unitree_ros2/master/README.md
    (fork of official unitree_ros2; SportModeState definition, no semantics)
[2] https://legion1581.github.io/unitree_webrtc_sdk/go2/topics/
    (legion1581 family; `range_obstacle` float[4] "Obstacle distances, m",
    `multiplestate` example, lf forwarding)
[3] https://unitree-docs.readthedocs.io/en/latest/get_started/Go1_Edu.html
    (Go1 legacy `rangeObstacle[4]` "Obstacle avoidance data")
[4] https://robotics.dinno.be/tutorial-go2.html
    (dinno.be; sim exercise hint `[0]` = free distance ahead — weak)
[5] http://context7.com/websites/support_unitree_home_en_b2_developer/llms.txt?tokens=10000
    (auto-generated index of B2 docs; "different directions", `[1,1,1,1]`
    example — not Go2, placeholder-grade)
[6] https://deepwiki.com/legion1581/go2_python_sdk/3.3-sportstate-monitoring
    (auto-generated, legion1581 family; lf ~10–20 Hz claim, unmeasured)
[7] https://docs.cyberwave.com/api-reference/autonomous-navigation-driver
    ("ultrasonic + LiDAR" claim — not credible, see Cycle 1)
[8] https://legion1581.github.io/unitree_webrtc_sdk/go2/obstacles-avoid/
    (legion1581 family; SwitchGet 1002, UseRemoteCommandFromApi, mcf
    starts service)
[9] https://deepwiki.com/legion1581/unitree_webrtc_connect/7.3-multiple-state-display
    (auto-generated index of legion1581 example; same family as [2]/[8])
[10] https://pypi.org/project/unitree-sdk2/
     (mirror of official unitree_sdk2_python README; obstacles-avoid
     switch example over DDS)
[11] https://support.unitree.com/home/en/developer/sports_services
     (manufacturer; JS shell only on fetch — no body claims usable)
[12] https://support.unitree.com/home/en/developer/ObstaclesAvoidClient
     (manufacturer; JS shell only on fetch — no body claims usable)

Local: `docs/CLAIMS.md` (range_obstacle UNKNOWN row),
`docs/research/cycle1-unknowns.md` §2, `docs/research/webrtc-audit.md`
@ `e84d48e`.

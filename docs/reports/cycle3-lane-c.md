# Deep Cycle 3 Lane C — range_obstacle / avoidance readback (summary)

Research only, no code changes, no commit. Full detail:
`docs/research/cycle3-range-obstacle.md`.

## Findings

- **`range_obstacle[4]` stays UNKNOWN** for direction mapping, liveness,
  sentinel/saturation, and value-update rate. All sources define the
  field (`float[4]`, "obstacle distances, m" in `rt/lf/sportmodestate`)
  and stop. Only directional claim anywhere: dinno.be sim-exercise hint
  that `[0]` is free distance ahead — single secondary source, not a
  hardware measurement, `[1..3]` never mentioned. No consuming code
  found in the wild. Go1 lineage (`rangeObstacle[4]` "obstacle avoidance
  data") raises a real vestigial-field risk on Go2.
- **Not an independent channel.** No second ranging sensor on Air in any
  primary source; assume same L1 LiDAR/planner path as voxel map, shared
  failure modes (LiDAR off, glass, ghosting, session loss). Best case
  after T5: diverse processing path, stop-only gate input, never
  clear-to-go, never claimed as redundancy.
- **Avoidance readback: exists on paper, reliability UNKNOWN, one
  author family.** `SwitchGet` (1002) + `multiplestate.
  obstaclesAvoidSwitch` are both legion1581-family documented; DeepWiki/
  RoboLegion are the same family, not corroboration. Official
  `unitree_sdk2_python` switch example independently confirms the
  service (DDS path), not WebRTC/Air readback behaviour. Unitree support
  pages are JS shells on fetch — no usable body claims.
- **No `UseRemoteCommandFromApi` getter found** — switch-on cannot tell
  governor who the planner listens to. Procedural set/restore + audit
  log only. Switch-on also ≠ patrol protection (sport Move unfiltered,
  Cycle 1).
- **FreeAvoid/SwitchAvoidMode Air gating: no new evidence**; Cycle 1
  CLAIMED (3203) unchanged. Probe once at T3/T9, standing/supervised —
  it is write-shaped if it unexpectedly succeeds.

## Recommendation (no code changed)

Until T5/T9 pass bar in the research doc: `range_obstacle` log-only;
thereafter at most direction-agnostic `min()` stop-only trigger with
0/NaN/stale = unknown/stop (sentinel ambiguity). Avoidance readback
log/alert only, dashboard wording must not imply patrol protection.

## T5/T9 settlers

T5: empty-room sentinel/cap, four-side tape-measured cardboard
(mapping/origin/sector/height band), appearance/clearing latency,
LiDAR/traffic-saving liveness, backpack self-trigger, glass.
T9: SwitchGet vs multiplestate agreement/freshness/persistence +
negative tests, range tracking during wall approach, FreeAvoid probe.
Per-claim table C1–C13 with confidence in research doc §3.

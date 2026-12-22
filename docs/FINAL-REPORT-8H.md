# XYQEN Patrol OS — Final report, 8-hour block

Date: 2026-12-20 (EST), addendum 2026-12-21. **Mock/sim + source
audits + paper design only. No robot connected, nothing ordered or
spent, NOTHING proven on a real Go2 Air.** The unit was described
as brand new/sealed; purchase/possession is not recorded in this
repo, and shipped firmware is unknown. Real adapter is a refusing
stub.

## Safety override — plainly

A contrary "Rule 4" ("You can root flash or jailbreak …
disabling safety") appeared in a Claude-generated command Landon
pasted into the main chat Sun 2026-12-20 20:22:30 EST; Twin
flagged and refused that part in the same turn (provenance +
verification limits: DECISIONS.md D-005). It was not a Landon
instruction to do those things. **That instruction was NOT
followed.** Binding decision D-001
(`docs/DECISIONS.md`) governs instead: NO root/flash/jailbreak, NO
disabling safety/avoidance for patrol, governor sole motion egress
with caps 0.6 m/s / 0.8 rad/s unchanged, real adapter refuses motion
until T0–T11 passes + Landon's recorded enable, no spending, no
battery tapping. Verified at close: caps `0.6/0.8`, `MOVE_HZ 20.0`
(`patrol_os/governor.py:14-15`); `RealWebRTCAdapter` refuses all 7
motion calls by direct test. If WebRTC control turns out to require
root/flash on this unit, the real-adapter path stops — no workaround.

## Built (by phase) + test counts

| Phase | Built | Tests |
|---|---|---|
| 0 | Roadmap, CLAIMS ledger, DECISIONS D-001; v0 re-verified (governor/port/obstacle read) | 29/29 baseline |
| 1 | Source audits: `webrtc-audit.md` (legion1581 @ `e84d48e`), `ros2-sdk-audit.md` (@ `b440609`), `firmware-landmines.md` | — (audit) |
| 2 | `patrol_os/nav2_bridge.py` SIM-ONLY cmd_vel→governor Intent, `docs/ROS2-INTEGRATION.md`, D-002 | +11 |
| 3 | `patrol_os/perception.py` (local-only, no face recognition), `behaviors.py`, fault injection, dashboard v1 (MOCK-labelled, REAL locked, screenshot-verified) | +14 +14 |
| 4 | Hardware spec/BOM-final/mount notes, bench scripts, T0–T11 runbook + `tools/first_boot.py`, solar-dock design | +8 tools, +5 bench |
| 5 | `gaps-phase5.md` research, phase-1/4/5 reports, CLAIMS consolidation, this report | full re-run |

**Full suite at close: 81/81 passed** — root 68 (`test_patrol_air` 8,
`test_patrol_os_v0` 21, `test_nav2_bridge` 11,
`test_perception_behaviors` 14, `test_faults_v1` 14) + tools 8 +
bench 5. Raw output: `docs/reports/test-output-phase5.txt`. Sim:
4-waypoint loop, 483 ticks/24.1 sim-s, final drift 0.008 m (sim
numbers, not robot numbers).

## PROVEN / CLAIMED / UNKNOWN (summary; ledger = `docs/CLAIMS.md`)

**PROVEN (mock/sim/source only):** governor caps/20 Hz/heartbeat
300 ms stop/voxel-stale stop/dead-man/geofence-drift-shrink/graded
stop (never Damp moving)/battery/fall/link/pose/dashboard rows;
hash-chained audit + SQLite WAL; secret-env 0600 refusal; Nav2
bridge clamps/rejects/latches, SIM-ONLY without rclpy; perception
alert/slow/stop, identity labels dropped, cloud refused; behaviors
duty-cycle/battery/tag-jump/retention/thermal/arbitration; fault
injection incl. NaN→0 fix and audit-DB-failure isolation; dashboard
MOCK truthfulness; first-boot tooling mock/logger-only; bench mock
logic; driver/SDK source facts at pinned commits.

**CLAIMED (external, unverified on this unit):** WebRTC Air support
incl. fw ≥1.1.15 AES; voxel ~7 Hz fw ≥1.1.7; pose/odometry topics;
720p15 camera; AP `192.168.12.1`; no IP rating, manual forbids
wet/rain/gravel, 5–35 °C; BT2-05 1–2 h, BT2-06 432 Wh/1.5 h fast
charge (Air fit unproven); foot pads consumable; backpack tiers
$336–904 stale-flagged; solar-dock yields; event rental
$325–395/h operator-included (Miami/Bay Area); supervised →
semi-autonomous assistant feasible, EDU only supported path.

**UNKNOWN (measure before depending):** shipped firmware + forced
update at bind; whether sport control works without root/flash;
voxel rate/latency/brake decel; Move halt time/distance; link-loss
behaviour; pose drift; camera actually delivered; avoidance
cooperation; graded-stop timing on body; battery % accuracy/runtime
under load; fall signal; Pi/Hailo brownout/thermal/YOLO fps; real
detection/tag accuracy; battery cycle life + fast-charge fade;
foot-pad lifespan; thermal shutdown; SC liability/insurance frame;
Columbia rental demand; unattended operation (not claimed, out of
scope).

## Course changes made during the block

1. **Transport pinned, cloud rejected:** legion1581 driver behind
   `RobotPort`, LAN-only, app closed; Remote/TURN mode out.
2. **`go2_ros2_sdk` demoted to reference:** its unclamped 3.0 m/s
   Nav2 path never touches the dog; Phase 2 bridge is intent-only,
   governor wins (D-002).
3. **Firmware pinning became a gate:** record-before-bind, decline
   updates, block dog internet (T0/T1), every OTA = breaking change.
4. **Solar moved off the dog:** onboard panel rejected (~+9 min/
   90 min); dock swap-rotation design instead.
5. **Backpack tier honesty:** point estimates replaced by ranges;
   lean tier = bench/handheld only (no Hailo); BT2-06 hard-gated on
   written Air-fit confirmation.
6. **Recording narrowed:** local video only, no face recognition,
   and Phase 5 adds no ambient audio by default (SC one-party
   consent exposure).

## Overclaims corrected (not repeated as fact)

- 10 Hz Move + "~1 s halt" → 20 Hz+, halt UNMEASURED (T7).
- "Point-cloud decoding" → compressed voxel map only.
- Gemini "no odometry" and "Damp everywhere" → superseded; pose
  claimed, graded stop, Damp only at standstill ESTOP.
- Air voice/music/UWB/ISS/4G → absent on Air; companion hardware.
- `_cap(NaN)` returned 0.6 full speed → fixed to 0.0 + regression.
- Audit DB failure could block a stop → isolated; chain still verifies.
- BOM point prices (~390/675/845) → stale-flagged ranges.
- BT2-06 runtime 2–4 h vs 3–5 h marketing conflict → both CLAIMED.
- Reseller "IP54" → Unitree publishes no IP rating; manual governs.
- Any unattended-guard framing → supervised assistant ceiling.

## Ranked decisions for Landon

1. **Approve T0–T5 read-only first boot** (bind, record firmware,
   decline update, AES if needed, LAN-only, camera/voxel/pose
   measurement) — no motion, no spending. This unblocks every
   CLAIMED→PROVEN move. Needs: you present, controller in hand.
2. **Pick the money lane:** supervised event/content rental
   (claimed $325–395/h elsewhere, Columbia demand unknown) vs
   patrol-as-project. Patrol does not pay and is fair-weather-only
   per manual; events use stock tricks supervised.
3. **Approve or defer backpack purchase** (Recommended tier
   ~$569–682 fresh 2026-12-21, `docs/decisions/03-backpack-tier.md`,
   only after T0–T5; item+amount named by you). Nothing ordered
   until then; bench gates apply.
4. **BT2-06:** only with seller's written Air-fit + return
   confirmation; otherwise spare BT2-05. Fast charger same rule.
5. **Insurance/legal check before recording patrol or paid work:**
   insurer in writing + SC attorney read (informational notes in
   `gaps-phase5.md`, not legal advice).
6. **Solar dock:** defer until patrol hours justify it; fresh
   name-brand build ~$882+ before mount (2026-12-21,
   `docs/decisions/06-solar-dock.md`); the old $500–900 estimate
   was unsourced.

## Exact next commands

```bash
cd ~/workspace/go2-air-patrol
# Re-verify everything (count authority first, D-006; the 81/81
# above is the historical Phase-5 close, not the current suite)
python3 tools/count_tests.py
python3 -m unittest discover -p 'test_*.py' -v
python3 -m unittest discover -s tools -p 'test_*.py' -v
python3 -m unittest discover -s hardware -p 'test_*.py' -v
python3 -m unittest discover -s hardware/bench -p 'test_*.py' -v
# Mock sim + dashboard + checklist dry-run (no dog)
python3 -m patrol_os.sim
python3 tools/first_boot.py --mock
python3 -m http.server 8787 --directory dashboard
# Hardware day, only after Landon approves T0 and is present:
#   follow docs/RUNBOOK-FIRST-BOOT.md step by step, logging with
python3 tools/first_boot.py --guided --log first-boot-$(date +%Y%m%d).jsonl
```

Stop conditions unchanged: forced firmware update, any step needing
root/flash/avoidance-off/battery-tapping, or a failed read-only step
= stop, record in `docs/DECISIONS.md`, finish in sim.

## Addendum — Deep Cycles 1–5 (extended run, close 2026-12-21)

The 81/81 Phase-5 report above is superseded on counts by five
deep cycles: 187 → 346 → 436 → 538 → **778 tests** (consistent
formula in `docs/reports/cycle-5.md`), all SIM/MOCK ONLY, caps
0.6/0.8 unchanged, RealWebRTCAdapter still refusing, nothing
proven on a real Air, no robot bought/connected/commanded, no
spend/root/flash. Each cycle ran an independent reviewer that
broke the lanes (17 breaks in Cycle 5 alone, incl. gate-verdict
cap bypass, Nav2 cancel-undo by delayed stream, perception
never-confirm creep); closing fixed all of them with regression
pins and corrected overclaims in the same pass.

What the extra cycles actually bought: a governor/gate/Nav2/
perception stack that fails stopped under adversarial fault
injection in sim; quantified conditional sim risk (coherent-
partial dropout and pop-in appearance distance are the worst
modes; completion is cruise/inset-bound); AES/firmware trust
picture (bind + bound account, cloud holds key copy, forced
update unproven); thermal reality (summer midday sun patrol not
supported, shade/morning/evening only); and a perception wiring
requirement set (latest-1 mailbox, watchdog, decision-rate
sizing) with stop-only watchdog now in BodyD.

What it did not buy: any hardware truth. Latency, brake, voxel
rate/ghosting, drift, fps, halt/link-loss behaviour, shipped
firmware — all still UNKNOWN until T0–T11 with Landon present.
Ranked decisions above stand unchanged; decision 1 (approve
T0–T5 read-only first boot, no motion, no spending) is still
the unblock. Re-verify: `python3 tools/count_tests.py` (WS2
authority, 2026-12-21) then unittest discover per suite.

**WS2 count correction (2026-12-21):** the "778 tests" formula
above (725 root + 22 bench + 11 first-boot + 7 envelope direct +
13 sweep direct) silently excluded 24 audit tests
(`test_cycle2_audit.py` 11 + `test_cycle3_audit_wiring.py` 13,
pytest-style functions unittest never collected) and 28 hardware
sensitivity tests. True test-function total at Cycle 5 close was
830, of which only 786 were unittest-collected. WS2 wrapped the
44 uncollected function-style tests (incl. tools envelope/sweep)
in TestCases so discover runs them; counts now come only from
`tools/count_tests.py` (**900 total** at 2026-12-21 13:11 UTC:
root 797 + tools 53 + hardware 28 + bench 22, 0 expected
failures/skips; the 889 quoted earlier that day predates 11
closing-lane tests in `tools/`).

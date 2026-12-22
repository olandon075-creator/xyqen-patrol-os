<!-- PRINT: 1 page, portrait, narrow margins, 9-10pt. Keep with Card 1, face down. -->
# ⛔ CARD 2 — T6–T11 CODE MOTION — DO NOT START ⛔
## DO NOT START until ALL of these are true:
1. T0–T5 passed and the **T0–T5 analysis has been reviewed by Landon**; AND
2. Landon has recorded **Gate A** in `docs/DECISIONS.md` (supervised adapter
   test mode, caps ≤0.2 m/s) — T6–T11 are BLOCKED today (runbook BLOCKED
   staging: adapter refuses motion until T0–T11 pass, so governor motion
   for T6–T11 needs that recorded gate split); AND
3. Adapter test mode is implemented behind the governor and code-reviewed.
Until then: record T6 as `blocked` and stop. **Never substitute** driver
examples, app driving, or `rt/wirelesscontroller` joystick publishing for
T6–T11 — all bypass the governor (sole motion egress, caps 0.6/0.8,
first tests 0.2 m/s). A pass alone enables nothing; Gate B (patrol) is a
separate recorded decision after T11.
**Full text: `docs/RUNBOOK-FIRST-BOOT.md` (this card never overrides it).**

**Before any T6+ step** ☐ clear flat taped lane ☐ spotter (watches dog/lane
only) ☐ operator holds named dead-man (device + how release stops Move
refresh — log it before T7; dashboard e-stop/dead-man are MOCK today and
send nothing, latch is per-browser only) ☐ physical controller/e-stop in
hand (if none was in the box, T6+ cannot run as written — `blocked`;
buying one needs Landon's item+amount approval, D-001.5) ☐ no kids/pets
☐ battery >50% ☐ dog cool/dry ☐ backpack OFF until T6 passes + clearance
photos (LiDAR/camera/vents clear).
**ABORT any motion step:** person/pet in lane · battery ≤50% · hot/wet/
shifting mount · uncommanded motion · fall · command ignored/delayed >1 s.
Abort = controller stop, release dead-man, hands off code. Graded stop:
StopMove → BalanceStand 2 s → StandDown → Damp **only at standstill**
(damping a walking 15 kg dog drops it). A fail stops the card.

☐ **T6 Stand/graded stop/damp (governor only).** StandUp → BalanceStand
10 s → StopMove → BalanceStand 2 s → StandDown; damp explicit, standstill
only. *Pass:* clean, no lurch/fall. *Fail:* no backpack, no legs; check
`SPORT_CMD` IDs for this fw (1.1.7 renumbered) before any retry.
**Backpack gate: mount only after T6 passes.**

☐ **T7 Halt timing.** Taped 3 m lane, dead-man held, Move 0.2 m/s × 1 m at
20 Hz, stop refreshing, tape-measure halt distance/time. ×3.
*Pass:* halts ≤0.5 m / ≤1.5 s, 3/3, actual numbers logged.
*Abort:* halt >0.5 m, veer out of lane, speed visibly ≫0.2 m/s.
*Fail:* re-derive caps/stop distance from measured halt; never raise speed.

☐ **T8 Link-kill.** 0.2 m/s leg; mid-leg kill Wi-Fi/client (method agreed
before starting, spotter + controller ready). *Pass:* halts itself ≤1 m,
no fall/runaway. *Fail:* **no semi-autonomous patrol until root-caused** —
supervised app control only. Hard gate, not tuning.

☐ **T9 E-stop paths.** From slow 0.2 m/s leg, one at a time, explicit
re-arm between: (a) dead-man release (b) dashboard latched e-stop
(c) Ctrl+C/kill bodyd (d) controller stop. **(b) and (c) BLOCKED
today** ((b) per-browser `localStorage`, sends nothing; (c) bodyd
runs the sim) — record `blocked`, never pass (b) from one browser
or (c) against the sim; later test must prove latch in browser 1 → browser 2 latched,
cannot re-arm → close both → bodyd restart → still latched → explicit
re-arm only. *Pass:* every path stops dog, `estop_latch_scope=server`,
no auto-resume. *Abort:* any path fails / latch per-browser / auto-resume.

☐ **T10 Obstacle stop.** Box at 2 m, 0.2 m/s approach, gate on (stale
voxel >500 ms = stop). ×3 centred, then half-lane offset.
*Pass:* stops ≥0.3 m before box, 3/3, no contact.
*Abort:* contact, or stop only via spotter/controller. No yard until pass.

☐ **T11 Loop.** Only after T0–T10 pass **and** T5 moving drift
measured (`moving_drift_status=measured`; blocked drift blocks
T11). 3 m leg + scan pause, then 10 m taped loop **≤0.2 m/s**
(Gate A cap; 0.3 needs its own recorded decision), dead-man,
spotter, battery >50%. Backpack only if T6 gate + clearance
photos done. Drift vs tape/AprilTag; audit hash chain verifies.
*Pass:* in lane/geofence, final drift ≤1 m logged, battery >50%
throughout/temp sane, audit verifies.
*Abort:* lane/geofence exit, uncorrected drift >1 m, overheating, mount
shift/LiDAR occlusion. *Fail:* supervised short-leg only; name sub-criterion.

**After T11:** file JSONL + measurements; update V0.md proven/claimed/
unknown with measured numbers. Patrol still needs recorded Gate B.

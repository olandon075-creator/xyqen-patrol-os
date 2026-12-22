# Cycle 2 FMEA — hardware/power/thermal (Lane D)

2026-12-20. Design-stage FMEA: no hardware exists, nothing here is
measured on the Air/Pi/bank/dock. Severity is qualitative (S1 nuisance
→ S5 safety-relevant); no RPN numbers — occurrence data does not exist,
inventing it would be padding. Quantities are ESTIMATEs from
`hardware/sensitivity.py` (low/center/high) or cited repo docs.
Safety frame unchanged (CLAIMS/DECISIONS D-001): governor sole egress
0.6/0.8, no battery tapping, official packs/chargers only, supervised
physical tests only, no purchases without approval.

## Bench pass/fail thresholds (existing scripts, `hardware/bench/`)

| Gate | Script | Pass bar | Fail meaning / next step |
|---|---|---|---|
| Brownout | `brownout.py` | throttled flag `0x0` whole run; worst ≥4.75 V if metered | Exact bank+cable rejected; shorter/heavier cable or different bank, retest. No dog use on a failed combo (MOUNT-WIRING-NOTES) |
| Thermal | `thermal.py` | peak <80 °C, no throttling, 30 min loaded in mount | Better cooler/airflow, lower ambient window, duty limit; retest at worst planned ambient |
| Soak | `soak.py --real --duration 86400` | all rounds done, audit chain ok, no crash/reboot, 24 h on Pi | Root-cause before any on-dog run; mock pass proves logic only |
| YOLO | `yolo_bench.py` | measured fps/recall on day/night clips vs claimed 60–80 Hailo / 5–8 CPU | Perception thresholds uncalibrated until then; mock output is NOT fps |
| Runtime (new need) | — (no script yet) | bank Wh-to-cutoff and dog %/h logged at T6/T10 vs sensitivity ranges | Replace ASSUMPTION_* constants with measured values; until then ranges stand |

Order on hardware day (bench README): brownout → thermal → YOLO → soak.
A pass without recorded bank/cable/ambient/clip conditions is not a pass.

## FMEA

| # | Failure | Cause | Effect | Detection | Mitigation (in design) | Residual risk |
|---|---|---|---|---|---|---|
| F1 | Pi brownout/reboot mid-patrol (S4: governor host dies; dog halt behaviour on link loss UNKNOWN, T8) | Pi wants 5V/5A, banks 5V/3A class; cable drop: ESTIMATE volts-at-Pi at 12 W = 4.52/4.86/5.08 V, worst case under 4.75 V bar even at 8 W (4.68 V low) | Loss of brain+governor; heartbeat path cannot command a stop it cannot send | `vcgencmd get_throttled` logging; bench gate; uptime/audit gap | Short right-angle cable, strain relief, exact combo bench-gated, 2-bank hot-swap only if bench proves no reboot | **High until bench**: cable resistance + bank regulation are ASSUMPTIONs; transient peaks (Hailo+Wi-Fi TX) unmodeled |
| F2 | Pi thermal throttle/shutdown (S3: perception/governor latency) | SC ambient (July avg high 33.7 °C, mean max 37.8 °C vs manual 35 °C ceiling) + mount heat; ESTIMATE SoC margin at 33.7 °C = −3.7/+4.3/+11.3 °C to 80 °C bar | Throttled fps, stale frames → perception stop (fail-closed, PROVEN mock); possible shutdown = F1 | Thermal zone logging, behaviors thermal warn/throttle/stop (PROVEN mock, thresholds uncalibrated) | Active cooler mandatory, PETG/ASA never PLA, vents clear, shade/standby + seasonal window rules | **High in summer**: SoC delta ASSUMPTION 35–50 °C decides pass/fail; 30 min soak at real ambient is the only arbiter |
| F3 | Dog pack hits reserve far from dock (S3) | Planning on nameplate 1–2 h instead of to-reserve: ESTIMATE BT2-05 to 30% at duty 1.0 = 0.83/1.03/1.33 h; draw 120–180 W unmeasured, % reporting accuracy UNKNOWN | Governor blocks patrol ≤30%, sits ≤15%; stranded dog needs carry/swap | Battery % telemetry (accuracy UNKNOWN), runtime logging T6/T10 | Plan routes on reserve runtime low bound; duty-cycle (0.5 duty ESTIMATE 1.39/1.79/2.38 h); swap rotation | Medium: mitigated by planning discipline, but % error could eat the 30% reserve silently |
| F4 | Backpack mass/balance degrades gait or brake (S4) | 1.05 kg budget, 1.5 kg cap vs ~15 kg dog; ESTIMATE runtime cost small (0→1.5 kg ≈ −9% center) but balance/brake effect unmodeled and UNKNOWN (brake decel with backpack, CLAIMS) | Longer stop distance than gate placeholders; slip/fall risk on concrete | Supervised trot + halt timing T7/T10 with backpack fitted; clearance photos | Mass low+centred, ≤1.5 kg hard cap, straps under torso, shake/trot test sequence, backpack only after T6 handheld | Medium-high: energy model says mass is cheap; dynamics may disagree — do not read F4 as cleared by sensitivity numbers |
| F5 | Mount softens/shifts, occludes LiDAR/camera/vents (S4) | PLA in SC heat (banned), strap creep, gait vibration, cable fret | Voxel/camera blindness (stale rule stops, PROVEN mock; fresh-but-empty false-clear is Cycle 1 #1 residual), vent blockage → F2 | Fit photos dog-off, shake test, voxel-rate monitoring | PETG/ASA, foam interface, 2 torso straps, slack loop + velcro strain relief, nothing near joints/LiDAR | Medium: print quality/fit unproven until printed and photo-checked |
| F6 | Companion bank empties before dog pack (S2) | Draw at high end 12 W + low usable fraction: ESTIMATE 1.85/3.24/5.92 h per 37 Wh bank — low end undercuts a duty-cycled dog (2.81 h center at 0.25 duty) | Brain dies on a dog with charge left (= F1 effect, slower onset) | Bank % is usually LED-only; elapsed-time + draw logging | Two 10k hot-swap > one 20k (spec); swap bank at every pack swap | Medium: usable-fraction ASSUMPTION; runtime-to-cutoff bench test closes it |
| F7 | Pack wear-out from cycle rate (S2, cost) | 4 h/day patrol ESTIMATE = 2.10/2.71/3.36 full-equivalent cycles/day; cycle life unpublished, only secondary "200+" claim → scenario 60/74/95 days single-pack-equivalent, ~3× that spread over a 3-pack rotation | Capacity fade → F3 margins shrink; replacement cost $500–750/pack (stale-flagged) | Log cycles + runtime per pack from T0 (CLAIMS) | Rotation spreads cycles; duty-cycle cuts demand; budget replacement as consumable | Medium: purely economic until fade is measured; fast-charge degradation also UNKNOWN |
| F8 | BT2-06 bought but Air rejects it (S2, cost) | Resellers conflict on Air fit/BMS recognition; 432 Wh / +82% is claimed only | $550–750 stale-flagged spend on an unusable pack; rotation math (2 packs vs 3–4) collapses to BT2-05 case | Written seller confirmation before payment (hard gate, bom-final.csv) | Written-fit + returnable gate; sensitivity keeps BT2-06 labelled claimed | Low if gate held; high cost if waived. No waiver recommended |
| F9 | Solar dock underdelivers (S1–S2) | Cloudy weeks, shade/soiling/curtailment, chain eff below 0.68: ESTIMATE 400 W annual = 1012/1414/1560 Wh/day, Dec 792/1034/1230; station full = curtailed waste | Patrol hours cut or grid charging; never a safety issue if grid fallback exists | Wh-in vs patrol-hours logging first month | Grid fallback outlet, size commitments to December not annual, 200 W lean vs 400 W only with real rotation | Low: supplement-not-source design already assumes this |
| F10 | Charging incident / pack damage (S5) | Charging outside 0–45 °C, unsupervised, non-official charger, damaged pack; fast charger 33.6 V/9 A ≈ 302 W | Fire/damage risk — the only S5 in this table | Supervised charging, temp check, pack inspection | Official charger only, pack removed, shade, non-flammable surface, GFCI on dock AC, station ≥400 W continuous pure-sine for fast charger | Low with discipline; severity keeps it top of runbook regardless |
| F11 | Cold-morning capacity shortfall (S2) | Generic Li-ion cold derate ASSUMPTION: at 5 °C (manual floor) capacity factor ≈0.85/0.90/0.94 | Shorter patrol, F3 arrives early | Ambient + runtime log | Plan winter routes on low bound; packs stored/charged indoors | Low in Columbia; coefficient is generic, not Unitree data |
| F12 | Foot-pad wear → slip (S3) | Concrete patrol; pad lifespan UNKNOWN, spare in box, L/R pairs | Traction loss feeds F4; gait noise/damage | Weekly pad photos vs logged distance from T11 | Pads as consumable ($56–62/pair stale-flagged, buy 2 pairs), replace on abrasion/noise | Medium: no lifespan data until logged |

## What this FMEA does not cover

Software/governor failure modes (Cycle 1 adversarial + state-machine
work), perception false-clear (Cycle 1 #1 residual), link-loss dog
behaviour (T8), legal/insurance (informational only, CLAIMS). Hardware
occurrence rates are all UNKNOWN until bench + T0–T11; revisit this
table with measured deltas (SoC rise, cable drop, Wh/h, %/h) and only
then consider ranking by risk instead of severity.

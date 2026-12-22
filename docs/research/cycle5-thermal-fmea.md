# Cycle 5 — thermal/power sensitivity + FMEA update (Lane F)

2026-12-21. **ESTIMATE throughout. Nothing here is proven on a real
Air, Pi, bank, mount, or dock — no such hardware has been bought,
fitted, or measured.** This extends `cycle2-fmea.md` and
`hardware/sensitivity.py`; it does not replace their ASSUMPTION_*
constants, it stress-tests what happens around them. No network was
used; every price in `hardware/bom-final.csv` remains stale-flagged
(`RECHECK_BEFORE_ORDER` / `NO_SOURCE*` / `CONFLICTING*`, source dates
2026-12-20) and no price is re-asserted here. Safety frame unchanged:
governor sole motion egress, caps 0.6 m/s / 0.8 rad/s, no battery
tapping, official packs/chargers only, supervised physical tests
only, no purchases without approval.

## 1. Thermal model (ESTIMATE, error bars stated)

```
SoC_C(amb, P, G) = amb + delta_ref * (P/8)^0.7 + delta_solar(G)
  delta_ref   = 35 / 42 / 50 °C   (sensitivity ASSUMPTION_SOC_DELTA_C,
                loaded in mount; anchored here at P = 8 W patrol avg,
                HARDWARE-SPEC "~8 W avg patrol" — the anchor itself
                is an ESTIMATE, sensitivity.py does not tie delta to W)
  P           = companion electrical load 5 / 8 / 12 W
                (sensitivity COMPANION_DRAW_W low/center/high)
  exponent    = 0.7 ASSUMPTION (fan curve makes delta sublinear in P;
                sensitivity: exponent 0.5/0.7/0.9/1.0 at 30 °C, 12 W,
                shade gives center SoC 81.4/85.8/90.5/93.0 °C — the
                exponent alone swings the verdict, bench replaces it)
  delta_solar = effective enclosure rise from sun on the backpack,
                ASSUMPTION: G=0 (shade) 0/0/0; 400 W/m² 2/4/7;
                800 W/m² 4/8/14; 1000 W/m² 5/10/17 °C
```

Solar order-of-magnitude check (ESTIMATE, not a measurement):
absorbed gross = G·A·α with top area A = 0.04/0.06/0.08 m²,
absorptivity α = 0.5/0.7/0.9 (dark PETG), net-into-box fraction
0.1/0.2/0.3 (rest convected/re-radiated) gives net heat into the
enclosure at 800 W/m² of **1.6 / 6.7 / 17.3 W** — i.e. centre-case
sun adds roughly a second companion load, high case more than the
12 W electrical high. That is why `delta_solar` high bars are wide,
and why shade is a thermal control, not a comfort preference. A
light-coloured/reflective top shell would attack α directly; that is
a design suggestion to bench-test, not a claim. Internal
inconsistency flagged Cycle 5 closing: centre net solar heat
6.7 W added as heat via the model's own (P/8)^0.7 would give
SoC ≈94 °C at 30 °C/8 W, vs the table's 80.0 °C from the additive
+8 °C delta_solar — the two solar numbers do not describe the
same enclosure, and the bench must settle which (if either) is
right before either is used for scheduling.

Backpack **mass** (1.05 kg budget, 1.5 kg cap) does not enter SoC
temperature directly in this model; it enters dog runtime (Cycle 2
F4, ~−9% centre runtime 0→1.5 kg ESTIMATE) and, unmodelled, airflow
occlusion if a heavier/fuller pack blocks vents. Occlusion is folded
into the delta_ref high bar only — if the printed mount blocks the
cooler intake, even the high bar is optimistic. UNKNOWN until fitted
photos + thermal soak.

### 1.1 SoC temperature ESTIMATE, low / centre / high (°C), bar <80

Shade (G=0):

| Ambient | P=5 W | P=8 W | P=12 W |
|---|---|---|---|
| 5 °C | 30.2/35.2/41.0 | 40.0/47.0/55.0 | 51.5/60.8/71.4 |
| 15 °C | 40.2/45.2/51.0 | 50.0/57.0/65.0 | 61.5/70.8/81.4 |
| 25 °C | 50.2/55.2/61.0 | 60.0/67.0/75.0 | 71.5/80.8/91.4 |
| 30 °C | 55.2/60.2/66.0 | 65.0/72.0/80.0 | 76.5/85.8/96.4 |
| 35 °C (manual max) | 60.2/65.2/71.0 | 70.0/77.0/85.0 | 81.5/90.8/101.4 |

Full sun ESTIMATE (G=800 W/m²):

| Ambient | P=5 W | P=8 W | P=12 W |
|---|---|---|---|
| 5 °C | 34.2/43.2/55.0 | 44.0/55.0/69.0 | 55.5/68.8/85.4 |
| 15 °C | 44.2/53.2/65.0 | 54.0/65.0/79.0 | 65.5/78.8/95.4 |
| 25 °C | 54.2/63.2/75.0 | 64.0/75.0/89.0 | 75.5/88.8/105.4 |
| 30 °C | 59.2/68.2/80.0 | 69.0/80.0/94.0 | 80.5/93.8/110.4 |
| 35 °C (manual max) | 64.2/73.2/85.0 | 74.0/85.0/99.0 | 85.5/98.8/115.4 |

Read honestly: values >~85 °C are not predictions the SoC will sit
there — throttling/shutdown (behaviour thresholds uncalibrated,
UNKNOWN on this stack) would intervene first. They mean "the model
demands more cooling than the bar allows," i.e. fail. Centre-case
patrol (8 W) passes shade up to the 35 °C manual ceiling but fails
centre-case in 800 W/m² sun at ≥30 °C ambient, and the high bar
fails sun at ≥25 °C. Sustained 12 W fails centre-case even in shade
at ≥25 °C. Columbia July avg high 33.7 °C / mean max 37.8 °C
(CLAIMS via Cycle 2) sits in the worst rows and partly above the
manual ceiling — summer midday patrol is not supported by this
model; morning/evening + shade standby is.

Cold end (5 °C, manual floor): SoC is a non-issue at every load;
the binding cold risks are energy, not heat — dog pack capacity
factor ESTIMATE 0.85/0.90/0.94 (generic Li-ion ASSUMPTION, Cycle 2
F11) and, applying the same generic factor to the companion bank
(ASSUMPTION, bank chemistry/cutoff UNKNOWN), centre companion
runtime 3.24 h → ~2.75–3.04 h. Fan/cooler behaviour and condensation
on a cold-soaked mount brought indoors: UNKNOWN, no data.

### 1.2 Duty-cycle derating ESTIMATE

Steady-state average-power bound only: avg P = duty·8 + (1−duty)·2.5 W
(idle 2.5 W ASSUMPTION), solved for the duty that keeps SoC at the
bar. **Caveats that can void the table:** (a) valid only if the
duty period is short vs the mount thermal time constant (UNKNOWN —
if tau is ~minutes and standby blocks are ~tens of minutes, peak
temperature during the on-block, not the average, decides);
(b) "companion duty" is not dog duty — perception must run while the
dog moves, so derating means parked-in-shade standby / reduced
inference rate, never "patrol with perception duty-cycled off";
(c) a standing (balancing) dog still burns motor power and heats its
own pack — standby posture should be lying/sitting in shade, dog
thermal behaviour UNKNOWN.

Max companion duty ESTIMATE (centre-bar80 / high-bar80 /
centre-bar75 / high-bar75; bar75 = 5 °C planning margin):

| Ambient | Shade | 400 W/m² | 800 W/m² |
|---|---|---|---|
| 25 °C | 1.00/1.00/1.00/1.00 | 1.00/0.92/1.00/0.72 | 1.00/0.64/1.00/0.46 |
| 30 °C | 1.00/1.00/1.00/0.80 | 1.00/0.72/0.95/0.53 | 1.00/0.46/0.76/0.28 |
| 33.7 °C (Columbia July avg high) | 1.00/0.85/0.97/0.65 | 1.00/0.58/0.77/0.39 | 0.82/0.32/0.59/0.16 |
| 35 °C (manual max) | 1.00/0.80/0.90/0.60 | 0.95/0.53/0.71/0.35 | 0.76/0.28/0.53/0.12 |

Planning rule derived (ESTIMATE, bench-gated): schedule on the
high-bar75 column until `thermal.py` replaces delta_ref. Corrected
Cycle 5 closing (the earlier ≤~25 °C sentence misread this table:
25 °C is the CENTRE-bar75 ceiling, 75−42−8; duty at 25 °C/800 W/m²
on high-bar75 is 0.46): full-duty sun patrol on high-bar75 needs
ambient ≤ 75−50−14 = ~11 °C, and at 33.7 °C in sun the supported
duty is ~0.16 — effectively "don't," patrol shade/morning/evening
instead. Above 35 °C ambient the manual ceiling forbids operation
regardless of SoC arithmetic.

### 1.3 Bank case temperature ESTIMATE

Bank in side pouch: case ≈ amb + 0.6·delta_solar (side pouch sees
less sun than top plate, ASSUMPTION) + self-heat 1/2/4 °C at 8 W
discharge (ASSUMPTION; bank internal resistance/cutoff UNKNOWN).

| Ambient | Shade | 800 W/m² |
|---|---|---|
| 25 °C | 26/27/29 °C | 28.4/31.8/37.4 °C |
| 30 °C | 31/32/34 °C | 33.4/36.8/42.4 °C |
| 35 °C | 36/37/39 °C | 38.4/41.8/47.4 °C |

No manufacturer thermal limit for the BOM bank is in the repo
(UNKNOWN — do not invent one). The high bar crosses the proposed
45 °C bench warn line (§3) only at 35 °C + full sun, but a bank
thermal cutoff mid-patrol is F1 (brain death) with a thermal cause,
so the bench must find the real cutoff behaviour, not assume it.

## 2. FMEA update — Cycle 3/4 mitigations re-scored honestly

Severity scale and no-RPN rule carry over from Cycle 2 (occurrence
data still does not exist). Two mitigations landed since:

- **Ack authentication (Cycle 4 Lane B, `test_cycle4_ack.py` 15/15
  mock):** resume-class actions require operator source + distinct
  ack token in prod wiring; dashboard/tunnel/brain/nav2 refused even
  with a correct token; 5 failures/60 s → 60 s lockout; anyone-can-
  stop preserved. PROVEN in mock only; transport wiring that
  constructs `source` server-side does not exist yet, so a caller
  lying `source="operator"` **with** the token can still ack
  (documented residual, cycle4-lane-b).
- **Gate time-confirmation (Cycle 4 Lane A):** obstacle-gate clear
  now needs 3 eligible frames **and** 3.0 s sustained clear
  (`clear_confirm_s`), ack arms but does not waive duration; frozen/
  backwards clock and >1 s frame gaps reset confirmation. PROVEN in
  mock/sim; real voxel rate/dropout statistics on an Air UNKNOWN.

Honest re-score: **neither mitigation reduces occurrence of any
hardware row F1–F12.** Ack auth does not stop a brownout; time-
confirm does not cool the Pi. What they change is (i) two software
rows Cycle 2 explicitly excluded, now scored below as F13/F14, and
(ii) second-order effects on F2/F3/F5 noted in-line. Claiming a
hardware residual-risk improvement from these would be padding.

| # | Change since Cycle 2 | Residual now (ESTIMATE/qualitative) |
|---|---|---|
| F1 Pi brownout/reboot (S4) | No change from ack/gate. `bank_runtime.py` now exists (mock + meter-CSV ingest), closing the "no script" detection gap; still zero real-bank data. | **High until bench** (unchanged) |
| F2 Pi thermal throttle (S3) | §1 model adds solar term Cycle 2 lacked: sun is centre-case-fatal ≥30 °C at 8 W. Gate time-confirm adds stationary dwell (≥3 s per clear, more on flicker) — if dwell posture is standing in sun, F2/F3 exposure grows; lying-in-shade standby rule (§1.2) is the countermeasure, unimplemented as policy. | **High in summer** (unchanged, better quantified) |
| F3 Dog pack reserve (S3) | Clear-confirm dwell + ack lockout (60 s) both burn pack while stationary; magnitude ESTIMATE small per event (idle 15/25/40 W ASSUMPTION ⇒ 60 s ≈ 0.25–0.67 Wh, <0.3% of BT2-05) but repeated flicker stops on a route are uncounted. % accuracy still UNKNOWN. | Medium (unchanged) |
| F4 Backpack mass/balance (S4) | No change. Energy model still says mass is cheap; dynamics still UNKNOWN. | Medium-high (unchanged) |
| F5 Mount shift/occlusion (S4) | Time-confirm mitigates the *consequence* of one sub-case: fresh-but-empty false-clear after occlusion/flicker now needs 3 s sustained empty to release, and ack cannot waive it. It does nothing for a mount that occludes persistently (gate correctly never clears — dog stranded, safe) or occludes vents (→F2). | Medium (consequence ↓ for transient false-clear only; occurrence unchanged) |
| F6 Bank empties first (S2) | `bank_runtime.py` verdict tiers (PASS_CENTER/PASS_LOW_ONLY/FAIL) now define the bench arbiter; §1.3/cold derate widen the runtime spread. No measured Wh yet. | Medium (unchanged until metered run) |
| F7 Pack wear (S2) | No change; cycle life still unpublished, prices stale-flagged. | Medium (unchanged) |
| F8 BT2-06 fit (S2) | No change; written-fit gate in `bom-final.csv` intact, no confirmation obtained, nothing bought. | Low if gate held (unchanged) |
| F9 Solar dock underdelivers (S1–2) | §1 solar term is the same sun heating the backpack: dock shade structure and patrol shade standby are one design problem, not two. Energy sizing unchanged. | Low (unchanged) |
| F10 Charging incident (S5) | No change. Still top of runbook by severity. | Low with discipline (unchanged) |
| F11 Cold capacity (S2) | Extended to companion bank (§1.1): centre runtime ~2.75–3.04 h at 5 °C ESTIMATE. | Low in Columbia (unchanged) |
| F12 Foot-pad wear (S3) | No change; lifespan UNKNOWN. | Medium (unchanged) |
| F13 **NEW** Unauthorised resume/ack (S4) | Was: any in-process caller could ack ESTOP/fall/link/restart latches. Now (mock-PROVEN): prod requires operator source + distinct ack token, non-operator sources refused with token, failures audited + lockout, stop never gated. Residuals: source is caller-declared until transport constructs it server-side (does not exist); sim bare-ack remains unauthenticated by design and must never ship as prod; token custody/rotation on the Pi is an ops procedure that does not exist yet. | Medium in mock; **UNKNOWN in any real deployment** until transport + token custody exist |
| F14 **NEW** False-clear release into obstacle (S4) | Was: 3-frame clear could release on flicker (Cycle 4 Lane A measured conditional collision 0.065 at `clear_confirm_s=0` in sim). Now: +3.0 s sustained clear, clock attacks reset, ack cannot waive. Residuals: a *persistently* empty-but-wrong voxel stream (sensor blind, not flickering) still confirms after 3 s — time-confirm cannot distinguish blind from clear; real dropout/flicker statistics UNKNOWN; added stop dwell trades against F2/F3. | Medium (sim-improved; blind-sensor case unmitigated) |
| F15 **NEW** Ack lockout / token loss delays legitimate resume (S2) | Attacker or fat-fingered operator triggers 60 s resume lockout; lost ack token = no resume path short of physical access/reprovisioning (procedure UNKNOWN). Bounded, fail-closed, anyone-can-stop unaffected — the safe direction, but a stranded-dog-in-sun scenario couples it to F2/F3. | Low-medium; needs a documented token-recovery procedure before real use |
| F16 **NEW** Solar-heated enclosure/bank cutoff (S3, =F1/F2 cause) | §1: sun adds ESTIMATE 1.6/6.7/17.3 W net at 800 W/m²; bank case high bar 47.4 °C at 35 °C+sun vs unknown cutoff. Mitigations are procedural (shade standby, schedule, light shell) and untested. | High in summer sun until thermal bench with solar load (lamp or real sun) |
| F17 **NEW** Ops surface: dashboard/systemd (S3) | Walk in `docs/reports/cycle5-lane-f.md`: dashboard is honestly MOCK-labelled with no motion path; systemd units are hardened to a floor but lack CapabilityBoundingSet/PrivateDevices/etc., uid serves unauthenticated `http.server` on loopback only. Risk is a future edit quietly widening bind/token scope — static tests (`test_cycle5_ops.py`) now pin the floor. | Low today (mock, loopback); rises the day a real adapter/token is wired — re-walk then |

## 3. Bench pass/fail thresholds (thermal + bank; proposed, ESTIMATE)

Existing bars stand (`hardware/bench/`, Cycle 2 table). Additions
from this cycle — all are **proposed thresholds to validate**, not
manufacturer specs; a pass without recorded bank/cable/ambient/
solar/load conditions is not a pass.

| Gate | Setup | Pass | Warn | Fail / next step |
|---|---|---|---|---|
| Thermal shade | `thermal.py --real`, in mount, 30 min at patrol load, ambient ≥30 °C (or chamber/lamp equivalent, recorded) | Peak SoC <75 °C, throttled flag `0x0` throughout | 75–80 °C or single throttle event: duty table (§1.2) high-bar75 becomes mandatory | ≥80 °C or repeated throttling: cooler/airflow redesign, retest; no summer patrol claim |
| Thermal solar | Same + 800 W/m²-class load (real sun with pyranometer/phone lux proxy recorded, or heat lamp at recorded distance — proxy error stated) | Peak SoC <80 °C at 30 °C ambient, 8 W | Passes only ≤25 °C ambient: schedule rule becomes a hard ops limit | Fails at 25 °C: light/reflective shell + shade-only patrol; F16 stays High |
| Thermal duty | Alternate 8 W / idle at §1.2 duty for worst planned ambient, ≥2 h | Peak (not average) SoC <80 °C; measured tau recorded | Peak within 3 °C of bar: lengthen standby blocks | Peak ≥80 °C: duty table void, re-derive from measured tau |
| Bank runtime | `bank_runtime.py --real --meter-csv`, exact bank+cable, 8 W profile, ambient recorded; repeat at ~5 °C and ~35 °C if chamber/fridge available | PASS_CENTER at 25 °C; PASS_LOW_ONLY or better at extremes; clean cutoff event, no thermal cutoff | PASS_LOW_ONLY at 25 °C: swap schedule on low bound | FAIL, brownout-band sag, or thermal cutoff before energy cutoff: bank/cable rejected for dog use |
| Bank case temp | Probe on bank case during runtime + solar runs | <45 °C throughout | 45–55 °C: shade/pouch redesign, shorten swap interval | >55 °C, swelling, odour, or cutoff: stop, bank rejected; do not charge a heat-soaked bank until case <35 °C (proposed rule, ESTIMATE) |
| Brownout under thermal load | `brownout.py --real` repeated hot (end of thermal soak, bank at low charge) | Throttled `0x0`, worst ≥4.75 V if metered, hot and cold | Passes cold only: hot-day swap earlier | Any hot-only failure: combo rejected — cold pass does not transfer |
| Mount heat | Fitted mount after solar soak; photo + strap-tension/deflection check vs cold baseline | No visible deflection/creep, clearances unchanged | Measurable creep: ASA over PETG, thicker section | Occlusion of LiDAR/camera/vents after soak: mount rejected (→F5/F2) |

Order unchanged: brownout → thermal (shade, then solar) → bank
runtime → YOLO → soak. Replace ASSUMPTION_SOC_DELTA_C, exponent,
delta_solar, ASSUMPTION_BANK_USABLE, and idle draw with measured
values as each gate lands; until then every number above stays
ESTIMATE and the high-bar75 planning column governs.

# Deep Cycle 2, Lane D — hardware/power/thermal/solar sensitivity + FMEA

2026-12-20. Owned files only; nothing else edited, no commit, no
purchases, no network price checks. All numbers ESTIMATE (low/center/
high) from `hardware/sensitivity.py`; inputs cited from CLAIMS.md,
HARDWARE-SPEC.md, bom-final.csv, MOUNT-WIRING-NOTES.md, solar-dock.md,
hardware/bench/. Coefficients the repo lacks are named `ASSUMPTION_*`
in code and flagged below — they are the bench shopping list, not data.

## Deliverables

- `hardware/sensitivity.py` — pure-stdlib model + CLI (`--json` too).
  Every output an `Estimate(low, center, high, unit, basis)`; ordering
  and finiteness enforced; NaN/inf/out-of-range inputs rejected.
- `hardware/test_sensitivity.py` — **28/28 pass**
  (`cd hardware && python3 -m unittest test_sensitivity`).
  Tests prove arithmetic, monotonicity, and calibration to repo-doc
  figures (solar table centers reproduced within 2 Wh; bank center
  inside spec's 2.5–3.5 h real range) — not hardware behaviour.
- `docs/research/cycle2-fmea.md` — 12-row FMEA + bench threshold table.

## Findings (ESTIMATE throughout)

1. **Plan on ~1 h, not 1–2 h, per stock pack.** BT2-05 to the
   governor's 30% reserve at full duty: **0.83/1.03/1.33 h**. The
   claimed 1–2 h is to empty; reserve discipline spends 70%. Duty
   cycle is the big lever: 0.5 duty → 1.39/1.79/2.38 h, 0.25 →
   2.08/2.81/3.92 h (idle draw 15/25/40 W is an ASSUMPTION — lying
   near-idle per solar-dock.md, no wattage in repo).
2. **Backpack mass is energetically cheap; that clears nothing
   dynamically.** 0→1.5 kg costs ~9% runtime center (mass-k
   ASSUMPTION 0.5/1.0/1.5 × m/15 kg). Balance/brake/gait effects are
   unmodeled and UNKNOWN — FMEA F4 stays open until T7/T10 with pack.
3. **Brownout is a cable problem before it is a bank problem.**
   Volts at Pi: 8 W → 4.68/4.94/5.12 V, 12 W → 4.52/4.86/5.08 V vs
   4.75 V bench bar. Worst-case cable (0.20 Ω ASSUMPTION) fails the
   bar even at 8 W average draw, before transient peaks. Current is
   fine until 15 W = the full 5V/3A bank class. Exact bank+cable
   bench gate is correctly the first hardware test.
4. **Summer thermal margin is decided by one unmeasured number.**
   SoC delta-over-ambient ASSUMPTION 35/42/50 °C → margin to 80 °C
   bar at July avg high 33.7 °C: −3.7/+4.3/+11.3 °C. Center passes,
   worst case fails, and July mean max 37.8 °C is over the manual's
   35 °C ambient ceiling regardless. 30 min in-mount soak at real
   ambient replaces the assumption; seasonal window rules stand.
5. **Companion bank usually outlasts the dog, not always.**
   37 Wh bank: 1.85/3.24/5.92 h (usable fraction ASSUMPTION
   0.60/0.70/0.80 calibrated to spec's real range). Low end (12 W
   draw) undercuts a duty-cycled dog — swap bank with every pack.
6. **Continuous patrol needs 3–4 stock packs, or 2 BT2-06 if fit is
   ever proven.** Claimed ~2 h BT2-05 charge vs ~1.03 h reserve
   runtime → rotation 3 center (3–4 range). BT2-06 (432 Wh claimed,
   1.5 h fast, fit UNPROVEN, written gate) → 2. Solar does not fix
   rotation: 400 W ESTIMATE Dec 792/1034/1230 Wh/day ≈ 4.4 BT2-05
   charges/day center — energy is ample, pack count and swap labour
   are the bottleneck (matches solar-dock.md).
7. **Cycle wear is a real budget line.** 4 h/day patrol =
   2.10/2.71/3.36 full-equivalent cycles/day. Against the lone
   secondary "200+ cycles" claim (cycle life unpublished, UNKNOWN):
   ~74 days single-pack-equivalent center, ~220 days/pack spread
   over a 3-pack rotation. Scenario arithmetic only.
8. **Cold is a minor Columbia factor.** At 5 °C manual floor,
   generic-derate ASSUMPTION gives ~0.85/0.90/0.94 capacity factor.
   Heat (F2/F10) dominates cold (F11) in this climate.

## BOM stale-price audit (read-only, no prices invented/checked)

`bom-final.csv`: 20 line items, **every one stale-flagged** —
13× RECHECK_BEFORE_ORDER, 3× NO_SOURCE_RECHECK, 1× NO_PRICE_NO_SOURCE
(A2 microSD, excluded from totals), 1× NO_SOURCE_CONFLICTING_PRICE
(Jetson alt, excluded), 1× CONFLICTING_SOURCES_NO_URL (BT2-06),
1× NO_SOURCE_ESTIMATE (solar dock $500–900). Tier totals Lean
$336–450 / Recommended $522–683 / Full $723–904 are ranges over
2026-12-20 draft prices; none may be quoted as current. Highest-risk
stale lines by decision impact: BT2-06 (fit + price both unresolved),
spare BT2-05 $500–750 (rotation needs 3–4 packs — multiply before
budgeting), Hailo 26 TOPS SKU $122–145 (wrong-SKU risk), solar dock
(unsourced). Recheck every price + written fit confirmations at order
time; this lane made no network price claims.

## Assumptions the bench must replace (in priority order)

1. Cable loop resistance + bank voltage under load (F1) — brownout.py.
2. SoC delta in mount at summer ambient (F2) — thermal.py.
3. Dog moving/idle draw W and battery %/h (F3) — T6/T10 logging.
4. Bank usable Wh to cutoff at 5–12 W (F6) — runtime bench (no script
   yet; FMEA flags the gap).
5. Mass-k, cold derate, solar chain-eff range — lower stakes, log
   opportunistically.

## Overclaim self-audit

No motion, runtime-on-hardware, fps, price-currentness, or BT2-06-fit
claim is made. Sensitivity ranges inherit repo CLAIMED inputs
(120–180 W, 236.8 Wh, PSH, 0.68) — if those are wrong, centers move;
widths are the honest part. FMEA severities are qualitative; no RPN.

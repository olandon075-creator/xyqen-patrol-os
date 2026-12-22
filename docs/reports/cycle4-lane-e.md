# Deep Cycle 4 Lane E — bank runtime-to-cutoff bench

MOCK/SYNTHETIC ONLY. No bank, Pi, meter, or dog was measured; no
purchase, no price claim, no motion claim. This closes the script
gap named in `docs/research/cycle2-fmea.md` (F6 + runtime row:
"bank Wh-to-cutoff … (no script yet)") and the CLAIMS Cycle-2
UNKNOWN "bank runtime-to-cutoff (no bench script yet)". The
UNKNOWN itself stays open until a real bank+cable runs it.

## Files (owned by this lane)

- `hardware/bench/bank_runtime.py` (new)
- `hardware/bench/test_bank_runtime.py` (new, 17 tests)
- this report

Bench suite after: 22/22 (5 existing + 17 new),
`python3 -m unittest discover -s hardware/bench -p 'test_*.py'`.

## What it does

Mock mode discharges a synthetic bank under a synthetic 4-phase
load profile (idle/patrol/burst/patrol_plus = 0.625/1.0/1.5/0.875
× draw; mean exactly draw_w; at the 8 W center draw the phases are
5/8/12/7 W, spanning sensitivity `COMPANION_DRAW_W`). Output is
labelled `source: mock-synthetic` with "NOT a measurement" in every
run. It computes, via one pure `evaluate()` shared with real logs:

- **Wh delivered** — trapezoid integration of watts over the log.
- **Runtime** to cutoff and average load.
- **Cutoff voltage sag** — volts at the cutoff sample and sag vs
  5.0 V nominal; min live volts excluding the final 120 s knee
  (`CUTOFF_GRACE_S`: sag inside the knee is a clean cutoff, sag
  earlier is prolonged brownout, counted in seconds below bar).
- **Thermal cutoff** — SoC reaching the 80 °C bar before energy
  cutoff ends the run as `thermal_cutoff`, verdict FAIL.
- **Verdict tiers** tied to `hardware/sensitivity.py` ESTIMATEs,
  imported (not copied) so thresholds cannot drift silently:
  runtime low/center/high from `companion_runtime_h`, delivered-Wh
  bars = bank_wh × `ASSUMPTION_BANK_USABLE` (0.60/0.70/0.80),
  brownout bar `BROWNOUT_MIN_V` 4.75 V, thermal bar `SOC_LIMIT_C`
  80 °C. `PASS_CENTER` (exit 0) / `PASS_LOW_ONLY` (meets low only:
  usable-fraction assumption optimistic, swap earlier; exit 1) /
  `FAIL` (below low, prolonged brownout, or thermal cutoff).
  1% integration tolerance on tier comparisons.

`--real` fails honestly (exit 1, `source: real-unavailable`,
named missing pieces) unless given `--meter-csv`: Wh delivered
cannot be derived from a Pi alone, so the real path is ingesting
an external USB power-meter log in the documented schema and
applying the same `evaluate()`. Mock-labelled rows are refused as
real data; malformed/missing-column CSVs fail with the reason.

## CSV log schema (real bench must produce this)

```
t_s,wall_iso,source,phase,volts,amps,watts,soc_temp_c,
bank_temp_c,throttled,cumulative_wh,event
```

`t_s` monotonic seconds; `volts`/`amps` at the Pi end of the cable
(watts recomputed as V×A on ingest, column advisory);
`soc_temp_c`/`throttled` from the Pi, `bank_temp_c` probe or
blank; `event` ∈ blank/`cutoff`/`thermal_cutoff`/`brownout_start`;
`source` is `meter` for real rows and never relabelled mock rows.
Mock `--csv-out PATH` writes the same schema. Record bank
model/serial, cable, ambient, and load with every real result —
a pass without its conditions is not a pass (bench README).

Real-bench procedure when parts exist (purchase approval first):
exact bank+cable, USB meter inline at the Pi end, Pi+Hailo under
patrol-representative load in mount, log ≥1 sample/min (1 Hz
preferred near cutoff) until bank cutoff, note ambient, then
`bank_runtime.py --real --meter-csv log.csv`. Replace
`ASSUMPTION_BANK_USABLE` / draw with the measured values in
sensitivity; until then the ESTIMATE ranges stand.

## Synthetic results (arithmetic checks, NOT measurements)

| Scenario | Verdict | Wh | Runtime | Notes |
|---|---|---|---|---|
| default (37 Wh, 8 W, usable 0.70, cable 0.10 Ω, 25 °C) | PASS_CENTER | 26.03 | 3.25 h | min live 4.783 V, cutoff 4.41 V (sag 0.59 V), peak SoC 67 °C |
| usable 0.60 (low ESTIMATE) | PASS_LOW_ONLY | 22.30 | 2.78 h | exits 1 by design |
| usable 0.50 | FAIL | 18.57 | 2.32 h | below low ESTIMATE |
| cable 0.20 Ω (high ASSUMPTION) | FAIL | 25.88 | 3.23 h | 3,900 s below 4.75 V: energy fine, voltage not — matches sensitivity "brownout is cable-resistance-bound" |
| cable 0.30 Ω | FAIL | 0.28 | 0.03 h | voltage collapse below 4.5 V floor, early cutoff |
| ambient 35 °C + SoC delta 50 °C (high ASSUMPTION) | FAIL | 3.20 | 0.40 h | thermal cutoff at 80.5 °C long before energy cutoff |
| `--real` (this VM) | — | — | — | exit 1, missing meter CSV + vcgencmd named |

Thresholds at defaults: runtime 2.775 / 3.2375 / 3.7 h,
delivered 22.2 / 25.9 / 29.6 Wh (low/center/high ESTIMATE).

## Limits / still UNKNOWN

- Synthetic bank voltage shape (5.18→5.02 V, knee in last 0.5% of
  usable Wh, 4.5 V hard floor) and SoC warm-up (τ=600 s) are
  labelled ASSUMPTIONs in code; a real bank may sag earlier,
  linger in the brownout band, auto-shutoff on low current during
  idle phases, or throttle output thermally — none modelled.
  Idle-phase auto-shutoff is a real-bank behaviour this bench
  will only catch on hardware (log would end live, no cutoff
  event, verdict by Wh/runtime delivered to that point).
- Burst phase caps draw_w at 10 W (1.5× burst ≤ 15 W 5V/3A class);
  a sustained 12 W draw is out of profile scope — use brownout.py
  for that bar.
- Meter ingest trusts meter volts/amps accuracy and timestamp
  monotonicity (validated increasing, not wall-clock sanity).
- No claim moves in CLAIMS.md: companion runtime, usable fraction,
  and brownout/thermal on exact parts remain UNKNOWN/ESTIMATE
  until the real run above.

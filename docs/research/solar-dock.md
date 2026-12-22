# Solar dock design — Columbia, SC (design only, nothing ordered)

Verdict: **solar belongs at the dock, not on the dog.** Onboard panel
(~0.15 m² usable back ⇒ ~30 W nameplate, 8–20 W real vs ~120–180 W patrol
draw ≈ +9 min per 90 min patrol, minus weight/heat/LiDAR penalties) stays
rejected. Dock solar charges spare official packs through the official
charger while the dog patrols on another pack (swap rotation).

## Columbia solar resource (sourced)

- Tilted south-facing panels: **~5.2 peak sun hours/day annual average**;
  December ~3.6–4.1, June ~5.7 (tilt-dependent). Flat-ground GHI is lower
  (~4.6 annual, ~2.5 Dec) — tilt matters, use ~30° south.
  Sources: NREL-based Columbia data — https://acrelume.com/solar-data/south-carolina/columbia
  (4.58 kWh/m²/day GHI, 5.2 PSH, monthly GHI table),
  https://solar-panel-calculator.com/city/columbia-sc-solar-calculator.php
  (NREL PVWatts, 5.19 PSH annual, 3.65 Dec, 1,441 kWh/kW/yr),
  https://solarplanbuilder.com/solar/south-carolina/columbia
  (5.2 PSH at 33°, Dec 4.1). Searched Dec 20, 2026; re-verify before buying.
- These are typical-year averages. A cloudy week produces a fraction of
  this; the dock is a supplement to grid charging, never the only source.

## Wh/day math (estimates, labeled)

Chain losses: panel→station charging ~0.85 × station inverter→official
charger→pack ~0.80 ≈ **0.68 panel-nameplate-to-dog-pack**. Shade, heat,
soiling, and a full station (curtailment) cut further.

`usable Wh/day ≈ panel Wp × peak sun hours × 0.68`

| Panels | Annual avg (5.2 PSH) | December (3.8 PSH) | June (5.7 PSH) | ≈ stock BT2-05 charges/day (236.8 Wh) annual/Dec |
|---|---|---|---|---|
| 200 W | 707 Wh/day | 517 Wh/day | 775 Wh/day | 3.0 / 2.2 |
| 300 W | 1,061 Wh/day | 775 Wh/day | 1,163 Wh/day | 4.5 / 3.3 |
| 400 W | 1,414 Wh/day | 1,034 Wh/day | 1,550 Wh/day | 6.0 / 4.4 |

In BT2-06 terms (432 Wh claimed): 400 W ≈ 3.3 charges/day annual,
2.4 in December — **if** BT2-06 Air fit is proven in writing first
(see `hardware/bom-final.csv` fit gate). Prior round-3 estimate
(~780 Wh/day, ~375 Dec) corresponds roughly to the 200 W row before
chain losses were itemized; the table above supersedes it.

Demand side: patrol draw ~120–180 W moving (stock pack 236.8 Wh =
1–2 h). At 150 W avg: 2 h patrol = 300 Wh, 4 h = 600 Wh, 6 h = 900 Wh
of pack energy/day. Duty-cycling (patrol 15 min/h, lie down between
rounds — balance-standing burns motor power, lying is near-idle) cuts
demand far cheaper than panels add supply.

## Recommended sizing

- **200 W + ~1 kWh station** — covers ~2–3 h/day patrol energy on
  annual average, ~2 h in December. Lean dock.
- **300–400 W + ~1 kWh station (~$500–900 claimed, unsourced estimate —
  recheck)** — covers 4–6 h/day duty-cycled patrol most of the year,
  December included at 400 W. Recommended if swap rotation (2 packs +
  9 A charger) is real; otherwise station sits full and extra panels
  are curtailed waste.
- Station inverter must sustain the fast charger's draw: 33.6 V × 9 A
  ≈ 302 W into the pack, so ≥400 W continuous AC output with headroom,
  pure sine preferred. Verify against charger nameplate before buying.
- Bottlenecks are storage (1 kWh ≈ 4 stock packs, less after losses)
  and swap labour (~2 min/pack), not panel watts beyond 400 W.

## Physical design

- Shade structure over dock: panels as the roof (30° south tilt),
  dog rests/charges packs in shade underneath — heat management and
  generation in one structure. Anchor for SC storm wind; no sail.
- Packs charge **removed from the dog**, official charger only, on a
  non-flammable surface, 0–45 °C, supervised. No charge-while-operating
  (unsupported on Air), no DIY pack wiring, no self-charging pile
  (incompatible with Air — EDU Plus only).
- Station + charger weatherproofed/ventilated; GFCI on any AC run;
  cables buried or ramped where the dog walks; AprilTag dock marker
  kept visible (panel shadow must not blind relocalization at patrol
  hours — check shadow path before anchoring).
- Grid fallback outlet at the dock: cloudy-week patrols charge from
  grid, solar offsets what it can. Do not size patrol commitments to
  December solar alone.

## Open / unverified

- Station/panel prices unsourced in this pass ($500–900 is a round-3
  estimate); exact SKUs, inverter rating, and panel dimensions need
  sourcing at approval time.
- BT2-06 energy/fit claimed, conflicting resellers — written fit gate
  in bom-final.csv applies before any sizing assumes it.
- Actual patrol W draw, charge efficiency, and station round-trip loss
  are unmeasured; first month logs (Wh in vs patrol hours) replace the
  0.68 factor with real numbers.

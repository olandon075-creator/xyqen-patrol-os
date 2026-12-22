# 6 — Solar dock

**Date:** 2026-12-21 · Design: `docs/research/solar-dock.md`.
Prices re-checked 2026-12-21.

## Recommendation
**Defer. Do not build yet.** Solar belongs at the dock, never on the
dog (onboard ≈ +9 min per 90 min patrol, minus weight/heat/LiDAR
penalties — rejected). But the dock only earns its keep with real
swap-rotation patrol hours, a second pack, and the 9A charger — none
of which exist yet (decisions 1 and 4 come first). Grid charging is
the baseline; solar is a supplement, never the only source.

## Fresh cost — prior estimate was low
Prior "$500–900" was an unsourced round-3 estimate. Fresh name-brand
pieces, 2026-12-21:
| Piece | Fresh price | Source |
|---|---|---|
| Renogy 200W N-Type rigid panel | **$179.99 ea; 2-pack $352.99** (400W total), listed available | https://www.renogy.com/products/renogy-n-type-solar-panel (crawl 10 d; other checks 2026-12-16/20 agree) |
| EcoFlow DELTA 3 Classic, 1,024 Wh, 1,800W AC | **$529** (reg. $599, holiday sale to Dec 25), in stock | https://us.ecoflow.com/products/delta-3-classic-portable-power-station (checked 2026-12-21) |
| Shade/mount structure, wiring, GFCI, anchoring | **unpriced — no quote** | — |

**400W + ~1 kWh station ≈ $882 before mount/wiring/tax**; 200W lean
≈ $709 before mount. Cheaper stations/panels exist but were not
verified for the one spec that matters: inverter must sustain the
fast charger's ~302W draw (≥400W continuous AC, pure sine preferred)
— verify against charger nameplate before any buy. Folding 400W
panels ($549–699 seen) are the wrong buy for a fixed dock; rigid is
cheaper per watt.

## Energy math (estimates, labelled)
Columbia ~5.2 peak sun hours/day annual, ~3.6–4.1 in December
(NREL-based, sourced in solar-dock.md, Dec 20 — re-verify before
buying). At 0.68 panel-to-pack chain efficiency: 200W ≈ 707 Wh/day
annual (~517 Dec), 400W ≈ 1,414 Wh/day (~1,034 Dec) — roughly
3–6 stock-pack charges/day annual. Demand: ~150W patrol draw means
2 h ≈ 300 Wh, 4 h ≈ 600 Wh. Duty-cycling (patrol 15 min/h, lie down
between rounds) cuts demand cheaper than panels add supply.
**Payback honesty:** solar here only offsets grid charging. Even at
an assumed $0.20/kWh, 400W saves ~$0.28/day of electricity — the
$882+ build takes **years** to pay back as energy. Its value is
autonomy/shade/outage resilience, not savings. Say so before buying.

## Risk
- Station sits full and panels curtail if patrol hours are low —
  wasted watts. Storage (~1 kWh ≈ 4 stock packs, less after losses)
  and swap labour (~2 min/pack) bottleneck before panel watts do.
- Packs charge removed from the dog, official charger only,
  non-flammable surface, 0–45 °C, supervised. No charge-while-
  operating, no DIY pack wiring, no self-charging pile (incompatible
  with Air). Storm anchoring, GFCI, cable routing, AprilTag shadow
  check all unbuilt/unpriced.
- BT2-06 sizing assumes decision 4's gate passes; until then size on
  BT2-05.

## What would change this
- Logged patrol/event schedule ≥2–3 h/day most days + second pack +
  9A charger in hand → 200W lean dock first, expand later.
- A verified cheaper station meeting the ≥400W pure-sine spec, or a
  priced shade-structure quote → re-cut total.
- Outage-resilience value to the household (station doubles as home
  backup) → could justify the station alone, panels later.

## Exact next action
Nothing to buy. After T0–T5 and one month of logged session hours
(Wh in vs patrol hours), Landon decides if hours justify a dock.
Until then: charge from grid, in shade, supervised — and if a station
is ever bought for home backup, pick one that also meets the dock
spec so the option stays open.

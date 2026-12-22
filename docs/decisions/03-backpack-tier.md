# 3 — Backpack tier

**Date:** 2026-12-21 · Prices re-checked 2026-12-21; stock is
search-index state (crawl ≤2 days old), not a live checkout guarantee.

## Recommendation
**Recommended tier (Pi 5 8GB + Hailo 26 TOPS), but buy nothing until
T0–T5 pass.** Lean tier is bench/handheld only (no Hailo = CPU
person-detection at claimed 5–8 fps); full tier buys GPS/AP/mic
upgrades before any measured need. If T4/T5 show camera/voxel streams
are weak, the backpack spec gets re-cut — that is exactly why it
waits.

## Fresh cost (excl. tax/shipping/microSD)
| Item | Fresh price | Source, 2026-12-21 |
|---|---|---|
| Vilros Pi 5 8GB starter kit (cooling case, 27W, 32GB) | **$249.99**, in stock, ships next business day | https://vilros.com/products/raspberry-pi-5-8gb-basic-starter-kit (crawl 22 h) |
| AI HAT+ 26 TOPS (Hailo-8) | **$121.50–144.50** by case variant, free shipping | https://vilros.com/products/raspberry-pi-ai-hat (crawl ≤22 h; confirm exact variant/case stack) |
| Anker A1259 10,000 mAh 30W ×2 | **$49.99 ea = $99.98**, in stock | https://www.anker.com/products/a1259-built-in-cable-power-bank-10000mah (crawl 1 d) |
| reSpeaker Lite | **$24.90**; Seeed stock unverifiable from listing, DigiKey showed 11 | https://www.seeedstudio.com/ReSpeaker-Lite-with-Raspberry-Pi.html (crawl 2 d) |
| Backpack mount print (PETG/ASA) | $20–60 **stale/unverifiable** — no print-service quote | `hardware/bom-final.csv` (2026-12-20) |
| Cables/straps/foam | $30–50 **unsourced estimate** | `hardware/bom-final.csv` |
| AprilTags print/laminate | $10–40 **unsourced estimate** | `hardware/bom-final.csv` |
| USB speaker | ~$13 **unsourced** | `hardware/bom-final.csv` |
| microSD 64–128GB A2 | **no price sourced — excluded** | `hardware/bom-final.csv` |

**Recommended total ≈ $569–682** + tax/shipping/SD. Prior claimed
range was $522–683; the low end rose because the Anker bank is $49.99
official, not the $26 low end in the draft BOM. Lean ≈ $360–450
(bench only). Full tier adds GPS ($70.95 stale), outdoor AP ($99.99
stale), XVF3800 delta — all 2026-12-20 figures, **not re-verified**;
do not quote a full-tier total until they are.

## Risk
- Pi 5 wants 5V/5A-class power; banks give 5V/3A class. Brownout under
  YOLO load is the known failure — exact bank+cable must pass
  `hardware/bench/brownout.py` before dog use. Two 10k banks hot-swap
  beats one 20k.
- Heat: active cooler mandatory, PETG/ASA never PLA, vents/LiDAR/
  camera clear, battery swap without removing backpack. Summer midday
  sun patrol is not supported (shade/morning/evening).
- Mount fit is unproven on this dog; fit-check dog OFF/lying first,
  clearance photos, only after T6-stage gating — backpack is not a
  first-boot item.
- Jetson Orin Nano Super stays excluded: more power/heat, price
  conflicting in BOM; revisit only with bench data showing Hailo is
  outgrown.

## What would change this
- T4 camera latency/fps or T5 voxel verdict fails → smaller/no
  perception backpack, or pause.
- Brownout bench fails on A1259 → different bank/UPS design, re-price.
- Money lane produces a paid event needing voice/greeting sooner →
  mic/speaker could jump the queue; autonomy parts still wait.

## Exact next action
Landon approves or defers **after** T0–T5 results, naming item +
amount ceiling (e.g. "Recommended tier, cap $700 before tax"). Then
re-check each link same-day, confirm Hailo variant + cooler/case
stack compatibility in the cart, and bench-build off-dog first.
Nothing is ordered by this package.

# Mount + wiring notes (Option A backpack) — prep, nothing ordered/printed

Source spec: `HARDWARE-SPEC.md`; prices/tiers: `bom-final.csv`.
**No ordering without Landon's approval. Prices below refreshed
2026-12-21 from `docs/decisions/03-backpack-tier.md` (search-index
crawls ≤2 days old then, not a live checkout guarantee); every
bom-final.csv row stays flagged RECHECK_BEFORE_ORDER / NO_SOURCE /
CONFLICTING. Recheck same-day before any order.**

## Tier totals (backpack only, from bom-final.csv ranges)

| Tier | Range USD | What it gets | Honest limit |
|---|---|---|---|
| Lean | ~360–450 | Pi 5 kit, 1× bank, mount, cables, tags | No Hailo → CPU person-detect 5–8 fps claimed; bench/handheld only |
| Recommended | ~569–682 | + Hailo 26 TOPS, 2nd bank, mic, speaker | The patrol build, only after T0–T5. Excl. tax/shipping + unsourced A2 card price |
| Full | **not quoted** | + XVF3800 (replaces Lite), GPS, outdoor AP | GPS/AP/XVF3800 figures are 2026-12-20, not re-verified; do not quote a full total until they are. GPS coarse-only; AP only if fence Wi-Fi measured weak |

Superseded 2026-12-20 ranges were Lean 336–450 / Recommended
522–683 / Full 723–904 (low ends used a $26 power-bank price that
fresh checks put at $49.99). Ranges are the truth until prices are
rechecked at order time. Dog accessories
(spare pack, fast charger, controller, pads, shield) and solar dock are
separate lines in the CSV, excluded above.

## BT2-06 written fit requirement (hard gate)

Resellers conflict on BT2-06 (15,000 mAh / 432 Wh claimed) fit for Air.
**Do not pay until the seller confirms in writing** (email/order note
kept with receipt):

> "Confirming BT2-06 fits the Unitree Go2 **Air** specifically — same
> battery bay and connector, recognized by Air firmware/BMS with correct
> charge reporting — and is returnable for full refund if the Air
> rejects it."

Same written-confirmation rule for: fast charger 9A SKU + BT2-05/BT2-06
compatibility, controller Air SKU (check box first — may be bundled),
Hailo 26 TOPS (not 13 TOPS 8L) SKU. No external pack ever wired into the
dog; official packs/chargers only; charge removed, 0–45 °C, shade,
supervised.

## Wiring

```
Power bank USB-C --(short right-angle cable, strain relief both ends)--> Pi 5 USB-C 5V
Pi PCIe/GPIO --> Hailo AI HAT+ (check cooler/HAT stack height + riser)
Pi USB --> reSpeaker mic        Pi USB --> USB speaker
Pi USB --> GPS NEO-M9N (full)   Pi Wi-Fi --> dog AP 192.168.12.1 or STA-L isolated SSID
NO connection to dog battery. NO tapping 28.8V. Ever.
```

- Shortest power cable that reaches; right-angle ends; velcro strain
  relief both ends; cable slack loop so gait vibration can't fret USB-C.
- Nothing routed near leg joints, LiDAR, camera, or vents. No cable
  crosses the battery door.
- Bench power = kit 27 W supply. Dog power = bank only, and only the
  exact bank+cable combo that passed `bench/brownout.py` under load.
- Hot-swap: second bank plugged before first removed **only if** bench
  test proves Pi doesn't reboot (UPS behaviour is claimed, not assumed).

## Mount

- PETG/ASA print (MakerWorld Go2 Air backpack STL as base), **never PLA**
  (SC summer heat softens it). Foam pad interface, 2 straps under torso
  (not legs), top plate Pi+HAT, bank low in side pouch, mic forward,
  speaker down/back, GPS antenna sky-facing (full tier).
- Mass budget ~1.05 kg of ~7 kg payload; keep low + centred over torso.
  Balance/heat are the real limits, not payload.
- Clearances, photo-verified fitted (dog off, lying) before T6 gate:
  LiDAR top/front fully clear, camera clear, vents clear, battery door
  swap without removing backpack, no leg/joint contact through gait.
- Fit sequence: print → bench assembly → weigh + balance on table mock →
  on-dog fit (off/lying) + clearance photos → shake test → supervised
  trot test → 30 min heat soak (`bench/thermal.py`) → timed battery swap.
  Backpack rides a moving dog only after runbook T6 passes handheld.
- Head shield / shells: patrol-safe only if LiDAR/camera stay clear in
  fitted photos. Costumes and panda skin = content-only, patrol off
  (panda disables obstacle avoidance).

## Assembly order (bench before dog)

1. Pi+HAT+cooler+SD bench build, Patrol OS mock, unit tests green.
2. `hardware/bench/` all four scripts in mock, then real-hardware modes
   when parts exist: brownout → thermal → YOLO → 24 h soak.
3. Print mount, fit electronics, cable dress, weigh.
4. Mic/speaker/GPS + dashboard-on-phone LAN check.
5. On-dog fit per above; runbook T0–T11 gates everything after.

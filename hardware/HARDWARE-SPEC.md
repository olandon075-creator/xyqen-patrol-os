# XYQEN Patrol OS — Go2 Air Onboard AI Hardware Spec v0.1
Draft Dec 20, 2026. No purchases made. **Partly stale (flagged
2026-12-21):** point prices here are superseded by `bom-final.csv`
ranges + `docs/decisions/03-backpack-tier.md` fresh totals
(Recommended ~$569–682); boot-to-patrol/Restart=always below is
superseded by D-003 (legacy live path closed, mock/idle units).
Prices approx, check before paying.
Dog: Unitree Go2 Air, brand new/sealed. Air has NO expansion power/Ethernet/SBUS, no voice/UWB. Brain rides on its back, own power, talks WebRTC over Wi-Fi. Payload ~7kg (10 max) — backpack budget ≤1.5kg.

## Architecture
```
[Phone/Browser] --HTTPS/WS (LAN or WireGuard)--> uid (dashboard)
                                                      |
[alertd ntfy] <-- brain (autonomyd FSM/routes) <--> perceptd (YOLO/track/voice)
                      ^ intents+heartbeat        ^ frames/voxels
                      |                          |
                 bodyd = WebRTC driver + SAFETY GOVERNOR (sole motion egress)
                      ||  Wi-Fi WebRTC (AP 192.168.12.1 or STA-L isolated)
                 Go2 Air stock firmware (balance/motors/sport API)
systemd: Restart=always, WatchdogSec, hardware watchdog. Storage SQLite WAL + audit JSONL.
```

## Two brain options
| | A: Pi 5 + Hailo (recommended) | B: Jetson Orin Nano Super |
|---|---|---|
| Compute | Pi 5 8GB + Hailo-8L 13 TOPS (AI HAT+) or 26 TOPS | Orin Nano 8GB, 67 TOPS |
| Person detect | YOLOv8n/s Hailo ~60-80fps claimed; CPU fallback 5-8fps | YOLO bigger models, TensorRT, more headroom |
| Power | 5V, ~5-12W load | 7-25W, needs 12V-ish PD trigger board |
| Weight | ~350g w/ cooler+HAT | ~500-700g w/ carrier+heatsink |
| Cost brain | ~$390-545 | ~$450-650 |
| Risk | Pi 5V/5A brownout on power banks — bench test | Heat/power complexity on a dog |
Verdict: A first. B only if perception outgrows Hailo.

## BOM (Option A recommended)
See bom.csv. Lean ~$390, recommended ~$675, full vision ~$845 (excl dog accessories: spare battery ~$500-750, fast charger ~$150-194, controller ~$250-379, foot pads ~$60/pair).
Links: Vilros Pi kit, Anker bank, Seeed reSpeaker, SparkFun GPS, TP-Link AP, MakerWorld backpack STL — in bom.csv.

## Budgets
Weight: Pi+cooler+HAT 350g, bank 200g, mount 250g, mic/speaker 150g, cables/GPS 100g = ~1.05kg. Margin to 7kg huge; balance/heat are the real limits, keep mass low+centered.
Power: Pi+Hailo ~8W avg patrol, 37Wh bank = ~3-4h ideal, 2.5-3.5h real — outlasts dog 1-2h. Two 10k banks hot-swap > one 20k.
Thermal: active cooler mandatory SC heat; PETG/ASA mount not PLA; vents clear; throttle test 30min YOLO+WebRTC decode, target <80C no throttling; shade/standby rules summer.

## Wiring
```
Power bank USB-C PD --(short right-angle cable, strain relief)--> Pi 5 USB-C 5V
Pi GPIO/PCIe --> Hailo AI HAT+     Pi USB --> reSpeaker mic / USB speaker
Pi USB --> GPS (optional)          Pi Wi-Fi --> Go2 AP or home AP (STA-L)
NO connection to dog battery. NO tapping 28.8V. Ever.
```
Cable rules: shortest possible, right-angle, velcro strain relief both ends, nothing near joints/LiDAR.

## Mount design
3D-printed PETG backpack (MakerWorld Go2 Air backpack STL as base), foam pad interface, 2 straps under torso (not legs), top plate Pi+HAT, bank in side pouch low, mic forward, speaker down/back, GPS sky-facing.
Clearances: LiDAR top/front fully clear, camera clear, vents clear, battery door swap without removing backpack, no leg/joint contact through full gait, center of mass over torso center.
Test: shake test, trot test supervised, 30min heat soak, battery swap timed.

## Network
Phase 1 AP mode: Pi joins dog AP 192.168.12.1, app closed, one WebRTC client.
Phase 2 STA-L: dog+Pi on isolated SSID/VLAN, router blocks dog MAC from internet, disable auto-update in app, static DHCP leases, 5GHz, AP placed for yard coverage (EAP603 outdoor if fence weak).
Remote: WireGuard to node Landon controls; tunnel has NO motion permission by default; motion needs local session token.

## Software on backpack
Patrol OS v0 services (bodyd/governor, brain, perceptd, uid, alertd, schedd), boot-to-patrol systemd units in ../systemd/, secret.env 0600 loader, SQLite audit, dashboard true-black PWA, OTA = git pull + rollback script for OS only (never dog firmware).

## Assembly steps
1. Bench-build Pi+HAT+cooler+SD, flash OS, install Patrol OS mock, run tests.
2. Power-bank brownout test under YOLO load, pick bank+cable that holds 5V.
3. Print mount PETG, fit foam/straps, mount electronics, cable dress.
4. Mic/speaker/GPS test, dashboard on phone via LAN.
5. Weigh full backpack, record; balance check on table mock (box same footprint).
6. Only then on-dog fit (dog off, lying), clearance photos, battery swap test.

## Bench test plan (before dog arrives)
- Mock patrol 24h soak, fault injection (kill brain/bodyd, stale voxel, dead-man).
- YOLO benchmark fps/temp/power on recorded clips day/night.
- WebRTC driver install pinned, examples read (no dog), AES key fetch procedure rehearsed (own account only).
- Power: runtime to bank cutoff, hot-swap without Pi reboot (UPS behavior test), thermal soak.
- Dashboard e-stop latency LAN, alert to phone <2s LAN.
- AprilTag print/laminate, detection distance test.

## First-boot-on-dog integration (T0-T11)
Sealed unit: bind in app own account, record firmware/serial privately, DECLINE updates, fetch AES key if fw>=1.1.15, block dog internet, close app, Pi AP connect, read-only state -> camera -> LiDAR voxel/pose -> stand/stop/damp -> 0.2m/s leg + halt timing -> link-kill test -> e-stop paths -> cardboard obstacle -> 3m leg -> 10m loop. Pass/fail per Claude plan section 7. Backpack mounted only after T6 passes handheld/laptop first.

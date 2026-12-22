# Drone Lane Research — DJI Models + SDK vs Unitree Go2 Air Patrol OS Teaming

**Date:** 2026-12-21 (web research, US market)  
**Scope:** Research only. No purchase. No code / STATUS / CLAIMS edits.  
**Question:** Which drone can a Pi/Android companion actually command programmatically to team with a Go2 Air ground patrol, vs which is DJI Fly / Pilot 2 manual-only?

> Flight-time, range, sensing and zoom figures below are manufacturer lab maxima unless noted. Real patrol endurance is materially lower (wind, hover, reserve/RTH, payload, cold). Prices are snapshots with source + date — US DJI stock/pricing in late 2026 is volatile (see FCC Covered List, §7). Verify live stock, controller in the box, and firmware before any buy decision.

---

## 1. Verdict up front

**Proven (primary DJI docs):**

1. **Only three consumer DJI aircraft are in Mobile SDK v5 (MSDK v5): Mini 3, Mini 3 Pro, Mini 4 Pro.** Air 3, Air 3S, Mavic 3 / 3 Classic / 3 Pro, Mavic 4 Pro, Mini 5 Pro, Neo, Flip etc. have **no MSDK** — DJI Fly only for direct control. A third party can at most plan a waypoint KMZ and hand it to DJI Fly to execute; it cannot stream virtual-stick commands, read live telemetry via SDK, or react to the Go2 in real time. [S1][S2][S3]
2. **Enterprise DJI is the programmable lane:** Mavic 3E/3T/3TA, Matrice 4E/4T, Matrice 30/30T, Matrice 300/350 RTK, Matrice 400 are in MSDK v5, and most also have Payload SDK (PSDK) via E-Port and Cloud API via Pilot 2. [S1][S2][S4]
3. **MSDK v5 is Android-only.** No iOS. For Mini 4 Pro it requires the **RC-N2 (or RC-N3 in newer MSDK)** phone-clamp controller — **not** the DJI RC 2 screen controller. Buying the wrong combo silently kills programmability. [S2][S3][S5]
4. **A Raspberry Pi cannot directly command any current DJI consumer/enterprise drone over USB/serial.** The Pi-on-Go2 must talk over a network/API *we* build to (a) an Android device running our MSDK v5 app wired to the RC, or (b) an onboard PSDK computer (e.g. DJI Manifold 3 on Matrice 4), or (c) a Cloud API gateway (Pilot 2 controller online). There is no MAVLink port on DJI aircraft in this class.
5. **Onboard SDK (OSDK) is legacy/dead for new buys:** last release 4.1.0, 2021-02-02, Matrice 300 RTK / 210 V2 class only. DJI migrated OSDK functions to PSDK v3. Do not plan a new Patrol OS drone around OSDK. [S4]
6. **Thermal + programmable + current = Matrice 4T** (or used Mavic 3T). No consumer DJI in the list has thermal. Autel EVO Lite 640T is the cheaper thermal alternative; Skydio X10 is enterprise-only and ~$15k+.

**Recommendation tiers (detail §9):**

| Tier | Pick | Why |
|---|---|---|
| Budget scout (programmable) | **DJI Mini 4 Pro + RC-N2** (~$759) | Only cheap, current, MSDK-v5 consumer drone. Daylight visual scout over/around Go2. No thermal, no RTK, weak wind/night. |
| Best teaming (value) | **Used Mavic 3T** if verified, else **Matrice 4T** | Thermal, MSDK+PSDK+Cloud API, RTK (optional module on 3T / built-in on 4T), real waypoint/virtual-stick. 3T is discontinued/sold-out new in US — used risk. |
| Enterprise | **Matrice 4T + Manifold 3** (add LR-01 obstacle module only after payload check) | Onboard Jetson-class compute (100 TOPS claimed), PSDK advanced flight control, Cloud API flight control, built-in RTK, thermal+zoom+LRF. ~$6.8–7.8k + ~$1.4–1.8k. |
| Do NOT buy for teaming | Air 3S, Mavic 4 Pro, Mini 5 Pro | Excellent cameras, **zero SDK**. Fly-only. Buying one for Patrol OS autonomy is buying a manual camera. |
| If DJI lock-in unacceptable | DIY ArduPilot/PX4 quad | Only route to full MAVLink/Pi-onboard control, at cost of integration, sensing, camera, weatherproofing, RID compliance work. |

---

## 2. How teaming would actually work (architecture truth)

```
Go2 Air (companion Pi, Patrol OS)
   |  our own LAN/Wi-Fi API: tasking, telemetry, detections, geofence, abort
   v
Android phone/tablet OR enterprise RC running OUR MSDK v5 app  --USB-->  DJI RC-N2 / RC Pro Ent / RC Plus 2  --O3/O4 radio-->  DJI aircraft
   OR
Manifold 3 / PSDK payload computer ON the aircraft (Matrice 4)  <--E-Port-->  flight controller
   OR
Our server --DJI Cloud API--> Pilot 2 on enterprise RC (online, operator authorizes) --> aircraft
```

- **MSDK path:** Android app owns virtual stick (5–25 Hz recommended for advanced param), waypoint missions (WPML/KMZ), camera/gimbal, telemetry keys, video stream. Pi is a client of that app, never of the drone directly. Latency/failure domain includes phone, USB cable, RC, and DJI radio link. Human pilot with sticks must be able to override — virtual stick yields near restricted zones / on RC takeover. [S6]
- **PSDK path:** Payload computer rides the aircraft, talks E-Port (UART/USB). Basic functions on third-party boards; **advanced functions (incl. flight control, camera management) on Matrice 4E/4T require Manifold 3** per DJI capability table. Payload mass budget is tiny: Matrice 4 max payload ~190–200 g, Mavic 3E/3T ~130–135 g — a Pi + battery + mount does not casually fit, and power/connector are DJI E-Port, not USB-C PD. [S4][S7]
- **Cloud API path:** Enterprise only, Pilot 2 gateway must be online and operator authorizes cloud control (popup). Matrice 4: cloud flight + payload control (DRC stick, fly-to, orbit, one-key takeoff). Mavic 3 Enterprise: **payload/gimbal only via cloud, no flight sticks**; Matrice 30 similarly no remote flight sticks in third-party live integrations. Consumer Fly aircraft: no Cloud API pairing/telemetry at all. [S8][S9]
- **KMZ hand-off path (no-SDK drones):** Plan waypoints on desktop (Litchi Hub / Dronelink export), import into DJI Fly/Pilot 2, human presses GO. Pre-planned route only — no Go2-reactive retasking, no live detection loop. Useful for a fixed yard sweep, not teaming. [S3][S10]

Safety/regulatory note (not legal advice): US operation still needs FAA registration/RID as applicable, Part 107 if not purely recreational, VLOS, airspace authorization (LAANC) where required. DJI GEO warnings ≠ FAA authorization (§6).

---

## 3. Models compared

Prices US, snapshot dates in notes. “SDK” = direct programmatic flight control (MSDK v5 unless noted).

| Model | US price (source/date) | Weight | Camera / thermal | Obstacle sensing | Max flight (rated) | RTK | RID built-in | Programmable? |
|---|---|---|---|---|---|---|---|---|
| **Mini 4 Pro** | $759 RC-N2 / $1,099 Fly More RC 2 / $1,159 Fly More Plus — DJI store listing, checked Nov 23 2026 in review; DJI store showed out of stock. [S11] | <249 g std battery; >249 g with Battery Plus | 1/1.3" 48 MP, 4K/60 HDR, 4K/100 slo-mo. No thermal, no tele | Omnidirectional binocular vision + bottom 3D IR. Daylight/dusk (lux >15 class) | 34 min std / 45 min Plus | No | Yes, but only activates with Battery Plus; std-battery recreational = no registration/RID; Part 107 = register + RID (Plus or module) [S12] | **Yes — MSDK v5, Android + RC-N2/N3 only** |
| **Air 3S** | $1,099 RC-N3; $1,399 Fly More RC-N3; $1,599 Fly More RC 2 — Nov 2026 check. [S13] | 724 g | 1" 50 MP wide 24 mm + 1/1.3" 48 MP 70 mm tele, 4K/60 HDR. No thermal | Omnidirectional vision + forward LiDAR (night) | 45 min | No | Standard RID, always on [S12] | **No. DJI Fly only** (waypoint KMZ hand-off only) |
| **Mavic 4 Pro** | $2,199 base RC 2 at djiusa.com (licensed reseller, not DJI store), $2,059 B&H search result, Fly More $2,899, Creator $3,999 — Oct 31 2026. [S14] B&H listing crawled Dec 2026 showed Creator $4,999 / base ~$1,979 used — price spread = verify. | 1,063 g | 100 MP 4/3 Hasselblad 28 mm + 70 mm + 168 mm tele, 6K/60 HDR. No thermal | Omnidirectional low-light fisheye (0.1 lux claimed) + front LiDAR + bottom IR | 51 min (hover 45) | No | Standard RID [S12] | **No. DJI Fly only** |
| **Mavic 3E** | New: sold out at main US dealers Oct 2026; listing $4,950 (Drone Nerds), open-box $3,300 sold. [S15] | 915 g (MTOW 1,050 g) | 4/3 20 MP mechanical shutter wide + 12 MP 56× hybrid zoom tele. No thermal | Omnidirectional APAS 5.0, 6 fisheye | 45 min (hover 38) | Optional module, cm-level | Standard RID | **Yes — MSDK v5 + PSDK (E-Port) + Cloud API (payload)** |
| **Mavic 3T / 3TA** | New: sold out/unavailable Oct 2026; 3T listing $7,989, 3TA $6,700 (Drone Nerds) / $6,799 sale listing. [S15] | 920 g (MTOW 1,050 g) | 1/2" 48 MP wide + 56× zoom + **640×512 thermal, 30 Hz, ≤50 mK** | Omnidirectional APAS 5.0 | 45 min | Optional module (DJI: 3T RTK cannot guarantee survey accuracy) | Standard RID | **Yes — MSDK v5 + PSDK + Cloud API (payload)** |
| **Matrice 4E** | $5,189 (Global Drone HQ, Oct 2026); $5,099 Dronefly; $4,939 Maverick list — Nov 1 2026 roundup. [S16] | 1,219 g (MTOW 1,420 g std props) | 4/3 20 MP mechanical shutter wide + 70 mm + 168 mm (112× hybrid), 1,800 m LRF. No thermal | Omnidirectional binocular + bottom 3D IR; optional LR-01 rotating LiDAR + mmWave module (225 g) | 49 min (hover 42) | **Built-in** | Standard RID [S12] | **Yes — MSDK v5 + PSDK + Cloud API (flight+payload)** |
| **Matrice 4T** | $7,849 kit (Global Drone HQ Oct 2026); $6,999 Dronefly/AERO; $6,789 Maverick list — Nov 1 2026. [S16] | 1,219 g | 1/1.3" 48 MP wide + 70/168 mm + **640×512 radiometric thermal (1280×1024 super-res), NIR light**, 1,800 m LRF | Same as 4E | 49 min | **Built-in** | Standard RID | **Yes — MSDK v5 + PSDK + Cloud API (flight+payload)** |
| **Matrice 30 / 30T** | 30T $12,602 combo (Atlanta Hobby/Global Drone HQ 2026), $11,656 no-battery, $13,999 list (Maverick). [S17] | 3,770 g w/ 2 batteries (MTOW 4,069 g), IP55, −20…50 °C | 12 MP wide + 48 MP zoom (200× hybrid) + 30T: **640×512 thermal** + LRF | 6-direction sensing, ADS-B receiver (AirSense) | 41 min (hover 36), hot-swap batteries | Built-in (dual-antenna class) | Standard RID | **Yes — MSDK v5 + PSDK + Cloud API; Edge SDK listed** |

Notes:
- Matrice 4 base aircraft is **not IP55** in dealer spec tables (IP55 applies to 4D dock series / Manifold 3 / LR-01 module in stated combos). Do not assume rain flight on 4E/4T. Matrice 30T and Skydio X10 are the IP55 airframes here. [S18]
- Mavic 3 Enterprise is succeeded by Matrice 4 (Jan 2025) and discontinued/sold-out new in US dealer checks Oct 2026 — batteries, props, RC Pro Enterprise support horizon is a buy risk. [S15][S18]
- Mini 4 Pro waypoint flight exists in DJI Fly (map pin / fly-to-pin, camera actions, RTH/continue on signal loss) *in addition to* MSDK missions — good fallback if our app fails. [S19]

---

## 4. SDK truth table

| Aircraft | MSDK v5 (Android) | PSDK (onboard payload) | OSDK | Cloud API | UXSDK / Pilot plugin | Direct Pi control |
|---|---|---|---|---|---|---|
| Mini 3 / 3 Pro | Yes (RC-N1; 3 Pro also RC Pro) | No | No | No | No (consumer) | No — via Android app |
| **Mini 4 Pro** | **Yes (RC-N2, RC-N3)** | No | No | No | No | No — via Android app |
| Air 3 / 3S | **No** | No | No | No | No | No |
| Mavic 3 / Classic / Pro (consumer) | **No** | No | No | No | No | No |
| Mavic 4 Pro, Mini 5 Pro, Neo, Flip | **No** | No | No | No | No | No |
| Mavic 3E/3T/3TA | Yes (RC Pro Enterprise) | Yes, E-Port, max payload ~130–135 g | No | Yes, payload-only remote control | Pilot 2 ecosystem | No — Android/Cloud/PSDK board |
| Matrice 4E/4T | Yes (RC Plus 2) | Yes, E-Port + E-Port Lite; **advanced = Manifold 3** | No (PSDK is successor) | Yes, flight+payload | Pilot plugin named for 4E/4T/4D/400/5T (see caveat) | No — Android/Cloud/Manifold |
| Matrice 30/30T | Yes (RC Plus) | Yes, E-Port, ~299 g payload | No | Yes (no cloud flight sticks) | Pilot 2 | No |
| Matrice 300 RTK | Yes | Yes | **Yes (legacy)** | Yes | Pilot 2 | Via OSDK/PSDK board only |
| Matrice 350 RTK / 400 | Yes | Yes | No | Yes | Pilot 2 / plugin (400) | Via PSDK/Manifold |

Sources: DJI Product SDK Compatibility table [S1]; MSDK 5.21.0 release notes 2026-12-01 supported list [S2]; PSDK capability/product tables [S4][S7]; Cloud API product support + DRC docs [S8].

### 4.1 Mobile SDK v5
- **Proven:** Current release in research window 5.21.0 (2026-12-01). Supported: Matrice 5T, Mavic 3TA, Matrice 400, Matrice 4D/4TD, Mini 4 Pro, Matrice 4E/4T, Mini 3 Pro, Mini 3, Mavic 3M, Mavic 3 Enterprise, Matrice 30, Matrice 300/350 RTK (+ H30 payloads). [S2]
- **Consumer limit is explicit:** DJI SDK team, Oct 2025: consumer MSDK = Mini 3 + RC-N1, Mini 3 Pro + RC-N1/RC Pro, Mini 4 Pro + RC-N2 only; other consumer aircraft/controllers not supported. RC-N3 for Mini 4 Pro was “in progress” then appears in 5.21 list — verify exact firmware/controller combo at build time. [S3]
- **Android-only, 64-bit.** iOS MSDK v5 does not exist. Screen controllers DJI RC / RC 2 are locked to DJI Fly and cannot run third-party MSDK apps; enterprise RC Pro Enterprise / RC Plus / RC Plus 2 can run Android MSDK apps (Dronelink workflow evidence). [S5][S10]
- Capabilities: KeyManager telemetry/settings, camera/gimbal, **WaypointMissionManager (WPML/KMZ)**, **VirtualStickManager** (normal + advanced param, 5–25 Hz), takeoff/land/RTH, video stream, simulator (requires physical aircraft connected — sim runs on flight controller). [S6]
- **Virtual-stick obstacle-avoidance caveat (important):** DJI docs state obstacle avoidance in virtual-stick mode is currently supported only on M300 RTK, M350 RTK, M30 series, Mavic 3E series, Mavic 3M (firmware conditions apply). **Mini 4 Pro and Matrice 4 are not in that list** — assume our virtual-stick flight on Mini 4 Pro / Matrice 4 does **not** get APAS bypass unless DJI docs/firmware at build time prove otherwise; waypoint missions and manual flight have their own avoidance behavior. Also virtual stick is revoked near restricted zones (~30 m) in favor of RC. [S6]
- Developer registration/app key, DJI account, and firmware version pinning are required operational overhead. SDK support can be withdrawn per model — Mini 5 Pro exclusion proves newer ≠ supported.

### 4.2 Payload SDK (PSDK) / Onboard SDK (OSDK)
- **PSDK** is the current onboard lane: payload computer on E-Port/E-Port Lite/gimbal port, C/C++ libraries, message subscription, camera/gimbal management, flight control, waypoint, MOP data channels, power management. Function level varies sharply by aircraft/port. [S4][S7]
- Matrice 4E/4T + third-party board = **basic functions only**; advanced (flight control, basic camera management, network, etc.) requires **Manifold 3**. Same pattern Matrice 400/4D. Mavic 3E/3T and M30/30T E-Port support flight control in PSDK table without Manifold. [S4]
- **Manifold 3 (claimed specs):** 120 g, Jetson Orin NX class, up to 100 TOPS INT8 sparse, 16 GB RAM, 256 GB SSD, IP55, 33 W rated, Linux, PSDK 3.12+/JetPack 5.1.3, supports Matrice 400/4E/4T/4D/4TD. US price ~$1,443 (DroneXL Oct 2025) to $1,799 (Dronefly listing). Note 120 g consumes most of Matrice 4's ~190 g payload budget before mount/cables; combining Manifold 3 + LR-01 (225 g) exceeds stated payload — **unknown/not assumed compatible together**. [S20]
- **OSDK:** last release 2021, M300/210 V2 only, DJI recommends migration to PSDK v3. Ignore for new procurement except used M300 fleets. [S4]

### 4.3 UXSDK / Pilot Plugin
- Classic UXSDK (prebuilt flight UI widgets) lists older aircraft (Air 2S, Mini 2, Mavic 2, M300, Phantom 4 RTK…) — not the current Mini 4 Pro / Matrice 4 path. [S4]
- Current direction is **DJI Pilot Plugin** (MSDK 5.20+, late 2026): standalone Android plugin app beside Pilot 2 on enterprise RC, floating-window custom UI, map widgets, AR projection, camera-view drawing, dialogs, wayline import, plus native MSDK capabilities. DJI announcement names Matrice 5T/4E/4T/4D/400, but compatibility table in launch coverage listed only Matrice 5T — **claimed vs proven gap; do not architect Patrol OS UI on Pilot Plugin until DJI table shows the exact aircraft/RC/Pilot version**. A standalone MSDK app remains the controllable path. [S21]

### 4.4 Waypoint missions
- **MSDK/WPML:** programmatic waypoint missions with actions, KMZ-defined, on supported aircraft. Enterprise Pilot 2 wayline missions are richer (mapping/oblique, Smart 3D Capture on 4E).
- **DJI Fly onboard waypoints:** Mini 4 Pro, Air 3/3S, Mavic 3/4 Pro, Mini 5 Pro class — human-planned/executed in Fly, KMZ import possible via third-party planners. No live retasking. [S3][S10][S19]
- For Go2 teaming, waypoint = pre-planned yard sweep / orbit point; virtual stick = reactive follow/offset from Go2 position. Only MSDK/PSDK aircraft can do the second.

### 4.5 RTK
- Mini 4 Pro / Air 3S / Mavic 4 Pro: **no RTK** (GNSS hover ±0.5 m class). Relative-to-Go2 positioning must come from vision/telemetry fusion, not cm GNSS.
- Mavic 3E/3T: optional RTK module (top port — conflicts with speaker/PSDK accessory on same port), 1 cm + 1 ppm H / 1.5 cm + 1 ppm V claimed with base/NTRIP; 3T accuracy caveat above. Needs D-RTK 2 base or NTRIP service (extra cost/coverage unknown in Columbia, SC — verify).
- Matrice 4E/4T, Matrice 30/30T: RTK built-in, same correction-source requirement. RTK helps repeatable routes/geofence, does not solve obstacle avoidance or BVLOS legality.

---

## 5. Camera / thermal / night — patrol relevance

- **Daylight identification:** Air 3S/Mavic 4 Pro cameras beat Mini 4 Pro (telephoto standoff), but no SDK negates it for autonomy. Mini 4 Pro wide-only = must fly closer/lower for ID, more noise/privacy footprint.
- **Night:** Mini 4 Pro sensing is daylight/dusk; Air 3S forward LiDAR and Mavic 4 Pro 0.1-lux sensing are better but Fly-only. Matrice 4T NIR light + thermal + Night Scene is the programmable night option; Mavic 3T thermal without NIR. Matrice 30T adds IP55/cold.
- **Thermal:** 640×512 radiometric on Mavic 3T, Matrice 4T, Matrice 30T, Autel 640T/Max 4T, Skydio X10. This is the person/vehicle/animal detection sensor for yard patrol after dark. No thermal = daylight scout only, honest label required.
- **Zoom/LRF:** Matrice 4T 168 mm tele + 112× hybrid + 1,800 m LRF gives standoff ID and target geolocation for Go2 tasking; Mini 4 Pro digital zoom does not.

---

## 6. Remote ID + GEO/geofencing

- **RID (proven):** All ≥250 g DJI models here have Standard RID built-in and FAA-accepted declarations (Air 3S, Mavic 4 Pro, Mavic 3 Enterprise, Matrice 4E/4T, Matrice 30/30T). Mini 4 Pro has RID hardware/declaration but broadcasts only with Battery Plus; standard-battery recreational flight is exempt from registration/RID, Part 107 flight is not. RID cannot be turned off on Standard RID aircraft; preflight RID self-test failure blocks takeoff. [S12]
- **GEO (proven change):** Jan 13 2025 DJI replaced US geofencing data with FAA data; former Restricted/No-Fly Zones became Enhanced Warning Zones (pilot confirms in app). Nov 17 2025 same worldwide. GEO Unlock Request service retired early 2026. Some Regulatory Restricted Zones (e.g. prisons) still prohibit flight. **Acknowledging DJI warning ≠ FAA authorization** — LAANC/waiver still required where applicable. Old firmware/FlySafe DB can still hard-block; keep updated. [S22]
- Autel historically ships without DJI-style NFZ locks (dealer/guide claim) — pilot still bound by FAA rules. [S23]

---

## 7. US availability risk — FCC Covered List

**Proven:** Dec 22 2025 FCC added foreign-produced UAS + critical components (incl. Section 1709 equipment naming DJI/Autel) to Covered List. New models cannot get FCC equipment authorization; **previously authorized models can still be imported, sold, bought, flown**, and firmware updates continue under waiver (reported to at least Jan 1 2029). July 2026 FCC proposal (DA 26-758) would stop sales of certain already-marketed categories (thermal/LiDAR/dock/swarming/heavy) if adopted — no adopting order found in checks through Dec 14–16 2026. [S24]

Implications:
- Mini 4 Pro / Air 3S / Mavic 3 Enterprise / Matrice 4 / Matrice 30: pre-listing authorized class — buyable where stock exists, but DJI US store stock is thin/out, reseller pricing spreads are wide, and future DJI models (Mini 5 Pro, Mavic 4 Pro US launch was already restricted) may never get US authorization.
- Thermal DJI (4T/3T/30T) carries proposal risk for *future sales*, not for continued use of an owned aircraft per current sources. Do not panic-buy; do verify seller is legit US stock with warranty/RID declaration, not grey import with region/firmware issues.
- This is research summary, not legal advice. Re-check FCC/FAA status at purchase time.

---

## 8. Alternatives if DJI locked

### 8.1 Autel (EVO Lite / Lite 640T / Max 4T)
- **Claimed prices (Oct–Nov 2026 guides/listings):** EVO Lite+ from $1,149 (835 g, 1" 20 MP, 40 min, 3-direction sensing); EVO Lite 640T Enterprise from $3,359 (866 g, 640×512 thermal, 40 min) — cheapest 640 thermal here; EVO Max 4T V2 $5,399–$5,699 listing / Max 4T XE $8,999 guide (1,635 g class, 640 thermal + 10× optical zoom + LRF + radar avoidance + A-Mesh, 42 min). Price variance by bundle/dealer is large. [S23][S25]
- **SDK (proven existence, maturity unknown):** Autel Mobile SDK v2.5.100 (Dec 2024) supports EVO Lite Enterprise, EVO Max, Alpha; waypoint, camera/gimbal, RTK manager, mesh multi-drone interfaces. Autel PSDK supports EVO Max flight control/message subscription on Linux payload (Pi 4B sample resource figures in docs). [S26]
- **Unknowns:** US support/warranty depth, SDK app-key approval, firmware/SDK version churn, virtual-stick-equivalent quality, obstacle avoidance under SDK control, FCC Covered List exposure (Autel named alongside DJI). Autel is not a lock-in escape on US regulatory risk; it is a thermal-price alternative that needs hands-on SDK validation before Patrol OS commits.

### 8.2 Skydio X10 / X10D (enterprise)
- **Specs (proven):** 2,110–2,160 g, 40 min, IP55, −20…45 °C, 360° obstacle avoidance (6 nav cameras), Jetson Orin, VT300 gimbal: 50 MP wide / 64 MP narrow / 48 MP tele variants + FLIR Boson+ 640×512 thermal (<30 mK). [S27]
- **Price (claimed):** No public list; reported ~$15,000–$25,000 per aircraft depending payload/software, X10D ~$16,000 drone-only, dock kits ~$57k. Enterprise/public-safety/defense sales only. [S27]
- **API:** Cloud API (mission planning/initiation, video/telemetry streaming, media/fleet) for X10/X10D with Ops Center/Command/Fleet Manager; **real-time third-party command via MAVLink/RAS-A Control & Telemetry ICD is X10D-only**. Standard X10 cannot be flown from arbitrary third-party software. API terms restrict commercial distribution without approval and AI training on API data. [S28]
- Verdict: best autonomy/sensing, worst fit for a personal Go2 project budget/access. Only if a sponsor/agency context appears.

### 8.3 DIY ArduPilot / PX4
- **Proven:** PX4/ArduPilot + Pixhawk-class FC + companion Pi/Jetson via MAVLink (serial/Ethernet), MAVSDK/ROS 2, full mission/virtual-stick-equivalent (offboard/guided) control, own geofence/failsafes. PX4 docs list Pi/Odroid/Jetson companion options and MAVLink/uXRCE-DDS. [S29]
- **Claimed cost/time (illustrative planning figures, not quotes):** assembled camera quad $1,200–$3,000 parts (example BOM ~$2,500: frame/motors/ESC/FC/GPS/Jetson/camera-gimbal/battery/telemetry), 6–12 weeks to first flight, 6–10 months to demo-ready for one-person team. Thermal gimbal, obstacle sensing (depth/LiDAR), weatherproofing, RID module, and tuning are extra and are where DJI's price hides. [S30]
- Verdict: only true Pi-onboard, no-vendor-lock path and best long-term Patrol OS research platform; worst time-to-reliable-yard-patrol. Sensible as parallel lane, not as first scout.

---

## 9. Recommendation tiers for Go2 teaming

### Tier A — Budget scout: Mini 4 Pro + RC-N2 (~$759 + spare batteries/Android device)
- Buy the **RC-N2 kit specifically**; Fly More RC 2 combo is the wrong controller for MSDK (would need separate RC-N2/N3).
- Mission: daylight, VLOS, supervised overwatch — pre-planned yard sweep, orbit/offset from Go2, photo/video to operator, Go2 investigates ground contacts.
- Honest limits: no thermal/night ID, no RTK, vision sensing fails in dark/thin wires, virtual-stick avoidance not DJI-guaranteed, wind margin small, RID/registration flips with Battery Plus/Part 107.
- This is the cheapest way to prove Pi ↔ Android MSDK app ↔ drone teaming loop before spending enterprise money.

### Tier B — Best teaming value: Matrice 4T (new) or verified used Mavic 3T
- Matrice 4T ~$6,789–$7,849 kit depending dealer/bundle (Nov 2026): thermal, built-in RTK, LRF, MSDK+PSDK+Cloud flight control, current model.
- Used Mavic 3T only if: battery cycle/health, RC Pro Enterprise, props, RID, DJI account unbind, firmware, crash history, and MSDK connection all verified in person; price must reflect discontinued status. Otherwise 4T.
- Mission: night thermal sweep, standoff zoom ID, target coordinates handed to Go2, repeatable RTK routes.

### Tier C — Enterprise: Matrice 4T + Manifold 3 (~$8.2–9.6k combined at snapshot prices)
- Adds onboard AI/PSDK advanced flight control, potential Go2-direct link to aircraft compute (still our network design), Smart 3D Explore class features.
- Gate: prove MSDK tier first; Manifold app deployment/signing, payload/flight-time hit, and LR-01 incompatibility-by-mass must be measured, not assumed.
- Matrice 30T (~$11.7–13k) only if IP55/cold/hot-swap is a hard requirement; it is large, loud, and Cloud API has no flight sticks.

### Explicit non-recommendations
- Air 3S / Mavic 4 Pro / Mini 5 Pro for autonomy (Fly-only). Fine manual cameras, wrong tool.
- Any DJI combo with RC 2 as the *only* controller for an MSDK build.
- OSDK-era aircraft (M210/M300) as a new platform; Skydio X10 at personal-project budget; Autel Max as first SDK bet without a loaner/hands-on SDK spike.

---

## 10. Proven / Claimed / Unknown

**Proven (primary docs / FAA-FCC-derived):**
- MSDK v5 supported/excluded lists, Android-only, Mini 4 Pro RC-N2/N3 constraint. [S1][S2][S3]
- PSDK advanced-function Manifold 3 requirement on Matrice 4; OSDK legacy status. [S4]
- Cloud API: Matrice 4 flight+payload, Mavic 3 Ent payload-only, consumer none. [S8]
- RID built-in status incl. Mini 4 Pro Battery Plus activation. [S12]
- GEO hard-block → Enhanced Warning change dates; unlock service retirement. [S22]
- FCC Covered List Dec 22 2025 effect: new authorizations blocked, existing authorized models still sellable/flyable. [S24]
- Core specs: weights, rated flight times, camera/thermal resolutions, RTK built-in vs optional vs none (§3 sources).

**Claimed (manufacturer/dealer/review, not independently tested here):**
- All flight-time/range/sensing maxima, 0.1-lux avoidance, 100 TOPS, thermal NETD/accuracy, IP ratings.
- Every price/stock snapshot in §3/§8 — dealer variance is $500–$1,500 on enterprise kits.
- Autel SDK capability depth; Skydio reported pricing; DIY cost/time estimates.

**Unknown (must verify before buy/build):**
1. Mini 4 Pro + RC-N3 + current firmware + MSDK 5.21 virtual-stick/waypoint behavior in hand; obstacle avoidance state under virtual stick.
2. Matrice 4 virtual-stick avoidance, Manifold 3 + LR-01 combined payload/flight-time, Pilot Plugin support table for 4T/RC Plus 2.
3. US stock/warranty/RID/region status of any specific listing; NTRIP/RTK correction coverage + cost at operating site; Part 107 / night / OOP authorizations for intended patrol use.
4. Autel SDK app-key, support, and SDK-control sensing behavior; Skydio sales eligibility/pricing for a private buyer.
5. Go2-side link budget: Wi-Fi/LAN range, latency, fail-safe behavior when Android/RC link drops — no DJI doc answers this; it is our system test.

**Pre-purchase checklist:** exact controller in box → MSDK supported-list match → firmware versions → DJI account unbound → RID declaration/serial → battery cycles → seller warranty/returns → live price/stock re-check → FCC/FAA status re-check.

---

## Sources

- [S1] DJI Product SDK Compatibility — https://support.dji.com/help/content?customId=01700000763&spaceId=17&re=CA&lang=en&paperDocType=ARTICLE
- [S2] DJI Mobile SDK release notes / supported products (5.21.0, 2026-12-01) — https://developer.dji.com/doc/mobile-sdk-tutorial/en/ ; GitHub README — https://github.com/dji-sdk/Mobile-SDK-Android-V5/blob/dev-sdk-main/README_EN.md
- [S3] DJI SDK team consumer-support statement, Oct 2025 — https://github.com/dji-sdk/Mobile-SDK-Android-V5/issues/654 ; Litchi/Fly waypoint split, Dec 2026 — https://unmanned.africa/litchi-vs-dji-fly-waypoint-missions/
- [S4] DJI Developer SDK index (MSDK/PSDK/OSDK/UXSDK/Cloud) — https://developer.dji.com/payload-sdk/documentation/faq/index.html ; PSDK capability list — https://developer.dji.com/doc/payload-sdk-tutorial/en/development-preparation/development-platform-overview/open-capability-list.html
- [S5] MSDK Android-only / RC-N2 constraint — https://aerocartwright.com/library/drone-mapping-automated-missions/
- [S6] MSDK overview, Waypoint/VirtualStick managers — https://developer.dji.com/doc/mobile-sdk-tutorial/en/basic-introduction/overview.html ; IVirtualStickManager API — https://developer.dji.com/api-reference-v5/android-api/Components/IVirtualStickManager/IVirtualStickManager.html
- [S7] PSDK product capabilities / payload masses — https://developer.dji.com/doc/payload-sdk-tutorial/en/product-introduction/product-capabilities.html
- [S8] Cloud API DRC / remote control — https://developer.dji.com/doc/cloud-api-tutorial/en/feature-set/pilot-feature-set/drc.html ; supported models — https://developer.dji.com/doc/cloud-api-tutorial/en/overview/product-support.html
- [S9] Third-party live-integration limits by model — https://app.raad.com/guides/pilots/connect-your-controller
- [S10] Dronelink onboard/KMZ workflows — https://support.dronelink.com/hc/en-us/articles/4410621290387-Onboard-DJI-Waypoint-Missions-Convert-and-Export-to-KMZ
- [S11] Mini 4 Pro DJI store prices/specs — https://app-store.dji.com/product/dji-mini-4-pro ; Nov 23 2026 price check — https://testedintelligence.com/dji-mini-4-pro-review/
- [S12] DJI FAA Remote ID FAQ — https://support.dji.com/help/content?customId=en-us03400007747&spaceId=34 ; FAA DOC list — https://uasdoc.faa.gov/listDocs?docType=rid ; model RID summary Oct 2026 — https://www.uplinkimaging.com/pages/which-dji-drones-have-remote-id
- [S13] Air 3S specs/price Nov 2026 — https://www.dronegearhq.com/review/dji-air-3s/
- [S14] Mavic 4 Pro US price Oct 31 2026 — https://www.dronegearhq.com/review/dji-mavic-4-pro/ ; B&H specs/RID — https://www.bhphotovideo.com/c/product/1923875-REG/dji_190021134881_mavic_4_pro_drone.html
- [S15] Mavic 3 Enterprise specs — https://enterprise.dji.com/mavic-3-enterprise/specs ; US dealer status/prices Oct 11 2026 — https://dronebundle.com/blog/dji-mavic-3-enterprise
- [S16] Matrice 4 specs — https://www.dji.com/support/product/matrice-4-series ; prices Oct–Nov 2026 — https://globaldronehq.com/blogs/guides/dji-matrice-4e-vs-4t ; https://blog.dronetrader.com/dji-matrice-4t/ ; https://www.maverickdrone.com/products/dji-matrice-4
- [S17] Matrice 30T price/specs 2026 — https://globaldronehq.com/blogs/guides/dji-matrice-30t-guide ; https://www.atlantahobby.com/products/matrice-30t-combo
- [S18] Mavic 3 Ent vs Matrice 4 / IP / sensing — https://www.dslrpros.com/collections/dji-mavic-3-enterprise-series?srsltid=AfmBOory9CEixT4O3ReIhBBCDIzjrcb_y3rK_dQqBPB2cVfHQZAy3YOe ; Matrice 4 sensing — https://enterprise.dji.com/inspection/facility-inspection
- [S19] Mini 4 Pro DJI Fly waypoints — https://www.uplinkimaging.com/pages/mini-4-pro-waypoints
- [S20] Manifold 3 specs — https://developer.dji.com/doc/payload-sdk-tutorial/en/manifold-quick-start/manifold-development-introduction/manifold-product.html ; price/accessories Oct 2025 — https://dronexl.co/2025/10/08/dji-matrice-4-manifold-3-obstacle-sensing-module/ ; Dronefly listing — https://www.dronefly.com/products/dji-manifold-3?pr_prod_strat=pinned&pr_rec_id=dd0e082c6&pr_rec_pid=10209777713445&pr_ref_pid=10629408555301&pr_request_id=878d80e7-60c2-4ea3-bdda-b6b937e2f4f6-1796858092&pr_seq=uniform
- [S21] Pilot Plugin docs — https://developer.dji.com/doc/mobile-sdk-tutorial/en/Open-Pilot/basic-introduction/overview.html ; launch compatibility caveat Nov 30 2026 — https://www.techtimes.com/articles/331846/20261130/dji-pilot-2-plugins-launch-four-five-apps-are-chinese-compatibility-table-lists-one-aircraft.htm
- [S22] GEO change/unlock retirement — https://flybyops.com/blog/dji-geo-zone-unlock ; https://droneauthority.org/tools/drone-wont-take-off
- [S23] Autel lineup/prices Oct 2026 — https://globaldronehq.com/blogs/guides/autel-evo-series-complete-guide ; https://www.dronegearhq.com/best/best-autel-drone/
- [S24] FCC Covered List status Dec 2026 — https://droneintelligence.ai/intelligence/dji-ban-us ; https://www.flybyguys.com/blog/us-foreign-drone-ban
- [S25] Autel thermal tiers/listings — https://www.autelpilot.com/pages/find-the-right-autel-drone ; https://emilyreview.com/blog/autelpilot-thermal-drone-tiers-lite-dual-640t-max
- [S26] Autel MSDK v2.5 notes — https://developer.autelrobotics.com/doc/v2.5/mobile_sdk/en/00/1 ; Autel PSDK platform — https://developer.autelrobotics.com/doc/payload_sdk/v1.1/psdk_docs/en/50/2
- [S27] Skydio X10 specs — https://www.skydio.com/resources/datasheets/x10-for-incident-response-patrols-inspections-and-mapping ; price reporting Dec 7 2026 — https://robotwebtools.org/autonomy/skydio-drone/
- [S28] Skydio developer tools — https://www.skydio.com/developer-tools ; X10D ICD — https://www.skydio.com/blog/unlocking-skydio-x10d-control-and-telemetry-for-developers
- [S29] PX4 companion computers — https://docs.px4.io/v1.14/en/companion_computer/
- [S30] DIY assemble cost/time illustrative model — https://app.skillstechtalk.com/lessons/robotics-product-build-buy/read

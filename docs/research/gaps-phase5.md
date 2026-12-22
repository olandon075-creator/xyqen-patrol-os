# Phase 5 research gaps — heat/rain, foot pads, battery, SC liability, rental vs patrol

Date: 2026-12-20 (EST). Quick pass (~20 min cap), web sources cited.
Labels: **CLAIMED** = external source asserts it, not verified on
Landon's Air; **UNKNOWN** = no reliable source found / must measure.
Nothing here is legal advice. No purchases, no hardware touched.

## 1. Heat / rain / IP reality — CLAIMED (manual), patrol consequence real

- **No IP rating.** Unitree publishes no ingress rating for any Go2
  variant; some resellers quote IP54, Unitree does not. The Go2 user
  manual states plainly: not waterproof, not dustproof; do not run
  with water on the ground, in rain/snow/wet conditions, on gravel,
  or in dusty environments; operate 5–35 °C (41–95 °F) in good
  weather; keep ≥2 m from obstacles/crowds/water; low-visibility
  (haze/heavy rain) also cuts LiDAR range [1][2][3].
- **Columbia summer collides with the 35 °C ceiling.** 1991–2020
  normals: July average high 92.7 °F (33.7 °C), mean maximum
  100.1 °F; ~81 days/year ≥90 °F normal; July humidity ~73% [4][5].
  So midday summer patrol is at/over the manual limit on a normal
  July day, before motor/backpack self-heating. CLAIMED consequence:
  summer patrol = early morning/evening/night, shade rest, thermal
  guard stops — not all-day outdoor guard duty.
- **Rain = no patrol.** Wet ground is excluded by the manual, not
  just falling rain. A "guard dog" that sits out every SC afternoon
  thunderstorm and wet morning is a fair-weather assistant. Any
  cover/shield is UNKNOWN effectiveness and must not occlude
  LiDAR/camera/vents (head shield in BOM is look-tier only).
- UNKNOWN: actual thermal shutdown behaviour, motor temp limits,
  and whether brief light drizzle damages anything — do not test
  by soaking a sealed unit; manual answer governs.

## 2. Foot-pad wear — CLAIMED consumable, lifespan UNKNOWN

- Manual: foot end is a consumable, spare included in the box;
  rough ground wears it seriously; replace on obvious abrasion,
  damage, or loud walking noise, else foot damage/movement faults
  follow [6][7]. Pads are left/right mirrored pairs; full set =
  2 pairs (BOM already lists 2 pairs, $56–62/pair claimed, recheck)
  [8].
- UNKNOWN: no sourced hours/km-per-set figure found for concrete
  patrol. Do not budget a wear rate until Landon's unit logs
  distance vs pad photos. Practical rule: photograph pads weekly
  during T11+ supervised loops; stock 2 spare pairs before any
  regular concrete route; worn pads = traction/slip risk, which is
  a safety input, not just maintenance.

## 3. Battery cycles / fast-charge degradation — specs CLAIMED, cycle life UNKNOWN

- BT2-05: 8,000 mAh / 236.8 Wh, 1–2 h claimed runtime, ~2 h standard
  charge, ~0.8 h fast. BT2-06: 15,000 mAh / 432 Wh, 3–5 h claimed in
  battery manual (2–4 h elsewhere on Unitree pages — conflicting
  marketing figures, treat both as CLAIMED), 4 h standard / 1.5 h
  fast (33.6 V/9 A, 302.4 W) [9][10][11]. BT2-06 Air fit remains
  gated on written seller confirmation (Phase 4).
- **Cycle life: UNKNOWN.** Unitree has not published cycle life,
  cell chemistry, or IP rating for the packs [11]. One used-market
  guide claims degradation after 200+ cycles — single secondary
  source, CLAIMED at best, not a spec [12]. At 2 patrol charges/day
  that claim would mean noticeable fade inside ~3–4 months; at
  1/day, ~7 months. Budget packs as consumables either way.
- Fast-charge degradation rate: UNKNOWN (no Unitree data found).
  General lithium practice (not Go2-specific evidence): heat is the
  main accelerant. Manual limits are CLAIMED hard bounds: charging
  below 0 °C or above 50 °C damages the pack; charge current >15 A
  cut off; over-discharge cutoff at 24 V; storage self-discharge to
  65% after 10 days idle [9]. One reseller recommends charging at
  5–40 °C [10]. Patrol rule already in BOM notes stands: official
  charger only, pack removed, 0–45 °C, shade, supervised; prefer
  standard charge overnight, fast charge only for swap rotation.
- Runtime honesty: manual 1–2 h is no-load stand/walk alternating;
  speed, load (backpack), slopes, bent-leg/low posture, heat all
  cut it [6]. Patrol planning number stays ≤1 h moving per BT2-05
  until T10/T11 measures real draw.

## 4. SC liability — informational only, NOT legal advice

- A robot dog is not a "dog" under S.C. Code § 47-3-110 (strict
  liability for real dog bites/attacks on people lawfully present)
  — that statute is about animals [13][14]. UNKNOWN: no SC authority
  found addressing quadruped-robot injury specifically. The likely
  frame a claimant would use is ordinary negligence / premises
  liability against the owner-operator (duty, breach, causation,
  damages), plus possible product claims against the manufacturer —
  that is a general-information description, not a prediction.
  Practical exposure: a ~15 kg machine that knocks down a child,
  delivery driver, or guest, damages a car, or chases a real dog.
  Mitigations already in design: supervised operation, 0.6 m/s cap,
  dead-man, geofence, avoidance ON, audit log. Insurance: UNKNOWN
  whether homeowners/renters liability covers a patrol robot or
  paid event work — ask the insurer in writing before either.
- **Audio recording is the sharper SC risk.** SC is one-party
  consent (S.C. Code § 17-30-30(C)): a party to a conversation may
  record it; recording a conversation no party consented to is a
  felony (up to 5 years/$5,000) with civil damages of at least
  $25,000 [15][16]. A patrolling mic that captures neighbours'/
  guests' conversations Landon is not party to is exactly the
  fact pattern to avoid. Design rule: **no ambient audio recording
  by default**; mic for wake-word/greeting only, or record only
  with signage + a party present consenting. Video-only local
  recording (current design) avoids most of this; peeping/voyeurism
  (§ 16-17-470) and trespass/nuisance still bound where it may look.
  Get an SC attorney's read before any recording patrol or paid work.

## 5. Rental/event vs patrol — CLAIMED market, patrol is the weak earner

- Operator-included Go2 event rental is a real, priced market:
  Miami from $349/1 h, $449/2 h, $649/4 h, $849/day, operator +
  delivery included [17]; Bay Area $325–395/1 h, $525–645/2 h,
  operator + delivery + spare batteries, COI on request [18][19].
  Nobody reputable drops off an unsupervised robot — operator stays.
  Columbia, SC demand/pricing: UNKNOWN (no local listings found in
  this pass); Miami/Bay Area rates do not transfer automatically.
- Comparison: event work monetizes what the Air already does
  (tricks, greeting, photos) supervised, indoors/dry, 1–2 h per
  battery, no autonomy needed. Patrol monetizes nothing directly,
  demands the unproven stack (WebRTC autonomy, weather tolerance
  the manual forbids, all-day runtime it doesn't have), and carries
  the recording/liability exposure above. CLAIMED verdict: if money
  is the goal, supervised events/content first; patrol stays a
  supervised-assistant project, not a guard product. Any paid work
  needs insurance + business/tax setup decided by Landon first.

## Sources

[1] Go2 User Manual (Unitree, ©2023): https://static.generation-robots.com/media/Go2-User-Manual.pdf
[2] Anton Robots Go2 review (manual summary): https://antonrobots.com/unitree-go2-review/
[3] Forge Robotics Go2 vs industrial: https://forgerobotics.co.uk/insights/security-robot-dog-uk
[4] Columbia climate normals table: https://climatetables.com/c/Columbia,_South_Carolina
[5] NWS Columbia climate report: https://marine.weather.gov/product.php?site=CLE&product=CLA&issuedby=CAE
[6] Go2 manual p.17 (foot end consumable, endurance): https://www.manualslib.com/manual/3748582/Unitree-Go2.html?page=17
[7] Manual summary: https://manuals.plus/m/c0345837fd715f529e48f3d59aefee4fce5b0bf697f7ab07cdc2e0dccfb0c6ed
[8] Go2 foot pad pair listing: https://www.xboom.in/shop/robots/accessories-robots/unitree-go2-foot-pad/
[9] Go2 Battery and Charger Manual summary: https://manuals.plus/m/2f1bad332ed34c0a767fdaf8a3cdbbb20bfd74badea5515655497cbcf6429d33
[10] Sonny Robotics charger listing: https://sonnyrobotics.com/products/unitree-go2-battery-charger
[11] RobotsUSA BT2-05 listing (cycle life unpublished): https://www.robotsusa.com/Unitree-Go2-Standard-Version-Battery-8000Mah-Fast-Charging-296V.htm
[12] Used Go2 guide (200+ cycles claim): https://robotautotrader.com/blog/unitree-go2-price-uk-2026
[13] SC dog-bite strict liability overview: https://hammacklawfirm.com/blog/south-carolina-dog-bite-laws-strict-liability/
[14] Steinberg SC dog laws: https://www.steinberglawfirm.com/blog/south-carolina-dog-laws-what-owners-and-dog-lovers-need-to-know/
[15] SC recording law summary: https://www.recordinglaw.com/united-states-recording-laws/one-party-consent-states/south-carolina-recording-laws/
[16] SC one-party consent summary: https://www.calltutor.com/blog/south-carolina-phone-recording-laws
[17] Humanoids Miami rentals: https://humanoidsmiami.com/rentals/
[18] Rebo Bay Area venue rentals: https://rebo.co/blog/robot-rentals-for-bay-area-event-venues
[19] Rebo wedding rentals: https://rebo.co/blog/robot-rentals-for-weddings

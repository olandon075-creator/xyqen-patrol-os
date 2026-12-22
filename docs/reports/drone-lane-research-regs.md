# Drone lane research — US / South Carolina regs for DJI + Go2 patrol teaming (Columbia, SC)

**Date:** 2026-12-21  
**Scope:** DJI small drone teaming with a Unitree Go2 ground patrol robot in/around Columbia, SC. Own-property supervised patrol first; paid patrol/security for others treated separately.  
**Label: NOT LEGAL ADVICE.** Research summary only. Verify against primary sources and get a South Carolina attorney / FAA-experienced counsel before commercial deployment, BVLOS, dock-autonomous flight, or selling patrol as a service.

## Bottom line

1. **Patrol is not recreational.** Security/patrol, business, research-for-product, or paid work = **14 CFR Part 107** (or another FAA authorization), not the 49 U.S.C. §44809 recreational exception / TRUST-only path. Purpose controls, paid or unpaid.
2. **No routine BVLOS in Dec 2026.** Proposed **Part 108 is not final / not in effect** as of the Dec 2026 checks below. BVLOS under Part 107 still needs a waiver of §107.31 (or exemption/other authorization). A Go2 camera, DJI video feed, map, or AI tracker does **not** satisfy visual line of sight.
3. **One human, one aircraft.** §107.35: a person may not manipulate controls, act as remote pilot in command (RPIC), or act as visual observer (VO) for more than one unmanned aircraft at the same time. Automation does not create a second pilot. The RPIC remains final authority (§107.19) — the governor/AI cannot be RPIC.
4. **DJI is not banned from flying in the US, but new foreign-made models are blocked from new FCC authorization** since 2025-12-22. Previously FCC-authorized models may still be imported/sold/used per FCC fact sheet; new DJI models cannot launch in the US without an exemption/conditional approval route. Plan procurement around already-authorized models and spares; do not design around a post-2025-12-22 DJI model assuming US availability.
5. **South Carolina tightens 2027-01-01.** SC Drone Regulation and Public Safety Act (H4679 / Act 150 of 2026, reported signed 2026-05-15) takes effect **2027-01-01**: 1,500-ft buffers around correctional/detention and military installations, FAA-compliance and registration offenses, intent felonies. Encode the 2027 buffers now; in Columbia that matters (e.g. Fort Jackson is a military installation in the metro area).
6. **Privacy / facial ID: no SC blanket facial-recognition ban found for private use, and no BIPA-style biometric statute found — encode no-facial-ID anyway.** The live risks are peeping/voyeurism (§16-17-470), audio interception (one-party consent; a patrol drone is usually not a party), trespass/nuisance/intrusion, and stalking/harassment fact patterns. Governor policy should be stricter than the statutory floor.
7. **Selling patrol ≠ just Part 107.** Furnishing private patrol/guard/security for a fee in SC implicates SLED licensing under S.C. Code Title 40, Ch. 18. Whether a robot-only monitoring service triggers it is **unknown** — get a written SLED determination before marketing. Do not market Go2+drone as a licensed security guard service by default.

---

## Proven / Claimed / Unknown

### PROVEN (primary rule text or official agency source in sources)

- Part 107 covers civil small UAS (<55 lb at takeoff incl. everything attached); RPIC certificate required to manipulate controls unless under direct supervision of an RPIC who can immediately take control (§§107.3, 107.12, 107.19).
- Recreational exception requires **strictly recreational** purpose plus all §44809 conditions incl. TRUST, CBO guidelines, VLOS, controlled-airspace authorization, ≤400 ft in uncontrolled airspace, registration/marking if >0.55 lb. Any commercial/business purpose must be under Part 107 or other FAA authority (FAA AC 91-57 series / AIM summary).
- §107.23 careless/reckless operation and hazardous dropping prohibited. §107.35 one-aircraft-per-person role limit. §107.31 VLOS with unaided vision (corrective lenses allowed) throughout flight, exercised by RPIC+manipulator or VO.
- §107.51 operating limits: ≤400 ft AGL (or within 400 ft of a structure, not more than 400 ft above its immediate uppermost limit), ≤87 kt / 100 mph groundspeed, ≥3 statute miles flight visibility from control station, cloud clearance 500 ft below / 2,000 ft horizontal.
- Night (§107.29): allowed without waiver since 2021 if RPIC has updated test/training currency **and** aircraft has anti-collision lighting visible ≥3 statute miles, flashing at a rate sufficient to avoid collision. Same lighting in civil twilight.
- Over people (§107.39 / Subpart D categories 1–4) and over moving vehicles (§107.145): category-dependent; most >250 g DJI aircraft are **not** Category 1. Categories 2/3 need FAA-accepted manufacturer declaration of compliance; Category 3 no sustained flight over open-air assemblies and restricted over non-participants; Category 4 needs airworthiness certificate. Sustained over open-air assembly generally needs Remote ID compliance and qualifying category.
- Waivable sections are only those listed in §107.205 (incl. 107.25 moving vehicle, 107.29 night lighting, 107.31 BVLOS, 107.33 VO, 107.35 multiple aircraft, 107.39 over people, 107.51 limits, 107.145 moving vehicles). Airspace authorization (§107.41) is **not** a waiver.
- Controlled airspace: no operation in Class B/C/D or surface Class E for an airport without prior ATC authorization; get it via LAANC or FAADroneZone. Airports cannot grant it. LAANC auto-approves at/below UAS Facility Map grid ceilings; above-grid Part 107 requests need further coordination / ATM approval.
- Registration: Part 107 aircraft must be registered **at any weight**, $5/aircraft, 3 years, unique number, external legible marking. The ≤0.55 lb exemption is recreational-only. Update within 14 days of changes/sale/destruction.
- Remote ID (Part 89): since 2023-09-16 (enforcement from 2024-03-16 in FAA guidance), registered / required-to-register drones must comply via Standard Remote ID (built-in), broadcast module, or FRIA-only operation. Module/FRIA flights: person manipulating controls must see aircraft at all times. If broadcast stops, land as soon as practicable. Serial number must be on FAA-accepted declaration of compliance and on registration.
- Part 108 BVLOS: NPRM published 2025-08-07, 90 FR 38212, docket FAA-2025-1908, RIN 2120-AL82. No final rule in Federal Register / no Part 108 in eCFR as of Dec 2026 checks; draft final rule at OIRA since 2026-07-10; statutory 2026-12-07 date passed without publication (multiple Dec 2026 trackers agree; verify docket monthly).
- FCC Covered List: DA 25-1086 (2025-12-22) added “UAS and UAS critical components produced in a foreign country” plus FY2025 NDAA §1709 equipment/services (which names DJI/Autel context). FCC fact sheet: restrictions apply to **new device models**; does **not** prohibit import/sale/use of existing models previously authorized; does not affect previously purchased drones.
- SC §16-17-470 peeping tom / voyeurism / aggravated voyeurism applies to video/audio equipment invading privacy; penalties up to felony for repeat/aggravated (distribution).
- SC audio: one-party consent, §17-30-30(C) — a party may record; non-party interception is the risk. Federal 18 U.S.C. §2511(2)(d) parallel, with criminal/tortious-purpose limit.
- SC trespass after notice §16-11-600; entering after warning §16-11-620; enclosed property at night §16-11-640 (ground-entry statutes; drone-overflight application is fact-specific — see Unknown).
- SC contract security business = providing private patrol/watchman/guard/security/bodyguard service **for a fee** (§40-18-20); contract license via SLED (§40-18-50: principal qualifications incl. 2 years supervisor/admin industrial-security or sworn LE experience, $10,000 bond); proprietary license (§40-18-60) for organizations using armed/uniformed/arrest-authority staff on own premises; officer registration §40-18-80.

### CLAIMED (secondary sources, consistent but re-verify before relying)

- SC H4679 / Act 150 signed 2026-05-15, effective 2027-01-01, new §§55-1-200 to 55-1-230: 1,500-ft horizontal buffers (correctional/detention + military), FAA-compliance/registration misdemeanors scaling to $5,000 / 2 years (3rd+), intent felonies (contraband ≤5 yr; surveil/map military/correctional for vulnerabilities ≤5 yr; weaponize/threaten ≤10 yr / $25,000), partial local preemption (cities/counties may reasonably restrict takeoff/landing on public property). Through 2026-12-31, §§24-1-300 / 24-5-175: 500 ft horizontal / 250 ft vertical around corrections/detention without written consent.
- Columbia airspace: CAE (Columbia Metropolitan) Class C; other towered fields near town (e.g. Jim Hamilton) — exact LAANC grid ceiling is address/altitude/time specific. Never encode a fixed “Columbia = LAANC OK to 400 ft.”
- DJI 2026 follow-ons: Blue UAS / Buy American domestic-end-product exemptions extended to 2028-01-01 (DA 26-761, 2026-07-21); conditional approvals maker-by-maker (DoW/DHS determination, FCC has no discretion); firmware/software update waiver for existing authorized UAS through at least 2029-01-01 (DA 26-454); 2026-10-13 logic-bearing component rule; DJI legal challenges (FCC reconsideration + Ninth Circuit, incl. Nov 2026 mandamus) pending/unresolved in Dec 2026 reporting.
- FCC July 2026 proposal DA 26-758 would stop continued import/marketing of certain previously authorized foreign “military-grade” categories (thermal, LiDAR, spray, heavy, swarming, dock models in secondary summaries), effective 180 days after publication **if adopted**. No adopting order found as of 2026-12-14 check. Continued use of already-bought drones would not be affected per summaries.
- FAA Section 2209 critical-infrastructure UAFR rule: proposed 2026-05-06, comment period closed 2026-08-05 (extended); **proposed only**, creates no blanket restriction over every plant/rail/hospital today. Existing designated national-security-sensitive facility restrictions, TFRs, and NOTAMs still apply now.
- SC has no dedicated drone-privacy statute, no BIPA-equivalent biometric statute, and no comprehensive consumer privacy law in effect as of late-2026 secondary checks.

### UNKNOWN / DO NOT ASSUME

- Exact enrolled text / codification of SC §§55-1-200..230 and any 2027 guidance — pull scstatehouse.gov enrolled act before 2027-01-01. **Warning:** an earlier H4679 draft (§55-1-110) contained broad privacy/surveillance/harassment drone offenses and 5-mile/1,000-ft language; secondary summaries of the final act do **not** list those as the operative framework. Do not encode draft language as law; do not assume it vanished either — verify.
- Whether robot-only / drone-only monitoring sold to third parties is “contract security business” under §40-18-20, or private-investigator / alarm / other licensed activity. Unknown until SLED / SC counsel says so in writing.
- Low-altitude drone trespass/nuisance threshold in SC (no fixed ft line found). Lingering, filming into fenced yards/windows, repeated low passes = risk regardless of FAA altitude compliance. FAA compliance does not immunize state privacy/tort claims.
- Part 108 final text, timing, aircraft-acceptance (incl. proposed US / bilateral-agreement manufacture condition), operator permit/certificate tiers, and whether a DJI aircraft could ever qualify. Do not architect compliance on the NPRM.
- DJI litigation outcome; DA 26-758 adoption; conditional-approval availability for any specific DJI model; spare-parts / critical-component (battery, motor, camera, flight controller) import treatment for repairs beyond firmware waiver.
- Local Columbia / Richland / Lexington ordinances and park/property rules for the exact launch site; HOA/lease/client-site rules. Check per site.
- Insurance, client contract, and law-enforcement data-sharing requirements for patrol video. FAA does not generally require Part 107 insurance; clients/insurers often do.

---

## Federal detail that drives design

### Part 107 vs recreational — patrol teaming

- Own yard, purely for fun, no business/product/security purpose: recreational path possible if **every** §44809 condition met.
- Testing Patrol OS, filming for product development, checking your property for intruders as a security function, helping a neighbor/client, monetized content, or any business furtherance: treat as **Part 107**. Mixed-purpose flight does not stay recreational.
- Go2 on the ground is not an FAA aircraft; teaming does not transfer authority. The drone still needs its own RPIC, VLOS, airspace authorization, Remote ID, and over-people analysis. A Go2 operator simultaneously acting as drone RPIC/VO while manipulating Go2 controls is a human-factors / §107.35-adjacent risk even though Go2 is not a UAS — governor should require a dedicated RPIC whose only flight role is the one drone, with Go2 motion paused or separately staffed during flight-critical phases (policy constraint, stricter than rule text).
- Autonomous dock launch, scheduled patrol sorties with no RPIC present, or “AI decides to launch”: not authorized by ordinary Part 107. Needs waiver/exemption analysis (BVLOS + multiple-aircraft + over-people as applicable) or future Part 108 authority that does not exist yet. Encode **human launch authorization per flight** until counsel/FAA authorization says otherwise.

### BVLOS / waivers

- VLOS means unaided eyes (glasses/contacts OK; binoculars/FPV goggles/video feed do not count as the required visual observation). VO must be in direct communication and able to see aircraft / airspace; brief VO duties.
- BVLOS waiver (§107.31 via §107.205): possible in principle, safety-case driven, months-long, conditions typical (detect-and-avoid, observers, geofencing, altitude/area limits). No waiver for carrying another's property for compensation under that BVLOS provision. Shielded / low-altitude / structure-proximity concepts in Part 108 NPRM are **proposals**, not current authority.
- Governor must treat loss of VLOS as abort/land, not “continue on video.” FPV flight requires VO maintaining VLOS.

### Night, over people, moving vehicles

- Night patrol is feasible under Part 107 with current RPIC training + 3-SM anti-collision strobe; still VLOS (harder at night — practical range shrinks), airspace, over-people limits unchanged. Encode strobe-on verification before twilight/night launch; no strobe = no launch in civil twilight/night.
- Default patrol routing: **do not sustain flight over non-participants, crowds, or moving vehicles.** Transit over people only if aircraft category + Remote ID + rule conditions actually qualify; otherwise route around / offset camera. Most DJI patrol candidates >250 g: assume **not** Category 1; check FAA declaration-of-compliance list for the exact model before claiming Cat 2/3.
- Participants must be briefed / under cover as rule requires; “people on my property” are not automatically participants.

### Altitude / speed / weather / airspace

- Hard caps: 400 ft AGL (structure exception narrow), 100 mph, 3 SM visibility, cloud clearance. Patrol design altitude should be far lower (privacy/noise/over-people) — governor default ceiling e.g. 200 ft AGL or LAANC grid ceiling, whichever lower, unless RPIC explicitly raises within legal cap (policy, not law).
- LAANC/DroneZone authorization is per location/altitude/time window. Governor must store authorization ID, grid ceiling, start/end, and refuse launch outside it. Controlled-airspace authorization does not waive VLOS/over-people/night/Remote ID, and does not grant ground access/launch rights.
- Check NOTAMs/TFRs, stadium/event, emergency, VIP, and national-security-sensitive facility restrictions before every flight; a prior check does not carry over. Encode preflight checklist gate with timestamp, not a static “Columbia clear” flag.
- Yield to manned aircraft, never interfere; emergency deviation allowed only to extent required (§107.21), report if FAA requests. Accident reporting §107.9 within 10 calendar days for serious injury / loss of consciousness / >$500 property damage (other than drone).

### Registration / Remote ID / marking

- Register each Part 107 drone separately in FAADroneZone, list Standard Remote ID serial or module serial, mark exterior with registration number, carry certificate + ID + registration proof accessible.
- Prefer Standard Remote ID aircraft for patrol (module adds VLOS-by-manipulator constraint and takeoff-location broadcast). FRIA-only operation is incompatible with patrol teaming — governor: FRIA mode = no patrol launch.
- Remote ID broadcasts identity/position/control-station (standard) — assume neighbors/law enforcement can receive it; do not promise stealth. Disabling/spoofing Remote ID: prohibited design — never encode.

---

## DJI / FCC Covered List — careful status (Dec 2026)

- **What happened:** 2025-12-21 national-security determination; 2025-12-22 FCC DA 25-1086 added foreign-produced UAS + critical components and §1709 equipment/services to Covered List. Covered equipment cannot receive **new** FCC equipment authorization, which drones need to be imported/marketed/sold in US.
- **What it is not:** not an FAA flight ban, not a possession ban, not retroactive revocation of existing authorizations (except small number of very recent DJI/Autel authorizations reportedly revoked Jan 2026 — verify exact model authorization before purchase).
- **Allowed today (per FCC fact sheet):** continue using lawfully purchased drones; import/sell/market previously authorized models; repairs/software updates (firmware waiver through ≥2029-01-01 per DA 26-454 summaries).
- **Blocked:** new DJI (and other foreign-made) models without exemption/conditional approval. Examples reported with no US DJI store presence include newer Mini/Mavic/Neo/Avata lines — verify model-by-model FCC ID + authorization date; do not rely on retailer listings or grey imports.
- **Watch items:** DA 26-758 proposal (thermal/LiDAR/dock/swarm etc. previously authorized models — directly relevant if Patrol OS wants thermal/dock DJI); component rules affecting spares; DJI court/FCC challenges; Blue UAS/domestic exemptions to 2028-01-01 (DJI will not qualify as Blue UAS/domestic — do not plan on it).
- **Procurement rule for governor/product:** allowlist only models with (a) FCC authorization predating 2025-12-22 or valid conditional approval, (b) FAA Remote ID declaration of compliance, (c) US-available spares/batteries. Flag thermal/dock models as regulatory-risk SKUs until DA 26-758 resolves. Stock spares; assume no next-gen DJI upgrade path in US.

---

## South Carolina detail

### State drone law timeline

- **Through 2026-12-31:** §§24-1-300 / 24-5-175 corrections/detention buffers (500 ft horiz / 250 ft vert, written consent; narrow infrastructure-operator carve-out with notice). §16-17-470 privacy. Local ordinances / park rules.
- **From 2027-01-01 (claimed final act):** §§55-1-200..230 — 1,500 ft buffers correctional/detention + military; unlawful to operate in FAA-controlled airspace without FAA authorization (state offense mirroring federal); registration offense; intent felonies (contraband, vulnerability surveillance of military/correctional, weaponization); local takeoff/landing regulation on public property preserved, conflicting local airspace rules preempted.
- Columbia implication: geofence Fort Jackson + correctional/detention facilities at **1,500 ft + safety margin** in governor now (future-proof; stricter than 2026 floor). No patrol routing that surveils/maps those facilities, even incidentally with zoom/thermal — route camera away, mask in software where feasible.
- Weaponization: absolute prohibition in design and marketing. No payload drop, no deterrent spray/sound/light-as-weapon, no “threaten/harm” behavior. §107.23 + SC felony risk.

### Surveillance, voyeurism, trespass, privacy

- No general SC drone-privacy statute found; §16-17-470 is the catch-all: peeping tom includes using video/audio equipment to spy/invade privacy on/about another's premises; voyeurism = knowingly viewing/recording person without knowledge/consent in place of reasonable privacy expectation for sexual gratification; aggravated = distribution. Patrol intent is not sexual, but secretive lingering recording into yards/windows can still be charged/tort-litigated under peeping/intrusion theories — do not test it.
- Audio: disable drone/Go2 ambient audio recording by default. One-party consent does not cover conversations the operator is not party to. Two-way talk / siren / spotlight features need separate review (harassment/nuisance/noise ordinances).
- Trespass/nuisance: ground statutes (§§16-11-600, -620, -640) govern entry; drone overflight at lawful altitude over another's land is not automatically criminal trespass, but low, repeated, lingering, filming, or after-notice operations create trespass/nuisance/intrusion exposure and neighbor-escalation risk. Governor: property-boundary geofence for camera footprint, not just aircraft position; neighbor-parcel mask / no-loiter; transit at higher altitude, observe own parcel.
- Stalking/harassment: following a person with drone+Go2, repeated passes, or tracking off-property = stop condition. Patrol logic may observe/record an incident on the protected parcel and alert human; it must not pursue, confront, block, or identify-and-follow.
- **Facial recognition / biometric ID: encode OFF.** No SC BIPA-style ban found, but: accuracy/bias, client/law-enforcement policy, other states' laws if product expands, FTC/consumer-protection, and Landon's no-facial-ID constraint. Allowed by policy: person/vehicle **detection**, motion, counting, blur/redaction. Prohibited: face templates, identity matching, license-plate identity lookup, voiceprint. Retention: short default, incident-only export, access log, no sale/sharing of patrol video, signage/notice where patrol operates.

### Commercial patrol / security use

- Own-property, own-employee, unarmed/uniformed-without-arrest-authority monitoring: SLED proprietary license trigger is narrower (armed/uniformed/arrest authority). Still Part 107 + privacy + local business rules.
- For-fee patrol for others: assume SLED contract security business licensing analysis required (principal experience, bond, officer registration, training officer) until written determination otherwise. Marketing language matters: “security patrol / guard / protection” invites licensing; “camera monitoring / property observation technology” still may not avoid it if function is watching/protecting/reporting intruders (§40-18-20 functional definition is broad).
- No arrest/detention/confrontation by robot or operator beyond lawful citizen/property-owner rights; design = detect, record, illuminate own parcel if lawful, alert owner / call law enforcement. No impersonating law enforcement (markings, lights, language).
- Contracts must allocate: RPIC responsibility, airspace authorization, neighbor notice, data retention/ownership, incident disclosure, insurance, no-BVLOS/no-over-crowd limits, DJI supply risk. Client instruction never overrides FAA/SC limits — governor refuses illegal mission even if client requests it.

---

## Hard constraints to encode in governor

Policy defaults may be stricter than law; never looser. Each constraint = launch refusal or in-flight abort/land, logged with reason.

| # | Constraint | Encode as |
|---|---|---|
| G1 | Purpose gate | Mission type must be declared; patrol/business/research = Part 107 mode. Recreational mode disables patrol/security features and recording-for-security. No mixed-purpose flight. |
| G2 | RPIC gate | Named RPIC, certificate + currency (incl. night/over-people training) verified, physically present, final authority, one drone only (§107.35). No RPIC = no launch. AI/governor cannot be RPIC/VO. |
| G3 | VLOS hard limit | Geofence radius = demonstrated VLOS for conditions (day/night, aircraft size, lighting), not radio range. Loss of VLOS / VO comms = abort/land. Video/Go2 feed never extends VLOS. No BVLOS mission type without waiver ID + conditions on file. |
| G4 | One-aircraft roles | RPIC/VO/manipulator assigned to exactly one aircraft; second drone launch blocked while first airborne under same people. Go2 operator ≠ RPIC during flight unless Go2 stopped and RPIC duties exclusive (policy). |
| G5 | Altitude/speed/weather | Ceiling = min(400 ft AGL, LAANC grid, policy ceiling); structure exception only with RPIC explicit confirm + structure data. Speed cap ≤100 mph legal, patrol cap far lower. Visibility ≥3 SM, cloud clearance, wind/precip limits per manufacturer + RPIC. |
| G6 | Airspace authorization | Exact lat/lon/altitude/time checked; LAANC/DroneZone authorization ID stored if controlled airspace; NOTAM/TFR/restricted check timestamped preflight. Expired/outside window = no launch / land. |
| G7 | Remote ID + registration | Standard Remote ID broadcasting verified preflight, serial matches registration, exterior marking confirmed in checklist. Broadcast failure in flight = land as soon as practicable. Module/FRIA patrol = blocked (policy). |
| G8 | Night/twilight | Strobe ≥3 SM verified on; RPIC night currency verified; reduced VLOS radius at night. No strobe = no twilight/night launch. |
| G9 | Over people / vehicles | Default no sustained overflight of non-participants, crowds/open-air assemblies, moving vehicles. Category claim requires exact-model FAA declaration on file; otherwise route around. Person detected below = offset/hover-away/land logic, never follow. |
| G10 | Property / privacy geofence | Aircraft + camera-footprint geofence to authorized parcel(s); neighbor mask; no loiter/film into windows/fenced yards; minimum transit altitude over others' land; after-notice / complaint = parcel exclusion until human review. |
| G11 | Sensitive facilities | No-fly buffers: correctional/detention + military ≥1,500 ft + margin (2027 SC rule, encode now); airports via LAANC grid; national-security-sensitive / TFR / emergency areas = hard no-fly. No surveil/map intent logic for those sites. |
| G12 | No facial / biometric ID | Face recognition, face templates, voiceprint, plate-identity lookup disabled at build/config level, not just UI. Detection + blur only. Audio recording OFF by default. |
| G13 | No weapon / drop / pursue | No payload release, weapon, deterrent harm, blocking, chasing, confronting, or off-parcel pursuit by drone or Go2. Detect-record-alert only. |
| G14 | Human launch + abort | Human authorizes each flight; scheduled/dock auto-launch disabled without FAA authorization on file. RPIC abort/land override always available, overrides autonomy/client/Go2 requests. Lost link = pre-briefed land/RTH that does not violate over-people/airspace limits. |
| G15 | Data minimization | Short retention default, incident export only, access log, encryption, no sale/share, neighbor/incidental-person blur on export. Remote ID / flight logs retained for compliance; accident-report timer (§107.9) in incident workflow. |
| G16 | DJI procurement allowlist | Model allowlist with FCC authorization date/ID + Remote ID DoC + spares check. Post-2025-12-22 foreign model without conditional approval = blocked SKU. Thermal/dock = regulatory-risk flag (DA 26-758). |
| G17 | Commercial-service gate | For-fee third-party patrol mode disabled until SLED licensing determination + insurance + contract templates on file. Marketing claims reviewed against §§40-18-20/-50. |
| G18 | Change watch | Monthly check: Part 108 docket FAA-2025-1908 / RIN 2120-AL82, FCC Covered List + DA 26-758, SC §§55-1-200..230 enrolled text/guidance, Section 2209 UAFR final rule, local Columbia ordinances. Rule change = governor config review before next commercial flight. |

## Open decisions for Landon / counsel

1. Own-property only, or for-fee patrol for others? (Drives SLED licensing + insurance.)
2. Who is RPIC, and is Part 107 certificate/currency in hand? Night patrol required?
3. Exact Columbia launch parcel(s): LAANC grid, Fort Jackson / corrections buffers, neighbor parcels, HOA/lease limits.
4. DJI model shortlist: verify FCC authorization date, Remote ID DoC, over-people category, thermal/dock risk tolerance, spares stockpile.
5. BVLOS waiver appetite vs VLOS-only product. VLOS-only is the only shippable assumption in Dec 2026.

## Sources

Primary / official:
- FAA Remote ID — https://www.faa.gov/uas/getting_started/remote_id
- FAA LAANC / controlled airspace FAQ — https://www.faa.gov/faq?combine=laanc&
- FAA LAANC program (JO 7210.3 Ch.12 §9) — https://www.faa.gov/air_traffic/publications/atpubs/foa_html/chap12_section_9.html
- FAA AC 91-57B recreational exception — https://www.faa.gov/documentLibrary/media/Advisory_Circular/AC_91-57B.pdf
- FAA ENR 8.5 pilot certification — https://www.faa.gov/air_traffic/publications/atpubs/aip_html/part2_enr_section_8.5.html
- 14 CFR Part 107 (2026 CFR) — https://www.govinfo.gov/content/pkg/CFR-2026-title14-vol2/xhtml/CFR-2026-title14-vol2-part107.html
- 14 CFR Part 107 Subpart B — https://www.govinfo.gov/content/pkg/CFR-2026-title14-vol2/xhtml/CFR-2026-title14-vol2-part107-subpartB.html
- FCC DA 25-1086 Covered List addition (2025-12-22) — https://docs.fcc.gov/public/attachments/DA-25-1086A1.txt
- FCC fact sheet, foreign UAS Covered List — https://docs.fcc.gov/public/attachments/DOC-416839A1.txt
- FAA critical-infrastructure / Section 2209 proposal fact sheet — https://www.faa.gov/newsroom/fact-sheets/2026-Restricting-Drones-Critical-Infrastructure.pdf
- SC H4679 draft text (prever, 2025-12-17 — draft, verify enrolled act) — https://www.scstatehouse.gov/sess126_2025-2026/prever/4679_20251217.docx
- S.C. Code §40-18-60 (proprietary security) — https://law.justia.com/codes/south-carolina/title-40/chapter-18/section-40-18-60/
- S.C. Code §40-18-50 (contract security) — https://www.lawserver.com/law/state/south-carolina/sc-code/south_carolina_code_40-18-50
- S.C. Code §16-11-600 (trespass after notice) — https://law.justia.com/codes/south-carolina/2022/title-16/chapter-11/section-16-11-600/

Secondary / trackers (Dec 2026 status checks; re-verify):
- Part 108 status — https://licensedtofly.com/blog/beyond-visual-line-of-sight-rules ; https://www.uasdashboard.com/guides/part-108-guide ; https://uashield.com/guides/part-108-bvlos-status ; https://droneauthority.org/laws/part-108 ; https://dronebundle.com/blog/part-108
- Part 107 / waivers / over people / night — https://appyelephant.com/us/faa-part-107-drone/regulations ; https://107groundschool.com/learn/part-107-waivers ; https://www.imagemedialab.com/video-blog/part-107-waivers-night-over-people-dfw-airports
- Remote ID / registration — https://uashield.com/federal-drone-laws/14-cfr-part-89 ; https://www.openchecklists.net/ground-school/part-107/registration-remote-id/
- DJI / FCC status — https://www.flybyguys.com/blog/us-foreign-drone-ban ; https://droneintelligence.ai/intelligence/dji-ban-us ; https://acme.shootportal.app/blog/dji-drone-ban-explained ; https://windhorse.aero/rules/dji-ban/ ; https://www.legal500.com/intelligence/united-states/media-telecoms-it-entertainment/fcc-adds-drones-to-the-covered-list
- SC drone law — https://www.flyusi.org/guides/drone-laws/south-carolina ; https://www.lawlertapp.com/drones/SC ; https://legalclarity.org/south-carolina-drone-laws-rules-every-pilot-must-follow/ ; https://dronepilothq.com/can-i-fly-a-drone-in-columbia-sc
- SC security licensing — https://cguardpro.com/en/blog/south-carolina-security-guard-company-license/ ; https://safetrac.io/how-to-start-a-security-company-in-south-carolina/
- SC recording / biometric — https://www.recordinglaw.com/smart-glasses-recording-laws/south-carolina-smart-glasses-recording-laws/
- Section 2209 proposal analysis — https://www.drone.contractors/articles/faa-critical-infrastructure-drone-restrictions/

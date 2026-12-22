# Cycle 5 Lane C — firmware / AES / WebRTC trust (deep protocol research)

Date: 2026-12-21 (America/New_York). Research only: no logins, no
binaries downloaded/run, no robot contacted, no root/flash/jailbreak,
no safety-disabling. Web research was available; sources below were
read via search snippets 2026-12-21 (crawl dates noted where the
search result gave one). Nothing here is proven on Landon's sealed
Air — **PROVEN** below means proven-in-source (code/docs literally do
or state this), per `webrtc-audit.md` labelling.

## 0. Source-family warning (read first)

Most "newer sources" on this protocol are **one author family**:
Konstantin Severov / legion1581 — `unitree_webrtc_connect` (PyPI,
GitHub), `unitree_webrtc_sdk`, wiki.robolegion.com, robolegion.com,
and every DeepWiki page generated from his repos. Counting PyPI +
wiki + SDK site as three sources is double/triple-counting. Genuinely
independent families found this cycle:

| Family | Independence note |
|---|---|
| legion1581 (Severov) | Primary implementer; audited at `e84d48e` in `webrtc-audit.md` |
| 78 Research Lab blog | Independent security-research write-up of BLE/WebRTC/OTA; corroborates AES-key origin without citing the driver |
| abizovnuralem `go2_ros2_sdk` | Independent ROS2 stack; **but its AES fetch delegates to legion's CLI**, so it corroborates the handshake requirement, not the retrieval path |
| Cyberwave `go2-ros2-driver` docs | Independent vendor driver; same delegation caveat for key fetch |
| MYBOTSHOP / QUADRUPED Robotics manual | Distributor manual (EDU-scoped); independent of legion |
| ROBOLERO guide (2026-11-27) | Document-based, explicitly no physical unit tested |
| dinno.be Go2 docs/tutorial | Independent; simulator mirroring real format — rates may be sim-set, treat as weak |
| tfoldi `go2-webrtc` | Older independent JS stack (pre-AES era); useful only as a conflict flag (§3) |
| Zhengtao FAQ, DeepWiki, reporank | Derivative/aggregated; **not counted as sources** |

## 1. Firmware ≥1.1.15 AES key: does retrieval need app / account / root?

| # | Claim | Label | Source + date | Firmware scope |
|---|---|---|---|---|
| 1.1 | LAN handshake `con_notify` returns `data2=3`; RSA pubkey wrapped under per-device AES-128-GCM key; without it the handshake cannot start | CLAIMED (strong: 3 families) | legion PyPI 2.4.1 (crawled ~2026-12-10); `go2_ros2_sdk` README (crawled 2026-12-20); Cyberwave docs (updated ~2026-11-27) | Go2 ≥1.1.15 (back-ported from G1 ≥1.5.1) |
| 1.2 | Key is generated during BLE binding, reaches the owner's account through Unitree cloud, stored on robot at `/unitree/etc/key/aes_key.bin` | CLAIMED (2 families) | 78 Research Lab #4 (crawled 2026-12-20); legion README (same path, "RSA-wrapped", surfaced as `dev.key` in `device/bind/list`) | ≥1.1.15 |
| 1.3 | Retrieval path: log in to Unitree cloud with the bound account → `device/bind/list` → `dev.key` (32 hex chars), via `unitree-fetch-aes-key --device-type Go2` | PROVEN (source) for the CLI doing this; CLAIMED that cloud still serves it | `webrtc-audit.md` §2.3 (source audit 2026-12-20); go2_ros2_sdk + Cyberwave both point users at this same CLI | ≥1.1.15 |
| 1.4 | **Root is NOT required** for the supported retrieval path; app binding + bound account + one cloud login is | CLAIMED (strong) | Follows from 1.2+1.3 across families; no source describes root as part of normal fetch. Reading `aes_key.bin` directly would need on-robot access — that path is out of scope (D-001) and not needed | ≥1.1.15 |
| 1.5 | Key is per-device, stable across re-pairings | CLAIMED (**single-family**: legion only) | legion PyPI/README | ≥1.1.15 |
| 1.6 | Cloud fetch can be blocked by WAF (HTTP 567); driver uses browser-TLS impersonation | CLAIMED (single-family + issue #65 title) | `webrtc-audit.md` §2.3/§9 | n/a (cloud side) |
| 1.7 | Remote (STA-T/cloud TURN) does not use the AES key | CLAIMED (weak, one line in `firmware-landmines.md` citing legion) | Not re-corroborated this cycle | ≥1.1.15 |

**Answers to the lane question:** app — yes, BLE binding in the
Unitree Go app is where the key originates (1.2). Account — yes, the
bound account's cloud login is the retrieval path (1.3). Root — no
(1.4). So the trust chain is: physical BLE bind → Unitree cloud holds
a copy of a LAN-control credential → anyone with the bound account
credentials (or a cloud-side flaw) can fetch LAN control of the dog.
Treat the key + serial as credentials: fetch once by Landon himself,
store 0600, never log, then block the dog's internet (already the
plan). Note the G1-scoped UniBLEed disclosure (boschko, ~2026-08)
found a cloud endpoint decrypting AES keys without an ownership
check, later fixed per the researcher — **G1 scope only, do not
transfer to Go2**, but it is precedent that Unitree cloud key-handling
has had ownership-check bugs; another reason the key must be fetched
and archived early, and the dog kept off the internet after.

**Still UNKNOWN:** whether the key rotates/changes on unbind→rebind
to a different account (1.5 says stable across *re-pairings*, which
may not mean account transfer); whether fetch works if the dog is
bound but offline; whether a secondhand/sealed unit could arrive
pre-bound (landmine #19 — no new evidence); key revocation path if
leaked (no source describes one — assume none: leak = permanent LAN
credential for that unit until proven otherwise).

## 2. First-bind forced-update behaviour

| # | Claim | Label | Source + date | Scope |
|---|---|---|---|---|
| 2.1 | Distributor manual: update firmware before first use; outdated firmware "may restrict proper app usage" and prompts a pop-up; recommended to update first | CLAIMED | MYBOTSHOP Go2 manual (EDU-scoped, crawled 2026-12-20) | Go2 generally, pre-1.1.15 era text |
| 2.2 | OTA is app-driven: prone robot, Settings → Update, keep app open, reboot after; read offered version/notes before pressing Update | CLAIMED | ROBOLERO 2026-11-27 (document-based, no unit); MYBOTSHOP | Go2 |
| 2.3 | First bind = register account, power on, Bluetooth add-robot, choose AP or Wi-Fi mode | CLAIMED (2 families) | MYBOTSHOP manual; `firmware-landmines.md` [3] | Go2 |
| 2.4 | Update is **forced / non-skippable** on first bind, or app refuses all use until updated | **UNKNOWN** | No source found states non-skippability; 2.1 says "restrict" + "recommended", which is weaker. No first-person sealed-Air account found | — |
| 2.5 | Shipped firmware is visible in-app before any update prompt must be answered | **UNKNOWN** | Assumed by our pinning checklist; no source confirms ordering | — |
| 2.6 | App offers an auto-update off toggle | **UNKNOWN** | Still no source (landmine #10 [U] stands) | — |

Net: the "forced update" fear is **not established**; what is
established is a strong update-first push with possible app
restriction on old firmware. The risk decision is unchanged (record
version before accepting anything), but CLAIMS wording "first
bind/update prompt is the main firmware risk" should not harden into
"forced". If shipped fw is already ≥1.1.15, the update question is
moot for AES purposes — the key path applies either way, and pinning
then only guards against *future* breakage.

## 3. Single-client session limits

| # | Claim | Label | Source + date | Scope |
|---|---|---|---|---|
| 3.1 | Go2 accepts one WebRTC client at a time; second offer → SDP `reject` → `RobotBusyError`; close the app first | CLAIMED (strong within family) + PROVEN reject-handling in source | legion PyPI 2.4.1 / wiki (same family); `webrtc-audit.md` §1, issue history | Go2 all fw in supported range |
| 3.2 | As2/H2 accept several clients; Go2/R1/G1 do not | CLAIMED (single-family) | legion PyPI 2.4.1 | Model-scoped |
| 3.3 | Without a security token only one connection; **with a valid token, multiple simultaneous clients (app + WebRTC app) are possible** | CLAIMED (**conflicts with 3.1**; older, pre-AES era, `:8081` token-sniffing context) | tfoldi `go2-webrtc` README (crawled 2026-12-16, content clearly older) | Legacy fw / legacy signaling |
| 3.4 | After loss, robot may hold the single-client slot 10–20 s before accepting a new offer | CLAIMED (single-family) | `webrtc-audit.md` §9 (source comment + issue #26) | Go2 |
| 3.5 | `go2_ros2_sdk`: "close the connection with a mobile app before connecting" | CLAIMED (independent family, consistent with 3.1) | go2_ros2_sdk README, crawled 2026-12-20 | Go2 WebRTC |

Net: one-client stands as the planning assumption, now with one
independent corroboration (3.5). But 3.3 is a real conflict flag: a
token-based multi-client mode may have existed on legacy signaling
and may or may not survive ≥1.1.15. **Do not design around
multi-client** (T5 sequential handoff already assumes one client);
if T2/T3 ever observes a second session succeeding, that is a
finding to record, not a feature to use — an uncoordinated second
client is a safety hole, not a convenience (cf. 3.2's "nothing
coordinates their commands").

## 4. Sport Move 1008 vs avoidance Move 1003 — does the distinction hold?

| # | Claim | Label | Source + date | Scope |
|---|---|---|---|---|
| 4.1 | Sport: `rt/api/sport/request`, Move=1008, StopMove=1003; Move decays, dog stops ~1 s after last Move, resend ~10 Hz | CLAIMED (multi-family) | dinno tutorial (crawled 2026-12-21); legion wiki; `webrtc-audit.md` §4 | Go2, both fw generations for core IDs |
| 4.2 | Avoidance is a separate service: `rt/api/obstacles_avoid/request`, SwitchSet 1001 / SwitchGet 1002 / Move 1003 / UseRemoteCommandFromApi 1004 | PROVEN (source constants) + CLAIMED behaviour | `webrtc-audit.md` §6; official `unitree_sdk2` obstacles_avoid client exists as separate service (DeepWiki summary of official repo — derivative, weak) | Go2 |
| 4.3 | **ID collision is topic-scoped**: 1003 = StopMove on sport topic, Move on avoidance topic. Sending avoidance-Move parameters to the sport topic (or vice versa) is a wrong-action bug class | PROVEN (source tables) | `webrtc-audit.md` §4/§6; dinno table confirms sport side independently | All |
| 4.4 | Routing velocity "through the firmware obstacle avoidance pipeline **instead of** the standard Sport API" is a driver-level choice; driver sends SwitchSet + UseRemoteCommandFromApi so firmware accepts API velocity | CLAIMED (independent family) | Cyberwave docs (updated ~2026-11-27) | Go2, fw unspecified — assume ≥1.1.7 |
| 4.5 | Sport Move 1008 is **not** avoidance-filtered; avoidance intercepts wireless-controller sticks and its own Move 1003 | CLAIMED (inference, **no direct A/B test found in any newer source**) | Cycle 1 unknowns; 4.4's "instead of" wording supports but does not prove it (vendor docs, could describe their routing only) | Go2 |
| 4.6 | FreeAvoid 2048 / SwitchAvoidMode 2058 trick-gated OFF on Air | CLAIMED (**single-family**: legion MCF table) | `webrtc-audit.md` §4; CLAIMS Cycle 1 | MCF fw ≥1.1.7, Air |

Net: the API-level distinction (4.2/4.3) **holds** in newer sources,
and 4.4 is the first independent-family statement consistent with
"sport path bypasses avoidance". But 4.5 — the safety-load-bearing
version — remains an inference nobody has A/B-tested in print:
no source found drives sport Move 1008 at a wall with avoidance on
and reports contact/no-contact. Governor design must keep assuming
**zero avoidance protection on the sport path** (ObstacleGate is the
only layer) until T9/T10 measures it. Also note Cyberwave claims
avoidance fuses "ultrasonic + LiDAR" — Go2 sensor list in other
sources is LiDAR L1 + camera + IMU; ultrasonic claim is
**unverified, possibly vendor-doc error**; do not cite it for
`range_obstacle` independence (Cycle 3 already assumes shared path).

## 5. Voxel rate evidence

| # | Claim | Label | Source + date | Scope |
|---|---|---|---|---|
| 5.1 | No Hz stated anywhere in legion driver repo | PROVEN (source grep) | `webrtc-audit.md` §8 (2026-12-20) | — |
| 5.2 | Voxel map ~7 Hz at fw 1.1.7 (was ~2 Hz old stack) | CLAIMED (weak; traffic-saving-confounded per CLAIMS correction) | `firmware-landmines.md` [5][6][7] (legion-family wiki + dinno) | ≥1.1.7 |
| 5.3 | Voxel grid 128×128×38, 5 cm, LZ4, "about five times a second" | CLAIMED (weak: sim mirrors real format; rate may be sim-set) | dinno Go2 docs (crawled 2026-12-20) | Unspecified fw |
| 5.4 | `voxel_map_compressed` ~10 Hz | CLAIMED (very weak: DeepWiki-generated from z4rtc, no method) | DeepWiki z4rtc (updated ~2026-02) | Unspecified |
| 5.5 | `/lidar` PointCloud2 at 2 Hz | **Not a wire rate** — ROS republish timer, explicitly decoupled from WebRTC reception | alexlin2 `unitree_go2_ros` DeepWiki | n/a |
| 5.6 | Grid geometry 128×128 per z-slice at 0.05 m (6.4 m span) | PROVEN (source arithmetic) + dinno 128×128×38 consistent | `webrtc-audit.md` §8; dinno | — |

Net (corrected Cycle 5 closing): counted source families support
claimed wire rates of **~5 to ~7 Hz** with no methodology anywhere
(no firmware, no traffic-saving state, no idle-vs-walking, no
inter-arrival distribution). The ~10 Hz figure (5.4) is DeepWiki,
derivative and not counted per §0, so it does not widen the span.
The ledger's "5–7 Hz, walking at low end" (Cycle 1) matches that
span but is not confirmed by it. Rate remains **UNKNOWN**;
sensor-latency placeholder (0.30 s) must not be tightened on this
evidence. 5.5 is
the trap to warn about: republish timers masquerading as sensor
rates — any future "2 Hz lidar" claim is probably this.

## 6. What T0–T5 must measure (this lane's settlers)

- **T0** (unbox, before bind): photograph serial + box labels;
  record whether any firmware version is visible pre-bind; note
  controller presence (sole non-WebRTC stop path). Do not accept
  any update prompt yet.
- **T1** (bind): record shipped firmware **before** answering any
  update prompt; record exact prompt wording + whether it can be
  deferred/dismissed and whether app functions work if deferred
  (settles 2.4/2.5); bind to Landon's account via BLE; if fw
  ≥1.1.15, Landon fetches AES key himself (bound account, own
  machine, no shell-history/log exposure), stores 0600, records
  only success/failure + region/device-type used — never the key;
  check for auto-update toggle (settles 2.6); then pin: router-block
  dog internet, DHCP reservation.
- **T2** (connect, read-only): log signaling port + `data2` value
  actually returned (settles which auth band this unit is on,
  independent of app-reported version); connect with app closed;
  then, supervised and stationary, attempt a second client / open
  app and record reject behaviour (settles 3.1 on this unit; if it
  *succeeds*, stop and record — safety finding); measure
  stale-slot duration after a deliberate disconnect (settles 3.4);
  log actual IP/mode (AP vs STA).
- **T3** (state, read-only): motion mode actually active
  (normal/MCF), avoidance SwitchGet + `obstaclesAvoidSwitch` +
  `range_obstacle[4]` raw values; confirm no command IDs are sent
  to the wrong topic (4.3) by code review before any motion test.
- **T4** (camera): resolution/fps/latency as delivered (unchanged
  from protocol doc).
- **T5** (voxel/pose): timestamp every voxel frame ≥60 s idle +
  walking-equivalent, traffic-saving off vs on, report
  inter-arrival mean/p95/p99/max + point counts (settles §5 on this
  unit/fw); appearance/clearing/ghosting per existing protocol;
  pose drift on taped loop. Sport-vs-avoidance filtering (4.5) is
  **not** a T0–T5 item — it needs motion toward an obstacle and
  belongs to T9/T10 supervised tests; T0–T5 must not imply it.

## 7. Ledger corrections proposed (for coordinator; this lane edits nothing else)

1. AES row: upgrade source from "Gemini" to multi-family CLAIMED
   (legion + go2_ros2_sdk + Cyberwave + 78RL for key origin);
   add "needs app bind + bound account, not root".
2. "First bind forces update": soften to UNKNOWN — update-first
   push + possible app restriction claimed; non-skippability
   unproven (§2).
3. Single-client: add independent corroboration (go2_ros2_sdk) and
   the tfoldi token multi-client conflict flag (§3).
4. Voxel rate: counted-family claimed span ~5–7 Hz, no
   methodology (DeepWiki ~10 Hz derivative, not counted); keep
   UNKNOWN, warn re republish-timer rates (§5).
5. Avoidance: API distinction holds in newer sources; "sport Move
   unfiltered" still inference without A/B test — keep CLAIMED,
   note Cyberwave "instead of Sport" as supporting, not proving (§4).

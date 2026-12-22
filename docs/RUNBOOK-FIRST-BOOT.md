# RUNBOOK — Go2 Air first boot, T0–T11 (guided)

Status: **prep only. No robot connected yet, nothing here proven on a real
Air.** Canonical T0–T11 numbering defined here from HARDWARE-SPEC.md
"First-boot-on-dog integration" sequence + README first-test sequence +
V0.md (T5 = voxel/pose verdict, T7 = halt timing). If another doc implies a
different numbering, this file wins.

Companion script: `tools/first_boot.py` — `--mock` dry-runs the whole
checklist, `--guided` is an attestation logger. **It never sends robot
commands; `--live/--real/--motion` are refused.** App motion (T0/T5b) is supervised operator driving; code motion
(T6+, BLOCKED today) goes through the governor only — never driver
examples or joystick publishing.

Printable cards: `docs/CARD-T0-T5.md` (one page; code read-only, no code
motion — only the supervised app stand/drive a step explicitly names) and
`docs/CARD-T6-T11-DO-NOT-START.md` (separate page; **do not start until
the T0–T5 analysis has been reviewed by Landon** and Gate A is recorded —
see BLOCKED staging). Cards are checklists only; this file wins on conflict.

## Before you start (preflight — unstated-knowledge removal)

- **People:** 2 minimum whenever the dog can move (T0, T5a-continuity,
  T5b/T5e, all T6+): operator (app/code) + spotter (watches dog and lane
  only, no phone, no typing). One person cannot spot and run
  `--guided` at the same time; attest after the dog is settled.
- **Place/kit:** clear flat floor ≥3×3 m for T0–T5 (2 m square + margins),
  painter tape, tape measure, cardboard box, phone with official app,
  laptop, charger + manual. No kids/pets in the area. Budget hours, not
  minutes: T5 alone is ≥100 box trials + 600 s stationary + 6 app drives.
- **Battery:** >50% before *every* step (not just T6+); abort at ≤50%; recharge between
  steps if needed and log it. Starting a 600 s capture at 51% is a fail
  waiting to happen — charge first.
- **Words used below:** *STA-L* = dog joined to your LAN as a station on
  an isolated SSID/VLAN; *AP* = laptop joined to the dog's own hotspot.
  *Close the app completely* = swipe it from recents / force-stop, then
  wait 30 s before code connects (a backgrounded app may still hold the
  one WebRTC client). *Sole client* = the other client is closed and
  verified closed, not merely idle. *p95* = 95th percentile of the
  trials (sort, take the value 5% exceed) — never report a mean instead.
  *Median pose* = median of the 60 s of samples, per axis.
- **Speed ≤0.2 m/s in the app** (no speedometer is assumed): slowest stick
  deflection that moves the dog, and a taped 1 m must take ≥5 s. If it
  crosses faster, you are over — stop, restart that drive slower.
- **Settings you cannot find are `blocked`, not a guess.** Firmware
  version, auto-update toggle, avoidance on/off: screenshot what the app
  shows. If a prompt appears before firmware is visible, screenshot it,
  decline/back out — never accept an update "to see the version". If
  avoidance ON cannot be verified in the app (or by read-only
  `SWITCH_GET`, protocol §7), T5b/T5e are `blocked`; do not toggle
  unknown settings hunting for it.
- **App-stage emergency stop:** release the sticks, use the app's
  stop/stand-down control if shown, keep clear, do not grab legs/body
  of a moving/falling dog. Code-stage stop: disconnect code. There is
  no assumed physical e-stop until T0 inventory proves a controller
  was in the box.
- **Resume rule:** a fail/abort/blocked ends the session's checklist.
  After fixing the cause, restart from the failed step; T0–T1 facts
  carry over only if firmware, account, network, and dog are unchanged.
  Never resume mid-T5 trial set — rerun that sub-step's trials in full.

## Ground rules (all steps)

- Sealed unit, shipped firmware unknown = #1 risk. **Decline updates,
  disable auto-update, block dog MAC from internet, LAN-only.** Pin
  firmware for the project; check driver releases before ever updating.
- One WebRTC client at a time: Unitree app fully closed before code connects
  (`RobotBusyError` otherwise).
- Secrets (AES key, account password, Wi-Fi PSK): own account only, stored
  only in `secret.env` mode 0600. Never in chat, logs, git, screenshots.
- Governor is sole motion egress once Patrol OS is in the loop: caps
  0.6 m/s / 0.8 rad/s (first tests use 0.2 m/s), 20 Hz Move refresh,
  dead-man, graded stop (StopMove → BalanceStand 2 s → StandDown → Damp
  only at standstill — damping a walking 15 kg dog drops it).
- Sequential: **a fail stops the checklist.** Later steps do not run,
  especially motion steps after a read-only failure. Fix, then restart
  from the failed step (T0–T1 facts carry over if unchanged).
- **Global abort (every step, including read-only):** person/pet enters
  the area; dog falls, lunges, or moves uncommanded; battery ≤50%;
  dog hot, wet, damaged, or swollen battery; a required setting/state
  cannot be verified. Abort = stop the step, settle/disconnect as in
  preflight, log `abort` with the trigger. "Probably fine" is not a pass.
- Every step logs: date/time, operator, firmware, driver version, result,
  the step's log fields, verbatim errors (secrets scrubbed).
  `python3 tools/first_boot.py --guided` prompts for each step's typed log fields on pass (blank/placeholder answers re-prompt, never pass; the log is written incrementally after every step, abort included);
  operator and driver version go in the note/sidecar named there.
  An attestation with blank log fields is not a pass. Log file:
  `first-boot-YYYYMMDD.jsonl` via `python3 tools/first_boot.py --guided --serial-prompt --log ...` (serial prompted no-echo; only its hash is logged, and one serial hash across the log is required for CLAIMS eligibility) plus
  tape measurements/photos noted by filename.
- Environment for T6+: clear flat floor/lane, taped marks, cardboard box,
  spotter, controller/e-stop in hand, no kids/pets in lane, battery >50%,
  dog cool and dry. **Abort any motion step if a person/pet enters the
  lane, battery falls to ≤50%, or the dog/mount is hot, wet, or shifting.**
  Backpack mounted **only after T6 passes** handheld/
  laptop first, and only with clearance photos (LiDAR/camera/vents clear).
- Dead-man must be named before T7 (device + how release stops Move
  refresh) and logged; "dead-man held" with no named device is ambiguous,
  not a pass. Dashboard e-stop/dead-man are currently MOCK (send nothing),
  the dashboard latch is **per-browser `localStorage` only**, and bodyd
  runs the sim — T9 paths (b)/(c) cannot pass until a server-side
  bodyd/governor latch exists and is code-reviewed; record them BLOCKED
  (`--guided` accepts `blocked`, which stops the sequence and never
  counts as a pass), never pass by analogy or from one browser.
- **Client ownership (Cycle 3, resolves the T5 conflict): exactly one
  WebRTC client holds the dog at any moment.** The app and code can
  never be connected together (`RobotBusyError`); there is no
  "drive by app while code streams voxels" step anywhere in this
  runbook. Every step names its sole client; handoffs are explicit
  disconnect → verify closed → connect. Who drives, by stage:
  T0/T5b supervised **app** driving only; T2–T5a/T5c code is sole
  client and sends **no motion commands** (read-only subscribes/queries
  per measurement protocol); T6+ code motion only through the governor
  (see BLOCKED staging below). Publishing simulated joystick packets to
  `rt/wirelesscontroller` from code is **forbidden at every stage**: it
  is ungoverned motion egress with an unknown value→speed scale and
  only a claimed avoidance intercept — it bypasses the governor
  (D-001.3) exactly like the closed legacy live path.
- **BLOCKED staging (Cycle 3): T0–T5 can pass as written below.
  T6–T11 cannot pass today**, for a structural reason, not a tuning
  one: D-001.4 keeps `RealWebRTCAdapter` refusing motion until
  T0–T11 pass, but T6–T11 governor motion needs that adapter, and
  driving T6–T11 from driver examples instead would bypass the
  governor as sole egress (D-001.3). Circular. Unblocking needs a
  recorded Landon decision in DECISIONS.md splitting the gate —
  recommended: Gate A after T0–T5 pass + adapter code review enables
  a supervised test mode (caps ≤0.2 m/s, dead-man, spotter) for
  T6–T10; Gate B after T11 enables patrol. Until that decision
  exists, record T6 as `blocked` and stop; do not substitute driver
  examples, the app, or joystick publishing and call it T6–T11.

## Steps

### T0 — Bind + record + decline update `[manual]`
Do: unbox/inspect (inventory: is a physical handheld controller in the box? log in note — gates optional T5e), charge per manual, bind in official app to Landon's own
account, confirm app stand/walk/trick on clear floor. Record firmware +
serial **privately** (not in the JSONL log). Decline any update prompt;
disable auto-update in app settings.
Pass: app control works; firmware/serial recorded; no update installed;
auto-update off.
Abort: damage, swollen battery, forced update with no decline path,
bind/account mismatch.
Log: `firmware, update_declined, auto_update_off, app_control_ok`
Failure → stop; resolve with seller/Unitree. A forced update changes the
AES/command-ID facts every later step depends on — re-plan, don't push on.

### T1 — AES key (fw ≥1.1.15) + internet lockdown `[manual]`
Do: if fw ≥1.1.15, fetch per-device AES key with own account
(`unitree-fetch-aes-key --device-type Go2`), store only in `secret.env`
0600. Router: block dog MAC from WAN, static DHCP lease, isolated SSID if
STA-L. Close app completely.
Pass: key in 0600 file (or fw <1.1.15 logged N/A); WAN block verified;
static lease set (isolated SSID if STA-L); app closed.
Abort: key would need to go through chat/log; dog can't be kept offline.
Log: `aes_required, aes_stored_0600, wan_blocked, app_closed`
Failure → fix storage/router first; never share the key as a workaround.

### T2 — AP/LAN connect, no motion `[read-only]`
Do: join dog AP (expected `192.168.12.1` — log actual) or STA-L. Open
WebRTC session via driver examples; send nothing; hold 2 min.
Pass: connects, actual IP logged, no `RobotBusyError`, stable 2 min.
Abort: repeated handshake failure; wrong device at IP; app still holding client.
Log: `mode_ap_or_sta, robot_ip, connect_seconds, busy_error`
Failure → check app closed, AES/fw match, AP vs STA-L. Max 5 attempts
total (each connect try counts, including after a fix), then capture
driver error verbatim and stop — see Tree C, do not loop-retry.

### T3 — Read-only state (sportmodestate) `[read-only]`
Do: sequential handoff, never simultaneous clients — if a standing
posture is needed, stand the dog with the app first, close the app
completely, then code sole client runs the read-only
`sportmodestate` stream 2 min. Battery %, mode, IMU/pose fields.
No sport commands from code; any posture change disconnects code
first (app stand while code streams is the simultaneous-client
step this method eliminates).
Pass: state updates continuously, values plausible, no disconnects.
Abort: frozen state, wild battery jumps, repeated drops.
Log: `state_hz, battery_pct, mode, disconnects`
Failure → link/driver/fw combo unproven; record versions, do not advance.

### T4 — Camera stream `[read-only]`
Do: driver `camera_stream` 2 min; measure resolution/fps; clap/wave
latency test; save one frame locally (no cloud upload).
Pass: stable video; **actual** resolution/fps/latency logged (720p15 is
claimed, not assumed).
Abort: no video; sustained latency >1 s (perception stop math invalid).
Log: `width, height, fps, latency_ms`
Failure → perception downgrades to LiDAR-only; no person-detection claims.

### T5 — LiDAR voxel + pose/odometry `[read-only]` — decides odometry
**Method (Cycle 3): sequential client handoff, never simultaneous.**
Appearance/clearing/ghosting need no driving at all (human moves the
box, dog stationary, code sole client). Moving drift is measured
*between* two code sessions with app driving in between, and is only
valid if pose continuity across reconnect is proven first. Compressed
voxel map only — raw cloud is not forwarded. Full trial design and
threshold derivation: `docs/research/t0-t5-measurement-protocol.md` §9.

- **T5a — static, code sole client** (app fully closed, verified):
  stand the dog via app first, close app, then connect code. If the
  dog sits/lies on app disconnect, log posture (`mode`, `body_height`)
  and run static trials in that posture, labelled — thresholds from a
  lying dog do not transfer to standing patrol. Log voxel rate/point
  count/frame axes (x fwd, y left, z up?); cardboard at taped
  0.25/0.5/1.0/1.5/2.0 m; appearance + clearing/ghosting trials
  (box slid in/out by hand at host-timestamped instants, ≥20 trials
  per distance); empty-room point-count baseline; stationary pose
  600 s; **pose continuity (second-mark method, Cycle 3 closing):
  same-spot reconnect deltas alone cannot exclude
  reset-to-origin** (pose resetting to origin on every connect
  passes a same-spot check trivially and T5c drift then reads ~0
  regardless of true drift). Tape two marks A and B exactly 1.0 m
  apart (second known position, heading marks at both). Code
  session at A: record `pose_A` (60 s median). Disconnect code;
  app sole client, supervised drive **≤0.2 m/s**, avoidance ON,
  spotter, A→B; close app; code reconnects: `pose_B − pose_A`
  must match the taped 1.0 m displacement within ±0.10 m,
  direction included — continuity pass requires this non-trivial
  pose displacement evidence. App-drive B→A, code pose must
  return within ≤0.10 m / ≤5° of `pose_A`. Repeat ×3 alternating
  A→B / B→A. Any cycle failing = continuity fail.
- **T5b — app sole client** (code disconnected, verified): record
  `pose_start` (60 s median from T5a session) and tape start
  mark/heading; supervised app-drive (**≤0.2 m/s** — app driving
  is ungoverned at this stage, say the speed and hold it) a taped
  2 m square back onto the start mark at the original heading,
  avoidance ON, spotter, clear lane. No voxel/pose stream exists
  during this drive — that is expected, not a gap to improvise
  around. ×3 (CW, CCW, CW), **with a code handoff between
  repeats**: after each repeat close the app, code reconnects and
  records `pose_end_i` (60 s median), then reopen the app for the
  next repeat with `pose_start_{i+1} = pose_end_i`. Without the
  between-repeat handoffs there is one `pose_end` and drift per
  repeat cannot be produced.
- **T5c — code sole client again** (app fully closed): moving
  drift per repeat = `pose_end_i − pose_start_i`. **Valid only if
  T5a second-mark continuity passed** (displacement matches tape
  ±0.10 m and return ≤0.10 m / ≤5° every cycle). If continuity
  failed, do not compute a drift number from a reset frame: log
  `moving_drift_status=blocked`.
- **T5e — optional, only if a physical handheld controller was in the
  box** (inventory at T0; presence/override behaviour UNKNOWN):
  after T5a, code streaming, one tap-stick nudge in a clear 1 m lane,
  spotter ready. If voxels keep streaming (no gap >500 ms) and the
  controller stops the dog, it may be used for a continuous-stream
  moving-drift repeat — the only simultaneous drive+stream method.
  If the stream drops, speed looks >~0.3 m/s, or stop is unclear:
  abort T5e only, fall back to T5b/T5c, no penalty. Never required
  for a T5 pass; never buy a controller for this (no-spend, D-001.5).

Pass: voxels stream (rate logged; ~7 Hz claimed, not assumed); box
range within ±0.3 m of tape at every distance; appearance p95 ≤1.0 s
at ≥0.5 m; clearing p95 ≤2 s and ghost max ≤5 s at ≥0.5 m (0.25 m
never-clearing is the claimed behaviour — record it, it sets the
near-field inspection-reset rule, it is not by itself a fail);
stationary pose drift <0.10 m / <5° over 600 s; **and** either
moving drift ≤0.5 m / ≤20° (or larger but quantified, ×3) with
`moving_drift_status=measured`, or `moving_drift_status=blocked`
with the continuity failure logged. A blocked moving drift passes T5
but **blocks T11 and every autonomy/odometry claim** until measured
under Gate A test mode; it does not block T6–T10 supervised tests.
Abort: no voxel/pose on this Air/fw; pose jump >0.5 m while
stationary; `RobotBusyError` (both clients up — stop, close one,
restart the sub-step); dog moves during T5a; appearance p95 >1.0 s
at ≥0.5 m; person/pet enters lane during T5b/T5e.
Log: `voxel_hz, points_per_frame, axes_verified, appearance_p95_s, clearing_p95_s, ghost_max_s, pose_stationary_drift_m, pose_continuity_ok, pose_second_mark_delta_m, pose_second_mark_tape_m, moving_drift_m, moving_drift_deg, moving_drift_status`
Failure → static failure: obstacle gate stays uncalibrated, T10
blocked until thresholds are re-derived from the measured
appearance/clearing distributions and T5a is re-run. Moving-drift
failure/blocked: odometry verdict FAIL/BLOCKED — AprilTag/dock-frame
only, geofence shrunk by measured (or assumed-worst) drift. Record
the verdict either way; don't soften it. Walking voxel rate and
appearance-while-moving remain UNKNOWN after T5 (no stream exists
while the dog moves under this method) — they are Gate A/T10
measurements, not T5 claims.

### T6 — Stand / graded stop / damp, first code motion `[motion]`
**BLOCKED today** (see BLOCKED staging above): needs Gate A recorded
decision + code-reviewed adapter test mode. Driver examples are not a
substitute — they bypass the governor. Record `blocked`, stop here.
Do (once unblocked): clear floor, controller in hand, spotter. **If T0
inventory found no physical controller, T6+ cannot run as written** —
record `blocked`; a controller is a purchase needing Landon's explicit
item+amount approval (D-001.5; BOM `hardware/bom-final.csv` listed
$250–379 on 2026-12-20, recheck before any order). The app is not a
controller substitute (one-client rule). Governor
only: StandUp → BalanceStand 10 s → StopMove → BalanceStand
2 s → StandDown. Damp only at standstill, explicit.
Pass: clean transitions, no lurch/fall, never damps while walking.
Abort: uncommanded motion, fall, command ignored/delayed >1 s →
controller stop, hands off code.
Log: `stand_ok, graded_stop_ok, damp_at_standstill_ok, falls`
Failure → no backpack, no legs. Check `SPORT_CMD` IDs for this fw
(1.1.7 renumbered them; never hardcode old IDs) before any retry.
**Backpack gate: mount only after T6 passes.**

### T7 — 0.2 m/s leg + halt timing `[motion]`
Do: taped 3 m lane, dead-man held, Move 0.2 m/s for 1 m at 20 Hz refresh,
then stop refreshing. Tape-measure halt distance/time. ×3.
Pass: tracks lane; halts ≤0.5 m / ≤1.5 s after refresh stops, 3/3.
Actual numbers logged — halt time was **unmeasured** in v0 ("~1 s" was
unproven).
Abort: halt >0.5 m, veer out of lane, speed visibly ≫0.2 m/s.
Log: `halt_distance_m, halt_time_s, repeats_passed, speed_mps`
Failure → re-derive governor caps/stop distance from measured halt before
T8+. Do not raise speed to "test through it".

### T8 — Link-kill test `[motion]`
Do: 0.2 m/s leg; mid-leg kill Wi-Fi/client. Spotter + controller ready.
Pass: dog halts itself ≤1 m after link loss, no fall/runaway.
Abort: keeps walking >1 m or falls → controller stop.
Log: `link_kill_halt_m, link_kill_halt_s, fell`
Failure → **no semi-autonomous patrol until root-caused.** Supervised app
control only. This is a hard gate, not a tuning item.

### T9 — E-stop paths `[motion]`
Do: from slow 0.2 m/s leg, one path at a time, explicit re-arm between:
(a) dead-man release, (b) dashboard latched e-stop, (c) Ctrl+C / kill
bodyd, (d) controller stop. **Paths (b) and (c) are BLOCKED
today:** the dashboard latch is per-browser `localStorage` and
sends nothing — a second browser, a cleared profile, or a phone
would show unlatched while the first browser shows ESTOP — and
bodyd runs the sim, so Ctrl+C/kill-bodyd (c) proves nothing about
a real latch or Move decay. (b)/(c) can only be tested once the
latch lives server-side in bodyd/governor, and then must include:
latch in browser 1 → browser 2 shows latched and cannot re-arm →
close both → bodyd restart → still latched → explicit re-arm only.
Pass: every path stops the dog; e-stop latches server-side
(`estop_latch_scope=server`) — no auto-resume on reconnect/restart.
Abort: any path fails, latch scope is per-browser, or motion resumes
without explicit re-arm.
Log: `deadman_ok, dashboard_estop_ok, ctrlc_ok, controller_ok, auto_resume, estop_latch_scope`
Failure → fix governor/bodyd first. One working e-stop is not enough,
and a per-browser latch is not a latch.

### T10 — Cardboard obstacle stop `[motion]`
Do: box in lane at 2 m, 0.2 m/s approach, obstacle gate on (stale voxel
>500 ms = stop). ×3 centred, then half-lane offset.
Pass: stops ≥0.3 m before box, 3/3, no contact; slow-zone logged.
Abort: contact, or stop only via spotter/controller.
Log: `stop_gap_m, repeats_passed, contact`
Failure → tune corridor/stop distance from T5 rate + T7 halt; retest T10.
No yard until pass.

### T11 — 3 m leg, then 10 m supervised loop `[motion]`
Do: only after T0–T10 pass **and** T5 moving drift was measured
(`moving_drift_status=measured`; blocked drift blocks T11). 3 m leg
+ scan pause, then 10 m taped loop at **≤0.2 m/s** (Gate A test-mode
cap; 0.3 m/s needs its own recorded decision raising the cap —
governor caps 0.6/0.8 unchanged), dead-man, spotter, battery >50%
before the step. Backpack only if T6 gate + clearance photos done.
Compare drift vs tape/AprilTag; verify audit hash chain.
Pass: loop completes at ≤0.2 m/s in lane/geofence, final drift
≤1 m and logged, battery >50% throughout/temp sane, audit verifies.
Abort: lane/geofence exit, uncorrected drift >1 m, overheating, mount
shift / LiDAR occlusion.
Log: `loop_completed, final_drift_m, battery_used_pct, mount_ok`
Failure → supervised short-leg only; record which sub-criterion failed.

## After T5 — hard stop

T5 pass/blocked-drift ends Card 1. File the JSONL log + measurements and
send the T0–T5 analysis to Landon for review. **Do not start T6–T11**
(Card 2) until that review is done *and* Gate A is recorded *and* the
adapter test mode is code-reviewed (BLOCKED staging). Same-day momentum
is not approval.

## After T11

As written, D-001.4 (adapter refuses until T0–T11 pass + Landon's
recorded enable) makes T6–T11 unreachable through the governor — see
BLOCKED staging. The passable sequence is: T0–T5 pass → Landon records
Gate A (supervised adapter test mode, ≤0.2 m/s) as a recorded enable decision in DECISIONS.md →
adapter implemented behind governor + code review (caps unchanged) →
T6–T11 → Landon records Gate B → patrol. A pass alone enables
nothing; each gate is its own recorded decision. This runbook does
not enact Gate A/B — until Landon records it, T6 stays `blocked`.
Anything less: the stub keeps refusing motion, and patrol claims stay
"mock/supervised only". File the JSONL log + measurements with the
project; update V0.md proven/claimed/unknown with measured numbers
(voxel Hz, camera fps/latency, halt m/s, drift) replacing claims.

## Decision trees (stop first, then branch — never improvise past a stop)

Costs below are additional spend only; the dog's purchase price is sunk
and not stated here. Any option costing money needs Landon's explicit
approval naming item + amount (D-001.5). Prices from
`hardware/bom-final.csv` (2026-12-20) are stale until rechecked.

### Tree A — Forced firmware update (T0)
1. Prompt with a decline/later path → decline, screenshot, disable
   auto-update, continue T0. (Cost: $0.)
2. Prompt with **no** decline path, update not yet installed → do not
   tap through. Screenshot, back out / close app, power dog down per
   manual. Record T0 `abort`. Then, in writing: ask seller/Unitree
   whether declining is possible and what the return window is.
   Options for Landon (operator decides none of these alone):
   (a) return/exchange while sealed-ish — cost: return shipping/fees
   **unknown**, get seller terms in writing first; (b) accept the
   update only by Landon's recorded decision, knowing it may move the
   dog to fw ≥1.1.15 (AES required, Tree B) and change command IDs —
   T0 restarts from zero on the new firmware; (c) keep as supervised
   app-only dog if it works without updating — $0, no Patrol OS.
3. Update already installed (accidental or pre-applied) → record new
   firmware privately, stop, re-plan. Do not pretend T0 passed on the
   old firmware; AES/command-ID facts must be re-derived.

### Tree B — AES required (T1, fw ≥1.1.15)
1. Fetch with Landon's own bound account works → `secret.env` 0600,
   continue. ($0.)
2. Fetch fails → check, once each: correct bound account, device type
   Go2, network. Capture the CLI error verbatim (no password/key in
   the capture). Still failing → T1 `blocked`, stop before T2.
   Options: (a) seller/Unitree support in writing — $0, timeline
   unknown; (b) app-only supervised dog — $0, no code access, no
   patrol; (c) return/exchange per seller terms — cost unknown (Tree A).
   Never: paste password/key into chat/log, use someone else's account
   or key, pay a third party for a key/unlock, or root/flash around it.
3. fw <1.1.15 → AES N/A, log it, continue. Do not update to "get" AES.

### Tree C — WebRTC won't connect (T2–T3)
Work this list in order; each connect try counts toward the 5-attempt cap:
1. `RobotBusyError` → app (or a second code process) still holds the
   client. Close app completely (preflight), wait 30 s, retry once.
2. Timeout/refused → wrong IP/mode? Confirm AP vs STA-L, actual IP,
   laptop on the same network, VPN/firewall not blocking LAN UDP.
3. Handshake/auth failure → fw ≥1.1.15 without/with wrong AES key
   (Tree B), or driver version mismatch (log driver version/commit;
   audit pins `unitree_webrtc_connect==2.4.1` — changing driver
   version mid-checklist restarts T2).
4. Connects then drops → log disconnect count/timing; that is a T2/T3
   fail, not a pass with asterisks.
After 5 attempts: stop, file verbatim errors + fw/driver/IP/mode.
Options: (a) fix identified cause, restart T2 another session — $0;
(b) app-only supervised dog — $0, no patrol; (c) return/exchange —
cost unknown, seller terms first. Never: root/flash, unofficial
firmware, or a paid "unlock" service to make it connect.

### Tree D — Control requires root/flash (any step)
Trigger: credible evidence (driver/docs/error on this fw) that code
control or needed telemetry is impossible without rooting, flashing,
jailbreaking, unofficial firmware, or disabling safety/avoidance.
**Stop. That path is prohibited (D-001.1/D-001.2) — this runbook does
not recommend it, at any price, from any vendor.** Record the evidence
verbatim, mark the step `blocked`, and give Landon these fallbacks:
(a) **Supervised app-only dog** — $0 additional; no Patrol OS, no
autonomy claims. (b) **Alert-only companion rig** (Pi + sensors that
watch/alert, never drive the dog) — Recommended backpack tier
~$569–682 fresh 2026-12-21 (`docs/decisions/03-backpack-tier.md`;
recheck same-day, needs item+amount approval); capability is
detection/alerting only, not patrol movement. (c) **Return/resell the
Air** — recovery/fees unknown; check seller return window and resale
fees in writing before deciding. (d) **Replace with a model with
official secondary development (e.g. Pro/EDU class)** — price not in
project docs; requires a written quote + Landon's approval, and the
full T0–T11 runbook reruns on that unit. No option is pre-approved.

## Dry-run (do this before the dog arrives)

```bash
cd ~/workspace/go2-air-patrol
python3 tools/first_boot.py --list
python3 tools/first_boot.py --mock --log /tmp/first-boot-mock.jsonl
python3 tools/first_boot.py --mock --fail-at T5   # proves sequence stops
python3 -m unittest discover -s tools -p 'test_*.py' -v
```

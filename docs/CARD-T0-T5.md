<!-- PRINT: 1 page, portrait, narrow margins, 9-10pt. Tick boxes in pen. -->
# CARD 1 — T0–T5 FIRST BOOT · CODE READ-ONLY · NO CODE MOTION
**Full text: `docs/RUNBOOK-FIRST-BOOT.md` (this card never overrides it).**
Only supervised **app** stand/drive where a step says so. No driver-example
motion, no joystick publishing, no root/flash, decline every update.
**A fail/abort/blocked stops the card.** Blank log field = not a pass;
log fields take real typed values (numbers, true/false, dotted IP) —
placeholders like `x` are rejected by the logger's schema check.
One WebRTC client at a time: app XOR code, never both.

**Before T0** ☐ 2 people (operator + spotter) ☐ clear flat floor, ≥3×3 m,
no kids/pets ☐ painter tape + tape measure ☐ cardboard box ☐ phone (official
app) + laptop on LAN ☐ charger/manual ☐ battery >50% before every step
(recharge between steps if needed; log it) ☐ log file started:
`python3 tools/first_boot.py --guided --serial-prompt --log first-boot-YYYYMMDD.jsonl` (logger only — serial prompted no-echo, hash only in log;
sends nothing; spotter watches dog while operator types, never both jobs)
☐ Date/time/operator/driver version noted. **Secrets never in log/chat/photo.**

**STOP ANY TIME if:** person/pet enters area · dog falls, lunges, or moves
uncommanded · battery ≤50% · dog/mount hot, wet, damaged, swollen battery ·
you cannot verify a setting the step requires (record `blocked`, don't guess).
App-stage stop: release sticks, use app stop/stand-down if shown, keep clear,
do **not** grab legs/body. Code-stage stop: disconnect code; dog should stay.

☐ **T0 Bind (app sole client).** Inventory box — handheld controller? Y/N
(gates T5e). Inspect; charge per manual. Screenshot every prompt *before*
tapping. Bind to Landon's own account. Record firmware + serial **privately**
(not in JSONL). Decline update; auto-update OFF (screenshot proof; toggle
not findable = `blocked`). Stand/walk/trick briefly, clear floor, spotter.
*Pass:* app control OK, fw/serial recorded, no update, auto-update off.
*Abort:* damage/swollen battery/forced update/no decline → Tree A.

☐ **T1 AES + lockdown.** fw ≥1.1.15 → fetch key, own account only
(`unitree-fetch-aes-key --device-type Go2`), store only `secret.env`,
verify `chmod 600`. fw <1.1.15 → log AES N/A. Router: block dog MAC from
WAN (verify in router UI), static DHCP lease, isolated SSID if STA-L.
Then close app **completely**: swipe from recents/force-stop, wait 30 s.
*Abort:* key would pass through chat/log, or dog can't stay offline → Tree B.

☐ **T2 Connect, send nothing (code sole client).** Join dog AP (expected
192.168.12.1, log actual) or STA-L. Read-only session, hold 2 min.
*Pass:* connects, IP logged, no `RobotBusyError`, stable. Max 5 attempts
total, then verbatim error (secrets scrubbed) + stop → Tree C.

☐ **T3 State (code sole client).** Need standing? Stand via app first,
close app fully (30 s), then code. Stream `sportmodestate` 2 min; no sport
commands. *Pass:* continuous updates, battery/mode plausible, 0 disconnects.
Frozen/wild battery/repeated drops = fail, stop.

☐ **T4 Camera (code sole client).** Stream 2 min; log **actual** width/
height/fps; clap/wave latency; save 1 frame locally, no cloud upload.
*Abort:* no video, or latency >1 s sustained. (720p15 is claimed, not fact.)

☐ **T5 LiDAR/pose — handoffs, never app+code together.**
☐ T5a code sole client, dog stationary: voxel Hz/points/axes; box by hand
at taped 0.25/0.5/1.0/1.5/2.0 m, ≥20 appearance/clearing trials each;
empty-room baseline; stationary pose 600 s. Dog sits on disconnect? Log
posture, label results — lying thresholds ≠ standing.
☐ Continuity (must exclude reset-to-origin): tape A/B 1.0 m apart, heading
marks. Code at A: `pose_A` (60 s median) → disconnect → app drive A→B
→ close app → code `pose_B`; Δ must match tape ±0.10 m incl. direction.
App B→A, code pose back within 0.10 m/5°. ×3 alternating. Any fail =
continuity fail.
☐ T5b app sole client: drive taped 2 m square to start mark/heading ×3
(CW/CCW/CW), code handoff between repeats (`pose_end_i` each time).
Speed ≤0.2 m/s = taped 1 m takes ≥5 s; slowest stick that moves; avoidance
ON (verify in app; unverifiable = `blocked`); spotter; clear lane.
☐ T5c drift = `pose_end_i − pose_start_i` **only if continuity passed**;
else log `moving_drift_status=blocked`, compute nothing.
☐ T5e optional, only if controller was in box: 1 tap-nudge, clear 1 m lane;
stream gap >500 ms / speed >~0.3 m/s / unclear stop → abort T5e only.
*Pass:* box range ±0.3 m; appearance p95 ≤1.0 s, clearing p95 ≤2 s, ghost
max ≤5 s (all ≥0.5 m; 0.25 m never-clearing is recorded, not a fail);
stationary drift <0.10 m/5°/600 s; moving drift measured ×3 or `blocked`.
Blocked drift passes T5 but blocks T11/autonomy claims.

**After T5: STOP.** File JSONL + tape/photo filenames. Send T0–T5 analysis
to Landon for review. **Do not start Card 2 (T6–T11)** — see its header.
Trees A–D (forced update / AES / WebRTC / root-required): runbook §Decision trees.

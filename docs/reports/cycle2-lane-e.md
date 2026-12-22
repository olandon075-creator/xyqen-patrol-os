# Deep Cycle 2 Lane E — ops/runbook mock walk + docs consistency

Scope honoured: read RUNBOOK/DECISIONS/CLAIMS/README/V0,
`tools/first_boot.py`, `systemd/`, `dashboard/`. Owned/edited only this
report, `test_cycle2_ops.py`, and small fixes in `README.md` +
`docs/RUNBOOK-FIRST-BOOT.md` (every edit listed §4). No code/CLAIMS/
DECISIONS edits, no commit, no network/spending. Mock/sim/static only —
nothing here is evidence about a real Air. Line numbers are post-edit for
README/runbook, current for other files. Concurrent lanes' uncommitted
files were present in `git status` and are not mine.

## 1. Mock walk (executed)

```
python3 tools/first_boot.py --list                     # T0-T11, exit 0
python3 tools/first_boot.py --mock --log /tmp/...jsonl # 12/12 PASS, exit 0,
                                                       # every record motion_sent=false
python3 tools/first_boot.py --mock --fail-at T5        # STOP 5/12, exit 1, T6+ not run
python3 tools/first_boot.py --live|--real|--motion    # REFUSED, exit 2 each
python3 tools/first_boot.py --mock --fail-at T99       # exit 2
printf pass/note/abort | python3 tools/first_boot.py --guided  # stops at abort, exit 1
python3 -m unittest discover -s tools -p 'test_*.py'   # 8 tests OK
python3 -m unittest test_cycle2_ops                    # 19 tests OK (4 expected failures, §3)
```

Programmatic cross-check: runbook T0–T11 sections each contain
Pass/Abort/Log/Failure, mode tags match `first_boot.STEPS`, and Log field
lists match `Step.log_fields` exactly, all 12 steps.

Per-step verdict = mock result / operational ambiguity (abort condition
present in every step, runbook + `abort_if`):

| Step | Mock | Ambiguous / weak as an operator procedure |
|---|---|---|
| T0 | pass | Log field `firmware` vs "record firmware+serial privately (not in JSONL)": guided `--firmware` writes it to JSONL. Serial correctly excluded; firmware rule contradicts itself. |
| T1 | pass | How credentials are entered for AES fetch without shell-history/log exposure is unspecified. Pass now also requires static lease/isolated SSID (§4). |
| T2 | pass | `connect_seconds` undefined: time-to-connect or 2 min hold duration? |
| T3 | pass | `first_boot.py` T3 text allows standing "via app/controller" while ground rule says app fully closed (one client). `state_hz` measurement method undefined. |
| T4 | pass | No minimum fps/resolution pass bar — only latency >1 s aborts; a 1 fps stream could "pass". Clap latency is subjective. |
| T5 | pass | **Was impossible as written**: drive-by-app while code streams voxels violates one-client rule. Now flagged BLOCKED until method decided/logged (§4). Pass is also near-tautological: pose within bounds **or** drift quantified; no minimum voxel rate. |
| T6 | pass | "Driver example **or governor**": governor/Real adapter is a refusing stub, driver example has no caps/dead-man. Which path is authoritative, and what enforces 0.2 m/s, is unstated. |
| T7 | pass | Dead-man device was unnamed (now must be named/logged before T7, §4). Speed verification and halt start-time definition (release vs last refresh) undefined. |
| T8 | pass | Kill method differs AP vs STA-L; whether controller link survives the kill is unstated — abort path may die with the link being killed. |
| T9 | pass (mock) / **fail as written today** | Dashboard e-stop is MOCK/sends-nothing (`dashboard/index.html:26`) and bodyd unit runs the sim (`systemd/patrol-bodyd.service:17`), so paths (b)/(c) cannot stop a real dog yet. Runbook now says record BLOCKED (§4). Ctrl+C/kill-bodyd also relies on unmeasured Move decay; "explicit re-arm" procedure undefined. |
| T10 | pass | Obstacle gate is not wired to any real adapter (stub), gate params are placeholders (D-004). Half-lane offset repeats have no stated pass criterion (only centred 3/3). |
| T11 | pass | Geofence/audit verification assume a real Patrol OS path that does not exist pre-adapter; "battery/temp sane" has no thresholds; drift pass = "logged" vs abort >1 m leaves 0.5–1 m grey zone vs T5. |

Chicken-and-egg (T6–T11 generally): these steps test governor/dead-man/
dashboard/obstacle-gate behaviour, but the Real adapter that would let
the governor drive is only implemented *after* T11. The runbook never
says which steps run on driver examples vs a reviewed pre-adapter
harness. Coordinator decision needed; not fixable by wording alone.

Guided-logger gaps (code, not edited): records only
step/result/note/source/motion_sent/firmware/ts — none of the per-step
`log_fields`, operator, or driver version the runbook requires (runbook
now says operator records them separately, §4). Secret scrub is partial:
`password: x` and 32+ hex are redacted, but `password x`, `--password x`,
`psk x`, and token-style assignments are not (probed directly). Encoded
as expected-failure in `test_cycle2_ops.py`.

## 2. Dashboard / systemd static checks

Pass: every tile MOCK-labelled (18 MOCK strings), header "UNTESTED ON
AIR", e-stop "MOCK — sends nothing" (`dashboard/index.html:26`), REAL
button disabled+locked with T0–T11 title (`:53`), caps 0.6/0.8 + 20 Hz
(`:32`), sole-egress wording (`:35`), dead-man releases on
pointerup/leave/cancel, blur, and tab-hide (`:90-94`), e-stop latch
persists + two-step reset (`:60-79`), no fetch/WebSocket in index.html
(only `sw.js` cache fetch), route save schema-validated and honestly
labelled "unchecked vs geofence" (`:101-104`). SW is network-first for
HTML, versioned cache (`dashboard/sw.js:4-14`).
Gaps: manifest `icons: []` (installability doubtful); SW precaches only
`manifest.json`, so offline fallback for index.html may have nothing
cached on first install; e-stop latch is per-browser localStorage (a
second browser/device shows unlatched); dead-man is pointer-only, no
keyboard path; `renderEstop` overwrites the status line, dropping the
battery/pose mock fields.

systemd pass: unprivileged `User=xyqen-patrol`, no `EnvironmentFile`
directive (comment explains 0600 bypass), `Type=simple` (no sd_notify
watchdog loop), restart limits, dashboard loopback-only bind.
Gaps: both units `WantedBy=multi-user.target` (boot starts sim +
dashboard — idle/mock, but "boot-to-idle" should be stated); uid unit
`After=patrol-bodyd` with no Wants/Requires; `ReadWritePaths=.../state`
and the `xyqen-patrol` user/`/opt/xyqen-patrol` install layout are
assumed, documented nowhere in README/runbook.

## 3. Cross-doc consistency (grep evidence)

Consistent: caps 0.6/0.8 in README:47, V0:33, RUNBOOK:25, DECISIONS:22,
CLAIMS:29, dashboard:32, `governor.py:14` — no doc states a higher cap
(the 3.0 m/s at CLAIMS:102 is the rejected ROS2 SDK, labelled reference
only). REAL-locked/refuses-motion agrees across DECISIONS:24,82-83,
V0:4, dashboard:53, runbook (post-fix). "Unattended" appears only
negated (V0:26, DECISIONS:56, CLAIMS:90, README:31 post-fix). Dead-man
present everywhere but defined four ways (legacy file/key README:47,
dashboard hold, governor heartbeat, runbook unnamed — mitigated §4).

Inconsistent / stale (not edited — outside Lane E ownership; first four
encoded as expected-failures in `test_cycle2_ops.py`):

1. **T-numbering swap persists in CLAIMS/V0** despite runbook-canonical
   note and CLAIMS:153 admitting it: voxel verify "T4" CLAIMS:64-65,80,
   camera verify "T5" CLAIMS:69,84, V0:18. Canonical is T4=camera,
   T5=LiDAR/pose. Also CLAIMS:180,187 voxel/fresh-empty at T4.
2. **V0 systemd/battery**: V0:23 "notify+watchdog" vs unit Type=simple;
   V0:25 battery tap allowed "without a rated buck converter + fuse" vs
   DECISIONS D-001.6 no tapping, no exceptions. V0:17 AP IP "confirmed"
   vs CLAIMS:68 claimed/log-actual.
3. **CLAIMS stale internals**: obstacle defaults 0.20/0.10/1.0 at
   CLAIMS:80 vs D-004 0.30/0.21/0.5 (DECISIONS:108-110); geofence
   "drift + 0.10 m" CLAIMS:36 vs D-004 body-extent+stopping-travel;
   sole-egress/token row CLAIMS:30 still present-tense though CLAIMS:10
   admits pre-Cycle-1 oversell. Test counts are layered history
   (29/81/101/187 at CLAIMS:7-8,25,141,158) — labelled, but a skimming
   reader will quote the wrong one; V0:53 "29 tests" is accurate only
   for the two named files, ambiguous as a suite count.
4. **Avoidance tension inside DECISIONS**: D-001.2 avoidance "stays ON"
   (DECISIONS:15-18, CLAIMS:85) vs D-004.5/CLAIMS:179 FreeAvoid gated
   OFF on Air, sport Move not avoidance-filtered, zero protection.
   Both can be policy ("never disable whatever exists" + "assume zero
   protection") but no doc says that sentence. Coordinator should.
5. **CLAIMS:39 "autonomous mode does not [stop on dashboard
   disconnect]"** sits awkwardly against the supervised→semi-autonomous
   ceiling (DECISIONS:56); the mode's existence in code needs its
   enable conditions stated wherever the row is quoted.

README was the worst offender pre-fix (title "AI Autonomous Patrol";
`patrol_air.py --live` first-test instruction contradicting D-003;
"dog stops ~1s" as proven; point-cloud decoding; stop+damp; password on
CLI + shell-env key; avoidance as API toggle; 29 tests as current) —
all fixed §4.

## 4. Every edit made (README.md + docs/RUNBOOK-FIRST-BOOT.md only)

README.md:
1. Title → "Go2 Air Patrol OS — prototype (supervised, mock only)".
2. Driver features: point-cloud → voxel-map (not raw cloud); avoidance
   API annotated not-patrol-protection; audio annotated Air has no
   voice/music, do not assume.
3. Halt "~1s proven" → claimed, unmeasured on Air, measure T7.
4. AES fetch: removed `--password '<...>'` CLI form; key only in
   `secret.env` 0600, never shell history/chat/logs/git/screenshots;
   stability marked claimed. Account-security bullet likewise (no shell
   env export; block dog internet, runbook T1).
5. Camera 1280×720 → 720p15 claimed, example-window caveat, measure T4.
6. Safety bullet: zero built-in avoidance protection assumed,
   ObstacleGate only layer/mock until T10, never disable safety,
   unattended not claimed.
7. Architecture sketch labelled legacy/superseded, nothing connected;
   stop+damp → graded stop; perception interrupt scoped mock/sim.
8. First-test sequence replaced wholesale with canonical runbook
   T0–T11 + mock/guided, legacy `--live` refuses (D-003), Real adapter
   locked until T0–T11 + Landon's recorded DECISIONS enable (D-001.4).
9. Files list updated (patrol_os/, dashboard/, systemd/, runbook,
   CLAIMS/DECISIONS, test globs; legacy `--live` refuses).
10. "29 tests pass" → historical at v0; current count in CLAIMS
    (187/187 at Deep Cycle 1 close).

docs/RUNBOOK-FIRST-BOOT.md:
1. Logging ground rule: guided script records only
   step/result/note/firmware/time; operator must record operator/driver
   version/log fields separately; attestation without fields ≠ pass.
2. Motion abort added: person/pet enters lane, battery ≤50%, dog/mount
   hot/wet/shifting.
3. Dead-man must be named/logged before T7; dashboard e-stop/dead-man
   currently MOCK, bodyd is sim — T9(b)/(c) record BLOCKED, not pass.
4. T1 pass adds static lease (isolated SSID if STA-L).
5. T5 client-ownership conflict flagged: resolve/log drive method
   before starting, else BLOCKED not passed blind.
6. After-T11: pass **plus Landon's recorded DECISIONS enable (D-001.4)**
   unlocks Real adapter; pass alone does not enable motion.

## 5. Tests added

`test_cycle2_ops.py` (19 tests, OK, 4 expected failures): governor caps
constant; 0.6/0.8 stated in every operator doc; no doc states a higher
cap; unattended only negated; README title/--live/stop+damp/avoidance/
halt wording; REAL locked + MOCK + no fetch/WebSocket; dead-man
blur/hide release; runbook Pass/Abort/Log/Failure per step; runbook↔
first_boot step/mode/log-field parity; sequential-fail/backpack/T8/
enable/lane-abort rules present; mock walk 12/12 no-motion, fail-at
stops, live flags refused; secret.env 0600 wording, no `--password`;
systemd unprivileged/loopback/no-EnvironmentFile/Type=simple.
Expected failures (fix flips them loudly): CLAIMS/V0 T4/T5 swap; V0
watchdog + battery-buck wording; CLAIMS old obstacle defaults; guided
logger log-field collection + token scrub.

## 6. Residual risks for coordinator

- T6–T11 harness chicken-and-egg (§1) is the top ops unknown; T9 cannot
  pass as written today.
- DECISIONS avoidance sentence (§3.4) and CLAIMS/V0 stale rows (§3.1-3)
  need owner-lane fixes; my expected-failures will flag them.
- Guided logger should collect log_fields/operator/driver and scrub
  token/password-space forms before any real first boot.
- No motion, avoidance-protection, or unattended claim survives in
  README/runbook/dashboard after §4; CLAIMS:39 autonomous-mode row is
  the remaining quotable overclaim risk.

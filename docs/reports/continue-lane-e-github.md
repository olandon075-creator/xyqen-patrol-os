# Lane E — GitHub staging refresh (Patrol OS)

Date: 2026-12-21. Staging only: repo creation is blocked (403, app lacks permission) and must be done manually by the operator; no create/push was attempted in this lane.

## Manifest

- Staged files: **185**
- Staged size: **3336910 bytes** (3258.7 KiB)
- Source: current project tree at the Day-One Readiness commit, including Day-One files (first-boot analyzer, T0-T5 / T6-T11 cards, decision packages, security review, synthetic fixtures) plus this report.
- Every staged file is strict UTF-8 text (verified by decode), so the set is pushable through a UTF-8-only API path.

Files by top-level directory:

- `(root)`: 47
- `dashboard`: 3
- `docs`: 90
- `hardware`: 16
- `patrol_os`: 11
- `systemd`: 2
- `tools`: 16

Files by extension: `.md` 89, `.py` 76, `.json` 6, `.html` 2, `.txt` 2, `.csv` 2, `.service` 2, `.jsonl` 2, `(none)` 1, `.js` 1, `.diff` 1, `.example` 1.

Largest staged files:

- `tools/fixtures/first_boot_synthetic_good.jsonl`: 567757 bytes
- `tools/fixtures/first_boot_synthetic_thin.jsonl`: 417854 bytes
- `patrol_os/governor.py`: 97163 bytes
- `patrol_os/nav2_bridge.py`: 63735 bytes
- `docs/reports/cycle3-stopsweep.json`: 58038 bytes

## Excluded from staging

- `claude-prompt-round2.md` — internal agent prompt containing a personal profile and the seller's name
- `claude-prompt-round3.md` — internal agent prompt containing a personal profile and the seller's name
- `claude-prompt.md` — internal agent prompt containing a personal profile and the seller's name
- `dashboard/shot-v1-desktop.png` — binary screenshot; excluded for the UTF-8 push limit
- `dashboard/shot-v1-mobile.png` — binary screenshot; excluded for the UTF-8 push limit
- `gemini-prompt-round2.md` — internal agent prompt containing a personal profile and the seller's name
- `hardware/shot-desktop.png` — binary screenshot; excluded for the UTF-8 push limit
- `hardware/shot-mobile.png` — binary screenshot; excluded for the UTF-8 push limit
- `__pycache__/` and `*.pyc` — build artifacts (also in `.gitignore`).
- `secret.env` — does not exist in the source tree; only the empty `secret.env.example` template is staged. No `*.pem`/`*.key`/`*.db` files exist in the source tree.

## Secret / personal-data scan (staged copy)

- seller name: 0 hit(s)
- owner first name: 0 hit(s)
- deployment city/state: 0 hit(s)
- local home/workspace path: 0 hit(s)
- email (non-example): 0 hit(s)
- US phone: 0 hit(s)
- AWS key: 0 hit(s)
- GitHub token: 0 hit(s)
- OpenAI-style key: 0 hit(s)
- private key block: 0 hit(s)
- Bearer credential: 0 hit(s)
- secret.env file present: 0 hit(s)
- binary/PNG/pyc present: 0 hit(s)
- secret-like assigned literal (non-test): 0 hit(s)
- Token-like literals that remain are short test fixtures (e.g. motion/ack tokens in unit tests, one fake secret in the security test that exists to prove log redaction). No real key, token, or credential was found in the source tree.
- IP addresses that remain are loopback / RFC1918 defaults (including the robot AP default) and one synthetic fixture set explicitly marked SYNTHETIC; no home-network address, serial, MAC, or SSID is present.

## Redactions applied to the staged copy only

The source tree is unchanged. In the staged copy, personal/local references were replaced generically:

- owner first name (and possessive) -> "the operator"
- deployment city/state -> "the deployment city/state" (climate/solar figures kept, place name removed)
- local workspace/home paths -> `.` (repo root) or `<local-path>`
- 235 replacements across 66 files.
- Staged `.gitignore` is the source `.gitignore` (secrets, certs, audit DBs, model weights, recordings, real first-boot logs) plus two lines ignoring the internal prompt files.

Note: because of these redactions the staged copy differs from the source tree in wording only; no code logic was changed. If the operator prefers publishing under their own name/city, re-stage without the redaction step before pushing.

## Next step (manual, operator)

1. Manually create the empty public repo `xyqen-patrol-os` (creation via the app returns 403).
2. Push the staged directory contents as the initial commit.
3. Optionally add the 4 excluded PNG screenshots in a follow-up commit via normal git (binary-safe), and decide on the name/city redaction above.

## Full staged file list

- `.gitignore` (771 bytes)
- `README.md` (11116 bytes)
- `V0.md` (4914 bytes)
- `dashboard/index.html` (10028 bytes)
- `dashboard/manifest.json` (154 bytes)
- `dashboard/sw.js` (2726 bytes)
- `docs/CARD-T0-T5.md` (5140 bytes)
- `docs/CARD-T6-T11-DO-NOT-START.md` (4632 bytes)
- `docs/CLAIMS.md` (35545 bytes)
- `docs/DECISIONS.md` (10514 bytes)
- `docs/FINAL-REPORT-8H.md` (10413 bytes)
- `docs/FIRST-BOOT-LOG-SCHEMA.md` (6956 bytes)
- `docs/INDEX.md` (4303 bytes)
- `docs/ROADMAP-8H.md` (8937 bytes)
- `docs/ROS2-INTEGRATION.md` (8976 bytes)
- `docs/RUNBOOK-FIRST-BOOT.md` (28175 bytes)
- `docs/SECURITY-REVIEW.md` (18415 bytes)
- `docs/STATUS.md` (2458 bytes)
- `docs/decisions/01-read-only-first-boot.md` (3369 bytes)
- `docs/decisions/02-money-lane.md` (3854 bytes)
- `docs/decisions/03-backpack-tier.md` (3562 bytes)
- `docs/decisions/04-bt2-06-charger.md` (3611 bytes)
- `docs/decisions/05-insurance-legal.md` (5224 bytes)
- `docs/decisions/06-solar-dock.md` (3739 bytes)
- `docs/decisions/README.md` (1372 bytes)
- `docs/reports/budget-ledger.md` (1975 bytes)
- `docs/reports/continue-lane-e-github.md` (12539 bytes)
- `docs/reports/cycle-1.md` (2421 bytes)
- `docs/reports/cycle-2.md` (2814 bytes)
- `docs/reports/cycle-3.md` (2583 bytes)
- `docs/reports/cycle-4.md` (2301 bytes)
- `docs/reports/cycle-5.md` (3108 bytes)
- `docs/reports/cycle1-closing.md` (6996 bytes)
- `docs/reports/cycle1-lane-a.md` (10058 bytes)
- `docs/reports/cycle1-lane-b.md` (18204 bytes)
- `docs/reports/cycle1-lane-c.md` (10874 bytes)
- `docs/reports/cycle1-montecarlo-after.json` (35690 bytes)
- `docs/reports/cycle1-montecarlo.json` (37859 bytes)
- `docs/reports/cycle1-reviewer.md` (19022 bytes)
- `docs/reports/cycle2-closing.md` (10160 bytes)
- `docs/reports/cycle2-lane-a.md` (9261 bytes)
- `docs/reports/cycle2-lane-b.md` (6811 bytes)
- `docs/reports/cycle2-lane-c.md` (5835 bytes)
- `docs/reports/cycle2-lane-d.md` (5437 bytes)
- `docs/reports/cycle2-lane-e.md` (12727 bytes)
- `docs/reports/cycle2-lane-f.md` (9778 bytes)
- `docs/reports/cycle2-reviewer.md` (11566 bytes)
- `docs/reports/cycle3-lane-a.md` (7843 bytes)
- `docs/reports/cycle3-lane-b.md` (7089 bytes)
- `docs/reports/cycle3-lane-c.md` (2654 bytes)
- `docs/reports/cycle3-lane-d.md` (8943 bytes)
- `docs/reports/cycle3-lane-e.md` (5455 bytes)
- `docs/reports/cycle3-lane-f.md` (7664 bytes)
- `docs/reports/cycle3-reviewer.md` (16314 bytes)
- `docs/reports/cycle3-stopsweep.json` (58038 bytes)
- `docs/reports/cycle4-closing.md` (7709 bytes)
- `docs/reports/cycle4-lane-a.md` (6160 bytes)
- `docs/reports/cycle4-lane-b.md` (5762 bytes)
- `docs/reports/cycle4-lane-c.md` (6453 bytes)
- `docs/reports/cycle4-lane-d.md` (9424 bytes)
- `docs/reports/cycle4-lane-e.md` (5613 bytes)
- `docs/reports/cycle4-lane-f.md` (3837 bytes)
- `docs/reports/cycle4-reviewer.md` (7592 bytes)
- `docs/reports/cycle5-closing.md` (4852 bytes)
- `docs/reports/cycle5-lane-a.md` (8190 bytes)
- `docs/reports/cycle5-lane-b.md` (9051 bytes)
- `docs/reports/cycle5-lane-c.md` (3049 bytes)
- `docs/reports/cycle5-lane-d.md` (13239 bytes)
- `docs/reports/cycle5-lane-e.md` (8468 bytes)
- `docs/reports/cycle5-lane-f.md` (6771 bytes)
- `docs/reports/cycle5-reviewer.md` (12053 bytes)
- `docs/reports/first-boot-analysis.md` (3709 bytes)
- `docs/reports/first-boot-claims-proposed.diff` (1203 bytes)
- `docs/reports/hourly-20261220-2043EST.md` (4930 bytes)
- `docs/reports/phase-0.md` (3600 bytes)
- `docs/reports/phase-1.md` (3570 bytes)
- `docs/reports/phase-2.md` (2865 bytes)
- `docs/reports/phase-3.md` (4734 bytes)
- `docs/reports/phase-4.md` (3608 bytes)
- `docs/reports/phase-5.md` (2573 bytes)
- `docs/reports/run-log.md` (671 bytes)
- `docs/reports/test-output-phase5.txt` (23558 bytes)
- `docs/research/cycle1-unknowns.md` (26595 bytes)
- `docs/research/cycle2-fmea.md` (8492 bytes)
- `docs/research/cycle2-perception-budgets.md` (7207 bytes)
- `docs/research/cycle3-range-obstacle.md` (20756 bytes)
- `docs/research/cycle4-business-legal.md` (30261 bytes)
- `docs/research/cycle5-firmware-aes.md` (16551 bytes)
- `docs/research/cycle5-thermal-fmea.md` (17385 bytes)
- `docs/research/firmware-landmines.md` (9097 bytes)
- `docs/research/gaps-phase5.md` (9354 bytes)
- `docs/research/ros2-sdk-audit.md` (20012 bytes)
- `docs/research/solar-dock.md` (4769 bytes)
- `docs/research/t0-t5-measurement-protocol.md` (11632 bytes)
- `docs/research/webrtc-audit.md` (52351 bytes)
- `docs/sbom.cdx.json` (3645 bytes)
- `hardware/HARDWARE-SPEC.md` (5460 bytes)
- `hardware/MOUNT-WIRING-NOTES.md` (4223 bytes)
- `hardware/bench/README.md` (1359 bytes)
- `hardware/bench/bank_runtime.py` (20162 bytes)
- `hardware/bench/brownout.py` (2367 bytes)
- `hardware/bench/perception_pipeline.py` (26391 bytes)
- `hardware/bench/soak.py` (1963 bytes)
- `hardware/bench/test_bank_runtime.py` (9432 bytes)
- `hardware/bench/test_bench.py` (1440 bytes)
- `hardware/bench/thermal.py` (2500 bytes)
- `hardware/bench/yolo_bench.py` (2151 bytes)
- `hardware/bom-final.csv` (6567 bytes)
- `hardware/bom.csv` (1882 bytes)
- `hardware/index.html` (3775 bytes)
- `hardware/sensitivity.py` (19612 bytes)
- `hardware/test_sensitivity.py` (9813 bytes)
- `patrol_air.py` (17445 bytes)
- `patrol_os/__init__.py` (844 bytes)
- `patrol_os/audit_checkpoint.py` (26698 bytes)
- `patrol_os/behaviors.py` (17208 bytes)
- `patrol_os/bodyd.py` (28510 bytes)
- `patrol_os/follower.py` (5829 bytes)
- `patrol_os/governor.py` (97163 bytes)
- `patrol_os/nav2_bridge.py` (63735 bytes)
- `patrol_os/obstacle.py` (56356 bytes)
- `patrol_os/perception.py` (38226 bytes)
- `patrol_os/port.py` (6063 bytes)
- `patrol_os/sim.py` (2473 bytes)
- `perception.py` (6860 bytes)
- `requirements.txt` (977 bytes)
- `route.example.json` (1003 bytes)
- `secret.env.example` (237 bytes)
- `systemd/patrol-bodyd.service` (1900 bytes)
- `systemd/patrol-uid.service` (1311 bytes)
- `test_adversarial_governor.py` (29857 bytes)
- `test_cycle1_closing.py` (8053 bytes)
- `test_cycle2_audit.py` (6801 bytes)
- `test_cycle2_nav2.py` (24223 bytes)
- `test_cycle2_ops.py` (8797 bytes)
- `test_cycle2_perception.py` (11512 bytes)
- `test_cycle2_voxel.py` (14249 bytes)
- `test_cycle3_audit_wiring.py` (14323 bytes)
- `test_cycle3_closing.py` (7091 bytes)
- `test_cycle3_dashboard.py` (11969 bytes)
- `test_cycle3_ops.py` (3721 bytes)
- `test_cycle3_soak.py` (33286 bytes)
- `test_cycle4_ack.py` (11394 bytes)
- `test_cycle4_gate.py` (12699 bytes)
- `test_cycle4_nav2.py` (18572 bytes)
- `test_cycle4_perception.py` (11230 bytes)
- `test_cycle5_governor.py` (42342 bytes)
- `test_cycle5_mc.py` (7673 bytes)
- `test_cycle5_nav2.py` (30819 bytes)
- `test_cycle5_ops.py` (10853 bytes)
- `test_cycle5_perception.py` (17105 bytes)
- `test_faults_v1.py` (12996 bytes)
- `test_legacy_hardening.py` (9062 bytes)
- `test_monte_carlo.py` (6413 bytes)
- `test_nav2_bridge.py` (7156 bytes)
- `test_patrol_air.py` (2854 bytes)
- `test_patrol_os_v0.py` (9785 bytes)
- `test_perception_behaviors.py` (9748 bytes)
- `test_reviewer_cycle1.py` (4558 bytes)
- `test_reviewer_cycle2.py` (15087 bytes)
- `test_reviewer_cycle3.py` (28471 bytes)
- `test_reviewer_cycle4.py` (27405 bytes)
- `test_reviewer_cycle5.py` (23646 bytes)
- `test_reviewer_cycle5b.py` (17124 bytes)
- `test_reviewer_cycle5c.py` (18350 bytes)
- `test_reviewer_cycle5d.py` (16449 bytes)
- `test_state_machine_exhaustive.py` (29522 bytes)
- `test_ws2_mutation.py` (14362 bytes)
- `test_ws6_security.py` (17616 bytes)
- `tools/analyze_first_boot.py` (40723 bytes)
- `tools/count_tests.py` (5805 bytes)
- `tools/cycle5_route_gate_mc.py` (33361 bytes)
- `tools/first_boot.py` (29817 bytes)
- `tools/first_boot_schema.py` (31383 bytes)
- `tools/fixtures/first_boot_synthetic_good.jsonl` (567757 bytes)
- `tools/fixtures/first_boot_synthetic_thin.jsonl` (417854 bytes)
- `tools/make_synthetic_fixtures.py` (6862 bytes)
- `tools/monte_carlo.py` (55955 bytes)
- `tools/mutate.py` (10821 bytes)
- `tools/route_envelope.py` (12941 bytes)
- `tools/stop_distance_sweep.py` (28053 bytes)
- `tools/test_analyze_first_boot.py` (17676 bytes)
- `tools/test_first_boot.py` (7246 bytes)
- `tools/test_route_envelope.py` (3348 bytes)
- `tools/test_stop_distance_sweep.py` (5926 bytes)

## Refresh at continue integration (2026-12-21)

Staging refreshed from the integrated tree (lanes A–F +
reviewer + CLAIMS 969 update) into
`~/workspace/github-staging/xyqen-patrol-os/`:
**197 files, ~3.54 MB** (was 185 / 3,336,910 at lane E;
+12 continue-lane files). Same exclusions (internal prompts,
PNG screenshots, `__pycache__`/pyc, secrets — none present)
and same staged-copy-only redactions (owner name → "the
operator", deployment city/state genericised, local paths →
`.`/`<local-path>`); source tree unchanged by staging.
Every staged file strict UTF-8.

Secret/personal-data scan of staged copy: seller name 0,
owner first name 0, deployment city 0, local paths 0,
non-example email 0, US phone 0, AWS/GitHub/OpenAI keys 0,
Bearer credential 0, binary/PNG/pyc 0, `secret.env` absent.
Private-key-block pattern: 2 hits, both fake test canaries
(`MIIsecret`, `canarybody`) proving redaction — no real key.
Token-like literals remain short test fixtures only.

No create/push attempted: repo creation still 403/manual.
Operator: manually create empty public `xyqen-patrol-os`,
push staged contents, optionally add PNGs via normal git.

## Refresh at feature-lane integration (2026-12-21)

Staging refreshed from the integrated tree (feature lanes A–D +
reviewer + D-007 + 1095 count) into
`~/workspace/github-staging/xyqen-patrol-os/`:
**221 files, ~3.80 MB** (was 197 / ~3.54 MB at continue
integration; +24 feature-lane files incl. Android text sources).
Same exclusions (internal prompts, PNG screenshots/icons,
`__pycache__`/pyc, secrets — none present) plus Android signing
material/build/toolchain symlinks/APK; same staged-copy-only
redactions (owner name → "the operator", deployment city/state
genericised, local paths → `.`/`<local-path>`); source tree
unchanged by staging. Every staged file strict UTF-8.

Secret/personal-data scan of staged copy: seller name 0,
owner first name 0, deployment city 0, local paths 0,
non-example email 0, US phone 0, AWS/GitHub/OpenAI keys 0,
Bearer token 0, binary/PNG/pyc/keystore/APK 0, `secret.env`
absent. Private-key-block pattern: 2 hits, both fake test
canaries proving redaction — no real key. Token-like literals
remain short test fixtures only.

No create/push attempted: repo creation still 403/manual.
Operator: manually create empty public `xyqen-patrol-os`,
push staged contents, optionally add PNGs via normal git.

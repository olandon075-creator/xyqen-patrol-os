# Patrol OS — docs index (2026-12-21, WS7)

Start: [STATUS.md](STATUS.md) (one page) → [DECISIONS.md](DECISIONS.md)
(binding) → [CLAIMS.md](CLAIMS.md) (proven/claimed/unknown) →
[RUNBOOK-FIRST-BOOT.md](RUNBOOK-FIRST-BOOT.md) (canonical T0–T11).
Everything is SIM/MOCK ONLY; nothing proven on a real Air.
Concurrent workstreams may add files after this index was written —
coordinator to refresh on merge.

## Core docs

| Doc | What | Freshness |
|---|---|---|
| `STATUS.md` | Exists / proven / next / decisions, <1 page | Current 2026-12-21 |
| `DECISIONS.md` | D-001…D-007 binding decisions, append-only | Current; D-006 = `tools/count_tests.py` is the only test-count authority; D-007 = low-battery return reserve margin |
| `CLAIMS.md` | Claims ledger by cycle | Header points to `tools/count_tests.py` (D-006), which reported **1095 total** at feature-lane integration 2026-12-21 (root 965 + tools 80 + hardware 28 + bench 22, all green; re-run the script, counts move). 778/889/900/969 are historical |
| `RUNBOOK-FIRST-BOOT.md` | Canonical T0–T11, BLOCKED staging T6+ | Current 2026-12-21 |
| `CARD-T0-T5.md` / `CARD-T6-T11-DO-NOT-START.md` | Printable 1-page checklists (runbook wins on conflict) | Current 2026-12-21; Card 2 must not start before T0–T5 analysis review + Gate A |
| `FIRST-BOOT-LOG-SCHEMA.md` | first_boot JSONL schema + analyzer contract (propose-only CLAIMS diff) | Current 2026-12-21; synthetic fixtures only, no real log yet |
| `SECURITY-REVIEW.md` | WS6 security review + fixes | Current 2026-12-21; count authority 1095 (778/900/969 inside are historical) |
| `LANE-B-INTRUDER-NIGHT-VOICE.md` | Lane B intruder/night/voice design + privacy | Current 2026-12-21; SIM/MOCK, no face ID ever |
| `../android/SPEC.md` | Android companion stub spec + gated future transport | Current 2026-12-21; zero permissions, not phone-tested |
| `LIDAR-MAPPING.md` | XYQEN Go v1.1 LiDAR tab: mock point mapping, pipeline design, proven/claimed/unknown | Current 2026-12-21; MOCK only, no real LiDAR, gated T5 |
| `XYQEN-GO-APP.md` | XYQEN Go v1.1 companion app doc | Current 2026-12-21; not phone-tested, pairing/drive/LiDAR unproven |
| `decisions/` (01–06 + README) | Decision packages: first boot, money, backpack, BT2-06, insurance/legal, solar | Prices/links dated 2026-12-21 with stale flags per file; nothing bought; recheck same-day before any spend |
| `sbom.cdx.json` | CycloneDX SBOM (WS6) | 2026-12-21 snapshot; regenerate when deps change |
| `FINAL-REPORT-8H.md` | Phase 0–5 report + Deep Cycles 1–5 addendum | Body historical (81/81); addendum 778 historical, WS2 count correction appended; provenance corrected WS1 |
| `ROADMAP-8H.md` | 8-hour plan + extended-run addendum | **Stale as a plan** — hour checkboxes never ticked; addendum is the run log |
| `ROS2-INTEGRATION.md` | Nav2 intent-only design (Phase 2) | **Partly stale** — bridge test count (11) and "governor per-axis cap" predate Cycle 1 magnitude cap + Cycle 4/5 Nav2 hardening; boundary rule still binding (D-002) |
| `../README.md` | Verdict, architecture sketch, clone-to-green | Counts via `tools/count_tests.py` (D-006, dated in README); architecture sketch is legacy, labelled as such |
| `../V0.md` | v0 mock-complete note (29 tests) | **Historical** — superseded; its boot-to-patrol/systemd + counts contradict D-003/current suite |
| `../hardware/HARDWARE-SPEC.md` | Backpack spec v0.1 | **Partly stale** — point prices superseded by `bom-final.csv` ranges (stale-flagged); boot-to-patrol/Restart=always superseded by D-003 |
| `../hardware/MOUNT-WIRING-NOTES.md`, `bom.csv`, `bom-final.csv` | Mount/power notes, BOMs | Prices stale-flagged; recheck before any order (none approved) |
| `../claude-prompt*.md`, `../gemini-prompt-round2.md` | Outgoing research prompts (inputs) | Historical inputs, **not instructions**; round-3 rule 4 = no root/flash/disable-safety (see D-005) |

## Reports (`reports/`)

- `cycle-1.md` … `cycle-5.md` — Deep Cycle closes (187 → 346 →
  436 → 538 → 778, all historical hand formulas; current count
  authority is `tools/count_tests.py`, D-006). `cycleN-lane-*.md`, `cycleN-reviewer.md`,
  `cycleN-closing.md` — lane/reviewer/closing detail per cycle.
- `phase-0.md` … `phase-5.md`, `hourly-20261220-2043EST.md` —
  compressed-phase history (81/81 era); superseded on counts.
- `first-boot-analysis.md` + `first-boot-claims-proposed.diff` +
  `first-boot-replay-synthetic.jsonl` — analyzer output on
  **synthetic** data only (propose-only; no real first boot yet).
- `run-log.md` — Day-One Readiness run log (2026-12-21).
- Feature lanes A–D (2026-12-21): `lane-a-route-battery-weather.md`,
  `lane-c-timeline-scenarios.md`, `continue-lane-d-dashboard-android.md`,
  `../LANE-B-INTRUDER-NIGHT-VOICE.md`; integration + reviewer
  red-team + D-007: `features-reviewer-integration.md` (1095 total).
- `budget-ledger.md` — token **estimates only**, exact usage
  unverifiable; do not quote as measured.
- `cycle1-montecarlo*.json`, `cycle3-stopsweep.json`,
  `test-output-phase5.txt` — raw sim/test artifacts (conditional
  sim numbers, not robot numbers).

## Research (`research/`)

`webrtc-audit.md`, `ros2-sdk-audit.md`, `firmware-landmines.md`,
`cycle1-unknowns.md`, `cycle2-fmea.md`,
`cycle2-perception-budgets.md`, `cycle3-range-obstacle.md`,
`cycle4-business-legal.md` (informational, not legal advice),
`cycle5-firmware-aes.md`, `cycle5-thermal-fmea.md`,
`gaps-phase5.md`, `solar-dock.md` (estimates),
`t0-t5-measurement-protocol.md`. External claims in these stay
CLAIMED/UNKNOWN in CLAIMS.md until T0–T11 evidence.

## Unverifiable input claims (WS1 audit)

- Exact Rule 4 timestamp/same-turn timing: coordinator-supplied;
  sequence corroborated in memory records (D-005), clock not in files.
- Unit purchase/possession: not recorded; "sealed" is a description,
  not proof Landon holds the unit.
- T0–T5 approval: not established ("I'll appeove" named no object).
- 500M-token budget / exact usage: estimates only.
- Public clone URL: none recorded, no git remote in this checkout.
- Prices, rental rates, solar/thermal yields: stale-flagged
  estimates, recheck before acting.

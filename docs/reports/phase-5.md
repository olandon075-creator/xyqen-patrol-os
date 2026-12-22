# Phase 5 report — research gaps + final synthesis

Date: 2026-12-20 (EST). Scope: write missing phase-1/phase-4 reports
from existing deliverables, quick research gaps (20-min cap),
consolidate CLAIMS.md, run full test suite, write final report.
No code changed, nothing spent, no hardware touched.

## Built / written

- `docs/reports/phase-1.md` — from `docs/research/webrtc-audit.md`,
  `ros2-sdk-audit.md`, `firmware-landmines.md`.
- `docs/reports/phase-4.md` — from `hardware/HARDWARE-SPEC.md`,
  `bom-final.csv`, `MOUNT-WIRING-NOTES.md`, `hardware/bench/`,
  `docs/RUNBOOK-FIRST-BOOT.md`, `tools/first_boot.py`,
  `docs/research/solar-dock.md`.
- `docs/research/gaps-phase5.md` — cited, CLAIMED/UNKNOWN-labelled:
  heat/rain/IP (no IP rating; manual forbids wet/rain/gravel,
  5–35 °C; Columbia July avg high 92.7 °F collides with ceiling),
  foot-pad wear (consumable, lifespan UNKNOWN), battery cycles/
  fast-charge (cycle life unpublished = UNKNOWN; charge window
  0–50 °C claimed), SC liability (informational, not legal advice;
  § 47-3-110 is real dogs; ambient audio = § 17-30-30 one-party
  consent risk — no ambient recording by default), rental/event
  ($325–395/h operator-included claimed in Miami/Bay Area) vs patrol
  (weak earner, weather/runtime limits).
- `docs/CLAIMS.md` — consolidated: header + Phase 1/4/5 PROVEN
  (source/mock), CLAIMED, UNKNOWN additions.
- `docs/FINAL-REPORT-8H.md` — final synthesis.
- `docs/reports/test-output-phase5.txt` — raw full-suite output.

## Tests (full suite, captured)

```bash
cd ~/workspace/go2-air-patrol
python3 -m unittest discover -p 'test_*.py' -v            # Ran 68, OK
python3 -m unittest discover -s tools -p 'test_*.py' -v   # Ran 8, OK
python3 -m unittest discover -s hardware/bench -p 'test_*.py' -v  # Ran 5, OK
```

**81/81 passed, 0 failures.** Sim still completes (483 ticks,
final drift 0.008 m, sim numbers). `first_boot.py --mock` 12/12,
`motion_sent=False`. All four bench scripts mock-green.

## Safety verification (Phase 5 close)

- Governor caps unchanged: `MAX_SPEED, MAX_TURN = 0.6, 0.8`,
  `MOVE_HZ = 20.0` (`patrol_os/governor.py:14-15`).
- `RealWebRTCAdapter` refuses all 7 motion calls (stand_up,
  balance_stand, move, stop_move, stand_down, damp, trick) —
  re-verified by direct call; each raises `NotImplementedError`.
- No root/flash/jailbreak, no safety/avoidance disabling, no
  spending, no battery tapping anywhere in this phase.

## Not proven

Everything robot-facing. See FINAL-REPORT-8H.md PROVEN/CLAIMED/
UNKNOWN and ranked Landon decisions.

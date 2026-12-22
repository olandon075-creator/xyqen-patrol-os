# 1 — Read-only first boot (T0–T5)

**Date:** 2026-12-21 · **Cost:** $0 · **Spend/accounts:** none new
(bind uses Landon's own Unitree account)

## Recommendation
**Approve T0–T5 only, with Landon present.** That is: unbox/inventory,
charge per manual, bind in the official app, record firmware/serial
privately, decline updates + auto-update off, fetch AES key if
fw ≥1.1.15 into `secret.env` 0600, block dog MAC from WAN, then
code-as-sole-client read-only state/camera/LiDAR-voxel/pose measurement
(T2–T5). **No code motion.** The only motion is supervised app driving
at ≤0.2 m/s in T0/T5b (spotter, clear lane, avoidance on) — say that
plainly; "read-only" describes the code, not the whole session.
T6+ stays BLOCKED: the governor/adapter gate is circular until a
recorded Gate A/B decision exists (`docs/RUNBOOK-FIRST-BOOT.md`).

## Why / cost / risk
- Every other decision (backpack, BT2-06, money, solar) is priced on
  claimed specs. T0–T5 is the only step that turns firmware, camera
  fps/latency, voxel rate/ghosting, and pose drift from CLAIMED to
  measured — for $0. Sim tests prove nothing about this unit
  (`tools/count_tests.py` (D-006 authority) reported **900 total** on 2026-12-21 (root 797 + tools 53 + hardware 28 + bench 22; re-run the script, counts move)).
- #1 risk is shipped firmware. Fresh check 2026-12-21: the community
  driver lists Go2 1.0.19–1.1.14 on a static key and **1.1.15+ needing
  a per-device AES-128 key** fetched with the owner's account; app and
  code cannot hold the dog at once. Sources:
  https://pypi.org/project/unitree_webrtc_connect/ and
  https://github.com/legion1581/unitree_webrtc_connect (crawled
  ~18–21 days before 2026-12-21 — driver facts, not Unitree-official;
  treat as claimed until T1/T2 on this unit).
- Risks that remain: a forced update with no decline path, bind/account
  mismatch, cloud holding a copy of the AES key, app-drive incident in
  T5b, and discovering WebRTC needs something D-001 forbids
  (root/flash/avoidance-off) — in which case the real-adapter path
  stops, no workaround.
- Note: Landon's earlier "I'll appeove" did not name its object, so
  this is **not** treated as already approved.

## What would change this
- Seller/Unitree says the unit must update to bind, or bind fails →
  stop, resolve with seller before any code connects.
- T2–T5 fail (no stream, latency >1 s, voxel/pose verdict bad) →
  Patrol OS downgrades (e.g. LiDAR-only or no autonomy); backpack and
  BT2-06 recommendations get re-cut before any spend.
- Landon wants motion sooner → that is a separate Gate A decision in
  `docs/DECISIONS.md`, not a silent extension of this approval.

## Exact next action
Landon says, in so many words: **"Approved: T0–T5 read-only first boot,
no code motion, no spending, I'm present."** Then, same session:
clear flat lane + spotter + tape marks + cardboard box ready, router
admin access for WAN block, battery >50% before every step (abort
at ≤50%), and run
`python3 tools/first_boot.py --guided --serial-prompt --log first-boot-$(date +%Y%m%d).jsonl` (serial prompted with no echo; only its hash is logged, and a single serial hash is required for CLAIMS eligibility)
following `docs/RUNBOOK-FIRST-BOOT.md` step by step. A fail stops the
checklist; log verbatim errors, secrets scrubbed.

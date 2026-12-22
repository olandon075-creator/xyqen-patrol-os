# Deep Cycle 5 Lane C — firmware/AES/WebRTC trust: report

Date: 2026-12-21. Owned files only:
`docs/research/cycle5-firmware-aes.md` (full findings) + this report.
No code edits, no commit, no spend, no logins, no binaries.

## What was attacked

Highest-risk UNKNOWN/CLAIMED rows: ≥1.1.15 AES retrieval path,
first-bind forced update, single-client limits, sport 1008 vs
avoidance 1003, voxel rate. Web research was available and used;
every claim in the research doc carries PROVEN(source)/CLAIMED/
UNKNOWN + source + date + firmware scope.

## Headline findings

1. **AES retrieval needs app bind + bound account; not root.**
   Key generated during BLE binding, reaches owner account via
   cloud (78 Research Lab, independent of legion), fetched via
   `device/bind/list` with bound-account login. Trust implication:
   Unitree cloud holds a copy of the LAN-control credential —
   fetch once by Landon, 0600, then internet-block the dog.
   Key rotation/revocation on rebind/leak: UNKNOWN, assume none.
2. **"Forced update" is unproven.** Sources show update-first push
   + possible app restriction on old fw (MYBOTSHOP manual,
   ROBOLERO 2026-11-27); nobody states non-skippability, version
   visibility ordering, or an auto-update toggle. All UNKNOWN,
   T1 settlers specified.
3. **Single-client stands**, now with independent corroboration
   (go2_ros2_sdk "close the app first"), but older tfoldi docs
   claim token-based multi-client on legacy signaling — conflict
   flagged, do not design around it; a successful second session
   at T2 would be a safety finding.
4. **1008 vs 1003 distinction holds at API level** in newer
   sources (Cyberwave routes via avoidance "instead of" Sport;
   topic-scoped ID collision 1003=StopMove/Move confirmed).
   "Sport Move unfiltered" remains inference — no A/B wall test
   found anywhere. Keep assuming zero avoidance protection on
   sport path until T9/T10.
5. **Voxel rate still UNKNOWN.** Counted-family claimed span
   ~5–7 Hz (dinno ~5, old ~7; DeepWiki ~10 derivative, not
   counted — corrected Cycle 5 closing), zero methodology; 2 Hz
   figures are ROS republish timers, not wire rate. Do not
   tighten latency placeholders.

## Source-family discipline

legion1581 = PyPI + wiki.robolegion + robolegion SDK + DeepWiki =
**one** family. go2_ros2_sdk/Cyberwave corroborate the handshake
requirement but delegate key fetch to legion's CLI, so retrieval
path corroboration rests on legion source + 78RL key-origin
account. Zhengtao/DeepWiki/reporank treated as derivative, not
counted. G1 UniBLEed cloud-key precedent noted as G1-scoped only.

## For coordinator

Ledger corrections proposed in research doc §7 (AES source upgrade,
forced-update softening, single-client conflict flag, voxel span,
avoidance inference status). T0–T5 settlers per claim in §6.
Nothing found invalidates the plan or requires messaging Landon;
the one operational sharpening is fetch-and-archive the AES key
early at T1 before internet lockdown, by Landon himself.

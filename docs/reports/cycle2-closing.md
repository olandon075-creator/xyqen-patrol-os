# Deep Cycle 2 — CLOSING lane report (reviewer breaks R1–R13)

All 21 reviewer tests pass **without editing
`test_reviewer_cycle2.py`** (was 5 pass / 15 FAIL / 1 ERROR, 7.7 s;
now 21/21 in 0.26 s). Caps 0.6/0.8 unchanged, governor remains sole
egress, `RealWebRTCAdapter` still refuses, fail-closed throughout,
no network/spending, **not committed**. Sim/mock only; no motion
claim.

## Test counts (all green, run this lane)

| Suite | Command | Result |
|---|---|---|
| Reviewer | `python3 -m unittest test_reviewer_cycle2` | **21/21 OK** |
| Root | `python3 -m unittest discover -s . -p 'test_*.py'` | **298 OK** (277 prior + 21 reviewer) |
| Tools | `python3 -m unittest discover -s tools -p 'test_first_boot.py'` | **8/8 OK** |
| Route envelope | `python3 tools/test_route_envelope.py` (direct; pytest-style) | **7/7 OK** |
| Hardware | `cd hardware && python3 -m unittest test_sensitivity` | **28/28 OK** |
| Bench | `cd hardware/bench && python3 -m unittest test_bench` | **5/5 OK** |

## Per-R fixes

### R1 — Ack/restart gate-reset re-armed full speed (HIGH)
`Governor.acknowledge()` / `on_restart()` no longer call
`gate.reset()`. New `ObstacleGate.operator_ack()` preserves
baseline, occupancy memory, collapse state/streak (only the
clear-confirmation streak restarts). `reset()` remains
explicit-inspection-only, documented as never called by ack.
Recovery after ack requires coherent-density frames through
clear-confirmation (verified: ack + 3 coherent far frames =
slow, slow, clear; ack + collapsed-empty = no Move).
`Governor.update_voxels(None)` now passes None/non-iterable/str/
dict through as a malformed frame instead of converting to `[]`
with a fresh timestamp; boot None frames emit no Move (gate stops
through the malformed hold stage, see R9).

### R2 — Coherent partial dropout cleared in one frame (HIGH)
Remembered-near + current nearest absent **or** far beyond the
slow zone now always goes through clear-confirmation
(`clear_confirm_frames` coherent frames, creep/stop meanwhile),
regardless of density coherence. Same for a >0.5 m one-frame
nearest jump inside the slow zone. Degraded frames hold memory
with no confirmation progress. One-frame recession and coherent
partial dropout are indistinguishable; both must repeat.
**Pinned-test changes (expectation was the bug):**
`test_cycle2_voxel.test_coherent_recession_clears_immediately`
renamed/rewritten to `..._needs_confirmation`, and the same
one-frame-clear assertion in `test_patrol_os_v0` — both pinned
exactly the same-count near→far one-frame clear R2 proved unsafe.
No other existing tests edited.

### R3 — Nav2 replay-after-zero (HIGH)
Watermark advances on every validated nonzero stamp **seen**,
before blocked/rate drops, so a rate-dropped move redelivered
after a zero cancel is replay-rejected. Unstamped/invalid-stamp
zero poisons the watermark to host `now` (fail-closed cost: a
sender clock behind host waits until its stamps pass `now`).
Zero bypass scope corrected in docstring and code: bypasses
replay/rate/blocked/require-stamp only; clock-back, frame,
covariance, ignored-axes, non-finite and stale-stamp zeros reject
with a graded stop (dog still stops; the "stopping is never
filtered" overclaim is gone). Stale-zero pinned semantics kept.

### R4 — Perception invalid flood read as clear (MEDIUM-HIGH)
`YoloHarness.detect` overflow is counted on **total examined**
(valid + invalid + forbidden), bounded at 302 raw items. Overflow
increments `dropped_overflow` and pads the batch with
`OVERFLOW_LABEL` ("overflow") sentinels to 301 so
`PerceptionPolicy.decide` stops on its count cap — an invalid or
forbidden flood can no longer return `[]` = clear. Non-iterable
backend return and mid-iteration backend failure raise the
documented `RuntimeError`, never raw `TypeError`. Minor: any
person frame (even far/alert) and any stale/None/flood/
non-monotonic frame reset the clear-hold streak, so
empty→far-person→empty and empty→stale→empty no longer clear.

### R5 — Voxel flood CPU (MEDIUM)
`MAX_VOXEL_POINTS = 20000` (ESTIMATE, tune at T5; real
points/frame UNKNOWN — a legitimate denser map creeps, never
clears). `_valid_points` examines at most cap+1 raw points;
overflow ingests as collapsed. Governor `update_voxels` copies at
most cap+1 points (extra point lets the gate see overflow).
Same-object re-evaluations reuse the parsed frame + corridor
nearest via a cache keyed by object identity + frame sequence +
length (intervening frame invalidates), so 20 Hz ticks don't
re-scan. Reviewer flood test now runs in milliseconds.

### R6 — Audit HMAC / symlink / malformed (MEDIUM)
`verify_segment(entries, manifest, key=None,
expected_prev_head=None, expected_start_count=None)` and
`verify_against_checkpoint(..., expected_prev_checkpoint=None)`:
an HMAC-bearing manifest/checkpoint verified without the key is
**rejected**, not ignored; with the key, forged count/head fails
HMAC. Continuity parameters check `prev_head`/`start_count`/
`prev_checkpoint` when the verifier knows them. Rollback
qualifier documented in the module docstring: entries+checkpoint
rolled back together to an earlier valid pair is undetectable
without an external monotonic anchor — "detects rollback" means
against the latest checkpoint presented. `write_checkpoint` uses
an unpredictable tmp name, `O_CREAT|O_EXCL|O_NOFOLLOW`, `fchmod`
0600, full-write loop, tmp cleanup on error; pre-planted
`{path}.tmp{pid}` symlink and loose-perms tmp are both inert.
Malformed entries/manifests/checkpoints (missing `hash`, bool
`count`, non-dict, non-sequence) return `(False, reason)`, never
raise. `head_at` is malformed-safe and takes `prev_head`.

### R7 — AuditGrowthGuard CPU / detail / drain (MEDIUM)
Critical and non-critical entries in separate deques: eviction is
O(1) `popleft` (oldest non-critical first, then oldest critical;
`entries` property merges by sequence for readers). Detail/kind
truncated on ingest (detail ≤ min(4096, max(256, max_bytes))
chars, marked `...[truncated N chars]`); a 100 KB detail is no
longer retained verbatim and `should_rotate()` still fires.
`drain()` resets entries, bytes, `coalesced`/`dropped` counters
**and** the coalesce table. Spam table eviction is O(1)
oldest-first. Garbage appends (None/object/NaN) still never raise.

### R8 — Nav2 huge-int crash + covariance flood (MEDIUM)
Bounded `_is_num` (int magnitude ≤ 1e15) in nav2_bridge, governor
and obstacle: `Twist(10**400, …)` rejects with a stop instead of
`OverflowError` escaping `on_cmd_vel`. Header `sec` bounded.
Covariance length checked **before** conversion in both
`Twist.from_dict` and `_covariance_error` (sized: O(1) `len`;
unsized: capped at 37 items).

### R9 — None-frame deadlock-forever (LOW)
Malformed frames have no identity to dedupe: each
`evaluate(None)` counts as a delivered malformed frame, so
collapse streak advances and bounded decay steps down
stop → creep → collapse-capped slow (150 None frames no longer
stop; never clear). Malformed stops through the hold stage even
with no memory, so boot None cannot creep. Real same-object
frames still dedupe (decay budget not burned by 20 Hz ticks).

### R10 — first_boot scrub leaks (LOW)
Scrub now covers `api_key=`/`secret_key`/`access_key`/
`private_key`/`credential:`/`pwd=`/`password`/`token`/`secret`/
`psk`/`aes key`/`auth`/`session`/`cookie` in `=`/`:`/space and
quoted forms, `Authorization: Bearer/Basic …`, bare `Bearer …`,
and URL userinfo passwords, plus the existing 32+ hex rule.
Over-redaction of notes is accepted; normal log text survives.

### R11 — Config footguns (LOW)
Gate: `creep_scale ≤ 0.5`, `collapse_speed_cap_mps ≤ 0.3`
(half-cap ceilings; defaults 0.1/0.15) — `creep_scale=1.0` and
`collapse_speed_cap_mps=10` now raise `ValueError`. Nav2:
`allowed_frames="base_link"` (str) raises instead of becoming a
character set; empty/non-string frames raise; `require_stamp`
must be bool. Governor: `supervised`/`require_voxel` must be
bool (`require_voxel=0` no longer silently disables the gate).

### R12 — Sensitivity soft spots (informational)
`_triple(None)`/non-iterable/str raises `ValueError`, not
`TypeError`; huge-int inputs bounded everywhere. PSH
center==high asymmetry flagged in the solar basis string (annual/
June: high is not a true upper bound; no invented upper value).
Brownout now solves the constant-power load
`V = Vbank − (load/V)·R` (collapse = 0 V when no real root)
instead of constant amps at 5 V, and flags load-independent bank
voltage as optimistic. Bank-usable basis now says "CIRCULAR
calibration". `duty=0` basis flags IDLE-ONLY (not patrol);
`backpack_kg` over the 1.5 kg cap flags a WARNING in basis.
Headline arithmetic unchanged where pinned (28/28 green).

### R13 — Route envelope (informational)
`cell(reps=0)` raises `ValueError` (was ZeroDivision); negative
inset/spacing/cruise, cruise > 0.6 cap, bad report_factor/brake/
latency/max_ticks/start_mode all validated with `ValueError`
(not `assert`, which vanishes under `-O`). Docstring now states
20-rep fractions carry wide Wilson intervals and are conditional
sim estimates, never "PROVEN" hardware behaviour.

### R14 — Docs (not in this lane's file list)
CLAIMS T4/T5 voxel rows and autonomous-mode row left untouched —
outside the closing lane's allowed files; coordinator to fold in.

## Residuals / honest limits
- `MAX_VOXEL_POINTS=20000` is an ESTIMATE; if the real Air voxel
  map legitimately exceeds it, the gate creeps until tuned at T5.
- Perception overflow sentinels are a deliberate encoding so the
  existing `decide()` count cap stops; consumers must treat
  label `"overflow"` as backend-flooded, not a detection.
- Audit rollback of entries+checkpoint together still needs an
  external monotonic anchor (documented, not solved here).
- Unstamped-zero watermark poisoning can delay a behind-host
  sender clock's next nonzero until its stamps pass host `now`.
- Body-frame memory after ack/restart may be stale if the dog
  moved unobserved; bounded by decay/clear-confirmation, and it
  only ever stops/creeps, never clears.
- Nothing here is hardware-tested; T0–T11 unchanged.

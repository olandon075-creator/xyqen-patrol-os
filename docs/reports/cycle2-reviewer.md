# Deep Cycle 2 — independent REVIEWER report

Reviewer did not write Cycle 2 code; probed with own scripts in /tmp.
Owned files only: this report + `test_reviewer_cycle2.py` (21 tests:
**5 pass pins, 15 FAIL + 1 ERROR = confirmed breaks**). No source
fixed, no commit. Sim/mock only, no motion claim.

Baseline verified: caps `MAX_SPEED/MAX_TURN = 0.6/0.8` unchanged;
`RealWebRTCAdapter` still refuses all motion calls
(NotImplementedError); full root suite 277 tests OK (expected
failures inside), hardware sensitivity 28/28, tools 8/8,
route-envelope 7/7 when run directly (pytest-style: 0 under
unittest discovery — easy to silently skip).

## HIGH

### R1. Ack/restart gate-reset re-arms full speed on collapsed-empty stream
Coordinator wired Lane A's recommendation (`gate.reset()` in
`Governor.acknowledge()` + `on_restart()`) with no sensor-health
gate. Reset wipes baseline **and** memory, so a still-collapsed
empty stream becomes "always-empty open space" (baseline 0, never
flagged). Reproduced end-to-end: dense wall 0.5 m (stop) →
fresh-but-empty ×3 (no Move, collapse hold working) → ESTOP →
ack → empty frames emit **Move(0.6, 0, 0)** repeatedly toward the
possibly-real wall. Ack requires only connected/not-fallen/latched
state — no fresh voxels, no density recovery, no inspection proof.
Same family: `Governor.update_voxels(None, now)` converts None to
`[]` with a fresh timestamp, erasing Lane A's malformed-frame
distinction; at boot (baseline 0) None frames drive at cap.
Fix direction: reset memory only, keep baseline/collapse state; or
require N coherent-density frames after ack before clear; pass
None through as malformed. Test:
`test_ack_does_not_rearm_full_speed_on_collapsed_empty` FAIL.

### R2. Coherent partial dropout clears a remembered wall in ONE frame
Lane A claim "memory overrides when the corridor obstacle vanishes"
is false whenever any far corridor point remains. The
clear-confirmation hysteresis only runs when `nearest is None`;
a coherent frame (count ≥ 0.65×baseline) with nearest beyond the
slow zone clears immediately **and wipes memory**. Reproduced:
97-point scene, wall 0.5 m stopping; wall points vanish, 84 far
points remain (87% of baseline) → `("clear", 1.0, 4.5)` on the
first frame. Losing every near point is only a 13% density drop in
a dense scene — exactly the partial-dropout shape density
detection cannot see, and the hysteresis that exists for total
vanish is bypassed by one far point. Same for same-count
near→far replacement. "Coherent recession" and "near points
dropped, far scene intact" are indistinguishable here; the gate
currently bets full speed on the benign reading after a single
frame. Fix direction: remembered-near + nearest jump beyond slow
zone needs clear-confirmation regardless of coherence (recession
should be *gradual* or repeated, not one-frame teleport).
Test: `test_coherent_partial_dropout_does_not_clear_in_one_frame` FAIL.

### R3. Nav2 replay-after-zero: rate-dropped and unstamped-zero paths
Lane B watermark only advances on *forwarded* moves and stamped
zeros. Two reproduced bypasses of "replay cannot undo a stop":
(a) move stamp 100.01 rate-dropped (not forwarded, not
watermarked) → zero stamp 100.008 (hold, watermark 100.008) →
redelivery of the rate-dropped move stamp 100.01 **accepted**,
intent live, Move on next tick. DDS redelivery after cancel is
the exact threat model. (b) `require_stamp=True`: unstamped zero
(exempt) does not raise the watermark, so a pre-cancel stamped
move (100.05 after move 100.0 + unstamped zero) replays and
**emits Move**. Fix direction: watermark every seen nonzero stamp
(incl. rate/blocked drops); unstamped zero must poison the
watermark to `now` (or require stamped zero in require_stamp
mode). Stamped-zero replay pin passes. Tests:
`test_rate_dropped_move_replay_after_zero_rejected`,
`test_unstamped_zero_then_stamped_replay_rejected` FAIL.
Related overclaim: zero does **not** bypass clock-back, frame,
covariance, extra-axes, or stale-stamp checks (zero with map frame
→ graded stop, not hold; still stops, but "stopping is never
filtered" is overstated).

## MEDIUM-HIGH

### R4. Perception invalid-detection flood reads as clear
Lane C claim "harness truncates at 301 and counts truncated calls,
so policy sees it" holds only if the first 301 are valid.
`YoloHarness.detect` examines at most 302 items; 5,000 invalid
detections → returns `[]`, `dropped_overflow=0`, policy decides
**clear**. A flooding/misbehaving backend emitting garbage (or
forbidden labels) masks the scene instead of stopping. Fix: count
examined-vs-returned; if truncated for any reason, surface >cap
to policy or raise. Backend returning a non-iterable (int) raises
raw TypeError, not the documented RuntimeError. Tests:
`test_invalid_detection_flood_is_not_clear` FAIL,
`test_backend_non_iterable_raises_runtime_error` ERROR.
Clear-hold (coordinator-added) otherwise held: same-frame repeats
don't advance, 2 distinct empties clear (pin passes). Minor:
clear streak survives an intervening far-person alert frame
(empty → far person → empty clears), and a stale frame between
empties still counts toward the two.

## MEDIUM

### R5. Voxel flood CPU DoS — no point cap, full re-scan per tick
Perception got a flood cap; voxels didn't. 200k-point frame:
`evaluate` 0.38 s, 20 same-frame re-evaluations (one second of
20 Hz governor ticks) **4.06 s CPU** — `_valid_points`, fingerprint
sums, corridor scans all rerun even when deduped as same-frame.
`update_voxels` copies unbounded input too. A dense/malicious
voxel source starves the tick/stop path. Fix: cap points at
ingest (fail-closed above cap like perception), cache per-frame
result. Test: `test_voxel_flood_reeval_bounded_cpu` FAIL.

### R6. Audit: segment HMAC never verified; checkpoint rollback claim; tmp symlink
- `verify_segment` has no key parameter and never checks the
  manifest HMAC: truncate segment to 3/5 + rewrite `count`/`head`
  in the manifest → `verify_segment` returns ok. "Truncated
  segment detected" holds only if the manifest itself is trusted;
  nothing enforces manifest continuity (`start_count`/`prev_head`
  unchecked across segments).
- Checkpoint rollback: truncating entries to 5 **and** rolling the
  checkpoint file back to the earlier valid HMAC checkpoint
  verifies ok. Inherent without an external monotonic anchor, but
  Lane F's "detects rollback" needs that qualifier everywhere;
  `prev_checkpoint` is written and never verified.
- `write_checkpoint` tmp path is predictable (`{path}.tmp{pid}`),
  opened `O_TRUNC` without `O_EXCL`: pre-planted symlink is
  followed (victim file overwritten with checkpoint JSON, final
  path left as a symlink, mode 0660 via victim), and a pre-existing
  0644 tmp keeps loose perms through the rename — the 0600 claim
  fails. Fix: `O_EXCL|O_NOFOLLOW`-style unique tmp + fchmod.
- `verify_against_checkpoint` raises KeyError on malformed entries
  (missing `hash`) instead of returning `(False, ...)`; bool
  `count` accepted as int. Startup verify crashing ≠ HELD unless
  caller catches — integration patch must.
Tests: `test_forged_segment_manifest_rejected`,
`test_write_checkpoint_symlink_and_perms`,
`test_verify_malformed_entries_returns_false_not_raise` FAIL.
Truncation vs latest checkpoint pin passes.

### R7. AuditGrowthGuard: quadratic eviction, unbounded detail, drain leak
- "append() O(1)-ish" is false when full of critical entries:
  `_evict_one` scans + deque-deletes O(n) per append. 2,000
  appends into a full 20k critical guard = **2.54 s**. If wired
  into `AuditLog.add` per Lane F's patch, alert spam on the stop
  path is a CPU DoS.
- `max_bytes` is only a `should_rotate` signal: a single 100 KB–5 MB
  detail is retained verbatim; byte bound unenforced.
- `drain()` docstring says "reset counters" but resets neither
  counters nor `_last_seen`: identical entry after rotation is
  coalesced away (counted, but lost from the new segment).
Tests: `test_growth_guard_full_of_critical_bounded_cpu`,
`test_growth_guard_huge_detail_and_drain_reset` FAIL.

### R8. Nav2 huge-int crash + covariance flood
`Twist(10**400, ...)` → OverflowError escapes `on_cmd_vel`
(only Type/Value/Attribute caught): bridge thread crashes, no
stop submitted. Dict covariance is fully materialised
(`tuple(_strict_num...)`) before the length-36 check: 2M entries
= 0.50 s. Same class: huge `sec` in header stamp. Fix: bound
magnitude in `_is_num`/`_strict_num`, check covariance length
before converting. Tests: `test_huge_int_axis_rejected_not_crash`,
`test_covariance_flood_bounded_cpu` FAIL.

## MEDIUM-LOW / LOW

- **R9. None-frame deadlock-forever.** Repeated `None` is the same
  object with the same fingerprint → deduped as same-frame;
  collapse streak stuck at 1, stop never steps down (150 frames
  probed). Fail-closed, but Lane A's "bounded decay, no
  forever-deadlock" is false for malformed streams (via governor
  it's masked by R1's None→[] conversion — both wrong, opposite
  directions). Test FAIL.
- **R10. first_boot scrub still leaks** `api_key=…`,
  `Authorization: Bearer …`, `pwd=…`, URL userinfo passwords,
  `credential: …`, `secret_key …` into the guided JSONL (coordinator
  fixed password/token space forms only). Test FAIL.
- **R11. Config footguns (fail-open if mis-set, not attacker-set):**
  gate `creep_scale=1.0` and `collapse_speed_cap_mps=10` accepted
  (creep/collapse caps become full speed); Nav2
  `allowed_frames="base_link"` (str) becomes a set of characters —
  frame `"b"` accepted, `"base_link"` rejected.
- **R12. Sensitivity calibration soft spots (Lane D, informational):**
  PSH annual/June triples have center == high (5.2/5.2, 5.7/5.7),
  so solar "center" sits at the top of the PSH range — asymmetry
  unflagged; bank-usable calibration is circular (admitted);
  brownout uses constant amps at 5 V (constant-power load draws
  more current as voltage sags → optimistic) and bank voltage
  independent of load; `duty=0` reports 6.6 h "patrol" runtime and
  `backpack_kg=10` (≫1.5 kg cap) computes without warning;
  `_triple(None)` raises TypeError not ValueError. Headline
  arithmetic spot-checked correct (1.03 h reserve runtime, Dec
  solar 792/1034/1230 Wh).
- **R13. Route envelope:** claims are honestly conditional, but
  "PROVEN (sim)" in Lane F's claims-impact overstates 20-rep cells
  (Wilson noted in body, dropped in summary); `cell(reps=0)`
  ZeroDivision, negative inset silently routes outside the fence,
  negative spacing/cruise unvalidated (internal tool, low risk).
  Analytic floor == governor shrink verified by its test.
- **R14. Docs:** coordinator fixed camera T5→T4 and obstacle
  defaults in CLAIMS, but voxel rows still say T4 (CLAIMS:64,65,
  80,180,187) vs canonical T5=LiDAR/pose; Lane E's expected-failure
  net still catches this. CLAIMS:39 autonomous-mode row and
  avoidance ON-vs-zero-protection sentence still open (Lane E §3).

## Held under attack (pins pass)
Caps 0.6/0.8; Real adapter refusal; stamped replay after stamped
zero dropped; ghost wall stops 50/50 frames; perception clear-hold
same-frame dedupe; audit truncation vs latest checkpoint detected.
Lane test counts verified as stated (voxel 25, nav2 35, perception
24, ops 19, audit 11, sensitivity 28, route 7).

## Priority fix order for coordinator
R1 + R2 (voxel false-clear at full speed), R3 (replay after
cancel), R4 (perception flood clear), R5/R7/R8 (CPU bounds before
any of this touches a tick path), R6 (before audit integration),
then R9–R14.

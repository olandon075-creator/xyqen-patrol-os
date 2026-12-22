# Deep Cycle 3 — Lane A: audit checkpoint wiring into governor

Scope touched (only): `patrol_os/governor.py`, `patrol_os/audit_checkpoint.py`,
`test_cycle3_audit_wiring.py` (new), this report. No commit. Caps 0.6/0.8
unchanged; RealWebRTCAdapter still refuses all motion (tested). No
spend/network. Mock/sim only — nothing here is proven on a real Air.

## What was wired

`AuditLog(db_path, checkpoint_path=None, checkpoint_every=100,
checkpoint_key=None, checkpoint_key_path=None,
checkpoint_min_interval_s=1.0, max_entries=20000,
allow_missing_checkpoint=False)`:

- **Periodic external checkpoint**: every `checkpoint_every` entries
  (default 100; at 20 Hz Move auditing ≈2.5–5 s undetected-tail window),
  `{count, head, base_count, base_head, prev_checkpoint[, hmac]}` written
  outside the audit store, 0600, symlink-safe atomic write (existing
  `write_checkpoint`), prev-checkpoint chained. estop/fault entries force
  an attempt. Attempts rate-limited to 1 fsync / `checkpoint_min_interval_s`
  (default 1 s) so entry spam cannot make checkpointing an fsync DoS —
  under spam the tail bound is time-based, not count-based (stated, not
  hidden). `flush_checkpoint()` ops/shutdown hook forces one.
- **Verify-on-startup**: persisted entries are now **loaded** on startup
  (before this lane a restarted log started empty at GENESIS and appended
  a second chain into the same DB — truncation was undetectable in
  principle; that was the pre-existing hole behind "not yet wired").
  Loaded chain + latest checkpoint verified in `__init__`; failure sets
  `tamper_detected` + `startup_verify_reason`, never raises, never crashes
  open. Governor latches **HELD + ack** (standing=False) on it;
  `on_restart()` re-verifies against the checkpoint file.
- **HMAC** if key supplied (bytes ≥16, or `checkpoint_key_path` loaded with
  0600 enforced — loose/missing key fails closed at construction).
  HMAC-bearing checkpoint verified without key is rejected, never ignored.
- **Checkpoint read hardening** (`read_checkpoint`): O_NOFOLLOW (planted
  symlink raises), regular-file + 64 KB cap, 0600 enforced.
- **Growth bound**: retention cap `max_entries` (default 20,000) in memory
  **and** DB (oldest chunk pruned, counted in `dropped_entries`, anchor
  `(base_count, base_head)` persisted in `audit_meta` + carried HMAC-covered
  in checkpoints); kind/detail length-bounded (128/4096 chars, truncation
  marked); governor `alerts` capped at 1,000 with `alerts_dropped` counted.
  Audit DB + WAL sidecars pinned 0600.

## Fail-safe decision (and justification)

- **Audit/checkpoint write failure NEVER blocks a stop or motion-safety
  path**: `add()` never raises; DB/checkpoint failures are counted
  (`db_error`, `checkpoint_error`, `checkpoint_failures`), surfaced once per
  batch as a governor alert on tick. Every stop path issues its motion
  command before the audit add; checkpoint fsync is small + rate-limited.
  Write failure alone does **not** latch motion — degraded tamper-evidence
  is an ops problem, not a reason to strand the dog; only *detected tamper*
  latches. Residual, not claimed away: a hung filesystem can stall any
  synchronous write; fully async checkpointing would need a writer thread
  and is deferred.
- **Tamper detected at startup latches HELD + human ack**: a
  truncated/rewritten safety log means the record of commanded motion is
  untrustworthy and the cause may still be present; motion on an untrusted
  record is what the audit exists to prevent. Stop/ESTOP/hold remain
  available in HELD. **Ack does not re-anchor the checkpoint** — writes stay
  suspended while tamper is latched (re-checkpointing a truncated but
  internally-valid chain would launder the evidence); only explicit
  operator `audit.reanchor_checkpoint()` after inspection resumes them.
- Missing checkpoint over a non-empty log = tamper-suspect (deleting the
  checkpoint is the cheapest attack); first enablement over an old log must
  pass `allow_missing_checkpoint=True` explicitly. Corrupt/symlinked/
  loose-perm checkpoint = tamper latch, not a crash. Checkpoint older than
  the retained window (count < base_count) = unverifiable → latch.

## Qualifier (unchanged, not overclaimed)

Rollback of **both** log and checkpoint to an older valid pair still
verifies OK — tested as a known limitation
(`test_rollback_both_log_and_checkpoint_known_limitation`). Detection is
against the **latest checkpoint presented** only; closing the rollback hole
needs an external monotonic anchor (off-host copy / monotonic counter),
out of scope here. Undetected tail ≤ `checkpoint_every` entries normally,
time-bounded under spam by the fsync rate limit, and unbounded while
checkpoint writes keep failing (alerted, counted).

## Tests (honest counts)

- New `test_cycle3_audit_wiring.py`: **13/13 pass** (direct run; pytest not
  installed in sandbox). Covers: every-N + 0600 + prev-chain; restart loads
  + continues chain; trailing truncation → HELD, move blocked, ack clears
  hold but not checkpoint suspension, re-anchor resumes; mutated entry;
  corruption variants (garbage/symlink/loose perms/missing/allow-missing);
  HMAC forge/wrong-key/no-key/loose-key-file; **checkpoint write failure
  during ESTOP** (Damp issued, ESTOP latched, failures counted) and graded
  stop; growth bound (5,001 adds → ≤200 retained/DB rows, giant detail
  truncated, alerts capped, restart verifies); checkpoint predating
  retained window; rollback-both known limitation; rate limit + flush +
  estop-force; 8-thread concurrent adds; caps + Real adapter refusal.
- `test_cycle2_audit.py`: **11/11 pass** (checkpoint format back-compatible;
  base fields HMAC-covered when present, old checkpoints canonicalise as
  before).
- Governor-heavy subset (adversarial/faults/reviewer×2/cycle1-closing/
  cycle2 voxel+nav2+perception+ops/nav2/perception-behaviors/legacy/
  monte-carlo/patrol_air): **266/266 OK**.
- Full root suite `python3 -m unittest discover -p 'test_*.py'`:
  **327 ran, 325 pass, 1 failure + 1 error — both outside this lane's files**
  and pre-existing at run time from a concurrent lane's in-flight
  `patrol_os/bodyd.py` motion-token changes:
  `test_dashboard_disconnect_supervised_vs_autonomous` (test_patrol_os_v0)
  and `test_bfs_exploration_invariants_and_liveness`
  (test_state_machine_exhaustive, via BodyD submit). Re-ran both after:
  still failing. Not fixed here (outside allowed files); coordinator/Lane B
  to reconcile. My governor diff is audit-only hunks.

## Pre-existing issues found outside my files (documented, not fixed)

1. **`patrol_os/bodyd.py` does not pass checkpoint config**: it constructs
   `AuditLog(audit_db)` with no `checkpoint_path`/key, so the production
   BodyD path currently gets load + retention + broken-chain latch but **no
   external checkpoint** until BodyD gains `audit_checkpoint_path` /
   `audit_checkpoint_key_path` params (or accepts a prebuilt `audit=`).
   Coordinator follow-up; one-line-ish change in bodyd.py.
2. The two failing root tests above (Lane B token work in flight).

## Suggested CLAIMS update (coordinator)

PROVEN (mock/sim): audit checkpoint wired into governor — periodic
{count,head} checkpoint (default every 100, fsync rate-limited), startup
verify detects trailing truncation/mutation/corrupt-or-missing checkpoint
vs latest checkpoint and latches HELD+ack with checkpoint writes suspended
until explicit re-anchor; write failure never blocks ESTOP/stop; bounded
retention (memory+DB+alerts). Qualifier: rollback of both log+checkpoint
to an older valid pair undetectable without external anchor; undetected
tail ≤100 entries at default (time-bounded under spam/failure).
UNKNOWN remains: BodyD production wiring of checkpoint path/key (above);
async checkpoint writer for hung-filesystem residual.

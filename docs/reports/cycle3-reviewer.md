# Deep Cycle 3 — Independent REVIEWER (falsification pass)

Scope: lanes A–F uncommitted in the working tree. Probes in
`test_reviewer_cycle3.py`: **29 tests, 12 pass, 17 expected failures**
(each expected failure asserts the safe behaviour and currently fails —
i.e. the break is real and isolated; suite stays green). No production
code fixed, no commit, caps 0.6/0.8 untouched, mock/sim only. Known
coordinator queue items (BFS clone `_lock`, pinned
`test_patrol_os_v0` disconnect failure, BodyD checkpoint params,
predictable default token) are not repeated except where a probe
extends them.

Verdicts: **A BROKE, B BROKE, C HELD (2 confidence overclaims),
D HELD as statistics / BROKE as gate policy, E BROKE,
F HELD (all 8 repros real; 2 wording overclaims).**

---

## Lane A — audit checkpoint wiring: BROKE

Held first: trailing truncation latches HELD and blocks Move/StandUp,
ack clears the hold but not checkpoint suspension; HMAC strip/forge/
base-field mutation all latch; planted checkpoint symlink latches and
is never written through, atomic writer replaces symlink + pins 0600.
Rollback-of-both remains the documented limitation.

Breaks, severity order:

1. **HIGH — cross-lane: BodyD's disconnect alert breaks checkpointing
   forever.** `bodyd.set_dashboard(False)` audits `t="n/a"`;
   `audit_checkpoint._entry_ok` requires numeric `t`, so every later
   `make_checkpoint` refuses ("chain does not verify"),
   `checkpoint_failures` climbs, and restart false-latches tamper on
   an untampered log (`chain broken after checkpoint`). The moment
   BodyD checkpoint wiring lands (coordinator queue), one supervised
   dashboard disconnect permanently kills tamper evidence and then
   bricks motion at next restart. Repro:
   `test_BUG_na_timestamp_entry_breaks_checkpointing`.
2. **HIGH — failed reanchor launders truncation.**
   `reanchor_checkpoint()` sets `tamper_detected=False` *before*
   attempting the write; if the write fails it returns False but the
   latch is gone, and the next successful `flush_checkpoint()` anchors
   the truncated chain — restart then verifies clean. This defeats
   the lane's central anti-laundering design with one transient I/O
   error. Repro: `test_BUG_reanchor_write_failure_clears_tamper_and_launders`
   (checkpoint path replaced by a directory during reanchor).
3. **MEDIUM-HIGH — prefix deletion + `audit_meta` edit undetected,
   even with HMAC.** Delete first 20 of 30 rows, set meta
   `base_count=20, base_head=<hash20>`: startup verifies OK.
   Checkpoint `base_count/base_head` are HMAC-covered but never
   compared with the presented base, and no sanity bound
   (base vs retained vs `max_entries`) exists, so the retention
   anchor doubles as a prefix-truncation launder. Tail/head evidence
   survives; prefix evidence does not. Repro:
   `test_BUG_prefix_deletion_plus_meta_edit_undetected`.
4. **MEDIUM — surrogate in intent source raises out of a stop.**
   `AuditLog.add` encodes detail as utf-8; `Intent("stop",
   source="x\ud800")` raises `UnicodeEncodeError` from
   `submit_intent` *before* stop dispatch — no StopMove is issued.
   Breaks "add() never raises / never blocks a stop" for malformed
   in-process input (BodyD relabels untrusted stops to `tunnel`, so
   the exposed path is governor-direct / trusted-label callers).
   Repro: `test_BUG_surrogate_source_stop_raises_no_stopmove`.
5. **MEDIUM — mid-run checkpoint deletion/corruption is invisible.**
   No runtime re-verify exists; deleting the checkpoint mid-run is
   silently papered over by the next periodic write,
   `tamper_detected` stays False, no failure counted. Detection is
   startup/restart-only — narrower than "checkpoint deleted =
   tamper-suspect" reads. Repro:
   `test_BUG_midrun_checkpoint_deletion_silently_rewritten`.
6. **MEDIUM-LOW — corrupt DB file raises instead of latching.**
   Garbage bytes at `db_path` raise `sqlite3.DatabaseError` out of
   `AuditLog.__init__` (CREATE TABLE is outside the guarded load),
   contradicting "never raises, never crashes open". Fail-closed
   (construction dies), but it is a crash, not HELD+ack. Repro:
   `test_BUG_corrupt_db_file_raises_instead_of_latching`.
7. **MEDIUM-LOW — load-cap retention double-counts, false tamper.**
   DB larger than `max_entries` at load: memory capped, DB rows not
   pruned, meta not persisted; next eviction advances base again;
   restart computes base 801/total 901 on a 501-entry untampered log
   and latches "checkpoint predates retained window". Also the
   "DB bounded" claim does not hold on the load path (500 rows stay).
   Repro: `test_BUG_load_cap_retention_double_counts_false_tamper`.
8. **MEDIUM (design) — ack is unauthenticated and re-enables motion
   on a tamper-latched log.** `acknowledge(now)` takes no
   source/token anywhere (Governor or BodyD); after ack, stand+Move
   succeed while `tamper_detected` is still True. That is the lane's
   stated design (ack = inspection attestation), but nothing in the
   API distinguishes a human from a dashboard/tunnel transport that
   exposes ack — the exact abuse the source allowlist was built to
   prevent for motion. Transport wiring must never expose ack/
   reanchor to dashboard/tunnel; today that is convention, not code.
   Repro: `test_BUG_ack_has_no_authentication`. Same note for
   `audit.reanchor_checkpoint()` (in-process only today).

Minor: failed checkpoint `os.replace` orphans the tmp file;
`read_checkpoint` size-checks then reads unbounded (local attacker
growing the file between fstat and read); `load_key` stats through
symlinks with a stat/open TOCTOU. None probed as tests (low).

## Lane B — source allowlist + disconnect latch + dashboard: BROKE

Held: allowlist rejects dashboard/tunnel/case/whitespace/None/
non-str/list sources even with token; untrusted stop/hold cannot
refresh brain heartbeat (all variants probed); latch ack ordering
(ack-while-disconnected, reconnect-alone, mid-stop) and
crash/restart survival all hold; `set_dashboard(1)` fails safe;
strict-token mode refuses the predictable default and stays strict
for truthy non-bool values. Dashboard labelling/cross-tab/storage
fallback read as claimed; page holds no token, sends nothing.

Breaks:

1. **MEDIUM — unhashable `kind` raises out of `BodyD.submit`**
   (`kind in ACTUATING_OR_SIT` frozenset membership): `kind=["move"]`
   or `{"k":1}` → `TypeError`, not a reject. Same family as Lane F's
   unhashable trick, one layer up, on the sole-egress boundary.
   Repro: `test_BUG_unhashable_kind_raises`.
2. **MEDIUM — `dashboard_must_connect` truthy fail-open.**
   `dashboard_must_connect=1/"true"/"yes"` silently disables the
   fail-closed boot latch (`is True` check), and supervised motion
   proceeds before any dashboard connects. Governor's
   `supervised`/`require_voxel` type-check bool and raise; this
   opt-in does the opposite of its name for config-file-shaped
   values. Repro: `test_BUG_dashboard_must_connect_truthy_fail_open`.
3. **LOW-MEDIUM — "strong token" accepts low-entropy 32 chars.**
   `token_is_predictable("a"*32)` and `("abcd1234"*4)` are False, so
   `require_strong_token` accepts them. Length+blocklist is not
   "non-predictable" as claimed. Repro:
   `test_BUG_strong_token_accepts_low_entropy_32_chars`.
4. **LOW-MEDIUM (in-process) — supervised flip bypasses the latch.**
   Latch checks consult `governor.supervised` at submit/tick time;
   flipping it to autonomous while latched (dashboard still down)
   lets Move through; conversely disconnect-in-autonomous then
   flip-to-supervised never latches, and reconnect resumes with no
   ack. No public mode-flip API exists, so this is a
   config-mutation residual — but the latch should bind to the mode
   at disconnect, not the mode at submit. Repro:
   `test_BUG_supervised_flip_bypasses_disconnect_latch`.
5. **LOW-MEDIUM (boundary) — governor-direct dashboard Move.**
   Allowlist lives only in BodyD; `bodyd.governor` is public and
   `Governor.submit_intent(source="dashboard", token=<default>)`
   moves. Sole-egress holds only by caller discipline. Repro:
   `test_BUG_governor_direct_dashboard_move_bypasses_allowlist`.

## Lane C — range_obstacle research: HELD, 2 confidence overclaims

Spot-checked [2] legion topics, [4] dinno.be, [10] PyPI by direct
fetch. [2] says exactly what Lane C claims (`range_obstacle float[4]`
"Obstacle distances, m", `obstaclesAvoidSwitch` example). [4]'s
`range_obstacle[0]` hint is in the exercises table via the simulator
`robot.observe()` path — Lane C's "sim exercise, not hardware"
reading is fair. [10] confirms the obstacles-avoid switch example
exists and cycles on/off over DDS.

Overclaims: (a) C1 confidence "High (schema in 2 families)" — one
family is a fork reproducing the official message definition, the
other is legion; neither proves the field is populated on an Air
firmware, which is the claim that matters. Medium is honest.
(b) C8 "Medium-high that it is not sensor-independent" rests on
absence of a second sensor in primary sources, but no primary
spec source is cited for the sensor list; the inference is sound,
the confidence label is ahead of the citations. Also [10] is called
"PyPI mirror of official README" — the fetched page does not itself
establish official authorship. None of this changes the
recommendation (log-only, stop-only at most, never clear-to-go),
which is the right posture. No code, no tests warranted.

## Lane D — stop sweep: statistics HELD, gate policy BROKE

The 0.408 is **not a sweep artefact**. Minimal repro against
`patrol_os/obstacle.py` alone: wall at 0.8 m + 48 background points,
10 seen frames (stop), then coherent frames with wall points removed
→ `slow, slow, clear(scale=1.0)` on exactly the 3rd frame. Full
speed resumes into a remembered wall after ~0.3–1.0 s of coherent
absence. That is the coded `clear_confirm_frames=3` policy, and the
sweep correctly prices it. Two sharpenings the sweep understates:
identical frozen content in fresh list objects also confirms clear
(governor copies per `update_voxels`, so replayed/frozen frames
count as new), and memory only defends inside the slow zone —
dropout triggered beyond it clears immediately.

Statistics check (recomputed from `cycle3-stopsweep.json`): Wilson
intervals exact, per-mode k/n/frac consistent, overall
1714/8000 = sum of modes, equal-weight/conditional labelling honest,
censoring disclosed and real (7200/8000 halted; margin floor is the
−0.65 m censor bound, so bad-mode p1/p5 are floor values as stated).
Residual artefacts, all second-order and mostly disclosed: capture
pose approximated at tick grid; effective sensor latency omits tick
quantisation (≤50 ms); background density is exactly the coherent
case (74%) — a real partial dropout nearer 0.65 degrades instead;
dropout trigger/duration distributions are assumed, so 0.408 is a
conditional price of the policy, not a prevalence. Recommendation
(cruise ≤0.30 until T5/T7, time-based/longer clear-confirmation) is
the right coordinator decision; caps unchanged. Repros:
`test_coherent_partial_false_clear_reproduces_minimally`,
`test_frozen_identical_frames_confirm_clear`,
`test_sweep_statistics_internally_consistent`,
`test_BUG_coherent_dropout_must_not_resume_full_speed` (expected
failure = policy assertion).

## Lane E — T5 handoff runbook: BROKE

Held: sequential handoff design is sound, joystick publishing named
forbidden, T6–T11 circularity and T9b per-browser block are explicit,
guided `blocked` stops the sequence and never passes.

Breaks:

1. **MEDIUM-HIGH (method) — continuity check cannot detect
   reset-to-origin.** T5a reconnects at the same taped spot and
   requires pose delta ≤0.10 m/≤5°. If pose resets to origin on
   every connect, continuity passes trivially and T5c moving drift
   reads ~0 no matter the true drift — T5 passes, odometry claim
   unblocks, on exactly the reset-frame evidence the method claims
   to exclude. Fix shape: continuity must include a second known
   position/heading between code sessions (app-move to a second
   taped mark, verify pose delta matches tape). Repro:
   `test_BUG_continuity_check_cannot_detect_frame_reset`.
2. **MEDIUM — guided logger passes on blank evidence.**
   `run_guided` accepts blank for every log field and returns
   ok=True for all 12 steps (T5 with blank `moving_drift_status`,
   T6, T9 with blank `estop_latch_scope`), contradicting the
   runbook's "blank log fields is not a pass". Attestation-only by
   design, but the tool enforces none of the blocked staging it
   documents. Repro: `test_BUG_guided_pass_with_blank_log_fields`.
3. **MEDIUM-LOW — tool text contradicts runbook.** `first_boot.py`
   T6 still says "Via driver sportmode example / governor only"
   (runbook: BLOCKED, governor only, examples not a substitute —
   an operator following the tool attests an ungoverned T6 pass);
   T3 says stand "via app/controller only if needed" while the code
   example streams — the simultaneous-client step the cycle set out
   to eliminate, still in the tool. Repro:
   `test_BUG_tool_text_still_offers_ungoverned_or_simultaneous`.
4. **LOW — drift-per-repeat is unmeasurable as written.** T5b drives
   ×3 then T5c reconnects once: one `pose_end`, so "drift per
   repeat / quantified ×3" cannot be produced without handoffs
   between repeats, which neither doc specifies. T5b also states no
   app-drive speed cap (T5e aborts >~0.3 m/s, T9 uses 0.2; T5b is
   silent). App driving is supervised/ungoverned by design at this
   stage — say the speed.

## Lane F — fault-soup soak: HELD, all 8 repros real

Re-ran the soak on the current tree: 10 tests OK,
`expected failures=8`, totals reproduce exactly (134,404 ticks,
7,419 Moves, 135,183 invariant checks, 0 violations). Each of the
8 repros was independently re-derived in
`test_all_eight_repros_reproduce` (asserts the buggy behaviour is
present, so a fix fails loudly) — none is a test artefact.

Severity ranking (reviewer): **#8 Move-send-failure→Damp (medium,
realistic adapter failure) > #6 unhashable trick raises (low-medium,
malformed intent crash) ≈ #7 restart clears coast (medium-low;
in-process restart is faster than any real reboot, but ack path
should re-StopMove like fall/link) > #1/#2 NaN/inf entry points
(medium as a family, low individually — needs a non-monotonic/
broken clock source) > #4 tick(NaN) coast bypass (low-medium) >
#3 request_stop(NaN) ack brick (low-medium) > #5 huge clock (low,
absurd input).**

Wording overclaims: #3 "permanent / no recovery path" is wrong —
crash/restart clears the NaN steps and ack then succeeds (probed);
it bricks ack until restart, not forever. Report's "audit: 152,401
entries — growth under spam remains" is stale post-Lane-A: that is
the sum of per-seed *retained* entries (~19k/seed under the 20k
cap), not unbounded growth; generated-entry rate is not what the
stat measures. Soak limits (reliable adapter, finite clock in main
soup, 5.5% Move rate) are honestly stated.

---

## Coordinator queue additions (from this review)

1. Fix `t="n/a"` audit entry vs numeric-t checkpoint validation
   before/with BodyD checkpoint wiring (Lane A #1) — otherwise
   wiring checkpoints into BodyD arms a false-tamper brick.
2. Reanchor must clear tamper only after a successful write.
3. Prefix-truncation anchor check (base vs checkpoint base /
   retained / max_entries) or explicitly downgrade the claim.
4. `AuditLog.add` must not raise on surrogate detail; stop path
   must issue before any audit formatting can fail.
5. Runtime checkpoint-loss detection, or narrow the claim to
   startup/restart.
6. Load-path retention pruning/meta persistence.
7. BodyD unhashable-kind reject; `dashboard_must_connect` bool
   type-check; token entropy check; latch binds mode at disconnect.
8. Gate policy decision: time-based / longer clear-confirmation
   (Lane D) — 3 coherent frames is the priced 0.408 mechanism.
9. T5 continuity second-position check; guided blank-field and
   T3/T6 tool-text fixes.
10. Ack/reanchor authentication boundary before any dashboard/
    tunnel transport exists.

Counts: reviewer probes 29 (12 pass / 17 expected failures);
Lane F soak re-run 10 (2 pass / 8 expected failures), totals exact.

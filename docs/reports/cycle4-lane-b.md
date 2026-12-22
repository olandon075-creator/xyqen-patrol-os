# Deep Cycle 4 Lane B — ack/reanchor/resume authentication boundary

Scope honoured: only `patrol_os/governor.py`, `patrol_os/bodyd.py`,
`test_cycle4_ack.py` (new), this report. No commit/network/spend.
Caps 0.6/0.8 unchanged. Mock/sim only; nothing proven on a real Air.
Closes coordinator queue #10 (cycle3-reviewer A8): ack/reanchor auth
is now code, not transport convention.

## Design: who may ack

Resume-class actions = `acknowledge()` (fall/link/ESTOP/restart/
dashboard-latch/tamper HELD) and `reanchor_checkpoint()`, at both
Governor and BodyD (BodyD dashboard-latch clear authenticates once
via `Governor.check_ack_auth`, then `_acknowledge_authed`, so an
unauthenticated ack cannot clear the latch through the governor-IDLE
path and a failure is audited/counted exactly once).

- **Source allowlist:** exact `source="operator"` only
  (`ACK_SOURCES`). Dashboard/tunnel/brain/nav2/schedule/unknown/
  case/whitespace/non-str are refused **even with a correct token**,
  in sim too, whenever a source is declared. Brain/nav2 must not ack
  their own faults.
- **Token:** `ack_token=` operator credential, constant-time
  `secrets.compare_digest` (motion-token compare in `submit_intent`
  also moved to the same helper; non-str/surrogate tokens fail
  closed, never raise, never logged). Pass a **distinct** strong
  ack token in prod so motion-token holders (brain/nav2) cannot ack;
  default falls back to `motion_token` (documented weaker).
- **Prod vs sim:** `ack_auth_required=None` (auto) = required iff
  the ack token is strong — generated default and prod wiring are
  authenticated with no opt-in. `BodyD(require_strong_token=True)`
  is the prod path: forces `ack_auth_required=True`, refuses
  `ack_auth_required=False`, refuses a predictable `ack_token`;
  Governor construction likewise refuses
  `ack_auth_required=True` + predictable/default token (fail closed
  at construction, not first ack).
- **Sim legacy (existing tests):** predictable-token fixtures
  (`local-only`) keep bare `acknowledge(now)`; flagged honestly via
  `state()["ack_auth_required"]=False` (+ `ack_token_predictable`,
  `ack_token_distinct_from_motion`, failure/lockout counters; never
  token values). Credentials, if presented in sim, are checked — a
  wrong token never passes as bare ack. Tamper ack + reanchor
  **always** require the token, even in sim (token-only, no source,
  is the sim legacy form existing tests use; declared
  dashboard/tunnel source still refused).
- **Anyone-can-stop preserved:** stop/hold/ESTOP need no auth from
  any source, including during ack lockout (tested).
- **Failed attempts:** every auth failure audited as `ack-refused`
  (action, source, reason, window count — never the token) and
  rate-limited: 5 failures / 60 s window (`ack_max_failures`,
  `ack_failure_window_s`) lock resume auth for 60 s
  (`ack_lockout_s`), correct token included; failures during
  lockout are audited/counted but do not extend it (spam cannot
  lock the operator out forever); success resets the window.
  Clock = injected sim `now` when valid, else monotonic; domains
  never mix. State-refused acks (fallen/disconnected/mid-stop)
  are not auth failures and do not count toward lockout.
- **Reanchor only after successful checkpoint write:** unchanged
  A2 ordering verified + hardened — `AuditLog.reanchor_checkpoint`
  with **no checkpoint configured now refuses** (was: cleared
  tamper with zero evidence); write failure keeps the latch and
  Governor audits `ack-refused`; success audits `reanchor` after
  the write.

## Residuals (stated, not hidden)

- Source is still self-declared in-process: a compromised in-process
  caller lying `source="operator"` **with the ack token** can ack.
  The boundary stops dashboard/tunnel transports (which must never
  hold the token) and honest-labelled producers; transport wiring
  must construct source server-side. Distinct ack token is what
  makes this meaningful against a compromised brain.
- Ack lockout is a resume delay an attacker can trigger (bounded
  60 s, non-extending); stopping is never affected. Deliberate.
- Sim bare-ack remains exactly as unauthenticated as before — by
  design for fixtures, flagged in `state()`; any deployment on a
  predictable token already has unauthenticated motion.
- `AuditLog.reanchor_checkpoint()` direct call remains the
  unauthenticated in-process operator primitive (existing tests use
  it); Governor/BodyD are the authenticated boundary.

## Tests

- New `test_cycle4_ack.py`: **15/15 pass** (prod operator-only matrix
  incl. motion-token-as-ack-token refused when distinct, generated
  default, predictable-prod construction refusals, lockout + audit
  + stop-during-lockout, sim legacy, dashboard-latch auth, tamper
  ack/reanchor prod+sim, reanchor write-failure/no-checkpoint,
  anyone-can-stop, compare_digest static check).
- Existing relevant, all pass, **none broken, none edited**:
  `test_cycle3_dashboard + test_cycle3_closing + test_patrol_os_v0 +
  test_faults_v1 + test_reviewer_cycle1/2/3 + test_nav2_bridge`
  (145 with new file), `test_adversarial_governor +
  test_state_machine_exhaustive` (53), `test_cycle3_soak` (exit 0),
  `test_cycle3_audit_wiring` 13/13 functions run directly (no
  pytest in env). Note: reviewer-cycle3 `test_BUG_ack_has_no_authentication`
  remains an expected failure — it probes tamper ack, which was
  already token-gated; normal-ack auth in prod is now covered by
  `test_cycle4_ack` (coordinator may retire/convert that probe).
- Coordinator migration for prod wiring: pass
  `require_strong_token=True, ack_token=<distinct secrets token>`
  and call `acknowledge(now, token=..., source="operator")` /
  `reanchor_checkpoint(token=..., source="operator", now=...)`.

# Deep Cycle 4 — Closing (reviewer queue 1–9)

SIM-ONLY. Caps 0.6/0.8 unchanged (`MAX_SPEED, MAX_TURN = 0.6, 0.8`
untouched); no motion/hardware claim; no commit, network, or spend.
All **17** expected-failure probes in `test_reviewer_cycle4.py` are
fixed and converted to plain regression pins (markers removed,
assertions unchanged — verified by grep: 17 `test_BUG_*`, 0
`expectedFailure` decorators). No probe could not be fixed.

## Verification (exact counts)

- Reviewer file: **33 tests OK** (was 33 OK, expected failures=17).
- Full root suite `python3 -m unittest discover -p 'test_*.py'`:
  **485 tests OK**, no expected failures.
- Bench `discover -s hardware/bench`: **22 tests OK**.
- Tools direct: `discover -s tools` **11 OK** (first_boot) +
  `python3 tools/test_route_envelope.py` **7 ok** +
  `python3 tools/test_stop_distance_sweep.py` **13 passed**.
- Root function-style files not collected by discover, run
  directly: `test_cycle2_audit` **11 passed**,
  `test_cycle3_audit_wiring` **13 passed**.

## Queue items fixed

1. **B rate-limit domain alternation** (`governor.py`): failure
   windows are per clock domain (injected/sim vs monotonic) and
   neither wipes the other; a lockout's expiry is recorded in
   both domains, so a lockout earned on one clock blocks the
   other. Alternating `now=<sim>`/`now=None` now locks.
2. **B distinct ack token enforced** (`governor.py`, `bodyd.py`):
   whenever ack auth is required, `ack_token == motion_token` is
   refused at construction; omitting `ack_token` on a
   strong-motion/prod path generates a distinct operator token
   (owner reads `governor.ack_token` in-process, stores 0600;
   never in `state()`). Fallback to motion token survives only
   in predictable-token sim fixtures / explicit
   `ack_auth_required=False`. Brain (motion-token holder) can no
   longer ack ESTOP in prod by claiming `source="operator"`.
3. **E verdict honesty** (`hardware/bench/bank_runtime.py`):
   PASS_CENTER now requires a terminal `cutoff` event **and**
   avg load within 10% below `draw_w` (load above draw is
   stronger evidence, not a failure); centre Wh/runtime without
   those is new verdict `INCOMPLETE` (exit 1, reasons named).
   `brownout_start` samples count toward brownout seconds and
   min-live-volts (only the final-120 s knee grace exempts sag).
   `read_meter_csv` requires `source="meter"` on every row
   (mock-labelled rows still refused with their own message);
   a stripped-source mock CSV no longer ingests as real.
   Cutoff sag at exactly 0 V reports 5.0 V (`is not None`).
4. **A time-aware decay** (`obstacle.py`): with injected time,
   vanish/collapse decay cannot fire before `clear_confirm_s`
   has elapsed since the episode began, at any frame rate
   (50 Hz decay-at-2 s hole closed; collapse memory-drop and
   final decay stage gated too). Documented escapes: untimed /
   invalid clock keeps legacy frame decay, and a clock frozen
   at one timestamp for more than the decay bound still decays
   by frames (broken clock ≠ fast producer; no deadlock).
5. **D clock-offset bounds** (`nav2_bridge.py`):
   `max_clock_offset_s` above the 2.25 s design bound is clamped
   to 2.25 (effective bound reported in `max_clock_offset_s`;
   >60 s remains a config error, declared `clock_offset_s`
   validated against the effective bound). Host-step rebase
   refuses when the **cumulative** offset would exceed the
   bound — repeated bounded steps can no longer walk past it;
   bridge stays stopped until clock return / human reset.
6. **C dynamic-zone sizing** (`perception.py`): zones sized with
   `max(pipeline_latency_s, stale_s)` (effective latency exposed
   as `effective_latency_s`); `stop_m=0`/`slow_m=0` bbox
   thresholds now shrink via legacy reference zones (1.5/3.0 m)
   instead of staying legacy. Dynamic mode remains opt-in and
   unwired (`assumed_fps` constructed nowhere in `patrol_os/`
   outside `perception.py` — reviewer pin still green).
   Superseded Lane C numbers at 5 fps / closing 2.0: stop zone
   3.56 → **4.14 m**, slow 4.36 → **4.94 m**, bbox thresholds
   0.253/0.206 → **0.217/0.182**.
7. **B renewable lockout** (coordinator decision): failures
   during lockout never renew it and never enter the failure
   window; **total** lockout granted inside a cap window is
   capped (new `ack_lockout_total_cap_s`, default one
   `ack_lockout_s` = 60 s, per `ack_lockout_cap_window_s` =
   3600 s, reset by a successful ack). Waiting out a lockout
   and spending 5 more bad acks cannot re-lock resume; the
   operator ack then succeeds. Anyone-can-stop untouched
   (pinned during lockout). Deliberate tradeoff: once the cap
   is spent, wrong-token attempts are audited but no longer
   lock — the strong distinct token, not the rate limit, is the
   guessing defence. Correct-token-during-lockout is still
   refused (existing pin kept).
8. **A turn-away release** (`obstacle.py`): coherent absent
   frames count toward clear-confirmation (frames +
   `clear_confirm_s`, same density/frozen/clock eligibility)
   regardless of corridor, so driving directly away from a
   latched vanish releases after the duration (~3 s) instead of
   creeping until frame decay (~9 s). Release clears memory;
   a still-present obstacle is re-reported on turn-back, and a
   dropout residual is bounded by the full duration having
   elapsed — same as facing confirmation.
9. **Minors**: keyboard/alphabet/digit-walk tokens are
   predictable (`token_is_predictable`: ≥10-char sequence run,
   or ≥60% sequence-neighbour adjacent pairs; 0/2000 generated
   hex tokens flagged in spot check); `max_dog_speed_mps` clamps
   `cap_mps` to the 0.6 governor cap; cutoff-sag 0 V fixed
   (item 3); F doc below.

## Lane F (docs only, no network)

`docs/research/cycle4-business-legal.md`: SLED bond /
qualifying-principal / registration confidence downgraded to
**Medium (secondary-source)** with explicit note that no
sled.sc.gov primary was retrieved in that pass (the probe's
literal string is present as that disclosure, not as a citation
claim). Added §2.7 flag + consolidated unknown #10: Unitree
commercial-use/warranty/support terms for paid rental /
appearances / patrol framing are **UNKNOWN, not retrieved** —
no claim any restriction exists; verify with Unitree/dealer in
writing for the exact model/SKU/channel before paid work.
Informational only, unchanged.

## Residuals / honest limits

- Ack lockout cap tradeoff (item 7) and sim-clock semantics:
  an injected-clock attempt is judged by that clock's expiry
  (deterministic sims); a caller who controls `now` in-process
  is already inside the trust boundary. Source remains
  self-declared in-process; transport must construct it
  server-side and never hold the ack token.
- Gate decay escapes (item 4): untimed/invalid/frozen clock
  still decays by frames; >3 s density-consistent dropout
  still false-clears (Lane A residual, unchanged).
- Nav2 sustained-delay ≡ offset residual unchanged (pinned);
  cumulative-bound refusal means repeated genuine host steps
  past 2.25 s cumulative need human reset — fail-closed by
  design.
- Perception dynamic zones are larger (item 6) and still
  ESTIMATE/unwired; availability cost in crowds rises with the
  4.14 m stop zone. Bench fps/latency/brake still UNKNOWN.
- Bank bench remains mock/script only; INCOMPLETE is not a
  pass and no real bank has run it. Avg-load gate is one-sided
  (undershoot only) by design.
- Nothing here is proven on a real Air; no purchase, motion, or
  legal conclusion. Lane reports' superseded numbers are noted
  above; lane files themselves are historical and unedited
  (except the F research doc, per task).

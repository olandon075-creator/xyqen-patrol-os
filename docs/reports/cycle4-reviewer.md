# Deep Cycle 4 — Independent REVIEWER

SIM-ONLY. Caps 0.6/0.8 untouched; no motion/hardware claim. I did
not write this cycle's code. Owned files only:
`test_reviewer_cycle4.py` (33 tests: 16 passing pins, 17
expected-failure break probes), this report. No production fixes,
no commit. Full root suite with reviewer file: **485 tests OK
(expected failures=17)**; bench suite 22 OK. Coordinator wiring
verified present: `governor.py` tick passes `now_s=now` to
`gate.evaluate`, and Lane A's duration engages through the real
BodyD/Governor path (pinned end-to-end, not just gate-direct).

## Verdict per lane

**A (time-based clear) — SHIP with queue items.** Duration engages
through the governor: vanish creeps ≤0.06 m/s for the full 3 s,
full speed only at ≥2.95 s. Creep floor/stop threshold, sparse-gap
credit (0.99 s gaps confirm on 5 observations — disclosed), epoch
jump reset all pin as claimed. Two breaks: (1) 100-frame decay is
frame-counted, so ≥~33 Hz producers void the duration — at 50 Hz
full clear lands at 2.02 s, inside the dropout window D=3 was
bought to cover (lane disclosed the rate caveat; it is still a
hole if T4/T5 shows a faster stream, and the fix is cheap);
(2) turn-away availability: driving directly away from a latched
vanish creeps at scale 0.1 for ~9 s until decay, because
confirmation only advances inside the corridor. >3 s dropout
false-clear residual stands as lane stated.

**B (ack auth) — SHIP with queue items; boundary is real but
rate limit is not.** Source-lying without token refused, dashboard
with token refused, anyone-can-stop during lockout pins. Breaks:
(1) **rate-limit bypass**: alternating `now=<sim>` /
`now=None` (monotonic) reanchor attempts wipe each other's
failure window — 20 wrong tokens, 0 lockouts. Anyone who can vary
`now` validity brute-forces unthrottled (strong token still saves
you, but the claimed control does not exist); (2) lockout is
renewable: attacker waits out 60 s, spends 5 bad acks, operator
is locked again — resume DoS forever by a persistent
unauthenticated caller, contra "spam cannot lock the operator out
forever" (stop unaffected, which is the saving grace);
(3) prod path does not enforce distinct ack token:
`require_strong_token=True` without `ack_token` falls back to
motion token, so brain claiming `source="operator"` acks ESTOP —
distinctness is flagged in `state()`, not enforced;
(4) minor: keyboard-walk token passes the predictable check.

**C (perception dynamic zones) — SHIP as opt-in model; do not
wire until queue #6.** No-fail-open holds on a stronger grid than
the lane's (two-frame sequences, range+bbox, severity/scale
monotone in every cell), unconfirmed 0.15 scale reaches the
intent, default is legacy and `assumed_fps` is constructed
nowhere in `patrol_os/` — dynamic zones are active nowhere, which
the lane states honestly. Breaks: (1) **stale-age margin hole**:
`decide()` accepts frames 0.5 s old but zones are sized at
0.21 s latency; a frame at the stale limit eats 0.58 m of the
claimed margin at 2 m/s closing (required 4.14 m vs enforced
3.56 m at 5 fps); (2) `stop_m=0` corner: bbox thresholds never
shrink, range-unknown path stays legacy while range path expands
— "bbox path expands too" fails there; (3) minor:
`max_dog_speed_mps(cap_mps=5)` returns 2.95 m/s.

**D (Nav2 offset learner) — SHIP with queue items.** Interleaved
delayed+fresh stream never rebases and delayed samples never
accepted; step attack holds during observation, recovers, no
Damp; 1 Hz deadlock and majority-delay-learned residual pin at
the sizes the lane disclosed (bimodal 75% @1.0 s delay learns
offset −0.98, truly-old commands accepted — fundamental, now
quantified in a test so CLAIMS cannot shrink it). Breaks:
(1) `max_clock_offset_s` config ceiling is 60 s — one line turns
the ±2.25 s design bound into learning a 30 s-delayed replay;
(2) repeated bounded host steps accumulate offset past the bound
(three −1 s steps → ~+3 s) with no cumulative check. Exact-stamp
seen-set only: a perturbed-stamp replay is a fresh-looking
command, i.e. injector territory, already inside the disclosed
residual.

**E (bank bench) — SHIP as script; verdict logic needs queue
items before any real run is trusted.** Mock labelling, `--real`
honest failure, threshold math from sensitivity all pin. Breaks,
all in `evaluate()`/ingest honesty: (1) PASS_CENTER with **no
cutoff event** — truncated log or low-current auto-shutoff (the
unmodelled failure the lane itself names) passes; (2) PASS_CENTER
at **half the assumed load** — avg load never checked against
`draw_w`; (3) `event="brownout_start"` on sagging samples evades
brownout counting entirely (hours at 4.6 V → PASS_CENTER);
(4) mock CSV with source column stripped is ingested as real
meter data; (5) minor: cutoff sag reports None at exactly 0 V.

**F (business/legal) — SHIP as informational; confidence mostly
honest.** Disclaimer, UNKNOWNs, no-profitability and
Columbia-rate-UNKNOWN markers pin. Reviewer spot-checks held:
§17-30-135 civil floor ($500/day or $25,000) and SLED $10,000 bond
+ 2-year qualifying principal both verify — but the SLED details
cite secondary guides while confidence reads High, and no
sled.sc.gov primary is in the source list (expected-failure
probe). Softer spots not probed: "operator-included is the norm"
(High, n=3 listings), advertised band High rests on two
operators' own rate cards (transfer correctly labelled Low),
Finlay Park aggregate still cut off (disclosed). Missing flags
worth a future pass: Unitree commercial-use/warranty terms for
paid rental, entity/LLC + annual costs in the break-even frame.
No overclaim found that changes a decision; nothing here is
legal advice and the doc says so.

## Coordinator queue (ranked)

1. **B: fix ack rate-limit domain alternation** — count failures
   in one clock domain (monotonic always, or lock on either
   window). Security control claimed but absent.
2. **B: enforce distinct ack token in prod path** — refuse
   `ack_token == motion_token` under `require_strong_token`
   (or generate distinct + surface once). Brain-can-ack is the
   exact fault Lane B exists to close.
3. **E: verdict honesty before any real bench** — PASS_CENTER
   requires cutoff event + avg load ≈ `draw_w`; brownout_start
   counts instead of excusing; require `source="meter"` rows.
   Cheap now, expensive after a false PASS on hardware.
4. **A: make decay bound time-aware** when `now_s` is injected
   (decay no earlier than `clear_confirm_s` + margin), so fast
   producers cannot void the duration guarantee.
5. **D: cap `max_clock_offset_s` config at the design bound**
   (~2.25–3 s) and bound cumulative host-step offset.
6. **C: size dynamic zones with `max(latency, stale_s)`** (or
   tighten `stale_s` in dynamic mode) before wiring
   `assumed_fps` anywhere; fix `stop_m=0` bbox corner.
7. **B: renewable-lockout decision** — correct-token+operator
   bypasses lockout, or escalating lockout + operator alert.
   Deliberate tradeoff; pick one and document.
8. **A: turn-away latch release** — count coherent absent frames
   toward duration regardless of corridor, or release when
   memory is behind and motion is away. Availability only.
9. Minors: keyboard-walk token rejection (B),
   `max_dog_speed_mps` cap clamp to 0.6 (C), cutoff-sag 0 V (E),
   sled.sc.gov primary citation (F).

Each queue item has a matching expected-failure probe in
`test_reviewer_cycle4.py`; fixing the code flips it to an
unexpected success, at which point it converts to a plain pin.

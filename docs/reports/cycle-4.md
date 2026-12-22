# Deep Cycle 4 — close (2026-12-21 ~00:55–01:45 EST)

SIM/MOCK ONLY. Nothing proven on a real Go2 Air. Caps 0.6/0.8
unchanged; RealWebRTCAdapter still refuses; no spend/root/flash.

## Suite at close (coordinator re-verified)
Root 485 OK + bench 22 + tools/first_boot 11 + route-envelope 7
(direct) + stop-sweep 13 (direct) = **538 total**, 0 expected
failures. (Plus function-style audit files 11+13 direct, not in
the consistent total, as in prior cycles.)

## Lanes
- A gate policy: time-based clear-confirmation 3.0 s + 3 frames,
  rate-invariant; dense density-consistent vanish collision
  (paired sim subset n=600/D, conditional) 0.418 -> 0.058 at D=3,
  reaching creep floor; >3 s dropout still false-clears (pinned).
  Governor wired now_s (coordinator). Availability +2.3–2.8 s on
  sudden-vanish resume only.
- B ack/reanchor auth: operator source + distinct ack token
  (constant-time), failed attempts audited/rate-limited,
  anyone-can-stop preserved; prod enforces distinct token.
  Source still self-declared in-process — server-side source
  construction is the real boundary (residual).
- C perception margin model: required stop zone @5 fps closing
  2.0 = 4.14 m (after stale-age correction) vs legacy 1.5 m;
  fps weak lever, latency+brake dominate; dynamic zones opt-in,
  NOT wired until bench fps exists.
- D Nav2 clock offset learner: recovers ±2 s offset / NTP steps
  while stopped, 0 truly-stale accepted in jitter sims; sustained
  constant delay <=2.25 s indistinguishable from offset (pinned
  residual, learn_clock_offset=False option).
- E bank runtime bench: mock-synthetic labelled, --real requires
  meter CSV source=meter; verdict honesty fixed in closing
  (cutoff event + load gate + brownout counting).
- F business/legal informational: no Columbia robot-dog rental
  listing found (demand UNKNOWN); operator-included Go2 band
  $325–395/1h elsewhere; SC security-licensing fork, Columbia
  licence, one-party audio, insurance flags. Not legal advice.

## Reviewer + closing
Reviewer: 33 probes, 17 breaks. Closing fixed all 17, markers
removed, assertions unchanged (cycle4-closing.md).

## Self-audit
Sim fractions conditional on assumed distributions. Auth is
in-process boundary. Perception dynamic mode unwired on purpose.

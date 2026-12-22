# Budget ledger — extended heavy-compute run

Budget (addendum): 500,000,000 tokens. Hard stop Mon 2026-12-21
06:00 EST. Reserve last 5% + last 45 min for final report.

Honesty note: exact token usage per subagent is not exposed to the
coordinator in this environment. Entries below are ESTIMATE ranges
based on lane count/scope, labelled as such. Do not quote as measured.

| Cycle | Window (EST) | Tokens used (ESTIMATE) | Remaining (ESTIMATE) | What it bought |
|---|---|---|---|---|
| Phases 0–5 (compressed, pre-addendum) | 2026-12-20 evening | unknown, not counted here | — | 81/81 tests, audits, final report |
| Deep Cycle 1 | 2026-12-20 20:43–21:11 EST | ESTIMATE 1–3M (6 lane agents + coordinator; not measured) | ESTIMATE ~497–499M of 500M | 187/187 tests, ~25 bug classes fixed, MC 9k runs, BFS fixpoint, UNKNOWN convergence (cycle-1.md) |
| Deep Cycle 2 | 2026-12-20 21:43–22:33 EST | ESTIMATE 2–5M (6 lanes + reviewer + closing + coordinator; not measured) | ESTIMATE ~492–497M of 500M | 346 tests total, ghosting/Nav2/perception/audit/envelope/FMEA/ops (cycle-2.md) |
| Deep Cycle 3 | 2026-12-20 23:43–2026-12-21 ~00:55 EST | ESTIMATE 2–5M (6 lanes + reviewer + closing + coordinator; not measured) | ESTIMATE ~487–495M of 500M | 436 tests total, audit wiring/token trust/stop sweep/soak/T5 handoff (cycle-3.md) |
| Deep Cycle 4 | 2026-12-21 ~00:55–01:45 EST | ESTIMATE 2–5M (6 lanes + reviewer + closing + coordinator; not measured) | ESTIMATE ~482–493M of 500M | 538 tests total, gate policy/ack auth/perception margin/Nav2 clock/bank bench/business-legal (cycle-4.md) |
| Deep Cycle 5 + final close | 2026-12-21 ~01:45–05:50 EST | ESTIMATE 2–5M (6 lanes + reviewer + closing + coordinator; not measured) | ESTIMATE ~477–491M of 500M | 778 tests total, governor/Nav2/perception hardening, combined MC 5k, AES research, thermal/FMEA (cycle-5.md). Budget was never the binding constraint; wall-clock hard stop 06:00 was. |

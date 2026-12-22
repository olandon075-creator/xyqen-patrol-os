# Continue Lane A — governor mutation, comparable run (2026-12-21)

SIM/MOCK ONLY. Caps 0.6/0.8 unchanged, real adapter still refuses
motion, no spend/root/flash, nothing bought or commanded.
Owned files: `test_ws2_mutation.py` (+16 governor tests) and this
report. `patrol_os/governor.py` NOT edited by this lane (no real
bug found; see triage). CLAIMS/STATUS untouched (coordinator).

## Why pinned: parallel edit mid-run (same trap as WS2)

WS2's governor numbers were not comparable because governor.py was
edited mid-run (783 -> 805 mutants). The same thing started here:
the before run began on the tagged source (805 mutants), then a
parallel lane refactored audit-text sanitizing out of governor.py
into `patrol_os/redact.py` (793 mutants at one check, still
moving). So both runs below use the identical mutant set:

- Source: tag `day-one-readiness-2026-12-21`, 805 mutants total,
  deterministic stride sample 120 (`tools/mutate.py --module
  governor --sample 120`), scratch copies only.
- Before: subset as configured in mutate.py
  (test_adversarial_governor + test_cycle5_governor +
  test_patrol_os_v0 + test_ws2_mutation) = 138 tests, run in the
  live tree before the parallel edit landed (805-mutant source
  and survivor line numbers confirm the tagged file).
- After: same pinned tagged tree in /tmp with only the updated
  test_ws2_mutation.py copied in = 154 tests. Same 120 mutants,
  same indices.
- New tests also pass in the live tree against the parallel
  lane's refactored governor (36/36 in test_ws2_mutation).

## Result

- Before: **74/120 killed (61.7%)**, 46 survived.
- After: **114/120 killed (95.0%)**, 6 survived.
- Delta: +40 kills from +16 tests. Intermediate after-runs were
  111/120 then 113/120; the last three survivors were the
  link-lost twin branch (L1658), the fall-branch yaw threshold
  (L1646 col 63 — speed-only tests missed it), and the
  checkpoint-interval default (L316, killed in the before run
  only by timing; now pinned by signature). Final run above is
  the comparable number.
- Kill rate is subset-relative, not whole-suite: audit behaviour
  is also covered outside the subset (e.g.
  test_cycle3_audit_wiring, test_ws6_security), which mutate.py's
  governor subset does not include. Coordinator may want to add
  the audit-wiring file to the governor subset; tools/mutate.py
  was not owned by this lane, so it was left unchanged.

## Survivor triage (46 before)

Killed by new tests (40): token walk/distinct/pairs boundaries
(L80/97/111/115), _is_num bound (L198), AuditLog ctor/counters
and defaults (L316/322/342), DB reload + load-prune
(L423/443/454), checkpoint startup/reverify/write/loss/replace/
reanchor/rate-limit (L495/522/539/557/579/603/608/619/623/627/
643/659), evict/clone (L725/733/797), governor ack-ctor
validation + prod ack auth (L853/856/876), checkpoint-failure
alert (L974), invalid-clock moving/stop (L1051/1098/1346),
governor reanchor auth (L1253), stop defaults/ESTOP speed/alert
bound/zero-latency shrink (L1471/1522/1548/1585), fall/link/
restart unconfirmed thresholds incl. yaw-only (L1646/1658/1868).

Equivalent / unreachable, documented not pinned (6, the final
survivors):
- L168 sanitize `len > limit` -> `>=`: slicing at exactly the
  limit is identity; later truncation identical.
- L239 x2 seg_intersect `d > 0` -> `>=`: the trailing
  `and d1 and d2 and d3 and d4` guard makes d==0 falsy either way.
- L244 adjacency skip `j == i+1` -> `i-1`: adjacent segments
  share an endpoint, cross terms are 0, guard rejects either way.
- L384 fchmod 0600 -> 0601: the post-connect chmod loop re-pins
  DB/WAL/SHM to 0600 before __init__ returns; final mode pinned
  by test, transient window not observable in-process.
- L678 _bounded marker `max(0, ...)` -> `max(1, ...)`: only
  called with limits 128/4096, far above marker length, so the
  max() branch never binds in reachable code.

No survivor exposed a real safety bug, so no governor fix was
made (tightening-only rule: nothing to tighten). The audit
cluster surviving was a subset-coverage gap, not untested
behaviour suite-wide.

## Counts / verification

- test_ws2_mutation: 20 -> 36 tests (+16, TestGovernorSurvivors,
  each naming the survivor line(s) it kills).
- Governor subset (pinned): 138 -> 154 tests, green.
- New tests repeated 5x in pinned copy: 5/5 OK; live tree
  test_ws2_mutation 36/36 OK at report time.
- Suite total moves with parallel lanes; coordinator recounts
  with tools/count_tests.py (900 at tag; +16 from this lane).

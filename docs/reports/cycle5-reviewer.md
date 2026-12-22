# Deep Cycle 5 — INDEPENDENT REVIEWER

SIM-ONLY, mock only, caps 0.6/0.8 unchanged. No network, spend, or
commit; no production code changed. Owned files only:
`test_reviewer_cycle5.py` (new, **31 tests: 14 plain pins pass,
17 expected failures** — each expected failure asserts desired
behaviour and fails today for the stated reason) and this report.
Read: `docs/reports/cycle5-lane-{a,b,c,d,e,f}.md` plus the code/docs
they own. Nothing here is proven on a real Air; several breaks are
fault-injection / in-process-trust-boundary class and are labelled so.

## Lane test counts, verified by running each file

| Lane file | Claimed | Reviewer run |
|---|---|---|
| `test_cycle5_governor.py` (A) | 55 | **55 OK** (`python3 -m unittest`) |
| `test_cycle5_mc.py` (B) | 11 | **11 passed** via `python3 test_cycle5_mc.py`; **`python3 -m unittest test_cycle5_mc` runs 0 tests** (pytest-style functions, pytest not installed) — a closing full-suite `unittest discover` silently does not run Lane B at all. Convert to `TestCase` or run it explicitly at close. |
| `test_cycle5_perception.py` (D) | 26 | **26 OK** |
| `test_cycle5_nav2.py` (E) | 36 | **36 OK** |
| `test_cycle5_ops.py` (F) | 27 | **27 OK** |
| Lane C | — | no tests (research only) |
| Reviewer | — | **31 ran, OK, expected failures=17** |

## Confirmed breaks (severity-ranked fix queue for closing lane)

### P1 — safety-invariant / motion-resume class

1. **Lane A fix is half-scoped: mutated gate params still collapse
   obstacle stop distance.** Per-component latency validation was
   added to `geofence_shrink_m` only; the same mutable attrs feed
   `ObstacleGate.stop_distance` (`patrol_os/obstacle.py:514`)
   unvalidated. Repro (real gate, 0.5 m cluster, vx=0.6):
   `sensor_latency_s=-100` → stop_dist −59.21 → `Move(0.6,0,0)`;
   `brake_mps2=-0.5` → 0.246 → Move; `base_margin_m=-10` → −9.33 →
   Move; `sensor_latency_s=NaN` → NaN comparisons → Move.
   (`brake=0` raises inside `evaluate`, caught by Lane A verdict
   validation → stop; held.) Same mutable-attr attack Lane A fixed
   for the fence, open on the obstacle path, and it needs no fence.
   Fix direction: validate in `stop_distance`/`evaluate` (invalid →
   inf/stop), same as shrink. Expected-failure test:
   `test_mutated_gate_params_must_not_collapse_stop_distance`.
2. **Lane E zero-cancel floor has three bypasses** (all repro'd
   through real BodyD/governor, delayed 1.5 s pre-cancel stream
   resumes `MOVING`):
   a. **Cancel not via bridge zero**: governor/dashboard `hold`
      leaves `_zero_raw_floor=None`; delayed stream learns −1.48 s
      and resumes. Floor must arm on any resumable stop the bridge
      can observe, or the claim must be scoped to bridge zeros only
      in every doc that repeats it.
   b. **Future-stamped zero** (+3 s): reject-hold stops the dog but
      floor stays unarmed; delayed stream resumes.
   c. **Stale-but-in-window zero stamp** (stamp 10.6, arrives 11.0):
      floor=10.6, delayed moves stamped 10.7+ (generated before the
      cancel arrived) cross it and resume. Floor should be
      `max(stamp, now+offset)` as the unstamped path already does.
   Residual semantics, pinned not hidden: the floor is not a latch —
   a publisher that keeps generating post-cancel stamps crosses it
   and resumes (by design for legit step-back). Zero ≠ ESTOP; say so
   wherever "cancel" is described.
3. **Lane D B1+B2 severity stands, B2 is worse than "alerts
   forever"**: no production caller exists (reviewer grep pin:
   `PerceptionPolicy`/`YoloHarness` referenced only in
   `perception.py`/`__init__.py`/tests/bench), and at ≤~0.67 fps
   effective a close person gets `alert` at scale **0.4** forever —
   creep at 0.24 m/s toward them, never stop, if wired as-is.
   B1 (wire watchdog + latest-1 mailbox) and B2 (confirm horizon)
   must land together; wiring B1 alone ships B2.

### P2 — replay / robustness / harness-validity class

4. **Seen-set eviction is cheap**: 8192 wrong-frame junk
   presentations took **0.093 s** (no presentation rate limit;
   alerts cap at 200), then the evicted future stamp replayed fresh
   and drove. Lane E disclosed the residual; "raising attack cost
   to 8192+" overstates it — cost is ~0.1 s of junk. Evicted *old
   accepted* stamps still fail the watermark (held, pinned).
5. **Stamp-representation replay**: `Twist(stamp={"sec":13,...})`
   is not remembered (only dict packets parse that form); same
   stamp as float later forwards (FakeBody-isolated). Dict packet
   `stamp=None` + `header.stamp` is ignored by both extraction and
   `from_dict`, so under `require_stamp=True` the header stamp is
   never remembered and replays. Governor posture masked motion in
   the full-stack probe; bridge guard itself is bypassed.
6. **Lane B margin censor claim is wrong**: margin =
   centre-distance − 0.30 ≥ **−0.30** by geometry, so the
   `margin < −0.35` deep-collision break/censor can never trigger
   (dead code; end reasons confirm: no deep_collision in 5000).
   "Low percentiles are floor values" is true only of the −0.30
   geometric floor. Also collision = centre-disc contact: cluster
   points extend ±0.10 m and no person radius is added, so
   `collision` understates point-overlap contact; sampled at 50 ms
   ticks (≤0.03 m inter-tick travel can dip below sampled min).
   Fractions stand as defined; definitions must travel with them.
7. **Lane B validation holes**: `frame_phase_s=NaN/-5`,
   `max_t_s=NaN/-1`, and unknown keys (typo → silent default
   experiment) all run; `runs=41` silently runs 40. Worst:
   `voxel_hz=1e9` **OOM-killed the reviewer probe process**
   (deliveries explosion) — bound `voxel_hz`/`max_t_s` before
   adding a regression test for it. Do not rerun that probe.
8. **Ack failure flood is quadratic after cap spent**: wrong acks
   append to `_ack_failures` and rescan it; 1000/2000/4000 failures
   = 0.10/0.35/1.71 s, list unbounded in-window (20k probe killed
   after >20 s). In-process/transport-absent today, but the rate
   limiter is itself the DoS surface once the cap is spent.
9. **Lane D B3 wider than reported**: dict, `bytearray`, set, and
   `range` backends all read as clear (`[]`); bytes/str/None/int
   already raise (Lane D's "bytes-like" is imprecise — bytes is
   refused). B4 `simulate_approach(dt=0)` hang re-verified
   (timeout exit 124; also `max_t=NaN/-1` silently "timeout").
   B5 held-stop re-arm re-verified; availability-only, lowest.

### P3 — validation strictness / doc accuracy

10. **Evil-type verdicts** (in-process trust boundary, low):
    `float` subclass scale overriding `__rmul__` passes validation
    then emits `Move(99,99,0.8)`; hostile `__repr__`/`__format__`
    on action/scale/nearest/stop_dist crashes `tick` *after*
    StopMove/IDLE (safety held, exception escapes). Exact-type
    check or `float()` coercion + repr-free alert closes both.
    Evil-float latency likewise defeats shrink validation.
11. **Lane F planning rule misreads its own table**: "schedule on
    high-bar75 … full-duty sun patrol only supported ≤~25 °C" —
    table duty at 25 °C/800 W/m² high-bar75 is **0.46**; full duty
    needs ambient ≤ 75−50−14 = **11 °C** (high) — 25 °C is the
    *centre*-bar75 ceiling (75−42−8). Lane report repeats it.
    Also solar coupling is internally inconsistent: net solar heat
    centre 6.7 W added as heat would give SoC ≈94 °C at 30 °C/8 W
    via the model's own `(P/8)^0.7`, vs table 80.0 °C with the
    additive +8 °C `delta_solar`. One of the two solar numbers is
    not describing the same enclosure; bench must settle which.
12. **Lane C source-family slip**: §0 says DeepWiki is derivative,
    not counted; §5 net and the lane report then widen the voxel
    span to ~5–10 Hz *using* DeepWiki's ~10 Hz. Counted families
    support ~5–7 Hz. Similarly §7.1 "multi-family" AES upgrade must
    not be read as retrieval-path corroboration — go2_ros2_sdk and
    Cyberwave delegate fetch to legion's CLI (doc caveats this;
    ledger wording must keep the caveat). 78 Research Lab device
    scope (Go2 vs G1-origin) is not stated where 1.2 relies on it;
    EDU-scoped manual (2.1) is applied to Air without an Air source.
    "Anyone with bound-account credentials can fetch LAN control"
    also needs LAN reachability + serial — minor overstatement.
13. **Lane D queue claim needs the depth qualifier everywhere**:
    "latest/drop-oldest" bounds age only at depth 1. Reviewer probe
    (15 fps, 167 ms service, n=600): depth 1 age p95 230 ms/blind
    0.17 s; depth 2 p95 297/max 481; depth 4 max 815 ms, 4 stale,
    blind 16.3 s. `percentile`/`summarize`/`StageSpec` raise
    `OverflowError`, not `ValueError`, on huge ints.
14. **Lane F ops tests are string-presence and evadable**: card
    regex only matches exact `class="card"` (a `card wide` tile
    escapes the MOCK check); `disabled` substring matches
    `data-disabled`; network regex misses `window['fet'+'ch']`,
    `import()`, `Image` beacons, protocol-relative/single-quoted
    external resources; systemd parser doesn't forbid
    `ExecStartPre/Post` (reviewer pin adds that; currently held);
    BOM test accepts any non-`OK` stale flag; thermal spot-check
    covers 3 of 30 cells and no duty/bank cells — which is how
    item 11 slipped through. Floor is real today; tests pin text,
    not behaviour.

## Held under attack (plain pins in reviewer file)

- Lane A: scale nextafter(1)/nextafter(0−) rejected, bytes/case/
  whitespace actions rejected, dict verdict rejected, −0.0 scale
  safe (yaw unscaled, known); shrink latency bool/str/None/NaN/
  inf/negative/huge-int → inf, 1e308+1e308 → inf. Ack cap:
  failures during lockout in either domain never renew or add
  grants; total granted ≤ cap. Mixed-domain expiry (far-future sim
  ack clears mono lockout) pinned as **trust-boundary residual** —
  whoever controls `now` controls expiry; transport must own it.
- Lane E: offset bound |offset| ≤ 2.25 across sender ±2 walks;
  evicted old accepted stamp still watermark-dropped.
- Lane B: Wilson math exact (506/5000 → [0.0931, 0.1099]);
  pooled-vs-stratified overall CI difference is negligible
  ([0.0931,0.1099] vs approx [0.0932,0.1092] on report fractions);
  audit-stub equivalence held on 4 scenarios (gradual/popin/
  coherent-partial/HELD) comparing all result fields, broader than
  Lane B's single-scenario pin; worker invariance held at 8 runs
  (1 vs 2 workers). Censoring/confounds are disclosed in Lane B;
  reviewer adds only items 6–7 and the unittest-discovery miss.
- Lane D: B1 unwired confirmed; latest-1 vs FIFO direction and
  blind-time framing held; watchdog timing held.
- Lane C: retrieval-delegation caveat, sport-unfiltered-is-
  inference, and forced-update-UNKNOWN labelling all present and
  consistent; no internal claim found that upgrades them in the
  research doc itself (ledger must not).
- Lane F: all 30 SoC table cells, full duty table, bank-case and
  cold-runtime arithmetic recomputed — **0 mismatches**; dashboard/
  systemd floor held under stronger reviewer pins (card-like divs,
  no ExecStartPre/Post/EnvironmentFile).

## Fix queue summary for closing lane

P1: (1) validate gate params in stop_distance/evaluate;
(2) arm cancel floor on all resumable stops + arrival-estimate
floor; (3) perception wiring only with B2 fix + watchdog + latest-1.
P2: (4) presentation rate limit / seen-set policy; (5) stamp
representation normalisation; (6) fix margin-censor doc/code +
collision definition travelling with fractions; (7) MC input
bounds (voxel_hz first) + unknown-key rejection; (8) bounded ack
failure storage; (9) backend type allowlist + dt/max_t validation.
P3: (10) exact-type/coercion at egress; (11) thermal planning
sentence + solar coupling; (12) voxel span / AES ledger wording;
(13) queue-depth qualifier + OverflowError; (14) ops test hardening.
Plus: make Lane B tests run under the closing suite command.

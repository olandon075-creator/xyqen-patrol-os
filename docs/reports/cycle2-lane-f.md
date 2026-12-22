# Deep Cycle 2 Lane F — route envelope + audit truncation/growth

SIM-ONLY / ESTIMATE throughout. No governor/monte_carlo edits, caps
untouched (0.6/0.8), shrink not weakened, no commit. New files:
`tools/route_envelope.py`, `tools/test_route_envelope.py` (7 tests),
`patrol_os/audit_checkpoint.py` (standalone stdlib),
`test_cycle2_audit.py` (11 tests). All 18 pass (direct run; pytest
not installed in this env), 0.96 s total.

## 1. Route-completion operating envelope

Setup: real Governor + RouteFollower + monte_carlo TrueBody. Fence
(-1,-1)-(3,3); square route centred (1,1), inset = route-to-fence
distance; tags at dock + NE corner; start at dock (0,0) unless noted.
Nuisance fixed: yaw drift 0.02, command latency 0.10 s, true brake
1.0, no drops/bursts/wrong-pose, drift reported oracle (factor 1.0)
unless noted. **3,440 runs, 20 reps/cell, 116 s wall** (main grid
120 cells + spacing 15 + drift-sign/report 12 + tags-off 4 +
cap-cruise route-start 12 + adversarial 9). Fractions are conditional
on all of the above; Wilson 95% on 20/20 is [0.84, 1.00], on 0/20
[0.00, 0.16] — read 1.00 as "≥~0.84", not certainty. Full per-cell
distributions (excursion/drift/sim-seconds p50/p95/max, edge p5) are
emitted by the tool JSON; headline cells below.

Analytic floor (verified == `Governor.geofence_shrink_m` in test):
completion needs **inset > reported_drift + 0.40 + 0.51·cruise +
cruise²** (gate placeholders sensor 0.30/command 0.21/brake 0.5,
CLAIMED unmeasured). Drift-0 floor: cruise 0.15→0.50 m, 0.25→0.59,
0.35→0.70, 0.45→0.83, 0.60→1.07. The sweep is a cliff at that floor,
not a gradient — cells are ~all-complete or ~all-HELD:

| inset | cruise | drift 0 / .05 / .10 / .20 completion |
|---|---|---|
| 0.4–0.6 | any ≤0.6 | 0.00 everywhere (HELD 1.00, excursion 0) |
| 0.8 | 0.15 | 1.00 / 1.00 / 1.00 / 0.00 |
| 0.8 | 0.25 | 1.00 / 1.00 / 0.00 / 0.00 |
| 0.8 | 0.35 | 0.05 / 0.00 / 0.00 / 0.00 |
| 1.0 | 0.25 | 1.00 / 1.00 / 1.00 / 0.55 |
| 1.0 | 0.35 | 1.00 / 1.00 / 1.00 / 0.00 |
| 1.0 | 0.45 | 1.00 / 0.80 / 0.00 / 0.00 |
| 1.2 | 0.45 | 1.00 / 1.00 / 1.00 / 1.00 |
| 1.4 | 0.45 | 1.00 across |

**Dock confound found:** cruise 0.60 completed 0.00 at *every* inset
from the dock — dock (0,0) sits 1.0 m from the fence, inside the
1.07 m shrink at cap, so the governor HELDs before leaving dock.
Route-start control: 0.60 completes 1.00 at inset ≥1.2 (drift ≤0.10),
0.00 at ≤1.0. Operating rule: **dock and every route point must clear
shrink(cruise, drift)**, or cruise must ramp up only after leaving
the dock shrink zone (not implemented; follower cruise is constant).

**Envelope where completion recovers (sim):** inset ≥1.2 m with
cruise ≤0.45, or inset 1.0 m with cruise ≤0.35 and drift_rate ≤0.10,
or inset 0.8 m with cruise ≤0.25 and drift ≤0.05. On a 4 m fence,
inset 1.2 leaves a 1.6 m square route — the shrink eats most of a
small yard; fence size, not just inset, is the real constraint.
Sim time (completed, p50): inset 1.0/cruise 0.35 ≈33 s, 1.2/0.45
≈27 s, 0.8/0.15 ≈71 s (route lengths differ; not like-for-like).

**Spacing:** no completion effect at the three operating points
tested (all 1.00, spacing 0.25–4.0 m); only time: spacing 0.25 costs
~+40–58% sim time vs 2.0 m (follower `arrive_m=0.25` + per-waypoint
slowdown `vx ≤ dist/2`). Spacing ≥1 m is free; dense waypoints buy
nothing in this sim (no obstacles modelled).

**Drift sign/report (inset 1.0, cruise 0.35):** positive drift
(est overshoots) is availability-hostile but excursion-safe;
under-reporting it (factor 0/0.5) *raised* completion (drift 0.20:
0.00 oracle → 1.00 under-reported) — that is trading safety margin
for availability, not a free win. Negative drift (true overshoots
est) is the excursion direction: −0.10 → 0.10–0.90 completion by
report factor, −0.20 → 0.00. Tags off (drift 0.10): inset 0.8/0.25
collapses 1.00→0.00; ≥1.0 unaffected in these cells.

**Excursion:** 0.00 in every main/spacing/tags-off cell (HELD fires
before true-pose fence crossing; availability fails first). Only the
adversarial hunt (route start, report factor 0, drift −0.30) produced
excursion: inset 0.8/cruise 0.45 → 10% any, max 0.236 m; inset
1.0/0.45 → 10% any, max 0.041 m, and it *completed* 1.00 (silent
excursion). Non-monotonic in drift (tag resets/follower geometry) —
do not interpolate. Excursion safety rests on reported drift being
honest; a −30%-drift + zero-report estimator defeats the shrink.

Limits: no obstacles, no wrong initial pose, no bursts/drops (Cycle 1
MC had all three — that, plus boundary inset 0.4, is why its
completion was 21.7%; this sweep isolates the operating point).
True brake/latency/drift on the Air remain UNKNOWN (T5/T7/T10).

## 2. Audit truncation + growth hardening

`patrol_os/audit_checkpoint.py`, standalone, not wired into governor.

- **Checkpoint:** `{count, head, timestamp, prev_checkpoint[, hmac]}`
  persisted outside the audit store, atomic write 0600 + dir fsync.
  `verify_against_checkpoint` detects trailing truncation, rollback
  to an earlier valid prefix, same-length rewrite, internal tamper;
  growth past the checkpoint is allowed. Refuses to checkpoint a
  broken chain. Hash format byte-identical to `AuditLog` (tested).
- **HMAC optional:** key file must be 0600 (loader refuses looser),
  `generate_key` is O_EXCL 0600, ≥16 bytes. Without HMAC an attacker
  rewriting both files wins; with HMAC they also need the key; root
  on-host still wins — off-host copy is the real fix, out of scope.
- **Growth:** governor audits intent+cmd per 20 Hz tick ≈40 entries/s
  ≈**3.46M entries/day**, ~151–164 B/entry JSON ⇒ ~0.5 GB/day
  in-memory list + SQLite, unbounded. `AuditGrowthGuard`: hard
  `max_entries` cap, identical (kind,detail) coalescing in a 1 s
  window (critical kinds capped at 50/window, never coalesced to
  zero), eviction oldest-non-critical first, loss counted in
  `dropped`/`coalesced` (never silent), `append()` no I/O, never
  raises. Measured: 1 min straight leg (2,400 entries, identical
  rounded detail) → 2 stored, 2,398 coalesced. Spam test: 20,000
  identical rejects bounded at cap; estop survives 5,000-entry
  distinct flood. Rotation: `segment_manifest` chains segments via
  prev_head/head (+optional HMAC) so pruned segments stay anchored;
  truncated segment detected.
- **Never blocks a stop:** guard append is in-memory only; checkpoint
  /rotation I/O must live off the tick/stop path (below).

### Exact governor integration patch (documented, NOT applied)

```diff
# patrol_os/governor.py
+from .audit_checkpoint import (AuditGrowthGuard, make_checkpoint,
+                               verify_against_checkpoint,
+                               write_checkpoint, read_checkpoint, load_key)
 class AuditLog:
-    def __init__(self, db_path=None):
+    def __init__(self, db_path=None, checkpoint_path=None,
+                 key_path=None, checkpoint_every=1000,
+                 max_entries=20000):
         self.entries = []; self._last = "GENESIS"; self._db = None
         self.db_error = None
+        self.checkpoint_path = checkpoint_path
+        self.checkpoint_every = max(1, checkpoint_every)
+        self.checkpoint_error = None
+        self._key = load_key(key_path) if key_path else None
+        self._since_checkpoint = 0
+        self._guard = AuditGrowthGuard(max_entries=max_entries)
         ...
     def add(self, t, kind, detail):
         h = ...  # unchanged hash/append/SQLite block
+        self._guard.append(t, kind, detail)   # bound + coalesce stats
+        self._since_checkpoint += 1
+        if (self.checkpoint_path
+                and self._since_checkpoint >= self.checkpoint_every):
+            self._since_checkpoint = 0
+            try:  # audit I/O must never block a stop: swallow + record
+                write_checkpoint(
+                    make_checkpoint(self.entries, key=self._key,
+                                    now=t), self.checkpoint_path)
+            except Exception as e:
+                self.checkpoint_error = f"{type(e).__name__}: {e}"
         return h
+    def verify_against_checkpoint_file(self):
+        if not self.checkpoint_path: return self.verify_chain(), "no ckpt"
+        return verify_against_checkpoint(
+            self.entries, read_checkpoint(self.checkpoint_path),
+            key=self._key)
```
Plus, outside governor: bodyd shutdown + hourly job call
`write_checkpoint(...)` and rotate segments when
`guard.should_rotate()` (drain → segment file + manifest → prune
SQLite rows older than the last two manifests); startup verifies
checkpoint before accepting motion and HELDs on mismatch. Checkpoint
file on a different filesystem/dir than the audit DB, 0600, key
0600 separate. Cadence trade-off: `checkpoint_every=1000` at
40 entries/s ⇒ ≤25 s of tail can be truncated undetected; with
coalescing, far less. Note `make_checkpoint` is O(n) over entries —
at 3.46M/day that itself needs the rotation/pruning above, or an
incremental head (entries already carry hashes; checkpoint from
`(len, last_hash)` after a one-time full verify at startup).

## Claims impact (for coordinator)
- PROVEN (sim): completion cliff at inset = shrink(cruise, drift);
  envelope above; dock-in-shrink HELDs cap cruise; spacing ≥1 m
  free, 0.25 m costs ~+40–58% time; excursion 0 except extreme
  negative-drift + zero-report (max 0.236 m, silent completion).
- PROVEN (code): checkpoint detects truncation/rollback/rewrite
  (chain alone demonstrably misses truncation); HMAC + 0600 key;
  growth guard bounds spam, preserves critical, counted loss.
- UNKNOWN unchanged: real drift/latency/brake; audit integration
  not applied; off-host checkpoint copy not designed.

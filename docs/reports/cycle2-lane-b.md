# Deep Cycle 2 Lane B — ROS2/Nav2 boundary replay + hardening

Scope owned: `patrol_os/nav2_bridge.py`, `test_cycle2_nav2.py`, this
report. No other files edited, no commit. Governor untouched: sole
egress, caps 0.6/0.8 unchanged. SIM-ONLY when rclpy absent preserved
(verified: `rclpy available = False`). No network/spending/motion
claims; mock/sim only, nothing proven on a real Air.

## Pre-fix probe (confirmed, not hypothesised)

- Replay after zero moved again: move stamp 10.0 → zero stamp 10.1 →
  replayed move stamp 10.0 at t=10.2 was accepted, `Move(0.4)` emitted.
- Duplicate stamp refreshed heartbeat indefinitely: same stamp 0.0
  replayed every 90 ms accepted 6/6, Move each time.
- Zero velocity emitted `Move(0,0,0)`, never `StopMove` (real-Air
  Move(0) halt semantics are UNKNOWN per CLAIMS).
- Dict `{"linear": {"x": True}, "angular": {"z": "0.2"}}` drove at
  the 0.6 cap (float() coercion of bool/str).
- TwistStamped dict (header + nested twist) parsed as zero velocity;
  frame_id/covariance/extra axes silently ignored.
- `now=NaN` unstamped was "accepted", poisoned `last_cmd_t=NaN`.
- 500-packet burst at one instant: 500 bridge alerts, 501 governor
  audit entries (unbounded growth; Move itself was 20 Hz-gated to 1).
- `stale_s=NaN` config accepted a stamp 100 s old.

## Fixes (bridge only, all fail-closed)

1. **Stamp monotonicity / replay**: stamped nonzero cmd_vel must have
   stamp strictly greater than the watermark (highest forwarded or
   zeroed stamp). Duplicate/out-of-order/replayed stamps are dropped
   with no heartbeat/intent refresh and no stop — the newer command
   (possibly a zero/cancel) already decided, and a replay loop
   starves heartbeat so the governor stops at 300 ms. Zero bypasses
   replay/rate/blocked checks (stopping is never filtered) and raises
   the watermark. Human `reset()` is the only watermark recovery
   (documented: reset reopens old stamps, governor ack still separate).
2. **Zero semantics**: speed ≤0.01 m/s and |yaw| ≤0.01 rad/s deadband
   → governor `hold` (prompt StopMove, intent cleared, resumable
   without stand/ack), never Move(0). Stall watchdog no longer
   graded-sits after an intentional zero; silence after a nonzero
   command still graded-stops (cancel-by-silence). Repeated zeros
   coalesced.
3. **Frame/covariance/axes**: `frame_id` must be `""`/`base_link`/
   `base_footprint` (configurable `allowed_frames`); map/odom/camera
   frames rejected with stop. TwistStamped and
   TwistWithCovarianceStamped dict shapes parsed (header
   sec/nanosec stamp enforced). Covariance must be 36 finite numbers,
   non-negative diagonal, vx/vy/vyaw variance ≤1.0 (policy threshold,
   not measured; all-zero = ROS unknown, accepted). Non-zero
   linear.z/angular.x/angular.y rejected. Dict numbers strict
   (bool/str/None/list shapes reject, no crash).
4. **Clock**: non-finite/bool/str `now` rejected, state unpoisoned.
   Host clock jumping backwards >50 ms holds the dog, rejects nonzero
   until clock returns or human reset. Staleness/future boundaries
   inclusive (age exactly 0.5 s, stamp exactly +0.05 s pass; epsilon
   beyond rejects; 1e-9 float guard). Constant sender skew within
   tolerance works; beyond it fails closed every packet.
5. **Burst flood**: nonzero forwards rate-limited (default 50 Hz,
   `min_cmd_interval_s`; zero exempt), rejection stops coalesced
   (100 ms), alerts capped at 200 with `alerts_dropped` counter.
   1000-packet bursts: 1 forward, bounded audit (<20 entries).
6. **Config validation**: stale/stall/rate must be finite positive,
   token non-empty str, body must expose submit/heartbeat/tick.
7. **Thread safety**: one RLock around on_cmd_vel/watchdog/reset/tick;
   concurrent duplicate-stamp hammer (8×50) forwards exactly once.
   Exploding body (submit/tick/state raise) fails closed, no crash.
   Caller mutating a Twist after submit cannot rewrite the request.
8. **`require_stamp=True`** option rejects unstamped nonzero (zero
   still stops). Default False for sim/back-compat only.

No goal/cancel API exists in the bridge — confirmed by inspection.
Nav2 cancel must arrive as zero cmd_vel (tested, incl. in-flight
pre-cancel move arriving after the zero) or silence (stall watchdog,
tested). A future action-server wrapper must preserve that mapping.

## Tests

`test_cycle2_nav2.py`: **35 new tests** — replay/ordering (7), clock
(6), zero semantics (4), frame/covariance/axes (4), flood/config (6),
concurrency/failure (4), deterministic replay harness (4). Harness
records a TwistStamped session (incl. cancel + in-flight old move),
JSON round-trips it, replays through bridge+governor: identical
command sequence across runs, all-stale at +1000 s wall time (no
Move), second pass into same bridge produces no new Move.

Results (2026-12-20 evening EST):
- `test_cycle2_nav2 + test_nav2_bridge`: **46/46 OK** (35 new + 11 existing)
- `+ test_adversarial_governor + test_faults_v1`: **102/102 OK**
- Full root suite at that moment: 276 tests, 2 failures + 4 expected
  failures — both failures in other lanes' in-flight files
  (`test_cycle2_voxel`, `test_legacy_hardening` perception), none
  nav2-related; tree was being edited concurrently by other lanes.

## Residuals / honest limits

- **Unstamped replay** (default `require_stamp=False`) and
  **rewritten-fresh-stamp replay** are indistinguishable from live
  Nav2 at the bridge; pinned by test so the limitation is explicit.
  The future real ROS2 node MUST use TwistStamped +
  `require_stamp=True`; governor dead-man/geofence/heartbeat remain
  the backstop either way. Bridge token is not authentication
  against a local publisher — DDS/LAN exposure stays forbidden
  (ROS2-INTEGRATION.md).
- **Governor clock-back gap** (cross-lane, not fixed here): after a
  host clock correction backwards + bridge reset, bridge forwards
  but governor's 20 Hz gate compares against pre-jump
  `_last_move_t` and emits no Move until wall time catches up.
  Fail-closed (stopped), availability-only; pinned by test.
- One invalid/stale/wrong-frame packet graded-stops (sit/damp in
  ~2.6 s, stand required to resume) — pre-existing semantics, kept
  fail-closed; zero/hold is the gentle path.
- Deadband 0.01, covariance variance ceiling 1.0, rate limit 50 Hz,
  future tolerance 0.05 s are policy choices, not measurements.
  Nav2 controllers above 50 Hz will have excess cmd_vel dropped
  (governor emits 20 Hz regardless).
- Bridge lock is held during body submit/tick; a hung body would
  delay a concurrent zero. Body is the local governor today; keep
  it that way.
- Soft-disagreement detection now compares the governor's last alert
  (BodyD exposes only the last 10); identical repeated alerts at the
  same timestamp could still be missed. Hard-state latch unaffected.

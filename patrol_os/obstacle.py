"""Obstacle gate on VOXEL points (not raw cloud — Claude correction).

WebRTC forwards a compressed voxel map, not rt/utlidar/cloud raw points.
Gate: front corridor |y|<=half_width, x>0, height band. Stop distance is
latency-parameterized: base + v*(sensor+command latency) + v^2/(2*brake).

Cycle 1 closing placeholders (CLAIMED, UNTESTED on a real Air; synthetic
voxel data only): sensor 0.30 s (5 Hz walking voxel period + pipeline),
command 0.21 s (gait delay ~0.15 + tick <=0.05 + RTT ~0.01; Lane D's
0.20 rounded that sum down), brake 0.5 m/s^2 -- the source-worst end of
the claimed 0.5-1.0 m/s^2 range, chosen over raising base margin to
0.40 m because the same brake value also feeds the geofence stopping
term, so slack lands in both. Base margin stays 0.30 m. Stop distance
at the 0.6 m/s cap: 0.966 m (was 0.66 m). Replace with T4/T7 measured
p95 values before any hardware reliance. Slack is relative to Lane
D's point estimates (cmd 0.20 / brake 0.6: ~0.066 m at cap pop-in);
if the new placeholders are exactly true, margin is zero by
construction, and sensor 0.30 allows zero dropped frames at 5 Hz.

Deep Cycle 2 Lane A: fresh-but-empty / ghosting mitigation. The Cycle 1
#1 residual risk is a frame that is FRESH (passes the governor's 500 ms
staleness rule) but EMPTY or collapsed (false clear), plus the claimed
ghosting report (obstacles >0.3 m taking 1-3 s to appear, <0.3 m never
clearing; single source, UNVERIFIED on this Air). The gate is now
stateful across frames:

- Frame dedupe: the governor re-evaluates the same voxel list at 20 Hz
  between claimed 5-7 Hz voxel updates and passes no timestamp, so
  evaluate() calls are NOT frames. A frame is new only when the points
  object identity or its content fingerprint changes (the governor
  copies the list on every update_voxels, so each delivered frame has
  a fresh identity). Counters/memory advance per frame, never per tick.
- Density-collapse detection: valid-point count vs a slowly-decaying
  baseline. A frame far below baseline is suspect (dropout), not
  "clear". An always-empty stream (open space / sim) has a near-zero
  baseline and is never flagged -- empty is only suspicious relative
  to a scene that used to be dense.
- Occupancy memory with decay: near points are remembered (0.1 m
  cells, body frame, TTL in frames). Memory is a fallback for missing
  data -- it overrides when the corridor obstacle vanishes, the
  frame collapses/degrades, or the nearest jumps implausibly far.
  Cycle 2 closing (reviewer R2): a coherent frame showing only far
  points is NOT trusted at once when a near obstacle is remembered:
  "near points dropped, far scene intact" (partial dropout) is
  indistinguishable from one-frame recession, so both go through
  clear-confirmation. Recession must repeat, not teleport once.
- Clear-confirmation hysteresis (Cycle 3 Lane D policy): a
  vanished/jumped near obstacle needs `clear_confirm_frames`
  consecutive coherent, DENSITY-CONSISTENT (>= clear_density_ratio
  of pre-frame baseline), non-frozen frames (absent or far) before
  clear. Coherent-but-thinner vanish (wall points gone, background
  intact) or frozen repeats latch bounded creep (stop if memory
  <= base margin), never full speed, until density-consistent
  confirmation, operator ack + coherent confirmation, or the
  bounded decay bound. Collapsed/degraded frames never confirm.
- Time-based clear-confirmation (Deep Cycle 4 Lane A): density
  consistency does not cover a vanish whose points are <10% of the
  scene (or are replaced by other points): 3 frames is only 0.3 s
  at 10 Hz, so a short coherent-partial dropout still confirmed a
  false clear. When the caller injects time (`evaluate(...,
  now_s=...)`), clear must ALSO persist `clear_confirm_s`
  (default 3.0 s, ESTIMATE: sweep subset
  dense-scene conditional collision D=0/1/2/3 s = 0.418/0.303/
  0.122/0.058, n=600 paired; 3 s reaches the creep floor and
  matches the claimed 1-3 s ghosting timescale, at +~2.3-2.8 s
  resume delay on the rare sudden-vanish path only) from the first eligible absent/far
  frame, at any voxel rate 3-10 Hz. Backwards clock, a >1.0 s gap
  between counted frames, an invalid clock, or a flicker back to
  occupied/collapsed/degraded/ineligible resets the streak+timer;
  a frozen clock never completes confirmation. Waiting frames
  latch bounded creep/stop and count toward the same bounded
  decay bound, so a broken clock cannot deadlock forever -- decay
  releases at capped slow, never full-speed clear. Operator ack
  arms confirmation but does NOT waive the duration. INTEGRATION
  REQUIREMENT: the governor must pass its `now` as `now_s`; a
  caller that never injects time gets legacy frame-count-only
  confirmation (documented residual, kept so virtual-time sims
  and existing callers do not silently read a wall clock).
- Bounded decay (no forever-deadlock): if frames stay collapsed, the
  memory hold steps down stop/slow -> creep -> memory dropped after
  `memory_hold_frames` + `memory_creep_frames` collapsed frames, but
  a collapsed stream still caps speed (creep) until density recovers.
  It never returns full-speed clear on collapsed data.
- Pop-in margin: a corridor obstacle appearing suddenly inside the
  slow zone (appearance delay) expands the stop distance by
  `popin_factor` for a few frames.
- Ghost (reported obstacle never clearing) is NEVER auto-expired: a
  currently-reported obstacle is indistinguishable from a real wall.
  diagnostics() exposes persistence so an operator can intervene.
  reset() is the explicit-inspection path ONLY. Governor ack/restart
  call operator_ack(), which preserves baseline/memory/collapse
  state (reviewer R1: ack alone proved no inspection, and resetting
  re-armed full speed on a still-collapsed empty stream). Recovery
  after ack needs coherent-density frames, not just the ack.
- Flood bound (reviewer R5): at most MAX_VOXEL_POINTS raw points are
  examined per frame; more is overflow = collapsed (never clear).
  Same-object re-evaluations reuse the parsed frame (cache keyed by
  identity + frame sequence), so 20 Hz governor ticks do not
  re-scan. MAX is an ESTIMATE to tune at T5 (real points/frame on
  this Air UNKNOWN); a legitimate denser map creeps, never clears.
- Malformed frames (None / non-iterable / str / dict) are not empty
  frames and have no identity to dedupe: each evaluate() counts as
  a delivered malformed frame, so bounded decay advances (R9)
  instead of deadlocking forever. Malformed stops during the hold
  stage even with no memory, then creeps, then speed-caps.

Other thresholds are frame counts; at the claimed 5-7 Hz voxel rate
3 frames ~= 0.43-0.60 s, 50 frames ~= 7-10 s. Clear-confirmation
duration is rate-invariant only when `now_s` is injected (above).
Body-frame memory goes
stale as the dog moves; it is short-TTL and the dog is stopped/slowed
while it matters, but it is NOT odometry-compensated (UNKNOWN, T4).
Sim/mock only; no motion claim. Caps live in the governor, untouched.
"""
import math

MAX_VOXEL_POINTS = 20000  # ESTIMATE flood cap, tune at T5; see docstring
# Max gap between counted clear-confirmation frames (Cycle 4): a
# longer silence means persistence was unobserved (stream pause /
# clock jump), so the streak restarts. 1.0 s allows ~2 dropped
# frames at 3 Hz; the governor's 500 ms voxel-staleness stop is
# stricter for motion, this only guards confirmation credit.
CLEAR_MAX_GAP_S = 1.0


def _is_num(v):
    # Bounded magnitude: math.isfinite(10**400) raises OverflowError.
    return (isinstance(v, (int, float)) and not isinstance(v, bool)
            and (not isinstance(v, int) or abs(v) <= 10 ** 15))


def nearest_corridor_voxel(points, half_width=0.35, max_range=5.0,
                           min_z=-0.2, max_z=1.2, direction=(1.0, 0.0)):
    """Nearest voxel in the corridor along `direction` (unit-ish xy).

    direction=None means omni-directional (rotating in place).
    Default (1,0) is the original front corridor. Cycle 1 Lane A:
    the gate used to look only forward, so reversing/strafing into a
    wall behind/beside the dog was 'clear'."""
    if direction is None:
        ux = uy = None
    else:
        norm = math.hypot(direction[0], direction[1])
        if not math.isfinite(norm) or norm == 0:
            ux, uy = 1.0, 0.0
        else:
            ux, uy = direction[0] / norm, direction[1] / norm
    best = None
    for p in points or []:
        try: x, y, z = float(p[0]), float(p[1]), float(p[2])
        except (TypeError, ValueError, IndexError, KeyError,
                OverflowError): continue
        if not (math.isfinite(x) and math.isfinite(y)
                and math.isfinite(z)):
            continue
        if not (min_z <= z <= max_z):
            continue
        if ux is not None:
            longitudinal = x * ux + y * uy
            lateral = -x * uy + y * ux
            if longitudinal <= 0.05 or abs(lateral) > half_width:
                continue
        r = math.hypot(x, y)
        if r <= max_range and (best is None or r < best): best = r
    return best

def _safe_len(points):
    try:
        return len(points)
    except TypeError:
        return None


def _valid_points(points):
    """Materialize finite in-band points, bounded.

    Returns (valid, malformed, overflow). A malformed container
    (None / non-iterable / str / bytes / dict) is a broken frame,
    not a clear one. More than MAX_VOXEL_POINTS raw points is
    overflow: examination stops at the cap (bounded CPU) and the
    frame ingests as collapsed, never clear."""
    out = []
    if points is None or isinstance(points, (str, bytes, dict)):
        return out, True, False
    try:
        iterator = iter(points)
    except TypeError:
        return out, True, False
    overflow = False
    for i, p in enumerate(iterator):
        if i >= MAX_VOXEL_POINTS:
            overflow = True
            break
        try: x, y, z = float(p[0]), float(p[1]), float(p[2])
        except (TypeError, ValueError, IndexError, KeyError,
                OverflowError): continue
        if (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)
                and -0.2 <= z <= 1.2):
            out.append((x, y, z))
    return out, False, overflow

class ObstacleGate:
    def __init__(self, sensor_latency_s=0.30, command_latency_s=0.21,
                 brake_mps2=0.5, base_margin_m=0.30, slow_factor=2.0,
                 clear_confirm_frames=3, clear_confirm_s=3.0,
                 memory_ttl_frames=25,
                 memory_hold_frames=50, memory_creep_frames=50,
                 collapse_ratio=0.35, coherent_ratio=0.65,
                 clear_density_ratio=0.90,
                 min_baseline_points=8, popin_factor=1.25,
                 popin_hold_frames=3, creep_scale=0.1,
                 collapse_speed_cap_mps=0.15, memory_range_m=2.0):
        # Config abuse must fail closed, not shrink the stop distance:
        # negative latency/brake used to make stop_distance smaller
        # (or negative / ZeroDivision).
        for name, v in (("sensor_latency_s", sensor_latency_s),
                        ("command_latency_s", command_latency_s),
                        ("brake_mps2", brake_mps2),
                        ("base_margin_m", base_margin_m),
                        ("slow_factor", slow_factor),
                        ("collapse_ratio", collapse_ratio),
                        ("coherent_ratio", coherent_ratio),
                        ("clear_density_ratio", clear_density_ratio),
                        ("clear_confirm_s", clear_confirm_s),
                        ("popin_factor", popin_factor),
                        ("creep_scale", creep_scale),
                        ("collapse_speed_cap_mps",
                         collapse_speed_cap_mps),
                        ("memory_range_m", memory_range_m)):
            if not _is_num(v) or not math.isfinite(v):
                raise ValueError(f"{name} must be finite numeric")
        for name, v in (("clear_confirm_frames", clear_confirm_frames),
                        ("memory_ttl_frames", memory_ttl_frames),
                        ("memory_hold_frames", memory_hold_frames),
                        ("memory_creep_frames", memory_creep_frames),
                        ("min_baseline_points", min_baseline_points),
                        ("popin_hold_frames", popin_hold_frames)):
            if not isinstance(v, int) or isinstance(v, bool) or v < 1:
                raise ValueError(f"{name} must be int >= 1")
        # Creep/collapse caps must stay well under the governor's
        # 0.6 m/s cap (reviewer R11): creep_scale=1.0 or
        # collapse_speed_cap_mps=10 silently turned the degraded
        # modes into full speed. Half-cap ceilings, defaults 0.1/0.15.
        # Plausibility bounds (reviewer 5b): sign/finite alone let
        # sensor=command=base=0, brake=1e6 collapse stop distance
        # to ~0. Floors/ceiling are generous vs placeholders
        # (0.30/0.21/0.5/0.30); a faster real brake/latency must be
        # measured and this bound revisited, never silently zero.
        if (sensor_latency_s < 0.05 or command_latency_s < 0.05
                or not 0 < brake_mps2 <= 2.0 or base_margin_m < 0.10
                or slow_factor < 1.0
                or not (0 < collapse_ratio <= coherent_ratio
                        <= clear_density_ratio <= 1.0)
                or popin_factor < 1.0
                or not (0 <= clear_confirm_s <= 30.0)
                or not (0 < creep_scale <= 0.5)
                or not (0 <= collapse_speed_cap_mps <= 0.3)
                or memory_range_m <= 0):
            raise ValueError("obstacle gate params out of safe range")
        self.sensor_latency_s = sensor_latency_s
        self.command_latency_s = command_latency_s
        self.brake_mps2 = brake_mps2
        self.base_margin_m = base_margin_m
        self.slow_factor = slow_factor
        self.clear_confirm_frames = clear_confirm_frames
        self.clear_confirm_s = clear_confirm_s
        self.memory_ttl_frames = memory_ttl_frames
        self.memory_hold_frames = memory_hold_frames
        self.memory_creep_frames = memory_creep_frames
        self.collapse_ratio = collapse_ratio
        self.coherent_ratio = coherent_ratio
        self.clear_density_ratio = clear_density_ratio
        self.min_baseline_points = min_baseline_points
        self.popin_factor = popin_factor
        self.popin_hold_frames = popin_hold_frames
        self.creep_scale = creep_scale
        self.collapse_speed_cap_mps = collapse_speed_cap_mps
        self.memory_range_m = memory_range_m
        # Configured-value capture (reviewer 5d): post-construction
        # mutation may only tighten, never loosen.
        self._cfg = {
            "sensor_latency_s": float(sensor_latency_s),
            "command_latency_s": float(command_latency_s),
            "brake_mps2": float(brake_mps2),
            "base_margin_m": float(base_margin_m),
            "slow_factor": float(slow_factor),
            "clear_confirm_s": float(clear_confirm_s),
            "creep_scale": float(creep_scale),
            "collapse_speed_cap_mps": float(collapse_speed_cap_mps),
            "clear_confirm_frames": clear_confirm_frames,
            "memory_ttl_frames": memory_ttl_frames,
            "memory_hold_frames": memory_hold_frames,
            "memory_creep_frames": memory_creep_frames,
            "min_baseline_points": min_baseline_points,
            "popin_hold_frames": popin_hold_frames}
        self._init_state()

    def _init_state(self):
        self._frame_seq = 0
        self._last_frame_key = None
        self._last_frame_ref = None  # strong ref: id() reuse after
        # the previous list is freed must not fake a same-frame
        self._baseline = 0.0          # decaying scene-density baseline
        self._last_count = 0
        self._collapsed = False       # current frame far below baseline
        self._degraded = False        # between collapse and coherent
        self._malformed = False       # current frame None/non-iterable
        self._overflow = False        # current frame over point cap
        self._frame_cache = None      # parsed same-frame reuse (R5)
        self._collapse_streak = 0
        self._clear_streak = 0
        self._clear_since_s = None   # first timed eligible frame
        self._clear_last_s = None    # last timed counted frame
        # Cycle 3 Lane D gate policy: a remembered near obstacle
        # that vanishes on coherent-but-thinner frames (wall points
        # gone, background intact: 48/65 = 74% density) or on frozen
        # identical repeats must NOT confirm clear in 3 frames --
        # that was the sweep's 0.408 conditional collision mechanism.
        # Clear confirmation now needs density-consistent frames
        # (>= clear_density_ratio of the pre-frame baseline) with
        # non-identical content. Otherwise the vanish latches:
        # bounded creep (never full speed) until density-consistent
        # confirmation, operator ack + coherent confirmation, or
        # the bounded decay bound -- no forever-deadlock.
        self._baseline_before = 0.0
        self._vanish_latched = False
        self._vanish_frames = 0
        # Time-aware decay (Cycle 4 closing, queue #4): when the
        # caller injects time, the frame-counted decay bound must
        # not fire before clear_confirm_s has elapsed since the
        # vanish episode began -- at 50 Hz the 100-frame bound
        # fired at ~2 s, inside the dropout window the 3 s
        # duration was bought to cover. A clock frozen at one
        # timestamp for more than the decay bound is a broken
        # clock, not a fast producer: frame decay still escapes
        # that (no forever-deadlock), tracked via same-timestamp
        # frame counts. Untimed/invalid-clock callers keep the
        # legacy frame-only decay.
        self._vanish_since_s = None
        self._vanish_last_s = None
        self._vanish_same_t_frames = 0
        self._collapse_since_s = None
        self._collapse_last_s = None
        self._collapse_same_t_frames = 0
        self._ack_armed_clear = False
        self._last_counted_clear_key = None
        self._memory = {}             # cell -> [x, y, z, age_frames]
        self._popin_hold = 0
        self._prev_corridor_nearest = None
        self._persistent_near_frames = 0  # ghost indicator (omni <=0.35)
        self._last_omni_nearest = None

    def _reset_clear(self):
        # Streak and timer reset together, always: a stale start
        # time surviving a flicker would let the next absent frame
        # confirm instantly (Cycle 4).
        self._clear_streak = 0
        self._clear_since_s = None
        self._clear_last_s = None
        self._last_counted_clear_key = None

    def _decay_time_ok(self, since_s, same_t_frames, now, now_valid,
                       now_injected):
        """May the frame-counted decay bound fire at this frame?

        Timed caller: only once clear_confirm_s has elapsed since
        the episode began, so a fast producer cannot decay the
        latch inside the duration window (queue #4). Exceptions,
        all documented residuals: no duration configured, untimed
        or invalid clock (legacy frame decay, broken-clock
        escape), backwards clock (episode timing unknowable;
        frame bound still applies), or a clock frozen at one
        timestamp for more than the decay bound (broken clock,
        not a fast stream -- timestamps would advance)."""
        if self.clear_confirm_s <= 0 or not now_injected \
                or not now_valid or since_s is None:
            return True
        if now < since_s:
            return True
        if now - since_s >= self.clear_confirm_s - 1e-9:
            return True
        return same_t_frames > (self.memory_hold_frames
                                + self.memory_creep_frames)

    def _note_episode_time(self, kind, now, now_valid):
        """Track episode start / frozen-clock frames for decay."""
        if not now_valid:
            return
        since = getattr(self, f"_{kind}_since_s")
        last = getattr(self, f"_{kind}_last_s")
        if since is None:
            setattr(self, f"_{kind}_since_s", now)
            setattr(self, f"_{kind}_same_t_frames", 1)
        elif last is not None and now == last:
            setattr(self, f"_{kind}_same_t_frames",
                    getattr(self, f"_{kind}_same_t_frames") + 1)
        else:
            setattr(self, f"_{kind}_same_t_frames", 1)
        setattr(self, f"_{kind}_last_s", now)

    def _clear_episode_time(self, kind):
        setattr(self, f"_{kind}_since_s", None)
        setattr(self, f"_{kind}_last_s", None)
        setattr(self, f"_{kind}_same_t_frames", 0)

    def reset(self):
        """Explicit-inspection reset: forget memory/baseline/streaks.

        ONLY for an operator who has actually inspected the scene /
        sensor. Governor acknowledge()/on_restart() must NOT call
        this (reviewer R1): ack proves connected/not-fallen/latched,
        not inspection, and resetting re-armed full speed on a
        still-collapsed empty stream."""
        self._init_state()

    def operator_ack(self):
        """Governor ack/restart path: preserve all sensor evidence.

        Baseline, occupancy memory, collapse state/streak survive,
        so a still-collapsed or still-ghosted stream stays stopped/
        capped after ack. Recovery requires coherent-density frames
        through clear-confirmation (or bounded decay), never the
        ack alone. Only the clear-confirmation streak restarts, so
        pre-ack absent frames cannot confirm a post-ack clear.
        Ack path for a latched vanish (Cycle 3 Lane D): ack alone
        never clears; it arms confirmation so the NEXT
        clear_confirm_frames coherent absent/far frames (even
        density-thinner, e.g. the obstacle really was removed)
        confirm. Collapsed/degraded frames still never confirm."""
        self._reset_clear()
        if self._vanish_latched:
            self._ack_armed_clear = True
        self._frame_cache = None

    def snapshot(self):
        """Deep-enough state copy for harnesses that clone governors
        (the Cycle 1 BFS clone shared the gate as 'stateless'; it is
        stateful now, so clones must snapshot/restore per branch)."""
        return {
            "frame_seq": self._frame_seq,
            "last_frame_key": self._last_frame_key,
            "last_frame_ref": self._last_frame_ref,
            "baseline": self._baseline,
            "last_count": self._last_count,
            "collapsed": self._collapsed,
            "degraded": self._degraded,
            "malformed": self._malformed,
            "overflow": self._overflow,
            "collapse_streak": self._collapse_streak,
            "clear_streak": self._clear_streak,
            "clear_since_s": self._clear_since_s,
            "clear_last_s": self._clear_last_s,
            "baseline_before": self._baseline_before,
            "vanish_latched": self._vanish_latched,
            "vanish_frames": self._vanish_frames,
            "vanish_since_s": self._vanish_since_s,
            "vanish_last_s": self._vanish_last_s,
            "vanish_same_t_frames": self._vanish_same_t_frames,
            "collapse_since_s": self._collapse_since_s,
            "collapse_last_s": self._collapse_last_s,
            "collapse_same_t_frames": self._collapse_same_t_frames,
            "ack_armed_clear": self._ack_armed_clear,
            "last_counted_clear_key": self._last_counted_clear_key,
            "memory": {k: list(v) for k, v in self._memory.items()},
            "popin_hold": self._popin_hold,
            "prev_corridor_nearest": self._prev_corridor_nearest,
            "persistent_near_frames": self._persistent_near_frames,
            "last_omni_nearest": self._last_omni_nearest,
        }

    def restore(self, snap):
        self._frame_seq = snap["frame_seq"]
        self._last_frame_key = snap["last_frame_key"]
        self._last_frame_ref = snap["last_frame_ref"]
        self._baseline = snap["baseline"]
        self._last_count = snap["last_count"]
        self._collapsed = snap["collapsed"]
        self._degraded = snap["degraded"]
        self._malformed = snap.get("malformed", False)
        self._overflow = snap.get("overflow", False)
        self._frame_cache = None  # parsed-frame cache never survives
        self._collapse_streak = snap["collapse_streak"]
        self._clear_streak = snap["clear_streak"]
        self._clear_since_s = snap.get("clear_since_s")
        self._clear_last_s = snap.get("clear_last_s")
        self._baseline_before = snap.get("baseline_before", 0.0)
        self._vanish_latched = snap.get("vanish_latched", False)
        self._vanish_frames = snap.get("vanish_frames", 0)
        self._vanish_since_s = snap.get("vanish_since_s")
        self._vanish_last_s = snap.get("vanish_last_s")
        self._vanish_same_t_frames = snap.get(
            "vanish_same_t_frames", 0)
        self._collapse_since_s = snap.get("collapse_since_s")
        self._collapse_last_s = snap.get("collapse_last_s")
        self._collapse_same_t_frames = snap.get(
            "collapse_same_t_frames", 0)
        self._ack_armed_clear = snap.get("ack_armed_clear", False)
        self._last_counted_clear_key = snap.get(
            "last_counted_clear_key")
        self._memory = {k: list(v) for k, v in snap["memory"].items()}
        self._popin_hold = snap["popin_hold"]
        self._prev_corridor_nearest = snap["prev_corridor_nearest"]
        self._persistent_near_frames = snap["persistent_near_frames"]
        self._last_omni_nearest = snap["last_omni_nearest"]

    def diagnostics(self):
        mem_omni = nearest_corridor_voxel(
            [(v[0], v[1], v[2]) for v in self._memory.values()],
            direction=None)
        return {
            "frames": self._frame_seq,
            "baseline_points": round(self._baseline, 1),
            "last_count": self._last_count,
            "collapsed": self._collapsed,
            "degraded": self._degraded,
            "malformed": self._malformed,
            "overflow": self._overflow,
            "max_voxel_points": MAX_VOXEL_POINTS,
            "collapse_streak": self._collapse_streak,
            "clear_streak": self._clear_streak,
            "clear_confirm_s": self.clear_confirm_s,
            "clear_since_s": self._clear_since_s,
            "clear_last_s": self._clear_last_s,
            "vanish_latched": self._vanish_latched,
            "vanish_frames": self._vanish_frames,
            "vanish_since_s": self._vanish_since_s,
            "collapse_since_s": self._collapse_since_s,
            "ack_armed_clear": self._ack_armed_clear,
            "memory_cells": len(self._memory),
            "memory_nearest_m": mem_omni,
            "popin_hold": self._popin_hold,
            "persistent_near_frames": self._persistent_near_frames,
            "last_omni_nearest_m": self._last_omni_nearest,
        }

    def _params_valid(self):
        # Attributes are mutable post-construction (Cycle 5 reviewer
        # P1): a mutated negative/NaN latency, brake or base margin
        # collapsed stop_distance and cleared motion into a cluster,
        # even though geofence shrink already validated latency.
        # Exact-type check also refuses evil float subclasses whose
        # arithmetic could lie (reviewer P3). Invalid = fail closed.
        vals = []
        for v in (getattr(self, "sensor_latency_s", None),
                  getattr(self, "command_latency_s", None),
                  getattr(self, "brake_mps2", None),
                  getattr(self, "base_margin_m", None)):
            if type(v) not in (int, float) or not _is_num(v) \
                    or not math.isfinite(v):
                return None
            vals.append(float(v))
        sensor, command, brake, base = vals
        if sensor < 0.05 or command < 0.05 or not 0 < brake <= 2.0 \
                or base < 0.10:
            return None
        # Same mutable-attr class for the other numeric params
        # evaluate() trusts (slow_factor<1 shrinks the slow zone,
        # creep_scale>0.5 speeds degraded modes, ...): any invalid
        # value fails the whole gate closed via stop_distance=inf.
        extra = tuple(getattr(self, n, None) for n in (
            "slow_factor", "clear_confirm_s", "collapse_ratio",
            "coherent_ratio", "clear_density_ratio", "popin_factor",
            "creep_scale", "collapse_speed_cap_mps",
            "memory_range_m"))
        if any(type(v) not in (int, float) or not _is_num(v)
               or not math.isfinite(v) for v in extra):
            return None
        (slow_f, confirm_s, collapse_r, coherent_r, density_r,
         popin_f, creep, collapse_cap, mem_range) = (
            float(v) for v in extra)
        ints = tuple(getattr(self, n, None) for n in (
            "clear_confirm_frames", "memory_ttl_frames",
            "memory_hold_frames", "memory_creep_frames",
            "min_baseline_points", "popin_hold_frames"))
        if any(type(v) is not int or v < 1 for v in ints):
            return None  # mutated/deleted int params (reviewer 5c)
        cfg = getattr(self, "_cfg", None)
        if not isinstance(cfg, dict):
            return None
        # Tighten-only vs configured (reviewer 5d in-range shrink).
        if (sensor < cfg["sensor_latency_s"]
                or command < cfg["command_latency_s"]
                or brake > cfg["brake_mps2"]
                or base < cfg["base_margin_m"]
                or slow_f < cfg["slow_factor"]
                or confirm_s < cfg["clear_confirm_s"]
                or creep > cfg["creep_scale"]
                or collapse_cap > cfg["collapse_speed_cap_mps"]):
            return None
        for name, v in zip(
                ("clear_confirm_frames", "memory_ttl_frames",
                 "memory_hold_frames", "memory_creep_frames",
                 "popin_hold_frames"), ints[:4] + ints[5:]):
            if v < cfg[name]:
                return None
        if ints[4] > cfg["min_baseline_points"]:
            return None
        if (slow_f < 1.0 or not 0 <= confirm_s <= 30.0
                or not 0 < collapse_r <= coherent_r <= density_r <= 1.0
                or popin_f < 1.0 or not 0 < creep <= 0.5
                or not 0 <= collapse_cap <= 0.3 or mem_range <= 0):
            return None
        return sensor, command, brake, base

    def stop_distance(self, speed_mps):
        # Non-finite speed must fail closed: NaN comparisons are all
        # False, so evaluate() used to return "clear" for speed=NaN
        # (Cycle 1 reviewer probe; governor sanitizes, gate must too).
        if type(speed_mps) not in (int, float) \
                or not _is_num(speed_mps) \
                or not math.isfinite(speed_mps):
            return float("inf")
        params = self._params_valid()
        if params is None:
            return float("inf")
        sensor, command, brake, base = params
        v = abs(float(speed_mps))
        return base + v * (sensor + command) + v * v / (2 * brake)

    # ---- frame ingestion (advances state once per delivered frame) ----
    def _ingest(self, points, valid, malformed=False, overflow=False,
                now=None, now_valid=False, now_injected=False):
        count = sum(1 for x, y, _ in valid if math.hypot(x, y) <= 5.0)
        # Fingerprint: identity + shape of content. The governor
        # copies the list per delivered frame (fresh identity); its
        # 20 Hz re-evaluations reuse one object. A caller mutating a
        # list in place while preserving len/count/sums/nearest could
        # evade new-frame detection -- documented residual; the
        # governor path cannot.
        key = (len(valid), count,
               round(sum(p[0] for p in valid), 3),
               round(sum(p[1] for p in valid), 3),
               round(sum(p[2] for p in valid), 3))
        # Malformed frames have no identity to dedupe (None is a
        # singleton): every evaluate() is a delivered malformed
        # frame, so bounded decay advances instead of deadlocking
        # forever (reviewer R9). Real frames dedupe as before.
        if (not malformed and points is self._last_frame_ref
                and key == self._last_frame_key):
            return False
        self._last_frame_key = key
        self._last_frame_ref = points
        self._malformed = malformed
        self._overflow = overflow
        self._frame_seq += 1
        self._last_count = count
        omni = nearest_corridor_voxel(valid, direction=None)
        self._last_omni_nearest = omni
        self._persistent_near_frames = (
            self._persistent_near_frames + 1
            if omni is not None and omni <= 0.35 else 0)
        # Collapse is judged against the baseline BEFORE this frame
        # updates it, so a collapsed frame cannot excuse itself.
        base = self._baseline
        self._baseline_before = base
        self._collapsed = (malformed or overflow
                           or (base >= self.min_baseline_points
                               and count < self.collapse_ratio * base))
        self._degraded = (not self._collapsed
                          and base >= self.min_baseline_points
                          and count < self.coherent_ratio * base)
        if self._collapsed:
            self._collapse_streak += 1
            self._reset_clear()
            self._note_episode_time("collapse", now, now_valid)
            # Memory does not age on suspect data; the bounded decay
            # stages in evaluate() are the only way out, so a dropout
            # cannot silently TTL-expire a remembered wall. Timed
            # callers: memory drop also waits out clear_confirm_s
            # (queue #4), else a fast collapsed stream drops the
            # wall inside the duration window and the next coherent
            # absent frame clears on no evidence.
            if self._collapse_streak > (self.memory_hold_frames
                                        + self.memory_creep_frames) \
                    and self._decay_time_ok(
                        self._collapse_since_s,
                        self._collapse_same_t_frames,
                        now, now_valid, now_injected):
                self._memory.clear()
            return True
        self._collapse_streak = 0
        self._clear_episode_time("collapse")
        # Baseline: rises toward sustained density, decays slowly
        # (0.5%/frame) so a slow fade still crosses the ratios, while
        # a legitimate move to open space re-baselines in ~20 s at
        # the claimed voxel rate. A fade slower than the decay is
        # indistinguishable from scene thinning -- residual UNKNOWN.
        if count >= self._baseline:
            self._baseline += 0.25 * (count - self._baseline)
        elif not self._vanish_latched:
            # Baseline decay must not launder a latched vanish:
            # 0.5%/frame decay would make the thinner stream
            # "density-consistent" in ~28 frames (Lane D).
            self._baseline *= 0.995
        # Age + refresh occupancy memory (body frame, 0.1 m cells).
        # While a vanish is latched, remembered cells do NOT age
        # out: TTL expiry used to drop the wall and re-arm full
        # speed on the same thinner stream (Lane D). The bounded
        # vanish decay in evaluate() is the only expiry path.
        if not self._vanish_latched:
            ttl = self.memory_ttl_frames
            self._memory = {k: v for k, v in self._memory.items()
                            if v[3] + 1 <= ttl}
            for v in self._memory.values():
                v[3] += 1
        for x, y, z in valid:
            if math.hypot(x, y) <= self.memory_range_m:
                cell = (round(x * 10), round(y * 10), round(z * 10))
                self._memory[cell] = [x, y, z, 0]
        if len(self._memory) > 4000:  # bound work; keep nearest cells
            keep = sorted(self._memory.items(),
                          key=lambda kv: kv[1][0] ** 2 + kv[1][1] ** 2)
            self._memory = dict(keep[:4000])
        if self._popin_hold > 0:
            self._popin_hold -= 1
        return True

    def evaluate(self, points, speed_mps, velocity=None,
                 now_s=None):
        """-> (action, scale, nearest_m): action stop|slow|clear.

        velocity=(vx,vy,vyaw) orients the corridor along the actual
        motion; pure rotation checks omni-directionally. Without
        velocity, the original front corridor is used. Stateful:
        see module docstring. A "stop" always carries a numeric
        nearest (the governor formats it); memory holds report the
        remembered nearest. now_s: caller clock (same timebase as
        the governor's `now`); when injected, clear-confirmation
        also requires clear_confirm_s persistence (Cycle 4). An
        invalid now_s fails closed for confirmation."""
        # Clock validation: bool/NaN/inf/huge/non-numeric is an
        # invalid clock, distinct from now_s=None (no clock).
        if self._params_valid() is None:
            return ("stop", 0.0, 0.0)  # invalid/mutated config
        now_valid = (now_s is not None and _is_num(now_s)
                     and math.isfinite(now_s)
                     and abs(now_s) <= 1e12)
        now = float(now_s) if now_valid else None
        if velocity is None:
            direction = (1.0, 0.0)
        else:
            try:
                vx, vy, vyaw = (float(velocity[0]), float(velocity[1]),
                                float(velocity[2]))
            except (TypeError, ValueError, IndexError, KeyError,
                    OverflowError):
                vx = vy = vyaw = float("nan")
            if not (math.isfinite(vx) and math.isfinite(vy)
                    and math.isfinite(vyaw)):
                direction = None  # malformed velocity: check all sides
            elif math.hypot(vx, vy) > 1e-9:
                direction = (vx, vy)
            elif vyaw:
                direction = None  # rotating: wall any side matters
            else:
                direction = (1.0, 0.0)
        # Same-frame cache (R5): governor re-evaluates one delivered
        # frame at 20 Hz; re-parsing/re-scanning it each tick is the
        # flood CPU hole. Cache is valid only for the identical
        # object at the current frame sequence (an intervening frame
        # increments the sequence and invalidates it), with matching
        # length when sized. Malformed frames never cache (R9).
        cache = self._frame_cache
        cache_hit = (
            cache is not None and points is cache["ref"]
            and cache["seq"] == self._frame_seq
            and (cache["raw_len"] is None
                 or _safe_len(points) == cache["raw_len"]))
        if cache_hit:
            valid = cache["valid"]
            malformed, overflow = False, cache["overflow"]
            is_new = False
        else:
            valid, malformed, overflow = _valid_points(points)
            is_new = self._ingest(points, valid, malformed, overflow,
                                  now=now, now_valid=now_valid,
                                  now_injected=now_s is not None)
            if not malformed:
                cache = {"ref": points, "seq": self._frame_seq,
                         "raw_len": _safe_len(points), "valid": valid,
                         "overflow": overflow, "nearest": {}}
                self._frame_cache = cache
            else:
                cache = None
                self._frame_cache = None
        if cache is not None and direction in cache["nearest"]:
            nearest = cache["nearest"][direction]
        else:
            nearest = nearest_corridor_voxel(valid, direction=direction)
            if cache is not None:
                cache["nearest"][direction] = nearest
        mem_pts = [(v[0], v[1], v[2]) for v in self._memory.values()]
        mem_nearest = nearest_corridor_voxel(mem_pts,
                                             direction=direction)
        # Invalid speed fails closed even with no obstacle in view
        # (was: absent obstacle + NaN speed returned "clear").
        if not _is_num(speed_mps) or not math.isfinite(speed_mps):
            held = nearest if nearest is not None else mem_nearest
            return ("stop", 0.0, held if held is not None else 0.0)
        speed = abs(speed_mps)
        stop = self.stop_distance(speed)
        if not math.isfinite(stop):
            # Mutated/invalid gate params (or overflow): fail closed
            # even with no obstacle in view, never "clear".
            held = nearest if nearest is not None else mem_nearest
            return ("stop", 0.0, held if held is not None else 0.0)
        slow_zone = stop * self.slow_factor

        # Pop-in: corridor obstacle suddenly inside the slow zone
        # after being absent/far -- appearance delay means the true
        # obstacle may be closer than the first report suggests.
        if is_new:
            prev = self._prev_corridor_nearest
            if (nearest is not None and nearest <= slow_zone
                    and (prev is None or prev - nearest > 0.5)
                    and self._frame_seq > 1):
                self._popin_hold = self.popin_hold_frames
            self._prev_corridor_nearest = nearest
        if self._popin_hold > 0:
            stop *= self.popin_factor
            slow_zone = stop * self.slow_factor

        def zone_action(eff_nearest):
            if eff_nearest <= stop:
                return ("stop", 0.0, eff_nearest)
            scale = max(0.1, (eff_nearest - stop)
                        / max(slow_zone - stop, 1e-9))
            return ("slow", scale, eff_nearest)

        coherent = not self._collapsed and not self._degraded

        def capped_slow(eff):
            scale = (min(1.0, self.collapse_speed_cap_mps / speed)
                     if speed > 0 else 1.0)
            return ("slow", scale, eff)

        def remembered_vanished():
            """Remembered near obstacle no longer reported near.

            Clear-confirmation (Cycle 3 Lane D policy) only counts
            frames that are coherent AND density-consistent with
            the pre-frame baseline scene (>= clear_density_ratio;
            wall-points-gone/background-intact at ~74% does NOT
            count) AND not frozen identical repeats of the last
            counted frame. Operator-ack-armed confirmation waives
            the density/frozen checks but still needs
            clear_confirm_frames coherent frames after the ack,
            and (Cycle 4) ack does NOT waive clear_confirm_s.
            Ineligible vanish latches: stop (memory <= base margin)
            or bounded creep, never full speed, until confirmation
            or the bounded decay bound (hold+creep frames), after
            which memory+latch drop, baseline re-baselines to the
            current density, and this frame stays capped -- the
            next coherent frame may clear. No forever-deadlock.
            Returns None when confirmation/decay completes."""
            if not coherent:
                self._reset_clear()
                return zone_action(mem_nearest)
            density_ok = (
                self._baseline_before < self.min_baseline_points
                or self._last_count >= self.clear_density_ratio
                * self._baseline_before)
            frozen = (self._last_frame_key is not None
                      and self._last_frame_key
                      == self._last_counted_clear_key)
            # Invalid injected clock: confirmation cannot advance
            # or complete on it; latch + decay counting only.
            eligible = (now_s is None or now_valid) and (
                self._ack_armed_clear or (density_ok and not frozen))
            if is_new:
                if eligible:
                    if now_valid and self._clear_last_s is not None \
                            and (now < self._clear_last_s - 1e-9
                                 or now - self._clear_last_s
                                 > CLEAR_MAX_GAP_S + 1e-9):
                        # Backwards clock or unobserved gap: prior
                        # persistence credit is void; this frame
                        # restarts the streak+timer.
                        self._reset_clear()
                    self._clear_streak += 1
                    self._last_counted_clear_key = \
                        self._last_frame_key
                    if now_valid:
                        if self._clear_since_s is None:
                            self._clear_since_s = now
                        self._clear_last_s = now
                else:
                    # Ineligible (thinner/frozen/bad clock) breaks
                    # persistence: streak+timer reset, latch counts
                    # toward bounded decay.
                    self._reset_clear()
                    self._vanish_latched = True
                    self._vanish_frames += 1
                    self._note_episode_time("vanish", now, now_valid)
            # Duration gate (Cycle 4): frames AND persistence.
            # Untimed legacy caller (never injected time on this
            # streak) completes on frames alone -- documented
            # residual. A timed streak cannot be completed by an
            # untimed or invalid-clock frame (no bypass by
            # dropping now_s mid-confirmation).
            if self.clear_confirm_s <= 0:
                duration_ok = True
            elif self._clear_since_s is None:
                duration_ok = now_s is None
            else:
                duration_ok = (now_valid
                               and now - self._clear_since_s
                               >= self.clear_confirm_s - 1e-9)
            # Completion needs a NEW frame: re-evaluating one stale
            # frame at t >= start+D (governor 20 Hz ticks) is not
            # observed persistence.
            if (is_new
                    and self._clear_streak
                    >= self.clear_confirm_frames
                    and duration_ok):
                self._memory.clear()
                self._reset_clear()
                self._vanish_latched = False
                self._vanish_frames = 0
                self._clear_episode_time("vanish")
                self._ack_armed_clear = False
                return None
            if is_new and eligible:
                # Waiting on duration (or frames): latch so memory
                # TTL / baseline decay cannot launder the vanish
                # mid-confirmation, and count toward bounded decay
                # so a frozen/broken clock cannot deadlock forever.
                self._vanish_latched = True
                self._vanish_frames += 1
                self._note_episode_time("vanish", now, now_valid)
            if self._vanish_latched and self._vanish_frames > (
                    self.memory_hold_frames
                    + self.memory_creep_frames) \
                    and self._decay_time_ok(
                        self._vanish_since_s,
                        self._vanish_same_t_frames,
                        now, now_valid, now_s is not None):
                # Bounded decay: long consistent absence at creep
                # is eventually trusted, but this frame is capped
                # slow, never a full-speed clear on decay alone.
                # Timed callers: decay cannot pre-empt the
                # clear_confirm_s duration at high frame rates
                # (queue #4).
                self._memory.clear()
                self._reset_clear()
                self._vanish_latched = False
                self._vanish_frames = 0
                self._clear_episode_time("vanish")
                self._ack_armed_clear = False
                self._baseline = float(self._last_count)
                return capped_slow(nearest)
            if mem_nearest <= self.base_margin_m:
                return ("stop", 0.0, mem_nearest)
            return ("slow", self.creep_scale, mem_nearest)

        if self._collapsed:
            # Fresh-but-empty / collapsed / overflow / malformed:
            # never clear. Memory (if any) sets stop/slow; bounded
            # decay steps the hold down to creep, then drops memory
            # -- but collapsed data caps speed until density
            # recovers, so expiry cannot launch the dog at full
            # speed into a possibly-real wall.
            eff = min([n for n in (nearest, mem_nearest)
                       if n is not None], default=None)
            # Final decay stage is time-gated for timed callers
            # (queue #4): frame bound alone cannot step the hold
            # down inside clear_confirm_s at high frame rates.
            decay_ok = self._decay_time_ok(
                self._collapse_since_s,
                self._collapse_same_t_frames,
                now, now_valid, now_s is not None)
            if malformed:
                # No frame at all is worse than an empty frame:
                # stop through the hold stage even with no memory
                # (boot None must not creep), then bounded decay.
                if self._collapse_streak <= self.memory_hold_frames:
                    return ("stop", 0.0,
                            eff if eff is not None else 0.0)
                if self._collapse_streak <= (self.memory_hold_frames
                                             + self.memory_creep_frames) \
                        or not decay_ok:
                    return ("slow", self.creep_scale, eff)
                return capped_slow(eff)
            if eff is not None and eff <= slow_zone:
                if self._collapse_streak <= self.memory_hold_frames:
                    return zone_action(eff)
                if self._collapse_streak <= (self.memory_hold_frames
                                             + self.memory_creep_frames) \
                        or not decay_ok:
                    return ("slow", self.creep_scale, eff)
                # Memory already dropped in _ingest; eff is current.
                return zone_action(eff)
            return capped_slow(eff)

        remembered_near = (mem_nearest is not None
                           and mem_nearest <= slow_zone)
        if nearest is not None and nearest <= slow_zone:
            if remembered_near and mem_nearest < nearest - 0.5:
                # Nearest jumped >0.5 m farther in one frame while a
                # near obstacle is remembered: partial dropout or
                # teleporting recession -- confirmation, not trust.
                # (Gradual recession <=0.5 m/frame is trusted below.)
                held = remembered_vanished()
                if held is not None:
                    return held
                return zone_action(nearest)
            if self._degraded and mem_nearest is not None:
                # Partial dropout: remembered nearer obstacle wins.
                return zone_action(min(nearest, mem_nearest))
            self._reset_clear()
            # Occupied corridor frame ends any vanish episode for
            # decay timing: a later vanish starts its own
            # clear_confirm_s decay floor.
            self._clear_episode_time("vanish")
            return zone_action(nearest)

        # No corridor obstacle inside the slow zone this frame.
        if remembered_near:
            held = remembered_vanished()
            if held is not None:
                return held
            return ("clear", 1.0, nearest)
        # Nothing remembered nearby in this direction. A latched
        # vanish still caps speed (bounded creep, never full-speed
        # clear on decay) until confirmation/ack/decay bound.
        # Turn-away release (Cycle 4 closing, queue #8): coherent
        # absent frames count toward clear-confirmation (frames +
        # clear_confirm_s duration) regardless of corridor, so
        # driving directly away from a latched vanish releases
        # after the duration instead of creeping until frame
        # decay (~9 s). Same eligibility as facing confirmation
        # (density-consistent, non-frozen, valid clock); ineligible
        # frames reset the streak and only decay-count. Release
        # clears memory: if the obstacle is in fact still present
        # behind, current frames report it again on turn-back; if
        # it is in dropout, the full duration has already elapsed,
        # the same residual as facing confirmation.
        if self._vanish_latched and coherent \
                and not self._ack_armed_clear:
            if is_new:
                self._vanish_frames += 1
                self._note_episode_time("vanish", now, now_valid)
                density_ok = (
                    self._baseline_before
                    < self.min_baseline_points
                    or self._last_count
                    >= self.clear_density_ratio
                    * self._baseline_before)
                frozen = (self._last_frame_key is not None
                          and self._last_frame_key
                          == self._last_counted_clear_key)
                eligible = (now_s is None or now_valid) and (
                    density_ok and not frozen)
                if eligible:
                    if now_valid \
                            and self._clear_last_s is not None \
                            and (now < self._clear_last_s - 1e-9
                                 or now - self._clear_last_s
                                 > CLEAR_MAX_GAP_S + 1e-9):
                        self._reset_clear()
                    self._clear_streak += 1
                    self._last_counted_clear_key = \
                        self._last_frame_key
                    if now_valid:
                        if self._clear_since_s is None:
                            self._clear_since_s = now
                        self._clear_last_s = now
                else:
                    self._reset_clear()
                if self.clear_confirm_s <= 0:
                    duration_ok = True
                elif self._clear_since_s is None:
                    duration_ok = now_s is None
                else:
                    duration_ok = (
                        now_valid
                        and now - self._clear_since_s
                        >= self.clear_confirm_s - 1e-9)
                if eligible \
                        and self._clear_streak \
                        >= self.clear_confirm_frames \
                        and duration_ok:
                    self._memory.clear()
                    self._reset_clear()
                    self._vanish_latched = False
                    self._vanish_frames = 0
                    self._clear_episode_time("vanish")
                    return ("clear", 1.0, nearest)
                if self._vanish_frames > (
                        self.memory_hold_frames
                        + self.memory_creep_frames) \
                        and self._decay_time_ok(
                            self._vanish_since_s,
                            self._vanish_same_t_frames,
                            now, now_valid, now_s is not None):
                    self._memory.clear()
                    self._reset_clear()
                    self._vanish_latched = False
                    self._vanish_frames = 0
                    self._clear_episode_time("vanish")
                    self._baseline = float(self._last_count)
                    return capped_slow(nearest)
            return ("slow", self.creep_scale, nearest)
        # Degraded density still caps speed (pop-in risk); coherent
        # absence/far is clear (always-empty-stream / boot path).
        if self._degraded:
            return capped_slow(nearest)
        self._reset_clear()
        return ("clear", 1.0, nearest)

def synthetic_wall(distance_m, width_m=1.2, spacing=0.1, z=0.3):
    pts, y = [], -width_m / 2
    while y <= width_m / 2 + 1e-9:
        pts.append((distance_m, round(y, 3), z)); y += spacing
    return pts

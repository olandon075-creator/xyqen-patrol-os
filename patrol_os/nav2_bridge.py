"""Nav2 cmd_vel -> governor bridge (Phase 2, hardened Deep Cycle 2).

Boundary (DECISIONS D-001/D-002): Nav2 is an *intent source*, exactly
like the brain/dashboard. This bridge holds NO adapter and never emits
Move; it translates geometry_msgs/Twist-shaped cmd_vel into Intents and
forwards them ONLY through the BodyD/governor interface
(submit/heartbeat/tick/state). The governor re-checks everything:
caps 0.6 m/s / 0.8 rad/s, dead-man, heartbeat, geofence, voxel
staleness, obstacle gate, battery, ESTOP. On any disagreement between
what Nav2 asked for and what the governor allows, the GOVERNOR WINS:
hard states (HELD/ESTOP/FAULT/LINK_LOST) latch this bridge BLOCKED
until a human resets it (reset does NOT ack the governor — that is a
separate human action), soft stops (obstacle/voxel-stale) are reported
as transient disagreement and Nav2 must send a fresh cmd_vel.

Cycle 2 Lane B replay/boundary hardening (all fail-closed, bridge
only; governor caps/egress untouched):
- Stamped cmd_vel must be strictly monotonic: a duplicated or
  out-of-order stamp (DDS duplicate, replayed packet, in-flight move
  arriving after a newer zero/cancel) is dropped WITHOUT refreshing
  heartbeat/intent, so a replay cannot keep the dog moving or undo a
  stop. The watermark advances on every validated nonzero stamp
  SEEN, including rate/blocked drops (reviewer R3: a rate-dropped
  move redelivered after a zero cancel used to replay). An
  unstamped zero poisons the watermark to host `now`, so a
  pre-cancel stamped move cannot replay after it either.
  Zero-velocity bypasses replay/rate/blocked/require-stamp checks
  only. It does NOT bypass host clock-back, frame, covariance,
  ignored-axes, non-finite, or stale-stamp checks: those reject
  and stop the dog (graded stop, except stamp-age which holds —
  Cycle 4, see below), correcting the old "stopping is never
  filtered" overclaim (reviewer R3).
- Zero (<=0.01 m/s and <=0.01 rad/s deadband) is a governor "hold"
  (StopMove now, intent cleared, resumable), never Move(0,0,0):
  Move(0)-vs-StopMove halt semantics on the real Air are UNKNOWN
  (CLAIMS), so the bridge asks for the explicit stop. A stall after
  an intentional zero does not graded-sit the dog.
- frame_id must be a base frame ("" / base_link / base_footprint by
  default): a map/odom/camera-frame twist silently read as body-frame
  would drive in the wrong direction. TwistStamped /
  TwistWithCovarianceStamped dict shapes are parsed (header stamp
  sec/nanosec, nested twist); covariance must be finite, 36-long,
  non-negative diagonal, and not absurdly uncertain. Non-zero
  linear.z / angular.x / angular.y (ignored axes) reject: they mean
  the sender is not talking about a ground robot in base frame.
- Dict numbers are strict: bool/str axes reject instead of float()
  coercion ({"x": True} used to drive at the 0.6 cap).
- Non-finite `now` rejects (it used to be "accepted" and poison
  last_cmd_t/watchdog with NaN). Host clock jumping backwards past a
  small tolerance holds the dog and rejects nonzero cmd_vel until
  the clock returns or a human resets (which also clears the stamp
  watermark — the documented recovery after a clock correction).
- Burst flood: nonzero forwards are rate-limited (default 50 Hz,
  above Nav2 controller rates; excess dropped, zero exempt),
  rejection stops are coalesced, alerts are capped. A flood cannot
  grow memory/audit unboundedly or flip velocity faster than the
  governor's 20 Hz emission anyway.
- Thread-safe: one lock around cmd_vel/watchdog/reset/tick, so
  concurrent publishers cannot race the stamp watermark.
- `require_stamp=True` (the future real ROS2 node MUST set it, with
  TwistStamped) rejects unstamped nonzero cmd_vel. Default False
  only for sim/back-compat: unstamped replay is indistinguishable
  from live traffic, a documented residual (governor dead-man /
  geofence / heartbeat remain the backstop).

Cycle 4 Lane D clock-offset / jitter hardening (SIM-ONLY, bridge only):
- Before this, any constant sender offset outside [-stale_s,
  +FUTURE_TOLERANCE_S] (e.g. Nav2 host 1 s behind bodyd, or an NTP
  step mid-motion) rejected every cmd_vel forever: fail-closed but
  a permanent deadlock, and human reset did not fix it because the
  stamp age itself stayed out of window. Now a bounded offset
  learner observes out-of-window stamps while STOPPED (no heartbeat
  refresh; stamp-age rejection now submits a resumable hold —
  StopMove, intent cleared — instead of a graded stop, because a
  graded stop sits/damps and this bridge cannot stand the dog back
  up, which made any clock recovery impossible) and rebases only on a
  consistent stream: >=8 samples spanning >=0.75 s, bounded
  stamp reorder (DDS jitter), stamp-age MAD <=0.08 s and no drift/step
  inside the window (robust to jitter spikes), implied offset
  |sender-host| <= MAX_CLOCK_OFFSET_S (2.25 s, covering the +-2 s
  design range plus median transit). Ages/watermark are then kept
  in corrected time (stamp - offset_est); uncertainty from the
  observed age MAD widens future/stale tolerance by <=0.05 s.
  Any in-window sample clears the candidate, so a delayed duplicate
  stream interleaved with a healthy one can never trigger a rebase.
- Replay-after-step: every validated raw stamp is remembered
  (bounded seen-set, 8192). A nonzero stamp seen before is dropped
  even if a later rebase makes it look fresh and above the
  watermark (the paused-stream replay hole). Cost: after a
  backward step on an exact stamp grid, legit stamps crossing the
  old epoch's values drop until they pass it — bounded extra stop,
  never motion. Human reset clears offset/seen/watermark (existing
  documented recovery; replay after reset is the human's call).
- Residual, stated plainly: a real-time replay/delayed stream whose
  stamps were never seen by this bridge and whose delay is within
  the learnable bound is indistinguishable from a clock offset —
  it will be learned after the stopped observation window. Beyond
  the bound (e.g. replaying an old recording) it stays rejected.
  Governor dead-man/geofence/heartbeat remain the backstop.
- Host clock step backwards (bodyd NTP step) within the same bound
  auto-rebases after the same stopped observation (bridge host-time
  state shifted, offset adjusted arithmetically); larger steps
  still latch until the clock returns or a human resets. The
  governor's own emission gate may still delay Move until host time
  catches up — fail-closed, bounded by the step.
- `learn_clock_offset=False` restores reject-forever behaviour;
  `clock_offset_s` declares a known offset up front.

Cycle 5 Lane E replay-corpus hardening (SIM-ONLY, bridge only):
- Every finite raw stamp PRESENTED is remembered on first sight,
  whatever the verdict (future/stale, NaN velocity, wrong frame,
  malformed dict axes, host-clock anomaly, non-finite `now`).
  Before this, only validated in-window stamps entered the
  seen-set, so a future-stamped packet rejected at t could be
  replayed at t+offset when it looked fresh and drive; same for
  a stamp first shown with a NaN velocity then "fixed". The
  current sample is judged by whether its stamp was seen BEFORE
  this presentation, so first presentations are unaffected.
  Cost/residual: the 8192 seen horizon now counts presentations,
  not just accepted stamps — a junk-stamp flood can evict older
  stamps sooner; evicted old stamps still fail the watermark,
  only an evicted future-dated stamp replayed once fresh is
  indistinguishable from a live send (pinned in tests).
- A forwarded zero cancel arms a raw-stamp floor for the offset
  learner: while the last forward is that zero, no rebase may
  complete on a raw stamp at/below the cancel stamp (unstamped
  zero: sender-clock estimate at cancel). Before this, a delayed
  pre-cancel stream (never seen, delay within the learnable
  bound) was learned as a clock offset ~0.85 s after cancel and
  resumed motion on pre-cancel commands. Legit sender step-back
  after a cancel now waits, stopped, until raw stamps cross the
  cancel stamp — bounded by the step, same philosophy as the
  exact-grid seen-set stop. Sustained delay WITHOUT a cancel is
  still learned (Cycle 4 residual, unchanged and pinned).

ROS2: rclpy is not installed in this environment (checked at runtime),
so the bridge runs SIM-ONLY: it accepts Twist dicts/dataclasses from
tests/sim, not a live /cmd_vel subscription. `require_ros2=True`
refuses to start without rclpy rather than pretending. There is no
goal/cancel API here: Nav2 cancel must arrive as zero cmd_vel (or
silence -> stall watchdog); both are tested. No robot, no network,
UNTESTED on hardware.
"""
import dataclasses
import importlib.util
import math
import statistics
import threading
from collections import deque
from dataclasses import dataclass

from .governor import MAX_SPEED, MAX_TURN
from .port import Intent
from .redact import sanitize_log_text

HARD_BLOCK_STATES = ("HELD", "ESTOP", "FAULT", "LINK_LOST")

FUTURE_TOLERANCE_S = 0.05    # stamp may lead host clock by this much
ZERO_DEADBAND = 0.01         # m/s and rad/s: at/below = intentional stop
CLOCK_BACK_TOLERANCE_S = 0.05
REJECT_STOP_COALESCE_S = 0.1
ALERT_CAP = 200
MAX_COVARIANCE_VAR = 1.0     # (m/s)^2 or (rad/s)^2 diagonal ceiling
DEFAULT_ALLOWED_FRAMES = ("", "base_link", "base_footprint")
# Cycle 4 clock-offset learner bounds. Design range is sender offset
# -2..+2 s; the learnable bound adds headroom for median transit time
# (offset estimate assumes ASSUMED_TRANSIT_S median transit).
MAX_CLOCK_OFFSET_S = 2.25
ASSUMED_TRANSIT_S = 0.02
CLOCK_LEARN_MIN_SAMPLES = 8
CLOCK_LEARN_MIN_SPAN_S = 0.75
CLOCK_LEARN_MAX_SPAN_S = 3.0         # failing candidate restarts here
CLOCK_LEARN_MAX_MAD_S = 0.08         # robust jitter consistency gate
CLOCK_LEARN_MAX_DRIFT_S = 0.05       # 1st/2nd-half median age shift
CLOCK_LEARN_MAX_GAP_S = 0.5          # candidate restarts after a gap
CLOCK_UNCERTAINTY_CAP_S = 0.05
SEEN_STAMP_CAP = 8192                # ~410 s at 20 Hz replay horizon
# Presentation budget (Cycle 5 closing): at most this many NEW stamps
# remembered per host second. Legit cmd_vel is ~20 Hz; a junk flood
# at one instant used to evict the whole seen-set in ~0.1 s and
# resurrect a future stamp. Excess presentations are still rejected
# by their own checks, they just do not evict remembered stamps.
# Eviction now takes >= SEEN_STAMP_CAP/this ~= 32 s of host time;
# a far-future stamp replayed after that remains a residual.
SEEN_PRESENT_BUDGET_PER_S = 256


def estimate_clock_offset(samples):
    """Pure estimator: samples are (stamp, host_now) pairs.

    Returns (offset_s, uncertainty_s, median_age_s, mad_s) where
    offset_s estimates sender_clock - host_clock assuming the median
    sample's true transit was ASSUMED_TRANSIT_S. Corrected stamp is
    stamp - offset_s; corrected age is now - stamp + offset_s, whose
    median is ASSUMED_TRANSIT_S by construction. Median/MAD (not
    mean/range) so DDS jitter spikes do not block learning: a
    max-min age-range gate never learned at jitter sigma 50 ms in
    sim, while MAD still rejects bimodal/alternating-delay streams.
    Uncertainty is the MAD-based sigma estimate, capped: jitter
    evidence, not a guarantee about the true offset (transit/offset
    ambiguity is fundamental — see module docstring residual)."""
    ages = [now - stamp for stamp, now in samples]
    median_age = statistics.median(ages)
    mad = statistics.median([abs(a - median_age) for a in ages])
    offset = ASSUMED_TRANSIT_S - median_age
    uncertainty = min(1.4826 * mad, CLOCK_UNCERTAINTY_CAP_S)
    return offset, uncertainty, median_age, mad


def ros2_available():
    """True only if a real ROS2 Python client library is importable."""
    return importlib.util.find_spec("rclpy") is not None


def _is_num(v):
    # Bounded magnitude (reviewer R8): float(10**400) and
    # math.isfinite(10**400) raise OverflowError, which escaped
    # on_cmd_vel and crashed the bridge thread with no stop sent.
    # Exact type only (Cycle 5 closing, evil-float class).
    return (type(v) in (int, float)
            and (type(v) is not int or abs(v) <= 10 ** 15))


def _strict_num(v, name):
    if not _is_num(v):
        raise ValueError(f"{name} not numeric: {v!r}")
    return float(v)


def _parse_stamp(v):
    """Float seconds, or ROS {sec, nanosec} / {secs, nsecs} dict."""
    if v is None or _is_num(v):
        return v
    if isinstance(v, dict):
        sec = v.get("sec", v.get("secs"))
        nsec = v.get("nanosec", v.get("nsecs", 0))
        if (type(sec) is not int or type(nsec) is not int
                or not 0 <= sec <= 10 ** 12
                or not 0 <= nsec <= 999_999_999):
            raise ValueError(f"bad header stamp: {v!r}")
        return sec + nsec / 1e9
    raise ValueError(f"bad stamp: {v!r}")


@dataclass
class Twist:
    """geometry_msgs/msg/Twist subset Nav2 publishes on /cmd_vel.

    Extra axes/frame/covariance are carried only so the bridge can
    reject confusion; they are never forwarded. Field order keeps the
    original (x, y, yaw, stamp) positional shape."""
    linear_x: float = 0.0   # m/s forward
    linear_y: float = 0.0   # m/s left (holonomic; Go2 strafe)
    angular_z: float = 0.0  # rad/s yaw
    stamp: float = None     # sender clock, s; None = unstamped
    linear_z: float = 0.0
    angular_x: float = 0.0
    angular_y: float = 0.0
    frame_id: str = ""
    covariance: object = None  # 36-seq TwistWithCovariance, or None

    @classmethod
    def from_dict(cls, d, stamp=None):
        """Accept Twist, TwistStamped, and TwistWithCovarianceStamped
        dict shapes. Strict numbers: bool/str axes raise ValueError."""
        if not isinstance(d, dict):
            raise TypeError(f"cmd_vel dict expected, got {type(d).__name__}")
        header = d.get("header", {})
        if not isinstance(header, dict):
            raise ValueError(f"header not a dict: {header!r}")
        frame = d.get("frame_id", header.get("frame_id", ""))
        if frame is None:
            frame = ""
        if not isinstance(frame, str):
            raise ValueError(f"frame_id not a string: {frame!r}")
        # stamp=None must not shadow header.stamp (Cycle 5 closing:
        # the header stamp was ignored by both extraction and
        # from_dict, so it was never remembered and replayed).
        raw_stamp = d.get("stamp")
        if raw_stamp is None:
            raw_stamp = header.get("stamp")
        stamp_val = stamp if stamp is not None else _parse_stamp(
            raw_stamp)
        inner = d.get("twist", d)
        covariance = d.get("covariance")
        if isinstance(inner, dict) and isinstance(inner.get("twist"), dict):
            # TwistWithCovariance: {twist: {...}, covariance: [...]}
            if covariance is None:
                covariance = inner.get("covariance")
            inner = inner["twist"]
        if not isinstance(inner, dict):
            raise ValueError(f"twist not a dict: {inner!r}")
        lin = inner.get("linear", {})
        ang = inner.get("angular", {})
        if not isinstance(lin, dict) or not isinstance(ang, dict):
            raise ValueError("linear/angular must be dicts")
        if covariance is not None:
            if isinstance(covariance, (str, bytes)) or not hasattr(
                    covariance, "__iter__"):
                raise ValueError(f"covariance not a sequence: {covariance!r}")
            # Length BEFORE converting (reviewer R8): materialising
            # a 2M-entry covariance to discover it is not 36 long
            # cost 0.5 s. Sized: len() is O(1). Unsized: cap at 37.
            try:
                cov_len = len(covariance)
            except TypeError:
                cov_len = None
            if cov_len is not None and cov_len != 36:
                raise ValueError(
                    f"covariance length {cov_len} != 36")
            import itertools
            covariance = tuple(
                _strict_num(v, "covariance")
                for v in itertools.islice(iter(covariance), 37))
            if len(covariance) != 36:
                raise ValueError(
                    f"covariance length {len(covariance)} != 36")
        return cls(
            _strict_num(lin.get("x", 0.0), "linear.x"),
            _strict_num(lin.get("y", 0.0), "linear.y"),
            _strict_num(ang.get("z", 0.0), "angular.z"),
            stamp=stamp_val,
            linear_z=_strict_num(lin.get("z", 0.0), "linear.z"),
            angular_x=_strict_num(ang.get("x", 0.0), "angular.x"),
            angular_y=_strict_num(ang.get("y", 0.0), "angular.y"),
            frame_id=frame, covariance=covariance)


class Nav2Bridge:
    """cmd_vel in, governor Intents out. Never touches an adapter."""

    def __init__(self, body, token, stale_s=0.5, stall_s=1.0,
                 require_ros2=False, min_cmd_interval_s=0.02,
                 require_stamp=False, allowed_frames=None,
                 learn_clock_offset=True, clock_offset_s=0.0,
                 max_clock_offset_s=MAX_CLOCK_OFFSET_S):
        # body: BodyD (or anything with submit/heartbeat/tick/state).
        # token: motion token, injected by the owner; never defaulted here.
        self.mode = ("ROS2" if ros2_available()
                     else "SIM-ONLY (rclpy unavailable)")
        if require_ros2 and not ros2_available():
            raise RuntimeError(
                "Nav2Bridge: rclpy unavailable — refusing to pretend a "
                "live /cmd_vel subscription exists (SIM-ONLY otherwise)")
        for name, v in (("stale_s", stale_s), ("stall_s", stall_s),
                        ("min_cmd_interval_s", min_cmd_interval_s)):
            if not _is_num(v) or not math.isfinite(v) or v < 0 \
                    or (name != "min_cmd_interval_s" and v == 0):
                # NaN stale_s used to accept ancient stamps forever:
                # every age comparison against NaN is False.
                raise ValueError(f"{name} must be finite and positive: {v!r}")
        if not isinstance(token, str) or not token:
            raise ValueError("token must be a non-empty string")
        for attr in ("submit", "heartbeat", "tick"):
            if not callable(getattr(body, attr, None)):
                raise TypeError(f"body lacks callable {attr}()")
        self._body = body
        self._token = token
        self.stale_s = float(stale_s)   # cmd_vel older than this is dropped
        self.stall_s = float(stall_s)   # no cmd_vel this long = Nav2 stalled
        self.min_cmd_interval_s = float(min_cmd_interval_s)
        if not isinstance(require_stamp, bool):
            raise ValueError("require_stamp must be bool")
        self.require_stamp = require_stamp
        if not isinstance(learn_clock_offset, bool):
            raise ValueError("learn_clock_offset must be bool")
        if not _is_num(max_clock_offset_s) \
                or not math.isfinite(max_clock_offset_s) \
                or not 0 < max_clock_offset_s <= 60:
            raise ValueError(
                f"max_clock_offset_s must be finite in (0, 60]: "
                f"{max_clock_offset_s!r}")
        # Design bound is a ceiling, not a default (Cycle 4
        # closing, queue #5): a config value above
        # MAX_CLOCK_OFFSET_S is clamped to it, never honoured --
        # one config line must not turn the +-2.25 s bound into
        # learning a 30 s-delayed replay as "offset". Values
        # above 60 remain a config error (refused above). The
        # effective bound is what state/alerts report.
        effective_max_offset_s = min(float(max_clock_offset_s),
                                     MAX_CLOCK_OFFSET_S)
        if not _is_num(clock_offset_s) \
                or not math.isfinite(clock_offset_s) \
                or abs(clock_offset_s) > effective_max_offset_s:
            raise ValueError(
                f"clock_offset_s must be finite within "
                f"+-{effective_max_offset_s}s: {clock_offset_s!r}")
        self.learn_clock_offset = learn_clock_offset
        self.max_clock_offset_s = effective_max_offset_s
        self._initial_offset_s = float(clock_offset_s)
        # Estimated sender_clock - host_clock. Corrected stamp =
        # stamp - clock_offset_s; corrected age = now - stamp +
        # clock_offset_s. Zero until declared/learned.
        self.clock_offset_s = float(clock_offset_s)
        self.clock_uncertainty_s = 0.0
        frames = (DEFAULT_ALLOWED_FRAMES if allowed_frames is None
                  else allowed_frames)
        # A bare string is a config footgun (reviewer R11):
        # allowed_frames="base_link" used to become a set of
        # characters -- frame "b" accepted, "base_link" rejected.
        if isinstance(frames, (str, bytes)) \
                or not hasattr(frames, "__iter__"):
            raise ValueError(
                "allowed_frames must be an iterable of frame names, "
                "not a single string")
        frames = list(frames)
        if not frames or not all(isinstance(f, str) for f in frames):
            raise ValueError(
                "allowed_frames must be non-empty frame-name strings")
        self.allowed_frames = frozenset(f.lstrip("/") for f in frames)
        self.blocked = False        # latched on governor hard-block
        self.last_cmd_t = None
        self.last_requested = None  # last Twist Nav2 asked for (snapshot)
        self.last_disagreement = None  # why governor overrode Nav2
        self.alerts = []
        self.alerts_dropped = 0
        self.stats = {"accepted": 0, "clamped": 0, "rejected_stale": 0,
                      "rejected_invalid": 0, "rejected_blocked": 0,
                      "rejected_replay": 0, "rejected_rate": 0,
                      "rejected_frame": 0, "rejected_clock": 0,
                      "zero_stops": 0, "stalls": 0, "disagreements": 0,
                      "clock_rebases": 0, "host_clock_rebases": 0}
        self._stall_reported = False
        self._lock = threading.RLock()
        # Highest CORRECTED stamp (stamp - clock_offset_s) seen.
        self._stamp_watermark = None
        self._max_now = None           # highest host clock seen
        self._clock_anomaly = False
        self._clock_candidate = []     # [(stamp, now)] out-of-window
        self._host_back_candidate = None  # (first_now, last_now, count)
        self._seen_stamps = set()      # raw stamps validated/observed
        self._seen_order = deque()     # FIFO eviction for the cap
        self._last_move_forward_t = None
        self._last_forward_kind = None  # "move" | "zero" | None
        self._last_reject_stop_t = None
        # Raw sender stamp of the last forwarded zero cancel (or the
        # sender-clock estimate for an unstamped zero). While the
        # zero is the last forward, the offset learner may not
        # complete a rebase at/below it (Cycle 5 cancel floor).
        self._zero_raw_floor = None
        self._floor_offset_s = None
        self._present_times = deque()  # host times of remembered stamps
        self._overflow_poison_max = None  # reviewer 5b, see below
        # True when the current stopped state is bridge-caused
        # (reject-hold/zero/watchdog): an external governor/dashboard
        # hold is then distinguishable on the next cmd_vel.
        self._bridge_stop_expected = False
        self._seen_external_hold_seq = 0
        self._last_zero_forward_t = None

    # -- governor state access (BodyD.state() dict; Governor attr fallback)
    def _gov_state(self):
        try:
            st = getattr(self._body, "state", None)
            if callable(st):
                return st().get("governor", "UNKNOWN")
            return getattr(self._body, "state", "UNKNOWN")
        except Exception:
            return "UNKNOWN"  # state read failure must not crash bridge

    def _external_hold_seq(self):
        try:
            gov = getattr(self._body, "governor", None)
            seq = getattr(gov, "external_hold_seq", None)
            if type(seq) is int:
                return seq
            st = getattr(self._body, "state", None)
            if callable(st):
                seq = st().get("external_hold_seq", 0)
                return seq if type(seq) is int else 0
        except Exception:
            pass
        return 0

    def _gov_last_alert(self):
        try:
            st = getattr(self._body, "state", None)
            alerts = st().get("alerts", []) if callable(st) \
                else getattr(self._body, "alerts", [])
            return alerts[-1] if alerts else None
        except Exception:
            return None

    def _alert(self, now, msg):
        # Lane C: alerts are dashboard-facing; sanitize/redact/
        # bound centrally like Governor._alert (was raw: exception
        # text with secrets/control chars persisted verbatim).
        self.alerts.append((now, sanitize_log_text(msg, 1024)))
        if len(self.alerts) > ALERT_CAP:
            drop = len(self.alerts) - ALERT_CAP
            del self.alerts[:drop]
            self.alerts_dropped += drop

    def _submit(self, kind, now):
        """Stop/hold egress that cannot crash the bridge thread."""
        if kind in ("hold", "stop"):
            self._bridge_stop_expected = True
        try:
            return bool(self._body.submit(
                Intent(kind, source="nav2", token=self._token), now))
        except Exception as e:  # body/governor failure: report, stay stopped
            self._alert(now, f"bridge {kind} submit failed: "
                             f"{type(e).__name__}: {e}")
            return False

    def _safe_tick(self, now):
        try:
            return self._body.tick(now)
        except Exception as e:
            self._alert(now, f"bridge tick failed: {type(e).__name__}: {e}")
            return None

    def _reject_with_stop(self, now, reason):
        """Graded stop for invalid/stale input, coalesced so a flood of
        bad packets cannot grow the governor audit unboundedly. The
        first bad packet always stops immediately; repeats within the
        window add nothing (dog already stopping) unless a move was
        forwarded in between (that clears the coalesce marker)."""
        if (self._last_reject_stop_t is not None
                and 0 <= now - self._last_reject_stop_t
                < REJECT_STOP_COALESCE_S):
            return
        self._last_reject_stop_t = now
        self._submit("stop", now)
        self._safe_tick(now)

    def _reject_with_hold(self, now):
        """Resumable hold (StopMove, intent cleared) for stamp-age /
        clock-offset rejection, coalesced like _reject_with_stop.
        Cycle 4: graded stop here made recovery impossible — it sits/
        damps the dog and move intents are refused in STOPPING, and
        this bridge cannot stand the dog back up. Hold stops just as
        promptly and resumes on the first fresh/rebased cmd_vel.
        Malformed/NaN/frame/covariance input keeps the graded stop:
        that sender is broken, not merely clock-skewed."""
        if (self._last_reject_stop_t is not None
                and 0 <= now - self._last_reject_stop_t
                < REJECT_STOP_COALESCE_S):
            return
        self._last_reject_stop_t = now
        self._submit("hold", now)
        self._safe_tick(now)

    def _remember_stamp(self, stamp, now=None):
        if stamp in self._seen_stamps:
            return
        if now is not None and _is_num(now) and math.isfinite(now):
            # Presentation budget: excess new stamps in one host
            # second are not remembered and cannot evict older ones.
            while self._present_times \
                    and self._present_times[0] <= now - 1.0:
                self._present_times.popleft()
            if len(self._present_times) >= SEEN_PRESENT_BUDGET_PER_S:
                # Reviewer 5b: an unremembered stamp first shown
                # during the flood replayed fresh later. Poison
                # plausible-window stamps presented in overflow:
                # nonzero stamps at/below the poison max are
                # replay-dropped until sender time crosses it
                # (availability cost, fail closed).
                # Any stamp, however future: a bounded window is
                # exactly what the attacker steps outside (5b
                # replay was +3 s). Cost: far-future junk poisons
                # legit stamps until sender time crosses it or a
                # human resets the bridge. Fail closed.
                self._overflow_poison_max = stamp \
                    if self._overflow_poison_max is None else max(
                        self._overflow_poison_max, stamp)
                return
            self._present_times.append(float(now))
        self._seen_stamps.add(stamp)
        self._seen_order.append(stamp)
        while len(self._seen_order) > SEEN_STAMP_CAP:
            self._seen_stamps.discard(self._seen_order.popleft())

    def _arm_cancel_floor(self, now, floor, clear_candidate=True):
        """Monotonic raw-stamp floor for the offset learner."""
        self._zero_raw_floor = floor if self._zero_raw_floor is None \
            else max(self._zero_raw_floor, floor)
        if self._floor_offset_s is None:
            self._floor_offset_s = self.clock_offset_s
        self._last_forward_kind = "zero"
        self._bridge_stop_expected = True
        if clear_candidate:
            self._clock_candidate = []
        # clear_candidate=False for stale-zero arming: the zero
        # stream itself is offset evidence and must accumulate
        # (reviewer 5b closing; arming wiped it every sample).

    def _age_window(self):
        """(min, max) corrected age accepted as fresh. Learned-offset
        uncertainty widens both ends by at most the cap."""
        u = self.clock_uncertainty_s
        return -FUTURE_TOLERANCE_S - u, self.stale_s + u

    def _observe_clock_candidate(self, stamp, now, is_zero=False):
        """Feed one out-of-window stamp to the offset learner.

        Returns True iff this sample completed a rebase (caller then
        re-evaluates the sample under the new offset). The dog stays
        stopped throughout: this path never heartbeats or forwards,
        and the caller submits the graded stop for every sample that
        does not complete a rebase."""
        if not self.learn_clock_offset:
            return False
        cand = self._clock_candidate
        if cand:
            last_now = cand[-1][1]
            max_stamp = max(s for s, _ in cand)
            # Bounded reorder is normal DDS jitter (sigma 50 ms at
            # 20 Hz reorders constantly; requiring strictly increasing
            # stamps never learned in sim). A regression beyond the
            # reorder bound is a different epoch: restart.
            if (now < last_now
                    or now - last_now > CLOCK_LEARN_MAX_GAP_S
                    or stamp < max_stamp - CLOCK_LEARN_MAX_GAP_S):
                cand = self._clock_candidate = []
            elif any(stamp == s for s, _ in cand):
                return False    # exact duplicate: no new evidence
        # Thin stored samples to >=10 ms apart: a flood cannot grow
        # the candidate unboundedly inside the observation span.
        if not cand or now - cand[-1][1] >= 0.01:
            cand.append((stamp, now))
        span = cand[-1][1] - cand[0][1]
        if len(cand) < CLOCK_LEARN_MIN_SAMPLES \
                or span < CLOCK_LEARN_MIN_SPAN_S:
            return False
        offset, uncertainty, median_age, mad = \
            estimate_clock_offset(cand)
        ages = [n - s for s, n in cand]
        half = len(ages) // 2
        drift = abs(statistics.median(ages[half:])
                    - statistics.median(ages[:half]))
        if mad > CLOCK_LEARN_MAX_MAD_S or drift > CLOCK_LEARN_MAX_DRIFT_S:
            # Bimodal/alternating delay, or a second step/drift inside
            # the observation window: not a consistent offset. Keep
            # observing (stopped) up to the max span, then restart so
            # a later consistent stream is not poisoned by these.
            if span >= CLOCK_LEARN_MAX_SPAN_S:
                self._clock_candidate = [(stamp, now)]
            return False
        if abs(offset) > self.max_clock_offset_s:
            # Beyond the learnable bound (old recording, gross clock
            # error): stay rejected. Restart observation so a later
            # in-bound stream is not poisoned by these samples.
            self._clock_candidate = []
            self._alert(now, f"clock offset estimate {offset:+.3f}s "
                             f"beyond learnable bound "
                             f"+-{self.max_clock_offset_s}s; staying "
                             "stopped (sync clocks / human reset)")
            return False
        if not is_zero and not self.blocked \
                and self._zero_raw_floor is not None \
                and stamp <= self._zero_raw_floor:
            # Exemptions (reviewer 5b closing): zero samples are
            # stops and may teach the offset (a cancel in a new
            # epoch); while BLOCKED learning cannot move the dog
            # and human reset discards the offset. Nonzero,
            # unblocked delayed streams stay floor-bound.
            # Cancel floor (Cycle 5): this stream's raw stamps do
            # not pass the last forwarded zero cancel, so learning
            # it as an offset would resume motion on pre-cancel
            # commands (delayed-stream cancel-undo). Keep
            # observing stopped; a genuine sender step-back crosses
            # the floor in bounded time, a pre-cancel stream ends.
            # Evidence gathered below the floor does not count:
            # restart observation each blocked sample, so crossing
            # the floor still needs a full fresh span (5c).
            self._clock_candidate = [(stamp, now)]
            return False
        corrected = stamp - offset
        if self._stamp_watermark is not None \
                and corrected <= self._stamp_watermark:
            # Rebase would move the watermark backwards / accept at
            # or below it. Keep observing; corrected stamps grow
            # with the stream, so this is bounded, not a deadlock.
            # Restart at max span so the candidate cannot grow
            # unboundedly if the watermark stays ahead.
            if span >= CLOCK_LEARN_MAX_SPAN_S:
                self._clock_candidate = [(stamp, now)]
            return False
        for s, _ in cand[:-1]:
            self._remember_stamp(s, now=now)
        old_offset = self.clock_offset_s
        self.clock_offset_s = offset
        self.clock_uncertainty_s = uncertainty
        self._clock_candidate = []
        self.stats["clock_rebases"] += 1
        self._alert(now, f"clock offset rebased {old_offset:+.3f}s -> "
                         f"{offset:+.3f}s (sender-host, median age "
                         f"{median_age:.3f}s, age MAD "
                         f"{mad:.3f}s over {len(cand)} samples/"
                         f"{cand[-1][1] - cand[0][1]:.2f}s stopped "
                         "observation); resuming on corrected stamps")
        return True

    def _clock_back(self, now):
        """True if host clock jumped backwards past tolerance. Latches
        a hold once; clears when the clock returns, a human resets,
        or (Cycle 4) a bounded step is confirmed by >=0.75 s of
        consistent progression in the new epoch while stopped, in
        which case bridge host-time state is shifted by the step and
        the sender offset adjusted arithmetically. Steps beyond the
        learnable bound still latch (fail-closed)."""
        if self._max_now is None or now >= self._max_now - CLOCK_BACK_TOLERANCE_S:
            self._max_now = now if self._max_now is None \
                else max(self._max_now, now)
            self._clock_anomaly = False
            self._host_back_candidate = None
            return False
        step = self._max_now - now
        if not self._clock_anomaly:
            self._clock_anomaly = True
            self._alert(now, f"host clock jumped backwards "
                             f"({self._max_now:.3f} -> {now:.3f}); hold, "
                             "nonzero cmd_vel rejected until clock "
                             "returns, bounded-step rebase confirms, "
                             "or human reset")
            self._submit("hold", now)
            self._safe_tick(now)
        if self.learn_clock_offset and step <= self.max_clock_offset_s:
            # cand = (first_now, last_now, count, step_at_first). The
            # step is frozen at first observation: recomputing it at
            # confirmation would under-shift by the observation span.
            # It is approximate if the step predates first observation;
            # the offset learner then corrects any residual while
            # stopped, so approximation cannot cause motion.
            cand = self._host_back_candidate
            if cand is None or now < cand[1] \
                    or now - cand[1] > CLOCK_LEARN_MAX_GAP_S:
                cand = (now, now, 1, step)
            elif now > cand[1]:
                cand = (cand[0], now, cand[2] + 1, cand[3])
            self._host_back_candidate = cand
            if cand[2] >= CLOCK_LEARN_MIN_SAMPLES \
                    and cand[1] - cand[0] >= CLOCK_LEARN_MIN_SPAN_S:
                step = cand[3]
                # Cumulative bound (Cycle 4 closing, queue #5):
                # each host step is bounded, but repeated steps
                # accumulated clock_offset_s past the design bound
                # that replay protection argues from. Refuse a
                # rebase whose cumulative offset would exceed
                # max_clock_offset_s: stay latched/stopped until
                # the clock returns or a human resets. Candidate
                # restarts, so the alert repeats at most once per
                # observation window, not per sample.
                if abs(self.clock_offset_s + step) \
                        > self.max_clock_offset_s:
                    self._host_back_candidate = None
                    self._alert(
                        now,
                        f"host clock step -{step:.3f}s refused: "
                        f"cumulative sender offset would be "
                        f"{self.clock_offset_s + step:+.3f}s, beyond "
                        f"+-{self.max_clock_offset_s}s bound; "
                        "staying stopped (sync clocks / human reset)")
                    self.stats["rejected_clock"] += 1
                    return True
                # Confirmed new host epoch. Shift stored host times
                # and the corrected watermark by the step; sender
                # stamps did not move, so sender-host offset grows
                # by exactly the step. No motion is forwarded here.
                for attr in ("last_cmd_t", "_last_move_forward_t",
                             "_last_reject_stop_t"):
                    v = getattr(self, attr)
                    if v is not None:
                        setattr(self, attr, v - step)
                if self._stamp_watermark is not None:
                    self._stamp_watermark -= step
                self.clock_offset_s += step
                self._max_now = now
                self._clock_anomaly = False
                self._host_back_candidate = None
                self._clock_candidate = []
                self.stats["host_clock_rebases"] += 1
                self._alert(now, f"host clock step -{step:.3f}s "
                                 "confirmed over stopped observation; "
                                 "bridge time state rebased, sender "
                                 f"offset now {self.clock_offset_s:+.3f}s")
                return False
        self.stats["rejected_clock"] += 1
        return True

    def on_cmd_vel(self, twist, now):
        """One cmd_vel sample. Returns True iff forwarded to governor."""
        with self._lock:
            return self._on_cmd_vel(twist, now)

    @staticmethod
    def _presented_stamp(twist):
        """Best-effort finite raw stamp of a presentation, even if
        the packet is otherwise malformed (dict axes, covariance).
        None if absent/non-finite/unparseable. Mirrors the stamp
        precedence of Twist.from_dict."""
        try:
            if isinstance(twist, dict):
                header = twist.get("header", {})
                raw = twist.get("stamp")
                if raw is None and isinstance(header, dict):
                    raw = header.get("stamp")
            else:
                raw = getattr(twist, "stamp", None)
            # Normalise {sec,nanosec} on Twist objects too (Cycle 5
            # closing: that form was not remembered, so the same
            # stamp as float later replayed).
            raw = _parse_stamp(raw)
        except (TypeError, ValueError, AttributeError):
            return None
        if _is_num(raw) and math.isfinite(raw):
            return float(raw)
        return None

    def _on_cmd_vel(self, twist, now):
        # Remember every finite raw stamp on first presentation,
        # whatever the verdict below (Cycle 5): a stamp first shown
        # future/stale/malformed/clock-anomalous must not become
        # acceptable when replayed later under a fresh-looking age
        # or a rebased offset. This sample is judged against the
        # seen-set as it was BEFORE this presentation.
        presented = self._presented_stamp(twist)
        stamp_seen_before = presented is not None and (
            presented in self._seen_stamps
            or (self._overflow_poison_max is not None
                and presented <= self._overflow_poison_max))
        if presented is not None:
            self._remember_stamp(presented, now=now)
        if not _is_num(now) or not math.isfinite(now):
            # NaN now used to be accepted and poison last_cmd_t so the
            # watchdog could never fire. Fail stopped, keep state clean.
            self.stats["rejected_invalid"] += 1
            self._alert(now, "cmd_vel rejected: non-finite host clock; hold")
            self._submit("hold", now)
            self._safe_tick(now)
            return False
        now = float(now)
        # External resumable stop (Cycle 5 closing): governor/
        # dashboard hold left no floor armed, so a delayed
        # pre-hold stream was learned as clock offset and resumed
        # motion. The governor records non-nav2 hold/stop intents
        # (external_hold_seq); on first cmd_vel after it advances,
        # arm an inflated floor (sender estimate + max learnable
        # offset: the hold did not come from the sender epoch, so
        # its sender-time is uncertain by up to the offset bound).
        # In-window fresh stamps still resume at once; only
        # rebase learning waits for stamps to cross the floor.
        seq = self._external_hold_seq()
        if seq > self._seen_external_hold_seq:
            self._seen_external_hold_seq = seq
            self._arm_cancel_floor(
                now, now + self.clock_offset_s
                + self.max_clock_offset_s)
            self._alert(now, "external hold/stop observed: cancel "
                             "floor armed against delayed-stream "
                             "rebase")
        try:
            if isinstance(twist, dict):
                twist = Twist.from_dict(twist)
            vals = (twist.linear_x, twist.linear_y, twist.angular_z)
            extra = (twist.linear_z, twist.angular_x, twist.angular_y)
            stamp = _parse_stamp(twist.stamp)
            frame = twist.frame_id
            covariance = twist.covariance
            # Snapshot: caller mutating the Twist afterwards must not
            # rewrite what the bridge recorded as requested.
            self.last_requested = dataclasses.replace(twist)
        except (TypeError, ValueError, AttributeError) as e:
            # Malformed cmd_vel must stop, not crash the bridge thread.
            self.stats["rejected_invalid"] += 1
            self._alert(now, f"cmd_vel rejected: malformed {e}; stop")
            self._reject_with_stop(now, "malformed-cmd-vel")
            return False
        if self._clock_back(now):
            return False
        if not all(_is_num(v) and math.isfinite(v) for v in vals + extra):
            # NaN/inf/huge-int must never reach the governor as a
            # move request, and must not crash the bridge (R8).
            self.stats["rejected_invalid"] += 1
            self._alert(now, f"cmd_vel rejected: non-finite {vals + extra}; stop")
            self._reject_with_stop(now, "invalid-cmd-vel")
            return False
        vx, vy, vyaw = float(vals[0]), float(vals[1]), float(vals[2])
        is_zero = (math.hypot(vx, vy) <= ZERO_DEADBAND
                   and abs(vyaw) <= ZERO_DEADBAND)
        if any(abs(v) > 1e-9 for v in extra):
            self.stats["rejected_invalid"] += 1
            self._alert(now, f"cmd_vel rejected: ignored axes nonzero "
                             f"(linear.z, angular.x, angular.y)={extra}; stop")
            self._reject_with_stop(now, "ignored-axes-cmd-vel")
            return False
        if not isinstance(frame, str) \
                or frame.lstrip("/") not in self.allowed_frames:
            self.stats["rejected_frame"] += 1
            self._alert(now, f"cmd_vel rejected: frame_id {frame!r} not "
                             f"a base frame {sorted(self.allowed_frames)}; stop")
            self._reject_with_stop(now, "frame-cmd-vel")
            return False
        cov_err = self._covariance_error(covariance)
        if cov_err:
            self.stats["rejected_invalid"] += 1
            self._alert(now, f"cmd_vel rejected: covariance {cov_err}; stop")
            self._reject_with_stop(now, "covariance-cmd-vel")
            return False
        if stamp is None:
            if self.require_stamp and not is_zero:
                self.stats["rejected_stale"] += 1
                self._alert(now, "cmd_vel rejected: unstamped nonzero "
                                 "(require_stamp); stop")
                self._reject_with_stop(now, "unstamped-cmd-vel")
                return False
        else:
            if not _is_num(stamp) or not math.isfinite(stamp):
                self.stats["rejected_stale"] += 1
                self._alert(now, "cmd_vel rejected: non-finite stamp; stop")
                self._reject_with_stop(now, "invalid-stamp-cmd-vel")
                return False
            stamp = float(stamp)
            # Corrected age under the declared/learned sender offset.
            # Boundaries inclusive (pinned by Cycle 1 tests): corrected
            # age exactly stale_s (+uncertainty), or stamp exactly
            # FUTURE_TOLERANCE_S (+uncertainty) ahead, passes.
            age = now - stamp + self.clock_offset_s
            lo, hi = self._age_window()
            if age > hi + 1e-9 or age < lo - 1e-9:
                # Out of window: stale, future, or clock offset/step.
                # Feed the bounded learner while stopped; only the
                # sample completing a consistent rebase proceeds.
                if not self._observe_clock_candidate(
                        stamp, now, is_zero=is_zero):
                    if is_zero:
                        # Future- OR stale-stamped zero (Cycle 5
                        # closing + reviewer 5b): reject-hold
                        # stopped the dog but left the floor
                        # unarmed, so a delayed pre-cancel stream
                        # relearned offset and resumed. A late
                        # cancel is still a cancel: arm the floor.
                        self._arm_cancel_floor(
                            now, max(stamp, now + self.clock_offset_s
                                     + self.max_clock_offset_s),
                            clear_candidate=False)
                    self.stats["rejected_stale"] += 1
                    self._alert(now, f"cmd_vel rejected: corrected stamp "
                                     f"age {age:.3f}s (window "
                                     f"[{lo:.3f},{hi:.3f}]s, offset "
                                     f"{self.clock_offset_s:+.3f}s); stop")
                    self._reject_with_hold(now)
                    return False
                age = now - stamp + self.clock_offset_s
                lo, hi = self._age_window()
                if age > hi + 1e-9 or age < lo - 1e-9:
                    self.stats["rejected_stale"] += 1
                    self._reject_with_hold(now)
                    return False
            else:
                # In-window evidence of the current epoch: a delayed
                # duplicate stream interleaved with this healthy one
                # can never accumulate a rebase candidate.
                self._clock_candidate = []
        if is_zero:
            # Bypass replay/rate/blocked/require-stamp only (above
            # checks already applied). Unstamped zero poisons the
            # watermark in _forward_zero (R3).
            return self._forward_zero(now, stamp)
        if stamp is not None and stamp_seen_before:
            # Exact stamp seen before (Cycle 4/5): replay, even if an
            # offset rebase since then makes it look fresh and above
            # the corrected watermark (paused-stream replay-after-
            # step). Drop like a replay: no heartbeat/intent refresh.
            self.stats["rejected_replay"] += 1
            self._alert(now, f"cmd_vel dropped: stamp {stamp:.3f} "
                             "already seen (replay-after-rebase guard)")
            return False
        if stamp is not None \
                and self._zero_raw_floor is not None \
                and stamp <= self._zero_raw_floor \
                and self._floor_offset_s is not None \
                and abs(self.clock_offset_s
                        - self._floor_offset_s) > 1e-9:
            # Reviewer 5c P1: zero-taught rebase made delayed
            # pre-cancel nonzero look in-window. Below-floor
            # nonzero stays dropped until stamps cross the floor.
            self.stats["rejected_replay"] += 1
            self._alert(now, "cmd_vel dropped: stamp at/below "
                             "cancel floor after offset rebase")
            return False
        corrected_stamp = None if stamp is None \
            else stamp - self.clock_offset_s
        if corrected_stamp is not None \
                and self._stamp_watermark is not None \
                and corrected_stamp <= self._stamp_watermark:
            # Duplicate/out-of-order/replayed stamp. Drop silently-ish:
            # no heartbeat, no intent refresh, no stop (the newer
            # command — possibly a zero — already decided). A replay
            # loop therefore starves heartbeat and the governor stops.
            self.stats["rejected_replay"] += 1
            self._alert(now, f"cmd_vel dropped: corrected stamp "
                             f"{corrected_stamp:.3f} <= watermark "
                             f"{self._stamp_watermark:.3f} "
                             "(duplicate/out-of-order/replay)")
            return False
        if stamp is not None:
            # Watermark + remember every validated nonzero stamp SEEN,
            # before blocked/rate drops (reviewer R3): a rate-dropped
            # move redelivered after a zero cancel must not replay.
            self._stamp_watermark = corrected_stamp
            self._remember_stamp(stamp, now=now)
        if self.blocked:
            self.stats["rejected_blocked"] += 1
            self._alert(now, "cmd_vel rejected: bridge BLOCKED "
                             "(governor hard state; human reset required)")
            return False
        if self._last_move_forward_t is not None \
                and now - self._last_move_forward_t \
                < self.min_cmd_interval_s:
            self.stats["rejected_rate"] += 1
            return False  # burst excess: dropped, zero would bypass
        # Pre-clamp to governor caps, magnitude-aware (stricter than the
        # governor's per-axis cap: diagonal cannot exceed 0.6 m/s total).
        # The governor still re-caps; this only keeps Nav2 honest early.
        speed = math.hypot(vx, vy)
        clamped = False
        if speed > MAX_SPEED:
            vx, vy = vx * MAX_SPEED / speed, vy * MAX_SPEED / speed
            clamped = True
        if abs(vyaw) > MAX_TURN:
            vyaw = math.copysign(MAX_TURN, vyaw)
            clamped = True
        if clamped:
            self.stats["clamped"] += 1
            self._alert(now, f"cmd_vel over cap {vals} clamped to "
                             f"({vx:.2f},{vy:.2f},{vyaw:.2f}) "
                             f"[caps {MAX_SPEED}/{MAX_TURN}]")
        alert_before = self._gov_last_alert()
        try:
            self._body.heartbeat(now)
            ok = self._body.submit(
                Intent("move", vx=vx, vy=vy, vyaw=vyaw, source="nav2",
                       token=self._token), now)
        except Exception as e:
            self.stats["rejected_invalid"] += 1
            self._alert(now, f"cmd_vel forward failed: "
                             f"{type(e).__name__}: {e}; hold")
            self._submit("hold", now)
            self._safe_tick(now)
            return False
        self._safe_tick(now)
        self.last_cmd_t = now
        self._last_move_forward_t = now
        self._bridge_stop_expected = False
        self._last_reject_stop_t = None
        self._stall_reported = False
        # Watermark already advanced when the stamp was seen (R3).
        if ok:
            self.stats["accepted"] += 1
        self._check_disagreement(now, alert_before, moving=True)
        self._last_forward_kind = "move"
        if ok and not self.blocked \
                and self._gov_state() == "MOVING":
            # Only a move that actually moves ends the cancel
            # epoch (reviewer 5d soft-stop; 5c ESTOP). Kind still
            # records the forward for coalescing; floor guards
            # key on the floor itself, not kind.
            self._zero_raw_floor = None
            self._floor_offset_s = None
        return bool(ok)

    @staticmethod
    def _covariance_error(covariance):
        if covariance is None:
            return None
        if isinstance(covariance, (str, bytes)) or not hasattr(
                covariance, "__iter__"):
            return "not a sequence"
        # Length before materialising (R8 flood bound).
        try:
            cov_len = len(covariance)
        except TypeError:
            cov_len = None
        if cov_len is not None and cov_len != 36:
            return f"length {cov_len} != 36"
        import itertools
        cov = list(itertools.islice(iter(covariance), 37))
        if len(cov) != 36:
            return f"length {len(cov)} != 36"
        if not all(_is_num(v) and math.isfinite(v) for v in cov):
            return "non-finite/non-numeric entry"
        diag = [cov[i * 6 + i] for i in range(6)]
        if any(v < 0 for v in diag):
            return f"negative diagonal {diag}"
        # vx, vy, vyaw variances: std beyond the caps means the
        # velocity estimate is noise, not a command. All-zero is the
        # ROS "unknown" convention and is accepted.
        if max(diag[0], diag[1], diag[5]) > MAX_COVARIANCE_VAR:
            return f"variance too large {diag}"
        return None

    def _forward_zero(self, now, stamp):
        """Intentional zero = prompt hold, bypassing blocked/replay/rate
        (a stop must never be filtered), coalesced when repeated."""
        if _is_num(stamp) and math.isfinite(stamp):
            stamp = float(stamp)
            corrected = stamp - self.clock_offset_s
            self._stamp_watermark = corrected \
                if self._stamp_watermark is None \
                else max(self._stamp_watermark, corrected)
            self._remember_stamp(stamp, now=now)
            # Any stamped zero (reviewer 5b): floor=stamp let
            # buffered moves stamped just after it (generated
            # before the cancel arrived, even age<=0.1) cross and
            # relearn. Sender-time at arrival is uncertain by up
            # to the offset bound, so inflate the floor always;
            # in-window fresh stamps still resume at once, only
            # rebase learning waits to cross it (legit step-back
            # resumes later: safety over availability).
            floor = max(stamp, now + self.clock_offset_s
                        + self.max_clock_offset_s)
        else:
            # Unstamped zero: same uncertain sender-time logic.
            floor = (now + self.clock_offset_s
                     + self.max_clock_offset_s)
            # Unstamped/invalid-stamp zero (reviewer R3): poison the
            # watermark to host now (corrected-time domain) so a
            # pre-cancel stamped move cannot replay after this cancel.
            # With a learned offset, legit corrected stamps pass `now`
            # within ~transit, so the old sender-behind penalty
            # (wait the whole offset) no longer applies.
            self._stamp_watermark = now if self._stamp_watermark is None \
                else max(self._stamp_watermark, now)
        # Monotonic until a move forwards or a human resets: a
        # replayed older zero must not lower the floor and reopen
        # the delayed-stream cancel-undo.
        self._zero_raw_floor = floor if self._zero_raw_floor is None \
            else max(self._zero_raw_floor, floor)
        if self._floor_offset_s is None:
            self._floor_offset_s = self.clock_offset_s
        self.last_cmd_t = now
        self._stall_reported = False
        if self._last_forward_kind == "zero" \
                and self._last_zero_forward_t is not None \
                and 0 <= now - self._last_zero_forward_t \
                < REJECT_STOP_COALESCE_S:
            self.stats["rejected_rate"] += 1
            return True  # already held; duplicate zero adds nothing
        alert_before = self._gov_last_alert()
        ok = self._submit("hold", now)
        self._safe_tick(now)
        self._last_forward_kind = "zero"
        self._last_move_forward_t = now
        self._last_zero_forward_t = now
        self.stats["zero_stops"] += 1
        if ok:
            self.stats["accepted"] += 1
        self._check_disagreement(now, alert_before, moving=False)
        return bool(ok)

    def _check_disagreement(self, now, alert_before, moving):
        """Governor wins: record/latch any override of Nav2's request."""
        state = self._gov_state()
        last_alert = self._gov_last_alert()
        new_alert = last_alert if last_alert != alert_before else None
        if state in HARD_BLOCK_STATES:
            if not self.blocked:
                self.stats["disagreements"] += 1
            self.blocked = True
            self.last_disagreement = f"governor state {state}"
            self._alert(now, f"DISAGREEMENT: Nav2 asked to move, governor "
                             f"is {state} — governor wins, bridge BLOCKED "
                             f"until human reset (+ governor ack)")
        elif moving and new_alert:
            # Soft stop (obstacle, voxel stale, battery...): governor
            # cleared the intent; Nav2 must replan and send fresh cmd_vel.
            self.last_disagreement = new_alert[1]
            self.stats["disagreements"] += 1
            self._alert(now, f"DISAGREEMENT (soft): {new_alert[1]} "
                             f"— governor wins, fresh cmd_vel required")
        else:
            self.last_disagreement = None

    def watchdog(self, now):
        """Nav2 stall: no cmd_vel for stall_s after a nonzero command.

        Submits a stop intent through the governor (graded stop). Note
        the governor's own 300 ms heartbeat-stale stop fires first in
        real time; this is the bridge-level record + belt-and-braces.
        After an intentional zero there is nothing to stall-stop.
        Returns True iff a stall/clock anomaly was newly reported."""
        with self._lock:
            if not _is_num(now) or not math.isfinite(now):
                self._alert(now, "watchdog: non-finite clock; hold")
                self._submit("hold", now)
                self._safe_tick(now)
                return True
            now = float(now)
            if self._clock_back(now):
                return True
            if (self.last_cmd_t is None or self._stall_reported
                    or self._last_forward_kind != "move"
                    or now - self.last_cmd_t <= self.stall_s):
                return False
            self._stall_reported = True
            self.stats["stalls"] += 1
            self._alert(now, f"Nav2 stall: no cmd_vel for "
                             f"{now - self.last_cmd_t:.2f}s "
                             f"(> {self.stall_s}s); stop via governor")
            self._submit("stop", now)
            self._safe_tick(now)
            return True

    def tick(self, now):
        with self._lock:
            self.watchdog(now)
            return self._safe_tick(now)

    def reset(self, now):
        """Human reset of the bridge latch. Does NOT ack the governor:
        if the governor still needs ack, motion stays blocked there.
        Also clears the stamp watermark / clock tracking / learned
        offset / seen-stamp set: this is the recovery path after a
        sender/host clock correction, and the only way a replayed old
        stamp could ever be accepted again. A still-offset sender
        simply re-enters stopped observation and re-learns."""
        with self._lock:
            self.blocked = False
            self.last_disagreement = None
            self._stamp_watermark = None
            self._max_now = None
            self._clock_anomaly = False
            self._clock_candidate = []
            self._host_back_candidate = None
            self._seen_stamps = set()
            self._seen_order = deque()
            self.clock_offset_s = self._initial_offset_s
            self.clock_uncertainty_s = 0.0
            self._last_move_forward_t = None
            _was_zero = self._zero_raw_floor is not None
            if not _was_zero:
                self._last_forward_kind = None
            self._last_reject_stop_t = None
            # Cancel floor survives reset (reviewer 5c): reset+
            # ack must not let a still-arriving delayed stream
            # relearn and drive. Re-arm at reset time.
            if _was_zero:
                # Even reset(NaN) (reviewer 5d): floor_offset must
                # not stay at a learned offset the reset discarded.
                if _is_num(now) and math.isfinite(now):
                    self._zero_raw_floor = max(
                        self._zero_raw_floor,
                        float(now) + self._initial_offset_s
                        + self.max_clock_offset_s)
                self._floor_offset_s = self._initial_offset_s
            self._present_times = deque()
            self._overflow_poison_max = None
            self._bridge_stop_expected = False
            self._seen_external_hold_seq = self._external_hold_seq()
            self._last_zero_forward_t = None
            self._stall_reported = False
            self._alert(now, "bridge reset by human (governor ack is separate)")


if __name__ == "__main__":
    print(f"nav2_bridge: rclpy available = {ros2_available()}; "
          f"mode = {'ROS2' if ros2_available() else 'SIM-ONLY'}; "
          f"caps {MAX_SPEED} m/s / {MAX_TURN} rad/s via governor only")

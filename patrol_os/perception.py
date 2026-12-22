"""Perception harness (Phase 3): fake camera + YOLO-shaped interface.

Rules (DECISIONS D-002): LOCAL ONLY — frames and detections never leave
the companion computer; NO face recognition, no identity, no biometrics
(detections are label+confidence+bbox+optional range, nothing else, and
identity-ish labels are dropped on sight). Perception can only
alert / slow / stop — it can never speed the dog up, raise a cap, or
emit motion; its output scales or replaces an intent that still has to
pass the governor. If no real detector backend is available the harness
says "unavailable" and returns no detections — it never fabricates.
UNTESTED on hardware; fake camera only in this phase.
"""
import importlib.util
import math
from dataclasses import dataclass, field

from .redact import safe_exception_text

NO_FACE_RECOGNITION = True
LOCAL_ONLY = True
# Labels that would imply identity/biometrics: dropped, counted, never used.
FORBIDDEN_LABELS = {"face", "face_id", "person_id", "identity",
                    "recognized_person", "biometric"}
# Detector NMS output is bounded in any sane backend (YOLO max_det
# default 300). More than this is a flood/misbehaving backend: the
# policy stops instead of spending unbounded CPU validating it
# (measured pre-fix: 100k detections = ~251 ms in decide() alone,
# half the stale budget, on a fast x86 sandbox CPU).
MAX_DETECTIONS = 300
MAX_HARNESS_DETECTIONS = MAX_DETECTIONS + 1  # policy sees 301>300 and stops; validation stays bounded
# Sentinel label padding an overflow batch to MAX+1 so the policy's
# count cap stops on it. Never a person, never identity; it exists
# because an invalid/forbidden flood otherwise returns [] = clear
# (reviewer R4). Consumers must treat it as "backend flooded".
OVERFLOW_LABEL = "overflow"


@dataclass
class Detection:
    label: str                 # e.g. "person", "dog", "vehicle", "object"
    confidence: float          # 0..1
    bbox: tuple = (0.0, 0.0, 0.0, 0.0)  # x, y, w, h normalized 0..1
    distance_m: float = None   # optional range estimate; None = unknown

    def valid(self):
        # Exception-proof + range-checked: malformed detections are
        # dropped, never crash the loop (a crash issues no stop).
        try:
            label = str(self.label).strip().lower()
            if label in FORBIDDEN_LABELS or any(
                    f in label for f in ("face", "biometric", "identity")):
                return False
            if not (isinstance(self.confidence, (int, float))
                    and not isinstance(self.confidence, bool)
                    and math.isfinite(self.confidence)
                    and 0.0 <= self.confidence <= 1.0):
                return False
            if len(self.bbox) != 4 or not all(
                    isinstance(v, (int, float))
                    and not isinstance(v, bool) and math.isfinite(v)
                    and 0.0 <= v <= 1.0 for v in self.bbox):
                return False
            if self.distance_m is not None and not (
                    isinstance(self.distance_m, (int, float))
                    and not isinstance(self.distance_m, bool)
                    and math.isfinite(self.distance_m)
                    and self.distance_m >= 0):
                return False
            return True
        except Exception:
            return False


@dataclass
class Frame:
    frame_id: int
    t: float
    detections: list = field(default_factory=list)  # fake-camera truth
    source: str = "fake-camera"  # never "real" in this phase


class FakeCamera:
    """Scripted camera: schedule = [(t, [Detection, ...]), ...].

    get_frame(now) returns the latest scheduled frame at or before now
    (empty frame before the first entry). Deterministic, for tests/sim.
    """

    def __init__(self, schedule=()):
        self.schedule = sorted(schedule, key=lambda s: s[0])
        self._id = 0

    def get_frame(self, now):
        dets = []
        for t, d in self.schedule:
            if t <= now:
                dets = list(d)
            else:
                break
        self._id += 1
        return Frame(self._id, now, dets)


class YoloHarness:
    """Detector interface with an honest availability check.

    backend: local callable frame -> [Detection]. A string/URL backend
    is refused (local only, no cloud inference). With no backend, tries
    to see if ultralytics is even installed; if not, status is
    "unavailable" and detect() returns [] — never invented detections.
    Real weights/camera wiring is a later, on-hardware step.
    """

    def __init__(self, backend=None, model_path=None):
        if isinstance(backend, str):
            raise ValueError("perception backend must be a local callable, "
                             "not a URL/path string (local only)")
        if model_path and ("://" in str(model_path)):
            raise ValueError("model_path must be a local file (local only)")
        self._backend = backend
        self.model_path = model_path
        if backend is not None:
            self.status = "fake-backend (sim)"
        elif importlib.util.find_spec("ultralytics") is not None:
            self.status = "ultralytics present, no backend wired (sim)"
        else:
            self.status = "unavailable: ultralytics not installed"
        self.dropped_forbidden = 0
        self.dropped_invalid = 0
        self.dropped_overflow = 0  # truncated detect() calls, not detections
        self.last_error = None

    def detect(self, frame):
        """-> [Detection], forbidden/invalid labels dropped and counted.

        Backend failure RAISES RuntimeError: returning [] would read as
        "clear" to the policy (fail-open). Caller must stop on raise
        (or let the brain die: heartbeat-stale stops via governor).
        Output is capped at MAX_HARNESS_DETECTIONS so a flooding
        backend cannot make downstream validation unbounded; the
        policy itself stops above MAX_DETECTIONS. Overflow is
        counted on TOTAL examined (valid + invalid + forbidden),
        not just valid returned (reviewer R4): 5,000 invalid
        detections used to return [] with dropped_overflow=0 and
        the policy cleared. An overflow batch is padded with
        OVERFLOW_LABEL sentinels to MAX+1 so decide() stops on its
        count cap. Examination itself is bounded: at most
        MAX_HARNESS_DETECTIONS+1 raw items are looked at.
        """
        import itertools
        if self._backend is None:
            # Fake camera carries scripted detections; a real camera
            # with no backend yields nothing, honestly.
            raw = getattr(frame, "detections", []) or []
            if getattr(frame, "source", "") != "fake-camera":
                return []
        else:
            try:
                raw = self._backend(frame)
            except Exception as e:
                self.last_error = safe_exception_text(e)
                raise RuntimeError(
                    f"perception backend failed ({self.last_error}): caller must "
                    f"stop, this is not a clear frame") from None
            if raw is None or isinstance(raw, (str, bytes)):
                self.last_error = f"backend returned {type(raw).__name__}"
                raise RuntimeError(
                    "perception backend returned None/str: caller must "
                    "stop, this is not a clear frame")
        # Type allowlist (Cycle 5 closing B3): dict/bytearray/set/
        # range backends iterated into invalid items and read as
        # [] = clear. Only list/tuple/generator-shaped returns are
        # detection batches; anything else is a backend failure.
        if not isinstance(raw, (list, tuple)) \
                and not hasattr(raw, "__next__"):
            self.last_error = f"backend returned {type(raw).__name__}"
            raise RuntimeError(
                f"perception backend returned {type(raw).__name__}, "
                "not a detection list: caller must stop, this is "
                "not a clear frame")
        try:
            iterator = iter(raw)
        except TypeError as e:
            # Non-iterable backend return (e.g. int) is a backend
            # failure, documented as RuntimeError -- not a raw
            # TypeError escaping the harness (reviewer R4).
            self.last_error = ("backend returned non-iterable "
                               f"{type(raw).__name__}")
            raise RuntimeError(
                "perception backend returned non-iterable: caller "
                "must stop, this is not a clear frame") from e
        out = []
        examined = 0
        overflow = False
        try:
            for d in itertools.islice(iterator,
                                      MAX_HARNESS_DETECTIONS + 1):
                examined += 1
                if examined > MAX_DETECTIONS:
                    # Total raw output exceeds the sane-detector cap,
                    # whatever the valid/invalid mix: flood.
                    overflow = True
                    break
                label = str(getattr(d, "label", "")).strip().lower()
                if label in FORBIDDEN_LABELS or any(
                        f in label for f in ("face", "biometric",
                                             "identity")):
                    self.dropped_forbidden += 1
                    continue
                if not isinstance(d, Detection) or not d.valid():
                    self.dropped_invalid += 1
                    continue
                out.append(d)
        except RuntimeError:
            raise
        except Exception as e:
            # Backend iterator raising mid-stream is a backend
            # failure, not a partial clear frame.
            self.last_error = safe_exception_text(e)
            # from None: chaining would print the raw backend
            # exception (possible secret echo) in any traceback.
            raise RuntimeError(
                f"perception backend iteration failed "
                f"({self.last_error}): caller must stop, this is "
                "not a clear frame") from None
        if overflow:
            self.dropped_overflow += 1
            while len(out) < MAX_HARNESS_DETECTIONS:
                out.append(Detection(OVERFLOW_LABEL, 0.0,
                                     (0.0, 0.0, 0.0, 0.0), None))
        return out

# ---------------------------------------------------------------------------
# Closing-speed person-stop margin model (Deep Cycle 4, Lane C).
#
# ESTIMATE model, not a measurement: no real YOLO/camera/Pi numbers exist
# yet (CLAIMS.md Cycle 2 UNKNOWN: claimed Pi-CPU 5-8 fps, 2-frame confirm
# closes 0.5-0.8 m at 2 m/s closing vs the 1.5 m stop zone). Every input
# is a declared assumption; defaults reuse repo placeholders (command
# latency 0.21 s, brake 0.5 m/s^2 from obstacle.py, both unmeasured).
#
# Worst case modelled: a person crosses into the stop zone just after a
# frame is captured (pop-in / occlusion exit), so the stop decision lands
# confirm_frames frame-intervals later, plus pipeline/command latency.
# The person is assumed to keep walking at person_speed = closing -
# dog_speed through the dog's braking (oblivious-person bound): the
# required zone is the separation at zone entry such that the gap is
# still base_margin_m at the instant the dog reaches standstill. A
# person who keeps walking after that will still arrive -- stopping
# removes the dog's contribution, it cannot create distance.
# ---------------------------------------------------------------------------

def _model_num(v, name, lo=None, lo_exclusive=False):
    if (type(v) not in (int, float)
            or (type(v) is int and abs(v) > 10 ** 15)
            or not math.isfinite(v)):
        raise ValueError(f"{name} must be a finite number")
    v = float(v)
    if lo is not None and (v <= lo if lo_exclusive else v < lo):
        raise ValueError(f"{name} must be {'>' if lo_exclusive else '>='} {lo}")
    return v


@dataclass
class StopMargin:
    fps: float
    confirm_frames: int
    closing_mps: float
    dog_speed_mps: float
    person_speed_mps: float     # max(0, closing - dog_speed)
    latency_s: float
    brake_mps2: float
    base_margin_m: float
    t_decision_s: float         # confirm_frames/fps + latency
    closing_during_decision_m: float
    dog_brake_travel_m: float   # dog_speed^2 / (2*brake)
    person_during_brake_m: float  # person_speed * dog_speed / brake
    required_stop_zone_m: float

    def gap_at_standstill_m(self, zone_m):
        """Gap left when the dog halts if the person entered at zone_m."""
        return _model_num(zone_m, "zone_m", 0.0) - (
            self.required_stop_zone_m - self.base_margin_m)


def stop_margin_model(fps, confirm_frames, closing_mps, dog_speed_mps,
                      latency_s=0.21, brake_mps2=0.5, base_margin_m=0.30):
    """ESTIMATE: required person stop-zone for the given assumptions.

    latency_s is pipeline+command latency *beyond* frame intervals
    (serial inference is already inside 1/fps; do not double-count).
    Raises ValueError on any non-finite/negative input: a margin model
    fed NaN must refuse, never return a small zone.
    """
    fps = _model_num(fps, "fps", 0.0, lo_exclusive=True)
    if type(confirm_frames) is not int or confirm_frames < 1:
        raise ValueError("confirm_frames must be an int >= 1")
    confirm_frames = int(confirm_frames)
    closing = _model_num(closing_mps, "closing_mps", 0.0)
    dog = _model_num(dog_speed_mps, "dog_speed_mps", 0.0)
    latency = _model_num(latency_s, "latency_s", 0.0)
    brake = _model_num(brake_mps2, "brake_mps2", 0.0, lo_exclusive=True)
    base = _model_num(base_margin_m, "base_margin_m", 0.0)
    person = max(0.0, closing - dog)
    t_dec = confirm_frames / fps + latency
    closing_dec = closing * t_dec
    dog_brake = dog * dog / (2.0 * brake)
    person_brake = person * dog / brake
    return StopMargin(
        fps=fps, confirm_frames=confirm_frames, closing_mps=closing,
        dog_speed_mps=dog, person_speed_mps=person, latency_s=latency,
        brake_mps2=brake, base_margin_m=base, t_decision_s=t_dec,
        closing_during_decision_m=closing_dec,
        dog_brake_travel_m=dog_brake,
        person_during_brake_m=person_brake,
        required_stop_zone_m=base + closing_dec + dog_brake + person_brake)


def required_stop_zone_m(fps, confirm_frames, closing_mps, dog_speed_mps,
                         **kw):
    return stop_margin_model(fps, confirm_frames, closing_mps,
                             dog_speed_mps, **kw).required_stop_zone_m


def max_dog_speed_mps(zone_m, fps, confirm_frames, person_speed_mps,
                      latency_s=0.21, brake_mps2=0.5, base_margin_m=0.30,
                      cap_mps=0.6):
    """ESTIMATE: fastest dog speed whose required zone fits zone_m.

    Person speed is held fixed (closing = dog + person). Solves
    base + (v+p)*T + v^2/(2a) + p*v/a <= zone_m for v. Returns 0.0 when
    even a stationary dog does not fit (person closes base+p*T during
    confirmation alone) -- no speed cap fixes that, only a bigger zone
    or faster confirmation. Result is capped at cap_mps (governor cap
    0.6 by default; this function never raises any cap).
    """
    zone = _model_num(zone_m, "zone_m", 0.0)
    fps = _model_num(fps, "fps", 0.0, lo_exclusive=True)
    if type(confirm_frames) is not int or confirm_frames < 1:
        raise ValueError("confirm_frames must be an int >= 1")
    p = _model_num(person_speed_mps, "person_speed_mps", 0.0)
    latency = _model_num(latency_s, "latency_s", 0.0)
    brake = _model_num(brake_mps2, "brake_mps2", 0.0, lo_exclusive=True)
    base = _model_num(base_margin_m, "base_margin_m", 0.0)
    # Governor cap is a hard ceiling (Cycle 4 closing, queue #9):
    # a caller-supplied cap_mps can only lower it, never raise the
    # answer above 0.6 m/s.
    cap = min(_model_num(cap_mps, "cap_mps", 0.0), 0.6)
    t_dec = int(confirm_frames) / fps + latency
    # a2 v^2 + b v + c <= 0
    a2 = 1.0 / (2.0 * brake)
    b = t_dec + p / brake
    c = base + p * t_dec - zone
    if c >= 0:
        return 0.0
    root = (-b + math.sqrt(b * b - 4.0 * a2 * c)) / (2.0 * a2)
    return max(0.0, min(cap, root))


def simulate_approach(policy, fps, closing_mps, start_gap_m,
                      dog_speed_mps=0.6, brake_mps2=0.5, dt=0.001,
                      max_t=30.0):
    """ESTIMATE discrete-event sim: person pops in at start_gap_m and
    walks at closing-dog_speed; dog drives at the person, speed target
    = dog_speed * policy scale, slewing at brake_mps2 either way
    (no instant slow). Frames at fps, worst phase: first frame one
    interval after pop-in. Person always detected when framed (range
    known) -- detection probability is NOT modelled. Ends when the dog
    reaches standstill after a stop decision, on contact (gap<=0), or
    max_t. Returns dict; gap_at_standstill is the margin that matters
    (a still-walking person closes the rest afterwards)."""
    fps = _model_num(fps, "fps", 0.0, lo_exclusive=True)
    closing = _model_num(closing_mps, "closing_mps", 0.0)
    gap = _model_num(start_gap_m, "start_gap_m", 0.0, lo_exclusive=True)
    dog0 = _model_num(dog_speed_mps, "dog_speed_mps", 0.0)
    brake = _model_num(brake_mps2, "brake_mps2", 0.0, lo_exclusive=True)
    dt = _model_num(dt, "dt", 0.0, lo_exclusive=True)
    max_t = _model_num(max_t, "max_t", 0.0)
    if max_t / dt > 5_000_000:
        raise ValueError("max_t/dt too large: bounded sim steps")
    person = max(0.0, closing - dog0)
    dog = dog0
    target = dog0
    t = 0.0
    next_frame = 1.0 / fps
    stop_decided_t = None
    min_gap = gap
    actions = []
    while t < max_t:
        if t >= next_frame - 1e-12:
            det = Detection("person", 0.9, (0.4, 0.2, 0.2, 0.1),
                            distance_m=max(gap, 0.0))
            dec = policy.decide([det], next_frame, next_frame)
            actions.append((round(next_frame, 4), dec.action, dec.scale))
            target = 0.0 if dec.action == "stop" else dog0 * dec.scale
            if dec.action == "stop" and stop_decided_t is None:
                stop_decided_t = next_frame
            next_frame += 1.0 / fps
        # slew dog speed toward target at brake rate
        if dog < target:
            dog = min(target, dog + brake * dt)
        elif dog > target:
            dog = max(target, dog - brake * dt)
        gap -= (dog + person) * dt
        t += dt
        min_gap = min(min_gap, gap)
        if gap <= 0:
            return {"outcome": "contact", "t_s": t, "gap_m": gap,
                    "min_gap_m": min_gap, "stop_decided_t": stop_decided_t,
                    "actions": actions}
        if stop_decided_t is not None and dog <= 0.0:
            return {"outcome": "dog_stopped", "t_s": t, "gap_m": gap,
                    "min_gap_m": min_gap, "stop_decided_t": stop_decided_t,
                    "actions": actions}
    return {"outcome": "timeout", "t_s": t, "gap_m": gap,
            "min_gap_m": min_gap, "stop_decided_t": stop_decided_t,
            "actions": actions}


@dataclass
class PerceptionDecision:
    action: str        # clear|alert|slow|stop
    scale: float       # speed multiplier, always <= 1.0
    reason: str
    persons: int = 0   # confirmed person count (no identity, ever)


class PerceptionPolicy:
    """Detections -> alert/slow/stop, with false-positive confirmation.

    A person must be seen in `confirm_frames` of the last
    `confirm_window` frames before slow/stop engages (a single-frame
    blip only alerts). Confirmed person close (<= stop_m, or bbox
    height >= stop_bbox_h when range unknown) -> stop; nearer than
    slow_m / slow_bbox_h -> slow at slow_scale; otherwise alert.
    Stale frames (age > stale_s) -> stop: blind is not clear.
    """

    def __init__(self, conf_min=0.5, stop_m=1.5, slow_m=3.0,
                 stop_bbox_h=0.6, slow_bbox_h=0.3, slow_scale=0.4,
                 confirm_frames=2, confirm_window=3, stale_s=0.5,
                 assumed_fps=None, assumed_closing_mps=2.0,
                 assumed_dog_speed_mps=0.6, pipeline_latency_s=0.21,
                 brake_mps2=0.5, base_margin_m=0.30,
                 unconfirmed_close_scale=0.15):
        def _fin(v, name):
            if not (type(v) in (int, float)
                    and not (type(v) is int and abs(v) > 10 ** 15)
                    and math.isfinite(v)):
                raise ValueError(f"{name} must be finite")
            return float(v)
        self.conf_min = _fin(conf_min, "conf_min")
        if not 0.0 < self.conf_min <= 1.0:
            raise ValueError("conf_min must be in (0,1] "
                             "(>1 would silently never see a person)")
        self.stop_m, self.slow_m = _fin(stop_m, "stop_m"), _fin(slow_m, "slow_m")
        self.stop_bbox_h = _fin(stop_bbox_h, "stop_bbox_h")
        self.slow_bbox_h = _fin(slow_bbox_h, "slow_bbox_h")
        # scale can only slow: clamp to [0,1] (slow_scale=3 sped up)
        self.slow_scale = max(0.0, min(1.0, _fin(slow_scale, "slow_scale")))
        if self.stop_m < 0 or self.slow_m < self.stop_m:
            raise ValueError("need 0 <= stop_m <= slow_m")
        if not (0.0 <= self.slow_bbox_h <= self.stop_bbox_h <= 1.0):
            raise ValueError("need 0 <= slow_bbox_h <= stop_bbox_h <= 1")
        for v, name in ((confirm_frames, "confirm_frames"),
                        (confirm_window, "confirm_window")):
            if type(v) is not int or v < 1:
                raise ValueError(f"{name} must be an int >= 1")
        self.confirm_frames = int(confirm_frames)
        self.confirm_window = max(self.confirm_frames, int(confirm_window))
        self.stale_s = _fin(stale_s, "stale_s")
        if self.stale_s <= 0:
            raise ValueError("stale_s must be > 0")
        # Dynamic closing-speed zones (Cycle 4): OPT-IN via assumed_fps.
        # None (default) = legacy fixed zones, bit-identical behaviour.
        # When set, effective zones only ever EXPAND from the margin
        # model (max with configured), bbox height thresholds only ever
        # shrink (h ~ 1/distance ESTIMATE), and an unconfirmed person
        # in the effective stop zone slows harder. Nothing here can
        # raise a scale or shrink a zone: no fail-open direction.
        # assumed_fps is a declared worst-case assumption to set from
        # bench results, NOT a measurement; if real fps is lower than
        # assumed, zones are undersized (stale_s still bounds blindness).
        self.assumed_fps = assumed_fps
        self.unconfirmed_close_scale = max(
            0.0, min(self.slow_scale,
                     _fin(unconfirmed_close_scale,
                          "unconfirmed_close_scale")))
        self.stop_m_eff, self.slow_m_eff = self.stop_m, self.slow_m
        self.stop_bbox_h_eff = self.stop_bbox_h
        self.slow_bbox_h_eff = self.slow_bbox_h
        self.margin = None
        self.effective_latency_s = None
        if assumed_fps is not None:
            if _fin(assumed_dog_speed_mps, "assumed_dog_speed_mps") > 0.6:
                raise ValueError("assumed_dog_speed_mps above governor "
                                 "cap 0.6: assumption must be reachable")
            # Stale-age margin (Cycle 4 closing, queue #6):
            # decide() accepts frames up to stale_s old, so sizing
            # zones at pipeline_latency_s alone under-counts the
            # worst accepted frame age. Size with
            # max(pipeline_latency_s, stale_s). Dynamic mode stays
            # opt-in/unwired until bench fps exists.
            if _fin(pipeline_latency_s, "pipeline_latency_s") < 0:
                raise ValueError("pipeline_latency_s must be >= 0")
            self.effective_latency_s = max(
                float(pipeline_latency_s), self.stale_s)
            self.margin = stop_margin_model(
                assumed_fps, self.confirm_frames, assumed_closing_mps,
                assumed_dog_speed_mps,
                latency_s=self.effective_latency_s,
                brake_mps2=brake_mps2, base_margin_m=base_margin_m)
            self.stop_m_eff = max(self.stop_m,
                                  self.margin.required_stop_zone_m)
            # Slow zone starts at least one confirmation span of
            # closing before the stop zone, so a confirmed-slow phase
            # exists before stop is required.
            self.slow_m_eff = max(
                self.slow_m,
                self.stop_m_eff + self.margin.closing_mps
                * self.confirm_frames / self.margin.fps)
            # Bbox thresholds shrink by zone ratio (h ~ 1/distance
            # ESTIMATE) so the range-unknown path expands too --
            # including stop_m=0/slow_m=0 configs (queue #6), where
            # the old `if zone > 0` guards left bbox at legacy
            # thresholds while the range path expanded. A zero
            # configured zone has no distance for its bbox
            # threshold to correspond to, so fall back to the
            # legacy default zone (1.5 m stop / 3.0 m slow) as the
            # reference distance: fail-safe direction only
            # (thresholds only ever shrink).
            stop_ref_m = self.stop_m if self.stop_m > 0 else 1.5
            slow_ref_m = self.slow_m if self.slow_m > 0 else 3.0
            self.stop_bbox_h_eff = min(
                self.stop_bbox_h,
                self.stop_bbox_h * stop_ref_m / self.stop_m_eff)
            self.slow_bbox_h_eff = min(
                self.slow_bbox_h,
                self.slow_bbox_h * slow_ref_m / self.slow_m_eff,
                self.stop_bbox_h_eff)
        self._cfg = {
            "conf_min": self.conf_min,
            "confirm_frames": self.confirm_frames,
            "confirm_window": self.confirm_window,
            "stop_m": self.stop_m, "slow_m": self.slow_m,
            "stop_m_eff": self.stop_m_eff,
            "slow_m_eff": self.slow_m_eff,
            "stop_bbox_h": self.stop_bbox_h,
            "slow_bbox_h": self.slow_bbox_h,
            "stop_bbox_h_eff": self.stop_bbox_h_eff,
            "slow_bbox_h_eff": self.slow_bbox_h_eff,
            "slow_scale": self.slow_scale,
            "stale_s": self.stale_s}
        self._person_history = []  # (frame_t, bool), newest last
        self._last_frame_t = None
        self._held_action = None   # confirmed slow/stop awaiting clear-hold
        self._held_scale = 1.0
        self._clear_streak = 0
        self._last_clear_frame_t = None

    def _params_valid(self):
        # Mutable-attr class (reviewer 5c): mutated conf/zones/
        # confirm must read blind, not clear.
        def fin(v):
            return type(v) in (int, float) and math.isfinite(v)
        g = lambda n: getattr(self, n, None)
        if not (fin(g("conf_min")) and 0 < g("conf_min") <= 1.0):
            return False
        if type(g("confirm_frames")) is not int \
                or not 1 <= g("confirm_frames") <= 10:
            return False
        if type(g("confirm_window")) is not int \
                or not g("confirm_frames") <= g("confirm_window") <= 30:
            return False
        for eff, base in (("stop_m_eff", "stop_m"),
                          ("slow_m_eff", "slow_m")):
            if not (fin(g(eff)) and fin(g(base))
                    and g(eff) >= g(base) >= 0):
                return False
        if not (fin(g("stop_m")) and fin(g("slow_m"))
                and 0.5 <= g("stop_m") <= g("slow_m")):
            return False
        for eff, base in (("stop_bbox_h_eff", "stop_bbox_h"),
                          ("slow_bbox_h_eff", "slow_bbox_h")):
            if not (fin(g(eff)) and fin(g(base))
                    and 0 <= g(eff) <= g(base) <= 1.0):
                return False
        if not (fin(g("slow_scale")) and 0 <= g("slow_scale") <= 1.0):
            return False
        cfg = getattr(self, "_cfg", None)
        if not isinstance(cfg, dict):
            return False
        # Tighten-only vs configured (reviewer 5d in-range mutation).
        if (g("conf_min") > cfg["conf_min"]
                or g("confirm_frames") > cfg["confirm_frames"]
                or g("confirm_window") > cfg["confirm_window"]
                or g("stop_m") < cfg["stop_m"]
                or g("slow_m") < cfg["slow_m"]
                or g("stop_m_eff") < cfg["stop_m_eff"]
                or g("slow_m_eff") < cfg["slow_m_eff"]
                or g("stop_bbox_h") > cfg["stop_bbox_h"]
                or g("slow_bbox_h") > cfg["slow_bbox_h"]
                or g("stop_bbox_h_eff") > cfg["stop_bbox_h_eff"]
                or g("slow_bbox_h_eff") > cfg["slow_bbox_h_eff"]
                or g("slow_scale") > cfg["slow_scale"]
                or not fin(g("stale_s"))
                or g("stale_s") > cfg["stale_s"]):
            return False
        return True

    def decide(self, detections, frame_t, now):
        if not self._params_valid():
            self._person_history = []
            self._clear_streak = 0
            self._last_clear_frame_t = None
            return PerceptionDecision(
                "stop", 0.0,
                "perception params mutated/invalid: blind != clear")
        # Future/NaN timestamps are stale, not eternally fresh.
        age = (now - frame_t) if all(
            isinstance(v, (int, float)) and not isinstance(v, bool)
            and (not isinstance(v, int) or abs(v) <= 10 ** 15)
            and math.isfinite(v) for v in (frame_t, now)) else None
        _stale = getattr(self, "stale_s", None)
        if type(_stale) not in (int, float) \
                or not math.isfinite(_stale) \
                or not 0 < _stale <= 5.0:
            age = None  # mutated stale_s: blind, never eternal-fresh
        if age is None or age < -0.05 or age > _stale:
            self._person_history = []
            self._clear_streak = 0
            self._last_clear_frame_t = None
            return PerceptionDecision(
                "stop", 0.0,
                f"perception frame stale/invalid age={age} "
                f"(limit {self.stale_s}s): blind != clear")
        if isinstance(detections, (str, bytes, bytearray, dict, set)):
            # Wrong-type backend return (reviewer 5b: "person"
            # iterated chars and read clear). Blind, not clear.
            self._person_history = []
            self._clear_streak = 0
            self._last_clear_frame_t = None
            return PerceptionDecision(
                "stop", 0.0, "detections wrong type "
                f"{type(detections).__name__}: blind != clear")
        if detections is None:
            # None = backend failure masquerading as an empty scene.
            self._person_history = []
            self._clear_streak = 0
            self._last_clear_frame_t = None
            return PerceptionDecision(
                "stop", 0.0, "detections is None (backend failure?): "
                "blind != clear")
        try:
            n_det = len(detections)
        except TypeError:
            self._person_history = []
            self._clear_streak = 0
            self._last_clear_frame_t = None
            return PerceptionDecision(
                "stop", 0.0, "detections not a sized collection: stop")
        if n_det > MAX_DETECTIONS:
            self._person_history = []
            self._clear_streak = 0
            self._last_clear_frame_t = None
            return PerceptionDecision(
                "stop", 0.0,
                f"{n_det} detections > cap {MAX_DETECTIONS} "
                f"(flood/misbehaving backend): stop, bounded CPU")
        if self._last_frame_t is not None and frame_t < self._last_frame_t:
            # Replayed/out-of-order frame must not confirm a person
            # (or clear one). Fail closed until monotonic time resumes;
            # a genuine camera clock reset needs a fresh policy.
            self._person_history = []
            self._clear_streak = 0
            self._last_clear_frame_t = None
            return PerceptionDecision(
                "stop", 0.0,
                f"non-monotonic frame_t {frame_t} < "
                f"{self._last_frame_t}: replay/clock fault, stop")
        persons = [d for d in detections
                   if isinstance(d, Detection) and d.valid()
                   and str(d.label).strip().lower() == "person"
                   and d.confidence >= self.conf_min]
        # Same frame counted twice must not confirm: key on frame_t.
        # Confirmation is frame-count based (Cycle 5 closing B2):
        # the old time horizon (stale_s*confirm_window) expired
        # sightings before the next frame at low effective fps, so
        # a close person alerted+crept forever and never stopped.
        # Empty frames still push sightings out of the window, each
        # frame must pass the stale check above, and the watchdog
        # (BodyD tick) stops between frames when they stop coming.
        if frame_t != self._last_frame_t:
            self._last_frame_t = frame_t
            self._person_history.append((frame_t, bool(persons)))
        self._person_history = self._person_history[-self.confirm_window:]
        if not persons:
            # Clear-hold: one dropped frame must not clear a confirmed
            # slow/stop (stop->clear->stop lurch). Require 2 distinct
            # empty frames; same-frame repeats do not advance streak
            # (history append above already dedupes by frame_t, and
            # _clear_streak only counts when frame_t changed -- tracked
            # via _last_clear_frame_t).
            if self._held_action in ("slow", "stop"):
                if getattr(self, "_last_clear_frame_t", None) != frame_t:
                    self._last_clear_frame_t = frame_t
                    self._clear_streak += 1
                if self._clear_streak < 2:
                    return PerceptionDecision(
                        self._held_action, self._held_scale,
                        f"clear-hold {self._clear_streak}/2 empty frames "
                        f"after confirmed {self._held_action}: dropout "
                        "is not departure")
                self._held_action = None; self._clear_streak = 0
            return PerceptionDecision("clear", 1.0, "no person detected")
        # Any person frame (even far/alert) breaks the empty streak:
        # empty -> far person -> empty must not clear a held stop.
        self._clear_streak = 0
        self._last_clear_frame_t = None
        confirmed = (sum(1 for _, seen in self._person_history if seen)
                     >= self.confirm_frames)
        def closeness(d):
            # Worst of range-based and bbox-based: a faulty far range
            # estimate must not override a frame-filling bbox (and a
            # faulty small bbox must not override a close range).
            rank = {"alert": 0, "slow": 1, "stop": 2}
            cands = []
            if d.distance_m is not None and math.isfinite(d.distance_m):
                cands.append("stop" if d.distance_m <= self.stop_m_eff else
                             "slow" if d.distance_m <= self.slow_m_eff
                             else "alert")
            h = d.bbox[3]
            cands.append("stop" if h >= self.stop_bbox_h_eff else
                         "slow" if h >= self.slow_bbox_h_eff else "alert")
            return max(cands, key=lambda a: rank[a])
        worst = max((closeness(d) for d in persons),
                    key=lambda a: {"alert": 0, "slow": 1, "stop": 2}[a])
        if not confirmed:
            # False-positive guard still blocks stop, but an
            # unconfirmed person already in the slow/stop zone slows
            # NOW: at 2 m/s closing, waiting one more frame at full
            # speed to confirm is the expensive error. A one-frame
            # false positive costs a brief slow, not a stop.
            if worst == "stop" and self.margin is not None:
                # Dynamic mode: unconfirmed already inside the
                # (expanded) stop zone slows harder than slow_scale.
                # Still alert, never stop: single-frame FP guard holds.
                scale = self.unconfirmed_close_scale
            elif worst in ("slow", "stop"):
                scale = self.slow_scale
            else:
                scale = 1.0
            return PerceptionDecision(
                "alert", scale,
                "person seen once, unconfirmed (false-positive guard): "
                f"alert only, zone={worst}, scale={scale}",
                persons=len(persons))
        scale = {"alert": 1.0, "slow": self.slow_scale, "stop": 0.0}[worst]
        if worst in ("slow", "stop"):
            self._held_action, self._held_scale = worst, scale
            self._clear_streak = 0; self._last_clear_frame_t = None
        else:
            # Confirmed far/alert person downgrades a held stop
            # (Cycle 5 closing B5): held action was never cleared,
            # so one later empty frame re-armed the old stop.
            self._held_action = None; self._held_scale = 1.0
            self._clear_streak = 0; self._last_clear_frame_t = None
        return PerceptionDecision(
            worst, scale,
            f"confirmed person x{len(persons)}: {worst}",
            persons=len(persons))


def apply_to_intent(intent, decision):
    """Scale/stop an intent per perception. Can only slow or stop:
    scale is clamped to <=1, stop becomes a stop intent, alert/clear
    pass through unchanged. Result still goes through the governor."""
    from .port import Intent
    if getattr(decision, "action", None) not in ("clear", "alert",
                                                  "slow", "stop"):
        return Intent("stop", source=intent.source, token=intent.token)
    if decision.action == "stop":
        return Intent("stop", source=intent.source, token=intent.token)
    # NaN/bool scale must stop, not pass at full speed (min(1, nan)==1).
    if not (isinstance(decision.scale, (int, float))
            and not isinstance(decision.scale, bool)
            and math.isfinite(decision.scale)):
        return Intent("stop", source=intent.source, token=intent.token)
    scale = max(0.0, min(1.0, decision.scale))
    return Intent(intent.kind, vx=intent.vx * scale,
                  vy=intent.vy * scale, vyaw=intent.vyaw * scale,
                  trick=intent.trick, source=intent.source,
                  token=intent.token)

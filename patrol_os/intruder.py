"""Intruder / person-detection pipeline (Lane B) — SIM/MOCK ONLY.

UNTESTED on hardware. No real camera, detector, depth, or pose source
is wired here; inputs are scripted ``Detection`` objects (fake camera /
sim truth) plus a caller-supplied robot pose. Nothing in this module
has been measured on a Go2 Air.

Privacy (D-002, binding): LOCAL ONLY, NO face recognition, NO identity,
NO biometrics, NO voiceprints, NO image/frame retention. A person is
an anonymous, ephemeral tracklet (sequential id that expires and is
never persisted) with a coarse zone/distance bucket. Because identity
is never established, this pipeline can NEVER say "intruder identified"
or "resident recognised": the strongest honest claim is "person in a
restricted zone while armed". A household member in that zone alerts
exactly like a stranger — that is the price of no facial ID, stated
plainly rather than papered over.

Safety: this layer can only alert or request a hold (anyone-can-stop
Intent, source="perception"). It NEVER pursues, approaches, follows,
or speeds up toward a person, never holds an adapter, and never
emits motion. The governor remains the sole motion egress; caps are
unchanged (0.6 m/s / 0.8 rad/s in governor.py). Blind/stale/flooded
input reads as blind (hold), never as "all clear".
"""
import math
from dataclasses import dataclass, field

from .perception import Detection, FORBIDDEN_LABELS, MAX_DETECTIONS
from .port import Intent, Pose
from .redact import sanitize_log_text

SIM_ONLY = True
NO_FACE_RECOGNITION = True
LOCAL_ONLY = True
NO_PURSUIT = True

# Bounded state: a flooding/misbehaving backend must not grow memory
# or CPU without limit (same reasoning as perception.MAX_DETECTIONS).
MAX_TRACKS = 32
MAX_EVENTS = 256
MAX_ZONES = 32

_ZONE_KINDS = ("restricted", "allowed", "public")
# Alert levels, weakest to strongest. "alert" is the ceiling: there
# is deliberately no level that authorises motion toward a person.
_LEVELS = ("info", "warn", "alert")


def _finite(v):
    return type(v) in (int, float) and math.isfinite(v)


def _dist_bucket(distance_m):
    """Coarse bucket only — exact range/bbox never enter the event log."""
    if distance_m is None or not _finite(distance_m):
        return "unknown"
    if distance_m <= 1.5:
        return "close"
    if distance_m <= 3.0:
        return "near"
    if distance_m <= 8.0:
        return "mid"
    return "far"


@dataclass(frozen=True)
class Zone:
    """Axis-aligned rectangle in dock frame (metres), SIM geometry.

    kind: restricted (person while armed = alert), allowed (person
    expected; info only), public (person expected; info only).
    Real zone projection from a moving camera is UNKNOWN/unbuilt:
    these rectangles are only as good as the pose+range estimate fed
    to the pipeline, which is uncalibrated until hardware tests.
    """
    name: str
    kind: str
    x_min: float
    y_min: float
    x_max: float
    y_max: float

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("zone name must be a non-empty string")
        if self.kind not in _ZONE_KINDS:
            raise ValueError(f"zone kind must be one of {_ZONE_KINDS}")
        for v in (self.x_min, self.y_min, self.x_max, self.y_max):
            if not _finite(v):
                raise ValueError("zone bounds must be finite numbers")
        if not (self.x_min <= self.x_max and self.y_min <= self.y_max):
            raise ValueError("zone bounds inverted (min > max)")

    def contains(self, x, y):
        return self.x_min <= x <= self.x_max and \
            self.y_min <= y <= self.y_max


@dataclass
class PersonEvent:
    """One privacy-minimal pipeline event. No identity fields exist.

    track_id is an ephemeral in-memory sequence number (expires with
    the tracklet, never persisted, meaningless across restarts).
    distance is a coarse bucket; bbox/frame/image are never stored.
    """
    t: float
    kind: str          # person_seen|person_confirmed|zone_restricted|
                       # loitering|approaching|person_left|blind|
                       # clock_invalid|disarmed_person
    level: str         # info|warn|alert
    zone: str = "unknown"
    track_id: int = 0
    persons: int = 0
    distance_bucket: str = "unknown"
    detail: str = ""
    sim: bool = True   # SIM label on every event, always

    def to_dict(self):
        return {"t": self.t, "kind": self.kind, "level": self.level,
                "zone": sanitize_log_text(self.zone, 64),
                "track_id": self.track_id, "persons": self.persons,
                "distance_bucket": self.distance_bucket,
                "detail": sanitize_log_text(self.detail, 256),
                "sim": True, "source": "SIM/MOCK intruder pipeline"}


@dataclass
class _Track:
    track_id: int
    first_t: float
    last_t: float
    sightings: int = 0
    confirmed: bool = False
    zone: str = "unknown"
    zone_kind: str = "unknown"
    zone_since: float = 0.0
    last_xy: tuple = None        # estimated dock-frame pos or None
    last_distance_m: float = None
    alerted_at: float = None     # last warn/alert emission (cooldown)
    loiter_alerted: bool = False
    approach_alerted: bool = False
    # Bounded (t, distance) history for approach-rate estimation.
    dist_hist: list = field(default_factory=list)


@dataclass
class IntruderDecision:
    """Pipeline output. action: none|alert|hold — never move/pursue."""
    action: str
    level: str                 # info|warn|alert (strongest this frame)
    events: list = field(default_factory=list)
    persons: int = 0
    confirmed_persons: int = 0
    reason: str = ""
    sim: bool = True

    def hold_intent(self):
        """Anyone-can-stop hold for BodyD/governor, or None.

        source="perception" is stop-only at the governor; this layer
        holds no motion token and cannot mint an actuating intent.
        """
        if self.action != "hold":
            return None
        return Intent("hold", source="perception")


class IntruderPipeline:
    """Detections + pose -> anonymous tracklets -> zone events/alerts.

    Person position estimate (ESTIMATE, uncalibrated): bearing from
    bbox centre-x under an assumed horizontal FOV, range from
    Detection.distance_m, rotated by pose yaw. If range is unknown
    the position is unknown and zone classification is honestly
    "unknown" (person event only, no restricted-zone escalation).
    A faulty far range cannot hide a frame-filling bbox from the
    underlying PerceptionPolicy — that stop path is separate and
    unchanged; this pipeline only adds alerting on top.

    Armed windows: [(start_min, end_min)] minutes after midnight,
    overnight allowed. Outside them (disarmed) persons are info
    events, never alerts. armed=None means always armed. An invalid
    clock yields clock_invalid + no armed classification (the
    pipeline does not guess whether it is armed).
    """

    def __init__(self, zones=(), armed_windows=None, conf_min=0.5,
                 confirm_frames=2, confirm_window=3, stale_s=0.5,
                 fov_deg=90.0, loiter_s=30.0, approach_mps=0.8,
                 close_m=1.5, alert_cooldown_s=60.0,
                 track_expiry_s=5.0, assoc_m=1.5):
        zones = list(zones)
        if len(zones) > MAX_ZONES:
            raise ValueError(f"at most {MAX_ZONES} zones")
        if not all(isinstance(z, Zone) for z in zones):
            raise ValueError("zones must be Zone objects")
        names = [z.name for z in zones]
        if len(set(names)) != len(names):
            raise ValueError("zone names must be unique")
        self.zones = zones
        if armed_windows is not None:
            armed_windows = list(armed_windows)
            for w in armed_windows:
                if not isinstance(w, (tuple, list)) or len(w) != 2 \
                        or not all(_finite(v) and 0 <= v <= 1440
                                   for v in w):
                    raise ValueError(f"bad armed window {w!r}")
        self.armed_windows = armed_windows
        if not (_finite(conf_min) and 0.0 < conf_min <= 1.0):
            raise ValueError("conf_min must be in (0,1]")
        self.conf_min = float(conf_min)
        for v, name in ((confirm_frames, "confirm_frames"),
                        (confirm_window, "confirm_window")):
            if type(v) is not int or v < 1:
                raise ValueError(f"{name} must be an int >= 1")
        self.confirm_frames = confirm_frames
        self.confirm_window = max(confirm_frames, confirm_window)
        for v, name, lo in ((stale_s, "stale_s", 0.0),
                            (loiter_s, "loiter_s", 0.0),
                            (approach_mps, "approach_mps", 0.0),
                            (close_m, "close_m", 0.0),
                            (alert_cooldown_s, "alert_cooldown_s", 0.0),
                            (track_expiry_s, "track_expiry_s", 0.0),
                            (assoc_m, "assoc_m", 0.0)):
            if not (_finite(v) and v > lo):
                raise ValueError(f"{name} must be finite > {lo}")
            setattr(self, name, float(v))
        if not (_finite(fov_deg) and 0.0 < fov_deg < 360.0):
            raise ValueError("fov_deg must be in (0,360) (assumed, "
                             "uncalibrated)")
        self.fov_deg = float(fov_deg)
        self._tracks = {}          # track_id -> _Track
        self._next_track_id = 1
        self._events = []          # bounded ring, privacy-minimal
        self._last_frame_t = None
        self._frame_person_seen = []  # bool per frame, confirm window
        self.dropped_forbidden = 0
        self._zone_alerted_at = {}  # zone -> t, survives tracks

    # -- helpers -----------------------------------------------------
    def _armed(self, minute_of_day):
        """True/False, or None when the clock cannot be trusted."""
        if self.armed_windows is None:
            return True
        if not (_finite(minute_of_day)
                and 0 <= minute_of_day < 1440):
            return None
        m = minute_of_day % 1440
        for start, end in self.armed_windows:
            if start <= end:
                if start <= m < end:
                    return True
            elif m >= start or m < end:   # overnight window
                return True
        return False

    def _estimate_xy(self, det, pose):
        """ESTIMATE dock-frame person position, or None if unknown."""
        if det.distance_m is None or pose is None:
            return None
        if not all(_finite(v) for v in (pose.x, pose.y, pose.yaw)):
            return None
        cx = det.bbox[0] + det.bbox[2] / 2.0
        bearing = pose.yaw + (0.5 - cx) * math.radians(self.fov_deg)
        return (pose.x + det.distance_m * math.cos(bearing),
                pose.y + det.distance_m * math.sin(bearing))

    def _zone_for(self, xy):
        if xy is None:
            return "unknown", "unknown"
        # Restricted wins overlaps: fail toward alerting, and say so.
        hits = [z for z in self.zones if z.contains(*xy)]
        if not hits:
            return "outside_zones", "public"
        for kind in ("restricted", "allowed", "public"):
            for z in hits:
                if z.kind == kind:
                    return z.name, z.kind
        return hits[0].name, hits[0].kind  # unreachable

    def _emit(self, events, ev):
        events.append(ev)
        self._events.append(ev)
        if len(self._events) > MAX_EVENTS:
            del self._events[:len(self._events) - MAX_EVENTS]

    def events(self):
        """Bounded, privacy-minimal event log (dicts, SIM-labelled)."""
        return [e.to_dict() for e in self._events]

    def purge(self):
        """Drop all tracklets/events (privacy: nothing persists)."""
        self._tracks.clear()
        self._events.clear()
        self._frame_person_seen.clear()

    def _blind(self, now, reason):
        events = []
        t = now if _finite(now) else 0.0
        self._emit(events, PersonEvent(
            t, "blind", "warn", detail=f"SIM: {reason}; blind != clear"))
        return IntruderDecision("hold", "warn", events,
                                reason=f"blind: {reason}")

    # -- main --------------------------------------------------------
    def observe(self, detections, frame_t, now, pose=None,
                minute_of_day=None):
        """One frame -> IntruderDecision. Never raises on bad input:
        malformed/stale/flooded input is blind (hold), not clear."""
        if not (_finite(frame_t) and _finite(now)):
            return self._blind(now, "non-finite frame/clock time")
        age = now - frame_t
        if age < -0.05 or age > self.stale_s:
            return self._blind(now, f"stale/future frame age={age:.3f}s")
        if pose is not None and not all(
                _finite(getattr(pose, a, None))
                for a in ("x", "y", "yaw")):
            # Reviewer 2026-12-21: pose=object() raised AttributeError
            # despite the never-raises contract. Malformed pose is
            # blind (hold), not a crash and not "unknown zone, carry on".
            return self._blind(now, "malformed pose (x/y/yaw not "
                                    "finite numbers)")
        if isinstance(detections, (str, bytes, bytearray, dict, set)) \
                or detections is None:
            return self._blind(now, "detections wrong type/None "
                                    "(backend failure?)")
        try:
            n_det = len(detections)
        except TypeError:
            return self._blind(now, "detections not a sized collection")
        if n_det > MAX_DETECTIONS:
            return self._blind(now, f"{n_det} detections > cap "
                                    f"{MAX_DETECTIONS} (flood)")
        if self._last_frame_t is not None and frame_t < self._last_frame_t:
            return self._blind(now, "non-monotonic frame_t "
                                    "(replay/clock fault)")
        same_frame = (frame_t == self._last_frame_t)
        self._last_frame_t = frame_t

        persons = []
        for d in detections:
            if not isinstance(d, Detection):
                continue
            label = str(d.label).strip().lower()
            if label in FORBIDDEN_LABELS or any(
                    f in label for f in ("face", "biometric", "identity")):
                # Identity-ish labels are dropped on sight (D-002),
                # counted, never tracked or logged with a value.
                self.dropped_forbidden += 1
                continue
            if label == "person" and d.valid() \
                    and d.confidence >= self.conf_min:
                persons.append(d)

        armed = self._armed(minute_of_day)
        events = []
        if armed is None and persons:
            self._emit(events, PersonEvent(
                now, "clock_invalid", "warn", persons=len(persons),
                detail="SIM: clock invalid; armed state unknown, "
                       "no intruder classification guessed"))

        if not same_frame:
            self._frame_person_seen.append(bool(persons))
            self._frame_person_seen = \
                self._frame_person_seen[-self.confirm_window:]
        frame_confirmed = sum(self._frame_person_seen) \
            >= self.confirm_frames

        # Expire stale tracklets -> person_left (info only).
        for tid in [t for t, tr in self._tracks.items()
                    if now - tr.last_t > self.track_expiry_s]:
            tr = self._tracks.pop(tid)
            if tr.confirmed:
                self._emit(events, PersonEvent(
                    now, "person_left", "info", zone=tr.zone,
                    track_id=tid,
                    detail="SIM: anonymous tracklet expired; "
                           "identity never known"))

        # Associate detections to tracklets by estimated position
        # (greedy nearest within assoc_m); position-unknown persons
        # associate to the single position-unknown track if present.
        used = set()
        matched = []
        for det in persons:
            xy = self._estimate_xy(det, pose)
            best, best_d = None, None
            for tid, tr in self._tracks.items():
                if tid in used:
                    continue
                if xy is None or tr.last_xy is None:
                    if xy is None and tr.last_xy is None:
                        best, best_d = tid, 0.0
                    continue
                dist = math.hypot(xy[0] - tr.last_xy[0],
                                  xy[1] - tr.last_xy[1])
                if dist <= self.assoc_m and \
                        (best_d is None or dist < best_d):
                    best, best_d = tid, dist
            if best is None:
                if len(self._tracks) >= MAX_TRACKS:
                    # Bounded: extra persons still count in the
                    # decision, they just get no tracklet.
                    matched.append((None, det, xy))
                    continue
                best = self._next_track_id
                self._next_track_id += 1
                self._tracks[best] = _Track(best, now, now,
                                            zone_since=now)
                self._emit(events, PersonEvent(
                    now, "person_seen", "info", track_id=best,
                    persons=len(persons),
                    distance_bucket=_dist_bucket(det.distance_m),
                    detail="SIM: anonymous person seen "
                           "(unconfirmed, no identity)"))
            used.add(best)
            matched.append((best, det, xy))

        strongest = "info"
        action = "none"
        confirmed_count = 0
        for tid, det, xy in matched:
            if tid is None:
                continue
            tr = self._tracks[tid]
            if not same_frame or tr.sightings == 0:
                tr.sightings += 1
            tr.last_t = now
            zone_name, zone_kind = self._zone_for(xy)
            if zone_name != tr.zone:
                tr.zone, tr.zone_kind = zone_name, zone_kind
                tr.zone_since = now
                tr.loiter_alerted = False
            tr.last_xy = xy
            tr.last_distance_m = det.distance_m
            if det.distance_m is not None and not same_frame:
                tr.dist_hist.append((now, float(det.distance_m)))
                tr.dist_hist = [(t, d) for t, d in tr.dist_hist
                                if now - t <= 3.0][-32:]
            # Confirmation needs both per-track sightings and the
            # frame-level false-positive guard.
            was = tr.confirmed
            tr.confirmed = tr.sightings >= self.confirm_frames \
                and frame_confirmed
            if tr.confirmed:
                confirmed_count += 1
            if tr.confirmed and not was:
                self._emit(events, PersonEvent(
                    now, "person_confirmed", "info", zone=zone_name,
                    track_id=tid, persons=len(persons),
                    distance_bucket=_dist_bucket(det.distance_m),
                    detail="SIM: anonymous person confirmed "
                           "(no identity, no facial ID)"))

            if not tr.confirmed:
                continue
            zone_last = self._zone_alerted_at.get(zone_name)
            cooldown_ok = (tr.alerted_at is None or
                           now - tr.alerted_at
                           >= self.alert_cooldown_s) and (
                zone_last is None
                or now - zone_last >= self.alert_cooldown_s)
            dwell = now - tr.zone_since

            if armed is False:
                if cooldown_ok:
                    tr.alerted_at = now
                    self._emit(events, PersonEvent(
                        now, "disarmed_person", "info", zone=zone_name,
                        track_id=tid, persons=len(persons),
                        distance_bucket=_dist_bucket(det.distance_m),
                        detail="SIM: person while disarmed; "
                               "info only, no alert"))
                continue
            if armed is None:
                continue  # clock_invalid already emitted; no guessing

            # Armed from here. Restricted zone is the alert trigger;
            # allowed/public/outside/unknown zones never alert on
            # presence alone (close approach still warns below).
            if zone_kind == "restricted":
                strongest = "alert"
                if action == "none":
                    action = "alert"
                if cooldown_ok:
                    tr.alerted_at = now
                    self._zone_alerted_at[zone_name] = now
                    self._emit(events, PersonEvent(
                        now, "zone_restricted", "alert",
                        zone=zone_name, track_id=tid,
                        persons=len(persons),
                        distance_bucket=_dist_bucket(det.distance_m),
                        detail="SIM: person in restricted zone while "
                               "armed (identity unknown; resident "
                               "alerts identically — no facial ID)"))
                if dwell >= self.loiter_s and not tr.loiter_alerted:
                    tr.loiter_alerted = True
                    strongest = "alert"
                    if action == "none":
                        action = "alert"
                    self._emit(events, PersonEvent(
                        now, "loitering", "alert", zone=zone_name,
                        track_id=tid, persons=len(persons),
                        distance_bucket=_dist_bucket(det.distance_m),
                        detail=f"SIM: person dwelling in restricted "
                               f"zone >= {self.loiter_s:.0f}s"))
            # Approach: range closing fast, or already very close.
            # Response is warn + hold request — never move toward.
            closing = None
            if len(tr.dist_hist) >= 2:
                (t0, d0), (t1, d1) = tr.dist_hist[0], tr.dist_hist[-1]
                if t1 > t0:
                    closing = (d0 - d1) / (t1 - t0)
            close = det.distance_m is not None \
                and det.distance_m <= self.close_m
            if close or (closing is not None
                         and closing >= self.approach_mps):
                if _LEVELS.index(strongest) < _LEVELS.index("warn"):
                    strongest = "warn"
                action = "hold"  # hold outranks alert-only
            if (close or (closing is not None
                          and closing >= self.approach_mps)) \
                    and not tr.approach_alerted:
                tr.approach_alerted = True
                self._emit(events, PersonEvent(
                    now, "approaching", "warn", zone=zone_name,
                    track_id=tid, persons=len(persons),
                    distance_bucket=_dist_bucket(det.distance_m),
                    detail="SIM: person close/closing fast; hold "
                           "requested, no pursuit/approach ever"))
            if not close and (closing is None
                              or closing < self.approach_mps):
                tr.approach_alerted = False  # re-arm after retreat

        if action == "alert" and strongest == "info":
            strongest = "alert"
        reason = ("SIM: " + ("; ".join(e.kind for e in events)
                             if events else "no person event"))
        return IntruderDecision(action, strongest, events,
                                persons=len(persons),
                                confirmed_persons=confirmed_count,
                                reason=reason)

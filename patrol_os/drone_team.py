"""Drone + dog team coordination — SIM/MOCK ONLY.

UNTESTED on any aircraft. No DJI SDK is imported, no radio is touched,
and RealDJIAdapter refuses every arm/takeoff/flight/land call, exactly
like RealWebRTCAdapter refuses dog motion (port.py). Nothing here is a
flight-safety, Part 107, Remote ID, or airspace-compliance claim: the
attestation flags below are operator-supplied booleans the SIM checks
for presence/freshness, not verification of a certificate, a RID
broadcast, VLOS, lighting, or a waiver. A human pilot, current FAA
rules, and the aircraft manufacturer's limits govern any real flight;
this module must not be wired to a real aircraft without that review.

Architecture mirrors the dog stack:
  TeamPlanner (pure plans/tasks, holds no adapter, no egress)
      -> DroneGovernor (SOLE drone egress; caps/geofence/battery/
         weather/link-loss/attestation/deconfliction, fail-closed)
      -> DroneAdapter (MockDroneAdapter in sim; RealDJIAdapter stub)
  Dog tasks returned by TeamPlanner still go through the existing
  RouteFollower -> BodyD -> Governor path; dog caps stay 0.6 m/s /
  0.8 rad/s (governor.MAX_SPEED/MAX_TURN, imported, never redefined).

Drone caps (SIM policy, stricter than Part 107 ceilings):
  altitude default max 60 m, HARD cap 120 m (below 400 ft = 121.92 m);
  speed default max 8 m/s, hard cap 15 m/s; climb default 3, hard 5.
Config above a hard cap raises at construction (loud, like a bad
geofence); intent speed/climb are clamped, intent altitude above the
configured max is refused (a target is explicit, not a set-point).
Weather reuses planner.WeatherGate (Columbia/manual pattern) with
drone-stricter requirements: gust and weather_code must be present
and wet_ground explicitly False, gust hold at 30 km/h (dog: 40).
Hard caps survive attribute mutation (setters clamp to the hard cap;
malformed mutation fails closed to 0). VLOS attestation is bounded by
MAX_VLOS_M operator distance to the commanded target/ring. Adapter
error returns are refusals, and takeoff cross-checks adapter state.
Deconfliction is path-based (segment/ring closest approach with
interpolated altitude), not target-only; a goto back inside the fence
from outside is a recovery, not a fence violation.

Person tracks are anonymous by construction: ids must match
trk-<token>, the track dataclass has no identity fields, and any
face/name/embedding input is rejected. No face identification, no
biometrics, no identity inference anywhere in this module.
"""
import math
import re
import secrets
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from .governor import (MAX_NOW_S, MAX_SPEED, MAX_TURN, dist_to_polygon_edge,
                       point_in_polygon)
from .planner import WeatherGate, WeatherObservation, _seg_crosses, _seg_seg_dist

SIM_LABEL = "SIM-ONLY drone team, UNTESTED on any aircraft"
HARD_MAX_ALT_M = 120.0        # < 400 ft (121.92 m); never configurable up
DEFAULT_MAX_ALT_M = 60.0
HARD_MAX_SPEED_MPS = 15.0
DEFAULT_MAX_SPEED_MPS = 8.0
HARD_MAX_CLIMB_MPS = 5.0
DEFAULT_MAX_CLIMB_MPS = 3.0
TELEMETRY_STALE_S = 1.0       # drone pose/battery freshness (SIM)
LINK_LOSS_S = 3.0             # no link this long -> RTH/land decision
TRACK_TTL_S = 30.0            # anonymous person-track stale expiry
MAX_TRACK_TTL_S = 300.0       # TTL can never be configured to forever
MAX_VLOS_M = 500.0            # SIM VLOS bound: operator->target/ring
MIN_DOG_STANDOFF_M = 3.0      # dog never dispatched onto a person
ATTESTATION_TTL_S = 8 * 3600.0
# SIM energy placeholder for the link-loss RTH-vs-land choice only
# (ESTIMATE, uncalibrated on any aircraft): pct per metre home.
RTH_PCT_PER_M = 0.15

KNOWN_KINDS = ("takeoff", "goto", "hover", "orbit", "rth", "land",
               "hold", "disarm")
# Actuating kinds accepted only from these local producer labels.
# hold/rth/land are anyone-can-stop class: accepted from any source,
# no attestation gate (a failsafe must not expire mid-flight).
LOCAL_FLIGHT_SOURCES = frozenset({"team-planner", "operator", "brain"})
ANYONE_SAFE_KINDS = ("hold", "rth", "land")
_IDENTITY_KEYS = frozenset({
    "face_id", "face", "name", "identity", "embedding", "biometric",
    "person_id", "ssn", "email", "phone", "plate", "license_plate",
    "face_embedding", "faceprint", "gait_id", "gait", "person_name",
    "full_name", "voiceprint", "fingerprint", "iris", "retina",
    "dob", "date_of_birth", "address", "username", "account_id"})
# Detection/alert dicts may carry ONLY these fields; any other key
# (identity synonym or not) is rejected, never silently ignored.
_EVENT_KEYS = frozenset({"x", "y", "confidence", "t", "track_id"})
_THUNDER_CODES = frozenset({95, 96, 99})  # planner._WMO_THUNDER
_TRACK_ID_RE = re.compile(r"^trk-[A-Za-z0-9_-]{4,32}$")


def _num(v):
    """Exact-type finite number, bounded (governor._is_num pattern:
    bool/float-subclass/huge-int/NaN/inf all fail closed)."""
    return (type(v) in (int, float)
            and (type(v) is not int or abs(v) <= 10 ** 15)
            and math.isfinite(v))


def _bool(v):
    return type(v) is bool


def _valid_now(now):
    return _num(now) and abs(now) <= MAX_NOW_S


def _fresh(t, now, limit):
    return _num(t) and _valid_now(now) and 0.0 <= now - t <= limit


def _validate_fence(poly):
    """Geofence validation mirroring governor._validate_geofence:
    >=3 finite vertices, no self-intersection; raises at config."""
    if poly is None:
        return None
    try:
        raw = list(poly)
    except TypeError:
        raise ValueError("geofence must be an iterable of (x, y) or None")
    pts = []
    for p in raw:
        try:
            x, y = p
        except (TypeError, ValueError):
            raise ValueError(f"geofence vertex malformed: {p!r}")
        if not (_num(x) and _num(y)):
            raise ValueError(f"geofence vertex not finite numeric: {p!r}")
        pts.append((float(x), float(y)))
    if len(pts) < 3:
        raise ValueError("geofence needs >=3 vertices (or None)")
    n = len(pts)
    for i in range(n):
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue
            if _seg_crosses(pts[i], pts[(i + 1) % n],
                            pts[j], pts[(j + 1) % n]):
                raise ValueError("geofence is self-intersecting")
    return pts


def _point_ok(x, y, fence, margin):
    if fence is None:
        return False  # no fence = no flight in SIM (fail-closed)
    return (point_in_polygon(x, y, fence)
            and dist_to_polygon_edge(x, y, fence) > margin)


def _segment_ok(a, b, fence, margin):
    """Whole segment inside fence with margin (concave-safe)."""
    if fence is None:
        return False
    if not (_point_ok(a[0], a[1], fence, margin)
            and _point_ok(b[0], b[1], fence, margin)):
        return False
    n = len(fence)
    for i in range(n):
        c, d = fence[i], fence[(i + 1) % n]
        if _seg_crosses(a, b, c, d):
            return False
        if _seg_seg_dist(a, b, c, d) <= margin:
            return False
    return True


def _segment_ok_or_recovery(a, b, fence, margin):
    """Segment inside fence, OR a recovery leg: current point outside
    the fence/margin and target back inside it. Stranding a drifted
    drone outside by refusing the way home is the worse failure; the
    target itself must still be provably inside with margin."""
    if _segment_ok(a, b, fence, margin):
        return True
    return (fence is not None
            and not _point_ok(a[0], a[1], fence, margin)
            and _point_ok(b[0], b[1], fence, margin))


def _closest_on_segment(px, py, a, b):
    """-> (distance, t) of closest approach of point to segment a-b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    denom = dx * dx + dy * dy
    t = 0.0 if denom == 0 else max(
        0.0, min(1.0, ((px - a[0]) * dx + (py - a[1]) * dy) / denom))
    return math.hypot(px - (a[0] + t * dx), py - (a[1] + t * dy)), t


def _ring_ok(cx, cy, radius, fence, margin):
    """Whole orbit ring inside fence with margin, analytically: the
    centre must be inside and farther than radius+margin from every
    fence edge (disk containment; sample points can straddle a dog,
    a notch, or the boundary between samples). No fence = not ok."""
    if fence is None or not _point_ok(cx, cy, fence, margin):
        return False
    return dist_to_polygon_edge(cx, cy, fence) > radius + margin


def _parse_xy(v):
    """Strict (x, y) finite pair or None (malformed never crashes)."""
    try:
        x, y = v
    except (TypeError, ValueError):
        return None
    return (float(x), float(y)) if _num(x) and _num(y) else None


def _is_thunder(obs):
    """Thunder/lightning in a weather observation (land-now class).
    Malformed fields are not thunder; the weather gate holds on them
    separately."""
    code = getattr(obs, "weather_code", None)
    if type(code) is int and code in _THUNDER_CODES:
        return True
    km = getattr(obs, "lightning_km", None)
    return _num(km) and 0 <= km < 16.0


# ---------------------------------------------------------------- adapters
@dataclass
class DroneState:
    x: float = 0.0
    y: float = 0.0
    alt_m: float = 0.0
    battery_pct: float = 100.0
    armed: bool = False
    airborne: bool = False
    connected: bool = True
    source: str = "mock"  # mock|real-stub — never claim real in mock


class DroneAdapter(ABC):
    """Only DroneGovernor may hold/call an adapter (sole egress)."""
    @abstractmethod
    def arm(self): ...
    @abstractmethod
    def takeoff(self, alt_m): ...
    @abstractmethod
    def goto(self, x, y, alt_m, speed_mps): ...
    @abstractmethod
    def hover(self): ...
    @abstractmethod
    def orbit(self, x, y, alt_m, radius_m, speed_mps): ...
    @abstractmethod
    def rth(self): ...
    @abstractmethod
    def land(self): ...
    @abstractmethod
    def disarm(self): ...
    @abstractmethod
    def state(self) -> DroneState: ...


class MockDroneAdapter(DroneAdapter):
    """Simulated aircraft: records commands, integrates state crudely
    (goto/orbit set pose instantly; no flight dynamics claimed)."""
    def __init__(self, battery_pct=100.0, x=0.0, y=0.0):
        self.commands = []
        self._s = DroneState(x=float(x), y=float(y),
                             battery_pct=battery_pct)

    def _log(self, name, *a):
        self.commands.append((name, a))
        return 0

    def arm(self):
        self._s.armed = True
        return self._log("Arm")

    def takeoff(self, alt_m):
        self._s.armed = True
        self._s.airborne = True
        self._s.alt_m = float(alt_m)
        return self._log("Takeoff", alt_m)

    def goto(self, x, y, alt_m, speed_mps):
        self._s.x, self._s.y, self._s.alt_m = float(x), float(y), float(alt_m)
        return self._log("Goto", x, y, alt_m, speed_mps)

    def hover(self):
        return self._log("Hover")

    def orbit(self, x, y, alt_m, radius_m, speed_mps):
        self._s.x, self._s.y, self._s.alt_m = float(x), float(y), float(alt_m)
        return self._log("Orbit", x, y, alt_m, radius_m, speed_mps)

    def rth(self):
        self._s.x = self._s.y = 0.0
        self._s.alt_m = 0.0
        self._s.airborne = False
        self._s.armed = False
        return self._log("RTH")

    def land(self):
        self._s.alt_m = 0.0
        self._s.airborne = False
        self._s.armed = False
        return self._log("Land")

    def disarm(self):
        self._s.armed = False
        return self._log("Disarm")

    def state(self):
        return self._s

    # fault-injection knobs (mock only)
    def set_connected(self, v):
        self._s.connected = v

    def set_battery(self, v):
        self._s.battery_pct = v

    def teleport(self, x, y, alt_m=0.0, airborne=None):
        self._s.x, self._s.y, self._s.alt_m = x, y, alt_m
        if airborne is not None:
            self._s.airborne = airborne
            self._s.armed = airborne

    def names(self):
        return [c[0] for c in self.commands]


class RealDJIAdapter(DroneAdapter):
    """STUB. Refuses arm/takeoff/every flight call/land/disarm.

    No DJI SDK, no radio, no credentials. Implementing this requires
    a human pilot review (Part 107/RID/airspace/aircraft limits) and
    a first-test checklist equivalent to the dog's T0-T11; until then
    mock code paths can never fly a real aircraft by accident. Note
    the refusal itself is not a safety system: a real aircraft's
    link-loss/battery failsafes are its firmware's, untested here.
    """
    def __init__(self, *a, **kw):
        self._s = DroneState(connected=False, source="real-stub")

    def _refuse(self, name):
        raise NotImplementedError(
            f"RealDJIAdapter.{name}: stub, untested on any aircraft. "
            "Human pilot + compliance review required before "
            "implementing.")

    def arm(self): self._refuse("arm")
    def takeoff(self, alt_m): self._refuse("takeoff")
    def goto(self, x, y, alt_m, speed_mps): self._refuse("goto")
    def hover(self): self._refuse("hover")
    def orbit(self, x, y, alt_m, radius_m, speed_mps): self._refuse("orbit")
    def rth(self): self._refuse("rth")
    def land(self): self._refuse("land")
    def disarm(self): self._refuse("disarm")
    def state(self): return self._s


# ------------------------------------------------------------------- types
@dataclass
class DroneIntent:
    """Planner/operator -> DroneGovernor. A request, never a command."""
    kind: str  # takeoff|goto|hover|orbit|rth|land|hold|disarm
    x: float = None
    y: float = None
    alt_m: float = None
    speed_mps: float = None
    climb_mps: float = None
    radius_m: float = None    # orbit only
    source: str = "team-planner"


@dataclass
class Attestations:
    """Operator-supplied gate flags (presence checked, NOT verified).

    All default False: no attestation, no takeoff. attested_t must be
    fresh (ATTESTATION_TTL_S) at submit time. Exact bool True only —
    truthy strings/ints do not open the gate.
    """
    rid_broadcasting: bool = False       # Remote ID broadcasting
    part107_attested: bool = False       # Part 107 / recreational rules
    vlos_attested: bool = False          # visual line of sight kept
    night_authorized: bool = False       # night ops training/rules
    night_lighting: bool = False         # anti-collision lighting fitted
    over_people_authorized: bool = False  # waiver/category for OOP
    attested_t: float = None


@dataclass
class DroneContext:
    """Telemetry + team geometry at submit time. None = unknown, and
    unknown fails closed for every actuating kind."""
    x: float = None
    y: float = None
    alt_m: float = None
    battery_pct: float = None
    armed: bool = None
    airborne: bool = None
    telemetry_t: float = None
    link_ok: bool = None
    link_age_s: float = None     # seconds since last good link frame
    gps_ok: bool = None
    dog_x: float = None
    dog_y: float = None
    operator_x: float = None
    operator_y: float = None
    weather: object = None       # planner.WeatherObservation
    attestations: object = None  # Attestations
    is_night: bool = None        # None = unknown -> treated as night
    people_below: bool = None    # None = unknown -> treated as people
    home_clear: bool = None      # explicit False blocks normal RTH


@dataclass
class DroneDecision:
    allowed: bool
    action: str            # adapter command issued, or "refused"
    target: tuple = None   # (x, y, alt_m) actually commanded
    speed_mps: float = 0.0
    reasons: tuple = ()
    failsafe: str = None   # rth|land|hold when a failsafe overrode
    source: str = SIM_LABEL


def decide_link_loss(x, y, battery_pct, gps_ok, home, fence,
                     land_now_pct=20.0, fence_margin_m=2.0,
                     thunder=False):
    """Pure RTH-vs-land decision for link loss / unknown battery.

    Land in place when: battery unknown or <= land_now, GPS not ok,
    home outside the fence, thunder, or the SIM energy estimate says
    the trip home would land below land_now_pct. Otherwise RTH.
    Malformed position/home -> land (cannot navigate home blind).
    Returns (action, reasons) with action in {"rth", "land"}.
    """
    reasons = []
    home_xy = _parse_xy(home)
    if not (_num(x) and _num(y)) or home_xy is None:
        return "land", ("position/home unknown/malformed: land",)
    home = home_xy
    if fence is not None:
        try:
            fence = _validate_fence(fence)
        except Exception:
            return "land", ("geofence malformed: land in place",)
    if not _num(land_now_pct) or not 0 <= land_now_pct <= 100 \
            or not _num(fence_margin_m) or fence_margin_m < 0:
        return "land", ("failsafe thresholds malformed: land",)
    if thunder:
        return "land", ("thunder/lightning: land now, do not transit",)
    if gps_ok is not True:
        return "land", ("GPS not ok: cannot navigate home, land",)
    if fence is not None and not _point_ok(home[0], home[1], fence,
                                           fence_margin_m):
        return "land", ("home outside geofence/margin: land",)
    if not _num(battery_pct) or not 0 <= battery_pct <= 110:
        return "land", ("battery unknown: land in place",)
    if battery_pct <= land_now_pct:
        return "land", (f"battery {battery_pct:.0f}% <= land-now "
                        f"{land_now_pct:.0f}%: land",)
    dist = math.hypot(x - home[0], y - home[1])
    need = land_now_pct + RTH_PCT_PER_M * dist
    if battery_pct < need:
        return "land", (f"battery {battery_pct:.0f}% < SIM RTH need "
                        f"{need:.0f}% for {dist:.0f}m home: land",)
    reasons.append(f"link-loss failsafe: RTH ({dist:.0f}m home, "
                   f"battery {battery_pct:.0f}% >= need {need:.0f}%)")
    return "rth", tuple(reasons)


class DroneWeatherGate:
    """planner.WeatherGate pattern, drone-stricter (see module doc).

    Unknown gust/code/wet-ground holds (the dog gate tolerates some
    unknowns; a drone in unknown wind does not launch). Gust hold
    30 km/h, caution 20 km/h (SIM placeholders, aircraft manual wins
    on any real airframe).
    """
    def __init__(self, gust_hold_kmh=30.0, gust_caution_kmh=20.0):
        if not (_num(gust_caution_kmh) and _num(gust_hold_kmh)
                and 0 < gust_caution_kmh < gust_hold_kmh):
            raise ValueError("need 0 < gust_caution < gust_hold")
        self._gate = WeatherGate(gust_hold_kmh=float(gust_hold_kmh),
                                 gust_caution_kmh=float(gust_caution_kmh))

    def decide(self, obs):
        from .planner import WeatherDecision
        if not isinstance(obs, WeatherObservation):
            return WeatherDecision("hold", 0.0,
                                   ("no weather observation: hold",))
        extra = []
        if obs.wind_gust_kmh is None:
            extra.append("wind gust unknown: hold (drone)")
        if obs.weather_code is None:
            extra.append("weather code unknown: hold (drone)")
        if obs.wet_ground is not False:
            extra.append("wet ground not explicitly dry: hold (drone)")
        base = self._gate.decide(obs)
        if extra:
            return WeatherDecision("hold", 0.0,
                                   tuple(extra) + base.reasons)
        return base


# ---------------------------------------------------------------- governor
class DroneGovernor:
    """SOLE drone egress. Every adapter call originates here.

    Authority: failsafe (link/battery/weather-thunder) > anyone-safe
    stop class > attestation/night/people gates > geofence >
    deconfliction > caps > intent. Adapter exceptions are caught and
    returned as refusals (never retried, never propagated as motion).
    Hard caps are properties: post-construction mutation clamps to
    the hard cap, malformed mutation fails closed to 0.
    """

    @property
    def max_alt_m(self):
        return self._max_alt_m

    @max_alt_m.setter
    def max_alt_m(self, v):
        self._max_alt_m = min(float(v), HARD_MAX_ALT_M) \
            if _num(v) and v > 0 else 0.0

    @property
    def max_speed_mps(self):
        return self._max_speed_mps

    @max_speed_mps.setter
    def max_speed_mps(self, v):
        self._max_speed_mps = min(float(v), HARD_MAX_SPEED_MPS) \
            if _num(v) and v > 0 else 0.0

    @property
    def max_climb_mps(self):
        return self._max_climb_mps

    @max_climb_mps.setter
    def max_climb_mps(self, v):
        self._max_climb_mps = min(float(v), HARD_MAX_CLIMB_MPS) \
            if _num(v) and v > 0 else 0.0

    def __init__(self, adapter, geofence=None, home=(0.0, 0.0),
                 max_alt_m=DEFAULT_MAX_ALT_M,
                 max_speed_mps=DEFAULT_MAX_SPEED_MPS,
                 max_climb_mps=DEFAULT_MAX_CLIMB_MPS,
                 fence_margin_m=2.0,
                 takeoff_min_pct=50.0, rth_pct=35.0,
                 land_now_pct=20.0, critical_pct=10.0,
                 min_sep_dog_m=10.0, min_sep_operator_m=5.0,
                 alt_floor_over_dog_m=15.0, no_descent_radius_dog_m=15.0,
                 no_fly_over_people=True, weather_gate=None):
        if adapter is None:
            raise ValueError("adapter required")
        self.adapter = adapter
        self.geofence = _validate_fence(geofence)
        home_xy = _parse_xy(home)
        if home_xy is None:
            raise ValueError("home must be finite (x, y)")
        self.home = home_xy
        for name, v, hard in (("max_alt_m", max_alt_m, HARD_MAX_ALT_M),
                              ("max_speed_mps", max_speed_mps,
                               HARD_MAX_SPEED_MPS),
                              ("max_climb_mps", max_climb_mps,
                               HARD_MAX_CLIMB_MPS)):
            if not _num(v) or not 0 < v <= hard:
                raise ValueError(f"{name} must be in (0, {hard}] "
                                 "(hard cap, never configurable up)")
        self.max_alt_m = float(max_alt_m)
        self.max_speed_mps = float(max_speed_mps)
        self.max_climb_mps = float(max_climb_mps)
        if not _num(fence_margin_m) or fence_margin_m < 0:
            raise ValueError("fence_margin_m must be finite >= 0")
        self.fence_margin_m = float(fence_margin_m)
        if self.geofence is not None and not _point_ok(
                self.home[0], self.home[1], self.geofence,
                self.fence_margin_m):
            raise ValueError("home outside geofence/margin (config)")
        if not all(_num(v) for v in (takeoff_min_pct, rth_pct,
                                      land_now_pct, critical_pct)) \
                or not (0 < critical_pct < land_now_pct < rth_pct
                        < takeoff_min_pct <= 100):
            raise ValueError("battery thresholds must satisfy 0 < "
                             "critical < land_now < rth < takeoff_min "
                             "<= 100")
        self.takeoff_min_pct = float(takeoff_min_pct)
        self.rth_pct = float(rth_pct)
        self.land_now_pct = float(land_now_pct)
        self.critical_pct = float(critical_pct)
        for name, v in (("min_sep_dog_m", min_sep_dog_m),
                        ("min_sep_operator_m", min_sep_operator_m),
                        ("alt_floor_over_dog_m", alt_floor_over_dog_m),
                        ("no_descent_radius_dog_m",
                         no_descent_radius_dog_m)):
            if not _num(v) or v < 0:
                raise ValueError(f"{name} must be finite >= 0")
            setattr(self, name, float(v))
        if self.alt_floor_over_dog_m > self.max_alt_m:
            raise ValueError("alt_floor_over_dog_m above max_alt_m: "
                             "deconfliction unsatisfiable (config)")
        if not _bool(no_fly_over_people):
            raise ValueError("no_fly_over_people must be a bool flag")
        # Flag False does NOT open over-people flight by itself: the
        # over_people_authorized attestation is still required.
        self.no_fly_over_people = no_fly_over_people
        self.weather_gate = weather_gate or DroneWeatherGate()
        self.alerts = []

    # -- helpers ------------------------------------------------------
    def _alert(self, reason):
        self.alerts.append(reason)
        del self.alerts[:-200]  # bounded, like the dog governor

    def _refuse(self, reasons, failsafe=None, action="refused"):
        if isinstance(reasons, str):
            reasons = (reasons,)
        reasons = tuple(str(r) for r in reasons)
        for r in reasons:
            self._alert(r)
        return DroneDecision(False, action, None, 0.0,
                             reasons, failsafe)

    def _execute(self, action, call, target=None, speed=0.0,
                 reasons=(), failsafe=None, allowed=True):
        """Sole adapter egress. Exceptions AND error returns (False,
        nonzero, malformed) are refusals, never success, never
        retried. Success is exactly None / True / numeric 0 (the mock
        returns 0). allowed=False is the refusal-with-hold shape: the
        intent is refused but a hold command is still issued so prior
        motion does not just continue."""
        try:
            result = call()
        except Exception as exc:  # real stub / adapter fault: no retry
            return self._refuse(
                (f"adapter refused {action}: {type(exc).__name__}: "
                 f"{exc}",) + tuple(reasons), failsafe=failsafe)
        if not (result is None or result is True
                or (type(result) in (int, float)
                    and math.isfinite(result) and result == 0)):
            return self._refuse(
                (f"adapter refused {action}: error return "
                 f"{result!r}",) + tuple(reasons), failsafe=failsafe)
        for r in reasons:
            self._alert(r)
        return DroneDecision(allowed, action, target, speed,
                             tuple(reasons), failsafe)

    def _adapter_state(self):
        """Adapter-reported state or None (raise/malformed). Cross-
        checked before takeoff and for actuating kinds; anyone-safe
        and failsafe commands are attempted regardless (a stop must
        not be blocked by a state disagreement)."""
        try:
            st = self.adapter.state()
        except Exception:
            return None
        if st is None or not _bool(getattr(st, "connected", None)) \
                or not _bool(getattr(st, "airborne", None)):
            return None
        return st

    def _home_blockers(self, ctx):
        """Why RTH must not land at home right now: home_clear not
        explicitly True, or dog/operator standing on home. Unknown
        dog/operator position cannot prove home clear either.
        people_below is about the current site, not home, and is
        handled by the land-site / explicit-RTH checks."""
        blockers = []
        if getattr(ctx, "home_clear", None) is not True:
            blockers.append("home clear not explicitly confirmed")
        dog_known = _num(getattr(ctx, "dog_x", None)) \
            and _num(getattr(ctx, "dog_y", None))
        op_known = _num(getattr(ctx, "operator_x", None)) \
            and _num(getattr(ctx, "operator_y", None))
        if dog_known:
            if math.hypot(self.home[0] - ctx.dog_x,
                          self.home[1] - ctx.dog_y) \
                    < self.no_descent_radius_dog_m:
                blockers.append("dog at/near home pad")
        else:
            blockers.append("dog position unknown: home unproven")
        if op_known:
            if math.hypot(self.home[0] - ctx.operator_x,
                          self.home[1] - ctx.operator_y) \
                    < self.min_sep_operator_m:
                blockers.append("operator at/near home pad")
        else:
            blockers.append("operator position unknown: home unproven")
        return blockers

    def _clamp_speed(self, v, weather_scale=1.0):
        cap = self.max_speed_mps * max(0.0, min(1.0, weather_scale))
        if not _num(v):
            return cap  # unspecified -> capped cruise, never above cap
        return max(0.0, min(cap, float(v)))

    def _attestation_reasons(self, ctx, now):
        att = getattr(ctx, "attestations", None)
        if att is None:
            return ["no attestations: RID/Part107/VLOS gate closed"]
        reasons = []
        if not _fresh(getattr(att, "attested_t", None), now,
                      ATTESTATION_TTL_S):
            reasons.append("attestation stale/unknown/future: gate closed")
        for field_name, label in (
                ("rid_broadcasting", "Remote ID not attested"),
                ("part107_attested", "Part 107/rules not attested"),
                ("vlos_attested", "VLOS not attested")):
            if getattr(att, field_name, None) is not True:
                reasons.append(label + ": gate closed")
        # Night gate: unknown light state is night (fail-closed).
        if getattr(ctx, "is_night", None) is not False:
            if getattr(att, "night_authorized", None) is not True:
                reasons.append("night/unknown light: night ops not "
                               "attested, gate closed")
            if getattr(att, "night_lighting", None) is not True:
                reasons.append("night/unknown light: anti-collision "
                               "lighting not attested, gate closed")
        return reasons

    def _over_people_blocked(self, ctx):
        """True when flight over people is not authorized. Unknown
        people_below counts as people below."""
        if getattr(ctx, "people_below", None) is False:
            return False
        if self.no_fly_over_people:
            return True
        att = getattr(ctx, "attestations", None)
        return getattr(att, "over_people_authorized", None) is not True

    def _deconflict_reasons(self, tx, ty, talt, ctx, descending=False,
                            landing=False):
        """Min separation from dog/operator, altitude floor over the
        dog, no descent/landing near the dog. Unknown dog/operator
        position blocks descent/landing/takeoff-class targets (the
        caller passes landing=True for those); transit at/above the
        floor tolerates unknown positions only via the floor check
        being skipped — no: unknown position = cannot prove
        separation, so it blocks every target below the floor and
        every descent, and is a reason at any altitude for landing.
        """
        reasons = []
        dog_known = _num(getattr(ctx, "dog_x", None)) \
            and _num(getattr(ctx, "dog_y", None))
        op_known = _num(getattr(ctx, "operator_x", None)) \
            and _num(getattr(ctx, "operator_y", None))
        if dog_known:
            d_dog = math.hypot(tx - ctx.dog_x, ty - ctx.dog_y)
            if d_dog < self.min_sep_dog_m \
                    and talt < self.alt_floor_over_dog_m:
                reasons.append(
                    f"target {d_dog:.1f}m from dog < separation "
                    f"{self.min_sep_dog_m:.0f}m below altitude floor "
                    f"{self.alt_floor_over_dog_m:.0f}m over dog")
            if (descending or landing) \
                    and d_dog < self.no_descent_radius_dog_m:
                reasons.append(
                    f"no descent/landing {d_dog:.1f}m from dog "
                    f"(< {self.no_descent_radius_dog_m:.0f}m radius)")
        elif landing or descending or talt < self.alt_floor_over_dog_m:
            reasons.append("dog position unknown: separation/"
                           "descent safety unproven")
        if op_known:
            d_op = math.hypot(tx - ctx.operator_x, ty - ctx.operator_y)
            if d_op < self.min_sep_operator_m \
                    and talt < self.alt_floor_over_dog_m:
                reasons.append(
                    f"target {d_op:.1f}m from operator < separation "
                    f"{self.min_sep_operator_m:.0f}m at low altitude")
            if landing and d_op < self.min_sep_operator_m:
                reasons.append("no landing/takeoff within operator "
                               "separation radius")
        elif landing:
            reasons.append("operator position unknown: takeoff/landing "
                           "separation unproven")
        return reasons

    def _path_deconflict_reasons(self, a, alt_a, b, alt_b, ctx):
        """Segment a->b (altitudes interpolated) vs dog/operator.
        Target-only checks miss a low segment over the dog between
        two clear endpoints, and a descent that passes over the dog
        before levelling at a clear target."""
        reasons = []
        descending = alt_b < alt_a - 1e-9
        dog_known = _num(getattr(ctx, "dog_x", None)) \
            and _num(getattr(ctx, "dog_y", None))
        op_known = _num(getattr(ctx, "operator_x", None)) \
            and _num(getattr(ctx, "operator_y", None))
        if dog_known:
            d, t = _closest_on_segment(ctx.dog_x, ctx.dog_y, a, b)
            alt_at = alt_a + t * (alt_b - alt_a)
            if d < self.min_sep_dog_m \
                    and alt_at < self.alt_floor_over_dog_m:
                reasons.append(
                    f"path passes {d:.1f}m from dog at {alt_at:.0f}m "
                    f"(< separation {self.min_sep_dog_m:.0f}m below "
                    f"floor {self.alt_floor_over_dog_m:.0f}m)")
            if descending and d < self.no_descent_radius_dog_m:
                reasons.append(
                    f"descending path passes {d:.1f}m from dog "
                    f"(< no-descent radius "
                    f"{self.no_descent_radius_dog_m:.0f}m)")
        elif descending or min(alt_a, alt_b) < self.alt_floor_over_dog_m:
            reasons.append("dog position unknown: low/descending path "
                           "separation unproven")
        if op_known:
            d, t = _closest_on_segment(ctx.operator_x, ctx.operator_y,
                                       a, b)
            alt_at = alt_a + t * (alt_b - alt_a)
            if d < self.min_sep_operator_m \
                    and alt_at < self.alt_floor_over_dog_m:
                reasons.append(
                    f"path passes {d:.1f}m from operator at "
                    f"{alt_at:.0f}m (< separation "
                    f"{self.min_sep_operator_m:.0f}m at low altitude)")
        return reasons

    def _ring_deconflict_reasons(self, cx, cy, radius, alt, ctx,
                                 descending=False):
        """Orbit ring vs dog/operator, analytically: ring distance
        is |centre distance - radius|, so a dog on the ring between
        sample points is caught."""
        reasons = []
        for label, kx, ky, sep in (
                ("dog", getattr(ctx, "dog_x", None),
                 getattr(ctx, "dog_y", None), self.min_sep_dog_m),
                ("operator", getattr(ctx, "operator_x", None),
                 getattr(ctx, "operator_y", None),
                 self.min_sep_operator_m)):
            if _num(kx) and _num(ky):
                ring_d = abs(math.hypot(cx - kx, cy - ky) - radius)
                if ring_d < sep and alt < self.alt_floor_over_dog_m:
                    reasons.append(
                        f"orbit ring passes {ring_d:.1f}m from {label} "
                        f"at {alt:.0f}m (< separation {sep:.0f}m "
                        f"below floor {self.alt_floor_over_dog_m:.0f}m)")
                if label == "dog" and descending \
                        and ring_d < self.no_descent_radius_dog_m:
                    reasons.append(
                        f"descending orbit ring passes {ring_d:.1f}m "
                        f"from dog (< no-descent radius "
                        f"{self.no_descent_radius_dog_m:.0f}m)")
            elif label == "dog" and (descending
                                     or alt < self.alt_floor_over_dog_m):
                reasons.append("dog position unknown: low/descending "
                               "orbit separation unproven")
        return reasons

    def _vlos_reasons(self, tx, ty, ctx, radius=0.0):
        """VLOS is a distance bound, not just a boolean: operator
        position must be known and the target (or farthest ring
        point) within MAX_VLOS_M of the operator."""
        if not (_num(getattr(ctx, "operator_x", None))
                and _num(getattr(ctx, "operator_y", None))):
            return ["operator position unknown: VLOS unproven"]
        d = math.hypot(tx - ctx.operator_x, ty - ctx.operator_y) + radius
        if d > MAX_VLOS_M:
            return [f"target {d:.0f}m from operator exceeds VLOS "
                    f"bound {MAX_VLOS_M:.0f}m"]
        return []

    def _failsafe_execute(self, ctx, now, why, thunder=False):
        """Link/battery/weather failsafe: RTH, land, or hold.

        Precedence inside the failsafe:
        - thunder: land now, never transit home (even over people;
          a controlled descent beats flying through lightning).
        - base RTH (energy/GPS/fence ok) but home occupied/unknown:
          land in place if the site is clear enough, else hold while
          energy allows, else land anyway at critical battery.
        - base land (energy/GPS/battery) with a blocked land site:
          RTH only if home is provably clear AND energy provably
          suffices; otherwise land anyway when battery/GPS leaves
          no safer option, else hold.
        """
        battery = getattr(ctx, "battery_pct", None)
        battery_ok = _num(battery) and 0 <= battery <= 110
        critical = not battery_ok or battery <= self.critical_pct
        x = getattr(ctx, "x", None)
        y = getattr(ctx, "y", None)
        pos_known = _num(x) and _num(y)
        thunder = thunder or _is_thunder(getattr(ctx, "weather", None))
        action, reasons = decide_link_loss(
            x, y, battery, getattr(ctx, "gps_ok", None), self.home,
            self.geofence, self.land_now_pct, self.fence_margin_m,
            thunder=thunder)
        reasons = (why,) + reasons
        home_blockers = self._home_blockers(ctx)
        land_blockers = self._deconflict_reasons(
            x if pos_known else 0.0, y if pos_known else 0.0, 0.0, ctx,
            descending=True, landing=True)
        people = getattr(ctx, "people_below", None) is not False
        if people:
            land_blockers = land_blockers + [
                "people below/unknown at land site"]
        # A land site is usable when nobody is under the drone and
        # the dog/operator are not within separation, even if the
        # wider no-descent radius is infringed (emergency alternate
        # to landing on an occupied home).
        dog_known = _num(getattr(ctx, "dog_x", None)) \
            and _num(getattr(ctx, "dog_y", None))
        op_known = _num(getattr(ctx, "operator_x", None)) \
            and _num(getattr(ctx, "operator_y", None))
        site_usable = pos_known and not people and dog_known \
            and op_known \
            and math.hypot(x - ctx.dog_x, y - ctx.dog_y) \
            >= self.min_sep_dog_m \
            and math.hypot(x - ctx.operator_x, y - ctx.operator_y) \
            >= self.min_sep_operator_m
        if thunder:
            action = "land"
            if land_blockers:
                reasons += ("thunder: land now despite land-site "
                            "risk; do not transit",)
        elif action == "rth" and home_blockers:
            if site_usable and battery_ok \
                    and battery > self.land_now_pct:
                action = "land"
                reasons += tuple(home_blockers) + (
                    "home not clear: land in place instead of RTH",)
            elif critical or not battery_ok \
                    or battery <= self.land_now_pct:
                action = "land"
                reasons += tuple(home_blockers) + (
                    "home not clear and energy critical: land in "
                    "place anyway",)
            else:
                reasons += tuple(home_blockers) + (
                    "home not clear: hold position, operator must "
                    "clear home or command land",)
                return self._execute(
                    "Hover", self.adapter.hover,
                    (x, y, getattr(ctx, "alt_m", None))
                    if pos_known else None,
                    reasons=reasons, failsafe="hold")
        elif action == "land" and land_blockers:
            dist_home = math.hypot(x - self.home[0], y - self.home[1]) \
                if pos_known else None
            energy_ok = battery_ok and dist_home is not None and \
                battery >= self.land_now_pct + RTH_PCT_PER_M * dist_home
            if not home_blockers and energy_ok \
                    and getattr(ctx, "gps_ok", None) is True \
                    and battery > self.rth_pct:
                action = "rth"
                reasons += ("land site blocked: RTH instead while "
                            "energy and home allow",)
            elif critical or not battery_ok \
                    or battery <= self.land_now_pct \
                    or getattr(ctx, "gps_ok", None) is not True \
                    or not pos_known:
                reasons += ("emergency land despite land-site risk: "
                            "no safer option",)
            else:
                reasons += tuple(land_blockers) + (
                    "land site blocked and RTH unproven: hold "
                    "position",)
                return self._execute(
                    "Hover", self.adapter.hover,
                    (x, y, getattr(ctx, "alt_m", None))
                    if pos_known else None,
                    reasons=reasons, failsafe="hold")
        if action == "rth":
            return self._execute("RTH", self.adapter.rth,
                                 (self.home[0], self.home[1], 0.0),
                                 reasons=reasons, failsafe="rth")
        return self._execute("Land", self.adapter.land,
                             reasons=reasons, failsafe="land")

    # -- sole egress ----------------------------------------------------
    def submit(self, intent, ctx, now):
        """Never raises on malformed intent/context/weather/adapter:
        any unexpected fault fails closed as a refusal."""
        try:
            return self._submit(intent, ctx, now)
        except Exception as exc:
            return self._refuse(
                f"malformed input fault {type(exc).__name__}: {exc}; "
                "refused (fail-closed)")

    def _weather_decision(self, ctx):
        """-> (action, scale, reasons) validated; unknown/malformed
        gate output is action "invalid" (fail-closed, never clear)."""
        try:
            wx = self.weather_gate.decide(getattr(ctx, "weather", None))
        except Exception as exc:
            return "invalid", 0.0, (f"weather gate fault "
                                    f"{type(exc).__name__}: {exc}",)
        action = getattr(wx, "action", None)
        scale = getattr(wx, "scale", None)
        reasons = getattr(wx, "reasons", ())
        if action not in ("clear", "caution", "hold") \
                or not _num(scale) or not 0.0 <= scale <= 1.0:
            return "invalid", 0.0, (
                f"weather gate returned unknown action {action!r}/"
                f"scale {scale!r}: fail-closed",)
        if isinstance(reasons, str):
            reasons = (reasons,)
        try:
            reasons = tuple(str(r) for r in reasons)
        except TypeError:
            reasons = ("weather gate reasons malformed",)
        return action, float(scale), reasons

    def _submit(self, intent, ctx, now):
        if not _valid_now(now):
            return self._refuse("unknown/malformed clock: no command")
        kind = getattr(intent, "kind", None)
        if kind not in KNOWN_KINDS:
            return self._refuse(f"unknown intent kind {kind!r}: refused")
        if ctx is None:
            return self._refuse("no context/telemetry: refused")
        source = getattr(intent, "source", None)
        airborne = getattr(ctx, "airborne", None)
        battery = getattr(ctx, "battery_pct", None)
        battery_ok = _num(battery) and 0 <= battery <= 110
        link_ok = getattr(ctx, "link_ok", None)
        link_age = getattr(ctx, "link_age_s", None)
        link_lost = link_ok is not True or not _num(link_age) \
            or link_age < 0 or link_age > LINK_LOSS_S
        thunder = _is_thunder(getattr(ctx, "weather", None))

        # Telemetry freshness/consistency (fail-closed), but it must
        # not mask a higher-precedence failsafe: stale telemetry +
        # link loss / critical battery is a failsafe, not a hover.
        tele_ok = (_num(getattr(ctx, "x", None))
                   and _num(getattr(ctx, "y", None))
                   and _num(getattr(ctx, "alt_m", None))
                   and ctx.alt_m >= 0
                   and _bool(getattr(ctx, "armed", None))
                   and _bool(airborne)
                   and _fresh(getattr(ctx, "telemetry_t", None), now,
                              TELEMETRY_STALE_S))

        # Failsafe precedence while airborne: thunder / link loss /
        # battery, for EVERY kind including explicit rth/land/hold
        # (an explicit land on the dog or RTH into an occupied home
        # gets the failsafe alternate, never a bare refusal).
        if airborne is True:
            if thunder and kind in ("hold", "rth"):
                return self._failsafe_execute(
                    ctx, now, "thunder: land now, do not transit/hold",
                    thunder=True)
            if link_lost:
                return self._failsafe_execute(
                    ctx, now, "link lost/stale: failsafe overrides "
                              "intent", thunder=thunder)
            if not battery_ok or battery <= self.land_now_pct:
                if kind == "land" and tele_ok and (
                        not battery_ok
                        or battery <= self.critical_pct):
                    pass  # emergency land branch below
                else:
                    return self._failsafe_execute(
                        ctx, now, "battery unknown/at land-now: "
                                  "failsafe overrides intent",
                        thunder=thunder)
            elif battery <= self.rth_pct and kind not in ("rth", "land"):
                return self._failsafe_execute(
                    ctx, now, f"battery {battery:.0f}% <= RTH "
                              f"{self.rth_pct:.0f}%: return, no new task",
                    thunder=thunder)

        if not tele_ok:
            if airborne is True and kind == "land":
                return self._failsafe_execute(
                    ctx, now, "land requested with stale/malformed "
                              "telemetry", thunder=thunder)
            if airborne is True and kind == "rth":
                return self._failsafe_execute(
                    ctx, now, "RTH requested with stale/malformed "
                              "telemetry", thunder=thunder)
            if airborne is True and kind not in ANYONE_SAFE_KINDS:
                return self._execute(
                    "Hover", self.adapter.hover,
                    reasons=("telemetry stale/malformed: hold position, "
                             "new motion refused",), failsafe="hold")
            if kind not in ANYONE_SAFE_KINDS:
                return self._refuse(
                    "telemetry stale/malformed: refused (fail-closed)")
            # hold falls through with degraded checks.

        if link_lost and airborne is not True \
                and kind not in ANYONE_SAFE_KINDS:
            return self._refuse("link not ok/unknown: no takeoff/"
                                "flight (fail-closed)")

        # Anyone-safe kinds: no attestation/weather gate.
        if kind == "hold":
            if airborne is not True:
                return self._refuse("hold while not airborne: refused")
            return self._execute("Hover", self.adapter.hover,
                                 reasons=("hold requested",))
        if kind == "rth":
            if airborne is not True:
                return self._refuse("RTH while not airborne: refused")
            if getattr(ctx, "home_clear", None) is False:
                # Known not-clear + link ok: operator must clear it
                # or command land (link-lost case handled above).
                return self._refuse("home not clear: RTH refused, "
                                    "operator must clear or land")
            home_blockers = self._home_blockers(ctx)
            people = getattr(ctx, "people_below", None) is not False
            if home_blockers or people:
                # Not a plain RTH into an occupied/unknown home or
                # over people: hold position and alert. (Anyone-can-
                # stop still gets a command, not a bare refusal.)
                return self._execute(
                    "Hover", self.adapter.hover,
                    (ctx.x, ctx.y, ctx.alt_m) if tele_ok else None,
                    reasons=tuple(home_blockers) + (
                        ("people below/unknown: no RTH transit",)
                        if people else ()) + (
                        "RTH held: home/people not provably clear",),
                    failsafe="hold")
            # Energy/GPS/fence exactly like link loss: an explicit
            # RTH that cannot reach home lands instead.
            action, reasons = decide_link_loss(
                ctx.x, ctx.y, battery, getattr(ctx, "gps_ok", None),
                self.home, self.geofence, self.land_now_pct,
                self.fence_margin_m, thunder=thunder)
            if action != "rth":
                return self._failsafe_execute(
                    ctx, now, "RTH requested but " + "; ".join(reasons),
                    thunder=thunder)
            return self._execute("RTH", self.adapter.rth,
                                 (self.home[0], self.home[1], 0.0),
                                 reasons=("RTH requested",))
        if kind == "land":
            if airborne is not True:
                return self._refuse("land while not airborne: refused")
            emergency = not battery_ok or battery <= self.critical_pct
            if not emergency:
                blockers = self._deconflict_reasons(
                    ctx.x, ctx.y, 0.0, ctx, descending=True, landing=True)
                if getattr(ctx, "people_below", None) is not False:
                    blockers.append("people below/unknown: normal land "
                                    "refused")
                if blockers:
                    if battery_ok and battery <= self.rth_pct:
                        # Low battery + blocked site: alternate
                        # failsafe, not a refusal that strands it.
                        return self._failsafe_execute(
                            ctx, now, "land site blocked at low "
                                      "battery: failsafe alternate",
                            thunder=thunder)
                    return self._refuse(tuple(blockers))
            return self._execute(
                "Land", self.adapter.land,
                reasons=("emergency land (critical/unknown battery)",)
                if emergency else ("land requested",))
        if kind == "disarm":
            if airborne is True or getattr(ctx, "armed", None) is not True:
                return self._refuse("disarm only when armed on ground")
            return self._execute("Disarm", self.adapter.disarm,
                                 reasons=("disarm requested",))

        # Actuating kinds: takeoff/goto/hover/orbit.
        if source not in LOCAL_FLIGHT_SOURCES:
            return self._refuse(f"source {source!r} may not fly: refused")
        if self.geofence is None:
            return self._refuse("no geofence configured: no flight "
                                "(fail-closed)")
        # Adapter cross-check for actuating kinds: a disconnected or
        # state-malformed adapter cannot be commanded to fly. (Stop/
        # failsafe kinds above are attempted regardless.)
        state = self._adapter_state()
        if state is None or state.connected is not True:
            return self._refuse(
                f"adapter refused {kind}: disconnected/malformed "
                "adapter state disagrees with context")
        gate = self._attestation_reasons(ctx, now)
        if gate:
            if airborne is True:
                # Gate closing mid-flight (expiry/nightfall): intent
                # refused, but issue a hold so prior motion does not
                # simply continue.
                return self._execute(
                    "Hover", self.adapter.hover,
                    (ctx.x, ctx.y, ctx.alt_m),
                    reasons=tuple(gate) + (
                        "gate closed airborne: hold commanded",),
                    failsafe="hold", allowed=False)
            return self._refuse(tuple(gate))
        wx_action, wx_scale, wx_reasons = self._weather_decision(ctx)
        if wx_action == "invalid":
            if airborne is True:
                return self._execute(
                    "Hover", self.adapter.hover,
                    (ctx.x, ctx.y, ctx.alt_m),
                    reasons=wx_reasons + ("hold commanded",),
                    failsafe="hold", allowed=False)
            return self._refuse(wx_reasons)
        if wx_action == "hold":
            if airborne is True:
                # hover included: a weather hold airborne is a
                # failsafe, never a bare refusal.
                return self._failsafe_execute(
                    ctx, now, "weather hold airborne: " +
                    "; ".join(wx_reasons), thunder=thunder)
            return self._refuse(tuple(wx_reasons) +
                                ("weather hold: refused",))
        if self._over_people_blocked(ctx):
            if airborne is True:
                return self._failsafe_execute(
                    ctx, now, "over people/unknown and not authorized: "
                              "exit via failsafe", thunder=thunder)
            return self._refuse("people below/unknown and over-people "
                                "flight not authorized: no takeoff")

        raw_speed = getattr(intent, "speed_mps", None)
        if raw_speed is not None and not _num(raw_speed):
            return self._refuse("speed_mps malformed/NaN: refused")
        speed = self._clamp_speed(raw_speed, wx_scale)
        climb = getattr(intent, "climb_mps", None)
        if climb is not None and (not _num(climb) or climb < 0
                                  or climb > self.max_climb_mps):
            return self._refuse(
                f"climb_mps {climb!r} malformed/above climb cap "
                f"{self.max_climb_mps:.0f}m/s: refused")
        # Unspecified climb is governor-capped default, not unlimited.
        climb_cap = self.max_climb_mps if climb is None else float(climb)

        if kind == "takeoff":
            if airborne is True:
                return self._refuse("takeoff while airborne: refused")
            if state.airborne is not False:
                return self._refuse(
                    "adapter refused takeoff: adapter reports "
                    "airborne while context says grounded")
            if _num(getattr(state, "x", None)) \
                    and _num(getattr(state, "y", None)) and math.hypot(
                        state.x - ctx.x, state.y - ctx.y) > 5.0:
                return self._refuse(
                    "adapter refused takeoff: adapter position "
                    "disagrees with context")
            if not battery_ok or battery < self.takeoff_min_pct:
                return self._refuse(
                    f"battery {battery!r} below takeoff minimum "
                    f"{self.takeoff_min_pct:.0f}%/unknown: no takeoff")
            alt = getattr(intent, "alt_m", None)
            if not _num(alt) or not 0 < alt <= self.max_alt_m:
                return self._refuse(
                    f"takeoff altitude {alt!r} not in (0, "
                    f"{self.max_alt_m:.0f}m]: refused (hard cap "
                    f"{HARD_MAX_ALT_M:.0f}m)")
            if climb_cap <= 0:
                return self._refuse(
                    "climb_mps 0 with a takeoff altitude change: "
                    "refused (climb cap applies to the trajectory)")
            if not _point_ok(ctx.x, ctx.y, self.geofence,
                             self.fence_margin_m):
                return self._refuse("launch point outside geofence/"
                                    "margin: no takeoff")
            vlos = self._vlos_reasons(ctx.x, ctx.y, ctx)
            if vlos:
                return self._refuse(tuple(vlos))
            blockers = self._deconflict_reasons(
                ctx.x, ctx.y, float(alt), ctx, landing=True)
            if blockers:
                return self._refuse(tuple(blockers))
            return self._execute("Takeoff",
                                 lambda: self.adapter.takeoff(float(alt)),
                                 (ctx.x, ctx.y, float(alt)), speed,
                                 ("takeoff within caps/fence/gates",))

        # goto/hover/orbit require airborne.
        if airborne is not True:
            return self._refuse(f"{kind} while not airborne: refused")
        if ctx.alt_m > self.max_alt_m:
            return self._refuse(
                f"current altitude {ctx.alt_m:.0f}m above max "
                f"{self.max_alt_m:.0f}m: only hold/RTH/land accepted")
        if kind == "hover":
            blockers = self._deconflict_reasons(
                ctx.x, ctx.y, ctx.alt_m, ctx)
            if blockers:
                # Low hover over the dog/operator is not a plain
                # hover: exit via failsafe.
                return self._failsafe_execute(
                    ctx, now, "hover site deconfliction: " +
                    "; ".join(blockers), thunder=thunder)
            return self._execute("Hover", self.adapter.hover,
                                 (ctx.x, ctx.y, ctx.alt_m), 0.0,
                                 ("hover",))
        tx, ty, talt = (getattr(intent, "x", None),
                        getattr(intent, "y", None),
                        getattr(intent, "alt_m", None))
        if not (_num(tx) and _num(ty) and _num(talt)):
            return self._refuse(f"{kind} target malformed/NaN: refused")
        if not 0 < talt <= self.max_alt_m:
            return self._refuse(
                f"target altitude {talt} not in (0, "
                f"{self.max_alt_m:.0f}m]: refused (hard cap "
                f"{HARD_MAX_ALT_M:.0f}m / 400ft)")
        tx, ty, talt = float(tx), float(ty), float(talt)
        radius = None
        if kind == "orbit":
            radius = getattr(intent, "radius_m", None)
            if not _num(radius) or not 0 < radius <= 100:
                return self._refuse(
                    "orbit radius malformed/out of (0,100]: refused")
            radius = float(radius)
        # Trajectory caps: zero speed cannot teleport, and the climb
        # cap bounds the commanded altitude change over the leg.
        horiz = math.hypot(tx - ctx.x, ty - ctx.y)
        dalt = talt - ctx.alt_m
        travel = horiz + (radius or 0.0)
        if speed <= 0 and (horiz > 1e-9 or abs(dalt) > 1e-9):
            return self._refuse(
                "speed_mps 0 with a commanded displacement: refused "
                "(no teleport)")
        if abs(dalt) > 1e-9:
            if climb_cap <= 0:
                return self._refuse(
                    "climb_mps 0 with a commanded altitude change: "
                    "refused (climb cap applies to the trajectory)")
            if travel > 1e-9 and speed > 0:
                required = abs(dalt) * speed / travel
                if required > climb_cap + 1e-9:
                    return self._refuse(
                        f"altitude change {dalt:.0f}m over "
                        f"{travel:.0f}m at {speed:.1f}m/s needs climb "
                        f"{required:.1f}m/s > climb cap "
                        f"{climb_cap:.0f}m/s: refused")
        vlos = self._vlos_reasons(tx, ty, ctx, radius or 0.0)
        if vlos:
            return self._refuse(tuple(vlos))
        if not _segment_ok_or_recovery(
                (ctx.x, ctx.y), (tx, ty), self.geofence,
                self.fence_margin_m):
            return self._refuse("target/segment outside geofence/"
                                "margin: refused")
        descending = dalt < -1e-9
        blockers = self._deconflict_reasons(tx, ty, talt, ctx,
                                            descending=descending)
        blockers += self._path_deconflict_reasons(
            (ctx.x, ctx.y), ctx.alt_m, (tx, ty), talt, ctx)
        if blockers:
            return self._refuse(tuple(blockers))
        if kind == "goto":
            return self._execute(
                "Goto",
                lambda: self.adapter.goto(tx, ty, talt, speed),
                (tx, ty, talt), speed,
                ("goto within caps/fence/deconfliction",))
        if not _ring_ok(tx, ty, radius, self.geofence,
                        self.fence_margin_m):
            return self._refuse("orbit ring exits geofence/margin: "
                                "refused")
        ring_block = self._ring_deconflict_reasons(
            tx, ty, radius, talt, ctx, descending=descending)
        if ring_block:
            return self._refuse(tuple(ring_block))
        return self._execute(
            "Orbit",
            lambda: self.adapter.orbit(tx, ty, talt, radius, speed),
            (tx, ty, talt), speed,
            ("orbit within caps/fence/deconfliction",))



# ------------------------------------------------------------- person track
@dataclass
class AnonymousTrack:
    """Anonymous person track. No identity fields exist to fill."""
    track_id: str
    x: float
    y: float
    confidence: float        # decayed value at last handoff/read
    source: str              # dog|drone
    updated_t: float
    ttl_s: float = TRACK_TTL_S
    # Confidence at update time: decay is always computed from this
    # base + updated_t, so handing a track back and forth at the
    # same instant cannot decay it twice.
    base_confidence: float = None

    def __post_init__(self):
        # Direct construction cannot bypass the anonymous-id rules.
        if not isinstance(self.track_id, str) \
                or not _TRACK_ID_RE.match(self.track_id):
            raise ValueError("track_id must be anonymous trk-<token>")
        if self.base_confidence is None:
            self.base_confidence = self.confidence
        if not (_num(self.x) and _num(self.y) and _num(self.confidence)
                and 0 < self.confidence <= 1
                and _num(self.base_confidence)
                and self.confidence <= self.base_confidence <= 1
                and self.source in ("dog", "drone")
                and _valid_now(self.updated_t)
                and _num(self.ttl_s)
                and 0 < self.ttl_s <= MAX_TRACK_TTL_S):
            raise ValueError("malformed anonymous track / TTL above "
                             f"max {MAX_TRACK_TTL_S:.0f}s")
        self.ttl_s = float(self.ttl_s)
        self.base_confidence = float(self.base_confidence)

    def age_s(self, now):
        return now - self.updated_t if _num(now) else float("inf")

    def is_fresh(self, now):
        return _num(now) and 0.0 <= now - self.updated_t <= self.ttl_s

    def effective_confidence(self, now):
        """Linear decay to 0 at TTL; stale/future -> 0."""
        if not self.is_fresh(now):
            return 0.0
        return self.base_confidence * (
            1.0 - (now - self.updated_t) / self.ttl_s)


class TrackStore:
    """Dog<->drone anonymous track handoff with stale expiry.

    Identity inputs (face/name/embedding/...) are rejected loudly;
    supplied ids must be anonymous trk-<token>. Handoff requires a
    fresh track whose decayed confidence still clears the floor.
    """
    @property
    def ttl_s(self):
        return self._ttl_s

    @ttl_s.setter
    def ttl_s(self, v):
        # Mutation cannot configure expiry to forever either.
        self._ttl_s = min(float(v), MAX_TRACK_TTL_S) \
            if _num(v) and v > 0 else TRACK_TTL_S

    def __init__(self, ttl_s=TRACK_TTL_S, min_confidence=0.5,
                 max_tracks=64):
        if not _num(ttl_s) or not 0 < ttl_s <= MAX_TRACK_TTL_S:
            raise ValueError(
                f"ttl_s must be in (0, {MAX_TRACK_TTL_S:.0f}] "
                "(anonymous tracks always expire)")
        if not _num(min_confidence) or not 0 < min_confidence <= 1:
            raise ValueError("min_confidence must be in (0, 1]")
        if type(max_tracks) is not int or max_tracks <= 0:
            raise ValueError("max_tracks must be a positive int")
        self.ttl_s = float(ttl_s)
        self.min_confidence = float(min_confidence)
        self.max_tracks = max_tracks
        self._tracks = {}

    def update(self, x, y, confidence, source, now, track_id=None,
               **extra):
        """-> AnonymousTrack or None (malformed/stale-clock input).
        Identity kwargs raise ValueError (programmer error, loud)."""
        bad = _IDENTITY_KEYS & set(extra)
        if bad:
            raise ValueError(f"identity fields forbidden (no face ID): "
                             f"{sorted(bad)}")
        if extra:
            raise ValueError(f"unknown track fields: {sorted(extra)}")
        if not (_num(x) and _num(y) and _num(confidence)
                and 0 < confidence <= 1 and source in ("dog", "drone")
                and _valid_now(now)):
            return None
        if track_id is None:
            track_id = "trk-" + secrets.token_hex(6)
        elif not isinstance(track_id, str) \
                or not _TRACK_ID_RE.match(track_id):
            return None  # names/emails/free-text ids never accepted
        if track_id not in self._tracks \
                and len(self._tracks) >= self.max_tracks:
            self.prune(now)
            if len(self._tracks) >= self.max_tracks:
                return None  # bounded store, fail-closed
        track = AnonymousTrack(track_id, float(x), float(y),
                               float(confidence), source, float(now),
                               self.ttl_s)
        self._tracks[track_id] = track
        return track

    def get(self, track_id, now):
        """Fresh track or None; expired tracks are pruned on read."""
        track = self._tracks.get(track_id) \
            if isinstance(track_id, str) else None
        if track is None:
            return None
        if not track.is_fresh(now):
            del self._tracks[track_id]
            return None
        return track

    def handoff(self, track_id, to_source, now):
        """-> (track|None, reasons). The receiving side gets position
        + decayed confidence only; source flips, clock does NOT reset
        (a handoff must not launder a stale track into a fresh one).
        """
        if to_source not in ("dog", "drone"):
            return None, (f"handoff target {to_source!r} not dog/drone",)
        track = self.get(track_id, now)
        if track is None:
            return None, ("track unknown/expired: handoff refused",)
        eff = track.effective_confidence(now)
        if eff < self.min_confidence:
            return None, (f"decayed confidence {eff:.2f} < floor "
                          f"{self.min_confidence:.2f}: handoff refused",)
        handed = AnonymousTrack(track.track_id, track.x, track.y,
                                eff, to_source, track.updated_t,
                                track.ttl_s,
                                base_confidence=track.base_confidence)
        self._tracks[track_id] = handed
        return handed, (f"anonymous track handed {track.source}->"
                        f"{to_source}, confidence {eff:.2f}",)

    def prune(self, now):
        dead = [tid for tid, t in self._tracks.items()
                if not t.is_fresh(now)]
        for tid in dead:
            del self._tracks[tid]
        return len(dead)

    def __len__(self):
        return len(self._tracks)


# ------------------------------------------------------------------ planner
@dataclass
class DroneTask:
    kind: str            # scout|hover|orbit|retask_orbit|rth|land
    x: float
    y: float
    alt_m: float
    speed_mps: float = DEFAULT_MAX_SPEED_MPS
    radius_m: float = None
    track_id: str = None
    reason: str = ""
    source: str = SIM_LABEL

    def intent(self):
        kind = {"scout": "goto", "retask_orbit": "orbit"}.get(
            self.kind, self.kind)
        return DroneIntent(kind, self.x, self.y, self.alt_m,
                           self.speed_mps, radius_m=self.radius_m,
                           source="team-planner")


@dataclass
class DogTask:
    kind: str            # ground_confirm|hold|return
    x: float = None
    y: float = None
    speed_mps: float = 0.4   # always <= governor MAX_SPEED (0.6)
    track_id: str = None
    expires_t: float = None
    reason: str = ""
    source: str = SIM_LABEL


@dataclass
class TeamPlan:
    feasible: bool
    drone_tasks: list = field(default_factory=list)
    dog_tasks: list = field(default_factory=list)
    reasons: tuple = ()
    source: str = SIM_LABEL


def _xy(v):
    """(x, y) from tuple/list/dict/Waypoint-like, or None."""
    if isinstance(v, dict):
        x, y = v.get("x"), v.get("y")
    elif hasattr(v, "x") and hasattr(v, "y"):
        x, y = v.x, v.y
    else:
        try:
            x, y = v
        except (TypeError, ValueError):
            return None
    return (float(x), float(y)) if _num(x) and _num(y) else None


class TeamPlanner:
    """Pure scout-ahead / confirm / retask planning. No adapter, no
    egress: drone tasks still pass DroneGovernor, dog tasks still
    pass the dog Governor (caps 0.6/0.8). Malformed runtime input
    returns an infeasible plan with reasons, never a partial task
    that looks executable; bad config raises at construction.
    Caps are properties: mutation clamps to the hard/dog caps.
    """

    @property
    def max_alt_m(self):
        return self._max_alt_m

    @max_alt_m.setter
    def max_alt_m(self, v):
        self._max_alt_m = min(float(v), HARD_MAX_ALT_M) \
            if _num(v) and v > 0 else 0.0

    @property
    def drone_speed(self):
        return self._drone_speed

    @drone_speed.setter
    def drone_speed(self, v):
        self._drone_speed = min(float(v), HARD_MAX_SPEED_MPS) \
            if _num(v) and v > 0 else 0.0

    @property
    def dog_speed(self):
        return self._dog_speed

    @dog_speed.setter
    def dog_speed(self, v):
        self._dog_speed = min(float(v), MAX_SPEED) \
            if _num(v) and v > 0 else 0.0

    @property
    def dog_standoff_m(self):
        return self._dog_standoff_m

    @dog_standoff_m.setter
    def dog_standoff_m(self, v):
        self._dog_standoff_m = max(float(v), MIN_DOG_STANDOFF_M) \
            if _num(v) else MIN_DOG_STANDOFF_M

    def __init__(self, geofence=None, scout_offset_m=20.0,
                 scout_alt_m=30.0, orbit_radius_m=12.0,
                 max_alt_m=DEFAULT_MAX_ALT_M,
                 drone_speed_mps=DEFAULT_MAX_SPEED_MPS,
                 dog_speed_mps=0.4, dog_standoff_m=8.0,
                 min_sep_dog_m=10.0, min_sep_operator_m=5.0,
                 alt_floor_over_dog_m=15.0, fence_margin_m=2.0,
                 min_confidence=0.5, track_store=None):
        self.geofence = _validate_fence(geofence)
        if not _num(dog_standoff_m) \
                or dog_standoff_m < MIN_DOG_STANDOFF_M:
            raise ValueError(
                f"dog_standoff_m must be >= {MIN_DOG_STANDOFF_M:.0f} "
                "(dog is never dispatched onto a person)")
        if not _num(orbit_radius_m) or not 0 < orbit_radius_m <= 100:
            raise ValueError("orbit_radius_m must be in (0, 100]")
        for name, v in (("scout_offset_m", scout_offset_m),
                        ("scout_alt_m", scout_alt_m),
                        ("orbit_radius_m", orbit_radius_m),
                        ("dog_standoff_m", dog_standoff_m),
                        ("min_sep_dog_m", min_sep_dog_m),
                        ("min_sep_operator_m", min_sep_operator_m),
                        ("alt_floor_over_dog_m", alt_floor_over_dog_m),
                        ("fence_margin_m", fence_margin_m)):
            if not _num(v) or v < 0:
                raise ValueError(f"{name} must be finite >= 0")
            setattr(self, name, float(v))
        if not _num(max_alt_m) or not 0 < max_alt_m <= HARD_MAX_ALT_M:
            raise ValueError(f"max_alt_m must be in (0, "
                             f"{HARD_MAX_ALT_M}] (hard cap)")
        self.max_alt_m = float(max_alt_m)
        if self.scout_alt_m > self.max_alt_m or self.scout_alt_m <= 0:
            raise ValueError("scout_alt_m must be in (0, max_alt_m]")
        if self.alt_floor_over_dog_m > self.max_alt_m:
            raise ValueError("alt_floor_over_dog_m above max_alt_m")
        if not _num(drone_speed_mps) or drone_speed_mps <= 0:
            raise ValueError("drone_speed_mps must be finite > 0")
        self.drone_speed = min(float(drone_speed_mps),
                               HARD_MAX_SPEED_MPS)
        if not _num(dog_speed_mps) or dog_speed_mps <= 0:
            raise ValueError("dog_speed_mps must be finite > 0")
        # Clamp to the dog governor cap, never above it.
        self.dog_speed = min(float(dog_speed_mps), MAX_SPEED)
        self.dog_turn_cap = MAX_TURN  # 0.8, for callers building intents
        if not _num(min_confidence) or not 0 < min_confidence <= 1:
            raise ValueError("min_confidence must be in (0, 1]")
        self.min_confidence = float(min_confidence)
        self.tracks = track_store or TrackStore(
            min_confidence=self.min_confidence)

    # -- deconfliction (planner-side; governor re-checks) -------------
    def _deconflict_alt(self, x, y, alt, dog_pos, operator_pos):
        """-> (alt|None, reason). Raise to the floor over the dog
        when inside separation; drop (None) if that exceeds max alt
        or the point is inside operator separation at any planned
        altitude below the floor and cannot be raised."""
        reasons = []
        if dog_pos is not None:
            d = math.hypot(x - dog_pos[0], y - dog_pos[1])
            if d < self.min_sep_dog_m and alt < self.alt_floor_over_dog_m:
                alt = self.alt_floor_over_dog_m
                reasons.append(f"raised to {alt:.0f}m floor over dog")
        if operator_pos is not None:
            d = math.hypot(x - operator_pos[0], y - operator_pos[1])
            if d < self.min_sep_operator_m \
                    and alt < self.alt_floor_over_dog_m:
                alt = self.alt_floor_over_dog_m
                reasons.append("raised to floor near operator")
        if alt > self.max_alt_m:
            return None, "deconfliction altitude above max: task dropped"
        return alt, "; ".join(reasons)

    def _task_ok(self, x, y, alt, dog_pos, operator_pos, radius=None):
        if self.geofence is not None and not _point_ok(
                x, y, self.geofence, self.fence_margin_m):
            return None, "point outside geofence/margin: task dropped"
        if radius is not None and self.geofence is not None \
                and not _ring_ok(x, y, radius, self.geofence,
                                 self.fence_margin_m):
            return None, "orbit ring exits geofence/margin: task dropped"
        alt, why = self._deconflict_alt(x, y, alt, dog_pos, operator_pos)
        if alt is not None and radius is not None:
            # Ring (not just centre) vs dog/operator at planned alt.
            for label, pos, sep in (
                    ("dog", dog_pos, self.min_sep_dog_m),
                    ("operator", operator_pos, self.min_sep_operator_m)):
                if pos is None:
                    continue
                ring_d = abs(math.hypot(x - pos[0], y - pos[1]) - radius)
                if ring_d < sep and alt < self.alt_floor_over_dog_m:
                    alt = self.alt_floor_over_dog_m
                    why = (why + "; " if why else "") + \
                        f"raised to floor: ring near {label}"
                    if alt > self.max_alt_m:
                        return None, ("ring deconfliction altitude "
                                      "above max: task dropped")
        return alt, why

    # -- scout-ahead ----------------------------------------------------
    def scout_ahead(self, dog_route, dog_pos, operator_pos=None):
        """Drone leads the dog route by scout_offset_m of arc length.

        Per dog waypoint: a scout goto at the route point shifted
        forward by the offset (clamped at route end) plus an orbit
        over the waypoint itself. Feasibility is path-based: route
        segments and consecutive drone-task segments must stay in
        the fence (concave-safe), and orbit rings must stay in the
        fence, not just their centres. Any failure makes the plan
        infeasible (tasks returned for inspection; caller must not
        execute an infeasible plan — DroneGovernor would refuse the
        bad legs anyway).
        """
        dog = _xy(dog_pos)
        if dog is None:
            return TeamPlan(False, reasons=("dog position malformed",))
        op = _xy(operator_pos) if operator_pos is not None else None
        if operator_pos is not None and op is None:
            return TeamPlan(False, reasons=("operator position "
                                            "malformed",))
        try:
            raw = list(dog_route)
        except TypeError:
            return TeamPlan(False, reasons=("dog route malformed",))
        pts = [_xy(p) for p in raw]
        if not pts or any(p is None for p in pts):
            return TeamPlan(False, reasons=("dog route empty/malformed/"
                                            "NaN waypoint",))
        # Arc-length table from the dog through every waypoint.
        chain = [dog] + pts
        cum = [0.0]
        for a, b in zip(chain, chain[1:]):
            cum.append(cum[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
        total = cum[-1]

        def at(s):
            s = max(0.0, min(total, s))
            for i in range(1, len(chain)):
                if s <= cum[i] or i == len(chain) - 1:
                    seg = cum[i] - cum[i - 1]
                    t = 0.0 if seg == 0 else (s - cum[i - 1]) / seg
                    return (chain[i - 1][0]
                            + t * (chain[i][0] - chain[i - 1][0]),
                            chain[i - 1][1]
                            + t * (chain[i][1] - chain[i - 1][1]))
            return chain[-1]

        tasks, reasons, feasible = [], [], True
        if self.geofence is not None:
            for i, (a, b) in enumerate(zip(chain, chain[1:])):
                if a != b and not _segment_ok(
                        a, b, self.geofence, self.fence_margin_m):
                    feasible = False
                    reasons.append(
                        f"route segment {i} exits geofence/margin "
                        "(concave): plan infeasible")
        for i, wp in enumerate(pts):
            scout = at(cum[i + 1] + self.scout_offset_m)
            for kind, (x, y), radius in (
                    ("scout", scout, None),
                    ("orbit", wp, self.orbit_radius_m)):
                alt, why = self._task_ok(x, y, self.scout_alt_m, dog, op,
                                         radius=radius)
                if alt is None:
                    feasible = False
                    reasons.append(f"{kind} at waypoint {i}: {why}")
                    continue
                if why:
                    reasons.append(f"{kind} waypoint {i}: {why}")
                tasks.append(DroneTask(
                    kind, x, y, alt, self.drone_speed, radius,
                    reason=f"scout-ahead waypoint {i} "
                           f"(lead {self.scout_offset_m:.0f}m)"))
        if self.geofence is not None:
            for prev, nxt in zip(tasks, tasks[1:]):
                if (prev.x, prev.y) != (nxt.x, nxt.y) \
                        and not _segment_ok(
                            (prev.x, prev.y), (nxt.x, nxt.y),
                            self.geofence, self.fence_margin_m):
                    feasible = False
                    reasons.append(
                        "drone task segment exits geofence/margin "
                        "(concave shortcut): plan infeasible")
        if not tasks:
            feasible = False
        reasons.append("SIM scout-ahead plan; DroneGovernor and dog "
                       "Governor (0.6/0.8 caps) still govern execution")
        return TeamPlan(feasible, tasks, [], tuple(reasons))

    def orbit_points(self, center, radius_m=None, n=8, alt_m=None,
                     dog_pos=None, operator_pos=None):
        """Ring points for an orbit; [] on any malformed/out-of-fence
        point (a partial ring is not an orbit)."""
        c = _xy(center)
        radius = self.orbit_radius_m if radius_m is None else radius_m
        alt = self.scout_alt_m if alt_m is None else alt_m
        if c is None or not _num(radius) or radius <= 0 \
                or type(n) is not int or not 3 <= n <= 64 \
                or not _num(alt) or not 0 < alt <= self.max_alt_m:
            return []
        dog = _xy(dog_pos) if dog_pos is not None else None
        op = _xy(operator_pos) if operator_pos is not None else None
        if (dog_pos is not None and dog is None) \
                or (operator_pos is not None and op is None):
            return []
        if self.geofence is not None and not _ring_ok(
                c[0], c[1], float(radius), self.geofence,
                self.fence_margin_m):
            return []  # ring exits fence between sample points
        pts = []
        for i in range(n):
            a = 2 * math.pi * i / n
            x, y = c[0] + radius * math.cos(a), c[1] + radius * math.sin(a)
            ok_alt, _ = self._task_ok(x, y, float(alt), dog, op)
            if ok_alt is None:
                return []
            pts.append((x, y, ok_alt))
        return pts

    def hover_point(self, pos, alt_m=None, dog_pos=None,
                    operator_pos=None):
        """Deconflicted hover DroneTask or None."""
        p = _xy(pos)
        alt = self.scout_alt_m if alt_m is None else alt_m
        if p is None or not _num(alt) or not 0 < alt <= self.max_alt_m:
            return None
        dog = _xy(dog_pos) if dog_pos is not None else None
        op = _xy(operator_pos) if operator_pos is not None else None
        if (dog_pos is not None and dog is None) \
                or (operator_pos is not None and op is None):
            return None
        ok_alt, why = self._task_ok(p[0], p[1], float(alt), dog, op)
        if ok_alt is None:
            return None
        return DroneTask("hover", p[0], p[1], ok_alt, 0.0,
                         reason=why or "hover point")

    # -- detection / alert tasking --------------------------------------
    def _event(self, event, now):
        """Validate a detection/alert (dict or object) ->
        (x, y, confidence, t, track_id) or (None, reason). Only
        allowlisted fields may be present: identity fields and their
        synonyms (face_embedding, gait_id, person_name, ...) and any
        other unknown field are rejected, never silently ignored."""
        if isinstance(event, dict):
            unknown = set(event) - _EVENT_KEYS
            if unknown:
                return None, (f"identity/unknown event fields "
                              f"forbidden: {sorted(map(str, unknown))}")
            get = event.get
        else:
            get = lambda k, d=None: getattr(event, k, d)
            for k in _IDENTITY_KEYS:
                if getattr(event, k, None) is not None:
                    return None, f"identity field {k!r} forbidden"
            attrs = getattr(event, "__dict__", None)
            if isinstance(attrs, dict):
                unknown = set(attrs) - _EVENT_KEYS
                if unknown:
                    return None, (f"identity/unknown event fields "
                                  f"forbidden: "
                                  f"{sorted(map(str, unknown))}")
        x, y = get("x"), get("y")
        conf, t = get("confidence"), get("t")
        if not (_num(x) and _num(y)):
            return None, "event position malformed/NaN"
        if not _num(conf) or not 0 < conf <= 1:
            return None, "event confidence malformed/out of (0,1]"
        if not _fresh(t, now, self.tracks.ttl_s):
            return None, "event stale/future/unknown time"
        return (float(x), float(y), float(conf), float(t),
                get("track_id")), None

    def on_drone_detection(self, detection, dog_pos, now,
                           operator_pos=None):
        """Drone sees a person -> anonymous track + dog ground-confirm
        task at a standoff point (dog approaches to dog_standoff_m,
        never onto the person), drone orbits offset for overwatch
        (ring around, not hovering over, the person). Low confidence:
        drone re-observes, dog holds — no ground dispatch on a weak
        detection."""
        dog = _xy(dog_pos)
        if dog is None or not _valid_now(now):
            return TeamPlan(False, reasons=("dog position/clock "
                                            "malformed",))
        op = _xy(operator_pos) if operator_pos is not None else None
        if operator_pos is not None and op is None:
            return TeamPlan(False, reasons=("operator position "
                                            "malformed",))
        ev, err = self._event(detection, now)
        if ev is None:
            return TeamPlan(False, reasons=(err,))
        x, y, conf, t, track_id = ev
        track = self.tracks.update(x, y, conf, "drone", t,
                                   track_id=track_id)
        if track is None:
            return TeamPlan(False, reasons=("track update rejected "
                                            "(bad id/input)",))
        handed, why = self.tracks.handoff(track.track_id, "dog", now)
        orbit_alt, owhy = self._task_ok(
            x, y, self.scout_alt_m, dog, op,
            radius=max(self.orbit_radius_m, self.min_sep_dog_m))
        drone_tasks = []
        if orbit_alt is not None:
            drone_tasks.append(DroneTask(
                "orbit", x, y, orbit_alt, self.drone_speed,
                max(self.orbit_radius_m, self.min_sep_dog_m),
                track_id=track.track_id,
                reason="overwatch orbit offset around detection"))
        if handed is None:
            return TeamPlan(
                bool(drone_tasks), drone_tasks,
                [DogTask("hold", dog[0], dog[1], 0.0, track.track_id,
                         reason="low/decayed confidence: dog holds")],
                tuple(why) + ("no ground-confirm on weak detection",))
        # Standoff point on the dog side of the person.
        dx, dy = dog[0] - x, dog[1] - y
        dist = math.hypot(dx, dy)
        if dist <= self.dog_standoff_m:
            sx, sy = dog  # already at/inside standoff: confirm in place
        else:
            sx = x + dx / dist * self.dog_standoff_m
            sy = y + dy / dist * self.dog_standoff_m
        if self.geofence is not None and not _point_ok(
                sx, sy, self.geofence, self.fence_margin_m):
            return TeamPlan(False, drone_tasks, [],
                            ("ground-confirm standoff outside "
                             "geofence: dog not dispatched",))
        return TeamPlan(
            True, drone_tasks,
            [DogTask("ground_confirm", sx, sy, self.dog_speed,
                     track.track_id, expires_t=t + self.tracks.ttl_s,
                     reason=f"confirm anonymous track "
                            f"{track.track_id} from "
                            f"{self.dog_standoff_m:.0f}m standoff; "
                            f"dog speed capped {MAX_SPEED} m/s")],
            tuple(why) + ((owhy,) if owhy else ()))

    def on_dog_alert(self, alert, dog_pos, now, operator_pos=None):
        """Dog alerts -> drone re-tasks to an overwatch orbit, dog
        holds position. Weak/stale alert: no re-task."""
        dog = _xy(dog_pos)
        if dog is None or not _valid_now(now):
            return TeamPlan(False, reasons=("dog position/clock "
                                            "malformed",))
        op = _xy(operator_pos) if operator_pos is not None else None
        if operator_pos is not None and op is None:
            return TeamPlan(False, reasons=("operator position "
                                            "malformed",))
        ev, err = self._event(alert, now)
        if ev is None:
            return TeamPlan(False, reasons=(err,))
        x, y, conf, t, track_id = ev
        track = self.tracks.update(x, y, conf, "dog", t,
                                   track_id=track_id)
        if track is None:
            return TeamPlan(False, reasons=("track update rejected",))
        handed, why = self.tracks.handoff(track.track_id, "drone", now)
        if handed is None:
            return TeamPlan(False, [],
                            [DogTask("hold", dog[0], dog[1], 0.0,
                                     track.track_id,
                                     reason="weak alert: dog holds")],
                            tuple(why) + ("no drone re-task on weak "
                                          "alert",))
        alt, owhy = self._task_ok(
            x, y, self.scout_alt_m, dog, op,
            radius=max(self.orbit_radius_m, self.min_sep_dog_m))
        if alt is None:
            return TeamPlan(False, [],
                            [DogTask("hold", dog[0], dog[1], 0.0,
                                     track.track_id, reason="dog holds")],
                            (owhy, "drone re-task point unsafe/dropped"))
        return TeamPlan(
            True,
            [DroneTask("retask_orbit", x, y, alt, self.drone_speed,
                       max(self.orbit_radius_m, self.min_sep_dog_m),
                       track_id=track.track_id,
                       reason="re-task on dog alert: overwatch orbit")],
            [DogTask("hold", dog[0], dog[1], 0.0, track.track_id,
                     expires_t=t + self.tracks.ttl_s,
                     reason="dog holds while drone overwatch arrives")],
            tuple(why) + ((owhy,) if owhy else ()))

    def handoff_track(self, track_id, to_source, now):
        return self.tracks.handoff(track_id, to_source, now)

    def failsafe_plan(self, drone_x, drone_y, battery_pct, gps_ok,
                      home=(0.0, 0.0), dog_pos=None, thunder=False):
        """Team failsafe: drone RTH/land task (governor still decides
        execution) + dog hold. Pure decision, no egress."""
        action, reasons = decide_link_loss(
            drone_x, drone_y, battery_pct, gps_ok, home, self.geofence,
            fence_margin_m=self.fence_margin_m, thunder=thunder)
        dog = _xy(dog_pos) if dog_pos is not None else None
        dog_tasks = [DogTask("hold", dog[0], dog[1], 0.0,
                             reason="team failsafe: dog holds")] \
            if dog is not None else []
        tx, ty = (home if action == "rth" else (drone_x, drone_y))
        if not (_num(tx) and _num(ty)):
            tx, ty = 0.0, 0.0
        return TeamPlan(
            True,
            [DroneTask(action, float(tx), float(ty),
                       self.scout_alt_m if action == "rth" else 0.0,
                       self.drone_speed,
                       reason="team failsafe " + action)],
            dog_tasks, reasons)

"""Route planner / scheduler + battery-aware patrol + weather gate.

SIM-ONLY decision logic (Lane A, 2026-12-21). This module holds no
adapter, emits no Intent, and has no motion egress: it returns plans
and hold/patrol/return/sit decisions for a caller to feed through
RouteFollower -> BodyD -> Governor (sole egress, caps 0.6 m/s /
0.8 rad/s imported from governor, never redefined here).
RealWebRTCAdapter still refuses all motion; nothing here changes that.

Weather limits are the Go2 manual limits recorded in
docs/research/gaps-phase5.md (CLAIMED, manual in box at T0): operate
5-35 C, no rain/snow/wet ground, no IP rating published. Columbia, SC
collides with the 35 C ceiling on normal July afternoons (1991-2020
normals, gaps-phase5), so heat caution starts below the ceiling.
Gust/lightning/staleness thresholds and every battery-consumption
coefficient below are SIM placeholders (ESTIMATE, uncalibrated on any
Air) -- measure at T10/T11 before trusting a number. Fail-closed
throughout: unknown/stale/malformed weather or battery never patrols.
No network here: callers fetch (e.g. Open-Meteo, no key) and pass
parsed observations in; parsers below only reshape dicts.
"""
import math
from dataclasses import dataclass, field

from .behaviors import (GOVERNOR_FLOOR_PCT, RESERVE_PCT, RETURN_PCT,
                        SIT_PCT, DutyCycleScheduler)
from .governor import MAX_SPEED, MAX_TURN, dist_to_polygon_edge, point_in_polygon

SIM_LABEL = "SIM-ONLY planner, UNTESTED on Air"
COLUMBIA_TZ = "America/New_York"  # Columbia, SC local time for schedules


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) \
        and math.isfinite(v)


# ---------------------------------------------------------------- routes
@dataclass(frozen=True)
class Waypoint:
    name: str
    x: float
    y: float
    dwell_s: float = 0.0        # pause/scan at this point
    priority: int = 0           # higher = keep first when truncating

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("waypoint name must be a non-empty str")
        if not (_num(self.x) and _num(self.y)):
            raise ValueError(f"waypoint {self.name!r} coords not finite")
        if not _num(self.dwell_s) or not 0 <= self.dwell_s <= 3600:
            raise ValueError("dwell_s must be finite in [0, 3600]")
        if isinstance(self.priority, bool) or not isinstance(self.priority, int):
            raise ValueError("priority must be an int")


@dataclass(frozen=True)
class Leg:
    from_name: str
    to_name: str
    distance_m: float
    heading_rad: float
    travel_s: float
    dwell_s: float              # dwell at destination


@dataclass
class RoutePlan:
    feasible: bool
    action: str                 # patrol|return|sit|infeasible
    waypoints: list             # ordered Waypoints to visit (excl. dock)
    legs: list                  # Legs incl. final return-to-dock leg
    distance_m: float
    duration_s: float
    battery_cost_pct: float     # ESTIMATE, uncalibrated
    projected_end_pct: float    # battery_pct - cost (nan if unknown)
    cruise_mps: float           # <= MAX_SPEED always
    turn_rad_s: float           # <= MAX_TURN always
    dropped: list = field(default_factory=list)   # names cut for battery
    reasons: tuple = ()
    source: str = SIM_LABEL

    @property
    def coords(self):
        """[(x, y), ...] for RouteFollower; dock return is caller's leg
        only when action == 'patrol' (legs already include it)."""
        return [(w.x, w.y) for w in self.waypoints]


def _seg_crosses(p1, p2, p3, p4):
    def orient(a, b, c):
        v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        return 0 if abs(v) < 1e-12 else (1 if v > 0 else -1)
    o1, o2, o3, o4 = (orient(p1, p2, p3), orient(p1, p2, p4),
                      orient(p3, p4, p1), orient(p3, p4, p2))
    return o1 != o2 and o3 != o4 and 0 not in (o1, o2, o3, o4)


def _seg_seg_dist(p1, p2, p3, p4):
    if _seg_crosses(p1, p2, p3, p4):
        return 0.0
    def pt_seg(p, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        t = 0.0 if dx == dy == 0 else max(0.0, min(1.0,
            ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
        return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))
    return min(pt_seg(p1, p3, p4), pt_seg(p2, p3, p4),
               pt_seg(p3, p1, p2), pt_seg(p4, p1, p2))


class RoutePlanner:
    """Order + cost a waypoint route; battery- and geofence-aware.

    Energy model (ESTIMATE placeholders, calibrate T10/T11):
    cost_pct = pct_per_m * distance + pct_per_dwell_min * dwell_min
             + pct_per_rad * total_turn_rad.
    A plan is only 'patrol' if projected end charge stays at/above
    reserve_pct (default RESERVE_PCT 35%, D-007) *after* the return-
    to-dock leg -- the dock leg is always costed, never optional.
    Reserve must exceed the 30% governor floor: a plan ending at the
    floor would be blocked before reaching the dock.
    """

    def __init__(self, dock=(0.0, 0.0), geofence=None, cruise_mps=0.4,
                 turn_rad_s=0.5, max_leg_m=60.0, fence_margin_m=0.4,
                 pct_per_m=0.08, pct_per_dwell_min=0.8, pct_per_rad=0.05,
                 reserve_pct=RESERVE_PCT):
        if not (len(dock) == 2 and _num(dock[0]) and _num(dock[1])):
            raise ValueError("dock must be finite (x, y)")
        self.dock = (float(dock[0]), float(dock[1]))
        if geofence is not None:
            raw = list(geofence)
            poly = [(float(x), float(y)) for x, y in raw
                    if _num(x) and _num(y)]
            if len(poly) != len(raw) or len(poly) < 3:
                raise ValueError("geofence needs >=3 finite vertices")
            self.geofence = poly
        else:
            self.geofence = None
        for name, v in (("cruise_mps", cruise_mps), ("turn_rad_s", turn_rad_s),
                        ("max_leg_m", max_leg_m),
                        ("fence_margin_m", fence_margin_m),
                        ("pct_per_m", pct_per_m),
                        ("pct_per_dwell_min", pct_per_dwell_min),
                        ("pct_per_rad", pct_per_rad),
                        ("reserve_pct", reserve_pct)):
            if not _num(v) or v < 0:
                raise ValueError(f"{name} must be finite >= 0")
        if max_leg_m == 0 or turn_rad_s == 0 or not \
                GOVERNOR_FLOOR_PCT < reserve_pct <= 100:
            raise ValueError("max_leg_m/turn_rad_s > 0 and governor "
                             "floor < reserve_pct <= 100 (D-007)")
        # Clamp, never raise the governor caps; zero cruise = no patrol.
        self.cruise = min(float(cruise_mps), MAX_SPEED)
        self.turn = min(float(turn_rad_s), MAX_TURN)
        self.max_leg_m = float(max_leg_m)
        self.fence_margin_m = float(fence_margin_m)
        self.pct_per_m = float(pct_per_m)
        self.pct_per_dwell_min = float(pct_per_dwell_min)
        self.pct_per_rad = float(pct_per_rad)
        self.reserve_pct = float(reserve_pct)

    # -- geometry -----------------------------------------------------
    def _point_ok(self, x, y):
        if self.geofence is None:
            return True
        return point_in_polygon(x, y, self.geofence) and \
            dist_to_polygon_edge(x, y, self.geofence) > self.fence_margin_m

    def _leg_ok(self, a, b):
        """Whole segment inside fence with margin (concave-safe)."""
        if self.geofence is None:
            return True
        if not (self._point_ok(*a) and self._point_ok(*b)):
            return False
        n = len(self.geofence)
        for i in range(n):
            c, d = self.geofence[i], self.geofence[(i + 1) % n]
            if _seg_crosses(a, b, c, d):
                return False
            if _seg_seg_dist(a, b, c, d) <= self.fence_margin_m:
                return False
        return True

    def _order(self, waypoints, strategy):
        if strategy == "given":
            return list(waypoints)
        if strategy == "priority":
            return sorted(waypoints, key=lambda w: (-w.priority, w.name))
        if strategy == "nearest":  # greedy NN, deterministic ties
            rest, out, cur = list(waypoints), [], self.dock
            while rest:
                nxt = min(rest, key=lambda w: (
                    math.hypot(w.x - cur[0], w.y - cur[1]), w.name))
                out.append(nxt); rest.remove(nxt); cur = (nxt.x, nxt.y)
            return out
        raise ValueError(f"unknown strategy {strategy!r}")

    def _cost(self, ordered, cruise):
        """-> (legs, distance, duration, cost_pct, bad_leg_reason|None)"""
        legs, dist, dur, turn_rad = [], 0.0, 0.0, 0.0
        pts = [("dock", *self.dock, 0.0)] + \
              [(w.name, w.x, w.y, w.dwell_s) for w in ordered] + \
              [("dock", *self.dock, 0.0)]
        heading = None
        for (an, ax, ay, _), (bn, bx, by, dwell) in zip(pts, pts[1:]):
            d = math.hypot(bx - ax, by - ay)
            if d > self.max_leg_m:
                return legs, dist, dur, 0.0, \
                    f"leg {an}->{bn} {d:.1f}m > max_leg_m {self.max_leg_m}"
            if not self._leg_ok((ax, ay), (bx, by)):
                return legs, dist, dur, 0.0, \
                    f"leg {an}->{bn} exits geofence/margin"
            h = math.atan2(by - ay, bx - ax) if d > 0 else (heading or 0.0)
            if heading is not None and d > 0:
                turn_rad += abs(math.atan2(math.sin(h - heading),
                                           math.cos(h - heading)))
            heading = h
            travel = d / cruise if cruise > 0 else float("inf")
            legs.append(Leg(an, bn, d, h, travel, dwell))
            dist += d; dur += travel + dwell
        dur += turn_rad / self.turn if self.turn > 0 else 0.0
        cost = (self.pct_per_m * dist
                + self.pct_per_dwell_min * sum(w.dwell_s for w in ordered) / 60.0
                + self.pct_per_rad * turn_rad)
        return legs, dist, dur, cost, None

    @staticmethod
    def speed_scale(battery_pct):
        """Battery derating of cruise (scale only; caps still govern).
        Unknown battery -> 0. Slower is a caution policy, not an energy
        claim (slower can cost more time-energy; uncalibrated)."""
        if not _num(battery_pct) or not 0 <= battery_pct <= 110:
            return 0.0
        if battery_pct <= SIT_PCT:
            return 0.0
        if battery_pct <= RETURN_PCT:
            return 0.6
        if battery_pct <= 50:
            return 0.75
        return 1.0

    def plan(self, waypoints, battery_pct, strategy="nearest",
             shorten=True):
        """Battery-aware plan. Unknown/low battery never patrols:
        <=governor-floor sit (return cannot move), <=RETURN (40%)
        return, else patrol only if the whole
        route + dock return ends >= reserve; with shorten=True, drop
        lowest-priority (then farthest-from-dock) waypoints until it
        fits. Infeasible geometry is reported, never silently routed
        around (no obstacle map here -- governor gate owns that)."""
        wps = list(waypoints)
        names = [w.name for w in wps]
        if len(set(names)) != len(names):
            raise ValueError("duplicate waypoint names")
        scale = self.speed_scale(battery_pct)
        cruise = self.cruise * scale
        base = dict(waypoints=[], legs=[], distance_m=0.0, duration_s=0.0,
                    battery_cost_pct=0.0, projected_end_pct=float("nan"),
                    cruise_mps=cruise, turn_rad_s=self.turn)
        if not _num(battery_pct) or not 0 <= battery_pct <= 110:
            return RoutePlan(False, "sit", reasons=(
                "battery unknown/implausible: sit (fail-closed)",), **base)
        base["projected_end_pct"] = float(battery_pct)
        if battery_pct <= GOVERNOR_FLOOR_PCT:
            return RoutePlan(False, "sit", reasons=(
                f"battery {battery_pct:.0f}% <= governor floor "
                f"{GOVERNOR_FLOOR_PCT:.0f}%: return leg cannot move, "
                "sit for retrieval",), **base)
        if battery_pct <= RETURN_PCT:
            return RoutePlan(False, "return", reasons=(
                f"battery {battery_pct:.0f}% <= return {RETURN_PCT:.0f}%: "
                "no new patrol, head to dock",), **base)
        if cruise <= 0:
            return RoutePlan(False, "infeasible", reasons=(
                "cruise_mps is 0: cannot patrol",), **base)
        if not self._point_ok(*self.dock):
            return RoutePlan(False, "infeasible", reasons=(
                "dock outside geofence/margin",), **base)
        if not wps:
            return RoutePlan(False, "infeasible", reasons=(
                "no waypoints: nothing to patrol",), **base)
        ordered = self._order(wps, strategy)
        dropped = []
        while True:
            legs, dist, dur, cost, bad = self._cost(ordered, cruise)
            if bad:
                return RoutePlan(False, "infeasible", dropped=dropped,
                                 reasons=(bad,), **base)
            end = battery_pct - cost
            if end >= self.reserve_pct:
                return RoutePlan(
                    True, "patrol", ordered, legs, dist, dur, cost, end,
                    cruise, self.turn, dropped,
                    (f"SIM estimate: {dist:.1f}m, {dur:.0f}s, "
                     f"-{cost:.1f}% -> {end:.1f}% (reserve "
                     f"{self.reserve_pct:.0f}%)",)
                    + ((f"dropped for battery: {', '.join(dropped)}",)
                       if dropped else ()))
            if not shorten or len(ordered) <= 1:
                # Dropping the last waypoint is not a patrol.
                return RoutePlan(
                    False, "return", [], legs, dist, dur, cost, end,
                    cruise, self.turn, dropped,
                    (f"route ends {end:.1f}% < reserve "
                     f"{self.reserve_pct:.0f}%: do not start",))
            victim = min(ordered, key=lambda w: (
                w.priority, -math.hypot(w.x - self.dock[0],
                                        w.y - self.dock[1]), w.name))
            ordered.remove(victim); dropped.append(victim.name)

    def assess_mid_patrol(self, battery_pct, distance_to_dock_m,
                          remaining_cost_pct=0.0):
        """-> (action patrol|return|sit, margin_pct, reason).
        Return while the dock leg still lands above SIT_PCT; sit when
        even the dock leg would breach it (operator retrieval beats a
        dead dog mid-yard -- SIM policy, governor enforces sit)."""
        if not _num(battery_pct) or not 0 <= battery_pct <= 110 \
                or not _num(distance_to_dock_m) or distance_to_dock_m < 0 \
                or not _num(remaining_cost_pct) or remaining_cost_pct < 0:
            return "sit", float("nan"), "battery/distance unknown: sit"
        dock_cost = self.pct_per_m * distance_to_dock_m
        margin = battery_pct - remaining_cost_pct - dock_cost
        if battery_pct <= GOVERNOR_FLOOR_PCT:
            return "sit", margin, (
                f"battery {battery_pct:.0f}% <= governor floor "
                f"{GOVERNOR_FLOOR_PCT:.0f}%: return cannot move, "
                "sit for retrieval")
        if battery_pct - dock_cost < SIT_PCT:
            return "sit", margin, (
                f"dock leg would end {battery_pct - dock_cost:.1f}% "
                f"< sit {SIT_PCT:.0f}%: sit for retrieval")
        if battery_pct <= RETURN_PCT or margin < self.reserve_pct:
            return "return", margin, (
                f"projected dock arrival {margin:.1f}% < reserve "
                f"{self.reserve_pct:.0f}%: return now")
        return "patrol", margin, f"margin to reserve {margin - self.reserve_pct:.1f}%"


# ---------------------------------------------------------------- weather
# WMO weather codes (Open-Meteo): precipitation/thunder families.
_WMO_WET = frozenset({51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 71, 73, 75,
                      77, 80, 81, 82, 85, 86, 95, 96, 99})
_WMO_THUNDER = frozenset({95, 96, 99})
# Every WMO code Open-Meteo documents; anything else is malformed/
# unknown and holds (reviewer 2026-12-21: code 999 read as clear).
_WMO_KNOWN = frozenset({0, 1, 2, 3, 45, 48}) | _WMO_WET


@dataclass(frozen=True)
class WeatherObservation:
    temp_c: float = None
    precip_mm_h: float = None
    precip_prob_pct: float = None
    wind_gust_kmh: float = None
    lightning_km: float = None   # None = no lightning reported/unknown
    weather_code: int = None     # WMO code
    wet_ground: bool = None      # operator/sensor flag; None = unknown
    age_s: float = None          # seconds since observation
    source: str = "unknown"


@dataclass
class WeatherDecision:
    action: str          # clear|caution|hold
    scale: float         # speed scale 0..1 (caution derates)
    reasons: tuple = ()
    source: str = SIM_LABEL


class WeatherGate:
    """Columbia, SC gate on manual limits (5-35 C, dry ground only).

    hold: temp outside [5,35], any precip, wet ground, thunder code,
    lightning <16 km, gust >=40 km/h, precip probability >=70%,
    stale (>30 min) / future / missing core fields.
    caution (derate): temp >=32 C (Columbia summer) or <=8 C,
    gust >=30, precip probability >=40%.
    Thresholds past the manual's are SIM placeholders.
    """

    def __init__(self, temp_min_c=5.0, temp_max_c=35.0, heat_caution_c=32.0,
                 cold_caution_c=8.0, gust_hold_kmh=40.0,
                 gust_caution_kmh=30.0, lightning_hold_km=16.0,
                 precip_prob_hold_pct=70.0, precip_prob_caution_pct=40.0,
                 max_age_s=1800.0, caution_scale=0.6):
        vals = locals()
        for k, v in vals.items():
            if k not in ("self",) and not _num(v):
                raise ValueError(f"{k} must be finite")
        if not temp_min_c < cold_caution_c < heat_caution_c < temp_max_c:
            raise ValueError("need temp_min < cold_caution < heat_caution < temp_max")
        if not 0 < gust_caution_kmh < gust_hold_kmh or max_age_s <= 0:
            raise ValueError("bad gust/age thresholds")
        self.__dict__.update({k: float(v) for k, v in vals.items()
                              if k != "self"})
        self.caution_scale = max(0.0, min(1.0, self.caution_scale))

    def decide(self, obs):
        if not isinstance(obs, WeatherObservation):
            return WeatherDecision("hold", 0.0, ("no weather observation: hold",))
        hold, caution = [], []
        if not _num(obs.age_s) or obs.age_s < 0 or obs.age_s > self.max_age_s:
            hold.append(f"weather stale/unknown age {obs.age_s!r}: hold")
        if not _num(obs.temp_c):
            hold.append("temperature unknown: hold")
        elif obs.temp_c < self.temp_min_c or obs.temp_c > self.temp_max_c:
            hold.append(f"temp {obs.temp_c:.1f}C outside manual "
                        f"{self.temp_min_c:.0f}-{self.temp_max_c:.0f}C: hold")
        elif obs.temp_c >= self.heat_caution_c:
            caution.append(f"heat {obs.temp_c:.1f}C (Columbia summer): derate")
        elif obs.temp_c <= self.cold_caution_c:
            caution.append(f"cold {obs.temp_c:.1f}C: derate")
        if not _num(obs.precip_mm_h) or obs.precip_mm_h < 0:
            hold.append("precipitation unknown: hold (no IP rating)")
        elif obs.precip_mm_h > 0:
            hold.append(f"precip {obs.precip_mm_h}mm/h: hold (manual: dry only)")
        if obs.wet_ground is not None \
                and not isinstance(obs.wet_ground, bool):
            hold.append("wet_ground malformed (not bool/None): hold")
        elif obs.wet_ground is True:
            hold.append("wet ground: hold (manual excludes wet ground)")
        code = obs.weather_code
        if code is not None:
            if isinstance(code, bool) or not isinstance(code, int):
                hold.append("weather_code malformed: hold")
            elif code in _WMO_THUNDER:
                hold.append(f"thunderstorm code {code}: hold")
            elif code in _WMO_WET:
                hold.append(f"precip weather code {code}: hold")
            elif code not in _WMO_KNOWN:
                hold.append(f"unknown weather code {code}: hold")
        if obs.lightning_km is not None:
            if not _num(obs.lightning_km) or obs.lightning_km < 0:
                hold.append("lightning distance malformed: hold")
            elif obs.lightning_km < self.lightning_hold_km:
                hold.append(f"lightning {obs.lightning_km}km < "
                            f"{self.lightning_hold_km:.0f}km: hold")
        if obs.wind_gust_kmh is not None:
            if not _num(obs.wind_gust_kmh) or obs.wind_gust_kmh < 0:
                hold.append("wind gust malformed: hold")
            elif obs.wind_gust_kmh >= self.gust_hold_kmh:
                hold.append(f"gust {obs.wind_gust_kmh:.0f}km/h: hold")
            elif obs.wind_gust_kmh >= self.gust_caution_kmh:
                caution.append(f"gust {obs.wind_gust_kmh:.0f}km/h: derate")
        if obs.precip_prob_pct is not None:
            if not _num(obs.precip_prob_pct) \
                    or not 0 <= obs.precip_prob_pct <= 100:
                hold.append("precip probability malformed: hold")
            elif obs.precip_prob_pct >= self.precip_prob_hold_pct:
                hold.append(f"precip probability {obs.precip_prob_pct:.0f}%: hold")
            elif obs.precip_prob_pct >= self.precip_prob_caution_pct:
                caution.append(
                    f"precip probability {obs.precip_prob_pct:.0f}%: derate")
        if hold:
            return WeatherDecision("hold", 0.0, tuple(hold + caution))
        if caution:
            return WeatherDecision("caution", self.caution_scale, tuple(caution))
        return WeatherDecision("clear", 1.0, ("weather clear (SIM gate)",))


def parse_open_meteo_current(payload, now_epoch, observed_epoch):
    """Reshape an Open-Meteo /v1/forecast `current` block (caller
    fetched; no network here) into a WeatherObservation. Missing or
    malformed fields stay None so the gate holds. Epochs are caller-
    supplied because Open-Meteo times are local (America/New_York)."""
    cur = payload.get("current") if isinstance(payload, dict) else None
    if not isinstance(cur, dict):
        return WeatherObservation(source="open-meteo-malformed")
    def g(k):
        # Present-but-malformed optional fields become NaN so the
        # gate holds; absent stays None (documented residual).
        if k not in cur or cur.get(k) is None:
            return None
        v = cur.get(k)
        return float(v) if _num(v) else float("nan")
    code = cur.get("weather_code")
    if _num(code) and float(code).is_integer():
        code = int(code)          # 61.0 is rain, not "no code"
    elif code is not None:
        code = -1                 # malformed: unknown code -> hold
    age = (now_epoch - observed_epoch
           if _num(now_epoch) and _num(observed_epoch) else None)
    return WeatherObservation(
        temp_c=g("temperature_2m"), precip_mm_h=g("precipitation"),
        wind_gust_kmh=g("wind_gusts_10m"),
        precip_prob_pct=g("precipitation_probability"),
        weather_code=code if isinstance(code, int)
        and not isinstance(code, bool) else None,
        age_s=age, source="open-meteo-current")


def first_clear_window(hourly, gate=None):
    """hourly: iterable of WeatherObservation (forecast, age_s=0).
    -> index of first clear/caution hour, or None. Scheduler hint
    only; the live gate re-decides at patrol start."""
    gate = gate or WeatherGate()
    for i, obs in enumerate(hourly):
        if gate.decide(obs).action != "hold":
            return i
    return None


# -------------------------------------------------------------- scheduler
@dataclass
class ScheduleDecision:
    action: str   # patrol|rest|return|sit|weather_hold
    scale: float
    reasons: tuple = ()
    plan: object = None          # RoutePlan when patrol/return
    source: str = SIM_LABEL


class PatrolScheduler:
    """Duty window + battery + weather + route, one decision.

    Priority: sit > return (battery) > weather > rest > patrol.
    Weather turning bad mid-patrol: precip/temp/gust -> return to
    cover; thunderstorm/lightning -> sit (stop, operator retrieves).
    Docked + bad weather -> weather_hold (never start). Cooldown
    after a patrol prevents back-to-back loops draining the pack.
    """

    def __init__(self, planner=None, duty=None, weather_gate=None,
                 cooldown_min=30.0):
        self.planner = planner or RoutePlanner()
        self.duty = duty or DutyCycleScheduler()
        self.weather_gate = weather_gate or WeatherGate()
        if not _num(cooldown_min) or cooldown_min < 0:
            raise ValueError("cooldown_min must be finite >= 0")
        self.cooldown_min = float(cooldown_min)

    def decide(self, minute_of_day, battery_pct, weather, waypoints=(),
               phase="docked", minutes_since_last_patrol=None,
               strategy="nearest"):
        # Latched thresholds live in duty.battery; use it so hysteresis
        # is the scheduler's, not a fresh behavior's each call.
        batt = self.duty.battery.decide(battery_pct)
        if batt == "sit":
            return ScheduleDecision("sit", 0.0, ("battery sit threshold",))
        if batt == "return":
            if _num(battery_pct) and battery_pct <= GOVERNOR_FLOOR_PCT:
                # Request arrived too late: governor blocks motion at
                # the floor, so this is sit/retrieval, not a return
                # leg with a speed scale (D-007).
                return ScheduleDecision(
                    "sit", 0.0,
                    ("battery at/below governor floor: return cannot "
                     "move, sit for retrieval",))
            return ScheduleDecision("return", RoutePlanner.speed_scale(battery_pct),
                                    ("battery return threshold",))
        wx = self.weather_gate.decide(weather)
        if wx.action == "hold":
            thunder = any("thunder" in r or "lightning" in r
                          for r in wx.reasons)
            if phase == "patrolling" and thunder:
                return ScheduleDecision("sit", 0.0, wx.reasons)
            if phase == "patrolling":
                return ScheduleDecision("return", 0.6, wx.reasons)
            return ScheduleDecision("weather_hold", 0.0, wx.reasons)
        if phase == "patrolling":
            return ScheduleDecision(
                "patrol", min(wx.scale, RoutePlanner.speed_scale(battery_pct)),
                wx.reasons)
        duty_action = self.duty.decide(minute_of_day, battery_pct)
        if duty_action != "patrol":
            return ScheduleDecision(duty_action, 0.0,
                                    (f"duty scheduler: {duty_action}",))
        if minutes_since_last_patrol is not None:
            if not _num(minutes_since_last_patrol) \
                    or minutes_since_last_patrol < 0:
                return ScheduleDecision("rest", 0.0,
                                        ("cooldown clock unknown: rest",))
            if minutes_since_last_patrol < self.cooldown_min:
                return ScheduleDecision("rest", 0.0, (
                    f"cooldown {minutes_since_last_patrol:.0f}/"
                    f"{self.cooldown_min:.0f}min",))
        plan = self.planner.plan(waypoints, battery_pct, strategy=strategy)
        if plan.action != "patrol":
            return ScheduleDecision(plan.action, 0.0, plan.reasons, plan)
        # Weather caution derates the planned cruise too.
        plan.cruise_mps = min(plan.cruise_mps * wx.scale, MAX_SPEED)
        return ScheduleDecision("patrol", wx.scale,
                                wx.reasons + plan.reasons, plan)

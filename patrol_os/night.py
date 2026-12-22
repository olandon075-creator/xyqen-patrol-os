"""Night mode (Lane B) — SIM/MOCK ONLY.

UNTESTED on hardware. No lux sensor, headlamp, IR illuminator, or
speaker is wired or measured here; lux/clock inputs are mock values
supplied by the caller and every output is a *request/profile*, not
a hardware action. Sunset/sunrise are operator-configured placeholder
minutes, not an astronomy calculation and not measured light.

Fail-safe direction only: night (and unknown light/clock) can only
slow the dog, expand person zones, and quiet audible output. Nothing
here can raise a speed scale above 1.0, shrink a zone, lower a
confirmation requirement in a way that delays a stop, or emit motion.
The governor remains the sole motion egress; caps stay 0.6 m/s /
0.8 rad/s (governor.py). A manual "day" override expires and can
never exceed the day profile.
"""
import math
from dataclasses import dataclass

from .perception import PerceptionPolicy
from .port import Intent

SIM_ONLY = True

_MODES = ("day", "dusk", "night", "unknown")


def _finite(v):
    return type(v) in (int, float) and math.isfinite(v)


@dataclass(frozen=True)
class NightProfile:
    """What a mode asks of the rest of the stack (all SIM requests)."""
    mode: str                  # day|dusk|night|unknown
    speed_scale: float         # <=1.0 always; multiplies intent speed
    zone_expand_m: float       # added to stop/slow zones (>=0)
    conf_min: float            # detector threshold for a NEW policy
    light_request: str         # off|dim|on  (mock request, no hardware)
    audible_alerts: bool       # quiet hours: only alert-level sounds
    voice_volume_cap: float    # 0..1 cap for mock spoken responses
    reason: str = ""
    sim: bool = True

    def __post_init__(self):
        if self.mode not in _MODES:
            raise ValueError(f"mode must be one of {_MODES}")
        if not (_finite(self.speed_scale)
                and 0.0 <= self.speed_scale <= 1.0):
            raise ValueError("speed_scale must be in [0,1]: night "
                             "mode can only slow, never speed up")
        if not (_finite(self.zone_expand_m) and self.zone_expand_m >= 0):
            raise ValueError("zone_expand_m must be finite >= 0: "
                             "night mode can only expand zones")
        if not (_finite(self.conf_min) and 0.0 < self.conf_min <= 1.0):
            raise ValueError("conf_min must be in (0,1]")
        if self.light_request not in ("off", "dim", "on"):
            raise ValueError("light_request must be off|dim|on")
        if not (_finite(self.voice_volume_cap)
                and 0.0 <= self.voice_volume_cap <= 1.0):
            raise ValueError("voice_volume_cap must be in [0,1]")


# Profiles are declared assumptions for sim, not measurements.
# Night conf_min is LOWER (more sensitive) because a missed person in
# the dark is the expensive error; the false-positive cost is bounded
# by the existing 2-frame confirmation + clear-hold in PerceptionPolicy
# and by speed_scale<1. Confirmation frames are NOT increased at
# night: delaying a stop to confirm is the unsafe direction.
DAY = NightProfile("day", 1.0, 0.0, 0.5, "off", True, 1.0,
                   "SIM day profile")
DUSK = NightProfile("dusk", 0.75, 0.5, 0.45, "dim", True, 0.7,
                    "SIM dusk profile (assumed values)")
NIGHT = NightProfile("night", 0.5, 1.0, 0.4, "on", False, 0.4,
                     "SIM night profile: slower, wider zones, quiet")
# Unknown light/clock fails toward night, never toward day.
UNKNOWN = NightProfile("unknown", 0.5, 1.0, 0.4, "on", False, 0.4,
                       "SIM unknown light/clock: night profile "
                       "(fail-safe), not day")


class NightMode:
    """Lux + schedule -> NightProfile, with hysteresis.

    lux: mock ambient-light estimate. Enter night below
    night_lux, leave only above day_lux (hysteresis band prevents
    flapping at the threshold); dusk is the band in between on the
    way down/up. Schedule (night_start_min..night_end_min, overnight
    allowed) is used when lux is None; when both are supplied, the
    DARKER of the two readings wins (a bright mock lux at 3am does
    not cancel the night schedule, and vice versa). Invalid lux AND
    invalid clock -> unknown (night profile). A manual override
    ("day"/"night") expires after override_ttl_s and is ignored if
    its timestamp is invalid/stale — an override can never latch
    day mode forever.
    """

    def __init__(self, night_start_min=19 * 60, night_end_min=7 * 60,
                 dusk_margin_min=60, night_lux=10.0, day_lux=50.0,
                 override_ttl_s=3600.0):
        for v, name in ((night_start_min, "night_start_min"),
                        (night_end_min, "night_end_min")):
            if not (_finite(v) and 0 <= v < 1440):
                raise ValueError(f"{name} must be in [0,1440)")
        if not (_finite(dusk_margin_min)
                and 0 <= dusk_margin_min <= 720):
            raise ValueError("dusk_margin_min must be in [0,720]")
        if not (_finite(night_lux) and _finite(day_lux)
                and 0 <= night_lux < day_lux):
            raise ValueError("need 0 <= night_lux < day_lux "
                             "(hysteresis band)")
        if not (_finite(override_ttl_s) and override_ttl_s > 0):
            raise ValueError("override_ttl_s must be finite > 0")
        self.night_start_min = float(night_start_min)
        self.night_end_min = float(night_end_min)
        self.dusk_margin_min = float(dusk_margin_min)
        self.night_lux, self.day_lux = float(night_lux), float(day_lux)
        self.override_ttl_s = float(override_ttl_s)
        self._lux_mode = None      # hysteresis state: day|dusk|night
        self._override = None      # (mode, set_t)
        self._last_t = None

    def set_override(self, mode, now):
        """Manual override; only day/night, always expiring."""
        if mode not in ("day", "night") or not _finite(now):
            return False
        self._override = (mode, float(now))
        return True

    def clear_override(self):
        self._override = None

    def _schedule_mode(self, minute_of_day):
        if not (_finite(minute_of_day) and 0 <= minute_of_day < 1440):
            return None
        m = minute_of_day % 1440
        start, end = self.night_start_min, self.night_end_min
        # Minutes into the night window, or None if daytime.
        if start <= end:
            into = m - start if start <= m < end else None
            until_start = (start - m) % 1440
            since_end = (m - end) % 1440
        else:  # overnight, e.g. 19:00-07:00
            if m >= start:
                into = m - start
            elif m < end:
                into = m + 1440 - start
            else:
                into = None
            until_start = (start - m) % 1440
            since_end = (m - end) % 1440
        if into is not None:
            # First/last dusk_margin of the window reads as dusk.
            window = (end - start) % 1440 or 1440
            if into < self.dusk_margin_min or \
                    window - into <= self.dusk_margin_min:
                return "dusk"
            return "night"
        if until_start <= self.dusk_margin_min or \
                since_end <= self.dusk_margin_min:
            return "dusk"
        return "day"

    def _lux_reading(self, lux):
        if lux is None:
            return None
        if not (_finite(lux) and lux >= 0):
            return "unknown"
        if lux < self.night_lux:
            self._lux_mode = "night"
        elif lux > self.day_lux:
            self._lux_mode = "day"
        elif self._lux_mode is None:
            self._lux_mode = "dusk"
        # Inside the band: keep previous mode (hysteresis). A prior
        # night stays night until genuinely bright; prior day
        # degrades only to dusk in the band, never straight to day
        # from night without crossing day_lux.
        elif self._lux_mode == "day" and lux < self.day_lux:
            self._lux_mode = "dusk"
        return self._lux_mode

    def decide(self, minute_of_day=None, lux=None, now=None):
        """-> NightProfile (SIM). Darker of lux/schedule wins."""
        if self._override is not None:
            mode, set_t = self._override
            if _finite(now) and 0 <= now - set_t <= self.override_ttl_s:
                base = DAY if mode == "day" else NIGHT
                return NightProfile(
                    base.mode, base.speed_scale, base.zone_expand_m,
                    base.conf_min, base.light_request,
                    base.audible_alerts, base.voice_volume_cap,
                    f"SIM manual override {mode} (expires, "
                    f"ttl={self.override_ttl_s:.0f}s)")
            self._override = None  # expired/invalid: never latches
        sched = self._schedule_mode(minute_of_day)
        lux_mode = self._lux_reading(lux)
        rank = {"day": 0, "dusk": 1, "night": 2, "unknown": 3}
        candidates = [c for c in (sched, lux_mode) if c is not None]
        if not candidates:
            return UNKNOWN
        # Unknown (invalid sensor) outranks a day schedule: a dead
        # lux sensor at noon is night-profile, stated as unknown.
        darkest = max(candidates, key=lambda c: rank[c])
        return {"day": DAY, "dusk": DUSK, "night": NIGHT,
                "unknown": UNKNOWN}[darkest]


def night_perception_policy(profile, **base_kwargs):
    """Build a NEW PerceptionPolicy widened by the night profile.

    Never mutates a live policy (its mutation guard would rightly
    read that as tampering). Zones only expand, conf only lowers
    (more sensitive), confirm_frames unchanged (never delay a stop).
    Caller-supplied base_kwargs win only in the safe direction:
    a base conf_min below the profile's stays, zones larger than
    profile-expanded stay.
    """
    if not isinstance(profile, NightProfile):
        raise ValueError("profile must be a NightProfile")
    kw = dict(base_kwargs)
    kw["conf_min"] = min(float(kw.get("conf_min", 0.5)),
                         profile.conf_min)
    kw["stop_m"] = max(float(kw.get("stop_m", 1.5)),
                       1.5 + profile.zone_expand_m)
    kw["slow_m"] = max(float(kw.get("slow_m", 3.0)),
                       kw["stop_m"],
                       3.0 + profile.zone_expand_m)
    # Confirmation may only get faster, never slower: a caller base
    # of confirm_frames=99 would delay the night stop far past the
    # day policy (reviewer 2026-12-21). Cap at the day default (2);
    # PerceptionPolicy still validates type/range of what remains.
    if "confirm_frames" in kw and type(kw["confirm_frames"]) is int:
        kw["confirm_frames"] = min(kw["confirm_frames"], 2)
    return PerceptionPolicy(**kw)


def apply_night_scale(intent, profile):
    """Scale an intent by the profile. Can only slow/stop: a
    malformed profile or scale stops, mirroring apply_to_intent.
    Result still goes through the governor (sole egress, caps
    unchanged); token/source are carried, never minted here."""
    if not isinstance(profile, NightProfile) or \
            not (_finite(profile.speed_scale)
                 and 0.0 <= profile.speed_scale <= 1.0):
        return Intent("stop", source=getattr(intent, "source", "brain"),
                      token=getattr(intent, "token", ""))
    if getattr(intent, "kind", None) in ("stop", "hold", "sit"):
        return intent  # stopping is never slowed down or altered
    if not all(_finite(getattr(intent, a, None))
               for a in ("vx", "vy", "vyaw")):
        return Intent("stop", source=getattr(intent, "source", "brain"),
                      token=getattr(intent, "token", ""))
    scale = profile.speed_scale
    return Intent(intent.kind, vx=intent.vx * scale,
                  vy=intent.vy * scale, vyaw=intent.vyaw * scale,
                  trick=getattr(intent, "trick", None),
                  source=intent.source,
                  token=intent.token)


def audible(profile, level):
    """Quiet-hours gate for mock audible alerts: at night/unknown
    only alert-level sounds; info/warn stay silent (logged only)."""
    if not isinstance(profile, NightProfile):
        return False
    if profile.audible_alerts:
        return level in ("info", "warn", "alert")
    return level == "alert"

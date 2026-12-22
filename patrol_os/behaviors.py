"""Behaviors (Phase 3): duty cycle, battery, AprilTag relocalization,
local recording retention, thermal guard. Pure decision logic — these
produce actions/intents for the governor, never motion themselves.
Battery layers (D-007, 2026-12-21): the governor hard floor is 30%
(it blocks patrol motion at <=30%, sit <=15%) and remains the
enforcer. The planner return trigger sits ABOVE that floor at 40%,
with a 35% projected dock-arrival reserve, so a return leg starts
while motion is still allowed. Trigger == floor (the pre-D-007
30%/30%) meant a return starting at the threshold could never move
(Lane C low_battery scenario). Behaviors are the planner/request
layer only; a "return" request at/below the floor is not executable
motion and consumers must translate it to sit/retrieval.
Local only: recordings stay on the companion computer (D-002).
UNTESTED on hardware.
"""
import math
from dataclasses import dataclass

from .port import Pose

GOVERNOR_FLOOR_PCT = 30.0  # governor blocks patrol motion at <= this
RETURN_PCT = 40.0   # <= : stop patrolling, return to dock (D-007:
                    # 10 pts above the governor floor for the dock leg)
RESERVE_PCT = 35.0  # projected dock arrival must stay >= this
                    # (5 pts above the floor; SIM placeholder, T10/T11)
SIT_PCT = 15.0      # <= : sit now (governor graded-stops regardless)
RESUME_PCT = 80.0   # return-latch clears only after real recharge
SIT_RESUME_PCT = 50.0


class BatteryBehavior:
    """Latched battery policy with hysteresis (no 29<->31% flapping)."""

    def __init__(self, return_pct=RETURN_PCT, sit_pct=SIT_PCT,
                 resume_pct=RESUME_PCT, sit_resume_pct=SIT_RESUME_PCT):
        vals = (return_pct, sit_pct, resume_pct, sit_resume_pct)
        if not all(isinstance(v, (int, float))
                   and not isinstance(v, bool) and math.isfinite(v)
                   for v in vals):
            raise ValueError("battery thresholds must be finite numbers "
                             "(NaN thresholds silently meant patrol)")
        if not (0 <= sit_pct < return_pct < resume_pct <= 100
                and sit_pct < sit_resume_pct <= resume_pct):
            raise ValueError("need 0<=sit<return<resume<=100 and "
                             "sit<sit_resume<=resume")
        if return_pct <= GOVERNOR_FLOOR_PCT:
            # D-007: a return trigger at/below the governor floor can
            # never execute its dock leg. Refuse the unsafe config
            # instead of silently planning an immobile return.
            raise ValueError(
                f"return_pct must exceed governor floor "
                f"{GOVERNOR_FLOOR_PCT:.0f}% (D-007 reserve margin)")
        self.return_pct, self.sit_pct = return_pct, sit_pct
        self.resume_pct, self.sit_resume_pct = resume_pct, sit_resume_pct
        self._latched = None  # None|"return"|"sit"

    def decide(self, battery_pct):
        """-> patrol|return|sit"""
        if not (isinstance(battery_pct, (int, float))
                and not isinstance(battery_pct, bool)
                and math.isfinite(battery_pct)
                and 0.0 <= battery_pct <= 110.0):
            return "sit"  # unknown/implausible battery is not healthy
        if battery_pct <= self.sit_pct:
            self._latched = "sit"
        elif self._latched == "sit" and battery_pct < self.sit_resume_pct:
            return "sit"
        elif battery_pct <= self.return_pct:
            self._latched = "return"
        elif self._latched in ("return", "sit") \
                and battery_pct < self.resume_pct:
            self._latched = "return"  # sit cleared, still needs charge
            return "return"
        else:
            self._latched = None
        return self._latched or "patrol"


class DutyCycleScheduler:
    """When to patrol: daily windows + patrol/rest cycle + battery veto.

    windows: [(start_min, end_min)] minutes after midnight, end may be
    <= start for overnight windows. Inside a window, patrol for
    patrol_min then rest rest_min, repeating from window start.
    Battery (via BatteryBehavior) always overrides the schedule.
    """

    def __init__(self, windows=((0, 1440),), patrol_min=20.0,
                 rest_min=10.0, battery=None):
        self.windows = list(windows)
        for w in self.windows:
            if len(w) != 2 or not all(
                    isinstance(v, (int, float))
                    and not isinstance(v, bool) and math.isfinite(v)
                    and 0 <= v <= 1440 for v in w):
                raise ValueError(f"bad duty window {w!r}")
        if not all(isinstance(v, (int, float))
                   and not isinstance(v, bool) and math.isfinite(v)
                   and v >= 0 for v in (patrol_min, rest_min)) \
                or patrol_min + rest_min <= 0:
            raise ValueError("patrol/rest minutes finite >=0, cycle > 0")
        self.patrol_min, self.rest_min = patrol_min, rest_min
        self.battery = battery or BatteryBehavior()

    def _in_window(self, minute):
        """-> minutes since window start, or None if outside all windows."""
        m = minute % 1440
        for start, end in self.windows:
            if start <= end:
                if start <= m < end:
                    return m - start
            else:  # overnight, e.g. 22:00-06:00
                if m >= start:
                    return m - start
                if m < end:
                    return m + 1440 - start
        return None

    def decide(self, minute_of_day, battery_pct):
        if not (isinstance(minute_of_day, (int, float))
                and not isinstance(minute_of_day, bool)
                and math.isfinite(minute_of_day)
                and 0 <= minute_of_day < 1440):
            return "rest"  # corrupt clock: do not patrol (no wrap)
        """-> patrol|rest|return|sit"""
        batt = self.battery.decide(battery_pct)
        if batt != "patrol":
            return batt
        since = self._in_window(minute_of_day)
        if since is None:
            return "rest"
        cycle = self.patrol_min + self.rest_min
        return "patrol" if (since % cycle) < self.patrol_min else "rest"


@dataclass
class RelocalizationResult:
    pose: Pose        # corrected pose (input pose if rejected)
    drift_m: float    # estimated drift after this observation
    trusted: bool     # feed to governor update_pose(trusted=...)
    accepted: bool
    reason: str


class AprilTagRelocalizer:
    """AprilTag sightings -> absolute pose correction, with jump guard.

    Known tags: {tag_id: (x, y, yaw)} in dock frame. A sighting reports
    the robot pose implied by the tag; if that disagrees with the
    current estimate by > max_jump_m it is rejected as inconsistent
    (wrong tag / SLAM failure) and pose is marked untrusted — unless
    the same jump repeats consistently `confirm` times, in which case
    the estimate, not the tag, was wrong and the fix is accepted.
    """

    def __init__(self, tags, max_jump_m=1.0, conf_min=0.7, confirm=2,
                 max_range_m=15.0):
        self.tags = dict(tags)
        for tid, xy in self.tags.items():
            if len(xy) < 2 or not all(
                    isinstance(v, (int, float))
                    and not isinstance(v, bool) and math.isfinite(v)
                    for v in xy[:2]):
                raise ValueError(f"tag {tid!r} coords must be finite")
        if not (isinstance(max_range_m, (int, float))
                and math.isfinite(max_range_m) and max_range_m > 0):
            raise ValueError("max_range_m must be finite > 0")
        # ESTIMATE: a tag sighting implying the robot is >15 m from
        # that tag is not a sighting of that tag (wrong tag / bad
        # caller math). Uncalibrated until T5; wide on purpose.
        self.max_range_m = float(max_range_m)
        if not (math.isfinite(max_jump_m) and max_jump_m >= 0
                and math.isfinite(conf_min)):
            raise ValueError("max_jump_m/conf_min must be finite")
        self.max_jump_m, self.conf_min = max_jump_m, conf_min
        if isinstance(confirm, bool):
            raise ValueError("confirm must be an int")
        self.confirm = max(2, int(confirm))  # one sighting never jumps
        self._pending = []  # consecutive consistent jump poses

    def observe(self, tag_id, implied_pose, est_pose, confidence=1.0):
        if not all(isinstance(v, (int, float)) and math.isfinite(v)
                   for v in (implied_pose.x, implied_pose.y,
                             implied_pose.yaw, est_pose.x, est_pose.y,
                             est_pose.yaw, confidence)):
            self._pending = []
            return RelocalizationResult(
                est_pose, float("inf"), False, False,
                "non-finite tag observation: rejected, pose untrusted")
        if tag_id not in self.tags:
            self._pending = []  # contradiction clears pending jump
            return RelocalizationResult(
                est_pose, float("inf"), False, False,
                f"unknown tag {tag_id!r}: rejected, pose untrusted")
        if isinstance(confidence, bool) or confidence > 1.0:
            self._pending = []
            return RelocalizationResult(
                est_pose, float("inf"), False, False,
                "tag confidence bool/>1: rejected, pose untrusted")
        tag_xy = self.tags[tag_id]
        if math.hypot(implied_pose.x - tag_xy[0],
                      implied_pose.y - tag_xy[1]) > self.max_range_m:
            self._pending = []
            return RelocalizationResult(
                est_pose, float("inf"), False, False,
                f"tag {tag_id} implied pose >{self.max_range_m}m from "
                f"tag: implausible sighting, pose untrusted")
        if confidence < self.conf_min:
            return RelocalizationResult(
                est_pose, float("inf"), False, False,
                f"tag {tag_id} confidence {confidence:.2f} < "
                f"{self.conf_min}: rejected, pose untrusted")
        jump = math.hypot(implied_pose.x - est_pose.x,
                          implied_pose.y - est_pose.y)
        yaw_err = abs(math.atan2(
            math.sin(implied_pose.yaw - est_pose.yaw),
            math.cos(implied_pose.yaw - est_pose.yaw)))
        if yaw_err > 0.6:  # ~34 deg: 180 flip must not reset drift
            self._pending = []
            return RelocalizationResult(
                est_pose, float("inf"), False, False,
                f"tag {tag_id} yaw jump {yaw_err:.2f}rad: rejected, "
                f"pose untrusted")
        if jump <= self.max_jump_m:
            self._pending = []
            return RelocalizationResult(
                implied_pose.copy(), 0.02, True, True,
                f"tag {tag_id} fix accepted, jump {jump:.2f}m, "
                f"drift reset")
        # Large jump: SLAM failure or wrong tag. Require consistency.
        self._pending = [p for p in self._pending
                         if math.hypot(p.x - implied_pose.x,
                                       p.y - implied_pose.y) <= 0.2]
        self._pending.append(implied_pose.copy())
        if len(self._pending) >= self.confirm:
            self._pending = []
            return RelocalizationResult(
                implied_pose.copy(), 0.02, True, True,
                f"tag {tag_id} jump {jump:.2f}m confirmed x{self.confirm}: "
                f"estimate was wrong, fix accepted")
        return RelocalizationResult(
            est_pose, jump, False, False,
            f"tag {tag_id} jump {jump:.2f}m > {self.max_jump_m}m: "
            f"rejected pending confirmation, pose untrusted (hold)")


@dataclass
class Segment:
    name: str
    t_start: float
    size_bytes: int
    pinned: bool = False  # incident segment: never auto-deleted


class RecordingRetention:
    """Local recording retention planner. Pure logic: returns a prune
    plan; the caller deletes. Pinned (incident) segments are never in
    the plan. Disk pressure prunes oldest-first and, past the floor,
    says stop recording rather than filling the disk under bodyd."""

    def __init__(self, max_age_s=7 * 86400, max_bytes=32 * 1024**3,
                 min_free_bytes=2 * 1024**3):
        self.max_age_s, self.max_bytes = max_age_s, max_bytes
        self.min_free_bytes = min_free_bytes

    def plan_prune(self, segments, now, free_bytes=None):
        """-> (delete_names, stop_recording, reason)"""
        if not (isinstance(now, (int, float))
                and not isinstance(now, bool) and math.isfinite(now)):
            return [], True, "now unknown: stop recording, prune refused"
        segs = list(segments)
        for sg in segs:
            if not (isinstance(sg.name, str)
                    and isinstance(sg.t_start, (int, float))
                    and not isinstance(sg.t_start, bool)
                    and math.isfinite(sg.t_start)
                    and isinstance(sg.size_bytes, (int, float))
                    and not isinstance(sg.size_bytes, bool)
                    and math.isfinite(sg.size_bytes)
                    and sg.size_bytes >= 0):
                return [], True, ("malformed segment metadata: prune "
                                  "refused, stop recording")
        segs = sorted(segs, key=lambda s: s.t_start)
        # Duplicate names make delete-by-name ambiguous and could take
        # a pinned segment with its unpinned namesake: refuse to plan.
        names = [s.name for s in segs]
        if len(set(names)) != len(names):
            return [], True, "duplicate segment names: prune refused, "                             "stop recording until renamed"
        if free_bytes is not None and not (
                isinstance(free_bytes, (int, float))
                and math.isfinite(free_bytes)):
            return [], True, "free_bytes unknown: stop recording"
        delete, total = [], sum(s.size_bytes for s in segs)
        for s in segs:  # age first
            if not s.pinned and now - s.t_start > self.max_age_s:
                delete.append(s.name)
                total -= s.size_bytes
        for s in segs:  # then size cap, oldest unpinned first
            if total <= self.max_bytes:
                break
            if not s.pinned and s.name not in delete:
                delete.append(s.name)
                total -= s.size_bytes
        stop, reason = False, "within retention policy"
        if free_bytes is not None and free_bytes < self.min_free_bytes:
            # Disk-full pressure: prune everything unpinned we may, and
            # stop recording if still below the floor after the plan.
            freed = sum(s.size_bytes for s in segs if s.name in delete)
            for s in segs:
                if free_bytes + freed >= self.min_free_bytes:
                    break
                if not s.pinned and s.name not in delete:
                    delete.append(s.name)
                    freed += s.size_bytes
            if free_bytes + freed < self.min_free_bytes:
                stop = True
                reason = ("disk below free floor even after pruning "
                          "unpinned: STOP recording (pinned kept)")
            else:
                reason = "disk pressure: pruned oldest unpinned"
        return delete, stop, reason


class ThermalGuard:
    """Companion-computer thermal policy: warn -> throttle -> stop.
    Throttling scales speed (perception-style, <=1); critical asks for
    a stop/sit so a cooking Pi fails parked, not mid-route."""

    def __init__(self, warn_c=70.0, throttle_c=80.0, critical_c=90.0,
                 throttle_scale=0.4):
        if not all(isinstance(v, (int, float))
                   and not isinstance(v, bool) and math.isfinite(v)
                   for v in (warn_c, throttle_c, critical_c)) \
                or not warn_c <= throttle_c <= critical_c:
            raise ValueError("need finite warn<=throttle<=critical")
        self.warn_c, self.throttle_c, self.critical_c = \
            warn_c, throttle_c, critical_c
        if not (isinstance(throttle_scale, (int, float))
                and math.isfinite(throttle_scale)):
            raise ValueError("throttle_scale must be finite")
        self.throttle_scale = max(0.0, min(1.0, throttle_scale))

    def decide(self, temp_c):
        """-> (action clear|warn|throttle|stop, scale)"""
        if not (isinstance(temp_c, (int, float))
                and not isinstance(temp_c, bool)
                and math.isfinite(temp_c)):
            return ("stop", 0.0)  # dead sensor != cool
        if temp_c >= self.critical_c:
            return ("stop", 0.0)
        if temp_c >= self.throttle_c:
            return ("throttle", self.throttle_scale)
        if temp_c >= self.warn_c:
            return ("warn", 1.0)
        return ("clear", 1.0)


def arbitrate(schedule_action, perception_decision, thermal=("clear", 1.0)):
    """Combine behavior outputs. Priority: sit > stop (perception/
    thermal) > return > rest > slow/throttle > patrol.
    Return-to-dock is still slowed by person/thermal scale (it used
    to override both at full speed). Unknown action rests.
    -> (action, scale)"""
    def _scale(v):
        if not (isinstance(v, (int, float)) and not isinstance(v, bool)
                and math.isfinite(v)):
            return 0.0
        return max(0.0, min(1.0, v))
    if schedule_action == "sit":
        return ("sit", 0.0)
    # Malformed inputs stop, never crash (a crash issues no stop from
    # this layer) and never patrol.
    if getattr(perception_decision, "action", None) not in (
            "clear", "alert", "slow", "stop"):
        return ("stop", 0.0)
    if not (isinstance(thermal, (tuple, list)) and len(thermal) >= 2
            and thermal[0] in ("clear", "warn", "throttle", "stop")):
        return ("stop", 0.0)
    if perception_decision.action == "stop" or thermal[0] == "stop":
        return ("stop", 0.0)
    scale = min(_scale(perception_decision.scale), _scale(thermal[1]))
    if schedule_action == "return":
        return ("return", scale)
    if schedule_action == "rest":
        return ("rest", 0.0)
    if schedule_action != "patrol":
        return ("rest", 0.0)  # garbage action never patrols
    if scale < 1.0:
        return ("slow", scale)
    return ("patrol", 1.0)

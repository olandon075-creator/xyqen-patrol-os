"""Route follower + simulated odometry drift + AprilTag-style pose reset.

Claude: lidar odometry pose (rt/utlidar/robot_pose) + sport odometry may
exist on Air — claimed, drift unknown (Gemini's no-odometry stance
superseded). v0 simulates: true pose integrates commands; estimated pose
adds seeded noise + proportional drift; seeing a tag (within radius)
resets estimate to near-true and zeroes drift budget. UNTESTED on Air.
"""
import math, random
from .port import Intent, Pose

def _finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) \
        and math.isfinite(v)

def _wrap(a):
    # fmod-based: inf/NaN must not hang (old while-loop spun forever
    # on inf yaw, emitting no stop intent at all).
    if not _finite(a): return float("nan")
    return math.atan2(math.sin(a), math.cos(a))

class SimOdometry:
    def __init__(self, seed=7, drift_rate=0.05, noise_m=0.01, yaw_drift=0.02):
        self.rng = random.Random(seed)
        self.drift_rate = drift_rate      # fraction of distance travelled
        self.noise_m = noise_m; self.yaw_drift = yaw_drift
        self.true = Pose(); self.est = Pose(); self.drift_m = 0.0
        self._dist = 0.0
    def step(self, vx, vy, vyaw, dt):
        if not all(_finite(v) for v in (vx, vy, vyaw, dt)) or dt < 0:
            return self.est  # corrupt command: no motion, no NaN pose
        for p, is_est in ((self.true, False), (self.est, True)):
            s = 1.0 + (self.drift_rate if is_est else 0.0)
            p.x += (vx * math.cos(p.yaw) - vy * math.sin(p.yaw)) * dt * s
            p.y += (vx * math.sin(p.yaw) + vy * math.cos(p.yaw)) * dt * s
            p.yaw = _wrap(p.yaw + vyaw * dt * (1 + (self.yaw_drift if is_est else 0)))
        self._dist += math.hypot(vx, vy) * dt
        self.est.x += self.rng.gauss(0, self.noise_m) * dt
        self.est.y += self.rng.gauss(0, self.noise_m) * dt
        self.drift_m = math.hypot(self.est.x - self.true.x,
                                  self.est.y - self.true.y)
        return self.est
    def tag_fix(self, tag_id="dock"):
        """AprilTag sighting: absolute pose reset (simulated)."""
        self.est = Pose(self.true.x + self.rng.gauss(0, 0.02),
                        self.true.y + self.rng.gauss(0, 0.02),
                        self.true.yaw + self.rng.gauss(0, 0.01))
        self.drift_m = math.hypot(self.est.x - self.true.x,
                                  self.est.y - self.true.y)
        return tag_id

class RouteFollower:
    """Pure-pursuit-ish waypoint follower in dock frame. Emits Intents.

    Fail-closed: non-finite waypoint/pose/config raises at construction
    or yields a stop intent -- never a max-rate spin (NaN heading used
    to produce vyaw=0.8 forever via min(0.8, nan)). Cruise is clamped
    to [0, 0.6] here too; governor cap remains the authority.
    Token: injected by the owner (Cycle 3 closing -- no predictable
    default; empty token means move intents are rejected, stop
    intents still work: anyone-can-stop).
    """
    def __init__(self, waypoints, tags=None, tag_radius_m=0.6,
                 cruise_mps=0.4, arrive_m=0.25, token=""):
        self.waypoints = []
        for x, y in waypoints:
            if not (_finite(x) and _finite(y)):
                raise ValueError(f"waypoint not finite: {(x, y)!r}")
            self.waypoints.append((float(x), float(y)))
        self.tags = []
        for tx, ty, tid in (tags or []):
            if not (_finite(tx) and _finite(ty)):
                raise ValueError(f"tag not finite: {(tx, ty, tid)!r}")
            self.tags.append((float(tx), float(ty), tid))
        if not _finite(tag_radius_m) or tag_radius_m < 0:
            raise ValueError("tag_radius_m must be finite >= 0")
        if not _finite(arrive_m) or arrive_m < 0:
            raise ValueError("arrive_m must be finite >= 0")
        if not _finite(cruise_mps):
            raise ValueError("cruise_mps must be finite")
        self.tag_radius_m = float(tag_radius_m)
        self.cruise = max(0.0, min(0.6, float(cruise_mps)))
        self.arrive_m = float(arrive_m); self.token = token
        self.idx = 0; self.done = not self.waypoints
        self.tag_fixes = []
        self._inside_tag = None
    def intent(self, odom: SimOdometry):
        if self.done: return Intent("stop", token=self.token)
        est, true = odom.est, odom.true
        if not all(_finite(v) for v in (est.x, est.y, est.yaw,
                                         true.x, true.y)):
            return Intent("stop", token=self.token)  # corrupt pose: stop
        # tag reset against TRUE pose; re-fix on re-entry after leaving
        inside = None
        for tx, ty, tid in self.tags:
            if math.hypot(true.x - tx, true.y - ty) <= self.tag_radius_m:
                inside = tid
                if self._inside_tag != tid:
                    odom.tag_fix(tid); self.tag_fixes.append(tid)
                break
        self._inside_tag = inside
        est = odom.est
        while True:  # iterate, never recurse (2000 arrived wps crashed)
            if self.idx >= len(self.waypoints):
                self.done = True
                return Intent("stop", token=self.token)
            wx, wy = self.waypoints[self.idx]
            dx, dy = wx - est.x, wy - est.y
            dist = math.hypot(dx, dy)
            if dist > self.arrive_m:
                break
            self.idx += 1
        heading = math.atan2(dy, dx)
        err = _wrap(heading - est.yaw)
        if not _finite(err):
            return Intent("stop", token=self.token)
        vyaw = max(-0.8, min(0.8, 1.5 * err))
        vx = self.cruise * max(0.0, math.cos(err)) if abs(err) < 1.2 else 0.0
        vx = min(vx, max(0.12, dist * 0.5)) if vx else 0.0
        return Intent("move", vx=vx, vy=0.0, vyaw=vyaw, token=self.token)

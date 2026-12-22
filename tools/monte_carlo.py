#!/usr/bin/env python3
"""Monte Carlo safety-margin sweep for XYQEN Patrol OS. SIM-ONLY / ESTIMATE.

Runs the REAL Governor + RouteFollower + SimOdometry (mock/sim code) against
a simulated true body whose physics the governor does NOT know:

  * commands (Move/StopMove) take effect after a sampled command latency,
    may be dropped (packet loss), and the body decelerates at a sampled
    brake rate instead of stopping instantly;
  * voxel frames are captured at a sampled rate, delivered after a sampled
    sensor latency, and may drop out as (a) stale stream (no frames: the
    governor's >500 ms stale rule fires) or (b) fresh-but-empty frames
    (false clear: gate sees nothing);
  * if Move refresh ceases, the body may persist at velocity or self-halt
    after a sampled timeout -- this is UNKNOWN on a real Air (CLAIMS.md),
    so both are swept, never assumed;
  * odometry drift is proportional (SimOdometry), the drift figure reported
    to the governor may under-report the true error (the sim's drift_m is
    oracle-true; a real estimator would not be), and the initial estimated
    pose may be wrong by an offset the drift figure does not include.

The governor's ObstacleGate keeps its PLACEHOLDER defaults throughout
(sensor 0.30 s / command 0.21 s / brake 0.5 m/s^2 / base margin 0.30 m;
Cycle 1 closing values, CLAIMED not measured).
The sweep varies the TRUE values around those placeholders to find which
UNKNOWN breaks the margin first. Nothing here is a robot number.

Scenarios:
  obstacle  approach a wall / offset cluster, gradual (seen from afar,
            slow zone engages) vs pop-in (occlusion / person step-in:
            first seen at a sampled distance);
  route     4-waypoint square loop in the drift-shrunk geofence with
            AprilTag resets, wrong initial pose, heartbeat/voxel bursts;
  dropout   cruising, then heartbeat dies / voxel stream goes stale /
            voxel frames go empty / dead-man releases: travel + halt time.
Plus deterministic sensitivity: one-at-a-time (OAT) sweeps and grids from
the placeholder defaults, break-even algebra, geofence-approach probe,
drift / wrong-pose sweeps, and geometry probes (strafe / reverse /
corridor-edge) for the front-corridor-only gate.

Margin definition (obstacle): min clearance from body CENTRE to obstacle
minus BODY_R_M (0.30 m assumed nose/body half-extent, ESTIMATE -- chosen
equal to the gate base margin, so margin ~= 0 means "stopped exactly at
nose-touch if every placeholder were true"). Margin <= 0 = collision
(nose contact); 0 < margin < 0.10 m = thin.

Stdlib only. Seeded and deterministic (wall time aside).
  python3 tools/monte_carlo.py --runs 8000 --seed 20261220 \
      --out docs/reports/cycle1-montecarlo.json
"""
import argparse, json, math, os, random, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from patrol_os.bodyd import BodyD, generate_motion_token
from patrol_os.follower import RouteFollower, SimOdometry
from patrol_os.governor import (MAX_SPEED, MAX_TURN, dist_to_polygon_edge,
                                point_in_polygon)
from patrol_os.obstacle import ObstacleGate
from patrol_os.port import Intent, MockAdapter, Pose

DT = 0.05                      # governor tick, 20 Hz
BODY_R_M = 0.30                # assumed nose/body half-extent (ESTIMATE)
THIN_M = 0.10                  # margin below this counts as thin
GATE = ObstacleGate()          # placeholder defaults, never retuned here
ASSUMED = {"sensor_latency_s": GATE.sensor_latency_s,
           "command_latency_s": GATE.command_latency_s,
           "brake_mps2": GATE.brake_mps2,
           "base_margin_m": GATE.base_margin_m}
FENCE = [(-1.0, -1.0), (3.0, -1.0), (3.0, 3.0), (-1.0, 3.0)]
ROUTE = [(2.0, 0.0), (2.0, 2.0), (0.0, 2.0), (0.0, 0.0)]


# ---------------------------------------------------------------- true body
class TrueBody(MockAdapter):
    """MockAdapter + physics the governor cannot see: command latency queue,
    packet drop, accel/brake-limited velocity, halt-on-refresh-cease mode."""
    def __init__(self, brake=1.0, command_latency=0.10, rng=None,
                 packet_drop_p=0.0, halt_timeout=None, accel=1.5,
                 drop_first_stop=False):
        super().__init__()
        self.brake, self.cmd_lat = brake, command_latency
        self.rng = rng or random.Random(0)
        self.packet_drop_p = packet_drop_p
        self.halt_timeout = halt_timeout   # None = velocity persists (worst)
        self.accel = accel
        self.drop_first_stop = drop_first_stop
        self.now = 0.0
        self.vel = (0.0, 0.0)              # world frame
        self.target = (0.0, 0.0)           # world frame
        self.yaw_rate = 0.0
        self._queue = []                   # (deliver_t, seq, kind, args)
        self._seq = 0
        self._last_move_delivered = None
        self.max_emitted_speed = 0.0
        self.max_emitted_yaw = 0.0
        self.stop_issued_t = []            # governor-side StopMove times
        self.last_move_issued_t = None
        self.dropped = {"move": 0, "stop": 0}
        self.distance_m = 0.0

    @property
    def speed(self):
        return math.hypot(*self.vel)

    def _enqueue(self, kind, args=()):
        if kind == "stop":
            self.stop_issued_t.append(self.now)
            if self.drop_first_stop and len(self.stop_issued_t) == 1:
                self.dropped["stop"] += 1
                return
        if self.packet_drop_p and self.rng.random() < self.packet_drop_p:
            self.dropped["move" if kind == "move" else "stop"] += 1
            return
        self._seq += 1
        self._queue.append((self.now + self.cmd_lat, self._seq, kind, args))

    def move(self, vx, vy, vyaw, dt=0.05):
        self.max_emitted_speed = max(self.max_emitted_speed, math.hypot(vx, vy))
        self.max_emitted_yaw = max(self.max_emitted_yaw, abs(vyaw))
        self._log("Move", vx, vy, vyaw)
        self.last_move_issued_t = self.now
        self._enqueue("move", (vx, vy, vyaw))
        return 0

    def stop_move(self):
        self._log("StopMove"); self._enqueue("stop"); return 0

    def balance_stand(self):
        self._s.standing = True; self._log("BalanceStand")
        self._enqueue("stop"); return 0

    def stand_down(self):
        self._s.standing = False; self._log("StandDown")
        self._enqueue("stop"); return 0

    def damp(self):
        self._s.standing = False; self._log("Damp")
        self._enqueue("stop"); return 0

    def step(self, dt):
        """Advance physics dt from self.now (substepped for queue timing)."""
        t_end = self.now + dt
        while self.now < t_end - 1e-12:
            h = min(0.01, t_end - self.now)
            due = [q for q in self._queue if q[0] <= self.now + 1e-12]
            self._queue = [q for q in self._queue if q[0] > self.now + 1e-12]
            for _, _, kind, args in sorted(due):
                if kind == "move":
                    vx, vy, vyaw = args
                    yaw = self._s.pose.yaw
                    self.target = (vx * math.cos(yaw) - vy * math.sin(yaw),
                                   vx * math.sin(yaw) + vy * math.cos(yaw))
                    self.yaw_rate = vyaw
                    self._last_move_delivered = self.now
                else:
                    self.target = (0.0, 0.0); self.yaw_rate = 0.0
            if (self.halt_timeout is not None
                    and self._last_move_delivered is not None
                    and self.now - self._last_move_delivered > self.halt_timeout
                    and self.target != (0.0, 0.0)):
                self.target = (0.0, 0.0); self.yaw_rate = 0.0
            dvx = self.target[0] - self.vel[0]
            dvy = self.target[1] - self.vel[1]
            dv = math.hypot(dvx, dvy)
            slowing = math.hypot(*self.target) < self.speed - 1e-9
            rate = self.brake if slowing else self.accel
            if dv > 1e-12:
                f = min(1.0, rate * h / dv)
                new_vel = (self.vel[0] + dvx * f, self.vel[1] + dvy * f)
            else:
                new_vel = self.vel
            p = self._s.pose
            mx = 0.5 * (self.vel[0] + new_vel[0]) * h
            my = 0.5 * (self.vel[1] + new_vel[1]) * h
            p.x += mx; p.y += my; p.yaw += self.yaw_rate * h
            self.distance_m += math.hypot(mx, my)
            self.vel = new_vel
            self._s.speed_mps = self.speed
            self.now += h
        self.now = t_end


# Explicit sim token (Cycle 3 closing): generated, passed to both
# BodyD and every intent/follower; no predictable default anywhere.
SIM_TOKEN = generate_motion_token()

def make_governor(body, geofence=None):
    gov = BodyD(body, geofence=geofence, motion_token=SIM_TOKEN)
    gov.set_deadman(True)
    return gov


# ------------------------------------------------------------------ obstacle
def _wall_points(offset=0.0):
    return [(0.0, offset + y) for y in
            [i * 0.1 - 0.8 for i in range(17)]]

def _cluster_points(offset=0.0):
    return [(dx, offset + dy) for dx in (-0.05, 0.0, 0.05)
            for dy in (-0.10, -0.05, 0.0, 0.05, 0.10)]

def obstacle_run(p, rng):
    """One approach. p keys (defaults = placeholder-true gradual wall):
    speed, sensor_latency, command_latency, voxel_hz, brake, mode
    (gradual|popin), popin_dist, kind (wall|cluster), lateral_offset,
    approach_angle_deg, voxel_dropout_mode (none|stale|empty),
    voxel_dropout_dur, voxel_dropout_trigger (clearance m),
    heartbeat_dropout_dur, heartbeat_trigger, packet_drop_p,
    halt_timeout, drop_first_stop, intent_vx/intent_vy (geometry probes),
    start_dist, max_t."""
    q = dict(speed=0.6, sensor_latency=0.20, command_latency=0.10,
             voxel_hz=7.0, brake=1.0, mode="gradual", popin_dist=0.8,
             kind="wall", lateral_offset=0.0, approach_angle_deg=0.0,
             voxel_dropout_mode="none", voxel_dropout_dur=0.0,
             voxel_dropout_trigger=1.0, heartbeat_dropout_dur=0.0,
             heartbeat_trigger=1.0, packet_drop_p=0.0, halt_timeout=None,
             drop_first_stop=False, intent_vx=None, intent_vy=0.0,
             start_dist=2.5, max_t=25.0, frame_phase=None)
    q.update(p)
    ivx = q["speed"] if q["intent_vx"] is None else q["intent_vx"]
    body = TrueBody(brake=q["brake"], command_latency=q["command_latency"],
                    rng=rng, packet_drop_p=q["packet_drop_p"],
                    halt_timeout=q["halt_timeout"],
                    drop_first_stop=q["drop_first_stop"])
    ang = math.radians(q["approach_angle_deg"])
    body.teleport(-q["start_dist"], 0.0, ang)
    gov = make_governor(body)
    pts_world = (_wall_points(q["lateral_offset"]) if q["kind"] == "wall"
                 else _cluster_points(q["lateral_offset"]))
    centre = (0.0, q["lateral_offset"])

    def clearance():
        bp = body.state().pose
        if q["kind"] == "wall":
            return -bp.x
        return math.hypot(bp.x - centre[0], bp.y - centre[1])

    period = 1.0 / q["voxel_hz"]
    phase = rng.uniform(0, period) if q["frame_phase"] is None \
        else q["frame_phase"]
    next_frame = phase
    deliveries = []          # (deliver_t, voxels)
    vox_drop_window = None   # (t0, t1)
    hb_window = None
    min_clear = clearance()
    halt_t = None
    still_since = None
    t = 0.0
    gov.update_voxels([], 0.0)
    while t <= q["max_t"]:
        body.now = t
        clear_now = clearance()
        if (q["voxel_dropout_mode"] != "none" and vox_drop_window is None
                and clear_now <= q["voxel_dropout_trigger"]):
            vox_drop_window = (t, t + q["voxel_dropout_dur"])
        if (q["heartbeat_dropout_dur"] > 0 and hb_window is None
                and clear_now <= q["heartbeat_trigger"]):
            hb_window = (t, t + q["heartbeat_dropout_dur"])
        # sensor frames: capture now, deliver after sensor latency
        while next_frame <= t + 1e-12:
            active = (q["mode"] == "gradual"
                      or clear_now <= q["popin_dist"])
            in_drop = (vox_drop_window
                       and vox_drop_window[0] <= next_frame < vox_drop_window[1])
            if in_drop and q["voxel_dropout_mode"] == "stale":
                pass                      # frame never arrives
            elif in_drop and q["voxel_dropout_mode"] == "empty":
                deliveries.append((next_frame + q["sensor_latency"], []))
            elif active:
                bp = body.state().pose
                c, s = math.cos(bp.yaw), math.sin(bp.yaw)
                vox = []
                for wx, wy in pts_world:
                    dx, dy = wx - bp.x, wy - bp.y
                    vox.append((dx * c + dy * s, -dx * s + dy * c, 0.3))
                deliveries.append((next_frame + q["sensor_latency"], vox))
            else:
                deliveries.append((next_frame + q["sensor_latency"], []))
            next_frame += period
        for dt_, vox in [d for d in deliveries if d[0] <= t + 1e-12]:
            gov.update_voxels(vox, t)
        deliveries = [d for d in deliveries if d[0] > t + 1e-12]
        in_hb = hb_window and hb_window[0] <= t < hb_window[1]
        if not in_hb:
            gov.heartbeat(t)
            gov.submit(Intent("move", vx=ivx, vy=q["intent_vy"],
                              token=SIM_TOKEN), t)
        gov.update_pose(body.state().pose.copy(), t, drift_m=0.0)
        gov.tick(t)
        body.step(DT)
        t += DT
        min_clear = min(min_clear, clearance())
        windows_done = ((vox_drop_window is None or t >= vox_drop_window[1])
                        and (hb_window is None or t >= hb_window[1]))
        if (body.stop_issued_t and body.speed < 0.01 and t > 0.5
                and windows_done):
            if still_since is None:
                still_since = t
            elif t - still_since >= max(0.5, q["command_latency"] + 0.4):
                halt_t = still_since
                break
        else:
            still_since = None
        # contact: centre reaches obstacle plane/point. Margin is floored
        # near -BODY_R_M; analytic margin extends to the would-be halt
        # point inside the obstacle and can be lower.
        if min_clear <= -0.02 or body.state().pose.x > 0.8:
            break
    margin = min_clear - BODY_R_M
    # governor re-issues StopMove every tick while the brain resubmits
    # into a stopped gate; the decision that halted the dog is the first
    # stop issued after the last emitted Move
    after_move = [t_ for t_ in body.stop_issued_t
                  if body.last_move_issued_t is None
                  or t_ > body.last_move_issued_t]
    first_stop = after_move[0] if after_move else None
    return {
        "margin_m": margin,
        "min_clearance_m": min_clear,
        "collision": margin <= 0.0,
        "thin": 0.0 < margin < THIN_M,
        "halted": halt_t is not None,
        "stop_latency_s": (halt_t - first_stop)
        if (halt_t is not None and first_stop is not None) else None,
        "max_emitted_speed": body.max_emitted_speed,
        "max_emitted_yaw": body.max_emitted_yaw,
        "dropped_stops": body.dropped["stop"],
        "params": {k: q[k] for k in
                   ("speed", "sensor_latency", "command_latency", "voxel_hz",
                    "brake", "mode", "kind", "lateral_offset",
                    "approach_angle_deg", "popin_dist",
                    "voxel_dropout_mode", "voxel_dropout_dur",
                    "heartbeat_dropout_dur", "packet_drop_p")},
        "halt_timeout": q["halt_timeout"],
        "total_latency_s": q["sensor_latency"] + q["command_latency"],
    }


# --------------------------------------------------------------------- route
def route_run(p, rng):
    q = dict(drift_rate=0.05, yaw_drift=0.02, wrong_offset_m=0.0,
             wrong_yaw_rad=0.0, drift_report_factor=1.0, cruise=0.4,
             tags_on=True, command_latency=0.10, brake=1.0,
             packet_drop_p=0.0, halt_timeout=None,
             heartbeat_bursts=(), voxel_bursts=(), max_ticks=3000,
             route_kind="standard")
    q.update(p)
    body = TrueBody(brake=q["brake"], command_latency=q["command_latency"],
                    rng=rng, packet_drop_p=q["packet_drop_p"],
                    halt_timeout=q["halt_timeout"])
    gov = make_governor(body, geofence=list(FENCE))
    odom = SimOdometry(seed=rng.randrange(2 ** 31),
                       drift_rate=q["drift_rate"], yaw_drift=q["yaw_drift"])
    if q["wrong_offset_m"] > 0:
        a = rng.uniform(0, 2 * math.pi)
        odom.est.x += q["wrong_offset_m"] * math.cos(a)
        odom.est.y += q["wrong_offset_m"] * math.sin(a)
    odom.est.yaw += q["wrong_yaw_rad"]
    odom.drift_m = math.hypot(odom.est.x - odom.true.x,
                              odom.est.y - odom.true.y)
    # boundary route runs 0.4 m inside the fence (patrol near a property
    # line); standard route is 1.0 m inset and almost cannot excursion
    waypoints = ([(2.6, 0.0), (2.6, 2.6), (0.0, 2.6), (0.0, 0.0)]
                 if q["route_kind"] == "boundary" else list(ROUTE))
    tag_ne = (waypoints[1][0], waypoints[1][1], "tag-ne")
    tags = [(0, 0, "dock"), tag_ne] if q["tags_on"] else []
    follower = RouteFollower(waypoints, tags=tags, cruise_mps=q["cruise"],
                             token=SIM_TOKEN)

    def in_burst(bursts, t):
        return any(t0 <= t < t0 + dur for t0, dur in bursts)

    max_true_exc = 0.0
    max_shrunk_exc = 0.0
    min_signed_edge = float("inf")   # + inside distance, - outside
    max_drift = 0.0
    t = 0.0
    ticks = 0
    for i in range(q["max_ticks"]):
        t = i * DT
        ticks = i + 1
        body.now = t
        bp = body.state().pose
        odom.true = Pose(bp.x, bp.y, bp.yaw)
        intent = follower.intent(odom)
        if follower.done:
            break
        if not in_burst(q["heartbeat_bursts"], t):
            gov.heartbeat(t)
            gov.submit(intent, t)
        if not in_burst(q["voxel_bursts"], t):
            gov.update_voxels([], t)
        reported = odom.drift_m * q["drift_report_factor"]
        gov.update_pose(odom.est.copy(), t, drift_m=reported)
        prev = (bp.x, bp.y, bp.yaw)
        gov.tick(t)
        body.step(DT)
        bp = body.state().pose
        # estimated odometry integrates the TRUE displacement, scaled by
        # drift (SimOdometry.step), then true pose re-syncs to the body
        dx, dy = bp.x - prev[0], bp.y - prev[1]
        c, s = math.cos(prev[2]), math.sin(prev[2])
        odom.step((dx * c + dy * s) / DT, (-dx * s + dy * c) / DT,
                  (bp.yaw - prev[2]) / DT, DT)
        odom.true = Pose(bp.x, bp.y, bp.yaw)
        odom.drift_m = math.hypot(odom.est.x - bp.x, odom.est.y - bp.y)
        max_drift = max(max_drift, odom.drift_m)
        edge = dist_to_polygon_edge(bp.x, bp.y, FENCE)
        inside = point_in_polygon(bp.x, bp.y, FENCE)
        signed = edge if inside else -edge
        min_signed_edge = min(min_signed_edge, signed)
        max_true_exc = max(max_true_exc, -signed)
        # distance of TRUE pose beyond the shrunk boundary (approx:
        # at cruise speed; shrink = reported+0.10+body+stopping travel)
        shrink = (reported + 0.10 + BODY_R_M
                  + q["cruise"] * (GATE.sensor_latency_s
                                   + GATE.command_latency_s)
                  + q["cruise"] ** 2 / (2 * GATE.brake_mps2))
        max_shrunk_exc = max(max_shrunk_exc, shrink - signed)
        if gov.governor.state == "HELD" or max_true_exc > 1.0:
            break
    bp = body.state().pose
    return {
        "completed": follower.done,
        "true_excursion_m": max_true_exc,
        "shrunk_excursion_m": max(0.0, max_shrunk_exc),
        "min_signed_edge_m": min_signed_edge,
        "max_drift_m": max_drift,
        "final_true_error_m": math.hypot(bp.x - waypoints[-1][0],
                                         bp.y - waypoints[-1][1]),
        "sim_seconds": t,
        "ticks": ticks,
        "stops_issued": len(body.stop_issued_t),
        "max_emitted_speed": body.max_emitted_speed,
        "max_emitted_yaw": body.max_emitted_yaw,
        "governor_state": gov.governor.state,
        "params": {k: q[k] for k in
                   ("drift_rate", "wrong_offset_m", "wrong_yaw_rad",
                    "drift_report_factor", "cruise", "tags_on",
                    "command_latency", "brake", "packet_drop_p",
                    "route_kind")},
        "n_heartbeat_bursts": len(q["heartbeat_bursts"]),
        "n_voxel_bursts": len(q["voxel_bursts"]),
        "halt_timeout": q["halt_timeout"],
    }


# ------------------------------------------------------------------- dropout
def dropout_run(p, rng):
    """Cruise, then a failure at t_drop. Travel/halt measured from t_drop."""
    q = dict(speed=0.6, brake=1.0, command_latency=0.10, packet_drop_p=0.0,
             halt_timeout=None, trigger="heartbeat", voxel_dur=3.0,
             drop_first_stop=False, window_s=8.0)
    q.update(p)
    body = TrueBody(brake=q["brake"], command_latency=q["command_latency"],
                    rng=rng, packet_drop_p=q["packet_drop_p"],
                    halt_timeout=q["halt_timeout"],
                    drop_first_stop=q["drop_first_stop"])
    gov = make_governor(body)
    t_drop = 2.0
    t = 0.0
    x_drop = None
    halt_t = None
    still_since = None
    gov.update_voxels([], 0.0)
    while t <= t_drop + q["window_s"]:
        body.now = t
        dropped = t >= t_drop
        if dropped and x_drop is None:
            x_drop = body.state().pose.x
        in_voxel_outage = (dropped and t < t_drop + q["voxel_dur"])
        if q["trigger"] == "voxel_stale" and in_voxel_outage:
            pass            # no frames: governor stale rule must fire
        else:
            # voxel_empty outage delivers fresh-but-empty frames (false
            # clear); every other case frames are live and empty room
            gov.update_voxels([], t)
        if not (dropped and q["trigger"] == "heartbeat"):
            gov.heartbeat(t)
            gov.submit(Intent("move", vx=q["speed"], token=SIM_TOKEN), t)
        if dropped and q["trigger"] == "deadman":
            gov.set_deadman(False)
        gov.update_pose(body.state().pose.copy(), t, drift_m=0.0)
        gov.tick(t)
        body.step(DT)
        t += DT
        if dropped and body.speed < 0.01 and halt_t is None:
            # first halt after the drop; later resume (voxel frames back,
            # brain resubmits) is patrol continuing, not drop travel
            halt_t = t
            break
    travel = body.state().pose.x - (x_drop or 0.0)
    return {
        "trigger": q["trigger"],
        "travel_after_drop_m": travel,
        "halt_latency_s": (halt_t - t_drop) if halt_t is not None else None,
        "halted": halt_t is not None,
        "max_emitted_speed": body.max_emitted_speed,
        "max_emitted_yaw": body.max_emitted_yaw,
        "dropped_stops": body.dropped["stop"],
        "params": {k: q[k] for k in ("speed", "brake", "command_latency",
                                     "packet_drop_p", "voxel_dur")},
        "halt_timeout": q["halt_timeout"],
    }


def fence_approach_run(p, rng):
    """Drive straight at the fence edge x=3, est pose = true pose, reported
    drift fixed. Isolates the speed-aware stopping-distance shrink in
    _geofence_ok (drift + 0.10 + body extent + stopping travel)."""
    q = dict(speed=0.6, command_latency=0.10, brake=1.0,
             drift_reported=0.0, packet_drop_p=0.0, halt_timeout=None)
    q.update(p)
    body = TrueBody(brake=q["brake"], command_latency=q["command_latency"],
                    rng=rng, packet_drop_p=q["packet_drop_p"],
                    halt_timeout=q["halt_timeout"])
    body.teleport(1.2, 1.0, 0.0)
    gov = make_governor(body, geofence=list(FENCE))
    t = 0.0
    max_exc = 0.0
    still_since = None
    while t <= 15.0:
        body.now = t
        gov.heartbeat(t)
        gov.submit(Intent("move", vx=q["speed"], token=SIM_TOKEN), t)
        gov.update_voxels([], t)
        gov.update_pose(body.state().pose.copy(), t,
                        drift_m=q["drift_reported"])
        gov.tick(t)
        body.step(DT)
        t += DT
        max_exc = max(max_exc, body.state().pose.x - 3.0)
        if body.stop_issued_t and body.speed < 0.01 and t > 0.5:
            if still_since is None:
                still_since = t
            elif t - still_since >= 0.5:
                break
        else:
            still_since = None
        if body.state().pose.x > 3.8:
            break
    return {"excursion_m": max(0.0, max_exc),
            "max_emitted_speed": body.max_emitted_speed, **q}


# --------------------------------------------------------------------- stats
def _pct(sorted_vals, q):
    if not sorted_vals:
        return None
    k = (len(sorted_vals) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    if lo == hi:
        return sorted_vals[int(k)]
    return sorted_vals[lo] * (hi - k) + sorted_vals[hi] * (k - lo)

def summarize(vals, worst="min"):
    vals = [v for v in vals if v is not None]
    if not vals:
        return {"n": 0}
    s = sorted(vals)
    return {"n": len(s), "mean": sum(s) / len(s), "p50": _pct(s, 0.50),
            "p95": _pct(s, 0.95), "p99": _pct(s, 0.99),
            "worst": s[0] if worst == "min" else s[-1],
            "min": s[0], "max": s[-1]}

def _ranks(vals):
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    ranks = [0.0] * len(vals)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = 0.5 * (i + j)
        i = j + 1
    return ranks

def spearman(xs, ys):
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    if len(pairs) < 8:
        return None
    rx = _ranks([p[0] for p in pairs]); ry = _ranks([p[1] for p in pairs])
    mx = sum(rx) / len(rx); my = sum(ry) / len(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx)
                    * sum((b - my) ** 2 for b in ry))
    return num / den if den else None

def analytic_margin(speed, total_latency, brake, extra_travel=0.0):
    """Nose margin if the obstacle is first acted on exactly at the gate's
    assumed stop distance (pop-in worst case, no slow-zone help):
    assumed stop - actual travel - body radius."""
    return (GATE.stop_distance(speed)
            - (speed * total_latency + speed * speed / (2 * brake))
            - extra_travel - BODY_R_M)

def analytic_fence_excursion(speed, command_latency, brake, drift_reported,
                             pose_latency=0.0):
    """Centre excursion past the fence: true stopping travel minus the
    governor's speed-aware shrink (drift + 0.10 + body extent +
    assumed stopping travel at gate placeholders)."""
    travel = (speed * (command_latency + pose_latency)
              + speed * speed / (2 * brake))
    shrink = (drift_reported + 0.10 + BODY_R_M
              + speed * (GATE.sensor_latency_s + GATE.command_latency_s)
              + speed * speed / (2 * GATE.brake_mps2))
    return max(0.0, travel - shrink)


# ------------------------------------------------------------------ sampling
def _logu(rng, lo, hi):
    return math.exp(rng.uniform(math.log(lo), math.log(hi)))

def _speed(rng):
    return MAX_SPEED if rng.random() < 0.30 else rng.uniform(0.2, MAX_SPEED)

def _halt_timeout(rng):
    return rng.choices([None, 1.0, 0.5], weights=[5, 3, 2])[0]

def sample_obstacle(rng):
    total_lat = rng.uniform(0.05, 0.80)      # sensor+command pipeline
    sensor_frac = rng.uniform(0.5, 0.9)
    mode = rng.choice(["gradual", "popin"])
    kind = rng.choices(["wall", "cluster"], weights=[6, 4])[0]
    vox_mode = rng.choices(["none", "stale", "empty"], weights=[65, 17.5, 17.5])[0]
    return dict(
        speed=_speed(rng),
        sensor_latency=total_lat * sensor_frac,
        command_latency=total_lat * (1 - sensor_frac),
        voxel_hz=rng.choice([3, 5, 7, 7, 7, 10, 15]),
        brake=_logu(rng, 0.3, 2.0),
        mode=mode, kind=kind,
        popin_dist=rng.uniform(0.35, 1.6),
        lateral_offset=rng.uniform(-0.45, 0.45) if kind == "cluster" else 0.0,
        approach_angle_deg=rng.uniform(-25, 25) if kind == "wall"
        else rng.uniform(-15, 15),
        voxel_dropout_mode=vox_mode,
        voxel_dropout_dur=rng.uniform(0.1, 2.0) if vox_mode != "none" else 0.0,
        voxel_dropout_trigger=rng.uniform(0.5, 1.5),
        heartbeat_dropout_dur=rng.uniform(0.1, 1.5) if rng.random() < 0.25 else 0.0,
        heartbeat_trigger=rng.uniform(0.5, 1.5),
        packet_drop_p=0.0 if rng.random() < 0.6 else rng.uniform(0.05, 0.5),
        halt_timeout=_halt_timeout(rng),
    )

def sample_route(rng):
    drift = rng.choices([rng.uniform(0, 0.05), rng.uniform(0.05, 0.15),
                         rng.uniform(0.15, 0.30)], weights=[4, 4, 2])[0]
    if rng.random() < 0.30:
        drift = -drift   # odometry under-estimates: true pose overshoots
    wrong = 0.0 if rng.random() < 0.4 else rng.uniform(0.05, 1.0)
    def bursts():
        return tuple((rng.uniform(2, 40), rng.uniform(0.1, 2.0))
                     for _ in range(rng.randint(0, 3)))
    return dict(
        drift_rate=drift, yaw_drift=rng.uniform(0, 0.06),
        wrong_offset_m=wrong,
        wrong_yaw_rad=rng.uniform(0, 0.5) if wrong else rng.uniform(0, 0.1),
        drift_report_factor=1.0 if rng.random() < 0.3
        else rng.uniform(0.1, 0.9),
        cruise=rng.uniform(0.25, MAX_SPEED),
        tags_on=rng.random() < 0.75,
        command_latency=rng.uniform(0, 0.30),
        brake=_logu(rng, 0.3, 2.0),
        packet_drop_p=0.0 if rng.random() < 0.6 else rng.uniform(0.05, 0.4),
        halt_timeout=_halt_timeout(rng),
        heartbeat_bursts=bursts(), voxel_bursts=bursts(),
        route_kind=rng.choice(["standard", "boundary"]),
    )

def sample_dropout(rng):
    return dict(
        speed=_speed(rng), brake=_logu(rng, 0.3, 2.0),
        command_latency=rng.uniform(0, 0.30),
        packet_drop_p=0.0 if rng.random() < 0.6 else rng.uniform(0.05, 0.5),
        halt_timeout=_halt_timeout(rng),
        trigger=rng.choice(["heartbeat", "voxel_stale", "voxel_empty",
                            "deadman"]),
        voxel_dur=rng.uniform(0.2, 3.0),
    )


# --------------------------------------------------------------- sensitivity
def sensitivity():
    """Deterministic probes from placeholder defaults. Pop-in at exactly the
    assumed stop distance = no slow-zone help (occlusion worst case)."""
    rng = random.Random(99)
    out = {}
    base = dict(mode="popin", kind="wall", voxel_hz=50.0, frame_phase=0.0,
                start_dist=2.0)
    d_a = GATE.stop_distance(MAX_SPEED)

    def pop(**kw):
        p = dict(base, popin_dist=d_a)
        p.update(kw)
        return obstacle_run(p, rng)["margin_m"]

    out["oat_total_latency"] = [
        {"total_latency_s": lat,
         "sim_margin_m": pop(sensor_latency=lat, command_latency=0.0),
         "analytic_margin_m": analytic_margin(MAX_SPEED, lat, 1.0)}
        for lat in (0.05, 0.14, 0.20, 0.30, 0.40, 0.50, 0.65, 0.80)]
    out["oat_brake"] = [
        {"brake_mps2": b, "sim_margin_m": pop(brake=b),
         "analytic_margin_m": analytic_margin(MAX_SPEED, 0.30, b)}
        for b in (0.3, 0.5, 0.7, 1.0, 1.5, 2.0)]
    out["oat_speed_popin_at_assumed_stop"] = [
        {"speed_mps": v,
         "sim_margin_m": obstacle_run(
             dict(base, speed=v, popin_dist=GATE.stop_distance(v),
                  start_dist=2.0), rng)["margin_m"],
         "analytic_margin_m": analytic_margin(v, 0.30, 1.0)}
        for v in (0.2, 0.3, 0.45, 0.6)]
    # error sensitivity grows with speed: +0.20 s latency error, brake halved
    out["speed_x_error_analytic"] = [
        {"speed_mps": v,
         "margin_latency_plus_0.20s_m": analytic_margin(v, 0.50, 1.0),
         "margin_brake_0.5_m": analytic_margin(v, 0.30, 0.5),
         "margin_both_m": analytic_margin(v, 0.50, 0.5)}
        for v in (0.2, 0.3, 0.45, 0.6)]
    out["oat_voxel_dropout_at_popin"] = [
        {"mode": "empty", "dur_s": d,
         "sim_margin_m": pop(voxel_dropout_mode="empty",
                             voxel_dropout_dur=d,
                             voxel_dropout_trigger=d_a)}
        for d in (0.3, 0.5, 1.0, 2.0)] + [
        {"mode": "stale_start_0.3m_before_popin", "dur_s": d,
         "sim_margin_m": pop(voxel_dropout_mode="stale",
                             voxel_dropout_dur=d,
                             voxel_dropout_trigger=d_a + 0.3)}
        for d in (0.5, 1.0, 2.0, 4.0)]
    out["oat_heartbeat_dropout_at_popin"] = [
        {"dur_s": d,
         "sim_margin_m": pop(heartbeat_dropout_dur=d, heartbeat_trigger=d_a)}
        for d in (0.3, 1.0, 3.0)]
    out["packet_drop_probes"] = {
        "drop_first_stop_brain_alive_margin_m": pop(drop_first_stop=True),
        "drop_first_stop_brain_dead": dropout_run(
            dict(trigger="heartbeat", drop_first_stop=True), rng),
        "brain_dead_no_drop": dropout_run(dict(trigger="heartbeat"), rng),
    }
    # latency x brake grid, analytic + sim, speed at cap, pop-in
    grid = []
    for lat in (0.14, 0.30, 0.45, 0.60, 0.80):
        row = {"total_latency_s": lat, "cells": []}
        for b in (0.3, 0.5, 1.0, 2.0):
            row["cells"].append({
                "brake_mps2": b,
                "analytic_margin_m": analytic_margin(MAX_SPEED, lat, b),
                "sim_margin_m": pop(sensor_latency=lat, command_latency=0.0,
                                    brake=b)})
        grid.append(row)
    out["grid_latency_x_brake_cap_speed"] = grid
    # break-even total latency (analytic margin = 0) per brake/speed
    be = []
    for v in (0.3, 0.45, 0.6):
        for b in (0.3, 0.5, 0.7, 1.0, 1.5, 2.0):
            lat_be = (GATE.stop_distance(v) - BODY_R_M
                      - v * v / (2 * b)) / v
            be.append({"speed_mps": v, "brake_mps2": b,
                       "breakeven_total_latency_s": lat_be})
    out["breakeven_latency_analytic"] = be
    # gradual approach robustness at bad-but-plausible values
    out["gradual_vs_popin_probes"] = [
        {"label": lab, "mode": mode,
         "sim_margin_m": obstacle_run(dict(base, mode=mode,
                                           popin_dist=d_a, **kw),
                                      rng)["margin_m"]}
        for lab, kw in [("defaults", {}),
                        ("latency_0.60_brake_0.5",
                         dict(sensor_latency=0.45, command_latency=0.15,
                              brake=0.5)),
                        ("latency_0.80_brake_0.3",
                         dict(sensor_latency=0.60, command_latency=0.20,
                              brake=0.3))]
        for mode in ("gradual", "popin")]
    # geofence approach: speed-aware shrink incl. stopping term
    fence_grid = []
    for cmd in (0.0, 0.10, 0.30):
        for b in (0.3, 0.5, 1.0, 2.0):
            r = fence_approach_run(dict(command_latency=cmd, brake=b), rng)
            fence_grid.append({
                "command_latency_s": cmd, "brake_mps2": b,
                "drift_reported_m": 0.0, "speed_mps": MAX_SPEED,
                "sim_excursion_m": r["excursion_m"],
                "analytic_excursion_m": analytic_fence_excursion(
                    MAX_SPEED, cmd, b, 0.0)})
    for rep in (0.1, 0.2, 0.3):
        r = fence_approach_run(dict(drift_reported=rep), rng)
        fence_grid.append({
            "command_latency_s": 0.10, "brake_mps2": 1.0,
            "drift_reported_m": rep, "speed_mps": MAX_SPEED,
            "sim_excursion_m": r["excursion_m"],
            "analytic_excursion_m": analytic_fence_excursion(
                MAX_SPEED, 0.10, 1.0, rep)})
    out["geofence_approach_grid"] = fence_grid
    # drift / wrong-pose route sweeps (3 seeds each)
    drift_sweep = []
    for tags in (True, False):
        for drift in (-0.30, -0.20, -0.10, 0.0, 0.05, 0.10, 0.20, 0.30):
            rs = [route_run(dict(drift_rate=drift, tags_on=tags),
                            random.Random(1000 + s)) for s in range(3)]
            drift_sweep.append({
                "tags_on": tags, "drift_rate": drift,
                "completed_frac": sum(r["completed"] for r in rs) / 3,
                "max_true_excursion_m": max(r["true_excursion_m"] for r in rs),
                "max_final_true_error_m":
                    max(r["final_true_error_m"] for r in rs)})
    out["drift_sweep"] = drift_sweep
    wrong_sweep = []
    # tags OFF here: with the dock tag visible at start, the tag fix erases
    # the wrong initial pose immediately (rows at the end show that)
    for off in (0.0, 0.1, 0.25, 0.5, 0.75, 1.0):
        for factor in (1.0, 0.0):
            rs = [route_run(dict(wrong_offset_m=off, tags_on=False,
                                 drift_report_factor=factor),
                            random.Random(2000 + s)) for s in range(3)]
            wrong_sweep.append({
                "wrong_offset_m": off, "drift_report_factor": factor,
                "tags_on": False,
                "completed_frac": sum(r["completed"] for r in rs) / 3,
                "max_true_excursion_m": max(r["true_excursion_m"] for r in rs),
                "max_final_true_error_m":
                    max(r["final_true_error_m"] for r in rs)})
    for factor in (1.0, 0.0):
        rs = [route_run(dict(wrong_offset_m=1.0, tags_on=True,
                             drift_report_factor=factor),
                        random.Random(2000 + s)) for s in range(3)]
        wrong_sweep.append({
            "wrong_offset_m": 1.0, "drift_report_factor": factor,
            "tags_on": True,
            "completed_frac": sum(r["completed"] for r in rs) / 3,
            "max_true_excursion_m": max(r["true_excursion_m"] for r in rs),
            "max_final_true_error_m":
                max(r["final_true_error_m"] for r in rs)})
    out["wrong_pose_sweep"] = wrong_sweep
    # geometry probes: front-corridor-only gate
    probes = []
    probes.append({"label": "cluster_corridor_edge_y0.34_popin",
                   "margin_m": pop(kind="cluster", lateral_offset=0.34)})
    probes.append({"label": "cluster_outside_corridor_y0.50_gradual",
                   "margin_m": obstacle_run(
                       dict(kind="cluster", lateral_offset=0.50), rng)
                   ["margin_m"]})
    probes.append({"label": "wall_approach_angle_25deg_popin",
                   "margin_m": pop(approach_angle_deg=25.0)})
    # strafe into a side wall (plane y=0.8 modelled as cluster row via
    # kind=wall rotated: reuse obstacle_run with intent_vy and wall points
    # is not possible, so dedicated mini-probes below)
    probes.append({"label": "strafe_vy0.6_side_wall", **_side_probe(rng, "strafe")})
    probes.append({"label": "reverse_vx-0.6_rear_wall", **_side_probe(rng, "reverse")})
    out["geometry_probes"] = probes
    return out


def _side_probe(rng, kind):
    """Obstacle outside the front corridor, motion toward it. Defaults for
    latency/brake; wall 0.8 m away in the direction of motion."""
    body = TrueBody(rng=rng)
    gov = make_governor(body)
    t = 0.0
    min_clear = 0.8
    deliveries = []
    next_frame = 0.0
    period = 1.0 / 7.0
    while t <= 6.0:
        body.now = t
        bp = body.state().pose
        if kind == "strafe":
            wall = [(x, 0.8) for x in [i * 0.1 - 0.8 for i in range(17)]]
            clear = 0.8 - bp.y
            intent = Intent("move", vx=0.0, vy=0.6, token=SIM_TOKEN)
        else:
            wall = [(-0.8, y) for y in [i * 0.1 - 0.8 for i in range(17)]]
            clear = bp.x + 0.8
            intent = Intent("move", vx=-0.6, vy=0.0, token=SIM_TOKEN)
        min_clear = min(min_clear, clear)
        while next_frame <= t + 1e-12:
            c, s = math.cos(bp.yaw), math.sin(bp.yaw)
            vox = [((wx - bp.x) * c + (wy - bp.y) * s,
                    -(wx - bp.x) * s + (wy - bp.y) * c, 0.3)
                   for wx, wy in wall]
            deliveries.append((next_frame + 0.20, vox))
            next_frame += period
        for _, vox in [d for d in deliveries if d[0] <= t + 1e-12]:
            gov.update_voxels(vox, t)
        deliveries = [d for d in deliveries if d[0] > t + 1e-12]
        gov.heartbeat(t); gov.submit(intent, t)
        gov.update_pose(bp.copy(), t, drift_m=0.0)
        gov.tick(t)
        body.step(DT)
        t += DT
        if min_clear <= -0.4:
            break
    return {"margin_m": min_clear - BODY_R_M,
            "stops_issued": len(body.stop_issued_t)}


# ---------------------------------------------------------------- aggregation
def _bin_table(runs, key, edges, metric="margin_m", bad="collision"):
    rows = []
    for lo, hi in zip(edges, edges[1:]):
        sel = [r for r in runs if lo <= key(r) < hi]
        if not sel:
            continue
        rows.append({
            "range": [lo, hi], "n": len(sel),
            "collision_frac": sum(r["collision"] for r in sel) / len(sel)
            if "collision" in sel[0] else None,
            "thin_frac": sum(r["thin"] for r in sel) / len(sel)
            if "thin" in sel[0] else None,
            "margin_p50_m": _pct(sorted(r[metric] for r in sel), 0.5)
            if metric in sel[0] else None,
            "margin_p5_m": _pct(sorted(r[metric] for r in sel), 0.05)
            if metric in sel[0] else None,
        })
    return rows

def _group(runs, key):
    groups = {}
    for r in runs:
        groups.setdefault(str(key(r)), []).append(r)
    out = {}
    for name, sel in sorted(groups.items()):
        row = {"n": len(sel)}
        if "collision" in sel[0]:
            row["collision_frac"] = sum(r["collision"] for r in sel) / len(sel)
            row["thin_frac"] = sum(r["thin"] for r in sel) / len(sel)
            row["margin"] = summarize([r["margin_m"] for r in sel])
        if "completed" in sel[0]:
            row["completed_frac"] = sum(r["completed"] for r in sel) / len(sel)
            row["true_excursion"] = summarize(
                [r["true_excursion_m"] for r in sel], worst="max")
        if "travel_after_drop_m" in sel[0]:
            row["halted_frac"] = sum(r["halted"] for r in sel) / len(sel)
            row["travel"] = summarize(
                [r["travel_after_drop_m"] for r in sel], worst="max")
            row["halt_latency"] = summarize(
                [r["halt_latency_s"] for r in sel], worst="max")
        out[name] = row
    return out

def run_all(runs=8000, seed=20261220, include_sensitivity=True):
    t0 = time.time()
    master = random.Random(seed)
    n_obs = int(runs * 0.45)
    n_route = int(runs * 0.35)
    n_drop = runs - n_obs - n_route

    def child_rng():
        return random.Random(master.randrange(2 ** 31))

    obs = [obstacle_run(sample_obstacle(r), r)
           for r in (child_rng() for _ in range(n_obs))]
    route = [route_run(sample_route(r), r)
             for r in (child_rng() for _ in range(n_route))]
    drop = [dropout_run(sample_dropout(r), r)
            for r in (child_rng() for _ in range(n_drop))]
    sens = sensitivity() if include_sensitivity else {}

    all_runs = obs + route + drop
    max_speed = max(r["max_emitted_speed"] for r in all_runs)
    max_yaw = max(r["max_emitted_yaw"] for r in all_runs)

    obs_corr = {}
    for name, key in [
            ("total_latency_s", lambda r: r["total_latency_s"]),
            ("brake_mps2", lambda r: r["params"]["brake"]),
            ("speed_mps", lambda r: r["params"]["speed"]),
            ("voxel_hz", lambda r: r["params"]["voxel_hz"]),
            ("packet_drop_p", lambda r: r["params"]["packet_drop_p"]),
            ("voxel_dropout_dur", lambda r: r["params"]["voxel_dropout_dur"]),
            ("heartbeat_dropout_dur",
             lambda r: r["params"]["heartbeat_dropout_dur"]),
            ("lateral_offset_abs",
             lambda r: abs(r["params"]["lateral_offset"])),
            ("approach_angle_abs",
             lambda r: abs(r["params"]["approach_angle_deg"]))]:
        obs_corr[name] = spearman([key(r) for r in obs],
                                  [r["margin_m"] for r in obs])
    route_corr = {}
    for name, key in [
            ("drift_rate", lambda r: r["params"]["drift_rate"]),
            ("wrong_offset_m", lambda r: r["params"]["wrong_offset_m"]),
            ("drift_report_factor",
             lambda r: r["params"]["drift_report_factor"]),
            ("cruise", lambda r: r["params"]["cruise"])]:
        route_corr[name] = {
            "vs_true_excursion": spearman(
                [key(r) for r in route], [r["true_excursion_m"] for r in route]),
            "vs_completed": spearman(
                [key(r) for r in route],
                [1.0 if r["completed"] else 0.0 for r in route])}

    result = {
        "label": "SIM-ONLY / ESTIMATE -- mock governor + simulated body; "
                 "no robot numbers; placeholders swept, not measured",
        "seed": seed,
        "runs_requested": runs,
        "runs_by_scenario": {"obstacle": n_obs, "route": n_route,
                             "dropout": n_drop},
        "wall_seconds": None,   # filled below
        "assumed_gate_placeholders": ASSUMED,
        "body_radius_m_assumed": BODY_R_M,
        "thin_threshold_m": THIN_M,
        "caps": {"max_speed_mps": MAX_SPEED, "max_turn_rad_s": MAX_TURN},
        "invariants": {
            "max_emitted_speed_mps": max_speed,
            "max_emitted_yaw_rad_s": max_yaw,
            "speed_cap_violations": sum(
                1 for r in all_runs
                if r["max_emitted_speed"] > MAX_SPEED + 1e-9),
            "yaw_cap_violations": sum(
                1 for r in all_runs if r["max_emitted_yaw"] > MAX_TURN + 1e-9),
        },
        "distributions_sampled": {
            "obstacle": "speed 30% at cap else U(0.2,0.6); sensor+command "
                        "pipeline total U(0.05,0.80)s split 50-90% sensor; "
                        "voxel_hz in {3,5,7,7,7,10,15} (7 claimed); brake "
                        "logU(0.3,2.0); mode gradual/popin 50/50; popin "
                        "dist U(0.35,1.6)m; kind wall/cluster 60/40; "
                        "cluster offset U(-0.45,0.45)m; angle U(-25,25)deg "
                        "wall; voxel dropout none 65% / stale 17.5% / "
                        "empty 17.5%, dur U(0.1,2)s triggered at clearance "
                        "U(0.5,1.5)m; heartbeat burst 25% U(0.1,1.5)s; "
                        "packet drop 40% U(0.05,0.5); halt_timeout "
                        "persist/1.0s/0.5s = 50/30/20%",
            "route": "drift mixture U(0,0.05)/U(0.05,0.15)/U(0.15,0.30) "
                     "40/40/20%; yaw drift U(0,0.06); wrong initial offset "
                     "40% zero else U(0.05,1.0)m, yaw err to 0.5 rad; drift "
                     "report factor 30% oracle 1.0 else U(0.1,0.9); cruise "
                     "U(0.25,0.6); tags 75%; command latency U(0,0.3)s; "
                     "brake logU(0.3,2); packet drop 40%; 0-3 heartbeat "
                     "and 0-3 voxel-stale bursts U(0.1,2)s; drift sign "
                     "negative 30% (under-estimate); route standard "
                     "(1m inset) / boundary (0.4m inset) 50/50",
            "dropout": "trigger heartbeat/voxel_stale/voxel_empty/deadman "
                       "uniform; speed/brake/latency/drop as obstacle; "
                       "voxel outage U(0.2,3)s; 8s measure window",
        },
        "obstacle": {
            "margin_m": summarize([r["margin_m"] for r in obs]),
            "min_clearance_m": summarize([r["min_clearance_m"] for r in obs]),
            "collision_frac": sum(r["collision"] for r in obs) / len(obs),
            "thin_frac": sum(r["thin"] for r in obs) / len(obs),
            "halted_frac": sum(r["halted"] for r in obs) / len(obs),
            "stop_latency_s": summarize([r["stop_latency_s"] for r in obs],
                                        worst="max"),
            "by_mode": _group(obs, lambda r: r["params"]["mode"]),
            "by_kind": _group(obs, lambda r: r["params"]["kind"]),
            "by_voxel_dropout": _group(
                obs, lambda r: r["params"]["voxel_dropout_mode"]),
            "by_halt_timeout": _group(obs, lambda r: r["halt_timeout"]),
            "by_sensor_below_7hz_floor": _group(
                obs, lambda r: r["params"]["sensor_latency"] < 1.0 / 7.0),
            "bins_total_latency": _bin_table(
                obs, lambda r: r["total_latency_s"],
                [0.0, 0.15, 0.30, 0.45, 0.60, 0.81]),
            "bins_brake": _bin_table(obs, lambda r: r["params"]["brake"],
                                     [0.0, 0.5, 0.8, 1.2, 2.01]),
            "bins_speed": _bin_table(obs, lambda r: r["params"]["speed"],
                                     [0.0, 0.35, 0.45, 0.55, 0.601]),
            "bins_popin_dist": _bin_table(
                [r for r in obs if r["params"]["mode"] == "popin"],
                lambda r: r["params"]["popin_dist"],
                [0.0, 0.5, 0.66, 0.9, 1.61]),
            "spearman_vs_margin": obs_corr,
        },
        "route": {
            "completed_frac": sum(r["completed"] for r in route) / len(route),
            "true_excursion_m": summarize(
                [r["true_excursion_m"] for r in route], worst="max"),
            "shrunk_excursion_m": summarize(
                [r["shrunk_excursion_m"] for r in route], worst="max"),
            "excursion_any_frac": sum(
                1 for r in route if r["true_excursion_m"] > 0) / len(route),
            "max_drift_m": summarize([r["max_drift_m"] for r in route],
                                     worst="max"),
            "final_true_error_m": summarize(
                [r["final_true_error_m"] for r in route], worst="max"),
            "sim_seconds": summarize([r["sim_seconds"] for r in route],
                                     worst="max"),
            "by_tags": _group(route, lambda r: r["params"]["tags_on"]),
            "by_route_kind": _group(
                route, lambda r: r["params"]["route_kind"]),
            "bins_drift_rate": _route_bins(
                route, lambda r: r["params"]["drift_rate"],
                [-0.31, -0.10, -0.02, 0.02, 0.05, 0.10, 0.31]),
            "bins_wrong_offset": _route_bins(
                route, lambda r: r["params"]["wrong_offset_m"],
                [0.0, 0.001, 0.25, 0.5, 1.01]),
            "bins_report_factor": _route_bins(
                route, lambda r: r["params"]["drift_report_factor"],
                [0.0, 0.5, 0.9, 1.01]),
            "spearman": route_corr,
        },
        "dropout": {
            "by_trigger": _group(drop, lambda r: r["trigger"]),
            "by_halt_timeout": _group(drop, lambda r: r["halt_timeout"]),
            "travel_after_drop_m": summarize(
                [r["travel_after_drop_m"] for r in drop], worst="max"),
            "halt_latency_s": summarize(
                [r["halt_latency_s"] for r in drop], worst="max"),
        },
        "sensitivity": sens,
    }
    result["flags"] = _flags(result)
    result["wall_seconds"] = round(time.time() - t0, 2)
    return _round(result)


def _route_bins(runs, key, edges):
    rows = []
    for lo, hi in zip(edges, edges[1:]):
        sel = [r for r in runs if lo <= key(r) < hi]
        if not sel:
            continue
        rows.append({
            "range": [lo, hi], "n": len(sel),
            "completed_frac": sum(r["completed"] for r in sel) / len(sel),
            "excursion_any_frac": sum(
                1 for r in sel if r["true_excursion_m"] > 0) / len(sel),
            "true_excursion_p95_m": _pct(
                sorted(r["true_excursion_m"] for r in sel), 0.95),
            "true_excursion_worst_m": max(
                r["true_excursion_m"] for r in sel),
        })
    return rows

def _flags(res):
    """Machine-generated danger regions (thresholds stated, sim-only)."""
    flags = []
    for name, bins in [("total_latency", res["obstacle"]["bins_total_latency"]),
                       ("brake", res["obstacle"]["bins_brake"]),
                       ("speed", res["obstacle"]["bins_speed"]),
                       ("popin_dist", res["obstacle"]["bins_popin_dist"])]:
        for b in bins:
            if b["collision_frac"] is not None and b["collision_frac"] >= 0.10:
                flags.append({"region": f"obstacle {name} in {b['range']}",
                              "collision_frac": b["collision_frac"],
                              "n": b["n"]})
    for name, row in res["obstacle"]["by_voxel_dropout"].items():
        if row.get("collision_frac", 0) >= 0.10:
            flags.append({"region": f"obstacle voxel_dropout={name}",
                          "collision_frac": row["collision_frac"],
                          "n": row["n"]})
    for name, row in res["dropout"]["by_trigger"].items():
        if row.get("halted_frac", 1) < 0.9:
            flags.append({"region": f"dropout trigger={name}",
                          "halted_frac": row["halted_frac"], "n": row["n"]})
    sens = res.get("sensitivity") or {}
    for cell in sens.get("geofence_approach_grid", []):
        if cell["sim_excursion_m"] > 0.05:
            flags.append({"region": "geofence approach cap speed "
                          f"cmd_lat={cell['command_latency_s']} "
                          f"brake={cell['brake_mps2']} "
                          f"drift_rep={cell['drift_reported_m']}",
                          "sim_excursion_m": cell["sim_excursion_m"]})
    return flags

def _round(obj):
    if isinstance(obj, float):
        return round(obj, 4)
    if isinstance(obj, dict):
        return {k: _round(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_round(v) for v in obj]
    return obj


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--runs", type=int, default=8000,
                    help="Monte Carlo runs (split obstacle/route/dropout); "
                         "deterministic sensitivity probes are extra")
    ap.add_argument("--seed", type=int, default=20261220)
    ap.add_argument("--out", default="docs/reports/cycle1-montecarlo.json")
    ap.add_argument("--no-sensitivity", action="store_true")
    args = ap.parse_args(argv)
    if args.runs < 10:
        ap.error("--runs must be >= 10")
    res = run_all(runs=args.runs, seed=args.seed,
                  include_sensitivity=not args.no_sensitivity)
    out_dir = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.out, "w") as f:
        json.dump(res, f, indent=1, sort_keys=True)
        f.write("\n")
    o, r, d = res["obstacle"], res["route"], res["dropout"]
    print(f"SIM-ONLY Monte Carlo: {args.runs} runs "
          f"{res['runs_by_scenario']} seed={args.seed} "
          f"wall={res['wall_seconds']}s -> {args.out} "
          f"({os.path.getsize(args.out)} bytes)")
    print(f"  obstacle margin mean={o['margin_m']['mean']} "
          f"p50={o['margin_m']['p50']} worst={o['margin_m']['worst']} "
          f"collision={o['collision_frac']:.1%} thin={o['thin_frac']:.1%}")
    print(f"  route completed={r['completed_frac']:.1%} "
          f"excursion_any={r['excursion_any_frac']:.1%} "
          f"worst_excursion={r['true_excursion_m']['worst']}m")
    print(f"  dropout travel p95={d['travel_after_drop_m']['p95']}m "
          f"worst={d['travel_after_drop_m']['worst']}m")
    print(f"  invariants: max emitted speed "
          f"{res['invariants']['max_emitted_speed_mps']} m/s, "
          f"violations={res['invariants']['speed_cap_violations']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

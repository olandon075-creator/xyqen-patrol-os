#!/usr/bin/env python3
"""Combined route + obstacle-gate Monte Carlo. SIM-ONLY / ESTIMATE.

Deep Cycle 5 Lane B. Prior lanes measured the two halves apart:
Cycle 1/3 stop sweep = straight wall approach, no route; Cycle 1/2
route envelope = drift/geofence loop, no obstacle. This tool runs
BOTH at once through the current code: BodyD -> Governor (sole
egress, caps 0.6/0.8 unchanged, ObstacleGate placeholder defaults
sensor 0.30 s / command 0.21 s / brake 0.5 m/s^2 / base margin
0.30 m, stop distance at cap 0.966 m, Cycle 4 time-based
clear-confirmation 3.0 s + 3 frames) + RouteFollower + SimOdometry
drift, against TrueBody physics (tools/monte_carlo.py) whose TRUE
sensor/command latency and brake deceleration the gate does not know.

Scenario (synthetic, named so it can be argued with): the sim.py
2x2 m square loop (0,0)->(2,0)->(2,2)->(0,2)->(0,0), AprilTag-style
resets at dock + NE corner, geofence = route bbox expanded by a
sampled inset (Cycle 2 envelope: completion cliff at inset = shrink;
recovery inset >=1.2 m). A person-sized voxel cluster (4 points,
0.2x0.2 m, sparse compressed-voxel person) stands on leg 2 at (2.0 + lateral_offset, 1.0), 2.24 m from the
dock, so scene baseline + occupancy memory establish on leg 1
before any dropout/appearance trigger can fire (an earlier draft
put it 1.0 m from the dock, inside trigger range at t=0, and
measured scenario geometry, not the gate). It is physical from
t=0, leaves dwell_s after the dog starts leg 2 within 1.5 m of it
(person steps away). Dropout likewise only triggers on leg 2
(follower heading for (2,2)) at dropout_trigger centre distance,
mirroring the sweep's clearance trigger; triggering on leg 1 would
spend the dropout before the cluster is ever in the corridor., so route completion requires the gate to stop/
creep, then re-clear (density + 3 s clear-confirmation) and resume.
No operator ack exists in this sim: a HELD latch (geofence breach
of the drift-shrunk fence) ends the run incomplete, as does timeout
(75 sim-s), stuck (no progress 15 s after the obstacle left;
decay bound is 100 frames = 10-20 s at 5-10 Hz, so a 5 Hz
stuck run might have decay-released had it waited -- completion
means completes without a 15 s stall, named as such), or
timeout. (Cycle 5 closing: the old margin < -0.35 m deep-
penetration break was dead code -- margin = centre distance
- 0.30 >= -0.30 by geometry -- and has been removed; low
percentiles sit on the -0.30 geometric floor, not a censor.
Collision = centre-disc contact only: cluster points extend
+-0.10 m, no person radius is added, and margin is sampled at
50 ms ticks, so point-overlap contact is understated. The
definition must travel with every fraction.)

Obstacle visibility modes, stratified equal weights (comparison
design, NOT prevalence):
  gradual          cluster visible from the start
  popin            invisible until centre distance <= appearance_dist
                   (occlusion / appearance-delay ghosting, CLAIMED
                   1-3 s in CLAIMS.md Cycle 1)
  fresh_empty      visible, then frames go EMPTY for dropout_dur
                   starting at dropout_trigger distance (false clear;
                   density-collapse defence)
  coherent_partial cluster points vanish, far scene stays, for
                   dropout_dur (occupancy memory + clear-confirmation
                   defence; dropout > 3.0 s can false-clear, Cycle 4)
Far scene = synthetic ring of ring_points at 2.8 m in body frame
(outside slow zone and memory range; slowly rotating so frames are
never frozen repeats). Its only job is scene density: cluster share
4/(4+ring) crosses the gate's 0.90 clear-density ratio between
ring=32 (88.9% density on vanish, ineligible, latch/creep) and
ring=64 (94.1%, density-consistent, 3 s confirmation). Real voxel
density/share on this Air is UNKNOWN (T5); ring_points is sampled
from {8, 16, 32, 64} precisely so that assumption is visible in the
sensitivity table instead of baked in.

Margin = min centre distance to cluster centre - BODY_R_M (0.30 m
assumed body half-extent, ESTIMATE, = gate base margin). Margin
<= 0 = collision (nose contact with cluster centre disc), 0..0.10
near-miss, < -0.10 severe. Fence margin = min signed centre
distance to fence edge - BODY_R_M; excursion = centre outside.
Completion = follower done; clean completion = completed with no
collision and no excursion. All fractions CONDITIONAL on the
assumed distributions in sample_params (placeholder-centred with
worse-than-placeholder tails, inherited from the Cycle 3 sweep;
drift/inset/dwell/offset ranges are ESTIMATEs, drift on Air
UNKNOWN). Nothing here is a robot number.

Speed: audit log is stubbed (NullAudit) -- hash-chaining 20 Hz Move
entries is ~15% of runtime and audit is not under test here; a test
pins identical motion outcomes with the real AuditLog on a fixed
scenario. Runs are pre-sampled in the master process with per-run
seeds, so results are identical for any worker count (pinned by
test). Deterministic given seed (wall time aside).

  python3 tools/cycle5_route_gate_mc.py --runs 5000 --seed 20261221 \
      --out docs/reports/cycle5-route-gate-mc.json
"""
import argparse, json, math, os, random, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from monte_carlo import TrueBody, spearman, DT, BODY_R_M, SIM_TOKEN
from stop_distance_sweep import wilson, distribution, frac_ci, _pct
from patrol_os.bodyd import BodyD
from patrol_os.follower import RouteFollower, SimOdometry
from patrol_os.governor import (MAX_SPEED, MAX_TURN, dist_to_polygon_edge,
                                point_in_polygon)
from patrol_os.obstacle import ObstacleGate
from patrol_os.port import Pose

GATE = ObstacleGate()          # placeholder defaults, never retuned here
MODES = ("gradual", "popin", "fresh_empty", "coherent_partial")
ROUTE = [(2.0, 0.0), (2.0, 2.0), (0.0, 2.0), (0.0, 0.0)]
TAGS = [(0, 0, "dock"), (2, 2, "tag-ne")]
CLUSTER = [(dx, dy) for dx in (-0.10, 0.10)
           for dy in (-0.10, 0.10)]                 # 4 points
NEAR_MISS_M = 0.10
SEVERE_M = -0.10
MAX_T_S = 75.0


class QuietTrueBody(TrueBody):
    # harness only: command log list is never read here; physics,
    # latency queue, brake, cap tracking identical to TrueBody
    def _log(self, name, *a):
        return 0


class NullAudit:
    """Audit stub for MC speed (see module docstring). Motion paths
    only call add(); governor __init__ reads the three attrs below."""
    tamper_detected = False
    startup_verify_reason = ""
    checkpoint_error = None

    def __init__(self):
        self.entries = 0

    def add(self, now, kind, detail=""):
        self.entries += 1

    def reanchor_checkpoint(self):
        return True


def signed_edge_square(x, y, inset):
    """Exact signed centre distance to the axis-aligned square fence
    [-inset, 2+inset]^2 (+ inside). Pinned against governor's
    dist_to_polygon_edge/point_in_polygon in tests."""
    dx = max(-inset - x, x - (2 + inset))
    dy = max(-inset - y, y - (2 + inset))
    if dx <= 0 and dy <= 0:
        return -max(dx, dy)
    return -math.hypot(max(dx, 0.0), max(dy, 0.0))


def _finite(name, v, lo=None, hi=None):
    if isinstance(v, bool) or not isinstance(v, (int, float)) \
            or (isinstance(v, int) and abs(v) > 10 ** 15) \
            or not math.isfinite(v) \
            or (lo is not None and v < lo) or (hi is not None and v > hi):
        raise ValueError(f"{name}={v!r} outside safe range")
    return float(v)


def run_one(p, rng, real_audit=False):
    """One combined route+gate run. See module docstring for p keys;
    defaults are placeholder-true gradual at cruise 0.45, inset 1.4."""
    q = dict(mode="gradual", cruise=0.45, inset_m=1.4, drift_rate=0.05,
             yaw_drift=0.02, drift_report_factor=1.0,
             sensor_latency_s=0.23, command_latency_s=0.21,
             brake_mps2=0.5, voxel_hz=7.0, dropout_dur_s=1.0,
             dropout_trigger_m=1.2, appearance_dist_m=0.966,
             obstacle_dwell_s=6.0, lateral_offset_m=0.0, ring_points=16,
             frame_phase_s=None, max_t_s=MAX_T_S)
    if not isinstance(p, dict):
        raise ValueError("params must be a dict")
    unknown = set(p) - set(q)
    if unknown:
        # Typo'd key silently ran the default experiment (Cycle 5).
        raise ValueError(f"unknown params: {sorted(unknown)}")
    q.update(p)
    if q["mode"] not in MODES:
        raise ValueError(f"mode={q['mode']!r}")
    _finite("cruise", q["cruise"], 0.0, MAX_SPEED)
    if q["cruise"] <= 0:
        raise ValueError("cruise must be > 0")
    # Every parameter bounded (Cycle 5 closing): voxel_hz=1e9
    # OOM-killed a reviewer probe via deliveries explosion, and
    # frame_phase_s/max_t_s NaN/negative ran silently. Bounds are
    # generous vs sampled ranges; they exist to fail loud, not to
    # narrow the experiment design.
    _finite("inset_m", q["inset_m"], 0.0, 10.0)
    _finite("drift_rate", q["drift_rate"], 0.0, 1.0)
    _finite("yaw_drift", q["yaw_drift"], -0.5, 0.5)
    _finite("drift_report_factor", q["drift_report_factor"], 0.0, 2.0)
    _finite("sensor_latency_s", q["sensor_latency_s"], 0.0, 5.0)
    _finite("command_latency_s", q["command_latency_s"], 0.0, 5.0)
    _finite("brake_mps2", q["brake_mps2"], 0.0, 5.0)
    if q["brake_mps2"] <= 0:
        raise ValueError("brake_mps2 must be > 0")
    _finite("voxel_hz", q["voxel_hz"], 0.0, 60.0)
    if q["voxel_hz"] <= 0:
        raise ValueError("voxel_hz must be > 0")
    _finite("dropout_dur_s", q["dropout_dur_s"], 0.0, 60.0)
    _finite("dropout_trigger_m", q["dropout_trigger_m"], 0.0, 10.0)
    _finite("appearance_dist_m", q["appearance_dist_m"], 0.0, 10.0)
    _finite("obstacle_dwell_s", q["obstacle_dwell_s"], 0.0, 120.0)
    _finite("lateral_offset_m", q["lateral_offset_m"], -1.0, 1.0)
    if q["frame_phase_s"] is not None:
        _finite("frame_phase_s", q["frame_phase_s"], 0.0, 60.0)
    _finite("max_t_s", q["max_t_s"], 0.0, 3600.0)
    if q["max_t_s"] <= 0:
        raise ValueError("max_t_s must be > 0")
    if type(q["ring_points"]) is not int \
            or q["ring_points"] not in (8, 16, 32, 64):
        raise ValueError("ring_points must be 8/16/32/64")

    inset = q["inset_m"]
    fence = [(-inset, -inset), (2 + inset, -inset),
             (2 + inset, 2 + inset), (-inset, 2 + inset)]
    body = QuietTrueBody(brake=q["brake_mps2"],
                    command_latency=q["command_latency_s"], rng=rng)
    gov_kw = dict(motion_token=SIM_TOKEN)
    if not real_audit:
        gov_kw["audit"] = NullAudit()
    gov = BodyD(body, geofence=fence, **gov_kw)
    gov.set_deadman(True)
    odom = SimOdometry(seed=rng.randrange(2 ** 31),
                       drift_rate=q["drift_rate"],
                       yaw_drift=q["yaw_drift"])
    follower = RouteFollower(list(ROUTE), tags=list(TAGS),
                             cruise_mps=q["cruise"], token=SIM_TOKEN)
    obs = (2.0 + q["lateral_offset_m"], 1.0)
    ring_base = [(2.8 * math.cos(2 * math.pi * i / q["ring_points"]),
                  2.8 * math.sin(2 * math.pi * i / q["ring_points"]))
                 for i in range(q["ring_points"])]
    # 64 precomputed rotations cycled per frame: content never frozen,
    # no per-frame trig (runtime; rotation itself is scene dressing)
    rings = []
    for k in range(64):
        cr, sr = math.cos(0.01 * k), math.sin(0.01 * k)
        rings.append([(x * cr - y * sr, x * sr + y * cr, 0.3)
                      for x, y in ring_base])
    period = 1.0 / q["voxel_hz"]
    phase = rng.uniform(0, period) if q["frame_phase_s"] is None \
        else q["frame_phase_s"]
    next_frame = phase
    frame_seq = 0
    from collections import deque
    deliveries = deque()       # (deliver_t, voxels), time-ordered
    drop_window = None
    encounter_t = None         # first within 2.0 m of cluster
    leave_t = None
    min_centre = math.hypot(obs[0], obs[1])
    min_signed_edge = float("inf")
    max_drift = 0.0
    end_reason = "timeout"
    # stuck checkpoint: (t, x, y, follower.idx) refreshed on progress
    ckpt = (0.0, 0.0, 0.0, 0)
    t = 0.0
    tick_i = 0
    gov.update_voxels([], 0.0)
    while t <= q["max_t_s"]:
        body.now = t
        bp = body.state().pose
        dist_obs = math.hypot(bp.x - obs[0], bp.y - obs[1])
        if encounter_t is None and follower.idx >= 1 and dist_obs <= 1.5:
            encounter_t = t
            leave_t = t + q["obstacle_dwell_s"]
        present = leave_t is None or t < leave_t
        if (q["mode"] in ("fresh_empty", "coherent_partial")
                and drop_window is None and present
                and follower.idx >= 1
                and dist_obs <= q["dropout_trigger_m"]):
            drop_window = (t, t + q["dropout_dur_s"])
        # sensor frames: capture at frame time (approx: tick pose,
        # frame times fall inside the 50 ms tick grid, as Cycle 3),
        # deliver after sampled pipeline latency
        while next_frame <= t + 1e-12:
            in_drop = (drop_window
                       and drop_window[0] <= next_frame < drop_window[1])
            if in_drop and q["mode"] == "fresh_empty":
                vox = []
            else:
                vox = list(rings[frame_seq % 64])
                visible = present and not (
                    in_drop and q["mode"] == "coherent_partial") and not (
                    q["mode"] == "popin"
                    and dist_obs > q["appearance_dist_m"])
                if visible:
                    c, s = math.cos(bp.yaw), math.sin(bp.yaw)
                    for dx, dy in CLUSTER:
                        wx, wy = obs[0] + dx - bp.x, obs[1] + dy - bp.y
                        vox.append((wx * c + wy * s, -wx * s + wy * c, 0.3))
            deliveries.append((next_frame + q["sensor_latency_s"], vox))
            next_frame += period
            frame_seq += 1
        while deliveries and deliveries[0][0] <= t + 1e-12:
            gov.update_voxels(deliveries.popleft()[1], t)

        # brain intent + pose at 10 Hz (every 2nd tick); governor
        # tick/gate/heartbeat stay 20 Hz. Intent TTL is 1.0 s and
        # pose-stale 0.5 s, so 10 Hz brain is inside both budgets;
        # named here because steering granularity is a config choice.
        if tick_i % 2 == 0:
            odom.true = Pose(bp.x, bp.y, bp.yaw)
            intent = follower.intent(odom)
            if follower.done:
                end_reason = "completed"
                break
            gov.submit(intent, t)
            reported = odom.drift_m * q["drift_report_factor"]
            gov.update_pose(odom.est.copy(), t, drift_m=reported)
        gov.heartbeat(t)
        prev = (bp.x, bp.y, bp.yaw)
        gov.tick(t)
        body.step(DT)
        bp = body.state().pose
        # estimated odometry integrates TRUE displacement, drift-scaled
        dx, dy = bp.x - prev[0], bp.y - prev[1]
        c, s = math.cos(prev[2]), math.sin(prev[2])
        odom.step((dx * c + dy * s) / DT, (-dx * s + dy * c) / DT,
                  (bp.yaw - prev[2]) / DT, DT)
        odom.true = Pose(bp.x, bp.y, bp.yaw)
        odom.drift_m = math.hypot(odom.est.x - bp.x, odom.est.y - bp.y)
        max_drift = max(max_drift, odom.drift_m)
        if present or encounter_t is not None:
            # margin only while cluster physical (before leave_t);
            # after it leaves, passing its old spot is not contact
            if leave_t is None or t < leave_t:
                min_centre = min(min_centre,
                                 math.hypot(bp.x - obs[0], bp.y - obs[1]))
        signed = signed_edge_square(bp.x, bp.y, inset)
        min_signed_edge = min(min_signed_edge, signed)
        t += DT
        tick_i += 1
        if gov.governor.state == "HELD":
            end_reason = "held"
            break
        # No deep-collision break: margin >= -0.30 by geometry
        # (centre distance >= 0), so the old -0.35 censor could
        # never trigger (Cycle 5 closing, dead code removed).
        # stuck: obstacle gone, no waypoint progress + no motion 15 s
        if follower.idx != ckpt[3] or math.hypot(bp.x - ckpt[1],
                                                 bp.y - ckpt[2]) > 0.05:
            ckpt = (t, bp.x, bp.y, follower.idx)
        elif leave_t is not None and t >= leave_t and t - ckpt[0] >= 15.0:
            end_reason = "stuck"
            break
    margin = min_centre - BODY_R_M
    completed = follower.done
    excursion = min_signed_edge < 0.0
    return {
        "mode": q["mode"],
        "margin_m": margin,
        "collision": margin <= 0.0,
        "near_miss": 0.0 < margin < NEAR_MISS_M,
        "severe": margin < SEVERE_M,
        "fence_margin_m": min_signed_edge - BODY_R_M,
        "excursion": excursion,
        "completed": completed,
        "clean_completed": completed and margin > 0.0 and not excursion,
        "end_reason": end_reason,
        "encountered": encounter_t is not None,
        "sim_seconds": round(t, 2),
        "max_drift_m": max_drift,
        "tag_fixes": len(follower.tag_fixes),
        "max_emitted_speed": body.max_emitted_speed,
        "max_emitted_yaw": body.max_emitted_yaw,
        "governor_state": gov.governor.state,
        "params": {k: q[k] for k in
                   ("cruise", "inset_m", "drift_rate", "yaw_drift",
                    "drift_report_factor", "sensor_latency_s",
                    "command_latency_s", "brake_mps2", "voxel_hz",
                    "dropout_dur_s", "dropout_trigger_m",
                    "appearance_dist_m", "obstacle_dwell_s",
                    "lateral_offset_m", "ring_points")},
        "sensor_latency_eff_s": q["sensor_latency_s"] + phase,
        "total_latency_eff_s": q["sensor_latency_s"] + phase
        + q["command_latency_s"],
    }


# ---------------------------------------------------------------- sampling
def _logu(rng, lo, hi):
    return math.exp(rng.uniform(math.log(lo), math.log(hi)))


def sample_params(rng, mode):
    """ASSUMED distributions (sensitivity design, not measurements).
    Latency/brake/cruise/voxel inherited from Cycle 3 sweep:
    sensor pipeline 70% U(0.05,0.30)/30% U(0.30,0.65) s (effective
    adds frame phase; placeholder 0.30 effective), command 70%
    U(0.03,0.21)/30% U(0.21,0.45) s (placeholder 0.21), brake
    logU(0.25,1.5) m/s^2 (claimed 0.5-1.0, placeholder 0.5 claimed-
    worst), cruise 25% at cap 0.6 else U(0.38,0.6), voxel_hz in
    {5,5,7,7,10} (claimed 5-7 Hz band + 10 tail; 3 Hz excluded
    here, Cycle 3 sweep covered it). Route-side ESTIMATEs: inset U(1.0,1.6) m
    (Cycle 2 cliff/recovery band), drift_rate logU(0.01,0.20) of
    distance (sim default 0.05; Air UNKNOWN), yaw_drift U(-0.05,
    0.08), drift_report_factor 70% U(0.8,1.0)/30% U(0.3,0.8)
    (estimator under-report), dropout_dur U(0.2,4.5) s (extends
    past Cycle 4's 3.0 s clear-confirmation to probe the residual),
    dropout_trigger U(0.6,1.8) m, appearance_dist U(0.35,1.6) m,
    obstacle_dwell U(1.5,5) s after encounter, lateral_offset
    U(-0.25,0.25) m, ring_points in {8,16,32,64} (scene-density
    share assumption, see docstring)."""
    sensor = rng.uniform(0.05, 0.30) if rng.random() < 0.70 \
        else rng.uniform(0.30, 0.65)
    command = rng.uniform(0.03, 0.21) if rng.random() < 0.70 \
        else rng.uniform(0.21, 0.45)
    report = rng.uniform(0.8, 1.0) if rng.random() < 0.70 \
        else rng.uniform(0.3, 0.8)
    return dict(
        mode=mode,
        cruise=MAX_SPEED if rng.random() < 0.25
        else rng.uniform(0.38, MAX_SPEED),
        inset_m=rng.uniform(1.0, 1.6),
        drift_rate=_logu(rng, 0.01, 0.20),
        yaw_drift=rng.uniform(-0.05, 0.08),
        drift_report_factor=report,
        sensor_latency_s=sensor,
        command_latency_s=command,
        brake_mps2=_logu(rng, 0.25, 1.5),
        voxel_hz=rng.choice([5, 5, 7, 7, 10]),
        dropout_dur_s=rng.uniform(0.2, 4.5),
        dropout_trigger_m=rng.uniform(0.6, 1.8),
        appearance_dist_m=rng.uniform(0.35, 1.6),
        obstacle_dwell_s=rng.uniform(1.5, 5.0),
        lateral_offset_m=rng.uniform(-0.25, 0.25),
        ring_points=rng.choice([8, 16, 32, 64]),
    )


# ---------------------------------------------------------------- aggregate
def _block(runs):
    reasons = {}
    for r in runs:
        reasons[r["end_reason"]] = reasons.get(r["end_reason"], 0) + 1
    return {
        "n": len(runs),
        "margin_m": distribution([r["margin_m"] for r in runs]),
        "encountered": frac_ci(runs, lambda r: r["encountered"]),
        "margin_m_encountered_only": distribution(
            [r["margin_m"] for r in runs if r["encountered"]]),
        "fence_margin_m": distribution([r["fence_margin_m"] for r in runs]),
        "collision": frac_ci(runs, lambda r: r["collision"]),
        "near_miss": frac_ci(runs, lambda r: r["near_miss"]),
        "severe_penetration": frac_ci(runs, lambda r: r["severe"]),
        "collision_or_near_miss": frac_ci(
            runs, lambda r: r["collision"] or r["near_miss"]),
        "excursion": frac_ci(runs, lambda r: r["excursion"]),
        "completed": frac_ci(runs, lambda r: r["completed"]),
        "clean_completed": frac_ci(runs, lambda r: r["clean_completed"]),
        "sim_seconds": distribution([r["sim_seconds"] for r in runs]),
        "max_drift_m": distribution([r["max_drift_m"] for r in runs]),
        "end_reasons": reasons,
    }


def _bins(runs, key, edges):
    rows = []
    for lo, hi in zip(edges, edges[1:]):
        sel = [r for r in runs if lo <= key(r) < hi]
        if not sel:
            continue
        rows.append({
            "range": [lo, hi], "n": len(sel),
            "collision": frac_ci(sel, lambda r: r["collision"]),
            "near_miss": frac_ci(sel, lambda r: r["near_miss"]),
            "completed": frac_ci(sel, lambda r: r["completed"]),
            "clean_completed": frac_ci(sel, lambda r: r["clean_completed"]),
            "margin_p5_m": _pct(sorted(r["margin_m"] for r in sel), 0.05),
            "margin_p50_m": _pct(sorted(r["margin_m"] for r in sel), 0.50),
        })
    return rows


PARAM_KEYS = [
    ("cruise_mps", lambda r: r["params"]["cruise"]),
    ("inset_m", lambda r: r["params"]["inset_m"]),
    ("drift_rate", lambda r: r["params"]["drift_rate"]),
    ("yaw_drift", lambda r: r["params"]["yaw_drift"]),
    ("drift_report_factor", lambda r: r["params"]["drift_report_factor"]),
    ("sensor_latency_eff_s", lambda r: r["sensor_latency_eff_s"]),
    ("command_latency_s", lambda r: r["params"]["command_latency_s"]),
    ("total_latency_eff_s", lambda r: r["total_latency_eff_s"]),
    ("brake_mps2", lambda r: r["params"]["brake_mps2"]),
    ("voxel_hz", lambda r: r["params"]["voxel_hz"]),
    ("dropout_dur_s", lambda r: r["params"]["dropout_dur_s"]),
    ("dropout_trigger_m", lambda r: r["params"]["dropout_trigger_m"]),
    ("appearance_dist_m", lambda r: r["params"]["appearance_dist_m"]),
    ("obstacle_dwell_s", lambda r: r["params"]["obstacle_dwell_s"]),
    ("abs_lateral_offset_m",
     lambda r: abs(r["params"]["lateral_offset_m"])),
    ("ring_points", lambda r: r["params"]["ring_points"]),
]
# modes where each param is live (others: inert, Spearman is noise)
RELEVANT = {
    "dropout_dur_s": ("fresh_empty", "coherent_partial"),
    "dropout_trigger_m": ("fresh_empty", "coherent_partial"),
    "appearance_dist_m": ("popin",),
}
WORST_HIGH = {"cruise_mps", "drift_rate", "sensor_latency_eff_s",
              "command_latency_s", "total_latency_eff_s",
              "dropout_dur_s", "obstacle_dwell_s"}


def sensitivity(runs):
    out = {}
    for name, key in PARAM_KEYS:
        vals = sorted(key(r) for r in runs)
        q1, q3 = _pct(vals, 0.25), _pct(vals, 0.75)
        if name in WORST_HIGH:
            worst = [r for r in runs if key(r) >= q3]
            best = [r for r in runs if key(r) <= q1]
        else:
            worst = [r for r in runs if key(r) <= q1]
            best = [r for r in runs if key(r) >= q3]
        modes = RELEVANT.get(name, MODES)
        by_mode = {m: spearman([key(r) for r in runs if r["mode"] == m],
                               [r["margin_m"] for r in runs
                                if r["mode"] == m]) for m in MODES}
        rel = [abs(by_mode[m] or 0) for m in modes]
        out[name] = {
            "spearman_vs_margin_overall": spearman(
                [key(r) for r in runs], [r["margin_m"] for r in runs]),
            "spearman_vs_margin_by_mode": by_mode,
            "mean_abs_spearman_relevant_modes": sum(rel) / len(rel),
            "spearman_vs_clean_completed": spearman(
                [key(r) for r in runs],
                [1.0 if r["clean_completed"] else 0.0 for r in runs]),
            "collision_worst_quartile": frac_ci(
                worst, lambda r: r["collision"]),
            "collision_best_quartile": frac_ci(
                best, lambda r: r["collision"]),
            "clean_completed_worst_quartile": frac_ci(
                worst, lambda r: r["clean_completed"]),
            "clean_completed_best_quartile": frac_ci(
                best, lambda r: r["clean_completed"]),
            "quartile_bounds": [q1, q3],
        }
        out[name]["collision_quartile_contrast"] = (
            out[name]["collision_worst_quartile"]["frac"]
            - out[name]["collision_best_quartile"]["frac"])
        out[name]["clean_completed_quartile_contrast"] = (
            out[name]["clean_completed_best_quartile"]["frac"]
            - out[name]["clean_completed_worst_quartile"]["frac"])
    return {
        "by_param": out,
        "ranking_margin_mean_abs_spearman_relevant_modes": sorted(
            out, key=lambda k: -out[k]["mean_abs_spearman_relevant_modes"]),
        "ranking_clean_completed_abs_spearman": sorted(
            out, key=lambda k: -abs(
                out[k]["spearman_vs_clean_completed"] or 0)),
        "confound_note": "overall Spearman mixes modes; dropout/"
        "appearance params are inert outside their modes (relevant-"
        "mode mean used for margin ranking). Cruise raises gate stop "
        "distance (margin geometry) while shrinking geofence headroom "
        "(completion) -- read both rankings, not one.",
    }


def _worker(task):
    params, seed = task
    return run_one(params, random.Random(seed))


def run_mc(runs=5000, seed=20261221, workers=4):
    if type(runs) is not int or runs < 4 or runs % len(MODES):
        # runs=41 silently ran 40 (Cycle 5 closing): fail loud.
        raise ValueError("runs must be int >= 4 and divisible by "
                         f"{len(MODES)} (equal mode weights)")
    if type(workers) is not int or not 1 <= workers <= 16:
        raise ValueError("workers must be int in [1, 16]")
    if type(seed) is not int:
        raise ValueError("seed must be int")
    t0 = time.time()
    master = random.Random(seed)
    per_mode = runs // len(MODES)
    # pre-sample every run in the master: worker count cannot change
    # the sample or the per-run rng stream
    tasks = []
    for mode in MODES:
        for _ in range(per_mode):
            rng = random.Random(master.randrange(2 ** 31))
            tasks.append((sample_params(rng, mode),
                          master.randrange(2 ** 31)))
    if workers and workers > 1:
        import multiprocessing as mp
        with mp.Pool(workers) as pool:
            all_runs = pool.map(_worker, tasks, chunksize=20)
    else:
        all_runs = [_worker(t) for t in tasks]
    nan_margins = sum(1 for r in all_runs
                      if not math.isfinite(r["margin_m"]))
    result = {
        "label": "SIM-ONLY / ESTIMATE -- combined route+gate MC, "
                 "current Governor+ObstacleGate+RouteFollower in sim, "
                 "true physics/drift sampled around UNMEASURED "
                 "placeholders; conditional fractions, equal mode "
                 "weights (stratified, not prevalence); no robot "
                 "numbers; caps 0.6/0.8 unchanged; audit stubbed "
                 "(motion-equivalence pinned by test)",
        "seed": seed,
        "runs_total": len(all_runs),
        "runs_per_mode": per_mode,
        "workers": workers,
        "gate_placeholders": {
            "sensor_latency_s": GATE.sensor_latency_s,
            "command_latency_s": GATE.command_latency_s,
            "brake_mps2": GATE.brake_mps2,
            "base_margin_m": GATE.base_margin_m,
            "clear_confirm_s": GATE.clear_confirm_s,
            "clear_confirm_frames": GATE.clear_confirm_frames,
            "stop_distance_at_cap_m": GATE.stop_distance(MAX_SPEED),
        },
        "caps": {"max_speed_mps": MAX_SPEED, "max_turn_rad_s": MAX_TURN},
        "body_radius_m_assumed": BODY_R_M,
        "sampled_distributions": sample_params.__doc__,
        "invariants": {
            "max_emitted_speed_mps": max(
                r["max_emitted_speed"] for r in all_runs),
            "max_emitted_yaw_rad_s": max(
                r["max_emitted_yaw"] for r in all_runs),
            "speed_cap_violations": sum(
                1 for r in all_runs
                if r["max_emitted_speed"] > MAX_SPEED + 1e-9),
            "yaw_cap_violations": sum(
                1 for r in all_runs
                if r["max_emitted_yaw"] > MAX_TURN + 1e-9),
            "nonfinite_margins": nan_margins,
        },
        "overall_equal_mode_weights": _block(all_runs),
        "by_mode": {m: _block([r for r in all_runs if r["mode"] == m])
                    for m in MODES},
        "bins": {
            "cruise_mps": _bins(all_runs, lambda r: r["params"]["cruise"],
                                [0.0, 0.4, 0.5, 0.55, 0.601]),
            "inset_m": _bins(all_runs, lambda r: r["params"]["inset_m"],
                             [1.0, 1.2, 1.4, 1.601]),
            "drift_rate": _bins(all_runs,
                                lambda r: r["params"]["drift_rate"],
                                [0.0, 0.03, 0.07, 0.12, 0.201]),
            "total_latency_eff_s": _bins(
                all_runs, lambda r: r["total_latency_eff_s"],
                [0.0, 0.51, 0.70, 0.95, 2.0]),
            "brake_mps2": _bins(all_runs,
                                lambda r: r["params"]["brake_mps2"],
                                [0.0, 0.35, 0.5, 0.8, 1.51]),
            "dropout_dur_s_dropout_modes": _bins(
                [r for r in all_runs
                 if r["mode"] in ("fresh_empty", "coherent_partial")],
                lambda r: r["params"]["dropout_dur_s"],
                [0.0, 1.0, 2.0, 3.0, 4.51]),
            "appearance_dist_m_popin_mode": _bins(
                [r for r in all_runs if r["mode"] == "popin"],
                lambda r: r["params"]["appearance_dist_m"],
                [0.0, 0.5, 0.8, 0.966, 1.2, 1.61]),
            "ring_points": _bins(all_runs,
                                 lambda r: r["params"]["ring_points"],
                                 [0, 12, 24, 48, 100]),
        },
        "sampled_param_distributions": {
            name: distribution([key(r) for r in all_runs])
            for name, key in PARAM_KEYS},
        "margin_definition_note": "margin = min centre distance "
        "- 0.30 m assumed body half-extent, so margin >= -0.30 by "
        "geometry (no censor; low percentiles are geometric-floor "
        "values). Collision = centre-disc contact: cluster points "
        "extend +-0.10 m, no person radius added, sampled at "
        "50 ms ticks -- point-overlap contact is understated. "
        "Margin only tracked while cluster physical.",
        "sensitivity": sensitivity(all_runs),
        "wall_seconds": round(time.time() - t0, 1),
    }
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=5000)
    ap.add_argument("--seed", type=int, default=20261221)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    res = run_mc(a.runs, a.seed, a.workers)
    if a.out:
        with open(a.out, "w") as f:
            json.dump(res, f, indent=1)
    print(f"SIM-ONLY runs={res['runs_total']} wall={res['wall_seconds']}s "
          f"workers={a.workers} "
          f"cap_violations={res['invariants']['speed_cap_violations']}/"
          f"{res['invariants']['yaw_cap_violations']} "
          f"nonfinite_margins={res['invariants']['nonfinite_margins']}")
    for m in MODES + ("overall_equal_mode_weights",):
        b = res["by_mode"][m] if m in MODES else res[m]
        print(f"{m:28s} margin p5={b['margin_m']['p5']:.3f} "
              f"p50={b['margin_m']['p50']:.3f} "
              f"collision={b['collision']['frac']:.3f} "
              f"wilson={[round(x, 3) for x in b['collision']['wilson95']]} "
              f"near={b['near_miss']['frac']:.3f} "
              f"completed={b['completed']['frac']:.3f} "
              f"clean={b['clean_completed']['frac']:.3f} "
              f"excursion={b['excursion']['frac']:.3f} "
              f"reasons={b['end_reasons']}")
    print("margin sensitivity:",
          res["sensitivity"]
          ["ranking_margin_mean_abs_spearman_relevant_modes"])
    print("clean-completion sensitivity:",
          res["sensitivity"]["ranking_clean_completed_abs_spearman"])

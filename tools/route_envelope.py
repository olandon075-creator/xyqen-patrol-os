#!/usr/bin/env python3
"""Route-completion operating envelope sweep. SIM-ONLY / ESTIMATE.

Cycle 1 Monte Carlo: route completion collapsed 75.2% -> 21.7% after
the geofence shrink gained body extent + stopping travel (shrink NOT
weakened). This sweep asks where completion recovers by changing the
OPERATING POINT only -- route inset from the fence, cruise cap below
the 0.6 governor cap, drift rate, waypoint spacing -- with the real
Governor + RouteFollower + TrueBody physics from tools/monte_carlo.py.

Geometry: fence (-1,-1)-(3,3) as in monte_carlo. Route = square loop
centred (1,1), half-side 2-inset, sides subdivided to ~spacing.
Tags at dock (0,0) + NE corner waypoint (as monte_carlo standard).
Start pose (0,0). Nuisance held fixed unless swept: yaw_drift 0.02,
command latency 0.10 s, true brake 1.0 m/s^2, no packet drop, no
bursts, drift reported to governor at `report_factor` of true drift
(1.0 = oracle, sim.py behaviour; <1 = estimator under-report).
All fractions are CONDITIONAL on these choices; no robot numbers.

Cell fractions from ~20 reps carry wide Wilson intervals (reported
per cell); they are conditional sim estimates, never "PROVEN"
hardware behaviour (reviewer R13).

Analytic floor: completion needs inset > shrink(cruise, reported
drift) = reported + 0.10 + 0.30 + cruise*0.51 + cruise^2/(2*0.5)
(governor.geofence_shrink_m, gate placeholders sensor 0.30 /
command 0.21 / brake 0.5 -- CLAIMED, unmeasured).

  python3 tools/route_envelope.py --reps 20 --out /tmp/envelope.json
"""
import argparse, json, math, os, random, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from monte_carlo import (TrueBody, make_governor, summarize, _pct,
                         DT, FENCE, SIM_TOKEN)
from patrol_os.follower import RouteFollower, SimOdometry
from patrol_os.governor import (MAX_SPEED, dist_to_polygon_edge,
                                point_in_polygon)
from patrol_os.port import Pose

GATE_LAT, GATE_BRAKE = 0.51, 0.5   # placeholders, see governor/obstacle


def _finite(name, v, lo=None, hi=None):
    if isinstance(v, bool) or not isinstance(v, (int, float)) \
            or (isinstance(v, int) and abs(v) > 10 ** 15) \
            or not math.isfinite(v) \
            or (lo is not None and v < lo) \
            or (hi is not None and v > hi):
        raise ValueError(f"{name}={v!r} outside safe range")
    return float(v)


def analytic_min_inset(cruise, reported_drift_m):
    cruise = _finite("cruise", cruise, 0.0, MAX_SPEED)
    reported_drift_m = _finite("reported_drift_m", reported_drift_m, 0.0)
    return (reported_drift_m + 0.10 + 0.30 + cruise * GATE_LAT
            + cruise * cruise / (2 * GATE_BRAKE))


def route_waypoints(inset, spacing):
    # Negative inset silently routed OUTSIDE the fence and negative
    # spacing produced nonsense (reviewer R13): validate, fail loud.
    inset = _finite("inset", inset, 0.0)
    spacing = _finite("spacing", spacing, 0.0)
    if spacing <= 0:
        raise ValueError("spacing must be > 0")
    h = 2.0 - inset
    if h <= 0.1:
        raise ValueError("inset too large for 4 m fence")
    corners = [(1 + h, 1 - h), (1 + h, 1 + h), (1 - h, 1 + h), (1 - h, 1 - h)]
    side = 2 * h
    n = max(1, math.ceil(side / spacing)) if spacing else 1
    wps = []
    for i in range(4):
        a, b = corners[i], corners[(i + 1) % 4]
        for k in range(1, n + 1):
            wps.append((a[0] + (b[0] - a[0]) * k / n,
                        a[1] + (b[1] - a[1]) * k / n))
    return wps, side / n


def envelope_run(p, rng):
    q = dict(inset=1.0, cruise=0.4, drift_rate=0.05, spacing=1.0,
             report_factor=1.0, tags_on=True, yaw_drift=0.02,
             start_mode="dock",
             command_latency=0.10, brake=1.0, max_ticks=4000)
    q.update(p)
    # Validate operating point (R13); ValueError, not assert (assert
    # vanishes under -O). Cruise never above the governor cap.
    _finite("cruise", q["cruise"], 0.0, MAX_SPEED)
    if q["cruise"] <= 0:
        raise ValueError("cruise must be > 0")
    _finite("drift_rate", q["drift_rate"])
    _finite("yaw_drift", q["yaw_drift"])
    _finite("report_factor", q["report_factor"], 0.0, 1.0)
    _finite("command_latency", q["command_latency"], 0.0)
    _finite("brake", q["brake"], 0.0)
    if q["brake"] <= 0:
        raise ValueError("brake must be > 0")
    if isinstance(q["max_ticks"], bool) \
            or not isinstance(q["max_ticks"], int) \
            or q["max_ticks"] < 1:
        raise ValueError("max_ticks must be int >= 1")
    if q["start_mode"] not in ("dock", "route"):
        raise ValueError(f"start_mode={q['start_mode']!r}")
    waypoints, eff_spacing = route_waypoints(q["inset"], q["spacing"])
    body = TrueBody(brake=q["brake"], command_latency=q["command_latency"],
                    rng=rng)
    gov = make_governor(body, geofence=list(FENCE))
    odom = SimOdometry(seed=rng.randrange(2 ** 31),
                       drift_rate=q["drift_rate"], yaw_drift=q["yaw_drift"])
    ne = max(waypoints, key=lambda w: w[0] + w[1])
    tags = [(0, 0, "dock"), (ne[0], ne[1], "tag-ne")] if q["tags_on"] else []
    follower = RouteFollower(waypoints, tags=tags, cruise_mps=q["cruise"],
                             token=SIM_TOKEN)
    if q["start_mode"] == "route":
        # start ON the route (SW corner): isolates inset/cruise from the
        # dock-placement effect (dock (0,0) is 1.0 m from fence, inside
        # shrink at cruise 0.6, so cap cruise HELDs before leaving dock)
        h = 2.0 - q["inset"]
        body.teleport(1 - h, 1 - h, 0.0)
        odom.true = Pose(1 - h, 1 - h, 0.0)
        odom.est = Pose(1 - h, 1 - h, 0.0)
    max_exc, min_edge, max_drift, held = 0.0, float("inf"), 0.0, False
    t = 0.0
    for i in range(q["max_ticks"]):
        t = i * DT
        body.now = t
        bp = body.state().pose
        odom.true = Pose(bp.x, bp.y, bp.yaw)
        intent = follower.intent(odom)
        if follower.done:
            break
        gov.heartbeat(t)
        gov.submit(intent, t)
        gov.update_voxels([], t)
        gov.update_pose(odom.est.copy(), t,
                        drift_m=odom.drift_m * q["report_factor"])
        prev = (bp.x, bp.y, bp.yaw)
        gov.tick(t)
        body.step(DT)
        bp = body.state().pose
        dx, dy = bp.x - prev[0], bp.y - prev[1]
        c, s = math.cos(prev[2]), math.sin(prev[2])
        odom.step((dx * c + dy * s) / DT, (-dx * s + dy * c) / DT,
                  (bp.yaw - prev[2]) / DT, DT)
        odom.true = Pose(bp.x, bp.y, bp.yaw)
        odom.drift_m = math.hypot(odom.est.x - bp.x, odom.est.y - bp.y)
        max_drift = max(max_drift, odom.drift_m)
        edge = dist_to_polygon_edge(bp.x, bp.y, FENCE)
        signed = edge if point_in_polygon(bp.x, bp.y, FENCE) else -edge
        min_edge = min(min_edge, signed)
        max_exc = max(max_exc, -signed)
        if gov.governor.state == "HELD":
            held = True
            break
    return {"completed": follower.done, "held": held,
            "timeout": not follower.done and not held,
            "true_excursion_m": max_exc, "min_signed_edge_m": min_edge,
            "max_drift_m": max_drift, "sim_seconds": t,
            "n_waypoints": len(waypoints), "eff_spacing_m": eff_spacing,
            "max_emitted_speed": body.max_emitted_speed, **q}


def wilson(k, n, z=1.96):
    if n == 0:
        return [None, None]
    ph, d = k / n, 1 + z * z / n
    c = (ph + z * z / (2 * n)) / d
    w = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / d
    return [max(0.0, c - w), min(1.0, c + w)]


def cell(params, reps, seed):
    if isinstance(reps, bool) or not isinstance(reps, int) or reps < 1:
        raise ValueError("reps must be int >= 1 (reps=0 divided by zero)")
    runs = [envelope_run(params, random.Random(seed + i))
            for i in range(reps)]
    done = [r for r in runs if r["completed"]]
    return {**params, "reps": reps,
            "completed_frac": len(done) / reps,
            "completed_wilson95": wilson(len(done), reps),
            "held_frac": sum(r["held"] for r in runs) / reps,
            "timeout_frac": sum(r["timeout"] for r in runs) / reps,
            "excursion_any_frac":
                sum(r["true_excursion_m"] > 0 for r in runs) / reps,
            "true_excursion_m": summarize(
                [r["true_excursion_m"] for r in runs], worst="max"),
            "min_signed_edge_p5_m": _pct(
                sorted(r["min_signed_edge_m"] for r in runs), 0.05),
            "max_drift_m": summarize([r["max_drift_m"] for r in runs],
                                     worst="max"),
            "sim_seconds_completed": summarize(
                [r["sim_seconds"] for r in done], worst="max"),
            "analytic_min_inset_drift0_m": analytic_min_inset(
                params["cruise"], 0.0),
            "max_emitted_speed": max(r["max_emitted_speed"] for r in runs)}


def run_sweep(reps=20, seed=20261220):
    t0 = time.time()
    out = {"label": "SIM-ONLY / ESTIMATE -- conditional fractions, "
                    "fixed nuisance (see module docstring); shrink "
                    "unchanged, caps untouched (cruise <= 0.6)",
           "seed": seed, "reps_per_cell": reps, "grids": {}}
    s = seed
    # main: inset x cruise x drift, spacing 1.0, oracle drift report
    grid = []
    for inset in (0.4, 0.6, 0.8, 1.0, 1.2, 1.4):
        for cruise in (0.15, 0.25, 0.35, 0.45, 0.6):
            for drift in (0.0, 0.05, 0.10, 0.20):
                grid.append(cell(dict(inset=inset, cruise=cruise,
                                      drift_rate=drift, spacing=1.0),
                                 reps, s)); s += 1000
    out["grids"]["main_inset_cruise_drift"] = grid
    # spacing at three operating points (follower arrive_m=0.25)
    grid = []
    for inset, cruise in ((0.8, 0.25), (1.0, 0.35), (1.2, 0.45)):
        for spacing in (0.25, 0.5, 1.0, 2.0, 4.0):
            grid.append(cell(dict(inset=inset, cruise=cruise,
                                  drift_rate=0.05, spacing=spacing),
                             reps, s)); s += 1000
    out["grids"]["spacing"] = grid
    # drift sign + under-report (estimator realism)
    grid = []
    for drift in (-0.20, -0.10, 0.10, 0.20):
        for rf in (0.0, 0.5, 1.0):
            grid.append(cell(dict(inset=1.0, cruise=0.35,
                                  drift_rate=drift, spacing=1.0,
                                  report_factor=rf), reps, s)); s += 1000
    out["grids"]["drift_sign_report"] = grid
    # tags off (drift unbounded between corners)
    grid = [cell(dict(inset=i, cruise=c, drift_rate=0.10, spacing=1.0,
                      tags_on=False), reps, s + 1000 * k)
            for k, (i, c) in enumerate([(0.8, 0.25), (1.0, 0.35),
                                        (1.2, 0.35), (1.2, 0.25)])]
    out["grids"]["tags_off"] = grid
    # cap cruise from route start (dock confound removed)
    grid = []
    for inset in (0.8, 1.0, 1.2, 1.4):
        for drift in (0.0, 0.05, 0.10):
            grid.append(cell(dict(inset=inset, cruise=0.6,
                                  drift_rate=drift, spacing=1.0,
                                  start_mode="route"), reps, s)); s += 1000
    out["grids"]["cap_cruise_route_start"] = grid
    # adversarial excursion hunt: negative drift (true overshoots est)
    # + drift under-report + tight inset -- where excursion can appear
    grid = []
    for inset, cruise in ((0.6, 0.35), (0.8, 0.45), (1.0, 0.45)):
        for drift in (-0.10, -0.20, -0.30):
            grid.append(cell(dict(inset=inset, cruise=cruise,
                                  drift_rate=drift, spacing=1.0,
                                  report_factor=0.0,
                                  start_mode="route"), reps, s)); s += 1000
    out["grids"]["adversarial_excursion"] = grid
    out["total_runs"] = sum(len(g) for g in out["grids"].values()) * reps
    out["wall_seconds"] = round(time.time() - t0, 1)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=20)
    ap.add_argument("--seed", type=int, default=20261220)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    res = run_sweep(a.reps, a.seed)
    if a.out:
        with open(a.out, "w") as f:
            json.dump(res, f, indent=1)
    print(f"SIM-ONLY runs={res['total_runs']} wall={res['wall_seconds']}s")
    for c in res["grids"]["main_inset_cruise_drift"]:
        if c["drift_rate"] in (0.05, 0.10):
            print(f"inset {c['inset']:.1f} cruise {c['cruise']:.2f} "
                  f"drift {c['drift_rate']:.2f} done "
                  f"{c['completed_frac']:.2f} held {c['held_frac']:.2f} "
                  f"exc_any {c['excursion_any_frac']:.2f} "
                  f"edge_p5 {c['min_signed_edge_p5_m']:.2f}")

#!/usr/bin/env python3
"""Stop-distance sweep distributions. SIM-ONLY / ESTIMATE.

Deep Cycle 3 Lane D. Thousands of seeded runs through the CURRENT
ObstacleGate (Cycle 2 ghosting mitigation) + Governor stop path
(BodyD -> Governor -> TrueBody physics from tools/monte_carlo.py),
sweeping the TRUE values the gate does not know:

  sensor latency, command latency, brake deceleration, cruise speed,
  voxel rate, and voxel dropout/ghosting mode:
    gradual          wall visible from start (slow zone can engage)
    fresh_empty      frames keep arriving but EMPTY for a sampled
                     duration (false clear; Cycle 2 density-collapse
                     detection should cap, never clear)
    coherent_partial wall points vanish but the far/lateral scene
                     stays (density coherent; occupancy memory +
                     3-frame clear-confirmation is the only defence)
    popin            wall invisible (background scene only) until a
                     sampled first-seen distance (occlusion /
                     appearance-delay ghosting)

The gate keeps its PLACEHOLDER defaults throughout (sensor 0.30 s /
command 0.21 s / brake 0.5 m/s^2 / base margin 0.30 m, stop distance
at the 0.6 m/s cap 0.966 m). Caps 0.6/0.8 are NOT changed; any speed
cap in the output is a recommendation only.

Scene: wall at x=0 (17 points) + 48 lateral background points
(|y| >= 0.6 m, never in the front corridor). Background exists so
fresh-empty (0 points, density collapse) and coherent-partial
(48/65 = 74% density, above the 0.65 coherent ratio) are actually
distinguishable -- with a wall-only scene both look identical.

Latency convention (as monte_carlo.py): sampled sensor_latency_s is
pipeline delay AFTER capture; frames are also sampled at voxel_hz
with a uniform phase, so effective sensor latency is
sensor_latency_s + U(0, 1/voxel_hz). Both are reported; sensitivity
uses the effective value. The placeholder 0.30 s is compared against
the effective value.

Margin = min centre clearance - BODY_R_M (0.30 m assumed nose/body
half-extent, ESTIMATE, equal to gate base margin). Margin <= 0 =
nose contact (collision); 0 < margin < 0.10 = near-miss/thin;
margin < -0.10 = severe penetration. All fractions are CONDITIONAL
on the sampled distributions below and on equal mode weights
(stratified 25% each -- a comparison design, NOT a prevalence
claim). Nothing here is a robot number; placeholders are unmeasured
(T5/T7).

  python3 tools/stop_distance_sweep.py --runs 8000 --seed 20261221 \
      --out docs/reports/cycle3-stopsweep.json
"""
import argparse, json, math, os, random, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from monte_carlo import (TrueBody, make_governor, spearman, DT,
                         BODY_R_M, SIM_TOKEN)
from patrol_os.governor import MAX_SPEED, MAX_TURN
from patrol_os.obstacle import ObstacleGate
from patrol_os.port import Intent

GATE = ObstacleGate()          # placeholder defaults, never retuned here
MODES = ("gradual", "fresh_empty", "coherent_partial", "popin")
NEAR_MISS_M = 0.10
SEVERE_M = -0.10

WALL = [(0.0, i * 0.1 - 0.8) for i in range(17)]
BACKGROUND = [(x, y) for x in (-1.0, -0.5, 0.0, 0.5, 1.0, 1.5, 2.0, 2.5)
              for y in (-1.5, -1.0, -0.6, 0.6, 1.0, 1.5)]


# ------------------------------------------------------------------- stats
def wilson(k, n, z=1.96):
    if n == 0:
        return [None, None]
    ph, d = k / n, 1 + z * z / n
    c = (ph + z * z / (2 * n)) / d
    w = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / d
    return [max(0.0, c - w), min(1.0, c + w)]


def _pct(sorted_vals, q):
    if not sorted_vals:
        return None
    k = (len(sorted_vals) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    if lo == hi:
        return sorted_vals[int(k)]
    return sorted_vals[lo] * (hi - k) + sorted_vals[hi] * (k - lo)


def distribution(vals):
    """Percentiles, not just means (task requirement)."""
    vals = [v for v in vals if v is not None and math.isfinite(v)]
    if not vals:
        return {"n": 0}
    s = sorted(vals)
    out = {"n": len(s), "mean": sum(s) / len(s), "min": s[0], "max": s[-1]}
    for q in (0.01, 0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95, 0.99):
        out[f"p{int(q * 100)}"] = _pct(s, q)
    return out


def frac_ci(runs, pred):
    n = len(runs)
    k = sum(1 for r in runs if pred(r))
    return {"k": k, "n": n, "frac": k / n if n else None,
            "wilson95": wilson(k, n)}


# ------------------------------------------------------------------- sim
def _finite(name, v, lo=None, hi=None):
    if isinstance(v, bool) or not isinstance(v, (int, float)) \
            or (isinstance(v, int) and abs(v) > 10 ** 15) \
            or not math.isfinite(v) \
            or (lo is not None and v < lo) or (hi is not None and v > hi):
        raise ValueError(f"{name}={v!r} outside safe range")
    return float(v)


def run_one(p, rng):
    """One wall approach through Governor+ObstacleGate+TrueBody.

    p keys: mode, cruise, sensor_latency_s (post-capture pipeline),
    command_latency_s, brake_mps2, voxel_hz, dropout_dur_s,
    dropout_trigger_m (centre clearance at which dropout starts),
    popin_dist_m, start_dist_m, frame_phase_s, max_t_s.
    """
    q = dict(mode="gradual", cruise=0.6, sensor_latency_s=0.23,
             command_latency_s=0.21, brake_mps2=0.5, voxel_hz=7.0,
             dropout_dur_s=1.0, dropout_trigger_m=1.2, popin_dist_m=0.966,
             start_dist_m=2.8, frame_phase_s=None, max_t_s=30.0)
    q.update(p)
    if q["mode"] not in MODES:
        raise ValueError(f"mode={q['mode']!r}")
    _finite("cruise", q["cruise"], 0.0, MAX_SPEED)
    if q["cruise"] <= 0:
        raise ValueError("cruise must be > 0")
    _finite("sensor_latency_s", q["sensor_latency_s"], 0.0)
    _finite("command_latency_s", q["command_latency_s"], 0.0)
    _finite("brake_mps2", q["brake_mps2"], 0.0)
    if q["brake_mps2"] <= 0:
        raise ValueError("brake_mps2 must be > 0")
    _finite("voxel_hz", q["voxel_hz"], 0.0)
    if q["voxel_hz"] <= 0:
        raise ValueError("voxel_hz must be > 0")
    _finite("dropout_dur_s", q["dropout_dur_s"], 0.0)
    _finite("dropout_trigger_m", q["dropout_trigger_m"], 0.0)
    _finite("popin_dist_m", q["popin_dist_m"], 0.0)
    _finite("start_dist_m", q["start_dist_m"], 0.0)

    body = TrueBody(brake=q["brake_mps2"],
                    command_latency=q["command_latency_s"], rng=rng)
    body.teleport(-q["start_dist_m"], 0.0, 0.0)
    body.vel = (q["cruise"], 0.0)      # already at cruise: isolate stopping
    gov = make_governor(body)
    period = 1.0 / q["voxel_hz"]
    phase = rng.uniform(0, period) if q["frame_phase_s"] is None \
        else q["frame_phase_s"]
    next_frame = phase
    deliveries = []
    drop_window = None
    min_clear = q["start_dist_m"]
    halt_t = None
    still_since = None
    first_stop_x = None
    t = 0.0
    gov.update_voxels([], 0.0)
    while t <= q["max_t_s"]:
        body.now = t
        bp = body.state().pose
        clear_now = -bp.x
        if (q["mode"] in ("fresh_empty", "coherent_partial")
                and drop_window is None
                and clear_now <= q["dropout_trigger_m"]):
            drop_window = (t, t + q["dropout_dur_s"])
        while next_frame <= t + 1e-12:
            # capture uses pose at frame time (approx: current tick pose;
            # frame times fall inside the 50 ms tick grid)
            in_drop = (drop_window
                       and drop_window[0] <= next_frame < drop_window[1])
            if in_drop and q["mode"] == "fresh_empty":
                vox = []
            elif in_drop and q["mode"] == "coherent_partial":
                vox = [(wx - bp.x, wy - bp.y, 0.3) for wx, wy in BACKGROUND]
            elif q["mode"] == "popin" and clear_now > q["popin_dist_m"]:
                vox = [(wx - bp.x, wy - bp.y, 0.3) for wx, wy in BACKGROUND]
            else:
                vox = [(wx - bp.x, wy - bp.y, 0.3)
                       for wx, wy in WALL + BACKGROUND]
            deliveries.append((next_frame + q["sensor_latency_s"], vox))
            next_frame += period
        for _, vox in [d for d in deliveries if d[0] <= t + 1e-12]:
            gov.update_voxels(vox, t)
        deliveries = [d for d in deliveries if d[0] > t + 1e-12]
        gov.heartbeat(t)
        gov.submit(Intent("move", vx=q["cruise"], token=SIM_TOKEN), t)
        gov.update_pose(bp.copy(), t, drift_m=0.0)
        gov.tick(t)
        if body.stop_issued_t and first_stop_x is None:
            first_stop_x = bp.x
        body.step(DT)
        t += DT
        min_clear = min(min_clear, -body.state().pose.x)
        windows_done = drop_window is None or t >= drop_window[1]
        if (body.stop_issued_t and body.speed < 0.01 and t > 0.5
                and windows_done):
            if still_since is None:
                still_since = t
            elif t - still_since >= max(0.5, q["command_latency_s"] + 0.4):
                halt_t = still_since
                break
        else:
            still_since = None
        if min_clear <= -0.35:        # deep penetration: outcome decided
            break
    margin = min_clear - BODY_R_M
    first_stop_t = body.stop_issued_t[0] if body.stop_issued_t else None
    return {
        "mode": q["mode"],
        "margin_m": margin,
        "min_clearance_m": min_clear,
        "collision": margin <= 0.0,
        "near_miss": 0.0 < margin < NEAR_MISS_M,
        "severe": margin < SEVERE_M,
        "halted": halt_t is not None,
        "halt_latency_from_first_stop_s":
            (halt_t - first_stop_t)
            if (halt_t is not None and first_stop_t is not None) else None,
        "travel_after_first_stop_m":
            (body.state().pose.x - first_stop_x)
            if first_stop_x is not None else None,
        "max_emitted_speed": body.max_emitted_speed,
        "max_emitted_yaw": body.max_emitted_yaw,
        "params": {k: q[k] for k in
                   ("cruise", "sensor_latency_s", "command_latency_s",
                    "brake_mps2", "voxel_hz", "dropout_dur_s",
                    "dropout_trigger_m", "popin_dist_m")},
        "sensor_latency_eff_s": q["sensor_latency_s"] + phase,
        "total_latency_eff_s": q["sensor_latency_s"] + phase
        + q["command_latency_s"],
    }


# ---------------------------------------------------------------- sampling
def _logu(rng, lo, hi):
    return math.exp(rng.uniform(math.log(lo), math.log(hi)))


def sample_params(rng, mode):
    """Placeholder-centred with explicit worse-than-placeholder tails.
    These distributions are ASSUMED for sensitivity, not measured:
    sensor pipeline 70% U(0.05,0.30) / 30% U(0.30,0.65) s (effective
    adds frame phase; placeholder 0.30 effective, claimed 5-7 Hz);
    command 70% U(0.03,0.21) / 30% U(0.21,0.45) s (placeholder 0.21);
    brake logU(0.25,1.5) m/s^2 (claimed 0.5-1.0, placeholder 0.5 is
    the claimed-worst end; tail below it is the unmeasured risk);
    cruise 30% at cap 0.6 else U(0.2,0.6); voxel_hz in
    {3,5,5,7,7,10}; dropout dur U(0.2,3.0) s triggered at clearance
    U(0.6,1.8) m; popin first-seen U(0.35,1.6) m."""
    sensor = rng.uniform(0.05, 0.30) if rng.random() < 0.70 \
        else rng.uniform(0.30, 0.65)
    command = rng.uniform(0.03, 0.21) if rng.random() < 0.70 \
        else rng.uniform(0.21, 0.45)
    return dict(
        mode=mode,
        cruise=MAX_SPEED if rng.random() < 0.30 else rng.uniform(0.2, MAX_SPEED),
        sensor_latency_s=sensor,
        command_latency_s=command,
        brake_mps2=_logu(rng, 0.25, 1.5),
        voxel_hz=rng.choice([3, 5, 5, 7, 7, 10]),
        dropout_dur_s=rng.uniform(0.2, 3.0),
        dropout_trigger_m=rng.uniform(0.6, 1.8),
        popin_dist_m=rng.uniform(0.35, 1.6),
    )


# ---------------------------------------------------------------- analytic
def analytic_popin_margin(v, total_latency_s, brake_mps2, extra_delay_s=0.0):
    """Margin if the obstacle is first acted on exactly at the gate's
    assumed stop distance (no slow-zone help, pop-in factor ignored
    = conservative by up to 25% of stop distance for 3 frames):
    gate_stop(v) - actual travel - body radius. Base margin (0.30)
    cancels body radius (0.30), so margin =
    v*(0.51 - L) + v^2*(1 - 1/(2b)) with placeholder L=0.51, b=0.5.
    If true L > 0.51 AND true b < 0.5, margin < 0 for EVERY v > 0:
    lowering cruise cannot fix pop-in-at-stop-distance, it only
    shrinks penetration toward 0."""
    return (GATE.stop_distance(v)
            - v * (total_latency_s + extra_delay_s)
            - v * v / (2 * brake_mps2) - BODY_R_M)


def implied_cap_fixed_detection(detect_dist_m, total_latency_s, brake_mps2,
                                margin_target_m=0.0, extra_delay_s=0.0):
    """Largest v with v*L + v^2/(2b) <= detect - body - margin_target.
    This is the cap that DOES exist: first-seen distance fixed by the
    world (occlusion edge, appearance delay), not by the gate."""
    avail = detect_dist_m - BODY_R_M - margin_target_m
    if avail <= 0:
        return 0.0
    lat = total_latency_s + extra_delay_s
    # v^2/(2b) + lat*v - avail = 0
    return -lat * brake_mps2 + math.sqrt(
        (lat * brake_mps2) ** 2 + 2 * brake_mps2 * avail)


def implied_cap_penetration(total_latency_s, brake_mps2, max_penetration_m):
    """Largest v with analytic pop-in margin >= -max_penetration.
    Bisection on [0, MAX_SPEED]; returns MAX_SPEED if even the cap
    satisfies it, 0.0 only if max_penetration <= 0 and margin < 0
    for all v > 0 (the no-positive-cap case)."""
    if analytic_popin_margin(MAX_SPEED, total_latency_s, brake_mps2) \
            >= -max_penetration_m - 1e-9:
        return MAX_SPEED
    if max_penetration_m <= 0:
        # margin -> 0 as v -> 0 but is negative for all v>0 when
        # L>0.51 and b<0.5; a positive cap exists only if the
        # quadratic turns positive somewhere below the cap.
        grid = [MAX_SPEED * i / 600 for i in range(1, 601)]
        ok = [v for v in grid
              if analytic_popin_margin(v, total_latency_s, brake_mps2) >= 0]
        return max(ok) if ok else 0.0
    lo, hi = 0.0, MAX_SPEED
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if analytic_popin_margin(mid, total_latency_s, brake_mps2) \
                >= -max_penetration_m:
            lo = mid
        else:
            hi = mid
    return lo


def worst_case_sets(runs):
    """Named parameter sets for the implied-cap question. Sampled
    percentiles are of the ASSUMED distributions, not measurements."""
    sens = sorted(r["sensor_latency_eff_s"] for r in runs)
    cmd = sorted(r["params"]["command_latency_s"] for r in runs)
    brake = sorted(r["params"]["brake_mps2"] for r in runs)
    sets = {
        "placeholder_true": dict(sensor_eff_s=0.30, command_s=0.21,
                                 brake_mps2=0.5),
        "claimed_worst_one_dropped_frame": dict(
            sensor_eff_s=0.50, command_s=0.21, brake_mps2=0.5),
        "sampled_p95_latency_p5_brake": dict(
            sensor_eff_s=_pct(sens, 0.95), command_s=_pct(cmd, 0.95),
            brake_mps2=_pct(brake, 0.05)),
        "sampled_p99_latency_p1_brake": dict(
            sensor_eff_s=_pct(sens, 0.99), command_s=_pct(cmd, 0.99),
            brake_mps2=_pct(brake, 0.01)),
        "ghost_appearance_1s_claimed": dict(
            sensor_eff_s=1.30, command_s=0.21, brake_mps2=0.5),
        "ghost_appearance_3s_claimed": dict(
            sensor_eff_s=3.30, command_s=0.21, brake_mps2=0.5),
    }
    for s in sets.values():
        lat = s["sensor_eff_s"] + s["command_s"]
        s["total_latency_s"] = lat
        s["analytic_popin_margin_m"] = {
            f"v{v}": analytic_popin_margin(v, lat, s["brake_mps2"])
            for v in (0.6, 0.45, 0.3, 0.2)}
        s["cap_penetration_le_0.02m"] = implied_cap_penetration(
            lat, s["brake_mps2"], 0.02)
        s["cap_penetration_le_0.05m"] = implied_cap_penetration(
            lat, s["brake_mps2"], 0.05)
        s["cap_margin_ge_0_popin_at_stop"] = implied_cap_penetration(
            lat, s["brake_mps2"], 0.0)
        for d in (0.8, 1.2):
            s[f"cap_first_seen_{d}m_margin0"] = \
                implied_cap_fixed_detection(d, lat, s["brake_mps2"], 0.0)
            s[f"cap_first_seen_{d}m_margin0.10"] = \
                implied_cap_fixed_detection(d, lat, s["brake_mps2"], 0.10)
    return sets


# ---------------------------------------------------------------- aggregate
def _mode_block(runs):
    return {
        "n": len(runs),
        "margin_m": distribution([r["margin_m"] for r in runs]),
        "collision": frac_ci(runs, lambda r: r["collision"]),
        "near_miss": frac_ci(runs, lambda r: r["near_miss"]),
        "severe_penetration": frac_ci(runs, lambda r: r["severe"]),
        "collision_or_near_miss": frac_ci(
            runs, lambda r: r["collision"] or r["near_miss"]),
        "halted": frac_ci(runs, lambda r: r["halted"]),
        "travel_after_first_stop_m": distribution(
            [r["travel_after_first_stop_m"] for r in runs]),
        "halt_latency_from_first_stop_s": distribution(
            [r["halt_latency_from_first_stop_s"] for r in runs]),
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
            "margin_p5_m": _pct(sorted(r["margin_m"] for r in sel), 0.05),
            "margin_p50_m": _pct(sorted(r["margin_m"] for r in sel), 0.50),
        })
    return rows


PARAM_KEYS = [
    ("cruise_mps", lambda r: r["params"]["cruise"]),
    ("sensor_latency_eff_s", lambda r: r["sensor_latency_eff_s"]),
    ("command_latency_s", lambda r: r["params"]["command_latency_s"]),
    ("total_latency_eff_s", lambda r: r["total_latency_eff_s"]),
    ("brake_mps2", lambda r: r["params"]["brake_mps2"]),
    ("voxel_hz", lambda r: r["params"]["voxel_hz"]),
    ("dropout_dur_s", lambda r: r["params"]["dropout_dur_s"]),
    ("dropout_trigger_m", lambda r: r["params"]["dropout_trigger_m"]),
    ("popin_dist_m", lambda r: r["params"]["popin_dist_m"]),
]


def sensitivity(runs):
    """Ranking: Spearman vs margin (overall + per mode) and the
    collision-fraction contrast between worst and best quartiles of
    each parameter (direction set so 'worst' = expected-risk end)."""
    worst_high = {"cruise_mps", "sensor_latency_eff_s",
                  "command_latency_s", "total_latency_eff_s",
                  "dropout_dur_s"}
    out = {}
    for name, key in PARAM_KEYS:
        vals = sorted(key(r) for r in runs)
        q1, q3 = _pct(vals, 0.25), _pct(vals, 0.75)
        if name in worst_high:
            worst = [r for r in runs if key(r) >= q3]
            best = [r for r in runs if key(r) <= q1]
        else:
            worst = [r for r in runs if key(r) <= q1]
            best = [r for r in runs if key(r) >= q3]
        out[name] = {
            "spearman_vs_margin_overall": spearman(
                [key(r) for r in runs], [r["margin_m"] for r in runs]),
            "spearman_vs_margin_by_mode": {
                m: spearman([key(r) for r in runs if r["mode"] == m],
                            [r["margin_m"] for r in runs if r["mode"] == m])
                for m in MODES},
            "collision_worst_quartile": frac_ci(
                worst, lambda r: r["collision"]),
            "collision_best_quartile": frac_ci(
                best, lambda r: r["collision"]),
            "quartile_bounds": [q1, q3],
        }
        out[name]["collision_quartile_contrast"] = (
            out[name]["collision_worst_quartile"]["frac"]
            - out[name]["collision_best_quartile"]["frac"])
    ranking = sorted(out, key=lambda k: -abs(
        out[k]["spearman_vs_margin_overall"] or 0))
    # Overall Spearman is confounded: cruise raises the gate stop
    # distance (stops farther, margin larger) and dropout/popin
    # params are inert outside their modes. Placeholder ranking
    # therefore uses mean |Spearman| across modes where the param
    # is live, excluding cruise (operating choice, not placeholder)
    # and total latency (sum of two placeholders).
    relevant = {
        "sensor_latency_eff_s": MODES,
        "command_latency_s": MODES,
        "brake_mps2": MODES,
        "voxel_hz": MODES,
        "dropout_dur_s": ("fresh_empty", "coherent_partial"),
        "dropout_trigger_m": ("fresh_empty", "coherent_partial"),
        "popin_dist_m": ("popin",),
    }
    ph = {}
    for name, modes in relevant.items():
        vals = [abs(out[name]["spearman_vs_margin_by_mode"][m] or 0)
                for m in modes]
        ph[name] = sum(vals) / len(vals)
    return {"by_param": out, "ranking_by_abs_spearman": ranking,
            "placeholder_ranking_mean_abs_spearman_relevant_modes":
                sorted(ph, key=lambda k: -ph[k]),
            "placeholder_mean_abs_spearman": ph,
            "confound_note": "overall Spearman mixes modes and the "
            "cruise->stop-distance geometry (higher cruise stops "
            "farther); use per-mode + placeholder ranking + OAT"}


def oat_probes():
    """Deterministic one-at-a-time probes from placeholder-true base
    (cruise 0.6, sensor pipeline 0.23 + phase 0.07 = 0.30 effective
    at 7 Hz, command 0.21, brake 0.5), gradual vs pop-in at the
    gate stop distance. Isolates each placeholder's leverage."""
    base = dict(cruise=0.6, sensor_latency_s=0.23, command_latency_s=0.21,
                brake_mps2=0.5, voxel_hz=7.0, frame_phase_s=0.07,
                dropout_dur_s=1.0, dropout_trigger_m=1.2,
                popin_dist_m=GATE.stop_distance(0.6))
    rng = random.Random(7)
    probes = {}
    sweeps = {
        "sensor_latency_eff_s": [("sensor_latency_s", v - 0.07)
                                 for v in (0.14, 0.30, 0.50, 0.80, 1.30)],
        "command_latency_s": [("command_latency_s", v)
                              for v in (0.03, 0.21, 0.35, 0.50)],
        "brake_mps2": [("brake_mps2", v) for v in (0.25, 0.5, 1.0, 1.5)],
        "cruise_mps": [("cruise", v) for v in (0.2, 0.3, 0.45, 0.6)],
        "voxel_hz": [("voxel_hz", v) for v in (3, 5, 7, 10)],
        "dropout_dur_s": [("dropout_dur_s", v)
                          for v in (0.2, 0.5, 1.0, 2.0, 3.0)],
    }
    for name, cells in sweeps.items():
        rows = []
        for key, val in cells:
            row = {"value": val + 0.07 if name == "sensor_latency_eff_s"
                   else val}
            for mode in MODES:
                p = dict(base, mode=mode)
                p[key] = val
                if mode == "popin":
                    p["popin_dist_m"] = GATE.stop_distance(p["cruise"])
                row[mode] = run_one(p, rng)["margin_m"]
            rows.append(row)
        probes[name] = rows
    return probes


def run_sweep(runs=8000, seed=20261221, include_oat=True):
    if isinstance(runs, bool) or not isinstance(runs, int) or runs < 4:
        raise ValueError("runs must be int >= 4")
    t0 = time.time()
    master = random.Random(seed)
    per_mode = runs // len(MODES)
    all_runs = []
    for mode in MODES:
        for _ in range(per_mode):
            rng = random.Random(master.randrange(2 ** 31))
            all_runs.append(run_one(sample_params(rng, mode), rng))
    result = {
        "label": "SIM-ONLY / ESTIMATE -- current ObstacleGate+Governor "
                 "in sim, true physics sampled around UNMEASURED "
                 "placeholders; conditional fractions, equal mode "
                 "weights (stratified, not prevalence); no robot "
                 "numbers; caps 0.6/0.8 unchanged",
        "seed": seed,
        "runs_total": len(all_runs),
        "runs_per_mode": per_mode,
        "gate_placeholders": {
            "sensor_latency_s": GATE.sensor_latency_s,
            "command_latency_s": GATE.command_latency_s,
            "brake_mps2": GATE.brake_mps2,
            "base_margin_m": GATE.base_margin_m,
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
        },
        "overall_equal_mode_weights": _mode_block(all_runs),
        "by_mode": {m: _mode_block([r for r in all_runs if r["mode"] == m])
                    for m in MODES},
        "bins": {
            "cruise_mps": _bins(all_runs, lambda r: r["params"]["cruise"],
                                [0.0, 0.3, 0.45, 0.55, 0.601]),
            "total_latency_eff_s": _bins(
                all_runs, lambda r: r["total_latency_eff_s"],
                [0.0, 0.35, 0.51, 0.70, 0.95, 2.0]),
            "brake_mps2": _bins(all_runs, lambda r: r["params"]["brake_mps2"],
                                [0.0, 0.35, 0.5, 0.8, 1.51]),
            "dropout_dur_s_dropout_modes": _bins(
                [r for r in all_runs
                 if r["mode"] in ("fresh_empty", "coherent_partial")],
                lambda r: r["params"]["dropout_dur_s"],
                [0.0, 0.5, 1.0, 2.0, 3.01]),
            "popin_dist_m_popin_mode": _bins(
                [r for r in all_runs if r["mode"] == "popin"],
                lambda r: r["params"]["popin_dist_m"],
                [0.0, 0.5, 0.8, 0.966, 1.2, 1.61]),
        },
        "by_mode_cruise_bins": {
            m: _bins([r for r in all_runs if r["mode"] == m],
                     lambda r: r["params"]["cruise"],
                     [0.0, 0.3, 0.45, 0.55, 0.601]) for m in MODES},
        "by_mode_total_latency_bins": {
            m: _bins([r for r in all_runs if r["mode"] == m],
                     lambda r: r["total_latency_eff_s"],
                     [0.0, 0.51, 0.70, 0.95, 2.0]) for m in MODES},
        "sampled_param_distributions": {
            name: distribution([key(r) for r in all_runs])
            for name, key in PARAM_KEYS},
        "margin_censoring_note": "runs break at centre clearance "
        "<= -0.35 m, so margin is censored near -0.65 m; severe "
        "fraction is exact, p1/p5 in bad modes are floor values",
        "sensitivity": sensitivity(all_runs),
        "oat_probes_placeholder_base": oat_probes() if include_oat else {},
        "worst_case_implied_caps": worst_case_sets(all_runs),
        "wall_seconds": round(time.time() - t0, 1),
    }
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=8000)
    ap.add_argument("--seed", type=int, default=20261221)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    res = run_sweep(a.runs, a.seed)
    if a.out:
        with open(a.out, "w") as f:
            json.dump(res, f, indent=1)
    print(f"SIM-ONLY runs={res['runs_total']} wall={res['wall_seconds']}s "
          f"cap_violations={res['invariants']['speed_cap_violations']}")
    for m in MODES:
        b = res["by_mode"][m]
        print(f"{m:18s} margin p5={b['margin_m']['p5']:.3f} "
              f"p50={b['margin_m']['p50']:.3f} "
              f"collision={b['collision']['frac']:.3f} "
              f"wilson={[round(x,3) for x in b['collision']['wilson95']]} "
              f"near={b['near_miss']['frac']:.3f}")
    print("sensitivity ranking:",
          res["sensitivity"]["ranking_by_abs_spearman"])

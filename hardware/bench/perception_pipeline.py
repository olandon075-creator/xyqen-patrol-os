#!/usr/bin/env python3
"""Perception pipeline bench harness (Deep Cycle 5, Lane D). SIM-ONLY.

What this is: a deterministic discrete-event model of a serial
decode -> resize -> infer -> postprocess pipeline fed by a camera at a
declared fps, plus a wall-clock timing of *synthetic stub* stages on
whatever CPU runs it, plus ESTIMATE error-bar arithmetic for stop-zone
sizing (patrol_os.perception.stop_margin_model).

What this is NOT: a hardware benchmark. No camera, Pi, Hailo, YOLO
weights, or robot is involved. Every stage latency in the presets is
an ESTIMATE/CLAIMED range from docs/research/cycle2-perception-budgets.md
and docs/reports/cycle4-lane-c.md; simulated "effective fps" is
arithmetic on those assumptions, NOT hardware fps, and must never be
quoted as a measured detection rate. The wall-clock stub numbers are
sandbox-CPU timings of byte scans and arithmetic loops, NOT decode,
NOT inference, NOT Pi numbers.

Mock (default) runs the sim presets + sensitivity table and exits 0.
--real fails honestly: there is no wired camera/model/Pi path here yet,
and this script will not fabricate one. When hardware exists, the
real bench must record, per result: exact Pi/accelerator/camera,
frame size/format, model+weights hash, ambient + throttled flag,
clip set, and per-stage percentiles (p50/p95/p99/max), not means --
see docs/reports/cycle5-lane-d.md.

Safety: local synthetic frames only, no network, no downloads, no
motion, no face recognition/identity (postprocess stub emits generic
labels through the real YoloHarness/PerceptionPolicy, which drop
identity labels). Perception output can only slow/stop via policy.
"""
import argparse
import json
import math
import os
import random
import sys
import time
from dataclasses import dataclass

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", ".."))

NOT_HARDWARE = ("NOT hardware fps / NOT a Pi, camera, Hailo, or YOLO "
                "measurement: ESTIMATE stage ranges + synthetic stubs, "
                "sim/sandbox only")

# ---------------------------------------------------------------------------
# Validation + percentile math
# ---------------------------------------------------------------------------

def _num(v, name, lo=None, lo_exclusive=False):
    # Exact/bounded type: math.isfinite(10**400) raised OverflowError
    # instead of the documented ValueError (Cycle 5 closing).
    if (type(v) not in (int, float)
            or (type(v) is int and abs(v) > 10 ** 15)
            or not math.isfinite(v)):
        raise ValueError(f"{name} must be a finite number")
    v = float(v)
    if lo is not None and (v <= lo if lo_exclusive else v < lo):
        raise ValueError(f"{name} must be {'>' if lo_exclusive else '>='} {lo}")
    return v


def _int(v, name, lo):
    if isinstance(v, bool) or not isinstance(v, int) or v < lo:
        raise ValueError(f"{name} must be an int >= {lo}")
    return v


def percentile(data, p):
    """Linear-interpolation percentile (type-7, numpy default).

    p in [0, 100]. Input is copied/sorted, never mutated. Empty,
    non-finite, bool, or out-of-range input raises ValueError: a
    percentile of garbage must refuse, not return a plausible number.
    """
    p = _num(p, "p")
    if not 0.0 <= p <= 100.0:
        raise ValueError("p must be in [0, 100]")
    try:
        vals = sorted(_num(v, "sample") for v in data)
    except TypeError:
        raise ValueError("data must be an iterable of finite numbers") from None
    if not vals:
        raise ValueError("percentile of empty data")
    if len(vals) == 1:
        return vals[0]
    rank = (p / 100.0) * (len(vals) - 1)
    lo = int(math.floor(rank))
    hi = min(lo + 1, len(vals) - 1)
    frac = rank - lo
    return vals[lo] + frac * (vals[hi] - vals[lo])


def summarize(samples):
    """n/mean/min/p50/p90/p95/p99/max/population-stdev of samples.

    Stdev is population (pstdev): these samples are the whole run,
    not a sample from which we infer a population. Empty raises.
    """
    vals = [_num(v, "sample") for v in samples]
    if not vals:
        raise ValueError("summarize of empty data")
    n = len(vals)
    mean = sum(vals) / n
    var = sum((v - mean) ** 2 for v in vals) / n
    return {"n": n, "mean": mean, "min": min(vals),
            "p50": percentile(vals, 50), "p90": percentile(vals, 90),
            "p95": percentile(vals, 95), "p99": percentile(vals, 99),
            "max": max(vals), "pstdev": math.sqrt(var)}


# ---------------------------------------------------------------------------
# Stage specs + ESTIMATE presets (ranges from Cycle 2 budgets / Cycle 4)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class StageSpec:
    """One pipeline stage: lognormal latency, median + log-sigma.

    low_ms/high_ms are the declared ESTIMATE error bar (treated as
    approx p5/p95 when built via _stage). They are assumptions to be
    replaced by bench percentiles, not confidence intervals.
    """
    name: str
    median_ms: float
    sigma: float = 0.0          # log-space; 0 = constant latency
    low_ms: float = None        # defaults to median (no error bar)
    high_ms: float = None
    source: str = "ESTIMATE (declared assumption, unmeasured)"

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("stage name must be a non-empty string")
        med = _num(self.median_ms, "median_ms", 0.0, lo_exclusive=True)
        sig = _num(self.sigma, "sigma", 0.0)
        lo = med if self.low_ms is None else _num(self.low_ms, "low_ms", 0.0,
                                                  lo_exclusive=True)
        hi = med if self.high_ms is None else _num(self.high_ms, "high_ms",
                                                   0.0, lo_exclusive=True)
        if not lo <= med <= hi:
            raise ValueError("need low_ms <= median_ms <= high_ms")
        object.__setattr__(self, "median_ms", med)
        object.__setattr__(self, "sigma", sig)
        object.__setattr__(self, "low_ms", lo)
        object.__setattr__(self, "high_ms", hi)

    def sample(self, rng):
        if self.sigma == 0.0:
            return self.median_ms
        return rng.lognormvariate(math.log(self.median_ms), self.sigma)


def _stage(name, low_ms, high_ms, source):
    """StageSpec from an ESTIMATE [low, high] range: median is the
    geometric mean and sigma makes [low, high] approx [p5, p95], so
    the sampled distribution and the error bar describe the same
    assumption instead of two unrelated ones."""
    lo = _num(low_ms, "low_ms", 0.0, lo_exclusive=True)
    hi = _num(high_ms, "high_ms", 0.0, lo_exclusive=True)
    if hi < lo:
        raise ValueError("high_ms < low_ms")
    sigma = math.log(hi / lo) / (2 * 1.644854) if hi > lo else 0.0
    return StageSpec(name, math.sqrt(lo * hi), sigma, lo, hi, source)


# Ranges: docs/research/cycle2-perception-budgets.md A1-A4. "CLAIMED"
# = external/repo claim unverified on any Pi/Air; "ESTIMATE" = planning
# assumption. Decode/resize split of the Cycle-2 "+2-15 ms pre/post"
# is this lane's declared split, itself an ESTIMATE.
PRESETS = {
    "hailo_claimed": (
        _stage("decode", 2.0, 8.0,
               "ESTIMATE split of Cycle2 pre/post 2-15 ms; format unknown"),
        _stage("resize", 1.0, 7.5,
               "ESTIMATE split of Cycle2 pre/post 2-15 ms"),
        _stage("infer", 12.5, 16.7,
               "CLAIMED Hailo-8 YOLO 60-80 fps arithmetic, unverified"),
        _stage("postprocess", 0.4, 7.5,
               "ESTIMATE: policy path Pi-scaled 0.36-1.7 ms (Cycle2) "
               "+ unknown NMS share of pre/post"),
    ),
    "pi_cpu_claimed": (
        _stage("decode", 2.0, 8.0,
               "ESTIMATE split of Cycle2 pre/post 2-15 ms; format unknown"),
        _stage("resize", 1.0, 7.5,
               "ESTIMATE split of Cycle2 pre/post 2-15 ms"),
        _stage("infer", 125.0, 200.0,
               "CLAIMED Pi-CPU YOLO 5-8 fps arithmetic, unverified"),
        _stage("postprocess", 0.4, 7.5,
               "ESTIMATE: policy path Pi-scaled 0.36-1.7 ms (Cycle2) "
               "+ unknown NMS share of pre/post"),
    ),
    # Arithmetic only: frames leaving the companion computer conflicts
    # with DECISIONS D-002 (local only). Included to price the option,
    # not as a recommendation.
    "server_split_estimate": (
        _stage("encode", 5.0, 30.0, "ESTIMATE Cycle2 A4 JPEG 720p on Pi"),
        _stage("link_rtt", 2.0, 80.0,
               "ESTIMATE Cycle2 A4 wired 2-20 / Wi-Fi 10-80 ms, jitter "
               "tails worse; conflicts with D-002 local-only"),
        _stage("server_infer", 10.0, 60.0,
               "ESTIMATE Cycle2 A4 server decode+infer, GPU/CPU unknown"),
        _stage("postprocess", 0.36, 1.7,
               "ESTIMATE policy path Pi-scaled at n=20 (Cycle2 A1)"),
    ),
}


def budget_error_bars(preset):
    """ESTIMATE error bars for a preset: per-stage + total [low, high].

    Total low/high are corner sums (every stage at its low/high at
    once), wider than the simulated total's p5/p95 -- labelled as
    corners, not percentiles. Implied serial fps is 1000/total_ms
    arithmetic on assumptions, NOT hardware fps. It also assumes
    stages never overlap/pipeline across frames; a pipelined
    implementation could beat it, a contended one could miss it.
    """
    if preset not in PRESETS:
        raise ValueError(f"unknown preset {preset!r}; have {sorted(PRESETS)}")
    stages = PRESETS[preset]
    total = {"low_ms": sum(s.low_ms for s in stages),
             "median_sum_ms": sum(s.median_ms for s in stages),
             "high_ms": sum(s.high_ms for s in stages)}
    return {
        "preset": preset, "label": NOT_HARDWARE,
        "stages": [{"name": s.name, "low_ms": s.low_ms,
                    "median_ms": s.median_ms, "high_ms": s.high_ms,
                    "sigma": s.sigma, "source": s.source} for s in stages],
        "total_corner_ms": total,
        "implied_serial_fps_estimate": {
            "low": 1000.0 / total["high_ms"],
            "at_median_sum": 1000.0 / total["median_sum_ms"],
            "high": 1000.0 / total["low_ms"],
            "note": "serial-stage arithmetic on ESTIMATE/CLAIMED "
                    "ranges; " + NOT_HARDWARE},
    }


# ---------------------------------------------------------------------------
# Discrete-event pipeline simulation (deterministic, seeded)
# ---------------------------------------------------------------------------

def simulate_pipeline(camera_fps, stages, n_frames=600, seed=0,
                      queue_policy="latest", queue_depth=1, stale_s=0.5):
    """Serial single-worker pipeline fed at camera_fps. SIM-ONLY.

    Frame i is captured at t=i/camera_fps and enters the queue then
    (capture-to-arrival latency is inside the decode stage ESTIMATE,
    not modelled separately). One worker runs stages serially per
    frame. Queue policies when the worker is busy:
      latest: mailbox of queue_depth; a new frame replaces the oldest
              queued frame (dropped_replaced). Bounds age, drops work.
      fifo:   queue up to queue_depth (None = unbounded); overflow
              drops the *new* frame (dropped_overflow). Preserves
              work, ages it -- under sustained overload every decision
              eventually describes a stale world.
    Tie-break at equal timestamps: completion, then start queued,
    then arrival. Stage latencies are sampled in start order from
    random.Random(seed): same inputs+seed => identical result dict.

    Each processed frame is also fed (empty detections) through the
    real PerceptionPolicy at (capture_t, finish_t), so stale-stop
    counts are the policy's own verdict, not a reimplementation.
    blind_s: time in [first_capture, last_finish] not covered by any
    decision's fresh interval [finish, capture+stale_s] -- i.e. how
    long the newest knowledge was already older than stale_s (or no
    decision existed yet). A watchdog ticking decide() would stop at
    the start of each blind interval (+ up to one tick); without a
    tick, the policy alone never fires (see cycle5-lane-d report).
    """
    from patrol_os.perception import PerceptionPolicy

    fps = _num(camera_fps, "camera_fps", 0.0, lo_exclusive=True)
    n = _int(n_frames, "n_frames", 1)
    if n > 200_000:
        raise ValueError("n_frames capped at 200000 (sane CPU/disk)")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an int")
    if queue_policy not in ("latest", "fifo"):
        raise ValueError("queue_policy must be 'latest' or 'fifo'")
    if queue_depth is not None:
        queue_depth = _int(queue_depth, "queue_depth", 1)
    elif queue_policy == "latest":
        raise ValueError("latest mailbox needs a finite queue_depth")
    stale = _num(stale_s, "stale_s", 0.0, lo_exclusive=True)
    stages = tuple(stages)
    if not stages or not all(isinstance(s, StageSpec) for s in stages):
        raise ValueError("stages must be a non-empty sequence of StageSpec")
    if len({s.name for s in stages}) != len(stages):
        raise ValueError("stage names must be unique")

    rng = random.Random(seed)
    arrivals = [i / fps for i in range(n)]
    queue = []            # [(frame_id, capture_t)], oldest first
    current = None        # dict for the frame in the worker
    done = []             # processed frame dicts, finish order
    dropped_replaced = dropped_overflow = 0
    idx = 0
    now = 0.0
    while idx < n or queue or current is not None:
        if current is None and queue:
            fid, cap = queue.pop(0)
            stage_ms = {s.name: s.sample(rng) for s in stages}
            total_ms = sum(stage_ms.values())
            current = {"frame_id": fid, "capture_t": cap,
                       "start_t": now, "finish_t": now + total_ms / 1000.0,
                       "stage_ms": stage_ms, "total_ms": total_ms,
                       "queue_wait_ms": (now - cap) * 1000.0,
                       "age_at_decision_ms":
                           (now + total_ms / 1000.0 - cap) * 1000.0}
            continue
        next_arr = arrivals[idx] if idx < n else math.inf
        next_fin = current["finish_t"] if current else math.inf
        if next_fin <= next_arr:      # completion first on a tie
            now = next_fin
            done.append(current)
            current = None
            continue
        now = next_arr                # arrival
        fid, idx = idx, idx + 1
        if current is None and not queue:
            queue.append((fid, now))
        elif queue_policy == "latest":
            if len(queue) >= queue_depth:
                queue.pop(0)          # oldest queued is replaced
                dropped_replaced += 1
            queue.append((fid, now))
        elif queue_depth is None or len(queue) < queue_depth:
            queue.append((fid, now))
        else:
            dropped_overflow += 1     # fifo full: new frame dropped

    policy = PerceptionPolicy(stale_s=stale)
    actions = {}
    for d in done:
        act = policy.decide([], d["capture_t"], d["finish_t"]).action
        actions[act] = actions.get(act, 0) + 1
    stale_decisions = sum(1 for d in done
                          if d["age_at_decision_ms"] > stale * 1000.0)

    first_cap, last_fin = arrivals[0], done[-1]["finish_t"]
    fresh = sorted((d["finish_t"], min(d["capture_t"] + stale, last_fin))
                   for d in done if d["capture_t"] + stale > d["finish_t"])
    blind_s = longest_blind_s = 0.0
    cursor = first_cap
    for lo, hi in fresh:
        if lo > cursor:
            blind_s += lo - cursor
            longest_blind_s = max(longest_blind_s, lo - cursor)
        cursor = max(cursor, hi)
    if last_fin > cursor:
        blind_s += last_fin - cursor
        longest_blind_s = max(longest_blind_s, last_fin - cursor)

    duration_s = last_fin - first_cap
    gaps_ms = [(b["finish_t"] - a["finish_t"]) * 1000.0
               for a, b in zip(done, done[1:])]
    return {
        "source": "mock-synthetic-pipeline-sim", "label": NOT_HARDWARE,
        "camera_fps": fps, "queue_policy": queue_policy,
        "queue_depth": queue_depth, "stale_s": stale, "seed": seed,
        "offered": n, "processed": len(done),
        "dropped_replaced": dropped_replaced,
        "dropped_overflow": dropped_overflow,
        "dropped": dropped_replaced + dropped_overflow,
        "drop_rate": (dropped_replaced + dropped_overflow) / n,
        "duration_s": duration_s,
        # Decisions per offered window (n/camera_fps), so a pipeline
        # keeping up reads exactly camera_fps, never above it (the
        # first-capture-to-last-finish span would inflate it).
        "effective_fps_sim": len(done) / (n / fps),
        "stage_ms": {s.name: summarize([d["stage_ms"][s.name] for d in done])
                     for s in stages},
        "total_ms": summarize([d["total_ms"] for d in done]),
        "queue_wait_ms": summarize([d["queue_wait_ms"] for d in done]),
        "age_at_decision_ms": summarize(
            [d["age_at_decision_ms"] for d in done]),
        "decision_gap_ms": summarize(gaps_ms) if gaps_ms else None,
        "stale_decisions": stale_decisions,
        "stale_fraction": stale_decisions / len(done),
        "policy_actions_empty_scene": actions,
        "blind_s": blind_s, "longest_blind_s": longest_blind_s,
        "processed_frame_ids": [d["frame_id"] for d in done],
    }


def watchdog_stop_time(last_frame_t, stale_s=0.5, tick_hz=20.0,
                       first_tick_t=0.0):
    """When a ticking watchdog first declares the frame stale.

    Policy rule is age > stale_s (age == stale_s is still fresh), so
    the stop lands on the first tick strictly after
    last_frame_t + stale_s; worst-case delay past the deadline is one
    tick period. Without a tick calling decide(), no stop fires from
    the policy at all when frames simply stop arriving.
    """
    last = _num(last_frame_t, "last_frame_t")
    stale = _num(stale_s, "stale_s", 0.0, lo_exclusive=True)
    tick = _num(tick_hz, "tick_hz", 0.0, lo_exclusive=True)
    first = _num(first_tick_t, "first_tick_t")
    deadline = last + stale
    k = math.floor((deadline - first) * tick) + 1
    stop_t = first + k / tick
    while stop_t <= deadline:        # float guard
        k += 1
        stop_t = first + k / tick
    return {"last_frame_t": last, "stale_s": stale, "tick_hz": tick,
            "stale_deadline_t": deadline, "stop_t": stop_t,
            "delay_past_deadline_s": stop_t - deadline,
            "worst_delay_s": 1.0 / tick}


# ---------------------------------------------------------------------------
# Stop-zone sensitivity / error propagation (ESTIMATE model, Cycle 4)
# ---------------------------------------------------------------------------

def stop_zone_sensitivity(fps_values=(2, 3, 5, 8, 10, 15, 30),
                          latency_values=(0.0, 0.21, 0.5),
                          closing_mps=2.0, dog_speed_mps=0.6,
                          confirm_frames=2, brake_mps2=0.5,
                          base_margin_m=0.30):
    """Required stop zone (m) over fps x latency, via the Cycle-4
    margin model. latency is beyond frame intervals; 0.5 s row is the
    stale-age-corrected sizing (max(pipeline, stale_s), Cycle 4
    closing). All inputs ESTIMATE; the table's job is showing which
    uncertainty actually moves the zone."""
    from patrol_os.perception import stop_margin_model
    rows = []
    for fps in fps_values:
        row = {"fps": _num(fps, "fps", 0.0, lo_exclusive=True),
               "required_zone_m": {}}
        for lat in latency_values:
            m = stop_margin_model(fps, confirm_frames, closing_mps,
                                  dog_speed_mps, latency_s=lat,
                                  brake_mps2=brake_mps2,
                                  base_margin_m=base_margin_m)
            row["required_zone_m"][str(lat)] = m.required_stop_zone_m
        rows.append(row)
    return {"label": "ESTIMATE model arithmetic; " + NOT_HARDWARE,
            "closing_mps": closing_mps, "dog_speed_mps": dog_speed_mps,
            "confirm_frames": confirm_frames, "brake_mps2": brake_mps2,
            "base_margin_m": base_margin_m, "rows": rows,
            "derivatives": {
                "d_zone_d_latency_m_per_s": float(closing_mps),
                "d_zone_d_fps_at_5fps_m_per_fps":
                    -closing_mps * confirm_frames / 25.0,
                "d_zone_d_fps_at_15fps_m_per_fps":
                    -closing_mps * confirm_frames / 225.0,
                "note": "zone = base + closing*(confirm/fps + latency) "
                        "+ dog^2/(2*brake) + person*dog/brake; latency "
                        "uncertainty is worth closing metres per second, "
                        "fps uncertainty decays as 1/fps^2"}}


# ---------------------------------------------------------------------------
# Wall-clock synthetic stubs (sandbox CPU only, NOT hardware)
# ---------------------------------------------------------------------------

def time_synthetic_stages(frames=60, width=640, height=480, detections=20):
    """Time synthetic stub stages + the real postprocess code path.

    decode_stub = byte scan of a synthetic grayscale buffer (NOT
    JPEG/H.264 decode); resize_stub = stride slice (NOT a real
    resampler); infer_stub = fixed arithmetic loop emitting generic
    detections (NOT YOLO, no weights); postprocess = real
    YoloHarness.detect + PerceptionPolicy.decide on those detections.
    Numbers describe this sandbox CPU only. Checksum is deterministic;
    timings are not, and no timing assertion should be made on them.
    """
    from patrol_os.perception import Detection, Frame, PerceptionPolicy, \
        YoloHarness
    frames = _int(frames, "frames", 1)
    width = _int(width, "width", 8)
    height = _int(height, "height", 8)
    detections = _int(detections, "detections", 0)
    if frames > 5000 or width * height > 1920 * 1080:
        raise ValueError("stub size capped (sane CPU/disk)")
    buf = bytes((i * 37 + 11) % 251 for i in range(width * height))
    policy = PerceptionPolicy()
    samples = {"decode_stub": [], "resize_stub": [], "infer_stub": [],
               "postprocess_real": []}
    checksum = 0
    for i in range(frames):
        t0 = time.perf_counter_ns()
        checksum += sum(buf) % 1009
        t1 = time.perf_counter_ns()
        small = buf[::4]
        checksum += len(small) % 97
        t2 = time.perf_counter_ns()
        acc = 0
        for j in range(2000):
            acc += (i * j) % 7
        dets = [Detection("person" if k == 0 else "object", 0.9,
                          (0.4, 0.2, 0.2, 0.1), distance_m=4.0)
                for k in range(detections)]
        checksum += acc % 89
        t3 = time.perf_counter_ns()
        harness = YoloHarness(backend=lambda f, d=dets: list(d))
        out = harness.detect(Frame(i, i * 0.1))
        policy.decide(out, i * 0.1, i * 0.1)
        t4 = time.perf_counter_ns()
        for name, a, b in (("decode_stub", t0, t1), ("resize_stub", t1, t2),
                           ("infer_stub", t2, t3),
                           ("postprocess_real", t3, t4)):
            samples[name].append((b - a) / 1e6)
    return {"source": "sandbox-wallclock-synthetic-stub", "label": NOT_HARDWARE,
            "frames": frames, "frame_bytes": len(buf),
            "detections_per_frame": detections, "checksum": checksum,
            "stage_ms": {k: summarize(v) for k, v in samples.items()},
            "note": "stub timings on this CPU only; decode/infer are "
                    "stand-ins, postprocess is the real policy path"}


# ---------------------------------------------------------------------------
# CLI (bench layout: mock default exit 0, --real honest failure)
# ---------------------------------------------------------------------------

def mock(camera_fps=15.0, n_frames=600, seed=0):
    """Run every preset under latest-mailbox + fifo for contrast."""
    sims = {}
    ok = True
    for name, stages in PRESETS.items():
        sims[name] = {}
        for pol, depth in (("latest", 1), ("fifo", 4)):
            r = simulate_pipeline(camera_fps, stages, n_frames=n_frames,
                                  seed=seed, queue_policy=pol,
                                  queue_depth=depth)
            r.pop("processed_frame_ids")
            sims[name][pol] = r
            ok = ok and (r["processed"] + r["dropped"] == r["offered"])
    return ok, {"script": "perception_pipeline",
                "source": "mock-synthetic-pipeline-sim", "pass": ok,
                "pass_means": "harness invariants held (processed+"
                              "dropped=offered); NOT a hardware pass",
                "label": NOT_HARDWARE, "camera_fps_assumed": camera_fps,
                "budgets": {k: budget_error_bars(k) for k in PRESETS},
                "sims": sims,
                "stop_zone_sensitivity": stop_zone_sensitivity(),
                "watchdog_example": watchdog_stop_time(0.0)}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mock", action="store_true")
    p.add_argument("--real", action="store_true")
    p.add_argument("--frames", type=int, default=600)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--camera-fps", type=float, default=15.0)
    p.add_argument("--wallclock-stubs", action="store_true",
                   help="also time synthetic stubs on this CPU (sandbox "
                        "only, NOT hardware fps)")
    a = p.parse_args(argv)
    if a.real:
        print(json.dumps({
            "script": "perception_pipeline", "source": "real-probe",
            "pass": False,
            "note": "no camera/model/Pi path wired in this harness; "
                    "real bench needs hardware + recorded conditions, "
                    "refusing to fabricate fps"}, indent=2))
        return 1
    ok, out = mock(a.camera_fps, a.frames, a.seed)
    if a.wallclock_stubs:
        out["wallclock_stubs"] = time_synthetic_stages()
    print(json.dumps(out, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Cycle 5 Lane B combined route+gate MC tests. SIM-ONLY, fast
(small run counts; the 5000-run sweep is the tool CLI, not a test).
Run: python3 -m unittest test_cycle5_mc
or python3 test_cycle5_mc.py (Cycle 5 closing: wrapped in a
TestCase so unittest discover no longer silently skips Lane B)"""
import math, os, random, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cycle5_route_gate_mc import (GATE, MODES, run_mc, run_one,
                                  sample_params, signed_edge_square)
from stop_distance_sweep import distribution, frac_ci, wilson


def test_wilson_ci_math_pinned():
    lo, hi = wilson(0, 100)
    assert lo == 0.0 and 0.02 < hi < 0.05
    lo, hi = wilson(50, 100)
    assert lo < 0.5 < hi and abs((lo + hi) / 2 - 0.5) < 1e-9
    lo, hi = wilson(100, 100)
    assert hi > 0.999 and 0.95 < lo < 0.99
    assert wilson(0, 0) == [None, None]
    # narrower with more data at same fraction
    w100 = wilson(10, 100); w10000 = wilson(1000, 10000)
    assert (w10000[1] - w10000[0]) < (w100[1] - w100[0]) / 5


def test_distribution_and_frac_ci():
    d = distribution(list(range(101)))
    assert d["n"] == 101 and d["p50"] == 50 and d["p5"] == 5
    assert d["p1"] <= d["p5"] <= d["p50"] <= d["p95"] <= d["p99"]
    assert distribution([None, float("inf"), float("nan")]) == {"n": 0}
    runs = [{"x": True}, {"x": False}, {"x": True}, {"x": False}]
    f = frac_ci(runs, lambda r: r["x"])
    assert f["k"] == 2 and f["n"] == 4 and f["frac"] == 0.5
    assert f["wilson95"][0] <= 0.5 <= f["wilson95"][1]


def test_gate_placeholders_and_caps_untouched():
    from patrol_os.governor import MAX_SPEED, MAX_TURN
    assert (MAX_SPEED, MAX_TURN) == (0.6, 0.8)
    assert GATE.sensor_latency_s == 0.30
    assert GATE.command_latency_s == 0.21
    assert GATE.brake_mps2 == 0.5
    assert GATE.clear_confirm_s == 3.0
    assert abs(GATE.stop_distance(0.6) - 0.966) < 1e-9


def test_signed_edge_square_matches_governor_geometry():
    from patrol_os.governor import dist_to_polygon_edge, point_in_polygon
    rng = random.Random(11)
    for inset in (1.0, 1.4, 1.6):
        fence = [(-inset, -inset), (2 + inset, -inset),
                 (2 + inset, 2 + inset), (-inset, 2 + inset)]
        for _ in range(200):
            x, y = rng.uniform(-2, 4), rng.uniform(-2, 4)
            edge = dist_to_polygon_edge(x, y, fence)
            expect = edge if point_in_polygon(x, y, fence) else -edge
            assert abs(signed_edge_square(x, y, inset) - expect) < 1e-9


def test_sample_params_within_declared_ranges():
    rng = random.Random(42)
    for mode in MODES:
        for _ in range(200):
            p = sample_params(rng, mode)
            assert p["mode"] == mode
            assert 0.38 <= p["cruise"] <= 0.6
            assert 1.0 <= p["inset_m"] <= 1.6
            assert 0.01 <= p["drift_rate"] <= 0.20
            assert 0.05 <= p["sensor_latency_s"] <= 0.65
            assert 0.03 <= p["command_latency_s"] <= 0.45
            assert 0.25 <= p["brake_mps2"] <= 1.5
            assert p["voxel_hz"] in (5, 7, 10)
            assert 0.2 <= p["dropout_dur_s"] <= 4.5
            assert p["ring_points"] in (8, 16, 32, 64)
            assert all(math.isfinite(v) for v in p.values()
                       if isinstance(v, float))


def test_run_one_validation_fails_loud():
    for bad in (dict(mode="nope"), dict(cruise=0.9), dict(cruise=0),
                dict(brake_mps2=0), dict(voxel_hz=0),
                dict(sensor_latency_s=-1), dict(cruise=float("nan")),
                dict(ring_points=100), dict(drift_rate=float("inf"))):
        try:
            run_one(bad, random.Random(0))
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted {bad}")


def test_placeholder_gradual_completes_clean():
    r = run_one(dict(frame_phase_s=0.07), random.Random(3))
    assert r["completed"] and r["clean_completed"]
    assert not r["collision"] and r["margin_m"] > 0.1
    assert math.isfinite(r["margin_m"])
    assert r["max_emitted_speed"] <= 0.6 + 1e-9
    assert r["max_emitted_yaw"] <= 0.8 + 1e-9
    assert not r["excursion"]


def test_close_popin_and_long_false_clear_collide_in_sim():
    # conditional sim outcomes, pinned so a gate change that alters
    # them is visible (not robot numbers)
    r = run_one(dict(mode="popin", appearance_dist_m=0.35, cruise=0.6,
                     sensor_latency_s=0.5, command_latency_s=0.35,
                     brake_mps2=0.3, frame_phase_s=0.07),
                random.Random(3))
    assert r["collision"] and not r["clean_completed"]
    r = run_one(dict(mode="coherent_partial", dropout_dur_s=4.5,
                     dropout_trigger_m=1.0, ring_points=64,
                     frame_phase_s=0.07), random.Random(3))
    assert r["collision"] and not r["clean_completed"]


def test_cap_cruise_min_inset_held_immediately():
    # Cycle 2 envelope cliff: shrink at cap (1.066 + drift) > inset 1.0
    r = run_one(dict(cruise=0.6, inset_m=1.0, frame_phase_s=0.07),
                random.Random(3))
    assert r["end_reason"] == "held" and not r["completed"]
    assert not r["encountered"]


def test_real_audit_motion_equivalence():
    a = run_one(dict(frame_phase_s=0.07), random.Random(3))
    b = run_one(dict(frame_phase_s=0.07), random.Random(3),
                real_audit=True)
    assert a["margin_m"] == b["margin_m"]
    assert a["completed"] == b["completed"]
    assert a["sim_seconds"] == b["sim_seconds"]
    assert a["end_reason"] == b["end_reason"]


def test_small_mc_deterministic_worker_invariant_invariants():
    a = run_mc(runs=40, seed=99, workers=1)
    b = run_mc(runs=40, seed=99, workers=1)
    c = run_mc(runs=40, seed=99, workers=2)
    for res in (b, c):
        assert res["overall_equal_mode_weights"]["margin_m"]["p50"] == \
            a["overall_equal_mode_weights"]["margin_m"]["p50"]
        assert res["overall_equal_mode_weights"]["collision"] == \
            a["overall_equal_mode_weights"]["collision"]
        assert res["overall_equal_mode_weights"]["completed"] == \
            a["overall_equal_mode_weights"]["completed"]
    assert a["runs_total"] == 40 and a["runs_per_mode"] == 10
    inv = a["invariants"]
    assert inv["speed_cap_violations"] == 0
    assert inv["yaw_cap_violations"] == 0
    assert inv["nonfinite_margins"] == 0
    assert a["caps"] == {"max_speed_mps": 0.6, "max_turn_rad_s": 0.8}
    for m in MODES:
        blk = a["by_mode"][m]
        assert blk["n"] == 10
        assert sum(blk["end_reasons"].values()) == 10
        for key in ("collision", "near_miss", "completed",
                    "clean_completed", "excursion"):
            f = blk[key]
            assert 0.0 <= f["frac"] <= 1.0
            assert f["wilson95"][0] <= f["frac"] <= f["wilson95"][1]
        assert blk["clean_completed"]["k"] <= blk["completed"]["k"]
        d = blk["margin_m"]
        assert d["p5"] <= d["p50"] <= d["p95"]
        assert all(math.isfinite(d[q]) for q in ("p5", "p50", "p95"))


class TestCycle5MC(unittest.TestCase):
    """unittest wrapper over the function-style tests above."""


for _name, _fn in list(globals().items()):
    if _name.startswith("test_") and callable(_fn):
        setattr(TestCycle5MC, _name,
                lambda self, fn=_fn: fn())
del _name, _fn


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items())
           if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn(); print(f"ok {fn.__name__}")
    print(f"{len(fns)} passed")

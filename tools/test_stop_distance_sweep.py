"""Stop-distance sweep tests. SIM-ONLY, fast (no full sweep).
Run: python3 -m pytest tools/test_stop_distance_sweep.py -q
or python3 tools/test_stop_distance_sweep.py"""
import os, random, sys
import unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from stop_distance_sweep import (
    GATE, analytic_popin_margin, distribution, frac_ci,
    implied_cap_fixed_detection, implied_cap_penetration, run_one,
    run_sweep, sample_params, wilson, MODES)


def test_wilson_bounds_sane():
    lo, hi = wilson(0, 100)
    assert lo == 0.0 and 0.02 < hi < 0.05
    lo, hi = wilson(50, 100)
    assert lo < 0.5 < hi
    assert wilson(0, 0) == [None, None]


def test_distribution_percentiles_ordered():
    d = distribution(list(range(101)))
    assert d["n"] == 101 and d["p50"] == 50 and d["p5"] == 5
    assert d["p1"] <= d["p5"] <= d["p50"] <= d["p95"] <= d["p99"]
    assert distribution([]) == {"n": 0}
    assert distribution([None, float("inf")]) == {"n": 0}


def test_analytic_popin_margin_placeholder_true_is_zero():
    for v in (0.2, 0.3, 0.45, 0.6):
        assert abs(analytic_popin_margin(v, 0.51, 0.5)) < 1e-9
    # worse latency and worse brake: negative at every speed
    for v in (0.05, 0.2, 0.6):
        assert analytic_popin_margin(v, 0.71, 0.4) < 0


def test_implied_caps():
    # placeholder-true: full cap satisfies zero penetration
    assert implied_cap_penetration(0.51, 0.5, 0.0) == 0.6
    # latency worse, brake placeholder: no positive cap gives
    # margin >= 0 pop-in-at-stop, but penetration caps exist
    assert implied_cap_penetration(0.71, 0.5, 0.0) == 0.0
    assert abs(implied_cap_penetration(0.71, 0.5, 0.05) - 0.25) < 1e-6
    # fixed first-seen distance: cap solves the quadratic exactly
    v = implied_cap_fixed_detection(0.8, 0.51, 0.5, 0.0)
    assert abs(v * 0.51 + v * v / (2 * 0.5) - 0.5) < 1e-9
    assert implied_cap_fixed_detection(0.3, 0.51, 0.5) == 0.0
    # worse latency -> lower fixed-detection cap
    assert implied_cap_fixed_detection(0.8, 1.07, 0.27) < v


def test_run_one_gradual_placeholder_base_no_collision():
    r = run_one(dict(mode="gradual", frame_phase_s=0.07), random.Random(3))
    assert not r["collision"] and r["margin_m"] > 0.1
    assert r["halted"] and r["max_emitted_speed"] <= 0.6 + 1e-9


def test_run_one_coherent_partial_long_dropout_creeps_not_collides():
    # CHANGED Cycle 3 closing (Lane D gate policy): 3 s coherent
    # partial at cap used to confirm a false clear in 3 frames and
    # collide. Density-thinner vanish now latches bounded creep;
    # this scenario survives with margin (sim only, conditional).
    r = run_one(dict(mode="coherent_partial", dropout_dur_s=3.0,
                     dropout_trigger_m=1.2, frame_phase_s=0.07),
                random.Random(3))
    assert not r["collision"] and r["margin_m"] > 0.1


def test_run_one_fresh_empty_long_dropout_capped_not_clear():
    # Same duration fresh-empty: density collapse caps speed, so the
    # margin survives where coherent-partial does not (sim only).
    r = run_one(dict(mode="fresh_empty", dropout_dur_s=3.0,
                     dropout_trigger_m=1.2, frame_phase_s=0.07),
                random.Random(3))
    assert not r["collision"] and r["margin_m"] > 0.1


def test_run_one_popin_close_collides():
    r = run_one(dict(mode="popin", popin_dist_m=0.4,
                     frame_phase_s=0.07), random.Random(3))
    assert r["collision"]


def test_run_one_validation_fails_loud():
    for bad in (dict(mode="nope"), dict(cruise=0.9), dict(cruise=0),
                dict(brake_mps2=0), dict(voxel_hz=0),
                dict(sensor_latency_s=-1), dict(cruise=float("nan"))):
        try:
            run_one(bad, random.Random(0))
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted {bad}")


def test_sample_params_within_declared_ranges():
    rng = random.Random(42)
    for mode in MODES:
        for _ in range(200):
            p = sample_params(rng, mode)
            assert p["mode"] == mode
            assert 0.2 <= p["cruise"] <= 0.6
            assert 0.05 <= p["sensor_latency_s"] <= 0.65
            assert 0.03 <= p["command_latency_s"] <= 0.45
            assert 0.25 <= p["brake_mps2"] <= 1.5
            assert p["voxel_hz"] in (3, 5, 7, 10)


def test_small_sweep_deterministic_and_stratified():
    a = run_sweep(runs=40, seed=99, include_oat=False)
    b = run_sweep(runs=40, seed=99, include_oat=False)
    assert a["runs_total"] == 40 and a["runs_per_mode"] == 10
    for m in MODES:
        assert a["by_mode"][m]["n"] == 10
        assert a["by_mode"][m]["margin_m"]["p50"] == \
            b["by_mode"][m]["margin_m"]["p50"]
        c = a["by_mode"][m]["collision"]
        assert c["wilson95"][0] <= c["frac"] <= c["wilson95"][1]
    assert a["invariants"]["speed_cap_violations"] == 0
    assert a["caps"] == {"max_speed_mps": 0.6, "max_turn_rad_s": 0.8}


def test_frac_ci_counts():
    runs = [{"x": True}, {"x": False}, {"x": True}, {"x": False}]
    f = frac_ci(runs, lambda r: r["x"])
    assert f["k"] == 2 and f["n"] == 4 and f["frac"] == 0.5



class TestStopDistanceSweep(unittest.TestCase):
    """WS2: unittest wrapper over the function-style tests above.

    Without this, `unittest discover` collected 0 tests from this
    file and the tests only ran when invoked directly -- they were
    silently absent from every suite count/formula."""


for _name, _fn in list(globals().items()):
    if _name.startswith("test_") and callable(_fn):
        setattr(TestStopDistanceSweep, _name, lambda self, fn=_fn: fn())
del _name, _fn


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items())
           if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn(); print(f"ok {fn.__name__}")
    print(f"{len(fns)} passed")

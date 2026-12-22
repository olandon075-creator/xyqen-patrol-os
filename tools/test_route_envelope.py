"""Route envelope tests. SIM-ONLY. Run: python3 -m pytest tools/test_route_envelope.py -q
or python3 tools/test_route_envelope.py"""
import os, random, sys
import unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from route_envelope import (analytic_min_inset, cell, envelope_run,
                            route_waypoints, wilson)


def test_analytic_min_inset_matches_governor_shrink():
    from patrol_os.governor import Governor
    from patrol_os.port import MockAdapter
    g = Governor(MockAdapter(), geofence=[(-1, -1), (3, -1), (3, 3), (-1, 3)], motion_token="local-only")
    for cruise in (0.0, 0.15, 0.35, 0.6):
        g._drift_m = 0.07
        assert abs(g.geofence_shrink_m(cruise)
                   - analytic_min_inset(cruise, 0.07)) < 1e-9


def test_waypoints_respect_inset_and_spacing():
    for inset, spacing in ((0.4, 0.5), (1.0, 1.0), (1.4, 4.0)):
        wps, eff = route_waypoints(inset, spacing)
        for x, y in wps:
            assert -1 + inset - 1e-9 <= x <= 3 - inset + 1e-9
            assert -1 + inset - 1e-9 <= y <= 3 - inset + 1e-9
        assert eff <= max(spacing, 2 * (2 - inset)) + 1e-9


def test_generous_inset_slow_cruise_completes_no_excursion():
    c = cell(dict(inset=1.4, cruise=0.25, drift_rate=0.05, spacing=1.0),
             reps=5, seed=11)
    assert c["completed_frac"] == 1.0
    assert c["excursion_any_frac"] == 0.0
    assert c["max_emitted_speed"] <= 0.6 + 1e-9


def test_tight_inset_at_cap_holds_not_excursions():
    # inset 0.4 << shrink(0.6, drift>=0)=1.07: governor must HELD,
    # and true pose must not cross the fence doing it (sim only)
    c = cell(dict(inset=0.4, cruise=0.6, drift_rate=0.05, spacing=1.0),
             reps=5, seed=22)
    assert c["completed_frac"] == 0.0
    assert c["held_frac"] == 1.0
    assert c["true_excursion_m"]["max"] == 0.0


def test_slowing_down_recovers_completion_at_same_inset():
    fast = cell(dict(inset=1.0, cruise=0.6, drift_rate=0.05, spacing=1.0),
                reps=5, seed=33)
    slow = cell(dict(inset=1.0, cruise=0.25, drift_rate=0.05, spacing=1.0),
                reps=5, seed=33)
    assert slow["completed_frac"] > fast["completed_frac"]


def test_wilson_bounds_sane():
    lo, hi = wilson(0, 20); assert lo == 0.0 and 0.1 < hi < 0.25
    lo, hi = wilson(20, 20); assert hi == 1.0 and 0.75 < lo < 0.9


def test_run_deterministic_same_seed():
    a = envelope_run(dict(inset=1.0, cruise=0.35), random.Random(5))
    b = envelope_run(dict(inset=1.0, cruise=0.35), random.Random(5))
    assert a["completed"] == b["completed"]
    assert a["sim_seconds"] == b["sim_seconds"]



class TestRouteEnvelope(unittest.TestCase):
    """WS2: unittest wrapper over the function-style tests above.

    Without this, `unittest discover` collected 0 tests from this
    file and the tests only ran when invoked directly -- they were
    silently absent from every suite count/formula."""


for _name, _fn in list(globals().items()):
    if _name.startswith("test_") and callable(_fn):
        setattr(TestRouteEnvelope, _name, lambda self, fn=_fn: fn())
del _name, _fn


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn(); print("ok", name)

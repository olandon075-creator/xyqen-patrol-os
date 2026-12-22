"""Lane A: route planner/scheduler + battery-aware + Columbia weather
gate. SIM only; planner must never become a motion egress."""
import math, pathlib, unittest

from patrol_os.behaviors import DutyCycleScheduler
from patrol_os.governor import MAX_SPEED, MAX_TURN
from patrol_os.planner import (PatrolScheduler, RoutePlanner, Waypoint,
                               WeatherGate, WeatherObservation,
                               first_clear_window,
                               parse_open_meteo_current)
from patrol_os.port import RealWebRTCAdapter

FENCE = [(-5, -5), (15, -5), (15, 15), (-5, 15)]
CLEAR = WeatherObservation(temp_c=20.0, precip_mm_h=0.0, age_s=60)
WPS = [Waypoint("a", 10, 0, dwell_s=30), Waypoint("b", 10, 10),
       Waypoint("c", 0, 10)]


def wx(**kw):
    base = dict(temp_c=20.0, precip_mm_h=0.0, age_s=60)
    base.update(kw)
    return WeatherObservation(**base)


class TestRoutePlanner(unittest.TestCase):
    def test_nearest_order_legs_and_dock_return_costed(self):
        plan = RoutePlanner(geofence=FENCE).plan(WPS, 90)
        self.assertEqual((plan.action, plan.feasible), ("patrol", True))
        self.assertEqual([w.name for w in plan.waypoints], ["a", "b", "c"])
        self.assertEqual(plan.legs[-1].to_name, "dock")
        self.assertAlmostEqual(plan.distance_m, 40.0)
        self.assertGreater(plan.duration_s, 100)  # travel+dwell+turns
        self.assertAlmostEqual(plan.projected_end_pct,
                               90 - plan.battery_cost_pct)
        self.assertIn("SIM", plan.source)

    def test_given_and_priority_strategies(self):
        p = RoutePlanner(geofence=FENCE)
        given = p.plan(list(reversed(WPS)), 90, strategy="given")
        self.assertEqual([w.name for w in given.waypoints], ["c", "b", "a"])
        pri = p.plan([Waypoint("low", 2, 0, priority=0),
                      Waypoint("high", 3, 0, priority=5)], 90,
                     strategy="priority")
        self.assertEqual(pri.waypoints[0].name, "high")
        with self.assertRaises(ValueError):
            p.plan(WPS, 90, strategy="teleport")

    def test_caps_clamped_never_raised(self):
        p = RoutePlanner(cruise_mps=9.0, turn_rad_s=9.0)
        self.assertEqual((p.cruise, p.turn), (MAX_SPEED, MAX_TURN))
        self.assertEqual((MAX_SPEED, MAX_TURN), (0.6, 0.8))
        plan = p.plan(WPS, 90)
        self.assertLessEqual(plan.cruise_mps, 0.6)
        self.assertLessEqual(plan.turn_rad_s, 0.8)

    def test_waypoint_validation(self):
        for bad in (lambda: Waypoint("", 0, 0),
                    lambda: Waypoint("x", float("nan"), 0),
                    lambda: Waypoint("x", 0, 0, dwell_s=-1),
                    lambda: Waypoint("x", 0, 0, priority=True)):
            with self.assertRaises(ValueError):
                bad()
        with self.assertRaises(ValueError):
            RoutePlanner().plan([Waypoint("a", 1, 0), Waypoint("a", 2, 0)], 90)

    def test_empty_route_infeasible(self):
        self.assertEqual(RoutePlanner().plan([], 90).action, "infeasible")

    def test_geofence_outside_waypoint_and_margin(self):
        p = RoutePlanner(geofence=FENCE)
        self.assertEqual(p.plan([Waypoint("out", 20, 0)], 90).action,
                         "infeasible")
        # Inside but within 0.4m body margin of the fence line.
        self.assertEqual(p.plan([Waypoint("edge", 14.9, 0)], 90).action,
                         "infeasible")

    def test_concave_fence_leg_crossing_rejected(self):
        # L-shaped fence: both endpoints inside, straight leg exits.
        fence = [(-5, -5), (15, -5), (15, 5), (5, 5), (5, 15), (-5, 15)]
        p = RoutePlanner(dock=(0, 0), geofence=fence)
        plan = p.plan([Waypoint("ne", 10, 0), Waypoint("nw", 0, 10)], 90,
                      strategy="given")
        self.assertEqual(plan.action, "infeasible")

    def test_max_leg_rejected(self):
        p = RoutePlanner(max_leg_m=5)
        self.assertEqual(p.plan([Waypoint("far", 10, 0)], 90).action,
                         "infeasible")

    def test_dock_outside_fence_infeasible(self):
        p = RoutePlanner(dock=(100, 100), geofence=FENCE)
        self.assertEqual(p.plan(WPS, 90).action, "infeasible")


class TestBatteryAware(unittest.TestCase):
    def test_unknown_and_low_battery_never_patrol(self):
        p = RoutePlanner(geofence=FENCE)
        for batt, action in ((None, "sit"), (float("nan"), "sit"),
                             (True, "sit"), (150, "sit"), (15, "sit"),
                             (10, "sit"), (30, "sit"), (20, "sit"),
                             (40, "return"), (35, "return")):
            self.assertEqual(p.plan(WPS, batt).action, action, batt)

    def test_speed_scale_derating(self):
        s = RoutePlanner.speed_scale
        self.assertEqual((s(90), s(50), s(40), s(30), s(15), s(None)),
                         (1.0, 0.75, 0.6, 0.6, 0.0, 0.0))

    def test_reserve_enforced_no_shorten(self):
        p = RoutePlanner(geofence=FENCE, pct_per_m=1.0)  # 40m -> 40%+
        plan = p.plan(WPS, 60, shorten=False)
        self.assertEqual(plan.action, "return")
        self.assertFalse(plan.feasible)
        self.assertLess(plan.projected_end_pct, 30)

    def test_shorten_drops_low_priority_first(self):
        p = RoutePlanner(geofence=FENCE, pct_per_m=1.0)
        wps = [Waypoint("keep", 4, 0, priority=9),
               Waypoint("drop", 10, 10, priority=0)]
        plan = p.plan(wps, 55)
        self.assertEqual(plan.action, "patrol")
        self.assertEqual(plan.dropped, ["drop"])
        self.assertEqual([w.name for w in plan.waypoints], ["keep"])
        self.assertGreaterEqual(plan.projected_end_pct, 35)

    def test_shorten_to_nothing_is_return_not_empty_patrol(self):
        p = RoutePlanner(pct_per_m=10.0)
        plan = p.plan([Waypoint("a", 10, 0)], 90)
        self.assertEqual((plan.action, plan.waypoints), ("return", []))

    def test_mid_patrol_assessment(self):
        p = RoutePlanner()  # 0.08%/m
        self.assertEqual(p.assess_mid_patrol(80, 20)[0], "patrol")
        self.assertEqual(p.assess_mid_patrol(32, 100)[0], "return")
        self.assertEqual(p.assess_mid_patrol(20, 100)[0], "sit")
        self.assertEqual(p.assess_mid_patrol(None, 10)[0], "sit")
        self.assertEqual(p.assess_mid_patrol(80, float("nan"))[0], "sit")
        # Remaining route cost can flip patrol -> return.
        self.assertEqual(p.assess_mid_patrol(80, 10,
                                             remaining_cost_pct=60)[0],
                         "return")


class TestWeatherGate(unittest.TestCase):
    def setUp(self):
        self.gate = WeatherGate()

    def test_clear_and_columbia_heat_caution(self):
        self.assertEqual(self.gate.decide(CLEAR).action, "clear")
        hot = self.gate.decide(wx(temp_c=33.0))  # normal July afternoon
        self.assertEqual((hot.action, hot.scale), ("caution", 0.6))
        self.assertEqual(self.gate.decide(wx(temp_c=7.0)).action, "caution")

    def test_manual_temp_limits_hold(self):
        for t in (4.9, 35.1, -5, 40):
            d = self.gate.decide(wx(temp_c=t))
            self.assertEqual((d.action, d.scale), ("hold", 0.0), t)
        self.assertNotEqual(self.gate.decide(wx(temp_c=35.0)).action, "hold")
        self.assertNotEqual(self.gate.decide(wx(temp_c=5.0)).action, "hold")

    def test_rain_wet_ground_and_codes_hold(self):
        for obs in (wx(precip_mm_h=0.1), wx(wet_ground=True),
                    wx(weather_code=61), wx(weather_code=71),
                    wx(weather_code=95), wx(weather_code="rain")):
            self.assertEqual(self.gate.decide(obs).action, "hold", obs)

    def test_lightning_gust_precip_probability(self):
        self.assertEqual(self.gate.decide(wx(lightning_km=10)).action, "hold")
        self.assertEqual(self.gate.decide(wx(lightning_km=30)).action, "clear")
        self.assertEqual(self.gate.decide(wx(wind_gust_kmh=45)).action, "hold")
        self.assertEqual(self.gate.decide(wx(wind_gust_kmh=32)).action,
                         "caution")
        self.assertEqual(self.gate.decide(wx(precip_prob_pct=80)).action,
                         "hold")
        self.assertEqual(self.gate.decide(wx(precip_prob_pct=50)).action,
                         "caution")

    def test_stale_future_missing_malformed_hold(self):
        for obs in (wx(age_s=1801), wx(age_s=-5), wx(age_s=None),
                    wx(temp_c=None), wx(precip_mm_h=None),
                    wx(temp_c=float("nan")), None, "sunny"):
            self.assertEqual(self.gate.decide(obs).action, "hold", obs)

    def test_open_meteo_parse_and_malformed(self):
        payload = {"current": {"temperature_2m": 21.5, "precipitation": 0.0,
                               "weather_code": 1, "wind_gusts_10m": 12.0}}
        obs = parse_open_meteo_current(payload, 1000, 940)
        self.assertEqual((obs.temp_c, obs.age_s, obs.source),
                         (21.5, 60, "open-meteo-current"))
        self.assertEqual(self.gate.decide(obs).action, "clear")
        bad = parse_open_meteo_current({"nope": 1}, 1000, 940)
        self.assertEqual(self.gate.decide(bad).action, "hold")
        stale = parse_open_meteo_current(payload, 10000, 940)
        self.assertEqual(self.gate.decide(stale).action, "hold")

    def test_first_clear_window(self):
        hours = [wx(precip_mm_h=2.0, age_s=0), wx(temp_c=38.0, age_s=0),
                 wx(age_s=0)]
        self.assertEqual(first_clear_window(hours), 2)
        self.assertIsNone(first_clear_window(hours[:2]))


class TestScheduler(unittest.TestCase):
    def sched(self, **kw):
        return PatrolScheduler(
            planner=RoutePlanner(geofence=FENCE),
            duty=DutyCycleScheduler(windows=((360, 1320),), patrol_min=20,
                                    rest_min=10), **kw)

    def test_patrol_happy_path_with_plan(self):
        d = self.sched().decide(600, 90, CLEAR, WPS)
        self.assertEqual(d.action, "patrol")
        self.assertTrue(d.plan.feasible)
        self.assertLessEqual(d.plan.cruise_mps, MAX_SPEED)
        self.assertIn("SIM", d.source)

    def test_battery_beats_weather_and_window(self):
        # Fresh scheduler per case: battery latch is hysteresis by design.
        self.assertEqual(self.sched().decide(
            600, 10, wx(precip_mm_h=5), WPS).action, "sit")
        self.assertEqual(self.sched().decide(600, 35, CLEAR, WPS).action,
                         "return")
        # At/below the governor floor a return cannot move: sit.
        self.assertEqual(self.sched().decide(600, 25, CLEAR, WPS).action,
                         "sit")
        self.assertEqual(self.sched().decide(600, None, CLEAR, WPS).action,
                         "sit")

    def test_weather_hold_docked_return_or_sit_patrolling(self):
        s = self.sched()
        rain = wx(precip_mm_h=3.0)
        self.assertEqual(s.decide(600, 90, rain, WPS).action, "weather_hold")
        self.assertEqual(s.decide(600, 90, rain, WPS,
                                  phase="patrolling").action, "return")
        thunder = wx(weather_code=95)
        self.assertEqual(s.decide(600, 90, thunder, WPS,
                                  phase="patrolling").action, "sit")

    def test_window_rest_and_cooldown(self):
        s = self.sched()
        self.assertEqual(s.decide(60, 90, CLEAR, WPS).action, "rest")  # 01:00
        self.assertEqual(s.decide(625, 90, CLEAR, WPS).action, "rest")  # rest leg
        self.assertEqual(s.decide(600, 90, CLEAR, WPS,
                                  minutes_since_last_patrol=10).action, "rest")
        self.assertEqual(s.decide(600, 90, CLEAR, WPS,
                                  minutes_since_last_patrol=float("nan")).action,
                         "rest")
        self.assertEqual(s.decide(600, 90, CLEAR, WPS,
                                  minutes_since_last_patrol=45).action,
                         "patrol")

    def test_heat_caution_derates_plan_cruise(self):
        d = self.sched().decide(600, 90, wx(temp_c=33.0), WPS)
        self.assertEqual(d.action, "patrol")
        self.assertAlmostEqual(d.plan.cruise_mps, 0.4 * 0.6)
        self.assertEqual(d.scale, 0.6)

    def test_infeasible_route_surfaces_not_patrols(self):
        d = self.sched().decide(600, 90, CLEAR, [Waypoint("out", 99, 99)])
        self.assertEqual(d.action, "infeasible")
        self.assertIsNotNone(d.plan)


class TestNoEgress(unittest.TestCase):
    def test_planner_holds_no_adapter_and_emits_no_intent(self):
        src = pathlib.Path("patrol_os/planner.py").read_text()
        code = src.split('"""', 2)[-1]  # strip module docstring
        for token in ("MockAdapter", "RealWebRTCAdapter", "Intent(",
                      ".move(", "stand_up", "urllib", "requests", "socket",
                      "from .port", "import port"):
            self.assertNotIn(token, code, token)

    def test_real_adapter_still_refuses(self):
        with self.assertRaises(NotImplementedError):
            RealWebRTCAdapter().move(0.1, 0, 0)

    def test_plan_coords_feed_follower_shape(self):
        plan = RoutePlanner(geofence=FENCE).plan(WPS, 90)
        self.assertEqual(plan.coords, [(10, 0), (10, 10), (0, 10)])
        self.assertTrue(all(math.isfinite(v) for xy in plan.coords
                            for v in xy))


if __name__ == "__main__":
    unittest.main()

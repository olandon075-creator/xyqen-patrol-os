"""Reviewer red-team, feature lanes A-D integration (2026-12-21).

Cross-lane pins the lane suites did not cover: the D-007 low-battery
reserve margin (return trigger above the governor floor), weather
fail-open malformed inputs, intruder malformed pose, voice
hold-vs-confirm, night confirm-frame cap. SIM/MOCK only; caps
0.6/0.8 and the refusing real adapter are pinned unchanged.
"""
import inspect
import unittest

from patrol_os.behaviors import (GOVERNOR_FLOOR_PCT, RESERVE_PCT,
                                 RETURN_PCT, BatteryBehavior)
from patrol_os.governor import MAX_SPEED, MAX_TURN, Governor
from patrol_os.intruder import IntruderPipeline
from patrol_os.night import NIGHT, night_perception_policy
from patrol_os.perception import Detection
from patrol_os.planner import (PatrolScheduler, RoutePlanner, Waypoint,
                               WeatherGate, WeatherObservation,
                               parse_open_meteo_current)
from patrol_os.port import RealWebRTCAdapter
from patrol_os.voice import VoiceCommands

CLEAR = WeatherObservation(temp_c=20.0, precip_mm_h=0.0, age_s=60)


class TestLowBatteryReserveMargin(unittest.TestCase):
    def test_layers_ordered_trigger_reserve_floor_sit(self):
        self.assertEqual(
            (RETURN_PCT, RESERVE_PCT, GOVERNOR_FLOOR_PCT),
            (40.0, 35.0, 30.0))
        self.assertGreater(RETURN_PCT, RESERVE_PCT)
        self.assertGreater(RESERVE_PCT, GOVERNOR_FLOOR_PCT)
        sig = inspect.signature(Governor.__init__)
        self.assertEqual(
            sig.parameters["battery_return_pct"].default,
            GOVERNOR_FLOOR_PCT)
        self.assertEqual(
            sig.parameters["battery_critical_pct"].default, 15.0)

    def test_unsafe_configs_refused(self):
        for bad in (30.0, 25.0, 15.0):
            with self.assertRaises(ValueError):
                BatteryBehavior(return_pct=bad)
            with self.assertRaises(ValueError):
                RoutePlanner(reserve_pct=bad)

    def test_plan_never_patrols_into_the_floor(self):
        # Pre-D-007: battery 31 + tiny route planned "patrol" ending
        # ~30.7%, i.e. into the governor block. Now 31 is return.
        p = RoutePlanner()
        self.assertEqual(p.plan([Waypoint("a", 1, 0)], 31).action,
                         "return")
        self.assertEqual(p.plan([Waypoint("a", 1, 0)], 30).action,
                         "sit")
        plan = p.plan([Waypoint("a", 10, 0)], 90)
        self.assertEqual(plan.action, "patrol")
        self.assertGreaterEqual(plan.projected_end_pct, RESERVE_PCT)

    def test_mid_patrol_and_scheduler_floor_is_sit_not_return(self):
        p = RoutePlanner()
        self.assertEqual(p.assess_mid_patrol(35, 10)[0], "return")
        self.assertEqual(p.assess_mid_patrol(30, 0)[0], "sit")
        self.assertEqual(p.assess_mid_patrol(25, 0)[0], "sit")
        s = PatrolScheduler()
        d = s.decide(600, 35, CLEAR, phase="patrolling")
        self.assertEqual(d.action, "return")
        d = s.decide(600, 25, CLEAR, phase="patrolling")
        self.assertEqual((d.action, d.scale), ("sit", 0.0))


class TestWeatherFailClosed(unittest.TestCase):
    def test_malformed_fields_hold_not_clear(self):
        g = WeatherGate()
        base = dict(temp_c=20.0, precip_mm_h=0.0, age_s=0)
        for obs in (WeatherObservation(wet_ground="yes", **base),
                    WeatherObservation(weather_code=999, **base),
                    WeatherObservation(weather_code=-1, **base)):
            self.assertEqual(g.decide(obs).action, "hold", obs)

    def test_open_meteo_malformed_does_not_vanish(self):
        g = WeatherGate()
        for cur in ({"temperature_2m": 20, "precipitation": 0,
                     "weather_code": 61.0},          # float rain code
                    {"temperature_2m": 20, "precipitation": 0,
                     "weather_code": "rain"},
                    {"temperature_2m": 20, "precipitation": 0,
                     "wind_gusts_10m": "fast"},
                    {"temperature_2m": 20, "precipitation": 0,
                     "precipitation_probability": 90}):
            obs = parse_open_meteo_current({"current": cur}, 100, 100)
            self.assertEqual(g.decide(obs).action, "hold", cur)
        ok = parse_open_meteo_current(
            {"current": {"temperature_2m": 20, "precipitation": 0,
                         "weather_code": 1}}, 100, 100)
        self.assertEqual(g.decide(ok).action, "clear")


class TestLaneBRedTeam(unittest.TestCase):
    def test_intruder_malformed_pose_blind_not_crash(self):
        det = Detection("person", 0.9, (0.4, 0.2, 0.2, 0.5),
                        distance_m=1.0)
        for pose in (object(), "x", 42):
            d = IntruderPipeline().observe([det], 0, 0, pose=pose)
            self.assertEqual(d.action, "hold", pose)
            self.assertIsNotNone(d.hold_intent())

    def test_voice_hold_word_beats_confirm_word(self):
        v = VoiceCommands()
        v.handle("hey patrol start patrol", 0,
                 session_authenticated=True)
        r = v.handle("wait do it", 1, session_authenticated=True)
        self.assertEqual(r.action, "hold")
        self.assertIsNone(r.request)

    def test_night_policy_cannot_delay_confirmation(self):
        pol = night_perception_policy(NIGHT, confirm_frames=99)
        self.assertEqual(pol.confirm_frames, 2)
        pol = night_perception_policy(NIGHT, confirm_frames=1)
        self.assertEqual(pol.confirm_frames, 1)


class TestInvariantsUnchanged(unittest.TestCase):
    def test_caps_and_real_adapter(self):
        self.assertEqual((MAX_SPEED, MAX_TURN), (0.6, 0.8))
        with self.assertRaises(NotImplementedError):
            RealWebRTCAdapter().move(0.1, 0, 0)


if __name__ == "__main__":
    unittest.main()

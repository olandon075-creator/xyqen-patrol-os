"""Drone+dog team SIM: governor sole egress, caps, attestation/night/
people gates, battery/link/weather failsafes, deconfliction,
scout-ahead planning, anonymous track handoff. SIM only; the real
DJI adapter must refuse everything and dog caps stay 0.6/0.8."""
import dataclasses
import math
import pathlib
import re
import unittest

from patrol_os.drone_team import (
    HARD_MAX_ALT_M, AnonymousTrack, Attestations, DroneContext,
    DroneGovernor, DroneIntent, DroneWeatherGate, MockDroneAdapter,
    RealDJIAdapter, TeamPlanner, TrackStore, decide_link_loss)
from patrol_os.governor import MAX_SPEED, MAX_TURN
from patrol_os.planner import WeatherObservation

FENCE = [(-50, -50), (100, -50), (100, 100), (-50, 100)]
NOW = 1000.0
NAN, INF = float("nan"), float("inf")


def wx(**kw):
    base = dict(temp_c=20.0, precip_mm_h=0.0, wind_gust_kmh=10.0,
                weather_code=0, wet_ground=False, age_s=60)
    base.update(kw)
    return WeatherObservation(**base)


def att(**kw):
    base = dict(rid_broadcasting=True, part107_attested=True,
                vlos_attested=True, night_authorized=True,
                night_lighting=True, over_people_authorized=False,
                attested_t=NOW)
    base.update(kw)
    return Attestations(**base)


def ctx(**kw):
    base = dict(x=0.0, y=0.0, alt_m=0.0, battery_pct=90.0, armed=False,
                airborne=False, telemetry_t=NOW, link_ok=True,
                link_age_s=0.0, gps_ok=True, dog_x=20.0, dog_y=20.0,
                operator_x=5.0, operator_y=0.0, weather=wx(),
                attestations=att(), is_night=False, people_below=False,
                home_clear=True)
    base.update(kw)
    return DroneContext(**base)


def air_ctx(**kw):
    base = dict(x=10.0, y=0.0, alt_m=30.0, armed=True, airborne=True)
    base.update(kw)
    return ctx(**base)


def gov(adapter=None, **kw):
    kw.setdefault("geofence", FENCE)
    return DroneGovernor(adapter or MockDroneAdapter(), **kw)


class TestAdapters(unittest.TestCase):
    def test_real_dji_refuses_everything(self):
        real = RealDJIAdapter()
        for call in (real.arm, lambda: real.takeoff(10),
                     lambda: real.goto(1, 1, 10, 1), real.hover,
                     lambda: real.orbit(0, 0, 10, 5, 1), real.rth,
                     real.land, real.disarm):
            with self.assertRaises(NotImplementedError):
                call()
        st = real.state()
        self.assertEqual((st.source, st.connected, st.airborne),
                         ("real-stub", False, False))

    def test_mock_records_and_transitions(self):
        m = MockDroneAdapter()
        g = gov(m)
        d = g.submit(DroneIntent("takeoff", alt_m=30), ctx(), NOW)
        self.assertTrue(d.allowed, d.reasons)
        self.assertTrue(m.state().airborne)
        d = g.submit(DroneIntent("goto", 10, 0, 30, 99), air_ctx(), NOW)
        self.assertTrue(d.allowed, d.reasons)
        self.assertEqual(m.names(), ["Takeoff", "Goto"])
        self.assertEqual(m.commands[1][1][3], 8.0)  # speed clamped
        self.assertEqual(m.state().source, "mock")

    def test_adapter_exception_becomes_refusal_not_raise(self):
        g = gov(RealDJIAdapter())
        d = g.submit(DroneIntent("takeoff", alt_m=30), ctx(), NOW)
        self.assertFalse(d.allowed)
        self.assertIn("adapter refused", d.reasons[0])

    def test_no_dji_sdk_import_and_no_identity_fields(self):
        src = pathlib.Path("patrol_os/drone_team.py").read_text()
        imports = [l for l in src.splitlines()
                   if l.startswith(("import ", "from "))]
        self.assertFalse(any("dji" in l.lower() for l in imports),
                         imports)
        fields = {f.name for f in dataclasses.fields(AnonymousTrack)}
        self.assertFalse(fields & {"face_id", "name", "identity",
                                   "embedding", "person_id"})


class TestGovernorConfig(unittest.TestCase):
    def test_hard_caps_cannot_be_configured_up(self):
        for kw in (dict(max_alt_m=120.1), dict(max_alt_m=400),
                   dict(max_alt_m=0), dict(max_alt_m=NAN),
                   dict(max_speed_mps=15.1), dict(max_climb_mps=5.1),
                   dict(max_speed_mps=True)):
            with self.assertRaises(ValueError, msg=str(kw)):
                gov(**kw)
        self.assertEqual(gov(max_alt_m=120).max_alt_m, HARD_MAX_ALT_M)
        self.assertLess(HARD_MAX_ALT_M, 400 * 0.3048)  # below 400 ft

    def test_bad_config_raises_loud(self):
        for kw in (dict(geofence=[(0, 0), (1, 1)]),
                   dict(geofence=[(0, 0), (10, 10), (10, 0), (0, 10)]),
                   dict(geofence=[(0, 0), (NAN, 0), (1, 1)]),
                   dict(home=(500, 500)),
                   dict(home=(NAN, 0)),
                   dict(rth_pct=60),          # ordering broken
                   dict(land_now_pct=35),     # land == rth
                   dict(critical_pct=0),
                   dict(alt_floor_over_dog_m=61),  # above default max
                   dict(no_fly_over_people="yes"),
                   dict(min_sep_dog_m=-1),
                   dict(fence_margin_m=INF)):
            with self.assertRaises(ValueError, msg=str(kw)):
                gov(**kw)
        with self.assertRaises(ValueError):
            DroneGovernor(None, geofence=FENCE)


class TestTakeoffGates(unittest.TestCase):
    def test_takeoff_happy_and_altitude_caps(self):
        m = MockDroneAdapter()
        g = gov(m)
        self.assertTrue(g.submit(DroneIntent("takeoff", alt_m=60),
                                 ctx(), NOW).allowed)
        for alt in (60.1, 120, 121.92, 0, -5, NAN, INF, "30", True,
                    None):
            d = g.submit(DroneIntent("takeoff", alt_m=alt), ctx(), NOW)
            self.assertFalse(d.allowed, alt)
        self.assertEqual(m.names(), ["Takeoff"])  # only the good one
        g120 = gov(max_alt_m=120)
        self.assertTrue(g120.submit(DroneIntent("takeoff", alt_m=120),
                                    ctx(), NOW).allowed)
        self.assertFalse(g120.submit(DroneIntent("takeoff", alt_m=120.1),
                                     ctx(), NOW).allowed)

    def test_no_geofence_no_flight(self):
        g = DroneGovernor(MockDroneAdapter())  # geofence=None
        self.assertFalse(g.submit(DroneIntent("takeoff", alt_m=30),
                                  ctx(), NOW).allowed)

    def test_launch_outside_fence_or_margin(self):
        g = gov()
        for x, y in ((200, 0), (99, 0), (-49, 0)):
            d = g.submit(DroneIntent("takeoff", alt_m=30),
                         ctx(x=x, y=y, dog_x=20, dog_y=20,
                             operator_x=0, operator_y=40), NOW)
            self.assertFalse(d.allowed, (x, y))

    def test_attestation_gate_each_flag(self):
        g = gov()
        for kw in (dict(rid_broadcasting=False),
                   dict(part107_attested=False),
                   dict(vlos_attested=False),
                   dict(rid_broadcasting="yes"),   # truthy != True
                   dict(part107_attested=1),
                   dict(attested_t=None),
                   dict(attested_t=NOW - 9 * 3600),  # stale
                   dict(attested_t=NOW + 60)):       # future
            d = g.submit(DroneIntent("takeoff", alt_m=30),
                         ctx(attestations=att(**kw)), NOW)
            self.assertFalse(d.allowed, kw)
        d = g.submit(DroneIntent("takeoff", alt_m=30),
                     ctx(attestations=None), NOW)
        self.assertFalse(d.allowed)
        # Duck-typed fake attestation object also fails closed.
        d = g.submit(DroneIntent("takeoff", alt_m=30),
                     ctx(attestations=object()), NOW)
        self.assertFalse(d.allowed)

    def test_night_gate_unknown_light_is_night(self):
        g = gov()
        no_night = att(night_authorized=False, night_lighting=False)
        for is_night in (True, None, "dark"):
            d = g.submit(DroneIntent("takeoff", alt_m=30),
                         ctx(is_night=is_night,
                             attestations=no_night), NOW)
            self.assertFalse(d.allowed, is_night)
        # Lighting without authorization (and vice versa) still closed.
        for kw in (dict(night_authorized=True, night_lighting=False),
                   dict(night_authorized=False, night_lighting=True)):
            d = g.submit(DroneIntent("takeoff", alt_m=30),
                         ctx(is_night=True, attestations=att(**kw)), NOW)
            self.assertFalse(d.allowed, kw)
        self.assertTrue(g.submit(DroneIntent("takeoff", alt_m=30),
                                 ctx(is_night=True), NOW).allowed)
        # Fresh governor: the adapter above is now airborne and the
        # governor cross-checks adapter state before takeoff.
        self.assertTrue(gov().submit(DroneIntent("takeoff", alt_m=30),
                                     ctx(is_night=False,
                                         attestations=no_night),
                                     NOW).allowed)

    def test_no_fly_over_people_flag(self):
        g = gov()
        for people in (True, None, "unknown"):
            d = g.submit(DroneIntent("takeoff", alt_m=30),
                         ctx(people_below=people), NOW)
            self.assertFalse(d.allowed, people)
        # Flag off alone does not open it; attestation also required.
        g2 = gov(no_fly_over_people=False)
        self.assertFalse(g2.submit(
            DroneIntent("takeoff", alt_m=30),
            ctx(people_below=True), NOW).allowed)
        self.assertTrue(g2.submit(
            DroneIntent("takeoff", alt_m=30),
            ctx(people_below=True,
                attestations=att(over_people_authorized=True)),
            NOW).allowed)
        # Airborne over people: exit via failsafe, not the goto.
        m = MockDroneAdapter()
        d = gov(m).submit(DroneIntent("goto", 20, 0, 30),
                          air_ctx(people_below=True), NOW)
        self.assertEqual((d.action, d.failsafe), ("RTH", "rth"))

    def test_battery_takeoff_minimum(self):
        g = gov()
        for batt in (49.9, 35, 0, NAN, INF, "90", None, -5, 200):
            d = g.submit(DroneIntent("takeoff", alt_m=30),
                         ctx(battery_pct=batt), NOW)
            self.assertFalse(d.allowed, batt)
        self.assertTrue(g.submit(DroneIntent("takeoff", alt_m=30),
                                 ctx(battery_pct=50), NOW).allowed)

    def test_state_consistency(self):
        g = gov()
        self.assertFalse(g.submit(DroneIntent("takeoff", alt_m=30),
                                  air_ctx(), NOW).allowed)
        for kind in ("goto", "hover", "orbit", "rth", "land"):
            d = g.submit(DroneIntent(kind, 10, 0, 30, radius_m=5),
                         ctx(), NOW)
            self.assertFalse(d.allowed, kind)
        self.assertFalse(g.submit(DroneIntent("disarm"),
                                  air_ctx(), NOW).allowed)
        self.assertTrue(g.submit(DroneIntent("disarm"),
                                 ctx(armed=True), NOW).allowed)


class TestCapsGeofence(unittest.TestCase):
    def test_goto_speed_clamped_and_weather_derate(self):
        g = gov()
        d = g.submit(DroneIntent("goto", 20, 0, 30, speed_mps=99),
                     air_ctx(), NOW)
        self.assertEqual(d.speed_mps, 8.0)
        for bad_speed in (NAN, INF, "fast", True):
            self.assertFalse(g.submit(
                DroneIntent("goto", 20, 0, 30, speed_mps=bad_speed),
                air_ctx(), NOW).allowed, bad_speed)
        d = g.submit(DroneIntent("goto", 20, 0, 30, speed_mps=-3),
                     air_ctx(), NOW)
        self.assertEqual(d.speed_mps, 0.0)
        # Gust caution (25 km/h) derates via the weather gate scale.
        d = g.submit(DroneIntent("goto", 20, 0, 30, speed_mps=99),
                     air_ctx(weather=wx(wind_gust_kmh=25)), NOW)
        self.assertAlmostEqual(d.speed_mps, 8.0 * 0.6)
        self.assertFalse(g.submit(
            DroneIntent("goto", 20, 0, 30, climb_mps="fast"),
            air_ctx(), NOW).allowed)

    def test_goto_target_validation(self):
        g = gov()
        for intent in (DroneIntent("goto", NAN, 0, 30),
                       DroneIntent("goto", 20, INF, 30),
                       DroneIntent("goto", 20, 0, NAN),
                       DroneIntent("goto", 20, 0, 61),
                       DroneIntent("goto", 20, 0, 0),
                       DroneIntent("goto", "20", 0, 30),
                       DroneIntent("goto", 500, 0, 30),
                       DroneIntent("goto", 99, 0, 30)):  # fence margin
            self.assertFalse(g.submit(intent, air_ctx(), NOW).allowed,
                             intent)

    def test_concave_fence_segment_crossing_refused(self):
        fence = [(-50, -50), (50, -50), (50, 0), (0, 0), (0, 50),
                 (-50, 50)]
        g = DroneGovernor(MockDroneAdapter(), geofence=fence,
                          home=(-10, -10))
        c = air_ctx(x=25, y=-25, dog_x=-40, dog_y=40,
                    operator_x=-10, operator_y=-10)
        # Both endpoints inside; straight segment exits the notch.
        d = g.submit(DroneIntent("goto", -25, 25, 30), c, NOW)
        self.assertFalse(d.allowed)

    def test_orbit_ring_must_stay_in_fence_and_radius_valid(self):
        g = gov()
        self.assertTrue(g.submit(
            DroneIntent("orbit", 30, 0, 30, radius_m=12),
            air_ctx(), NOW).allowed)
        for radius in (0, -1, NAN, INF, 101, "12", None):
            self.assertFalse(g.submit(
                DroneIntent("orbit", 30, 0, 30, radius_m=radius),
                air_ctx(), NOW).allowed, radius)
        # Center inside, ring exits the fence.
        self.assertFalse(g.submit(
            DroneIntent("orbit", 95, 0, 30, radius_m=12),
            air_ctx(x=90), NOW).allowed)


class TestBatteryLinkWeather(unittest.TestCase):
    def test_airborne_battery_failsafes(self):
        m = MockDroneAdapter()
        g = gov(m)
        # At RTH threshold a new task becomes RTH (energy suffices).
        d = g.submit(DroneIntent("goto", 20, 0, 30),
                     air_ctx(battery_pct=35), NOW)
        self.assertEqual((d.action, d.failsafe), ("RTH", "rth"))
        # Too little energy for home -> land in place.
        d = g.submit(DroneIntent("goto", 20, 0, 30),
                     air_ctx(battery_pct=21), NOW)
        self.assertEqual((d.action, d.failsafe), ("Land", "land"))
        d = g.submit(DroneIntent("goto", 20, 0, 30),
                     air_ctx(battery_pct=20), NOW)
        self.assertEqual(d.action, "Land")
        # Unknown battery airborne -> land, never continue the task.
        for batt in (NAN, None, "50", INF):
            d = g.submit(DroneIntent("goto", 20, 0, 30),
                         air_ctx(battery_pct=batt), NOW)
            self.assertEqual(d.action, "Land", batt)
        self.assertNotIn("Goto", m.names())

    def test_link_loss_decision_matrix(self):
        base = dict(x=10, y=0, battery_pct=90, gps_ok=True,
                    home=(0, 0), fence=FENCE)
        self.assertEqual(decide_link_loss(**base)[0], "rth")
        for over in (dict(battery_pct=20), dict(battery_pct=NAN),
                     dict(battery_pct=None), dict(gps_ok=False),
                     dict(gps_ok=None), dict(thunder=True),
                     dict(x=NAN), dict(home=(500, 500)),
                     dict(x=90, battery_pct=30)):  # energy short
            self.assertEqual(decide_link_loss(**{**base, **over})[0],
                             "land", over)

    def test_link_loss_overrides_intent(self):
        m = MockDroneAdapter()
        g = gov(m)
        for over in (dict(link_ok=False), dict(link_ok=None),
                     dict(link_age_s=3.1), dict(link_age_s=NAN),
                     dict(link_age_s=None), dict(link_age_s=-1)):
            d = g.submit(DroneIntent("goto", 20, 0, 30),
                         air_ctx(**over), NOW)
            self.assertEqual(d.failsafe, "rth", over)
        self.assertNotIn("Goto", m.names())
        # GPS bad + link lost -> land.
        d = g.submit(DroneIntent("goto", 20, 0, 30),
                     air_ctx(link_ok=False, gps_ok=False), NOW)
        self.assertEqual(d.action, "Land")
        # On the ground, link loss blocks takeoff entirely.
        m2 = MockDroneAdapter()
        d = gov(m2).submit(DroneIntent("takeoff", alt_m=30),
                           ctx(link_ok=False), NOW)
        self.assertFalse(d.allowed)
        self.assertEqual(m2.names(), [])

    def test_weather_hold_ground_and_airborne(self):
        g = gov()
        holds = (wx(wind_gust_kmh=30), wx(wind_gust_kmh=45),
                 wx(precip_mm_h=0.5), wx(weather_code=61),
                 wx(weather_code=95), wx(weather_code=999),
                 wx(temp_c=40), wx(temp_c=0), wx(age_s=99999),
                 wx(age_s=None), wx(wind_gust_kmh=None),
                 wx(weather_code=None), wx(wet_ground=None),
                 wx(wet_ground=True), wx(temp_c=NAN), None, {},
                 "clear")
        for obs in holds:
            d = g.submit(DroneIntent("takeoff", alt_m=30),
                         ctx(weather=obs), NOW)
            self.assertFalse(d.allowed, obs)
        # Airborne weather hold -> RTH; thunder -> land now.
        d = g.submit(DroneIntent("goto", 20, 0, 30),
                     air_ctx(weather=wx(wind_gust_kmh=45)), NOW)
        self.assertEqual((d.action, d.failsafe), ("RTH", "rth"))
        d = g.submit(DroneIntent("goto", 20, 0, 30),
                     air_ctx(weather=wx(weather_code=95)), NOW)
        self.assertEqual((d.action, d.failsafe), ("Land", "land"))

    def test_drone_weather_gate_stricter_than_dog(self):
        gate = DroneWeatherGate()
        self.assertEqual(gate.decide(wx()).action, "clear")
        self.assertEqual(gate.decide(wx(wind_gust_kmh=25)).action,
                         "caution")
        self.assertEqual(gate.decide(wx(wind_gust_kmh=30)).action,
                         "hold")
        with self.assertRaises(ValueError):
            DroneWeatherGate(gust_hold_kmh=10, gust_caution_kmh=20)


class TestDeconfliction(unittest.TestCase):
    def test_min_separation_and_altitude_floor_over_dog(self):
        g = gov()
        # Target 2m from dog at 10m alt (< 15m floor): refused.
        d = g.submit(DroneIntent("goto", 22, 20, 10),
                     air_ctx(alt_m=10), NOW)
        self.assertFalse(d.allowed)
        # Same spot at 30m (above floor, not descending): allowed.
        d = g.submit(DroneIntent("goto", 22, 20, 30), air_ctx(), NOW)
        self.assertTrue(d.allowed, d.reasons)
        # Far from dog at low altitude: allowed.
        d = g.submit(DroneIntent("goto", 40, -20, 10),
                     air_ctx(alt_m=10), NOW)
        self.assertTrue(d.allowed, d.reasons)

    def test_no_descent_near_dog_even_above_floor(self):
        g = gov()
        d = g.submit(DroneIntent("goto", 25, 20, 20), air_ctx(), NOW)
        self.assertFalse(d.allowed)  # descending within 15m of dog
        d = g.submit(DroneIntent("goto", 25, 20, 30), air_ctx(), NOW)
        self.assertTrue(d.allowed, d.reasons)  # level transit ok

    def test_land_takeoff_deconfliction(self):
        g = gov()
        # Land on top of the dog / operator: refused.
        self.assertFalse(g.submit(
            DroneIntent("land"), air_ctx(x=20, y=20), NOW).allowed)
        self.assertFalse(g.submit(
            DroneIntent("land"), air_ctx(x=6, y=0), NOW).allowed)
        # People below/unknown: normal land refused.
        for people in (True, None):
            self.assertFalse(g.submit(
                DroneIntent("land"),
                air_ctx(people_below=people), NOW).allowed)
        # Critical battery: emergency land proceeds anyway.
        d = g.submit(DroneIntent("land"),
                     air_ctx(x=20, y=20, battery_pct=5,
                             people_below=True), NOW)
        self.assertTrue(d.allowed)
        # Takeoff with dog/operator too close or unknown: refused.
        for over in (dict(dog_x=3, dog_y=0), dict(operator_x=2),
                     dict(dog_x=None), dict(operator_x=None),
                     dict(dog_x=NAN)):
            self.assertFalse(g.submit(
                DroneIntent("takeoff", alt_m=30), ctx(**over),
                NOW).allowed, over)

    def test_unknown_dog_position_blocks_low_and_descending(self):
        g = gov()
        self.assertFalse(g.submit(
            DroneIntent("goto", 40, -20, 10),
            air_ctx(alt_m=10, dog_x=None, dog_y=None), NOW).allowed)
        self.assertFalse(g.submit(
            DroneIntent("goto", 40, -20, 20),
            air_ctx(dog_x=None, dog_y=None), NOW).allowed)
        # Level transit above the floor tolerates unknown dog pos.
        self.assertTrue(g.submit(
            DroneIntent("goto", 40, -20, 30),
            air_ctx(dog_x=None, dog_y=None), NOW).allowed)

    def test_emergency_land_avoids_dog_when_energy_allows(self):
        # Link lost, battery at land-now, dog under the drone, GPS ok
        # and battery above RTH? land-now(20) < rth(35): energy rule
        # lands anyway. With battery 30 (above land-now, below RTH
        # tasking) the failsafe prefers RTH over landing on the dog.
        m = MockDroneAdapter()
        d = gov(m).submit(DroneIntent("goto", 30, 0, 30),
                          air_ctx(x=20, y=20, battery_pct=30,
                                  link_ok=False), NOW)
        self.assertEqual(d.action, "RTH")


class TestAnyoneSafeAndMalformed(unittest.TestCase):
    def test_anyone_can_stop_class(self):
        g = gov()
        bad = dict(attestations=None, weather=None, is_night=True,
                   people_below=True)
        for kind in ("hold", "rth", "land"):
            c = air_ctx(**bad)
            if kind == "land":
                c.people_below = False
                c.x, c.y = 40.0, -20.0
            d = g.submit(DroneIntent(kind, source="tunnel"), c, NOW)
            self.assertTrue(d.allowed, (kind, d.reasons))

    def test_untrusted_source_cannot_fly(self):
        g = gov()
        for source in ("tunnel", "dashboard", "schedule", "", None,
                       "TEAM-PLANNER"):
            self.assertFalse(g.submit(
                DroneIntent("takeoff", alt_m=30, source=source),
                ctx(), NOW).allowed, source)
            self.assertFalse(g.submit(
                DroneIntent("goto", 20, 0, 30, source=source),
                air_ctx(), NOW).allowed, source)

    def test_malformed_clock_intent_context(self):
        m = MockDroneAdapter()
        g = gov(m)
        for now in (NAN, INF, -INF, "now", None, 1e308, True):
            self.assertFalse(g.submit(
                DroneIntent("takeoff", alt_m=30), ctx(), now).allowed,
                now)
        for intent in (DroneIntent("teleport"), DroneIntent(""),
                       DroneIntent(None), None, object()):
            self.assertFalse(g.submit(intent, ctx(), NOW).allowed)
        self.assertFalse(g.submit(DroneIntent("takeoff", alt_m=30),
                                  None, NOW).allowed)
        self.assertEqual(m.names(), [])

    def test_stale_telemetry_holds_airborne_refuses_ground(self):
        m = MockDroneAdapter()
        g = gov(m)
        for over in (dict(telemetry_t=NOW - 5), dict(telemetry_t=NOW + 5),
                     dict(telemetry_t=None), dict(x=NAN),
                     dict(alt_m=-1), dict(armed="yes")):
            d = g.submit(DroneIntent("goto", 20, 0, 30),
                         air_ctx(**over), NOW)
            self.assertEqual((d.action, d.failsafe), ("Hover", "hold"),
                             over)
            d = g.submit(DroneIntent("takeoff", alt_m=30),
                         ctx(**over), NOW)
            self.assertFalse(d.allowed, over)
        self.assertNotIn("Goto", m.names())
        self.assertNotIn("Takeoff", m.names())

    def test_rth_home_not_clear_and_gps(self):
        g = gov()
        self.assertFalse(g.submit(DroneIntent("rth"),
                                  air_ctx(home_clear=False),
                                  NOW).allowed)
        d = g.submit(DroneIntent("rth"), air_ctx(gps_ok=False), NOW)
        self.assertEqual(d.action, "Land")  # cannot navigate home

    def test_alerts_bounded(self):
        g = gov()
        for _ in range(300):
            g.submit(DroneIntent("takeoff", alt_m=999), ctx(), NOW)
        self.assertLessEqual(len(g.alerts), 200)


class TestTrackStore(unittest.TestCase):
    def test_update_handoff_decay_expiry(self):
        store = TrackStore()
        track = store.update(10, 5, 0.9, "drone", NOW)
        self.assertRegex(track.track_id, r"^trk-[0-9a-f]{12}$")
        handed, _ = store.handoff(track.track_id, "dog", NOW + 5)
        self.assertEqual(handed.source, "dog")
        self.assertLess(handed.confidence, 0.9)  # decayed
        # Handoff does not reset the clock: still expires from update.
        handed2, reasons = store.handoff(track.track_id, "drone",
                                         NOW + 31)
        self.assertIsNone(handed2)
        self.assertEqual(len(store), 0)  # pruned on read

    def test_weak_track_handoff_refused(self):
        store = TrackStore(min_confidence=0.5)
        track = store.update(0, 0, 0.55, "dog", NOW)
        handed, _ = store.handoff(track.track_id, "drone", NOW + 10)
        self.assertIsNone(handed)  # decayed below floor

    def test_identity_and_bad_ids_rejected(self):
        store = TrackStore()
        for kw in (dict(face_id="abc"), dict(name="Jane"),
                   dict(embedding=[0.1]), dict(person_id=7)):
            with self.assertRaises(ValueError):
                store.update(0, 0, 0.9, "drone", NOW, **kw)
        for bad_id in ("Jane Doe", "jane@example.com", "trk-",
                       "person-1", 42, ""):
            self.assertIsNone(store.update(0, 0, 0.9, "drone", NOW,
                                           track_id=bad_id), bad_id)
        self.assertEqual(len(store), 0)

    def test_malformed_updates_and_bound(self):
        store = TrackStore(max_tracks=2)
        for args in ((NAN, 0, 0.9, "drone", NOW),
                     (0, 0, 0, "drone", NOW),
                     (0, 0, 1.5, "drone", NOW),
                     (0, 0, NAN, "drone", NOW),
                     (0, 0, 0.9, "cat", NOW),
                     (0, 0, 0.9, "drone", NAN),
                     (0, 0, True, "drone", NOW)):
            self.assertIsNone(store.update(*args), args)
        self.assertIsNotNone(store.update(0, 0, 0.9, "dog", NOW))
        self.assertIsNotNone(store.update(1, 1, 0.9, "dog", NOW))
        self.assertIsNone(store.update(2, 2, 0.9, "dog", NOW))
        self.assertIsNone(store.get("trk-nope1234", NOW))
        self.assertIsNone(store.handoff("trk-nope1234", "dog", NOW)[0])
        self.assertIsNone(store.handoff("x", "cat", NOW)[0])


class TestTeamPlanner(unittest.TestCase):
    def planner(self, **kw):
        kw.setdefault("geofence", FENCE)
        return TeamPlanner(**kw)

    def test_scout_ahead_leads_route_with_orbits(self):
        plan = self.planner().scout_ahead([(10, 0), (40, 0)], (0, 0),
                                          operator_pos=(0, 10))
        self.assertTrue(plan.feasible, plan.reasons)
        kinds = [t.kind for t in plan.drone_tasks]
        self.assertEqual(kinds, ["scout", "orbit", "scout", "orbit"])
        scout1, orbit1 = plan.drone_tasks[0], plan.drone_tasks[1]
        self.assertEqual(scout1.x, 30.0)   # waypoint + 20m lead
        self.assertEqual(orbit1.x, 10.0)   # orbit over the waypoint
        self.assertTrue(all(t.alt_m == 30 for t in plan.drone_tasks))
        self.assertTrue(all(t.speed_mps <= 8 for t in plan.drone_tasks))
        self.assertIn("SIM", plan.source)

    def test_scout_malformed_and_out_of_fence(self):
        p = self.planner()
        for route, dog in (([], (0, 0)), ([(NAN, 0)], (0, 0)),
                           ([(10, 0)], (NAN, 0)), (None, (0, 0)),
                           ([("a", 0)], (0, 0))):
            plan = p.scout_ahead(route, dog)
            self.assertFalse(plan.feasible)
            self.assertEqual(plan.drone_tasks, [])
        plan = p.scout_ahead([(200, 0)], (0, 0))
        self.assertFalse(plan.feasible)

    def test_planner_caps_clamped_dog_caps_unchanged(self):
        p = self.planner(dog_speed_mps=9, drone_speed_mps=99)
        self.assertEqual(p.dog_speed, MAX_SPEED)
        self.assertEqual((MAX_SPEED, MAX_TURN), (0.6, 0.8))
        self.assertEqual(p.dog_turn_cap, 0.8)
        self.assertLessEqual(p.drone_speed, 15)
        for kw in (dict(max_alt_m=121), dict(scout_alt_m=61),
                    dict(scout_offset_m=-1), dict(min_confidence=0),
                    dict(dog_speed_mps=NAN)):
            with self.assertRaises(ValueError, msg=str(kw)):
                self.planner(**kw)

    def test_planner_deconfliction_raises_to_floor(self):
        p = self.planner(scout_alt_m=10)
        plan = p.scout_ahead([(5, 0), (40, 0)], (0, 0),
                             operator_pos=(0, 30))
        orbit1 = [t for t in plan.drone_tasks if t.kind == "orbit"][0]
        self.assertEqual(orbit1.alt_m, 15.0)  # floor over dog
        hover = p.hover_point((3, 0), alt_m=10, dog_pos=(0, 0))
        self.assertEqual(hover.alt_m, 15.0)
        self.assertIsNone(p.hover_point((500, 0)))
        self.assertIsNone(p.hover_point((NAN, 0)))

    def test_orbit_points_ring(self):
        p = self.planner()
        pts = p.orbit_points((30, 0), radius_m=12, n=8)
        self.assertEqual(len(pts), 8)
        for x, y, alt in pts:
            self.assertAlmostEqual(math.hypot(x - 30, y), 12, places=6)
        self.assertEqual(p.orbit_points((95, 0), radius_m=12), [])
        self.assertEqual(p.orbit_points((NAN, 0)), [])
        self.assertEqual(p.orbit_points((30, 0), n=2), [])
        self.assertEqual(p.orbit_points((30, 0), alt_m=999), [])

    def test_drone_detection_dispatches_dog_ground_confirm(self):
        p = self.planner()
        plan = p.on_drone_detection(
            {"x": 30, "y": 0, "confidence": 0.9, "t": NOW},
            (0, 0), NOW, operator_pos=(0, 10))
        self.assertTrue(plan.feasible, plan.reasons)
        dog = plan.dog_tasks[0]
        self.assertEqual(dog.kind, "ground_confirm")
        self.assertEqual((dog.x, dog.y), (22.0, 0.0))  # 8m standoff
        self.assertLessEqual(dog.speed_mps, MAX_SPEED)
        self.assertRegex(dog.track_id, r"^trk-")
        self.assertEqual(plan.drone_tasks[0].kind, "orbit")
        # Track handed to the dog side.
        self.assertEqual(p.tracks.get(dog.track_id, NOW).source, "dog")

    def test_weak_stale_or_identity_detection_no_dispatch(self):
        p = self.planner()
        plan = p.on_drone_detection(
            {"x": 30, "y": 0, "confidence": 0.4, "t": NOW}, (0, 0), NOW)
        self.assertEqual(plan.dog_tasks[0].kind, "hold")
        for det in ({"x": 30, "y": 0, "confidence": 0.9, "t": NOW - 60},
                    {"x": NAN, "y": 0, "confidence": 0.9, "t": NOW},
                    {"x": 30, "y": 0, "confidence": NAN, "t": NOW},
                    {"x": 30, "y": 0, "confidence": 0.9, "t": NOW,
                     "face_id": "abc"},
                    {"x": 30, "y": 0, "confidence": 0.9, "t": NOW,
                     "name": "Jane"},
                    None, "person"):
            plan = p.on_drone_detection(det, (0, 0), NOW)
            self.assertFalse(plan.feasible, det)
            self.assertFalse(any(t.kind == "ground_confirm"
                                 for t in plan.dog_tasks), det)

    def test_dog_alert_retasks_drone(self):
        p = self.planner()
        plan = p.on_dog_alert(
            {"x": 25, "y": 5, "confidence": 0.85, "t": NOW},
            (10, 5), NOW, operator_pos=(0, 0))
        self.assertTrue(plan.feasible, plan.reasons)
        self.assertEqual(plan.drone_tasks[0].kind, "retask_orbit")
        self.assertEqual(plan.dog_tasks[0].kind, "hold")
        self.assertEqual(plan.drone_tasks[0].intent().kind, "orbit")
        weak = p.on_dog_alert(
            {"x": 25, "y": 5, "confidence": 0.3, "t": NOW},
            (10, 5), NOW)
        self.assertFalse(weak.feasible)
        self.assertEqual(weak.drone_tasks, [])

    def test_failsafe_plan(self):
        p = self.planner()
        plan = p.failsafe_plan(10, 0, 90, True, dog_pos=(5, 5))
        self.assertEqual(plan.drone_tasks[0].kind, "rth")
        self.assertEqual(plan.dog_tasks[0].kind, "hold")
        plan = p.failsafe_plan(10, 0, 10, True, dog_pos=(5, 5))
        self.assertEqual(plan.drone_tasks[0].kind, "land")
        plan = p.failsafe_plan(NAN, 0, NAN, None)
        self.assertEqual(plan.drone_tasks[0].kind, "land")


class TestIntegration(unittest.TestCase):
    def test_planner_task_through_governor_sole_egress(self):
        m = MockDroneAdapter()
        p = TeamPlanner(geofence=FENCE)
        self.assertFalse(hasattr(p, "adapter"))  # planner: no egress
        plan = p.scout_ahead([(10, 0), (40, 0)], (0, 0),
                             operator_pos=(0, 10))
        self.assertEqual(m.names(), [])  # planning moved nothing
        g = gov(m)
        d = g.submit(plan.drone_tasks[0].intent(),
                     air_ctx(dog_x=0, dog_y=0, operator_x=0,
                             operator_y=10), NOW)
        self.assertTrue(d.allowed, d.reasons)
        self.assertEqual(m.names(), ["Goto"])
        # Same task with attestation gate closed: governor refuses.
        d = g.submit(plan.drone_tasks[0].intent(),
                     air_ctx(attestations=None), NOW)
        self.assertFalse(d.allowed)

    def test_full_team_sequence_sim(self):
        m = MockDroneAdapter()
        g = gov(m)
        p = TeamPlanner(geofence=FENCE)
        self.assertTrue(g.submit(DroneIntent("takeoff", alt_m=30),
                                 ctx(), NOW).allowed)
        det = p.on_drone_detection(
            {"x": 30, "y": 0, "confidence": 0.95, "t": NOW},
            (0, 0), NOW, operator_pos=(5, 0))
        orbit = det.drone_tasks[0]
        d = g.submit(orbit.intent(),
                     air_ctx(dog_x=0, dog_y=0), NOW)
        self.assertTrue(d.allowed, d.reasons)
        self.assertLessEqual(det.dog_tasks[0].speed_mps, 0.6)
        d = g.submit(DroneIntent("rth", source="operator"),
                     air_ctx(), NOW)
        self.assertTrue(d.allowed)
        self.assertEqual(m.names(), ["Takeoff", "Orbit", "RTH"])


class TestAdversarialExtras(unittest.TestCase):
    def test_huge_int_and_float_subclass_fail_closed(self):
        class EvilFloat(float):
            pass
        g = gov()
        for intent in (DroneIntent("goto", 10 ** 400, 0, 30),
                       DroneIntent("goto", EvilFloat(20), 0, 30),
                       DroneIntent("takeoff", alt_m=10 ** 400)):
            c = air_ctx() if intent.kind == "goto" else ctx()
            self.assertFalse(g.submit(intent, c, NOW).allowed, intent)
        self.assertFalse(g.submit(DroneIntent("takeoff", alt_m=30),
                                  ctx(battery_pct=10 ** 400),
                                  NOW).allowed)

    def test_climb_cap_and_current_altitude_above_max(self):
        g = gov()
        self.assertFalse(g.submit(
            DroneIntent("goto", 20, 0, 30, climb_mps=99),
            air_ctx(), NOW).allowed)
        self.assertTrue(g.submit(
            DroneIntent("goto", 20, 0, 30, climb_mps=3),
            air_ctx(), NOW).allowed)
        for kind in ("goto", "hover", "orbit"):
            self.assertFalse(g.submit(
                DroneIntent(kind, 20, 0, 30, radius_m=5),
                air_ctx(alt_m=200), NOW).allowed, kind)
        # Anyone-safe exits still work from above the cap.
        self.assertTrue(g.submit(DroneIntent("rth"),
                                 air_ctx(alt_m=200), NOW).allowed)

    def test_duck_typed_context_and_exact_bool_flags(self):
        g = gov()
        self.assertFalse(g.submit(DroneIntent("takeoff", alt_m=30),
                                  object(), NOW).allowed)
        self.assertFalse(g.submit(DroneIntent("land"), object(),
                                  NOW).allowed)
        # 1/0 are not True/False for link/gps/night/people flags.
        d = g.submit(DroneIntent("goto", 20, 0, 30),
                     air_ctx(link_ok=1), NOW)
        self.assertEqual(d.failsafe, "rth")
        self.assertFalse(g.submit(
            DroneIntent("takeoff", alt_m=30),
            ctx(is_night=0, attestations=att(
                night_authorized=False, night_lighting=False)),
            NOW).allowed)
        self.assertFalse(g.submit(
            DroneIntent("takeoff", alt_m=30),
            ctx(people_below=0), NOW).allowed)

    def test_link_loss_home_not_clear_lands_in_place(self):
        d = gov().submit(DroneIntent("goto", 20, 0, 30),
                         air_ctx(link_ok=False, home_clear=False),
                         NOW)
        self.assertEqual(d.action, "Land")

    def test_track_direct_construction_cannot_bypass(self):
        for kw in (dict(track_id="Jane Doe"), dict(track_id="trk-ab"),
                    dict(confidence=2), dict(source="cat"),
                    dict(x=NAN)):
            base = dict(track_id="trk-abcdef12", x=0, y=0,
                        confidence=0.9, source="dog", updated_t=NOW)
            base.update(kw)
            with self.assertRaises(ValueError, msg=str(kw)):
                AnonymousTrack(**base)
        store = TrackStore()
        track = store.update(0, 0, 0.9, "dog", NOW - 100)  # backdated
        self.assertIsNone(store.handoff(track.track_id, "drone",
                                        NOW)[0])

    def test_planner_zero_length_leg_and_bad_track_id(self):
        p = TeamPlanner(geofence=FENCE)
        plan = p.scout_ahead([(10, 0), (10, 0), (40, 0)], (0, 0),
                             operator_pos=(0, 10))
        self.assertTrue(plan.feasible, plan.reasons)
        plan = p.on_drone_detection(
            {"x": 30, "y": 0, "confidence": 0.9, "t": NOW,
             "track_id": "Jane Doe"}, (0, 0), NOW)
        self.assertFalse(plan.feasible)
        self.assertEqual(plan.dog_tasks, [])
        plan = p.on_dog_alert(
            {"x": 25, "y": 5, "confidence": 0.9, "t": NOW},
            (10, 5), NOW, operator_pos=(NAN, 0))
        self.assertFalse(plan.feasible)

    def test_boundary_values(self):
        g = gov()
        # Telemetry exactly at stale limit is fresh; link age exactly
        # at limit is not lost; attestation exactly at TTL is fresh.
        c = ctx(telemetry_t=NOW - 1.0, link_age_s=3.0,
                attestations=att(attested_t=NOW - 8 * 3600))
        self.assertTrue(g.submit(DroneIntent("takeoff", alt_m=30),
                                 c, NOW).allowed)
        self.assertFalse(g.submit(
            DroneIntent("takeoff", alt_m=30),
            ctx(telemetry_t=NOW - 1.01), NOW).allowed)


if __name__ == "__main__":
    unittest.main()

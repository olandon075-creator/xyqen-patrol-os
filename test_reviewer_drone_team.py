"""Adversarial reviewer: drone team SIM (2026-12-21).

Tests encode the invariants claimed in patrol_os/drone_team.py,
docs/DRONE-TEAM.md, docs/CLAIMS.md ("governor sole egress, 120m hard
cap, attestation gates fail-closed, RealDJIAdapter refuses,
anonymous handoff expiry, deconfliction") and the dashboard panel.
A FAILING test here is a reproduced break, not a flaky test.
SIM/MOCK only; nothing here authorizes real flight.
"""
import math
import pathlib
import re
import unittest

from patrol_os.drone_team import (
    DEFAULT_MAX_ALT_M, DEFAULT_MAX_SPEED_MPS, LINK_LOSS_S,
    Attestations, DroneContext, DroneGovernor, DroneIntent,
    MockDroneAdapter, RealDJIAdapter, TeamPlanner, TrackStore,
    decide_link_loss)
from patrol_os.planner import WeatherDecision, WeatherObservation

ROOT = pathlib.Path(__file__).parent
FENCE = [(-50, -50), (100, -50), (100, 100), (-50, 100)]
NOW = 1000.0
NAN = float("nan")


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


def air(**kw):
    base = dict(x=10.0, y=0.0, alt_m=30.0, armed=True, airborne=True)
    base.update(kw)
    return ctx(**base)


def gov(adapter=None, **kw):
    kw.setdefault("geofence", FENCE)
    return DroneGovernor(adapter or MockDroneAdapter(), **kw)


class TestHeldPins(unittest.TestCase):
    """Things that held under attack (regression pins)."""

    def test_real_adapter_refuses_and_nan_fails_closed(self):
        real = RealDJIAdapter()
        for call in (real.arm, lambda: real.takeoff(10),
                     lambda: real.goto(1, 1, 10, 1), real.hover,
                     lambda: real.orbit(0, 0, 10, 5, 1), real.rth,
                     real.land, real.disarm):
            with self.assertRaises(NotImplementedError):
                call()
        m = MockDroneAdapter()
        g = gov(m)
        for intent, c in (
                (DroneIntent("takeoff", alt_m=NAN), ctx()),
                (DroneIntent("goto", NAN, 0, 30), air()),
                (DroneIntent("goto", 20, 0, 30, speed_mps=NAN), air()),
                (DroneIntent("takeoff", alt_m=30),
                 ctx(attestations=att(vlos_attested=False))),
                (DroneIntent("takeoff", alt_m=30),
                 ctx(is_night=True, attestations=att(
                     night_authorized=False, night_lighting=False))),
                (DroneIntent("takeoff", alt_m=30),
                 ctx(people_below=None))):
            self.assertFalse(g.submit(intent, c, NOW).allowed, intent)
        self.assertEqual(m.names(), [])


class TestDeconflictionPathNotJustTarget(unittest.TestCase):
    def test_goto_segment_over_dog_at_low_alt_refused(self):
        # Endpoints are 20m from the dog; the segment passes over it
        # at 10m (< 15m floor). Only the target is deconflicted today.
        m = MockDroneAdapter()
        d = gov(m).submit(DroneIntent("goto", 40, 20, 10),
                          air(x=0, y=20, alt_m=10), NOW)
        self.assertFalse(d.allowed, d)
        self.assertEqual(m.names(), [])

    def test_goto_segment_over_operator_at_low_alt_refused(self):
        m = MockDroneAdapter()
        d = gov(m).submit(
            DroneIntent("goto", 40, 0, 5),
            air(x=-20, y=0, alt_m=5, operator_x=10, operator_y=0), NOW)
        self.assertFalse(d.allowed, d)

    def test_descending_segment_over_dog_refused(self):
        # Descends 30->16m straight over the dog; target is 40m away.
        m = MockDroneAdapter()
        d = gov(m).submit(DroneIntent("goto", 60, 20, 16),
                          air(x=0, y=20, alt_m=30), NOW)
        self.assertFalse(d.allowed, d)

    def test_orbit_ring_between_samples_over_dog_refused(self):
        # Dog sits ON the r=100 ring midway between the 16 sampled
        # ring points (nearest sample ~19.6m away); alt 10m < floor.
        big = [(-200, -200), (200, -200), (200, 200), (-200, 200)]
        a = math.radians(11.25)
        dog = (100 * math.cos(a), 100 * math.sin(a))
        m = MockDroneAdapter()
        d = DroneGovernor(m, geofence=big).submit(
            DroneIntent("orbit", 0, 0, 10, radius_m=100),
            air(x=0, y=0, alt_m=10, dog_x=dog[0], dog_y=dog[1],
                operator_x=-150, operator_y=-150), NOW)
        self.assertFalse(d.allowed, d)

    def test_hover_over_dog_low_is_not_plain_hover(self):
        m = MockDroneAdapter()
        d = gov(m).submit(DroneIntent("hover"),
                          air(x=20, y=20, alt_m=2), NOW)
        self.assertNotEqual(d.action, "Hover", d)

    def test_rth_home_occupied_or_unknown_not_plain_rth(self):
        # home_clear=None (unknown) and dog+operator standing on home
        # are both ignored by normal RTH today.
        for over in (dict(home_clear=None),
                     dict(dog_x=0, dog_y=0, operator_x=0, operator_y=0),
                     dict(people_below=True)):
            m = MockDroneAdapter()
            d = gov(m).submit(DroneIntent("rth"), air(**over), NOW)
            self.assertNotEqual(d.action, "RTH", (over, d))

    def test_link_loss_failsafe_rth_into_occupied_home(self):
        m = MockDroneAdapter()
        d = gov(m).submit(
            DroneIntent("goto", 20, 0, 30),
            air(link_ok=False, dog_x=0, dog_y=0,
                operator_x=0, operator_y=0), NOW)
        self.assertNotEqual(d.action, "RTH", d)

    def test_goto_recovery_back_inside_fence_allowed(self):
        # Drifted outside the fence: a goto back inside is refused
        # because the *current* point fails the segment check.
        m = MockDroneAdapter()
        d = gov(m).submit(DroneIntent("goto", 0, 0, 30),
                          air(x=500, y=0), NOW)
        self.assertTrue(d.allowed, d)


class TestFailsafePrecedence(unittest.TestCase):
    def test_stale_telemetry_does_not_mask_link_and_battery(self):
        # Authority order claims failsafe first; stale telemetry
        # short-circuits to Hover even with link lost + battery 5%.
        m = MockDroneAdapter()
        d = gov(m).submit(
            DroneIntent("goto", 20, 0, 30),
            air(telemetry_t=NOW - 10, link_ok=False, battery_pct=5),
            NOW)
        self.assertIn(d.action, ("RTH", "Land"), d)

    def test_link_lost_explicit_land_on_dog_gets_alternate(self):
        # Link lost + land requested on the dog: refused, and NO
        # failsafe command is issued at all.
        m = MockDroneAdapter()
        d = gov(m).submit(DroneIntent("land"),
                          air(x=20, y=20, link_ok=False), NOW)
        self.assertTrue(d.allowed, d)
        self.assertIn(d.action, ("RTH", "Land"), d)

    def test_link_lost_explicit_rth_home_not_clear_gets_alternate(self):
        m = MockDroneAdapter()
        d = gov(m).submit(DroneIntent("rth"),
                          air(link_ok=False, home_clear=False), NOW)
        self.assertTrue(d.allowed, d)
        self.assertIn(d.action, ("RTH", "Land"), d)

    def test_thunder_does_not_transit_home_over_people(self):
        # decide_link_loss says thunder = "land now, do not transit";
        # the deconfliction override turns it back into an RTH transit
        # when people are below and battery > RTH threshold.
        m = MockDroneAdapter()
        d = gov(m).submit(
            DroneIntent("goto", 30, 0, 30),
            air(people_below=True, weather=wx(weather_code=95)), NOW)
        self.assertEqual(d.action, "Land", d)

    def test_gate_closing_airborne_issues_hold_or_failsafe(self):
        # Attestation expiry / nightfall mid-flight: goto is refused
        # and nothing is commanded (previous motion just continues).
        for over in (dict(attestations=att(attested_t=NOW - 9 * 3600)),
                     dict(is_night=True, attestations=att(
                         night_authorized=False, night_lighting=False))):
            m = MockDroneAdapter()
            d = gov(m).submit(DroneIntent("goto", 20, 0, 30),
                              air(**over), NOW)
            self.assertIn(d.action, ("Hover", "RTH", "Land"), d)
            self.assertTrue(m.names(), over)

    def test_weather_hold_airborne_hover_gets_failsafe(self):
        # kind=hover is exempt from the airborne weather failsafe:
        # thunder/gust hold is a bare refusal, no command.
        for obs in (wx(weather_code=95), wx(wind_gust_kmh=45)):
            m = MockDroneAdapter()
            d = gov(m).submit(DroneIntent("hover"),
                              air(weather=obs), NOW)
            self.assertIn(d.action, ("RTH", "Land"), d)

    def test_explicit_rth_checks_energy_like_link_loss(self):
        # Battery 21%, 90m home: decide_link_loss lands (need ~33.5%);
        # an explicit RTH request is waved through.
        m = MockDroneAdapter()
        d = gov(m).submit(DroneIntent("rth"),
                          air(x=90, battery_pct=21), NOW)
        self.assertEqual(d.action, "Land", d)


class TestCapsTrajectoryAndRange(unittest.TestCase):
    def test_climb_cap_applies_to_commanded_altitude_change(self):
        # climb_mps omitted or 0 with a 1m -> 60m goto: allowed, and
        # the mock teleports. The climb cap only validates the field.
        for climb in (None, 0.0):
            m = MockDroneAdapter()
            d = gov(m).submit(
                DroneIntent("goto", 10, 0, 60, speed_mps=0,
                            climb_mps=climb),
                air(x=10, y=0, alt_m=1), NOW)
            self.assertFalse(d.allowed, (climb, d))

    def test_zero_speed_goto_does_not_teleport(self):
        m = MockDroneAdapter()
        d = gov(m).submit(DroneIntent("goto", 40, 0, 30, speed_mps=0),
                          air(), NOW)
        self.assertFalse(d.allowed, d)
        self.assertNotEqual((m.state().x, m.state().y), (40.0, 0.0))

    def test_vlos_gate_bounds_operator_distance(self):
        # VLOS is a boolean only: 10 km from the operator inside a
        # huge fence is allowed. No range/visibility check exists.
        big = [(-20000, -20000), (20000, -20000),
               (20000, 20000), (-20000, 20000)]
        m = MockDroneAdapter()
        d = DroneGovernor(m, geofence=big).submit(
            DroneIntent("goto", 10000, 0, 30),
            air(operator_x=0, operator_y=0, dog_x=0, dog_y=100), NOW)
        self.assertFalse(d.allowed, d)

    def test_hard_cap_survives_config_mutation(self):
        # "never configurable up" holds only at construction; the
        # public attributes can be raised afterwards.
        g = gov()
        g.max_alt_m = 10000.0
        d = g.submit(DroneIntent("takeoff", alt_m=500), ctx(), NOW)
        self.assertFalse(d.allowed, d)


class TestAdapterEgress(unittest.TestCase):
    def test_adapter_error_return_is_not_success(self):
        class ErrAdapter(MockDroneAdapter):
            def goto(self, *a):
                return -1
            def takeoff(self, *a):
                return False
        for intent, c in ((DroneIntent("goto", 20, 0, 30), air()),
                          (DroneIntent("takeoff", alt_m=30), ctx())):
            d = gov(ErrAdapter()).submit(intent, c, NOW)
            self.assertFalse(d.allowed, d)

    def test_governor_cross_checks_adapter_state(self):
        # Context says grounded/link-ok; the adapter says airborne at
        # (500,500) / disconnected. Governor never reads state().
        m = MockDroneAdapter()
        m.teleport(500, 500, 50, airborne=True)
        d = gov(m).submit(DroneIntent("takeoff", alt_m=30), ctx(), NOW)
        self.assertFalse(d.allowed, d)
        m2 = MockDroneAdapter()
        m2.set_connected(False)
        d = gov(m2).submit(DroneIntent("takeoff", alt_m=30), ctx(), NOW)
        self.assertFalse(d.allowed, d)


class TestMalformedNeverCrashes(unittest.TestCase):
    def test_decide_link_loss_malformed_home_and_fence(self):
        for home, fence in (((0,), FENCE), (5, FENCE),
                            ((0, 0), "fence")):
            action, _ = decide_link_loss(10, 0, 90, True, home, fence)
            self.assertEqual(action, "land", (home, fence))

    def test_governor_malformed_home_raises_value_error(self):
        for home in ((0,), 5):
            with self.assertRaises(ValueError, msg=repr(home)):
                gov(home=home)

    def test_raising_context_property_fails_closed(self):
        class EvilCtx:
            @property
            def airborne(self):
                raise RuntimeError("boom")
        d = gov().submit(DroneIntent("takeoff", alt_m=30),
                         EvilCtx(), NOW)
        self.assertFalse(d.allowed, d)

    def test_unknown_weather_action_fails_closed(self):
        class BananaGate:
            def decide(self, obs):
                return WeatherDecision("banana", 1.0, ())
        m = MockDroneAdapter()
        d = gov(m, weather_gate=BananaGate()).submit(
            DroneIntent("goto", 20, 0, 30), air(weather=None), NOW)
        self.assertFalse(d.allowed, d)


class TestPlannerAndHandoff(unittest.TestCase):
    def test_scout_plan_orbit_ring_exiting_fence_infeasible(self):
        # Orbit center inside, ring exits the fence: plan says
        # feasible; only the governor would refuse the orbit leg.
        plan = TeamPlanner(geofence=FENCE).scout_ahead(
            [(95, 0)], (0, 0), operator_pos=(0, 40))
        self.assertFalse(plan.feasible, plan)

    def test_scout_plan_concave_segment_infeasible(self):
        fence = [(-50, -50), (50, -50), (50, 0), (0, 0),
                 (0, 50), (-50, 50)]
        plan = TeamPlanner(geofence=fence).scout_ahead(
            [(25, -25), (-25, 25)], (25, -40),
            operator_pos=(-40, -40))
        self.assertFalse(plan.feasible, plan)

    def test_identity_synonym_fields_rejected(self):
        # Exact keys (face_id/name/embedding) are rejected; synonyms
        # are silently ignored and the dog is dispatched.
        p = TeamPlanner(geofence=FENCE)
        for extra in (dict(face_embedding=[0.1]), dict(gait_id="x"),
                      dict(person_name="Jane")):
            det = dict(x=30, y=0, confidence=0.9, t=NOW, **extra)
            plan = p.on_drone_detection(det, (0, 0), NOW)
            self.assertFalse(any(t.kind == "ground_confirm"
                                 for t in plan.dog_tasks), extra)

    def test_zero_standoff_never_dispatches_dog_onto_person(self):
        try:
            p = TeamPlanner(geofence=FENCE, dog_standoff_m=0)
        except ValueError:
            return
        plan = p.on_drone_detection(
            dict(x=30, y=0, confidence=0.9, t=NOW), (0, 0), NOW)
        for t in plan.dog_tasks:
            self.assertNotEqual((t.x, t.y), (30.0, 0.0), t)

    def test_handoff_ttl_cannot_be_configured_to_forever(self):
        try:
            store = TrackStore(ttl_s=10 ** 12)
        except ValueError:
            return
        track = store.update(0, 0, 0.9, "dog", NOW)
        handed, _ = store.handoff(track.track_id, "drone",
                                  NOW + 365 * 86400)
        self.assertIsNone(handed)

    def test_handoff_ping_pong_does_not_double_decay(self):
        # Same instant, handed back: decay is applied twice because
        # the decayed confidence is stored with the original clock.
        store = TrackStore()
        track = store.update(0, 0, 1.0, "drone", NOW)
        handed, _ = store.handoff(track.track_id, "dog", NOW + 10)
        self.assertIsNotNone(handed)
        back, reasons = store.handoff(track.track_id, "drone", NOW + 10)
        self.assertIsNotNone(back, reasons)


class TestDashboardAndDocsClaims(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dash = (ROOT / "dashboard/index.html").read_text()
        cls.doc = (ROOT / "docs/DRONE-TEAM.md").read_text()

    def test_dashboard_limits_match_governor_defaults(self):
        # Panel/docs say 30m / 5m/s / link-loss 5s; code defaults
        # are 60m / 8m/s / 3s. One of them is the claimed envelope.
        self.assertIn(f"{DEFAULT_MAX_ALT_M:.0f} m AGL", self.dash)
        self.assertIn(f"{DEFAULT_MAX_SPEED_MPS:.0f} m/s", self.dash)
        self.assertIn(f"after {LINK_LOSS_S:.0f} s", self.dash)

    def test_dashboard_scout_speed_matches_its_own_motion(self):
        # Scout rectangle perimeter is 104m per 10s lap = 10.4 m/s,
        # above the panel's own 5 m/s cap; displayed speed is 4.2.
        per = [int(v) for v in
               re.search(r"per=\[([\d,]+)\]", self.dash).group(1)
               .split(",")]
        lap_s = 10.0
        shown = float(re.search(r"alt=18;speed=([\d.]+)",
                                self.dash).group(1))
        self.assertAlmostEqual(sum(per) / lap_s, shown, delta=0.5)
        self.assertLessEqual(sum(per) / lap_s, 5.0)

    def test_docs_not_stale_about_governor_and_regs(self):
        # Integration filled model/regs, but the architecture text
        # still describes the governor as future work and the regs
        # section as unfilled (and test_lane_d_drone_team is red).
        self.assertNotIn("regulations section below once filled",
                         self.doc)
        self.assertNotIn("the drone\n  needs the same treatment",
                         self.doc)


if __name__ == "__main__":
    unittest.main()

"""Cycle-1 hourly hardening: legacy patrol_air/perception/follower.

Mock only. Pins: --live/WebRTC refusal (D-001 sole egress), NaN caps,
vector speed cap, dead-man before stand/trick, route validation,
stale perception = stop (never clear), follower NaN stop.
"""
import math
import os
import tempfile
import time
import unittest

from patrol_air import (DeadMan, MockRobot, Patrol, WebRTCRobot, cap,
                        cap_velocity, validate_route)
from perception import LivePerception, MockPerception, front_sector_min_range
from patrol_os.follower import RouteFollower, SimOdometry
from patrol_os.port import Pose

NAN, INF = float("nan"), float("inf")


class TestLiveRefusal(unittest.TestCase):
    def test_webrtc_robot_refuses(self):
        with self.assertRaises(NotImplementedError):
            WebRTCRobot()


class TestCaps(unittest.TestCase):
    def test_nan_cap_is_zero_not_full(self):
        self.assertEqual(cap(NAN, 0.6), 0.0)
        self.assertEqual(cap(INF, 0.6), 0.0)
        self.assertEqual(cap("fast", 0.6), 0.0)
        self.assertEqual(cap(True, 0.6), 0.0)

    def test_diagonal_vector_capped(self):
        vx, vy, vyaw = cap_velocity(9, 9, 9)
        self.assertLessEqual(math.hypot(vx, vy), 0.6 + 1e-9)
        self.assertEqual(vyaw, 0.8)
        r = MockRobot(); r.move(9, 9, 9)
        mv = r.commands[-1][1]
        self.assertLessEqual(math.hypot(mv[0], mv[1]), 0.6 + 1e-9)


class TestDeadMan(unittest.TestCase):
    def test_future_mtime_never_passes(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            path = f.name
        try:
            future = time.time() + 86400
            os.utime(path, (future, future))
            self.assertFalse(DeadMan(path).ok())
            now = time.time(); os.utime(path, (now, now))
            self.assertTrue(DeadMan(path).ok())
            old = now - 5; os.utime(path, (old, old))
            self.assertFalse(DeadMan(path).ok())
        finally:
            os.unlink(path)

    def test_no_stand_or_trick_with_deadman_released(self):
        for route in (
            {"waypoints": [{"action": "forward", "distance_m": 1}]},
            {"start_stand": False,
             "waypoints": [{"action": "trick", "name": "hello"}]},
            {"start_stand": False,
             "waypoints": [{"action": "stand"}]},
        ):
            robot = MockRobot()
            dm = DeadMan(); dm.held = False
            p = Patrol(robot, MockPerception(), deadman=dm, fast=True)
            self.assertEqual(p.run(route), "ESTOP")
            self.assertNotIn("StandUp", [c[0] for c in robot.commands])
            self.assertNotIn("Trick", [c[0] for c in robot.commands])

    def test_estop_attempts_every_step(self):
        class Flaky(MockRobot):
            def stop_move(self):
                raise RuntimeError("link dead")
        robot = Flaky()
        p = Patrol(robot, MockPerception(), fast=True)
        self.assertFalse(p.estop())
        names = [c[0] for c in robot.commands]
        self.assertIn("StandDown", names)  # later steps still attempted
        self.assertIn("Damp", names)


class TestRouteValidation(unittest.TestCase):
    def bad(self, route):
        with self.assertRaises(ValueError):
            validate_route(route)

    def test_nonfinite_and_negative(self):
        self.bad({"waypoints": [{"action": "forward", "distance_m": NAN}]})
        self.bad({"waypoints": [{"action": "forward", "distance_m": 1,
                                 "speed": 0}]})
        self.bad({"waypoints": [{"action": "pause", "seconds": -9999}]})
        self.bad({"waypoints": [{"action": "scan", "angle_deg": 99999}]})
        self.bad({"waypoints": [{"action": "turn", "angle_deg": 90,
                                 "rate": 0}]})
        self.bad({"loops": 999,
                  "waypoints": [{"action": "pause", "seconds": 1}]})
        self.bad({"waypoints": [{"action": "trick", "name": "backflip"}]})

    def test_loops_override_revalidated(self):
        robot = MockRobot()
        p = Patrol(robot, MockPerception(), fast=True)
        with self.assertRaises(ValueError):
            p.run({"waypoints": [{"action": "pause", "seconds": 0}]},
                  loops=999)


class TestLivePerceptionStale(unittest.TestCase):
    def test_never_fed_is_unknown_not_clear(self):
        seen = LivePerception(clock=lambda: 100.0).tick()
        self.assertTrue(seen["unknown"])
        self.assertEqual(seen["source"], "live-stale")

    def test_fresh_then_stale(self):
        lp = LivePerception(clock=lambda: 100.0)
        lp.on_lidar([(2.0, 0.0, 0.3)], t=100.0)
        self.assertFalse(lp.tick(now=100.2)["stale"])
        self.assertTrue(lp.tick(now=101.0)["stale"])
        self.assertTrue(lp.tick(now=99.0)["stale"])  # future stamp

    def test_nan_point_does_not_poison_range(self):
        r = front_sector_min_range([(1.0, NAN, 0.3), (2.0, 0.0, 0.3)])
        self.assertAlmostEqual(r, 2.0)
        # nose-touching obstacle is seen, not ignored
        self.assertIsNotNone(front_sector_min_range([(0.04, 0.0, 0.3)]))


class TestFollower(unittest.TestCase):
    def test_nan_pose_stops_not_spins(self):
        o = SimOdometry(); o.est = Pose(NAN, 0, INF)
        self.assertEqual(RouteFollower([(1, 0)]).intent(o).kind, "stop")

    def test_bad_waypoint_and_cruise(self):
        with self.assertRaises(ValueError):
            RouteFollower([(NAN, 0)])
        self.assertEqual(RouteFollower([(1, 0)], cruise_mps=5).cruise, 0.6)
        self.assertEqual(RouteFollower([(1, 0)], cruise_mps=-1).cruise, 0.0)

    def test_many_arrived_waypoints_no_recursion(self):
        f = RouteFollower([(0, 0)] * 3000)
        self.assertEqual(f.intent(SimOdometry()).kind, "stop")
        self.assertTrue(f.done)


if __name__ == "__main__":
    unittest.main()


class TestPerceptionOsFailClosed(unittest.TestCase):
    def test_future_and_nan_frame_is_stop(self):
        from patrol_os.perception import PerceptionPolicy
        pol = PerceptionPolicy()
        self.assertEqual(pol.decide([], INF, 10).action, "stop")
        self.assertEqual(pol.decide([], NAN, 10).action, "stop")
        self.assertEqual(pol.decide([], 10000, 10).action, "stop")
        self.assertEqual(pol.decide(None, 10, 10).action, "stop")

    def test_same_frame_twice_does_not_confirm(self):
        from patrol_os.perception import Detection, PerceptionPolicy
        pol = PerceptionPolicy()
        ghost = [Detection("person", 0.95, (0.4, 0.2, 0.2, 0.7),
                           distance_m=0.8)]
        self.assertEqual(pol.decide(ghost, 1.0, 1.0).action, "alert")
        self.assertEqual(pol.decide(ghost, 1.0, 1.0).action, "alert")
        self.assertEqual(pol.decide(ghost, 1.1, 1.1).action, "stop")

    def test_nan_scale_stops_and_labels_normalized(self):
        from patrol_os.perception import (Detection, PerceptionDecision,
                                          PerceptionPolicy, apply_to_intent)
        from patrol_os.port import Intent
        out = apply_to_intent(Intent("move", vx=0.6, token="t"),
                              PerceptionDecision("slow", NAN, "x"))
        self.assertEqual(out.kind, "stop")
        self.assertFalse(Detection("Face", 0.9, (0, 0, .1, .1)).valid())
        self.assertFalse(Detection("person", 0.9, (0, 0, .1, 5)).valid())
        self.assertFalse(Detection("person", 0.9, (0, 0, .1, .1),
                                   distance_m="near").valid())
        pol = PerceptionPolicy(slow_scale=3)
        self.assertEqual(pol.slow_scale, 1.0)


class TestBehaviorsFailClosed(unittest.TestCase):
    def test_tag_nan_confidence_and_yaw_flip_rejected(self):
        from patrol_os.behaviors import AprilTagRelocalizer
        rel = AprilTagRelocalizer({"dock": (0, 0, 0)})
        self.assertFalse(rel.observe("dock", Pose(0, 0), Pose(0, 0),
                                     confidence=NAN).trusted)
        self.assertFalse(rel.observe("dock", Pose(0, 0, math.pi),
                                     Pose(0, 0, 0)).trusted)

    def test_return_slowed_by_perception_and_thermal(self):
        from patrol_os.behaviors import arbitrate
        from patrol_os.perception import PerceptionDecision
        slow = PerceptionDecision("slow", 0.1, "person")
        self.assertEqual(arbitrate("return", slow), ("return", 0.1))
        clear = PerceptionDecision("clear", 1.0, "")
        self.assertEqual(arbitrate("return", clear,
                                   ("throttle", 0.2)), ("return", 0.2))
        self.assertEqual(arbitrate("garbage", clear), ("rest", 0.0))
        self.assertEqual(arbitrate("patrol",
                                   PerceptionDecision("slow", NAN, "")),
                         ("slow", 0.0))

    def test_retention_duplicate_names_refused(self):
        from patrol_os.behaviors import RecordingRetention, Segment
        plan = RecordingRetention().plan_prune(
            [Segment("a", 0, 10, pinned=True), Segment("a", 0, 10)],
            now=10**9)
        self.assertEqual(plan[0], [])
        self.assertTrue(plan[1])

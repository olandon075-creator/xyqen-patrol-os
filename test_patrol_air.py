import unittest

from patrol_air import DeadMan, MockRobot, Patrol, cap, validate_route
from perception import MockPerception, front_sector_min_range

ROUTE = {"name": "t", "loops": 1, "start_stand": True, "end_down": True,
         "waypoints": [
             {"action": "forward", "distance_m": 1.0, "speed": 0.3},
             {"action": "scan", "angle_deg": 45, "rate": 0.4, "pause_s": 0},
             {"action": "turn", "angle_deg": 90, "rate": 0.5},
             {"action": "pause", "seconds": 0},
         ]}


class TestPerception(unittest.TestCase):
    def test_front_obstacle(self):
        pts = [(2.0, 0.0, 0.3), (0.6, 0.1, 0.3), (-1.0, 0.0, 0.3)]
        self.assertAlmostEqual(front_sector_min_range(pts), 0.608, places=2)

    def test_clear_and_out_of_sector(self):
        self.assertIsNone(front_sector_min_range([(2.0, 2.0, 0.3)]))
        self.assertIsNone(front_sector_min_range([]))
        self.assertIsNone(front_sector_min_range([(1.0, 0.0, 3.0)]))


class TestPatrol(unittest.TestCase):
    def make(self, perception=None, deadman=None):
        robot = MockRobot()
        return robot, Patrol(robot, perception or MockPerception(),
                             deadman=deadman, fast=True)

    def test_full_route_done(self):
        robot, patrol = self.make()
        self.assertEqual(patrol.run(ROUTE), "done")
        self.assertEqual(patrol.state, "DONE")
        names = [c[0] for c in robot.commands]
        self.assertIn("StandUp", names)
        self.assertIn("Move", names)
        self.assertEqual(names[-1], "StandDown")

    def test_obstacle_stop_interrupts(self):
        robot, patrol = self.make(MockPerception(obstacle_at_tick=3))
        self.assertEqual(patrol.run(ROUTE), "OBSTACLE_STOP")
        self.assertEqual(patrol.state, "OBSTACLE_STOP")

    def test_person_alert_interrupts(self):
        robot, patrol = self.make(MockPerception(person_at_tick=2))
        self.assertEqual(patrol.run(ROUTE), "PERSON_ALERT")

    def test_deadman_release_estops(self):
        dm = DeadMan()
        dm.held = False
        robot, patrol = self.make(deadman=dm)
        self.assertEqual(patrol.run(ROUTE), "ESTOP")

    def test_speed_caps(self):
        self.assertEqual(cap(5.0, 0.6), 0.6)
        robot, _ = self.make()
        robot.move(9, 9, 9)
        vx, vy, vyaw = robot.commands[-1][1]
        # vector cap: diagonal speed <= 0.6 (was 0.85), turn <= 0.8
        self.assertLessEqual((vx * vx + vy * vy) ** 0.5, 0.6 + 1e-9)
        self.assertEqual(vyaw, 0.8)

    def test_route_validation(self):
        with self.assertRaises(ValueError):
            validate_route({"waypoints": [
                {"action": "forward", "distance_m": 99}]})
        with self.assertRaises(ValueError):
            validate_route({"waypoints": [{"action": "fly"}]})


if __name__ == "__main__":
    unittest.main()

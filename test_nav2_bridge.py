"""Phase 2 Nav2 bridge tests: cmd_vel only ever reaches the dog as a
governor Intent. Mock only; rclpy absent here => SIM-ONLY is asserted,
not assumed. Caps 0.6/0.8, deadman, geofence unchanged (D-001)."""
import math
import pathlib
import unittest

from patrol_os import BodyD, Intent, MockAdapter, Pose
from patrol_os.governor import MAX_SPEED, MAX_TURN
from patrol_os.nav2_bridge import Nav2Bridge, Twist, ros2_available

FENCE = [(-1, -1), (3, -1), (3, 3), (-1, 3)]


def make(**kw):
    a = MockAdapter()
    b = BodyD(a, geofence=FENCE, motion_token=kw.pop("motion_token", "local-only"), **kw)
    b.set_deadman(True)
    bridge = Nav2Bridge(b, token=b.governor.motion_token)
    return a, b, bridge


def feed(b, t, pose=Pose(1, 1)):
    b.update_voxels([], t)
    b.update_pose(pose, t)


class TestBridgeBoundary(unittest.TestCase):
    def test_sim_only_when_ros2_unavailable(self):
        a, b, bridge = make()
        if not ros2_available():
            self.assertIn("SIM-ONLY", bridge.mode)
            with self.assertRaises(RuntimeError):
                Nav2Bridge(b, token="x", require_ros2=True)
        else:
            self.assertEqual(bridge.mode, "ROS2")

    def test_bridge_holds_no_adapter_and_never_calls_move(self):
        a, b, bridge = make()
        self.assertFalse(any(isinstance(v, MockAdapter)
                             for v in vars(bridge).values()))
        src = pathlib.Path("patrol_os/nav2_bridge.py").read_text()
        for forbidden in (".move(", "MockAdapter", "RealWebRTCAdapter",
                          "stand_up", ".damp("):
            self.assertNotIn(forbidden, src)

    def test_cmd_vel_dict_shape_and_normal_forward(self):
        a, b, bridge = make()
        feed(b, 0.0)
        ok = bridge.on_cmd_vel(
            {"linear": {"x": 0.4, "y": 0.0, "z": 0.0},
             "angular": {"x": 0.0, "y": 0.0, "z": 0.2}}, now=0.0)
        self.assertTrue(ok)
        self.assertEqual(a.commands[-1], ("Move", (0.4, 0.0, 0.2)))
        self.assertIsNone(bridge.last_disagreement)

    def test_over_cap_clamped_magnitude_and_yaw(self):
        a, b, bridge = make()
        feed(b, 0.0)
        bridge.on_cmd_vel(Twist(9.0, 9.0, 9.0), now=0.0)  # diagonal+yaw
        name, (vx, vy, vyaw) = a.commands[-1]
        self.assertEqual(name, "Move")
        self.assertLessEqual(math.hypot(vx, vy), MAX_SPEED + 1e-9)
        self.assertLessEqual(abs(vyaw), MAX_TURN)
        self.assertEqual(bridge.stats["clamped"], 1)
        # negative over-cap too
        feed(b, 0.1)
        bridge.on_cmd_vel(Twist(-9.0, 0.0, -9.0), now=0.1)
        _, (vx, vy, vyaw) = a.commands[-1]
        self.assertGreaterEqual(vx, -MAX_SPEED)
        self.assertGreaterEqual(vyaw, -MAX_TURN)

    def test_nan_inf_rejected_with_stop(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            a, b, bridge = make()
            feed(b, 0.0)
            bridge.on_cmd_vel(Twist(0.4, 0, 0), now=0.0)
            self.assertIn("Move", a.names())
            feed(b, 0.1)
            self.assertFalse(bridge.on_cmd_vel(Twist(bad, 0, 0), now=0.1))
            self.assertEqual(a.names()[-1], "StopMove")
            self.assertEqual(bridge.stats["rejected_invalid"], 1)

    def test_stale_and_future_stamp_rejected(self):
        a, b, bridge = make()
        feed(b, 10.0)
        self.assertFalse(bridge.on_cmd_vel(
            Twist(0.4, 0, 0, stamp=9.0), now=10.0))  # 1s old > 0.5 stale
        self.assertNotIn("Move", a.names())
        feed(b, 10.1)
        self.assertFalse(bridge.on_cmd_vel(
            Twist(0.4, 0, 0, stamp=99.0), now=10.1))  # clock jump future
        self.assertNotIn("Move", a.names())
        self.assertEqual(bridge.stats["rejected_stale"], 2)

    def test_deadman_still_governors_not_bridges(self):
        # Bridge cannot manufacture dead-man: released => governor stops.
        a, b, bridge = make()
        b.set_deadman(False)
        feed(b, 0.0)
        bridge.on_cmd_vel(Twist(0.4, 0, 0), now=0.0)
        self.assertNotIn("Move", a.names())


class TestGovernorWins(unittest.TestCase):
    def test_geofence_edge_blocks_and_latches(self):
        a, b, bridge = make()
        # Inside fence but within speed-aware shrink of edge => held.
        b.update_voxels([], 0.0)
        b.update_pose(Pose(2.95, 1.0), 0.0, drift_m=0.0)
        bridge.on_cmd_vel(Twist(0.4, 0, 0), now=0.0)
        self.assertNotIn("Move", a.names())
        self.assertEqual(b.governor.state, "HELD")
        self.assertTrue(bridge.blocked)
        self.assertIn("governor wins", bridge.alerts[-1][1])
        # Nav2 keeps asking; bridge refuses until human reset + ack.
        feed(b, 0.1)
        self.assertFalse(bridge.on_cmd_vel(Twist(0.4, 0, 0), now=0.1))
        self.assertEqual(bridge.stats["rejected_blocked"], 1)
        bridge.reset(0.2)          # bridge reset alone is not enough...
        feed(b, 0.2)
        bridge.on_cmd_vel(Twist(0.4, 0, 0), now=0.2)
        self.assertNotIn("Move", a.names())  # governor still needs ack
        b.acknowledge(0.3)
        bridge.reset(0.3)
        feed(b, 0.3)
        self.assertTrue(bridge.on_cmd_vel(Twist(0.4, 0, 0), now=0.3))
        self.assertIn("Move", a.names())

    def test_stale_voxels_soft_disagreement_then_recovers(self):
        a, b, bridge = make()
        feed(b, 0.0)
        bridge.on_cmd_vel(Twist(0.4, 0, 0), now=0.0)
        self.assertIn("Move", a.names())
        # Voxels stop arriving; Nav2 keeps commanding.
        b.update_pose(Pose(1, 1), 1.0)
        bridge.on_cmd_vel(Twist(0.4, 0, 0), now=1.0)
        self.assertEqual(a.names()[-1], "StopMove")
        self.assertIsNotNone(bridge.last_disagreement)
        self.assertIn("voxel", bridge.last_disagreement)
        self.assertFalse(bridge.blocked)  # soft: not latched
        # Fresh voxels + fresh cmd_vel => motion resumes, no human needed.
        feed(b, 1.1)
        self.assertTrue(bridge.on_cmd_vel(Twist(0.4, 0, 0), now=1.1))
        self.assertEqual(a.names()[-1], "Move")

    def test_estop_disagreement_latches(self):
        a, b, bridge = make()
        feed(b, 0.0)
        bridge.on_cmd_vel(Twist(0.4, 0, 0), now=0.0)
        b.estop(0.1)
        feed(b, 0.2)
        bridge.on_cmd_vel(Twist(0.4, 0, 0), now=0.2)
        self.assertTrue(bridge.blocked)
        self.assertEqual(a.names().count("Move"), 1)

    def test_nav2_stall_watchdog_stops_via_governor(self):
        a, b, bridge = make()
        feed(b, 0.0)
        bridge.on_cmd_vel(Twist(0.4, 0, 0), now=0.0)
        self.assertFalse(bridge.watchdog(0.5))   # within stall window
        self.assertTrue(bridge.watchdog(1.5))    # Nav2 went silent
        self.assertIn("StopMove", a.names())
        self.assertEqual(bridge.stats["stalls"], 1)
        self.assertFalse(bridge.watchdog(2.5))   # reported once
        # Governor heartbeat path also stops on its own if bridge dies:
        a2, b2, bridge2 = make()
        feed(b2, 0.0)
        bridge2.on_cmd_vel(Twist(0.4, 0, 0), now=0.0)
        b2.tick(0.4)  # >300ms, no heartbeat refresh from anyone
        self.assertEqual(a2.names()[-1], "StopMove")


if __name__ == "__main__":
    unittest.main()

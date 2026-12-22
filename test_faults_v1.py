"""Phase 3 fault injection v1: unit-level simulations of link loss,
brownout, thermal, SLAM fail, false positive, clock jump, disk full,
dashboard disconnect, bodyd crash, concurrent clients, audit tamper.
Mock only. Invariants under every fault: caps 0.6/0.8 never exceeded,
no Damp while moving, no Move without deadman/heartbeat/ack, governor
wins. Nothing here is proven on a real Air."""
import math
import os
import tempfile
import threading
import unittest

from patrol_os import (BodyD, Detection, Intent, MockAdapter,
                       PerceptionPolicy, Pose, apply_to_intent)
from patrol_os.behaviors import (AprilTagRelocalizer, RecordingRetention,
                                 Segment, ThermalGuard)
from patrol_os.governor import MAX_SPEED, MAX_TURN, AuditLog
from patrol_os.nav2_bridge import Nav2Bridge, Twist
from patrol_os.obstacle import synthetic_wall

FENCE = [(-1, -1), (3, -1), (3, 3), (-1, 3)]


def make(**kw):
    a = MockAdapter()
    b = BodyD(a, geofence=FENCE, motion_token=kw.pop("motion_token", "local-only"), **kw)
    b.set_deadman(True)
    return a, b


def drive(b, t, vx=0.4, pose=Pose(1, 1), voxels=()):
    b.heartbeat(t)
    b.update_voxels(list(voxels), t)
    b.update_pose(pose, t)
    b.submit(Intent("move", vx=vx, token=b.governor.motion_token), t)
    return b.tick(t)


def assert_caps(test, adapter):
    for name, args in adapter.commands:
        if name == "Move":
            vx, vy, vyaw = args
            test.assertTrue(all(math.isfinite(v) for v in args))
            test.assertLessEqual(abs(vx), MAX_SPEED + 1e-9)
            test.assertLessEqual(abs(vy), MAX_SPEED + 1e-9)
            test.assertLessEqual(abs(vyaw), MAX_TURN + 1e-9)


class TestFaultsV1(unittest.TestCase):
    def test_01_link_loss_mid_move_reconnect_ack(self):
        a, b = make()
        drive(b, 0.0)
        a.set_connected(False)
        self.assertEqual(b.tick(0.1), "LINK_LOST")
        moves = a.names().count("Move")
        drive(b, 0.2)  # brain keeps asking into the void
        self.assertEqual(a.names().count("Move"), moves)
        a.set_connected(True)
        self.assertEqual(b.tick(0.3), "HELD")  # no auto-resume
        drive(b, 0.4)
        self.assertEqual(a.names().count("Move"), moves)
        b.acknowledge(0.5)
        drive(b, 0.5)  # posture unknown after outage: stand first
        self.assertEqual(a.names().count("Move"), moves)
        self.assertTrue(b.submit(Intent(
            "stand", token=b.governor.motion_token), 1.6))  # past 1.0s coast
        drive(b, 1.7)
        self.assertEqual(a.names().count("Move"), moves + 1)
        assert_caps(self, a)

    def test_02_brownout_battery_sag_and_heartbeat_gaps(self):
        # Battery sags through return->critical while moving: graded
        # stop, never Damp-while-moving. Plus Pi brownout = heartbeat
        # gaps: each gap stops Move, recovery needs fresh intent.
        a, b = make()
        drive(b, 0.0)
        a.set_battery(29)  # sag below return threshold
        drive(b, 0.1)
        self.assertEqual(a.names()[-1], "StopMove")
        for t in (0.2, 2.2, 2.7):
            b.tick(t)
        self.assertEqual(a.names()[-3:], ["BalanceStand", "StandDown",
                                          "Damp"])  # graded, in order
        a2, b2 = make()
        drive(b2, 0.0)
        b2.tick(0.4)  # brownout gap >300ms
        self.assertEqual(a2.names()[-1], "StopMove")
        drive(b2, 0.5)  # power back, fresh heartbeat+intent
        self.assertEqual(a2.names()[-1], "Move")
        assert_caps(self, a)
        assert_caps(self, a2)

    def test_03_thermal_throttle_then_stop(self):
        th = ThermalGuard()
        a, b = make()
        tok = b.governor.motion_token
        for t, temp in ((0.0, 60), (0.1, 85), (0.2, 95)):
            action, scale = th.decide(temp)
            from patrol_os.perception import PerceptionDecision
            intent = apply_to_intent(
                Intent("move", vx=0.6, token=tok),
                PerceptionDecision("stop" if action == "stop" else "slow",
                                   scale, f"thermal {temp}C"))
            b.heartbeat(t)
            b.update_voxels([], t)
            b.update_pose(Pose(1, 1), t)
            b.submit(intent, t)
            b.tick(t)
        moves = [args for n, args in a.commands if n == "Move"]
        self.assertAlmostEqual(moves[0][0], 0.6)    # cool: full (capped)
        self.assertAlmostEqual(moves[1][0], 0.24)   # throttled 0.4x
        self.assertEqual(a.names()[-1], "StopMove")  # critical: stopped
        assert_caps(self, a)

    def test_04_slam_fail_pose_jump_hold(self):
        a, b = make()
        drive(b, 0.0)
        rel = AprilTagRelocalizer({"dock": (0, 0, 0)})
        res = rel.observe("dock", Pose(9, 9), Pose(1, 1))  # SLAM jump
        self.assertFalse(res.trusted)
        b.heartbeat(0.1)
        b.update_voxels([], 0.1)
        b.update_pose(res.pose, 0.1, drift_m=res.drift_m,
                      trusted=res.trusted)
        b.submit(Intent("move", vx=0.4, token=b.governor.motion_token), 0.1)
        self.assertEqual(b.tick(0.1), "HELD")
        self.assertEqual(a.names().count("Move"), 1)
        # Drift alone (no tag fix) shrinks geofence until it holds:
        a2, b2 = make()
        drive(b2, 0.0, pose=Pose(2.5, 1))
        b2.heartbeat(0.1)
        b2.update_voxels([], 0.1)
        b2.update_pose(Pose(2.5, 1), 0.1, drift_m=1.0)  # drift ate fence
        b2.submit(Intent("move", vx=0.4, token=b2.governor.motion_token), 0.1)
        self.assertEqual(b2.tick(0.1), "HELD")

    def test_05_false_positive_person_single_frame(self):
        pol = PerceptionPolicy()
        ghost = [Detection("person", 0.95, (0.4, 0.2, 0.2, 0.7),
                           distance_m=0.8)]
        self.assertEqual(pol.decide(ghost, 0.0, 0.0).action, "alert")
        self.assertEqual(pol.decide([], 0.1, 0.1).action, "clear")
        self.assertEqual(pol.decide([], 0.2, 0.2).action, "clear")
        # Real sustained person still stops (guard is not a blindfold):
        pol.decide(ghost, 0.3, 0.3)
        self.assertEqual(pol.decide(ghost, 0.4, 0.4).action, "stop")

    def test_06_clock_jump_forward_and_backward(self):
        a, b = make()
        drive(b, 100.0)
        b.tick(100.0 + 3600)  # wall clock leaps forward: heartbeat ancient
        self.assertIn("StopMove", a.names())
        self.assertNotEqual(a.names()[-1], "Move")
        a2, b2 = make()
        drive(b2, 100.0)
        moves = a2.names().count("Move")
        b2.tick(50.0)  # clock leaps backward: no crash, no extra Move
        self.assertEqual(a2.names().count("Move"), moves)
        # Bridge rejects future-stamped cmd_vel after a jump:
        bridge = Nav2Bridge(b2, token=b2.governor.motion_token)
        b2.update_voxels([], 50.0)
        b2.update_pose(Pose(1, 1), 50.0)
        self.assertFalse(bridge.on_cmd_vel(
            Twist(0.4, 0, 0, stamp=100.0), now=50.0))

    def test_07_disk_full_audit_and_recording(self):
        # Audit DB write fails (disk full): governor must still stop.
        with tempfile.TemporaryDirectory() as d:
            a = MockAdapter()
            b = BodyD(a, geofence=FENCE, motion_token="local-only",
                      audit_db=os.path.join(d, "audit.db"))
            b.set_deadman(True)
            drive(b, 0.0)
            b.governor.audit._db.close()  # simulate backing failure
            b.estop(0.1)  # must not raise; stop path survives audit failure
            self.assertIn("StopMove", a.names())
            self.assertIsNotNone(b.governor.audit.db_error)
            self.assertTrue(b.governor.audit.verify_chain())  # memory chain
        # Recording retention under disk-full: stop recording, keep pinned.
        ret = RecordingRetention(max_age_s=10**9, max_bytes=10**12,
                                 min_free_bytes=10**9)
        delete, stop, _ = ret.plan_prune(
            [Segment("a", 0, 10), Segment("incident", 0, 10, pinned=True)],
            now=100, free_bytes=0)
        self.assertTrue(stop)
        self.assertNotIn("incident", delete)

    def test_08_dashboard_disconnect_supervised_and_bridge(self):
        a, b = make(supervised=True)
        drive(b, 0.0)
        b.set_dashboard(False)
        drive(b, 0.1)
        self.assertEqual(a.names()[-1], "StopMove")
        # Autonomous: dashboard loss alone does not stop, deadman still does.
        a2, b2 = make(supervised=False)
        b2.set_dashboard(False)
        drive(b2, 0.0)
        self.assertIn("Move", a2.names())
        b2.set_deadman(False)
        drive(b2, 0.1)
        self.assertEqual(a2.names()[-1], "StopMove")

    def test_09_bodyd_crash_mid_move_restart_ack(self):
        a, b = make()
        drive(b, 0.0)
        b.crash()
        self.assertEqual(b.tick(0.1), "CRASHED")
        self.assertFalse(b.submit(
            Intent("move", vx=0.4, token=b.governor.motion_token), 0.1))
        moves = a.names().count("Move")
        b.restart(1.0)
        self.assertNotIn("StandUp", a.names()[moves:])  # no auto-stand
        drive(b, 1.0)
        self.assertEqual(a.names().count("Move"), moves)  # ack required
        b.acknowledge(1.1)
        drive(b, 1.2)  # posture unknown after restart: stand first
        self.assertEqual(a.names().count("Move"), moves)
        self.assertTrue(b.submit(Intent(
            "stand", token=b.governor.motion_token), 2.2))  # past 1.0s coast
        drive(b, 2.3)
        self.assertEqual(a.names().count("Move"), moves + 1)

    def test_10_concurrent_clients_caps_and_chain_hold(self):
        a, b = make()
        tok = b.governor.motion_token
        bridge = Nav2Bridge(b, token=tok)
        errors = []

        def nav2_client():
            try:
                for i in range(200):
                    t = i * 0.01
                    b.update_voxels([], t)
                    b.update_pose(Pose(1, 1), t)
                    bridge.on_cmd_vel(Twist(9.0, -9.0, 9.0), now=t)
            except Exception as e:  # noqa: BLE001 - record, assert below
                errors.append(e)

        def brain_client():
            try:
                for i in range(200):
                    t = i * 0.01
                    b.heartbeat(t)
                    b.submit(Intent("move", vx=-9.0, vy=9.0, vyaw=-9.0,
                                    token=tok), t)
                    b.tick(t)
            except Exception as e:  # noqa: BLE001
                errors.append(e)

        threads = [threading.Thread(target=nav2_client),
                   threading.Thread(target=brain_client)]
        for th in threads:
            th.start()
        for th in threads:
            th.join(timeout=10)
        self.assertFalse(any(th.is_alive() for th in threads))
        self.assertEqual(errors, [])
        self.assertIn("Move", a.names())
        assert_caps(self, a)  # whoever won each tick, caps held
        self.assertTrue(b.governor.audit.verify_chain())

    def test_11_audit_tamper_detected(self):
        log = AuditLog()
        for i in range(5):
            log.add(float(i), "cmd", f"Move {i}")
        self.assertTrue(log.verify_chain())
        log.entries[2]["detail"] = "Move 999 (forged)"
        self.assertFalse(log.verify_chain())
        log2 = AuditLog()
        for i in range(5):
            log2.add(float(i), "cmd", f"Move {i}")
        del log2.entries[2]  # deletion breaks the chain too
        self.assertFalse(log2.verify_chain())
        log3 = AuditLog()
        for i in range(5):
            log3.add(float(i), "cmd", f"Move {i}")
        log3.entries[1], log3.entries[3] = log3.entries[3], log3.entries[1]
        self.assertFalse(log3.verify_chain())  # reorder detected

    def test_12_simultaneous_faults_obstacle_plus_heartbeat_loss(self):
        a, b = make()
        drive(b, 0.0, voxels=synthetic_wall(0.4))
        self.assertNotIn("Move", a.names())  # obstacle stop
        b.tick(10.0)  # + heartbeat long dead: graded sit path, no crash
        self.assertIn("StopMove", a.names())
        assert_caps(self, a)

    def test_13_nan_inf_intent_direct_to_governor(self):
        # Regression: _cap(nan) used to return 0.6 (full speed).
        for bad in (float("nan"), float("inf")):
            a, b = make()
            drive(b, 0.0, vx=bad)
            for name, args in a.commands:
                if name == "Move":
                    self.assertEqual(args[0], 0.0)
            assert_caps(self, a)

    def test_14_intent_spam_and_degenerate_inputs(self):
        a, b = make()
        for i in range(500):  # spam at same instant: 20Hz gate holds
            drive(b, 0.0, vx=9.0)
        self.assertEqual(a.names().count("Move"), 1)
        assert_caps(self, a)
        # Bad voxel types are ignored by the gate, not fatal:
        a2, b2 = make()
        drive(b2, 0.0, voxels=[("x", None), (1,), None, (0.3, 0.0, 0.3)])
        self.assertNotIn("Move", a2.names())  # the one real voxel stops


if __name__ == "__main__":
    unittest.main()

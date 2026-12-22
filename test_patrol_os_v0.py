"""v0 fault-injection tests: every Claude-plan s5 failure row, mock only."""
import os, pathlib, tempfile, unittest
from patrol_os import (BodyD, Governor, Intent, MockAdapter, ObstacleGate,
                       Pose, RealWebRTCAdapter, ReplayAdapter, load_secret_env,
                       synthetic_wall)
from patrol_os.sim import run_sim

FENCE = [(-1, -1), (3, -1), (3, 3), (-1, 3)]
def make(**kw):
    a = MockAdapter(); b = BodyD(a, geofence=FENCE, motion_token=kw.pop("motion_token", "local-only"), **kw)
    b.set_deadman(True); return a, b
def drive(b, t=0.0, vx=0.4):
    b.heartbeat(t); b.update_voxels([], t); b.update_pose(Pose(1, 1), t)
    assert b.submit(Intent("move", vx=vx, token="local-only"), t)
    return b.tick(t)

class TestPort(unittest.TestCase):
    def test_mock_replay_real_stub(self):
        a = MockAdapter(); a.move(0.5, 0, 0, dt=1.0)
        self.assertAlmostEqual(a.state().pose.x, 0.5)
        r = ReplayAdapter([{"t": 0, "pose": [1, 2, 0], "battery": 80,
                            "voxels": [[1, 0, 0.3]]},
                           {"t": 5, "battery": 70}])
        r.advance(5); self.assertEqual(r.state().battery_pct, 70)
        self.assertEqual(r.voxels, [(1, 0, 0.3)])
        with self.assertRaises(NotImplementedError):
            RealWebRTCAdapter().move(0.1, 0, 0)

class TestGovernor(unittest.TestCase):
    def test_caps_and_20hz(self):
        a, b = make(); drive(b, 0.0, vx=9.0)
        self.assertEqual(a.commands[-1], ("Move", (0.6, 0.0, 0.0)))
        drive(b, 0.02)  # <50ms: no second Move
        self.assertEqual(a.names().count("Move"), 1)
        drive(b, 0.05); self.assertEqual(a.names().count("Move"), 2)
    def test_graded_stop_never_damps_moving(self):
        a, b = make(); drive(b, 0.0)
        b.governor.request_stop(1.0, "test")
        self.assertEqual(a.names()[-1], "StopMove")
        for t in (1.1, 3.1, 3.6): b.tick(t)
        self.assertEqual(a.names()[-4:], ["StopMove", "BalanceStand",
                                          "StandDown", "Damp"])
    def test_estop_standstill_damp_immediate(self):
        a, b = make(); b.estop(0.0)
        self.assertEqual(a.names(), ["Damp"]); self.assertEqual(b.governor.state, "ESTOP")
    def test_estop_moving_graded_not_damp(self):
        a, b = make(); drive(b, 0.0); b.estop(0.1)
        self.assertEqual(a.names()[-1], "StopMove"); self.assertNotIn("Damp", a.names())
    def test_brain_crash_heartbeat_then_sit(self):
        a, b = make(); drive(b, 0.0)
        b.tick(0.4)  # stale >300ms
        self.assertEqual(a.names()[-1], "StopMove")
        b.tick(3.5)  # 3s later: graded sit begins
        self.assertIn("brain-dead", str(b.governor.audit.entries))
    def test_bodyd_crash_restart_no_autostand_ack(self):
        a, b = make(); drive(b, 0.0); b.crash()
        self.assertEqual(b.tick(0.1), "CRASHED")
        b.restart(1.0); self.assertNotIn("StandUp", a.names()[1:])
        drive(b, 1.0); self.assertEqual(a.names().count("Move"), 1)  # blocked
        b.acknowledge(1.1); drive(b, 1.2)  # posture unknown: stand first
        self.assertEqual(a.names().count("Move"), 1)
        self.assertTrue(b.submit(Intent("stand", token="local-only"), 2.2))
        drive(b, 2.3)  # ack StopMove 1.1 + 1.0s coast
        self.assertEqual(a.names().count("Move"), 2)
    def test_link_lost_and_reconnect_hold(self):
        a, b = make(); drive(b, 0.0); a.set_connected(False)
        self.assertEqual(b.tick(0.1), "LINK_LOST")
        a.set_connected(True); self.assertEqual(b.tick(0.2), "HELD")
        b.acknowledge(0.3); self.assertEqual(b.governor.state, "IDLE")
    def test_voxel_stale_stop(self):
        a, b = make(); b.heartbeat(0); b.update_pose(Pose(1, 1), 0)
        b.submit(Intent("move", vx=0.4, token="local-only"), 0)
        b.tick(0.6)  # no voxels ever / stale >500ms (heartbeat refreshed by submit at 0... stale too)
        self.assertNotIn("Move", a.names())
        a2, b2 = make(); drive(b2, 0.0)
        b2.heartbeat(1.0); b2.submit(Intent("move", vx=0.4, token="local-only"), 1.0)
        b2.tick(1.0)  # voxels from t=0 stale
        self.assertTrue(any("voxel" in m for _, m in b2.governor.alerts))
    def test_obstacle_gate_latency_parameterized(self):
        g = ObstacleGate()  # Cycle 1 closing placeholders 0.30/0.21/0.5
        self.assertGreater(g.stop_distance(0.6), g.stop_distance(0.2))
        self.assertEqual(g.evaluate(synthetic_wall(0.4), 0.6)[0], "stop")
        # CHANGED Cycle 2 closing (R2) + Cycle 3 closing (Lane D):
        # one far frame after a remembered near wall no longer
        # clears, and neither do frozen identical repeats -- three
        # varied, density-consistent far frames confirm the clear.
        self.assertNotEqual(g.evaluate(synthetic_wall(5.0), 0.6)[0], "clear")
        self.assertNotEqual(g.evaluate(synthetic_wall(5.0), 0.6)[0], "clear")
        self.assertNotEqual(g.evaluate(synthetic_wall(5.0), 0.6)[0], "clear")
        g.evaluate(synthetic_wall(4.9), 0.6)
        self.assertEqual(g.evaluate(synthetic_wall(4.8), 0.6)[0], "clear")
        a, b = make(); b.heartbeat(0); b.update_pose(Pose(1, 1), 0)
        b.update_voxels(synthetic_wall(0.4), 0)
        b.submit(Intent("move", vx=0.6, token="local-only"), 0); b.tick(0)
        self.assertNotIn("Move", a.names())
    def test_geofence_breach_and_drift_shrink(self):
        a, b = make(); b.heartbeat(0); b.update_voxels([], 0)
        b.update_pose(Pose(10, 10), 0)
        b.submit(Intent("move", vx=0.4, token="local-only"), 0)
        self.assertEqual(b.tick(0), "HELD")
        a2, b2 = make(); b2.heartbeat(0); b2.update_voxels([], 0)
        b2.update_pose(Pose(2.9, 1), 0, drift_m=0.5)  # inside but drift-shrunk out
        b2.submit(Intent("move", vx=0.4, token="local-only"), 0)
        self.assertEqual(b2.tick(0), "HELD")
    def test_pose_lost_hold(self):
        a, b = make(); b.heartbeat(0); b.update_voxels([], 0)
        b.update_pose(Pose(1, 1), 0, trusted=False)
        b.submit(Intent("move", vx=0.4, token="local-only"), 0)
        self.assertEqual(b.tick(0), "HELD"); self.assertNotIn("Move", a.names())
    def test_battery_low_and_critical(self):
        a, b = make(); a.set_battery(25); drive(b, 0.0)
        self.assertNotIn("Move", a.names())
        a2, b2 = make(); drive(b2, 0.0); a2.set_battery(10)
        b2.tick(0.1); self.assertEqual(a2.names()[-1], "StopMove")
    def test_fall_human_reset(self):
        a, b = make(); drive(b, 0.0); a.set_fallen(True)
        self.assertEqual(b.tick(0.1), "FAULT")
        b.acknowledge(0.15)  # still fallen: ack must be refused
        self.assertEqual(b.governor.state, "FAULT")
        a.set_fallen(False)
        b.acknowledge(0.2); self.assertEqual(b.governor.state, "IDLE")
    def test_dashboard_disconnect_supervised_vs_autonomous(self):
        # CHANGED Cycle 3 Lane B/closing: supervised disconnect
        # LATCHES -- actuating submit honestly returns False while
        # latched (drive()'s assert was the pinned old behaviour),
        # reconnect alone does not clear, ack after reconnect does.
        a, b = make(supervised=True); b.set_dashboard(False)
        b.heartbeat(0.0); b.update_voxels([], 0.0)
        b.update_pose(Pose(1, 1), 0.0)
        self.assertFalse(b.submit(Intent(
            "move", vx=0.4, token="local-only"), 0.0))
        b.tick(0.0)
        self.assertNotIn("Move", a.names())
        self.assertTrue(b.state()["dashboard_latched"])
        b.set_dashboard(True)  # reconnect alone: still latched
        self.assertTrue(b.state()["dashboard_latched"])
        self.assertTrue(b.acknowledge(0.1))
        drive(b, 0.2)
        self.assertIn("Move", a.names())
        a2, b2 = make(supervised=False); b2.set_dashboard(False); drive(b2, 0.0)
        self.assertIn("Move", a2.names())
    def test_tunnel_and_bad_token_rejected(self):
        a, b = make()
        self.assertFalse(b.submit(Intent("move", vx=0.4, source="tunnel",
                                         token="local-only"), 0))
        self.assertFalse(b.submit(Intent("move", vx=0.4, token="wrong"), 0))
        b.tick(0); self.assertNotIn("Move", a.names())
    def test_deadman_release(self):
        a, b = make(); drive(b, 0.0); b.set_deadman(False)
        b.heartbeat(0.1); b.update_voxels([], 0.1)
        b.submit(Intent("move", vx=0.4, token="local-only"), 0.1); b.tick(0.1)
        self.assertEqual(a.names()[-1], "StopMove")
    def test_audit_chain_and_sqlite_wal(self):
        with tempfile.TemporaryDirectory() as d:
            a = MockAdapter(); b = BodyD(a, geofence=FENCE, motion_token="local-only",
                                         audit_db=os.path.join(d, "audit.db"))
            b.set_deadman(True); drive(b, 0.0)
            self.assertTrue(b.governor.audit.verify_chain())
            self.assertTrue(os.path.exists(os.path.join(d, "audit.db")))
    def test_secret_env_perms(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "secret.env")
            pathlib.Path(p).write_text("UNITREE_AES_128_KEY=test\n"); os.chmod(p, 0o644)
            with self.assertRaises(PermissionError): load_secret_env(p, prod=True)
            os.chmod(p, 0o600)
            self.assertIn("UNITREE_AES_128_KEY", load_secret_env(p, prod=True))

class TestSim(unittest.TestCase):
    def test_route_completes_with_tag_resets(self):
        r = run_sim()
        self.assertTrue(r["done"]); self.assertTrue(r["audit_ok"])
        self.assertIn("dock", r["tag_fixes"]); self.assertLess(r["final_drift_m"], 0.1)
    def test_tags_bound_drift_vs_no_tags(self):
        with_tags = run_sim(); without = run_sim(tags=[])
        self.assertLessEqual(with_tags["final_drift_m"], without["final_drift_m"] + 0.05)

if __name__ == "__main__":
    unittest.main()

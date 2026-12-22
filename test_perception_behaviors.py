"""Phase 3 perception + behaviors tests. Fake camera only, local only,
no face recognition. Perception/behaviors can only alert/slow/stop/
return/sit — never speed up, never bypass the governor."""
import inspect
import unittest

from patrol_os import (BodyD, Detection, DutyCycleScheduler, FakeCamera,
                       Intent, MockAdapter, PerceptionPolicy, Pose,
                       YoloHarness, apply_to_intent, arbitrate)
from patrol_os.behaviors import (AprilTagRelocalizer, BatteryBehavior,
                                 RecordingRetention, Segment, ThermalGuard)
from patrol_os.governor import Governor
from patrol_os.perception import PerceptionDecision

PERSON_CLOSE = Detection("person", 0.9, (0.4, 0.2, 0.2, 0.7), distance_m=1.0)
PERSON_MID = Detection("person", 0.9, (0.4, 0.3, 0.15, 0.4), distance_m=2.0)
PERSON_FAR = Detection("person", 0.9, (0.45, 0.4, 0.05, 0.1), distance_m=8.0)


class TestPerception(unittest.TestCase):
    def test_fake_camera_schedule_and_harness(self):
        cam = FakeCamera([(0.0, []), (1.0, [PERSON_CLOSE])])
        harness = YoloHarness()
        self.assertEqual(harness.detect(cam.get_frame(0.5)), [])
        dets = harness.detect(cam.get_frame(1.5))
        self.assertEqual([d.label for d in dets], ["person"])
        self.assertIn("unavailable", harness.status) \
            if "ultralytics" not in harness.status else None

    def test_no_face_recognition_labels_dropped(self):
        harness = YoloHarness(backend=lambda f: [
            Detection("face", 0.99), Detection("person_id", 0.99),
            Detection("person", 0.9)])
        dets = harness.detect(object())
        self.assertEqual([d.label for d in dets], ["person"])
        self.assertEqual(harness.dropped_forbidden, 2)
        # Detection carries no identity field at all.
        self.assertNotIn("identity", Detection.__dataclass_fields__)
        self.assertNotIn("name", Detection.__dataclass_fields__)

    def test_local_only_backend_refused(self):
        with self.assertRaises(ValueError):
            YoloHarness(backend="https://cloud.example/infer")
        with self.assertRaises(ValueError):
            YoloHarness(model_path="https://example.com/yolo.pt")

    def test_alert_slow_stop_by_distance_with_confirmation(self):
        for det, want in ((PERSON_FAR, "alert"), (PERSON_MID, "slow"),
                          (PERSON_CLOSE, "stop")):
            pol = PerceptionPolicy()
            d1 = pol.decide([det], frame_t=0.0, now=0.0)
            self.assertEqual(d1.action, "alert")  # unconfirmed: alert only
            d2 = pol.decide([det], frame_t=0.1, now=0.1)
            self.assertEqual(d2.action, want)
            self.assertLessEqual(d2.scale, 1.0)

    def test_bbox_fallback_when_no_range_and_low_conf_ignored(self):
        pol = PerceptionPolicy()
        big = Detection("person", 0.9, (0.3, 0.1, 0.4, 0.8))  # no distance
        pol.decide([big], 0.0, 0.0)
        self.assertEqual(pol.decide([big], 0.1, 0.1).action, "stop")
        pol2 = PerceptionPolicy()
        faint = Detection("person", 0.2, (0.3, 0.1, 0.4, 0.8), distance_m=0.5)
        pol2.decide([faint], 0.0, 0.0)
        self.assertEqual(pol2.decide([faint], 0.1, 0.1).action, "clear")

    def test_stale_frame_stops_and_clear_when_gone(self):
        pol = PerceptionPolicy()
        self.assertEqual(pol.decide([], frame_t=0.0, now=5.0).action, "stop")
        pol.decide([PERSON_CLOSE], 5.0, 5.0)
        pol.decide([PERSON_CLOSE], 5.1, 5.1)
        # Clear-hold (Cycle 2): 1st empty frame holds stop, 2nd clears.
        self.assertEqual(pol.decide([], 5.2, 5.2).action, "stop")
        self.assertEqual(pol.decide([], 5.2, 5.2).action, "stop")
        self.assertEqual(pol.decide([], 5.3, 5.3).action, "clear")

    def test_apply_to_intent_only_slows_or_stops(self):
        intent = Intent("move", vx=0.6, vy=0.0, vyaw=0.8, token="t")
        slow = apply_to_intent(intent, PerceptionDecision("slow", 0.4, "x"))
        self.assertAlmostEqual(slow.vx, 0.24)
        # Even a buggy scale >1 cannot speed the dog up.
        fast = apply_to_intent(intent, PerceptionDecision("slow", 5.0, "x"))
        self.assertLessEqual(fast.vx, 0.6)
        stop = apply_to_intent(intent, PerceptionDecision("stop", 0.0, "x"))
        self.assertEqual(stop.kind, "stop")

    def test_perception_stop_through_governor_end_to_end(self):
        a = MockAdapter()
        b = BodyD(a, geofence=[(-1, -1), (3, -1), (3, 3), (-1, 3)], motion_token="local-only")
        b.set_deadman(True)
        tok = b.governor.motion_token
        pol = PerceptionPolicy()
        cam = FakeCamera([(0.0, []), (0.2, [PERSON_CLOSE])])
        harness = YoloHarness()
        for i, t in enumerate((0.0, 0.1, 0.2, 0.3)):
            frame = cam.get_frame(t)
            dec = pol.decide(harness.detect(frame), frame.t, t)
            intent = apply_to_intent(
                Intent("move", vx=0.4, token=tok), dec)
            b.heartbeat(t)
            b.update_voxels([], t)
            b.update_pose(Pose(1, 1), t)
            b.submit(intent, t)
            b.tick(t)
        # Moved while clear/alerting, stopped once person confirmed close.
        self.assertIn("Move", a.names())
        self.assertEqual(a.names()[-1], "StopMove")


class TestBehaviors(unittest.TestCase):
    def test_battery_return_40_above_governor_floor_30(self):
        # D-007: planner trigger 40% > governor floor 30% so the
        # return leg can move; governor defaults unchanged.
        sig = inspect.signature(Governor.__init__)
        self.assertEqual(sig.parameters["battery_return_pct"].default, 30.0)
        self.assertEqual(sig.parameters["battery_critical_pct"].default, 15.0)
        bb = BatteryBehavior()
        self.assertEqual(bb.decide(100), "patrol")
        self.assertEqual(bb.decide(41), "patrol")
        self.assertEqual(bb.decide(40), "return")
        self.assertEqual(bb.decide(30), "return")  # request layer;
        # consumers translate <=floor to sit (planner/scheduler tests)
        self.assertEqual(bb.decide(15), "sit")
        self.assertEqual(bb.decide(float("nan")), "sit")
        with self.assertRaises(ValueError):
            BatteryBehavior(return_pct=30.0)  # trigger == floor: no

    def test_battery_hysteresis_no_flap(self):
        bb = BatteryBehavior()
        self.assertEqual(bb.decide(29), "return")
        self.assertEqual(bb.decide(31), "return")   # latched, not patrol
        self.assertEqual(bb.decide(79), "return")
        self.assertEqual(bb.decide(80), "patrol")   # real recharge clears
        self.assertEqual(bb.decide(14), "sit")
        self.assertEqual(bb.decide(30), "sit")      # sit latch holds
        self.assertEqual(bb.decide(50), "return")   # then return latch

    def test_duty_cycle_windows_cycle_and_battery_veto(self):
        sched = DutyCycleScheduler(windows=[(22 * 60, 6 * 60)],  # overnight
                                   patrol_min=20, rest_min=10)
        self.assertEqual(sched.decide(23 * 60, 100), "patrol")
        self.assertEqual(sched.decide(23 * 60 + 25, 100), "rest")
        self.assertEqual(sched.decide(12 * 60, 100), "rest")  # outside
        self.assertEqual(sched.decide(23 * 60, 25), "return")  # battery wins
        self.assertEqual(sched.decide(23 * 60, 10), "sit")

    def test_apriltag_relocalization_accept_reject_confirm(self):
        rel = AprilTagRelocalizer({"dock": (0, 0, 0), "ne": (2, 2, 0)})
        est = Pose(1.0, 1.0)
        ok = rel.observe("ne", Pose(1.1, 0.9), est, confidence=0.95)
        self.assertTrue(ok.accepted and ok.trusted)
        self.assertLess(ok.drift_m, 0.1)
        # Unknown tag / low confidence: untrusted.
        self.assertFalse(rel.observe("bogus", Pose(0, 0), est).trusted)
        self.assertFalse(rel.observe("dock", Pose(0, 0), est,
                                     confidence=0.3).trusted)
        # Big jump once: rejected, untrusted (SLAM-fail guard)...
        jump = rel.observe("dock", Pose(5.0, 5.0), est)
        self.assertFalse(jump.accepted)
        self.assertFalse(jump.trusted)
        # ...same jump consistently: estimate was wrong, accept.
        jump2 = rel.observe("dock", Pose(5.05, 4.95), est)
        self.assertTrue(jump2.accepted and jump2.trusted)

    def test_recording_retention_age_size_pinned_diskfull(self):
        ret = RecordingRetention(max_age_s=100, max_bytes=1000,
                                 min_free_bytes=500)
        segs = [Segment("old", 0, 400), Segment("pinned-old", 0, 400, True),
                Segment("new", 950, 400)]
        delete, stop, _ = ret.plan_prune(segs, now=1000)
        self.assertIn("old", delete)            # aged out
        self.assertNotIn("pinned-old", delete)  # incident kept
        self.assertFalse(stop)
        # Disk full: even pruning every unpinned segment cannot reach
        # the free floor (pinned incident kept) => stop recording.
        ret2 = RecordingRetention(max_age_s=100, max_bytes=1000,
                                  min_free_bytes=5000)
        delete, stop, reason = ret2.plan_prune(segs, now=1000, free_bytes=0)
        self.assertTrue(stop)
        self.assertNotIn("pinned-old", delete)
        self.assertIn("STOP recording", reason)

    def test_thermal_guard_and_arbitrate_priority(self):
        th = ThermalGuard()
        self.assertEqual(th.decide(50), ("clear", 1.0))
        self.assertEqual(th.decide(75)[0], "warn")
        self.assertEqual(th.decide(85), ("throttle", 0.4))
        self.assertEqual(th.decide(95), ("stop", 0.0))
        self.assertEqual(th.decide(float("nan")), ("stop", 0.0))
        clear = PerceptionDecision("clear", 1.0, "")
        stop = PerceptionDecision("stop", 0.0, "")
        slow = PerceptionDecision("slow", 0.4, "")
        self.assertEqual(arbitrate("sit", clear), ("sit", 0.0))
        self.assertEqual(arbitrate("patrol", stop), ("stop", 0.0))
        self.assertEqual(arbitrate("return", slow)[0], "return")
        self.assertEqual(arbitrate("patrol", slow), ("slow", 0.4))
        self.assertEqual(arbitrate("patrol", clear, ("throttle", 0.4)),
                         ("slow", 0.4))


if __name__ == "__main__":
    unittest.main()

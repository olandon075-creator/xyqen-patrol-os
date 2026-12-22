"""Deep Cycle 2 Lane C: adversarial perception/behaviors.

Every test here pins a fail-closed property found by attacking
PerceptionPolicy / YoloHarness / arbitrate combos. Mock/sim only,
local only, no face ID, no hardware claims.
"""
import unittest

from patrol_os import (Detection, DutyCycleScheduler, Intent,
                       PerceptionPolicy, YoloHarness, apply_to_intent,
                       arbitrate)
from patrol_os.behaviors import (AprilTagRelocalizer, BatteryBehavior,
                                 RecordingRetention, Segment, ThermalGuard)
from patrol_os.perception import MAX_DETECTIONS, PerceptionDecision
from patrol_os.port import Pose


def person(dist=None, h=0.1, conf=0.9):
    return Detection("person", conf, (0.4, 0.2, 0.2, h), distance_m=dist)


CLOSE = person(0.5, h=0.7)
FAR = person(8.0, h=0.1)


class TestFlickerAndApproach(unittest.TestCase):
    def test_conf_flicker_at_threshold_still_confirms(self):
        # 0.51 / 0.49 / 0.51: 2-of-3 window confirms despite flicker.
        pol = PerceptionPolicy()
        a = pol.decide([person(0.5, conf=0.51)], 0.0, 0.0)
        b = pol.decide([person(0.5, conf=0.49)], 0.1, 0.1)
        c = pol.decide([person(0.5, conf=0.51)], 0.2, 0.2)
        self.assertEqual(a.action, "alert")
        self.assertLess(a.scale, 1.0)          # close zone: slow now
        self.assertEqual(b.action, "clear")    # below conf_min: unseen
        self.assertEqual(c.action, "stop")     # 2-of-3 confirmed

    def test_conf_exactly_at_threshold_counts(self):
        pol = PerceptionPolicy()
        pol.decide([person(0.5, conf=0.5)], 0.0, 0.0)
        self.assertEqual(pol.decide([person(0.5, conf=0.5)],
                                    0.1, 0.1).action, "stop")

    def test_unconfirmed_close_person_slows_not_full_speed(self):
        # Fast approach between frames: first sighting already in the
        # stop zone must not leave the dog at full speed for a frame.
        pol = PerceptionPolicy()
        d = pol.decide([person(0.3)], 0.0, 0.0)
        self.assertEqual(d.action, "alert")    # FP guard: no stop yet
        self.assertEqual(d.scale, pol.slow_scale)
        intent = apply_to_intent(Intent("move", vx=0.6, token="t"), d)
        self.assertAlmostEqual(intent.vx, 0.6 * pol.slow_scale)

    def test_unconfirmed_far_person_alert_full_scale(self):
        pol = PerceptionPolicy()
        d = pol.decide([FAR], 0.0, 0.0)
        self.assertEqual((d.action, d.scale), ("alert", 1.0))

    def test_fast_approach_sequence(self):
        # 8m -> 2m -> 0.5m on consecutive frames: alert, slow, stop.
        pol = PerceptionPolicy()
        seq = [pol.decide([person(d)], t, t).action
               for d, t in ((8.0, 0.0), (2.0, 0.1), (0.5, 0.2))]
        self.assertEqual(seq, ["alert", "slow", "stop"])

    def test_bbox_scale_jump_small_to_huge(self):
        pol = PerceptionPolicy()
        pol.decide([person(None, h=0.1)], 0.0, 0.0)       # far, alert
        d = pol.decide([person(None, h=0.95)], 0.1, 0.1)  # fills frame
        self.assertEqual(d.action, "stop")

    def test_far_range_cannot_override_huge_bbox(self):
        # Faulty range estimate says 8 m; bbox fills the frame.
        pol = PerceptionPolicy()
        pol.decide([person(8.0, h=0.95)], 0.0, 0.0)
        self.assertEqual(pol.decide([person(8.0, h=0.95)],
                                    0.1, 0.1).action, "stop")

    def test_tiny_bbox_cannot_override_close_range(self):
        pol = PerceptionPolicy()
        pol.decide([person(0.5, h=0.05)], 0.0, 0.0)
        self.assertEqual(pol.decide([person(0.5, h=0.05)],
                                    0.1, 0.1).action, "stop")


class TestStaleReplayFlood(unittest.TestCase):
    def test_stale_then_fresh_burst_needs_two_fresh_frames(self):
        pol = PerceptionPolicy()
        pol.decide([CLOSE], 0.0, 0.0)
        self.assertEqual(pol.decide([CLOSE], 0.1, 5.0).action, "stop")
        # stale cleared history: one fresh frame is unconfirmed again
        d = pol.decide([CLOSE], 5.0, 5.0)
        self.assertEqual(d.action, "alert")
        self.assertLess(d.scale, 1.0)
        self.assertEqual(pol.decide([CLOSE], 5.1, 5.1).action, "stop")

    def test_same_frame_burst_cannot_confirm(self):
        pol = PerceptionPolicy()
        for _ in range(5):
            d = pol.decide([CLOSE], 1.0, 1.0)
        self.assertEqual(d.action, "alert")

    def test_out_of_order_frame_stops_and_does_not_confirm(self):
        pol = PerceptionPolicy()
        pol.decide([CLOSE], 10.0, 10.0)
        d = pol.decide([CLOSE], 9.9, 10.0)   # replayed older frame
        self.assertEqual(d.action, "stop")
        self.assertIn("non-monotonic", d.reason)
        # recovery needs two fresh monotonic frames again
        self.assertEqual(pol.decide([CLOSE], 10.1, 10.1).action, "alert")
        self.assertEqual(pol.decide([CLOSE], 10.2, 10.2).action, "stop")

    def test_none_detections_is_stop_not_clear(self):
        pol = PerceptionPolicy()
        self.assertEqual(pol.decide(None, 0.0, 0.0).action, "stop")

    def test_many_detections_flood_stops_bounded(self):
        pol = PerceptionPolicy()
        flood = [Detection("dog", 0.9, (0, 0, 0.1, 0.1), 5.0)] * 100000
        d = pol.decide(flood, 0.0, 0.0)
        self.assertEqual(d.action, "stop")
        self.assertIn("cap", d.reason)
        at_cap = [Detection("dog", 0.9, (0, 0, 0.1, 0.1), 5.0)] \
            * MAX_DETECTIONS
        self.assertEqual(PerceptionPolicy().decide(at_cap, 0, 0).action,
                         "clear")

    def test_harness_caps_flood_and_counts_truncation(self):
        flood = [Detection("dog", 0.9)] * 5000
        h = YoloHarness(backend=lambda f: flood)
        out = h.detect(object())
        self.assertEqual(len(out), MAX_DETECTIONS + 1)
        self.assertEqual(h.dropped_overflow, 1)
        # and the policy stops on what the harness passed through
        self.assertEqual(PerceptionPolicy().decide(out, 0, 0).action,
                         "stop")

    def test_backend_failure_raises_never_clear(self):
        for backend in (lambda f: 1 / 0, lambda f: None,
                        lambda f: "person"):
            h = YoloHarness(backend=backend)
            with self.assertRaises(RuntimeError):
                h.detect(object())
            self.assertIsNotNone(h.last_error)


class TestConfigValidation(unittest.TestCase):
    def test_policy_bad_config_refused(self):
        for kw in (dict(conf_min=2.0), dict(conf_min=0.0),
                   dict(stop_m=5.0, slow_m=1.0), dict(stop_m=-1.0),
                   dict(stop_bbox_h=0.2, slow_bbox_h=0.9),
                   dict(stale_s=0.0), dict(confirm_frames=0),
                   dict(confirm_frames=True)):
            with self.assertRaises(ValueError, msg=str(kw)):
                PerceptionPolicy(**kw)

    def test_battery_bad_config_and_implausible_pct(self):
        with self.assertRaises(ValueError):
            BatteryBehavior(return_pct=float("nan"), sit_pct=float("nan"))
        with self.assertRaises(ValueError):
            BatteryBehavior(return_pct=10.0, sit_pct=20.0)
        self.assertEqual(BatteryBehavior().decide(999), "sit")
        self.assertEqual(BatteryBehavior().decide(-5), "sit")
        self.assertEqual(BatteryBehavior().decide(True), "sit")

    def test_thermal_bad_config_and_bool_temp(self):
        with self.assertRaises(ValueError):
            ThermalGuard(warn_c=90.0, throttle_c=80.0, critical_c=70.0)
        self.assertEqual(ThermalGuard().decide(True), ("stop", 0.0))

    def test_duty_corrupt_clock_and_windows(self):
        sched = DutyCycleScheduler()
        self.assertEqual(sched.decide(-60, 100), "rest")   # no wrap
        self.assertEqual(sched.decide(1440, 100), "rest")
        self.assertEqual(sched.decide(True, 100), "rest")
        with self.assertRaises(ValueError):
            DutyCycleScheduler(windows=[(float("nan"), 60)])


class TestArbitrationCombos(unittest.TestCase):
    def dec(self, action, scale):
        return PerceptionDecision(action, scale, "test")

    def test_thermal_person_battery_matrix(self):
        th = ThermalGuard()
        cases = [
            # schedule, perception, temp, want action, want scale
            ("sit", self.dec("clear", 1.0), 50, "sit", 0.0),
            ("sit", self.dec("stop", 0.0), 95, "sit", 0.0),
            ("return", self.dec("stop", 0.0), 50, "stop", 0.0),
            ("return", self.dec("slow", 0.4), 85, "return", 0.4),
            ("return", self.dec("alert", 0.4), 50, "return", 0.4),
            ("return", self.dec("clear", 1.0), 95, "stop", 0.0),
            ("rest", self.dec("slow", 0.4), 85, "rest", 0.0),
            ("patrol", self.dec("slow", 0.4), 85, "slow", 0.4),
            ("patrol", self.dec("clear", 1.0), 85, "slow", 0.4),
            ("patrol", self.dec("clear", 1.0), 75, "patrol", 1.0),
            ("patrol", self.dec("alert", 1.0), 50, "patrol", 1.0),
            ("patrol", self.dec("alert", 0.4), 50, "slow", 0.4),
        ]
        for sched, perc, temp, want, scale in cases:
            got = arbitrate(sched, perc, th.decide(temp))
            self.assertEqual(got, (want, scale),
                             f"{sched}/{perc.action}/{temp}C")

    def test_malformed_arbitrate_inputs_stop_not_crash(self):
        clear = self.dec("clear", 1.0)
        for args in (("patrol", None), ("patrol", self.dec("bogus", 1.0)),
                     ("patrol", clear, ("bogus", 1.0)),
                     ("patrol", clear, ("throttle",)),
                     ("patrol", clear, None),
                     ("patrol", clear, ("throttle", float("nan")))):
            got = arbitrate(*args)
            # never patrols, never moves: stop, or slow-at-0 for a
            # malformed scale (legacy-pinned label, same speed)
            self.assertIn(got[0], ("stop", "slow"), str(args))
            self.assertEqual(got[1], 0.0, str(args))

    def test_apply_unknown_action_and_bool_scale_stop(self):
        intent = Intent("move", vx=0.6, token="t")
        for d in (PerceptionDecision("patrol!!", 1.0, "x"),
                  PerceptionDecision("slow", True, "x"),
                  PerceptionDecision("slow", float("nan"), "x")):
            self.assertEqual(apply_to_intent(intent, d).kind, "stop")


class TestBehaviorsHardening(unittest.TestCase):
    def test_retention_malformed_metadata_stops_recording(self):
        ret = RecordingRetention()
        for segs, now in (([Segment("a", float("nan"), 10)], 100.0),
                          ([Segment("a", 0.0, -5)], 100.0),
                          ([Segment("a", 0.0, 10)], float("nan"))):
            delete, stop, _ = ret.plan_prune(segs, now=now,
                                             free_bytes=10 ** 12)
            self.assertEqual(delete, [])
            self.assertTrue(stop)

    def test_tag_implausible_range_and_confidence(self):
        rel = AprilTagRelocalizer({"dock": (0, 0, 0)})
        # Implied pose 100 m from the tag it supposedly saw: reject
        # even though it agrees with the estimate (small jump).
        r = rel.observe("dock", Pose(100.0, 100.0), Pose(99.5, 100.0))
        self.assertFalse(r.accepted)
        self.assertFalse(r.trusted)
        r = rel.observe("dock", Pose(0.5, 0.5), Pose(0.5, 0.5),
                        confidence=1.5)
        self.assertFalse(r.trusted)
        with self.assertRaises(ValueError):
            AprilTagRelocalizer({"dock": (float("nan"), 0, 0)})


if __name__ == "__main__":
    unittest.main()

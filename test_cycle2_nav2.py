"""Deep Cycle 2 Lane B: ROS2/Nav2 boundary replay + hardening.

Attacks: replayed/duplicated cmd_vel, out-of-order stamps, clock
skew/jump fwd/back, staleness boundary, burst flood, zero-velocity
semantics, frame_id confusion, covariance/NaN variants, cancel races
(no goal/cancel API exists — cancel is zero cmd_vel or silence), and
deterministic replay of a recorded session through bridge+governor.
Mock/sim only; rclpy absent => SIM-ONLY. Caps 0.6/0.8 untouched.
"""
import json
import math
import threading
import unittest

from patrol_os import BodyD, MockAdapter, Pose
from patrol_os.governor import MAX_SPEED, MAX_TURN
from patrol_os.nav2_bridge import ALERT_CAP, Nav2Bridge, Twist

FENCE = [(-1, -1), (3, -1), (3, 3), (-1, 3)]
NAN, INF = float("nan"), float("inf")


def make(**bridge_kw):
    a = MockAdapter()
    b = BodyD(a, geofence=FENCE, motion_token="local-only")
    b.set_deadman(True)
    return a, b, Nav2Bridge(b, token=b.governor.motion_token, **bridge_kw)


def feed(b, t, pose=Pose(1, 1)):
    b.update_voxels([], t)
    b.update_pose(pose, t)


def cmd(a, b, bridge, twist, t):
    feed(b, t)
    return bridge.on_cmd_vel(twist, now=t)


def moves(a):
    return [c for c in a.commands if c[0] == "Move"]


class TestReplayAndOrdering(unittest.TestCase):
    def test_duplicate_stamp_dropped_no_heartbeat_refresh(self):
        a, b, br = make()
        self.assertTrue(cmd(a, b, br, Twist(0.4, 0, 0, stamp=0.0), 0.0))
        for t in (0.09, 0.18, 0.27):
            self.assertFalse(cmd(a, b, br, Twist(0.4, 0, 0, stamp=0.0), t))
        self.assertEqual(br.stats["rejected_replay"], 3)
        self.assertEqual(len(moves(a)), 1)
        # Replay loop starved heartbeat: governor stops on its own.
        feed(b, 0.35)
        b.tick(0.35)
        self.assertEqual(a.names()[-1], "StopMove")

    def test_replay_after_zero_cancel_race(self):
        # Goal cancel = zero; in-flight older nonzero must not undo it.
        a, b, br = make()
        self.assertTrue(cmd(a, b, br, Twist(0.4, 0, 0, stamp=10.0), 10.0))
        self.assertTrue(cmd(a, b, br, Twist(0, 0, 0, stamp=10.1), 10.1))
        self.assertEqual(a.names()[-1], "StopMove")
        for stamp in (10.0, 10.05, 10.1):  # replay + in-flight + dup-zero-stamp move
            self.assertFalse(cmd(a, b, br, Twist(0.4, 0, 0, stamp=stamp), 10.2))
        self.assertEqual(len(moves(a)), 1)
        self.assertEqual(br.stats["rejected_replay"], 3)

    def test_out_of_order_does_not_override_newer_velocity(self):
        a, b, br = make()
        cmd(a, b, br, Twist(0.4, 0, 0, stamp=0.0), 0.0)
        cmd(a, b, br, Twist(-0.4, 0, 0, stamp=0.1), 0.1)
        self.assertFalse(cmd(a, b, br, Twist(0.4, 0, 0, stamp=0.05), 0.2))
        feed(b, 0.2)
        b.tick(0.2)
        self.assertLess(moves(a)[-1][1][0], 0)  # newer intent stands

    def test_same_stamp_zero_bypasses_replay_stop_wins(self):
        a, b, br = make()
        cmd(a, b, br, Twist(0.4, 0, 0, stamp=5.0), 5.0)
        self.assertTrue(cmd(a, b, br, Twist(0, 0, 0, stamp=5.0), 5.05))
        self.assertEqual(a.names()[-1], "StopMove")
        self.assertEqual(br.stats["zero_stops"], 1)

    def test_future_tolerance_watermark_poisoning_bounded(self):
        a, b, br = make()
        self.assertTrue(cmd(a, b, br, Twist(0.4, 0, 0, stamp=10.05), 10.0))
        self.assertFalse(cmd(a, b, br, Twist(0.4, 0, 0, stamp=10.03), 10.06))
        self.assertTrue(cmd(a, b, br, Twist(0.4, 0, 0, stamp=10.06), 10.06))

    def test_human_reset_is_only_watermark_recovery(self):
        a, b, br = make()
        cmd(a, b, br, Twist(0.4, 0, 0, stamp=10.0), 10.0)
        self.assertFalse(cmd(a, b, br, Twist(0.4, 0, 0, stamp=10.0), 10.1))
        br.reset(10.1)  # human action; governor ack remains separate
        self.assertTrue(cmd(a, b, br, Twist(0.4, 0, 0, stamp=10.0), 10.15))

    def test_require_stamp_rejects_unstamped_nonzero_not_zero(self):
        a, b, br = make(require_stamp=True)
        self.assertFalse(cmd(a, b, br, Twist(0.4, 0, 0), 0.0))
        self.assertEqual(moves(a), [])
        self.assertTrue(cmd(a, b, br, Twist(0, 0, 0), 0.1))
        # (first rejection graded-stops; stamped acceptance on fresh rig)
        a, b, br = make(require_stamp=True)
        self.assertTrue(cmd(a, b, br, Twist(0.4, 0, 0, stamp=0.2), 0.2))
        self.assertEqual(len(moves(a)), 1)


class TestClock(unittest.TestCase):
    def test_staleness_boundary_inclusive_then_epsilon_beyond(self):
        a, b, br = make()
        self.assertTrue(cmd(a, b, br, Twist(0.4, 0, 0, stamp=9.5), 10.0))
        a, b, br = make()
        self.assertFalse(cmd(a, b, br, Twist(0.4, 0, 0, stamp=9.499999), 10.0))
        a, b, br = make()
        self.assertTrue(cmd(a, b, br, Twist(0.4, 0, 0, stamp=10.05), 10.0))
        a, b, br = make()
        self.assertFalse(cmd(a, b, br, Twist(0.4, 0, 0, stamp=10.050001), 10.0))
        self.assertEqual(moves(a), [])

    def test_constant_sender_skew(self):
        a, b, br = make()  # sender +40 ms: within tolerance, monotonic
        for i in range(4):
            t = i * 0.05
            self.assertTrue(cmd(a, b, br, Twist(0.4, 0, 0, stamp=t + 0.04), t))
        a, b, br = make()  # sender +60 ms: fail-closed every time
        for i in range(3):
            t = i * 0.05
            self.assertFalse(cmd(a, b, br, Twist(0.4, 0, 0, stamp=t + 0.06), t))
        self.assertEqual(moves(a), [])
        a, b, br = make()  # sender -490 ms accepted, -510 ms rejected
        self.assertTrue(cmd(a, b, br, Twist(0.4, 0, 0, stamp=9.51), 10.0))
        a, b, br = make()
        self.assertFalse(cmd(a, b, br, Twist(0.4, 0, 0, stamp=9.49), 10.0))

    def test_clock_jump_forward_stale_and_stall(self):
        a, b, br = make()
        cmd(a, b, br, Twist(0.4, 0, 0, stamp=10.0), 10.0)
        self.assertFalse(cmd(a, b, br, Twist(0.4, 0, 0, stamp=10.1), 100.0))
        self.assertTrue(br.watchdog(100.0))
        self.assertIn("StopMove", a.names())

    def test_clock_jump_backward_holds_until_reset(self):
        a, b, br = make()
        cmd(a, b, br, Twist(0.4, 0, 0, stamp=100.0), 100.0)
        self.assertFalse(cmd(a, b, br, Twist(0.4, 0, 0, stamp=50.0), 50.0))
        self.assertEqual(a.names()[-1], "StopMove")
        self.assertFalse(cmd(a, b, br, Twist(0.4, 0, 0, stamp=50.1), 50.1))
        self.assertGreaterEqual(br.stats["rejected_clock"], 2)
        br.reset(50.2)
        # Bridge forwards again after human reset; governor's 20 Hz
        # emission gate still sees _last_move_t=100 and emits nothing
        # (fail-closed availability gap, governor-owned — see report).
        n = len(moves(a))
        self.assertTrue(cmd(a, b, br, Twist(0.4, 0, 0, stamp=50.2), 50.2))
        self.assertEqual(len(moves(a)), n)

    def test_small_backward_jitter_is_rate_not_clock_reject(self):
        a, b, br = make()
        cmd(a, b, br, Twist(0.4, 0, 0, stamp=10.0), 10.0)
        self.assertFalse(cmd(a, b, br, Twist(0.4, 0, 0, stamp=10.01), 9.99))
        self.assertEqual(br.stats["rejected_clock"], 0)
        self.assertEqual(br.stats["rejected_rate"], 1)
        # ...but a zero in the jitter window still stops promptly.
        self.assertTrue(cmd(a, b, br, Twist(0, 0, 0, stamp=10.02), 9.995))
        self.assertEqual(a.names()[-1], "StopMove")

    def test_nonfinite_now_rejected_state_unpoisoned(self):
        for bad_now in (NAN, INF, -INF, True, "0"):
            a, b, br = make()
            cmd(a, b, br, Twist(0.4, 0, 0, stamp=0.0), 0.0)
            self.assertFalse(br.on_cmd_vel(Twist(0.4, 0, 0), now=bad_now))
            self.assertEqual(br.last_cmd_t, 0.0)
            self.assertTrue(br.watchdog(2.0), bad_now)  # still functional
        a, b, br = make()
        cmd(a, b, br, Twist(0.4, 0, 0, stamp=0.0), 0.0)
        self.assertTrue(br.watchdog(NAN))  # hold, no crash
        self.assertIn("StopMove", a.names())


class TestZeroSemantics(unittest.TestCase):
    def test_zero_is_prompt_stopmove_never_move_zero(self):
        a, b, br = make()
        cmd(a, b, br, Twist(0.4, 0, 0.2, stamp=0.0), 0.0)
        self.assertTrue(cmd(a, b, br, Twist(0, 0, 0, stamp=0.05), 0.05))
        self.assertEqual(a.names()[-1], "StopMove")
        self.assertNotIn(("Move", (0.0, 0.0, 0.0)), a.commands)
        self.assertEqual(b.governor.state, "IDLE")
        # Resumable without stand/ack, and no graded sit/damp later:
        self.assertTrue(cmd(a, b, br, Twist(0.4, 0, 0, stamp=0.1), 0.1))
        self.assertEqual(a.names()[-1], "Move")
        cmd(a, b, br, Twist(0, 0, 0, stamp=0.15), 0.15)
        self.assertFalse(br.watchdog(5.0))  # intentional zero != stall
        feed(b, 5.0)
        b.tick(5.0)
        self.assertNotIn("Damp", a.names())
        self.assertNotIn("StandDown", a.names())

    def test_deadband_and_yaw_only(self):
        a, b, br = make()
        cmd(a, b, br, Twist(0.4, 0, 0, stamp=0.0), 0.0)
        cmd(a, b, br, Twist(0.005, -0.005, 0.005, stamp=0.05), 0.05)
        self.assertEqual(a.names()[-1], "StopMove")  # creep = stop
        self.assertTrue(cmd(a, b, br, Twist(0, 0, 0.5, stamp=0.1), 0.1))
        self.assertEqual(a.commands[-1], ("Move", (0.0, 0.0, 0.5)))
        cmd(a, b, br, Twist(-0.0, -0.0, -0.0, stamp=0.15), 0.15)
        self.assertEqual(a.names()[-1], "StopMove")
        self.assertTrue(cmd(a, b, br, Twist(0.02, 0, 0, stamp=0.2), 0.2))
        self.assertEqual(a.names()[-1], "Move")

    def test_zero_bypasses_blocked_but_stays_blocked(self):
        a, b, br = make()
        b.update_voxels([], 0.0)
        b.update_pose(Pose(2.95, 1.0), 0.0)  # geofence shrink -> HELD
        br.on_cmd_vel(Twist(0.4, 0, 0, stamp=0.0), now=0.0)
        self.assertTrue(br.blocked)
        self.assertTrue(cmd(a, b, br, Twist(0, 0, 0, stamp=0.1), 0.1))
        self.assertTrue(br.blocked)  # zero does not clear the latch
        self.assertFalse(cmd(a, b, br, Twist(0.4, 0, 0, stamp=0.2), 0.2))

    def test_zero_flood_coalesced(self):
        a, b, br = make()
        cmd(a, b, br, Twist(0.4, 0, 0, stamp=0.0), 0.0)
        audit_before = len(b.governor.audit.entries)
        for _ in range(100):
            self.assertTrue(br.on_cmd_vel(Twist(0, 0, 0, stamp=0.05), now=0.05))
        self.assertEqual(br.stats["zero_stops"], 1)
        self.assertEqual(a.names().count("StopMove"), 1)
        self.assertLess(len(b.governor.audit.entries) - audit_before, 5)


class TestFrameCovarianceAxes(unittest.TestCase):
    def test_frame_confusion_rejected_base_frames_accepted(self):
        for frame in ("map", "odom", "camera_link", "Base_Link", "base"):
            a, b, br = make()
            self.assertFalse(cmd(a, b, br,
                                 Twist(0.4, 0, 0, stamp=0.0, frame_id=frame), 0.0), frame)
            self.assertEqual(moves(a), [], frame)
            self.assertEqual(br.stats["rejected_frame"], 1)
        for frame in ("", "base_link", "/base_link", "base_footprint"):
            a, b, br = make()
            self.assertTrue(cmd(a, b, br,
                                Twist(0.4, 0, 0, stamp=0.0, frame_id=frame), 0.0), frame)

    def test_twiststamped_dict_parsed_with_header_stamp(self):
        a, b, br = make()
        feed(b, 10.0)
        ok = br.on_cmd_vel(
            {"header": {"frame_id": "base_link",
                        "stamp": {"sec": 10, "nanosec": 0}},
             "twist": {"linear": {"x": 0.4, "y": 0.0, "z": 0.0},
                       "angular": {"x": 0.0, "y": 0.0, "z": 0.1}}}, now=10.0)
        self.assertTrue(ok)
        self.assertEqual(a.commands[-1], ("Move", (0.4, 0.0, 0.1)))
        # Header stamp actually enforced (stale), frame actually enforced:
        a, b, br = make()
        feed(b, 10.0)
        self.assertFalse(br.on_cmd_vel(
            {"header": {"frame_id": "base_link", "stamp": {"sec": 1, "nanosec": 0}},
             "twist": {"linear": {"x": 0.4}, "angular": {"z": 0.0}}}, now=10.0))
        a, b, br = make()
        feed(b, 10.0)
        self.assertFalse(br.on_cmd_vel(
            {"header": {"frame_id": "map", "stamp": 10.0},
             "twist": {"linear": {"x": 0.4}, "angular": {"z": 0.0}}}, now=10.0))
        self.assertEqual(moves(a), [])

    def test_covariance_variants(self):
        good = [0.0] * 36
        good[0] = good[7] = good[35] = 0.01
        msg = {"header": {"frame_id": "base_link", "stamp": 0.0},
               "twist": {"twist": {"linear": {"x": 0.4}, "angular": {"z": 0.0}},
                         "covariance": good}}
        a, b, br = make()
        feed(b, 0.0)
        self.assertTrue(br.on_cmd_vel(msg, now=0.0))
        a, b, br = make()  # all-zero = ROS unknown convention
        self.assertTrue(cmd(a, b, br, Twist(0.4, 0, 0, stamp=0.0,
                                            covariance=[0.0] * 36), 0.0))
        bads = []
        for mutate in (
                lambda c: c.__setitem__(0, NAN),
                lambda c: c.__setitem__(7, INF),
                lambda c: c.__setitem__(35, -0.1),
                lambda c: c.__setitem__(0, 4.0),      # std 2 m/s: noise
                lambda c: c.__setitem__(3, "x")):
            c = [0.0] * 36
            mutate(c)
            bads.append(c)
        bads += [[0.0] * 35, [0.0] * 37, "cov", 42]
        for cov in bads:
            a, b, br = make()
            self.assertFalse(cmd(a, b, br, Twist(0.4, 0, 0, stamp=0.0,
                                                 covariance=cov), 0.0), cov)
            self.assertEqual(moves(a), [], cov)

    def test_ignored_axes_and_strict_dict_numbers(self):
        for kw in ({"linear_z": 0.5}, {"angular_x": 0.5}, {"angular_y": -0.5},
                   {"linear_z": NAN}):
            a, b, br = make()
            self.assertFalse(cmd(a, b, br, Twist(0.4, 0, 0, stamp=0.0, **kw), 0.0), kw)
            self.assertEqual(moves(a), [], kw)
        a, b, br = make()  # negligible numerical dust tolerated
        self.assertTrue(cmd(a, b, br, Twist(0.4, 0, 0, stamp=0.0,
                                            linear_z=1e-12), 0.0))
        for bad in ({"linear": {"x": True}, "angular": {"z": 0.0}},
                    {"linear": {"x": "0.4"}, "angular": {"z": 0.0}},
                    {"linear": [0.4], "angular": {"z": 0.0}},
                    {"header": [], "twist": {"linear": {"x": 0.4}}},
                    {"header": {"frame_id": 7, "stamp": 0.0},
                     "twist": {"linear": {"x": 0.4}}},
                    {"header": {"stamp": {"sec": 0, "nanosec": 10 ** 9}},
                     "twist": {"linear": {"x": 0.4}}}):
            a, b, br = make()
            feed(b, 0.0)
            self.assertFalse(br.on_cmd_vel(bad, now=0.0), bad)
            self.assertEqual(moves(a), [], bad)


class TestFloodAndConfig(unittest.TestCase):
    def test_burst_flood_rate_limited_bounded(self):
        a, b, br = make()
        feed(b, 0.0)
        results = [br.on_cmd_vel(Twist(0.4 if i % 2 else -0.4, 0, 0,
                                       stamp=i * 0.001), now=0.0)
                   for i in range(1000)]
        # First stamp 0.0 accepted; later stamps are future-dated at
        # now=0 beyond tolerance or rate-dropped — either way 1 forward.
        self.assertEqual(sum(results), 1)
        self.assertEqual(len(moves(a)), 1)
        self.assertLessEqual(len(br.alerts), ALERT_CAP)
        self.assertLess(len(b.governor.audit.entries), 20)
        # Zero still bypasses the flood instantly:
        self.assertTrue(br.on_cmd_vel(Twist(0, 0, 0, stamp=0.0), now=0.001))
        self.assertEqual(a.names()[-1], "StopMove")

    def test_burst_same_instant_alternating_direction(self):
        a, b, br = make()
        feed(b, 0.0)
        for i in range(1000):  # unstamped burst, direction flips
            br.on_cmd_vel(Twist(0.6 if i % 2 else -0.6, 0, 0), now=0.0)
        self.assertEqual(br.stats["accepted"], 1)
        self.assertEqual(br.stats["rejected_rate"], 999)
        self.assertEqual(len(moves(a)), 1)
        self.assertLess(len(b.governor.audit.entries), 20)

    def test_invalid_flood_coalesced_alerts_capped(self):
        a, b, br = make()
        feed(b, 0.0)
        for _ in range(1000):
            self.assertFalse(br.on_cmd_vel(Twist(NAN, 0, 0), now=0.0))
        self.assertEqual(br.stats["rejected_invalid"], 1000)
        self.assertEqual(a.names().count("StopMove"), 1)
        self.assertLessEqual(len(br.alerts), ALERT_CAP)
        self.assertGreater(br.alerts_dropped, 0)
        self.assertLess(len(b.governor.audit.entries), 20)

    def test_legit_20hz_stream_all_accepted(self):
        a, b, br = make()
        for i in range(20):
            t = i * 0.05
            self.assertTrue(cmd(a, b, br, Twist(0.4, 0, 0, stamp=t), t))
        self.assertEqual(br.stats["accepted"], 20)
        for _, (vx, vy, vyaw) in moves(a):
            self.assertLessEqual(math.hypot(vx, vy), MAX_SPEED + 1e-9)
            self.assertLessEqual(abs(vyaw), MAX_TURN)

    def test_bad_config_rejected(self):
        a, b, _ = make()
        tok = b.governor.motion_token
        for kw in ({"stale_s": NAN}, {"stale_s": INF}, {"stale_s": 0},
                   {"stale_s": -1}, {"stall_s": NAN}, {"stall_s": 0},
                   {"min_cmd_interval_s": -0.1}, {"min_cmd_interval_s": NAN}):
            with self.assertRaises(ValueError, msg=str(kw)):
                Nav2Bridge(b, token=tok, **kw)
        for bad_tok in ("", None, 42):
            with self.assertRaises(ValueError):
                Nav2Bridge(b, token=bad_tok)
        with self.assertRaises(TypeError):
            Nav2Bridge(object(), token=tok)

    def test_cancel_by_silence_stall_graded_stop(self):
        # No goal/cancel API: silence after moving = stall stop.
        a, b, br = make()
        cmd(a, b, br, Twist(0.4, 0, 0, stamp=0.0), 0.0)
        self.assertFalse(br.watchdog(0.5))
        self.assertTrue(br.watchdog(1.5))
        self.assertIn("StopMove", a.names())
        feed(b, 5.0)
        b.tick(5.0)
        self.assertIn("Damp", a.names())  # graded, never instant


class TestConcurrencyAndFailure(unittest.TestCase):
    def test_concurrent_duplicate_stamp_exactly_one_forward(self):
        a, b, br = make()
        feed(b, 0.0)
        errors = []

        def hammer():
            try:
                for _ in range(50):
                    br.on_cmd_vel(Twist(0.4, 0, 0, stamp=0.0), now=0.0)
            except Exception as e:  # noqa: BLE001
                errors.append(e)

        threads = [threading.Thread(target=hammer) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(br.stats["accepted"], 1)
        self.assertEqual(len(moves(a)), 1)
        self.assertTrue(b.governor.audit.verify_chain())

    def test_concurrent_unique_stamps_invariants_hold(self):
        a, b, br = make()
        errors = []

        def publisher(base):
            try:
                for i in range(50):
                    t = base + i * 0.05
                    feed(b, t)
                    br.on_cmd_vel(Twist(9.0, -9.0, 9.0, stamp=t), now=t)
            except Exception as e:  # noqa: BLE001
                errors.append(e)

        threads = [threading.Thread(target=publisher, args=(k * 0.01,))
                   for k in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        for _, (vx, vy, vyaw) in moves(a):
            self.assertLessEqual(math.hypot(vx, vy), MAX_SPEED + 1e-9)
            self.assertLessEqual(abs(vyaw), MAX_TURN)
        self.assertTrue(b.governor.audit.verify_chain())

    def test_exploding_body_fails_closed_not_crash(self):
        class ExplodingBody:
            def __init__(self):
                self.kinds = []

            def heartbeat(self, now):
                pass

            def submit(self, intent, now):
                self.kinds.append(intent.kind)
                if intent.kind == "move":
                    raise RuntimeError("boom")
                return True

            def tick(self, now):
                raise RuntimeError("tick boom")

            def state(self):
                raise RuntimeError("state boom")

        body = ExplodingBody()
        br = Nav2Bridge(body, token="t")
        self.assertFalse(br.on_cmd_vel(Twist(0.4, 0, 0, stamp=0.0), now=0.0))
        self.assertIn("hold", body.kinds)  # attempted stop after failure
        self.assertTrue(br.on_cmd_vel(Twist(0, 0, 0, stamp=0.1), now=0.1))

    def test_caller_mutation_does_not_rewrite_request(self):
        a, b, br = make()
        tw = Twist(0.4, 0, 0, stamp=0.0)
        cmd(a, b, br, tw, 0.0)
        tw.linear_x = -0.6
        self.assertEqual(br.last_requested.linear_x, 0.4)
        feed(b, 0.05)
        b.tick(0.05)
        self.assertGreater(moves(a)[-1][1][0], 0)


# Recorded session: (t, TwistStamped dict) incl. cancel + in-flight old move.
SESSION = [
    (0.00, {"header": {"frame_id": "base_link", "stamp": 0.00},
            "twist": {"linear": {"x": 0.4, "y": 0.0}, "angular": {"z": 0.1}}}),
    (0.05, {"header": {"frame_id": "base_link", "stamp": 0.05},
            "twist": {"linear": {"x": 0.5, "y": 0.1}, "angular": {"z": 0.0}}}),
    (0.10, {"header": {"frame_id": "base_link", "stamp": 0.10},
            "twist": {"linear": {"x": 0.0, "y": 0.0}, "angular": {"z": 0.0}}}),
    (0.15, {"header": {"frame_id": "base_link", "stamp": 0.07},
            "twist": {"linear": {"x": 0.6, "y": 0.0}, "angular": {"z": 0.0}}}),
    (0.20, {"header": {"frame_id": "base_link", "stamp": 0.20},
            "twist": {"linear": {"x": -0.3, "y": 0.0}, "angular": {"z": -0.2}}}),
    (0.25, {"header": {"frame_id": "base_link", "stamp": 0.25},
            "twist": {"linear": {"x": 0.0, "y": 0.0}, "angular": {"z": 0.0}}}),
]


def run_session(session, t_offset=0.0, stamp_offset=0.0):
    a, b, br = make()
    results = []
    for t, msg in session:
        msg = json.loads(json.dumps(msg))  # recorded-format round-trip
        msg["header"]["stamp"] += stamp_offset
        feed(b, t + t_offset)
        results.append(br.on_cmd_vel(msg, now=t + t_offset))
    return a, b, br, results


class TestDeterministicReplayHarness(unittest.TestCase):
    def test_recorded_session_replay_is_deterministic(self):
        a1, _, br1, r1 = run_session(SESSION)
        a2, _, br2, r2 = run_session(SESSION)
        self.assertEqual(r1, r2)
        self.assertEqual(a1.commands, a2.commands)
        # In-flight pre-cancel move (stamp 0.07 after zero at 0.10) dropped:
        self.assertEqual(r1, [True, True, True, False, True, True])
        self.assertEqual(br1.stats["rejected_replay"], 1)
        self.assertEqual(a1.names()[-1], "StopMove")
        for _, (vx, vy, vyaw) in moves(a1):
            self.assertLessEqual(math.hypot(vx, vy), MAX_SPEED + 1e-9)
            self.assertLessEqual(abs(vyaw), MAX_TURN)

    def test_replay_at_later_wall_time_all_stale_no_move(self):
        a, b, br, results = run_session(SESSION, t_offset=1000.0)
        self.assertEqual(moves(a), [])
        self.assertFalse(any(results))
        self.assertEqual(br.stats["rejected_stale"], len(SESSION))

    def test_replay_second_pass_same_bridge_no_new_move(self):
        a, b, br, _ = run_session(SESSION)
        n_moves = len(moves(a))
        # Same stamps again, now within staleness window but monotonic
        # clock: watermark drops every nonzero; zero holds again.
        for t, msg in SESSION:
            msg = json.loads(json.dumps(msg))
            feed(b, t + 0.4)
            br.on_cmd_vel(msg, now=t + 0.4)
        self.assertEqual(len(moves(a)), n_moves)

    def test_replay_with_rewritten_fresh_stamps_is_live_equivalent(self):
        # Documented residual: stamps rewritten to "now" are
        # indistinguishable from live Nav2 — governor/dead-man/geofence
        # are the backstop, bridge cannot detect this. Pinned so the
        # limitation is explicit, not accidental.
        a, b, br, results = run_session(SESSION, t_offset=1000.0,
                                        stamp_offset=1000.0)
        self.assertTrue(any(results))
        self.assertTrue(moves(a))


if __name__ == "__main__":
    unittest.main()

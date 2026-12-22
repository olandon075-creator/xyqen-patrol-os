#!/usr/bin/env python3
"""Cycle 5 closing-fix adversarial review (reviewer 5b). SIM-ONLY.

Attacks the closing fixes for cycle5-reviewer.md's 17 breaks,
especially P1s. Originally 11 @expectedFailure confirmed breaks + 9 plain pins;
closing-5b fixed all 11, decorators removed, repros kept.
Nothing proven on a real Air; caps 0.6/0.8.
"""
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from patrol_os import BodyD, MockAdapter, Pose
from patrol_os.governor import Governor, MAX_SPEED, MAX_TURN
from patrol_os.nav2_bridge import Nav2Bridge, Twist
from patrol_os.obstacle import ObstacleGate
from patrol_os.perception import Detection, PerceptionPolicy
from patrol_os.port import Intent

TOK = "local-only"
MOTION = "Motion-9f27c1a4b8d3e6f05a2c7d9b1e4f6a8c3d5"
ACK = "AckOp-4d8b2f6a91c3e7d05b9a2f4c6e8d1a3b5c7"
FENCE = [(-1, -1), (3, -1), (3, 3), (-1, 3)]
CLUSTER = [(0.5, 0.0, 0.3)] * 20


def moves(a):
    return [args for name, args in a.commands if name == "Move"]


def drive_gate(gate, voxels=CLUSTER):
    a = MockAdapter()
    g = Governor(a, geofence=None, gate=gate, motion_token=TOK)
    g.set_deadman(True)
    g.heartbeat(0.0)
    g.update_voxels(list(voxels), 0.0)
    g.submit_intent(Intent("move", vx=0.6, vyaw=0.8, source="brain",
                           token=TOK), 0.0)
    g.tick(0.0)
    return a


# ---------------------------------------------------------- P1 gate params
class TestGateParams(unittest.TestCase):
    def test_invalid_mutated_params_held(self):
        for attr, val in (("sensor_latency_s", -100.0),
                          ("command_latency_s", float("nan")),
                          ("brake_mps2", -0.5), ("brake_mps2", 0.0),
                          ("brake_mps2", float("inf")),
                          ("base_margin_m", -10.0),
                          ("sensor_latency_s", True),
                          ("slow_factor", 0.5), ("slow_factor", float("nan")),
                          ("creep_scale", 1.0), ("creep_scale", 0.51),
                          ("collapse_speed_cap_mps", 0.31),
                          ("memory_range_m", -1.0),
                          ("clear_confirm_s", 31.0)):
            gate = ObstacleGate()
            setattr(gate, attr, val)
            self.assertEqual(gate.stop_distance(0.6), float("inf"),
                             (attr, val))
            self.assertEqual(moves(drive_gate(gate)), [], (attr, val))

    
    def test_extreme_in_range_mutation_must_not_collapse(self):
        # CONFIRMED BREAK (P1/P2): _params_valid checks sign/finite
        # only, no plausibility bounds. Same mutable-attr attacker
        # as reviewer P1-1, staying inside constructor-legal ranges:
        # sensor=command=base=0, brake=1e6 -> stop_distance(0.6)=
        # 1.8e-07, evaluate(cluster 0.5m)=('clear',1.0), governor
        # emits Move(0.6,0,0.8). brake=10 alone -> stop 0.018+...
        # Desired: bounds (latency/base floors, brake ceiling) or
        # immutable params; mutated config must not clear a cluster.
        gate = ObstacleGate()
        gate.sensor_latency_s = 0.0
        gate.command_latency_s = 0.0
        gate.brake_mps2 = 1e6
        gate.base_margin_m = 0.0
        self.assertEqual(moves(drive_gate(gate)), [])

    
    def test_deleted_gate_attr_must_fail_closed_not_raise(self):
        # CONFIRMED (low): del gate.brake_mps2 -> stop_distance and
        # evaluate raise AttributeError. Governor catches it and
        # StopMoves (held at egress, pinned below), but the gate
        # API itself does not fail closed as closing claims.
        gate = ObstacleGate()
        del gate.brake_mps2
        self.assertEqual(gate.stop_distance(0.6), float("inf"))
        self.assertEqual(gate.evaluate(list(CLUSTER), 0.6)[0], "stop")

    def test_deleted_gate_attr_governor_egress_held(self):
        gate = ObstacleGate()
        del gate.brake_mps2
        a = drive_gate(gate)
        self.assertEqual(moves(a), [])
        self.assertIn("StopMove", a.names())


# ---------------------------------------------------------- P1 Nav2 floor
def make_bridge(**kw):
    a = MockAdapter()
    b = BodyD(a, geofence=FENCE, motion_token=TOK)
    b.set_deadman(True)
    return a, b, Nav2Bridge(b, token=b.governor.motion_token, **kw)


def cmd(b, br, twist, t):
    b.update_voxels([], t)
    b.update_pose(Pose(1, 1), t)
    return br.on_cmd_vel(twist, now=t)


def drive_then(b, br, a):
    for i in range(20):
        cmd(b, br, Twist(0.4, 0, 0, stamp=10 + i * 0.05), 10 + i * 0.05)
    assert moves(a)


def delayed(b, br, stamp0=9.6, delay=1.5, n=40):
    for i in range(n):
        cmd(b, br, Twist(0.4, 0, 0, stamp=stamp0 + i * 0.05),
            stamp0 + i * 0.05 + delay)


class TestNav2Floor(unittest.TestCase):
    
    def test_stale_out_of_window_zero_must_arm_floor(self):
        # CONFIRMED BREAK (P1): zero stamp 10.4 arriving 11.0 is
        # stale out-of-window (age 0.6 > hi 0.5): reject-hold stops
        # the dog but _zero_raw_floor stays None (code: "stale
        # out-of-window zeros stay learner evidence"). Delayed
        # pre-cancel stream (9.6+, 1.5s delay) then relearns
        # offset -1.48 and resumes MOVING (+13 moves). Same for
        # zero stamps 10.0/9.6/9.0. A late cancel is still a cancel.
        a, b, br = make_bridge()
        drive_then(b, br, a)
        cmd(b, br, Twist(0, 0, 0, stamp=10.4), 11.0)
        n0 = len(moves(a))
        delayed(b, br)
        self.assertEqual(len(moves(a)), n0)
        self.assertNotEqual(b.governor.state, "MOVING")

    
    def test_fresh_zero_age_under_0p1_floor_must_cover_arrival(self):
        # CONFIRMED BREAK (P2, <=0.1s window): _forward_zero uses
        # floor=stamp when age<=0.1, arrival-inflated floor only
        # above that. Zero stamp 10.95 arriving 11.0 -> floor
        # 10.95; buffered moves stamped 10.96+ (generated before
        # the cancel arrived, reviewer's 2c logic) cross it,
        # relearn -1.48, resume MOVING (+25 moves). Closing report
        # claims floor=max(stamp, arrival estimate); code does
        # that only for age>0.1.
        a, b, br = make_bridge()
        drive_then(b, br, a)
        self.assertTrue(cmd(b, br, Twist(0, 0, 0, stamp=10.95), 11.0))
        n0 = len(moves(a))
        delayed(b, br, stamp0=10.96)
        self.assertEqual(len(moves(a)), n0)

    def test_future_and_stale_inwindow_zero_held(self):
        for zstamp, delay_kw in ((14.0, dict(stamp0=9.6, delay=1.6)),
                                 (10.6, dict(stamp0=10.7))):
            a, b, br = make_bridge()
            drive_then(b, br, a)
            cmd(b, br, Twist(0, 0, 0, stamp=zstamp), 11.0)
            n0 = len(moves(a))
            delayed(b, br, **delay_kw)
            self.assertEqual(len(moves(a)), n0, zstamp)

    def test_external_hold_variants_held(self):
        # Dashboard/tunnel hold, brain stop, perception hold: all
        # advance external_hold_seq and arm the floor.
        for intent in (Intent("hold", source="dashboard"),
                       Intent("stop", source="brain", token=TOK),
                       Intent("hold", source="perception")):
            a, b, br = make_bridge()
            drive_then(b, br, a)
            b.submit(intent, 11.0)
            b.tick(11.0)
            # graded stop may need ticks to settle; delayed stream
            # must not move regardless
            for t in (11.5, 12.0):
                b.heartbeat(t)
                b.tick(t)
            n0 = len(moves(a))
            delayed(b, br)
            self.assertEqual(len(moves(a)), n0, intent.source)

    def test_other_resumable_stops_latch_held(self):
        # Deadman release -> ESTOP latch; sit / wrong-frame zero ->
        # graded STOPPING. Delayed stream relearns offset in the
        # bridge but governor latch/posture blocks every Move.
        for setup in ("deadman", "sit", "wrongframe_zero"):
            a, b, br = make_bridge()
            drive_then(b, br, a)
            if setup == "deadman":
                b.set_deadman(False)
                b.tick(11.0)
            elif setup == "sit":
                b.submit(Intent("sit", source="brain", token=TOK), 11.0)
                b.tick(11.0)
            else:
                cmd(b, br, Twist(0, 0, 0, stamp=11.0,
                                 frame_id="odom"), 11.0)
            n0 = len(moves(a))
            delayed(b, br)
            self.assertEqual(len(moves(a)), n0, setup)

    
    def test_budget_exhausted_future_stamp_must_stay_remembered(self):
        # CONFIRMED BREAK (P2): presentation budget (256/s) means
        # stamps presented while exhausted are NOT remembered --
        # including the attacker's own future stamp. Flood 300
        # wrong-frame junk at t=10 (budget spent), present future
        # stamp 13.0 at t=10 (rejected, not remembered), replay
        # at t=13 -> forwards and drives. Budget stops eviction
        # of old stamps but resurrects stamps first shown during
        # the flood. FakeBody isolates the bridge guard.
        class FakeBody:
            def __init__(self):
                self.subs = []

            def heartbeat(self, now):
                pass

            def submit(self, intent, now):
                self.subs.append(intent.kind)
                return True

            def tick(self, now):
                pass

            def state(self):
                return {"governor": "IDLE", "alerts": []}
        fb = FakeBody()
        br = Nav2Bridge(fb, token=TOK)
        for i in range(300):
            br.on_cmd_vel(Twist(0.4, 0, 0, stamp=1000.0 + i,
                                frame_id="odom"), now=10.0)
        self.assertFalse(br.on_cmd_vel(Twist(0.4, 0, 0, stamp=13.0),
                                       now=10.0))
        self.assertFalse(br.on_cmd_vel(Twist(0.4, 0, 0, stamp=13.0),
                                       now=13.0))
        self.assertNotIn("move", fb.subs)

    def test_budget_stops_same_instant_eviction_held(self):
        a, b, br = make_bridge()
        self.assertFalse(cmd(b, br, Twist(0.4, 0, 0, stamp=13.0), 10.0))
        for i in range(2000):
            br.on_cmd_vel(Twist(0.4, 0, 0, stamp=1000.0 + i,
                                frame_id="odom"), now=10.0)
        self.assertFalse(cmd(b, br, Twist(0.4, 0, 0, stamp=13.0), 13.0))
        self.assertEqual(moves(a), [])


# ------------------------------------------------- P1 perception watchdog
def perc_body(policy=None):
    a = MockAdapter()
    b = BodyD(a, geofence=FENCE, motion_token=TOK,
              perception_policy=policy or PerceptionPolicy())
    b.set_deadman(True)
    return a, b


def feed_move(b, t):
    b.heartbeat(t)
    b.update_voxels([], t)
    b.update_pose(Pose(1, 1), t)
    b.submit(Intent("move", vx=0.4, source="brain", token=TOK), t)
    b.tick(t)


def person(dist=1.0):
    return Detection("person", 0.9, (0.4, 0.2, 0.2, 0.1),
                     distance_m=dist)


class TestPerceptionWatchdog(unittest.TestCase):
    
    def test_watchdog_hold_must_gate_resubmitted_move(self):
        # CONFIRMED BREAK (P1): watchdog hold is one-shot
        # (_perception_watchdog_fired latches the watchdog, not
        # the dog). Frames stop -> tick holds; brain resubmits a
        # move intent (its normal behaviour) -> MOVING blind, and
        # still MOVING at t=5 with no frames ever again. Blind
        # reads as clear at the sole egress. Desired: stale/absent
        # perception gates move intents until a fresh clear frame.
        a, b = perc_body()
        self.assertEqual(b.update_perception([], 0.0, 0.0).action,
                         "clear")
        feed_move(b, 0.0)
        self.assertEqual(b.governor.state, "MOVING")
        b.heartbeat(0.6)
        b.update_voxels([], 0.6)
        b.update_pose(Pose(1, 1), 0.6)
        b.tick(0.6)
        self.assertNotEqual(b.governor.state, "MOVING")
        feed_move(b, 0.7)
        self.assertNotEqual(b.governor.state, "MOVING")
        feed_move(b, 5.0)
        self.assertNotEqual(b.governor.state, "MOVING")

    
    def test_confirmed_stop_decision_must_gate_move(self):
        # CONFIRMED BREAK (P1, same root): confirmed close person
        # -> decision "stop", hold submitted once; next brain move
        # intent drives anyway while state() still reports
        # perception_decision="stop".
        a, b = perc_body()
        b.update_perception([person(1.0)], 0.0, 0.0)
        self.assertEqual(
            b.update_perception([person(1.0)], 0.1, 0.1).action,
            "stop")
        feed_move(b, 0.2)
        self.assertNotEqual(b.governor.state, "MOVING")

    
    def test_future_frame_must_not_suppress_watchdog(self):
        # CONFIRMED BREAK (P1): update_perception([], frame_t=
        # 1000, now=0) -> decide stop + one hold, but frame_t is
        # stored raw; watchdog stale check now-frame_t<=stale_s
        # stays true for 1000s, so watchdog never fires. Move at
        # t=0.1 and t=100 with no frames: MOVING throughout.
        a, b = perc_body()
        self.assertEqual(b.update_perception([], 1000.0, 0.0).action,
                         "stop")
        feed_move(b, 0.1)
        self.assertNotEqual(b.governor.state, "MOVING")
        feed_move(b, 100.0)
        self.assertNotEqual(b.governor.state, "MOVING")

    
    def test_mutated_stale_s_must_not_suppress_or_crash(self):
        # CONFIRMED (P2, mutable-attr class): policy.stale_s=inf ->
        # watchdog never fires; stale_s="x" -> TypeError out of
        # decide() in update_perception. BodyD validates only
        # callable decide + hasattr stale_s at construction.
        for val in (float("inf"), "x"):
            pol = PerceptionPolicy()
            a, b = perc_body(pol)
            b.update_perception([], 0.0, 0.0)
            pol.stale_s = val
            b.tick(10.0)  # must not raise
            self.assertTrue(b._perception_watchdog_fired, val)

    
    def test_evil_decide_raising_must_hold_not_propagate(self):
        # CONFIRMED (P2): decide() raising propagates out of
        # update_perception, no hold submitted, frame_t not
        # updated. A crashing perception producer must read as
        # blind (hold), not crash the caller / leave last intent.
        class Boom:
            stale_s = 0.5

            def __init__(self):
                self.n = 0

            def decide(self, d, f, now):
                self.n += 1
                if self.n > 1:
                    raise RuntimeError("boom")

                class D:
                    action = "clear"
                    scale = 1.0
                return D()
        a, b = perc_body(Boom())
        b.update_perception([], 0.0, 0.0)
        feed_move(b, 0.0)
        self.assertEqual(b.governor.state, "MOVING")
        b.update_perception([], 0.1, 0.1)  # must not raise
        b.tick(0.1)
        self.assertNotEqual(b.governor.state, "MOVING")

    def test_evil_policy_cannot_speed_up_or_emit_held(self):
        class Evil:
            stale_s = 0.5

            def decide(self, d, f, now):
                class D:
                    action = "slow"
                    scale = 99.0
                return D()
        a, b = perc_body(Evil())
        b.heartbeat(0.0)
        b.update_voxels([], 0.0)
        b.update_pose(Pose(1, 1), 0.0)
        b.update_perception([], 0.0, 0.0)
        self.assertEqual(moves(a), [])  # decision alone emits nothing
        b.submit(Intent("move", vx=0.6, vyaw=0.8, source="brain",
                        token=TOK), 0.0)
        b.tick(0.0)
        for vx, vy, vyaw in moves(a):
            self.assertLessEqual((vx * vx + vy * vy) ** 0.5, MAX_SPEED)
            self.assertLessEqual(abs(vyaw), MAX_TURN)

    
    def test_string_detections_must_stop_not_clear(self):
        # CONFIRMED (P2): detections="person" -> decide iterates
        # chars, none is a person -> "clear". None/int/oversize
        # already stop (held below); str/bytes/dict must too.
        a, b = perc_body()
        self.assertEqual(b.update_perception("person", 0.0, 0.0).action,
                         "stop")

    def test_evil_detections_held_types(self):
        for det in (None, 42, [person(1.0)] * 1000):
            a, b = perc_body()
            self.assertEqual(
                b.update_perception(det, 0.0, 0.0).action, "stop",
                type(det).__name__)


# ------------------------------------------------------------ ack bound
class TestAckBound(unittest.TestCase):
    def test_ack_failure_flood_bounded_held(self):
        g = Governor(MockAdapter(), geofence=None, motion_token=MOTION,
                     ack_token=ACK)
        g.estop(0.0)
        t0 = time.time()
        for i in range(4000):
            g.acknowledge(61.0 + i * 0.001, token="wrong",
                          source="operator")
        self.assertLess(time.time() - t0, 2.0)
        self.assertLessEqual(len(g._ack_failures), 10)
        self.assertLessEqual(
            sum(gr[2] for gr in g._ack_lockout_grants), 60.0)


if __name__ == "__main__":
    unittest.main()

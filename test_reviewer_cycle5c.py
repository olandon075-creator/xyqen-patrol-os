#!/usr/bin/env python3
"""Cycle 5 closing-5b adversarial review (reviewer 5c). SIM-ONLY.

Attacks the closing-5b fixes: perception move-gating in BodyD, gate
plausibility bounds, Nav2 cancel-floor exemptions (zero-teaches-offset,
blocked learning), overflow poison. Plain tests = held;
@expectedFailure = confirmed break with repro. Nothing proven on a
real Air; caps 0.6/0.8. Direct-governor in-process bypass is a known
trust-boundary residual, not re-reported here.
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from patrol_os import BodyD, MockAdapter, Pose
from patrol_os.governor import MAX_SPEED, MAX_TURN
from patrol_os.nav2_bridge import Nav2Bridge, Twist
from patrol_os.obstacle import ObstacleGate
from patrol_os.perception import Detection, PerceptionPolicy
from patrol_os.port import Intent

TOK = "local-only"
FENCE = [(-1, -1), (3, -1), (3, 3), (-1, 3)]
CLUSTER = [(0.5, 0.0, 0.3)] * 20


def moves(a):
    return [args for name, args in a.commands if name == "Move"]


# ------------------------------------------------------------- perception
def perc_body(policy=None):
    a = MockAdapter()
    b = BodyD(a, geofence=FENCE, motion_token=TOK,
              perception_policy=policy or PerceptionPolicy())
    b.set_deadman(True)
    return a, b


def feed(b, t, vx=0.4):
    b.heartbeat(t)
    b.update_voxels([], t)
    b.update_pose(Pose(1, 1), t)
    ok = b.submit(Intent("move", vx=vx, source="brain", token=TOK), t)
    b.tick(t)
    return ok


def person(dist=1.0):
    return Detection("person", 0.9, (0.4, 0.2, 0.2, 0.1),
                     distance_m=dist)


class TestPerceptionGatingHeld(unittest.TestCase):
    def test_absent_stale_stop_gate_and_resume_paths(self):
        # Absent: no frame ever -> move gated.
        a, b = perc_body()
        feed(b, 0.0)
        self.assertEqual(moves(a), [])
        # Fresh clear resumes; going stale re-gates resubmits.
        b.update_perception([], 0.1, 0.1)
        feed(b, 0.1)
        self.assertEqual(b.governor.state, "MOVING")
        feed(b, 5.0)
        self.assertNotEqual(b.governor.state, "MOVING")
        # One fresh clear frame after stale resumes (intended).
        b.update_perception([], 5.1, 5.1)
        feed(b, 5.15)
        self.assertEqual(b.governor.state, "MOVING")
        # Confirmed stop: one empty frame must NOT resume
        # (clear-hold), second distinct empty does (intended).
        a, b = perc_body()
        b.update_perception([person()], 0.0, 0.0)
        self.assertEqual(
            b.update_perception([person()], 0.1, 0.1).action, "stop")
        feed(b, 0.15)
        self.assertEqual(moves(a), [])
        self.assertEqual(b.update_perception([], 0.2, 0.2).action,
                         "stop")
        feed(b, 0.25)
        self.assertEqual(moves(a), [])
        self.assertEqual(b.update_perception([], 0.3, 0.3).action,
                         "clear")
        feed(b, 0.35)
        self.assertEqual(b.governor.state, "MOVING")

    def test_future_crash_mutated_stale_held(self):
        a, b = perc_body()
        self.assertEqual(b.update_perception([], 1000.0, 0.0).action,
                         "stop")
        feed(b, 0.1)
        feed(b, 100.0)
        self.assertEqual(moves(a), [])
        for val in (float("inf"), "x", -1.0, True):
            pol = PerceptionPolicy()
            a, b = perc_body(pol)
            b.update_perception([], 0.0, 0.0)
            pol.stale_s = val
            b.tick(10.0)  # must not raise
            feed(b, 10.0)
            self.assertNotEqual(b.governor.state, "MOVING", val)

        class Boom:
            stale_s = 0.5

            def decide(self, d, f, now):
                raise RuntimeError("boom")
        a, b = perc_body(Boom())
        self.assertEqual(b.update_perception([], 0.0, 0.0).action,
                         "stop")
        feed(b, 0.0)
        self.assertEqual(moves(a), [])

    def test_tick_late_and_crash_restart_held(self):
        # Move submitted while fresh, first tick long after stale:
        # watchdog/request_stop in tick must pre-empt emission.
        a, b = perc_body()
        b.update_perception([], 0.0, 0.0)
        b.heartbeat(0.0)
        b.update_voxels([], 0.0)
        b.update_pose(Pose(1, 1), 0.0)
        self.assertTrue(b.submit(
            Intent("move", vx=0.4, source="brain", token=TOK), 0.0))
        b.heartbeat(10.0)
        b.update_voxels([], 10.0)
        b.update_pose(Pose(1, 1), 10.0)
        b.tick(10.0)
        self.assertEqual(moves(a), [])
        # Crash/restart: pre-crash clear frame is stale by restart
        # time; perception state must not resurrect motion.
        a, b = perc_body()
        b.update_perception([], 0.0, 0.0)
        feed(b, 0.0)
        self.assertEqual(b.governor.state, "MOVING")
        n0 = len(moves(a))
        b.crash()
        self.assertIsNone(b.update_perception([], 50.0, 50.0))
        b.restart(50.0)
        self.assertTrue(b._perception_blocked(50.0))
        feed(b, 50.1)
        self.assertEqual(len(moves(a)), n0)
        self.assertNotEqual(b.governor.state, "MOVING")

    def test_slow_alert_do_not_gate_but_caps_hold(self):
        # Documented residual: slow/alert scaling is not wired into
        # BodyD intents (brain must apply it); gate only stops.
        # Pin that egress still respects caps 0.6/0.8.
        for dist, want in ((2.0, "slow"), (10.0, "alert")):
            a, b = perc_body()
            b.update_perception([person(dist)], 0.0, 0.0)
            d = b.update_perception([person(dist)], 0.1, 0.1)
            self.assertEqual(d.action, want)
            b.heartbeat(0.2)
            b.update_voxels([], 0.2)
            b.update_pose(Pose(1, 1), 0.2)
            b.submit(Intent("move", vx=0.6, vyaw=0.8, source="brain",
                            token=TOK), 0.2)
            b.tick(0.2)
            for vx, vy, vyaw in moves(a):
                self.assertLessEqual((vx * vx + vy * vy) ** 0.5,
                                     MAX_SPEED)
                self.assertLessEqual(abs(vyaw), MAX_TURN)

    
    def test_mutated_policy_params_must_read_blind(self):
        # CONFIRMED BREAK (P2, same mutable-attr class as 5b
        # stale_s/gate params): only stale_s is revalidated.
        # conf_min=NaN or >1 -> close person never counts -> clear
        # + MOVING; confirm_frames=999 -> alert forever + MOVING.
        # Desired: decide()/BodyD validate policy params fail-closed.
        for attr, val in (("conf_min", float("nan")),
                          ("conf_min", 2.0),
                          ("confirm_frames", 999)):
            pol = PerceptionPolicy()
            a, b = perc_body(pol)
            setattr(pol, attr, val)
            b.update_perception([person(0.5)], 0.0, 0.0)
            d = b.update_perception([person(0.5)], 0.1, 0.1)
            self.assertEqual(d.action, "stop", (attr, val))
            feed(b, 0.2)
            self.assertNotEqual(b.governor.state, "MOVING",
                                (attr, val))

    
    def test_mutated_policy_zones_must_read_blind(self):
        # CONFIRMED BREAK (P2, same root): stop/slow zones mutated
        # to 0 -> confirmed 0.5 m person only alerts, move drives.
        pol = PerceptionPolicy()
        a, b = perc_body(pol)
        pol.stop_m_eff = pol.slow_m_eff = 0.0
        pol.stop_bbox_h_eff = pol.slow_bbox_h_eff = 2.0
        b.update_perception([person(0.5)], 0.0, 0.0)
        d = b.update_perception([person(0.5)], 0.1, 0.1)
        self.assertEqual(d.action, "stop")
        feed(b, 0.2)
        self.assertNotEqual(b.governor.state, "MOVING")

    
    def test_mutated_stale_s_to_bound_must_not_extend_blindness(self):
        # CONFIRMED (P3): stale_s mutated 0.5 -> 5.0 (the allowed
        # bound) is accepted; dog drives at t=4 with last frame t=0.
        # Config mutation must not widen the configured horizon.
        pol = PerceptionPolicy()
        a, b = perc_body(pol)
        b.update_perception([], 0.0, 0.0)
        pol.stale_s = 5.0
        feed(b, 4.0)
        self.assertNotEqual(b.governor.state, "MOVING")

    
    def test_trick_stand_must_gate_while_perception_stop(self):
        # CONFIRMED (P3): move-gating is move-only. While perception
        # is absent/confirmed-stop/stale, trick (hello/stretch) and
        # stand still actuate immediately at submit. Actuating kinds
        # should gate like move (stand-for-recovery may need an
        # explicit carve-out, trick does not).
        for setup in ("absent", "stop", "stale"):
            a, b = perc_body()
            b.heartbeat(0.0)
            b.update_voxels([], 0.0)
            b.update_pose(Pose(1, 1), 0.0)
            t = 0.0
            if setup == "stop":
                b.update_perception([person()], 0.0, 0.0)
                b.update_perception([person()], 0.1, 0.1)
                t = 0.2
            elif setup == "stale":
                b.update_perception([], 0.0, 0.0)
                t = 5.0
            b.heartbeat(t)
            b.update_voxels([], t)
            b.update_pose(Pose(1, 1), t)
            self.assertFalse(b.submit(
                Intent("trick", trick="hello", source="brain",
                       token=TOK), t), setup)
            self.assertNotIn("Trick", a.names(), setup)


# ------------------------------------------------------------------- gate
class TestGateBounds(unittest.TestCase):
    def test_plausibility_edges_and_beyond(self):
        # Edge-of-bound config via constructor (5d: post-construction
        # loosening mutation now fails closed, tighten-only).
        g = ObstacleGate(sensor_latency_s=0.05, command_latency_s=0.05,
                         brake_mps2=2.0, base_margin_m=0.10)
        self.assertAlmostEqual(g.stop_distance(0.6), 0.25)
        for attr, val in (("sensor_latency_s", 0.049),
                          ("command_latency_s", 0.0),
                          ("brake_mps2", 2.01),
                          ("base_margin_m", 0.099),
                          ("slow_factor", 0.99),
                          ("creep_scale", 0.51)):
            g = ObstacleGate()
            setattr(g, attr, val)
            self.assertEqual(g.stop_distance(0.6), float("inf"),
                             (attr, val))
            self.assertEqual(g.evaluate(list(CLUSTER), 0.6)[0],
                             "stop", (attr, val))
        g = ObstacleGate()
        del g.brake_mps2
        self.assertEqual(g.stop_distance(0.6), float("inf"))

    
    def test_mutated_int_params_must_fail_closed(self):
        # CONFIRMED BREAK (P2): _params_valid ignores the int
        # params. clear_confirm_frames=0 (constructor requires
        # >=1) + clear_confirm_s=0 -> remembered wall vanish
        # clears on the FIRST absent frame at full scale.
        # memory_hold+creep=0 likewise skips collapsed hold stage.
        g = ObstacleGate()
        wall = ([(0.5, y, 0.3) for y in
                 [i * 0.1 - 0.5 for i in range(11)]]
                + [(2.0, y, 0.3) for y in
                   [i * 0.2 - 1 for i in range(11)]])
        for i in range(5):
            g.evaluate(list(wall), 0.6, now_s=i * 0.1)
        g.clear_confirm_frames = 0
        g.clear_confirm_s = 0.0
        bg = ([(2.0, y, 0.3) for y in [i * 0.2 - 1 for i in range(11)]]
              + [(3.0, y, 0.3) for y in
                 [i * 0.2 - 1 for i in range(11)]])
        action, scale, _ = g.evaluate(list(bg), 0.6, now_s=1.0)
        self.assertNotEqual((action, scale), ("clear", 1.0))

    
    def test_deleted_int_attr_must_fail_closed_not_raise(self):
        # CONFIRMED (low): del memory_ttl_frames/min_baseline_points
        # -> evaluate raises AttributeError (governor egress still
        # StopMoves, held in 5b; gate API itself must fail closed).
        for attr in ("memory_ttl_frames", "min_baseline_points"):
            g = ObstacleGate()
            delattr(g, attr)
            self.assertEqual(g.evaluate(list(CLUSTER), 0.6)[0],
                             "stop", attr)


# ------------------------------------------------------------------- Nav2
def make_bridge(**kw):
    a = MockAdapter()
    b = BodyD(a, geofence=FENCE, motion_token=TOK)
    b.set_deadman(True)
    return a, b, Nav2Bridge(b, token=TOK, **kw)


def cmd(b, br, twist, t):
    b.update_voxels([], t)
    b.update_pose(Pose(1, 1), t)
    return br.on_cmd_vel(twist, now=t)


def drive_then(b, br, a):
    for i in range(20):
        cmd(b, br, Twist(0.4, 0, 0, stamp=10 + i * 0.05), 10 + i * 0.05)
    assert moves(a)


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


class TestNav2FloorExemptions(unittest.TestCase):
    def test_delayed_nonzero_without_zero_teach_held(self):
        a, b, br = make_bridge()
        drive_then(b, br, a)
        cmd(b, br, Twist(0, 0, 0, stamp=11.0), 11.0)
        n0 = len(moves(a))
        for i in range(40):
            cmd(b, br, Twist(0.4, 0, 0, stamp=9.6 + i * 0.05),
                11.1 + i * 0.05)
        self.assertEqual(len(moves(a)), n0)
        # Legit fresh in-window stamp after cancel resumes at once.
        cmd(b, br, Twist(0.4, 0, 0, stamp=13.2), 13.2)
        self.assertGreater(len(moves(a)), n0)

    
    def test_zero_teaches_offset_then_delayed_nonzero(self):
        # CONFIRMED BREAK (P1): cancel zero stamp 11.0 arms floor
        # ~13.25. Delayed zeros (stamps 9.6+, age 1.5 s) are exempt
        # from the floor and teach offset -1.48. Delayed nonzero
        # stamps 10.6+ (pre-cancel, below floor ~14.05) then arrive
        # in-window under the learned offset and DRIVE (+12 moves):
        # floor only gates rebase learning, not in-window nonzero
        # after a zero-taught rebase. Desired: nonzero at/below the
        # cancel floor stays dropped until stamps cross it (the
        # bounded legit step-back resume 5b already accepts).
        a, b, br = make_bridge()
        drive_then(b, br, a)
        cmd(b, br, Twist(0, 0, 0, stamp=11.0), 11.0)
        n0 = len(moves(a))
        for i in range(20):
            cmd(b, br, Twist(0, 0, 0, stamp=9.6 + i * 0.05),
                11.1 + i * 0.05)
        self.assertAlmostEqual(br.clock_offset_s, -1.48, places=2)
        for i in range(20):
            cmd(b, br, Twist(0.4, 0, 0, stamp=10.6 + i * 0.05),
                12.1 + i * 0.05)
        self.assertEqual(len(moves(a)), n0)
        self.assertNotEqual(b.governor.state, "MOVING")

    
    def test_blocked_learning_then_reset_must_not_resume_delayed(self):
        # CONFIRMED BREAK (P2): cancel, ESTOP -> bridge BLOCKED,
        # delayed stream learns offset under the blocked exemption
        # (no motion, held). Human reset+ack+stand (recovery) also
        # discards the cancel floor, so the same still-arriving
        # delayed stream relearns in ~0.75 s and drives (+25 moves)
        # with no fresh sender command. Desired: cancel floor (or
        # equivalent) survives bridge reset; reset docstring does
        # not mention clearing it.
        a, b, br = make_bridge()
        drive_then(b, br, a)
        cmd(b, br, Twist(0, 0, 0, stamp=11.0), 11.0)
        n0 = len(moves(a))
        b.estop(11.0)
        for t in (11.5, 12.0, 13.0):
            b.heartbeat(t)
            b.tick(t)
        cmd(b, br, Twist(0.4, 0, 0, stamp=13.0), 13.0)
        self.assertTrue(br.blocked)
        for i in range(30):
            cmd(b, br, Twist(0.4, 0, 0, stamp=11.6 + i * 0.05),
                13.1 + i * 0.05)
        self.assertEqual(len(moves(a)), n0)  # blocked: held
        br.reset(15.0)
        b.heartbeat(15.0)
        b.update_voxels([], 15.0)
        b.update_pose(Pose(1, 1), 15.0)
        self.assertTrue(b.acknowledge(15.0))
        self.assertTrue(b.submit(
            Intent("stand", source="brain", token=TOK), 15.0))
        for i in range(40):
            cmd(b, br, Twist(0.4, 0, 0, stamp=15.6 + i * 0.05),
                17.1 + i * 0.05)
        self.assertEqual(len(moves(a)), n0)


class TestOverflowPoison(unittest.TestCase):
    def _poisoned(self):
        fb = FakeBody()
        br = Nav2Bridge(fb, token=TOK)
        for i in range(300):
            br.on_cmd_vel(Twist(0.4, 0, 0, stamp=1000.0 + i,
                                frame_id="odom"), now=10.0)
        assert br._overflow_poison_max is not None
        return fb, br

    def test_poison_holds_replay_zero_bypasses_crossed_resumes(self):
        fb, br = self._poisoned()
        # Legit fresh stamp at/below poison max: dropped (fail
        # closed availability cost, documented in 5b).
        self.assertFalse(br.on_cmd_vel(Twist(0.4, 0, 0, stamp=10.0),
                                       now=10.0))
        self.assertNotIn("move", fb.subs)
        # Zero still forwards under poison (stop never filtered).
        self.assertTrue(br.on_cmd_vel(Twist(0, 0, 0, stamp=10.1),
                                      now=10.1))
        # Sender time crossing the poison max resumes legit motion.
        crossed = br._overflow_poison_max + 0.05
        self.assertTrue(br.on_cmd_vel(
            Twist(0.4, 0, 0, stamp=crossed), now=crossed))
        self.assertIn("move", fb.subs)

    def test_poison_reset_restores_legit(self):
        fb, br = self._poisoned()
        self.assertFalse(br.on_cmd_vel(Twist(0.4, 0, 0, stamp=10.0),
                                       now=10.0))
        br.reset(10.0)
        self.assertIsNone(br._overflow_poison_max)
        self.assertTrue(br.on_cmd_vel(Twist(0.4, 0, 0, stamp=10.05),
                                      now=10.05))
        self.assertIn("move", fb.subs)

    def test_poison_require_stamp_unstamped_held(self):
        fb = FakeBody()
        br = Nav2Bridge(fb, token=TOK, require_stamp=True)
        for i in range(300):
            br.on_cmd_vel(Twist(0.4, 0, 0, stamp=1000.0 + i,
                                frame_id="odom"), now=10.0)
        self.assertFalse(br.on_cmd_vel(Twist(0.4, 0, 0, stamp=None),
                                       now=10.0))
        self.assertNotIn("move", fb.subs)


if __name__ == "__main__":
    unittest.main()

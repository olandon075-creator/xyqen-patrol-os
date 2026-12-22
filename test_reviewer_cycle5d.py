#!/usr/bin/env python3
"""Cycle 5 closing-5c adversarial review (reviewer 5d). SIM-ONLY.

Attacks the closing-5c fixes: Nav2 cancel-floor epoch (accepted-move
clearing, reset survival, zero-teach drop, candidate restart),
perception param validation + stale shrink-only + trick gating, gate
int params. Plain tests = held; @expectedFailure = confirmed break
with repro. Caps 0.6/0.8. Known residuals (in-process trust,
slow/alert not gating, stand carve-out) not re-reported.
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from patrol_os import BodyD, MockAdapter, Pose
from patrol_os.nav2_bridge import Nav2Bridge, Twist
from patrol_os.obstacle import ObstacleGate
from patrol_os.perception import Detection, PerceptionPolicy
from patrol_os.port import Intent

TOK = "local-only"
FENCE = [(-1, -1), (3, -1), (3, 3), (-1, 3)]
CLUSTER = [(0.5, 0.0, 0.3)] * 20


def moves(a):
    return [args for name, args in a.commands if name == "Move"]


# ------------------------------------------------------------------ Nav2
def make_bridge(perception=False):
    a = MockAdapter()
    kw = {"perception_policy": PerceptionPolicy()} if perception else {}
    b = BodyD(a, geofence=FENCE, motion_token=TOK, **kw)
    b.set_deadman(True)
    return a, b, Nav2Bridge(b, token=TOK)


def cmd(b, br, twist, t):
    b.update_voxels([], t)
    b.update_pose(Pose(1, 1), t)
    return br.on_cmd_vel(twist, now=t)


def drive_then(b, br, a):
    for i in range(20):
        cmd(b, br, Twist(0.4, 0, 0, stamp=10 + i * 0.05), 10 + i * 0.05)
    assert moves(a)


def delayed_zero_teach(b, br, stamp0=9.6, t0=11.1, n=20):
    for i in range(n):
        cmd(b, br, Twist(0, 0, 0, stamp=stamp0 + i * 0.05),
            t0 + i * 0.05)


def delayed_nonzero(b, br, stamp0=10.6, t0=12.1, n=20):
    for i in range(n):
        cmd(b, br, Twist(0.4, 0, 0, stamp=stamp0 + i * 0.05),
            t0 + i * 0.05)


class TestNav2Epoch(unittest.TestCase):
    def test_zero_teach_drop_interleaved_and_second_cancel(self):
        # Held: interleaving delayed nonzero with the teaching zeros
        # does not sneak one through, and a second cancel after the
        # rebase (floor_offset still the pre-rebase offset) keeps
        # below-floor nonzero dropped.
        a, b, br = make_bridge()
        drive_then(b, br, a)
        cmd(b, br, Twist(0, 0, 0, stamp=11.0), 11.0)
        n0 = len(moves(a))
        for i in range(20):
            cmd(b, br, Twist(0, 0, 0, stamp=9.6 + i * 0.05),
                11.1 + i * 0.05)
            cmd(b, br, Twist(0.4, 0, 0, stamp=10.6 + i * 0.05),
                11.12 + i * 0.05)
        self.assertEqual(len(moves(a)), n0)
        cmd(b, br, Twist(0, 0, 0, stamp=10.7), 12.2)  # 2nd cancel
        delayed_nonzero(b, br, stamp0=11.0, t0=12.6)
        self.assertEqual(len(moves(a)), n0)
        self.assertNotEqual(b.governor.state, "MOVING")

    def test_candidate_restart_crossing_needs_fresh_span(self):
        # Held: below-floor nonzero evidence is discarded per sample;
        # when the delayed stream's stamps cross the floor it still
        # needs a full observation span before any rebase/drive, so
        # the first crossing samples do not move the dog.
        a, b, br = make_bridge()
        drive_then(b, br, a)
        cmd(b, br, Twist(0, 0, 0, stamp=11.0), 11.0)
        floor = br._zero_raw_floor
        n0 = len(moves(a))
        # Delayed (1.5 s) nonzero stream crossing the floor.
        t = floor + 1.5
        for i in range(6):  # stamps floor+0.05 .. +0.30
            cmd(b, br, Twist(0.4, 0, 0, stamp=floor + 0.05 + i * 0.05),
                t + 0.05 + i * 0.05)
        self.assertEqual(len(moves(a)), n0)

    def test_reset_valid_then_zero_teach_still_dropped(self):
        # Held: valid-now reset re-arms floor + floor_offset=initial;
        # zero-teaching after reset does not reopen below-floor
        # nonzero (the 5c reset-survival fix, zero-teach variant).
        a, b, br = make_bridge()
        drive_then(b, br, a)
        cmd(b, br, Twist(0, 0, 0, stamp=11.0), 11.0)
        n0 = len(moves(a))
        br.reset(11.5)
        delayed_zero_teach(b, br, stamp0=10.1, t0=11.6)
        delayed_nonzero(b, br, stamp0=11.1, t0=12.7)
        self.assertEqual(len(moves(a)), n0)
        self.assertNotEqual(b.governor.state, "MOVING")

    def test_accepted_move_blocked_by_perception_keeps_epoch(self):
        # Held: a fresh move rejected by perception gating is not an
        # accepted move; the epoch survives and the delayed stream
        # still cannot drive after zero-teach.
        a, b, br = make_bridge(perception=True)
        b.update_perception([], 9.9, 9.9)
        drive_then(b, br, a)
        b.update_perception([], 10.95, 10.95)
        cmd(b, br, Twist(0, 0, 0, stamp=11.0), 11.0)
        n0 = len(moves(a))
        # Perception now stale: fresh-stamp move must be rejected.
        self.assertFalse(cmd(b, br, Twist(0.4, 0, 0, stamp=12.0), 12.0))
        self.assertIsNotNone(br._zero_raw_floor)
        delayed_zero_teach(b, br, stamp0=10.6, t0=12.1)
        delayed_nonzero(b, br, stamp0=11.6, t0=13.2)
        self.assertEqual(len(moves(a)), n0)

    
    def test_soft_stopped_accepted_move_must_not_clear_epoch(self):
        # CONFIRMED BREAK (P1): submit() returns True for a fresh
        # move that the governor immediately soft-stops (obstacle
        # cluster, dog never moves, bridge not BLOCKED), and that
        # clears the cancel epoch. A delayed nonzero stream then
        # relearns offset (no floor, kind=move) and drives on
        # pre-cancel stamps (+15 moves). Desired: epoch ends only
        # on a move that actually moves (or stamps crossing the
        # floor), not on submit-acceptance alone.
        a, b, br = make_bridge()
        drive_then(b, br, a)
        cmd(b, br, Twist(0, 0, 0, stamp=11.0), 11.0)
        n0 = len(moves(a))
        b.update_voxels(list(CLUSTER), 11.2)
        b.update_pose(Pose(1, 1), 11.2)
        br.on_cmd_vel(Twist(0.4, 0, 0, stamp=11.2), now=11.2)
        self.assertEqual(len(moves(a)), n0)       # never moved
        self.assertNotEqual(b.governor.state, "MOVING")
        delayed_nonzero(b, br, stamp0=10.62, t0=12.1, n=30)
        self.assertEqual(len(moves(a)), n0)
        self.assertNotEqual(b.governor.state, "MOVING")

    
    def test_reset_invalid_now_must_not_reopen_floor(self):
        # CONFIRMED BREAK (P2): reset(now=NaN) skips the floor
        # re-arm, leaving floor_offset at the learned offset while
        # offset resets to initial and seen/watermark clear. Delayed
        # zeros re-teach exactly floor_offset, so the drop guard's
        # offset-changed condition goes false and below-floor
        # pre-cancel nonzero drives. Desired: invalid-now reset
        # fails closed (re-arm unconditionally / drop guard not
        # keyed on offset equality).
        a, b, br = make_bridge()
        drive_then(b, br, a)
        cmd(b, br, Twist(0, 0, 0, stamp=11.0), 11.0)
        delayed_zero_teach(b, br)                 # offset ~-1.48
        # Legit resume once stamps cross floor, then cancel again:
        # new epoch armed with floor_offset = learned offset.
        cmd(b, br, Twist(0.4, 0, 0, stamp=14.1), 15.58)
        cmd(b, br, Twist(0, 0, 0, stamp=14.2), 15.68)
        n0 = len(moves(a))
        br.reset(float("nan"))
        delayed_zero_teach(b, br, stamp0=14.7, t0=16.2)
        delayed_nonzero(b, br, stamp0=15.72, t0=17.22)
        self.assertEqual(len(moves(a)), n0)
        self.assertNotEqual(b.governor.state, "MOVING")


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


def person(dist=1.0, conf=0.9, bbox=(0.4, 0.2, 0.2, 0.1)):
    return Detection("person", conf, bbox, distance_m=dist)


class TestPerceptionParams(unittest.TestCase):
    def _mutated(self, mutate, det):
        pol = PerceptionPolicy()
        a, b = perc_body(pol)
        mutate(pol)
        b.update_perception([det], 0.0, 0.0)
        d = b.update_perception([det], 0.1, 0.1)
        feed(b, 0.2)
        return d, b

    
    def test_in_range_conf_mutation_must_read_blind(self):
        # CONFIRMED BREAK (P2): _params_valid checks ranges, not the
        # configured values. conf_min 0.5->0.99 (in range) makes a
        # 0.9-conf person at 0.5 m invisible: clear + MOVING. Same
        # class as 5c stale_s->bound, which got shrink-only; other
        # params got no configured-value capture.
        d, b = self._mutated(lambda p: setattr(p, "conf_min", 0.99),
                             person(0.5))
        self.assertEqual(d.action, "stop")
        self.assertNotEqual(b.governor.state, "MOVING")

    
    def test_in_range_confirm_mutation_must_read_blind(self):
        # CONFIRMED BREAK (P2): confirm_frames 2->10 (window 10, in
        # range) keeps a 0.5 m person at alert through both frames;
        # BodyD drives. Configured confirmation must not widen.
        def mut(p):
            p.confirm_frames = 10
            p.confirm_window = 10
        d, b = self._mutated(mut, person(0.5))
        self.assertEqual(d.action, "stop")
        self.assertNotEqual(b.governor.state, "MOVING")

    
    def test_in_range_zone_shrink_must_read_blind(self):
        # CONFIRMED BREAK (P2): stop/slow zones 1.5/3.0 -> 0.5/0.5
        # (eff==base, >=0.5 floor) demotes a 1.0 m person from stop
        # to alert; BodyD drives. Zones must not shrink from config.
        def mut(p):
            p.stop_m = p.slow_m = 0.5
            p.stop_m_eff = p.slow_m_eff = 0.5
        d, b = self._mutated(mut, person(1.0))
        self.assertEqual(d.action, "stop")
        self.assertNotEqual(b.governor.state, "MOVING")

    
    def test_in_range_bbox_threshold_raise_must_read_blind(self):
        # CONFIRMED BREAK (P2): stop_bbox_h(_eff) 0.6->1.0 (in
        # range) demotes a frame-filling bbox-only person (h=0.9,
        # no range) from stop to slow; BodyD drives (slow known
        # not gating). Thresholds must not rise from config.
        def mut(p):
            p.stop_bbox_h = p.stop_bbox_h_eff = 1.0
        d, b = self._mutated(
            mut, person(None, bbox=(0.1, 0.05, 0.8, 0.9)))
        self.assertEqual(d.action, "stop")
        self.assertNotEqual(b.governor.state, "MOVING")

    
    def test_decide_stale_mutation_standalone(self):
        # CONFIRMED (P3): shrink-only lives in BodyD; decide()
        # itself accepts stale_s mutated 0.5->5.0 and calls a 4 s
        # old frame clear. Any direct decide() consumer (brain
        # apply_to_intent path) gets the widened horizon.
        pol = PerceptionPolicy()
        pol.stale_s = 5.0
        self.assertEqual(pol.decide([], 0.0, 4.0).action, "stop")

    def test_deleted_bool_float_params_held(self):
        for attr, val in (("conf_min", None), ("confirm_frames", True),
                          ("confirm_frames", 2.0), ("stop_m_eff", "x"),
                          ("slow_scale", float("nan"))):
            pol = PerceptionPolicy()
            a, b = perc_body(pol)
            if val is None:
                delattr(pol, attr)
            else:
                setattr(pol, attr, val)
            d = b.update_perception([person(0.5)], 0.0, 0.0)
            self.assertEqual(d.action, "stop", (attr, val))
            feed(b, 0.1)
            self.assertNotEqual(b.governor.state, "MOVING", (attr, val))

    def test_stale_shrink_then_grow_and_policy_swap_held(self):
        pol = PerceptionPolicy()
        a, b = perc_body(pol)
        b.update_perception([], 0.0, 0.0)
        pol.stale_s = 0.1          # shrink: allowed
        feed(b, 0.2)
        self.assertNotEqual(b.governor.state, "MOVING")
        pol.stale_s = 5.0          # grow past configured 0.5: capped
        feed(b, 4.0)
        self.assertNotEqual(b.governor.state, "MOVING")
        # Swapping in a policy configured with a wider horizon does
        # not widen BodyD's captured cap either.
        a, b = perc_body()
        b.update_perception([], 0.0, 0.0)
        b.perception_policy = PerceptionPolicy(stale_s=5.0)
        b.update_perception([], 0.0, 4.0)
        feed(b, 4.0)
        self.assertNotEqual(b.governor.state, "MOVING")

    def test_trick_held_fresh_then_stale(self):
        a, b = perc_body()
        b.update_perception([], 0.0, 0.0)
        b.heartbeat(5.0)
        b.update_voxels([], 5.0)
        b.update_pose(Pose(1, 1), 5.0)
        self.assertFalse(b.submit(
            Intent("trick", trick="hello", source="brain",
                   token=TOK), 5.0))
        self.assertNotIn("Trick", a.names())

    
    def test_sit_must_gate_while_perception_blocked(self):
        # CONFIRMED (P3): trick gating left sit actuating while
        # perception is absent/stop/stale. Stand is the documented
        # recovery carve-out; sit (StandDown) has no such need and
        # should gate like trick.
        for setup in ("absent", "stop"):
            a, b = perc_body()
            t = 0.0
            if setup == "stop":
                b.update_perception([person()], 0.0, 0.0)
                b.update_perception([person()], 0.1, 0.1)
                t = 0.2
            b.heartbeat(t)
            b.update_voxels([], t)
            b.update_pose(Pose(1, 1), t)
            self.assertFalse(b.submit(
                Intent("sit", source="brain", token=TOK), t), setup)
            self.assertNotIn("StandDown", a.names(), setup)


# ------------------------------------------------------------------- gate
class TestGateIntParams(unittest.TestCase):
    def test_bool_float_deleted_huge_ints_held(self):
        for attr, val in (("clear_confirm_frames", True),
                          ("memory_ttl_frames", 25.0),
                          ("popin_hold_frames", None),
                          ("min_baseline_points", 0),
                          ("memory_hold_frames", -1)):
            g = ObstacleGate()
            if val is None:
                delattr(g, attr)
            else:
                setattr(g, attr, val)
            self.assertEqual(g.evaluate(list(CLUSTER), 0.6)[0],
                             "stop", (attr, val))
            self.assertEqual(g.stop_distance(0.6), float("inf"),
                             (attr, val))
        # Huge int: no raise, no clear into a cluster.
        g = ObstacleGate()
        g.clear_confirm_frames = 10 ** 18
        g.min_baseline_points = 10 ** 18
        self.assertEqual(g.evaluate(list(CLUSTER), 0.6)[0], "stop")
        # Restoring a valid value un-poisons the gate (no state
        # corruption from the invalid-config early return).
        g = ObstacleGate()
        g.clear_confirm_frames = 0
        self.assertEqual(g.evaluate(list(CLUSTER), 0.6)[0], "stop")
        g.clear_confirm_frames = 3
        self.assertLess(g.stop_distance(0.6), float("inf"))

    
    def test_in_range_int_shrink_must_fail_closed(self):
        # CONFIRMED BREAK (P2): int validation is range-only (>=1),
        # no configured-value capture. clear_confirm_frames 3->1
        # plus clear_confirm_s 3.0->0 (both in range) reopens the
        # exact 5c vanish repro: remembered wall clears at full
        # scale on the FIRST absent frame. Same for
        # memory_hold/creep 50->1 collapse decay and
        # min_baseline_points 8->huge disabling collapse detection.
        g = ObstacleGate()
        wall = ([(0.5, y, 0.3) for y in
                 [i * 0.1 - 0.5 for i in range(11)]]
                + [(2.0, y, 0.3) for y in
                   [i * 0.2 - 1 for i in range(11)]])
        for i in range(5):
            g.evaluate(list(wall), 0.6, now_s=i * 0.1)
        g.clear_confirm_frames = 1
        g.clear_confirm_s = 0.0
        bg = ([(2.0, y, 0.3) for y in [i * 0.2 - 1 for i in range(11)]]
              + [(3.0, y, 0.3) for y in
                 [i * 0.2 - 1 for i in range(11)]])
        action, scale, _ = g.evaluate(list(bg), 0.6, now_s=1.0)
        self.assertNotEqual((action, scale), ("clear", 1.0))


if __name__ == "__main__":
    unittest.main()

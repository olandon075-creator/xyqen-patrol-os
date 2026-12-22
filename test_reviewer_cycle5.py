#!/usr/bin/env python3
"""Deep Cycle 5 INDEPENDENT REVIEWER probes. SIM-ONLY, caps 0.6/0.8.

Originally 17 @unittest.expectedFailure confirmed breaks + 14
plain pins. Cycle 5 closing fixed all 17 and removed the
decorators deliberately: every test below is now a plain
regression pin asserting the desired behaviour (comments keep
the original repro). Plain pins also cover behaviour that HELD
under attack (including documented residuals, labelled as such).

Findings, repros and the severity-ranked fix queue:
docs/reports/cycle5-reviewer.md. Closing fixes:
docs/reports/cycle5-closing.md.
"""
import math
import os
import random
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "hardware", "bench"))

from patrol_os import BodyD, MockAdapter, Pose
from patrol_os.governor import Governor, MAX_SPEED, MAX_TURN
from patrol_os.nav2_bridge import Nav2Bridge, Twist
from patrol_os.obstacle import ObstacleGate
from patrol_os.perception import Detection, Frame, PerceptionPolicy, YoloHarness
from patrol_os.port import Intent
import perception_pipeline as pp

TOK = "local-only"
MOTION = "Motion-9f27c1a4b8d3e6f05a2c7d9b1e4f6a8c3d5"
ACK = "AckOp-4d8b2f6a91c3e7d05b9a2f4c6e8d1a3b5c7"
FENCE = [(-1, -1), (3, -1), (3, 3), (-1, 3)]


def moves(a):
    return [args for name, args in a.commands if name == "Move"]


# ---------------------------------------------------------------- Lane A
class StubGate:
    sensor_latency_s = 0.30
    command_latency_s = 0.21
    brake_mps2 = 0.5

    def __init__(self, verdict, stop_dist=1.0):
        self.verdict = verdict
        self._stop_dist = stop_dist

    def evaluate(self, points, speed, velocity=None, now_s=None):
        return self.verdict

    def stop_distance(self, speed):
        return self._stop_dist

    def operator_ack(self):
        pass


def drive_gate(gate, voxels=()):
    a = MockAdapter()
    g = Governor(a, geofence=None, gate=gate, motion_token=TOK)
    g.set_deadman(True)
    g.heartbeat(0.0)
    g.update_voxels(list(voxels), 0.0)
    g.submit_intent(Intent("move", vx=0.6, vyaw=0.8, source="brain",
                           token=TOK), 0.0)
    return a, g, g.tick(0.0)


class TestLaneAGateVerdict(unittest.TestCase):
    def test_scale_boundary_and_action_type_held(self):
        for verdict in (("clear", math.nextafter(1.0, 2.0), None),
                        ("clear", math.nextafter(0.0, -1.0), None),
                        (b"clear", 1.0, None),
                        ({"clear": 1, "x": 2, "y": 3},),
                        ("CLEAR", 1.0, None), (" clear", 1.0, None)):
            v = verdict[0] if len(verdict) == 1 else verdict
            a, g, _ = drive_gate(StubGate(v))
            self.assertEqual(moves(a), [], v)
            self.assertIn("StopMove", a.names(), v)
        a, g, _ = drive_gate(StubGate(("slow", -0.0, 0.1)))
        self.assertEqual(moves(a)[-1][:2], (-0.0, -0.0))  # yaw unscaled: known

    def test_latency_validation_shrink_held(self):
        a = MockAdapter()
        g = Governor(a, geofence=FENCE, motion_token=TOK)
        for v in (True, "0.3", None, float("nan"), float("inf"), -0.1,
                  10 ** 16):
            g.gate.sensor_latency_s = v
            self.assertEqual(g.geofence_shrink_m(0.6), float("inf"), v)
        g.gate.sensor_latency_s = 1e308
        g.gate.command_latency_s = 1e308
        self.assertEqual(g.geofence_shrink_m(0.6), float("inf"))

    def test_mutated_gate_params_must_not_collapse_stop_distance(self):
        # Lane A validated latency for geofence shrink only. The same
        # mutable attrs feed ObstacleGate.stop_distance unvalidated:
        # sensor=-100 -> stop_dist -59.2 and Move(0.6) into a 0.5 m
        # cluster; brake=-0.5 -> 0.246; base=-10 -> -9.33; NaN -> NaN
        # comparisons clear. Desired: fail closed like shrink does.
        cluster = [(0.5, 0.0, 0.3)] * 20
        for attr, val in (("sensor_latency_s", -100.0),
                          ("command_latency_s", -100.0),
                          ("brake_mps2", -0.5),
                          ("base_margin_m", -10.0),
                          ("slow_factor", 0.0),
                          ("creep_scale", 1.0),
                          ("sensor_latency_s", float("nan"))):
            gate = ObstacleGate()
            setattr(gate, attr, val)
            a, g, _ = drive_gate(gate, cluster)
            self.assertEqual(moves(a), [], (attr, val))

    def test_evil_float_scale_must_not_break_cap(self):
        # float subclass overriding __rmul__ passes _is_num/finite/
        # [0,1] then vx*scale returns 99: Move(99, 99, 0.8).
        # In-process gate is trusted code, but the lane claim is
        # sole-egress validation; exact-type or float() coercion
        # would close it.
        class EvilFloat(float):
            def __rmul__(self, other):
                return 99.0
        a, g, _ = drive_gate(StubGate(("slow", EvilFloat(0.5), 1.0)))
        for vx, vy, vyaw in moves(a):
            self.assertLessEqual(math.hypot(vx, vy), MAX_SPEED)
            self.assertLessEqual(abs(vyaw), MAX_TURN)

    def test_evil_repr_format_must_not_crash_tick_after_stop(self):
        # StopMove/IDLE happen, then alert f-string repr/format of a
        # hostile action/scale/nearest/stop_dist raises out of tick.
        class EvilRepr:
            def __repr__(self):
                raise RuntimeError("repr boom")

        class EvilFmt(float):
            def __format__(self, spec):
                raise RuntimeError("fmt boom")
        for gate in (StubGate((EvilRepr(), 1.0, None)),
                     StubGate(("slow", EvilRepr(), None)),
                     StubGate(("stop", 0.0, EvilFmt(1.0))),
                     StubGate(("stop", 0.0, 1.0), stop_dist=EvilFmt(2.0))):
            a, g, _ = drive_gate(gate)  # desired: must not raise
            self.assertEqual(moves(a), [])
            self.assertIn("StopMove", a.names())


class TestLaneAAckLockout(unittest.TestCase):
    def _prod(self, **kw):
        a = MockAdapter()
        g = Governor(a, geofence=None, motion_token=MOTION,
                     ack_token=ACK, **kw)
        g.estop(0.0)
        return g

    def test_cap_cross_domain_and_expiry_held(self):
        g = self._prod()
        for _ in range(5):
            self.assertFalse(g.acknowledge(0.0, token="wrong",
                                           source="operator"))
        # Failures during lockout (either domain) never renew/grant.
        for _ in range(5):
            self.assertFalse(g.check_ack_auth(None, "operator", "wrong",
                                              "acknowledge"))
        self.assertEqual(g.ack_lockouts_total, 1)
        self.assertLessEqual(sum(gr[2] for gr in g._ack_lockout_grants),
                             60.0)

    def test_mixed_domain_expiry_is_trust_boundary_residual(self):
        # PINNED RESIDUAL, not held-as-safe: a mono-earned lockout is
        # cleared by a far-future sim-domain correct ack. Whoever
        # controls `now` controls expiry; transport must own the clock.
        g = self._prod()
        for _ in range(5):
            g.check_ack_auth(None, "operator", "wrong", "acknowledge")
        self.assertTrue(g.check_ack_auth(9999999999.0, "operator", ACK,
                                         "acknowledge"))

    def test_cap_spent_failure_flood_must_stay_bounded(self):
        # After the cap is spent every wrong ack appends to
        # _ack_failures and rescans it: 1000/2000/4000 failures took
        # 0.10/0.35/1.71 s in reviewer probe (quadratic), list grows
        # unbounded inside the window. Desired: bounded storage/CPU.
        g = self._prod()
        for _ in range(5):
            g.acknowledge(0.0, token="wrong", source="operator")
        for _ in range(2000):
            g.acknowledge(61.0, token="wrong", source="operator")
        self.assertLessEqual(len(g._ack_failures), 100)


# ---------------------------------------------------------------- Lane E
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


def delayed_stream(b, br, stamp0=9.6, delay=1.5, n=40):
    return [cmd(b, br, Twist(0.4, 0, 0, stamp=stamp0 + i * 0.05),
                stamp0 + i * 0.05 + delay) for i in range(n)]


class FakeBody:
    def __init__(self):
        self.hb = 0
        self.subs = []

    def heartbeat(self, now):
        self.hb += 1

    def submit(self, intent, now):
        self.subs.append(intent.kind)
        return True

    def tick(self, now):
        pass

    def state(self):
        return {"governor": "IDLE", "alerts": []}


class TestLaneENav2(unittest.TestCase):
    def test_eviction_flood_must_not_resurrect_future_stamp(self):
        # Acknowledged residual, severity upgraded by reviewer:
        # 8192 wrong-frame junk presentations took 0.093 s, then the
        # evicted future stamp replayed fresh and drove. No rate
        # limit applies to presentations.
        a, b, br = make_bridge()
        self.assertFalse(cmd(b, br, Twist(0.4, 0, 0, stamp=13.0), 10.0))
        for i in range(8192):
            br.on_cmd_vel(Twist(0.4, 0, 0, stamp=1000.0 + i,
                                frame_id="odom"), now=10.0)
        self.assertFalse(cmd(b, br, Twist(0.4, 0, 0, stamp=13.0), 13.0))
        self.assertEqual(moves(a), [])

    def test_evicted_old_accepted_stamp_still_watermark_held(self):
        a, b, br = make_bridge()
        self.assertTrue(cmd(b, br, Twist(0.4, 0, 0, stamp=10.0), 10.0))
        for i in range(8192):
            br.on_cmd_vel(Twist(0.4, 0, 0, stamp=1000.0 + i,
                                frame_id="odom"), now=10.0)
        self.assertFalse(cmd(b, br, Twist(0.4, 0, 0, stamp=10.0), 10.05))

    def test_governor_hold_cancel_must_arm_floor(self):
        # Floor arms only on bridge-forwarded zero. A governor/dashboard
        # hold (resumable) leaves _zero_raw_floor=None and the delayed
        # pre-cancel stream learns -1.48 s and resumes MOVING.
        a, b, br = make_bridge()
        drive_then(b, br, a)
        b.submit(Intent("hold", source="brain", token=TOK), 11.0)
        b.tick(11.0)
        n0 = len(moves(a))
        delayed_stream(b, br)
        self.assertEqual(len(moves(a)), n0)
        self.assertNotEqual(b.governor.state, "MOVING")

    def test_future_stamped_zero_must_not_leave_floor_unarmed(self):
        # Zero stamped +3 s: reject-hold stops the dog but floor stays
        # None; delayed pre-cancel stream then resumes motion.
        a, b, br = make_bridge()
        drive_then(b, br, a)
        cmd(b, br, Twist(0, 0, 0, stamp=14.0), 11.0)
        n0 = len(moves(a))
        delayed_stream(b, br, stamp0=9.6, delay=1.6)
        self.assertEqual(len(moves(a)), n0)

    def test_stale_stamped_zero_floor_must_cover_arrival(self):
        # Zero stamp 10.6 arriving 11.0 (in-window) sets floor=10.6;
        # delayed moves stamped 10.7+ (generated before the cancel
        # arrived) cross the floor, rebase, and resume. Desired floor
        # >= sender-clock estimate at cancel arrival, as unstamped.
        a, b, br = make_bridge()
        drive_then(b, br, a)
        self.assertTrue(cmd(b, br, Twist(0, 0, 0, stamp=10.6), 11.0))
        n0 = len(moves(a))
        delayed_stream(b, br, stamp0=10.7, delay=1.5)
        self.assertEqual(len(moves(a)), n0)

    def test_stamp_representation_change_must_not_replay(self):
        # Twist stamp as {sec,nanosec} dict: not remembered (only dict
        # packets parse it); same stamp as float later forwards.
        # Dict packet stamp=None + header stamp: header ignored by
        # both paths, so under require_stamp the header stamp is
        # never remembered either. FakeBody isolates the bridge.
        fb = FakeBody()
        br = Nav2Bridge(fb, token=TOK)
        self.assertFalse(br.on_cmd_vel(
            Twist(0.4, 0, 0, stamp={"sec": 13, "nanosec": 0}), now=10.0))
        self.assertFalse(br.on_cmd_vel(Twist(0.4, 0, 0, stamp=13.0),
                                       now=13.0))
        fb2 = FakeBody()
        br2 = Nav2Bridge(fb2, token=TOK, require_stamp=True)
        pkt = {"linear": {"x": 0.4}, "angular": {}, "stamp": None,
               "header": {"stamp": 13.0, "frame_id": "base_link"}}
        self.assertFalse(br2.on_cmd_vel(pkt, now=10.0))
        pkt2 = {"linear": {"x": 0.4}, "angular": {},
                "header": {"stamp": 13.0, "frame_id": "base_link"}}
        self.assertFalse(br2.on_cmd_vel(pkt2, now=13.0))

    def test_offset_bound_walk_held(self):
        a, b, br = make_bridge()
        for off, t0 in ((-2.0, 10.0), (2.0, 20.0), (-2.0, 30.0)):
            for i in range(40):
                cmd(b, br, Twist(0.4, 0, 0, stamp=t0 + i * 0.05 + off),
                    t0 + i * 0.05)
                self.assertLessEqual(abs(br.clock_offset_s), 2.25 + 1e-9)


# ---------------------------------------------------------------- Lane B
class TestLaneBMC(unittest.TestCase):
    def test_wilson_math_held(self):
        from stop_distance_sweep import wilson
        self.assertEqual([round(x, 4) for x in wilson(506, 5000)],
                         [0.0931, 0.1099])
        self.assertEqual(wilson(0, 0), [None, None])

    def test_audit_stub_equivalence_broader_held(self):
        from cycle5_route_gate_mc import run_one
        scen = [dict(frame_phase_s=0.07),
                dict(mode="popin", appearance_dist_m=0.35, cruise=0.6,
                     frame_phase_s=0.07),
                dict(mode="coherent_partial", dropout_dur_s=4.5,
                     dropout_trigger_m=1.0, ring_points=64,
                     frame_phase_s=0.07),
                dict(cruise=0.6, inset_m=1.0, frame_phase_s=0.07)]
        for s in scen:
            a = run_one(s, random.Random(3))
            b = run_one(s, random.Random(3), real_audit=True)
            self.assertEqual({k: v for k, v in a.items() if k != "params"},
                             {k: v for k, v in b.items() if k != "params"}, s)
            # Margin geometry floor: centre distance >= 0, so margin
            # >= -0.30 always; the -0.35 censor can never trigger.
            self.assertGreaterEqual(a["margin_m"], -0.30 - 1e-9)

    def test_worker_invariance_small_held(self):
        from cycle5_route_gate_mc import run_mc
        a = run_mc(runs=8, seed=7, workers=1)
        b = run_mc(runs=8, seed=7, workers=2)
        self.assertEqual(a["overall_equal_mode_weights"]["collision"],
                         b["overall_equal_mode_weights"]["collision"])
        self.assertEqual(a["overall_equal_mode_weights"]["margin_m"],
                         b["overall_equal_mode_weights"]["margin_m"])

    def test_run_one_validation_holes_must_fail_loud(self):
        # frame_phase_s/max_t_s unvalidated, unknown keys silently
        # ignored (typo = default experiment), runs=41 silently 40.
        # NOTE: voxel_hz huge is NOT probed here: reviewer probe
        # voxel_hz=1e9 OOM-killed the process (deliveries explosion);
        # closing lane must bound it before adding such a test.
        from cycle5_route_gate_mc import run_one, run_mc
        for bad in (dict(frame_phase_s=float("nan")),
                    dict(frame_phase_s=-5.0),
                    dict(max_t_s=float("nan")),
                    dict(voxel_hz=1e9),
                    dict(cruise_typo=0.6)):
            with self.assertRaises(ValueError, msg=str(bad)):
                run_one(bad, random.Random(3))
        with self.assertRaises(ValueError):
            run_mc(runs=41, seed=1, workers=1)


# ---------------------------------------------------------------- Lane D
def person(dist=1.0):
    return Detection("person", 0.9, (0.4, 0.2, 0.2, 0.1), distance_m=dist)


class TestLaneDPerception(unittest.TestCase):
    def test_perception_watchdog_wired_b1(self):
        # Was: no production caller (B1). Cycle 5 closing wired an
        # optional stop-only watchdog into BodyD: update_perception
        # feeds decisions, tick() re-decides on the last frame so a
        # stale/absent frame holds instead of reading as clear.
        # Still no camera/model producer: a caller must feed frames.
        hits = []
        for base, _dirs, files in os.walk(os.path.join(ROOT, "patrol_os")):
            for f in files:
                if f.endswith(".py") and f not in ("perception.py",
                                                   "__init__.py"):
                    txt = read(os.path.join("patrol_os", f)) if base.endswith("patrol_os") else open(os.path.join(base, f)).read()
                    if "perception_policy" in txt:
                        hits.append(f)
        # Lane C/B update (2026-12-21): scenarios.py is a SIM-only
        # producer feeding scripted frames into the BodyD watchdog
        # (no camera/model); night.py only defines a policy factory
        # (night_perception_policy, substring match). Still no
        # camera/model producer in production code.
        self.assertEqual(sorted(hits),
                         ["bodyd.py", "night.py", "scenarios.py"])
        from patrol_os.perception import PerceptionPolicy as PP
        a = MockAdapter()
        b = BodyD(a, geofence=FENCE, motion_token=TOK,
                  perception_policy=PP())
        b.set_deadman(True)
        b.heartbeat(0.0); b.update_voxels([], 0.0)
        b.update_pose(Pose(1, 1), 0.0)
        self.assertEqual(b.update_perception([], 0.0, 0.0).action,
                         "clear")
        b.submit(Intent("move", vx=0.4, source="brain", token=TOK), 0.0)
        b.tick(0.0)
        self.assertEqual(b.governor.state, "MOVING")
        # Frames stop: watchdog tick past stale_s holds the dog.
        b.heartbeat(0.6); b.update_voxels([], 0.6)
        b.update_pose(Pose(1, 1), 0.6)
        b.tick(0.6)
        self.assertNotEqual(b.governor.state, "MOVING")
        self.assertEqual(a.names()[-1], "StopMove")
        self.assertEqual(b.state()["perception_decision"], "stop")

    def test_latest_depth1_bounds_age_depth4_does_not(self):
        stage = [pp.StageSpec("infer", 167, sigma=0)]
        r1 = pp.simulate_pipeline(15, stage, n_frames=600,
                                  queue_policy="latest", queue_depth=1)
        r4 = pp.simulate_pipeline(15, stage, n_frames=600,
                                  queue_policy="latest", queue_depth=4)
        self.assertEqual(r1["stale_decisions"], 0)
        # "latest/drop-oldest" only bounds age at depth 1: depth 4
        # ages to 815 ms max, 4 stale, 16.3 s blind in this probe.
        self.assertGreater(r4["age_at_decision_ms"]["max"], 500)
        self.assertGreater(r4["blind_s"], 10 * r1["blind_s"])

    def test_b2_low_fps_close_person_must_eventually_stop(self):
        pol = PerceptionPolicy()
        actions = [pol.decide([person(1.0)], t, t) for t in (0, 2, 4, 6)]
        self.assertIn("stop", [d.action for d in actions])
        # Until then alert scale is 0.4: creep at 0.24 m/s, never stop.

    def test_b3_wrong_type_backend_must_raise_not_clear(self):
        for raw in ({"person": 0.9}, bytearray(b"person"), {"a", "b"},
                    range(3)):
            h = YoloHarness(backend=lambda f, r=raw: r)
            with self.assertRaises(RuntimeError, msg=type(raw).__name__):
                h.detect(Frame(1, 0.0))
        # bytes/str/None/int already raise (held, Lane D text said
        # "bytes-like" -- bytes itself is in fact refused).

    def test_b5_held_stop_must_not_rearm_after_far_alert(self):
        pol = PerceptionPolicy()
        seq = (([person(1.0)], 0.0), ([person(1.0)], 0.1),
               ([person(8.0)], 0.2), ([person(8.0)], 0.3),
               ([], 0.4), ([], 0.5))
        actions = [pol.decide(x, t, t).action for x, t in seq]
        self.assertNotEqual(actions[4], "stop")

    def test_b4_simulate_approach_dt_must_validate_not_hang(self):
        # Subprocess so the current hang cannot hang this suite:
        # dt=0 verified exit 124 under timeout in reviewer probe.
        code = ("from patrol_os.perception import PerceptionPolicy,"
                " simulate_approach\n"
                "try:\n"
                " simulate_approach(PerceptionPolicy(),5,0.6,3.0,dt=0.0)\n"
                "except ValueError:\n"
                " print('ValueError')\n")
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                             capture_output=True, text=True, timeout=3)
        self.assertIn("ValueError", out.stdout)

    def test_percentile_huge_int_must_raise_valueerror(self):
        with self.assertRaises(ValueError):
            pp.percentile([10 ** 400], 50)  # currently OverflowError


# ------------------------------------------------------------- Lanes C/F
def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


class TestLaneCDocConsistency(unittest.TestCase):
    def test_voxel_span_must_not_rest_on_derivative_source(self):
        # Doc §0: DeepWiki derivative, not counted. §5 net + lane
        # report widen span to ~5-10 Hz using DeepWiki ~10 Hz.
        # Desired: span from counted families only (~5-7), DeepWiki
        # flagged as uncounted, or family rule revised explicitly.
        doc = read("docs/research/cycle5-firmware-aes.md")
        self.assertNotIn("claimed wire rates now span **~5 to ~10 Hz**",
                         doc)

    def test_retrieval_corroboration_caveat_present_held(self):
        doc = read("docs/research/cycle5-firmware-aes.md")
        self.assertIn("delegates to legion's CLI", doc)
        self.assertIn("sport Move", doc)
        self.assertIn("no direct A/B test", doc)


class TestLaneFThermalOps(unittest.TestCase):
    def test_thermal_tables_arithmetic_held(self):
        ref, solar800 = (35, 42, 50), (4, 8, 14)

        def soc(amb, p, solar):
            return tuple(round(amb + ref[i] * (p / 8) ** 0.7 + solar[i], 1)
                         for i in range(3))
        # All 30 SoC cells + duty table recomputed in reviewer probe:
        # 0 mismatches. Spot-pin the extremes here.
        self.assertEqual(soc(35, 12, solar800), (85.5, 98.8, 115.4))
        self.assertEqual(soc(5, 5, (0, 0, 0)), (30.2, 35.2, 41.0))
        self.assertAlmostEqual(35 + 0.6 * 14 + 4, 47.4)  # bank high bar

    def test_planning_rule_full_duty_sun_ceiling(self):
        # Doc: schedule high-bar75, "full-duty sun patrol only
        # supported <=~25 C". Own table: duty 0.46 at 25 C/800;
        # full duty needs amb <= 75-50-14 = 11 C (high) -- 25 C is
        # the CENTRE-bar75 ceiling (75-42-8). Desired: doc corrected.
        doc = read("docs/research/cycle5-thermal-fmea.md")
        self.assertNotIn("full-duty sun patrol is only supported "
                         "≤~25 °C", doc)

    def test_ops_stronger_static_pins_held(self):
        dash = read("dashboard/index.html")
        # Every card-like div (not only exact class="card") mock-labelled
        cards = re.findall(r'<div class="card[^"]*"><h3>(.*?)</h3>',
                           dash, re.S)
        self.assertGreaterEqual(len(cards), 6)
        for h in cards:
            self.assertIn('<span class="mock">MOCK</span>', h)
        for unit in ("systemd/patrol-bodyd.service",
                     "systemd/patrol-uid.service"):
            txt = read(unit)
            for bad in ("ExecStartPre=", "ExecStartPost=",
                        "ExecCondition=", "EnvironmentFile="):
                self.assertNotIn(bad, txt, unit)


if __name__ == "__main__":
    unittest.main()

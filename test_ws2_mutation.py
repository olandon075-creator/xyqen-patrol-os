"""WS2 mutation-survivor tests (2026-12-21).

Each test pins a boundary/default/counter that a sampled AST mutant
(tools/mutate.py, 120/module) survived before this file existed:
constants, exact validation bounds (accepted at the bound, rejected
just past it), stats counters incrementing by exactly one, and
geometry/model arithmetic. SIM/MOCK ONLY; caps 0.6/0.8 unchanged,
real adapter still refuses motion.
"""
import importlib.util
import inspect
import json
import math
import os
import stat
import tempfile
import unittest
from unittest import mock

from patrol_os import BodyD, MockAdapter, Pose
from patrol_os.governor import (
    MAX_SPEED, MAX_TURN, AuditLog, Governor, _is_num,
    _validate_geofence, token_is_predictable)
from patrol_os.port import Intent
from patrol_os.nav2_bridge import (
    ALERT_CAP, CLOCK_LEARN_MAX_GAP_S, CLOCK_LEARN_MIN_SAMPLES,
    Nav2Bridge, Twist, estimate_clock_offset, ros2_available)
from patrol_os.obstacle import (
    CLEAR_MAX_GAP_S, MAX_VOXEL_POINTS, ObstacleGate,
    nearest_corridor_voxel)
from patrol_os.perception import (
    LOCAL_ONLY, MAX_DETECTIONS, MAX_HARNESS_DETECTIONS,
    NO_FACE_RECOGNITION, Detection, FakeCamera, PerceptionPolicy,
    max_dog_speed_mps, simulate_approach, stop_margin_model)

FENCE = [(-1, -1), (3, -1), (3, 3), (-1, 3)]


def make_bridge(**kw):
    a = MockAdapter()
    b = BodyD(a, geofence=FENCE, motion_token="local-only")
    b.set_deadman(True)
    b.update_voxels([], 0.0)
    b.update_pose(Pose(1, 1), 0.0)
    return a, b, Nav2Bridge(b, token="local-only", **kw)


class TestObstacleSurvivors(unittest.TestCase):
    def test_constants_and_defaults_pinned(self):
        self.assertEqual(MAX_VOXEL_POINTS, 20000)
        self.assertEqual(CLEAR_MAX_GAP_S, 1.0)
        sig = inspect.signature(nearest_corridor_voxel)
        self.assertEqual(sig.parameters["half_width"].default, 0.35)
        self.assertEqual(sig.parameters["max_range"].default, 5.0)
        self.assertEqual(sig.parameters["min_z"].default, -0.2)
        self.assertEqual(sig.parameters["max_z"].default, 1.2)
        self.assertEqual(sig.parameters["direction"].default, (1.0, 0.0))
        g = ObstacleGate()
        self.assertEqual(
            (g.sensor_latency_s, g.command_latency_s, g.brake_mps2,
             g.base_margin_m, g.slow_factor, g.clear_confirm_frames,
             g.clear_confirm_s, g.memory_ttl_frames),
            (0.30, 0.21, 0.5, 0.30, 2.0, 3, 3.0, 25))
        self.assertEqual((MAX_SPEED, MAX_TURN), (0.6, 0.8))

    def test_corridor_geometry_boundaries(self):
        # r == max_range and z == max_z are inside, not outside.
        self.assertEqual(nearest_corridor_voxel([(5.0, 0.0, 1.2)]), 5.0)
        self.assertIsNone(nearest_corridor_voxel([(5.0, 0.0, 1.21)]))
        self.assertEqual(nearest_corridor_voxel([(1.0, 0.0, -0.2)]), 1.0)
        # lateral == half_width is inside the corridor.
        self.assertAlmostEqual(
            nearest_corridor_voxel([(1.0, 0.35, 0.3)]),
            math.hypot(1.0, 0.35))
        self.assertIsNone(nearest_corridor_voxel([(1.0, 0.36, 0.3)]))
        # Non-unit direction is normalized (longitudinal projection).
        self.assertAlmostEqual(
            nearest_corridor_voxel([(0.3, 1.0, 0.3)],
                                   direction=(0.0, 2.0)),
            math.hypot(0.3, 1.0))
        self.assertIsNone(
            nearest_corridor_voxel([(1.0, 0.3, 0.3)],
                                   direction=(0.0, 2.0)))

    def test_voxel_overflow_at_exact_cap(self):
        from patrol_os.obstacle import _valid_points
        valid, malformed, overflow = _valid_points(
            [(1.0, 0.0, 0.3)] * (MAX_VOXEL_POINTS + 1))
        self.assertTrue(overflow)
        self.assertFalse(malformed)
        self.assertEqual(len(valid), MAX_VOXEL_POINTS)
        _, _, overflow = _valid_points(
            [(1.0, 0.0, 0.3)] * MAX_VOXEL_POINTS)
        self.assertFalse(overflow)

    def test_constructor_exact_bounds(self):
        # At-bound values are accepted...
        ObstacleGate(sensor_latency_s=0.05, command_latency_s=0.05,
                     brake_mps2=2.0, base_margin_m=0.10,
                     slow_factor=1.0, popin_factor=1.0,
                     clear_confirm_s=0.0, creep_scale=0.5,
                     collapse_speed_cap_mps=0.3)
        ObstacleGate(clear_confirm_s=30.0, collapse_ratio=1.0,
                     coherent_ratio=1.0, clear_density_ratio=1.0)
        # ...and just past each bound is rejected.
        for kw in ({"sensor_latency_s": 0.049},
                   {"command_latency_s": 0.049},
                   {"brake_mps2": 2.01}, {"brake_mps2": 0.0},
                   {"base_margin_m": 0.099}, {"slow_factor": 0.99},
                   {"popin_factor": 0.99},
                   {"clear_confirm_s": 30.01},
                   {"clear_confirm_s": -0.01},
                   {"creep_scale": 0.51}, {"creep_scale": 0.0},
                   {"collapse_speed_cap_mps": 0.31},
                   {"collapse_ratio": 0.0},
                   {"clear_density_ratio": 1.01},
                   {"memory_range_m": 0.0}):
            with self.assertRaises(ValueError, msg=str(kw)):
                ObstacleGate(**kw)

    def test_mutated_params_exact_bounds_fail_closed(self):
        # Post-construction mutation past a bound -> stop_distance inf.
        for attr, bad in (("brake_mps2", 2.01),
                          ("clear_confirm_s", 30.01),
                          ("slow_factor", 0.99),
                          ("collapse_speed_cap_mps", 0.31),
                          ("memory_range_m", 0.0),
                          ("clear_confirm_frames", 0)):
            g = ObstacleGate()
            setattr(g, attr, bad)
            self.assertEqual(g.stop_distance(0.6), float("inf"), attr)
            action, scale, _ = g.evaluate([(0.5, 0.0, 0.3)], 0.6,
                                          now_s=0.0)
            self.assertEqual((action, scale), ("stop", 0.0), attr)

    def test_clear_and_stop_scales_exact(self):
        g = ObstacleGate()
        self.assertEqual(g.evaluate([], 0.6, now_s=0.0)[:2],
                         ("clear", 1.0))
        g = ObstacleGate()
        self.assertEqual(
            g.evaluate([(0.5, 0.0, 0.3)], 0.6, now_s=0.0)[:2],
            ("stop", 0.0))


class TestPerceptionSurvivors(unittest.TestCase):
    def test_constants_and_detection_defaults(self):
        self.assertIs(NO_FACE_RECOGNITION, True)
        self.assertIs(LOCAL_ONLY, True)
        self.assertEqual(MAX_DETECTIONS, 300)
        self.assertEqual(MAX_HARNESS_DETECTIONS, 301)
        self.assertEqual(Detection("person", 0.9).bbox,
                         (0.0, 0.0, 0.0, 0.0))
        self.assertTrue(Detection("person", 1.0).valid())
        self.assertFalse(Detection("person", 1.01).valid())
        self.assertTrue(Detection("person", 0.0).valid())

    def test_fake_camera_frame_ids_increment_by_one(self):
        cam = FakeCamera([(0.0, []), (1.0, [])])
        self.assertEqual(cam.get_frame(0.0).frame_id, 1)
        self.assertEqual(cam.get_frame(0.5).frame_id, 2)
        self.assertEqual(cam.get_frame(1.0).frame_id, 3)

    def test_margin_model_arithmetic_exact(self):
        m = stop_margin_model(5, 2, 2.0, 0.6)
        self.assertAlmostEqual(m.t_decision_s, 0.61)
        self.assertAlmostEqual(m.dog_brake_travel_m, 0.36)
        self.assertAlmostEqual(m.person_during_brake_m, 1.68)
        self.assertAlmostEqual(m.required_stop_zone_m, 3.56)
        self.assertAlmostEqual(m.gap_at_standstill_m(3.56), 0.30)
        sig = inspect.signature(stop_margin_model)
        self.assertEqual(sig.parameters["latency_s"].default, 0.21)
        self.assertEqual(sig.parameters["brake_mps2"].default, 0.5)
        self.assertEqual(sig.parameters["base_margin_m"].default, 0.30)
        # Zero-valued inputs at their lo bound are accepted where the
        # bound is inclusive, rejected where exclusive.
        stop_margin_model(5, 1, 0.0, 0.0, latency_s=0.0,
                          base_margin_m=0.0)
        for kw in ({"fps": 0.0}, {"brake_mps2": 0.0}):
            args = dict(fps=5, confirm_frames=1, closing_mps=1.0,
                        dog_speed_mps=0.6)
            args.update(kw)
            with self.assertRaises(ValueError, msg=str(kw)):
                stop_margin_model(**args)
        with self.assertRaises(ValueError):
            stop_margin_model(5, 0, 1.0, 0.6)

    def test_max_dog_speed_and_simulate_bounds(self):
        self.assertEqual(max_dog_speed_mps(0.1, 5, 2, 1.4), 0.0)
        self.assertLessEqual(max_dog_speed_mps(10.0, 5, 2, 1.4), 0.6)
        with self.assertRaises(ValueError):
            max_dog_speed_mps(4.0, 0.0, 2, 1.4)
        with self.assertRaises(ValueError):
            simulate_approach(PerceptionPolicy(), 5, 2.0, 0.0)
        out = simulate_approach(PerceptionPolicy(), 5, 2.0, 4.0)
        self.assertIn(out["outcome"],
                      ("dog_stopped", "contact", "timeout"))

    def test_policy_constructor_exact_bounds(self):
        PerceptionPolicy(conf_min=1.0, stop_m=0.0, slow_m=0.0,
                         slow_bbox_h=0.0, stop_bbox_h=1.0)
        for kw in ({"conf_min": 0.0}, {"conf_min": 1.01},
                   {"stop_m": -0.01}, {"stop_m": 2.0, "slow_m": 1.0},
                   {"stop_bbox_h": 1.01},
                   {"slow_bbox_h": 0.7, "stop_bbox_h": 0.6},
                   {"confirm_frames": 0}, {"stale_s": 0.0},
                   {"pipeline_latency_s": -0.01,
                    "assumed_fps": 5.0}):
            with self.assertRaises(ValueError, msg=str(kw)):
                PerceptionPolicy(**kw)

    def test_policy_mutated_params_fail_closed(self):
        # Mutated past a _params_valid bound -> blind stop, never clear.
        for attr, bad in (("conf_min", 1.01), ("conf_min", 0.0),
                          ("confirm_frames", 11),
                          ("confirm_window", 31),
                          ("stop_m", 0.49), ("slow_scale", 1.01),
                          ("stop_bbox_h", 1.01)):
            p = PerceptionPolicy()
            setattr(p, attr, bad)
            dec = p.decide([], 0.0, 0.0)
            self.assertEqual((dec.action, dec.scale), ("stop", 0.0),
                             attr)

    def test_policy_clear_decision_exact(self):
        dec = PerceptionPolicy().decide([], 0.0, 0.0)
        self.assertEqual((dec.action, dec.scale, dec.persons),
                         ("clear", 1.0, 0))
        dec = PerceptionPolicy().decide(None, 0.0, 0.0)
        self.assertEqual((dec.action, dec.scale), ("stop", 0.0))

    def test_dynamic_zones_expand_by_model(self):
        p = PerceptionPolicy(assumed_fps=5.0)
        self.assertIsNotNone(p.margin)
        self.assertGreaterEqual(p.stop_m_eff,
                                p.margin.required_stop_zone_m)
        self.assertGreater(p.slow_m_eff, p.stop_m_eff)
        self.assertAlmostEqual(
            p.slow_m_eff,
            max(p.slow_m, p.stop_m_eff
                + p.margin.closing_mps * p.confirm_frames
                / p.margin.fps))


class TestNav2Survivors(unittest.TestCase):
    def test_constants_and_ros2_available_truth(self):
        self.assertEqual(ALERT_CAP, 200)
        self.assertEqual(CLOCK_LEARN_MIN_SAMPLES, 8)
        self.assertEqual(CLOCK_LEARN_MAX_GAP_S, 0.5)
        self.assertEqual(
            ros2_available(),
            importlib.util.find_spec("rclpy") is not None)

    def test_twist_defaults_and_dict_defaults(self):
        t = Twist()
        self.assertEqual((t.linear_x, t.linear_y, t.angular_z),
                         (0.0, 0.0, 0.0))
        t = Twist.from_dict({"linear": {"x": 0.4}, "angular": {}})
        self.assertEqual((t.linear_x, t.linear_y, t.angular_z),
                         (0.4, 0.0, 0.0))
        # Stamp dict bounds: sec=0 and sec=10**12 accepted, -1 rejected.
        self.assertEqual(
            Twist.from_dict({"header": {"stamp": {"sec": 0,
                                                  "nanosec": 0}},
                             "linear": {}, "angular": {}}).stamp, 0.0)
        with self.assertRaises(ValueError):
            Twist.from_dict({"header": {"stamp": {"sec": -1,
                                                  "nanosec": 0}},
                             "linear": {}, "angular": {}})

    def test_covariance_length_exactly_36(self):
        base = {"linear": {"x": 0.4}, "angular": {}}
        ok = Twist.from_dict({**base, "covariance": [0.0] * 36})
        self.assertEqual(len(ok.covariance), 36)
        for n in (35, 37):
            with self.assertRaises(ValueError):
                Twist.from_dict({**base, "covariance": [0.0] * n})
        # Unsized iterable: 37 entries must also be rejected (cap 37
        # materialisation, then length check).
        with self.assertRaises(ValueError):
            Twist.from_dict({**base,
                             "covariance": iter([0.0] * 37)})

    def test_bridge_constructor_exact_bounds(self):
        _, _, br = make_bridge(max_clock_offset_s=60)
        self.assertLessEqual(br.max_clock_offset_s, 2.25)
        with self.assertRaises(ValueError):
            make_bridge(max_clock_offset_s=61)
        with self.assertRaises(ValueError):
            make_bridge(max_clock_offset_s=0)
        with self.assertRaises(ValueError):
            make_bridge(allowed_frames=[])
        with self.assertRaises(ValueError):
            make_bridge(allowed_frames=[123])
        _, _, br = make_bridge(allowed_frames=["base_link"])
        self.assertEqual(br.allowed_frames, frozenset({"base_link"}))
        self.assertEqual(br.alerts_dropped, 0)
        self.assertTrue(all(v == 0 for v in br.stats.values()))

    def test_stats_increment_by_exactly_one(self):
        a, b, br = make_bridge()
        self.assertTrue(br.on_cmd_vel(Twist(0.4, 0.0, 0.0), now=0.0))
        self.assertEqual(br.stats["accepted"], 1)
        # Invalid (NaN) command: rejected_invalid +1, accepted unchanged.
        br.on_cmd_vel(Twist(float("nan"), 0.0, 0.0), now=0.1)
        self.assertEqual(br.stats["rejected_invalid"], 1)
        self.assertEqual(br.stats["accepted"], 1)

    def test_clock_offset_estimator_arithmetic(self):
        offset, unc, median_age, mad = estimate_clock_offset(
            [(10.0, 10.02), (11.0, 11.02), (12.0, 12.02)])
        self.assertAlmostEqual(median_age, 0.02)
        self.assertAlmostEqual(offset, 0.0)
        self.assertAlmostEqual(mad, 0.0)
        self.assertAlmostEqual(unc, 0.0)


class TestGovernorSurvivors(unittest.TestCase):
    """Continue Lane A (2026-12-21): survivors of the comparable
    governor sample-120 run (74/120 before, 805 mutants, tagged
    source). Each test names the survivor line(s) it kills.
    SIM/MOCK ONLY; caps 0.6/0.8 unchanged."""

    def test_token_predictable_boundaries(self):
        # L80 adjacency zip(row,row[1:]) + L115 neighbour-ratio
        # return: row-segment walk, no 10-run, 24 distinct, ratio
        # 30/35 adjacent pairs -> predictable only via the walk check.
        walk = "qwerty" "asdfgh" "zxcvbn" "123456" "qwerty" "asdfgh"
        self.assertTrue(token_is_predictable(walk))
        # L111 pairs>=15: exactly 15 alnum pairs, all neighbours,
        # segments symbol-separated so no 10-run / period / low
        # distinct can fire instead.
        fifteen = "qwerty!@#asdfgh$%^zxcvbn&*()_+-=[]{}"
        self.assertTrue(token_is_predictable(fifteen))
        # L97 distinct<12: exactly 12 distinct chars, len 36,
        # aperiodic, low adjacency -> NOT predictable.
        twelve = "99axk#9x#YM!k3x3BMxk$M3xB$B7Y#kBY9YM"
        self.assertEqual(len(set(twelve)), 12)
        self.assertFalse(token_is_predictable(twelve))
        # L198 _is_num int bound 10**15 exactly.
        self.assertTrue(_is_num(10 ** 15))
        self.assertFalse(_is_num(10 ** 15 + 1))
        self.assertFalse(_is_num(True))

    def test_geofence_validation_and_audit_bounds(self):
        # L239/L244 seg-intersect/adjacency: bowtie rejected,
        # plain square/triangle accepted (mutants equivalent via
        # the `and d1 and d2...` guard; pin the contract anyway).
        self.assertEqual(len(_validate_geofence(FENCE)), 4)
        with self.assertRaises(ValueError):
            _validate_geofence([(0, 0), (2, 2), (2, 0), (0, 2)])
        with self.assertRaises(ValueError):
            _validate_geofence([(0, 0), (1, 0)])
        # L168 sanitize len==limit stored whole; kind/detail caps.
        a = AuditLog()
        a.add(0.0, "k" * 128, "d" * 4096)
        self.assertEqual(len(a.entries[0]["kind"]), 128)
        self.assertEqual(len(a.entries[0]["detail"]), 4096)
        a.add(1.0, "k" * 200, "d" * 5000)
        self.assertEqual(len(a.entries[1]["kind"]), 128)
        self.assertEqual(len(a.entries[1]["detail"]), 4096)
        self.assertTrue(a.verify_chain())

    def test_audit_ctor_bounds_and_fresh_counters(self):
        # L322 max_entries validation (or->and mutant accepts 9),
        # L342 dropped_entries starts at exactly 0.
        for kw in ({"max_entries": 9}, {"max_entries": True},
                   {"checkpoint_every": 0},
                   {"checkpoint_every": True},
                   {"checkpoint_min_interval_s": -1.0},
                   {"checkpoint_key": b"short"}):
            with self.assertRaises(ValueError, msg=str(kw)):
                AuditLog(**kw)
        a = AuditLog(max_entries=10, checkpoint_every=1)
        self.assertEqual((a.dropped_entries, a.base_count,
                          a.total_count, a.checkpoints_written),
                         (0, 0, 0, 0))
        self.assertFalse(a.tamper_detected)
        # L316 defaults pinned exactly (checkpoint rate limit is
        # a safety-evidence bound, not a timing accident).
        sig = inspect.signature(AuditLog.__init__).parameters
        self.assertEqual(sig["checkpoint_every"].default, 100)
        self.assertEqual(
            sig["checkpoint_min_interval_s"].default, 1.0)
        self.assertEqual(sig["max_entries"].default, 20000)

    def test_audit_db_reload_and_load_prune(self):
        # L423 startup chain check, L443 COUNT(*) index, L384 DB
        # file mode 0600, L454 load-prune base_head row index.
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "audit.db")
            a = AuditLog(db)
            hashes = [a.add(float(i), "k", f"d{i}")
                      for i in range(15)]
            self.assertEqual(
                stat.S_IMODE(os.stat(db).st_mode), 0o600)
            b = AuditLog(db)  # clean reload: loaded, not tampered
            self.assertFalse(b.tamper_detected)
            self.assertEqual((len(b.entries), b.total_count),
                             (15, 15))
            self.assertTrue(b.verify_chain())
            # Reopen with smaller retention: load-prune to 10,
            # base anchored at the 5th entry's hash, still clean
            # on a second reload (no double-counted base).
            c = AuditLog(db, max_entries=10)
            self.assertFalse(c.tamper_detected)
            self.assertEqual((len(c.entries), c.base_count,
                              c.dropped_entries, c.total_count),
                             (10, 5, 5, 15))
            self.assertEqual(c.base_head, hashes[4])
            self.assertEqual(c.entries[0]["detail"], "d5")
            self.assertTrue(c.verify_chain())
            e = AuditLog(db, max_entries=10)
            self.assertFalse(e.tamper_detected)
            self.assertEqual((len(e.entries), e.base_count),
                             (10, 5))

    def test_audit_checkpoint_startup_states(self):
        # L495 missing-checkpoint condition, L522 verify-ok path.
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "audit.db")
            cp = os.path.join(d, "cp.json")
            fresh = AuditLog(checkpoint_path=cp)  # empty, no cp yet
            self.assertFalse(fresh.tamper_detected)
            a = AuditLog(db, checkpoint_path=cp, checkpoint_every=5,
                         checkpoint_min_interval_s=0.0)
            for i in range(5):
                a.add(float(i), "k", "d")
            self.assertEqual(a.checkpoints_written, 1)
            clean = AuditLog(db, checkpoint_path=cp,
                             checkpoint_every=5,
                             checkpoint_min_interval_s=0.0)
            self.assertFalse(clean.tamper_detected)
            self.assertEqual(clean.total_count, 5)
            os.remove(cp)  # missing over non-empty log: suspect
            missing = AuditLog(db, checkpoint_path=cp)
            self.assertTrue(missing.tamper_detected)
            allowed = AuditLog(db, checkpoint_path=cp,
                               allow_missing_checkpoint=True)
            self.assertFalse(allowed.tamper_detected)

    def test_audit_reverify_latches(self):
        # L539 unconfigured reverify is (True, ...); L643 written
        # checkpoint is expected (deletion detected); L557
        # truncated-vs-checkpoint reverify latches tamper.
        self.assertEqual(
            AuditLog().reverify(),
            (True, "chain ok (checkpointing not configured)"))
        with tempfile.TemporaryDirectory() as d:
            cp = os.path.join(d, "cp.json")
            a = AuditLog(checkpoint_path=cp, checkpoint_every=5,
                         checkpoint_min_interval_s=0.0)
            for i in range(5):
                a.add(float(i), "k", "d")
            self.assertTrue(a.reverify()[0])
            os.remove(cp)
            ok, _ = a.reverify()
            self.assertFalse(ok)
            self.assertTrue(a.tamper_detected)
        with tempfile.TemporaryDirectory() as d:
            cp = os.path.join(d, "cp.json")
            a = AuditLog(checkpoint_path=cp, checkpoint_every=5,
                         checkpoint_min_interval_s=0.0)
            for i in range(5):
                a.add(float(i), "k", "d")
            a.entries.pop()  # trailing truncation vs checkpoint
            ok, _ = a.reverify()
            self.assertFalse(ok)
            self.assertTrue(a.tamper_detected)

    def test_audit_checkpoint_write_path(self):
        # L659 every-N arithmetic, estop forces a checkpoint.
        with tempfile.TemporaryDirectory() as d:
            cp = os.path.join(d, "cp.json")
            a = AuditLog(checkpoint_path=cp, checkpoint_every=10,
                         checkpoint_min_interval_s=0.0)
            for i in range(9):
                a.add(float(i), "intent", "d")
            self.assertEqual(a.checkpoints_written, 0)
            self.assertFalse(os.path.exists(cp))
            a.add(9.0, "intent", "d")
            self.assertEqual(a.checkpoints_written, 1)
            a.add(10.0, "intent", "d")  # 11-10 < 10: no new cp
            self.assertEqual(a.checkpoints_written, 1)
            a.add(11.0, "estop", "d")  # force kind
            self.assertEqual(a.checkpoints_written, 2)
            with open(cp, encoding="utf-8") as fh:
                self.assertEqual(json.load(fh)["count"], 12)
        # L619 flush unconfigured: False, no failure counted.
        plain = AuditLog()
        self.assertFalse(plain.flush_checkpoint())
        self.assertEqual((plain.checkpoint_failures,
                          plain.checkpoints_written), (0, 0))

    def test_audit_checkpoint_loss_replace_reanchor(self):
        # L603 failures += 1 exactly, L623 existing-checkpoint
        # check on normal write, L579 reanchor bypasses it and
        # clears the latch only after a successful write.
        with tempfile.TemporaryDirectory() as d:
            cp = os.path.join(d, "cp.json")
            a = AuditLog(checkpoint_path=cp, checkpoint_every=5,
                         checkpoint_min_interval_s=0.0)
            for i in range(5):
                a.add(float(i), "k", "d")
            os.remove(cp)
            self.assertFalse(a.flush_checkpoint())
            self.assertTrue(a.tamper_detected)
            self.assertEqual(a.checkpoint_failures, 1)
            self.assertTrue(a.reanchor_checkpoint())
            self.assertFalse(a.tamper_detected)
            self.assertTrue(os.path.exists(cp))
        # L608 replaced/rolled-back checkpoint latches tamper.
        with tempfile.TemporaryDirectory() as d:
            cp = os.path.join(d, "cp.json")
            a = AuditLog(checkpoint_path=cp, checkpoint_every=5,
                         checkpoint_min_interval_s=0.0)
            for i in range(5):
                a.add(float(i), "k", "d")
            with open(cp, encoding="utf-8") as fh:
                data = json.load(fh)
            data["count"] += 1
            with open(cp, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
            os.chmod(cp, 0o600)
            self.assertFalse(a.flush_checkpoint())
            self.assertTrue(a.tamper_detected)
            self.assertEqual(a.checkpoint_failures, 1)

    def test_audit_checkpoint_rate_limit_boundary(self):
        # L627 elapsed < interval: at exactly the interval the
        # next checkpoint writes; just before, it does not.
        with tempfile.TemporaryDirectory() as d:
            cp = os.path.join(d, "cp.json")
            a = AuditLog(checkpoint_path=cp, checkpoint_every=1,
                         checkpoint_min_interval_s=10.0)
            patch = "patrol_os.governor.time.monotonic"
            with mock.patch(patch, return_value=1000.0):
                a.add(0.0, "k", "d")
            self.assertEqual(a.checkpoints_written, 1)
            with mock.patch(patch, return_value=1009.999):
                a.add(1.0, "k", "d")
            self.assertEqual(a.checkpoints_written, 1)
            with mock.patch(patch, return_value=1010.0):
                a.add(2.0, "k", "d")
            self.assertEqual(a.checkpoints_written, 2)

    def test_audit_evict_and_clone(self):
        # L725 overflow<=0 (11th entry evicts exactly one),
        # L733 base_head is the evicted entry's hash, L797 clone
        # carries no checkpoint expectation / path.
        a = AuditLog(max_entries=10)
        hashes = [a.add(float(i), "k", f"d{i}") for i in range(11)]
        self.assertEqual((len(a.entries), a.base_count,
                          a.dropped_entries, a.total_count),
                         (10, 1, 1, 11))
        self.assertEqual(a.base_head, hashes[0])
        self.assertTrue(a.verify_chain())
        with tempfile.TemporaryDirectory() as d:
            cp = os.path.join(d, "cp.json")
            src = AuditLog(checkpoint_path=cp, checkpoint_every=2,
                           checkpoint_min_interval_s=0.0)
            src.add(0.0, "k", "d")
            src.add(1.0, "k", "d")
            clone = src.clone()
            self.assertIsNone(clone.checkpoint_path)
            self.assertFalse(clone._checkpoint_expected)
            self.assertTrue(clone.reverify()[0])
            clone.add(2.0, "k", "d")
            self.assertEqual(len(src.entries), 2)
            self.assertTrue(clone.verify_chain())

    def test_governor_ctor_ack_validation(self):
        # L853/L856 ack timing params validated (or->and mutants
        # accept negatives/NaN), L876 generated-token prod path
        # requires ack auth with a distinct ack token.
        for kw in ({"ack_lockout_s": -1.0},
                   {"ack_failure_window_s": float("nan")},
                   {"ack_lockout_cap_window_s": "x"},
                   {"ack_lockout_total_cap_s": -1.0},
                   {"ack_lockout_total_cap_s": float("inf")}):
            with self.assertRaises(ValueError, msg=str(kw)):
                Governor(MockAdapter(), motion_token="local-only",
                         **kw)
        ok = Governor(MockAdapter(), motion_token="local-only",
                      ack_lockout_total_cap_s=0.0)
        self.assertEqual(ok._ack_lockout_total_cap_s, 0.0)
        prod = Governor(MockAdapter())  # generated strong tokens
        self.assertTrue(prod.ack_auth_required)
        self.assertEqual(len(prod.motion_token), 64)
        self.assertEqual(len(prod.ack_token), 64)
        self.assertNotEqual(prod.ack_token, prod.motion_token)
        sim = Governor(MockAdapter(), motion_token="local-only")
        self.assertFalse(sim.ack_auth_required)

    def test_governor_checkpoint_failure_alert_once(self):
        # L974 _audit_failures_seen starts at 0: first failure
        # batch alerts on tick, second tick does not repeat it.
        audit = AuditLog()
        audit.checkpoint_failures = 1
        audit.checkpoint_error = "disk"
        g = Governor(MockAdapter(), motion_token="local-only",
                     audit=audit)
        g.tick(0.0)
        self.assertEqual(len(g.alerts), 1)
        self.assertIn("checkpoint write failing", g.alerts[0][1])
        g.tick(0.1)
        self.assertEqual(len(g.alerts), 1)

    def test_governor_invalid_clock_and_moving(self):
        # L1051 _is_moving(NaN) at idle standstill is False,
        # L1346 move at invalid clock rejected/not stored while
        # anyone-can-stop still stops, L1098 that stop leaves
        # motion unconfirmed with untimed coast.
        a = MockAdapter()
        g = Governor(a, motion_token="local-only")
        g.set_deadman(True)
        self.assertFalse(g._is_moving(float("nan")))
        self.assertFalse(g.submit_intent(
            Intent("move", vx=0.4, source="brain",
                   token="local-only"), float("nan")))
        self.assertIsNone(g._intent)
        self.assertEqual(a.names(), [])
        self.assertTrue(g.submit_intent(
            Intent("stop", source="tunnel"), float("nan")))
        self.assertEqual(g.state, "HELD")
        self.assertTrue(g._unconfirmed_motion)
        self.assertEqual(g._coast_until, float("inf"))
        self.assertEqual(a.names(), ["StopMove"])

    def test_governor_reanchor_auth_gate(self):
        # L1253 reanchor refuses on failed auth (wrong token or
        # non-operator source, latch kept) and succeeds only for
        # operator + ack token.
        with tempfile.TemporaryDirectory() as d:
            cp = os.path.join(d, "cp.json")
            audit = AuditLog(checkpoint_path=cp,
                             checkpoint_every=5,
                             checkpoint_min_interval_s=0.0)
            for i in range(5):
                audit.add(float(i), "k", "d")
            os.remove(cp)
            self.assertFalse(audit.flush_checkpoint())
            self.assertTrue(audit.tamper_detected)
            g = Governor(MockAdapter(), audit=audit)
            self.assertEqual(g.state, "HELD")
            self.assertFalse(g.reanchor_checkpoint(
                token="wrong" * 8, source="operator", now=10.0))
            self.assertTrue(audit.tamper_detected)
            self.assertFalse(g.reanchor_checkpoint(
                token=g.ack_token, source="brain", now=10.0))
            self.assertTrue(audit.tamper_detected)
            self.assertTrue(g.reanchor_checkpoint(
                token=g.ack_token, source="operator", now=10.0))
            self.assertFalse(audit.tamper_detected)
            self.assertTrue(os.path.exists(cp))

    def test_governor_estop_alert_shrink_pins(self):
        # L1471 stop defaults are not explicit ESTOP, L1522
        # standstill ESTOP zeroes speed/yaw (not moving after),
        # L1548 alert text bounded at exactly 1024 chars, L1585
        # zero gate latencies are valid shrink inputs.
        for fn in (Governor.request_stop, Governor._request_stop):
            self.assertIs(
                inspect.signature(fn)
                .parameters["explicit_estop"].default, False)
        a = MockAdapter()
        g = Governor(a, motion_token="local-only")
        g._speed = 0.005
        g._yaw_rate = 0.005
        g.estop(0.0)
        self.assertEqual((g.state, g._speed, g._yaw_rate,
                          g._standing, g._coast_until),
                         ("ESTOP", 0.0, 0.0, False, None))
        self.assertFalse(g._is_moving(0.0))
        self.assertEqual(a.names(), ["Damp"])
        g2 = Governor(MockAdapter(), motion_token="local-only")
        g2._alert(0.0, "x" * 2000)
        self.assertEqual(len(g2.alerts[-1][1]), 1024)

        class ZeroLatencyGate:
            sensor_latency_s = 0.0
            command_latency_s = 0.0
            brake_mps2 = 0.5

        g3 = Governor(MockAdapter(), motion_token="local-only",
                      gate=ZeroLatencyGate())
        self.assertAlmostEqual(g3.geofence_shrink_m(0.0), 0.40)
        self.assertAlmostEqual(g3.geofence_shrink_m(0.6), 0.76)

    def test_governor_fall_and_restart_unconfirmed(self):
        # L1646/L1658 fall tick: unconfirmed iff speed>0.01 or
        # state was MOVING (idle standstill fall is confirmed
        # stopped); L1868 same speed threshold on restart.
        # (speed, yaw, state, expected); L1646 is the fall
        # branch's yaw threshold (col 63), so yaw-only motion
        # must also latch unconfirmed.
        for speed, yaw, state, expected in (
                (0.0, 0.0, "IDLE", False),
                (0.5, 0.0, "IDLE", True),
                (0.0, 0.5, "IDLE", True),
                (0.0, 0.0, "MOVING", True)):
            a = MockAdapter()
            g = Governor(a, motion_token="local-only")
            g._speed = speed
            g._yaw_rate = yaw
            g.state = state
            a._s.fallen = True
            g.tick(0.0)
            self.assertEqual(g.state, "FAULT")
            self.assertIs(g._unconfirmed_motion, expected,
                          (speed, yaw, state))
        for speed, expected in ((0.0, False), (0.5, True)):
            g = Governor(MockAdapter(), motion_token="local-only")
            g._speed = speed
            g.on_restart(0.0)
            self.assertEqual(g.state, "HELD")
            self.assertIs(g._unconfirmed_motion, expected, speed)
        # L1646/L1658 are the LINK-LOST branch twins of the fall
        # checks above: same thresholds, LINK_LOST latch.
        for speed, state, expected in ((0.0, "IDLE", False),
                                       (0.5, "IDLE", True),
                                       (0.0, "MOVING", True)):
            a = MockAdapter()
            g = Governor(a, motion_token="local-only")
            g._speed = speed
            g.state = state
            a._s.connected = False
            g.tick(0.0)
            self.assertEqual(g.state, "LINK_LOST")
            self.assertIs(g._unconfirmed_motion, expected,
                          (speed, state))


if __name__ == "__main__":
    unittest.main()

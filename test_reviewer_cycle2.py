"""Deep Cycle 2 independent REVIEWER regression tests.

Each test asserts the SAFE behaviour. Tests that FAIL on the current
tree are confirmed breaks (see docs/reports/cycle2-reviewer.md);
coordinator fixes source, reviewer does not. Passing tests pin
invariants that held under attack (caps, Real refusal, stamped
replay-after-zero, ghost persistence, truncation vs latest ckpt).
Sim/mock only; no motion claim.
"""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "tools"))

from patrol_os import BodyD, Intent, MockAdapter, Pose
from patrol_os.obstacle import ObstacleGate, synthetic_wall

TOK = "reviewer-token"  # test fixture, not a real secret
FENCE = [(-1, -1), (3, -1), (3, 3), (-1, 3)]


def scene(wall_x=None):
    """84 far points (some in corridor at 4.5 m) + optional near wall."""
    pts = [(4.5, -2 + 0.05 * i, 0.3) for i in range(84)]
    if wall_x is not None:
        pts += synthetic_wall(wall_x)
    return pts


def make_body():
    a = MockAdapter()
    b = BodyD(a, geofence=FENCE, motion_token=TOK)
    b.set_deadman(True)
    return a, b


def drive(b, t, voxels, vx=0.6):
    b.heartbeat(t)
    b.update_voxels(list(voxels), t)
    b.update_pose(Pose(1, 1), t)
    b.submit(Intent("stand", token=TOK), t)
    b.tick(t)
    b.heartbeat(t)
    b.update_voxels(list(voxels), t)
    b.update_pose(Pose(1, 1), t)
    b.submit(Intent("move", vx=vx, token=TOK), t)
    return b.tick(t)


class TestVoxelBreaks(unittest.TestCase):
    def test_coherent_partial_dropout_does_not_clear_in_one_frame(self):
        # Near-wall points vanish; 84/97 far points remain (87% of
        # baseline = "coherent"). One such frame must not wipe the
        # remembered wall and clear at full speed.
        g = ObstacleGate()
        for _ in range(10):
            self.assertEqual(g.evaluate(scene(0.5), 0.6)[0], "stop")
        action, scale, _ = g.evaluate(scene(None), 0.6)
        self.assertNotEqual((action, scale), ("clear", 1.0),
                            "single coherent far frame cleared a "
                            "remembered 0.5 m wall at full speed")

    def test_ack_does_not_rearm_full_speed_on_collapsed_empty(self):
        # Wall -> fresh-but-empty collapse (no Move) -> ESTOP -> ack
        # -> still-empty frames must not emit Move at cap: ack reset
        # wiped baseline+memory, so empty reads as open space.
        a, b = make_body()
        t = 0.0
        for _ in range(10):
            drive(b, t, scene(0.5)); t += 0.2
        for _ in range(3):
            drive(b, t, []); t += 0.2
        self.assertNotIn("Move", a.names())
        b.estop(t, "reviewer")
        for _ in range(60):
            t += 0.1; b.heartbeat(t); b.tick(t)
        self.assertTrue(b.acknowledge(t))
        moves_before = a.names().count("Move")
        for _ in range(3):
            t += 0.2; drive(b, t, [])
        self.assertEqual(a.names().count("Move"), moves_before,
                         "ack + collapsed-empty frames emitted Move")

    def test_repeated_none_frames_bounded_decay_not_forever_stop(self):
        # Bounded-decay claim: collapse hold steps down. Repeated
        # None (same object) is deduped as same-frame, streak never
        # advances, stop is forever.
        g = ObstacleGate()
        for _ in range(10):
            g.evaluate(scene(0.5), 0.6)
        result = None
        for _ in range(150):
            result = g.evaluate(None, 0.6)
        self.assertNotEqual(result[0], "stop",
                            f"150 None frames still stop: {result} "
                            f"{g.diagnostics()}")

    def test_voxel_flood_reeval_bounded_cpu(self):
        # No point cap anywhere: 200k-point frame, governor
        # re-evaluates it at 20 Hz. One second of ticks must not
        # cost multiple seconds of CPU.
        g = ObstacleGate()
        big = [(1.0 + (i % 100) * 0.01, (i % 50) * 0.01, 0.3)
               for i in range(200000)]
        t0 = time.time()
        g.evaluate(big, 0.6)
        for _ in range(20):
            g.evaluate(big, 0.6)
        self.assertLess(time.time() - t0, 1.0,
                        "voxel flood: evaluate+20 re-evals unbounded")

    def test_ghost_never_auto_expires_pin(self):
        g = ObstacleGate()
        for _ in range(50):
            self.assertEqual(
                g.evaluate(synthetic_wall(0.25), 0.6)[0], "stop")


class TestNav2Breaks(unittest.TestCase):
    def _bridge(self, require_stamp=True):
        from patrol_os.nav2_bridge import Nav2Bridge
        a, b = make_body()
        b.heartbeat(99.0); b.update_voxels(scene(), 99.0)
        b.update_pose(Pose(1, 1), 99.0)
        b.submit(Intent("stand", token=TOK), 99.0); b.tick(99.0)
        return a, b, Nav2Bridge(b, TOK, require_stamp=require_stamp)

    def _feed(self, b, br, twist, now):
        b.update_voxels(scene(), now); b.update_pose(Pose(1, 1), now)
        return br.on_cmd_vel(twist, now)

    def test_rate_dropped_move_replay_after_zero_rejected(self):
        from patrol_os.nav2_bridge import Twist
        a, b, br = self._bridge()
        self.assertTrue(self._feed(b, br, Twist(0.4, 0, 0, stamp=100.0),
                                   100.0))
        # Rate-dropped (never forwarded, stamp not watermarked)...
        self.assertFalse(self._feed(b, br, Twist(0.4, 0, 0, stamp=100.01),
                                    100.005))
        # ...zero cancel...
        self.assertTrue(self._feed(b, br, Twist(0, 0, 0, stamp=100.008),
                                   100.01))
        # ...DDS redelivery of the rate-dropped move must not move.
        moves_before = a.names().count("Move")
        self.assertFalse(self._feed(b, br, Twist(0.4, 0, 0, stamp=100.01),
                                    100.04))
        b.heartbeat(100.06); b.update_voxels(scene(), 100.06)
        b.update_pose(Pose(1, 1), 100.06); b.tick(100.06)
        self.assertEqual(a.names().count("Move"), moves_before)

    def test_unstamped_zero_then_stamped_replay_rejected(self):
        from patrol_os.nav2_bridge import Twist
        a, b, br = self._bridge(require_stamp=True)
        self.assertTrue(self._feed(b, br, Twist(0.4, 0, 0, stamp=100.0),
                                   100.0))
        self.assertTrue(self._feed(b, br, Twist(0, 0, 0, stamp=None),
                                   100.1))
        self.assertFalse(self._feed(b, br, Twist(0.4, 0, 0, stamp=100.05),
                                    100.2),
                         "pre-cancel stamped move replayed after "
                         "unstamped zero")

    def test_stamped_replay_after_stamped_zero_pin(self):
        from patrol_os.nav2_bridge import Twist
        a, b, br = self._bridge()
        self.assertTrue(self._feed(b, br, Twist(0.4, 0, 0, stamp=100.0),
                                   100.0))
        self.assertTrue(self._feed(b, br, Twist(0, 0, 0, stamp=100.1),
                                   100.1))
        self.assertFalse(self._feed(b, br, Twist(0.4, 0, 0, stamp=100.0),
                                    100.2))

    def test_huge_int_axis_rejected_not_crash(self):
        from patrol_os.nav2_bridge import Twist
        a, b, br = self._bridge()
        try:
            ok = self._feed(b, br, Twist(10 ** 400, 0, 0, stamp=200.0),
                            200.0)
        except Exception as e:
            self.fail(f"huge-int axis crashed bridge: {e!r} "
                      "(no stop submitted)")
        self.assertFalse(ok)

    def test_covariance_flood_bounded_cpu(self):
        a, b, br = self._bridge()
        d = {"linear": {"x": 0.4}, "angular": {"z": 0.0},
             "header": {"stamp": {"sec": 200, "nanosec": 0},
                        "frame_id": "base_link"},
             "covariance": [0.0] * 2000000}
        t0 = time.time()
        self.assertFalse(self._feed(b, br, d, 200.0))
        self.assertLess(time.time() - t0, 0.1,
                        "covariance materialised before length check")


class TestPerceptionBreaks(unittest.TestCase):
    def test_invalid_detection_flood_is_not_clear(self):
        # Harness truncates at 302 examined; if all are invalid it
        # returns [] with dropped_overflow=0 -> policy clears.
        from patrol_os.perception import (Detection, Frame,
                                          PerceptionPolicy, YoloHarness)
        invalid = [Detection("person", 2.0, (0, 0, 0.5, 0.9), 0.3)] * 5000
        h = YoloHarness(backend=lambda f: invalid)
        out = h.detect(Frame(1, 10.0))
        decision = PerceptionPolicy().decide(out, 10.0, 10.0)
        self.assertNotEqual(decision.action, "clear",
                            f"invalid flood read as clear: out={len(out)} "
                            f"overflow={h.dropped_overflow}")

    def test_backend_non_iterable_raises_runtime_error(self):
        from patrol_os.perception import Frame, YoloHarness
        h = YoloHarness(backend=lambda f: 12345)
        with self.assertRaises(RuntimeError):
            h.detect(Frame(1, 10.0))

    def test_clear_hold_same_frame_pin(self):
        from patrol_os.perception import Detection, PerceptionPolicy
        p = Detection("person", 0.9, (0.4, 0.1, 0.2, 0.9), 0.5)
        pol = PerceptionPolicy()
        pol.decide([p], 1.0, 1.0)
        self.assertEqual(pol.decide([p], 1.1, 1.1).action, "stop")
        self.assertEqual(pol.decide([], 1.2, 1.2).action, "stop")
        self.assertEqual(pol.decide([], 1.2, 1.2).action, "stop")
        self.assertEqual(pol.decide([], 1.3, 1.3).action, "clear")


class TestAuditBreaks(unittest.TestCase):
    def _entries(self, n):
        from patrol_os.audit_checkpoint import GENESIS, chain_hash
        es, prev = [], GENESIS
        for i in range(n):
            h = chain_hash(prev, float(i), "cmd", f"m{i}")
            es.append({"t": float(i), "kind": "cmd",
                       "detail": f"m{i}", "hash": h})
            prev = h
        return es

    def test_truncation_vs_latest_checkpoint_pin(self):
        from patrol_os.audit_checkpoint import (make_checkpoint,
                                                verify_against_checkpoint)
        es = self._entries(10)
        cp = make_checkpoint(es, key=b"k" * 32, now=1.0)
        ok, _ = verify_against_checkpoint(es[:5], cp, b"k" * 32)
        self.assertFalse(ok)

    def test_forged_segment_manifest_rejected(self):
        # verify_segment never checks the manifest HMAC: truncate
        # the segment + rewrite count/head -> verifies ok.
        from patrol_os.audit_checkpoint import (segment_manifest,
                                                verify_segment)
        seg = self._entries(5)
        man = segment_manifest(seg, 0, key=b"k" * 32, now=1.0)
        forged = dict(man, count=3, head=seg[2]["hash"])
        ok, reason = verify_segment(seg[:3], forged)
        self.assertFalse(ok, f"forged manifest verified: {reason}")

    def test_verify_malformed_entries_returns_false_not_raise(self):
        from patrol_os.audit_checkpoint import (make_checkpoint,
                                                verify_against_checkpoint)
        es = self._entries(5)
        cp = make_checkpoint(es, key=b"k" * 32, now=1.0)
        bad = [dict(e) for e in es]
        del bad[2]["hash"]
        try:
            ok, _ = verify_against_checkpoint(bad, cp, b"k" * 32)
        except Exception as e:
            self.fail(f"malformed entries raised {e!r}")
        self.assertFalse(ok)

    def test_write_checkpoint_symlink_and_perms(self):
        from patrol_os.audit_checkpoint import (make_checkpoint,
                                                write_checkpoint)
        cp = make_checkpoint(self._entries(3), now=1.0)
        with tempfile.TemporaryDirectory() as td:
            victim = os.path.join(td, "victim")
            with open(victim, "w") as f:
                f.write("important")
            path = os.path.join(td, "cp.json")
            os.symlink(victim, f"{path}.tmp{os.getpid()}")
            write_checkpoint(cp, path)
            with open(victim) as f:
                self.assertEqual(f.read(), "important",
                                 "checkpoint write followed tmp symlink")
            self.assertFalse(os.path.islink(path))
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            path2 = os.path.join(td, "cp2.json")
            with open(f"{path2}.tmp{os.getpid()}", "w") as f:
                f.write("x")
            os.chmod(f"{path2}.tmp{os.getpid()}", 0o644)
            write_checkpoint(cp, path2)
            self.assertEqual(os.stat(path2).st_mode & 0o777, 0o600,
                             "pre-existing loose tmp perms survived")

    def test_growth_guard_full_of_critical_bounded_cpu(self):
        from patrol_os.audit_checkpoint import AuditGrowthGuard
        gd = AuditGrowthGuard(max_entries=20000)
        for i in range(20000):
            gd.append(float(i), "alert", f"crit{i}")
        t0 = time.time()
        for i in range(2000):
            gd.append(30000.0 + i, "alert", f"critX{i}")
        self.assertLess(time.time() - t0, 0.5,
                        "eviction scan is O(n) per append on stop path")

    def test_growth_guard_huge_detail_and_drain_reset(self):
        from patrol_os.audit_checkpoint import AuditGrowthGuard
        gd = AuditGrowthGuard(max_entries=100, max_bytes=1024)
        gd.append(0.0, "cmd", "x" * 100000)
        self.assertLessEqual(gd._bytes, 1024 + 100000)  # sanity
        self.assertTrue(gd.should_rotate())
        # A single oversized entry must not be retained unbounded:
        self.assertTrue(all(len(str(e["detail"])) <= 10000
                            for e in gd.entries),
                        "oversized detail retained verbatim")
        gd2 = AuditGrowthGuard(max_entries=100)
        gd2.append(0.0, "cmd", "same")
        gd2.drain()
        self.assertEqual(gd2.append(0.5, "cmd", "same"), "stored",
                         "drain() left coalesce table: post-rotation "
                         "entry coalesced away")


class TestOpsAndInvariants(unittest.TestCase):
    def test_caps_and_real_refusal_pin(self):
        from patrol_os.governor import MAX_SPEED, MAX_TURN
        from patrol_os.port import RealWebRTCAdapter
        self.assertEqual((MAX_SPEED, MAX_TURN), (0.6, 0.8))
        r = RealWebRTCAdapter()
        with self.assertRaises(NotImplementedError):
            r.move(0.1, 0.0, 0.0)
        with self.assertRaises(NotImplementedError):
            r.stand_up()

    def test_first_boot_scrub_common_secret_forms(self):
        from first_boot import scrub
        for s in ("api_key=ZZZVALUE", "Authorization: Bearer ZZZVALUE",
                  "pwd=ZZZVALUE", "https://user:ZZZVALUE@host",
                  "credential: ZZZVALUE", "secret_key ZZZVALUE"):
            self.assertNotIn("ZZZVALUE", scrub(s), f"leaks: {s.split()[0]}")


if __name__ == "__main__":
    unittest.main()

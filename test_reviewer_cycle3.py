"""Deep Cycle 3 independent REVIEWER probes (falsification, not praise).

Cycle 3 closing: all 17 expected-failure breaks are fixed and the
markers removed; the tests below assert the SAFE behaviour. Tests
that pinned the buggy behaviour (Lane D false-clear, Lane F repros
present, unauthenticated tamper ack) were updated with justification
in place. Mock/sim only; caps 0.6/0.8 untouched.
"""
import io
import json
import os
import sqlite3
import stat
import sys
import tempfile
import unittest
import contextlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "tools"))
from patrol_os.bodyd import BodyD, token_is_predictable
from patrol_os.governor import AuditLog, Governor
from patrol_os.obstacle import ObstacleGate
from patrol_os.port import Intent, MockAdapter, Pose

TOK = "local-only"  # explicit test token (default now generated strong)
FENCE = [(-1, -1), (3, -1), (3, 3), (-1, 3)]
NAN, INF = float("nan"), float("inf")


def _paths(d):
    return os.path.join(d, "audit.db"), os.path.join(d, "checkpoint.json")


def _sql(db, q, args=()):
    con = sqlite3.connect(db)
    con.execute(q, args)
    con.commit()
    con.close()


def _log(db, cp, n=30, **kw):
    kw.setdefault("checkpoint_every", 10)
    kw.setdefault("checkpoint_min_interval_s", 0.0)
    a = AuditLog(db, checkpoint_path=cp, **kw)
    for i in range(n):
        a.add(float(i), "intent", f"move #{i}")
    return a


def _body(**kw):
    a = MockAdapter()
    b = BodyD(a, geofence=FENCE, motion_token=kw.pop("motion_token", TOK), **kw)
    b.set_deadman(True)
    return a, b


def _drive(b, t, vx=0.4, source="brain"):
    b.heartbeat(t)
    b.update_voxels([], t)
    b.update_pose(Pose(1, 1), t)
    r = b.submit(Intent("move", vx=vx, source=source, token=TOK), t)
    b.tick(t)
    return r


# ------------------------------------------------------------------ Lane A
class TestLaneAHeld(unittest.TestCase):
    def test_truncation_latch_blocks_move_and_stand_ack_not_reanchor(self):
        with tempfile.TemporaryDirectory() as d:
            db, cp = _paths(d)
            _log(db, cp)
            _sql(db, "DELETE FROM audit WHERE rowid > 18")
            b = AuditLog(db, checkpoint_path=cp, checkpoint_every=10,
                         checkpoint_min_interval_s=0.0)
            self.assertTrue(b.tamper_detected)
            port = MockAdapter()
            g = Governor(port, audit=b, motion_token=TOK)
            g.set_deadman(True)
            self.assertEqual(g.state, "HELD")
            g.heartbeat(0.0); g.update_voxels([], 0.0)
            g.update_pose(Pose(0, 0), 0.0)
            g.submit_intent(Intent("move", vx=0.4, token=TOK), 0.0)
            g.tick(0.0)
            g.submit_intent(Intent("stand", token=TOK), 0.1)
            self.assertNotIn("Move", port.names())
            self.assertNotIn("StandUp", port.names())
            # unauthenticated ack must NOT clear tamper HELD (A8);
            # token ack clears the hold but NOT checkpoint suspension
            self.assertFalse(g.acknowledge(0.15))
            self.assertTrue(g.acknowledge(0.2, token=TOK))
            self.assertTrue(b.tamper_detected)
            self.assertFalse(b.flush_checkpoint())

    def test_hmac_strip_and_forge_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            db, cp = _paths(d)
            key = b"k" * 32
            _log(db, cp, checkpoint_key=key)
            with open(cp) as f:
                saved = json.load(f)
            for mutate in (
                    lambda c: c.pop("hmac"),
                    lambda c: c.update(count=5),
                    lambda c: c.pop("base_count"),
                    lambda c: c.update(base_count=20)):
                bad = dict(saved)
                mutate(bad)
                with open(cp, "w") as f:
                    json.dump(bad, f)
                os.chmod(cp, 0o600)
                b = AuditLog(db, checkpoint_path=cp, checkpoint_every=10,
                             checkpoint_min_interval_s=0.0,
                             checkpoint_key=key)
                self.assertTrue(b.tamper_detected, mutate)

    def test_checkpoint_write_replaces_symlink_not_target_0600(self):
        with tempfile.TemporaryDirectory() as d:
            db, cp = _paths(d)
            victim = os.path.join(d, "victim.txt")
            with open(victim, "w") as f:
                f.write("keep me")
            os.symlink(victim, cp)
            a = AuditLog(db, checkpoint_path=cp, checkpoint_every=5,
                         checkpoint_min_interval_s=0.0)
            # symlinked checkpoint at startup = tamper latch, not a crash
            self.assertTrue(a.tamper_detected)
            a2 = AuditLog(db, checkpoint_path=cp, checkpoint_every=5,
                          checkpoint_min_interval_s=0.0)
            self.assertTrue(a2.tamper_detected)
            # fresh log over a planted symlink: startup latches tamper
            # and checkpoint writes stay suspended, so the symlink
            # target is never written through (fail-safe, if blunt:
            # a planted symlink bricks checkpointing until removed
            # and re-anchored by an operator)
            db2 = os.path.join(d, "fresh.db")
            os.remove(cp)
            os.symlink(victim, cp)
            fresh = AuditLog(db2, checkpoint_path=cp, checkpoint_every=5,
                             checkpoint_min_interval_s=0.0)
            self.assertTrue(fresh.tamper_detected)
            for i in range(5):
                fresh.add(float(i), "intent", "x")
            self.assertEqual(open(victim).read(), "keep me")
            # the atomic writer itself replaces a symlink, never
            # follows it, and pins 0600
            from patrol_os.audit_checkpoint import (make_checkpoint,
                                                    write_checkpoint)
            write_checkpoint(make_checkpoint(fresh.entries), cp)
            self.assertEqual(open(victim).read(), "keep me")
            self.assertFalse(os.path.islink(cp))
            self.assertEqual(stat.S_IMODE(os.stat(cp).st_mode), 0o600)


class TestLaneABroke(unittest.TestCase):
    def test_BUG_reanchor_write_failure_clears_tamper_and_launders(self):
        # reanchor_checkpoint() clears tamper_detected BEFORE the write;
        # if the write fails it returns False but the latch is gone, and
        # the next successful flush anchors the truncated chain.
        with tempfile.TemporaryDirectory() as d:
            db, cp = _paths(d)
            _log(db, cp)
            _sql(db, "DELETE FROM audit WHERE rowid > 18")
            b = AuditLog(db, checkpoint_path=cp, checkpoint_every=10,
                         checkpoint_min_interval_s=0.0)
            self.assertTrue(b.tamper_detected)
            os.remove(cp)
            os.mkdir(cp)  # checkpoint write will fail
            self.assertFalse(b.reanchor_checkpoint())
            self.assertTrue(b.tamper_detected,
                            "failed reanchor must keep the tamper latch")
            os.rmdir(cp)
            b.flush_checkpoint()
            c = AuditLog(db, checkpoint_path=cp, checkpoint_every=10,
                         checkpoint_min_interval_s=0.0)
            self.assertTrue(c.tamper_detected,
                            "truncated chain must not verify after "
                            "a failed reanchor + flush")

    def test_BUG_prefix_deletion_plus_meta_edit_undetected(self):
        # Delete the first 20 rows, point audit_meta base at row 20:
        # checkpoint base_count/base_head (even HMAC-covered) are never
        # compared with the presented base, so prefix evidence loss
        # verifies clean. Legitimate eviction cannot produce base=20
        # with only 10 retained of max_entries=20000.
        with tempfile.TemporaryDirectory() as d:
            db, cp = _paths(d)
            key = b"k" * 32
            a = _log(db, cp, checkpoint_key=key)
            h20 = a.entries[19]["hash"]
            _sql(db, "DELETE FROM audit WHERE rowid <= 20")
            _sql(db, "INSERT OR REPLACE INTO audit_meta "
                     "VALUES('base_count','20')")
            _sql(db, "INSERT OR REPLACE INTO audit_meta "
                     "VALUES('base_head',?)", (h20,))
            b = AuditLog(db, checkpoint_path=cp, checkpoint_every=10,
                         checkpoint_min_interval_s=0.0,
                         checkpoint_key=key)
            self.assertTrue(b.tamper_detected,
                            "prefix truncation must latch")

    def test_BUG_corrupt_db_file_raises_instead_of_latching(self):
        # Lane A claim: startup verify failure latches, never raises.
        # A garbage DB file raises DatabaseError out of __init__
        # (CREATE TABLE is outside the guarded load).
        with tempfile.TemporaryDirectory() as d:
            db, cp = _paths(d)
            with open(db, "wb") as f:
                f.write(b"garbage" * 100)
            b = AuditLog(db, checkpoint_path=cp)
            self.assertTrue(b.tamper_detected)

    def test_BUG_load_cap_retention_double_counts_false_tamper(self):
        # DB larger than max_entries at load: memory is capped but DB
        # rows are not pruned and meta is not persisted, so the next
        # eviction double-counts the base; restart then false-latches
        # "checkpoint predates retained window" on an untampered log.
        with tempfile.TemporaryDirectory() as d:
            db, cp = _paths(d)
            a = AuditLog(db, checkpoint_path=cp, checkpoint_every=1000,
                         checkpoint_min_interval_s=0.0, max_entries=10000)
            for i in range(500):
                a.add(float(i), "intent", f"m{i}")
            a.flush_checkpoint()
            b = AuditLog(db, checkpoint_path=cp, checkpoint_every=1000,
                         checkpoint_min_interval_s=0.0, max_entries=100)
            self.assertFalse(b.tamper_detected)
            b.add(999.0, "intent", "x")
            c = AuditLog(db, checkpoint_path=cp, checkpoint_every=1000,
                         checkpoint_min_interval_s=0.0, max_entries=100)
            self.assertFalse(c.tamper_detected,
                             "untampered log must not false-latch")
            self.assertEqual(c.total_count, 501)

    def test_BUG_midrun_checkpoint_deletion_silently_rewritten(self):
        # No runtime re-verify: deleting the checkpoint mid-run is
        # invisible; the next periodic write silently replaces it,
        # tamper_detected stays False, no failure is counted.
        with tempfile.TemporaryDirectory() as d:
            db, cp = _paths(d)
            a = _log(db, cp)
            os.remove(cp)
            for i in range(30, 41):
                a.add(float(i), "intent", f"m{i}")
            self.assertTrue(a.tamper_detected or a.checkpoint_failures,
                            "mid-run checkpoint loss must surface")

    def test_BUG_surrogate_source_stop_raises_no_stopmove(self):
        # AuditLog.add encodes detail utf-8; a lone surrogate in the
        # intent source raises out of submit_intent BEFORE the stop
        # dispatch, so the stop is never issued. add() claim: never
        # raises / never blocks a stop.
        port = MockAdapter()
        g = Governor(port, motion_token=TOK)
        g.set_deadman(True)
        g.heartbeat(0.0); g.update_voxels([], 0.0)
        g.update_pose(Pose(0, 0), 0.0)
        g.submit_intent(Intent("move", vx=0.4, token=TOK), 0.0)
        g.tick(0.0)
        self.assertIn("Move", port.names())
        g.submit_intent(Intent("stop", source="x\ud800"), 0.1)
        self.assertIn("StopMove", port.names())

    def test_BUG_na_timestamp_entry_breaks_checkpointing(self):
        # Cross-lane: BodyD set_dashboard audits t="n/a" (Lane B);
        # audit_checkpoint._entry_ok requires numeric t, so every
        # later checkpoint refuses ("chain does not verify") and a
        # restart false-latches tamper on an untampered log.
        with tempfile.TemporaryDirectory() as d:
            db, cp = _paths(d)
            a = AuditLog(db, checkpoint_path=cp, checkpoint_every=5,
                         checkpoint_min_interval_s=0.0)
            for i in range(5):
                a.add(float(i), "intent", f"m{i}")
            a.add("n/a", "alert", "supervised dashboard disconnected")
            for i in range(5, 15):
                a.add(float(i), "intent", f"m{i}")
            self.assertTrue(a.flush_checkpoint(),
                            "checkpointing must survive bodyd's "
                            "disconnect alert entry")
            b = AuditLog(db, checkpoint_path=cp, checkpoint_every=5,
                         checkpoint_min_interval_s=0.0)
            self.assertFalse(b.tamper_detected)

    def test_BUG_ack_has_no_authentication(self):
        # acknowledge() takes no source/token: any caller that can
        # reach BodyD/Governor (e.g. a future dashboard/tunnel
        # transport exposing ack) clears tamper HELD and motion
        # resumes while tamper_detected is still True.
        with tempfile.TemporaryDirectory() as d:
            db, cp = _paths(d)
            _log(db, cp)
            _sql(db, "DELETE FROM audit WHERE rowid > 18")
            b = AuditLog(db, checkpoint_path=cp, checkpoint_every=10,
                         checkpoint_min_interval_s=0.0)
            port = MockAdapter()
            g = Governor(port, audit=b, motion_token=TOK)
            g.set_deadman(True)
            self.assertFalse(g.acknowledge(0.0),
                             "unauthenticated ack must not clear "
                             "tamper HELD")


# ------------------------------------------------------------------ Lane B
class TestLaneBHeld(unittest.TestCase):
    def test_allowlist_and_heartbeat_impersonation_variants(self):
        for src in ("dashboard", "tunnel", "Tunnel", "evil", "", None,
                    123, ["brain"], "brain ", "Brain"):
            a, b = _body()
            self.assertFalse(_drive(b, 0.0, source=src), src)
            self.assertNotIn("Move", a.names(), src)
        for src in ("dashboard", "evil", None, "Brain"):
            a, b = _body()
            _drive(b, 0.0)
            hb = b.governor._heartbeat_t
            b.submit(Intent("stop", source=src, token=TOK), 5.0)
            self.assertEqual(b.governor._heartbeat_t, hb, src)
            a, b = _body()
            _drive(b, 0.0)
            b.submit(Intent("hold", source=src, token=TOK), 5.0)
            self.assertEqual(b.governor._heartbeat_t, hb, src)

    def test_latch_ack_ordering_and_restart(self):
        a, b = _body()
        b.set_dashboard(False)
        self.assertFalse(b.acknowledge(0.0))  # ack while disconnected
        self.assertTrue(b.state()["dashboard_latched"])
        b.set_dashboard(True)                 # reconnect alone: no clear
        self.assertFalse(_drive(b, 0.1))
        self.assertNotIn("Move", a.names())
        self.assertTrue(b.acknowledge(0.2))
        self.assertTrue(_drive(b, 0.3))
        self.assertIn("Move", a.names())
        # latch survives crash/restart; ack before re-confirm clears
        # the governor hold only, not the dashboard latch
        a, b = _body()
        b.set_dashboard(False)
        b.crash()
        self.assertFalse(b.set_dashboard(True))
        b.restart(1.0)
        b.acknowledge(1.1)
        self.assertTrue(b.state()["dashboard_latched"])
        b.set_dashboard(True)
        self.assertTrue(b.acknowledge(1.2))
        self.assertFalse(b.state()["dashboard_latched"])

    def test_set_dashboard_truthy_non_true_fails_safe(self):
        a, b = _body()
        _drive(b, 0.0)
        b.set_dashboard(1)
        self.assertTrue(b.state()["dashboard_latched"])

    def test_strict_token_refuses_predictable(self):
        with self.assertRaises(ValueError):
            _body(require_strong_token=True)
        with self.assertRaises(ValueError):
            _body(require_strong_token="false")  # truthy: strict stays on


class TestLaneBBroke(unittest.TestCase):
    def test_BUG_unhashable_kind_raises(self):
        a, b = _body()
        self.assertFalse(b.submit(Intent(["move"], token=TOK), 0.0))
        self.assertFalse(b.submit(Intent({"k": 1}, token=TOK), 0.0))

    def test_BUG_dashboard_must_connect_truthy_fail_open(self):
        # `dashboard_must_connect is True`: 1/"true"/"yes" silently
        # disable the fail-closed boot latch (governor supervised
        # config, by contrast, type-checks bool and raises).
        for v in (1, "true", "yes"):
            a, b = _body(dashboard_must_connect=v)
            self.assertTrue(b.state()["dashboard_latched"], v)

    def test_BUG_strong_token_accepts_low_entropy_32_chars(self):
        self.assertTrue(token_is_predictable("a" * 32))
        self.assertTrue(token_is_predictable("abcd1234" * 4))

    def test_BUG_supervised_flip_bypasses_disconnect_latch(self):
        # Latch checks consult governor.supervised at submit/tick time;
        # flipping the attribute to autonomous while latched lets
        # actuating intents through with the dashboard still down.
        a, b = _body()
        _drive(b, 0.0)
        b.set_dashboard(False)
        self.assertTrue(b.state()["dashboard_latched"])
        b.governor.supervised = False
        _drive(b, 3.0)
        self.assertEqual(a.names().count("Move"), 1,
                         "latched disconnect must block Move even "
                         "after a supervised->autonomous flip")

    def test_BUG_governor_direct_dashboard_move_bypasses_allowlist(self):
        # Allowlist lives only in BodyD; Governor.submit_intent still
        # accepts source="dashboard" with the (predictable default)
        # token. Sole-egress holds only if nothing can reach
        # bodyd.governor -- it is a public attribute.
        a, b = _body()
        g = b.governor
        g.heartbeat(0.0); g.update_voxels([], 0.0)
        g.update_pose(Pose(1, 1), 0.0)
        g.submit_intent(Intent("move", vx=0.4, source="dashboard",
                               token=TOK), 0.0)
        g.tick(0.0)
        self.assertNotIn("Move", a.names())


# ------------------------------------------------------------------ Lane D
WALL = [(0.8, i * 0.1 - 0.8, 0.3) for i in range(17)]
BG = [(x, y, 0.3) for x in (-1, -0.5, 0, 0.5, 1, 1.5, 2, 2.5)
      for y in (-1.5, -1, -0.6, 0.6, 1, 1.5)]


class TestLaneD(unittest.TestCase):
    def test_coherent_partial_no_longer_false_clears(self):
        # CHANGED Cycle 3 closing (Lane D gate policy): this test
        # used to pin slow,slow,clear(scale=1.0) on the 3rd coherent
        # frame -- that expectation WAS the bug (sweep 0.408
        # conditional collision mechanism). Density-thinner vanish
        # (48/65) now latches bounded creep, never full-speed clear;
        # operator ack + 3 coherent frames is the clear path.
        g = ObstacleGate()
        for _ in range(10):
            action, scale, _ = g.evaluate(list(WALL + BG), 0.6,
                                          velocity=(0.6, 0, 0))
        self.assertEqual(action, "stop")
        seq = [g.evaluate(list(BG), 0.6, velocity=(0.6, 0, 0))
               for _ in range(4)]
        self.assertEqual([x[0] for x in seq],
                         ["slow", "slow", "slow", "slow"])
        self.assertTrue(all(x[1] <= 0.1 for x in seq))  # creep only
        self.assertTrue(g.diagnostics()["vanish_latched"])
        g.operator_ack()
        seq = [g.evaluate(list(BG), 0.6, velocity=(0.6, 0, 0))[0]
               for _ in range(3)]
        self.assertEqual(seq[-1], "clear")  # ack + confirmation

    def test_frozen_identical_frames_do_not_confirm_clear(self):
        # CHANGED Cycle 3 closing: identical content in fresh list
        # objects used to confirm a clear in 3 deliveries (frozen/
        # replayed frame). Now frozen repeats do not advance
        # confirmation and the vanish stays creep-latched.
        g = ObstacleGate()
        for _ in range(10):
            g.evaluate(list(WALL + BG), 0.6, velocity=(0.6, 0, 0))
        frozen = list(BG)
        seq = [g.evaluate(list(frozen), 0.6, velocity=(0.6, 0, 0))[0]
               for _ in range(3)]
        self.assertNotEqual(seq[-1], "clear")
        self.assertEqual(seq, ["slow", "slow", "slow"])

    def test_sweep_statistics_internally_consistent(self):
        from stop_distance_sweep import wilson
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "docs", "reports", "cycle3-stopsweep.json")
        with open(path) as f:
            d = json.load(f)
        total_k = 0
        for mode, v in d["by_mode"].items():
            c = v["collision"]
            total_k += c["k"]
            self.assertEqual(c["n"], 2000, mode)
            self.assertAlmostEqual(c["frac"], c["k"] / c["n"], places=12)
            lo, hi = wilson(c["k"], c["n"])
            self.assertAlmostEqual(c["wilson95"][0], lo, places=12)
            self.assertAlmostEqual(c["wilson95"][1], hi, places=12)
        overall = d["overall_equal_mode_weights"]["collision"]
        self.assertEqual(overall["k"], total_k)
        self.assertEqual(overall["n"], 8000)
        # censoring is real: 800/8000 runs never halted (deep
        # penetration break), margin floor is the censor bound
        self.assertEqual(d["overall_equal_mode_weights"]["halted"]["k"],
                         7200)
        self.assertLess(d["by_mode"]["coherent_partial"]
                        ["margin_m"]["min"], -0.65)

    def test_BUG_coherent_dropout_must_not_resume_full_speed(self):
        # Policy assertion the current gate fails: 3 coherent frames
        # (~0.3-1.0 s) is not enough evidence a remembered wall at
        # 0.8 m receded; full-speed clear is the 0.408 conditional
        # collision mechanism in the sweep.
        g = ObstacleGate()
        for _ in range(10):
            g.evaluate(list(WALL + BG), 0.6, velocity=(0.6, 0, 0))
        for _ in range(3):
            action, scale, _ = g.evaluate(list(BG), 0.6,
                                          velocity=(0.6, 0, 0))
        self.assertNotEqual((action, scale), ("clear", 1.0))


# ------------------------------------------------------------------ Lane E
class TestLaneE(unittest.TestCase):
    def test_blocked_stops_sequence_and_forbidden_method_named(self):
        import first_boot
        answers = iter(["blocked", ""])
        with contextlib.redirect_stdout(io.StringIO()):
            ok, recs = first_boot.run_guided(
                input_fn=lambda p="": next(answers))
        self.assertFalse(ok)
        self.assertEqual(len(recs), 1)
        with open(os.path.join(
                os.path.dirname(os.path.abspath(__file__)), "docs",
                "RUNBOOK-FIRST-BOOT.md")) as f:
            runbook = f.read()
        self.assertIn("rt/wirelesscontroller", runbook)
        self.assertIn("BLOCKED", runbook)

    def test_BUG_guided_pass_with_blank_log_fields(self):
        # Runbook: "an attestation with blank log fields is not a
        # pass" -- but run_guided accepts blank for every field and
        # returns ok=True for all 12 steps, T5/T6/T9 included.
        import first_boot
        answers = []
        for s in first_boot.STEPS:
            answers += ["pass", ""] + [""] * len(s.log_fields)
        it = iter(answers)
        with contextlib.redirect_stdout(io.StringIO()):
            ok, recs = first_boot.run_guided(
                input_fn=lambda p="": next(it))
        self.assertFalse(ok, "blank-field attestation must not pass")

    def test_BUG_tool_text_still_offers_ungoverned_or_simultaneous(self):
        # first_boot T6 still says "driver sportmode example /
        # governor only" (runbook: BLOCKED, governor only, examples
        # forbidden as substitute); T3 says stand "via app/controller"
        # while the code example streams (simultaneous clients).
        import first_boot
        text = {s.id: s.do for s in first_boot.STEPS}
        self.assertNotIn("sportmode example", text["T6"])
        self.assertNotIn("via app/controller", text["T3"])

    def test_BUG_continuity_check_cannot_detect_frame_reset(self):
        # T5a continuity (reconnect at the same taped spot, delta
        # <=0.10 m) passes trivially if pose resets to origin on
        # every connect; T5c drift then reads ~0 regardless of true
        # drift. The method needs a second known position/heading
        # between code sessions; the docs do not require one.
        root = os.path.dirname(os.path.abspath(__file__))
        docs = ""
        for rel in ("docs/RUNBOOK-FIRST-BOOT.md",
                    "docs/research/t0-t5-measurement-protocol.md"):
            with open(os.path.join(root, rel)) as f:
                docs += f.read()
        self.assertTrue(
            "reset-to-origin" in docs.lower()
            or "second known position" in docs.lower()
            or "second taped" in docs.lower(),
            "continuity method must exclude reset-to-origin")


# ------------------------------------------------------------------ Lane F
class TestLaneFReprosFixed(unittest.TestCase):
    """Each Lane F repro re-derived after the Cycle 3 closing fix:
    asserting the SAFE behaviour (was: asserting the bug present).
    The soak file carries the same 8 as named tests."""

    def _drive(self, b, t, vx=0.4):
        return _drive(b, t, vx=vx)

    def test_all_eight_repros_fixed(self):
        # 1. estop(NaN) must not Damp during coast
        a, b = _body(); self._drive(b, 0.0)
        b.submit(Intent("hold", token=TOK), 0.05); b.estop(NAN)
        self.assertNotIn("Damp", a.names(), "F1")
        # 2. stand/trick at NaN/inf must not actuate during coast
        for bad in (NAN, INF):
            a, b = _body(); self._drive(b, 0.0)
            b.submit(Intent("hold", token=TOK), 0.05)
            self.assertFalse(
                b.submit(Intent("stand", token=TOK), bad))
            self.assertNotIn("StandUp", a.names(), f"F2 {bad}")
        # 3. request_stop(NaN) stops + latches HELD, ack recovers
        #    (no NaN graded steps bricking ack until restart)
        a, b = _body(); self._drive(b, 0.0)
        b.governor.request_stop(NAN, "probe")
        self.assertIn("StopMove", a.names(), "F3 stop issued")
        self.assertNotIn("Damp", a.names(), "F3 no Damp")
        for t in (0.1, 10.0, 1000.0):
            b.tick(t)
        self.assertTrue(b.acknowledge(1001.0), "F3 ack recovers")
        # 4. tick(NaN) records unconfirmed motion; estop no Damp
        a, b = _body(); self._drive(b, 0.0); b.tick(NAN); b.estop(0.06)
        self.assertNotIn("Damp", a.names(), "F4")
        # 5. huge clock: actuating entry points refuse, no Damp
        a, b = _body(); big = 1e308
        b.heartbeat(big); b.update_voxels([], big)
        b.update_pose(Pose(1, 1), big)
        self.assertFalse(b.submit(
            Intent("move", vx=0.6, token=TOK), big))
        b.tick(big)
        b.estop(big); b.tick(big)
        self.assertNotIn("Damp", a.names(), "F5")
        self.assertNotIn("Move", a.names(), "F5")
        # 6. unhashable trick rejected, never raises
        a, b = _body()
        self.assertFalse(b.submit(
            Intent("trick", trick=["hello"], token=TOK), 0.0))
        self.assertNotIn("Trick", a.names(), "F6")
        # 7. restart preserves coast: ack re-StopMoves, stand waits
        a, b = _body(); self._drive(b, 0.0)
        b.submit(Intent("stop", token=TOK), 0.05); b.restart(0.06)
        self.assertTrue(b.acknowledge(0.07))
        b.submit(Intent("stand", token=TOK), 0.08)
        self.assertNotIn("StandUp", a.names(), "F7")
        # 8. Move send failure: StopMove attempted + coast, no Damp
        class Flaky(MockAdapter):
            fail_move = False

            def move(self, *x, **k):
                if self.fail_move:
                    raise RuntimeError("send fail")
                return super().move(*x, **k)
        a = Flaky(); b = BodyD(a, geofence=FENCE, motion_token=TOK)
        b.set_deadman(True)
        self._drive(b, 0.0)
        a.fail_move = True
        self._drive(b, 0.05)
        a.fail_move = False
        self.assertEqual(a.names()[-1], "StopMove", "F8 stop attempt")
        b.estop(0.06)
        self.assertNotIn("Damp", a.names(), "F8")


if __name__ == "__main__":
    unittest.main(verbosity=2)

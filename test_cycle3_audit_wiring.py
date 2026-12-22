"""Cycle 3 Lane A: audit checkpoint wiring into governor AuditLog.
Adversarial: trailing truncation, mutation, checkpoint corruption
(garbage/symlink/loose perms/HMAC forge/missing), checkpoint write
failure during ESTOP, restart with tampered log, growth bound.
Run: python3 test_cycle3_audit_wiring.py  (or pytest if available)"""
import json, os, sqlite3, stat, sys, tempfile, threading
import unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from patrol_os.audit_checkpoint import generate_key, read_checkpoint
from patrol_os.governor import AuditLog, Governor, MAX_SPEED, MAX_TURN
from patrol_os.port import Intent, MockAdapter, RealWebRTCAdapter


def _paths(d):
    return os.path.join(d, "audit.db"), os.path.join(d, "checkpoint.json")


def _log(db, cp, n=30, **kw):
    kw.setdefault("checkpoint_every", 10)
    kw.setdefault("checkpoint_min_interval_s", 0.0)
    a = AuditLog(db, checkpoint_path=cp, **kw)
    for i in range(n):
        a.add(float(i), "intent", f"move #{i}")
    return a


def _sql(db, q, args=()):
    con = sqlite3.connect(db)
    con.execute(q, args); con.commit(); con.close()


def test_periodic_checkpoint_every_n_0600_and_prev_chain():
    with tempfile.TemporaryDirectory() as d:
        db, cp = _paths(d)
        a = _log(db, cp, n=35)
        assert a.checkpoints_written == 3          # at 10/20/30
        assert stat.S_IMODE(os.stat(cp).st_mode) == 0o600
        saved = read_checkpoint(cp)
        assert saved["count"] == 30
        assert saved["head"] == a.entries[29]["hash"]
        assert saved["prev_checkpoint"] == a.entries[19]["hash"]
        assert not a.tamper_detected
        # extension past checkpoint + clean restart verifies, IDLE
        b = AuditLog(db, checkpoint_path=cp, checkpoint_every=10,
                     checkpoint_min_interval_s=0.0)
        assert not b.tamper_detected and b.total_count == 35
        assert b.verify_chain()
        g = Governor(MockAdapter(), audit=b, motion_token="local-only")
        assert g.state == "IDLE"


def test_restart_loads_and_continues_chain_not_genesis():
    with tempfile.TemporaryDirectory() as d:
        db, cp = _paths(d)
        a = _log(db, cp, n=12)
        head_before = a.entries[-1]["hash"]
        b = AuditLog(db, checkpoint_path=cp, checkpoint_every=10,
                     checkpoint_min_interval_s=0.0)
        assert len(b.entries) == 12               # loaded, not empty
        b.add(99.0, "cmd", "Move")
        # chained from previous head, not a second GENESIS chain
        assert b.verify_chain() and b.total_count == 13
        rows = sqlite3.connect(db).execute(
            "SELECT COUNT(*) FROM audit").fetchone()[0]
        assert rows == 13 and head_before != b.entries[-1]["hash"]


def test_trailing_truncation_restart_latches_held_ack_not_reanchor():
    with tempfile.TemporaryDirectory() as d:
        db, cp = _paths(d)
        _log(db, cp, n=30)
        _sql(db, "DELETE FROM audit WHERE rowid > 18")   # cut tail
        b = AuditLog(db, checkpoint_path=cp, checkpoint_every=10,
                     checkpoint_min_interval_s=0.0)
        assert b.verify_chain() is True     # chain alone still fooled
        assert b.tamper_detected
        assert "truncation" in b.startup_verify_reason
        port = MockAdapter()
        g = Governor(port, audit=b, motion_token="local-only")
        assert g.state == "HELD" and g._needs_ack
        # motion blocked in HELD; stop/ESTOP still available
        g.set_deadman(True); g.heartbeat(1.0)
        g.update_voxels([(2.0, 0.0, 0.0)], 1.0)
        g.submit_intent(Intent("move", vx=0.4, token="local-only"), 1.0)
        assert g.tick(1.0) == "HELD" and "Move" not in port.names()
        # ack = human inspection: clears hold, does NOT launder
        # checkpoint (writes stay suspended, evidence preserved)
        assert g.acknowledge(2.0, token="local-only") is True and g.state == "IDLE"
        cp_before = open(cp, "rb").read()
        for i in range(20):
            b.add(10.0 + i, "intent", "after ack")
        assert open(cp, "rb").read() == cp_before
        assert b.tamper_detected
        # explicit operator re-anchor resumes checkpointing
        assert b.reanchor_checkpoint() is True
        assert not b.tamper_detected
        assert read_checkpoint(cp)["count"] == b.total_count


def test_mutated_entry_restart_detected():
    with tempfile.TemporaryDirectory() as d:
        db, cp = _paths(d)
        _log(db, cp, n=20)
        _sql(db, "UPDATE audit SET detail='nothing happened' "
                 "WHERE rowid=5")
        b = AuditLog(db, checkpoint_path=cp)
        assert b.tamper_detected
        assert Governor(MockAdapter(), audit=b, motion_token="local-only").state == "HELD"


def test_checkpoint_corruption_variants_latch_never_crash():
    with tempfile.TemporaryDirectory() as d:
        db, cp = _paths(d)
        _log(db, cp, n=20)
        good = open(cp, "rb").read()
        # garbage JSON
        with open(cp, "wb") as f:
            f.write(b"{not json")
        os.chmod(cp, 0o600)
        assert AuditLog(db, checkpoint_path=cp).tamper_detected
        # symlinked checkpoint (planted redirect)
        victim = os.path.join(d, "victim.json")
        with open(victim, "wb") as f:
            f.write(good)
        os.chmod(victim, 0o600)
        os.unlink(cp); os.symlink(victim, cp)
        assert AuditLog(db, checkpoint_path=cp).tamper_detected
        # loose perms
        os.unlink(cp)
        with open(cp, "wb") as f:
            f.write(good)
        os.chmod(cp, 0o644)
        assert AuditLog(db, checkpoint_path=cp).tamper_detected
        # missing checkpoint over non-empty log
        os.unlink(cp)
        assert AuditLog(db, checkpoint_path=cp).tamper_detected
        # ...unless operator explicitly allows first enablement
        ok = AuditLog(db, checkpoint_path=cp,
                      allow_missing_checkpoint=True)
        assert not ok.tamper_detected


def test_hmac_key_wiring_forgery_and_wrong_key():
    with tempfile.TemporaryDirectory() as d:
        db, cp = _paths(d)
        kp = os.path.join(d, "audit.key")
        generate_key(kp)
        a = _log(db, cp, n=20, checkpoint_key_path=kp)
        assert "hmac" in read_checkpoint(cp)
        assert not AuditLog(db, checkpoint_path=cp,
                            checkpoint_key_path=kp).tamper_detected
        # wrong key
        assert AuditLog(db, checkpoint_path=cp,
                        checkpoint_key=b"x" * 32).tamper_detected
        # no key supplied for HMAC checkpoint: reject, never ignore
        assert AuditLog(db, checkpoint_path=cp).tamper_detected
        # forged shrink-count checkpoint (hide truncation)
        forged = read_checkpoint(cp); forged["count"] = 5
        with open(cp, "w") as f:
            json.dump(forged, f)
        os.chmod(cp, 0o600)
        _sql(db, "DELETE FROM audit WHERE rowid > 5")
        assert AuditLog(db, checkpoint_path=cp,
                        checkpoint_key_path=kp).tamper_detected
        # loose key file fails closed at construction
        os.chmod(kp, 0o644)
        try:
            AuditLog(db, checkpoint_path=cp, checkpoint_key_path=kp)
            raise AssertionError("accepted loose key perms")
        except PermissionError:
            pass


def test_checkpoint_write_failure_never_blocks_estop_or_stop():
    with tempfile.TemporaryDirectory() as d:
        bad_cp = os.path.join(d, "no-such-dir", "checkpoint.json")
        a = AuditLog(os.path.join(d, "audit.db"), checkpoint_path=bad_cp,
                     checkpoint_every=1, checkpoint_min_interval_s=0.0)
        port = MockAdapter()
        g = Governor(port, audit=a, motion_token="local-only")
        g.estop(1.0, "test-estop")          # standstill: Damp immediate
        assert "Damp" in port.names() and g.state == "ESTOP"
        assert a.checkpoint_failures > 0 and a.checkpoint_error
        assert not a.tamper_detected        # failure != tamper latch
        # graded stop path also completes under checkpoint failure
        port2 = MockAdapter()
        a2 = AuditLog(None, checkpoint_path=bad_cp, checkpoint_every=1,
                      checkpoint_min_interval_s=0.0)
        g2 = Governor(port2, audit=a2, motion_token="local-only")
        g2.request_stop(1.0, "test-stop")
        assert "StopMove" in port2.names() and g2.state == "STOPPING"
        # tick surfaces the failure as an alert, still ticks
        g2.tick(1.05)
        assert any("checkpoint write failing" in m
                   for _, m in g2.alerts)


def test_growth_bound_entries_db_detail_and_alerts():
    with tempfile.TemporaryDirectory() as d:
        db, cp = _paths(d)
        a = AuditLog(db, checkpoint_path=cp, checkpoint_every=50,
                     checkpoint_min_interval_s=0.0, max_entries=200)
        for i in range(5000):
            a.add(float(i), "intent", f"spam {i}")
        a.add(9999.0, "intent", "x" * 100000)     # giant detail
        assert len(a.entries) <= 200
        assert a.total_count == 5001
        assert a.dropped_entries == a.base_count > 4000
        assert len(a.entries[-1]["detail"]) <= AuditLog.MAX_DETAIL_CHARS
        assert a.verify_chain()
        rows = sqlite3.connect(db).execute(
            "SELECT COUNT(*) FROM audit").fetchone()[0]
        assert rows <= 200                          # DB pruned too
        # restart over pruned log + latest checkpoint verifies
        b = AuditLog(db, checkpoint_path=cp, checkpoint_every=50,
                     checkpoint_min_interval_s=0.0, max_entries=200)
        assert not b.tamper_detected, b.startup_verify_reason
        assert b.total_count == 5001 and b.verify_chain()
        # governor alerts bounded under alert spam
        g = Governor(MockAdapter(), audit=AuditLog(), motion_token="local-only")
        for i in range(3000):
            g._alert(float(i), f"spam alert {i}")
        assert len(g.alerts) <= Governor.ALERT_CAP
        assert g.alerts_dropped > 0


def test_checkpoint_predating_retained_window_latches():
    with tempfile.TemporaryDirectory() as d:
        db, cp = _paths(d)
        a = AuditLog(db, checkpoint_path=cp, checkpoint_every=10,
                     checkpoint_min_interval_s=0.0, max_entries=50)
        for i in range(10):
            a.add(float(i), "intent", f"x{i}")
        old_cp = open(cp, "rb").read()              # checkpoint @10
        for i in range(10, 500):
            a.add(float(i), "intent", f"x{i}")
        with open(cp, "wb") as f:                   # roll cp back
            f.write(old_cp)
        os.chmod(cp, 0o600)
        b = AuditLog(db, checkpoint_path=cp, max_entries=50)
        assert b.tamper_detected
        assert "predates retained window" in b.startup_verify_reason


def test_rollback_both_log_and_checkpoint_known_limitation():
    # QUALIFIER, not a pass claim: rolling BOTH log and checkpoint
    # back to an older valid pair verifies ok. Detecting that needs
    # an external monotonic anchor (off-host copy); do not overclaim.
    with tempfile.TemporaryDirectory() as d:
        db, cp = _paths(d)
        _log(db, cp, n=10)
        old_cp = open(cp, "rb").read()
        a = AuditLog(db, checkpoint_path=cp, checkpoint_every=10,
                     checkpoint_min_interval_s=0.0)
        for i in range(10, 40):
            a.add(float(i), "cmd", "Move")
        _sql(db, "DELETE FROM audit WHERE rowid > 10")
        with open(cp, "wb") as f:
            f.write(old_cp)
        os.chmod(cp, 0o600)
        b = AuditLog(db, checkpoint_path=cp)
        assert not b.tamper_detected   # undetectable without anchor


def test_rate_limit_and_flush_and_estop_force():
    with tempfile.TemporaryDirectory() as d:
        db, cp = _paths(d)
        a = AuditLog(db, checkpoint_path=cp, checkpoint_every=1,
                     checkpoint_min_interval_s=3600.0)
        for i in range(100):
            a.add(float(i), "intent", "spam")
        assert a.checkpoints_written == 1   # fsync DoS bound
        assert a.flush_checkpoint() is True  # ops hook forces
        assert read_checkpoint(cp)["count"] == 100
        # estop forces an attempt when not rate-limited
        a2 = AuditLog(None, checkpoint_path=os.path.join(d, "cp2.json"),
                      checkpoint_every=10000,
                      checkpoint_min_interval_s=0.0)
        a2.add(1.0, "estop", "deadman-released")
        assert a2.checkpoints_written == 1


def test_concurrent_adds_chain_and_checkpoint_hold():
    with tempfile.TemporaryDirectory() as d:
        db, cp = _paths(d)
        a = AuditLog(db, checkpoint_path=cp, checkpoint_every=25,
                     checkpoint_min_interval_s=0.0)
        threads = [threading.Thread(
            target=lambda k=k: [a.add(float(i), "intent", f"t{k}-{i}")
                                for i in range(100)])
            for k in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert a.total_count == 800 and a.verify_chain()
        assert a.flush_checkpoint()
        assert not AuditLog(db, checkpoint_path=cp).tamper_detected


def test_caps_unchanged_and_real_adapter_still_refuses():
    assert (MAX_SPEED, MAX_TURN) == (0.6, 0.8)
    r = RealWebRTCAdapter()
    for call in (r.stand_up, r.balance_stand, r.stop_move,
                 r.stand_down, r.damp):
        try:
            call(); raise AssertionError("real adapter moved")
        except NotImplementedError:
            pass
    for call in (lambda: r.move(0.1, 0, 0), lambda: r.trick("hello")):
        try:
            call(); raise AssertionError("real adapter moved")
        except NotImplementedError:
            pass



class TestCycle3AuditWiring(unittest.TestCase):
    """WS2: unittest wrapper over the function-style tests above.

    Without this, `unittest discover` collected 0 tests from this
    file and the tests only ran when invoked directly -- they were
    silently absent from every suite count/formula."""


for _name, _fn in list(globals().items()):
    if _name.startswith("test_") and callable(_fn):
        setattr(TestCycle3AuditWiring, _name, lambda self, fn=_fn: fn())
del _name, _fn


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn(); print("ok", name)

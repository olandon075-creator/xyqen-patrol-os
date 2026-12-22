"""Cycle 2 Lane F: audit checkpoint / truncation / growth tests.
Run: python3 -m pytest test_cycle2_audit.py -q  (or direct)"""
import copy, os, stat, sys, tempfile, time
import unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from patrol_os.audit_checkpoint import (
    AuditGrowthGuard, generate_key, load_key, make_checkpoint,
    read_checkpoint, segment_manifest, verify_against_checkpoint,
    verify_segment, write_checkpoint)
from patrol_os.governor import AuditLog


def _log(n=50):
    a = AuditLog()
    for i in range(n):
        a.add(float(i), "intent", f"move vx=0.10 #{i}")
    return a


def test_checkpoint_roundtrip_and_extension_ok():
    a = _log()
    cp = make_checkpoint(a.entries, now=1000.0)
    assert cp["count"] == 50 and cp["head"] == a.entries[-1]["hash"]
    ok, _ = verify_against_checkpoint(a.entries, cp)
    assert ok
    a.add(51.0, "cmd", "Move")          # growth past checkpoint is fine
    ok, _ = verify_against_checkpoint(a.entries, cp)
    assert ok


def test_trailing_truncation_detected_chain_alone_misses_it():
    a = _log()
    cp = make_checkpoint(a.entries, now=1000.0)
    truncated = a.entries[:30]
    b = AuditLog(); b.entries = copy.deepcopy(truncated)
    assert b.verify_chain() is True     # the Cycle 1 hole, demonstrated
    ok, reason = verify_against_checkpoint(truncated, cp)
    assert not ok and "truncation" in reason


def test_rollback_to_earlier_valid_prefix_detected():
    a = _log(20)
    cp_early = make_checkpoint(a.entries, now=1.0)
    for i in range(20, 60):
        a.add(float(i), "cmd", "Move")
    cp = make_checkpoint(a.entries, now=2.0,
                         prev_checkpoint=cp_early["head"])
    ok, reason = verify_against_checkpoint(a.entries[:20], cp)
    assert not ok


def test_rewrite_same_length_detected():
    a = _log()
    cp = make_checkpoint(a.entries, now=1000.0)
    evil = AuditLog()                   # attacker rebuilds a valid chain
    for i in range(50):
        evil.add(float(i), "intent", "nothing happened")
    assert evil.verify_chain() is True
    ok, reason = verify_against_checkpoint(evil.entries, cp)
    assert not ok and "head mismatch" in reason


def test_internal_tamper_detected_and_checkpoint_refuses_bad_chain():
    a = _log()
    cp = make_checkpoint(a.entries, now=1000.0)
    bad = copy.deepcopy(a.entries); bad[10]["detail"] = "edited"
    ok, _ = verify_against_checkpoint(bad, cp)
    assert not ok
    try:
        make_checkpoint(bad)
        raise AssertionError("checkpointed a broken chain")
    except ValueError:
        pass


def test_hmac_forgery_and_wrong_key_detected():
    a = _log()
    key = b"k" * 32
    cp = make_checkpoint(a.entries, key=key, now=1000.0)
    assert verify_against_checkpoint(a.entries, cp, key=key)[0]
    forged = dict(cp, count=10)         # shrink count to hide truncation
    assert not verify_against_checkpoint(a.entries[:10], forged, key=key)[0]
    assert not verify_against_checkpoint(a.entries, cp, key=b"x" * 32)[0]
    no_mac = {k: v for k, v in cp.items() if k != "hmac"}
    assert not verify_against_checkpoint(a.entries, no_mac, key=key)[0]


def test_key_file_0600_enforced_and_checkpoint_file_roundtrip():
    with tempfile.TemporaryDirectory() as d:
        kp = os.path.join(d, "audit.key")
        key = generate_key(kp)
        assert stat.S_IMODE(os.stat(kp).st_mode) == 0o600
        assert load_key(kp) == key
        try:
            generate_key(kp)            # never overwrite
            raise AssertionError("overwrote key")
        except FileExistsError:
            pass
        os.chmod(kp, 0o644)
        try:
            load_key(kp)
            raise AssertionError("accepted loose key perms")
        except PermissionError:
            pass
        a = _log(5)
        cp = make_checkpoint(a.entries, key=key, now=3.0)
        pp = os.path.join(d, "checkpoint.json")
        write_checkpoint(cp, pp)
        assert stat.S_IMODE(os.stat(pp).st_mode) == 0o600
        assert read_checkpoint(pp) == cp
        assert verify_against_checkpoint(a.entries, read_checkpoint(pp),
                                         key=key)[0]


def test_rotation_segments_chain_and_truncation_detected():
    a = _log(90)
    seg1, seg2 = a.entries[:40], a.entries[40:]
    m1 = segment_manifest(seg1, start_count=0, now=1.0)
    m2 = segment_manifest(seg2, start_count=40, prev_head=m1["head"], now=2.0)
    assert verify_segment(seg1, m1)[0] and verify_segment(seg2, m2)[0]
    assert m2["head"] == a.entries[-1]["hash"]
    assert not verify_segment(seg2[:-5], m2)[0]     # tail cut in segment
    assert not verify_segment(seg1, m2)[0]          # wrong segment


def test_spam_growth_bounded_and_critical_preserved():
    g = AuditGrowthGuard(max_entries=500, coalesce_window_s=1.0)
    for i in range(20000):              # intent spam, same detail
        g.append(i * 0.001, "reject", "unauthorized move from tunnel")
    assert len(g.entries) <= 500
    assert g.coalesced > 19000
    g.append(100.0, "estop", "deadman-released")
    assert any(e["kind"] == "estop" for e in g.entries)
    # flood with distinct non-critical: estop must survive eviction
    for i in range(5000):
        g.append(101.0 + i * 0.001, "intent", f"distinct {i}")
    assert len(g.entries) <= 500
    assert any(e["kind"] == "estop" for e in g.entries)
    assert g.dropped > 0                # loss counted, never silent
    assert g.should_rotate()


def test_append_never_raises_or_blocks_on_garbage():
    g = AuditGrowthGuard(max_entries=100)
    t0 = time.time()
    for bad in [(None, None, None), ("x", 1, object()), (float("nan"), "stop", "s")]:
        assert g.append(*bad) in ("stored", "coalesced")
    for i in range(5000):
        g.append(float(i), "stop", "graded")   # critical repeat cap
    assert time.time() - t0 < 2.0
    assert len(g.entries) <= 100


def test_hash_format_matches_governor_exactly():
    from patrol_os.audit_checkpoint import chain_hash, head_at
    a = _log(3)
    assert head_at(a.entries) == a.entries[-1]["hash"]
    assert chain_hash("GENESIS", 0.0, "intent", "move vx=0.10 #0") \
        == a.entries[0]["hash"]



class TestCycle2Audit(unittest.TestCase):
    """WS2: unittest wrapper over the function-style tests above.

    Without this, `unittest discover` collected 0 tests from this
    file and the tests only ran when invoked directly -- they were
    silently absent from every suite count/formula."""


for _name, _fn in list(globals().items()):
    if _name.startswith("test_") and callable(_fn):
        setattr(TestCycle2Audit, _name, lambda self, fn=_fn: fn())
del _name, _fn


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn(); print("ok", name)

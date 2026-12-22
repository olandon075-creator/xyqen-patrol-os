"""External audit checkpoint + growth guard. Standalone, stdlib only.

Problem (Cycle 1 UNKNOWN): the governor's hash-chained AuditLog detects
tamper/delete/reorder *inside* the retained entries, but trailing
truncation / rollback to an earlier valid prefix still verifies --
verify_chain() has no memory of how long the chain used to be.

Fix shape: periodically persist a small checkpoint OUTSIDE the audit
store: {count, head_hash, timestamp[, hmac]}. Verification then checks
that the first `count` entries still hash to `head_hash`. Entries past
the checkpoint are allowed (chain must still verify end to end).

Threat model, honestly:
- No HMAC key: detects accidental truncation, disk-full tail loss,
  naive rollback, and any tamper that does not also rewrite the
  checkpoint file. An attacker who can rewrite both files wins.
- HMAC key in a 0600 file (separate from the audit DB): checkpoint
  forgery additionally requires the key. Still not protection against
  an attacker with the key / root on the same host; that needs an
  off-host copy (out of scope, no network in this module).
- Rollback qualifier (reviewer R6): truncating entries AND rolling
  the checkpoint file back to an earlier valid (even HMAC-valid)
  checkpoint verifies ok. That is inherent without an external
  monotonic anchor (off-host copy / monotonic counter); "detects
  rollback" always means rollback against the LATEST checkpoint
  presented. prev_checkpoint chaining helps only if the verifier
  independently knows the expected previous checkpoint -- pass
  expected_prev_checkpoint / expected_prev_head / expected_start_count
  to the verify functions when it does.
- A manifest/checkpoint carrying an HMAC is never verified without
  the key: unverifiable authentication is rejected, not ignored.

Growth: AuditGrowthGuard bounds in-memory retention and coalesces
spam so audit growth can never block or OOM the stop path. append()
never raises and never does I/O.
"""
import hashlib, hmac, json, os, secrets, stat, time
from collections import deque

GENESIS = "GENESIS"
CRITICAL_KINDS = frozenset({"estop", "stop", "alert", "ack", "fault"})


def chain_hash(prev, t, kind, detail):
    """Exactly governor.AuditLog's hash format (kept in sync by test)."""
    return hashlib.sha256(
        f"{prev}|{t}|{kind}|{detail}".encode("utf-8", "replace")
    ).hexdigest()


def _entry_ok(e):
    # t numeric, or the legacy "n/a" unknown-time string BodyD used
    # to write (Cycle 3 reviewer A1): accepting it here un-bricks
    # checkpointing for logs written before the sentinel fix.
    # New entries always carry numeric t (AuditLog._sanitize_t).
    t = e.get("t") if isinstance(e, dict) else None
    return (isinstance(e, dict)
            and isinstance(e.get("hash"), str)
            and isinstance(e.get("kind"), str)
            and isinstance(e.get("detail"), str)
            and ((isinstance(t, (int, float))
                  and not isinstance(t, bool)) or t == "n/a"))


def head_at(entries, count=None, prev_head=GENESIS):
    """Recompute chain head over entries[:count] from prev_head;
    None if any entry is malformed or any stored hash disagrees
    (tamper/reorder/delete inside the prefix). Never raises on
    malformed entries (reviewer R6: startup verify crashing is
    not the same as HELD unless every caller catches)."""
    try:
        n = len(entries) if count is None else count
    except TypeError:
        return None
    if isinstance(n, bool) or not isinstance(n, int) \
            or n < 0 or n > len(entries) \
            or not isinstance(prev_head, str):
        return None
    last = prev_head
    for e in entries[:n]:
        if not _entry_ok(e):
            return None
        h = chain_hash(last, e["t"], e["kind"], e["detail"])
        if h != e["hash"]:
            return None
        last = h
    return last


def _canonical(cp):
    # base_count/base_head (Cycle 3, retained-window anchoring) are
    # HMAC-covered when present; checkpoints written before they
    # existed canonicalise exactly as before.
    keys = ["count", "head", "timestamp", "prev_checkpoint"]
    keys += [k for k in ("base_count", "base_head") if k in cp]
    return json.dumps({k: cp[k] for k in keys},
                      sort_keys=True, separators=(",", ":")).encode()


def make_checkpoint(entries, key=None, now=None, prev_checkpoint=None,
                    base_count=0, base_head=GENESIS):
    """Checkpoint over the current entry list. `entries` is the
    retained tail starting at absolute index `base_count`, chained
    from `base_head` (GENESIS/0 when nothing was ever evicted).
    Raises ValueError if the chain itself does not verify (never
    checkpoint a bad chain)."""
    if isinstance(base_count, bool) or not isinstance(base_count, int) \
            or base_count < 0 or not isinstance(base_head, str):
        raise ValueError("base_count/base_head malformed")
    head = head_at(entries, prev_head=base_head)
    if head is None:
        raise ValueError("audit chain does not verify; refusing checkpoint")
    cp = {"count": base_count + len(entries), "head": head,
          "timestamp": float(time.time() if now is None else now),
          "prev_checkpoint": prev_checkpoint,
          "base_count": base_count, "base_head": base_head}
    if key is not None:
        cp["hmac"] = hmac.new(key, _canonical(cp), hashlib.sha256).hexdigest()
    return cp


def verify_against_checkpoint(entries, cp, key=None,
                              expected_prev_checkpoint=None,
                              entries_base_count=None,
                              entries_base_head=None,
                              max_entries=None):
    """Returns (ok, reason), never raises on malformed input.
    Detects: internal tamper, trailing truncation (len < cp count),
    rollback/rewrite of the checkpointed prefix (head mismatch at
    cp count), forged checkpoint (HMAC). Rollback of BOTH entries
    and checkpoint to an earlier valid pair is undetectable without
    an external monotonic anchor (see module docstring); pass
    expected_prev_checkpoint when the verifier knows it."""
    if not isinstance(cp, dict) \
            or not isinstance(cp.get("count"), int) \
            or isinstance(cp.get("count"), bool) \
            or cp["count"] < 0 or not isinstance(cp.get("head"), str) \
            or not isinstance(cp.get("timestamp"), (int, float)) \
            or isinstance(cp.get("timestamp"), bool) \
            or "prev_checkpoint" not in cp:
        return False, "malformed checkpoint"
    if expected_prev_checkpoint is not None \
            and cp.get("prev_checkpoint") != expected_prev_checkpoint:
        return False, "prev_checkpoint mismatch (checkpoint chain broken)"
    if key is not None or "hmac" in cp:
        # An HMAC-bearing checkpoint verified without the key is
        # unverifiable authentication: reject, never ignore (R6).
        if key is None:
            return False, "checkpoint carries HMAC but no key supplied"
        mac = cp.get("hmac")
        if not isinstance(mac, str):
            return False, "checkpoint missing HMAC but key required"
        expect = hmac.new(key, _canonical(cp), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(mac, expect):
            return False, "checkpoint HMAC mismatch (forged or wrong key)"
    # Retained-window anchoring (Cycle 3): the log may have evicted
    # its oldest entries; `entries` is then the retained tail
    # starting at entries_base_count, chained from entries_base_head
    # (defaults: the checkpoint's own base fields, else GENESIS/0
    # for pre-Cycle-3 checkpoints). Eviction may have advanced past
    # the checkpoint's base since it was written -- that still
    # verifies, because reaching cp["head"] from the current base
    # is preimage-hard to fabricate. A checkpoint older than the
    # retained window (count < entries_base_count) cannot verify.
    base_count = cp.get("base_count", 0)
    base_head = cp.get("base_head", GENESIS)
    if isinstance(base_count, bool) or not isinstance(base_count, int) \
            or base_count < 0 or not isinstance(base_head, str):
        return False, "malformed checkpoint base_count/base_head"
    if entries_base_count is None:
        entries_base_count, entries_base_head = base_count, base_head
    if isinstance(entries_base_count, bool) \
            or not isinstance(entries_base_count, int) \
            or entries_base_count < 0 \
            or not isinstance(entries_base_head, str):
        return False, "malformed entries base_count/base_head"
    try:
        n_entries = len(entries)
    except TypeError:
        return False, "malformed entries (not a sequence)"
    # Prefix-truncation anchor check (Cycle 3 reviewer A3): deleting
    # a prefix and editing audit_meta base to match used to verify
    # clean, even HMAC'd, because checkpoint base fields were never
    # compared with the presented base. Legitimate eviction has a
    # shape: base only advances once total exceeds max_entries, and
    # retained then stays within the eviction chunk (<=10) of
    # max_entries. A base that advanced without that shape is
    # prefix deletion until an operator re-anchors. Residual: a
    # prefix deletion of <= chunk entries in a full retained window
    # is inside the slack and undetectable here -- bounded, stated.
    if entries_base_count < base_count:
        return False, ("entries base predates checkpoint base "
                       "(base rolled back; prefix tamper?)")
    if entries_base_count == base_count \
            and entries_base_head != base_head:
        return False, ("entries base_head != checkpoint base_head "
                       "at same base_count (meta edit / prefix "
                       "tamper)")
    if max_entries is not None and entries_base_count > base_count:
        total = entries_base_count + n_entries
        chunk = min(10, max_entries // 10 or 1)
        if total <= max_entries:
            return False, ("base advanced past checkpoint base "
                           f"({base_count} -> {entries_base_count}) "
                           f"while total {total} <= retention cap "
                           f"{max_entries}: legitimate eviction "
                           "cannot do that (prefix truncation + "
                           "meta edit?)")
        if n_entries < max_entries - chunk:
            return False, ("retained window not full "
                           f"({n_entries} < {max_entries - chunk}) "
                           "despite advanced base: prefix "
                           "truncation + meta edit?")
    retained_at_cp = cp["count"] - entries_base_count
    if retained_at_cp < 0:
        return False, ("checkpoint predates retained window "
                       f"(count {cp['count']} < base "
                       f"{entries_base_count}); cannot verify, "
                       "re-anchor required")
    if n_entries < retained_at_cp:
        return False, (f"trailing truncation/rollback: "
                       f"{entries_base_count + n_entries} entries < "
                       f"checkpointed {cp['count']}")
    prefix_head = head_at(entries, retained_at_cp,
                          prev_head=entries_base_head)
    if prefix_head is None:
        return False, "chain broken inside checkpointed prefix (tamper)"
    if prefix_head != cp["head"]:
        return False, "head mismatch at checkpoint count (rollback/rewrite)"
    if head_at(entries, prev_head=entries_base_head) is None:
        return False, "chain broken after checkpoint (tamper)"
    return True, (f"ok: {entries_base_count + n_entries} entries, "
                  f"checkpoint at {cp['count']}")


# ------------------------------------------------------------- key + files
def load_key(path):
    """Load HMAC key; refuse group/other-readable key files.

    WS6: O_NOFOLLOW + fstat (was stat-then-open following
    symlinks, with a TOCTOU swap window), regular file only,
    owner must be euid/root, size-capped -- same floor as
    read_checkpoint(), which this loader previously undercut.
    """
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"key file {path} is not a regular file")
        if st.st_mode & 0o077:
            raise PermissionError(f"key file {path} must be 0600 "
                                  f"(is {oct(st.st_mode & 0o777)})")
        if st.st_uid not in (os.geteuid(), 0):
            raise PermissionError(
                f"key file {path} owned by uid {st.st_uid}, "
                "not the service user or root")
        if st.st_size > 65536:
            raise ValueError("key file exceeds 65536 bytes")
        chunks, total = [], 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > 65536:
                raise ValueError("key file grew past size cap")
            chunks.append(chunk)
    finally:
        os.close(fd)
    key = b"".join(chunks).strip()
    if len(key) < 16:
        raise ValueError("key too short (<16 bytes)")
    return key


def generate_key(path):
    """Create a fresh 32-byte hex key, 0600, never overwriting."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                 | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        os.fchmod(fd, 0o600)
        view = memoryview(secrets.token_hex(32).encode())
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
    finally:
        os.close(fd)
    return load_key(path)


def write_checkpoint(cp, path):
    """Atomic write (unique tmp + rename + fsync), 0600. Raises on
    I/O error; callers on the stop path must catch.

    Tmp name is unpredictable and opened O_CREAT|O_EXCL (reviewer
    R6): the old predictable {path}.tmp{pid} with O_TRUNC followed
    a pre-planted symlink (victim overwritten, final path left a
    symlink, loose perms inherited). fchmod pins 0600 regardless
    of umask/pre-existing files; os.replace replaces a symlink at
    the final path itself, never its target."""
    data = json.dumps(cp, sort_keys=True).encode()
    fd = tmp = None
    for _ in range(16):
        tmp = f"{path}.tmp{os.getpid()}.{secrets.token_hex(8)}"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                         | getattr(os, "O_NOFOLLOW", 0), 0o600)
            break
        except FileExistsError:
            continue
    if fd is None:
        raise FileExistsError("could not create unique checkpoint tmp")
    try:
        os.fchmod(fd, 0o600)
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
    except BaseException:
        os.close(fd)
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    os.close(fd)
    try:
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)  # no orphan tmp on failed replace
        except OSError:
            pass
        raise
    try:  # fsync dir so the rename itself survives power loss
        dfd = os.open(os.path.dirname(os.path.abspath(path)), os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


def read_checkpoint(path):
    """Read a checkpoint symlink-safely (Cycle 3): O_NOFOLLOW (a
    planted symlink raises ELOOP instead of redirecting the read),
    regular file only, 0600 enforced (write_checkpoint always
    writes 0600, so looser means copied/chmodded -- reject, the
    caller treats it as corruption), size-capped. Raises OSError /
    ValueError on any problem; startup callers must catch and latch,
    never crash open."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > 65536:
            raise ValueError("checkpoint not a small regular file")
        if st.st_mode & 0o077:
            raise PermissionError(
                f"checkpoint {path} must be 0600 "
                f"(is {oct(st.st_mode & 0o777)})")
        chunks = []
        total = 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > 65536:  # grew between fstat and read
                raise ValueError("checkpoint grew past size cap")
            chunks.append(chunk)
    finally:
        os.close(fd)
    return json.loads(b"".join(chunks).decode())


# ------------------------------------------------------------ growth guard
class AuditGrowthGuard:
    """Bounded, spam-coalescing front buffer for audit entries.

    Policy (never blocks a stop):
    - append() is O(1), no I/O, never raises. Critical and
      non-critical entries live in separate deques so eviction is
      a popleft, never a scan (reviewer R7: scanning a full 20k
      critical guard cost 2.54 s per 2,000 appends -- a CPU DoS on
      the stop path if wired into AuditLog.add).
    - Identical (kind, detail) repeats inside `coalesce_window_s` are
      counted, not stored (intent-spam / alert-spam bound); critical
      kinds are never coalesced away, only counted if exact repeats
      exceed `critical_repeat_cap` in the window.
    - Retention is a hard cap of `max_entries`; overflow evicts the
      oldest NON-critical entry first, then oldest critical.
      Eviction is counted (`dropped`) so loss is visible, never
      silent -- and rotation (below) is expected to drain long
      before eviction.
    - Detail/kind are truncated to a bounded length on ingest
      (R7: a single 5 MB detail used to be retained verbatim;
      max_bytes was only a rotation signal). Truncation is marked.
    - should_rotate() signals the (off-stop-path) rotator by count
      or estimated bytes. drain() resets entries, byte count,
      counters AND the coalesce table (R7: a post-rotation repeat
      used to be coalesced away against the old segment).
    """
    MAX_DETAIL_CHARS = 4096
    MAX_KIND_CHARS = 128

    def __init__(self, max_entries=20000, max_bytes=8 * 1024 * 1024,
                 coalesce_window_s=1.0, critical_repeat_cap=50):
        if isinstance(max_entries, bool) \
                or not isinstance(max_entries, int) or max_entries < 10:
            raise ValueError("max_entries must be int >= 10")
        if isinstance(max_bytes, bool) \
                or not isinstance(max_bytes, (int, float)) \
                or not (max_bytes > 0):
            raise ValueError("max_bytes must be positive")
        self.max_entries, self.max_bytes = max_entries, max_bytes
        self.coalesce_window_s = coalesce_window_s
        self.critical_repeat_cap = critical_repeat_cap
        self._critical = deque()     # (seq, entry), oldest first
        self._noncritical = deque()  # (seq, entry), oldest first
        self._seq = 0
        self._count = 0
        self.coalesced = 0
        self.dropped = 0
        self._bytes = 0
        self._last_seen = {}   # (kind, detail) -> [last_t, count_in_window]

    @property
    def entries(self):
        """Retained entries oldest-first, as a deque snapshot.
        Merging is O(n); append/evict never pay it."""
        merged = sorted(self._critical + self._noncritical,
                        key=lambda se: se[0])
        return deque(e for _, e in merged)

    @entries.setter
    def entries(self, value):
        self._critical.clear()
        self._noncritical.clear()
        self._count = 0
        self._bytes = 0
        for e in value:
            self._store(e["t"], e["kind"], e["detail"])

    @staticmethod
    def _size(kind, detail):
        return len(kind) + len(detail) + 96  # hash + t + overhead est.

    def _truncate(self, text, limit):
        if len(text) <= limit:
            return text
        marker = f"...[truncated {len(text) - limit} chars]"
        return text[:max(0, limit - len(marker))] + marker

    def _store(self, t, kind, detail):
        e = {"t": t, "kind": kind, "detail": detail}
        self._seq += 1
        queue = (self._critical if kind in CRITICAL_KINDS
                 else self._noncritical)
        queue.append((self._seq, e))
        self._count += 1
        self._bytes += self._size(kind, detail)
        while self._count > self.max_entries:
            self._evict_one()

    def append(self, t, kind, detail):
        """Returns 'stored' | 'coalesced'. Never raises, never blocks."""
        try:
            kind = self._truncate(str(kind), self.MAX_KIND_CHARS)
            detail_text = str(detail)
            detail_limit = min(self.MAX_DETAIL_CHARS,
                               max(256, int(self.max_bytes)))
            detail = self._truncate(detail_text, detail_limit)
            key = (kind, detail, len(detail_text))
            rec = self._last_seen.get(key)
            if rec and isinstance(t, (int, float)) \
                    and not isinstance(t, bool) \
                    and isinstance(rec[0], (int, float)) \
                    and 0 <= t - rec[0] <= self.coalesce_window_s:
                rec[1] += 1
                cap = (self.critical_repeat_cap
                       if kind in CRITICAL_KINDS else 1)
                if rec[1] > cap:
                    self.coalesced += 1
                    rec[0] = t
                    return "coalesced"
            else:
                self._last_seen[key] = [t, 1]
                while len(self._last_seen) > 4096:
                    # Bound the spam table, O(1) oldest-first.
                    self._last_seen.pop(next(iter(self._last_seen)))
            self._store(t, kind, detail)
            return "stored"
        except Exception:
            self.dropped += 1
            return "coalesced"

    def _evict_one(self):
        queue = self._noncritical or self._critical
        if not queue:
            return
        _, e = queue.popleft()
        self._count -= 1
        self._bytes -= self._size(e["kind"], e["detail"])
        self.dropped += 1

    def should_rotate(self):
        return (self._count >= self.max_entries
                or self._bytes >= self.max_bytes)

    def drain(self):
        """Hand all retained entries to the rotator; reset counters
        and the coalesce table so the next segment starts clean."""
        out = list(self.entries)
        self._critical.clear()
        self._noncritical.clear()
        self._count = 0
        self._bytes = 0
        self.coalesced = 0
        self.dropped = 0
        self._last_seen = {}
        return out


def _manifest_canonical(m):
    return json.dumps({k: m[k] for k in
                       ("start_count", "count", "prev_head", "head",
                        "timestamp")},
                      sort_keys=True).encode()


def segment_manifest(entries, start_count, prev_head=GENESIS, key=None,
                     now=None):
    """Manifest for one rotated segment. Segments chain: each carries
    prev_head (head before its first entry) and head (after its last),
    so a pruned segment is still anchored by the next segment +
    checkpoint. Verify a segment by recomputing from prev_head.
    Raises ValueError on a broken/malformed segment."""
    if isinstance(start_count, bool) \
            or not isinstance(start_count, int) or start_count < 0:
        raise ValueError("start_count must be int >= 0")
    last = head_at(entries, prev_head=prev_head)
    if last is None:
        raise ValueError("segment chain broken; refusing manifest")
    m = {"start_count": start_count, "count": len(entries),
         "prev_head": prev_head, "head": last,
         "timestamp": float(time.time() if now is None else now)}
    if key is not None:
        m["hmac"] = hmac.new(key, _manifest_canonical(m),
                             hashlib.sha256).hexdigest()
    return m


def verify_segment(entries, manifest, key=None,
                   expected_prev_head=None, expected_start_count=None):
    """Returns (ok, reason), never raises on malformed input.

    HMAC (reviewer R6): a manifest carrying an HMAC is verified
    only with the key -- without it, rejected. Truncating the
    segment and rewriting count/head in the manifest therefore
    fails (HMAC mismatch, or unverifiable without key). Continuity:
    pass expected_prev_head / expected_start_count when the verifier
    knows the previous segment; without an external anchor, a fully
    rewritten manifest+segment pair with no key still verifies --
    that is the no-key threat model in the module docstring."""
    if not isinstance(manifest, dict):
        return False, "malformed manifest"
    for field in ("start_count", "count"):
        v = manifest.get(field)
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            return False, f"malformed manifest {field}"
    if not isinstance(manifest.get("prev_head"), str) \
            or not isinstance(manifest.get("head"), str) \
            or not isinstance(manifest.get("timestamp"), (int, float)) \
            or isinstance(manifest.get("timestamp"), bool):
        return False, "malformed manifest fields"
    if expected_prev_head is not None \
            and manifest["prev_head"] != expected_prev_head:
        return False, "prev_head mismatch (segment chain broken)"
    if expected_start_count is not None \
            and manifest["start_count"] != expected_start_count:
        return False, "start_count mismatch (segment chain broken)"
    if key is not None or "hmac" in manifest:
        if key is None:
            return False, "manifest carries HMAC but no key supplied"
        mac = manifest.get("hmac")
        if not isinstance(mac, str):
            return False, "manifest missing HMAC but key required"
        expect = hmac.new(key, _manifest_canonical(manifest),
                          hashlib.sha256).hexdigest()
        if not hmac.compare_digest(mac, expect):
            return False, "manifest HMAC mismatch (forged or wrong key)"
    try:
        n_entries = len(entries)
    except TypeError:
        return False, "malformed entries (not a sequence)"
    if n_entries != manifest["count"]:
        return False, "segment truncated/extended vs manifest"
    last = head_at(entries, prev_head=manifest["prev_head"])
    if last is None:
        return False, "segment chain broken"
    if last != manifest["head"]:
        return False, "segment head mismatch"
    return True, "ok"

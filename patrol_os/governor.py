"""Safety governor: SOLE motion egress to the dog (Claude plan s5).

Authority: ESTOP > geofence > obstacle > deadman/heartbeat > caps > intents.
Move re-emitted at 20 Hz (Claude correction; not 10 Hz) only while brain
heartbeat + dead-man are fresh. Graded stop: StopMove -> BalanceStand
hold 2 s -> StandDown -> Damp. Damp immediately ONLY on explicit ESTOP
at standstill (Gemini's StopMove+Damp-everywhere is superseded: damping a
walking 15 kg dog drops it). No AI imports. UNTESTED on hardware.
"""
import dataclasses, hashlib, itertools, json, math, os, re, secrets, sqlite3, stat, threading, time
from .audit_checkpoint import (load_key as _load_audit_key,
                               make_checkpoint, read_checkpoint,
                               verify_against_checkpoint, write_checkpoint)
from .obstacle import MAX_VOXEL_POINTS, ObstacleGate
from .port import Intent, Pose

MAX_SPEED, MAX_TURN = 0.6, 0.8
MOVE_HZ = 20.0
HEARTBEAT_STALE_S, VOXEL_STALE_S = 0.300, 0.500
POSE_STALE_S = 0.500  # geofence pose freshness (rate on Air UNKNOWN)
# CLAIMED ~1 s Move decay after refresh ceases (Cycle 1 Lane D, 4
# sources, none on this Air/firmware): if a StopMove was lost, decay
# may carry the dog ~1 s, so stand/trick/ESTOP-Damp wait that long.
# Still UNKNOWN on Air until T7; do not shorten on the 0.2 s report
# (that was another team's wrapper watchdog, not firmware).
STOP_COAST_S = 1.0
BRAIN_SIT_AFTER_S = 3.0
# A move intent is a short-lived set-point, not a standing order:
# without a fresh submission within this window it expires, even if
# heartbeat/voxel/pose keep refreshing (planner dead, heartbeat
# thread alive used to drive forever at the last velocity).
INTENT_TTL_S = 1.0
# Fence is a property line for the WHOLE dog, not its centre: shrink
# includes this assumed nose/body half-extent (ESTIMATE, unmeasured).
BODY_EXTENT_M = 0.30
GEOFENCE_BASE_MARGIN_M = 0.10
ACTUATING_KINDS = ("move", "stand", "trick")  # require motion token
KNOWN_KINDS = ACTUATING_KINDS + ("stop", "sit", "hold")
# Anyone-can-stop kinds: accepted from ANY source label, no token.
# stop = graded stop, hold = StopMove only. sit is deliberately NOT
# here: tunnel-labelled sit stays rejected (graded Damp DoS), and
# move/stand/trick from tunnel stay rejected outright.
ANYONE_STOP_KINDS = ("stop", "hold")
# Trick whitelist: only the legacy benign set, until Air trick
# availability is measured. FrontFlip/jump/wave/anything else is
# refused, never passed through to the adapter.
ALLOWED_TRICKS = frozenset({"hello", "stretch"})
# Actuating/sit intents are accepted ONLY from these exact local
# producer labels, at the governor itself (Cycle 3 closing: the
# allowlist used to live only in BodyD, so governor-direct dashboard
# Move with the token bypassed it). Anyone-can-stop is preserved:
# stop/hold from ANY source label, no token, but an untrusted stop
# never refreshes the brain heartbeat. Source is still self-declared
# in-process; transport wiring must construct dashboard intents
# server-side and never give the dashboard the token or ack.
LOCAL_MOTION_SOURCES = frozenset({"brain", "nav2", "schedule"})
# Resume-class actions (acknowledge / reanchor_checkpoint, Cycle 4
# Lane B): ONLY a local human operator may resume. Brain/nav2/
# schedule must not ack their own faults, and dashboard/tunnel can
# never ack -- even presenting a correct token (they must never
# hold one; if a transport ever exposes ack, the source label it
# constructs server-side is refused here, in code, not convention).
# Anyone-can-stop is unchanged: stop/hold/ESTOP need no auth.
ACK_SOURCES = frozenset({"operator"})
# Tokens that appear in this repo / are guessable (the old default
# is in here; anyone who has read the repo knows it).
PREDICTABLE_TOKENS = frozenset({
    "local-only", "test", "token", "password", "secret", "patrol",
    "xyqen", "go2", "dashboard", "brain", "changeme", "default",
})
MIN_STRONG_TOKEN_LEN = 32

# Keyboard/alphabet/digit sequences for the walk check below
# (Cycle 4 closing, reviewer queue #9): a hand-typed 36-char
# keyboard walk passed length/distinct/period checks as "strong".
_KEYBOARD_ROWS = ("1234567890", "qwertyuiop", "asdfghjkl",
                  "zxcvbnm", "abcdefghijklmnopqrstuvwxyz")
_KEYBOARD_ADJACENT = frozenset(
    pair for row in _KEYBOARD_ROWS
    for pair in zip(row, row[1:])) | frozenset(
    pair for row in _KEYBOARD_ROWS
    for pair in zip(row[1:], row))

def token_is_predictable(token):
    """Length + blocklist is not entropy (Cycle 3 reviewer B3):
    "a"*32 and "abcd1234"*4 passed as "strong". Also reject low
    distinct-character count, short-period repetition, and
    keyboard/alphabet/digit walks (Cycle 4 closing): a long run
    inside one sequence row, or a token whose adjacent pairs are
    mostly sequence neighbours (row jumps included), is a walk a
    human typed, not a generated secret. Heuristic floor, not an
    entropy proof -- secrets-generated is the path."""
    if (not isinstance(token, str)
            or token in PREDICTABLE_TOKENS
            or len(token) < MIN_STRONG_TOKEN_LEN):
        return True
    if len(set(token)) < 12:
        return True
    for period in range(1, 17):
        unit = token[:period]
        if (unit * (len(token) // period + 1))[:len(token)] == token:
            return True
    lowered = token.lower()
    for row in _KEYBOARD_ROWS:
        for seq in (row, row[::-1]):
            for start in range(len(seq) - 9):
                if seq[start:start + 10] in lowered:
                    return True
    pairs = [(a, b) for a, b in zip(lowered, lowered[1:])
             if a.isalnum() and b.isalnum()]
    if len(pairs) >= 15:
        neighbours = sum(1 for pair in pairs
                         if pair in _KEYBOARD_ADJACENT)
        if neighbours / len(pairs) >= 0.6:
            return True
    return False

def _token_eq(presented, expected):
    """Constant-time token compare. Non-str / surrogate presented
    tokens fail closed, never raise. Presented token is never
    logged anywhere."""
    if not isinstance(presented, str) or not isinstance(expected, str):
        return False
    try:
        return secrets.compare_digest(
            presented.encode("utf-8"), expected.encode("utf-8"))
    except (UnicodeEncodeError, ValueError):
        return False
# Audit text hygiene (WS6, Lane C): kind/detail/alert strings carry
# attacker-influenced values (intent source/kind/trick, estop
# reason, adapter exception text). Raw, they allowed log forging,
# terminal escape injection, bidi spoofing, and secret leakage.
# Central implementation lives in patrol_os/redact.py (shared with
# perception errors + transport gateway); sanitize centrally in
# AuditLog.add/_alert so no caller can forget.
from .redact import (safe_exception_text as _safe_exc,
                     sanitize_log_text as _sanitize_audit_text)

# Clock bound (Cycle 3 Lane F): finite-but-huge `now` (1e308) made
# now+2.6 == now and collapsed the graded stop to same-tick Damp.
# Times beyond this are treated as unknown time at every entry point.
# 1e10 s covers epoch clocks to year 2286 with float spacing ~2e-6 s.
MAX_NOW_S = 1e10
# Audit timestamp sentinel for unknown/invalid time (e.g. BodyD's
# dashboard-disconnect alert has no clock). A string "n/a" here used
# to brick checkpointing forever (Cycle 3 reviewer A1).
AUDIT_UNKNOWN_T = -1.0

def _is_num(v):
    # Bounded magnitude: math.isfinite(10**400) raises OverflowError,
    # which used to escape cap/freshness checks as a crash.
    # Exact type only (Cycle 5 closing): a float subclass overriding
    # __rmul__/__format__ passed isinstance checks, then broke the
    # cap (Move(99,...)) or crashed tick in alert formatting.
    return (type(v) in (int, float)
            and (type(v) is not int or abs(v) <= 10 ** 15))

def _cap(v, lim):
    # Non-finite intent values must mean "no motion", never full speed:
    # max(-lim, min(lim, nan)) == lim in Python (Phase 3 fault find).
    if not _is_num(v) or not math.isfinite(v): return 0.0
    return max(-lim, min(lim, float(v)))

def _valid_now(now):
    """Entry-point clock check: finite numeric within MAX_NOW_S.
    Non-finite/huge/non-numeric `now` is unknown time: actuating
    entry points refuse, stop entry points stop without Damp-ing
    (standstill unproven), ack refuses (Cycle 3 Lane F family)."""
    return _is_num(now) and math.isfinite(now) and abs(now) <= MAX_NOW_S

def _fresh(t, now, limit):
    """Timestamp t is fresh at `now` iff finite and 0 <= age <= limit.

    Future timestamps (clock jump / forged) are NOT fresh: age<0 used
    to pass `age > limit` forever (Cycle 1 Lane A find)."""
    return (_is_num(t) and _is_num(now) and math.isfinite(t)
            and math.isfinite(now) and 0.0 <= now - t <= limit)

def _validate_geofence(poly):
    if poly is None: return None
    pts = []
    for p in poly:
        x, y = p  # raises on malformed vertex: fail closed at config
        if not (_is_num(x) and _is_num(y)
                and math.isfinite(x) and math.isfinite(y)):
            raise ValueError(f"geofence vertex not finite numeric: {p!r}")
        pts.append((float(x), float(y)))
    if len(pts) < 3:
        raise ValueError("geofence needs >=3 vertices (or None for none)")
    # Reject self-intersecting (bowtie) fences: even-odd lobes would
    # silently authorize regions the operator did not draw.
    def seg_intersect(a, b, c, d):
        def cross(o, p, q):
            return ((p[0]-o[0])*(q[1]-o[1]) - (p[1]-o[1])*(q[0]-o[0]))
        d1, d2 = cross(c, d, a), cross(c, d, b)
        d3, d4 = cross(a, b, c), cross(a, b, d)
        return ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) \
            and d1 and d2 and d3 and d4
    n = len(pts)
    for i in range(n):
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1): continue  # adjacent
            if seg_intersect(pts[i], pts[(i+1) % n],
                             pts[j], pts[(j+1) % n]):
                raise ValueError("geofence is self-intersecting")
    return pts

def point_in_polygon(x, y, poly):
    inside = False; n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]; x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            if x < (x2 - x1) * (y - y1) / (y2 - y1) + x1: inside = not inside
    return inside

def dist_to_polygon_edge(x, y, poly):
    best = float("inf"); n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]; x2, y2 = poly[(i + 1) % n]
        dx, dy = x2 - x1, y2 - y1
        t = 0 if dx == dy == 0 else max(0, min(1, ((x-x1)*dx + (y-y1)*dy) / (dx*dx + dy*dy)))
        best = min(best, math.hypot(x - (x1 + t*dx), y - (y1 + t*dy)))
    return best

class AuditLog:
    """Hash-chained audit; optional SQLite WAL backing (Gemini delta).

    Cycle 3 wiring (audit_checkpoint.py, previously standalone):
    - Persisted entries are LOADED on startup (before: a restarted
      log started empty at GENESIS and appended a second chain into
      the same DB, so trailing truncation was undetectable in
      principle). Retention is bounded: only the last `max_entries`
      are kept in memory / in the DB; evicted prefix is anchored by
      (base_count, base_head) carried in every checkpoint.
    - If `checkpoint_path` is set, a {count, head} checkpoint is
      written outside the audit store every `checkpoint_every`
      entries (default 100; at 20 Hz Move auditing that is a
      ~2.5-5 s undetected-tail window), rate-limited to one fsync
      per `checkpoint_min_interval_s` (default 1 s, so entry spam
      cannot turn checkpointing into an fsync DoS; under spam the
      tail bound becomes time-based, not count-based -- stated, not
      hidden). estop/fault entries force an attempt (still
      rate-limited). Checkpoint file is 0600, symlink-safe atomic
      write; HMAC if a key is supplied (bytes, or
      `checkpoint_key_path` loaded with 0600 enforced).
    - Verify-on-startup: loaded chain + latest checkpoint are
      verified in __init__. Failure (truncation, mutation, corrupt/
      symlinked/loose-perm checkpoint, missing checkpoint over a
      non-empty log) sets `tamper_detected` -- it never raises and
      never crashes open. Governor latches HELD + ack on it.
      Checkpoint writes stay SUSPENDED while tamper is latched:
      re-checkpointing a truncated-but-internally-valid chain would
      launder the evidence. Only explicit `reanchor_checkpoint()`
      (operator, after inspection) clears it; governor ack does not.
    - Fail-safe: add()/checkpoint/DB failures NEVER raise and never
      block a stop/ESTOP path; they are counted (`checkpoint_error`,
      `checkpoint_failures`, `db_error`). Motion commands are issued
      before the audit add on every stop path, and the checkpoint
      fsync is small + rate-limited. (A hung filesystem can still
      stall any synchronous write; that residual is documented in
      the cycle-3 lane report, not claimed away.)
    - Qualifier (unchanged): rollback of BOTH log and checkpoint to
      an older valid pair is undetectable without an external
      monotonic anchor. This detects truncation/rollback against
      the LATEST checkpoint presented, nothing stronger.
    """
    MAX_DETAIL_CHARS = 4096
    MAX_KIND_CHARS = 128
    _FORCE_CHECKPOINT_KINDS = frozenset({"estop", "fault"})

    def __init__(self, db_path=None, checkpoint_path=None,
                 checkpoint_every=100, checkpoint_key=None,
                 checkpoint_key_path=None,
                 checkpoint_min_interval_s=1.0, max_entries=20000,
                 allow_missing_checkpoint=False):
        if isinstance(checkpoint_every, bool) \
                or not isinstance(checkpoint_every, int) \
                or checkpoint_every < 1:
            raise ValueError("checkpoint_every must be int >= 1")
        if isinstance(max_entries, bool) \
                or not isinstance(max_entries, int) or max_entries < 10:
            raise ValueError("max_entries must be int >= 10")
        if not _is_num(checkpoint_min_interval_s) \
                or not math.isfinite(checkpoint_min_interval_s) \
                or checkpoint_min_interval_s < 0:
            raise ValueError("checkpoint_min_interval_s must be >= 0")
        if checkpoint_key is not None and checkpoint_key_path is not None:
            raise ValueError("pass checkpoint_key or _key_path, not both")
        if checkpoint_key_path is not None:
            # Config error (missing/loose key) fails closed at
            # startup: silently dropping HMAC would be worse.
            checkpoint_key = _load_audit_key(checkpoint_key_path)
        if checkpoint_key is not None and (
                not isinstance(checkpoint_key, (bytes, bytearray))
                or len(checkpoint_key) < 16):
            raise ValueError("checkpoint_key must be >=16 bytes")
        self.entries = []; self._last = "GENESIS"; self._db = None
        self.db_error = None  # set if SQLite backing fails (disk full)
        self.base_count = 0; self.base_head = "GENESIS"
        self.dropped_entries = 0  # evicted by retention cap, counted
        self.checkpoint_path = checkpoint_path
        self.checkpoint_every = checkpoint_every
        self._checkpoint_key = (bytes(checkpoint_key)
                                if checkpoint_key is not None else None)
        self._checkpoint_min_interval_s = float(checkpoint_min_interval_s)
        self.max_entries = max_entries
        self.checkpoint_error = None; self.checkpoint_failures = 0
        self.checkpoints_written = 0
        self._last_checkpoint_count = 0
        self._last_checkpoint_attempt_mono = None
        self._prev_checkpoint_head = None
        self._checkpoint_expected = False
        self.tamper_detected = False
        self.startup_verify_reason = "not verified (no checkpointing)"
        self._lock = threading.RLock()
        if db_path:
            try:
                # WS6: sqlite3.connect follows symlinks and creates
                # the file with umask perms (chmod happened after,
                # leaving a readable window; a planted symlink
                # redirected the evidence DB onto another file).
                # Pre-create/pin 0600 with O_NOFOLLOW and refuse
                # symlinked/non-regular DB or WAL sidecars. A
                # same-directory attacker who can swap the file
                # between here and connect() is out of scope: the
                # state directory itself must be 0700 service-owned.
                for suffix in ("-wal", "-shm"):
                    side = db_path + suffix
                    if os.path.lexists(side):
                        sst = os.lstat(side)
                        if not stat.S_ISREG(sst.st_mode):
                            raise ValueError(
                                f"audit DB sidecar {side} is not a "
                                "regular file (symlink?)")
                        os.chmod(side, 0o600)
                fd = os.open(db_path, os.O_CREAT | os.O_RDWR
                             | getattr(os, "O_NOFOLLOW", 0), 0o600)
                try:
                    if not stat.S_ISREG(os.fstat(fd).st_mode):
                        raise ValueError(
                            "audit DB is not a regular file")
                    os.fchmod(fd, 0o600)
                finally:
                    os.close(fd)
                self._db = sqlite3.connect(db_path,
                                           check_same_thread=False)
                self._db.execute("PRAGMA journal_mode=WAL")
                self._db.execute("CREATE TABLE IF NOT EXISTS audit "
                                 "(t REAL, kind TEXT, detail TEXT, "
                                 "hash TEXT)")
                # Retained-window anchor persists across restart (the
                # DB rows themselves are pruned). Meta is continuity,
                # not trust: the external checkpoint anchors it.
                self._db.execute("CREATE TABLE IF NOT EXISTS "
                                 "audit_meta (key TEXT PRIMARY KEY, "
                                 "value TEXT)")
                self._db.commit()
            except Exception as e:
                # Corrupt/unreadable DB file (Cycle 3 reviewer A6):
                # latch tamper, never raise out of __init__ and never
                # crash open. Governor HELDs; ack needs the motion
                # token while tampered, re-anchor is the operator
                # path. In-memory entries stay empty; add() still
                # works in memory and never blocks a stop.
                self._db = None
                self.db_error = f"open: {_safe_exc(e)}"
                self.tamper_detected = True
                self.startup_verify_reason = (
                    "audit DB corrupt/unreadable at startup: "
                    f"{self.db_error}")
            if self._db is not None:
                try:  # audit DB is evidence: pin 0600 (+WAL sidecars)
                    for suffix in ("", "-wal", "-shm"):
                        side = db_path + suffix
                        if os.path.lexists(side) and stat.S_ISREG(
                                os.lstat(side).st_mode):
                            os.chmod(side, 0o600)
                except OSError as e:
                    self.db_error = f"chmod: {_safe_exc(e)}"
                self._load_persisted()
            if not self.tamper_detected and not self.verify_chain():
                # Broken persisted chain latches even with no
                # checkpoint configured (internal tamper/corruption).
                self.tamper_detected = True
                self.startup_verify_reason = (
                    "audit chain broken at startup "
                    "(tamper/corruption)")
        if checkpoint_path:
            self._verify_on_startup(allow_missing_checkpoint)

    # ---- startup load + verify (never raises on corrupt data) ----
    def _load_persisted(self):
        try:
            meta = dict(self._db.execute(
                "SELECT key, value FROM audit_meta").fetchall())
            if "base_count" in meta and "base_head" in meta:
                self.base_count = int(meta["base_count"])
                self.base_head = meta["base_head"]
                self.dropped_entries = self.base_count
            total = self._db.execute(
                "SELECT COUNT(*) FROM audit").fetchone()[0]
            if total > self.max_entries:
                # Load-cap retention (Cycle 3 reviewer A7): prune
                # the DB rows AND persist meta NOW. Capping memory
                # only double-counted the base on the next eviction
                # and false-latched tamper on an untampered log.
                skip = total - self.max_entries
                row = self._db.execute(
                    "SELECT hash FROM audit ORDER BY rowid "
                    "LIMIT 1 OFFSET ?", (skip - 1,)).fetchone()
                self.base_count += skip
                self.base_head = row[0] if row else self.base_head
                self.dropped_entries = self.base_count
                self._db.execute(
                    "DELETE FROM audit WHERE rowid IN "
                    "(SELECT rowid FROM audit ORDER BY rowid "
                    "LIMIT ?)", (skip,))
                self._db.executemany(
                    "INSERT OR REPLACE INTO audit_meta VALUES (?,?)",
                    [("base_count", str(self.base_count)),
                     ("base_head", self.base_head)])
                self._db.commit()
            rows = self._db.execute(
                "SELECT t, kind, detail, hash FROM audit "
                "ORDER BY rowid DESC LIMIT ?",
                (self.max_entries,)).fetchall()[::-1]
        except Exception as e:
            self.db_error = f"load: {_safe_exc(e)}"
            self.tamper_detected = True
            self.startup_verify_reason = (
                f"audit DB unreadable at startup: {self.db_error}")
            return
        self.entries = [{"t": t, "kind": k, "detail": d, "hash": h}
                        for t, k, d, h in rows]
        if self.entries:
            last_hash = self.entries[-1]["hash"]
            self._last = last_hash if isinstance(last_hash, str) \
                else "GENESIS"

    @property
    def total_count(self):
        return self.base_count + len(self.entries)

    def _verify_on_startup(self, allow_missing_checkpoint):
        if not self.verify_chain():
            self.tamper_detected = True
            self.startup_verify_reason = (
                "audit chain broken at startup (tamper/corruption)")
            return
        try:
            cp = read_checkpoint(self.checkpoint_path)
        except FileNotFoundError:
            if self.total_count > 0 and not allow_missing_checkpoint:
                # Deleting the checkpoint is the cheapest attack;
                # a non-empty log with no checkpoint is suspect.
                # First enablement over an old log must say so
                # explicitly via allow_missing_checkpoint=True.
                self.tamper_detected = True
                self.startup_verify_reason = (
                    "checkpoint missing over non-empty audit log "
                    f"({self.total_count} entries)")
            else:
                self.startup_verify_reason = (
                    "no checkpoint yet (fresh log or explicitly "
                    "allowed); first checkpoint anchors from here")
            return
        except Exception as e:  # corrupt JSON, symlink, loose perms
            self.tamper_detected = True
            self.startup_verify_reason = (
                f"checkpoint unreadable/corrupt at startup: "
                f"{_safe_exc(e)}")
            return
        self._checkpoint_expected = True
        ok, reason = verify_against_checkpoint(
            self.entries, cp, key=self._checkpoint_key,
            entries_base_count=self.base_count,
            entries_base_head=self.base_head,
            max_entries=self.max_entries)
        self.startup_verify_reason = reason
        if not ok:
            self.tamper_detected = True
            return
        self._last_checkpoint_count = cp["count"]
        self._prev_checkpoint_head = cp["head"]

    def reverify(self):
        """Re-check in-memory chain against the latest checkpoint
        file (governor on_restart). Returns (ok, reason), never
        raises; latches tamper_detected on failure. A checkpoint
        deleted after we wrote/loaded one is a failure; one that
        simply has not been written yet is not."""
        with self._lock:
            if not self.verify_chain():
                self.tamper_detected = True
                return False, "audit chain broken (tamper/corruption)"
            if not self.checkpoint_path:
                return True, "chain ok (checkpointing not configured)"
            try:
                cp = read_checkpoint(self.checkpoint_path)
            except FileNotFoundError:
                if self._checkpoint_expected:
                    self.tamper_detected = True
                    return False, "checkpoint deleted since startup"
                return True, "no checkpoint written yet"
            except Exception as e:
                self.tamper_detected = True
                return False, (f"checkpoint unreadable/corrupt: "
                               f"{_safe_exc(e)}")
            ok, reason = verify_against_checkpoint(
                self.entries, cp, key=self._checkpoint_key,
                entries_base_count=self.base_count,
                entries_base_head=self.base_head,
            max_entries=self.max_entries)
            if not ok:
                self.tamper_detected = True
            return ok, reason

    def reanchor_checkpoint(self):
        """Operator action AFTER inspecting a tamper latch: accept
        the current chain as the new anchor and resume checkpoint
        writes. Deliberately NOT called by governor acknowledge().
        Returns True iff a fresh checkpoint was written; tamper
        clears only after that write. Never raises."""
        with self._lock:
            if not self.verify_chain():
                return False  # never anchor a broken chain
            if not self.checkpoint_path:
                # No checkpoint configured => no successful write to
                # anchor to (Cycle 4): refuse, latch stays. Clearing
                # here would launder tamper with zero evidence.
                return False
            # Clear the latch ONLY after the write succeeds (Cycle 3
            # reviewer A2): clearing first meant one transient I/O
            # error laundered a truncated chain -- the next flush
            # anchored it and restart verified clean.
            if not self._write_checkpoint(force=True,
                                          _reanchor=True):
                return False  # latch stays; evidence not laundered
            self.tamper_detected = False
            self.startup_verify_reason = "re-anchored by operator"
            return True

    # ---- checkpoint writing (never raises, rate-limited) ----
    def _check_existing_checkpoint(self):
        """Mid-run checkpoint loss/corruption/rollback detection
        (Cycle 3 reviewer A5): before overwriting, the checkpoint
        we last wrote/loaded must still be there, readable, and
        identical in count/head. Deleting it mid-run used to be
        silently papered over by the next periodic write.
        Detection is at the next checkpoint attempt (rate-limited),
        not instantaneous -- stated, not hidden. Latches tamper."""
        if not self._checkpoint_expected:
            return True
        try:
            cp = read_checkpoint(self.checkpoint_path)
        except Exception as e:
            self.tamper_detected = True
            self.checkpoint_error = (
                f"checkpoint lost/corrupt mid-run: "
                f"{_safe_exc(e)}")
            self.checkpoint_failures += 1
            self.startup_verify_reason = self.checkpoint_error
            return False
        if cp.get("count") != self._last_checkpoint_count \
                or cp.get("head") != self._prev_checkpoint_head:
            self.tamper_detected = True
            self.checkpoint_error = (
                "checkpoint replaced/rolled back mid-run "
                f"(count {cp.get('count')} != "
                f"{self._last_checkpoint_count})")
            self.checkpoint_failures += 1
            self.startup_verify_reason = self.checkpoint_error
            return False
        return True

    def _write_checkpoint(self, force=False, _reanchor=False):
        if not self.checkpoint_path:
            return False
        if self.tamper_detected and not _reanchor:
            return False
        if not _reanchor and not self._check_existing_checkpoint():
            return False
        now_mono = time.monotonic()
        if not force and self._last_checkpoint_attempt_mono is not None \
                and now_mono - self._last_checkpoint_attempt_mono \
                < self._checkpoint_min_interval_s:
            return False
        self._last_checkpoint_attempt_mono = now_mono
        try:
            cp = make_checkpoint(
                self.entries, key=self._checkpoint_key,
                prev_checkpoint=self._prev_checkpoint_head,
                base_count=self.base_count, base_head=self.base_head)
            write_checkpoint(cp, self.checkpoint_path)
        except Exception as e:  # disk full, perms, broken chain...
            self.checkpoint_error = _safe_exc(e)
            self.checkpoint_failures += 1
            return False
        self.checkpoint_error = None
        self.checkpoints_written += 1
        self._checkpoint_expected = True
        self._last_checkpoint_count = cp["count"]
        self._prev_checkpoint_head = cp["head"]
        return True

    def flush_checkpoint(self):
        """Ops/shutdown hook: checkpoint now regardless of every-N
        and rate limit. Never raises; False if unconfigured,
        tamper-latched, or the write failed (see checkpoint_error)."""
        with self._lock:
            return self._write_checkpoint(force=True)

    def _maybe_checkpoint(self, kind):
        if not self.checkpoint_path or self.tamper_detected:
            return
        if kind in self._FORCE_CHECKPOINT_KINDS or \
                self.total_count - self._last_checkpoint_count \
                >= self.checkpoint_every:
            self._write_checkpoint()

    # ---- append path ----
    @classmethod
    def _bounded(cls, text, limit):
        # Surrogate-safe (Cycle 3 reviewer A4): a lone surrogate in
        # kind/detail (e.g. intent source "x\ud800") used to raise
        # UnicodeEncodeError out of add() BEFORE a stop dispatched.
        # Replace unencodable chars; add() must never raise.
        # WS6: also strip control/bidi chars (log forging, terminal
        # escapes) and redact secret-looking values, centrally.
        # Non-str goes to the sanitizer untouched (Lane C): str()
        # of an arbitrary object can raise or embed a secret.
        overflow = len(text) - limit if isinstance(text, str) else 0
        text = _sanitize_audit_text(text, limit)
        if overflow > 0:
            marker = f"...[truncated {overflow} chars]"
            text = text[:max(0, limit - len(marker))] + marker
        return text

    @staticmethod
    def _sanitize_t(t):
        # Numeric finite bounded t, else the unknown-time sentinel.
        # "n/a" bricked checkpointing (A1); NaN stored as SQLite
        # NULL and broke the chain on reload. Sentinel is honest:
        # time unknown, entry still chained and checkpointable.
        if _is_num(t) and math.isfinite(t) and abs(t) <= MAX_NOW_S:
            return float(t)
        return AUDIT_UNKNOWN_T

    def add(self, t, kind, detail):
        """Append one entry. NEVER raises on DB/checkpoint failure
        and never blocks a stop: failures are counted, not thrown.
        kind/detail are length-bounded so one entry cannot blow the
        growth bound."""
        with self._lock:
            t = self._sanitize_t(t)
            kind = self._bounded(kind, self.MAX_KIND_CHARS)
            detail = self._bounded(detail, self.MAX_DETAIL_CHARS)
            h = hashlib.sha256(
                f"{self._last}|{t}|{kind}|{detail}"
                .encode("utf-8", "replace")).hexdigest()
            self.entries.append({"t": t, "kind": kind,
                                 "detail": detail, "hash": h})
            self._last = h
            if self._db:
                try:
                    self._db.execute(
                        "INSERT INTO audit VALUES (?,?,?,?)",
                        (t, kind, detail, h))
                    self._db.commit()
                except Exception as e:  # disk full: never block a stop
                    self.db_error = _safe_exc(e)
            self._evict_overflow()
            self._maybe_checkpoint(kind)
            return h

    def _evict_overflow(self):
        """Bounded retention: evict oldest chunk past max_entries,
        advancing the (base_count, base_head) anchor and pruning the
        DB rows. Eviction is counted, never silent. The checkpoint
        anchor is what makes pruned history still tamper-evident
        against the latest checkpoint (rollback qualifier applies)."""
        overflow = len(self.entries) - self.max_entries
        if overflow <= 0:
            return
        # Small chunk (Cycle 3 closing): retained count stays within
        # chunk of max_entries whenever base_count > 0, which is the
        # invariant checkpoint verification uses to detect prefix
        # deletion + meta edit. A max//10 chunk left a 10% window.
        chunk = max(overflow, min(10, self.max_entries // 10 or 1), 1)
        chunk = min(chunk, len(self.entries))
        self.base_head = self.entries[chunk - 1]["hash"]
        self.base_count += chunk
        del self.entries[:chunk]
        self.dropped_entries += chunk
        if self._db:
            try:
                self._db.execute(
                    "DELETE FROM audit WHERE rowid IN "
                    "(SELECT rowid FROM audit ORDER BY rowid LIMIT ?)",
                    (chunk,))
                self._db.executemany(
                    "INSERT OR REPLACE INTO audit_meta VALUES (?,?)",
                    [("base_count", str(self.base_count)),
                     ("base_head", self.base_head)])
                self._db.commit()
            except Exception as e:
                self.db_error = f"prune: {_safe_exc(e)}"

    def verify_chain(self):
        """Internal consistency from the retained-window anchor.
        Never raises on malformed entries (startup verify crashing
        is not the same as latching HELD). NOTE: alone this still
        cannot detect trailing truncation -- that is what the
        external checkpoint is for."""
        last = self.base_head
        try:
            for e in self.entries:
                h = hashlib.sha256(
                    f"{last}|{e['t']}|{e['kind']}|{e['detail']}"
                    .encode("utf-8", "replace")).hexdigest()
                if h != e["hash"]:
                    return False
                last = h
        except Exception:
            return False
        return True

    def clone(self):
        """In-memory copy for harnesses that branch governors (BFS).
        New lock (the clone _lock bug), copied entries/counters/base/
        tamper state; DB and checkpoint writing are NOT carried over
        (branches must not write the real audit store), so a clone
        is evidence-shaped, not evidence."""
        with self._lock:
            c = object.__new__(AuditLog)
            c.entries = [dict(e) for e in self.entries]
            c._last = self._last
            c._db = None
            c.db_error = self.db_error
            c.base_count = self.base_count
            c.base_head = self.base_head
            c.dropped_entries = self.dropped_entries
            c.checkpoint_path = None
            c.checkpoint_every = self.checkpoint_every
            c._checkpoint_key = self._checkpoint_key
            c._checkpoint_min_interval_s = \
                self._checkpoint_min_interval_s
            c.max_entries = self.max_entries
            c.checkpoint_error = self.checkpoint_error
            c.checkpoint_failures = self.checkpoint_failures
            c.checkpoints_written = self.checkpoints_written
            c._last_checkpoint_count = self._last_checkpoint_count
            c._last_checkpoint_attempt_mono = None
            c._prev_checkpoint_head = self._prev_checkpoint_head
            c._checkpoint_expected = False
            c.tamper_detected = self.tamper_detected
            c.startup_verify_reason = self.startup_verify_reason
            c._lock = threading.RLock()
            return c

    __copy__ = clone

class Governor:
    def __init__(self, port, geofence=None, gate=None, audit=None,
                 motion_token=None, supervised=True,
                 require_voxel=True, battery_return_pct=30.0,
                 battery_critical_pct=15.0,
                 ack_token=None, ack_auth_required=None,
                 ack_max_failures=5, ack_lockout_s=60.0,
                 ack_failure_window_s=60.0,
                 ack_lockout_total_cap_s=None,
                 ack_lockout_cap_window_s=3600.0):
        if motion_token is None:
            # Cycle 3 closing: no predictable default. A fresh
            # strong token is generated; producers must be given it
            # explicitly by the owner (bodyd.governor.motion_token
            # in-process, or pass motion_token= from secret.env).
            # Anyone who read the repo used to know the default.
            motion_token = secrets.token_hex(32)
        if not isinstance(motion_token, str) or not motion_token:
            # Empty token would match a default Intent token="".
            raise ValueError("motion_token must be a non-empty string")
        # Ack/resume auth (Cycle 4 Lane B, closing queue #2).
        # ack_token is the operator-held resume credential and must
        # be DISTINCT from motion_token whenever ack auth is
        # required, so brain/nav2 (motion-token holders) cannot ack
        # their own faults by claiming source="operator": an
        # explicitly equal ack_token is refused at construction,
        # and when none is passed on a strong-motion (prod/auto)
        # path a distinct one is generated (owner reads it
        # in-process via governor.ack_token and stores it 0600,
        # operator only -- it is never exposed via state()).
        # Fallback to motion_token survives only where ack auth is
        # not required (predictable-token sim fixtures, or an
        # explicit ack_auth_required=False).
        if ack_token is not None and (
                not isinstance(ack_token, str) or not ack_token):
            raise ValueError("ack_token must be a non-empty string")
        if ack_auth_required is not None \
                and not isinstance(ack_auth_required, bool):
            raise ValueError("ack_auth_required must be bool or None")
        if isinstance(ack_max_failures, bool) \
                or not isinstance(ack_max_failures, int) \
                or ack_max_failures < 1:
            raise ValueError("ack_max_failures must be int >= 1")
        for _name, _v in (("ack_lockout_s", ack_lockout_s),
                          ("ack_failure_window_s",
                           ack_failure_window_s),
                          ("ack_lockout_cap_window_s",
                           ack_lockout_cap_window_s)):
            if not _is_num(_v) or not math.isfinite(_v) or _v < 0:
                raise ValueError(f"{_name} must be finite >= 0")
        if ack_lockout_total_cap_s is not None and (
                not _is_num(ack_lockout_total_cap_s)
                or not math.isfinite(ack_lockout_total_cap_s)
                or ack_lockout_total_cap_s < 0):
            raise ValueError(
                "ack_lockout_total_cap_s must be finite >= 0 or None")
        # Auto (None): auth required iff the effective ack token is
        # strong -- i.e. generated default / prod wiring. A
        # predictable token means sim fixtures (motion is already
        # unauthenticated in any meaningful sense); bare in-process
        # ack stays usable there and is flagged via
        # ack_auth_required=False. Tamper ack + reanchor ALWAYS
        # require the token, even in sim.
        if ack_token is not None:
            self.ack_token = ack_token
            self.ack_auth_required = (
                not token_is_predictable(ack_token)
                if ack_auth_required is None else ack_auth_required)
        elif ack_auth_required is True \
                or (ack_auth_required is None
                    and not token_is_predictable(motion_token)):
            self.ack_auth_required = True
            # Predictable motion + explicit prod auth keeps the
            # predictable fallback so the refusal below fires;
            # otherwise generate a distinct operator token.
            self.ack_token = (motion_token
                              if token_is_predictable(motion_token)
                              else secrets.token_hex(32))
        else:
            self.ack_token = motion_token
            self.ack_auth_required = False
        self._ack_token_distinct = self.ack_token != motion_token
        if self.ack_auth_required \
                and token_is_predictable(self.ack_token):
            # Prod path never accepts a default/predictable token:
            # fail closed at construction, not at first ack.
            raise ValueError(
                "ack_auth_required: ack_token is predictable/default; "
                "pass a strong distinct ack_token (secrets-generated, "
                "secret.env 0600, operator only)")
        if self.ack_auth_required and not self._ack_token_distinct:
            raise ValueError(
                "ack_auth_required: ack_token must be distinct from "
                "motion_token (motion-token holders must not ack); "
                "pass a strong distinct ack_token or omit it to "
                "generate one")
        self._ack_max_failures = ack_max_failures
        self._ack_lockout_s = float(ack_lockout_s)
        self._ack_failure_window_s = float(ack_failure_window_s)
        # Renewable-lockout bound (Cycle 4 closing, queue #7):
        # failures during a lockout never renew it, and the TOTAL
        # lockout duration granted inside the cap window is capped
        # (default: one ack_lockout_s per hour, reset by a
        # successful ack), so a persistent unauthenticated caller
        # cannot keep resume denied forever. Tradeoff, deliberate:
        # once the cap is spent, wrong-token attempts are audited
        # but no longer lock -- the strong distinct token, not the
        # rate limit, is the guessing defence. Anyone-can-stop is
        # untouched throughout.
        self._ack_lockout_total_cap_s = (
            float(ack_lockout_s) if ack_lockout_total_cap_s is None
            else float(ack_lockout_total_cap_s))
        self._ack_lockout_cap_window_s = float(
            ack_lockout_cap_window_s)
        self._ack_failures = []        # [(clock_domain, t)]
        # Lockout expiry in BOTH clock domains (see check_ack_auth):
        # {"sim": t, "mono": t} or None.
        self._ack_lockout_until = None
        self._ack_lockout_grants = []  # [(domain, start, dur, mono)]
        self.ack_auth_failures_total = 0
        self.ack_lockouts_total = 0
        if not isinstance(supervised, bool) \
                or not isinstance(require_voxel, bool):
            # require_voxel=0/"false" config footguns must not
            # silently disable the voxel gate (or supervision).
            raise ValueError("supervised/require_voxel must be bool")
        if not (_is_num(battery_return_pct)
                and _is_num(battery_critical_pct)
                and math.isfinite(battery_return_pct)
                and math.isfinite(battery_critical_pct)
                and 0 <= battery_critical_pct <= battery_return_pct <= 100):
            raise ValueError("battery thresholds must satisfy "
                             "0 <= critical <= return <= 100")
        self.port = port
        self.geofence = _validate_geofence(geofence)  # dock frame or None
        self.gate = gate or ObstacleGate()
        self.audit = audit or AuditLog()
        self.motion_token = motion_token
        self.supervised = supervised
        self.require_voxel = require_voxel
        self.battery_return_pct = battery_return_pct
        self.battery_critical_pct = battery_critical_pct
        self.state = "IDLE"  # IDLE|MOVING|STOPPING|HELD|ESTOP|LINK_LOST|FAULT
        self.alerts = []
        self._intent = None; self._intent_t = None
        self._heartbeat_t = None; self._deadman = False
        self._voxels = []; self._voxel_t = None
        self._pose = Pose(); self._pose_t = None; self._drift_m = 0.0
        self._pose_trusted = True
        self._dashboard_ok = True
        self._stop_steps = []  # [(due_t, name)]
        self._last_move_t = None; self._speed = 0.0; self._yaw_rate = 0.0
        self._coast_until = None
        # Assumed standing at boot (every drive path assumes it) until
        # Damp/StandDown/fall proves otherwise; Move/Trick require it,
        # so a damped dog must be stood before it can move again.
        self._standing = True
        # Motion interrupted by fall/link-loss/restart with no StopMove
        # ever confirmed sent: standstill is unproven, so ESTOP must
        # grade and stand/trick must wait for a confirmed stop.
        self._unconfirmed_motion = False
        self._needs_ack = False; self._brain_dead_since = None
        # External (non-nav2) hold/stop sequence (Cycle 5 closing):
        # the Nav2 bridge arms its cancel floor when this advances,
        # so a governor/dashboard hold cannot be undone by a
        # delayed pre-hold cmd_vel stream relearned as clock offset.
        self.external_hold_seq = 0
        self.external_hold_t = None
        self.alerts_dropped = 0
        self._audit_failures_seen = 0
        self._lock = threading.RLock()
        if getattr(self.audit, "tamper_detected", False):
            # Audit tamper/corruption detected at startup (Cycle 3):
            # latch HELD + human ack before any motion. Justification:
            # a truncated/rewritten safety log means the record of
            # what the dog was commanded to do is untrustworthy, and
            # whoever/whatever truncated it may still be present;
            # motion on an untrusted record is exactly what the audit
            # exists to prevent. This never blocks stopping (ESTOP/
            # stop/hold stay available in HELD) and ack is the human
            # inspection attestation. Ack does NOT re-anchor the
            # checkpoint -- that stays suspended until an operator
            # explicitly calls audit.reanchor_checkpoint(), so the
            # evidence is not laundered by the ack itself.
            self.state = "HELD"; self._needs_ack = True
            self._standing = False
            self._alert(0.0, "audit tamper/corruption at startup: "
                        f"{self.audit.startup_verify_reason}; holding, "
                        "ack + checkpoint re-anchor required")

    # ---- inputs (brain/perception/dashboard feed these; none move dog) ----
    def heartbeat(self, now):
        with self._lock: self._heartbeat_t = now
    def set_deadman(self, held):
        # Strict: "false"/1/[..] must never read as a held dead-man.
        with self._lock: self._deadman = held is True
    def set_dashboard(self, connected):
        with self._lock: self._dashboard_ok = connected is True
    def update_voxels(self, points, now):
        with self._lock:
            # None / non-iterable / str / dict is a MALFORMED frame,
            # not an empty one (reviewer R1): pass it through so the
            # gate stops instead of reading open space at boot.
            if points is None or isinstance(points, (str, bytes, dict)):
                self._voxels = points
                self._voxel_t = now
                return
            try:
                iterator = iter(points)
            except TypeError:
                self._voxels = points
                self._voxel_t = now
                return
            # Copy inner sequences too: caller mutating a point list
            # after delivery must not rewrite the gate's frame.
            # Copy is capped at MAX+1 (reviewer R5): the extra point
            # lets the gate see overflow and fail closed, and a
            # flooding source cannot make ingest copy unboundedly.
            self._voxels = [
                tuple(p) if isinstance(p, (list, tuple)) else p
                for p in itertools.islice(iterator,
                                          MAX_VOXEL_POINTS + 1)]
            self._voxel_t = now
    def update_pose(self, pose, now, drift_m=0.0, trusted=True):
        with self._lock:
            # Snapshot, not alias: in-place odometry mutation after
            # delivery used to move the geofence pose with no new
            # timestamp (Cycle 1 reviewer probe).
            try:
                self._pose = Pose(pose.x, pose.y, pose.yaw)
            except Exception:
                self._pose = pose
            self._pose_t = now
            # Negative/non-finite drift would widen the shrunk fence.
            self._drift_m = (float(drift_m) if _is_num(drift_m)
                             and math.isfinite(drift_m) and drift_m >= 0
                             else float("inf"))
            self._pose_trusted = trusted is True
    def _is_moving(self, now):
        # Unknown time (non-finite/huge/non-numeric): standstill is
        # unproven if there is any motion evidence. NaN comparisons
        # used to read as "not moving" and Damp during coast (F1).
        if not _valid_now(now):
            return (self._speed > 0.01 or abs(self._yaw_rate) > 0.01
                    or self._coast_until is not None
                    or self._unconfirmed_motion
                    or self.state in ("MOVING", "STOPPING"))
        return (self._speed > 0.01 or abs(self._yaw_rate) > 0.01
                or (self._coast_until is not None
                    and now < self._coast_until)
                or self._unconfirmed_motion
                or self.state in ("MOVING", "STOPPING"))

    def _port_call(self, now, name, *args, **kw):
        """Adapter egress that cannot crash the safety state machine.

        A send failure (real WebRTC path) used to propagate out of
        tick/estop with state left MOVING and no latch set (Cycle 1
        reviewer probe with a raising adapter). Failure is audited
        and reported False; callers still latch/stop. Mock adapters
        never raise, so sim behaviour is unchanged."""
        try:
            getattr(self.port, name)(*args, **kw)
            return True
        except Exception as e:
            self.audit.add(now, "port-error",
                           f"{name}: {_safe_exc(e)}")
            return False

    @staticmethod
    def _fallen(st):
        # Strict: fallen must be exactly False to be trusted upright;
        # "false"/None/0 from a sloppy parser is a fault, not upright.
        # (connected="false" used to read as connected and move.)
        return getattr(st, "fallen", None) is not False

    @staticmethod
    def _connected(st):
        return getattr(st, "connected", None) is True

    def _stop_move(self, now):
        """StopMove egress: coast runs; motion is confirmed stopped
        only if the send actually succeeded."""
        ok = self._port_call(now, "stop_move")
        self._speed = 0.0; self._yaw_rate = 0.0
        if _valid_now(now):
            self._coast_until = now + STOP_COAST_S
            self._unconfirmed_motion = not ok
        else:
            # Stop issued at unknown time: coast cannot be timed,
            # so motion stays unconfirmed until ack re-StopMoves
            # at a valid time and that coast elapses.
            self._coast_until = float("inf")
            self._unconfirmed_motion = True
        return ok

    # ---- ack/resume authentication (Cycle 4 Lane B) ----
    def _ack_clock(self, now):
        # Injected clock when valid (epoch in prod, deterministic
        # sim time in tests), else monotonic. The two domains keep
        # separate failure windows, but neither wipes the other
        # and a lockout blocks both (Cycle 4 closing, queue #1:
        # alternating now=<sim>/now=None used to wipe each other's
        # failure window, so the rate limit never engaged).
        if _valid_now(now):
            return ("sim", float(now))
        return ("mono", time.monotonic())

    def check_ack_auth(self, now, source, token, action,
                       always_require=False):
        """Authenticate a resume-class action. Returns True iff the
        caller may ack/reanchor. Every failure is audited (action,
        source, reason -- never the token) and rate-limited:
        ack_max_failures failures inside ack_failure_window_s lock
        resume auth for ack_lockout_s (anyone-can-stop unaffected;
        a lockout delays resume, it never blocks stopping).

        Who may ack: source exactly "operator" + ack_token
        (constant-time compare). Dashboard/tunnel/brain/nav2/
        schedule/unknown/non-str sources are refused even with a
        correct token, in sim too, whenever a source is declared.
        Sim legacy (ack_auth_required=False, predictable token):
        bare acknowledge(now) passes, and tamper/reanchor accept
        token-only -- existing fixtures. Prod (strong token, or
        ack_auth_required=True, or BodyD require_strong_token):
        source+token always required, predictable token refused
        at construction. Tamper ack/reanchor always require the
        token even in sim (always_require)."""
        with self._lock:
            domain, t = self._ack_clock(now)
            mono_now = time.monotonic()
            audit_t = t if domain == "sim" else AUDIT_UNKNOWN_T
            required = self.ack_auth_required or always_require
            token_ok = _token_eq(token, self.ack_token)
            reason = None
            if self._ack_lockout_until is not None:
                if t < self._ack_lockout_until[domain]:
                    reason = "ack auth locked out (rate limit)"
                else:
                    # Expired in this domain: clear the lockout and
                    # this domain's failure window only -- the other
                    # domain's failures are not wiped (queue #1).
                    self._ack_lockout_until = None
                    self._ack_failures = [
                        (d, ft) for d, ft in self._ack_failures
                        if d != domain]
            if reason is None:
                if source is not None and not (
                        isinstance(source, str)
                        and source in ACK_SOURCES):
                    reason = "source not allowed to ack/resume"
                elif required and source is None \
                        and self.ack_auth_required:
                    reason = "ack requires operator source + token"
                elif required and not token_ok:
                    reason = ("ack requires operator token"
                              + (" (audit tamper latched)"
                                 if always_require else ""))
                elif not required and token is not None \
                        and not token_ok:
                    # Sim: credentials, if presented, are checked --
                    # a wrong token never silently passes as bare ack.
                    reason = "ack token mismatch"
            if reason is None:
                self._ack_failures = []
                self._ack_lockout_until = None
                self._ack_lockout_grants = []
                return True
            self.ack_auth_failures_total += 1
            locked = reason.startswith("ack auth locked out")
            if not locked:
                # Failures during lockout are audited/counted in
                # the total but never extend or renew it, and do
                # not enter the failure window (queue #7). Outside
                # lockout, prune only this domain's expired
                # failures: the other domain's window survives, so
                # alternating clocks cannot wipe it (queue #1).
                self._ack_failures = [
                    (d, ft) for d, ft in self._ack_failures
                    if d != domain
                    or t - ft <= self._ack_failure_window_s]
                self._ack_failures.append((domain, t))
                # Bounded storage (Cycle 5 closing): once the
                # lockout cap was spent, every wrong ack appended
                # and rescanned an unbounded list (quadratic DoS
                # in the rate limiter itself). Only the latest
                # ack_max_failures per domain can affect the
                # trigger decision (older ones expire first), so
                # keep exactly those; count stays decision-exact.
                for dom in ("sim", "mono"):
                    keep = [e for e in self._ack_failures
                            if e[0] == dom][-self._ack_max_failures:]
                    self._ack_failures = [
                        e for e in self._ack_failures
                        if e[0] != dom] + keep
                in_window = sum(1 for d, _ in self._ack_failures
                                if d == domain)
                if in_window >= self._ack_max_failures:
                    # Total lockout cap (queue #7): grant at most
                    # ack_lockout_total_cap_s of lockout inside the
                    # cap window (same-domain grants aged in that
                    # domain, cross-domain grants aged in real
                    # monotonic time), so waiting out one lockout
                    # and spending 5 more bad acks cannot re-lock
                    # resume forever.
                    self._ack_lockout_grants = [
                        g for g in self._ack_lockout_grants
                        if (t - g[1] <= self._ack_lockout_cap_window_s
                            if g[0] == domain else
                            mono_now - g[3]
                            <= self._ack_lockout_cap_window_s)]
                    spent = sum(g[2]
                                for g in self._ack_lockout_grants)
                    allowed = min(
                        self._ack_lockout_s,
                        self._ack_lockout_total_cap_s - spent)
                    if allowed > 0:
                        # Expiry recorded in both domains: a
                        # lockout earned on one clock blocks the
                        # other too (sim-domain expiry for a
                        # mono-earned lockout is wall epoch, the
                        # prod meaning of the sim domain).
                        self._ack_lockout_until = {
                            "sim": (t + allowed if domain == "sim"
                                    else time.time() + allowed),
                            "mono": mono_now + allowed,
                        }
                        self._ack_lockout_grants.append(
                            (domain, t, allowed, mono_now))
                        self.ack_lockouts_total += 1
            in_window = sum(1 for d, _ in self._ack_failures
                            if d == domain)
            self.audit.add(
                audit_t, "ack-refused",
                f"{action} auth failed: {reason}; "
                f"source={source!r} "
                f"failures_in_window={in_window} "
                f"lockouts={self.ack_lockouts_total}")
            return False

    def reanchor_checkpoint(self, token=None, source=None, now=None):
        """Operator re-anchor after inspecting a tamper latch.
        Authenticated (operator source + ack token; token-only in
        sim legacy). Tamper clears ONLY after a successful
        checkpoint write -- a failed write keeps the latch and is
        audited; no checkpoint configured refuses outright.
        Dashboard/tunnel can never reanchor."""
        with self._lock:
            if not self.check_ack_auth(now, source, token, "reanchor",
                                       always_require=True):
                return False
            if not self.audit.reanchor_checkpoint():
                self.audit.add(
                    now if _valid_now(now) else AUDIT_UNKNOWN_T,
                    "ack-refused",
                    "reanchor refused: checkpoint write failed or "
                    "unconfigured; tamper latch kept")
                return False
            self.audit.add(
                now if _valid_now(now) else AUDIT_UNKNOWN_T,
                "reanchor",
                "operator re-anchor; checkpoint written, "
                "tamper latch cleared")
            return True

    def acknowledge(self, now, token=None, source=None):
        """Human ack after restart/link-loss/fall/ESTOP/dashboard
        latch: the only reset path out of a latched state, required
        before motion. Authenticated per check_ack_auth (operator
        + token in prod; tamper-latched always token-gated).

        Refused while the fault condition still holds (still fallen
        or still disconnected), while graded-stop steps are still
        pending (acking mid-stop used to let Move interleave with
        StandDown/Damp), and outside latched states (ack is not a
        general latch-clear). ESTOP included: it was previously a
        dead state with no reset except a stop intent reviving
        the dog."""
        with self._lock:
            if not _valid_now(now):
                # ack(NaN) used to set coast_until=NaN via the
                # unconfirmed-motion StopMove and stand immediately.
                self.audit.add(now, "ack-refused",
                               "invalid clock: ack refused")
                return False
            if not self.check_ack_auth(
                    now, source, token, "acknowledge",
                    always_require=bool(getattr(
                        self.audit, "tamper_detected", False))):
                return False
            return self._acknowledge_authed(now)

    def _acknowledge_authed(self, now):
        """Ack state transition; caller has authenticated (BodyD
        dashboard-latch path authenticates once, then calls this,
        so a failed auth is audited/counted exactly once)."""
        with self._lock:
            st = self.port.state()
            if self._fallen(st) or not self._connected(st) \
                    or self._stop_steps \
                    or self.state not in ("HELD", "LINK_LOST", "FAULT",
                                          "ESTOP"):
                self.audit.add(now, "ack-refused",
                               f"state={self.state} fallen={st.fallen} "
                               f"connected={st.connected} "
                               f"steps={len(self._stop_steps)}")
                return False
            self._needs_ack = False
            self.state = "IDLE"
            # Ack is NOT inspection proof (reviewer R1): preserve
            # gate baseline/memory/collapse state. A still-collapsed
            # empty stream stays stopped/capped after ack; recovery
            # needs coherent frames. gate.reset() is explicit-
            # inspection only and is never called here.
            self.gate.operator_ack()
            self.audit.add(now, "ack", "human acknowledged "
                           "(obstacle memory preserved)")
            if self._unconfirmed_motion:
                # Motion was interrupted with no confirmed stop (fall/
                # link/restart). Ack is reachable only connected +
                # not fallen, so close it with a real StopMove now
                # instead of trusting the ack as standstill proof;
                # stand then waits out the coast window.
                self._stop_move(now)
            return True

    def submit_intent(self, intent: Intent, now):
        with self._lock:
            return self._submit_intent(intent, now)
    def _submit_intent(self, intent: Intent, now):
        # Tunnel/remote source never carries motion permission (s5),
        # but anyone can always stop: stop/hold are accepted from any
        # source label with no token (rejecting a tunnel-labelled stop
        # was false safety -- a remote operator could not stop the
        # dog). Actuating kinds (move/stand/trick) require the motion
        # token; sit needs none but stays tunnel-rejected. Unknown
        # kinds and non-numeric velocities are rejected, never crash.
        if getattr(intent, "kind", None) not in KNOWN_KINDS:
            self.audit.add(now, "reject",
                           f"unknown kind {getattr(intent, 'kind', None)!r}")
            return False
        if not _valid_now(now) and intent.kind not in ANYONE_STOP_KINDS:
            # stand/trick/move/sit at NaN/inf/huge time actuated
            # during coast (F2). Anyone-can-stop below still stops.
            self.audit.add(now, "reject",
                           f"{intent.kind} at invalid clock refused")
            return False
        # Snapshot: mutating the submitted Intent afterwards (token,
        # source, vx) used to rewrite the stored intent unchecked.
        try:
            intent = dataclasses.replace(intent)
        except Exception:
            intent = Intent(intent.kind,
                            vx=getattr(intent, "vx", 0.0),
                            vy=getattr(intent, "vy", 0.0),
                            vyaw=getattr(intent, "vyaw", 0.0),
                            trick=getattr(intent, "trick", ""),
                            source=getattr(intent, "source", "brain"),
                            token=getattr(intent, "token", ""))
        # Source allowlist IN the governor (Cycle 3 closing B5):
        # move/stand/trick/sit only from exact local producer labels
        # {brain, nav2, schedule}, even with the token. Dashboard/
        # tunnel/unknown/None/non-str are stop-only. Anyone-can-stop
        # preserved; untrusted stop/hold never refreshes heartbeat.
        trusted_source = (isinstance(intent.source, str)
                          and intent.source in LOCAL_MOTION_SOURCES)
        is_tunnel = not trusted_source
        if intent.kind not in ANYONE_STOP_KINDS and (
                not trusted_source
                or (intent.kind in ACTUATING_KINDS
                    and not _token_eq(intent.token, self.motion_token))):
            self.audit.add(now, "reject", f"unauthorized {intent.kind} from {intent.source}")
            return False
        if intent.kind == "trick" and (
                not isinstance(intent.trick, str)
                or intent.trick not in ALLOWED_TRICKS):
            self.audit.add(now, "reject",
                           f"trick {intent.trick!r} not in whitelist "
                           f"{sorted(ALLOWED_TRICKS)}")
            return False
        vx, vy, vyaw = (_cap(getattr(intent, "vx", None), MAX_SPEED),
                        _cap(getattr(intent, "vy", None), MAX_SPEED),
                        _cap(getattr(intent, "vyaw", None), MAX_TURN))
        # A move intent submitted into a latched/stopping state must
        # not be stored: it used to resume stale after ack/Damp with
        # no fresh intent (link-loss and STOPPING->Damp->Move finds).
        # Accepted-but-dropped (True) preserves the submit contract;
        # the audit records the drop. Heartbeat still refreshes: the
        # brain is demonstrably alive.
        if intent.kind == "move" and (self._needs_ack or self.state in
                ("HELD", "LINK_LOST", "FAULT", "ESTOP", "STOPPING")):
            self._heartbeat_t = now
            self.audit.add(now, "reject",
                           f"move dropped in state {self.state} "
                           f"ack={self._needs_ack}: fresh intent "
                           "required after reset")
            return True
        # Stand/trick actuate immediately at submit, before any tick
        # can detect a fault: gate on the full present condition, not
        # just the governor state (fallen/link-down/dashboard-off/
        # battery-critical/pose-lost/deadman-off all used to emit).
        if intent.kind in ("stand", "trick"):
            st = self.port.state()
            battery = (st.battery_pct if _is_num(st.battery_pct)
                       and math.isfinite(st.battery_pct) else 0.0)
            blocked = (
                self.state != "IDLE" or self._needs_ack
                or self._stop_steps or self._is_moving(now)
                or not self._deadman
                or (self.supervised and not self._dashboard_ok)
                or not self._pose_trusted or self._fallen(st)
                or not self._connected(st)
                or battery <= self.battery_critical_pct
                or (intent.kind == "trick" and not self._standing))
            if blocked:
                self.audit.add(now, "reject",
                               f"{intent.kind} blocked state={self.state} "
                               f"ack={self._needs_ack} "
                               f"deadman={self._deadman} "
                               f"dashboard={self._dashboard_ok} "
                               f"pose_trusted={self._pose_trusted} "
                               f"fallen={st.fallen} "
                               f"connected={st.connected} "
                               f"battery={battery:.0f}")
                return False
        if is_tunnel:
            # Anyone-can-stop must not impersonate the brain: no stored
            # intent, no heartbeat refresh (that would delay the
            # brain-dead sit). It only ever stops.
            self._intent = None; self._intent_t = None
        else:
            self._intent = intent; self._intent_t = now
            self._heartbeat_t = now
        self.audit.add(now, "intent", f"{intent.kind} vx={vx:.2f} vy={vy:.2f} vyaw={vyaw:.2f} src={intent.source}")
        if intent.kind in ANYONE_STOP_KINDS \
                and intent.source != "nav2":
            self.external_hold_seq += 1
            self.external_hold_t = now if _valid_now(now) else None
        if intent.kind == "stop": self.request_stop(now, "intent-stop")
        elif intent.kind == "stand":
            ok = self._port_call(now, "stand_up") and \
                self._port_call(now, "balance_stand")
            if ok:
                self._standing = True
                self.audit.add(now, "cmd", "StandUp+BalanceStand")
            else:
                return False
        elif intent.kind == "sit": self.request_stop(now, "intent-sit")
        elif intent.kind == "hold":
            # Hold = stop refreshing Move AND confirm StopMove now;
            # storing it used to leave state MOVING with motion live.
            self._intent = None; self._intent_t = None
            if self._is_moving(now):
                self._stop_move(now)
                if self.state == "MOVING": self.state = "IDLE"
            self.audit.add(now, "cmd", "Hold: StopMove")
        elif intent.kind == "trick":
            if not self._port_call(now, "trick", intent.trick):
                return False
            self.audit.add(now, "cmd", f"Trick {intent.trick}")
        return True

    # ---- graded stop ----
    def request_stop(self, now, reason, explicit_estop=False):
        with self._lock:
            self._request_stop(now, reason, explicit_estop)
    def _request_stop(self, now, reason, explicit_estop=False):
        self._intent = None; self._intent_t = None
        self._brain_dead_since = None
        if not _valid_now(now):
            # Unknown-time stop (F1/F3/F5): StopMove now, never Damp
            # (standstill unproven at unknown time), no NaN/huge
            # graded-step times to brick ack. Latch ESTOP (explicit)
            # or HELD (plain) + ack; ack re-StopMoves at valid time.
            # Existing valid graded steps are kept, not reset.
            if self._stop_steps:
                if explicit_estop:
                    self.state = "ESTOP"; self._needs_ack = True
                self.audit.add(now, "stop",
                               f"{reason}: invalid clock, graded "
                               "stop already in progress")
                return
            if not explicit_estop and self.state in (
                    "HELD", "LINK_LOST", "FAULT", "ESTOP"):
                self.audit.add(now, "stop",
                               f"{reason}: invalid clock, blocked in "
                               f"latched {self.state}, ack required")
                return
            self._stop_move(now)
            self.state = "ESTOP" if explicit_estop else "HELD"
            self._needs_ack = True
            self.audit.add(now, "estop" if explicit_estop else "stop",
                           f"{reason}: invalid clock, StopMove "
                           "issued, Damp withheld, ack required")
            return
        if not explicit_estop and self.state in (
                "HELD", "LINK_LOST", "FAULT", "ESTOP"):
            # A plain stop/sit must not clear a latch: stop after
            # ESTOP used to run BalanceStand and revive to IDLE with
            # no ack. Ack is the only reset; ESTOP stays available.
            self.audit.add(now, "stop",
                           f"{reason}: blocked in latched {self.state}, "
                           "ack required")
            return
        if self._stop_steps:
            # Graded stop already running: a second ESTOP/stop must
            # neither Damp early (standstill not proven yet) nor reset
            # the step timers (spam could defer Damp forever).
            if explicit_estop:
                self.state = "ESTOP"; self._needs_ack = True
            self.audit.add(now, "stop",
                           f"{reason}: graded stop already in progress")
            return
        moving = self._is_moving(now)
        if explicit_estop and not moving:
            # Latch ESTOP even if the Damp send fails.
            self._port_call(now, "damp")
            self.state = "ESTOP"; self._speed = 0.0
            self._yaw_rate = 0.0; self._standing = False
            self._coast_until = None; self._unconfirmed_motion = False
            self._needs_ack = True
            self._stop_steps = []
            self.audit.add(now, "estop", f"{reason}: Damp immediate (standstill)")
            return
        # Graded: never Damp a moving dog.
        self._stop_move(now); self.state = "STOPPING"
        self._stop_steps = [(now + 0.1, "BalanceStand"),
                            (now + 2.1, "StandDown"),
                            (now + 2.6, "Damp")]
        self.audit.add(now, "stop", f"{reason}: graded StopMove>BalanceStand(2s)>StandDown>Damp")
        if explicit_estop:
            self.state = "ESTOP"; self._needs_ack = True

    def estop(self, now, reason="estop"):
        self.request_stop(now, reason, explicit_estop=True)

    ALERT_CAP = 1000

    def _alert(self, now, msg):
        # Bounded (Cycle 3 growth): alert spam (e.g. stale-voxel
        # every tick) must not grow memory unboundedly; drops counted.
        # WS6: stored alerts are dashboard-facing state, so they get
        # the same sanitize/redact/bound as audit detail.
        msg = _sanitize_audit_text(msg, 1024)
        self.alerts.append((now, msg))
        if len(self.alerts) > self.ALERT_CAP:
            drop = len(self.alerts) - self.ALERT_CAP
            del self.alerts[:drop]
            self.alerts_dropped += drop
        self.audit.add(now, "alert", msg)

    def geofence_shrink_m(self, speed_mps=0.0):
        """Distance the centre must stay inside the fence at commanded
        speed v: reported drift + base margin + body extent + stopping
        travel v*total_latency + v^2/(2*brake), using the gate's
        placeholder latency/brake (sensor latency doubles as the
        pose-feed latency proxy; pose latency itself is UNKNOWN).
        v is the commanded intent speed, not current speed --
        acceleration toward the fence counts. At cap, drift 0:
        0.10 + 0.30 + 0.6*0.51 + 0.36 = 1.066 m."""
        drift = self._drift_m if (_is_num(self._drift_m) and math.isfinite(self._drift_m) and self._drift_m >= 0) else float('inf')
        if not _is_num(speed_mps) or not math.isfinite(speed_mps):
            return float("inf")
        v = min(abs(speed_mps), MAX_SPEED)
        try:
            sensor_latency = self.gate.sensor_latency_s
            command_latency = self.gate.command_latency_s
            brake = self.gate.brake_mps2
        except Exception:
            return float("inf")
        # Per-component, not just the sum (Cycle 5 Lane A): gate
        # attributes are mutable after construction, and a negative
        # latency (sensor=-100) made shrink negative, so a pose on
        # the fence line read as geofence-ok. Invalid = infinite
        # shrink = fail closed, like invalid drift/speed above.
        if not (_is_num(sensor_latency) and _is_num(command_latency)
                and _is_num(brake)
                and math.isfinite(sensor_latency)
                and math.isfinite(command_latency)
                and math.isfinite(brake)
                and sensor_latency >= 0 and command_latency >= 0
                and brake > 0):
            return float("inf")
        total_latency = sensor_latency + command_latency
        return (drift + GEOFENCE_BASE_MARGIN_M + BODY_EXTENT_M
                + v * total_latency + v * v / (2 * brake))

    def _geofence_ok(self, speed_mps=0.0):
        if not self.geofence: return True
        x = getattr(self._pose, "x", None)
        y = getattr(self._pose, "y", None)
        if not (_is_num(x) and _is_num(y)
                and math.isfinite(x) and math.isfinite(y)):
            return False
        if not point_in_polygon(x, y, self.geofence): return False
        return (dist_to_polygon_edge(x, y, self.geofence)
                > self.geofence_shrink_m(speed_mps))

    # ---- 20 Hz tick: the only place Move is emitted ----
    def tick(self, now):
        with self._lock:
            return self._tick(now)
    def _tick(self, now):
        if not _valid_now(now):
            # NaN/huge clock: fail stopped, never move, and record
            # unconfirmed motion + untimed coast (F4: tick(NaN) used
            # to send StopMove but set neither, so a later estop
            # Damped during coast). Valid graded steps are kept.
            had_motion = self._is_moving(now) or (
                self._intent is not None
                and self._intent.kind == "move")
            if had_motion:
                self._stop_move(now)
            else:
                self._port_call(now, "stop_move")
                self._speed = 0.0; self._yaw_rate = 0.0
            self._intent = None; self._intent_t = None
            if self.state == "MOVING": self.state = "IDLE"
            self._alert(now, "invalid tick time: stopped, motion "
                             "unconfirmed until ack")
            return self.state
        # Surface audit checkpoint write failures once per batch
        # (Cycle 3): degraded tamper-evidence must be visible, but
        # it never blocks motion or stopping by itself -- only
        # detected tamper latches (see __init__).
        failures = getattr(self.audit, "checkpoint_failures", 0)
        if failures > self._audit_failures_seen:
            self._alert(now, "audit checkpoint write failing "
                        f"({failures} failures, last: "
                        f"{self.audit.checkpoint_error}); tamper "
                        "evidence degraded, tail window growing")
            self._audit_failures_seen = \
                getattr(self.audit, "checkpoint_failures", failures)
        st = self.port.state()
        # Fall/link BEFORE graded-stop steps: steps used to emit
        # BalanceStand/StandDown into a fallen dog / dead link, and
        # pending steps survived into FAULT/LINK_LOST/HELD. Entering
        # either fault cancels steps + stored intent and records any
        # unconfirmed motion (no StopMove could be confirmed).
        if self._fallen(st):
            if self.state != "FAULT":
                if self._speed > 0.01 or abs(self._yaw_rate) > 0.01 \
                        or self.state == "MOVING":
                    self._unconfirmed_motion = True
                self._alert(now, "fall/fault: stopped, human reset required")
            self.state = "FAULT"; self._needs_ack = True
            self._intent = None; self._stop_steps = []
            self._speed = 0.0; self._yaw_rate = 0.0; self._standing = False
            self._brain_dead_since = None
            return self.state
        if not self._connected(st):
            if self.state != "LINK_LOST":
                if self._speed > 0.01 or abs(self._yaw_rate) > 0.01 \
                        or self.state == "MOVING":
                    self._unconfirmed_motion = True
                self._alert(now, "link lost: cannot command stop; dog behavior UNMEASURED (T8)")
            self.state = "LINK_LOST"; self._needs_ack = True
            self._intent = None; self._stop_steps = []
            self._speed = 0.0; self._yaw_rate = 0.0
            # Posture after an outage is unknown (dog may have sat/
            # damped/fallen unobserved): ack alone must not re-enable
            # Move; operator stands first (reviewer probe P2).
            self._standing = False
            self._brain_dead_since = None
            return self.state
        if self.state == "LINK_LOST":  # reconnected: hold until ack
            self.state = "HELD"; self._alert(now, "link restored: holding, ack required")
            return self.state
        # Due graded-stop steps (only reachable connected + not fallen,
        # and steps only exist in STOPPING/ESTOP).
        damped = False
        while self._stop_steps and self._stop_steps[0][0] <= now:
            _, name = self._stop_steps.pop(0)
            ok = self._port_call(now, {"BalanceStand": "balance_stand",
                                       "StandDown": "stand_down",
                                       "Damp": "damp"}[name])
            if ok:
                self.audit.add(now, "cmd", name)
                if name == "BalanceStand": self._standing = True
                elif name in ("StandDown", "Damp"): self._standing = False
            if name == "Damp":
                damped = True
                if ok:
                    self._coast_until = None
                    self._unconfirmed_motion = False
                if self.state == "STOPPING": self.state = "IDLE"
        if damped:
            # Never fall through to Move in the tick that Damps.
            return self.state
        if self.state in ("ESTOP", "FAULT", "HELD", "STOPPING"):
            return self.state
        # Non-finite/non-numeric battery reads as critical, not full:
        # NaN comparisons are all False and used to permit motion.
        battery = (st.battery_pct if _is_num(st.battery_pct)
                   and math.isfinite(st.battery_pct) else 0.0)
        if battery <= self.battery_critical_pct and self._standing:
            # Sit even from IDLE standing (was: only non-IDLE, so a
            # standing dog at critical battery never sat). _standing
            # gate prevents re-sitting a damped dog every tick.
            self._alert(now, f"battery critical {battery:.0f}%: sit")
            self.request_stop(now, "battery-critical"); return self.state
        intent = self._intent
        # heartbeat / brain crash. Stale heartbeat CLEARS the intent:
        # heartbeat-only resume must not re-emit an ancient velocity;
        # a fresh intent submission is required. The brain-dead timer
        # is processed even with no intent left, so the 3 s graded sit
        # still fires.
        if not _fresh(self._heartbeat_t, now, HEARTBEAT_STALE_S):
            if (intent is not None and intent.kind == "move") \
                    or self._brain_dead_since is not None:
                if self._brain_dead_since is None:
                    self._brain_dead_since = now
                    self._intent = None; self._intent_t = None
                    self._stop_move(now)
                    if self.state == "MOVING": self.state = "IDLE"
                    self._alert(now, "brain heartbeat stale: Move "
                                     "stopped, intent cleared, fresh "
                                     "intent required")
                elif now - self._brain_dead_since >= BRAIN_SIT_AFTER_S:
                    self._brain_dead_since = None
                    self.request_stop(now, "brain-dead-3s")
                return self.state
            return self.state
        self._brain_dead_since = None
        if not intent or intent.kind != "move":
            return self.state
        if self._needs_ack:
            self._stop_move(now); self._intent = None; self.state = "IDLE"
            self._alert(now, "motion blocked: ack required"); return self.state
        if not self._deadman:
            if self._is_moving(now):
                # Released while moving: graded stop, ESTOP latch.
                self.request_stop(now, "deadman-released",
                                  explicit_estop=True)
            else:
                # Never held at standstill is not an ESTOP: no Damp
                # of a standing dog, no latch to recover from.
                self._intent = None; self.state = "IDLE"
                self._alert(now, "deadman not held: motion blocked")
            return self.state
        if self.supervised and not self._dashboard_ok:
            self.request_stop(now, "dashboard-disconnected-supervised")
            return self.state
        # Intent TTL: heartbeat/voxel/pose refresh do NOT extend a
        # move intent. Only a fresh submission does (follower/Nav2
        # resubmit per tick). Expired = stop, fresh intent required.
        if not _fresh(self._intent_t, now, INTENT_TTL_S):
            self._stop_move(now); self.state = "IDLE"
            self._intent = None; self._intent_t = None
            self._alert(now, "move intent expired (>1.0s without fresh "
                             "submission): stopped, fresh intent required")
            return self.state
        vx, vy, vyaw = (_cap(getattr(intent, "vx", None), MAX_SPEED),
                        _cap(getattr(intent, "vy", None), MAX_SPEED),
                        _cap(getattr(intent, "vyaw", None), MAX_TURN))
        speed = math.hypot(vx, vy)
        if speed > MAX_SPEED:  # magnitude cap: per-axis alone allows 0.85 diagonal
            vx, vy = vx * MAX_SPEED / speed, vy * MAX_SPEED / speed
            speed = MAX_SPEED
        if self.require_voxel and not _fresh(
                self._voxel_t, now, VOXEL_STALE_S):
            self._stop_move(now); self.state = "IDLE"
            self._alert(now, "voxel stream stale >500ms: treated as obstacle, stop")
            self._intent = None; return self.state
        if not self._pose_trusted:
            self._stop_move(now)
            self.state = "HELD"; self._needs_ack = True; self._intent = None
            self._alert(now, "pose lost/inconsistent: hold, ack required")
            return self.state
        if self.geofence and not _fresh(self._pose_t, now, POSE_STALE_S):
            # A frozen pose inside the fence used to authorize motion
            # forever; the fence is only as good as its pose feed.
            self._stop_move(now); self.state = "IDLE"; self._intent = None
            self._alert(now, "pose stale >500ms: geofence unverifiable, stop")
            return self.state
        if not self._geofence_ok(speed):
            self._stop_move(now); self.state = "HELD"
            self._needs_ack = True; self._intent = None
            self._intent_t = None
            self._alert(now, "geofence breach (speed-aware shrink: "
                             "drift+margin+body+stopping travel): "
                             "StopMove, hold, ack required")
            return self.state
        if battery <= self.battery_return_pct:
            self._alert(now, f"battery low {battery:.0f}%: return-to-dock required, patrol blocked")
            self.request_stop(now, "battery-low"); return self.state
        if not self._standing:
            # Damped/stand-down posture: Move must wait for stand.
            self._intent = None; self.state = "IDLE"
            self._alert(now, "motion blocked: not standing, stand required")
            return self.state
        if self.require_voxel:
            # Sole-egress defence (Cycle 5 Lane A): the gate's
            # verdict is validated, never trusted raw. A scale
            # outside [0, 1] used to emit Move past the 0.6 cap
            # (scale=2 -> 1.2 m/s), reverse the intent (scale=-1),
            # or emit NaN/inf velocity; a non-numeric scale, an
            # unknown action, a malformed tuple, or evaluate()
            # raising crashed tick with no StopMove. Malformed
            # verdict = obstacle stop, same as malformed voxels.
            try:
                action, scale, nearest = self.gate.evaluate(
                    self._voxels, speed, velocity=(vx, vy, vyaw),
                    now_s=now)
            except Exception:
                action, scale, nearest = None, None, None
            if action not in ("clear", "slow", "stop") \
                    or not _is_num(scale) \
                    or not math.isfinite(scale) \
                    or not 0.0 <= scale <= 1.0:
                self._stop_move(now); self.state = "IDLE"
                self._intent = None; self._intent_t = None
                # Repr-free: a hostile action/scale __repr__ must
                # not crash tick after the StopMove (Cycle 5).
                self._alert(now, "obstacle gate verdict malformed "
                                 f"(action_type={type(action).__name__} "
                                 f"scale_type={type(scale).__name__}): "
                                 "stop")
                return self.state
            if action == "stop":
                self._stop_move(now); self.state = "IDLE"; self._intent = None
                # nearest/stop_distance are alert-only; a malformed
                # value must not crash after the StopMove.
                try:
                    stop_dist = self.gate.stop_distance(speed)
                except Exception:
                    stop_dist = None
                nearest_txt = (f"{nearest:.2f}"
                               if _is_num(nearest)
                               and math.isfinite(nearest) else "n/a")
                stop_txt = (f"{stop_dist:.2f}"
                            if _is_num(stop_dist)
                            and math.isfinite(stop_dist) else "n/a")
                self._alert(now, f"obstacle stop: voxel {nearest_txt}m <= stop-dist {stop_txt}m")
                return self.state
            scale = float(scale)
            vx, vy = vx * scale, vy * scale; speed *= scale
        # 20 Hz emission gate
        if self._last_move_t is not None and now - self._last_move_t < 1.0 / MOVE_HZ - 1e-9:
            return self.state
        self._last_move_t = now; self._speed = speed
        self._yaw_rate = vyaw; self.state = "MOVING"
        if not self._port_call(now, "move", vx, vy, vyaw,
                               dt=1.0 / MOVE_HZ):
            # Send failed (F8): do not claim MOVING, drop intent,
            # and attempt StopMove + start coast -- the previous
            # successful Move may still be decaying (~1 s claimed),
            # so an immediate estop must not Damp. _stop_move sets
            # coast and unconfirmed if the StopMove also fails.
            self._intent = None; self.state = "IDLE"
            self._stop_move(now)
            self._alert(now, "Move send failed: intent dropped, "
                             "StopMove attempted, coast started")
            return self.state
        self.audit.add(now, "cmd", f"Move vx={vx:.2f} vy={vy:.2f} vyaw={vyaw:.2f}")
        return self.state

    def on_restart(self, now):
        """bodyd crash/restart: no auto-stand, ack required (s5).
        Pending stop steps, speed and stream freshness do not survive
        a restart: steps used to emit BalanceStand after restart with
        no ack, and pre-crash heartbeat/voxels read as fresh."""
        with self._lock:
            if self._speed > 0.01 or abs(self._yaw_rate) > 0.01 \
                    or self.state in ("MOVING", "STOPPING") \
                    or self._stop_steps \
                    or self._coast_until is not None:
                # Restart clears neither coast nor unconfirmed
                # motion (F7): a stop 0.01 s before restart does not
                # prove standstill after it. Ack re-StopMoves and
                # stand waits out that coast.
                self._unconfirmed_motion = True
            self.state = "HELD"; self._needs_ack = True; self._intent = None
            self._intent_t = None
            self._stop_steps = []
            # Posture unknown after crash/restart: ack + Move used to
            # drive a possibly-damped dog with no stand (probe P1).
            self._standing = False
            self._speed = 0.0; self._yaw_rate = 0.0
            if not _valid_now(now):
                self._coast_until = float("inf")
                self._unconfirmed_motion = True
            # else: preserve _coast_until across restart (F7)
            self._brain_dead_since = None
            # Preserve gate evidence across restart too (R1): ack
            # after restart must not re-arm full speed on a collapsed
            # stream. Stale body-frame memory is bounded by decay /
            # clear-confirmation once coherent frames arrive.
            self.gate.operator_ack()
            self._heartbeat_t = None; self._voxel_t = None
            self._pose_t = None
            # Re-verify audit vs latest checkpoint (Cycle 3): a
            # checkpoint deleted/corrupted or a chain mutated while
            # bodyd was down latches tamper; ack alone will not
            # re-anchor it (see __init__).
            reverify = getattr(self.audit, "reverify", None)
            if reverify is not None:
                ok, reason = reverify()
                if not ok:
                    self._alert(now, "audit verify failed on restart: "
                                f"{reason}; checkpoint re-anchor "
                                "required after inspection")
            self._alert(now, "bodyd restarted: holding, no auto-stand, ack required")

"""bodyd: owns adapter + governor; the ONLY motion egress (Claude s2).

Brain/dashboard/schedule submit intents + heartbeat here; they never see
the adapter. Crash simulation: crash() drops intents; restart() requires
human ack, never auto-stands. Secrets: secret.env loader (Gemini delta)
refuses loose permissions in prod. UNTESTED on hardware.

Cycle 3 Lane B (dashboard disconnect latch + token/source trust):
- Source allowlist at this boundary: move/stand/trick/sit are accepted
  ONLY from exact local source labels {brain, nav2, schedule}, even with
  a correct motion token. dashboard/tunnel/unknown/None/non-str sources
  can only stop/hold (anyone-can-stop), and their stop/hold is relabelled
  "tunnel" so it cannot refresh the brain heartbeat. NOTE: source is
  self-declared in-process; this stops honest-labelled dashboard/tunnel
  callers and accidents, NOT a compromised in-process caller that lies
  and says "brain". The real boundary is transport wiring (not built):
  a dashboard server must construct intents server-side with
  source="dashboard" and must never hold/forward the motion token.
- Supervised dashboard disconnect LATCHES here: reconnect alone does
  not clear it; a human acknowledge() after reconnect (and after any
  graded stop finishes) is required before actuating intents pass.
- Cycle 3 closing: default motion token is now GENERATED strong
  (secrets) when none is supplied -- the predictable repo-known
  default is gone; in-repo sim/tools pass explicit tokens, tests
  pass explicit TOK. require_strong_token=True still demands an
  explicit strong token (owner must give it to producers).
  dashboard_must_connect truthy values fail closed. The latch binds
  to the disconnect: supervised flips neither clear it nor evade
  it. Allowlist is ALSO enforced in Governor.submit_intent.
  Audit checkpoint path/key params are wired through to AuditLog.
- Known residual: governor boots dashboard_ok=True (supervised
  motion before any dashboard ever connects) unless
  dashboard_must_connect is set; real wiring MUST set it.
- Cycle 4 Lane B ack/resume auth: acknowledge()/reanchor require
  source="operator" + ack token (constant-time) whenever the ack
  token is strong (generated default / prod) and always for
  tamper ack/reanchor; dashboard/tunnel/brain/nav2/schedule can
  never ack, even with a correct token. Bare ack survives only
  in predictable-token sim fixtures (flagged in state()).
  require_strong_token=True is the prod path: it forces ack auth
  and refuses a predictable ack_token. Pass a DISTINCT strong
  ack_token= in prod (operator-held; brain holds only the motion
  token). Failed ack auth is audited + rate-limited (lockout);
  anyone-can-stop/ESTOP never needs auth. Transport wiring must
  still never expose ack/reanchor to dashboard/tunnel -- now
  refused in code if it does, not just by convention.
- WS6 LAN transport gates (docs/SECURITY-REVIEW.md): there is NO
  network server in this codebase; BodyD methods are an
  in-process API, not a wire protocol. A future LAN transport
  must never expose raw BodyD methods. Classify every route:
  stop/hold/ESTOP may be unauthenticated (anyone-can-stop) but
  must still be POST-only with Origin/Host validation so a
  random website cannot CSRF-stop (or, worse, CSRF-resume) the
  dog from Landon's browser; state/pose/alerts, dead-man,
  heartbeat, pose/voxel/perception feeds, route edits and
  ack/reanchor each require their own authenticated channel
  (producer != operator != dashboard reader), because spoofed
  heartbeat/dead-man/pose/voxels defeat the safety gates they
  feed. Motion/ack requests need replay protection (session +
  nonce/monotonic sequence + short expiry): the motion token is
  a bearer secret with no nonce in Intent, so a captured intent
  replayed later is indistinguishable from a fresh one here.
  Validate Host (DNS-rebinding) and Origin on every request,
  bind loopback + authenticated tunnel or TLS on LAN -- never
  plain HTTP control on the home LAN, never port-forward.
"""
import dataclasses, os, secrets, stat
from .governor import (ACK_SOURCES, AUDIT_UNKNOWN_T, Governor,
                       AuditLog, MIN_STRONG_TOKEN_LEN,
                       PREDICTABLE_TOKENS, _valid_now,
                       token_is_predictable)
from .port import Intent

# Exact-match only: "Brain"/" brain" are not legitimate producers
# (brain default, nav2_bridge, schedule all emit lowercase).
LOCAL_MOTION_SOURCES = frozenset({"brain", "nav2", "schedule"})
ACTUATING_OR_SIT = frozenset({"move", "stand", "trick", "sit"})
ANYONE_STOP = frozenset({"stop", "hold"})
def generate_motion_token():
    """Fresh unpredictable motion token for real wiring (never log it;
    store in secret.env 0600, give it only to brain/nav2 producers).
    Also use for a distinct operator ack_token=."""
    return secrets.token_hex(32)

class _PerceptionStop:
    """Synthetic stop decision for blind/crashing perception."""
    action = "stop"
    scale = 0.0
    def __init__(self, reason):
        self.reason = reason


class BodyD:
    def __init__(self, adapter, geofence=None, audit_db=None,
                 require_strong_token=False,
                 dashboard_must_connect=False,
                 audit_checkpoint_path=None,
                 audit_checkpoint_key=None,
                 audit_checkpoint_key_path=None,
                 audit_checkpoint_every=100,
                 audit_allow_missing_checkpoint=False,
                 perception_policy=None, estop_latch_path=None,
                 **gov_kw):
        if require_strong_token:
            tok = gov_kw.get("motion_token")
            if token_is_predictable(tok):
                raise ValueError(
                    "require_strong_token: pass an explicit motion_token "
                    f"of >={MIN_STRONG_TOKEN_LEN} chars that is not a "
                    "known/predictable value (see generate_motion_token; "
                    "store it in secret.env 0600, never in dashboard)")
            # Prod path: ack auth cannot be switched off, and a
            # predictable ack token is refused (governor also
            # enforces). Distinctness is enforced, not just flagged
            # (Cycle 4 closing, queue #2): ack_token equal to
            # motion_token is refused, and omitting ack_token makes
            # the governor generate a distinct operator token
            # (read it in-process via governor.ack_token, store
            # 0600, operator only) -- the motion token alone can
            # never ack in prod.
            if gov_kw.get("ack_auth_required") is False:
                raise ValueError(
                    "require_strong_token: ack_auth_required=False "
                    "is not allowed in the prod path")
            gov_kw["ack_auth_required"] = True
            if "ack_token" in gov_kw and token_is_predictable(
                    gov_kw["ack_token"]):
                raise ValueError(
                    "require_strong_token: ack_token is predictable/"
                    "default; pass a strong distinct operator token")
            if gov_kw.get("ack_token") is not None \
                    and gov_kw["ack_token"] == tok:
                raise ValueError(
                    "require_strong_token: ack_token must be "
                    "distinct from motion_token (motion-token "
                    "holders must not ack); pass a strong distinct "
                    "operator token or omit it to generate one")
        self._adapter = adapter  # private: sole egress
        # Audit checkpoint wiring (Cycle 3 closing queue): BodyD
        # used to construct AuditLog(audit_db) with no checkpoint
        # path/key, so the production path had no external
        # checkpoint. Pass audit_checkpoint_path (+ key or key
        # path, 0600) for tamper evidence; or a prebuilt audit=
        # in gov_kw, which takes precedence.
        audit = gov_kw.pop("audit", None)
        if audit is None:
            audit = AuditLog(
                audit_db, checkpoint_path=audit_checkpoint_path,
                checkpoint_every=audit_checkpoint_every,
                checkpoint_key=audit_checkpoint_key,
                checkpoint_key_path=audit_checkpoint_key_path,
                allow_missing_checkpoint=(
                    audit_allow_missing_checkpoint))
        self.governor = Governor(adapter, geofence=geofence,
                                 audit=audit, **gov_kw)
        self.alive = True
        # Server-side e-stop latch (Lane C, SECURITY-REVIEW s3/s6.4):
        # in-memory latch always; with estop_latch_path it also
        # persists across bodyd process death/restart (0600, atomic,
        # symlink-refusing) and a pre-existing/corrupt/symlinked
        # latch file boots LATCHED, never ignored. Cleared only by
        # authenticated operator ack after the graded stop finishes.
        # Default None = previous in-process-only behaviour; real
        # wiring MUST pass a path in the 0700 state directory.
        self._estop_latch_path = estop_latch_path
        self._estop_latched = False
        self._estop_latch_error = False
        self._load_estop_latch()
        # Dashboard latch state (supervised disconnect -> ack required).
        self._dash_seen = False          # set_dashboard ever called
        self._dash_latched = False       # disconnect latch engaged
        self._dash_reconnected = False   # reconnected, awaiting ack
        self._dash_down = False          # dashboard currently down
        # Truthy config values fail CLOSED (Cycle 3 reviewer B2):
        # dashboard_must_connect=1/"true"/"yes" used to silently
        # disable the boot latch via an `is True` check. Any truthy
        # value engages it; only falsy disables.
        self.dashboard_must_connect = bool(dashboard_must_connect)
        # Perception watchdog wiring (Cycle 5 closing B1): optional
        # PerceptionPolicy. update_perception() feeds decisions;
        # tick() is the watchdog -- if frames stop, decide() is
        # re-run on the last frame so its stale-stop fires and a
        # hold is submitted, instead of blindness reading as clear.
        # Stop-only: slow/alert scaling is NOT wired into intents
        # here (brain must apply apply_to_intent); this path can
        # only hold, never speed up or emit motion. Default None =
        # no perception, unchanged behaviour. No camera/model is
        # wired by this: a producer must call update_perception.
        if perception_policy is not None and not (
                callable(getattr(perception_policy, "decide", None))
                and hasattr(perception_policy, "stale_s")):
            raise TypeError("perception_policy needs decide()+stale_s")
        self.perception_policy = perception_policy
        self._perception_frame_t = None
        self._perception_detections = []
        self._perception_decision = None
        self._perception_watchdog_fired = False
        _cfg = getattr(perception_policy, "stale_s", None)
        self._perception_stale_cfg = float(_cfg) \
            if type(_cfg) in (int, float) and 0 < _cfg <= 5.0 \
            else None
        if self.dashboard_must_connect:
            # Fail closed at boot: supervised motion needs a dashboard
            # that has actually connected, then a human ack.
            self._dash_latched = True
            self._dash_down = True
            self.governor.set_dashboard(False)
    def _sync_dash_latch(self):
        """Latch binds to the disconnect, not the current mode
        (Cycle 3 reviewer B4): flipping supervised->autonomous
        while latched must not clear it (submit/tick check the
        latch itself), and disconnect-in-autonomous then
        flip-to-supervised while still down engages it."""
        if self._dash_down and self.governor.supervised \
                and not self._dash_latched:
            self._dash_latched = True
            self._dash_reconnected = False
            self.governor.set_dashboard(False)

    # ---- persistent e-stop latch (Lane C) ----
    def _load_estop_latch(self):
        if not self._estop_latch_path:
            return
        try:
            st = os.lstat(self._estop_latch_path)
        except FileNotFoundError:
            return
        except OSError:
            # Unreadable latch state is not "no latch": fail closed.
            self._estop_latched = True
            self._estop_latch_error = True
        else:
            self._estop_latched = True
            if not stat.S_ISREG(st.st_mode) or st.st_size > 4096:
                # Symlink/fifo/oversize where the latch should be:
                # latched + error; ack will refuse to clear a
                # symlink (operator inspects the state dir).
                self._estop_latch_error = True
        if self._estop_latched:
            self.governor.state = "ESTOP"
            self.governor._needs_ack = True
            self.governor._standing = False
            self.governor.audit.add(
                AUDIT_UNKNOWN_T, "alert",
                "persisted e-stop latch present at boot: ESTOP, "
                "operator ack required, no auto-resume"
                + (" (latch file invalid/symlinked: inspect state "
                   "directory)" if self._estop_latch_error else ""))
    def _fsync_dir(self, path):
        try:
            fd = os.open(os.path.dirname(os.path.abspath(path)),
                         os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError:
            pass  # best effort; file fsync already done
    def _persist_estop_latch(self):
        """Atomic 0600 latch write. Returns True on success.
        Failure never blocks the stop itself (caller still estops
        the governor); it sets _estop_latch_error instead."""
        if not self._estop_latch_path:
            return True
        path = self._estop_latch_path
        try:
            st = os.lstat(path)
            if not stat.S_ISREG(st.st_mode):
                raise OSError("latch path is not a regular file")
        except FileNotFoundError:
            pass
        except OSError:
            self._estop_latch_error = True
            return False
        tmp = None
        try:
            fd = None
            for _ in range(8):
                tmp = f"{path}.tmp-{secrets.token_hex(8)}"
                try:
                    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT
                                 | os.O_EXCL
                                 | getattr(os, "O_NOFOLLOW", 0),
                                 0o600)
                    break
                except FileExistsError:
                    continue
            if fd is None:
                raise OSError("could not create latch temp file")
            try:
                os.write(fd, b"estop-latched v1\n")
                os.fsync(fd)
            finally:
                os.close(fd)
            os.replace(tmp, path)
            tmp = None
            self._fsync_dir(path)
            self._estop_latch_error = False
            return True
        except OSError:
            self._estop_latch_error = True
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            return False
    def _clear_estop_latch_file(self):
        """Remove latch file after authenticated ack. Refuses to
        unlink a symlink/non-regular file (inspect manually);
        latch stays engaged in that case."""
        if not self._estop_latch_path:
            return True
        try:
            st = os.lstat(self._estop_latch_path)
        except FileNotFoundError:
            return True
        except OSError:
            self._estop_latch_error = True
            return False
        if not stat.S_ISREG(st.st_mode):
            self._estop_latch_error = True
            return False
        try:
            os.unlink(self._estop_latch_path)
        except OSError:
            self._estop_latch_error = True
            return False
        self._fsync_dir(self._estop_latch_path)
        self._estop_latch_error = False
        return True

    # brain-facing API. Inputs into a crashed bodyd are dropped, not
    # queued into the corpse (heartbeat/deadman/dashboard/voxels/pose
    # used to mutate governor state while crashed, Cycle 3 Lane B).
    def heartbeat(self, now):
        if not self.alive: return False
        self.governor.heartbeat(now); return True
    def submit(self, intent: Intent, now):
        if not self.alive: return False
        kind = getattr(intent, "kind", None)
        source = getattr(intent, "source", None)
        # Unhashable kind (["move"], {"k":1}) used to raise TypeError
        # out of submit on frozenset membership (reviewer B1):
        # reject non-str kind, never raise on the egress boundary.
        if not isinstance(kind, str):
            self.governor.audit.add(
                now, "reject", f"non-string kind {kind!r} rejected")
            return False
        self._sync_dash_latch()
        trusted = isinstance(source, str) and source in LOCAL_MOTION_SOURCES
        if kind in ACTUATING_OR_SIT and not trusted:
            # Dashboard/tunnel/unknown can NEVER carry motion permission
            # here, even presenting the correct token (the default
            # token is predictable; see module docstring).
            self.governor.audit.add(
                now, "reject",
                f"untrusted source {source!r} may not submit {kind} "
                "(dashboard/tunnel/unknown are stop-only)")
            return False
        if kind in ("move", "trick", "sit") \
                and self._perception_blocked(now):
            # Reviewer 5b: watchdog/stop hold was one-shot; the
            # brain's next move intent drove blind. Stale/absent/
            # stop perception gates move until a fresh non-stop
            # frame. (Slow/alert do not gate here; brain applies
            # scaling via apply_to_intent.)
            self.governor.audit.add(
                now, "reject",
                "move/trick blocked: perception stale/absent/stop "
                "(blind != clear)")
            return False
        if kind in ACTUATING_OR_SIT and self._estop_latched:
            self.governor.audit.add(
                now, "reject",
                f"{kind} blocked: e-stop latched (server-side), "
                "operator ack required")
            return False
        if kind in ACTUATING_OR_SIT and self._dash_latched:
            self.governor.audit.add(
                now, "reject",
                f"{kind} blocked: supervised dashboard disconnect "
                "latched, reconnect + human ack required")
            return False
        if kind in ANYONE_STOP and not trusted:
            # Anyone can stop, but an untrusted stop must not impersonate
            # the brain: relabel tunnel so governor does not refresh the
            # brain heartbeat / store it as a brain intent.
            try:
                intent = dataclasses.replace(intent, source="tunnel")
            except Exception:
                intent = Intent(kind, source="tunnel")
        return self.governor.submit_intent(intent, now)
    def set_deadman(self, held):
        if not self.alive: return False
        self.governor.set_deadman(held); return True
    def set_dashboard(self, ok):
        if not self.alive: return False
        self._dash_seen = True
        if ok is True:
            self._dash_down = False
            if self._dash_latched:
                # Reconnect alone NEVER clears the latch (a new browser
                # tab / auto-reconnect must not re-arm motion).
                self._dash_reconnected = True
                self.governor.set_dashboard(False)
            else:
                self.governor.set_dashboard(True)
        else:
            self._dash_down = True
            self.governor.set_dashboard(False)
            if self.governor.supervised:
                self._dash_latched = True
                self._dash_reconnected = False
                # No clock here: AUDIT_UNKNOWN_T sentinel, never the
                # string "n/a" that bricked checkpointing (A1).
                self.governor.audit.add(
                    AUDIT_UNKNOWN_T, "alert",
                    "supervised dashboard disconnected: stop latched, "
                    "reconnect + human ack required")
        return True
    def update_voxels(self, pts, now):
        if not self.alive: return False
        self.governor.update_voxels(pts, now); return True
    def update_perception(self, detections, frame_t, now):
        """Feed one perception frame; returns the decision or None.

        A stop decision submits a hold immediately. Latest-frame
        only: callers must use a depth-1 latest mailbox upstream
        (Cycle 5 Lane D: deeper queues bound neither age nor
        blindness); this method keeps no queue.
        """
        if not self.alive or self.perception_policy is None:
            return None
        try:
            decision = self.perception_policy.decide(
                detections, frame_t, now)
        except Exception:
            # Crashing producer = blind (reviewer 5b), not a
            # propagated crash leaving the last intent live.
            decision = _PerceptionStop(
                "perception decide() raised: blind != clear")
        # Future/invalid frame_t must not suppress the watchdog
        # for its whole lead (reviewer 5b): store only a sane,
        # not-future frame time; anything else reads absent.
        if _valid_now(frame_t) and _valid_now(now) \
                and frame_t <= now + 0.05:
            self._perception_frame_t = frame_t
        else:
            self._perception_frame_t = None
        try:
            self._perception_detections = \
                list(detections)[:301] \
                if isinstance(detections, (list, tuple)) else []
        except TypeError:
            self._perception_detections = []
        self._perception_decision = decision
        self._perception_watchdog_fired = False
        if getattr(decision, "action", None) not in (
                "clear", "slow", "alert"):
            self.submit(Intent("hold", source="perception"), now)
        return decision
    def _perception_stale_s(self):
        v = getattr(self.perception_policy, "stale_s", None)
        if type(v) in (int, float) and v == v \
                and 0 < v <= 5.0 \
                and self._perception_stale_cfg is not None:
            # Mutation may only shrink the horizon (reviewer 5c).
            return min(float(v), self._perception_stale_cfg)
        return None  # mutated stale_s: blind, never eternal-fresh
    def _perception_blocked(self, now):
        if self.perception_policy is None:
            return False
        if getattr(self._perception_decision, "action", None) \
                not in ("clear", "slow", "alert"):
            return True
        stale_s = self._perception_stale_s()
        frame_t = self._perception_frame_t
        return stale_s is None or frame_t is None \
            or not _valid_now(now) or now - frame_t > stale_s \
            or frame_t > now + 0.05
    def _perception_watchdog(self, now):
        if self.perception_policy is None or not _valid_now(now) \
                or self._perception_watchdog_fired:
            return
        frame_t = self._perception_frame_t
        stale = self._perception_blocked(now)
        if not stale:
            return
        self._perception_watchdog_fired = True
        if frame_t is not None:
            # Re-decide on the last frame: stale age -> stop, and
            # confirm history clears so resume needs fresh frames.
            try:
                self._perception_decision = \
                    self.perception_policy.decide(
                        self._perception_detections, frame_t, now)
            except Exception:
                self._perception_decision = _PerceptionStop(
                    "perception watchdog decide() raised")
        else:
            self._perception_decision = _PerceptionStop(
                "perception frame absent/invalid")
        self.governor.audit.add(
            now, "alert", "perception watchdog: frame stale/absent, "
            "hold (blind != clear)")
        self.submit(Intent("hold", source="perception"), now)
    def update_pose(self, pose, now, drift_m=0.0, trusted=True):
        if not self.alive: return False
        self.governor.update_pose(pose, now, drift_m, trusted); return True
    def estop(self, now, reason="dashboard-estop"):
        # A crashed bodyd cannot emit: estop into the corpse must
        # not Damp (Cycle 1 Lane C) and returns False. Lane C: it
        # DOES engage+persist the server-side latch, so a stop
        # pressed while bodyd is down cannot be lost across
        # restart. Restart + operator ack is the recovery path;
        # the dog's crash behavior is UNMEASURED.
        self._estop_latched = True
        persisted = self._persist_estop_latch()
        if not persisted:
            self.governor.audit.add(
                now if _valid_now(now) else AUDIT_UNKNOWN_T,
                "alert", "e-stop latch persistence FAILED: latch "
                "held in memory only, inspect state directory")
        if not self.alive: return False
        self.governor.estop(now, reason); return True
    def acknowledge(self, now, token=None, source=None):
        if not self.alive: return False
        if not _valid_now(now):
            return False  # ack(NaN) must clear nothing (Lane F)
        self._sync_dash_latch()
        # Authenticate ONCE here: the dashboard-latch clear below
        # is resume-class too, so an unauthenticated ack must not
        # clear it via the governor-IDLE path. Failed auth is
        # audited/rate-limited by the governor, exactly once.
        if not self.governor.check_ack_auth(
                now, source, token, "acknowledge",
                always_require=bool(getattr(
                    self.governor.audit, "tamper_detected", False))):
            return False
        ok = self.governor._acknowledge_authed(now)
        # E-stop latch clear (Lane C): only after authenticated ack
        # AND governor back to IDLE with no graded-stop steps left.
        # Ack mid-STOPPING / while fallen/disconnected (governor
        # ack refused, state not IDLE) clears nothing. If the latch
        # file cannot be removed (symlink/IO error) the latch
        # STAYS and ack reports failure -- never claim cleared.
        estop_cleared = False
        if self._estop_latched and self.governor.state == "IDLE" \
                and not self.governor._stop_steps:
            if not self._clear_estop_latch_file():
                self.governor.audit.add(
                    now, "ack-refused",
                    "e-stop latch file could not be cleared "
                    "(symlink/IO): latch kept, inspect state "
                    "directory")
                return False
            self._estop_latched = False
            estop_cleared = True
            self.governor.audit.add(
                now, "ack",
                "e-stop latch cleared by operator ack")
        if self._dash_latched and self._dash_reconnected \
                and self.governor.state == "IDLE" \
                and not self.governor._stop_steps:
            # Human ack after reconnect, graded stop finished: clear
            # the dashboard latch. Governor ack returns False in plain
            # IDLE (disconnect stop already damped); that is exactly
            # this latch's case, so report success. Ack while still
            # disconnected, or mid-STOPPING, clears nothing.
            self._dash_latched = False
            self._dash_reconnected = False
            self._dash_down = False
            self.governor.set_dashboard(True)
            self.governor.audit.add(
                now, "ack",
                "dashboard disconnect latch cleared by human ack "
                "after reconnect")
            return True
        return ok or estop_cleared
    def reanchor_checkpoint(self, token=None, source=None, now=None):
        """Operator re-anchor (authenticated in governor; tamper
        clears only after a successful checkpoint write).
        Dashboard/tunnel can never reanchor."""
        if not self.alive: return False
        return self.governor.reanchor_checkpoint(
            token=token, source=source, now=now)

    def tick(self, now):
        if not self.alive: return "CRASHED"
        self._perception_watchdog(now)
        if self._perception_blocked(now):
            intent = self.governor._intent
            if intent is not None and intent.kind == "move" \
                    and _valid_now(now):
                self.governor.request_stop(
                    now, "perception-stale-or-stop")
        self._sync_dash_latch()
        if self._estop_latched and _valid_now(now) \
                and self.governor.state not in ("ESTOP", "STOPPING"):
            # Latch outlives a governor-only ack/tamper: re-engage
            # ESTOP until BodyD.acknowledge clears the latch.
            self.governor.estop(now, "estop-latch-held")
        if self._dash_latched:
            # Re-assert every tick, whatever the current supervised
            # flag says (flip bypass, B4): direct
            # governor.set_dashboard(True) tampering / a reconnect
            # race / a mode flip must not un-latch motion. A stored
            # move intent is stopped, not left to emit in autonomous.
            self.governor.set_dashboard(False)
            intent = self.governor._intent
            if intent is not None and intent.kind == "move" \
                    and _valid_now(now):
                self.governor.request_stop(
                    now, "dashboard-disconnect-latched")
        return self.governor.tick(now)
    def state(self):
        self._sync_dash_latch()
        s = self._adapter.state()
        return {"governor": self.governor.state, "pose": vars(s.pose),
                "battery_pct": s.battery_pct, "connected": s.connected,
                "fallen": s.fallen, "source": s.source,
                "supervised": self.governor.supervised,
                "estop_latched": self._estop_latched,
                "estop_latch_persisted":
                    bool(self._estop_latch_path),
                "estop_latch_error": self._estop_latch_error,
                "dashboard_seen": self._dash_seen,
                "dashboard_latched": self._dash_latched,
                "dashboard_reconnected_pending_ack":
                    self._dash_latched and self._dash_reconnected,
                # Visibility, never the value: True means the token is
                # the repo-known default / too short to be a secret.
                "motion_token_predictable":
                    token_is_predictable(self.governor.motion_token),
                # Ack auth visibility, never values (Cycle 4).
                "ack_auth_required":
                    self.governor.ack_auth_required,
                "ack_token_predictable":
                    token_is_predictable(self.governor.ack_token),
                "ack_token_distinct_from_motion":
                    self.governor._ack_token_distinct,
                "ack_auth_failures_total":
                    self.governor.ack_auth_failures_total,
                "ack_lockouts_total":
                    self.governor.ack_lockouts_total,
                "ack_lockout_total_cap_s":
                    self.governor._ack_lockout_total_cap_s,
                "ack_lockout_grants_in_cap_window":
                    len(self.governor._ack_lockout_grants),
                "perception_wired": self.perception_policy is not None,
                "perception_decision": (
                    getattr(self._perception_decision, "action", None)),
                "perception_frame_t": self._perception_frame_t,
                "external_hold_seq":
                    self.governor.external_hold_seq,
                "external_hold_t": self.governor.external_hold_t,
                "alerts": self.governor.alerts[-10:]}
    # fault injection
    def crash(self): self.alive = False
    def restart(self, now):
        self.alive = True
        if self._dash_latched:
            # A pre-crash disconnect latch survives restart, and the
            # dashboard must re-confirm + ack after restart.
            self._dash_reconnected = False
        self.governor.on_restart(now)
        if self._estop_latched:
            # No auto-resume across restart (Lane C): HELD from
            # on_restart is not enough, the e-stop latch re-engages.
            self.governor.state = "ESTOP"
            self.governor._needs_ack = True
            self.governor._standing = False
        self._sync_dash_latch()
        if self._dash_latched:
            self.governor.set_dashboard(False)

_SECRET_ENV_MAX_BYTES = 65536


def load_secret_env(path, prod=True):
    """Load KEY=VALUE secret.env; fail closed on anything ambiguous.

    WS6 hardening (was: stat-then-open following symlinks, silent
    last-wins duplicates, malformed lines ignored, empty/quoted/
    space-bearing values accepted -- an unfilled secret.env.example
    copy loaded as empty secrets):
    - O_NOFOLLOW + fstat on the opened fd (no symlink, no TOCTOU
      stat/open swap), regular file only, size-capped.
    - prod: mode looser than 0600 refused; owner must be the
      effective uid or root.
    - Strict lines: KEY matching [A-Z][A-Z0-9_]*, exactly one '=',
      value printable ASCII with no whitespace/quotes/'#', no
      duplicates, no `export` shell syntax. prod also refuses
      empty values (unfilled example must not read as configured).
    Holds e.g. UNITREE_AES_128_KEY. Never log values.
    """
    import re
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"{path} is not a regular file")
        if st.st_size > _SECRET_ENV_MAX_BYTES:
            raise ValueError(f"{path} exceeds "
                             f"{_SECRET_ENV_MAX_BYTES} bytes")
        mode = stat.S_IMODE(st.st_mode)
        if prod and mode & 0o077:
            raise PermissionError(
                f"{path} mode {oct(mode)} too loose; chmod 600 "
                "(prod refuses)")
        if prod and st.st_uid not in (os.geteuid(), 0):
            raise PermissionError(
                f"{path} owned by uid {st.st_uid}, not the "
                "service user or root (prod refuses)")
        chunks, total = [], 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > _SECRET_ENV_MAX_BYTES:
                raise ValueError(f"{path} grew past size cap")
            chunks.append(chunk)
    finally:
        os.close(fd)
    try:
        text = b"".join(chunks).decode("utf-8")
    except UnicodeDecodeError as e:
        raise ValueError(f"{path} is not UTF-8 text") from e
    out = {}
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.fullmatch(
            r"([A-Z][A-Z0-9_]*)=([^\s'\"#\x00-\x1f\x7f]*)", line)
        if m is None:
            # Never echo the line: it may contain the secret.
            raise ValueError(
                f"{path}:{lineno} malformed secret line "
                "(want KEY=value, no quotes/spaces/comments)")
        k, v = m.group(1), m.group(2)
        if k in out:
            raise ValueError(f"{path}:{lineno} duplicate key {k}")
        if prod and not v:
            raise ValueError(
                f"{path}:{lineno} empty value for {k} "
                "(unfilled secret.env? prod refuses)")
        out[k] = v
    return out

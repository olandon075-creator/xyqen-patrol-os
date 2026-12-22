"""Transport gateway: the ONLY sanctioned dashboard/bodyd wire
boundary (Lane C, docs/SECURITY-REVIEW.md s4/s6).

This is pure request logic -- NO socket, NO server, NO LAN claim.
A future server must still provide TLS-on-LAN or loopback +
authenticated tunnel, reject duplicate headers, cap body size
before JSON parsing, and call tick() on a loop. Until that server
exists and passes the s6 acceptance tests on real hardware,
e-stop reachability from a phone still does not exist; the
physical controller / spotter remains the real stop.

What this layer enforces so a server cannot be wired naively:
- Route classification: stop/hold unauthenticated (anyone-can-
  stop, never rate-limited, never sequence-blocked); state =
  reader/operator; heartbeat/dead-man/pose/voxels = producer;
  ack + dashboard presence = operator. There is NO move/stand/
  trick/sit/route/reanchor route at all -- dashboard is stop-only
  and reanchor stays local-operator-only.
- Source labels are constructed server-side; any client-supplied
  source/token/ack_token/motion_token field is rejected. The ack
  token never leaves this process; the motion token is never
  accepted or used here.
- Separate strong credentials per role, all distinct from each
  other and from the motion/ack tokens. Login exchanges a role
  credential for a short-lived session (HttpOnly, SameSite=Strict
  cookie; only SHA-256 digests stored) + CSRF token.
- CSRF: POST-only mutations, GET never mutates, Origin allowlist,
  Host allowlist (DNS rebinding), Sec-Fetch-Site same-origin/none
  only, per-session CSRF header, JSON content type.
- Replay: per-session strictly monotonic sequence + short
  timestamp window on every authenticated mutation. Stop/hold are
  exempt by design (replaying a stop is the accepted DoS;
  blocking a stop is the safety failure).
- Dashboard heartbeat + dead-man refresh timeouts in tick():
  phone sleep / Wi-Fi drop / tab close stop refreshing, so the
  supervised disconnect latch engages; reconnect alone never
  clears it (BodyD ack semantics unchanged).
- Auth failures audited (remote id hashed) and login rate-limited;
  stopping is exempt from rate limiting.
Caps, anyone-can-stop, graded stop and real-adapter refusal are
untouched. UNTESTED on hardware.
"""
import hashlib
import math
import secrets

from .governor import _valid_now, token_is_predictable
from .port import Intent, Pose

ROLES = ("reader", "producer", "operator")
# path -> (method, allowed roles or None for anyone-can-stop)
ROUTES = {
    "/api/session": ("POST", "login"),
    "/api/stop": ("POST", None),
    "/api/hold": ("POST", None),
    "/api/state": ("GET", frozenset({"reader", "operator"})),
    "/api/ack": ("POST", frozenset({"operator"})),
    "/api/dashboard/heartbeat": ("POST", frozenset({"operator"})),
    "/api/heartbeat": ("POST", frozenset({"producer"})),
    "/api/deadman": ("POST", frozenset({"producer"})),
    "/api/pose": ("POST", frozenset({"producer"})),
    "/api/voxels": ("POST", frozenset({"producer"})),
    "/api/logout": ("POST", frozenset(ROLES)),
}
FORBIDDEN_BODY_KEYS = frozenset({
    "source", "token", "ack_token", "motion_token", "credential",
    "password", "session", "csrf", "csrf_token"})
MAX_SESSIONS = 64
MAX_VOXEL_POINTS_WIRE = 5000
REPLAY_WINDOW_S = 30.0
REPLAY_FUTURE_S = 5.0
LOGIN_FAIL_MAX = 5
LOGIN_FAIL_WINDOW_S = 60.0
MAX_TRACKED_REMOTES = 1024


def security_headers():
    """Headers the real server must send on every API response."""
    return {
        "Content-Security-Policy": "default-src 'none'; "
            "frame-ancestors 'none'; base-uri 'none'; "
            "form-action 'none'",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store",
        "Cross-Origin-Opener-Policy": "same-origin",
        "Cross-Origin-Resource-Policy": "same-origin",
    }


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _is_num(v):
    return type(v) in (int, float) and math.isfinite(v)


class TransportGateway:
    def __init__(self, bodyd, *, reader_credential,
                 producer_credential, operator_credential,
                 allowed_hosts, allowed_origins, ack_token=None,
                 session_ttl_s=900.0, dashboard_timeout_s=2.0,
                 deadman_timeout_s=1.0, secure_cookies=True):
        creds = {"reader": reader_credential,
                 "producer": producer_credential,
                 "operator": operator_credential}
        for role, cred in creds.items():
            if token_is_predictable(cred):
                raise ValueError(
                    f"{role}_credential is predictable/too short; "
                    "pass a secrets-generated credential (0600, "
                    "never in dashboard code)")
        if len(set(creds.values())) != len(creds):
            raise ValueError("role credentials must be distinct "
                             "(reader != producer != operator)")
        gov = bodyd.governor
        for role, cred in creds.items():
            if cred in (gov.motion_token, gov.ack_token):
                raise ValueError(
                    f"{role}_credential must be distinct from the "
                    "motion/ack tokens")
        if ack_token is not None and not secrets.compare_digest(
                str(ack_token), str(gov.ack_token)):
            raise ValueError("ack_token does not match bodyd ack "
                             "token (miswired gateway refuses to "
                             "boot)")
        self._bodyd = bodyd
        self._ack_token = gov.ack_token
        self._cred_digests = {r: _digest(c) for r, c in creds.items()}
        hosts = [str(h).strip().lower() for h in allowed_hosts]
        origins = [str(o).strip().rstrip("/") for o in allowed_origins]
        if not hosts or any(not h or " " in h or "@" in h
                            or "/" in h for h in hosts):
            raise ValueError("allowed_hosts must be non-empty exact "
                             "host[:port] values")
        if not origins or any(
                not (o.startswith("https://")
                     or o.startswith("http://127.0.0.1")
                     or o.startswith("http://localhost"))
                or " " in o or o.count("/") != 2 for o in origins):
            raise ValueError("allowed_origins must be exact "
                             "https://host[:port] origins (http "
                             "only for loopback)")
        if not secure_cookies and any(
                not (o.startswith("http://127.0.0.1")
                     or o.startswith("http://localhost"))
                for o in origins):
            raise ValueError("secure_cookies=False is loopback-"
                             "only; LAN origins require https + "
                             "Secure cookies")
        self._hosts = frozenset(hosts)
        self._origins = frozenset(origins)
        if not (_is_num(session_ttl_s) and 60 <= session_ttl_s <= 86400):
            raise ValueError("session_ttl_s out of range")
        if not (_is_num(dashboard_timeout_s)
                and 0.5 <= dashboard_timeout_s <= 30):
            raise ValueError("dashboard_timeout_s out of range")
        if not (_is_num(deadman_timeout_s)
                and 0.2 <= deadman_timeout_s <= 5):
            raise ValueError("deadman_timeout_s out of range")
        self._session_ttl = float(session_ttl_s)
        self._dashboard_timeout = float(dashboard_timeout_s)
        self._deadman_timeout = float(deadman_timeout_s)
        self._secure_cookies = bool(secure_cookies)
        self._sessions = {}  # digest -> dict(role, expires, csrf,
        #                                     last_seq)
        self._login_failures = {}  # remote digest -> [t, ...]
        self._last_dashboard_t = None
        self._dashboard_down_sent = False
        self._deadman_held_t = None

    # -- helpers -------------------------------------------------
    def _reply(self, status, payload, extra_headers=None):
        headers = security_headers()
        if extra_headers:
            headers.update(extra_headers)
        return status, headers, payload

    def _audit(self, now, kind, detail):
        self._bodyd.governor.audit.add(
            now if _valid_now(now) else -1.0, kind, detail)

    def _prune_sessions(self, now):
        dead = [d for d, s in self._sessions.items()
                if now >= s["expires"]]
        for d in dead:
            del self._sessions[d]
        return dead

    def _session_from(self, headers):
        """(session_dict, via_cookie) or (None, False)."""
        token = None
        via_cookie = False
        auth = headers.get("authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:].strip()
        else:
            for part in headers.get("cookie", "").split(";"):
                part = part.strip()
                if part.startswith("patrol_session="):
                    token = part[len("patrol_session="):]
                    via_cookie = True
        if not token or len(token) > 256:
            return None, False
        sess = self._sessions.get(_digest(token))
        return sess, via_cookie

    def tick(self, now):
        """Drive timeouts + bodyd. Future server loop MUST call
        this (or the timeouts are fiction). Returns governor
        state via BodyD.tick."""
        if _valid_now(now):
            self._prune_sessions(now)
            if self._last_dashboard_t is not None \
                    and not self._dashboard_down_sent \
                    and now - self._last_dashboard_t \
                    > self._dashboard_timeout:
                self._dashboard_down_sent = True
                self._audit(now, "alert",
                            "dashboard heartbeat timeout: "
                            "supervised disconnect latch")
                self._bodyd.set_dashboard(False)
            if self._deadman_held_t is not None \
                    and now - self._deadman_held_t \
                    > self._deadman_timeout:
                self._deadman_held_t = None
                self._audit(now, "alert",
                            "dead-man refresh timeout: released")
                self._bodyd.set_deadman(False)
        return self._bodyd.tick(now)

    # -- main entry ----------------------------------------------
    def dispatch(self, method, path, headers, body, now,
                 remote="unknown"):
        """-> (status, headers, payload dict). Never raises on
        hostile input; stop works even with an invalid clock."""
        try:
            return self._dispatch(method, path, headers, body,
                                  now, remote)
        except Exception:
            # Fail closed, leak nothing. Stop route is handled
            # before anything that can raise on payload shape.
            return self._reply(400, {"error": "bad request"})

    def _dispatch(self, method, path, headers, body, now, remote):
        if not isinstance(headers, dict) or any(
                not isinstance(k, str)
                or not isinstance(v, str)
                for k, v in headers.items()):
            return self._reply(400, {"error": "bad headers"})
        h = {k.lower(): v.strip() for k, v in headers.items()}
        if not isinstance(path, str) or path not in ROUTES:
            return self._reply(404, {"error": "no such route"})
        want_method, roles = ROUTES[path]
        if method != want_method:
            # GET must never mutate; POST-only mutations.
            return self._reply(405, {"error": "method not allowed"})
        # Host allowlist on EVERY route (DNS rebinding).
        if h.get("host", "").lower() not in self._hosts:
            return self._reply(400, {"error": "bad host"})
        origin = h.get("origin")
        if origin is not None and origin not in self._origins:
            return self._reply(403, {"error": "bad origin"})
        fetch_site = h.get("sec-fetch-site")
        if fetch_site is not None and fetch_site not in (
                "same-origin", "none"):
            return self._reply(403, {"error": "bad fetch site"})
        if body is not None and not isinstance(body, dict):
            return self._reply(400, {"error": "body must be object"})
        body = body or {}
        if FORBIDDEN_BODY_KEYS & set(body):
            return self._reply(400, {"error": "forbidden field"})
        if body and "application/json" not in h.get(
                "content-type", ""):
            return self._reply(415, {"error": "json required"})

        # Anyone-can-stop: no auth, no CSRF token, no sequence, no
        # rate limit, invalid clock still stops. Origin/Host/
        # fetch-site above are the CSRF/rebinding defence.
        if roles is None:
            if body:
                return self._reply(400, {"error": "empty body"})
            if path == "/api/stop":
                ok = self._bodyd.estop(now, "transport-estop")
            else:
                ok = self._bodyd.submit(
                    Intent("hold", source="tunnel"), now)
            self._audit(now, "estop" if path == "/api/stop"
                        else "stop",
                        f"transport {path} anyone-can-stop "
                        f"remote={_digest(str(remote))[:12]}")
            return self._reply(200, {"ok": bool(ok),
                                     "latched": True})

        if not _valid_now(now):
            return self._reply(400, {"error": "bad clock"})
        self._prune_sessions(now)

        if roles == "login":
            return self._login(h, body, now, remote)

        sess, via_cookie = self._session_from(h)
        if sess is None or now >= sess["expires"]:
            self._audit(now, "auth-failed",
                        f"transport {path} no/invalid session "
                        f"remote={_digest(str(remote))[:12]}")
            return self._reply(401, {"error": "unauthenticated"})
        if sess["role"] not in roles:
            self._audit(now, "auth-failed",
                        f"transport {path} role={sess['role']} "
                        "not allowed")
            return self._reply(403, {"error": "forbidden role"})
        if method == "POST":
            # CSRF + replay on every authenticated mutation.
            if via_cookie and origin is None:
                return self._reply(403, {"error": "origin required"})
            csrf = h.get("x-patrol-csrf", "")
            if not csrf or not secrets.compare_digest(
                    _digest(csrf), sess["csrf"]):
                self._audit(now, "auth-failed",
                            f"transport {path} csrf mismatch")
                return self._reply(403, {"error": "csrf"})
            try:
                seq = int(h.get("x-patrol-seq", ""))
                ts = float(h.get("x-patrol-timestamp", ""))
            except (TypeError, ValueError):
                return self._reply(400, {"error": "seq/timestamp"})
            if not math.isfinite(ts) \
                    or ts < now - REPLAY_WINDOW_S \
                    or ts > now + REPLAY_FUTURE_S:
                return self._reply(400, {"error": "stale request"})
            if seq <= sess["last_seq"]:
                self._audit(now, "auth-failed",
                            f"transport {path} replay seq")
                return self._reply(409, {"error": "replay"})
            sess["last_seq"] = seq
        return self._route(path, sess, h, body, now, remote)

    def _login(self, h, body, now, remote):
        if set(body) - {"role"}:
            return self._reply(400, {"error": "bad login body"})
        remote_key = _digest(str(remote))
        # Prune expired + bound tracked remotes BEFORE inserting
        # (distinct-remote flood must not grow this dict forever).
        for key in [k for k, v in self._login_failures.items()
                    if not v or now - v[-1]
                    >= LOGIN_FAIL_WINDOW_S]:
            del self._login_failures[key]
        fails = [t for t in self._login_failures.get(remote_key, [])
                 if now - t < LOGIN_FAIL_WINDOW_S]
        if remote_key not in self._login_failures:
            while len(self._login_failures) >= MAX_TRACKED_REMOTES:
                self._login_failures.pop(
                    next(iter(self._login_failures)))
        self._login_failures[remote_key] = fails
        if len(fails) >= LOGIN_FAIL_MAX:
            return self._reply(429, {"error": "rate limited"})
        auth = h.get("authorization", "")
        presented = auth[7:].strip() if auth.startswith(
            "Bearer ") else ""
        role = None
        if presented and len(presented) <= 256:
            presented_digest = _digest(presented)
            for r, d in self._cred_digests.items():
                if secrets.compare_digest(presented_digest, d):
                    role = r
        if role is None or body.get("role", role) != role:
            fails.append(now)
            self._audit(now, "auth-failed",
                        "transport login failed "
                        f"remote={remote_key[:12]}")
            return self._reply(401, {"error": "unauthenticated"})
        self._login_failures.pop(remote_key, None)
        if len(self._sessions) >= MAX_SESSIONS:
            return self._reply(503, {"error": "session cap"})
        token = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(32)
        self._sessions[_digest(token)] = {
            "role": role, "expires": now + self._session_ttl,
            "csrf": _digest(csrf), "last_seq": 0}
        cookie = (f"patrol_session={token}; Path=/api; HttpOnly; "
                  f"SameSite=Strict; Max-Age={int(self._session_ttl)}"
                  + ("; Secure" if self._secure_cookies else ""))
        self._audit(now, "auth", f"transport login role={role}")
        return self._reply(
            201, {"role": role, "csrf_token": csrf,
                  "expires_in_s": self._session_ttl},
            {"Set-Cookie": cookie})

    def _route(self, path, sess, h, body, now, remote):
        bodyd = self._bodyd
        if path == "/api/state":
            if body:
                return self._reply(400, {"error": "empty body"})
            return self._reply(200, bodyd.state())
        if path == "/api/logout":
            if body:
                return self._reply(400, {"error": "empty body"})
            token = h.get("authorization", "")[7:].strip()
            if not token:
                for part in h.get("cookie", "").split(";"):
                    part = part.strip()
                    if part.startswith("patrol_session="):
                        token = part[len("patrol_session="):]
            self._sessions.pop(_digest(token), None)
            if sess["role"] == "operator" \
                    and self._last_dashboard_t is not None:
                self._dashboard_down_sent = True
                bodyd.set_dashboard(False)
            return self._reply(200, {"ok": True})
        if path == "/api/ack":
            if body:
                return self._reply(400, {"error": "empty body"})
            # Source + ack token constructed server-side; the
            # client never holds either.
            ok = bodyd.acknowledge(now, token=self._ack_token,
                                   source="operator")
            return self._reply(200 if ok else 409, {"ok": bool(ok)})
        if path == "/api/dashboard/heartbeat":
            if body:
                return self._reply(400, {"error": "empty body"})
            self._last_dashboard_t = now
            self._dashboard_down_sent = False
            bodyd.set_dashboard(True)
            return self._reply(200, {"ok": True,
                                     "latched": bodyd.state()[
                                         "dashboard_latched"]})
        if path == "/api/heartbeat":
            if body:
                return self._reply(400, {"error": "empty body"})
            return self._reply(200, {"ok": bool(
                bodyd.heartbeat(now))})
        if path == "/api/deadman":
            if set(body) != {"held"} or type(body["held"]) is not bool:
                return self._reply(400, {"error": "held bool"})
            self._deadman_held_t = now if body["held"] else None
            return self._reply(200, {"ok": bool(
                bodyd.set_deadman(body["held"]))})
        if path == "/api/pose":
            if not {"x", "y", "yaw"} <= set(body) <= {
                    "x", "y", "yaw", "drift_m", "trusted"}:
                return self._reply(400, {"error": "pose fields"})
            if not all(_is_num(body[k]) and abs(body[k]) <= 1000
                       for k in ("x", "y", "yaw")):
                return self._reply(400, {"error": "pose values"})
            drift = body.get("drift_m", 0.0)
            trusted = body.get("trusted", False)
            if not _is_num(drift) or not (0 <= drift <= 10) \
                    or type(trusted) is not bool:
                return self._reply(400, {"error": "pose drift/trusted"})
            return self._reply(200, {"ok": bool(bodyd.update_pose(
                Pose(float(body["x"]), float(body["y"]),
                     float(body["yaw"])), now, float(drift),
                trusted))})
        if path == "/api/voxels":
            if set(body) != {"points"} \
                    or not isinstance(body["points"], list) \
                    or len(body["points"]) > MAX_VOXEL_POINTS_WIRE:
                return self._reply(400, {"error": "points list"})
            pts = []
            for p in body["points"]:
                if not isinstance(p, list) or len(p) != 3 or not all(
                        _is_num(v) and abs(v) <= 100 for v in p):
                    return self._reply(400, {"error": "point shape"})
                pts.append(tuple(float(v) for v in p))
            return self._reply(200, {"ok": bool(
                bodyd.update_voxels(pts, now))})
        return self._reply(404, {"error": "no such route"})

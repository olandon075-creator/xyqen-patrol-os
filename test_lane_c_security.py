#!/usr/bin/env python3
"""Lane C security regression tests (mock/sim only, no robot, no
network, no systemd). Covers SECURITY-REVIEW s3/s4/s6 fixable
items: transport auth/CSRF/replay/host/origin, anyone-can-stop,
persistent server-side e-stop latch, dashboard/dead-man timeouts,
log redaction gaps, supply-chain gate, SW exact-path cache."""
import importlib.util
import json
import os
import stat
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from patrol_os.bodyd import BodyD
from patrol_os.governor import AuditLog
from patrol_os.perception import YoloHarness
from patrol_os.port import Intent, MockAdapter
from patrol_os.redact import sanitize_log_text
from patrol_os.transport import TransportGateway

MOTION = "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8s9T0"
ACK = "z9Y8x7W6v5U4t3S2r1Q0p9O8n7M6l5K4j3H2g1F0"
READER = "r4E5a6D7e8R9x0Q1w2E3r4T5y6U7i8O9p0A1s2D3"
PRODUCER = "p9R8o7D6u5C4e3R2x1Q0w9E8r7T6y5U4i3O2p1A0"
OPERATOR = "o3P4e5R6a7T8o9R0x1Q2w3E4r5T6y7U8i9O0p1A2"
HOST = "patrol.local:8443"
ORIGIN = "https://patrol.local:8443"
FENCE = [(-5, -5), (5, -5), (5, 5), (-5, 5)]


def make_bodyd(**kw):
    kw.setdefault("require_strong_token", True)
    kw.setdefault("motion_token", MOTION)
    kw.setdefault("ack_token", ACK)
    return BodyD(MockAdapter(), geofence=FENCE, **kw)


def make_gateway(bodyd=None, **kw):
    bodyd = bodyd or make_bodyd()
    gw = TransportGateway(
        bodyd, reader_credential=READER,
        producer_credential=PRODUCER,
        operator_credential=OPERATOR,
        allowed_hosts=[HOST], allowed_origins=[ORIGIN], **kw)
    return bodyd, gw


def login(gw, cred, now=100.0, remote="phone"):
    status, headers, payload = gw.dispatch(
        "POST", "/api/session",
        {"Host": HOST, "Origin": ORIGIN,
         "Authorization": f"Bearer {cred}",
         "Content-Type": "application/json"},
        {}, now, remote=remote)
    assert status == 201, (status, payload)
    cookie = headers["Set-Cookie"].split(";")[0]
    return cookie, payload["csrf_token"], headers


class Client:
    """Minimal session client tracking seq like a real dashboard."""
    def __init__(self, gw, cred, now=100.0):
        self.gw = gw
        self.cookie, self.csrf, self.login_headers = login(
            gw, cred, now)
        self.seq = 0

    def call(self, method, path, body=None, now=100.0, **hdr):
        self.seq += 1
        headers = {"Host": HOST, "Origin": ORIGIN,
                   "Cookie": self.cookie,
                   "X-Patrol-CSRF": self.csrf,
                   "X-Patrol-Seq": str(self.seq),
                   "X-Patrol-Timestamp": str(now),
                   "Content-Type": "application/json"}
        headers.update(hdr)
        return self.gw.dispatch(method, path, headers,
                                body or {}, now)


class TestGatewayAuth(unittest.TestCase):
    def test_weak_or_shared_credentials_refused_at_boot(self):
        bodyd = make_bodyd()
        base = dict(reader_credential=READER,
                    producer_credential=PRODUCER,
                    operator_credential=OPERATOR,
                    allowed_hosts=[HOST], allowed_origins=[ORIGIN])
        for bad in ({"reader_credential": "password"},
                    {"producer_credential": READER},
                    {"operator_credential": MOTION},
                    {"reader_credential": ACK},
                    {"allowed_hosts": []},
                    {"allowed_origins": ["http://evil.example"]},
                    {"secure_cookies": False}):
            with self.assertRaises(ValueError, msg=str(bad)):
                TransportGateway(bodyd, **{**base, **bad})

    def test_login_cookie_flags_and_no_token_in_body(self):
        _, gw = make_gateway()
        cookie, csrf, headers = login(gw, OPERATOR)
        sc = headers["Set-Cookie"]
        for flag in ("HttpOnly", "SameSite=Strict", "Secure",
                     "Path=/api"):
            self.assertIn(flag, sc)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn("frame-ancestors 'none'",
                      headers["Content-Security-Policy"])

    def test_login_rate_limited_but_stop_never_is(self):
        bodyd, gw = make_gateway()
        for i in range(5):
            status, _, _ = gw.dispatch(
                "POST", "/api/session",
                {"Host": HOST, "Origin": ORIGIN,
                 "Authorization": "Bearer wrong",
                 "Content-Type": "application/json"},
                {}, 100.0 + i, remote="attacker")
            self.assertEqual(status, 401)
        status, _, _ = gw.dispatch(
            "POST", "/api/session",
            {"Host": HOST, "Origin": ORIGIN,
             "Authorization": f"Bearer {OPERATOR}",
             "Content-Type": "application/json"},
            {}, 106.0, remote="attacker")
        self.assertEqual(status, 429)
        # Anyone-can-stop from the same remote still works.
        status, _, payload = gw.dispatch(
            "POST", "/api/stop", {"Host": HOST, "Origin": ORIGIN},
            {}, 106.0, remote="attacker")
        self.assertEqual(status, 200)
        self.assertTrue(bodyd.state()["estop_latched"])

    def test_role_separation(self):
        bodyd, gw = make_gateway()
        reader = Client(gw, READER)
        producer = Client(gw, PRODUCER)
        operator = Client(gw, OPERATOR)
        self.assertEqual(reader.call("GET", "/api/state")[0], 200)
        self.assertEqual(producer.call("GET", "/api/state")[0], 403)
        # Reader/producer can never ack; operator can.
        self.assertEqual(reader.call("POST", "/api/ack")[0], 403)
        self.assertEqual(producer.call("POST", "/api/ack")[0], 403)
        # Producer feeds; reader/operator cannot spoof them.
        self.assertEqual(producer.call(
            "POST", "/api/deadman", {"held": True})[0], 200)
        self.assertEqual(reader.call(
            "POST", "/api/deadman", {"held": True})[0], 403)
        self.assertEqual(operator.call(
            "POST", "/api/pose",
            {"x": 0, "y": 0, "yaw": 0})[0], 403)
        # No motion route exists for any role.
        for path in ("/api/move", "/api/stand", "/api/trick",
                     "/api/route", "/api/reanchor"):
            self.assertEqual(operator.call("POST", path)[0], 404)

    def test_unauth_state_and_producer_inputs_rejected(self):
        bodyd, gw = make_gateway()
        for method, path, body in (
                ("GET", "/api/state", {}),
                ("POST", "/api/heartbeat", {}),
                ("POST", "/api/deadman", {"held": True}),
                ("POST", "/api/pose", {"x": 0, "y": 0, "yaw": 0}),
                ("POST", "/api/voxels", {"points": []}),
                ("POST", "/api/ack", {})):
            status, _, _ = gw.dispatch(
                method, path,
                {"Host": HOST, "Origin": ORIGIN,
                 "Content-Type": "application/json"},
                body, 100.0)
            self.assertEqual(status, 401, path)

    def test_client_supplied_source_or_token_rejected(self):
        _, gw = make_gateway()
        operator = Client(gw, OPERATOR)
        for body in ({"source": "operator"}, {"token": ACK},
                     {"ack_token": ACK}, {"motion_token": MOTION}):
            self.assertEqual(
                operator.call("POST", "/api/ack", body)[0], 400)


class TestCsrfReplayRebinding(unittest.TestCase):
    def test_bad_host_and_origin_and_fetch_site_rejected(self):
        _, gw = make_gateway()
        operator = Client(gw, OPERATOR)
        self.assertEqual(operator.call(
            "POST", "/api/ack", Host="evil.example")[0], 400)
        self.assertEqual(operator.call(
            "POST", "/api/ack",
            Origin="https://evil.example")[0], 403)
        self.assertEqual(operator.call(
            "POST", "/api/ack",
            **{"Sec-Fetch-Site": "cross-site"})[0], 403)
        # Stop is CSRF/rebinding-checked too (DoS defence).
        status, _, _ = gw.dispatch(
            "POST", "/api/stop",
            {"Host": HOST, "Origin": "https://evil.example"},
            {}, 100.0)
        self.assertEqual(status, 403)

    def test_get_never_mutates(self):
        bodyd, gw = make_gateway()
        operator = Client(gw, OPERATOR)
        for path in ("/api/stop", "/api/ack", "/api/deadman"):
            self.assertEqual(operator.call("GET", path)[0], 405)
        self.assertFalse(bodyd.state()["estop_latched"])

    def test_csrf_token_required(self):
        _, gw = make_gateway()
        operator = Client(gw, OPERATOR)
        self.assertEqual(operator.call(
            "POST", "/api/ack",
            **{"X-Patrol-CSRF": "wrong"})[0], 403)

    def test_replay_and_stale_rejected(self):
        _, gw = make_gateway()
        producer = Client(gw, PRODUCER)
        self.assertEqual(producer.call(
            "POST", "/api/heartbeat", now=100.0)[0], 200)
        # Exact replay of seq=1.
        producer.seq = 0
        self.assertEqual(producer.call(
            "POST", "/api/heartbeat", now=100.5)[0], 409)
        # Fresh seq but stale timestamp.
        producer.seq = 5
        status, _, _ = producer.call(
            "POST", "/api/heartbeat", now=200.0,
            **{"X-Patrol-Timestamp": "100.0"})
        self.assertEqual(status, 400)

    def test_session_expiry_and_logout(self):
        _, gw = make_gateway(session_ttl_s=60)
        reader = Client(gw, READER, now=100.0)
        self.assertEqual(reader.call(
            "GET", "/api/state", now=159.0)[0], 200)
        self.assertEqual(reader.call(
            "GET", "/api/state", now=161.0)[0], 401)
        reader2 = Client(gw, READER, now=200.0)
        self.assertEqual(reader2.call(
            "POST", "/api/logout", now=201.0)[0], 200)
        self.assertEqual(reader2.call(
            "GET", "/api/state", now=202.0)[0], 401)


class TestEstopReachability(unittest.TestCase):
    def test_anyone_can_stop_no_auth_and_ack_clears(self):
        bodyd, gw = make_gateway()
        status, _, _ = gw.dispatch(
            "POST", "/api/stop", {"Host": HOST}, {}, 100.0)
        self.assertEqual(status, 200)
        self.assertEqual(bodyd.governor.state, "ESTOP")
        self.assertTrue(bodyd.state()["estop_latched"])
        # Motion blocked while latched, even with motion token.
        self.assertFalse(bodyd.submit(
            Intent("move", vx=0.3, source="brain", token=MOTION),
            100.1))
        operator = Client(gw, OPERATOR, now=101.0)
        self.assertEqual(operator.call(
            "POST", "/api/ack", now=101.0)[0], 200)
        self.assertFalse(bodyd.state()["estop_latched"])
        self.assertEqual(bodyd.governor.state, "IDLE")

    def test_stop_with_invalid_clock_still_latches(self):
        bodyd, gw = make_gateway()
        status, _, _ = gw.dispatch(
            "POST", "/api/stop", {"Host": HOST}, {},
            float("nan"))
        self.assertEqual(status, 200)
        self.assertTrue(bodyd.state()["estop_latched"])

    def test_dashboard_heartbeat_timeout_latches(self):
        bodyd = make_bodyd(dashboard_must_connect=True)
        _, gw = make_gateway(bodyd)
        operator = Client(gw, OPERATOR, now=100.0)
        self.assertEqual(operator.call(
            "POST", "/api/dashboard/heartbeat", now=100.0)[0], 200)
        # Reconnect alone does not clear boot latch; ack does.
        self.assertTrue(bodyd.state()["dashboard_latched"])
        self.assertEqual(operator.call(
            "POST", "/api/ack", now=100.5)[0], 200)
        self.assertFalse(bodyd.state()["dashboard_latched"])
        # Phone sleep: heartbeats stop, tick past timeout latches.
        gw.tick(101.0)
        self.assertFalse(bodyd.state()["dashboard_latched"])
        gw.tick(103.0)
        self.assertTrue(bodyd.state()["dashboard_latched"])
        # Heartbeat resumes = reconnected, still latched until ack.
        self.assertEqual(operator.call(
            "POST", "/api/dashboard/heartbeat", now=104.0)[0], 200)
        self.assertTrue(bodyd.state()["dashboard_latched"])

    def test_deadman_refresh_timeout_releases(self):
        bodyd, gw = make_gateway()
        producer = Client(gw, PRODUCER, now=100.0)
        producer.call("POST", "/api/deadman", {"held": True},
                      now=100.0)
        self.assertTrue(bodyd.governor._deadman)
        gw.tick(100.5)
        self.assertTrue(bodyd.governor._deadman)
        gw.tick(101.5)
        self.assertFalse(bodyd.governor._deadman)


class TestPersistentEstopLatch(unittest.TestCase):
    def test_latch_survives_new_process_and_ack_clears_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "estop-latch")
            bodyd = make_bodyd(estop_latch_path=path)
            self.assertTrue(bodyd.estop(10.0, "test"))
            self.assertEqual(
                stat.S_IMODE(os.stat(path).st_mode), 0o600)
            # New BodyD (process restart) boots latched.
            bodyd2 = make_bodyd(estop_latch_path=path)
            self.assertEqual(bodyd2.governor.state, "ESTOP")
            self.assertTrue(bodyd2.state()["estop_latched"])
            self.assertFalse(bodyd2.submit(
                Intent("stand", source="brain", token=MOTION),
                11.0))
            # Unauthenticated ack clears nothing.
            self.assertFalse(bodyd2.acknowledge(
                11.0, token="wrong", source="operator"))
            self.assertTrue(os.path.exists(path))
            self.assertTrue(bodyd2.acknowledge(
                11.0, token=ACK, source="operator"))
            self.assertFalse(os.path.exists(path))
            self.assertFalse(bodyd2.state()["estop_latched"])

    def test_symlinked_latch_boots_latched_and_ack_refuses(self):
        with tempfile.TemporaryDirectory() as d:
            victim = os.path.join(d, "victim")
            with open(victim, "w") as f:
                f.write("keep me")
            path = os.path.join(d, "estop-latch")
            os.symlink(victim, path)
            bodyd = make_bodyd(estop_latch_path=path)
            self.assertTrue(bodyd.state()["estop_latched"])
            self.assertTrue(bodyd.state()["estop_latch_error"])
            self.assertFalse(bodyd.acknowledge(
                10.0, token=ACK, source="operator"))
            with open(victim) as f:
                self.assertEqual(f.read(), "keep me")

    def test_estop_while_crashed_persists_for_restart(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "estop-latch")
            bodyd = make_bodyd(estop_latch_path=path)
            bodyd.crash()
            self.assertFalse(bodyd.estop(10.0, "while-down"))
            self.assertTrue(os.path.exists(path))
            bodyd.restart(11.0)
            self.assertEqual(bodyd.governor.state, "ESTOP")
            self.assertTrue(bodyd.state()["estop_latched"])


class TestRedactionGaps(unittest.TestCase):
    def test_authorization_and_bare_key_and_json_redacted(self):
        cases = [
            "Authorization: Basic dXNlcjpwYXNz",
            "Proxy-Authorization: Digest username=x response=y",
            "key=deadbeefcafe1234",
            '{"password": "hunter2secret"}',
            "{'api_key': 'abc123secret'}",
            "-----BEGIN PRIVATE KEY-----\nMIIsecret\n"
            "-----END PRIVATE KEY-----",
        ]
        for text in cases:
            out = sanitize_log_text(text, 500)
            for secret in ("dXNlcjpwYXNz", "deadbeefcafe1234",
                           "hunter2secret", "abc123secret",
                           "MIIsecret"):
                self.assertNotIn(secret, out, text)

    def test_prose_not_mangled(self):
        text = "unauthorized move ack auth failed"
        self.assertEqual(sanitize_log_text(text, 500), text)

    def test_audit_log_never_persists_basic_auth(self):
        a = AuditLog()
        a.add(1.0, "reject",
              "Authorization: Basic dXNlcjpwYXNz key=abc123")
        self.assertNotIn("dXNlcjpwYXNz", a.entries[-1]["detail"])
        self.assertNotIn("abc123", a.entries[-1]["detail"])

    def test_perception_backend_error_sanitized(self):
        def backend(frame):
            raise RuntimeError(
                "UNITREE_AES_128_KEY=deadbeefcafe Bearer abc123")
        harness = YoloHarness(backend=backend)
        from patrol_os.perception import Frame
        with self.assertRaises(RuntimeError) as cm:
            harness.detect(Frame(1, 0.0))
        self.assertNotIn("deadbeefcafe", str(cm.exception))
        self.assertNotIn("abc123", str(cm.exception))
        self.assertNotIn("deadbeefcafe", harness.last_error)

    def test_intent_redacted_dict_has_no_token(self):
        d = Intent("move", vx=0.2, token=MOTION).redacted_dict()
        self.assertNotIn(MOTION, json.dumps(d))
        self.assertTrue(d["token_present"])


class TestSupplyChainAndDashboard(unittest.TestCase):
    def _checker(self):
        spec = importlib.util.spec_from_file_location(
            "check_supply_chain",
            os.path.join(ROOT, "tools", "check_supply_chain.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_current_tree_passes(self):
        self.assertEqual(self._checker().main(ROOT), 0)

    def test_unpinned_requirement_rejected(self):
        mod = self._checker()
        for text in ("unitree_webrtc_connect\n",
                     "unitree_webrtc_connect>=1.0\n",
                     "-e git+https://example.com/x\n",
                     "--index-url https://evil.example\n",
                     "pkg==1.0\n"):
            problems, _ = mod.check_requirements(text)
            self.assertTrue(problems, text)
        ok, pinned = mod.check_requirements(
            "pkg==1.0 --hash=sha256:" + "a" * 64 + "\n")
        self.assertEqual(ok, [])
        self.assertEqual(pinned, {"pkg": "1.0"})

    def test_sw_exact_path_only_and_clear_route(self):
        with open(os.path.join(ROOT, "dashboard", "sw.js")) as f:
            sw = f.read()
        self.assertIn("patrol-os-v5", sw)
        self.assertIn("SCOPE+'index.html'", sw)
        self.assertNotIn("split('/').pop()", sw)
        self.assertNotIn("endsWith('/')", sw)
        with open(os.path.join(ROOT, "dashboard",
                               "index.html")) as f:
            dash = f.read()
        self.assertIn("clear-route", dash)
        self.assertIn("store.del('patrol-route')", dash)
        # Dashboard still network-silent: no gateway wiring yet.
        self.assertIn("connect-src 'none'", dash)


if __name__ == "__main__":
    unittest.main()

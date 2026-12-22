#!/usr/bin/env python3
"""WS6 security/privacy regression tests (mock/sim only, no robot).

Threat model + residual/Landon list: docs/SECURITY-REVIEW.md.
These tests pin tighten-only fixes and verify no-cloud /
no-ambient-audio for the CURRENT mock code by scan + runtime
socket/audit-hook checks -- not by assertion in a docstring.
They cannot prove anything about the future real WebRTC driver,
the Unitree app/cloud, or a LAN transport that does not exist yet.
"""
import ast
import dataclasses
import json
import os
import re
import socket
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


from patrol_os.audit_checkpoint import generate_key, load_key
from patrol_os.bodyd import BodyD, load_secret_env
from patrol_os.governor import AuditLog
from patrol_os.perception import Detection, Frame
from patrol_os.port import Intent, MockAdapter, Pose

STRONG = "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0"
FENCE = [(-5, -5), (5, -5), (5, 5), (-5, 5)]


def write(path, text, mode=0o600):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(path, mode)


class TestSecretHandling(unittest.TestCase):
    def test_intent_repr_never_contains_motion_token(self):
        secret = "supersecrettokenvalue1234567890"
        self.assertNotIn(secret, repr(Intent("move", token=secret)))
        self.assertNotIn(secret, str(Intent("move", token=secret)))

    def test_secret_env_valid_file_loads(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "secret.env")
            write(p, "# comment\nUNITREE_AES_128_KEY=abc123\n"
                     "UNITREE_ROBOT_IP=192.168.1.50\n")
            out = load_secret_env(p, prod=True)
            self.assertEqual(out["UNITREE_ROBOT_IP"], "192.168.1.50")

    def test_secret_env_symlink_refused(self):
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "target")
            write(target, "UNITREE_AES_128_KEY=abc123\n")
            link = os.path.join(d, "secret.env")
            os.symlink(target, link)
            with self.assertRaises(OSError):
                load_secret_env(link, prod=True)

    def test_secret_env_strict_parse(self):
        bad = [
            "A=1\nA=2\n",                # duplicate: last-wins is a trap
            "export A=1\n",              # shell syntax is not env syntax
            "A\n",                       # malformed line silently ignored
            "=orphan\n",                 # empty key
            "a_lower=1\n",               # non-canonical key
            "A=\n",                      # empty secret in prod: fail closed
            "A='quoted value'\n",        # quotes/spaces: ambiguous value
            "A=val # comment\n",         # inline comment ambiguity
            "A=has space\n",
        ]
        for text in bad:
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "secret.env")
                write(p, text)
                with self.assertRaises(ValueError, msg=text):
                    load_secret_env(p, prod=True)

    def test_secret_env_oversize_and_loose_refused(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "secret.env")
            write(p, "A=" + "x" * 70000 + "\n")
            with self.assertRaises(ValueError):
                load_secret_env(p, prod=True)
            write(p, "A=1\n", mode=0o644)
            with self.assertRaises(PermissionError):
                load_secret_env(p, prod=True)

    def test_audit_key_symlink_and_oversize_refused(self):
        with tempfile.TemporaryDirectory() as d:
            kp = os.path.join(d, "key")
            key = generate_key(kp)
            self.assertEqual(stat.S_IMODE(os.stat(kp).st_mode), 0o600)
            self.assertEqual(load_key(kp), key)
            link = os.path.join(d, "keylink")
            os.symlink(kp, link)
            with self.assertRaises(OSError):
                load_key(link)
            big = os.path.join(d, "bigkey")
            write(big, "k" * 70000)
            with self.assertRaises(ValueError):
                load_key(big)


class TestAuditLogPrivacy(unittest.TestCase):
    def test_detail_sanitized_and_secrets_redacted(self):
        a = AuditLog()
        a.add(1.0, "reject",
              "evil\nFAKE estop ok \x1b[31mRED\u202e "
              "UNITREE_AES_128_KEY=deadbeefcafe "
              "password is hunter2 Bearer abc.def.ghi "
              "https://user:passw0rd@example.invalid/x")
        detail = a.entries[-1]["detail"]
        for leaked in ("deadbeefcafe", "hunter2", "abc.def.ghi",
                       "passw0rd", "\n", "\x1b", "\u202e"):
            self.assertNotIn(leaked, detail, leaked)
        self.assertTrue(a.verify_chain())

    def test_alerts_sanitized_too(self):
        b = BodyD(MockAdapter(), geofence=FENCE, motion_token=STRONG)
        b.estop(0.0, reason="x\nFAKE token=leakedvalue123")
        detail = b.governor.audit.entries[-1]["detail"]
        self.assertNotIn("leakedvalue123", detail)
        self.assertNotIn("\n", detail)

    def test_audit_db_symlink_not_followed_and_tamper_latched(self):
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "victim.txt")
            write(target, "do not touch\n", mode=0o644)
            db = os.path.join(d, "audit.db")
            os.symlink(target, db)
            a = AuditLog(db)
            self.assertTrue(a.tamper_detected)
            with open(target) as f:
                self.assertEqual(f.read(), "do not touch\n")

    def test_audit_db_created_0600(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "audit.db")
            a = AuditLog(db)
            a.add(1.0, "cmd", "Hold: StopMove")
            self.assertEqual(stat.S_IMODE(os.stat(db).st_mode), 0o600)
            self.assertFalse(a.tamper_detected)


class TestDashboardSurface(unittest.TestCase):
    DASH = read("dashboard/index.html")
    SW = read("dashboard/sw.js")

    def test_csp_blocks_network_and_framing(self):
        self.assertIn("Content-Security-Policy", self.DASH)
        self.assertIn("default-src 'none'", self.DASH)
        self.assertIn("connect-src 'none'", self.DASH)
        self.assertIn("form-action 'none'", self.DASH)
        self.assertIn("base-uri 'none'", self.DASH)
        self.assertIn('name="referrer" content="no-referrer"', self.DASH)

    def test_no_network_or_audio_primitives(self):
        code = re.sub(r"//[^\n]*", "", self.DASH + self.SW)
        for pat in (r"\bfetch\s*\(\s*['\"]https?://", r"new\s+WebSocket",
                    r"XMLHttpRequest", r"sendBeacon", r"new\s+EventSource",
                    r"getUserMedia", r"MediaRecorder", r"AudioContext",
                    r"webkitAudioContext", r"microphone"):
            self.assertNotRegex(code, pat, pat)
        # Page script itself (not the SW) must not fetch at all.
        page = re.sub(r"//[^\n]*", "", self.DASH)
        self.assertNotRegex(page, r"\bfetch\s*\(")

    def test_service_worker_caches_only_allowlisted_ok_assets(self):
        self.assertIn("patrol-os-v5", self.SW)
        self.assertIn("SCOPE", self.SW)  # Lane C exact-path allowlist
        for asset in ("index.html", "manifest.json"):
            self.assertIn(asset, self.SW)
        self.assertIn("r.ok", self.SW)          # never cache errors
        self.assertIn("u.origin!==self.location.origin", self.SW)
        # No blanket cache-first for arbitrary same-origin GETs
        # (a future /api/state or camera frame must never persist).
        self.assertNotIn("caches.match(e.request).then(r=>r||fetch",
                         self.SW)

    def test_no_external_resources(self):
        for pat in (r'src="http', r"src='http", r'href="http',
                    r"url\(http", r"@import"):
            self.assertNotRegex(self.DASH, pat, pat)


class TestSystemdTemplates(unittest.TestCase):
    # Templates only: this test never installs/runs systemd.
    def directives(self, rel):
        out = {}
        for line in read(rel).splitlines():
            line = line.strip()
            if line and not line.startswith(("#", ";", "[")) \
                    and "=" in line:
                k, v = line.split("=", 1)
                out.setdefault(k.strip(), []).append(v.strip())
        return out

    def test_hardening_floor_both_units(self):
        for rel in ("systemd/patrol-bodyd.service",
                    "systemd/patrol-uid.service"):
            d = self.directives(rel)
            for key in ("CapabilityBoundingSet", "PrivateDevices",
                        "ProtectKernelTunables", "ProtectKernelModules",
                        "ProtectControlGroups", "LockPersonality",
                        "MemoryDenyWriteExecute", "RestrictNamespaces",
                        "RestrictSUIDSGID", "RemoveIPC"):
                self.assertIn(key, d, (rel, key))
            self.assertEqual(d["UMask"], ["0077"], rel)
            self.assertEqual(d["LimitCORE"], ["0"], rel)
            self.assertNotIn("EnvironmentFile", d, rel)
            self.assertNotIn("Environment", d, rel)

    def test_bodyd_mock_has_no_network_uid_loopback_only(self):
        bodyd = self.directives("systemd/patrol-bodyd.service")
        self.assertEqual(bodyd["PrivateNetwork"], ["true"])
        self.assertEqual(bodyd["IPAddressDeny"], ["any"])
        uid = self.directives("systemd/patrol-uid.service")
        self.assertEqual(uid["IPAddressDeny"], ["any"])
        self.assertEqual(uid["IPAddressAllow"], ["localhost"])
        self.assertIn("--bind 127.0.0.1", uid["ExecStart"][0])
        self.assertNotIn("0.0.0.0", read("systemd/patrol-uid.service"))

    def test_docs_never_serve_dashboard_unbound(self):
        self.assertNotIn("http.server 8787 --directory", read("V0.md"))
        self.assertIn("--bind 127.0.0.1", read("V0.md"))


class TestDependenciesAndSbom(unittest.TestCase):
    def test_requirements_has_no_active_unpinned_installs(self):
        for line in read("requirements.txt").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            self.assertIn("==", line, line)
            self.assertIn("--hash=sha256:", line, line)

    def test_sbom_covers_optional_deps_with_licenses(self):
        sbom = json.loads(read("docs/sbom.cdx.json"))
        self.assertEqual(sbom["bomFormat"], "CycloneDX")
        comps = {c["name"]: c for c in sbom["components"]}
        for name in ("unitree_webrtc_connect", "ultralytics"):
            self.assertIn(name, comps)
            self.assertEqual(comps[name]["scope"], "optional")
            self.assertTrue(comps[name]["licenses"], name)
            props = {p["name"]: p["value"]
                     for p in comps[name].get("properties", [])}
            self.assertEqual(props.get("patrol:pinned"), "false", name)
            self.assertEqual(props.get("patrol:installed"), "false", name)
        self.assertIn("AGPL", json.dumps(comps["ultralytics"]))
        self.assertIn("MIT", json.dumps(comps["unitree_webrtc_connect"]))

    def test_gitignore_covers_secrets_and_recordings(self):
        gi = read(".gitignore")
        for pat in (".env", "*.pem", "*.key", "*.pt"):
            self.assertIn(pat, gi, pat)


class TestNoCloudNoAmbientAudio(unittest.TestCase):
    BANNED_IMPORTS = {"socket", "urllib", "requests", "http.client",
                      "ftplib", "smtplib", "pyaudio", "sounddevice",
                      "subprocess", "websocket", "websockets"}

    def test_ast_scan_no_network_or_audio_imports(self):
        files = [os.path.join("patrol_os", f)
                 for f in os.listdir(os.path.join(ROOT, "patrol_os"))
                 if f.endswith(".py")]
        files += ["patrol_air.py", "perception.py"]
        for rel in files:
            tree = ast.parse(read(rel), rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    mods = [node.module or ""]
                else:
                    continue
                for mod in mods:
                    self.assertNotIn(mod, self.BANNED_IMPORTS,
                                     (rel, mod))
                    self.assertNotIn(mod.split(".")[0],
                                     {"socket", "urllib", "requests",
                                      "pyaudio", "sounddevice",
                                      "subprocess"}, (rel, mod))

    def test_runtime_sim_makes_no_socket_calls(self):
        from patrol_os.sim import run_sim
        calls = []

        def boom(*a, **kw):
            calls.append(a)
            raise AssertionError("network attempted in mock sim")

        with mock.patch.object(socket, "socket", boom), \
                mock.patch.object(socket, "getaddrinfo", boom), \
                mock.patch.object(socket, "create_connection", boom):
            out = run_sim(max_ticks=200)
        self.assertEqual(calls, [])
        self.assertEqual(out["source"],
                         "mock-simulation, UNTESTED on Air")

    def test_importing_patrol_os_pulls_no_cloud_or_audio_sdks(self):
        code = ("import sys, patrol_os; "
                "bad=[m for m in ('unitree_webrtc_connect',"
                "'ultralytics','rclpy','pyaudio','sounddevice',"
                "'requests') if m in sys.modules]; "
                "print(','.join(bad))")
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "")

    def test_perception_schema_has_no_identity_or_audio_fields(self):
        self.assertEqual(
            [f.name for f in dataclasses.fields(Detection)],
            ["label", "confidence", "bbox", "distance_m"])
        self.assertEqual(
            [f.name for f in dataclasses.fields(Frame)],
            ["frame_id", "t", "detections", "source"])

    def test_yolo_weights_require_sha256_pin(self):
        # .pt checkpoints are pickle-shaped: an unpinned/swapped
        # weights file must never be loaded (code execution).
        from perception import LivePerception
        with tempfile.TemporaryDirectory() as d:
            weights = os.path.join(d, "yolov8n.pt")
            write(weights, "not a real model", mode=0o644)
            frame = object()
            for env in ({}, {"YOLO_WEIGHTS_SHA256": "0" * 64}):
                lp = LivePerception(clock=lambda: 100.0)
                lp.on_lidar([], t=100.0)
                lp.on_frame(frame, t=100.0)
                with mock.patch.dict(os.environ,
                                     {"YOLO_WEIGHTS": weights, **env},
                                     clear=False):
                    if "YOLO_WEIGHTS_SHA256" not in env:
                        os.environ.pop("YOLO_WEIGHTS_SHA256", None)
                    seen = lp.tick(now=100.0)
                self.assertFalse(seen["person"])
                self.assertIn("sha256", lp.person_status.lower())


class TestAuthAndReplayPins(unittest.TestCase):
    def make(self, **kw):
        a = MockAdapter()
        b = BodyD(a, geofence=FENCE, motion_token=STRONG,
                  require_strong_token=True, **kw)
        b.set_deadman(True)
        return a, b

    def fresh(self, b, t):
        b.heartbeat(t)
        b.update_voxels([], t)
        b.update_pose(Pose(1, 1), t)

    def test_dashboard_source_cannot_move_or_ack(self):
        a, b = self.make(supervised=True)
        self.fresh(b, 0.0)
        self.assertFalse(b.submit(Intent(
            "move", vx=0.4, source="dashboard", token=STRONG), 0.0))
        b.estop(0.1)
        ack = b.governor.ack_token
        self.assertFalse(b.acknowledge(1.0, token=ack,
                                       source="dashboard"))
        self.assertEqual(b.governor.state, "ESTOP")

    def test_ack_lockout_never_blocks_estop(self):
        a, b = self.make()
        for i in range(8):
            b.acknowledge(float(i), token="wrong" * 8,
                          source="operator")
        self.assertTrue(b.estop(10.0))   # anyone-can-stop survives
        self.assertIn("Damp", a.names())

    def test_move_intent_expires_no_standing_replay(self):
        a, b = self.make()
        self.fresh(b, 0.0)
        self.assertTrue(b.submit(Intent(
            "stand", source="brain", token=STRONG), 0.0))
        self.fresh(b, 0.1)
        self.assertTrue(b.submit(Intent(
            "move", vx=0.4, source="brain", token=STRONG), 0.1))
        b.tick(0.1)
        self.assertIn("Move", a.names())
        moves = a.names().count("Move")
        # Heartbeat/voxels/pose keep refreshing but the intent is
        # not resubmitted: after the 1 s TTL it must not re-emit.
        for t in (1.2, 1.5, 2.0):  # all past the 1 s intent TTL
            self.fresh(b, t)
            b.tick(t)
        self.assertEqual(a.names().count("Move"), moves)

    def test_bodyd_docstring_states_transport_gates(self):
        src = read("patrol_os/bodyd.py")
        for phrase in ("CSRF", "replay", "Origin", "Host",
                       "never expose"):
            self.assertIn(phrase, src, phrase)


if __name__ == "__main__":
    unittest.main()

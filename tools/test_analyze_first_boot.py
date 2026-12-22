#!/usr/bin/env python3
"""Tests for schema v1 + tools/analyze_first_boot.py (WS3 ingest).

All fixtures SYNTHETIC. Run from repo root:
python3 -m unittest discover -s tools -p 'test_*.py'"""
import hashlib, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
import analyze_first_boot as az
import first_boot as fb
import first_boot_schema as schema

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "fixtures")
GOOD = os.path.join(FIX, "first_boot_synthetic_good.jsonl")
THIN = os.path.join(FIX, "first_boot_synthetic_thin.jsonl")
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(path):
    entries, problems, _ = az.load_log(path)
    return entries, problems, az.analyze(entries, problems)


class Schema(unittest.TestCase):
    def test_fixtures_valid_and_labelled_synthetic(self):
        for path in (GOOD, THIN):
            entries, problems, a = load(path)
            self.assertEqual(problems, [], path)
            self.assertTrue(a["synthetic"])
            for e in entries:
                self.assertTrue(e["record"]["synthetic"])
                self.assertIs(e["record"]["motion_sent"], False)
                self.assertRegex(e["record"]["serial_hash"],
                                 r"^sha256:[0-9a-f]{16}$")
            raw = open(path).read()
            self.assertNotIn("SYNTHETIC-SERIAL-0000", raw)

    def test_mock_records_schema_valid_synthetic_no_measurements(self):
        ok, recs = fb.run_mock(serial="RAW-SERIAL-XYZ")
        self.assertTrue(ok)
        for r in recs:
            self.assertEqual(schema.validate_record(r), [])
            self.assertTrue(r["synthetic"])
            self.assertEqual(r["measurements"], {})
            self.assertIsNone(r["observed_ip"])  # never invented
        self.assertNotIn("RAW-SERIAL-XYZ", json.dumps(recs))
        self.assertEqual(recs[0]["serial_hash"],
                         schema.hash_serial("RAW-SERIAL-XYZ"))

    def test_write_log_refuses_secret_keys_and_scrubs_notes(self):
        ok, recs = fb.run_mock()
        recs[0]["note"] = "password=hunter2 aes_key=" + "ab" * 20
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.jsonl")
            schema.write_log(recs, path)
            raw = open(path).read()
            self.assertNotIn("hunter2", raw)
            self.assertIn("<redacted>", raw)
            recs[0]["aes_key"] = "whatever"
            with self.assertRaises(ValueError):
                schema.write_log(recs, path)
            del recs[0]["aes_key"]
            recs[0]["serial"] = "RAW"
            with self.assertRaises(ValueError):
                schema.write_log(recs, path)

    def test_guided_typed_measurements_and_sections(self):
        answers = []
        vals = {
            "T0": ["1.1.15", "true", "true", "true"],
            "T1": ["true", "true", "true", "true"],
            "T2": ["ap", "192.168.12.1", "3.5", "false"],
            "T3": ["10", "87", "balance", "0"],
            "T4": ["1280", "720", "15", "240"],
            "T5": ["7", "8200", "true", "0.25", "0.9", "2.0",
                   "0.02", "true", "1.02", "1.0", "0.08", "3",
                   "measured"],
        }
        for step in fb.STEPS[:6]:
            answers += ["pass", "note"] + vals[step.id]
        answers += ["blocked", "Gate A"]
        it = iter(answers)
        ok, recs = fb.run_guided(input_fn=lambda _p: next(it),
                                 serial="RAW-SERIAL-XYZ",
                                 driver_version="drv1")
        self.assertFalse(ok)  # T6 blocked stops sequence
        self.assertEqual([r["step"] for r in recs],
                         [f"T{i}" for i in range(7)])
        for r in recs:
            self.assertEqual(schema.validate_record(r), [], r["step"])
            self.assertFalse(r["synthetic"])
        t5 = recs[5]
        self.assertEqual(t5["firmware"], "1.1.15")
        self.assertEqual(t5["observed_ip"], "192.168.12.1")
        self.assertEqual(t5["handshake"]["path"], "ap")
        self.assertEqual(t5["handshake"]["aes_path"],
                         "aes_key_stored_0600")
        self.assertEqual(t5["camera"]["width"], 1280)
        self.assertEqual(t5["camera"]["fps_measured"], 15)
        self.assertEqual(t5["voxel"]["rate_hz"], 7)
        self.assertEqual(t5["voxel"]["appearance_p95_s"], 0.25)
        self.assertEqual(t5["pose"]["topics"],
                         ["rt/utlidar/robot_pose"])
        self.assertIs(t5["measurements"]["pose_continuity_ok"], True)
        self.assertNotIn("RAW-SERIAL-XYZ", json.dumps(recs))


class Analyzer(unittest.TestCase):
    def test_good_fixture_measurements(self):
        entries, problems, a = load(GOOD)
        self.assertAlmostEqual(a["voxel"]["rate_hz"], 7.0, places=1)
        self.assertAlmostEqual(a["camera"]["fps_measured"], 15.0,
                               places=1)
        self.assertEqual((a["camera"]["width"], a["camera"]["height"]),
                         (1280, 720))
        self.assertIsNotNone(a["topics"]["rt/utlidar/voxel_map"]
                             ["jitter_ms"])
        self.assertGreater(a["pose_samples"]["max_displacement_m"], 0)
        self.assertLess(a["pose_samples"]["max_displacement_m"], 0.10)
        self.assertIn("MARGIN HOLDS", a["verdict"])
        # measured 0.25 < assumed 0.30: placeholder kept, delta 0
        self.assertEqual(a["effective_sensor_s"], 0.30)
        self.assertAlmostEqual(a["margins"][-1]["assumed_m"], 0.966,
                               places=3)
        self.assertAlmostEqual(a["margins"][-1]["delta_m"], 0.0)

    def test_thin_fixture_too_thin(self):
        entries, problems, a = load(THIN)
        self.assertIn("TOO THIN", a["verdict"])
        self.assertAlmostEqual(a["voxel"]["rate_hz"], 2.0, places=1)
        self.assertEqual(a["effective_sensor_s"], 1.4)
        # 0.30 + 0.6*(1.4+0.21) + 0.36/1.0 = 1.626; delta 0.660
        self.assertAlmostEqual(a["margins"][-1]["measured_m"], 1.626,
                               places=3)
        self.assertAlmostEqual(a["margins"][-1]["delta_m"], 0.660,
                               places=3)

    def test_synthetic_never_promotes_claims(self):
        entries, problems, a = load(GOOD)
        props = az.claims_proposals(entries, a)
        self.assertTrue(all(not p["eligible"] for p in props))
        self.assertTrue(any(p["line"] for p in props))  # would cite
        diff = az.render_claims_diff(props, a, "good.jsonl")
        self.assertIn("SYNTHETIC", diff)
        self.assertIn("No CLAIMED -> PROVEN moves are eligible", diff)

    def test_real_log_proposals_cite_lines(self):
        # Same shape, relabelled non-synthetic in a temp copy:
        # proposals become eligible ONLY with cited lines.
        recs = [json.loads(l) for l in open(GOOD)]
        for r in recs:
            r["synthetic"] = False
            r["source"] = "capture"
            r["firmware"] = "1.1.15"
            if r.get("measurements", {}).get("firmware"):
                r["measurements"]["firmware"] = "1.1.15"
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "real.jsonl")
            schema.write_log(recs, path)
            entries, problems, a = load(path)
            self.assertEqual(problems, [])
            props = az.claims_proposals(entries, a)
            eligible = [p for p in props if p["eligible"]]
            self.assertGreaterEqual(len(eligible), 5)
            for p in eligible:
                self.assertIsInstance(p["line"], int)
            diff = az.render_claims_diff(props, a, "real.jsonl")
            self.assertIn("line", diff)
            self.assertIn("DO NOT AUTO-APPLY", diff)

    def test_mock_log_insufficient_data(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "mock.jsonl")
            fb.run_mock(log_path=path)
            entries, problems, a = load(path)
            self.assertIn("INSUFFICIENT DATA", a["verdict"])
            self.assertIsNone(a["measured_sensor_s"])

    def test_secret_in_log_fails_and_is_never_quoted(self):
        recs = [json.loads(l) for l in open(GOOD)][:3]
        recs[0]["password"] = "hunter2-secret-value"
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "bad.jsonl")
            with open(path, "w") as f:
                for r in recs:
                    f.write(json.dumps(r) + "\n")
                f.write("{not json\n")
            entries, problems, a = load(path)
            self.assertTrue(problems)
            self.assertIn("LOG INVALID", a["verdict"])
            report = az.render_report(a, az.claims_proposals(entries, a),
                                      "bad.jsonl", "0" * 64)
            self.assertNotIn("hunter2-secret-value", report)
            self.assertIn("forbidden", report)

    def test_cli_writes_report_and_diff_never_claims(self):
        claims = os.path.join(REPO, "docs", "CLAIMS.md")
        before = hashlib.sha256(open(claims, "rb").read()).hexdigest()
        with tempfile.TemporaryDirectory() as d:
            report = os.path.join(d, "r.md")
            diff = os.path.join(d, "c.diff")
            replay = os.path.join(d, "replay.jsonl")
            rc = az.main([GOOD, "--report", report,
                          "--claims-diff", diff,
                          "--replay-out", replay])
            self.assertEqual(rc, 0)
            self.assertIn("SYNTHETIC", open(report).read())
            self.assertIn("DO NOT AUTO-APPLY", open(diff).read())
            events = [json.loads(l) for l in open(replay)]
            self.assertTrue(events)
            self.assertTrue(all(e["_synthetic"] for e in events))
            # replay path feeds the real ReplayAdapter
            from patrol_os.port import ReplayAdapter
            adapter = ReplayAdapter(replay)
            adapter.advance(10.0)
            self.assertEqual(adapter.state().source, "replay")
            self.assertGreater(adapter.state().pose.x, 0)
            # refusing to write CLAIMS.md itself
            self.assertEqual(az.main([GOOD, "--report", claims]), 2)
            self.assertEqual(az.main([GOOD, "--claims-diff",
                                      claims]), 2)
        after = hashlib.sha256(open(claims, "rb").read()).hexdigest()
        self.assertEqual(before, after)

    def test_stop_distance_matches_gate_defaults(self):
        from patrol_os.obstacle import ObstacleGate
        gate = ObstacleGate()
        self.assertAlmostEqual(
            az.stop_distance(0.6, az.ASSUMED["sensor_latency_s"]),
            gate.stop_distance(0.6), places=9)


if __name__ == "__main__":
    unittest.main()


def _real_recs():
    recs = [json.loads(l) for l in open(GOOD)]
    for r in recs:
        r["synthetic"] = False
        r["source"] = "capture"
        r["firmware"] = "1.1.15"
        if r.get("measurements", {}).get("firmware"):
            r["measurements"]["firmware"] = "1.1.15"
    return recs


def _analyze_recs(recs):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "log.jsonl")
        with open(path, "w") as f:
            for r in recs:
                f.write(json.dumps(r) + "\n")
        entries, problems, _ = az.load_log(path)
    return entries, problems, az.analyze(entries, problems)


class ReviewerDayOne(unittest.TestCase):
    def test_forbidden_key_components_refused(self):
        ok, recs = fb.run_mock()
        for key in ("unitree_aes_128_key", "my_password_value",
                    "apiKey", "authTokenValue", "x_api_key"):
            recs[0]["measurements"] = {key: "whatever"}
            errs = schema.validate_record(recs[0])
            self.assertTrue(any("forbidden" in e for e in errs),
                            key)
            self.assertNotIn("whatever", " ".join(errs))
        # legitimate component keys stay valid
        recs[0]["measurements"] = {}
        self.assertEqual(schema.validate_record(recs[0]), [])

    def test_validation_messages_field_names_only(self):
        recs = _real_recs()[:2]
        recs[0]["record_type"] = "password is hunter2"
        recs[0]["measurements"] = {"password_is_hunter2": "x"}
        entries, problems, a = _analyze_recs(recs)
        joined = " ".join(p["message"] for p in problems)
        self.assertNotIn("hunter2", joined)
        report = az.render_report(
            a, az.claims_proposals(entries, a),
            "password is hunter2.jsonl", "0" * 64)
        self.assertNotIn("hunter2", report)

    def test_analyzer_scrubs_all_rendered_strings(self):
        recs = _real_recs()
        recs[0]["firmware"] = "password is hunter2"
        recs[0]["errors"] = [{"step": "T0", "code": "x",
                              "message": "UNITREE_AES_128_KEY=abc123"}]
        for r in recs:
            if r["record_type"] == "sample":
                r["topic"] = "password is hunter2"
                break
        entries, problems, a = _analyze_recs(recs)
        props = az.claims_proposals(entries, a)
        report = az.render_report(a, props, "log.jsonl", "0" * 64)
        diff = az.render_claims_diff(props, a, "log.jsonl")
        replay = json.dumps(az.replay_events(entries))
        for text in (report, diff, replay):
            self.assertNotIn("hunter2", text)
            self.assertNotIn("abc123", text)
        self.assertIn("cannot prove the log is untampered", report)
        self.assertIn("cannot prove the log is untampered", diff)

    def test_eligibility_single_session_firmware_serial(self):
        for field, value in (
                ("session_id", "other-session"),
                ("firmware", "1.1.16"),
                ("serial_hash", "sha256:0000000000000000")):
            recs = _real_recs()
            recs[-1][field] = value  # splice one foreign record in
            entries, problems, a = _analyze_recs(recs)
            self.assertTrue(a["eligibility_blockers"], field)
            props = az.claims_proposals(entries, a)
            self.assertTrue(all(not p["eligible"] for p in props),
                            field)

    def test_eligibility_step_order_dups_and_pass(self):
        # duplicate conflicting T2 (fail after pass)
        recs = _real_recs()
        dup = json.loads(json.dumps(recs[2]))
        dup["result"] = "fail"
        entries, problems, a = _analyze_recs(recs[:3] + [dup]
                                             + recs[3:])
        self.assertTrue(any("duplicate" in b for b in
                            a["eligibility_blockers"]))
        self.assertTrue(all(not p["eligible"] for p in
                            az.claims_proposals(entries, a)))
        # T5 before T2: out of order
        recs = _real_recs()
        steps = recs[:7]
        reordered = [steps[0], steps[1], steps[5], steps[2],
                     steps[3], steps[4], steps[6]] + recs[7:]
        entries, problems, a = _analyze_recs(reordered)
        self.assertTrue(any("out of" in b for b in
                            a["eligibility_blockers"]))
        # T3 blocked: T0-T5 not all pass
        recs = _real_recs()
        recs[3]["result"] = "blocked"
        entries, problems, a = _analyze_recs(recs)
        self.assertTrue(any("T3 did not pass" in b for b in
                            a["eligibility_blockers"]))
        self.assertTrue(all(not p["eligible"] for p in
                            az.claims_proposals(entries, a)))

    def test_eligibility_numeric_ranges(self):
        recs = _real_recs()
        recs[3]["measurements"]["battery_pct"] = 150
        entries, problems, a = _analyze_recs(recs)
        self.assertTrue(problems)
        self.assertTrue(all(not p["eligible"] for p in
                            az.claims_proposals(entries, a)))
        recs = _real_recs()
        recs[5]["voxel"]["appearance_p95_s"] = -1
        entries, problems, a = _analyze_recs(recs)
        self.assertTrue(problems)
        self.assertTrue(a["eligibility_blockers"])

    def test_hardlink_output_refusals(self):
        claims = os.path.join(REPO, "docs", "CLAIMS.md")
        before = hashlib.sha256(open(claims, "rb").read()).hexdigest()
        # dir=REPO: hardlinks need the same filesystem as CLAIMS
        with tempfile.TemporaryDirectory(dir=REPO) as d:
            report = os.path.join(d, "r.md")
            diff = os.path.join(d, "c.diff")
            # hardlink to CLAIMS.md as the report path
            link = os.path.join(d, "claims-link.md")
            try:
                os.link(claims, link)
            except OSError:
                self.skipTest("hardlinks unavailable")
            self.assertEqual(
                az.main([GOOD, "--report", link,
                         "--claims-diff", diff]), 2)
            # hardlink to the input log as the diff path
            inlink = os.path.join(d, "input-link.diff")
            os.link(GOOD, inlink)
            self.assertEqual(
                az.main([GOOD, "--report", report,
                         "--claims-diff", inlink]), 2)
            # outputs aliasing each other
            self.assertEqual(
                az.main([GOOD, "--report", report,
                         "--claims-diff", report]), 2)
            # replay aliasing the input
            self.assertEqual(
                az.main([GOOD, "--report", report,
                         "--claims-diff", diff,
                         "--replay-out", GOOD]), 2)
        after = hashlib.sha256(open(claims, "rb").read()).hexdigest()
        self.assertEqual(before, after)

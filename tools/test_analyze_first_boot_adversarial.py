#!/usr/bin/env python3
"""Adversarial regression tests for the first-boot analyzer +
schema (lane D hardening). ALL fixtures SYNTHETIC: the good/thin
synthetic logs, relabelled in-memory copies, and hand-crafted
malformed lines. No robot, no real serial/secret anywhere --
every "secret" below is a made-up canary string.

Run from repo root:
python3 -m unittest discover -s tools -p 'test_*.py'"""
import copy, hashlib, json, os, sys, tempfile, time, unittest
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
CANARY = "canary-secret-value-123"


def real_recs(path=GOOD):
    """Synthetic fixture relabelled as a capture log, in memory
    only, to exercise eligibility gates. Still synthetic data."""
    with open(path) as f:
        recs = [json.loads(l) for l in f]
    for r in recs:
        r["synthetic"] = False
        r["source"] = "capture"
        r["firmware"] = "1.1.15"
        if r.get("measurements", {}).get("firmware"):
            r["measurements"]["firmware"] = "1.1.15"
    return recs


def analyze_recs(recs):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "log.jsonl")
        with open(path, "w") as f:
            for r in recs:
                f.write(json.dumps(r) + "\n")
        entries, problems, _ = az.load_log(path)
    a = az.analyze(entries, problems)
    return entries, problems, a, az.claims_proposals(entries, a)


def eligible_claims(props):
    return [p["claim"] for p in props if p["eligible"]]


def load_raw(text_bytes):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "log.jsonl")
        with open(path, "wb") as f:
            f.write(text_bytes)
        return az.load_log(path)


class ScrubBypasses(unittest.TestCase):
    def test_secret_forms_never_survive_scrub(self):
        forms = [
            f'{{"password": "{CANARY}"}}',
            f"'api_key'='{CANARY}'",
            f"Authorization: Token {CANARY}",
            f"Authorization: {CANARY}",
            f"https://{CANARY}@example.invalid/x",
            f"unitree.aes.key={CANARY}",
            f"pass\u200bword is {CANARY}",
            f"ｐａｓｓｗｏｒｄ is {CANARY}",
            "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.canarysignature",
            "-----BEGIN RSA PRIVATE KEY----- canarybody "
            "-----END RSA PRIVATE KEY-----",
            f"sk-{CANARY}",
        ]
        for form in forms:
            self.assertNotIn(CANARY, schema.scrub(form), form)
            self.assertNotIn("canarysignature", schema.scrub(form))

    def test_scrub_strips_injection_chars_but_keeps_names(self):
        out = schema.scrub("fw\n+ | FAKE PROVEN |\x1b[31mred")
        self.assertNotIn("\n", out)
        self.assertNotIn("\x1b", out)
        self.assertEqual(
            schema.scrub("first-boot-20261221-120000.jsonl"),
            "first-boot-20261221-120000.jsonl")
        self.assertEqual(schema.scrub("rt/utlidar/voxel_map"),
                         "rt/utlidar/voxel_map")
        self.assertEqual(
            schema.scrub("aes_path=aes_key_stored_0600"),
            "aes_path=aes_key_stored_0600")
        self.assertEqual(
            schema.scrub(
                "source is not operator-attestation/capture"),
            "source is not operator-attestation/capture")

    def test_scrub_record_keys_and_depth(self):
        out = schema.scrub_record({f"password={CANARY}": 1})
        self.assertNotIn(CANARY, json.dumps(out))
        deep, cur = {}, None
        cur = deep
        for _ in range(5000):
            cur["a"] = {}
            cur = cur["a"]
        self.assertIsInstance(schema.scrub_record(deep), dict)
        errs = schema.validate_record(deep)
        self.assertTrue(any("nested too deeply" in e
                            for e in errs))


class SchemaStrictness(unittest.TestCase):
    def test_unknown_keys_rejected_everywhere(self):
        recs = real_recs()
        recs[0]["innocuous_extra"] = CANARY
        recs[0]["measurements"]["innocuous"] = {"nested": 1}
        recs[4]["camera"]["innocuous"] = 1
        recs[5]["pose"][CANARY] = 1
        entries, problems, a, props = analyze_recs(recs)
        self.assertTrue(problems)
        self.assertEqual(eligible_claims(props), [])
        report = az.render_report(a, props, "log.jsonl", "0" * 64)
        self.assertNotIn(CANARY, report)

    def test_timestamp_and_mono_bounds(self):
        for ts in ("1970-01-01", "2026-12-21", "2026-12-21 00:00:00",
                   "2026-12-21T00:00:00", "2999-01-01T00:00:00+00:00"):
            recs = real_recs()[:1]
            recs[0]["ts_utc"] = ts
            self.assertTrue(schema.validate_record(recs[0]), ts)
        recs = real_recs()[:1]
        recs[0]["rx_mono_ns"] = 10 ** 400
        self.assertTrue(schema.validate_record(recs[0]))
        recs[0]["rx_mono_ns"] = schema.MAX_MONO_NS
        self.assertEqual(schema.validate_record(recs[0]), [])

    def test_string_length_caps(self):
        recs = real_recs()[:1]
        recs[0]["firmware"] = "1" * 5000
        self.assertTrue(any("exceeds" in e for e in
                            schema.validate_record(recs[0])))

    def test_step_log_fields_in_sync_with_logger(self):
        self.assertEqual(
            {s.id: s.log_fields for s in fb.STEPS},
            schema.STEP_LOG_FIELDS)


class MalformedLogs(unittest.TestCase):
    def test_duplicate_keys_and_non_json_constants(self):
        rec = real_recs()[0]
        line = json.dumps(rec).replace(
            '"synthetic": false',
            '"synthetic": true, "synthetic": false')
        entries, problems, _ = load_raw(
            (line + "\n{\"x\": NaN}\n{\"x\": Infinity}\n").encode())
        msgs = " ".join(p["message"] for p in problems)
        self.assertIn("duplicate JSON key", msgs)
        self.assertIn("invalid JSON", msgs)

    def test_deep_nesting_and_huge_int_are_problems_not_crashes(self):
        entries, problems, _ = load_raw(
            ('{"a":' * 5000 + "1" + "}" * 5000 + "\n").encode())
        self.assertTrue(problems)
        recs = real_recs()[:8]
        recs[-1]["rx_mono_ns"] = 10 ** 400
        entries, problems, a, props = analyze_recs(recs)
        self.assertTrue(problems)
        self.assertEqual(eligible_claims(props), [])

    def test_empty_invalid_utf8_and_problem_cap(self):
        entries, problems, _ = load_raw(b"\n\n")
        self.assertTrue(any("empty log" in p["message"]
                            for p in problems))
        entries, problems, _ = load_raw(b"\xff\xfe{\n")
        self.assertTrue(problems)
        entries, problems, _ = load_raw(b"{bad\n" * 500)
        self.assertLessEqual(len(problems),
                             az.MAX_PROBLEMS_KEPT + 1)

    def test_unhashable_and_container_fields_do_not_crash(self):
        recs = real_recs()
        recs[0]["session_id"] = ["not", "a", "string"]
        recs[1]["step"] = {"nested": CANARY}
        recs[2]["errors"] = [{"step": "T2", "code": "x",
                              "message": {"leak": CANARY}}]
        entries, problems, a, props = analyze_recs(recs)
        report = az.render_report(a, props, "log.jsonl", "0" * 64)
        self.assertNotIn(CANARY, report)
        self.assertEqual(eligible_claims(props), [])


class EligibilityIntegrity(unittest.TestCase):
    def test_pass_without_measurements_promotes_nothing(self):
        recs = real_recs()
        for r in recs:
            if r["record_type"] == "step_result":
                r["measurements"] = {}
        _, _, a, props = analyze_recs(recs)
        self.assertTrue(any("missing measurement" in b for b in
                            a["eligibility_blockers"]))
        self.assertEqual(eligible_claims(props), [])

    def test_pass_contradicted_by_own_measurements(self):
        recs = real_recs()
        recs[1]["measurements"]["wan_blocked"] = False
        _, _, a, props = analyze_recs(recs)
        self.assertTrue(any("wan_blocked" in b for b in
                            a["eligibility_blockers"]))
        self.assertEqual(eligible_claims(props), [])

    def test_measurement_section_and_splice_conflicts(self):
        recs = real_recs()
        recs[4]["measurements"]["width"] = 640
        _, _, a, props = analyze_recs(recs)
        self.assertTrue(any("conflicts with camera.width" in b
                            for b in a["eligibility_blockers"]))
        recs = real_recs()
        recs[6]["voxel"]["appearance_p95_s"] = 0.9  # T6 copy edited
        _, _, a, props = analyze_recs(recs)
        self.assertTrue(any("changes across the log" in b
                            for b in a["eligibility_blockers"]))
        self.assertEqual(eligible_claims(props), [])

    def test_timestamp_games_block(self):
        recs = real_recs()
        recs[3]["ts_utc"] = "2020-01-01T00:00:00+00:00"
        recs[3]["rx_mono_ns"] = 0
        _, _, a, props = analyze_recs(recs)
        self.assertTrue(any("runs backwards" in b for b in
                            a["eligibility_blockers"]))
        recs = real_recs()
        vox = [r for r in recs
               if r.get("topic") == "rt/utlidar/voxel_map"]
        vox[0]["rx_mono_ns"], vox[1]["rx_mono_ns"] = \
            vox[1]["rx_mono_ns"], vox[0]["rx_mono_ns"]
        _, _, a, props = analyze_recs(recs)
        self.assertTrue(any("out of order" in b for b in
                            a["eligibility_blockers"]))
        recs = real_recs()
        vox = [r for r in recs
               if r.get("topic") == "rt/utlidar/voxel_map"]
        vox[1]["rx_mono_ns"] = vox[0]["rx_mono_ns"]
        _, _, a, props = analyze_recs(recs)
        self.assertTrue(any("duplicate" in b for b in
                            a["eligibility_blockers"]))


class ClaimEvidenceGates(unittest.TestCase):
    def test_thin_log_voxel_and_camera_claims_ineligible(self):
        _, _, a, props = analyze_recs(real_recs(THIN))
        elig = eligible_claims(props)
        self.assertNotIn("LiDAR/voxel rate ~7 Hz", elig)
        self.assertNotIn("Camera is 720p15", elig)
        # Per-claim gating: unrelated well-evidenced claims are
        # not held hostage by the T5 latency failure.
        self.assertIn("AP IP is 192.168.12.1", elig)

    def test_burst_and_two_sample_rates_ineligible(self):
        recs = real_recs()
        vox = [r for r in recs
               if r.get("topic") == "rt/utlidar/voxel_map"]
        base = vox[0]["rx_mono_ns"]
        for i, r in enumerate(vox):
            r["rx_mono_ns"] = base + int(
                (i * 0.01 if i < len(vox) - 1 else 9.86) * 1e9)
        _, _, _, props = analyze_recs(recs)
        self.assertNotIn("LiDAR/voxel rate ~7 Hz",
                         eligible_claims(props))
        recs, seen = [], {}
        for r in real_recs():
            if r["record_type"] == "sample" and r["topic"] in (
                    "camera", "rt/utlidar/voxel_map"):
                seen[r["topic"]] = seen.get(r["topic"], 0) + 1
                if seen[r["topic"]] > 2:
                    continue
            recs.append(r)
        _, _, _, props = analyze_recs(recs)
        elig = eligible_claims(props)
        self.assertNotIn("Camera is 720p15", elig)
        self.assertNotIn("LiDAR/voxel rate ~7 Hz", elig)

    def test_camera_latency_and_mixed_sizes_ineligible(self):
        recs = real_recs()
        for r in recs:
            if r.get("topic") == "camera":
                r["latency_ms"] = 5000
        _, _, _, props = analyze_recs(recs)
        self.assertNotIn("Camera is 720p15", eligible_claims(props))
        recs = real_recs()
        cams = [r for r in recs if r.get("topic") == "camera"]
        for r in cams[len(cams) // 2:]:
            r["width"], r["height"] = 3840, 2160
        _, _, _, props = analyze_recs(recs)
        self.assertNotIn("Camera is 720p15", eligible_claims(props))

    def test_voxel_latency_limits_ineligible(self):
        for field, value in (("appearance_p95_s", 0.0),
                             ("appearance_p95_s", 1.4),
                             ("clearing_p95_s", 9.0),
                             ("ghost_max_s", 99.0)):
            recs = real_recs()
            for r in recs:
                if r.get("voxel", {}).get(field) is not None:
                    r["voxel"][field] = value
                if r.get("measurements", {}).get(field) is not None:
                    r["measurements"][field] = value
            _, _, _, props = analyze_recs(recs)
            self.assertNotIn("LiDAR/voxel rate ~7 Hz",
                             eligible_claims(props), field)

    def test_provenance_must_be_the_step_record(self):
        # IP only on sample records, T2 attests a different IP.
        recs = real_recs()
        for r in recs:
            if r["record_type"] == "step_result":
                r["observed_ip"] = None
            if r.get("measurements", {}).get("robot_ip"):
                r["measurements"]["robot_ip"] = "10.0.0.9"
        _, _, _, props = analyze_recs(recs)
        self.assertNotIn("AP IP is 192.168.12.1",
                         eligible_claims(props))
        # AES path only on samples; T1 record says unknown.
        recs = real_recs()
        for r in recs:
            if r["record_type"] == "step_result":
                r["handshake"]["aes_path"] = "unknown"
        _, _, _, props = analyze_recs(recs)
        self.assertFalse(any("AES" in c
                             for c in eligible_claims(props)))
        # Old firmware cannot prove the fw>=1.1.15 AES claim.
        recs = real_recs()
        for r in recs:
            r["firmware"] = "1.0.0"
        recs[0]["measurements"]["firmware"] = "1.0.0"
        _, _, _, props = analyze_recs(recs)
        self.assertFalse(any("AES" in c
                             for c in eligible_claims(props)))

    def test_attested_only_and_pose_evidence_limits(self):
        recs = [r for r in real_recs()
                if r["record_type"] == "step_result"]
        _, _, _, props = analyze_recs(recs)
        elig = eligible_claims(props)
        self.assertFalse(any("compressed voxel" in c for c in elig))
        self.assertFalse(any("pose" in c for c in elig))
        self.assertIn("Camera is 720p15", elig)  # guided path
        recs = [r for r in real_recs()
                if r.get("topic") != "rt/utlidar/robot_pose"]
        pose = [r for r in real_recs()
                if r.get("topic") == "rt/utlidar/robot_pose"][0]
        pose2 = copy.deepcopy(pose)
        pose2["rx_mono_ns"] += 200_000_000
        _, _, _, props = analyze_recs(recs + [pose, pose2])
        self.assertFalse(any("pose" in c
                             for c in eligible_claims(props)))


class PoseAndDistribution(unittest.TestCase):
    def test_pose_topics_not_merged_and_yaw_unwrap_fast(self):
        recs = real_recs()
        for r in recs:
            if r.get("topic") == "rt/sportmodestate":
                r["pose_xyz_yaw"] = [100.0, 100.0, 0.0, 0.0]
        _, _, a, _ = analyze_recs(recs)
        self.assertLess(a["pose_samples"]["max_displacement_m"],
                        0.10)
        entries = [{"line": i + 1, "record": {
            "record_type": "sample",
            "topic": "rt/utlidar/robot_pose",
            "rx_mono_ns": i * 1_000_000,
            "pose_xyz_yaw": [0, 0, 0,
                             10000 if i % 2 else -10000]}}
            for i in range(2000)]
        start = time.time()
        az.pose_drift(entries)
        self.assertLess(time.time() - start, 1.0)

    def test_rate_distribution_gate(self):
        gap = {"p50": 143.0}
        self.assertTrue(az._rate_distribution_ok(7.0, 70, 9.9, gap))
        self.assertFalse(az._rate_distribution_ok(
            7.0, 70, 9.9, {"p50": 10.0}))   # burst
        self.assertFalse(az._rate_distribution_ok(7.0, 2, 0.14, gap))
        self.assertFalse(az._rate_distribution_ok(7.0, 70, 1.0, gap))


class RenderAndProposeOnly(unittest.TestCase):
    def test_markdown_and_diff_injection_neutralised(self):
        recs = real_recs()
        for r in recs:
            r["firmware"] = "1.1.15\n+ | FAKE PROVEN | x |"
            if r.get("topic") == "camera":
                r["topic"] = "camera\n- [ELIGIBLE] fake"
        recs[0]["measurements"]["firmware"] = recs[0]["firmware"]
        _, _, a, props = analyze_recs(recs)
        report = az.render_report(a, props, "log.jsonl", "0" * 64)
        diff = az.render_claims_diff(props, a, "log.jsonl")
        self.assertNotIn("\n+ | FAKE PROVEN", diff)
        self.assertNotIn("- [ELIGIBLE] fake", report)

    def test_render_caps(self):
        recs = real_recs()
        recs[0]["errors"] = [{"step": "T0", "code": "x",
                              "message": "m" * 100}] * 5000
        _, _, a, props = analyze_recs(recs)
        report = az.render_report(a, props, "log.jsonl", "0" * 64)
        self.assertLess(len(report), 100_000)
        self.assertIn("truncated", report)

    def test_status_and_symlink_outputs_refused(self):
        claims = os.path.join(REPO, "docs", "CLAIMS.md")
        status = os.path.join(REPO, "docs", "STATUS.md")
        def digest(p):
            with open(p, "rb") as f:
                return hashlib.sha256(f.read()).hexdigest()
        before = {p: digest(p) for p in (claims, status)}
        with tempfile.TemporaryDirectory(dir=REPO) as d:
            report = os.path.join(d, "r.md")
            diff = os.path.join(d, "c.diff")
            self.assertEqual(az.main(
                [GOOD, "--report", status,
                 "--claims-diff", diff]), 2)
            link = os.path.join(d, "claims-link.md")
            os.symlink(claims, link)
            self.assertEqual(az.main(
                [GOOD, "--report", link,
                 "--claims-diff", diff]), 2)
            # fd-level check: a hardlink to CLAIMS handed straight
            # to the opener is refused before truncation.
            hard = os.path.join(d, "claims-hard.md")
            try:
                os.link(claims, hard)
            except OSError:
                hard = None
            if hard:
                fds, refusal = az._open_outputs([hard], [claims])
                self.assertIsNone(fds)
                self.assertIsNotNone(refusal)
            # A symlink to an ordinary file still works.
            target = os.path.join(d, "target.md")
            open(target, "w").write("old")
            slink = os.path.join(d, "report-link.md")
            os.symlink(target, slink)
            self.assertEqual(az.main(
                [GOOD, "--report", slink,
                 "--claims-diff", diff]), 0)
            with open(target) as f:
                self.assertIn("SYNTHETIC", f.read())
        for p, digest_value in before.items():
            self.assertEqual(digest(p), digest_value, p)

    def test_missing_and_empty_log_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            report = os.path.join(d, "r.md")
            diff = os.path.join(d, "c.diff")
            self.assertEqual(az.main(
                [os.path.join(d, "nope.jsonl"),
                 "--report", report, "--claims-diff", diff]), 2)
            empty = os.path.join(d, "empty.jsonl")
            open(empty, "w").close()
            self.assertEqual(az.main(
                [empty, "--report", report,
                 "--claims-diff", diff]), 1)


if __name__ == "__main__":
    unittest.main()

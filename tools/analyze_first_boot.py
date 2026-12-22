#!/usr/bin/env python3
"""Analyse a first-boot log (schema v1) -> report + PROPOSED CLAIMS diff.

Ingests tools/first_boot.py JSONL (step_result + sample records),
computes measured voxel rate/latency, pose drift, camera fps and
per-topic jitter from monotonic sample timestamps, recomputes the
obstacle-gate stop distance with measured latency vs the assumed
placeholders, and proposes CLAIMED -> PROVEN moves ONLY where a cited
log line proves them.

Hard rules:
  * PROPOSES, never applies. Writing to docs/CLAIMS.md is refused;
    a human reviews the .diff and edits the ledger by hand.
  * Synthetic/mock logs prove nothing: proposals are listed as
    ineligible and the report is banner-labelled SYNTHETIC.
  * Measured latency may only RAISE sensor_latency_s above the
    assumed placeholder, never shrink stop distance on sensor data
    alone (measurement protocol section 5/9). Command latency and
    brake stay at assumed values until T7 measures them.
  * Secrets in the input log are never quoted: every log-derived
    string rendered into the report/diff/replay is scrubbed, and
    validation messages name fields only, never values.
  * Eligibility is gated: one session, one firmware, one serial
    hash, T0-T5 exactly once each in order and passing, numeric
    fields in range, zero schema problems, non-synthetic. Any
    blocker makes every proposal ineligible.
  * Schema v1 has no signature/hash chain, so this tool CANNOT
    prove a log is untampered/authentic. ELIGIBLE means "cited
    lines satisfy the checks IF the log is genuine"; a human must
    confirm provenance out-of-band before applying any proposal.
  * Outputs refuse to overwrite docs/CLAIMS.md, docs/STATUS.md or
    the input log, including via hardlink/symlink: the check is
    repeated on the opened file descriptor's inode before any
    truncation, so swapping a path after the first check cannot
    redirect a write onto a protected file. Outputs also refuse
    to alias each other.
  * Malformed input is data, not a crash: duplicate JSON keys,
    NaN/Infinity literals, deep nesting, oversized lines/records,
    out-of-order or duplicate sample timestamps, spliced sections
    and measurement/section conflicts all become log problems or
    eligibility blockers. A passing T0-T5 must carry its full
    typed runbook log_fields; claim-specific evidence gates
    (appearance/clearing/ghost limits, camera latency, sample
    count/span/gap distribution, pose duration/drift) decide each
    proposal on top of the global blockers.
  * No robot contact, no motion, no network. Files in, files out.
"""
import argparse, hashlib, json, math, os, statistics, sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import first_boot_schema as schema

# Assumed gate placeholders (patrol_os/obstacle.py ObstacleGate
# defaults, Cycle 1 closing). Imported live when available so the
# comparison can never silently drift from the code.
ASSUMED = {"sensor_latency_s": 0.30, "command_latency_s": 0.21,
           "brake_mps2": 0.5, "base_margin_m": 0.30}
try:
    sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    from patrol_os.obstacle import ObstacleGate as _Gate
    _g = _Gate()
    ASSUMED = {"sensor_latency_s": _g.sensor_latency_s,
               "command_latency_s": _g.command_latency_s,
               "brake_mps2": _g.brake_mps2,
               "base_margin_m": _g.base_margin_m}
except Exception:
    pass  # constants above, cited in the report

SPEEDS = (0.2, 0.6)          # first-test speed, governor cap
VOXEL_STALE_S = 0.500        # governor voxel-staleness stop
APPEARANCE_P95_LIMIT_S = 1.0  # runbook T5 pass threshold (>=0.5 m)
CLEARING_P95_LIMIT_S = 2.0   # runbook T5 pass threshold
GHOST_MAX_LIMIT_S = 5.0      # runbook T5 pass threshold
CAMERA_LATENCY_LIMIT_MS = 1000  # runbook T4 abort threshold
# Sample-derived rate claims need a distribution, not two points:
# at least this many samples spanning at least this long, with a
# median gap consistent with the claimed rate (burst-then-idle
# averages are not a stream rate).
MIN_RATE_SAMPLES = 30
MIN_RATE_SPAN_S = 5.0
MIN_POSE_SAMPLES = 20
MIN_POSE_SPAN_S = 5.0
MAX_POSE_DRIFT_M = 0.10      # runbook T5 stationary threshold
MAX_POSE_YAW_DEG = 5.0
# Ingest caps (malformed-log DoS): generous vs a real first boot
# (600 s stationary pose + voxel + camera is tens of thousands of
# records), finite against a hostile file.
MAX_LOG_BYTES = 256 * 1024 * 1024
MAX_LINE_BYTES = 16 * 1024 * 1024
MAX_RECORDS = 1_000_000
MAX_PROBLEMS_KEPT = 200
MAX_TOPICS = 256
MAX_RENDER_ROWS = 100
MAX_REPLAY_VOXEL_POINTS = 5_000_000

UNTAMPERED_CAVEAT = (
    "Schema v1 has no signature or hash chain: this analyzer "
    "cannot prove the log is untampered or authentic. ELIGIBLE "
    "means the cited lines satisfy every check IF the log is "
    "genuine -- confirm provenance (operator, session, file hash) "
    "out-of-band before applying any proposal.")


def _clean(v):
    """Scrub a log-derived string for rendering; non-strings and
    empty strings become None."""
    if not isinstance(v, str) or not v:
        return None
    return schema.scrub(v)[:256]


def _s(v):
    """Render a log-derived scalar safely: strings scrubbed and
    truncated, numbers/bools/None as-is, anything else (dict/list
    smuggled into a string field) as <invalid> -- never str() of a
    container, which would quote its contents past the scrubber."""
    if isinstance(v, str):
        return schema.scrub(v)[:256]
    if v is None or isinstance(v, (bool, int, float)):
        return str(v)
    return "<invalid>"


def _md(v):
    """_s plus markdown table/link escaping for rendered fields."""
    return _s(v).replace("\\", "\\\\").replace("|", "\\|") \
        .replace("`", "'").replace("[", "(").replace("]", ")") \
        .replace("<", "&lt;").replace(">", "&gt;")


def _freeze(v):
    """Hashable form of a log value for distinct-counting, so an
    unhashable list/dict in a scalar field cannot crash the
    eligibility splice checks."""
    try:
        hash(v)
        return ("scalar", v)
    except TypeError:
        return ("json", json.dumps(v, sort_keys=True, default=str))


def _num_range(v, lo, hi):
    return v if isinstance(v, (int, float)) \
        and not isinstance(v, bool) and math.isfinite(v) \
        and lo <= v <= hi else None


def pct(values, q):
    """Nearest-rank percentile; None on empty."""
    if not values:
        return None
    vs = sorted(values)
    k = max(0, min(len(vs) - 1, math.ceil(q / 100 * len(vs)) - 1))
    return vs[k]


def _stats(values):
    if not values:
        return {"n": 0, "p50": None, "p95": None, "p99": None,
                "max": None, "mean": None}
    return {"n": len(values), "p50": pct(values, 50),
            "p95": pct(values, 95), "p99": pct(values, 99),
            "max": max(values), "mean": statistics.fmean(values)}


def load_log(path):
    """-> (entries, problems, sha256). entries: [{line, record}];
    problems: [{line, message}] for malformed/invalid lines (never
    quoted raw if they might carry a secret -- key paths only).

    Adversarial ingest: streamed with size/line/record caps;
    duplicate JSON keys are a problem (last-wins parsing would let
    a line read synthetic:true and parse synthetic:false);
    NaN/Infinity literals, deep nesting and oversized integers are
    problems, not crashes; invalid UTF-8 is a problem, not silent
    replacement-character mangling."""
    entries, problems = [], []
    total_problems = 0

    def problem(line, message):
        nonlocal total_problems
        total_problems += 1
        if len(problems) < MAX_PROBLEMS_KEPT:
            problems.append({"line": line,
                             "message": schema.scrub(message)})

    sha = hashlib.sha256()
    total_bytes = 0
    capped = False
    with open(path, "rb") as f:
        for i, raw_line in enumerate(f, start=1):
            sha.update(raw_line)
            total_bytes += len(raw_line)
            if total_bytes > MAX_LOG_BYTES:
                problem(i, "log exceeds size cap; truncated")
                capped = True
                break
            if len(raw_line) > MAX_LINE_BYTES:
                problem(i, "line exceeds size cap; skipped")
                continue
            if i == 1 and raw_line.startswith(b"\xef\xbb\xbf"):
                raw_line = raw_line[3:]  # UTF-8 BOM
            try:
                line = raw_line.decode("utf-8")
            except UnicodeDecodeError:
                problem(i, "line is not valid UTF-8")
                continue
            if not line.strip():
                continue
            if len(entries) >= MAX_RECORDS:
                problem(i, "log exceeds record cap; truncated")
                capped = True
                break
            dup_keys = []

            def no_dup_keys(pairs):
                obj = {}
                for k, v in pairs:
                    if k in obj:
                        dup_keys.append(k)
                    obj[k] = v
                return obj

            def no_constants(name):
                raise ValueError(f"non-JSON constant {name}")

            try:
                rec = json.loads(
                    line, object_pairs_hook=no_dup_keys,
                    parse_constant=no_constants)
            except (json.JSONDecodeError, ValueError,
                    RecursionError) as e:
                msg = e.msg if isinstance(
                    e, json.JSONDecodeError) else \
                    "nesting/number out of range or non-JSON " \
                    "constant"
                problem(i, f"invalid JSON ({msg})")
                continue
            if dup_keys:
                problem(i, "duplicate JSON key(s) in record")
            for e in schema.validate_record(rec):
                problem(i, e)
            if isinstance(rec, dict):
                entries.append({"line": i, "record": rec})
    if not entries and not total_problems:
        problem(0, "empty log")
    if total_problems > len(problems):
        problems.append({
            "line": 0,
            "message": f"... and {total_problems - len(problems)} "
                       "more problem(s) truncated"})
    return entries, problems, sha.hexdigest()


def _mono_ok(v):
    return isinstance(v, int) and not isinstance(v, bool) \
        and 0 <= v <= schema.MAX_MONO_NS


def topic_stats(entries):
    """Per-topic rate/jitter/payload from sample rx_mono_ns.
    File order is evidence: out-of-order and duplicate timestamps
    within a topic are counted before sorting for statistics, so
    a spliced/reordered capture cannot sort itself clean."""
    by_topic = defaultdict(list)
    for e in entries:
        r = e["record"]
        if r.get("record_type") == "sample" \
                and _mono_ok(r.get("rx_mono_ns")) \
                and isinstance(r.get("topic"), str):
            by_topic[schema.scrub(r["topic"])[:256]].append(e)
    out = {}
    for topic, es in sorted(by_topic.items()):
        file_ts = [e["record"]["rx_mono_ns"] for e in es]
        out_of_order = sum(1 for a, b in zip(file_ts, file_ts[1:])
                           if b < a)
        duplicates = len(file_ts) - len(set(file_ts))
        es = sorted(es, key=lambda e: e["record"]["rx_mono_ns"])
        ts = [e["record"]["rx_mono_ns"] / 1e9 for e in es]
        gaps_ms = [(b - a) * 1000 for a, b in zip(ts, ts[1:])]
        span = ts[-1] - ts[0] if len(ts) > 1 else 0.0
        payloads = [v for e in es if (v := _num_range(
            e["record"].get("payload_bytes"), 0, 10000000))
            is not None]
        points = [v for e in es if (v := _num_range(
            e["record"].get("point_count"), 0, 10000000))
            is not None]
        g = _stats(gaps_ms)
        out[topic] = {
            "count": len(es), "span_s": span,
            "rate_hz": (len(ts) - 1) / span if span > 0 else None,
            "gap_ms": g,
            # jitter: spread of inter-arrival gaps, tail-first
            "jitter_ms": (statistics.pstdev(gaps_ms)
                          if len(gaps_ms) > 1 else None),
            "jitter_p95_p50_ms": (g["p95"] - g["p50"]
                                  if g["p95"] is not None else None),
            "gaps_over_stale": sum(1 for x in gaps_ms
                                   if x > VOXEL_STALE_S * 1000),
            "payload_bytes": _stats(payloads),
            "point_count": _stats(points),
            "out_of_order": out_of_order,
            "duplicate_ts": duplicates,
            "first_line": es[0]["line"], "last_line": es[-1]["line"],
        }
    return out


def _step(entries, step_id):
    for e in entries:
        r = e["record"]
        if r.get("record_type") == "step_result" \
                and r.get("step") == step_id:
            return e
    return None


def _num(v):
    return v if isinstance(v, (int, float)) \
        and not isinstance(v, bool) and math.isfinite(v) else None


def pose_drift(entries):
    """Stationary drift from pose samples: max displacement from the
    first sample, end-to-end, yaw range (unwrapped), duration."""
    def _pose_ok(r):
        p = r.get("pose_xyz_yaw")
        return isinstance(p, list) and len(p) == 4 and all(
            _num_range(c, -10000, 10000) is not None for c in p) \
            and _mono_ok(r.get("rx_mono_ns"))
    # One topic only: robot_pose and sportmodestate are different
    # frames; merging them manufactures drift (or hides it).
    # Prefer the lidar pose topic, else the largest group.
    by_topic = defaultdict(list)
    for e in entries:
        r = e["record"]
        if r.get("record_type") == "sample" \
                and r.get("topic") in schema.POSE_TOPICS \
                and _pose_ok(r):
            by_topic[r["topic"]].append(e)
    if not by_topic:
        return None
    topic = "rt/utlidar/robot_pose" \
        if "rt/utlidar/robot_pose" in by_topic else \
        max(by_topic, key=lambda t: len(by_topic[t]))
    samples = by_topic[topic]
    if len(samples) < 2:
        return None
    samples = sorted(samples,
                     key=lambda e: e["record"]["rx_mono_ns"])
    poses = [e["record"]["pose_xyz_yaw"] for e in samples]
    x0, y0 = poses[0][0], poses[0][1]
    max_disp = max(math.hypot(p[0] - x0, p[1] - y0) for p in poses)
    end_disp = math.hypot(poses[-1][0] - x0, poses[-1][1] - y0)
    yaws, prev, acc = [], None, 0.0
    for p in poses:
        if prev is not None:
            # O(1) unwrap: a while-loop over schema-legal yaw
            # values (+/-10000 rad) is a per-sample DoS.
            acc += math.remainder(p[3] - prev, 2 * math.pi)
        yaws.append(acc)
        prev = p[3]
    span = (samples[-1]["record"]["rx_mono_ns"]
            - samples[0]["record"]["rx_mono_ns"]) / 1e9
    return {"topic": schema.scrub(samples[0]["record"]["topic"]),
            "samples": len(samples), "duration_s": span,
            "max_displacement_m": max_disp, "end_displacement_m": end_disp,
            "yaw_range_deg": math.degrees(max(yaws) - min(yaws)),
            "drift_m_per_min": (max_disp / span * 60 if span > 0
                                else None),
            "first_line": samples[0]["line"],
            "last_line": samples[-1]["line"]}


def stop_distance(speed, sensor_s, command_s=None, brake=None,
                  base=None):
    command_s = ASSUMED["command_latency_s"] if command_s is None \
        else command_s
    brake = ASSUMED["brake_mps2"] if brake is None else brake
    base = ASSUMED["base_margin_m"] if base is None else base
    return base + speed * (sensor_s + command_s) \
        + speed * speed / (2 * brake)


def _meas(entry):
    m = entry["record"].get("measurements") if entry else None
    return m if isinstance(m, dict) else {}


def _close(a, b, tol=1e-9):
    return isinstance(a, (int, float)) and not isinstance(a, bool) \
        and isinstance(b, (int, float)) \
        and not isinstance(b, bool) and abs(a - b) <= tol


def eligibility_blockers(entries, problems, topics=None):
    """Reasons NO proposal from this log may be eligible. A spliced
    log (two sessions/units/firmwares), duplicated or out-of-order
    steps, a non-passing or measurement-incomplete T0-T5,
    out-of-range numbers, conflicting copies of the same fact
    (measurement vs section vs envelope, or a section that changes
    between records), out-of-order/duplicate sample timestamps, or
    any schema problem blocks promotion entirely -- cited lines
    from different boots must never combine into a PROVEN claim.
    Claim-specific evidence quality (latency limits, sample
    distributions) is gated per proposal in claims_proposals().
    Authenticity is separate: see UNTAMPERED_CAVEAT."""
    entries = [e for e in entries
               if isinstance(e.get("record"), dict)]
    recs = [e["record"] for e in entries]
    blockers = []
    if problems:
        blockers.append(f"{len(problems)} schema/log problem(s)")
    # Re-validate here too: analyze() called directly with
    # problems=[] must not become an eligibility bypass.
    invalid = sum(1 for r in recs if schema.validate_record(r))
    if invalid and not problems:
        blockers.append(f"{invalid} record(s) fail schema "
                        "validation (types/ranges/forbidden keys)")
    if not recs:
        return blockers + ["empty log"]
    if any(r.get("synthetic") for r in recs):
        blockers.append("synthetic/mock records present")
    if any(r.get("source") not in ("operator-attestation",
                                   "capture") for r in recs):
        blockers.append("source is not operator-attestation/capture")
    for field in ("session_id", "firmware", "serial_hash"):
        values = {_freeze(r.get(field)) for r in recs}
        if len(values) != 1 or ("scalar", None) in values:
            blockers.append(
                f"not a single {field} across the log "
                f"({len(values)} distinct)")
    # Envelope facts that evolve during a guided session (IP and
    # handshake appear at T1/T2, sections at T4/T5) may go
    # null/unknown -> value, but may never take two different
    # real values: that is a splice or an edited copy.
    def distinct_real(getter):
        vals = {_freeze(v) for r in recs
                if (v := getter(r)) not in (None, "unknown", [], "")}
        return vals
    if len(distinct_real(lambda r: r.get("observed_ip"))) > 1:
        blockers.append("multiple observed_ip values across the log")
    if len(distinct_real(lambda r: r.get("driver_version"))) > 1:
        blockers.append("multiple driver_version values across "
                        "the log")
    for field in ("path", "aes_path", "connect_seconds",
                  "busy_error"):
        vals = distinct_real(
            lambda r, f=field: r["handshake"].get(f)
            if isinstance(r.get("handshake"), dict) else None)
        if len(vals) > 1:
            blockers.append(f"handshake.{field} changes across "
                            "the log")
    for section in ("camera", "voxel", "pose"):
        fields = set()
        for r in recs:
            sec = r.get(section)
            if isinstance(sec, dict):
                fields |= set(sec)
        for field in sorted(fields, key=str):
            vals = distinct_real(
                lambda r, s=section, f=field:
                r[s].get(f) if isinstance(r.get(s), dict)
                else None)
            if len(vals) > 1:
                blockers.append(
                    f"{section}.{field} changes across the log "
                    "(spliced or edited section)")
    firmware = recs[0].get("firmware")
    if not isinstance(firmware, str) or firmware in (
            "unknown", "mock") or firmware.startswith("SYNTHETIC"):
        blockers.append("firmware unknown/mock/synthetic")
    step_recs = [e for e in entries
                 if e["record"].get("record_type") == "step_result"]
    seen = [e["record"].get("step") for e in step_recs]
    seen_str = [s for s in seen if isinstance(s, str)]
    dups = sorted({x for x in seen_str if seen_str.count(x) > 1})
    if dups:
        blockers.append("duplicate step_result record(s): "
                        + ", ".join(_s(d) for d in dups))
    indices = []
    for step in seen:
        m = isinstance(step, str) and len(step) >= 2 \
            and step[0] == "T" and step[1:].isdigit()
        indices.append(int(step[1:]) if m else -1)
    if indices != sorted(indices):
        blockers.append("step_result records out of T0..T11 order")
    by_step = {}
    for e in step_recs:
        if isinstance(e["record"].get("step"), str):
            by_step.setdefault(e["record"]["step"], e)
    for i in range(6):
        step = f"T{i}"
        e = by_step.get(step)
        if e is None:
            blockers.append(f"{step} missing")
        elif e["record"].get("result") != "pass":
            blockers.append(f"{step} did not pass")
    # A pass without its typed runbook log_fields is an assertion,
    # not evidence (guided logger enforces this at write time; a
    # hand-written log must not bypass it at ingest).
    for i in range(6):
        step = f"T{i}"
        e = by_step.get(step)
        if e is None or e["record"].get("result") != "pass":
            continue
        m = _meas(e)
        missing = [f for f in schema.STEP_LOG_FIELDS[step]
                   if m.get(f) is None
                   and f not in schema.MEASUREMENT_NA_FIELDS]
        if missing:
            blockers.append(
                f"{step} pass missing measurement(s): "
                + ", ".join(missing))
    # Pass criteria contradicted by the step's own measurements.
    def must(step, field, want):
        e = by_step.get(step)
        if e is not None and e["record"].get("result") == "pass":
            v = _meas(e).get(field)
            if v is not None and v is not want:
                blockers.append(
                    f"{step} pass but {field} is not {want}")
    for field in ("update_declined", "auto_update_off",
                  "app_control_ok"):
        must("T0", field, True)
    for field in ("wan_blocked", "app_closed"):
        must("T1", field, True)
    must("T2", "busy_error", False)
    must("T5", "axes_verified", True)
    t1m = _meas(by_step.get("T1"))
    if t1m.get("aes_required") is True \
            and t1m.get("aes_stored_0600") is not True:
        blockers.append("T1 pass but AES required and not "
                        "attested stored 0600")
    t3m = _meas(by_step.get("T3"))
    if isinstance(t3m.get("disconnects"), (int, float)) \
            and t3m["disconnects"] != 0:
        blockers.append("T3 pass but disconnects recorded")
    if isinstance(t3m.get("battery_pct"), (int, float)) \
            and t3m["battery_pct"] <= 50:
        blockers.append("T3 battery_pct at/below 50% runbook floor")
    if isinstance(t3m.get("state_hz"), (int, float)) \
            and t3m["state_hz"] <= 0:
        blockers.append("T3 pass but state_hz is zero")
    # Timestamp games: step wall/monotonic clocks must not run
    # backwards in file order, and their spans must roughly agree
    # (gross disagreement = spliced/edited timeline; 1 h tolerance
    # absorbs NTP steps and fixture-style constant labelling).
    step_ts = [schema.parse_ts_utc(e["record"].get("ts_utc"))
               for e in step_recs]
    if all(step_ts) and step_ts != sorted(step_ts):
        blockers.append("step_result ts_utc runs backwards")
    step_mono = [e["record"].get("rx_mono_ns") for e in step_recs]
    if all(_mono_ok(v) for v in step_mono) \
            and step_mono != sorted(step_mono):
        blockers.append("step_result rx_mono_ns runs backwards")
    t0e, t5e = by_step.get("T0"), by_step.get("T5")
    if t0e is not None and t5e is not None:
        ts0 = schema.parse_ts_utc(t0e["record"].get("ts_utc"))
        ts5 = schema.parse_ts_utc(t5e["record"].get("ts_utc"))
        m0, m5 = (t0e["record"].get("rx_mono_ns"),
                  t5e["record"].get("rx_mono_ns"))
        if ts0 and ts5 and _mono_ok(m0) and _mono_ok(m5):
            wall = (ts5 - ts0).total_seconds()
            mono = (m5 - m0) / 1e9
            if abs(wall - mono) > 3600:
                blockers.append(
                    "T0-T5 wall-clock and monotonic spans "
                    "disagree by over an hour")
    # Sample timestamp integrity per topic, in file order.
    if topics is None:
        topics = topic_stats(entries)
    if len(topics) > MAX_TOPICS:
        blockers.append(f"too many distinct sample topics "
                        f"({len(topics)})")
    for topic, s in topics.items():
        if s["out_of_order"]:
            blockers.append(
                f"sample topic {_s(topic)} rx_mono_ns out of "
                "order in file")
        if s["duplicate_ts"]:
            blockers.append(
                f"sample topic {_s(topic)} has duplicate "
                "rx_mono_ns timestamps")
    # Cross-field conflicts: the same fact attested two ways must
    # agree (measurement vs section vs envelope vs legacy alias).
    def conflict(step, meas_field, other, label, tol=1e-9):
        e = by_step.get(step)
        if e is None:
            return
        v = _meas(e).get(meas_field)
        if v is not None and other is not None:
            same = _close(v, other, tol) if isinstance(
                v, (int, float)) and not isinstance(v, bool) \
                else v == other
            if not same:
                blockers.append(
                    f"{step} {meas_field} measurement conflicts "
                    f"with {label}")
    t0 = by_step.get("T0")
    if t0 is not None:
        m = _meas(t0)
        if m.get("firmware") is not None \
                and m["firmware"] != firmware:
            blockers.append("T0 firmware measurement conflicts "
                            "with record firmware")
    t2 = by_step.get("T2")
    if t2 is not None:
        hs = t2["record"].get("handshake")
        hs = hs if isinstance(hs, dict) else {}
        conflict("T2", "robot_ip",
                 t2["record"].get("observed_ip"), "observed_ip")
        conflict("T2", "connect_seconds",
                 hs.get("connect_seconds"),
                 "handshake.connect_seconds")
        conflict("T2", "busy_error", hs.get("busy_error"),
                 "handshake.busy_error")
        mode = _meas(t2).get("mode_ap_or_sta")
        want_path = {"ap": "ap", "sta": "sta-l",
                     "sta-l": "sta-l"}.get(mode)
        if want_path and hs.get("path") not in (None, "unknown") \
                and hs["path"] != want_path:
            blockers.append("T2 mode measurement conflicts with "
                            "handshake.path")
    t1 = by_step.get("T1")
    if t1 is not None:
        hs = t1["record"].get("handshake")
        hs = hs if isinstance(hs, dict) else {}
        aes_path = hs.get("aes_path")
        if t1m.get("aes_required") is True \
                and t1m.get("aes_stored_0600") is True \
                and aes_path not in (None, "unknown",
                                     "aes_key_stored_0600"):
            blockers.append("T1 AES measurements conflict with "
                            "handshake.aes_path")
        if t1m.get("aes_required") is False \
                and aes_path not in (None, "unknown",
                                     "not_required_fw_lt_1.1.15"):
            blockers.append("T1 AES measurements conflict with "
                            "handshake.aes_path")
    t4 = by_step.get("T4")
    if t4 is not None:
        cam = t4["record"].get("camera")
        cam = cam if isinstance(cam, dict) else {}
        conflict("T4", "width", cam.get("width"), "camera.width")
        conflict("T4", "height", cam.get("height"),
                 "camera.height")
        conflict("T4", "fps", cam.get("fps_measured"),
                 "camera.fps_measured", tol=0.01)
        conflict("T4", "latency_ms", cam.get("latency_ms_p95"),
                 "camera.latency_ms_p95", tol=0.01)
    t5 = by_step.get("T5")
    if t5 is not None:
        vox = t5["record"].get("voxel")
        vox = vox if isinstance(vox, dict) else {}
        pose = t5["record"].get("pose")
        pose = pose if isinstance(pose, dict) else {}
        conflict("T5", "voxel_hz", vox.get("rate_hz"),
                 "voxel.rate_hz", tol=0.01)
        conflict("T5", "points_per_frame",
                 vox.get("point_count_p50"),
                 "voxel.point_count_p50")
        for f in ("appearance_p95_s", "clearing_p95_s",
                  "ghost_max_s"):
            conflict("T5", f, vox.get(f), f"voxel.{f}", tol=1e-9)
        conflict("T5", "pose_stationary_drift_m",
                 pose.get("stationary_drift_m"),
                 "pose.stationary_drift_m", tol=1e-9)
        conflict("T5", "pose_second_mark_delta_m",
                 pose.get("second_mark_delta_m"),
                 "pose.second_mark_delta_m", tol=1e-9)
        conflict("T5", "pose_second_mark_tape_m",
                 pose.get("second_mark_tape_m"),
                 "pose.second_mark_tape_m", tol=1e-9)
        conflict("T5", "moving_drift_m",
                 pose.get("moving_drift_m"), "pose.moving_drift_m",
                 tol=1e-9)
        conflict("T5", "moving_drift_deg",
                 pose.get("moving_drift_deg"),
                 "pose.moving_drift_deg", tol=1e-9)
        conflict("T5", "moving_drift_status",
                 pose.get("moving_drift_status"),
                 "pose.moving_drift_status")
        conflict("T5", "pose_continuity_ok",
                 pose.get("continuity_ok"), "pose.continuity_ok")
    # Legacy top-level aliases must agree with measurements.
    for e in step_recs:
        m = _meas(e)
        for k, v in e["record"].items():
            if k in m and k not in ("firmware", "mode") \
                    and v is not None and m[k] is not None:
                same = _close(v, m[k]) if isinstance(
                    v, (int, float)) and not isinstance(v, bool) \
                    else v == m[k]
                if not same:
                    blockers.append(
                        f"{_s(e['record'].get('step'))} legacy "
                        f"field {_s(k)} conflicts with "
                        "measurements")
                    break
    return blockers

def analyze(entries, problems):
    """Pure analysis -> dict the report/diff renderers consume.
    Direct callers with junk entries get a blocked analysis, not
    a crash: non-dict records are dropped and counted as a
    problem."""
    problems = list(problems or [])
    clean_entries = [e for e in entries
                     if isinstance(e, dict)
                     and isinstance(e.get("record"), dict)
                     and isinstance(e.get("line"), int)]
    if len(clean_entries) != len(entries):
        problems.append({"line": 0,
                         "message": "non-record entries dropped"})
    entries = clean_entries
    recs = [e["record"] for e in entries]
    synthetic = any(r.get("synthetic") for r in recs) or not recs
    steps = {}
    step_records = []
    for e in entries:
        if e["record"].get("record_type") == "step_result":
            step_records.append(e)
            if isinstance(e["record"].get("step"), str):
                steps.setdefault(e["record"]["step"], e)
    topics = topic_stats(entries)
    voxel_topic = next((t for t in topics
                        if t in schema.VOXEL_TOPICS
                        or "voxel" in t), None)
    camera_topic = next((t for t in topics
                         if t in schema.CAMERA_TOPICS
                         or "camera" in t or "video" in t), None)
    def section(name, preferred_step):
        # Attested sections come from step_result records only --
        # a sample/session/error record carrying a camera/voxel/
        # pose section is not an attestation and must not be
        # cited as one. Prefer the passing step that owns the
        # section (T4 camera, T5 voxel/pose), then any passing
        # step carrying it forward, then a non-passing step.
        fallback = passing = None
        for e in entries:
            if e["record"].get("record_type") != "step_result":
                continue
            sec = e["record"].get(name)
            if isinstance(sec, dict) and any(
                    v not in (None, [], "") for v in sec.values()):
                if e["record"].get("step") == preferred_step \
                        and e["record"].get("result") == "pass":
                    return (e, sec)
                if e["record"].get("result") == "pass" \
                        and passing is None:
                    passing = (e, sec)
                fallback = fallback or (e, sec)
        return passing or fallback
    cam_sec, vox_sec, pose_sec = (section("camera", "T4"),
                                  section("voxel", "T5"),
                                  section("pose", "T5"))
    # Camera size/fps: samples win over attestation.
    cam_samples = [e["record"] for e in entries
                   if e["record"].get("record_type") == "sample"
                   and isinstance(e["record"].get("topic"), str)
                   and schema.scrub(e["record"]["topic"])[:256]
                   == camera_topic]
    sizes = Counter(
        (int(r["width"]), int(r["height"])) for r in cam_samples
        if _num_range(r.get("width"), 16, 16384) is not None
        and _num_range(r.get("height"), 16, 16384) is not None)
    cam_lat = _stats([v for r in cam_samples if (v := _num_range(
        r.get("latency_ms"), 0, 60000)) is not None])
    camera = {
        "topic": camera_topic,
        "width": sizes.most_common(1)[0][0][0] if sizes else (
            _num_range(cam_sec[1].get("width"), 16, 16384)
            if cam_sec else None),
        "height": sizes.most_common(1)[0][0][1] if sizes else (
            _num_range(cam_sec[1].get("height"), 16, 16384)
            if cam_sec else None),
        "fps_measured": _num_range(
            topics[camera_topic]["rate_hz"] if camera_topic else
            (cam_sec[1].get("fps_measured") if cam_sec else None),
            0, 1000),
        "fps_source": ("samples" if camera_topic else
                       "attested T4" if cam_sec else None),
        "latency_ms": cam_lat if cam_lat["n"] else {
            "n": 0,
            "p50": _num_range(cam_sec[1].get("latency_ms_p50"),
                              0, 60000) if cam_sec else None,
            "p95": _num_range(cam_sec[1].get("latency_ms_p95"),
                              0, 60000) if cam_sec else None,
            "p99": None,
            "max": _num_range(cam_sec[1].get("latency_ms_max"),
                              0, 60000) if cam_sec else None,
            "mean": None},
        "line": cam_sec[0]["line"] if cam_sec else
                (topics[camera_topic]["first_line"]
                 if camera_topic else None),
        "sample_count": (topics[camera_topic]["count"]
                         if camera_topic else 0),
        "sample_span_s": (topics[camera_topic]["span_s"]
                          if camera_topic else 0.0),
        "gap_ms": (topics[camera_topic]["gap_ms"]
                   if camera_topic else None),
        "sizes_mixed": len(sizes) > 1,
        "sized_samples": sum(sizes.values()),
    }
    # Voxel latency: appearance p95 is the honest event latency;
    # gap p95 is only a lower-bound proxy and is labelled as such.
    appearance = _num_range(
        vox_sec[1].get("appearance_p95_s"), 0, 3600) \
        if vox_sec else None
    voxel = {
        "topic": voxel_topic or (_clean(vox_sec[1].get("topic"))
                                 if vox_sec else None),
        "rate_hz": _num_range(
            topics[voxel_topic]["rate_hz"] if voxel_topic else
            (vox_sec[1].get("rate_hz") if vox_sec else None),
            0, 1000),
        "rate_source": ("samples" if voxel_topic else
                        "attested T5" if vox_sec else None),
        "gap_ms": topics[voxel_topic]["gap_ms"] if voxel_topic else None,
        "payload_bytes": (topics[voxel_topic]["payload_bytes"]
                          if voxel_topic else None),
        "point_count": (topics[voxel_topic]["point_count"]
                        if voxel_topic else None),
        "appearance_p95_s": appearance,
        "clearing_p95_s": _num_range(
            vox_sec[1].get("clearing_p95_s"), 0, 3600)
            if vox_sec else None,
        "ghost_max_s": _num_range(
            vox_sec[1].get("ghost_max_s"), 0, 3600)
            if vox_sec else None,
        "line": vox_sec[0]["line"] if vox_sec else
                (topics[voxel_topic]["first_line"] if voxel_topic
                 else None),
        "sample_count": (topics[voxel_topic]["count"]
                         if voxel_topic else 0),
        "sample_span_s": (topics[voxel_topic]["span_s"]
                          if voxel_topic else 0.0),
        "gaps_over_stale": (topics[voxel_topic]["gaps_over_stale"]
                            if voxel_topic else 0),
    }
    if _num(appearance) is not None:
        measured_sensor, sensor_basis = appearance, \
            "appearance p95 (T5 event latency)"
    elif voxel["gap_ms"] and voxel["gap_ms"]["p95"] is not None:
        measured_sensor = voxel["gap_ms"]["p95"] / 1000
        sensor_basis = ("voxel inter-arrival gap p95 -- LOWER BOUND "
                        "proxy only, appearance trials still required")
    else:
        measured_sensor, sensor_basis = None, None
    # Stop margin: measured may raise, never shrink (protocol 5/9).
    effective_sensor = (max(ASSUMED["sensor_latency_s"],
                            measured_sensor)
                        if measured_sensor is not None else None)
    margins = []
    for v in SPEEDS:
        assumed_d = stop_distance(v, ASSUMED["sensor_latency_s"])
        measured_d = (stop_distance(v, effective_sensor)
                      if effective_sensor is not None else None)
        margins.append({"speed_mps": v, "assumed_m": assumed_d,
                        "measured_m": measured_d,
                        "delta_m": (measured_d - assumed_d
                                    if measured_d is not None
                                    else None)})
    thin_reasons = []
    if measured_sensor is not None \
            and measured_sensor > ASSUMED["sensor_latency_s"]:
        thin_reasons.append(
            f"measured sensor latency {measured_sensor:.3f} s exceeds "
            f"assumed {ASSUMED['sensor_latency_s']:.2f} s: assumed stop "
            f"distance underestimates by "
            f"{margins[-1]['delta_m']:.3f} m at the 0.6 m/s cap")
    if _num(appearance) is not None \
            and appearance > APPEARANCE_P95_LIMIT_S:
        thin_reasons.append(
            f"appearance p95 {appearance:.2f} s > "
            f"{APPEARANCE_P95_LIMIT_S:.1f} s runbook T5 limit: T5 "
            "static FAIL, T10 blocked until re-derived/retested")
    if voxel_topic and topics[voxel_topic]["gaps_over_stale"]:
        thin_reasons.append(
            f"{topics[voxel_topic]['gaps_over_stale']} voxel gaps "
            f"> {VOXEL_STALE_S*1000:.0f} ms (governor staleness stop) "
            "in a stationary capture")
    if _num(appearance) is not None and appearance == 0:
        thin_reasons.append(
            "appearance p95 is exactly 0 s: implausible event "
            "latency, T5 trials not credible as logged")
    for label, value, limit in (
            ("clearing p95", voxel["clearing_p95_s"],
             CLEARING_P95_LIMIT_S),
            ("ghost max", voxel["ghost_max_s"],
             GHOST_MAX_LIMIT_S)):
        if _num(value) is not None and value > limit:
            thin_reasons.append(
                f"{label} {value:.2f} s > {limit:.1f} s runbook "
                "T5 limit")
    if measured_sensor is None:
        verdict = ("INSUFFICIENT DATA -- no measured voxel latency; "
                   "stop margin remains an assumed placeholder, "
                   "unverified")
    elif thin_reasons:
        verdict = "TOO THIN -- " + "; ".join(thin_reasons)
    else:
        verdict = ("MARGIN HOLDS on sensor latency alone (measured "
                   "<= assumed; placeholder kept, not shrunk). "
                   "Command latency + brake still assumed until T7.")
    if problems:
        verdict = "LOG INVALID -- see problems. " + verdict
    firmware = _clean(next(
        (r["firmware"] for r in reversed(recs)
         if r.get("firmware") not in (None, "unknown")), None)) \
        or "unknown"
    observed_ip = next(
        (r["observed_ip"] for r in reversed(recs)
         if schema.is_valid_ip(r.get("observed_ip"))), None)
    raw_hs = next((r["handshake"] for r in reversed(recs)
                   if isinstance(r.get("handshake"), dict)
                   and r["handshake"].get("path") != "unknown"),
                  recs[-1].get("handshake") if recs else None)
    handshake = None
    if isinstance(raw_hs, dict):
        handshake = {
            "path": raw_hs.get("path")
                    if raw_hs.get("path") in schema.HANDSHAKE_PATHS
                    else "unknown",
            "aes_path": raw_hs.get("aes_path")
                        if raw_hs.get("aes_path") in schema.AES_PATHS
                        else "unknown",
            "busy_error": raw_hs.get("busy_error")
                          if isinstance(raw_hs.get("busy_error"),
                                        bool) else None}
        for k in ("con_notify_ms", "offer_ms", "ice_ms", "dtls_ms",
                  "validation_ms"):
            handshake[k] = _num_range(raw_hs.get(k), 0, 600000)
        handshake["connect_seconds"] = _num_range(
            raw_hs.get("connect_seconds"), 0, 3600)
    errors = [{"line": e["line"],
               "step": _clean(err.get("step")),
               "code": _clean(err.get("code")),
               "message": _s(err.get("message", ""))}
              for e in entries
              for err in (e["record"].get("errors")
                          if isinstance(e["record"].get("errors"),
                                        list) else [])
              if isinstance(err, dict)]
    blockers = eligibility_blockers(entries, problems,
                                    topics=topics)
    serial_hash = next(
        (r["serial_hash"] for r in recs
         if isinstance(r.get("serial_hash"), str)
         and schema._SERIAL_HASH_RE.match(r["serial_hash"])), None)
    return {
        "synthetic": synthetic, "steps": steps,
        "step_records": step_records, "topics": topics,
        "eligibility_blockers": blockers,
        "camera": camera, "voxel": voxel, "pose_samples": pose_drift(entries),
        "pose_section": pose_sec, "measured_sensor_s": measured_sensor,
        "sensor_basis": sensor_basis,
        "effective_sensor_s": effective_sensor, "margins": margins,
        "verdict": verdict, "firmware": firmware,
        "observed_ip": observed_ip, "handshake": handshake,
        "serial_hash": serial_hash,
        "errors": errors, "problems": problems,
        "record_count": len(entries),
    }


def _rate_distribution_ok(rate_hz, sample_count, span_s, gap_ms):
    """Sample-derived rate evidence: enough samples over enough
    time, and a median gap consistent with the average rate.
    Burst-then-idle (median gap << period) and mostly-idle with a
    burst at the end (median >> period) both fail, however clean
    the (n-1)/span average looks."""
    if rate_hz is None or rate_hz <= 0:
        return False
    if sample_count < MIN_RATE_SAMPLES or span_s < MIN_RATE_SPAN_S:
        return False
    if not gap_ms or gap_ms.get("p50") is None:
        return False
    period_ms = 1000.0 / rate_hz
    return 0.5 * period_ms <= gap_ms["p50"] <= 2.0 * period_ms


def _firmware_at_least(firmware, want=(1, 1, 15)):
    """Parse a dotted firmware version; None if unparseable."""
    if not isinstance(firmware, str):
        return None
    parts = firmware.split("-")[0].split("+")[0].split(".")
    try:
        nums = tuple(int(p) for p in parts)
    except ValueError:
        return None
    if not nums or len(nums) > 4:
        return None
    nums = nums + (0,) * (len(want) - len(nums))
    return nums >= want


def claims_proposals(entries, a):
    """CLAIMED -> PROVEN proposals, each citing log line(s). A claim
    with no proving line is listed as NOT PROVEN, never upgraded.
    Any eligibility blocker makes every proposal ineligible; on
    top of that each claim has its own evidence gate, and the
    cited line must be the step record that attested the fact
    (not a later sample/envelope copy of it)."""
    steps, topics = a["steps"], a["topics"]

    def passed(step):
        e = steps.get(step)
        return e if e and e["record"].get("result") == "pass" else None

    def prop(claim, evidence_line, evidence_text, proven_text=None):
        eligible = evidence_line is not None \
            and not a.get("eligibility_blockers")
        return {"claim": claim, "line": evidence_line,
                "evidence": schema.scrub(evidence_text)[:512],
                "eligible": eligible,
                "proven_text": schema.scrub(
                    proven_text or claim)[:512]}

    props = []
    e = passed("T2")
    # The IP must be on the T2 record itself, attested two ways.
    t2_ip = e["record"].get("observed_ip") if e else None
    t2_meas_ip = _meas(e).get("robot_ip") if e else None
    ip_ok = t2_ip == "192.168.12.1" and t2_meas_ip == t2_ip
    props.append(prop(
        "AP IP is 192.168.12.1",
        e["line"] if e and ip_ok else None,
        f"T2 pass, observed_ip={_s(t2_ip)}, "
        f"robot_ip measurement={_s(t2_meas_ip)}"
        if e else "no T2 pass",
        f"AP IP observed {t2_ip} on this unit (fw {a['firmware']})"
        if ip_ok else None))
    e2, e3 = passed("T2"), passed("T3")
    t2_hs = e2["record"].get("handshake") if e2 else None
    t2_path = t2_hs.get("path") if isinstance(t2_hs, dict) else None
    webrtc_ok = bool(e2 and e3 and t2_path in ("ap", "sta-l")
                     and _meas(e2).get("busy_error") is False)
    props.append(prop(
        "Unofficial WebRTC route can reach this Air (read-only)",
        e3["line"] if webrtc_ok else None,
        "T2 connect + T3 sportmodestate stream pass, "
        f"path={_s(t2_path)}" if e2 and e3
        else "T2/T3 not both pass",
        f"WebRTC read-only connect + state stream on this Air, "
        f"fw {a['firmware']}, path {t2_path}"))
    e1 = passed("T1")
    t1_hs = e1["record"].get("handshake") if e1 else None
    t1_aes = t1_hs.get("aes_path") if isinstance(t1_hs, dict) \
        else None
    aes_ok = bool(
        e1 and t1_aes == "aes_key_stored_0600"
        and _meas(e1).get("aes_required") is True
        and _meas(e1).get("aes_stored_0600") is True
        and _firmware_at_least(a["firmware"]) is True)
    props.append(prop(
        "AES key required on fw >=1.1.15 and stored 0600",
        e1["line"] if aes_ok else None,
        f"T1 pass, aes_path={_s(t1_aes)}, fw={a['firmware']}",
        f"AES path {t1_aes} on fw {a['firmware']} "
        "(key itself never logged)"))
    cam = a["camera"]
    cam_lat_p95 = cam["latency_ms"]["p95"]
    cam_sample_ok = _rate_distribution_ok(
        cam["fps_measured"], cam.get("sample_count", 0),
        cam.get("sample_span_s", 0.0), cam.get("gap_ms"))
    # Sample evidence, when present, must pass on its own; an
    # attested rate cannot launder a bursty/tiny sample set.
    cam_rate_ok = cam_sample_ok if cam.get("sample_count") \
        else cam["fps_source"] == "attested T4"
    cam_ok = cam["width"] == 1280 and cam["height"] == 720 \
        and not cam.get("sizes_mixed") \
        and cam["fps_measured"] is not None \
        and 13 <= cam["fps_measured"] <= 17 and passed("T4") \
        and cam_rate_ok \
        and cam_lat_p95 is not None \
        and cam_lat_p95 <= CAMERA_LATENCY_LIMIT_MS
    props.append(prop(
        "Camera is 720p15",
        cam["line"] if cam_ok else None,
        (f"measured {cam['width']}x{cam['height']} @ "
         f"{cam['fps_measured']:.2f} fps ({cam['fps_source']}, "
         f"n={cam.get('sample_count', 0)}, latency p95 "
         f"{cam_lat_p95} ms"
         + (", mixed sizes" if cam.get("sizes_mixed") else "")
         + ")") if cam["fps_measured"] is not None else "fps n/a",
        f"Camera measured {cam['width']}x{cam['height']} @ "
        f"{cam['fps_measured']:.1f} fps, latency p95 "
        f"{cam_lat_p95} ms (fw {a['firmware']})"
        if cam["fps_measured"] is not None else None))
    vox = a["voxel"]
    vox_sample_ok = _rate_distribution_ok(
        vox["rate_hz"], vox.get("sample_count", 0),
        vox.get("sample_span_s", 0.0), vox.get("gap_ms"))
    vox_rate_ok = vox_sample_ok if vox.get("sample_count") \
        else vox["rate_source"] == "attested T5"
    appearance = vox["appearance_p95_s"]
    vox_ok = vox["rate_hz"] is not None \
        and 6 <= vox["rate_hz"] <= 8 and passed("T5") \
        and vox_rate_ok \
        and vox.get("gaps_over_stale", 0) == 0 \
        and appearance is not None and 0 < appearance \
        <= APPEARANCE_P95_LIMIT_S \
        and vox["clearing_p95_s"] is not None \
        and vox["clearing_p95_s"] <= CLEARING_P95_LIMIT_S \
        and vox["ghost_max_s"] is not None \
        and vox["ghost_max_s"] <= GHOST_MAX_LIMIT_S
    props.append(prop(
        "LiDAR/voxel rate ~7 Hz",
        vox["line"] if vox_ok else None,
        (f"measured voxel rate {vox['rate_hz']:.2f} Hz "
         f"({vox['rate_source']}, n={vox.get('sample_count', 0)}), "
         f"appearance p95 {appearance} s, clearing p95 "
         f"{vox['clearing_p95_s']} s, ghost max "
         f"{vox['ghost_max_s']} s")
        if vox["rate_hz"] is not None else "voxel rate n/a",
        f"Voxel rate measured {vox['rate_hz']:.2f} Hz stationary, "
        f"appearance p95 {appearance} s "
        f"(fw {a['firmware']}; walking rate still UNKNOWN)"
        if vox["rate_hz"] is not None else None))
    raw_cloud = any("utlidar/cloud" in t for t in topics)
    # "Not raw cloud" is a claim about the observed stream: it
    # needs actual voxel samples, not an attested topic string.
    raw_ok = bool(vox["topic"] and vox.get("sample_count")
                  and not raw_cloud and passed("T5"))
    props.append(prop(
        "WebRTC forwards compressed voxel map, not raw "
        "rt/utlidar/cloud",
        vox["line"] if raw_ok else None,
        f"voxel topic={_s(vox['topic'])}, voxel samples="
        f"{vox.get('sample_count', 0)}, raw cloud samples="
        f"{'present' if raw_cloud else 'absent'}",
        f"Voxel map on {vox['topic']}; no raw cloud topic observed"))
    pose_topics = [t for t in topics if t in schema.POSE_TOPICS]
    ps = a["pose_samples"]
    pose_ok = bool(
        ps and ps["topic"] == "rt/utlidar/robot_pose"
        and ps["samples"] >= MIN_POSE_SAMPLES
        and ps["duration_s"] >= MIN_POSE_SPAN_S
        and ps["max_displacement_m"] < MAX_POSE_DRIFT_M
        and ps["yaw_range_deg"] < MAX_POSE_YAW_DEG)
    props.append(prop(
        "Lidar pose rt/utlidar/robot_pose + sport odometry exist",
        ps["first_line"] if pose_ok else None,
        f"pose topics sampled: {pose_topics or 'none'}"
        + (f", n={ps['samples']}, {ps['duration_s']:.1f} s, "
           f"drift {ps['max_displacement_m']:.3f} m/"
           f"{ps['yaw_range_deg']:.1f} deg" if ps else ""),
        f"rt/utlidar/robot_pose sampled; stationary drift "
        f"{ps['max_displacement_m']:.3f} m / {ps['yaw_range_deg']:.1f} "
        f"deg over {ps['duration_s']:.0f} s"
        if ps else None))
    return props

def _fmt(v, nd=3, suffix=""):
    return "n/a" if v is None else f"{v:.{nd}f}{suffix}"


def render_report(a, props, log_name, log_sha):
    L = []
    if a["synthetic"]:
        L += ["> **SYNTHETIC / MOCK LOG -- NOT ROBOT DATA.** Numbers "
              "below exercise the analyzer only and prove nothing "
              "about a real Air.", ""]
    L += ["# First-boot analysis", "",
          f"- Log: `{_md(log_name)}` (sha256 "
          f"`{_s(str(log_sha)[:16])}...`, "
          f"{a['record_count']} records, schema v1)",
          f"- Firmware: {_md(a['firmware'])} | serial "
          f"hash: {a['serial_hash'] or 'not recorded'} | observed "
          f"IP: {a['observed_ip'] or 'not recorded'}",
          f"- Handshake: "
          f"{json.dumps(schema.scrub_record(a['handshake']), sort_keys=True)}",
          f"- **Verdict: {schema.scrub(a['verdict'])}**", "",
          f"> **Untampered-log caveat:** {UNTAMPERED_CAVEAT}", ""]
    if a.get("eligibility_blockers"):
        L += ["## CLAIMS eligibility: BLOCKED", ""]
        L += [f"- {_md(b)}"
              for b in a["eligibility_blockers"][:MAX_RENDER_ROWS]]
        if len(a["eligibility_blockers"]) > MAX_RENDER_ROWS:
            L.append(f"- ... and {len(a['eligibility_blockers']) - MAX_RENDER_ROWS} more blocker(s) truncated")
        L += [""]
    if a["problems"]:
        L += ["## Log problems", ""]
        L += [f"- line {p['line']}: {_md(p['message'])}"
              for p in a["problems"][:MAX_RENDER_ROWS]]
        if len(a["problems"]) > MAX_RENDER_ROWS:
            L.append(f"- ... and {len(a['problems']) - MAX_RENDER_ROWS} more problem(s) truncated")
        L += [""]
    L += ["## Steps", "",
          "| Step | Result | Log line |", "|---|---|---|"]
    for e in a.get("step_records", [])[:MAX_RENDER_ROWS]:
        L.append(f"| {_md(e['record'].get('step'))} "
                 f"| {_md(e['record'].get('result'))} "
                 f"| {e['line']} |")
    if not a.get("step_records"):
        L.append("| (none) | | |")
    L += ["", "## Topics (sample-measured rate / jitter)", "",
          "| Topic | n | Rate Hz | Gap p50/p95/p99/max ms | "
          "Jitter sd ms | Payload p50/p95 B | Lines |",
          "|---|---|---|---|---|---|---|"]
    for t, s in list(a["topics"].items())[:MAX_RENDER_ROWS]:
        g, p = s["gap_ms"], s["payload_bytes"]
        L.append(
            f"| `{_md(t)}` | {s['count']} | "
            f"{_fmt(s['rate_hz'],2)} "
            f"| {_fmt(g['p50'],1)}/{_fmt(g['p95'],1)}/"
            f"{_fmt(g['p99'],1)}/{_fmt(g['max'],1)} "
            f"| {_fmt(s['jitter_ms'],1)} "
            f"| {_fmt(p['p50'],0)}/{_fmt(p['p95'],0)} "
            f"| {s['first_line']}-{s['last_line']} |")
    if not a["topics"]:
        L.append("| (no sample records -- attested rates only) "
                 "| | | | | | |")
    cam, vox, ps = a["camera"], a["voxel"], a["pose_samples"]
    L += ["", "## Camera", "",
          f"- Size {cam['width']}x{cam['height']}, fps "
          f"{_fmt(cam['fps_measured'],2)} "
          f"({_md(cam['fps_source'])}), "
          f"latency p50/p95/max ms "
          f"{_fmt(cam['latency_ms']['p50'],0)}/"
          f"{_fmt(cam['latency_ms']['p95'],0)}/"
          f"{_fmt(cam['latency_ms']['max'],0)} "
          f"(log line {cam['line']})",
          "", "## Voxel", "",
          f"- Topic `{_md(vox['topic'])}`, rate "
          f"{_fmt(vox['rate_hz'],2)} Hz "
          f"({_md(vox['rate_source'])}), "
          "appearance p95 "
          f"{_fmt(vox['appearance_p95_s'],3)} s, clearing p95 "
          f"{_fmt(vox['clearing_p95_s'],3)} s, ghost max "
          f"{_fmt(vox['ghost_max_s'],3)} s (log line {vox['line']})"]
    if vox["payload_bytes"]:
        p, pc = vox["payload_bytes"], vox["point_count"]
        L.append(f"- Payload p50/p95/max B {_fmt(p['p50'],0)}/"
                 f"{_fmt(p['p95'],0)}/{_fmt(p['max'],0)}; points/frame "
                 f"p50/p95 {_fmt(pc['p50'],0)}/{_fmt(pc['p95'],0)}")
    L += ["", "## Pose drift", ""]
    if ps:
        L.append(f"- `{_md(ps['topic'])}`: "
                 f"{ps['samples']} samples over "
                 f"{ps['duration_s']:.1f} s, max displacement "
                 f"{ps['max_displacement_m']:.3f} m, end "
                 f"{ps['end_displacement_m']:.3f} m, yaw range "
                 f"{ps['yaw_range_deg']:.2f} deg, "
                 f"{_fmt(ps['drift_m_per_min'],3)} m/min "
                 f"(log lines {ps['first_line']}-{ps['last_line']})")
    elif a["pose_section"]:
        e, sec = a["pose_section"]
        known = {k: sec[k] for k in sorted(sec)
                 if k in schema._SECTION_KEYS["pose"]}
        L.append(f"- Attested only (log line {e['line']}): "
                 f"{json.dumps(schema.scrub_record(known), sort_keys=True, default=str)}")
    else:
        L.append("- No pose samples or attested pose section.")
    L += ["", "## Stop margin recomputed (measured vs assumed)", "",
          f"Assumed placeholders (patrol_os/obstacle.py): sensor "
          f"{ASSUMED['sensor_latency_s']:.2f} s, command "
          f"{ASSUMED['command_latency_s']:.2f} s, brake "
          f"{ASSUMED['brake_mps2']:.2f} m/s^2, base "
          f"{ASSUMED['base_margin_m']:.2f} m. Measured sensor latency: "
          f"{_fmt(a['measured_sensor_s'],3)} s ({a['sensor_basis']}). "
          f"Effective sensor used: "
          f"{_fmt(a['effective_sensor_s'],3)} s (measured may raise, "
          "never shrink; command/brake stay assumed until T7).", "",
          "| Speed m/s | Assumed stop m | Measured-latency stop m "
          "| Delta m |", "|---|---|---|---|"]
    for m in a["margins"]:
        L.append(f"| {m['speed_mps']:.1f} | {m['assumed_m']:.3f} "
                 f"| {_fmt(m['measured_m'],3)} "
                 f"| {_fmt(m['delta_m'],3)} |")
    L += ["", f"**Verdict: {schema.scrub(a['verdict'])}**", "",
          "## Errors in log", ""]
    L += [f"- line {e['line']} "
          f"[{_md(e.get('step'))}] "
          f"{_md(e.get('message',''))}"
          for e in a["errors"][:MAX_RENDER_ROWS]] or ["- none"]
    if len(a["errors"]) > MAX_RENDER_ROWS:
        L.append(f"- ... and {len(a['errors']) - MAX_RENDER_ROWS} "
                 "more error(s) truncated")
    L += ["", "## CLAIMS proposals (propose only -- never auto-applied)",
          ""]
    for p in props:
        state = ("ELIGIBLE" if p["eligible"] else
                 "NOT ELIGIBLE" + (" (SYNTHETIC log)"
                                    if a["synthetic"] else ""))
        cite = f"log line {p['line']}" if p["line"] else "no proving line"
        L.append(f"- [{state}] {p['claim']} -- "
                 f"{cite}: {_md(p['evidence'])}")
    L += ["", "See the companion .diff for the proposed ledger edit. "
          "A human must review and apply it; this tool never writes "
          "docs/CLAIMS.md.", "",
          f"Untampered-log caveat: {UNTAMPERED_CAVEAT}", ""]
    return "\n".join(L)


def render_claims_diff(props, a, log_name):
    log_name = _md(log_name)
    L = ["# PROPOSED CLAIMS.md changes -- DO NOT AUTO-APPLY",
         f"# Source log: {log_name}"
         + ("  [SYNTHETIC -- proves nothing, apply NOTHING]"
            if a["synthetic"] else ""),
         "# Review each cited log line, then edit docs/CLAIMS.md "
         "by hand.",
         f"# Untampered-log caveat: {UNTAMPERED_CAVEAT}"]
    for b in a.get("eligibility_blockers", []):
        L.append(f"# Eligibility blocker: {_s(b)}")
    L.append("")
    eligible = [p for p in props if p["eligible"]]
    if not eligible:
        L.append("# No CLAIMED -> PROVEN moves are eligible from "
                 "this log.")
    for p in eligible:
        L += ["--- a/docs/CLAIMS.md", "+++ b/docs/CLAIMS.md",
              "@@ CLAIMED -> PROVEN (proposed) @@",
              f"- | {p['claim']} | ... |",
              f"+ | {_md(p['proven_text'])} | {log_name} "
              f"line {p['line']}: {_md(p['evidence'])} |",
              ""]
    for p in props:
        if not p["eligible"]:
            L.append(f"# stays CLAIMED/UNKNOWN: {p['claim']} "
                     f"({_s(p['evidence'])}"
                     + (f", would cite line {p['line']}"
                        if p["line"] else "") + ")")
    return "\n".join(L) + "\n"


def replay_events(entries):
    """ReplayAdapter-compatible events from samples. Pose/battery
    only where logged; voxels only where voxel_points were logged
    (never invented). t is seconds from the first sample."""
    samples = [e["record"] for e in entries
               if isinstance(e, dict)
               and isinstance(e.get("record"), dict)
               and e["record"].get("record_type") == "sample"
               and _mono_ok(e["record"].get("rx_mono_ns"))]
    if not samples:
        return []
    samples.sort(key=lambda r: r["rx_mono_ns"])
    t0 = samples[0]["rx_mono_ns"]
    events = []
    voxel_points_written = 0
    for r in samples:
        ev = {"t": (r["rx_mono_ns"] - t0) / 1e9,
              "_synthetic": bool(r.get("synthetic")),
              "_topic": _clean(r.get("topic"))}
        pose = r.get("pose_xyz_yaw")
        if isinstance(pose, list) and len(pose) == 4 and all(
                _num_range(c, -10000, 10000) is not None
                for c in pose):
            ev["pose"] = [pose[0], pose[1], pose[3]]
        battery = _num_range(r.get("battery_pct"), 0, 100)
        if battery is not None:
            ev["battery"] = battery
        vp = r.get("voxel_points")
        if isinstance(vp, list) and len(vp) <= 1000000 \
                and voxel_points_written + len(vp) \
                <= MAX_REPLAY_VOXEL_POINTS and all(
                isinstance(pt, (list, tuple)) and len(pt) == 3
                and all(_num_range(c, -10000, 10000) is not None
                        for c in pt) for pt in vp):
            ev["voxels"] = [list(pt) for pt in vp]
            voxel_points_written += len(vp)
        if len(ev) > 3:
            events.append(ev)
    return events


def _same_file(a, b):
    """True if a and b name the same file: identical realpath
    (symlinks, ./, ..) or same inode via hardlink. A not-yet-
    existing output can only alias by realpath."""
    if not a or not b:
        return False
    if os.path.realpath(a) == os.path.realpath(b):
        return True
    try:
        return os.path.exists(a) and os.path.exists(b) \
            and os.path.samefile(a, b)
    except OSError:
        return False


def _open_outputs(paths, protected):
    """Open every output WITHOUT truncating, verify each opened
    inode against the protected files, the input log and the
    other outputs, and only then hand back fds for truncation +
    writing. This closes the check-then-open race: swapping a
    path for a symlink/hardlink to CLAIMS.md after the realpath
    pre-check is caught on the fd, before any byte is truncated.
    Returns (fds, None) or (None, refusal_reason)."""
    protected_inodes = set()
    for path in protected:
        try:
            st = os.stat(path)
            protected_inodes.add((st.st_dev, st.st_ino))
        except OSError:
            pass
    fds, seen = [], set()
    for path in paths:
        try:
            os.makedirs(os.path.dirname(os.path.abspath(path)),
                        exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
        except OSError as e:
            for open_fd in fds:
                os.close(open_fd)
            return None, f"cannot open output ({e.strerror})"
        st = os.fstat(fd)
        inode = (st.st_dev, st.st_ino)
        if inode in protected_inodes or inode in seen:
            os.close(fd)
            for open_fd in fds:
                os.close(open_fd)
            return None, ("output aliases a protected file, the "
                          "input log, or another output "
                          "(symlink/hardlink)")
        seen.add(inode)
        fds.append(fd)
    return fds, None


def main(argv=None):
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("log", help="first-boot JSONL log (schema v1)")
    p.add_argument("--report", default=os.path.join(
        repo, "docs", "reports", "first-boot-analysis.md"))
    p.add_argument("--claims-diff", default=os.path.join(
        repo, "docs", "reports", "first-boot-claims-proposed.diff"))
    p.add_argument("--replay-out", default=None,
                   help="also write ReplayAdapter JSONL here")
    a = p.parse_args(argv)
    # Propose-only: the ledgers are never analyzer outputs, by any
    # path spelling, symlink or hardlink.
    protected = [os.path.join(repo, "docs", "CLAIMS.md"),
                 os.path.join(repo, "docs", "STATUS.md"),
                 a.log]
    outputs = [o for o in (a.report, a.claims_diff, a.replay_out)
               if o]
    for out in outputs:
        for guard in protected:
            if _same_file(out, guard):
                print("REFUSED: analyzer proposes CLAIMS changes, "
                      "it never writes docs/CLAIMS.md, "
                      "docs/STATUS.md or the input log (including "
                      "via symlink/hardlink)", file=sys.stderr)
                return 2
    for i, out in enumerate(outputs):
        if any(_same_file(out, other)
               for other in outputs[i + 1:]):
            print("REFUSED: report/claims-diff/replay outputs "
                  "must be different files", file=sys.stderr)
            return 2
    try:
        entries, problems, sha = load_log(a.log)
    except OSError as e:
        print(f"ERROR: cannot read log ({e.strerror})",
              file=sys.stderr)
        return 2
    analysis = analyze(entries, problems)
    props = claims_proposals(entries, analysis)
    texts = []
    if a.report:
        texts.append(render_report(analysis, props,
                                   os.path.basename(a.log), sha))
    if a.claims_diff:
        texts.append(render_claims_diff(
            props, analysis, os.path.basename(a.log)))
    events = replay_events(entries) if a.replay_out else []
    if a.replay_out:
        texts.append("".join(json.dumps(ev) + "\n"
                             for ev in events))
    fds, refusal = _open_outputs(outputs, protected)
    if refusal:
        print(f"REFUSED: {refusal}", file=sys.stderr)
        return 2
    for path, fd, text in zip(outputs, fds, texts):
        with os.fdopen(fd, "w") as f:
            f.truncate(0)
            f.write(text)
        suffix = f" ({len(events)} replay events)" \
            if path == a.replay_out else ""
        print(f"wrote {path}{suffix}")
    print(("SYNTHETIC " if analysis["synthetic"] else "")
          + schema.scrub(analysis["verdict"]))
    print(f"claims proposals eligible: "
          f"{sum(p['eligible'] for p in props)}/{len(props)} "
          "(proposed only, CLAIMS.md untouched)")
    return 1 if analysis["problems"] else 0

if __name__ == "__main__":
    raise SystemExit(main())

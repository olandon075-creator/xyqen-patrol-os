#!/usr/bin/env python3
"""First-boot log schema v1 -- the contract tools/first_boot.py writes
and tools/analyze_first_boot.py ingests. See docs/FIRST-BOOT-LOG-SCHEMA.md.

Safety rules enforced here, at write time:
  * serial numbers are NEVER logged raw -- only `serial_hash`
    ("sha256:" + first 16 hex of sha256(serial)); correlation only.
  * secret-bearing keys (aes_key, password, token, serial, ...) are
    rejected anywhere in a record, nested included.
  * every string is scrubbed for secret-looking tokens before write.
  * motion_sent must be False; this logger never drives a robot.
  * synthetic/mock records must say so (`synthetic: true`), so the
    analyzer can refuse to promote CLAIMS on fabricated data.
"""
import hashlib, json, math, re, unicodedata
from datetime import datetime

SCHEMA_VERSION = 1

RECORD_TYPES = ("step_result", "sample", "session_header", "error")
SOURCES = ("mock-simulation", "operator-attestation", "capture",
           "SYNTHETIC-fixture")
HANDSHAKE_PATHS = ("ap", "sta-l", "remote", "unknown")
AES_PATHS = ("not_required_fw_lt_1.1.15", "aes_key_stored_0600",
             "aes_required_missing", "unknown")

# Keys that must never appear in a log record (raw secrets / serial).
# Matching is by key *component* (split on _/-/camelCase), so
# unitree_aes_128_key, my_password_value, apiKey and authTokenValue
# are all forbidden, not just the exact names below. The exact-name
# set is kept for the schema doc / backwards compatibility.
FORBIDDEN_KEYS = frozenset({
    "serial", "serial_number", "aes_key", "aeskey", "password",
    "passwd", "pwd", "psk", "token", "api_key", "secret",
    "secret_key", "private_key", "credential", "credentials",
    "authorization", "cookie", "session_token",
})
_FORBIDDEN_COMPONENTS = frozenset({
    "password", "passwd", "pwd", "psk", "token", "secret",
    "credential", "credentials", "authorization", "cookie",
    "auth", "key", "private",
})
# Legitimate schema keys whose components would otherwise trip the
# component rule (serial_hash is a hash, session_id an identifier,
# aes_* here describe the key's storage, never the key itself).
_ALLOWED_COMPONENT_KEYS = frozenset({
    "serial_hash", "session_id", "aes_path", "aes_required",
    "aes_stored_0600",
})

# Typed measurement fields (runbook log_fields). Single source for
# guided-prompt validation (tools/first_boot.py) and schema ranges.
MEASUREMENT_BOOL_FIELDS = frozenset({
    "update_declined", "auto_update_off", "app_control_ok",
    "aes_required", "aes_stored_0600", "wan_blocked", "app_closed",
    "busy_error", "axes_verified", "pose_continuity_ok", "stand_ok",
    "graded_stop_ok", "damp_at_standstill_ok", "fell", "deadman_ok",
    "dashboard_estop_ok", "ctrlc_ok", "controller_ok", "auto_resume",
    "contact", "loop_completed", "mount_ok",
})
# field -> (min, max, integer-only)
MEASUREMENT_RANGES = {
    "connect_seconds": (0, 3600, False),
    "state_hz": (0, 1000, False),
    "battery_pct": (0, 100, False),
    "disconnects": (0, 100000, True),
    "width": (16, 16384, True),
    "height": (16, 16384, True),
    "fps": (0, 240, False),
    "latency_ms": (0, 60000, False),
    "voxel_hz": (0, 1000, False),
    "points_per_frame": (0, 10000000, True),
    "appearance_p95_s": (0, 3600, False),
    "clearing_p95_s": (0, 3600, False),
    "ghost_max_s": (0, 3600, False),
    "pose_stationary_drift_m": (0, 1000, False),
    "pose_second_mark_delta_m": (0, 100, False),
    "pose_second_mark_tape_m": (0, 100, False),
    "moving_drift_m": (0, 1000, False),
    "moving_drift_deg": (0, 3600, False),
    "falls": (0, 100000, True),
    "halt_distance_m": (0, 100, False),
    "halt_time_s": (0, 3600, False),
    "repeats_passed": (0, 1000, True),
    "speed_mps": (0, 10, False),
    "link_kill_halt_m": (0, 100, False),
    "link_kill_halt_s": (0, 3600, False),
    "stop_gap_m": (0, 100, False),
    "final_drift_m": (0, 1000, False),
    "battery_used_pct": (0, 100, False),
}
MEASUREMENT_ENUM_FIELDS = {
    "mode_ap_or_sta": ("ap", "sta-l", "sta"),
    "moving_drift_status": ("measured", "blocked", "failed"),
    "estop_latch_scope": ("server", "per-browser", "browser", "none"),
}
MEASUREMENT_STRING_FIELDS = frozenset({"firmware", "mode", "robot_ip"})
# Fields where an explicit n/a (logged as null) is a legitimate
# attestation on a pass; every other log field must be typed.
MEASUREMENT_NA_FIELDS = frozenset({
    "aes_stored_0600", "moving_drift_m", "moving_drift_deg",
})

# Runbook log_fields per step (tools/first_boot.py STEPS is the
# operator-facing copy; a sync test keeps the two identical). A
# passing T0-T5 attestation must carry every field typed and
# non-null (MEASUREMENT_NA_FIELDS excepted) or the analyzer will
# not promote any CLAIMS proposal from the log.
STEP_LOG_FIELDS = {
    "T0": ("firmware", "update_declined", "auto_update_off",
           "app_control_ok"),
    "T1": ("aes_required", "aes_stored_0600", "wan_blocked",
           "app_closed"),
    "T2": ("mode_ap_or_sta", "robot_ip", "connect_seconds",
           "busy_error"),
    "T3": ("state_hz", "battery_pct", "mode", "disconnects"),
    "T4": ("width", "height", "fps", "latency_ms"),
    "T5": ("voxel_hz", "points_per_frame", "axes_verified",
           "appearance_p95_s", "clearing_p95_s", "ghost_max_s",
           "pose_stationary_drift_m", "pose_continuity_ok",
           "pose_second_mark_delta_m", "pose_second_mark_tape_m",
           "moving_drift_m", "moving_drift_deg",
           "moving_drift_status"),
    "T6": ("stand_ok", "graded_stop_ok", "damp_at_standstill_ok",
           "falls"),
    "T7": ("halt_distance_m", "halt_time_s", "repeats_passed",
           "speed_mps"),
    "T8": ("link_kill_halt_m", "link_kill_halt_s", "fell"),
    "T9": ("deadman_ok", "dashboard_estop_ok", "ctrlc_ok",
           "controller_ok", "auto_resume", "estop_latch_scope"),
    "T10": ("stop_gap_m", "repeats_passed", "contact"),
    "T11": ("loop_completed", "final_drift_m", "battery_used_pct",
            "mount_ok"),
}

# Host monotonic ns: a signed-64 ceiling. Anything larger is not a
# monotonic clock reading; it is an overflow/crash attempt against
# float conversion in the analyzer.
MAX_MONO_NS = 2 ** 63 - 1
MAX_NESTING_DEPTH = 32

# Canonical topics the schema knows how to summarise. Unknown topics
# are still logged/analysed generically; these names drive the
# voxel / pose / camera sections of the analysis.
VOXEL_TOPICS = ("rt/utlidar/voxel_map", "voxel_map", "lidar_voxel")
POSE_TOPICS = ("rt/utlidar/robot_pose", "rt/sportmodestate",
               "rt/lf/sportmodestate")
CAMERA_TOPICS = ("camera", "rt/camera", "video")

_URL_USERINFO_RE = re.compile(
    r"(\b[a-z][a-z0-9+.-]*://)[^/@\s]+@", re.I)
# Authorization with ANY scheme ("Token x", "Basic x", bare "x"):
# the scheme word is not the secret, the credential after it is.
_AUTH_RE = re.compile(
    r"(?i)\b(authorization\s*:\s*)(?:\S+\s+)?\S+"
    r"|\b(bearer\s+)\S+")
_VALUE = r"(?:\"[^\"]*\"|'[^']*'|\S+)"
# Env-style assignment: LABEL=value / LABEL: value where the label
# carries a secret component (UNITREE_AES_128_KEY=..., my_token=...,
# x-api-key: ..., unitree.aes.key=...). Decided per-label in _env_sub.
_ENV_ASSIGN_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])(--?)?([A-Za-z][A-Za-z0-9_.-]{0,80})"
    r"(\s*[:=]\s*)(" + _VALUE + r")")
# JSON/dict-style quoted label: {"password": "x"}, 'api_key'='x'.
# The unquoted patterns above cannot see past the quote characters.
_QUOTED_ASSIGN_RE = re.compile(
    r"([\"'])([A-Za-z][A-Za-z0-9_.-]{0,80})\1(\s*[:=]\s*)("
    + _VALUE + r")")
# Prose forms: "password is hunter2", "AES key: abc", "psk xyz",
# "password_is_hunter2". The separator (is/was/:/=/bare space) is
# consumed with the label so the value itself is what gets redacted
# -- the old regex ate "is" as the value and leaked the secret.
_SECRET_PROSE_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_-])(--?)?"
    r"(api[\s_-]?key|secret[\s_-]?key|access[\s_-]?key|"
    r"private[\s_-]?key|aes(?:[\s_-]?\d+)?[\s_-]?key|"
    r"credentials?|password|passwd|pwd|psk|token|secret|auth|"
    r"session|cookie)"
    r"(?:\s*(?:[:=]|->)\s*|\s+(?:is|was)\s+|[_-](?:is|was)[_-]|\s+)"
    r"(" + _VALUE + r")")
_HEX_RE = re.compile(r"[0-9a-f]{32,}", re.I)
# JWTs, PEM blocks, prefixed API tokens and long base64/base64url
# blobs (an AES-128 key is 24 base64 chars with padding; a 32-byte
# secret is 44). Over-redaction of long opaque strings is fine.
_JWT_RE = re.compile(
    r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\b")
_PEM_RE = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?"
    r"(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.S)
_PREFIX_TOKEN_RE = re.compile(
    r"\b(?:sk|ghp|gho|ghu|ghs|ghr|github_pat|xox[baprs]|AKIA)"
    r"[-_][A-Za-z0-9_-]{8,}\b")
_B64_RE = re.compile(r"[A-Za-z0-9+/=_-]{24,}")
# Control chars (incl. ESC/newlines: report/diff/terminal
# injection) become spaces; zero-width/bidi format chars are
# deleted outright so pass<ZWSP>word collapses back to the label
# the secret patterns recognise.
_CONTROL_RE = re.compile("[\x00-\x1f\x7f-\x9f]")
_FORMAT_RE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
_SERIAL_HASH_RE = re.compile(r"^sha256:[0-9a-f]{16}$")
_IP_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")


def _key_components(key):
    """Split a key/label into lowercase components on _/-/space and
    camelCase boundaries: unitree_aes_128_key -> [unitree,aes,128,key],
    apiKey -> [api,key], monkey -> [monkey] (not a key)."""
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(key))
    s = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", "_", s)
    return [c for c in re.split(r"[^A-Za-z0-9]+", s.lower()) if c]


def _forbidden_component(key):
    """First forbidden component of a key name, or None. Exact
    allowlisted schema keys (serial_hash, session_id, aes_path...)
    are never forbidden; serial/session components are forbidden
    in any other combination."""
    k = str(key)
    if k.lower() in _ALLOWED_COMPONENT_KEYS:
        return None
    if k.lower() in FORBIDDEN_KEYS:
        return k.lower()
    for comp in _key_components(k):
        if comp in _FORBIDDEN_COMPONENTS \
                or comp in ("serial", "session"):
            return comp
    return None


def _label_is_secret(label):
    if label.lower() in _ALLOWED_COMPONENT_KEYS:
        return False
    return any(c in _FORBIDDEN_COMPONENTS
               or c in ("serial", "session")
               for c in _key_components(label))


def _env_sub(m):
    label = m.group(2)
    if _label_is_secret(label):
        return f"{label}=<redacted>"
    return m.group(0)


def _quoted_sub(m):
    label = m.group(2)
    if _label_is_secret(label):
        return f"{m.group(1)}{label}{m.group(1)}=<redacted>"
    return m.group(0)


def _b64_sub(m):
    """Redact a >=24-char opaque blob only when it looks like
    encoded key material (mixed case + digit, or +//= padding
    chars), so long plain filenames/words survive."""
    t = m.group(0)
    # '=' only counts as base64 padding at the very end; an
    # internal '=' is a label=value assignment (already handled
    # above), e.g. the legitimate aes_path=aes_key_stored_0600.
    if "=" in t.rstrip("="):
        return t
    # '/' alone is path-like (operator-attestation/capture), not
    # key material; '+' or trailing '=' padding is the tell.
    if any(c in t for c in "+=") or (
            any(c.islower() for c in t)
            and any(c.isupper() for c in t)
            and any(c.isdigit() for c in t)):
        return "<redacted>"
    return t


def scrub(text):
    """Redact secret-looking tokens. Over-redaction is acceptable.
    Non-strings are stringified by callers only for known scalars;
    here anything non-str becomes its str() (internal use)."""
    s = text if isinstance(text, str) else str(text or "")
    # NFKC folds fullwidth/compat label evasions (ｐａｓｓｗｏｒｄ)
    # to ASCII; control/format chars become spaces so a log string
    # can never inject report/diff lines or terminal escapes.
    s = unicodedata.normalize("NFKC", s)
    s = _FORMAT_RE.sub("", s)
    s = _CONTROL_RE.sub(" ", s)
    s = _PEM_RE.sub("<redacted>", s)
    s = _URL_USERINFO_RE.sub(r"\1<redacted>@", s)
    s = _AUTH_RE.sub(
        lambda m: (m.group(1) or m.group(2)) + "<redacted>", s)
    s = _QUOTED_ASSIGN_RE.sub(_quoted_sub, s)
    s = _ENV_ASSIGN_RE.sub(_env_sub, s)
    s = _SECRET_PROSE_RE.sub(
        lambda m: f"{m.group(2)}=<redacted>", s)
    s = _JWT_RE.sub("<redacted>", s)
    s = _PREFIX_TOKEN_RE.sub("<redacted>", s)
    s = _HEX_RE.sub("<redacted>", s)
    s = _B64_RE.sub(_b64_sub, s)
    return s


def is_valid_ip(v):
    return isinstance(v, str) and bool(_IP_RE.match(v)) and all(
        int(o) <= 255 for o in v.split("."))


def hash_serial(serial):
    """Raw serial in, loggable hash out. Caller must drop the raw."""
    if serial is None or str(serial).strip() == "":
        return None
    digest = hashlib.sha256(str(serial).strip().encode()).hexdigest()
    return "sha256:" + digest[:16]


def scrub_record(obj, _depth=0):
    """Deep-copy with every string scrubbed, keys included (a
    crafted key is a rendered string too). Nesting past
    MAX_NESTING_DEPTH is replaced, never recursed into: a hostile
    record must not crash the writer/analyzer with RecursionError.
    Schema validation rejects such records anyway."""
    if _depth > MAX_NESTING_DEPTH:
        return "<redacted: nested too deeply>"
    if isinstance(obj, str):
        return scrub(obj)
    if isinstance(obj, dict):
        return {(scrub(k) if isinstance(k, str) else k):
                scrub_record(v, _depth + 1)
                for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [scrub_record(v, _depth + 1) for v in obj]
    return obj


# Field names safe to quote in validation messages. Anything else
# in a key path is rendered as <key>: a crafted log must not be
# able to smuggle a secret value out through an error message.
_KNOWN_FIELDS = frozenset({
    "schema_version", "record_type", "ts_utc", "ts", "rx_mono_ns",
    "session_id", "source", "synthetic", "motion_sent", "firmware",
    "serial_hash", "observed_ip", "driver_version", "handshake",
    "path", "aes_path", "con_notify_ms", "offer_ms", "ice_ms",
    "dtls_ms", "validation_ms", "connect_seconds", "busy_error",
    "topics", "topic", "rate_hz", "sample_count",
    "first_rx_mono_ns", "last_rx_mono_ns", "gap_p50_ms",
    "gap_p95_ms", "gap_p99_ms", "gap_max_ms", "payload_bytes_p50",
    "payload_bytes_p95", "payload_bytes_max", "camera", "width",
    "height", "fps_measured", "frame_count", "codec",
    "latency_ms_p50", "latency_ms_p95", "latency_ms_max", "voxel",
    "point_count_p50", "point_count_p95", "appearance_p95_s",
    "clearing_p95_s", "ghost_max_s", "traffic_saving", "pose",
    "stationary_drift_m", "stationary_drift_deg", "duration_s",
    "continuity_ok", "second_mark_delta_m", "second_mark_tape_m",
    "moving_drift_m", "moving_drift_deg", "moving_drift_status",
    "errors", "step", "code", "message", "title", "mode", "result",
    "note", "measurements", "payload_bytes", "point_count",
    "pose_xyz_yaw", "latency_ms", "battery_pct", "voxel_points",
} | MEASUREMENT_BOOL_FIELDS | set(MEASUREMENT_RANGES)
  | set(MEASUREMENT_ENUM_FIELDS) | MEASUREMENT_STRING_FIELDS)


def _safe_segment(key):
    k = str(key)
    return k if k in _KNOWN_FIELDS else "<key>"


def _forbidden_paths(obj):
    """Sanitized paths to forbidden keys: known field names only,
    the forbidden segment named by its forbidden component alone
    (measurements.<password>), never by its full crafted name.
    Iterative with depth/node caps: hostile nesting yields a
    '<too-deep>' marker instead of RecursionError. Returns
    (hits, too_deep)."""
    hits, too_deep = [], False
    stack = [(obj, "", 0)]
    nodes = 0
    while stack:
        node, path, depth = stack.pop()
        nodes += 1
        if nodes > 10_000_000:
            too_deep = True
            break
        if depth > MAX_NESTING_DEPTH:
            too_deep = True
            continue
        if isinstance(node, dict):
            for k, v in node.items():
                comp = _forbidden_component(k)
                if comp is not None:
                    seg = f"<{comp}>"
                    hits.append(f"{path}.{seg}" if path else seg)
                seg = _safe_segment(k)
                stack.append(
                    (v, f"{path}.{seg}" if path else seg,
                     depth + 1))
        elif isinstance(node, list):
            for i, v in enumerate(node):
                stack.append((v, f"{path}[{i}]", depth + 1))
    return hits, too_deep


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) \
        and math.isfinite(v)


def _range_err(errs, field, v, lo, hi, integer=False):
    """Append a field-name-only error if v is present but not a
    finite number in [lo, hi] (integer-valued if asked)."""
    if v is None:
        return
    if not _is_num(v) or not (lo <= v <= hi) \
            or (integer and int(v) != v):
        errs.append(f"{field} must be a number in range or null")


# Schema v1 is a closed contract: unrecognised keys are rejected,
# not carried. An innocuous-looking extra field is exactly where a
# secret (or a second, conflicting measurement) would be smuggled;
# extensions belong in a schema_version bump. Legacy top-level
# measurement aliases and `ts` stay allowed for pre-schema readers.
_ENVELOPE_KEYS = frozenset({
    "schema_version", "record_type", "ts_utc", "rx_mono_ns",
    "session_id", "source", "synthetic", "motion_sent", "firmware",
    "serial_hash", "observed_ip", "driver_version", "handshake",
    "topics", "camera", "voxel", "pose", "errors"})
_STEP_KEYS = frozenset({"step", "title", "mode", "result", "note",
                        "measurements", "ts"})
_SAMPLE_KEYS = frozenset({
    "topic", "payload_bytes", "point_count", "pose_xyz_yaw",
    "width", "height", "latency_ms", "battery_pct", "voxel_points"})
_LEGACY_KEYS = (MEASUREMENT_BOOL_FIELDS | set(MEASUREMENT_RANGES)
                | set(MEASUREMENT_ENUM_FIELDS)
                | MEASUREMENT_STRING_FIELDS)
_ALLOWED_TOP_KEYS = (_ENVELOPE_KEYS | _STEP_KEYS | _SAMPLE_KEYS
                     | _LEGACY_KEYS)
_HANDSHAKE_KEYS = frozenset({
    "path", "aes_path", "con_notify_ms", "offer_ms", "ice_ms",
    "dtls_ms", "validation_ms", "connect_seconds", "busy_error"})
_TOPIC_KEYS = frozenset({
    "topic", "rate_hz", "sample_count", "first_rx_mono_ns",
    "last_rx_mono_ns", "gap_p50_ms", "gap_p95_ms", "gap_p99_ms",
    "gap_max_ms", "payload_bytes_p50", "payload_bytes_p95",
    "payload_bytes_max"})
_SECTION_KEYS = {
    "camera": frozenset({
        "width", "height", "fps_measured", "frame_count", "codec",
        "latency_ms_p50", "latency_ms_p95", "latency_ms_max"}),
    "voxel": frozenset({
        "topic", "rate_hz", "frame_count", "payload_bytes_p50",
        "payload_bytes_p95", "payload_bytes_max", "point_count_p50",
        "point_count_p95", "appearance_p95_s", "clearing_p95_s",
        "ghost_max_s", "traffic_saving"}),
    "pose": frozenset({
        "topics", "stationary_drift_m", "stationary_drift_deg",
        "duration_s", "continuity_ok", "second_mark_delta_m",
        "second_mark_tape_m", "moving_drift_m", "moving_drift_deg",
        "moving_drift_status"}),
}
_ERROR_KEYS = frozenset({"step", "code", "message"})
_MEASUREMENT_KEYS = _LEGACY_KEYS


def _unknown_key_errs(errs, obj, allowed, prefix):
    if isinstance(obj, dict):
        for k in obj:
            if k not in allowed:
                errs.append(
                    f"{prefix}.{_safe_segment(k)} is not a "
                    "schema v1 field")


def _str_len_err(errs, field, v, max_len):
    if isinstance(v, str) and len(v) > max_len:
        errs.append(f"{field} exceeds {max_len} characters")


def parse_ts_utc(v):
    """Strict ts_utc -> aware datetime or None. Requires the 'T'
    separator, an explicit UTC offset, and a sane year: a naive,
    date-only, epoch or far-future timestamp is a labelling game,
    not a wall-clock reading. Intervals never use this field."""
    if not isinstance(v, str) or "T" not in v or len(v) > 64:
        return None
    try:
        dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None or not (2020 <= dt.year <= 2100):
        return None
    return dt


def _validate_measurements(errs, m, prefix):
    _unknown_key_errs(errs, m, _MEASUREMENT_KEYS, prefix)
    for k, v in m.items():
        if v is None or k not in _MEASUREMENT_KEYS:
            continue
        field = f"{prefix}.{_safe_segment(k)}"
        if k in MEASUREMENT_BOOL_FIELDS:
            if not isinstance(v, bool):
                errs.append(f"{field} must be bool or null")
        elif k in MEASUREMENT_RANGES:
            lo, hi, integer = MEASUREMENT_RANGES[k]
            _range_err(errs, field, v, lo, hi, integer)
        elif k in MEASUREMENT_ENUM_FIELDS:
            if v not in MEASUREMENT_ENUM_FIELDS[k]:
                errs.append(f"{field} has an unrecognised value")
        elif k == "robot_ip":
            if not is_valid_ip(v):
                errs.append(f"{field} must be a dotted-quad or null")
        elif k in MEASUREMENT_STRING_FIELDS:
            if not isinstance(v, str) or not v:
                errs.append(f"{field} must be a string or null")
            _str_len_err(errs, field, v, 256)


def validate_record(rec):
    """Return list of schema violations ([] = valid). Never raises.
    Messages name fields only -- record values are never quoted, so
    a crafted log cannot leak a secret through a validation error."""
    errs = []
    if not isinstance(rec, dict):
        return ["record is not a JSON object"]
    forbidden, too_deep = _forbidden_paths(rec)
    for p in forbidden:
        errs.append(f"forbidden secret/serial key at {p}")
    if too_deep:
        errs.append("record nested too deeply")
    _unknown_key_errs(errs, rec, _ALLOWED_TOP_KEYS, "record")
    if rec.get("schema_version") != SCHEMA_VERSION \
            or isinstance(rec.get("schema_version"), bool):
        errs.append(f"schema_version must be {SCHEMA_VERSION}")
    rt = rec.get("record_type")
    if rt not in RECORD_TYPES:
        errs.append("record_type has an unrecognised value")
    if parse_ts_utc(rec.get("ts_utc")) is None:
        errs.append("ts_utc must be ISO-8601 with T separator, "
                    "explicit UTC offset and sane year")
    mono = rec.get("rx_mono_ns")
    if mono is not None and not (isinstance(mono, int)
                                 and not isinstance(mono, bool)
                                 and 0 <= mono <= MAX_MONO_NS):
        errs.append("rx_mono_ns must be an int in monotonic "
                    "range or null")
    if not isinstance(rec.get("session_id"), str) \
            or not rec["session_id"]:
        errs.append("session_id required")
    _str_len_err(errs, "session_id", rec.get("session_id"), 128)
    if rec.get("source") not in SOURCES:
        errs.append("source has an unrecognised value")
    if not isinstance(rec.get("synthetic"), bool):
        errs.append("synthetic (bool) required -- mock/fixture data "
                    "must be labelled")
    if rec.get("source") in ("mock-simulation", "SYNTHETIC-fixture") \
            and rec.get("synthetic") is not True:
        errs.append("mock/SYNTHETIC source must set synthetic=true")
    if rec.get("motion_sent") is not False:
        errs.append("motion_sent must be false (logger never drives)")
    if not isinstance(rec.get("firmware"), str) or not rec["firmware"]:
        errs.append("firmware (string, 'unknown' if unrecorded) "
                    "required")
    _str_len_err(errs, "firmware", rec.get("firmware"), 64)
    if rec.get("driver_version") is not None and not isinstance(
            rec["driver_version"], str):
        errs.append("driver_version must be a string or null")
    _str_len_err(errs, "driver_version",
                 rec.get("driver_version"), 128)
    sh = rec.get("serial_hash")
    if sh is not None and not (isinstance(sh, str)
                               and _SERIAL_HASH_RE.match(sh)):
        errs.append("serial_hash must be 'sha256:<16 hex>' or null "
                    "(raw serials are never logged)")
    ip = rec.get("observed_ip")
    if ip is not None and not is_valid_ip(ip):
        errs.append("observed_ip must be a dotted-quad string or null")
    hs = rec.get("handshake")
    if not isinstance(hs, dict):
        errs.append("handshake object required")
    else:
        _unknown_key_errs(errs, hs, _HANDSHAKE_KEYS, "handshake")
        if hs.get("path") not in HANDSHAKE_PATHS:
            errs.append("handshake.path has an unrecognised value")
        if hs.get("aes_path") not in AES_PATHS:
            errs.append("handshake.aes_path has an unrecognised value")
        for k in ("con_notify_ms", "offer_ms", "ice_ms", "dtls_ms",
                  "validation_ms"):
            _range_err(errs, f"handshake.{k}", hs.get(k), 0, 600000)
        _range_err(errs, "handshake.connect_seconds",
                   hs.get("connect_seconds"), 0, 3600)
        if hs.get("busy_error") is not None \
                and not isinstance(hs["busy_error"], bool):
            errs.append("handshake.busy_error must be bool or null")
    topics = rec.get("topics")
    if not isinstance(topics, list):
        errs.append("topics (list, possibly empty) required")
    else:
        if len(topics) > 256:
            errs.append("topics list too long")
        for i, t in enumerate(topics[:256]):
            if not isinstance(t, dict) or not isinstance(
                    t.get("topic"), str) or not t["topic"]:
                errs.append(f"topics[{i}] needs a topic string")
                continue
            _unknown_key_errs(errs, t, _TOPIC_KEYS, f"topics[{i}]")
            _str_len_err(errs, f"topics[{i}].topic",
                         t.get("topic"), 256)
            _range_err(errs, f"topics[{i}].rate_hz",
                       t.get("rate_hz"), 0, 1000)
            for k in ("gap_p50_ms", "gap_p95_ms", "gap_p99_ms",
                      "gap_max_ms"):
                _range_err(errs, f"topics[{i}].{k}", t.get(k),
                           0, 3600000)
            for k in ("payload_bytes_p50", "payload_bytes_p95",
                      "payload_bytes_max"):
                _range_err(errs, f"topics[{i}].{k}", t.get(k),
                           0, 10000000)
            for k in ("sample_count", "first_rx_mono_ns",
                      "last_rx_mono_ns"):
                v = t.get(k)
                cap = 100000000 if k == "sample_count" \
                    else MAX_MONO_NS
                if v is not None and not (isinstance(v, int)
                                          and not isinstance(v, bool)
                                          and 0 <= v <= cap):
                    errs.append(f"topics[{i}].{k} must be an int "
                                "in range or null")
            first, last = t.get("first_rx_mono_ns"), \
                t.get("last_rx_mono_ns")
            if isinstance(first, int) and isinstance(last, int) \
                    and last < first:
                errs.append(f"topics[{i}] last_rx_mono_ns precedes "
                            "first_rx_mono_ns")
    _SECTION_RANGES = {
        "camera": {"width": (16, 16384, True),
                   "height": (16, 16384, True),
                   "fps_measured": (0, 240, False),
                   "frame_count": (0, 100000000, True),
                   "latency_ms_p50": (0, 60000, False),
                   "latency_ms_p95": (0, 60000, False),
                   "latency_ms_max": (0, 60000, False)},
        "voxel": {"rate_hz": (0, 1000, False),
                  "frame_count": (0, 100000000, True),
                  "payload_bytes_p50": (0, 10000000, False),
                  "payload_bytes_p95": (0, 10000000, False),
                  "payload_bytes_max": (0, 10000000, False),
                  "point_count_p50": (0, 10000000, False),
                  "point_count_p95": (0, 10000000, False),
                  "appearance_p95_s": (0, 3600, False),
                  "clearing_p95_s": (0, 3600, False),
                  "ghost_max_s": (0, 3600, False)},
        "pose": {"stationary_drift_m": (0, 1000, False),
                 "stationary_drift_deg": (0, 3600, False),
                 "duration_s": (0, 86400, False),
                 "second_mark_delta_m": (0, 100, False),
                 "second_mark_tape_m": (0, 100, False),
                 "moving_drift_m": (0, 1000, False),
                 "moving_drift_deg": (0, 3600, False)},
    }
    for section, ranges in _SECTION_RANGES.items():
        sec = rec.get(section)
        if not isinstance(sec, dict):
            errs.append(f"{section} object required")
            continue
        _unknown_key_errs(errs, sec, _SECTION_KEYS[section], section)
        for k, (lo, hi, integer) in ranges.items():
            _range_err(errs, f"{section}.{k}", sec.get(k),
                       lo, hi, integer)
    cam = rec.get("camera") if isinstance(rec.get("camera"), dict) \
        else {}
    if cam.get("codec") is not None \
            and not isinstance(cam["codec"], str):
        errs.append("camera.codec must be a string or null")
    _str_len_err(errs, "camera.codec", cam.get("codec"), 64)
    vox = rec.get("voxel") if isinstance(rec.get("voxel"), dict) \
        else {}
    for k in ("topic", "traffic_saving"):
        if vox.get(k) is not None and not isinstance(vox[k], str):
            errs.append(f"voxel.{k} must be a string or null")
        _str_len_err(errs, f"voxel.{k}", vox.get(k), 256)
    pose = rec.get("pose") if isinstance(rec.get("pose"), dict) else {}
    if pose.get("topics") is not None and not (
            isinstance(pose["topics"], list)
            and len(pose["topics"]) <= 64
            and all(isinstance(x, str) and len(x) <= 256
                    for x in pose["topics"])):
        errs.append("pose.topics must be a list of topic strings")
    if pose.get("continuity_ok") is not None and not isinstance(
            pose["continuity_ok"], bool):
        errs.append("pose.continuity_ok must be bool or null")
    if pose.get("moving_drift_status") is not None and pose[
            "moving_drift_status"] not in \
            MEASUREMENT_ENUM_FIELDS["moving_drift_status"]:
        errs.append("pose.moving_drift_status has an "
                    "unrecognised value")
    errs_list = rec.get("errors")
    if not isinstance(errs_list, list):
        errs.append("errors (list, possibly empty) required")
    else:
        if len(errs_list) > 1000:
            errs.append("errors list too long")
        for i, e in enumerate(errs_list[:1000]):
            if not isinstance(e, dict) or not isinstance(
                    e.get("message"), str):
                errs.append(f"errors[{i}] needs a message string")
                continue
            _unknown_key_errs(errs, e, _ERROR_KEYS, f"errors[{i}]")
            _str_len_err(errs, f"errors[{i}].message",
                         e.get("message"), 4096)
            for k in ("step", "code"):
                if e.get(k) is not None \
                        and not isinstance(e[k], str):
                    errs.append(f"errors[{i}].{k} must be a string "
                                "or null")
                _str_len_err(errs, f"errors[{i}].{k}", e.get(k), 64)
    if rt == "step_result":
        if not re.match(r"^T(?:[0-9]|1[01])$",
                        str(rec.get("step", ""))):
            errs.append("step_result step must be T0..T11")
        if rec.get("result") not in ("pass", "fail", "abort",
                                      "blocked"):
            errs.append("step_result result must be "
                        "pass|fail|abort|blocked")
        for k in ("title", "mode", "note"):
            if rec.get(k) is not None \
                    and not isinstance(rec[k], str):
                errs.append(f"{k} must be a string or null")
            _str_len_err(errs, k, rec.get(k),
                         4096 if k == "note" else 256)
        if rec.get("ts") is not None \
                and not isinstance(rec["ts"], str):
            errs.append("ts must be a string or null")
        _str_len_err(errs, "ts", rec.get("ts"), 64)
        if not isinstance(rec.get("measurements"), dict):
            errs.append("step_result measurements object required")
        else:
            _validate_measurements(errs, rec["measurements"],
                                   "measurements")
    # Legacy top-level log fields, when present on any record
    # type, obey the same typed ranges as measurements.
    legacy = {k: rec[k] for k in rec
              if k in MEASUREMENT_BOOL_FIELDS
              or k in MEASUREMENT_RANGES
              or k in MEASUREMENT_ENUM_FIELDS
              or k in MEASUREMENT_STRING_FIELDS}
    # firmware/mode are also envelope/step fields, already checked
    # above as strings; robot_ip and the rest get the typed check.
    legacy.pop("firmware", None)
    legacy.pop("mode", None)
    if legacy:
        _validate_measurements(errs, legacy, "record")
    if rt == "sample":
        if not isinstance(rec.get("topic"), str) or not rec["topic"]:
            errs.append("sample needs a topic string")
        _str_len_err(errs, "topic", rec.get("topic"), 256)
        if not isinstance(mono, int) or isinstance(mono, bool):
            errs.append("sample needs rx_mono_ns int (host "
                        "monotonic; wall clock never used for "
                        "intervals)")
        _range_err(errs, "payload_bytes", rec.get("payload_bytes"),
                   0, 10000000)
        _range_err(errs, "point_count", rec.get("point_count"),
                   0, 10000000)
        _range_err(errs, "width", rec.get("width"), 16, 16384, True)
        _range_err(errs, "height", rec.get("height"), 16, 16384,
                   True)
        _range_err(errs, "latency_ms", rec.get("latency_ms"),
                   0, 60000)
        _range_err(errs, "battery_pct", rec.get("battery_pct"),
                   0, 100)
        p = rec.get("pose_xyz_yaw")
        if p is not None and not (isinstance(p, list) and len(p) == 4
                                  and all(_is_num(x)
                                          and abs(x) <= 10000
                                          for x in p)):
            errs.append("pose_xyz_yaw must be [x,y,z,yaw] in range "
                        "or null")
        vp = rec.get("voxel_points")
        if vp is not None and not (
                isinstance(vp, list) and len(vp) <= 1000000 and all(
                    isinstance(pt, (list, tuple)) and len(pt) == 3
                    and all(_is_num(c) and abs(c) <= 10000
                            for c in pt) for pt in vp)):
            errs.append("voxel_points must be [[x,y,z],...] in "
                        "range or null")
    return errs


def base_record(*, record_type, ts_utc, rx_mono_ns, session_id, source,
                synthetic, firmware, serial_hash=None, observed_ip=None,
                handshake=None, topics=None, camera=None, voxel=None,
                pose=None, errors=None, driver_version=None):
    """Schema-complete record skeleton; nulls mean 'not measured',
    never an invented number."""
    return {
        "schema_version": SCHEMA_VERSION,
        "record_type": record_type,
        "ts_utc": ts_utc,
        "rx_mono_ns": rx_mono_ns,
        "session_id": session_id,
        "source": source,
        "synthetic": bool(synthetic),
        "motion_sent": False,
        "firmware": firmware or "unknown",
        "serial_hash": serial_hash,
        "observed_ip": observed_ip,
        "driver_version": driver_version,
        "handshake": handshake or {
            "path": "unknown", "aes_path": "unknown",
            "con_notify_ms": None, "offer_ms": None, "ice_ms": None,
            "dtls_ms": None, "validation_ms": None,
            "connect_seconds": None, "busy_error": None},
        "topics": topics or [],
        "camera": camera or {
            "width": None, "height": None, "fps_measured": None,
            "frame_count": None, "codec": None,
            "latency_ms_p50": None, "latency_ms_p95": None,
            "latency_ms_max": None},
        "voxel": voxel or {
            "topic": None, "rate_hz": None, "frame_count": None,
            "payload_bytes_p50": None, "payload_bytes_p95": None,
            "payload_bytes_max": None, "point_count_p50": None,
            "point_count_p95": None, "appearance_p95_s": None,
            "clearing_p95_s": None, "ghost_max_s": None,
            "traffic_saving": None},
        "pose": pose or {
            "topics": [], "stationary_drift_m": None,
            "stationary_drift_deg": None, "duration_s": None,
            "continuity_ok": None, "second_mark_delta_m": None,
            "second_mark_tape_m": None, "moving_drift_m": None,
            "moving_drift_deg": None, "moving_drift_status": None},
        "errors": errors or [],
    }


def write_log(records, path):
    """Scrub, validate, then write JSONL. Raises ValueError on any
    schema violation -- a log that leaks or lies is not written."""
    clean = []
    for i, rec in enumerate(records):
        rec = scrub_record(rec)
        problems = validate_record(rec)
        if problems:
            raise ValueError(f"record {i}: " + "; ".join(problems))
        clean.append(rec)
    with open(path, "w") as f:
        for rec in clean:
            f.write(json.dumps(rec, sort_keys=True) + "\n")
    return clean


SCHEMA_DOC = {
    "schema_version": SCHEMA_VERSION,
    "format": "JSONL, one record per line",
    "record_types": list(RECORD_TYPES),
    "common_fields": {
        "schema_version": 1, "record_type": "step_result|sample|"
        "session_header|error", "ts_utc": "ISO-8601 wall clock",
        "rx_mono_ns": "host monotonic ns (intervals only) or null",
        "session_id": "string", "source": list(SOURCES),
        "synthetic": "bool, true for mock/fixture data",
        "motion_sent": "always false",
        "firmware": "string ('unknown' if unrecorded)",
        "serial_hash": "'sha256:<16 hex>' or null; raw serial forbidden",
        "observed_ip": "actual robot IP or null",
        "driver_version": "string or null",
        "handshake": {"path": list(HANDSHAKE_PATHS),
                      "aes_path": list(AES_PATHS),
                      "con_notify_ms": "num|null", "offer_ms": "num|null",
                      "ice_ms": "num|null", "dtls_ms": "num|null",
                      "validation_ms": "num|null",
                      "connect_seconds": "num|null",
                      "busy_error": "bool|null"},
        "topics": [{"topic": "str", "rate_hz": "num|null",
                    "sample_count": "int|null",
                    "first_rx_mono_ns": "int|null",
                    "last_rx_mono_ns": "int|null",
                    "gap_p50_ms": "num|null", "gap_p95_ms": "num|null",
                    "gap_p99_ms": "num|null", "gap_max_ms": "num|null",
                    "payload_bytes_p50": "num|null",
                    "payload_bytes_p95": "num|null",
                    "payload_bytes_max": "num|null"}],
        "camera": {"width": "num|null", "height": "num|null",
                   "fps_measured": "num|null", "frame_count": "num|null",
                   "codec": "str|null", "latency_ms_p50": "num|null",
                   "latency_ms_p95": "num|null",
                   "latency_ms_max": "num|null"},
        "voxel": {"topic": "str|null", "rate_hz": "num|null",
                  "frame_count": "num|null",
                  "payload_bytes_p50": "num|null",
                  "payload_bytes_p95": "num|null",
                  "payload_bytes_max": "num|null",
                  "point_count_p50": "num|null",
                  "point_count_p95": "num|null",
                  "appearance_p95_s": "num|null",
                  "clearing_p95_s": "num|null",
                  "ghost_max_s": "num|null",
                  "traffic_saving": "str|null"},
        "pose": {"topics": ["str"], "stationary_drift_m": "num|null",
                 "stationary_drift_deg": "num|null",
                 "duration_s": "num|null", "continuity_ok": "bool|null",
                 "second_mark_delta_m": "num|null",
                 "second_mark_tape_m": "num|null",
                 "moving_drift_m": "num|null",
                 "moving_drift_deg": "num|null",
                 "moving_drift_status": "str|null"},
        "errors": [{"step": "str|null", "code": "str|null",
                    "message": "scrubbed string"}],
    },
    "step_result_extra": {"step": "Tn", "title": "str", "mode": "str",
                          "result": "pass|fail|abort|blocked",
                          "note": "scrubbed str",
                          "measurements": "typed log_fields object"},
    "sample_extra": {"topic": "str", "payload_bytes": "num|null",
                     "point_count": "num|null",
                     "pose_xyz_yaw": "[x,y,z,yaw]|null",
                     "width": "num|null", "height": "num|null",
                     "latency_ms": "num|null",
                     "battery_pct": "num|null",
                     "voxel_points": "[[x,y,z],...]|null (replay only; "
                     "omit rather than invent)"},
    "forbidden_keys_anywhere": sorted(FORBIDDEN_KEYS),
    "forbidden_key_matching": "by key component (split on _/-/camelCase): "
    "any key containing password/passwd/pwd/psk/token/secret/"
    "credential/authorization/cookie/auth/key/private/serial/session "
    "is forbidden (e.g. unitree_aes_128_key, my_password_value, "
    "apiKey), except serial_hash/session_id/aes_path/aes_required/"
    "aes_stored_0600",
    "numeric_ranges": "known numeric fields must be finite and in "
    "their schema range (battery 0-100, fps 0-240, rates/latencies/"
    "distances non-negative with caps); validation messages name "
    "fields only, never values",
    "closed_contract": "schema v1 rejects unrecognised keys at "
    "every level (top, handshake, topics, sections, errors, "
    "measurements); string lengths, list lengths, nesting depth "
    "(<=32) and rx_mono_ns (<=2^63-1) are capped; ts_utc must be "
    "ISO-8601 with T separator, explicit UTC offset, year "
    "2020-2100. Extensions require a schema_version bump",
    "step_log_fields": {k: list(v)
                        for k, v in STEP_LOG_FIELDS.items()},
    "authenticity": "schema v1 has NO signature or hash chain: a "
    "valid log is not thereby an untampered log; provenance must "
    "be confirmed out-of-band before CLAIMS promotion",
}

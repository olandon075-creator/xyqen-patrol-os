#!/usr/bin/env python3
"""Guided T0-T11 first-boot checklist for a sealed Go2 Air. MOCK / LOGGER ONLY.

This script NEVER sends a command to a robot:
  --mock    simulate every step (deterministic), proves the checklist flow.
  --guided  human attestation logger: prints each step, operator answers
            pass/fail/abort/blocked (blocked = cannot run as written, e.g.
            T9 dashboard path before server-side latch; stops sequence,
            never counts as pass). Motion steps are performed (if at all) per
            docs/RUNBOOK-FIRST-BOOT.md (app driving only where the runbook
            says so; code motion governor-only, driver examples are never a
            substitute) -- this script only records results.
  --live/--real/--motion  REFUSED, always. Real motion goes through the
            Patrol OS governor + RealWebRTCAdapter only after T0-T11 pass
            and a code review enables it (see patrol_os/port.py).

Secrets (AES key, account password, Wi-Fi PSK) must never be typed here;
notes are scrubbed for secret-looking tokens before logging.

Log format: schema v1 (tools/first_boot_schema.py,
docs/FIRST-BOOT-LOG-SCHEMA.md) -- firmware, serial HASH only,
observed IP, per-topic rates, monotonic timestamps, camera size/rate,
voxel rate/payload, pose topics, handshake/AES path, errors. Every
record is validated + scrubbed at write; a violating log is refused.
Analyse with tools/analyze_first_boot.py.
"""
import argparse, json, os, re, sys, time, uuid
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import first_boot_schema as schema
from first_boot_schema import scrub, hash_serial  # re-exported

@dataclass(frozen=True)
class Step:
    id: str; title: str; mode: str  # manual|read-only|motion
    do: str; pass_criteria: str; abort_if: str; log_fields: tuple; on_failure: str

STEPS = [
 Step("T0","Bind + record + decline update","manual",
   "Unbox, inspect (inventory: physical handheld controller in box? gates optional T5e), charge per manual. Bind in official Unitree Go app to Landon's own account. Record firmware + serial privately (not in log). DECLINE any firmware update; disable auto-update.",
   "App controls dog (stand/walk/trick) on clear floor; firmware+serial recorded privately; no update installed; auto-update off.",
   "Damage, swollen battery, update forced with no decline path, or account/bind mismatch.",
   ("firmware","update_declined","auto_update_off","app_control_ok"),
   "Stop. Do not proceed to WebRTC. Resolve bind/update with seller/Unitree first; a forced update changes every later step."),
 Step("T1","AES key (if fw>=1.1.15) + internet lockdown","manual",
   "If firmware >=1.1.15 fetch per-device AES key with own account (unitree-fetch-aes-key --device-type Go2), store only in secret.env 0600. Block dog MAC from internet at router; LAN-only. Then close the app completely (one WebRTC client).",
   "Key present in 0600 file (or fw<1.1.15 noted N/A); router shows dog blocked from WAN; app fully closed.",
   "Key would have to be pasted into chat/log, or dog cannot be kept off the internet.",
   ("aes_required","aes_stored_0600","wan_blocked","app_closed"),
   "Stop before connecting. Fix secret storage / router rule; never work around by sharing the key."),
 Step("T2","AP/LAN connect (no motion)","read-only",
   "Join dog AP (expected 192.168.12.1, log actual) or STA-L isolated SSID. Open WebRTC session with driver examples only; send nothing.",
   "Session connects, actual IP logged, no RobotBusyError, stays up 2 min.",
   "Repeated handshake failure, IP is not the dog, or app still holding the client.",
   ("mode_ap_or_sta","robot_ip","connect_seconds","busy_error"),
   "Check app closed, AES key/fw match, AP vs STA-L. Do not retry in a loop >5 times; capture driver error verbatim (no secrets)."),
 Step("T3","Read-only state (sportmodestate)","read-only",
   "Sequential handoff, never simultaneous clients: if a standing posture is needed, stand the dog with the app FIRST, close the app completely, then connect code as sole client and run the read-only sportmodestate stream. Observe battery %, mode, IMU/pose fields for 2 min. Any posture change means disconnect code first, then app, then close app and reconnect code -- no sport commands from code, no app stand while code streams.",
   "State updates continuously; battery/mode plausible; no disconnects.",
   "State frozen, wild battery jumps, or session drops repeatedly.",
   ("state_hz","battery_pct","mode","disconnects"),
   "Treat link/driver/fw combo as unproven. Record fw + driver version; do not advance to camera/motion."),
 Step("T4","Camera stream","read-only",
   "Run driver camera_stream example 2 min. Measure resolution, fps, glass-to-glass latency (clap/wave test). Save one frame locally.",
   "Video stable; actual resolution/fps/latency logged (720p15 is claimed, not assumed); no cloud upload.",
   "No video, or latency >1s sustained (perception stop math invalid).",
   ("width","height","fps","latency_ms"),
   "Perception plan downgrades to LiDAR-only until fixed. Log driver/fw; do not claim person detection."),
 Step("T5","LiDAR voxel + pose/odometry (client handoff, never app+code)","read-only",
   "ONE WebRTC client at a time; app and code NEVER hold it together. T5a code sole client, app closed, dog stationary: lidar_stream rate/points/axes, cardboard appearance/clearing/ghosting trials (human moves box, dog never moves), stationary pose. Continuity must exclude reset-to-origin: same-spot reconnect deltas alone cannot (pose resetting to origin every connect passes trivially). Use a second taped mark 1.0m from the first: code session at mark A records pose_A; disconnect code; app sole client supervised drive (<=0.2 m/s, avoidance ON, spotter) A->second taped mark B; close app; code reconnects and pose_B-pose_A must match the taped 1.0m displacement (non-trivial pose displacement evidence, direction included); app-drive back B->A and code pose must return within 0.10m/5deg of pose_A. Repeat x3 alternating. T5b disconnect code, app sole client: supervised app-drive (<=0.2 m/s) taped 2m square back to start mark/heading, x3, with a code handoff between repeats (close app, code records pose_end_i, reopen app) so drift per repeat is measurable; pose_start_i is the previous pose_end. T5c moving drift per repeat, ONLY if second-mark continuity passed. Optional T5e physical-controller probe only if controller was in the box (runbook). No code motion commands at T5; no rt/wirelesscontroller joystick publishing (ungoverned egress, unknown scale).",
   "Voxels stream (rate logged, ~7Hz claimed, not assumed); box range within +/-0.3m of tape at every distance; appearance p95 <=1.0s, clearing p95 <=2s, ghost max <=5s (all at >=0.5m; 0.25m never-clearing recorded, not by itself a fail); stationary pose drift <0.10m/5deg over 600s; second-mark continuity: pose displacement matches taped 1.0m within +/-0.10m and return-to-A within 0.10m/5deg, x3 (reset-to-origin fails this); moving drift per repeat <=0.5m/20deg (or larger but quantified x3, moving_drift_status=measured), OR moving_drift_status=blocked with continuity failure logged (blocks T11/autonomy claims, not T6-T10).",
   "No voxel/pose on this Air/fw; pose jumps >0.5m while stationary; app and code both connected (RobotBusyError = stop, close one); dog moves during T5a; appearance p95 >1.0s at >=0.5m.",
   ("voxel_hz","points_per_frame","axes_verified","appearance_p95_s","clearing_p95_s","ghost_max_s","pose_stationary_drift_m","pose_continuity_ok","pose_second_mark_delta_m","pose_second_mark_tape_m","moving_drift_m","moving_drift_deg","moving_drift_status"),
   "Static fail: obstacle gate uncalibrated, T10 blocked until re-derived/retested. Moving-drift blocked/fail: AprilTag/dock-frame only, geofence shrunk by measured/assumed drift, T11 blocked. Never pass by driving blind or by analogy."),
 Step("T6","Stand / graded stop / damp (first code motion)","motion",
   "BLOCKED today: record blocked and stop unless a recorded Gate A decision + code-reviewed adapter test mode exist (runbook BLOCKED staging). Driver examples are forbidden as a substitute -- they bypass the governor. Once unblocked: clear floor, controller/e-stop in hand, second person spotting, governor only: StandUp -> BalanceStand 10s -> StopMove -> BalanceStand 2s -> StandDown. Damp ONLY at standstill, explicit.",
   "Each transition clean, no lurch/fall; graded stop never damps while walking; dog settles lying.",
   "Any uncommanded motion, fall, or command ignored/delayed >1s. ABORT = controller stop, hands off code.",
   ("stand_ok","graded_stop_ok","damp_at_standstill_ok","falls"),
   "No backpack, no legs. Re-check SPORT_CMD ids for fw (1.1.7 renumbering) before any retry."),
 Step("T7","0.2 m/s leg + halt timing","motion",
   "Taped 3m lane. Dead-man held. Move 0.2 m/s forward 1m at 20Hz refresh, then stop refreshing (release dead-man). Tape-measure halt distance/time; repeat x3.",
   "Dog tracks lane, halts <=0.5m / <=1.5s after refresh stops, 3/3 repeats. Actual numbers logged (halt was UNMEASURED in v0).",
   "Halt >0.5m, veer into lane edge, or speed visibly >>0.2 m/s.",
   ("halt_distance_m","halt_time_s","repeats_passed","speed_mps"),
   "Governor caps/stop-distance must be re-derived from measured halt before T8+. Do not raise speed."),
 Step("T8","Link-kill test","motion",
   "Repeat 0.2 m/s leg; mid-leg kill Wi-Fi/client (airplane mode / kill process). Spotter + controller ready. Measure halt.",
   "Dog halts on its own <=1m after link loss, stays standing or settles safely, no runaway.",
   "Dog keeps walking >1m or falls. ABORT via controller.",
   ("link_kill_halt_m","link_kill_halt_s","fell"),
   "FAIL = no semi-autonomous patrol, ever, until root-caused. Supervised app control only."),
 Step("T9","E-stop paths","motion",
   "Test each path from a slow 0.2 m/s leg, one at a time: (a) dead-man release, (b) dashboard latched e-stop, (c) Ctrl+C / kill bodyd, (d) controller stop. Re-arm explicitly between paths. NOTE: dashboard latch is currently per-browser localStorage + MOCK (sends nothing) and bodyd runs the sim; paths (b) AND (c) are BLOCKED until a server-side bodyd/governor latch exists and is code-reviewed -- record blocked, never pass (b) from one browser or (c) against the sim.",
   "Every path stops the dog; e-stop latches server-side (survives browser close/second browser/bodyd restart; no auto-resume on reconnect/restart).",
   "Any path fails, latch is per-browser only, or motion resumes without explicit re-arm.",
   ("deadman_ok","dashboard_estop_ok","ctrlc_ok","controller_ok","auto_resume","estop_latch_scope"),
   "Fix governor/bodyd before obstacle/yard work. A single working e-stop is not enough; a per-browser latch is not a latch."),
 Step("T10","Cardboard obstacle stop","motion",
   "Cardboard box in taped lane at 2m. 0.2 m/s approach with obstacle gate on (stale-voxel >500ms = stop). Repeat x3, then box offset half-lane.",
   "Stops >=0.3m before box, 3/3; no contact; slow-zone behaviour logged.",
   "Contact with box, or stop only via spotter/controller.",
   ("stop_gap_m","repeats_passed","contact"),
   "Tune corridor/stop-distance from T5 rate + T7 halt; retest T10. No yard until pass."),
 Step("T11","3m leg, then 10m supervised loop","motion",
   "Only after T0-T10 pass AND T5 moving drift was measured (moving_drift_status=measured; blocked drift blocks T11): 3m leg + scan pause, then 10m taped loop at <=0.2 m/s (Gate A test-mode cap; 0.3 m/s needs its own recorded decision raising the cap -- governor caps 0.6/0.8 unchanged), dead-man, spotter, battery >50% before the step, backpack ONLY if T6 passed handheld first and mount clearance photos taken. Log drift vs tape/AprilTag.",
   "Loop completes at <=0.2 m/s, stays in lane/geofence, final drift <=1m and logged, battery >50% throughout/temp sane, audit log chain verifies.",
   "Geofence/lane exit, drift >1m uncorrected, overheating, mount shift/LiDAR occlusion.",
   ("loop_completed","final_drift_m","battery_used_pct","mount_ok"),
   "Patrol stays supervised short-leg only. Record which sub-criterion failed; do not average it away."),
]

# scrub()/hash_serial() live in first_boot_schema (single source);
# scrub is re-exported above for existing callers/tests.

_BOOL_FIELDS = schema.MEASUREMENT_BOOL_FIELDS
_FIRMWARE_RE = re.compile(
    r"^\d+\.\d+(?:\.\d+)?(?:[-+][A-Za-z0-9.-]+)?$")


def _field_hint(field):
    if field in _BOOL_FIELDS:
        hint = "true/false"
    elif field in schema.MEASUREMENT_RANGES:
        lo, hi, integer = schema.MEASUREMENT_RANGES[field]
        hint = f"{'integer' if integer else 'number'} {lo}..{hi}"
    elif field in schema.MEASUREMENT_ENUM_FIELDS:
        hint = "/".join(schema.MEASUREMENT_ENUM_FIELDS[field])
    elif field == "robot_ip":
        hint = "dotted IP, e.g. 192.168.12.1"
    elif field == "firmware":
        hint = "version, e.g. 1.1.15"
    else:
        hint = "text"
    if field in schema.MEASUREMENT_NA_FIELDS:
        hint += " or n/a"
    return hint


def _parse_field(field, raw):
    """Operator string -> (typed value, error-or-None). A pass
    attestation must carry real typed values: blank, placeholder
    ('x'), wrong-type and out-of-range answers are rejected and
    re-prompted, never logged as a pass. Explicit n/a is allowed
    only where the runbook allows it (logged as null)."""
    v = str(raw).strip()
    if not v:
        return None, "blank is not a pass"
    if v.lower() in ("n/a", "na", "none"):
        if field in schema.MEASUREMENT_NA_FIELDS:
            return None, None
        return None, "n/a not allowed for this field"
    if field in _BOOL_FIELDS:
        if v.lower() in ("true", "yes", "y", "1"):
            return True, None
        if v.lower() in ("false", "no", "n", "0"):
            return False, None
        return None, "expected true/false"
    if field in schema.MEASUREMENT_RANGES:
        lo, hi, integer = schema.MEASUREMENT_RANGES[field]
        try:
            num = int(v) if integer else float(v)
        except ValueError:
            return None, f"expected {_field_hint(field)}"
        if num != num or num in (float("inf"), float("-inf")) \
                or not (lo <= num <= hi):
            return None, f"out of range ({_field_hint(field)})"
        return num, None
    if field in schema.MEASUREMENT_ENUM_FIELDS:
        allowed = schema.MEASUREMENT_ENUM_FIELDS[field]
        if v.lower() in allowed:
            return v.lower(), None
        return None, f"expected {_field_hint(field)}"
    if field == "robot_ip":
        return (v, None) if schema.is_valid_ip(v) else \
            (None, "expected a dotted IP")
    if field == "firmware":
        return (v, None) if _FIRMWARE_RE.match(v) else \
            (None, "expected a firmware version like 1.1.15")
    return scrub(v), None


def _typed(field, raw):
    """Back-compat wrapper: typed value or scrubbed string."""
    value, err = _parse_field(field, raw)
    return scrub(str(raw).strip()) if err else value


class _Context:
    """Session facts carried into every schema record, filled in as
    steps attest them. Unknown stays null -- never invented."""
    def __init__(self, firmware, serial=None, driver_version=None,
                 session_id=None, source="operator-attestation",
                 synthetic=False):
        self.firmware = firmware or "unknown"
        self.serial_hash = hash_serial(serial)  # raw serial dropped here
        self.driver_version = driver_version
        self.session_id = session_id or uuid.uuid4().hex[:12]
        self.source = source; self.synthetic = synthetic
        self.observed_ip = None
        self.handshake = {"path":"unknown","aes_path":"unknown",
            "con_notify_ms":None,"offer_ms":None,"ice_ms":None,
            "dtls_ms":None,"validation_ms":None,
            "connect_seconds":None,"busy_error":None}
        self.camera = None; self.voxel = None; self.pose = None
        self.topics = []
    def absorb(self, step_id, m):
        """Fold typed measurements into the structured sections."""
        if step_id == "T0" and isinstance(m.get("firmware"), str) \
                and m["firmware"]:
            self.firmware = m["firmware"]
        if step_id == "T1":
            if m.get("aes_required") is True:
                self.handshake["aes_path"] = (
                    "aes_key_stored_0600" if m.get("aes_stored_0600")
                    is True else "aes_required_missing")
            elif m.get("aes_required") is False:
                self.handshake["aes_path"] = "not_required_fw_lt_1.1.15"
        if step_id == "T2":
            mode = str(m.get("mode_ap_or_sta","")).lower()
            self.handshake["path"] = ("ap" if mode == "ap" else
                "sta-l" if mode in ("sta","sta-l","stal") else "unknown")
            if isinstance(m.get("robot_ip"), str):
                self.observed_ip = m["robot_ip"]
            if isinstance(m.get("connect_seconds"), (int,float)):
                self.handshake["connect_seconds"] = m["connect_seconds"]
            if isinstance(m.get("busy_error"), bool):
                self.handshake["busy_error"] = m["busy_error"]
        if step_id == "T3" and isinstance(m.get("state_hz"), (int,float)):
            self.topics = [{"topic":"rt/sportmodestate",
                "rate_hz":m["state_hz"],"sample_count":None,
                "first_rx_mono_ns":None,"last_rx_mono_ns":None,
                "gap_p50_ms":None,"gap_p95_ms":None,"gap_p99_ms":None,
                "gap_max_ms":None,"payload_bytes_p50":None,
                "payload_bytes_p95":None,"payload_bytes_max":None}]
        if step_id == "T4":
            self.camera = {"width":m.get("width"),"height":m.get("height"),
                "fps_measured":m.get("fps"),"frame_count":None,
                "codec":None,"latency_ms_p50":None,
                "latency_ms_p95":m.get("latency_ms"),
                "latency_ms_max":None}
            for k in ("width","height","fps_measured","latency_ms_p95"):
                if not isinstance(self.camera[k], (int,float)):
                    self.camera[k] = None
        if step_id == "T5":
            num = lambda k: m.get(k) if isinstance(
                m.get(k), (int,float)) else None
            self.voxel = {"topic":"rt/utlidar/voxel_map",
                "rate_hz":num("voxel_hz"),"frame_count":None,
                "payload_bytes_p50":None,"payload_bytes_p95":None,
                "payload_bytes_max":None,
                "point_count_p50":num("points_per_frame"),
                "point_count_p95":None,
                "appearance_p95_s":num("appearance_p95_s"),
                "clearing_p95_s":num("clearing_p95_s"),
                "ghost_max_s":num("ghost_max_s"),
                "traffic_saving":None}
            self.pose = {"topics":["rt/utlidar/robot_pose"],
                "stationary_drift_m":num("pose_stationary_drift_m"),
                "stationary_drift_deg":None,"duration_s":None,
                "continuity_ok":m.get("pose_continuity_ok")
                    if isinstance(m.get("pose_continuity_ok"), bool)
                    else None,
                "second_mark_delta_m":num("pose_second_mark_delta_m"),
                "second_mark_tape_m":num("pose_second_mark_tape_m"),
                "moving_drift_m":num("moving_drift_m"),
                "moving_drift_deg":num("moving_drift_deg"),
                "moving_drift_status":m.get("moving_drift_status")
                    if isinstance(m.get("moving_drift_status"), str)
                    else None}
    def record(self, step, result, note, measurements, mono_ns=None):
        errors = [] if result == "pass" else [
            {"step":step.id,"code":result,
             "message":scrub(note) or f"step {result}"}]
        rec = schema.base_record(
            record_type="step_result",
            ts_utc=datetime.now(timezone.utc).isoformat(),
            rx_mono_ns=(time.monotonic_ns() if mono_ns is None
                        else mono_ns),
            session_id=self.session_id, source=self.source,
            synthetic=self.synthetic, firmware=self.firmware,
            serial_hash=self.serial_hash,
            observed_ip=self.observed_ip,
            handshake=dict(self.handshake), topics=list(self.topics),
            camera=self.camera, voxel=self.voxel, pose=self.pose,
            errors=errors, driver_version=self.driver_version)
        rec.update({"step":step.id,"title":step.title,"mode":step.mode,
            "result":result,"note":scrub(note),
            "measurements":measurements,
            # legacy aliases (pre-schema readers/tests)
            "ts":rec["ts_utc"]})
        return rec

def make_sample_record(ctx, topic, rx_mono_ns, **kw):
    """Schema sample record for capture code (read-only streams).
    kw: payload_bytes, point_count, pose_xyz_yaw, width, height,
    latency_ms, battery_pct, voxel_points. Secrets are scrubbed and
    the record validated by write_log(); nothing is sent anywhere."""
    rec = schema.base_record(
        record_type="sample",
        ts_utc=datetime.now(timezone.utc).isoformat(),
        rx_mono_ns=rx_mono_ns, session_id=ctx.session_id,
        source=ctx.source, synthetic=ctx.synthetic,
        firmware=ctx.firmware, serial_hash=ctx.serial_hash,
        observed_ip=ctx.observed_ip, handshake=dict(ctx.handshake),
        topics=list(ctx.topics), camera=ctx.camera, voxel=ctx.voxel,
        pose=ctx.pose, driver_version=ctx.driver_version)
    rec["topic"] = topic
    for k in ("payload_bytes","point_count","pose_xyz_yaw","width",
              "height","latency_ms","battery_pct","voxel_points"):
        rec[k] = kw.get(k)
    return rec

def run_mock(fail_at=None, log_path=None, firmware="mock",
             serial=None, driver_version=None, session_id=None):
    """Simulate all steps in order. Sends nothing anywhere.
    Records are schema v1, synthetic=true, measurements empty:
    mock proves checklist flow, never a robot number."""
    ctx = _Context(firmware, serial=serial,
                   driver_version=driver_version,
                   session_id=session_id or "mock-session",
                   source="mock-simulation", synthetic=True)
    records, ok = [], True
    for i, s in enumerate(STEPS):
        result = "fail" if s.id == fail_at else "pass"
        records.append(ctx.record(s, result, "mock simulation", {},
                                  mono_ns=i * 1_000_000_000))
        if result == "fail":
            ok = False; break  # sequential: later steps never run
    if log_path:
        records = schema.write_log(records, log_path)
    return ok, records

def run_guided(log_path=None, input_fn=input, firmware="unknown",
               serial=None, driver_version=None, session_id=None):
    """Attestation logger. Prompts are type-validated (a pass needs
    real typed log values; blank/placeholder answers re-prompt).
    The log is written incrementally after every step, so an abort,
    EOF or Ctrl+C mid-session still leaves a valid partial log --
    including an abort record with a note for the interrupted step.
    Sends no robot commands."""
    ctx = _Context(firmware, serial=serial,
                   driver_version=driver_version,
                   session_id=session_id,
                   source="operator-attestation", synthetic=False)
    records = []

    def flush():
        if log_path:
            schema.write_log(records, log_path)

    def ask(prompt):
        # EOF / Ctrl+C / exhausted test iterator = operator abort.
        try:
            return input_fn(prompt)
        except (EOFError, KeyboardInterrupt, StopIteration):
            raise _OperatorAbort

    print("GUIDED LOGGER ONLY -- this script sends NO robot commands.")
    print("Do each step per docs/RUNBOOK-FIRST-BOOT.md, then attest.")
    print("Battery must be >50% before every step (abort at <=50%).")
    print("Serial (if given) is logged as a hash only; never type "
          "the AES key / password / PSK here.")
    if log_path and os.path.exists(log_path) \
            and os.path.getsize(log_path) > 0:
        raise ValueError(f"log already exists and is not empty: "
                         f"{log_path} (choose a new --log path; "
                         "guided logs are evidence, never clobbered)")
    flush()  # create up front; partial logs are real evidence
    for s in STEPS:
        print(f"\n{s.id} {s.title} [{s.mode}]\n  DO: {s.do}\n  PASS: {s.pass_criteria}\n  ABORT IF: {s.abort_if}\n  LOG: {', '.join(s.log_fields)}")
        ans, note, measurements = "abort", "", {}
        try:
            while True:
                ans = ask("  result [pass/fail/abort/blocked]: ") \
                    .strip().lower()
                if ans in ("pass", "fail", "abort", "blocked"):
                    break
                print("  type pass, fail, abort, or blocked")
            note = scrub(ask("  note (no secrets): "))
            if ans == "abort" and not note.strip():
                note = "operator abort (no note given)"
            if ans == "pass":
                for lf in s.log_fields:
                    while True:
                        raw = ask(f"  log {lf} "
                                  f"[{_field_hint(lf)}]: ")
                        value, err = _parse_field(lf, raw)
                        if err is None:
                            measurements[lf] = value
                            break
                        print(f"  {lf}: {err} -- re-enter "
                              "(Ctrl+C aborts the step)")
        except _OperatorAbort:
            ans = "abort"
            note = (note + " [operator abort: EOF/Ctrl+C during "
                    "prompt]").strip() if note else \
                "operator abort: EOF/Ctrl+C during prompt"
            print(f"  ABORT recorded for {s.id}; partial log kept.")
        if ans == "pass":
            ctx.absorb(s.id, measurements)
        rec = ctx.record(s, ans, note, measurements)
        # legacy top-level log fields (pre-schema readers), typed
        for k, v in measurements.items():
            rec.setdefault(k, v)
        records.append(rec)
        flush()  # incremental: every step hits disk before the next
        if ans != "pass":
            print(f"  ON FAILURE: {s.on_failure}")
            break
    if log_path:
        records = schema.write_log(records, log_path)
    return all(r["result"] == "pass" for r in records) \
        and len(records) == len(STEPS), records


class _OperatorAbort(Exception):
    pass


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mock", action="store_true", help="simulate T0-T11 (default)")
    p.add_argument("--guided", action="store_true", help="operator attestation logger (sends nothing)")
    p.add_argument("--list", action="store_true", help="list steps and exit")
    p.add_argument("--schema", action="store_true",
                   help="print log schema v1 as JSON and exit")
    p.add_argument("--fail-at", metavar="Tn", help="mock only: inject failure at step")
    p.add_argument("--log", metavar="PATH", help="write JSONL log (schema v1)")
    p.add_argument("--firmware", default="unknown", help="record firmware version string")
    p.add_argument("--serial", default=None,
                   help="device serial; logged as sha256 hash ONLY "
                        "(argv may show in shell history/process "
                        "list -- prefer --serial-prompt)")
    p.add_argument("--serial-prompt", action="store_true",
                   help="prompt (no echo) for the device serial; "
                        "only its sha256 hash is logged. Required "
                        "for CLAIMS eligibility (single serial)")
    p.add_argument("--driver-version", default=None)
    p.add_argument("--session-id", default=None)
    p.add_argument("--live", action="store_true"); p.add_argument("--real", action="store_true")
    p.add_argument("--motion", action="store_true")
    a = p.parse_args(argv)
    if a.live or a.real or a.motion:
        print("REFUSED: first_boot.py never drives a real robot. Real motion "
              "requires T0-T11 pass + governor + code-reviewed RealWebRTCAdapter.",
              file=sys.stderr); return 2
    if a.schema:
        print(json.dumps(schema.SCHEMA_DOC, indent=2)); return 0
    if a.list:
        for s in STEPS: print(f"{s.id} [{s.mode}] {s.title}")
        return 0
    if a.fail_at and a.fail_at not in {s.id for s in STEPS}:
        print(f"unknown step {a.fail_at}", file=sys.stderr); return 2
    if a.serial_prompt and not a.serial:
        import getpass
        a.serial = getpass.getpass(
            "Device serial (hashed only, never logged raw): ")
    kw = dict(firmware=a.firmware, serial=a.serial,
              driver_version=a.driver_version, session_id=a.session_id)
    try:
        return _run(a, kw)
    except ValueError as e:
        print(f"REFUSED: {e}", file=sys.stderr); return 2


def _run(a, kw):
    if a.guided:
        ok, recs = run_guided(a.log, **kw)
    else:
        # mock default firmware label stays "mock" unless overridden
        if a.firmware == "unknown":
            kw["firmware"] = "mock"
        ok, recs = run_mock(a.fail_at, a.log, **kw)
    a.serial = None  # raw serial never echoed or retained
    for r in recs: print(f"{r['step']} {r['result'].upper()} ({r['source']}, motion_sent=False)")
    print(f"{'PASS' if ok else 'STOP'}: {sum(r['result']=='pass' for r in recs)}/{len(STEPS)} steps passed"
          + ("" if ok else " -- later steps not run"))
    return 0 if ok else 1

if __name__ == "__main__":
    raise SystemExit(main())

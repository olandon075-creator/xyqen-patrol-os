#!/usr/bin/env python3
"""Generate SYNTHETIC first-boot fixtures (labelled in every record).

These exercise tools/analyze_first_boot.py before a real Air exists.
They are NOT robot data: firmware, serial, IP, rates and drift are
invented, source=SYNTHETIC-fixture, synthetic=true, and the analyzer
refuses CLAIMS promotion from them. Deterministic (fixed timestamps
and jitter pattern) so tests can assert exact statistics.
"""
import json, math, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import first_boot_schema as schema

FIXTURE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "fixtures")
TS = "2026-12-21T00:00:00+00:00"


def _ctx(session):
    return dict(session_id=session, source="SYNTHETIC-fixture",
                synthetic=True, firmware="SYNTHETIC-1.1.15",
                serial_hash=schema.hash_serial("SYNTHETIC-SERIAL-0000"),
                observed_ip="192.168.12.1",
                driver_version="SYNTHETIC-driver",
                handshake={"path": "ap",
                           "aes_path": "aes_key_stored_0600",
                           "con_notify_ms": 120, "offer_ms": 240,
                           "ice_ms": 480, "dtls_ms": 640,
                           "validation_ms": 900,
                           "connect_seconds": 3.5, "busy_error": False})


def _step(ctx, step, result, measurements, mono_s, **sections):
    rec = schema.base_record(record_type="step_result", ts_utc=TS,
                             rx_mono_ns=int(mono_s * 1e9), **ctx,
                             **sections)
    rec.update({"step": step, "title": f"SYNTHETIC {step}",
                "mode": "read-only", "result": result,
                "note": "SYNTHETIC fixture", "measurements": measurements,
                "ts": TS})
    if result != "pass":
        rec["errors"] = [{"step": step, "code": result,
                          "message": "SYNTHETIC blocked: Gate A not "
                                     "recorded"}]
    return rec


def _samples(ctx, topic, rate_hz, seconds, start_s, jitter_ms=2.0,
             **per_sample):
    recs, n = [], int(rate_hz * seconds)
    for i in range(n):
        # deterministic +/- jitter, no RNG
        off = math.sin(i * 1.7) * jitter_ms / 1000
        t = start_s + i / rate_hz + (off if 0 < i < n - 1 else 0)
        rec = schema.base_record(record_type="sample", ts_utc=TS,
                                 rx_mono_ns=int(t * 1e9), **ctx)
        rec["topic"] = topic
        for k, v in per_sample.items():
            rec[k] = v(i) if callable(v) else v
        for k in ("payload_bytes", "point_count", "pose_xyz_yaw",
                  "width", "height", "latency_ms", "battery_pct",
                  "voxel_points"):
            rec.setdefault(k, None)
        recs.append(rec)
    return recs


def build(name, voxel_hz, appearance_p95, camera_fps=15.0):
    ctx = _ctx(f"SYNTHETIC-{name}")
    camera = {"width": 1280, "height": 720,
              "fps_measured": camera_fps, "frame_count": 150,
              "codec": "SYNTHETIC", "latency_ms_p50": 180,
              "latency_ms_p95": 240, "latency_ms_max": 300}
    voxel = {"topic": "rt/utlidar/voxel_map", "rate_hz": voxel_hz,
             "frame_count": int(voxel_hz * 10),
             "payload_bytes_p50": 42000, "payload_bytes_p95": 51000,
             "payload_bytes_max": 56000, "point_count_p50": 8200,
             "point_count_p95": 9100,
             "appearance_p95_s": appearance_p95,
             "clearing_p95_s": 0.9, "ghost_max_s": 2.0,
             "traffic_saving": "off"}
    pose = {"topics": ["rt/utlidar/robot_pose"],
            "stationary_drift_m": 0.02, "stationary_drift_deg": 1.0,
            "duration_s": 10.0, "continuity_ok": True,
            "second_mark_delta_m": 1.02, "second_mark_tape_m": 1.0,
            "moving_drift_m": 0.08, "moving_drift_deg": 3.0,
            "moving_drift_status": "measured"}
    recs = [
        _step(ctx, "T0", "pass", {"firmware": "SYNTHETIC-1.1.15",
              "update_declined": True, "auto_update_off": True,
              "app_control_ok": True}, 0),
        _step(ctx, "T1", "pass", {"aes_required": True,
              "aes_stored_0600": True, "wan_blocked": True,
              "app_closed": True}, 1),
        _step(ctx, "T2", "pass", {"mode_ap_or_sta": "ap",
              "robot_ip": "192.168.12.1", "connect_seconds": 3.5,
              "busy_error": False}, 2),
        _step(ctx, "T3", "pass", {"state_hz": 10.0,
              "battery_pct": 87, "mode": "SYNTHETIC",
              "disconnects": 0}, 3),
        _step(ctx, "T4", "pass", {"width": 1280, "height": 720,
              "fps": camera_fps, "latency_ms": 240}, 4,
              camera=camera),
        _step(ctx, "T5", "pass", {"voxel_hz": voxel_hz,
              "points_per_frame": 8200, "axes_verified": True,
              "appearance_p95_s": appearance_p95,
              "clearing_p95_s": 0.9, "ghost_max_s": 2.0,
              "pose_stationary_drift_m": 0.02,
              "pose_continuity_ok": True,
              "pose_second_mark_delta_m": 1.02,
              "pose_second_mark_tape_m": 1.0,
              "moving_drift_m": 0.08, "moving_drift_deg": 3.0,
              "moving_drift_status": "measured"}, 5,
              camera=camera, voxel=voxel, pose=pose),
        _step(ctx, "T6", "blocked", {}, 6, camera=camera,
              voxel=voxel, pose=pose),
    ]
    recs += _samples(ctx, "rt/sportmodestate", 10.0, 10, 10,
                     payload_bytes=640, battery_pct=87)
    recs += _samples(ctx, "camera", camera_fps, 10, 10, width=1280,
                     height=720, payload_bytes=38000,
                     latency_ms=lambda i: 180 + (i % 7) * 10)
    recs += _samples(ctx, "rt/utlidar/voxel_map", voxel_hz, 10, 10,
                     payload_bytes=lambda i: 42000 + (i % 9) * 1000,
                     point_count=lambda i: 8200 + (i % 9) * 100)
    recs += _samples(
        ctx, "rt/utlidar/robot_pose", 5.0, 10, 10, payload_bytes=128,
        pose_xyz_yaw=lambda i: [0.001 * i, 0.0005 * i, 0.0,
                                math.radians(0.02 * i)])
    recs.sort(key=lambda r: r["rx_mono_ns"])
    return recs


FIXTURES = {
    # appearance 0.25 s < assumed 0.30: margin holds (not shrunk)
    "first_boot_synthetic_good.jsonl": build("good", 7.0, 0.25),
    # 2 Hz voxels, appearance 1.4 s: margin TOO THIN, T5 limit blown
    "first_boot_synthetic_thin.jsonl": build("thin", 2.0, 1.4,
                                             camera_fps=10.0),
}


def main():
    os.makedirs(FIXTURE_DIR, exist_ok=True)
    for name, recs in FIXTURES.items():
        path = os.path.join(FIXTURE_DIR, name)
        schema.write_log(recs, path)
        print(f"wrote {path} ({len(recs)} SYNTHETIC records)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

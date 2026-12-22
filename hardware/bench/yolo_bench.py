#!/usr/bin/env python3
"""YOLO person-detection bench (placeholder, mock-runnable).
Claims to verify on hardware: Hailo-8 26TOPS YOLOv8n/s ~60-80fps,
Pi CPU fallback 5-8fps. Mock mode times a synthetic per-frame workload
and reports it AS MOCK (not a detection benchmark). Real mode checks for
Hailo runtime / ultralytics and reports unavailable honestly if absent -
it never fabricates fps. Day/night recorded clips are the real test set
when hardware exists. Usage: yolo_bench.py [--mock] [--frames N]"""
import argparse, json, time

def mock(frames=120):
    t0 = time.time(); acc = 0
    for i in range(frames):  # synthetic stand-in workload, NOT inference
        acc += sum((i * j) % 7 for j in range(2000))
    dt = time.time() - t0
    return {"script": "yolo_bench", "source": "mock-synthetic-workload", "pass": True,
            "frames": frames, "synthetic_fps": round(frames / dt, 1) if dt else None,
            "checksum": acc, "note": "NOT a YOLO fps number - Hailo/CPU fps unmeasured until hardware bench"}

def real():
    status = {}
    try:
        import hailo_platform  # noqa
        status["hailo_runtime"] = "present - wire HEF model bench here"
    except ImportError:
        status["hailo_runtime"] = "unavailable"
    try:
        import ultralytics  # noqa
        status["ultralytics"] = "present - CPU bench possible with weights"
    except ImportError:
        status["ultralytics"] = "unavailable"
    available = any(v.startswith("present") for v in status.values())
    return available, {"script": "yolo_bench", "source": "real-probe", "pass": available,
                       **status, "note": "probe only; fps requires model+clips on Pi+Hailo"}

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mock", action="store_true"); p.add_argument("--real", action="store_true")
    p.add_argument("--frames", type=int, default=120)
    a = p.parse_args(argv)
    if a.real:
        ok, out = real(); print(json.dumps(out, indent=2)); return 0 if ok else 1
    print(json.dumps(mock(a.frames), indent=2)); return 0
if __name__ == "__main__":
    raise SystemExit(main())

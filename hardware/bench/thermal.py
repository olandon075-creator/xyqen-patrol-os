#!/usr/bin/env python3
"""Thermal soak bench (placeholder, mock-runnable). SC heat + PETG mount:
target <80C, no throttling, 30 min YOLO+WebRTC-decode load on the Pi.
Mock simulates a temp curve. Real mode reads /sys/class/thermal (Pi) for
--seconds; pass = peak <80C. Shade/standby rules apply in summer patrol.
Usage: thermal.py [--mock] [--seconds S] [--peak-c C]"""
import argparse, glob, json, math, time

def mock_curve(seconds=30, peak_c=72.0, ambient_c=35.0):
    return [{"t": t, "temp_c": round(ambient_c + (peak_c - ambient_c) * (1 - math.exp(-t / 8)), 1)}
            for t in range(seconds + 1)]

def evaluate(samples, limit_c=80.0):
    peak = max(s["temp_c"] for s in samples); return peak < limit_c, peak

def real(seconds):
    zones = sorted(glob.glob("/sys/class/thermal/thermal_zone*/temp"))
    if not zones:
        return None, {"error": "no thermal zones - run on the Pi"}
    samples = []
    for t in range(seconds + 1):
        vals = []
        for z in zones:
            try: vals.append(int(open(z).read()) / 1000.0)
            except (OSError, ValueError): pass
        samples.append({"t": t, "temp_c": max(vals) if vals else None})
        if t < seconds: time.sleep(1)
    samples = [s for s in samples if s["temp_c"] is not None]
    if not samples: return None, {"error": "thermal zones unreadable"}
    ok, peak = evaluate(samples); return ok, {"peak_c": peak, "samples": samples}

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mock", action="store_true"); p.add_argument("--real", action="store_true")
    p.add_argument("--seconds", type=int, default=30); p.add_argument("--peak-c", type=float, default=72.0)
    a = p.parse_args(argv)
    if a.real:
        ok, out = real(a.seconds)
        if ok is None:
            print(json.dumps({"script": "thermal", "source": "real-unavailable", "pass": False, **out}, indent=2)); return 1
        print(json.dumps({"script": "thermal", "source": "pi-thermal-zone", "pass": ok, "limit_c": 80.0, **out}, indent=2))
        return 0 if ok else 1
    samples = mock_curve(a.seconds, a.peak_c); ok, peak = evaluate(samples)
    print(json.dumps({"script": "thermal", "source": "mock-simulation", "pass": ok,
                      "peak_c": peak, "limit_c": 80.0, "samples": samples,
                      "note": "mock only - real verdict = 30min loaded soak on Pi in mount"}, indent=2))
    return 0 if ok else 1
if __name__ == "__main__":
    raise SystemExit(main())

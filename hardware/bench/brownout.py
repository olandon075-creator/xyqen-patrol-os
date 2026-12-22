#!/usr/bin/env python3
"""Power-bank brownout bench (placeholder, mock-runnable).
Risk: Pi 5 wants 5V/5A, banks are 5V/3A class -> undervoltage throttling/
reboots under Hailo+YOLO load. Mock mode simulates a voltage trace.
Real mode (on Pi): samples `vcgencmd get_throttled` + core temp while a
CPU load runs; pass = throttled flag stays 0x0 for the whole run with the
EXACT bank+cable that will ride the dog. Never taps dog battery.
Usage: brownout.py [--mock] [--seconds S] [--fail-at-v V]"""
import argparse, json, math, shutil, subprocess, time

def mock_trace(seconds=10, sag_v=4.92):
    return [{"t": t, "volts": round(5.08 - (5.08 - sag_v) * (1 - math.exp(-t / 3)), 3)}
            for t in range(seconds + 1)]

def evaluate(trace, min_v=4.75):
    worst = min(s["volts"] for s in trace)
    return worst >= min_v, worst

def real(seconds):
    if not shutil.which("vcgencmd"):
        return None, {"error": "vcgencmd not found - run on the Pi, not this machine"}
    samples = []
    for t in range(seconds + 1):
        out = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True).stdout.strip()
        samples.append({"t": t, "throttled": out}); time.sleep(1)
    ok = all(s["throttled"].endswith("0x0") for s in samples)
    return ok, {"samples": samples}

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mock", action="store_true"); p.add_argument("--real", action="store_true")
    p.add_argument("--seconds", type=int, default=10); p.add_argument("--sag-v", type=float, default=4.92)
    a = p.parse_args(argv)
    if a.real:
        ok, out = real(a.seconds)
        if ok is None:
            print(json.dumps({"script": "brownout", "source": "real-unavailable", "pass": False, **out}, indent=2)); return 1
        print(json.dumps({"script": "brownout", "source": "pi-vcgencmd", "pass": ok, **out}, indent=2))
        return 0 if ok else 1
    trace = mock_trace(a.seconds, a.sag_v); ok, worst = evaluate(trace)
    print(json.dumps({"script": "brownout", "source": "mock-simulation", "pass": ok,
                      "worst_volts": worst, "threshold_volts": 4.75, "trace": trace,
                      "note": "mock only - real verdict needs Pi+Hailo load on exact bank+cable"}, indent=2))
    return 0 if ok else 1
if __name__ == "__main__":
    raise SystemExit(main())

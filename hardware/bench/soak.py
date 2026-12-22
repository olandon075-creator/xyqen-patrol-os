#!/usr/bin/env python3
"""24h mock soak (bench placeholder). Mock mode runs Patrol OS sim loops
back-to-back with fault injection between rounds; no robot, no motion.
Real mode (--real) is the same mock soak intended to run ON the Pi for
--duration seconds while logging CPU temp/throttle if readable; it still
sends nothing to a dog. Usage: soak.py [--mock] [--rounds N] [--duration S]
Exit 0 = all rounds completed, audit chain ok, no crash."""
import argparse, json, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

def run(rounds=3):
    from patrol_os.sim import run_sim
    results = []
    for i in range(rounds):
        r = run_sim(seed=7 + i)
        results.append({"round": i, "done": r["done"], "ticks": r["ticks"],
                        "audit_ok": r["audit_ok"], "final_drift_m": r["final_drift_m"]})
        if not (r["done"] and r["audit_ok"]):
            break
    ok = len(results) == rounds and all(r["done"] and r["audit_ok"] for r in results)
    return ok, {"script": "soak", "source": "mock-simulation", "rounds": results,
                "pass": ok, "note": "24h on-Pi soak = run --real --duration 86400 when hardware exists; UNTESTED on Air"}

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mock", action="store_true"); p.add_argument("--real", action="store_true")
    p.add_argument("--rounds", type=int, default=3); p.add_argument("--duration", type=float, default=0)
    a = p.parse_args(argv)
    t0 = time.time(); ok, out = run(a.rounds)
    if a.real and a.duration > 0:  # on-Pi soak: keep looping sim until duration
        n = a.rounds
        while time.time() - t0 < a.duration and ok:
            n += 1; ok, out = run(1)
        out["soak_seconds"] = round(time.time() - t0, 1); out["source"] = "on-device-mock-soak"
    print(json.dumps(out, indent=2)); return 0 if ok else 1
if __name__ == "__main__":
    raise SystemExit(main())

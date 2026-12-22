#!/usr/bin/env python3
"""Power-bank runtime-to-cutoff bench (mock-runnable, no dog, no purchase).

Closes the script gap named in docs/research/cycle2-fmea.md F6 /
runtime row: "bank Wh-to-cutoff ... (no script yet)". The question:
does the exact companion bank+cable deliver enough Wh, for long
enough, at a clean voltage, without a thermal cutoff, to outlast a
dog pack -- or does the brain die on a dog with charge left (F1
effect, slower onset)?

Mock mode runs a SYNTHETIC load profile against a synthetic bank.
Every mock number is labelled NOT a measurement: it proves only the
evaluation arithmetic (Wh integration, cutoff-sag and thermal-cutoff
detection, verdict tiers), never a real bank's runtime.

--real fails honestly unless given --meter-csv: a log from an
external USB power meter (the only Wh source; a Pi alone cannot
meter its own input energy, and vcgencmd presence does not change
that). With --meter-csv it ingests that log and applies the same
evaluation. Nothing here connects to or moves a robot, taps a dog
battery, or authorizes buying a bank.

Pass/fail thresholds are tied to hardware/sensitivity.py ESTIMATEs
(imported, not copied, so they cannot drift silently):
  runtime low/center/high = companion_runtime_h(bank_wh,
      draw_w=(draw, draw, draw))          [usable ASSUMPTION triple]
  delivered-Wh low/center/high = bank_wh * ASSUMPTION_BANK_USABLE
  brownout bar  = BROWNOUT_MIN_V (4.75 V, bench/brownout.py bar)
  thermal bar   = SOC_LIMIT_C (80 C, bench/thermal.py bar)
Verdicts: PASS_CENTER (meets center ESTIMATE, terminal cutoff
event present, avg load within 10% below the assumed draw, no
thermal cutoff), INCOMPLETE (center Wh/runtime but no cutoff
event -- log ended live -- or avg load well under the assumed
draw), PASS_LOW_ONLY (meets only the low ESTIMATE: the
usable-fraction assumption was optimistic, plan earlier swaps),
FAIL (below low, prolonged brownout-band sag, or thermal cutoff
before energy cutoff). A 1% integration tolerance applies to the
runtime/Wh comparisons (sample-interval trapezoid error).

CSV log schema (mock --csv-out writes it; real bench must produce
it -- meter columns from the USB meter, soc_temp_c/throttled from
the Pi, bank_temp_c from a probe or blank):
  t_s,wall_iso,source,phase,volts,amps,watts,soc_temp_c,
  bank_temp_c,throttled,cumulative_wh,event
  t_s          seconds since load start, monotonic increasing
  wall_iso     ISO-8601 wall clock (blank in mock: sim time only)
  source       mock-synthetic | meter  (never relabel mock rows)
  phase        load phase name (idle/patrol/burst/.../cutoff)
  volts/amps   at the Pi end of the cable, not the bank terminals
  watts        volts*amps (recomputed on ingest, column advisory)
  soc_temp_c   Pi SoC temp; bank_temp_c bank case temp or blank
  throttled    vcgencmd get_throttled value or blank
  cumulative_wh advisory; recomputed on ingest by trapezoid
  event        blank | cutoff | thermal_cutoff | brownout_start
Record bank model/serial, cable, ambient, and load with every real
result -- a pass without its conditions is not a pass (bench README).

Usage:
  bank_runtime.py [--mock] [--bank-wh 37] [--draw-w 8]
                  [--usable-frac 0.70] [--cable-ohm 0.10]
                  [--ambient-c 25] [--soc-delta-c 42]
                  [--step-s 60] [--csv-out PATH]
  bank_runtime.py --real --meter-csv PATH [--bank-wh 37] [--draw-w 8]
"""
import argparse, csv, json, math, os, shutil, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import sensitivity as sens  # ESTIMATE thresholds; single source of truth

CSV_FIELDS = ["t_s", "wall_iso", "source", "phase", "volts", "amps",
              "watts", "soc_temp_c", "bank_temp_c", "throttled",
              "cumulative_wh", "event"]
# Synthetic 4-phase cycle, mean exactly 1.0 x draw_w. At the 8 W
# center draw the phases are 5/8/12/7 W, spanning sensitivity's
# COMPANION_DRAW_W low/center/high. Burst must stay within the
# 5V/3A bank class (15 W), hence draw_w <= 10.
PHASES = [("idle", 0.625), ("patrol", 1.0), ("burst", 1.5),
          ("patrol_plus", 0.875)]
BANK_CLASS_W = 15.0            # 5V/3A class (sensitivity BANK_CLASS_A)
TOL = 0.01                     # integration tolerance on verdict tiers
CUTOFF_GRACE_S = 120.0         # final knee before cutoff != brownout sag
LOAD_TOL = 0.10                # avg load may undershoot draw_w by this
                               # fraction and still PASS_CENTER; below
                               # that the bench did not prove the
                               # assumed patrol draw (Cycle 4 closing)
# Synthetic bank voltage shape (ASSUMPTION, mock only): open-circuit
# volts sag gently with charge used, then fall off a knee in the
# last 2% so a healthy bank cuts off cleanly instead of lingering
# in the brownout band. Cable drop I*R is subtracted on top.
V_FULL, V_KNEE, V_CUTOFF = 5.18, 5.02, 4.55
KNEE_AT = 0.995                # fraction of usable Wh where knee starts
V_HARD_FLOOR = 4.5             # below this the Pi is assumed rebooting
THERMAL_TAU_S = 600.0          # synthetic SoC warm-up time constant


def _check(name, v, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)) \
            or not math.isfinite(v) or not (lo <= v <= hi):
        raise ValueError(f"{name}={v!r} outside [{lo}, {hi}]")
    return float(v)


def thresholds(bank_wh=sens.BANK_NOMINAL_WH, draw_w=8.0):
    """Verdict bars from sensitivity ESTIMATEs (low/center/high)."""
    _check("bank_wh", bank_wh, 1.0, 1000.0)
    _check("draw_w", draw_w, 0.1, 100.0)
    rt = sens.companion_runtime_h(bank_wh=bank_wh,
                                  draw_w=(draw_w, draw_w, draw_w))
    u = sens.ASSUMPTION_BANK_USABLE
    return {
        "runtime_h": {"low": rt.low, "center": rt.center, "high": rt.high},
        "delivered_wh": {"low": bank_wh * u[0], "center": bank_wh * u[1],
                         "high": bank_wh * u[2]},
        "brownout_min_v": sens.BROWNOUT_MIN_V,
        "soc_limit_c": sens.SOC_LIMIT_C,
        "basis": rt.basis, "kind": "ESTIMATE thresholds, not measurements",
    }


def _bank_volts(frac_used, load_w, cable_ohm):
    frac_used = min(frac_used, 1.0)   # step overshoot past usable Wh
    if frac_used < KNEE_AT:
        v_open = V_FULL + (V_KNEE - V_FULL) * (frac_used / KNEE_AT)
    else:
        v_open = V_KNEE + (V_CUTOFF - V_KNEE) * \
            ((frac_used - KNEE_AT) / (1.0 - KNEE_AT))
    return v_open - (load_w / 5.0) * cable_ohm


def mock_samples(bank_wh=sens.BANK_NOMINAL_WH, draw_w=8.0,
                 usable_frac=sens.ASSUMPTION_BANK_USABLE[1],
                 cable_ohm=sens.ASSUMPTION_CABLE_OHM[1],
                 ambient_c=25.0, soc_delta_c=sens.ASSUMPTION_SOC_DELTA_C[1],
                 step_s=60.0):
    """Synthetic discharge to cutoff. NOT a measurement of any bank."""
    _check("bank_wh", bank_wh, 1.0, 1000.0)
    _check("draw_w", draw_w, 0.1, BANK_CLASS_W / 1.5)
    _check("usable_frac", usable_frac, 0.05, 1.0)
    _check("cable_ohm", cable_ohm, 0.0, 2.0)
    _check("ambient_c", ambient_c, -20.0, 60.0)
    _check("soc_delta_c", soc_delta_c, 0.0, 100.0)
    _check("step_s", step_s, 1.0, 3600.0)
    usable_wh = bank_wh * usable_frac
    samples, cum_wh, t, i = [], 0.0, 0.0, 0
    while True:
        phase, mult = PHASES[i % len(PHASES)]
        load_w = draw_w * mult
        frac = cum_wh / usable_wh
        volts = _bank_volts(frac, load_w, cable_ohm)
        temp = ambient_c + soc_delta_c * (1.0 - math.exp(-t / THERMAL_TAU_S))
        event = ""
        if temp >= sens.SOC_LIMIT_C:
            event = "thermal_cutoff"
        elif frac >= 1.0 or volts < V_HARD_FLOOR:
            event = "cutoff"      # usable Wh spent, or voltage collapsed
        samples.append({
            "t_s": t, "wall_iso": "", "source": "mock-synthetic",
            "phase": phase if not event else "cutoff",
            "volts": round(volts, 3), "amps": round(load_w / 5.0, 3),
            "watts": round(load_w, 3), "soc_temp_c": round(temp, 1),
            "bank_temp_c": "", "throttled": "",
            "cumulative_wh": round(cum_wh, 4), "event": event})
        if event:
            break
        cum_wh += load_w * step_s / 3600.0
        t += step_s
        i += 1
        if i > 200000:            # unreachable with validated inputs
            raise ValueError("mock discharge did not reach cutoff")
    return samples


def evaluate(samples, bank_wh=sens.BANK_NOMINAL_WH, draw_w=8.0):
    """Wh delivered, cutoff sag, thermal cutoff, verdict tier.

    Pure function over CSV-schema samples; used identically for mock
    and meter-ingested logs. Watts are recomputed as volts*amps when
    both are present (mock watts are the synthetic load itself, so
    mock rows carry amps=load/5 and volts as modelled -- recomputing
    would double-count cable sag, hence mock uses its watts column).
    """
    if len(samples) < 2:
        raise ValueError("need at least 2 samples to integrate")
    th = thresholds(bank_wh, draw_w)
    wh, brownout_s = 0.0, 0.0
    prev = None
    for s in samples:
        _check("t_s", s["t_s"], 0.0, 1e7)
        _check("volts", s["volts"], 0.0, 30.0)
        _check("watts", s["watts"], 0.0, 1000.0)
        if prev is not None:
            dt = s["t_s"] - prev["t_s"]
            if dt <= 0:
                raise ValueError("t_s must strictly increase")
            wh += 0.5 * (prev["watts"] + s["watts"]) * dt / 3600.0
            # Sag inside the final CUTOFF_GRACE_S before a cutoff
            # event is the bank's knee (clean cutoff); sag earlier
            # than that is prolonged brownout. No cutoff event in
            # the log = no grace.
            grace_start = samples[-1]["t_s"] - CUTOFF_GRACE_S \
                if samples[-1].get("event") == "cutoff" else math.inf
            # Only the final-knee grace exempts sag (Cycle 4
            # closing): an event label on a sagging sample --
            # brownout_start above all -- counts toward brownout,
            # it does not excuse it.
            if prev["volts"] < th["brownout_min_v"] \
                    and prev["t_s"] < grace_start:
                brownout_s += dt
        prev = s
    duration_h = (samples[-1]["t_s"] - samples[0]["t_s"]) / 3600.0
    # Live = not the terminal cutoff/thermal sample;
    # brownout_start samples are live sagging samples and belong
    # in min-live-volts.
    live = [s for s in samples
            if s.get("event") not in ("cutoff", "thermal_cutoff")]
    grace_start = samples[-1]["t_s"] - CUTOFF_GRACE_S \
        if samples[-1].get("event") == "cutoff" else math.inf
    pre_knee = [s for s in live if s["t_s"] < grace_start] or live
    min_live_v = min((s["volts"] for s in pre_knee), default=None)
    last = samples[-1]
    thermal_cutoff = any(s.get("event") == "thermal_cutoff"
                         or (s.get("soc_temp_c") not in ("", None)
                             and float(s["soc_temp_c"]) >= th["soc_limit_c"])
                         for s in samples)
    peak_temp = max((float(s["soc_temp_c"]) for s in samples
                     if s.get("soc_temp_c") not in ("", None)),
                    default=None)
    # Cutoff sag: how far volts had fallen when output died, and
    # whether the bank lingered in the brownout band before dying.
    cutoff_v = last["volts"] if last.get("event") == "cutoff" else None
    reasons = []
    if thermal_cutoff:
        reasons.append(f"thermal cutoff: SoC reached {peak_temp} C "
                       f"(bar <{th['soc_limit_c']:.0f} C)")
    if brownout_s > 0:
        reasons.append(f"prolonged brownout sag: {brownout_s:.0f} s "
                       f"below {th['brownout_min_v']} V before cutoff")
    # Verdict honesty (Cycle 4 closing, queue #3): PASS_CENTER is
    # a claim about a clean cutoff at the assumed draw, so it
    # additionally requires (a) a terminal cutoff event -- a log
    # that ended live (truncated, or low-current auto-shutoff)
    # proves neither cutoff behaviour nor remaining capacity --
    # and (b) average load within LOAD_TOL below draw_w (runtime
    # at half load says nothing about sag at patrol draw; load
    # above draw_w is stronger evidence, not a failure). Center
    # Wh/runtime without those conditions is INCOMPLETE, never a
    # pass.
    avg_load_w = wh / duration_h if duration_h else None
    cutoff_present = last.get("event") == "cutoff"
    load_ok = (avg_load_w is not None
               and avg_load_w >= draw_w * (1 - LOAD_TOL))
    if wh < th["delivered_wh"]["low"] * (1 - TOL) \
            or duration_h < th["runtime_h"]["low"] * (1 - TOL):
        verdict = "FAIL"
        reasons.append("delivered Wh/runtime below low ESTIMATE")
    elif wh >= th["delivered_wh"]["center"] * (1 - TOL) \
            and duration_h >= th["runtime_h"]["center"] * (1 - TOL):
        if cutoff_present and load_ok:
            verdict = "PASS_CENTER"
        else:
            verdict = "INCOMPLETE"
            if not cutoff_present:
                reasons.append(
                    "no cutoff event: log ended live (truncated "
                    "or auto-shutoff?); center Wh/runtime without "
                    "a clean cutoff is not PASS_CENTER")
            if not load_ok:
                reasons.append(
                    f"avg load {avg_load_w:.2f} W below assumed "
                    f"draw {draw_w} W by more than "
                    f"{LOAD_TOL:.0%}: bench did not prove the "
                    "assumed patrol draw")
    else:
        verdict = "PASS_LOW_ONLY"
        reasons.append("meets low ESTIMATE only: usable-fraction "
                       "assumption optimistic, swap bank earlier")
        if not cutoff_present:
            reasons.append("no cutoff event: log ended live")
    if thermal_cutoff or brownout_s > 0:
        verdict = "FAIL"
    return {
        "verdict": verdict,
        "pass": verdict == "PASS_CENTER",
        "delivered_wh": round(wh, 3),
        "runtime_h": round(duration_h, 3),
        "avg_load_w": round(avg_load_w, 3)
        if avg_load_w is not None else None,
        "avg_load_ok": load_ok,
        "cutoff_event_present": cutoff_present,
        "min_live_volts": min_live_v,
        "cutoff_volts": cutoff_v,
        "cutoff_sag_v": round(5.0 - cutoff_v, 3)
        if cutoff_v is not None else None,
        "brownout_s_below_bar": brownout_s,
        "peak_soc_temp_c": peak_temp,
        "thermal_cutoff": thermal_cutoff,
        "cutoff_event": last.get("event") or "none (log ended live)",
        "thresholds": th,
        "reasons": reasons,
    }


def write_csv_log(path, samples):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        w.writeheader()
        for s in samples:
            w.writerow({k: s.get(k, "") for k in CSV_FIELDS})


def read_meter_csv(path):
    """Ingest a real bench log in CSV_FIELDS schema. Raises ValueError
    on any schema/number problem -- never guesses at a bad log."""
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError("meter CSV has no data rows")
    missing = [k for k in ("t_s", "volts", "amps", "source")
               if k not in rows[0]]
    if missing:
        raise ValueError(f"meter CSV missing columns: {missing}")
    samples = []
    for n, r in enumerate(rows, start=2):
        try:
            volts, amps = float(r["volts"]), float(r["amps"])
            s = {"t_s": float(r["t_s"]), "volts": volts, "amps": amps,
                 "watts": volts * amps, "source": "meter",
                 "soc_temp_c": r.get("soc_temp_c", ""),
                 "event": (r.get("event") or "").strip()}
        except (TypeError, ValueError):
            raise ValueError(f"meter CSV line {n}: non-numeric t_s/volts/amps")
        # Honesty boundary (Cycle 4 closing, queue #3): real data
        # must positively declare source="meter" on every row.
        # Refusing only mock-labelled rows let a mock CSV with the
        # source column stripped ingest as meter data.
        source = (r.get("source") or "").strip()
        if source == "mock-synthetic":
            raise ValueError("refusing mock-synthetic rows as real data")
        if source != "meter":
            raise ValueError(
                f"meter CSV line {n}: source must be 'meter' on "
                f"every row, got {source!r}")
        samples.append(s)
    return samples


def real(meter_csv, bank_wh, draw_w):
    """Real verdict needs a USB-meter Wh log. Without one, fail
    honestly naming what is missing; never fabricate a pass."""
    if not meter_csv:
        missing = ["USB power-meter CSV log (--meter-csv) in the "
                   "documented schema: Wh delivered cannot be derived "
                   "from the Pi alone"]
        if not shutil.which("vcgencmd"):
            missing.append("vcgencmd (not on a Pi: no throttled/temp "
                           "logging either)")
        return None, {"error": "real bench unavailable here",
                      "missing": missing,
                      "note": "run on the Pi under real load with the "
                              "exact bank+cable and a USB meter inline; "
                              "record bank/cable/ambient/load"}
    try:
        samples = read_meter_csv(meter_csv)
        out = evaluate(samples, bank_wh, draw_w)
    except (OSError, ValueError) as e:
        return None, {"error": f"meter CSV unusable: {e}"}
    return out["pass"], out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--mock", action="store_true")
    p.add_argument("--real", action="store_true")
    p.add_argument("--meter-csv", default=None)
    p.add_argument("--bank-wh", type=float, default=sens.BANK_NOMINAL_WH)
    p.add_argument("--draw-w", type=float, default=8.0)
    p.add_argument("--usable-frac", type=float,
                   default=sens.ASSUMPTION_BANK_USABLE[1])
    p.add_argument("--cable-ohm", type=float,
                   default=sens.ASSUMPTION_CABLE_OHM[1])
    p.add_argument("--ambient-c", type=float, default=25.0)
    p.add_argument("--soc-delta-c", type=float,
                   default=sens.ASSUMPTION_SOC_DELTA_C[1])
    p.add_argument("--step-s", type=float, default=60.0)
    p.add_argument("--csv-out", default=None)
    a = p.parse_args(argv)
    try:
        if a.real:
            ok, out = real(a.meter_csv, a.bank_wh, a.draw_w)
            if ok is None:
                print(json.dumps({"script": "bank_runtime",
                                  "source": "real-unavailable",
                                  "pass": False, **out}, indent=2))
                return 1
            print(json.dumps({"script": "bank_runtime",
                              "source": "meter-csv", **out}, indent=2))
            return 0 if ok else 1
        samples = mock_samples(a.bank_wh, a.draw_w, a.usable_frac,
                               a.cable_ohm, a.ambient_c, a.soc_delta_c,
                               a.step_s)
        out = evaluate(samples, a.bank_wh, a.draw_w)
        if a.csv_out:
            write_csv_log(a.csv_out, samples)
    except (OSError, ValueError) as e:
        print(json.dumps({"script": "bank_runtime", "pass": False,
                          "error": str(e)}, indent=2))
        return 2
    print(json.dumps({
        "script": "bank_runtime", "source": "mock-synthetic",
        "note": "NOT a measurement: synthetic load profile + synthetic "
                "bank; proves evaluation arithmetic only. Real verdict "
                "needs exact bank+cable, USB meter, Pi under load.",
        "inputs": {"bank_wh": a.bank_wh, "draw_w": a.draw_w,
                   "usable_frac_assumption": a.usable_frac,
                   "cable_ohm_assumption": a.cable_ohm,
                   "ambient_c": a.ambient_c,
                   "soc_delta_c_assumption": a.soc_delta_c},
        "samples": len(samples),
        "csv_out": a.csv_out, **out}, indent=2))
    return 0 if out["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

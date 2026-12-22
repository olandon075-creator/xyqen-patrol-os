#!/usr/bin/env python3
"""Hardware/power/thermal/solar sensitivity model — ESTIMATES ONLY.

Pure stdlib. Every output is an Estimate(low, center, high) with a stated
basis. Nothing here is measured on Landon's Go2 Air, a Pi, a power bank,
or a solar dock; no hardware exists yet (see docs/CLAIMS.md UNKNOWN:
real runtime, battery % accuracy, Pi brownout/thermal, patrol W draw).

Inputs are cited from repo docs; coefficients the repo does not contain
are named ASSUMPTION_* constants, flagged as unmeasured, and exposed as
parameters so a bench result can replace them. This model makes no
motion claim and authorizes no purchase. No battery tapping anywhere:
dog energy is official packs only, companion energy is its own bank.

Cited inputs:
- BT2-05 pack 236.8 Wh, 1-2 h, ~2 h std charge; BT2-06 432 Wh claimed,
  1.5 h fast charge 33.6 V/9 A, Air fit UNPROVEN (written-fit gate)
  [docs/CLAIMS.md, hardware/bom-final.csv, docs/research/solar-dock.md]
- Patrol draw ~120-180 W moving; lying near-idle, balance-standing burns
  motor power [docs/research/solar-dock.md]
- Governor battery thresholds: <=30% blocks patrol/return, <=15% sits
  [docs/CLAIMS.md] -> usable-to-reserve fraction 0.70, to-critical 0.85
- Pi 5 + Hailo ~5-12 W load, ~8 W avg patrol; 37 Wh (10 Ah) bank =
  3-4 h ideal, 2.5-3.5 h real; Pi wants 5V/5A, banks are 5V/3A class
  [hardware/HARDWARE-SPEC.md, hardware/bom-final.csv]
- Backpack ~1.05 kg budget, <=1.5 kg cap, payload ~7 kg (10 max),
  dog ~15 kg [HARDWARE-SPEC.md, CLAIMS.md]
- Manual operating range 5-35 C; charge 0-45 C shade supervised
  [CLAIMS.md, MOUNT-WIRING-NOTES.md]; Columbia July avg high 92.7 F
  (33.7 C), mean max 100.1 F (37.8 C) [CLAIMS.md]
- Solar Columbia ~5.2 PSH/day annual, Dec ~3.6-4.1, June ~5.7;
  chain efficiency 0.68 = 0.85 x 0.80 [docs/research/solar-dock.md]
- Bench pass bars: brownout worst >=4.75 V / throttled flag 0x0;
  thermal peak <80 C no throttling, 30 min loaded [hardware/bench/]
- Battery cycle life unpublished; "200+ cycles" is one secondary claim
  [CLAIMS.md] -> cycle-life outputs are scenario arithmetic, not a spec
"""
import argparse
import json
import math
from dataclasses import dataclass

# --- Cited constants (repo docs, see module docstring) ---
PACK_WH = {"BT2-05": 236.8, "BT2-06": 432.0}  # BT2-06 claimed, fit unproven
PATROL_DRAW_W = (120.0, 150.0, 180.0)          # low/center/high moving
RESERVE_FRACTION = 0.30                        # governor return threshold
CRITICAL_FRACTION = 0.15                       # governor sit threshold
COMPANION_DRAW_W = (5.0, 8.0, 12.0)            # Pi+Hailo load, ~8 avg
BANK_NOMINAL_WH = 37.0                         # 10,000 mAh bank
BANK_CLASS_A = 3.0                             # 5V/3A class (Pi wants 5A)
BACKPACK_KG = 1.05
BACKPACK_CAP_KG = 1.5
DOG_KG = 15.0
PSH = {"december": (3.6, 3.8, 4.1), "annual": (4.6, 5.2, 5.2),
       "june": (5.2, 5.7, 5.7)}                # low bound: flat-GHI-ish Dec/annual
SOLAR_CHAIN_EFF = 0.68
AMBIENT_MANUAL_C = (5.0, 35.0)
SOC_LIMIT_C = 80.0                             # bench thermal pass bar
BROWNOUT_MIN_V = 4.75                          # bench brownout pass bar
CHARGE_H = {"BT2-05": 2.0, "BT2-06": 1.5}      # std / fast, claimed

# --- ASSUMPTIONS: not in repo docs, unmeasured, replace with bench data ---
ASSUMPTION_BANK_USABLE = (0.60, 0.70, 0.80)    # calibrated so 37Wh@8W
#   center = 3.2 h, inside spec's "2.5-3.5 h real"; NOT a measurement
ASSUMPTION_IDLE_DRAW_W = (15.0, 25.0, 40.0)    # lying, motors near-idle
ASSUMPTION_MASS_K = (0.5, 1.0, 1.5)            # draw += k*(m_pack/m_dog)
ASSUMPTION_SOC_DELTA_C = (35.0, 42.0, 50.0)    # SoC rise over ambient, loaded, in mount
ASSUMPTION_CABLE_OHM = (0.05, 0.10, 0.20)      # USB-C loop resistance, short cable
ASSUMPTION_BANK_OUT_V = (5.0, 5.1, 5.2)        # bank output under load
ASSUMPTION_SOLAR_EFF = (0.55, SOLAR_CHAIN_EFF, 0.75)
# Cold capacity factor per degC below 20 C (generic Li-ion shape, NOT
# Unitree data): 0.4-1.0 %/C. Heat: no capacity credit above 20 C;
# heat risk is degradation/shutdown, modeled as flags, not Wh.
ASSUMPTION_COLD_PER_C = (0.004, 0.007, 0.010)


@dataclass(frozen=True)
class Estimate:
    low: float
    center: float
    high: float
    unit: str
    basis: str

    def __post_init__(self):
        for v in (self.low, self.center, self.high):
            if isinstance(v, bool) or not isinstance(v, (int, float)) \
                    or (isinstance(v, int) and abs(v) > 10 ** 15) \
                    or not math.isfinite(v):
                raise ValueError("Estimate values must be finite")
        if not (self.low <= self.center <= self.high):
            raise ValueError(f"Estimate out of order: {self}")

    def as_dict(self):
        return {"low": round(self.low, 3), "center": round(self.center, 3),
                "high": round(self.high, 3), "unit": self.unit,
                "basis": self.basis, "kind": "ESTIMATE"}


def _check(name, v, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)) \
            or (isinstance(v, int) and abs(v) > 10 ** 15) \
            or not math.isfinite(v) or not (lo <= v <= hi):
        raise ValueError(f"{name}={v!r} outside [{lo}, {hi}]")
    return float(v)


def _triple(name, t, lo, hi):
    # None / non-iterable / str raised TypeError (reviewer R12);
    # every invalid input here is a ValueError.
    if isinstance(t, (str, bytes)) or not hasattr(t, "__iter__"):
        raise ValueError(f"{name} must be (low, center, high)")
    t = tuple(t)
    if len(t) != 3:
        raise ValueError(f"{name} must be (low, center, high)")
    a, b, c = (_check(name, x, lo, hi) for x in t)
    if not (a <= b <= c):
        raise ValueError(f"{name} triple out of order: {t}")
    return a, b, c


def cold_capacity_factor(ambient_c):
    """ESTIMATE pack capacity factor vs ambient (cold only)."""
    _check("ambient_c", ambient_c, -20.0, 60.0)
    below = max(0.0, 20.0 - ambient_c)
    lo_k, mid_k, hi_k = ASSUMPTION_COLD_PER_C
    return Estimate(max(0.5, 1.0 - hi_k * below), 1.0 - mid_k * below,
                    1.0 - lo_k * below, "fraction",
                    "ASSUMPTION_COLD_PER_C generic Li-ion shape; "
                    "Unitree publishes no derating curve (CLAIMS UNKNOWN)")


def dog_runtime_h(pack="BT2-05", duty=1.0, backpack_kg=BACKPACK_KG,
                  ambient_c=25.0, stop_at="reserve",
                  moving_w=PATROL_DRAW_W, idle_w=ASSUMPTION_IDLE_DRAW_W,
                  mass_k=ASSUMPTION_MASS_K):
    """ESTIMATE patrol hours from full to governor reserve/critical.

    Runtime to *empty* is never the planning number: the governor blocks
    patrol at <=30% and sits at <=15% (CLAIMS.md), so stop_at='reserve'
    spends only 70% of nameplate energy.
    """
    if pack not in PACK_WH:
        raise ValueError(f"unknown pack {pack!r}")
    if stop_at not in ("reserve", "critical", "empty"):
        raise ValueError(f"stop_at={stop_at!r}")
    _check("duty", duty, 0.0, 1.0)
    _check("backpack_kg", backpack_kg, 0.0, 10.0)
    mv = _triple("moving_w", moving_w, 1.0, 1000.0)
    idl = _triple("idle_w", idle_w, 0.0, 1000.0)
    k = _triple("mass_k", mass_k, 0.0, 5.0)
    spend = {"reserve": 1.0 - RESERVE_FRACTION,
             "critical": 1.0 - CRITICAL_FRACTION, "empty": 1.0}[stop_at]
    cap = cold_capacity_factor(ambient_c)
    # avg draw: duty*moving*(mass penalty) + (1-duty)*idle
    def avg(m, i, kk):
        return duty * m * (1.0 + kk * backpack_kg / DOG_KG) + (1 - duty) * i
    draw_lo, draw_mid, draw_hi = avg(mv[0], idl[0], k[0]), \
        avg(mv[1], idl[1], k[1]), avg(mv[2], idl[2], k[2])
    wh = PACK_WH[pack] * spend
    flags = ""
    if duty == 0:
        flags += "; duty=0 is IDLE-ONLY runtime, not patrol"
    if backpack_kg > BACKPACK_CAP_KG:
        flags += (f"; WARNING backpack {backpack_kg}kg exceeds "
                  f"{BACKPACK_CAP_KG}kg cap (scenario only)")
    return Estimate(wh * cap.low / draw_hi, wh * cap.center / draw_mid,
                    wh * cap.high / draw_lo, "hours",
                    f"{pack} {PACK_WH[pack]}Wh x {spend:.2f} spendable to "
                    f"{stop_at}; moving {mv}W duty={duty}, idle ASSUMPTION "
                    f"{idl}W, backpack {backpack_kg}kg mass-k ASSUMPTION "
                    f"{k}; draw/Wh unmeasured (T6/T10){flags}")


def companion_runtime_h(bank_wh=BANK_NOMINAL_WH, draw_w=COMPANION_DRAW_W,
                        usable=ASSUMPTION_BANK_USABLE):
    """ESTIMATE Pi+Hailo hours per power bank."""
    _check("bank_wh", bank_wh, 1.0, 1000.0)
    d = _triple("draw_w", draw_w, 0.1, 200.0)
    u = _triple("usable", usable, 0.05, 1.0)
    return Estimate(bank_wh * u[0] / d[2], bank_wh * u[1] / d[1],
                    bank_wh * u[2] / d[0], "hours",
                    f"bank {bank_wh}Wh nominal x usable ASSUMPTION {u} / "
                    f"draw {d}W (HARDWARE-SPEC ~8W avg); usable is a "
                    "CIRCULAR calibration to the spec range, not a "
                    "measurement; bench brownout/runtime replaces both")


def brownout_headroom(load_w=12.0, bank_out_v=ASSUMPTION_BANK_OUT_V,
                      cable_ohm=ASSUMPTION_CABLE_OHM):
    """ESTIMATE voltage at Pi input + current vs 5V/3A bank class.

    Pass bar is bench/brownout.py: worst >=4.75 V and throttled 0x0.
    This says which (load, cable) combos are even plausible; only the
    exact bank+cable on the bench settles it (MOUNT-WIRING-NOTES).
    """
    _check("load_w", load_w, 0.1, 100.0)
    v = _triple("bank_out_v", bank_out_v, 4.0, 6.0)
    r = _triple("cable_ohm", cable_ohm, 0.0, 2.0)
    amps = load_w / 5.0

    def volts_at_pi(v_bank, r_cable):
        # Constant-POWER load (reviewer R12): as voltage sags the
        # Pi draws MORE current, so constant-amps-at-5V was
        # optimistic. Solve V = Vbank - (load/V)*R, i.e.
        # V^2 - Vbank*V + load*R = 0; no real root = collapse (0 V).
        disc = v_bank * v_bank - 4.0 * load_w * r_cable
        if disc < 0:
            return 0.0
        return (v_bank + math.sqrt(disc)) / 2.0

    return {
        "load_w": load_w, "amps_at_5v": round(amps, 2),
        "bank_class_a": BANK_CLASS_A,
        "current_headroom_a": round(BANK_CLASS_A - amps, 2),
        "volts_at_pi": Estimate(
            volts_at_pi(v[0], r[2]), volts_at_pi(v[1], r[1]),
            volts_at_pi(v[2], r[0]), "volts",
            "constant-power load solve V=Vbank-(load/V)*R; bank-out "
            "ASSUMPTION assumed load-independent (optimistic), cable "
            "ASSUMPTION; bench bar >=4.75V").as_dict(),
        "pass_bar_v": BROWNOUT_MIN_V, "kind": "ESTIMATE"}


def soc_temp_c(ambient_c, delta_c=ASSUMPTION_SOC_DELTA_C):
    """ESTIMATE Pi SoC temp in mount vs bench <80 C pass bar."""
    _check("ambient_c", ambient_c, -20.0, 60.0)
    d = _triple("delta_c", delta_c, 0.0, 100.0)
    return Estimate(ambient_c + d[0], ambient_c + d[1], ambient_c + d[2],
                    "degC",
                    f"ambient {ambient_c}C + loaded-in-mount delta "
                    f"ASSUMPTION {d}C; bench/thermal.py 30min soak "
                    f"replaces delta; bar <{SOC_LIMIT_C:.0f}C no throttle")


def thermal_headroom(ambient_c):
    """ESTIMATE margin to SoC limit + manual ambient ceiling flags."""
    soc = soc_temp_c(ambient_c)
    return {
        "ambient_c": ambient_c,
        "soc_temp_c": soc.as_dict(),
        "margin_to_80c": Estimate(SOC_LIMIT_C - soc.high,
                                  SOC_LIMIT_C - soc.center,
                                  SOC_LIMIT_C - soc.low, "degC",
                                  "negative = over bench bar").as_dict(),
        "over_manual_ambient_max": ambient_c > AMBIENT_MANUAL_C[1],
        "under_manual_ambient_min": ambient_c < AMBIENT_MANUAL_C[0],
        "kind": "ESTIMATE"}


def solar_wh_day(panel_w, season="annual", eff=ASSUMPTION_SOLAR_EFF,
                 psh=None):
    """ESTIMATE usable Wh/day into dog packs (nameplate x PSH x chain)."""
    _check("panel_w", panel_w, 1.0, 10000.0)
    if psh is None:
        if season not in PSH:
            raise ValueError(f"season={season!r}, want {sorted(PSH)}")
        psh = PSH[season]
    p = _triple("psh", psh, 0.0, 12.0)
    e = _triple("eff", eff, 0.05, 1.0)
    asym = ("; PSH center==high (cited average, no sourced upper "
            "bound: high is NOT a true upper bound, center sits at "
            "top of PSH range)" if p[1] == p[2] else "")
    return Estimate(panel_w * p[0] * e[0], panel_w * p[1] * e[1],
                    panel_w * p[2] * e[2], "Wh/day",
                    f"{panel_w}Wp x PSH {p} ({season}, solar-dock.md "
                    f"NREL-based) x chain eff {e} (0.68 cited, range "
                    "ASSUMPTION); typical-year avg, cloudy weeks far "
                    f"less{asym}")


def solar_charges_day(panel_w, season="annual", pack="BT2-05"):
    """ESTIMATE full-equivalent pack charges/day from the dock."""
    if pack not in PACK_WH:
        raise ValueError(f"unknown pack {pack!r}")
    wh = solar_wh_day(panel_w, season)
    return Estimate(wh.low / PACK_WH[pack], wh.center / PACK_WH[pack],
                    wh.high / PACK_WH[pack], f"{pack} charges/day",
                    f"solar Wh/day / {PACK_WH[pack]}Wh nameplate; "
                    "full-equivalent, before station curtailment when full")


def charge_cycles_day(patrol_h_day, duty=1.0, pack="BT2-05",
                      backpack_kg=BACKPACK_KG, ambient_c=25.0):
    """ESTIMATE pack full-equivalent cycles/day for a patrol schedule.

    Cycle life is unpublished (CLAIMS UNKNOWN); pair with
    days_to_cycles() only as scenario arithmetic.
    """
    _check("patrol_h_day", patrol_h_day, 0.0, 24.0)
    rt = dog_runtime_h(pack, duty, backpack_kg, ambient_c, "empty")
    # cycles/day = hours demanded / hours per full pack (invert range)
    return Estimate(patrol_h_day / rt.high, patrol_h_day / rt.center,
                    patrol_h_day / rt.low, "full-equivalent cycles/day",
                    f"{patrol_h_day}h/day demanded / full-pack runtime "
                    f"ESTIMATE; swap rotation spreads this across packs")


def days_to_cycles(cycles, cycles_day):
    """Scenario days to reach `cycles` at a cycles/day Estimate."""
    _check("cycles", cycles, 1.0, 100000.0)
    if not isinstance(cycles_day, Estimate) or cycles_day.low <= 0:
        raise ValueError("cycles_day must be a positive Estimate")
    return Estimate(cycles / cycles_day.high, cycles / cycles_day.center,
                    cycles / cycles_day.low, "days",
                    f"{cycles} cycles is a scenario input (only source: "
                    "one secondary '200+' claim, CLAIMS UNKNOWN), "
                    "not a Unitree spec")


def rotation_packs_needed(pack="BT2-05", duty=1.0):
    """ESTIMATE packs for continuous patrol: 1 on dog + charging pipeline.

    packs = 1 + ceil(charge_h / runtime_to_reserve_h). Charge times are
    claimed (BT2-05 ~2h std, BT2-06 1.5h fast); swap labour excluded.
    """
    if pack not in PACK_WH:
        raise ValueError(f"unknown pack {pack!r}")
    rt = dog_runtime_h(pack, duty, stop_at="reserve")
    ch = CHARGE_H[pack]
    return {"pack": pack, "charge_h_claimed": ch,
            "runtime_to_reserve_h": rt.as_dict(),
            "packs_low": 1 + math.ceil(ch / rt.high),
            "packs_center": 1 + math.ceil(ch / rt.center),
            "packs_high": 1 + math.ceil(ch / rt.low),
            "basis": "1 on dog + ceil(charge/runtime) charging; "
                     "BT2-06 fit unproven, written gate applies",
            "kind": "ESTIMATE"}


def sweep(fn, values, **kw):
    """Run fn(value, **kw) over values -> list of {input, estimate}."""
    out = []
    for v in values:
        r = fn(v, **kw)
        out.append({"input": v,
                    "estimate": r.as_dict() if isinstance(r, Estimate) else r})
    return out


def report():
    """Default sensitivity tables (all ESTIMATE)."""
    return {
        "kind": "ESTIMATE - no hardware measured",
        "dog_runtime_to_reserve_h_by_duty": sweep(
            lambda d: dog_runtime_h(duty=d), [1.0, 0.75, 0.5, 0.25]),
        "dog_runtime_bt2_06_claimed_h": dog_runtime_h("BT2-06").as_dict(),
        "dog_runtime_by_backpack_kg": sweep(
            lambda m: dog_runtime_h(backpack_kg=m), [0.0, 0.7, 1.05, 1.5, 3.0]),
        "dog_runtime_by_ambient_c": sweep(
            lambda t: dog_runtime_h(ambient_c=t), [5.0, 15.0, 25.0, 35.0]),
        "companion_runtime_h_per_bank": companion_runtime_h().as_dict(),
        "companion_runtime_by_draw_w": sweep(
            lambda w: companion_runtime_h(draw_w=(w, w, w)), [5.0, 8.0, 12.0]),
        "brownout_by_load_w": [brownout_headroom(w) for w in (5.0, 8.0, 12.0, 15.0)],
        "thermal_by_ambient_c": [thermal_headroom(t)
                                 for t in (25.0, 30.0, 33.7, 35.0, 37.8)],
        "solar_wh_day": {f"{w}W_{s}": solar_wh_day(w, s).as_dict()
                         for w in (200, 300, 400)
                         for s in ("december", "annual", "june")},
        "solar_charges_day_400w": {s: solar_charges_day(400, s).as_dict()
                                   for s in ("december", "annual", "june")},
        "cycles_day_4h_patrol": charge_cycles_day(4.0).as_dict(),
        "days_to_200_cycles_4h": days_to_cycles(
            200, charge_cycles_day(4.0)).as_dict(),
        "rotation": {p: rotation_packs_needed(p) for p in PACK_WH},
    }


def _fmt(e):
    return f"{e['low']:.2f} / {e['center']:.2f} / {e['high']:.2f} {e['unit']}"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    r = report()
    if a.json:
        print(json.dumps(r, indent=2))
        return 0
    print("ESTIMATE ONLY - nothing measured on hardware. low/center/high\n")
    print("Dog runtime to 30% reserve, BT2-05, by duty cycle:")
    for row in r["dog_runtime_to_reserve_h_by_duty"]:
        print(f"  duty {row['input']:.2f}: {_fmt(row['estimate'])}")
    print(f"BT2-06 (claimed, fit unproven) duty 1.0: "
          f"{_fmt(r['dog_runtime_bt2_06_claimed_h'])}")
    print("Dog runtime by backpack kg (duty 1.0):")
    for row in r["dog_runtime_by_backpack_kg"]:
        print(f"  {row['input']:.2f} kg: {_fmt(row['estimate'])}")
    print(f"Companion per 37Wh bank: {_fmt(r['companion_runtime_h_per_bank'])}")
    print("Brownout volts at Pi by load (bar >=4.75V):")
    for b in r["brownout_by_load_w"]:
        print(f"  {b['load_w']:.0f}W ({b['amps_at_5v']}A, headroom "
              f"{b['current_headroom_a']}A): {_fmt(b['volts_at_pi'])}")
    print("Thermal margin to 80C SoC bar by ambient:")
    for t in r["thermal_by_ambient_c"]:
        flag = " OVER manual 35C max" if t["over_manual_ambient_max"] else ""
        print(f"  {t['ambient_c']}C: margin {_fmt(t['margin_to_80c'])}{flag}")
    print("Solar Wh/day (Dec/annual/June):")
    for w in (200, 300, 400):
        cells = "  ".join(_fmt(r["solar_wh_day"][f"{w}W_{s}"])
                          for s in ("december", "annual", "june"))
        print(f"  {w}W: {cells}")
    print(f"Cycles/day at 4h patrol: {_fmt(r['cycles_day_4h_patrol'])}; "
          f"days to 200 cycles (scenario): {_fmt(r['days_to_200_cycles_4h'])}")
    for pack, rot in r["rotation"].items():
        print(f"Rotation {pack}: {rot['packs_low']}-{rot['packs_high']} packs "
              f"(center {rot['packs_center']}) for continuous patrol")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

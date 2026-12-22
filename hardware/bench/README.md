# Bench scripts — placeholders, mock-runnable, no dog

All default to mock and exit 0; `--real` probes actual Pi hardware and
fails honestly where it doesn't exist (never fabricates a pass).
Nothing here connects to or moves a robot.

| Script | Mock proves | Real verdict needed (when parts exist) | Pass bar |
|---|---|---|---|
| `soak.py` | Patrol OS sim rounds + audit chain | 24 h on-Pi: `soak.py --real --duration 86400` + fault injection | All rounds done, audit ok, no crash/reboot |
| `brownout.py` | Voltage-trace evaluation logic | Pi+Hailo under YOLO load on exact bank+cable, `vcgencmd get_throttled` | Throttled flag `0x0` whole run; worst ≥4.75 V if metered |
| `thermal.py` | Temp-curve evaluation logic | 30 min loaded soak in mount, SC ambient | Peak <80 °C, no throttling |
| `yolo_bench.py` | Synthetic workload timing (labeled NOT fps) | Hailo HEF + day/night clips; CPU fallback separately | Measured fps vs claimed 60–80 Hailo / 5–8 CPU; person recall on clips |

```bash
cd ~/workspace/go2-air-patrol
for s in soak brownout thermal yolo_bench; do python3 hardware/bench/$s.py --mock; done
python3 -m unittest discover -s hardware/bench -p 'test_*.py' -v
```

Order on hardware day: brownout first (power gates everything), thermal,
YOLO, then soak. Record bank/cable/ambient/clip set with every result —
a pass without its conditions is not a pass.

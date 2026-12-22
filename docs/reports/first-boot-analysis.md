> **SYNTHETIC / MOCK LOG -- NOT ROBOT DATA.** Numbers below exercise the analyzer only and prove nothing about a real Air.

# First-boot analysis

- Log: `first_boot_synthetic_good.jsonl` (sha256 `6d83cab696c159c0...`, 377 records, schema v1)
- Firmware: SYNTHETIC-1.1.15 | serial hash: sha256:406173b393f7134d | observed IP: 192.168.12.1
- Handshake: {"aes_path": "aes_key_stored_0600", "busy_error": false, "con_notify_ms": 120, "connect_seconds": 3.5, "dtls_ms": 640, "ice_ms": 480, "offer_ms": 240, "path": "ap", "validation_ms": 900}
- **Verdict: MARGIN HOLDS on sensor latency alone (measured <= assumed; placeholder kept, not shrunk). Command latency + brake still assumed until T7.**

## Steps

| Step | Result | Log line |
|---|---|---|
| T0 | pass | 1 |
| T1 | pass | 2 |
| T2 | pass | 3 |
| T3 | pass | 4 |
| T4 | pass | 5 |
| T5 | pass | 6 |
| T6 | blocked | 7 |

## Topics (sample-measured rate / jitter)

| Topic | n | Rate Hz | Gap p50/p95/p99/max ms | Jitter sd ms | Payload p50/p95 B | Lines |
|---|---|---|---|---|---|---|
| `camera` | 150 | 15.00 | 66.6/69.6/69.7/69.7 | 2.1 | 38000/38000 | 9-377 |
| `rt/sportmodestate` | 100 | 10.00 | 100.1/103.0/103.0/103.0 | 2.1 | 640/640 | 8-376 |
| `rt/utlidar/robot_pose` | 50 | 5.00 | 200.2/203.0/203.0/203.0 | 2.1 | 128/128 | 11-373 |
| `rt/utlidar/voxel_map` | 70 | 7.00 | 142.8/145.8/145.9/145.9 | 2.1 | 46000/50000 | 10-374 |

## Camera

- Size 1280x720, fps 15.00 (samples), latency p50/p95/max ms 210/240/240 (log line 5)

## Voxel

- Topic `rt/utlidar/voxel_map`, rate 7.00 Hz (samples), appearance p95 0.250 s, clearing p95 0.900 s, ghost max 2.000 s (log line 6)
- Payload p50/p95/max B 46000/50000/50000; points/frame p50/p95 8600/9000

## Pose drift

- `rt/utlidar/robot_pose`: 50 samples over 9.8 s, max displacement 0.055 m, end 0.055 m, yaw range 0.98 deg, 0.335 m/min (log lines 11-373)

## Stop margin recomputed (measured vs assumed)

Assumed placeholders (patrol_os/obstacle.py): sensor 0.30 s, command 0.21 s, brake 0.50 m/s^2, base 0.30 m. Measured sensor latency: 0.250 s (appearance p95 (T5 event latency)). Effective sensor used: 0.300 s (measured may raise, never shrink; command/brake stay assumed until T7).

| Speed m/s | Assumed stop m | Measured-latency stop m | Delta m |
|---|---|---|---|
| 0.2 | 0.442 | 0.442 | 0.000 |
| 0.6 | 0.966 | 0.966 | 0.000 |

**Verdict: MARGIN HOLDS on sensor latency alone (measured <= assumed; placeholder kept, not shrunk). Command latency + brake still assumed until T7.**

## Errors in log

- line 7 [T6] SYNTHETIC blocked: Gate A not recorded

## CLAIMS proposals (propose only -- never auto-applied)

- [NOT ELIGIBLE (SYNTHETIC log)] AP IP is 192.168.12.1 -- log line 3: T2 pass, observed_ip=192.168.12.1
- [NOT ELIGIBLE (SYNTHETIC log)] Unofficial WebRTC route can reach this Air (read-only) -- log line 4: T2 connect + T3 sportmodestate stream pass
- [NOT ELIGIBLE (SYNTHETIC log)] AES key required on fw >=1.1.15 and stored 0600 -- log line 2: T1 pass, aes_path=aes_key_stored_0600, fw=SYNTHETIC-1.1.15
- [NOT ELIGIBLE (SYNTHETIC log)] Camera is 720p15 -- log line 5: measured 1280x720 @ 15.00 fps (samples)
- [NOT ELIGIBLE (SYNTHETIC log)] LiDAR/voxel rate ~7 Hz -- log line 6: measured voxel rate 7.00 Hz 
- [NOT ELIGIBLE (SYNTHETIC log)] WebRTC forwards compressed voxel map, not raw rt/utlidar/cloud -- log line 6: voxel topic=rt/utlidar/voxel_map, raw cloud samples=absent
- [NOT ELIGIBLE (SYNTHETIC log)] Lidar pose rt/utlidar/robot_pose + sport odometry exist -- log line 11: pose topics sampled: ['rt/sportmodestate', 'rt/utlidar/robot_pose']

See the companion .diff for the proposed ledger edit. A human must review and apply it; this tool never writes docs/CLAIMS.md.

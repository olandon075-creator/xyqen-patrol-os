# LiDAR point mapping — XYQEN Go v1.1 (MOCK)

> **Blunt status: no real LiDAR data exists in this app.** The LiDAR
> tab renders a deterministic synthetic room cloud, labeled MOCK in
> the header, the viewer, the stats, and the export header. Nothing
> here proves the Go2 Air's L2 stream, rate, axes, latency, or
> ghosting. Those are T5 measurements on the real unit, owner
> present. Do not navigate, patrol, or judge clearance from this tab.

## What shipped in v1.1

- **LiDAR tab** (7th tab: Home/Pair/Drive/Camera/**LiDAR**/Patrol/
  Settings), true-black native Canvas viewer, no new permissions.
- **3D point cloud** (mock room: walls, floor grid, two obstacle
  boxes, anonymous person-sized blob, ceiling beams), points
  colored cyan→green by height, drawn far-to-near.
- **Voxel map:** 0.10 m voxel downsample with centroids
  (`LidarMap.voxelDownsample`), raw → voxel counts shown.
- **Occupancy:** top-down 0.25 m cells counting returns above floor
  level (z > 0.08 m); occupied/total + percent shown. Top-down
  button switches pitch to 90° for the occupancy-style view.
- **Overlays:** amber mock geofence, cyan mock route loop, green
  dog marker + heading tick at origin, 1 m floor grid.
- **Stats:** raw/voxel points, density per m², occupancy cells,
  nearest/farthest return, frame age, rate shown as
  "— [mock; L2 ~7 Hz claimed, unmeasured]".
- **Controls:** drag rotate (yaw/pitch clamped), pinch zoom
  (0.4–3.0× clamped), Rotate/Zoom buttons, Top-down / 3D view,
  Clear (→ EMPTY warning state), Regen mock, Simulate stale,
  Export mock PLY (prepared in memory only, header labeled
  MOCK/synthetic, nothing written or uploaded).
- **Core:** `android/.../LidarMap.java`, pure Java, JVM-tested
  (`android/tests/LidarTest.java`, 56 checks). Deterministic seed,
  sanitize (drop NaN/inf/null/absurd-range), projection math,
  freshness verdicts, mock PLY export.

## Safety semantics (mirrors governor research)

- **Fresh-but-empty is the worst case** (false clear). EMPTY,
  STALE (>500 ms, the governor voxel-stale limit), future-stamped,
  and NO_FRAME are all hard warnings in red — never an all-clear.
- Stale/empty renders dimmed with "MOCK — STALE/EMPTY, DO NOT
  TRUST" in the viewer.
- Even a FRESH frame is labeled "[MOCK] — still not a real sensor."
- The tab holds no motion token, sends nothing, and cannot ungate
  Drive/Patrol. Map display is never a motion basis.

## Data pipeline design (future, gated — not built)

```
Go2 L2 compressed voxel map (claimed, ~5–7 Hz, fw-dependent)
  → gated WebRTC data channel (one client, LAN only, AES if fw ≥1.1.15)
  → Pi/bodyd decode (libvoxel-equivalent; format claimed, unverified)
  → timestamp + pose transform (odom; drift unknown until T5)
  → sanitize: drop NaN/inf/absurd range, reject future stamps
  → voxel downsample 0.10 m → occupancy 0.25 m + obstacle gate
  → governor freshness checks (voxel ≤500 ms, empty = stop)
  → LAN-only summary frames to XYQEN Go LiDAR tab (this viewer)
  → local retention only; export explicit, labeled, deletable
```

Design rules carried over: LAN-only, no cloud upload of maps
(home-layout privacy), no facial recognition (person = anonymous
blob/tracklet only), stale data renders stale, one client at a
time (official app XOR XYQEN Go/code), decline firmware updates,
no root/flash/safety-disable to get the stream — if the stream
requires any of those, stop.

## Proven / claimed / unknown

### Proven
- Mock viewer, voxel/occupancy/projection/stats math, freshness
  warnings, and export labeling — JVM tests (56 LiDAR checks) +
  signed APK build. Renders screenshot-checked (not phone shots):
  `android/xyqen-go-v11-lidar.png`, `...-lidar-top.png`.
- No new permissions; LiDAR tab works fully offline.

### Claimed (public research, unverified on this Air)
- L2 voxel map streams over WebRTC at ~5–7 Hz (single-unit Pro
  blog data in prior research; Air/firmware may differ).
- Compressed voxel format decodable without root/flash.
- Pose/odom available alongside voxels for map-frame transforms.

### Unknown (T5 territory)
- Actual rate, axes/sign conventions, latency, ghosting,
  fresh-but-empty behavior, range accuracy at taped distances,
  pose drift, and whether this Air/firmware exposes the stream
  at all. Phone install/render performance also untested.

**Bottom line:** v1.1 LiDAR is a labeled mock viewer + tested
mapping math + a gated pipeline design. Real point mapping starts
at T5 measurement, not before.

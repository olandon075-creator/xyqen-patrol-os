#!/usr/bin/env python3
"""Perception for Go2 Air patrol.

Two inputs, both optional and both mockable:
1. LiDAR VOXEL map (compressed; raw cloud not forwarded over WebRTC —
   Claude correction) -> nearest
   obstacle range in the robot's front sector. Pure-python, tested.
2. Camera frames (WebRTC video receive) -> person detection hook.
   Uses ultralytics YOLO only if installed; otherwise reports
   'unavailable' honestly instead of pretending.

Point convention (verify on your unit in the first test!): x forward,
y left, z up, metres. If your cloud uses a different frame, fix
front_sector_min_range's axis mapping — the tests pin the math, not
the robot's frame.
"""
import math
import os
import time


def front_sector_min_range(points, sector_deg=60.0, max_range=5.0,
                           min_height=-0.2, max_height=1.2):
    """Nearest point range (m) inside a forward cone, or None if clear.

    points: iterable of (x, y, z) tuples, x forward / y left / z up.
    Ignores points behind, outside the cone, beyond max_range, and
    outside the height band (floor/ceiling noise).
    """
    half = math.radians(sector_deg) / 2.0
    best = None
    for p in points or []:
        try:
            x, y, z = float(p[0]), float(p[1]), float(p[2])
        except (TypeError, ValueError, IndexError):
            continue
        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
            continue  # NaN point must not poison the min range
        if x < -0.05:  # behind the robot
            continue
        if x <= 0.05 and abs(y) > 0.35:
            continue  # beside the body, not in front of the nose
        if not (min_height <= z <= max_height):
            continue
        if abs(math.atan2(y, x)) > half:
            continue
        r = math.hypot(x, y)
        if r > max_range:
            continue
        if best is None or r < best:
            best = r
    return best


class MockPerception:
    """Scripted perception for dry-run/tests.

    obstacle_at_tick: tick index from which an obstacle is 'seen'
    (range obstacle_range) until cleared. person_at_tick similar.
    """

    def __init__(self, obstacle_at_tick=None, obstacle_range=0.5,
                 person_at_tick=None):
        self.obstacle_at_tick = obstacle_at_tick
        self.obstacle_range = obstacle_range
        self.person_at_tick = person_at_tick
        self.tick_count = 0
        self.cleared = False

    def tick(self):
        self.tick_count += 1
        obstacle = None
        if (self.obstacle_at_tick is not None and not self.cleared
                and self.tick_count >= self.obstacle_at_tick):
            obstacle = self.obstacle_range
        person = (self.person_at_tick is not None
                  and self.tick_count >= self.person_at_tick)
        return {"obstacle_range_m": obstacle, "person": bool(person),
                "source": "mock"}

    def clear_obstacle(self):
        self.cleared = True


class LivePerception:
    """Skeleton wiring driver callbacks into the same tick() shape.

    Fail-closed: until fresh (<STALE_S) LiDAR arrives, tick() reports
    unknown/stale and patrol must stop -- "no data" is never "clear".
    Person detection runs only with locally pre-provisioned weights
    (YOLO_WEIGHTS env or ./yolov8n.pt); it never downloads (local-only).
    """

    STALE_S = 0.5

    def __init__(self, obstacle_stop_m=0.8, clock=time.monotonic):
        self.obstacle_stop_m = obstacle_stop_m
        self._clock = clock
        self._points = []
        self._lidar_t = None
        self._frame = None
        self._frame_t = None
        self._model = None
        self.person_status = "not-loaded"

    def on_lidar(self, points, t=None):
        self._points = points
        self._lidar_t = self._clock() if t is None else t

    def on_frame(self, frame, t=None):
        self._frame = frame
        self._frame_t = self._clock() if t is None else t

    def _person_in_frame(self):
        if self._frame is None:
            return False
        if self._model is None:
            weights = os.environ.get("YOLO_WEIGHTS", "yolov8n.pt")
            if not os.path.isfile(weights):
                self.person_status = "unavailable: no local weights (no download)"
                self._model = False
                return False
            # WS6: .pt checkpoints are pickle-shaped; loading one is
            # code execution. Require a reviewed SHA-256 pin
            # (YOLO_WEIGHTS_SHA256) matching the exact file, or the
            # detector stays honestly unavailable. No pin, no load,
            # no download, ever.
            pin = os.environ.get("YOLO_WEIGHTS_SHA256", "").strip().lower()
            if len(pin) != 64 or any(
                    c not in "0123456789abcdef" for c in pin):
                self.person_status = (
                    "unavailable: YOLO_WEIGHTS_SHA256 pin required "
                    "(unpinned weights are never loaded)")
                self._model = False
                return False
            import hashlib
            digest = hashlib.sha256()
            with open(weights, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    digest.update(chunk)
            if digest.hexdigest() != pin:
                self.person_status = (
                    "unavailable: weights sha256 mismatch vs pin")
                self._model = False
                return False
            try:
                from ultralytics import YOLO
                self._model = YOLO(weights)
                self.person_status = "yolo-loaded"
            except Exception as e:
                self.person_status = f"unavailable: {type(e).__name__}"
                self._model = False
                return False
        if self._model is False:
            return False
        results = self._model.predict(self._frame, classes=[0], conf=0.5,
                                      verbose=False)
        return any(len(r.boxes) > 0 for r in results)

    def tick(self, now=None):
        now = self._clock() if now is None else now
        lidar_age = None if self._lidar_t is None else now - self._lidar_t
        frame_age = None if self._frame_t is None else now - self._frame_t
        stale = (lidar_age is None or not math.isfinite(lidar_age)
                 or lidar_age < 0 or lidar_age > self.STALE_S)
        return {
            "obstacle_range_m": (None if stale else
                                 front_sector_min_range(self._points)),
            "person": False if stale else self._person_in_frame(),
            "person_status": self.person_status,
            "lidar_age_s": lidar_age,
            "frame_age_s": frame_age,
            "stale": stale,
            "unknown": stale,
            "source": "live" if not stale else "live-stale",
        }

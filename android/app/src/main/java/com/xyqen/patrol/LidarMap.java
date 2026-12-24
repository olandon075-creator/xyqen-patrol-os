package com.xyqen.patrol;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Random;

/**
 * LiDAR point-mapping core for XYQEN Go v1.1 — pure Java, no Android,
 * no I/O, JVM-testable.
 *
 * MOCK ONLY. Every point here is synthetic (deterministic room +
 * obstacles). Nothing in this class reads a robot, a socket, or a
 * sensor, and no result from it may be presented as real LiDAR.
 * The future real pipeline (docs/LIDAR-MAPPING.md) is: Go2 L2
 * compressed voxel map over the gated WebRTC data channel -> decode
 * on Pi/bodyd -> timestamp + pose transform -> voxel downsample ->
 * occupancy + obstacle gate -> LAN-only summary frames to this app.
 * Until T5 measures rate/axes/latency on the real Air, all of that
 * is claimed/unknown, and this viewer stays a labeled mock.
 *
 * Safety semantics mirrored from Patrol OS governor research:
 * fresh-but-empty voxel frames are the worst case (false clear), so
 * EMPTY and STALE are hard warnings, never "all clear".
 */
public final class LidarMap {
    private LidarMap() {}

    /** Frame freshness verdict. EMPTY/STALE must warn, never clear. */
    public enum Freshness { FRESH, STALE, EMPTY, NO_FRAME }

    /** Governor voxel-stale limit mirrored from Patrol OS (500 ms). */
    public static final long STALE_MS = 500;
    /** Default voxel edge for downsampling, metres. */
    public static final double VOXEL_M = 0.10;
    /** Occupancy grid cell edge, metres. */
    public static final double CELL_M = 0.25;
    /** Mock scene extents, metres (room half-size). */
    public static final double ROOM_HALF_M = 4.0;

    public static final class Point {
        public final double x, y, z; // metres, x fwd, y left, z up
        public Point(double x, double y, double z) {
            this.x = x; this.y = y; this.z = z;
        }
        public double range() { return Math.sqrt(x * x + y * y + z * z); }
        public boolean finite() {
            return Double.isFinite(x) && Double.isFinite(y) && Double.isFinite(z);
        }
    }

    public static final class Frame {
        public final List<Point> points;
        public final long stampMs;
        public final boolean mock;
        public Frame(List<Point> points, long stampMs, boolean mock) {
            this.points = points == null ? new ArrayList<>() : points;
            this.stampMs = stampMs;
            this.mock = mock;
        }
    }

    public static final class Stats {
        public int rawPoints, voxelPoints, occupiedCells, totalCells;
        public double densityPerM2, nearestM, farthestM, meanHeightM;
        public Freshness freshness = Freshness.NO_FRAME;
        public long ageMs = -1;
    }

    /** Deterministic synthetic room: walls, floor ring, two boxes, a
     *  person-sized blob. Same seed -> same cloud, so renders/tests
     *  are reproducible. Explicitly NOT sensor data. */
    public static Frame mockFrame(long stampMs, long seed) {
        Random r = new Random(seed);
        List<Point> pts = new ArrayList<>();
        double h = ROOM_HALF_M;
        // Walls: perimeter sampled every ~0.12 m, heights 0..2.2 m.
        for (double t = -h; t <= h; t += 0.20) {
            for (double z = 0.05; z <= 2.2; z += 0.30) {
                double j = (r.nextDouble() - 0.5) * 0.02;
                pts.add(new Point(t + j, -h, z));
                pts.add(new Point(t + j, h, z));
                pts.add(new Point(-h, t + j, z));
                pts.add(new Point(h, t + j, z));
            }
        }
        // Floor grid (sparse, so the map reads as a floor not a slab).
        for (double x = -h; x <= h; x += 0.55)
            for (double y = -h; y <= h; y += 0.55)
                pts.add(new Point(x, y, 0.0));
        // Obstacle box A (crate) front-left, box B (bin) right.
        addBox(pts, r, 1.6, 1.2, 0.55, 0.55, 0.8);
        addBox(pts, r, 2.3, -1.5, 0.45, 0.45, 1.05);
        // Person-sized blob ahead (anonymous presence, no identity).
        for (int i = 0; i < 260; i++) {
            double a = r.nextDouble() * Math.PI * 2;
            double rad = 0.16 + r.nextDouble() * 0.08;
            pts.add(new Point(2.9 + Math.cos(a) * rad,
                    0.35 + Math.sin(a) * rad, r.nextDouble() * 1.75));
        }
        // Ceiling beams hint (sparse high returns).
        for (double t = -h; t <= h; t += 0.25) {
            pts.add(new Point(t, -1.2, 2.45));
            pts.add(new Point(t, 1.4, 2.45));
        }
        return new Frame(pts, stampMs, true);
    }

    private static void addBox(List<Point> pts, Random r,
                               double cx, double cy, double sx, double sy, double sz) {
        for (double x = cx - sx / 2; x <= cx + sx / 2; x += 0.09)
            for (double z = 0.05; z <= sz; z += 0.12) {
                double j = (r.nextDouble() - 0.5) * 0.015;
                pts.add(new Point(x + j, cy - sy / 2, z));
                pts.add(new Point(x + j, cy + sy / 2, z));
            }
        for (double y = cy - sy / 2; y <= cy + sy / 2; y += 0.09)
            for (double z = 0.05; z <= sz; z += 0.12) {
                pts.add(new Point(cx - sx / 2, y, z));
                pts.add(new Point(cx + sx / 2, y, z));
            }
        for (double x = cx - sx / 2; x <= cx + sx / 2; x += 0.12)
            for (double y = cy - sy / 2; y <= cy + sy / 2; y += 0.12)
                pts.add(new Point(x, y, sz));
    }

    /** Drop non-finite / absurd-range points. Real pipeline must do
     *  this before anything trusts a frame (NaN fail-open lesson). */
    public static List<Point> sanitize(List<Point> in, double maxRangeM) {
        List<Point> out = new ArrayList<>();
        if (in == null) return out;
        for (Point p : in) {
            if (p == null || !p.finite()) continue;
            if (maxRangeM > 0 && p.range() > maxRangeM) continue;
            out.add(p);
        }
        return out;
    }

    /** Voxel downsample: one centroid per occupied voxel cell. */
    public static List<Point> voxelDownsample(List<Point> in, double voxelM) {
        if (in == null || in.isEmpty() || voxelM <= 0) return new ArrayList<>();
        Map<String, double[]> acc = new LinkedHashMap<>();
        for (Point p : in) {
            if (p == null || !p.finite()) continue;
            long ix = (long) Math.floor(p.x / voxelM);
            long iy = (long) Math.floor(p.y / voxelM);
            long iz = (long) Math.floor(p.z / voxelM);
            String k = ix + "," + iy + "," + iz;
            double[] a = acc.get(k);
            if (a == null) { a = new double[4]; acc.put(k, a); }
            a[0] += p.x; a[1] += p.y; a[2] += p.z; a[3] += 1;
        }
        List<Point> out = new ArrayList<>(acc.size());
        for (double[] a : acc.values())
            out.add(new Point(a[0] / a[3], a[1] / a[3], a[2] / a[3]));
        return out;
    }

    /** Top-down occupancy: map "ix,iy" -> hit count for points above
     *  floor level (z > 0.08 m), so floor returns don't mark walls. */
    public static Map<String, Integer> occupancy(List<Point> in, double cellM) {
        Map<String, Integer> grid = new LinkedHashMap<>();
        if (in == null || cellM <= 0) return grid;
        for (Point p : in) {
            if (p == null || !p.finite() || p.z <= 0.08) continue;
            long ix = (long) Math.floor(p.x / cellM);
            long iy = (long) Math.floor(p.y / cellM);
            String k = ix + "," + iy;
            Integer c = grid.get(k);
            grid.put(k, c == null ? 1 : c + 1);
        }
        return grid;
    }

    public static Freshness freshness(Frame f, long nowMs) {
        if (f == null) return Freshness.NO_FRAME;
        if (f.points == null || f.points.isEmpty()) return Freshness.EMPTY;
        long age = nowMs - f.stampMs;
        if (age < 0 || age > STALE_MS) return Freshness.STALE; // future stamp = untrusted
        return Freshness.FRESH;
    }

    /** Operator warning text. EMPTY/STALE/NO_FRAME are warnings,
     *  never an all-clear (fresh-but-empty = false clear risk). */
    public static String warning(Freshness fr) {
        switch (fr) {
            case FRESH: return "Frame fresh [MOCK] — still not a real sensor.";
            case STALE: return "⚠ STALE voxel frame (>500 ms) — governor would stop. Do not trust map.";
            case EMPTY: return "⚠ EMPTY voxel frame — false-clear risk. Governor must stop, never proceed.";
            default: return "⚠ NO voxel frame — no map, no motion basis.";
        }
    }

    public static Stats stats(Frame f, long nowMs) {
        Stats s = new Stats();
        s.freshness = freshness(f, nowMs);
        if (f == null) return s;
        s.ageMs = nowMs - f.stampMs;
        List<Point> clean = sanitize(f.points, 30.0);
        s.rawPoints = clean.size();
        List<Point> vox = voxelDownsample(clean, VOXEL_M);
        s.voxelPoints = vox.size();
        Map<String, Integer> occ = occupancy(vox, CELL_M);
        s.occupiedCells = occ.size();
        int side = (int) Math.ceil((ROOM_HALF_M * 2) / CELL_M);
        s.totalCells = side * side;
        double area = (ROOM_HALF_M * 2) * (ROOM_HALF_M * 2);
        s.densityPerM2 = area > 0 ? s.voxelPoints / area : 0;
        s.nearestM = Double.POSITIVE_INFINITY;
        double sumZ = 0;
        for (Point p : vox) {
            double d = Math.sqrt(p.x * p.x + p.y * p.y);
            if (d > 0.05 && d < s.nearestM) s.nearestM = d;
            if (d > s.farthestM) s.farthestM = d;
            sumZ += p.z;
        }
        if (!vox.isEmpty()) s.meanHeightM = sumZ / vox.size();
        if (!Double.isFinite(s.nearestM)) s.nearestM = 0;
        return s;
    }

    /** Mock patrol route + geofence (metres, same frame as points). */
    public static List<Point> mockRoute() {
        List<Point> r = new ArrayList<>();
        r.add(new Point(-2.6, -2.6, 0));
        r.add(new Point(-2.6, 2.6, 0));
        r.add(new Point(2.6, 2.6, 0));
        r.add(new Point(2.6, -2.6, 0));
        r.add(new Point(-2.6, -2.6, 0));
        return r;
    }

    public static List<Point> mockGeofence() {
        List<Point> g = new ArrayList<>();
        double h = 3.2;
        g.add(new Point(-h, -h, 0)); g.add(new Point(-h, h, 0));
        g.add(new Point(h, h, 0)); g.add(new Point(h, -h, 0));
        g.add(new Point(-h, -h, 0));
        return g;
    }

    /**
     * Project a point to view space. yaw/pitch in radians, zoom is a
     * scale multiplier. Returns {screenX, screenY, depth} in metres
     * (caller scales to pixels); larger depth = farther (draw first).
     * Top-down when pitch ~= 90 degrees.
     */
    public static double[] project(Point p, double yaw, double pitch) {
        double cy = Math.cos(yaw), sy = Math.sin(yaw);
        double cp = Math.cos(pitch), sp = Math.sin(pitch);
        double x1 = p.x * cy - p.y * sy;          // rotate about z
        double y1 = p.x * sy + p.y * cy;
        double depth = x1 * cp + p.z * sp;        // tilt about view x-axis
        double up = -x1 * sp + p.z * cp;
        return new double[]{y1, up, depth};
    }

    /** Points sorted far-to-near for painter's-algorithm drawing. */
    public static List<Point> sortedForDraw(List<Point> in, final double yaw, final double pitch) {
        List<Point> out = new ArrayList<>(in == null ? new ArrayList<>() : in);
        java.util.Collections.sort(out, new Comparator<Point>() {
            @Override public int compare(Point a, Point b) {
                return Double.compare(project(b, yaw, pitch)[2], project(a, yaw, pitch)[2]);
            }
        });
        return out;
    }

    public static double clampZoom(double z) {
        if (!Double.isFinite(z)) return 1.0;
        return Math.max(0.4, Math.min(3.0, z));
    }

    public static double clampPitch(double p) {
        if (!Double.isFinite(p)) return 0.9;
        return Math.max(0.05, Math.min(Math.PI / 2, p));
    }

    /** Mock export (PLY-like ASCII). Header screams MOCK so an
     *  exported file can never be mistaken for real LiDAR capture. */
    public static String exportMockPly(Frame f) {
        List<Point> vox = voxelDownsample(sanitize(f == null ? null : f.points, 30.0), VOXEL_M);
        StringBuilder sb = new StringBuilder();
        sb.append("ply\nformat ascii 1.0\n");
        sb.append("comment XYQEN Go MOCK point cloud - synthetic, NOT real LiDAR\n");
        sb.append("element vertex ").append(vox.size()).append("\n");
        sb.append("property float x\nproperty float y\nproperty float z\nend_header\n");
        for (Point p : vox)
            sb.append(String.format(Locale.US, "%.3f %.3f %.3f%n", p.x, p.y, p.z));
        return sb.toString();
    }

    public static String statsLine(Stats s, double claimedHz) {
        return String.format(Locale.US,
                "points raw %d → voxel(%.2fm) %d · density %.1f/m²\n"
                + "occupancy %d/%d cells (%.0f%%) · nearest %.2f m · farthest %.2f m\n"
                + "frame age %d ms · rate — [mock; L2 ~%.0f Hz claimed, unmeasured]",
                s.rawPoints, VOXEL_M, s.voxelPoints, s.densityPerM2,
                s.occupiedCells, s.totalCells,
                s.totalCells > 0 ? 100.0 * s.occupiedCells / s.totalCells : 0,
                s.nearestM, s.farthestM, s.ageMs, claimedHz);
    }
}

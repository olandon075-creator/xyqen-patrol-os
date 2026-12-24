package com.xyqen.patrol;

import android.graphics.Bitmap;
import android.graphics.PointF;
import android.graphics.Rect;
import android.media.FaceDetector;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * Perception for XYQEN Go: LiDAR point cloud, owner-only face match,
 * object detection stub + motion blobs. Mirror of web/perception.js.
 *
 * HONESTY RULES (do not weaken):
 * - No fake points. The cloud only holds points handed to addPoints() /
 *   decoded from a real voxel frame, or SIM points from simRoomPoints()
 *   which are labeled SIM everywhere they surface.
 * - Face matching is OWNER-CONSENTED ONLY and EXPERIMENTAL. Exactly one
 *   enrolled template (the owner, explicit consent flag required), held
 *   in memory only. NO stranger database, NO identification of
 *   non-enrolled people: non-matches are "unknown person", full stop.
 *   The feature vector is a normalized grayscale patch, NOT a real
 *   face-recognition embedding: expect false accepts/rejects with
 *   lighting/angle/expression. Never use as security/access control.
 * - Object labels only come from a real model behind ObjectModel.
 *   Without one, status is "model not loaded" and motion blobs are
 *   "unknown object" — heuristics never invent a class name.
 *
 * LiDAR format (v3.1 binary framing — real dog sends BINARY frames
 * ~8 fps/~100 KB/s measured Dec 23 2026, NOT JSON):
 * [uint16-LE headerLen][2 reserved][JSON header][payload]; header data
 * origin/resolution/src_size; Air SLAM variant xmin/ymin/zmin +
 * uint16-LE XYZ millimetres. rt/utlidar/voxel_map_compressed;
 * payload is an LZ4 block decompressing to a bit-packed occupancy grid,
 * MSB-first; byte idx: z = idx / 0x800, y = (idx % 0x800) / 0x10,
 * x_base = (idx % 0x10) * 8, bit adds 0..7 to x;
 * point = (x,y,z) * resolution + origin. Frame semantics UNKNOWN.
 */
public final class Perception {
    private Perception() {}

    public static final int MAX_SRC_SIZE = 4 * 1024 * 1024;
    public static final int MAX_POINTS = 500000;
    /** Experimental owner-match threshold; tune on-device, expect errors. */
    public static final double FACE_THRESHOLD = 0.80;

    // ---------------- LZ4 block decompression ----------------
    public static byte[] lz4DecompressBlock(byte[] src, int expectedSize) {
        if (src == null) throw new IllegalArgumentException("lz4: null input");
        if (expectedSize < 0 || expectedSize > MAX_SRC_SIZE)
            throw new IllegalArgumentException("lz4: bad expectedSize " + expectedSize);
        byte[] out = new byte[expectedSize];
        int ip = 0, op = 0;
        while (ip < src.length) {
            int token = src[ip++] & 0xff;
            int litLen = token >> 4;
            if (litLen == 15) {
                int b;
                do {
                    if (ip >= src.length) throw new IllegalArgumentException("lz4: truncated literal length");
                    b = src[ip++] & 0xff; litLen += b;
                } while (b == 255);
            }
            if (ip + litLen > src.length) throw new IllegalArgumentException("lz4: literal overruns input");
            if (op + litLen > expectedSize) throw new IllegalArgumentException("lz4: output overruns expectedSize");
            System.arraycopy(src, ip, out, op, litLen);
            ip += litLen; op += litLen;
            if (ip >= src.length) break;
            if (ip + 2 > src.length) throw new IllegalArgumentException("lz4: truncated offset");
            int offset = (src[ip] & 0xff) | ((src[ip + 1] & 0xff) << 8); ip += 2;
            if (offset == 0 || offset > op) throw new IllegalArgumentException("lz4: bad offset " + offset);
            int matchLen = token & 0x0f;
            if (matchLen == 15) {
                int b;
                do {
                    if (ip >= src.length) throw new IllegalArgumentException("lz4: truncated match length");
                    b = src[ip++] & 0xff; matchLen += b;
                } while (b == 255);
            }
            matchLen += 4;
            if (op + matchLen > expectedSize) throw new IllegalArgumentException("lz4: match overruns expectedSize");
            for (int i = 0; i < matchLen; i++) { out[op] = out[op - offset]; op++; }
        }
        if (op != expectedSize)
            throw new IllegalArgumentException("lz4: decoded " + op + ", expected " + expectedSize);
        return out;
    }

    // ---------------- Unitree voxel grid ----------------
    /** Returns xyz-interleaved metres. Empty grid = zero points. */
    public static float[] decodeVoxelGrid(byte[] grid, double[] origin, double resolution) {
        if (grid == null) throw new IllegalArgumentException("voxel grid: null");
        double[] org = origin != null && origin.length >= 3 ? origin : new double[]{0, 0, 0};
        double res = resolution > 0 ? resolution : 0.05;
        int count = 0;
        for (byte b : grid) count += Integer.bitCount(b & 0xff);
        if (count > MAX_POINTS) throw new IllegalArgumentException("voxel grid: too many points " + count);
        float[] pts = new float[count * 3];
        int p = 0;
        for (int idx = 0; idx < grid.length; idx++) {
            int byt = grid[idx] & 0xff;
            if (byt == 0) continue;
            int z = idx / 0x800;
            int y = (idx % 0x800) / 0x10;
            int xBase = (idx % 0x10) * 8;
            for (int bit = 0; bit < 8; bit++) {
                if ((byt & (0x80 >> bit)) == 0) continue; // MSB-first
                pts[p++] = (float) ((xBase + bit) * res + org[0]);
                pts[p++] = (float) (y * res + org[1]);
                pts[p++] = (float) (z * res + org[2]);
            }
        }
        return pts;
    }

    public static final class VoxelFrame {
        public final float[] points;
        public final double[] origin;
        public final double resolution;
        public final boolean sim = false;
        public final String label;
        public final String topic;
        VoxelFrame(float[] points, double[] origin, double resolution) {
            this(points, origin, resolution,
                 "LiDAR voxel frame (rt/utlidar/voxel_map_compressed)", null);
        }
        VoxelFrame(float[] points, double[] origin, double resolution,
                   String label, String topic) {
            this.points = points; this.origin = origin;
            this.resolution = resolution; this.label = label;
            this.topic = topic;
        }
    }

    /**
     * Parse one voxel_map_compressed payload. If payload length equals
     * srcSize it is treated as an already-decompressed grid (the
     * rt/utlidar/voxel_map variant); otherwise it is an LZ4 block (which
     * may exceed srcSize when data is incompressible — still valid).
     */
    public static VoxelFrame parseVoxelMapCompressed(byte[] payload, int srcSize,
                                                     double[] origin, double resolution) {
        if (payload == null) throw new IllegalArgumentException("voxel frame: no payload");
        byte[] grid = (srcSize > 0 && payload.length != srcSize)
            ? lz4DecompressBlock(payload, srcSize) : payload;
        double[] org = origin != null && origin.length >= 3
            ? new double[]{origin[0], origin[1], origin[2]} : new double[]{0, 0, 0};
        double res = resolution > 0 ? resolution : 0.05;
        return new VoxelFrame(decodeVoxelGrid(grid, org, res), org, res);
    }


    // ---------------- Binary LiDAR frame (v3.1, real dog) ----------------
    // [uint16-LE headerLen][2 reserved][JSON header][payload]
    // Stock: header data src_size -> LZ4 voxel grid. Air SLAM: header
    // data xmin/ymin/zmin -> packed uint16-LE XYZ millimetres.
    private static String jsonString(String h, String key) {
        java.util.regex.Matcher m = java.util.regex.Pattern.compile(
            "\"" + key + "\"\\s*:\\s*\"([^\"]*)\"").matcher(h);
        return m.find() ? m.group(1) : null;
    }
    private static Double jsonNumber(String h, String key) {
        java.util.regex.Matcher m = java.util.regex.Pattern.compile(
            "\"" + key + "\"\\s*:\\s*(-?[0-9]+(?:\\.[0-9]+)?(?:[eE][-+]?[0-9]+)?)")
            .matcher(h);
        return m.find() ? Double.valueOf(m.group(1)) : null;
    }
    private static double[] jsonOrigin(String h) {
        java.util.regex.Matcher m = java.util.regex.Pattern.compile(
            "\"origin\"\\s*:\\s*\\[\\s*(-?[0-9.eE+-]+)\\s*,\\s*(-?[0-9.eE+-]+)"
            + "\\s*,\\s*(-?[0-9.eE+-]+)\\s*\\]").matcher(h);
        if (!m.find()) return new double[]{0, 0, 0};
        return new double[]{Double.parseDouble(m.group(1)),
                            Double.parseDouble(m.group(2)),
                            Double.parseDouble(m.group(3))};
    }
    public static VoxelFrame parseBinaryLidarFrame(byte[] b) {
        if (b == null || b.length < 5)
            throw new IllegalArgumentException(
                "binary lidar: frame too short (" + (b == null ? 0 : b.length) + " B)");
        int headerLen = (b[0] & 0xff) | ((b[1] & 0xff) << 8);
        if (headerLen <= 0 || 4 + headerLen > b.length) {
            StringBuilder hex = new StringBuilder();
            for (int i = 0; i < Math.min(8, b.length); i++)
                hex.append(String.format("%02x ", b[i]));
            throw new IllegalArgumentException("binary lidar: bad header length "
                + headerLen + " for " + b.length + " B frame (first bytes "
                + hex.toString().trim() + ")");
        }
        String header = new String(b, 4, headerLen,
                                   java.nio.charset.StandardCharsets.UTF_8);
        byte[] payload = java.util.Arrays.copyOfRange(b, 4 + headerLen, b.length);
        String topic = jsonString(header, "topic");
        Double srcSize = jsonNumber(header, "src_size");
        if (srcSize == null) srcSize = jsonNumber(header, "srcSize");
        if (srcSize != null) {
            Double res = jsonNumber(header, "resolution");
            double[] origin = jsonOrigin(header);
            byte[] grid = payload.length == srcSize.intValue() ? payload
                : lz4DecompressBlock(payload, srcSize.intValue());
            double r = res != null && res > 0 ? res : 0.05;
            return new VoxelFrame(decodeVoxelGrid(grid, origin, r), origin, r,
                "LIVE LiDAR binary voxel frame ("
                + (topic != null ? topic : "voxel_map_compressed") + ")", topic);
        }
        Double xmin = jsonNumber(header, "xmin");
        Double ymin = jsonNumber(header, "ymin");
        Double zmin = jsonNumber(header, "zmin");
        if (xmin != null || ymin != null || zmin != null) {
            double[] mins = {xmin != null ? xmin : 0, ymin != null ? ymin : 0,
                             zmin != null ? zmin : 0};
            int n = payload.length / 6;
            if (n > MAX_POINTS)
                throw new IllegalArgumentException("binary lidar: SLAM points exceed cap");
            float[] pts = new float[n * 3];
            for (int i = 0; i < n; i++)
                for (int a = 0; a < 3; a++) {
                    int off = i * 6 + a * 2;
                    int mm = (payload[off] & 0xff) | ((payload[off + 1] & 0xff) << 8);
                    pts[i * 3 + a] = (float) (mins[a] + mm / 1000.0);
                }
            return new VoxelFrame(pts, mins, 0.001,
                "LIVE LiDAR binary SLAM frame (uint16 mm, map frame)", topic);
        }
        throw new IllegalArgumentException(
            "binary lidar: header has neither src_size nor xmin/ymin/zmin; topic="
            + topic + " header=" + header.substring(0, Math.min(200, header.length())));
    }

    // ---------------- Point cloud accumulator ----------------
    public static final class PointCloud {
        private float[] pts = new float[0];
        private boolean sim = false;
        private int frames = 0;
        private long lastFrameMs = -1;
        private final int maxPoints;

        public PointCloud() { this(MAX_POINTS); }
        public PointCloud(int maxPoints) { this.maxPoints = maxPoints > 0 ? maxPoints : MAX_POINTS; }

        public int count() { return pts.length / 3; }
        public float[] points() { return pts.clone(); }
        public boolean isSim() { return sim; }
        public int frames() { return frames; }
        public long lastFrameMs() { return lastFrameMs; }
        public String label() {
            if (count() == 0) return "no LiDAR points";
            return sim ? "SIM points — synthetic, not LiDAR" : "LiDAR points";
        }
        public void clear() { pts = new float[0]; sim = false; frames = 0; lastFrameMs = -1; }

        /** xyz interleaved metres; non-finite triples dropped, never invented. */
        public int addPoints(float[] xyz, boolean replace, boolean simPoints) {
            if (xyz == null || xyz.length % 3 != 0)
                throw new IllegalArgumentException("addPoints: length must be multiple of 3");
            float[] clean = new float[xyz.length];
            int n = 0;
            for (int i = 0; i < xyz.length; i += 3) {
                float x = xyz[i], y = xyz[i + 1], z = xyz[i + 2];
                if (Float.isFinite(x) && Float.isFinite(y) && Float.isFinite(z)) {
                    clean[n++] = x; clean[n++] = y; clean[n++] = z;
                }
            }
            float[] base = replace ? new float[0] : pts;
            float[] merged = new float[base.length + n];
            System.arraycopy(base, 0, merged, 0, base.length);
            System.arraycopy(clean, 0, merged, base.length, n);
            if (merged.length / 3 > maxPoints)
                merged = Arrays.copyOfRange(merged, merged.length - maxPoints * 3, merged.length);
            pts = merged;
            if (replace) sim = simPoints; else if (simPoints) sim = true;
            frames++;
            lastFrameMs = System.currentTimeMillis();
            return n / 3;
        }

        /** One centroid per voxel cell of edge {@code size} metres. */
        public float[] voxelDownsample(double size) {
            if (!(size > 0)) throw new IllegalArgumentException("voxelDownsample: size must be > 0");
            Map<String, double[]> cells = new HashMap<>();
            for (int i = 0; i < pts.length; i += 3) {
                long kx = (long) Math.floor(pts[i] / size);
                long ky = (long) Math.floor(pts[i + 1] / size);
                long kz = (long) Math.floor(pts[i + 2] / size);
                String k = kx + "," + ky + "," + kz;
                double[] c = cells.get(k);
                if (c == null) { c = new double[4]; cells.put(k, c); }
                c[0] += pts[i]; c[1] += pts[i + 1]; c[2] += pts[i + 2]; c[3]++;
            }
            float[] out = new float[cells.size() * 3];
            int p = 0;
            for (double[] c : cells.values()) {
                out[p++] = (float) (c[0] / c[3]);
                out[p++] = (float) (c[1] / c[3]);
                out[p++] = (float) (c[2] / c[3]);
            }
            return out;
        }

        public static final class Stats {
            public int count;
            public double[] boundsMin, boundsMax; // null when empty
            public Double nearestDistance;        // null = none found, NOT all-clear
            public Double nearestBearingDeg;      // 0 ahead, + left (x fwd, y left)
            public double[] nearestPoint;
            public boolean sim;
            public String label;
        }

        public Stats stats(double[] origin, double minZ, double maxZ, double ignoreRadius) {
            double[] org = origin != null && origin.length >= 2 ? origin : new double[]{0, 0, 0};
            Stats s = new Stats();
            s.count = count(); s.sim = sim; s.label = label();
            for (int i = 0; i < pts.length; i += 3) {
                double x = pts[i], y = pts[i + 1], z = pts[i + 2];
                if (s.boundsMin == null) {
                    s.boundsMin = new double[]{x, y, z};
                    s.boundsMax = new double[]{x, y, z};
                } else {
                    double[] v = {x, y, z};
                    for (int a = 0; a < 3; a++) {
                        if (v[a] < s.boundsMin[a]) s.boundsMin[a] = v[a];
                        if (v[a] > s.boundsMax[a]) s.boundsMax[a] = v[a];
                    }
                }
                if (z < minZ || z > maxZ) continue;
                double dx = x - org[0], dy = y - org[1];
                double d = Math.hypot(dx, dy);
                if (d < ignoreRadius) continue;
                if (s.nearestDistance == null || d < s.nearestDistance) {
                    s.nearestDistance = d;
                    s.nearestBearingDeg = Math.toDegrees(Math.atan2(dy, dx));
                    s.nearestPoint = new double[]{x, y, z};
                }
            }
            return s;
        }
        public Stats stats() {
            return stats(new double[]{0, 0, 0}, Double.NEGATIVE_INFINITY,
                         Double.POSITIVE_INFINITY, 0.25);
        }


    // ---------------- Sectors + night vision (v3.0) ----------------
    /**
     * Nearest range per angular sector from the cloud, robot frame
     * (x fwd, y left). Sector 0 is centered ahead, increasing
     * counter-clockwise (left) — same convention Autonomy consumes.
     * Null sector = no return there (unknown, NOT all-clear).
     */
    public Double[] sectors(int n, double minZ, double maxZ, double ignoreRadius) {
        int count = n >= 4 ? n : 16;
        Double[] out = new Double[count];
        for (int i = 0; i < pts.length; i += 3) {
            double x = pts[i], y = pts[i + 1], z = pts[i + 2];
            if (z < minZ || z > maxZ) continue;
            double d = Math.hypot(x, y);
            if (d < ignoreRadius) continue;
            double ang = Math.atan2(y, x); // 0 ahead, + left
            int idx = (int) Math.round(ang / (2 * Math.PI / count));
            idx = ((idx % count) + count) % count;
            if (out[idx] == null || d < out[idx]) out[idx] = d;
        }
        return out;
    }
    public Double[] sectors() { return sectors(16, 0.1, 1.5, 0.25); }

        /** Orbit projection: each row {screenX, screenY, depth, shade 0..1, size}. */
        public float[][] project(double yaw, double pitch, double scale, double cx, double cy) {
            double cyaw = Math.cos(yaw), syaw = Math.sin(yaw);
            double cp = Math.cos(pitch), sp = Math.sin(pitch);
            int n = count();
            double[][] raw = new double[n][3];
            double dMin = Double.POSITIVE_INFINITY, dMax = Double.NEGATIVE_INFINITY;
            for (int i = 0, j = 0; i < pts.length; i += 3, j++) {
                double x = pts[i], y = pts[i + 1], z = pts[i + 2];
                double rx = x * cyaw - y * syaw, ry = x * syaw + y * cyaw;
                double depth = rx * cp + z * sp;
                double up = -rx * sp + z * cp;
                raw[j] = new double[]{cx - ry * scale, cy - up * scale, depth};
                if (depth < dMin) dMin = depth;
                if (depth > dMax) dMax = depth;
            }
            double span = (dMax - dMin) == 0 ? 1 : (dMax - dMin);
            float[][] out = new float[n][5];
            for (int j = 0; j < n; j++) {
                double shade = n == 0 ? 0 : 1 - (raw[j][2] - dMin) / span;
                out[j] = new float[]{(float) raw[j][0], (float) raw[j][1],
                    (float) raw[j][2], (float) shade, (float) (1 + 2 * shade)};
            }
            return out;
        }
    }

    public static final class SimPoints {
        public final float[] points;
        public final boolean sim = true;
        public final String label = "SIM — synthetic demo points, not LiDAR";
        SimPoints(float[] points) { this.points = points; }
    }

    /** Deterministic synthetic room for UI/demo ONLY. Always labeled SIM. */
    public static SimPoints simRoomPoints() {
        double half = 3, step = 0.15;
        List<Float> pts = new ArrayList<>();
        for (double x = -half; x <= half; x += step)
            for (double y = -half; y <= half; y += step) add(pts, x, y, 0);
        for (double y = -half; y <= half; y += step)
            for (double z = 0; z <= 2.4; z += step) add(pts, half, y, z);
        for (double x = -half; x <= half; x += step)
            for (double z = 0; z <= 2.4; z += step) { add(pts, x, half, z); add(pts, x, -half, z); }
        for (double z = 0; z <= 1.2; z += step)
            for (double x = 1.2; x <= 1.8; x += step)
                for (double y = 0.4; y <= 1.0; y += step) add(pts, x, y, z);
        float[] out = new float[pts.size()];
        for (int i = 0; i < out.length; i++) out[i] = pts.get(i);
        return new SimPoints(out);
    }
    private static void add(List<Float> pts, double x, double y, double z) {
        pts.add((float) x); pts.add((float) y); pts.add((float) z);
    }

    // ---------------- Owner-only face match (experimental) ----------------
    /** grid x grid zero-mean unit-norm grayscale patch vector. */
    public static float[] featureVectorFromGray(int[] gray, int w, int h, Rect box, int grid) {
        int g = grid > 0 ? grid : 16;
        if (gray == null || gray.length < w * h)
            throw new IllegalArgumentException("featureVector: gray buffer too small");
        int bx = Math.max(0, box.left), by = Math.max(0, box.top);
        int bw = Math.min(w - bx, box.width()), bh = Math.min(h - by, box.height());
        if (bw < 4 || bh < 4) throw new IllegalArgumentException("featureVector: face box too small");
        float[] vec = new float[g * g];
        for (int gy = 0; gy < g; gy++)
            for (int gx = 0; gx < g; gx++) {
                int x0 = bx + gx * bw / g, x1 = Math.max(x0 + 1, bx + (gx + 1) * bw / g);
                int y0 = by + gy * bh / g, y1 = Math.max(y0 + 1, by + (gy + 1) * bh / g);
                long sum = 0; int n = 0;
                for (int y = y0; y < y1 && y < by + bh; y++)
                    for (int x = x0; x < x1 && x < bx + bw; x++) { sum += gray[y * w + x]; n++; }
                vec[gy * g + gx] = n > 0 ? (float) sum / n : 0;
            }
        double mean = 0; for (float v : vec) mean += v; mean /= vec.length;
        double norm = 0;
        for (int i = 0; i < vec.length; i++) { vec[i] -= (float) mean; norm += (double) vec[i] * vec[i]; }
        norm = Math.sqrt(norm);
        if (norm < 1e-6)
            throw new IllegalArgumentException("featureVector: blank/flat face box, cannot enroll or match");
        for (int i = 0; i < vec.length; i++) vec[i] /= (float) norm;
        return vec;
    }

    public static double cosine(float[] a, float[] b) {
        if (a == null || b == null || a.length != b.length) return 0;
        double dot = 0, na = 0, nb = 0;
        for (int i = 0; i < a.length; i++) {
            dot += (double) a[i] * b[i]; na += (double) a[i] * a[i]; nb += (double) b[i] * b[i];
        }
        if (na < 1e-12 || nb < 1e-12) return 0;
        return dot / Math.sqrt(na * nb);
    }

    public static final class FaceMatch {
        public final String label;    // "owner (experimental match)" or "unknown person"
        public final boolean isOwner;
        public final Double score;    // null when no owner enrolled
        public final String note = "experimental grayscale match — not security-grade";
        FaceMatch(String label, boolean isOwner, Double score) {
            this.label = label; this.isOwner = isOwner; this.score = score;
        }
    }

    /** One enrolled owner template, in memory only. No stranger database. */
    public static final class OwnerFace {
        private float[] template = null;
        public boolean isEnrolled() { return template != null; }
        /** Enrollment REQUIRES explicit owner consent obtained in person. */
        public void enroll(float[] vector, boolean consent) {
            if (!consent)
                throw new IllegalStateException("enroll refused: explicit owner consent required");
            if (vector == null || vector.length < 16)
                throw new IllegalArgumentException("enroll: bad feature vector");
            template = vector.clone();
        }
        public void deleteEnrollment() { template = null; }
        public FaceMatch match(float[] vector) { return match(vector, FACE_THRESHOLD); }
        public FaceMatch match(float[] vector, double threshold) {
            if (template == null) return new FaceMatch("unknown person", false, null);
            double score = cosine(vector, template);
            boolean isOwner = score >= threshold;
            return new FaceMatch(isOwner ? "owner (experimental match)" : "unknown person",
                                 isOwner, score);
        }
    }

    /**
     * Face boxes via android.media.FaceDetector (deprecated but on-device,
     * no network). Requires RGB_565 bitmap with even width; converts if
     * needed. Detection only — identity is OwnerFace's job, owner-only.
     */
    public static List<Rect> detectFaceBoxes(Bitmap bitmap, int maxFaces) {
        List<Rect> out = new ArrayList<>();
        if (bitmap == null) return out;
        Bitmap bmp = bitmap;
        if (bmp.getConfig() != Bitmap.Config.RGB_565 || (bmp.getWidth() % 2) != 0) {
            int w = bmp.getWidth() - (bmp.getWidth() % 2);
            if (w < 2) return out;
            bmp = Bitmap.createBitmap(bitmap, 0, 0, w, bitmap.getHeight())
                        .copy(Bitmap.Config.RGB_565, false);
            if (bmp == null) return out;
        }
        int max = maxFaces > 0 ? maxFaces : 8;
        FaceDetector detector = new FaceDetector(bmp.getWidth(), bmp.getHeight(), max);
        FaceDetector.Face[] faces = new FaceDetector.Face[max];
        int found = detector.findFaces(bmp, faces);
        for (int i = 0; i < found; i++) {
            PointF mid = new PointF();
            faces[i].getMidPoint(mid);
            float eye = faces[i].eyesDistance();
            // Rough face box from eye distance (heuristic, labeled as such
            // by callers): width ~2.2x eye distance, height ~2.8x.
            int fw = Math.round(eye * 2.2f), fh = Math.round(eye * 2.8f);
            int left = Math.max(0, Math.round(mid.x - fw / 2f));
            int top = Math.max(0, Math.round(mid.y - fh * 0.4f));
            out.add(new Rect(left, top,
                Math.min(bmp.getWidth(), left + fw),
                Math.min(bmp.getHeight(), top + fh)));
        }
        return out;
    }

    /** Grayscale patch vector straight from a bitmap + face box. */
    public static float[] faceVectorFromBitmap(Bitmap bitmap, Rect box, int grid) {
        int w = bitmap.getWidth(), h = bitmap.getHeight();
        int[] px = new int[w * h];
        bitmap.getPixels(px, 0, w, 0, 0, w, h);
        int[] gray = new int[w * h];
        for (int i = 0; i < px.length; i++) {
            int c = px[i];
            gray[i] = (int) (((c >> 16) & 0xff) * 0.299
                           + ((c >> 8) & 0xff) * 0.587
                           + (c & 0xff) * 0.114);
        }
        return featureVectorFromGray(gray, w, h, box, grid);
    }

    // ---------------- Object recognition ----------------
    public static final class Detection {
        public final String label;
        public final double score;
        public final Rect box;
        public Detection(String label, double score, Rect box) {
            this.label = label; this.score = score; this.box = box;
        }
    }

    /**
     * Plug a real model here (e.g. TFLite COCO) when one is bundled.
     * Until then there is no model and no labels are produced.
     */
    public interface ObjectModel {
        List<Detection> detect(Bitmap bitmap) throws Exception;
        String name();
    }

    public static final class ObjectRecognizer {
        private ObjectModel model = null;
        public String status() {
            return model == null ? "model not loaded" : model.name() + " loaded";
        }
        public boolean isLoaded() { return model != null; }
        public void setModel(ObjectModel model) { this.model = model; }
        /** No model -> empty list. Never guesses a label. */
        public List<Detection> detect(Bitmap bitmap, double minScore) throws Exception {
            List<Detection> out = new ArrayList<>();
            if (model == null || bitmap == null) return out;
            for (Detection d : model.detect(bitmap))
                if (d.score >= minScore) out.add(d);
            return out;
        }
    }

    public static final class MotionBlob {
        public final String label = "unknown object"; // heuristic, not recognition
        public final Rect box;
        public final int area;
        MotionBlob(Rect box, int area) { this.box = box; this.area = area; }
    }

    /** Changed-region boxes between two grayscale frames. NOT recognition. */
    public static List<MotionBlob> motionBlobs(int[] prevGray, int[] curGray,
                                               int w, int h, int threshold, int minArea) {
        if (prevGray == null || curGray == null
                || prevGray.length < w * h || curGray.length < w * h)
            throw new IllegalArgumentException("motionBlobs: gray buffers too small");
        boolean[] mask = new boolean[w * h];
        for (int i = 0; i < w * h; i++)
            if (Math.abs(curGray[i] - prevGray[i]) > threshold) mask[i] = true;
        boolean[] seen = new boolean[w * h];
        List<MotionBlob> blobs = new ArrayList<>();
        ArrayDeque<Integer> stack = new ArrayDeque<>();
        for (int start = 0; start < w * h; start++) {
            if (!mask[start] || seen[start]) continue;
            int minX = w, maxX = 0, minY = h, maxY = 0, area = 0;
            stack.clear(); stack.push(start); seen[start] = true;
            while (!stack.isEmpty()) {
                int i = stack.pop(), x = i % w, y = i / w;
                area++;
                if (x < minX) minX = x; if (x > maxX) maxX = x;
                if (y < minY) minY = y; if (y > maxY) maxY = y;
                if (x > 0 && mask[i - 1] && !seen[i - 1]) { seen[i - 1] = true; stack.push(i - 1); }
                if (x < w - 1 && mask[i + 1] && !seen[i + 1]) { seen[i + 1] = true; stack.push(i + 1); }
                if (y > 0 && mask[i - w] && !seen[i - w]) { seen[i - w] = true; stack.push(i - w); }
                if (y < h - 1 && mask[i + w] && !seen[i + w]) { seen[i + w] = true; stack.push(i + w); }
            }
            if (area >= minArea)
                blobs.add(new MotionBlob(new Rect(minX, minY, maxX + 1, maxY + 1), area));
        }
        java.util.Collections.sort(blobs, new java.util.Comparator<MotionBlob>() {
            @Override public int compare(MotionBlob a, MotionBlob b) {
                return Integer.compare(b.area, a.area);
            }
        });
        return blobs;
    }

    /** Motion blobs straight from two bitmaps (same size). */
    public static List<MotionBlob> motionBlobs(Bitmap prev, Bitmap cur,
                                               int threshold, int minArea) {
        int w = Math.min(prev.getWidth(), cur.getWidth());
        int h = Math.min(prev.getHeight(), cur.getHeight());
        return motionBlobs(toGray(prev, w, h), toGray(cur, w, h), w, h, threshold, minArea);
    }
    private static int[] toGray(Bitmap bmp, int w, int h) {
        int[] px = new int[w * h];
        bmp.getPixels(px, 0, w, 0, 0, w, h);
        int[] gray = new int[w * h];
        for (int i = 0; i < px.length; i++) {
            int c = px[i];
            gray[i] = (int) (((c >> 16) & 0xff) * 0.299
                           + ((c >> 8) & 0xff) * 0.587
                           + (c & 0xff) * 0.114);
        }
        return gray;
    }

    // ---------------- Night vision filter (v3.0) ----------------
    /** Mean luminance 0..255 below this = dark scene (auto night vision). */
    public static final double NIGHT_LUMA_THRESHOLD = 70.0;

    public static final class NightVision {
        public final boolean active;
        public final String mode;    // requested: off|auto|on
        public final String filter;  // CSS filter for the video element
        public final double gain;    // clamped 0.5..3
        NightVision(boolean active, String mode, String filter, double gain) {
            this.active = active; this.mode = mode;
            this.filter = filter; this.gain = gain;
        }
    }

    /**
     * Pure night-vision decision + CSS filter (mirror web/perception.js).
     * This is a display filter on the normal camera feed (brightness /
     * contrast / green-phosphor IR style) — the Go2 camera has no IR
     * illuminator we control, so it cannot see in total darkness.
     * mode: "off" | "auto" (on when luma < threshold; unknown luma = off)
     *       | "on". gain scales brightness, clamped 0.5..3.
     */
    public static NightVision nightVision(String mode, double gain, Double luma) {
        String m = mode == null ? "off" : mode.trim().toLowerCase(java.util.Locale.US);
        if (!m.equals("auto") && !m.equals("on")) m = "off";
        double g = Double.isFinite(gain)
                ? Math.max(0.5, Math.min(3.0, gain)) : 1.6;
        boolean active = m.equals("on")
                || (m.equals("auto") && luma != null && luma < NIGHT_LUMA_THRESHOLD);
        if (!active) return new NightVision(false, m, "none", g);
        String filter = String.format(java.util.Locale.US,
                "brightness(%.2f) contrast(1.35) grayscale(1) sepia(1) "
                + "hue-rotate(62deg) saturate(3.2)", 1.15 * g);
        return new NightVision(true, m, filter, g);
    }

    /** Mean luminance 0..255 of a grayscale buffer; NaN when empty. */
    public static double meanLuma(int[] gray) {
        if (gray == null || gray.length == 0) return Double.NaN;
        long sum = 0;
        for (int v : gray) sum += Math.max(0, Math.min(255, v));
        return (double) sum / gray.length;
    }
}

package com.xyqen.patrol;

import java.util.*;

/**
 * Follow-me target tracking from LiDAR points. Pure Java.
 * Picks a person-sized blob in front, waits until it moves (a post never
 * does), then tracks that one blob. If it is lost or could be confused
 * with another, the lock ends and is never passed to someone else.
 * It tracks a shape, not an identity.
 */
public final class Follow {
    public static final String SEARCH = "search", WAIT = "wait", LOCKED = "locked", LOST = "lost";
    static final double CELL = 0.15, GATE = 0.7, MOVED = 0.4;
    static final long LOST_MS = 1500;

    public String state = SEARCH;
    public double x, y;
    /** Shapes being watched: {startX, startY, x, y}. */
    private List<double[]> watched = new ArrayList<double[]>();
    private long seenMs;

    public void reset() { state = SEARCH; seenMs = 0; watched.clear(); }

    /** Person-sized blob centres {x, y} from map-frame xyz points. */
    static List<double[]> blobs(float[] xyz) {
        Map<Long, float[]> cells = new HashMap<Long, float[]>();   // key -> {top}
        for (int i = 0; i + 2 < xyz.length; i += 3) {
            float z = xyz[i + 2];
            if (z < 0.1f || z > 1.9f) continue;
            long k = key((int) Math.floor(xyz[i] / CELL), (int) Math.floor(xyz[i + 1] / CELL));
            float[] c = cells.get(k);
            if (c == null) cells.put(k, new float[]{z});
            else c[0] = Math.max(c[0], z);
        }
        List<double[]> out = new ArrayList<double[]>();
        Set<Long> done = new HashSet<Long>();
        for (Long start : cells.keySet()) {
            if (!done.add(start)) continue;
            ArrayDeque<Long> open = new ArrayDeque<Long>();
            open.add(start);
            int n = 0, x0 = 1 << 30, x1 = -x0, y0 = x0, y1 = -x0;
            double sx = 0, sy = 0, top = 0;
            while (!open.isEmpty()) {
                long k = open.poll();
                int cx = (int) (k >> 32), cy = (int) k;
                n++; sx += cx; sy += cy; top = Math.max(top, cells.get(k)[0]);
                x0 = Math.min(x0, cx); x1 = Math.max(x1, cx);
                y0 = Math.min(y0, cy); y1 = Math.max(y1, cy);
                for (int dx = -1; dx <= 1; dx++)
                    for (int dy = -1; dy <= 1; dy++) {
                        long m = key(cx + dx, cy + dy);
                        if (cells.containsKey(m) && done.add(m)) open.add(m);
                    }
            }
            double wide = Math.hypot(x1 - x0 + 1, y1 - y0 + 1) * CELL;
            if (wide <= 1.0 && top >= 0.4)
                out.add(new double[]{(sx / n + 0.5) * CELL, (sy / n + 0.5) * CELL});
        }
        return out;
    }

    private static long key(int cx, int cy) { return ((long) cx << 32) | (cy & 0xffffffffL); }

    /** Feed one new LiDAR frame with the robot pose in the same frame. */
    public void update(float[] xyz, double rx, double ry, double heading, long nowMs) {
        if (state.equals(LOST)) return;
        if (state.equals(LOCKED)) track(xyz, nowMs);
        else search(xyz, rx, ry, heading, nowMs);
    }

    /** Watch every shape in front; lock only if exactly one of them walks. */
    private void search(float[] xyz, double rx, double ry, double heading, long nowMs) {
        List<double[]> now = new ArrayList<double[]>();
        double[] mover = null;
        int movers = 0;
        for (double[] b : blobs(xyz)) {
            double d = Math.hypot(b[0] - rx, b[1] - ry);
            double a = Math.atan2(b[1] - ry, b[0] - rx) - heading;
            if (d < 0.6 || d > 3.5 || Math.abs(Math.atan2(Math.sin(a), Math.cos(a))) > 0.6) continue;
            double[] w = {b[0], b[1], b[0], b[1]};
            double near = GATE;
            for (double[] old : watched) {
                double step = Math.hypot(b[0] - old[2], b[1] - old[3]);
                if (step < near) { near = step; w[0] = old[0]; w[1] = old[1]; }
            }
            now.add(w);
            if (Math.hypot(w[2] - w[0], w[3] - w[1]) >= MOVED) { mover = w; movers++; }
        }
        watched = now;
        state = now.isEmpty() ? SEARCH : WAIT;
        if (movers == 1) { x = mover[2]; y = mover[3]; seenMs = nowMs; state = LOCKED; }
        else if (!now.isEmpty()) seenMs = nowMs;
    }

    private void track(float[] xyz, long nowMs) {
        if (nowMs - seenMs > LOST_MS) { state = LOST; return; }
        double[] best = null;
        double bd = 1e9, second = 1e9;
        for (double[] b : blobs(xyz)) {
            double d = Math.hypot(b[0] - x, b[1] - y);
            if (d > GATE) continue;
            if (d < bd) { second = bd; bd = d; best = b; }
            else if (d < second) second = d;
        }
        if (best == null) return;
        // Two candidates about equally likely: never guess.
        if (second - bd < 0.25) { state = LOST; return; }
        x = best[0]; y = best[1]; seenMs = nowMs;
    }

    /** True while the lock is still fresh. */
    public boolean fresh(long nowMs) { return state.equals(LOCKED) && nowMs - seenMs <= LOST_MS; }
}

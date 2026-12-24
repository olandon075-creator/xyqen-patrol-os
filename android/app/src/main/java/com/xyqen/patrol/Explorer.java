package com.xyqen.patrol;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.PriorityQueue;

/**
 * Free-roam brain, pure Java. It only suggests velocities: every suggestion
 * still passes Autonomy's safety gates, stop bubble and caps.
 *
 * Learns: where walls are (the shared occupancy grid), where it has already
 * been, and places where it got boxed in, which it then routes around.
 */
public final class Explorer {
    public static final double CELL = Autonomy.GRID_CELL_M;
    private static final double SPOT = 0.5;
    /** No tricks unless everything seen is at least this far away. */
    public static final double TRICK_ROOM_M = 1.5;
    public static final int HELLO = 1016, STRETCH = 1017;
    private static final int TRAVEL = 0, LOOK = 1, TRICK = 2, REST = 3;

    public static final class Intent {
        public double vx, vz;
        public Integer sport;
        /** Send nothing this tick, so a trick is not cut off. */
        public boolean hold;
        public String action = "scan", reason = "", say = "";
    }

    private final Autonomy.OccupancyGrid grid;
    private final Map<Long, Integer> visits = new HashMap<Long, Integer>();
    private final Map<Long, Integer> trouble = new HashMap<Long, Integer>();
    private final List<double[]> path = new ArrayList<double[]>();
    private int phase = LOOK, timer = 40, arrivals, sinceProgress;
    private double[] progressAt;

    Explorer(Autonomy.OccupancyGrid grid) { this.grid = grid; }

    private static long key(int x, int y) { return ((long) x << 32) | (y & 0xffffffffL); }
    private static int at(double v, double size) { return (int) Math.floor(v / size); }

    public int placesKnown() { return visits.size(); }
    public int troubleSpots() { return trouble.size(); }
    public List<double[]> path() { return path; }

    public void forget() {
        visits.clear();
        trouble.clear();
        reset();
    }

    /** New session: keeps what was learned, drops the current plan. */
    public void reset() {
        path.clear();
        phase = LOOK;
        timer = 40;
        sinceProgress = 0;
        progressAt = null;
    }

    /** Something urgent took over (being, obstacle). Replan afterwards. */
    public void interrupt() {
        path.clear();
        phase = TRAVEL;
        progressAt = null;
    }

    /** Remember a place that boxed the robot in. */
    public void boxedIn(double x, double y) {
        long k = key(at(x, SPOT), at(y, SPOT));
        Integer n = trouble.get(k);
        trouble.put(k, n == null ? 1 : Math.min(5, n + 1));
    }

    public void visit(double x, double y) {
        long k = key(at(x, SPOT), at(y, SPOT));
        Integer n = visits.get(k);
        visits.put(k, n == null ? 1 : Math.min(10000, n + 1));
    }

    public Intent next(Autonomy.Perception p) {
        Intent i = new Intent();
        visit(p.x, p.y);
        boolean roomy = p.nearestObstacleM != null && p.nearestObstacleM > TRICK_ROOM_M
                && p.personM == null && p.animalM == null;
        if (phase == LOOK) {
            i.vz = 0.6;
            i.action = "scan";
            i.reason = "looking around";
            i.say = "Having a look around.";
            if (--timer <= 0) afterLook(i, roomy);
            return i;
        }
        if (phase == TRICK) {
            i.hold = true;
            i.action = "play";
            i.reason = "trick";
            i.say = "A quick bit of fun.";
            if (--timer <= 0) phase = TRAVEL;
            return i;
        }
        if (phase == REST) {
            i.action = "rest";
            i.reason = "resting";
            i.say = "Taking a breather.";
            if (--timer <= 0) phase = TRAVEL;
            return i;
        }
        if (path.isEmpty()) {
            plan(p, null);
            if (path.isEmpty()) {
                phase = LOOK;
                timer = 20;
                i.vz = 0.5;
                i.reason = "no way found yet";
                i.say = "I can't see a way yet. Looking again.";
                return i;
            }
            progressAt = new double[]{p.x, p.y};
            sinceProgress = 0;
        }
        if (stuck(p)) {
            double[] goal = path.get(path.size() - 1);
            boxedIn(goal[0], goal[1]);
            path.clear();
            i.vz = 0.5;
            i.reason = "not getting closer, choosing somewhere else";
            i.say = "That way isn't working. I'll remember and try another.";
            return i;
        }
        double[] goal = path.get(path.size() - 1);
        if (Math.hypot(goal[0] - p.x, goal[1] - p.y) < 0.4) {
            path.clear();
            arrivals++;
            phase = LOOK;
            timer = 42;
            i.reason = "arrived";
            i.say = "Got there.";
            return i;
        }
        follow(p, i, 0.4);
        i.action = "move";
        i.reason = "heading to a spot I know least";
        i.say = "Off to somewhere new.";
        return i;
    }

    /** Planned route back to a point, used for the low-battery return. */
    public Intent home(Autonomy.Perception p, double hx, double hy) {
        Intent i = new Intent();
        if (path.isEmpty() || sinceProgress++ > 12) {
            plan(p, new double[]{hx, hy});
            sinceProgress = 0;
        }
        i.action = "return";
        if (path.isEmpty()) {
            i.vz = 0.4;
            return i;
        }
        follow(p, i, 0.3);
        return i;
    }

    private void afterLook(Intent i, boolean roomy) {
        phase = TRAVEL;
        if (arrivals == 0) return;
        if (arrivals % 7 == 0) {
            phase = REST;
            timer = 32;
        } else if (roomy && (arrivals % 3 == 0 || arrivals % 5 == 0)) {
            phase = TRICK;
            timer = 28;
            i.vz = 0;
            i.sport = arrivals % 3 == 0 ? STRETCH : HELLO;
            i.action = "play";
        }
        arrivals += phase == TRAVEL ? 0 : 1;
    }

    private boolean stuck(Autonomy.Perception p) {
        if (progressAt == null) progressAt = new double[]{p.x, p.y};
        if (++sinceProgress < 48) return false;
        boolean still = Math.hypot(p.x - progressAt[0], p.y - progressAt[1]) < 0.3;
        progressAt = new double[]{p.x, p.y};
        sinceProgress = 0;
        return still;
    }

    private void follow(Autonomy.Perception p, Intent i, double speed) {
        // Aim a little ahead: the furthest of the next few points within reach.
        while (path.size() > 1
                && Math.hypot(path.get(0)[0] - p.x, path.get(0)[1] - p.y) < 0.6)
            path.remove(0);
        double[] t = path.get(0);
        double err = Math.atan2(t[1] - p.y, t[0] - p.x) - p.heading;
        err = Math.atan2(Math.sin(err), Math.cos(err));
        i.vx = Math.abs(err) < 0.5 ? speed : 0;
        i.vz = Math.max(-Autonomy.CAP_Z, Math.min(Autonomy.CAP_Z, err * 1.5));
    }

    /**
     * Cheapest routes from here to every cell in the area, then either the
     * requested target or the most interesting reachable cell.
     */
    private void plan(Autonomy.Perception p, double[] target) {
        path.clear();
        final int r = (int) Math.ceil(p.geoR / CELL);
        final int w = 2 * r + 1;
        int cx = at(p.geoCx, CELL), cy = at(p.geoCy, CELL);
        boolean[] occupied = new boolean[w * w];
        boolean[] unknown = new boolean[w * w];
        for (int y = 0; y < w; y++)
            for (int x = 0; x < w; x++) {
                String s = grid.stateAt((cx + x - r + 0.5) * CELL, (cy + y - r + 0.5) * CELL);
                occupied[y * w + x] = s.equals("occupied");
                unknown[y * w + x] = s.equals("unknown");
            }
        // Never plan through walls; prefer to stay well clear of them.
        double[] penalty = new double[w * w];
        boolean[] blocked = new boolean[w * w];
        for (int y = 0; y < w; y++)
            for (int x = 0; x < w; x++) {
                if (!occupied[y * w + x]) continue;
                for (int dy = -4; dy <= 4; dy++)
                    for (int dx = -4; dx <= 4; dx++) {
                        int nx = x + dx, ny = y + dy;
                        if (nx < 0 || ny < 0 || nx >= w || ny >= w) continue;
                        double d = Math.hypot(dx, dy) * CELL;
                        if (d <= 0.55) blocked[ny * w + nx] = true;
                        else if (d < 1.1)
                            penalty[ny * w + nx] = Math.max(penalty[ny * w + nx], (1.1 - d) * 8);
                    }
            }
        int sx = at(p.x, CELL) - cx + r, sy = at(p.y, CELL) - cy + r;
        if (sx < 0 || sy < 0 || sx >= w || sy >= w) return;
        final double[] cost = new double[w * w];
        int[] from = new int[w * w];
        java.util.Arrays.fill(cost, Double.MAX_VALUE);
        PriorityQueue<double[]> open = new PriorityQueue<double[]>(64,
                new java.util.Comparator<double[]>() {
                    @Override public int compare(double[] a, double[] b) {
                        return Double.compare(a[0], b[0]);
                    }
                });
        int start = sy * w + sx;
        cost[start] = 0;
        from[start] = -1;
        open.add(new double[]{0, start});
        int[][] step = {{1, 0}, {-1, 0}, {0, 1}, {0, -1}, {1, 1}, {1, -1}, {-1, 1}, {-1, -1}};
        while (!open.isEmpty()) {
            double[] head = open.poll();
            int c = (int) head[1];
            if (head[0] > cost[c]) continue;
            for (int[] s : step) {
                int x = c % w + s[0], y = c / w + s[1];
                if (x < 0 || y < 0 || x >= w || y >= w) continue;
                int n = y * w + x;
                // The start may sit inside the safety margin; let it leave.
                if (blocked[n] && (occupied[n] || Math.hypot(x - sx, y - sy) > 2)) continue;
                double wx = (cx + x - r + 0.5) * CELL, wy = (cy + y - r + 0.5) * CELL;
                if (Math.hypot(wx - p.geoCx, wy - p.geoCy) > p.geoR - 0.55) continue;
                Integer bad = trouble.get(key(at(wx, SPOT), at(wy, SPOT)));
                double next = cost[c] + Math.hypot(s[0], s[1]) * CELL
                        * (1 + penalty[n] + (unknown[n] ? 0.3 : 0) + (bad == null ? 0 : bad * 2));
                if (next < cost[n]) {
                    cost[n] = next;
                    from[n] = c;
                    open.add(new double[]{next, n});
                }
            }
        }
        int best = -1;
        double bestScore = -1e18;
        for (int y = 0; y < w; y += 2)
            for (int x = 0; x < w; x += 2) {
                int n = y * w + x;
                if (cost[n] == Double.MAX_VALUE) continue;
                double wx = (cx + x - r + 0.5) * CELL, wy = (cy + y - r + 0.5) * CELL;
                double score;
                if (target != null) {
                    score = -Math.hypot(wx - target[0], wy - target[1]);
                } else {
                    if (blocked[n] || Math.hypot(wx - p.x, wy - p.y) < 1.2) continue;
                    int fresh = 0;
                    for (int dy = -3; dy <= 3; dy++)
                        for (int dx = -3; dx <= 3; dx++) {
                            int nx = x + dx, ny = y + dy;
                            if (nx >= 0 && ny >= 0 && nx < w && ny < w && unknown[ny * w + nx])
                                fresh++;
                        }
                    Integer seen = visits.get(key(at(wx, SPOT), at(wy, SPOT)));
                    Integer bad = trouble.get(key(at(wx, SPOT), at(wy, SPOT)));
                    score = fresh * 0.08 + (seen == null ? 4 : 2.0 / (1 + seen))
                            - cost[n] * 0.35 - (bad == null ? 0 : bad * 3) - penalty[n];
                }
                if (score > bestScore) {
                    bestScore = score;
                    best = n;
                }
            }
        for (int c = best; c >= 0 && c != start; c = from[c])
            path.add(0, new double[]{(cx + c % w - r + 0.5) * CELL,
                    (cy + c / w - r + 0.5) * CELL});
    }

    // ---------- memory ----------
    public String serialize() {
        StringBuilder b = new StringBuilder("xyqen-memory 1\n");
        for (Map.Entry<Long, Integer> e : visits.entrySet()) line(b, 'v', e);
        for (Map.Entry<Long, Integer> e : trouble.entrySet()) line(b, 't', e);
        return b.append("grid ").append(grid.serialize()).append('\n').toString();
    }

    private static void line(StringBuilder b, char tag, Map.Entry<Long, Integer> e) {
        b.append(tag).append(' ').append((int) (e.getKey() >> 32)).append(' ')
                .append((int) e.getKey().longValue()).append(' ').append(e.getValue()).append('\n');
    }

    /** False, leaving memory empty, if the text is not a memory file. */
    public boolean deserialize(String text) {
        forget();
        grid.clear();
        if (text == null || !text.startsWith("xyqen-memory 1\n")) return false;
        try {
            for (String s : text.split("\n")) {
                if (s.startsWith("grid ")) {
                    grid.deserialize(s.substring(5));
                } else if (s.startsWith("v ") || s.startsWith("t ")) {
                    String[] f = s.split(" ");
                    (s.charAt(0) == 'v' ? visits : trouble).put(
                            key(Integer.parseInt(f[1]), Integer.parseInt(f[2])),
                            Integer.parseInt(f[3]));
                }
            }
            return true;
        } catch (RuntimeException e) {
            forget();
            grid.clear();
            return false;
        }
    }
}

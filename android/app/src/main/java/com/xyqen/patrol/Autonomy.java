package com.xyqen.patrol;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * Autonomous Twin mode — Java mirror of web/autonomy.js.
 * Supervised autonomy in a controlled environment: perception ->
 * decision loop, own choices (perimeter watch / patrol / curiosity
 * explore) inside a geofence, plus an occupancy-grid memory so the
 * robot learns where obstacles and free space are and reuses that map
 * for escape/curiosity decisions. First-person curious voice is a
 * presentation choice; this is deterministic on-device software, no
 * consciousness claim, no unattended guard duty.
 *
 * HARD NONVIOLENCE (Landon, Dec 22 2026: "just no violence"): never
 * chase/ram/contact people or animals; person/animal within 2.5 m:
 * stop and yield; retreat slowly only when the retreat direction is
 * clear (no sector/grid/nearest-obstacle evidence of an obstacle
 * there), otherwise hold still and yield in place; no aggressive
 * posture ever, de-escalate and back off. People/animals are only
 * obstacles to avoid + observe anonymously from distance (no face ID).
 *
 * Collision avoidance at all costs (FreeAvoid OFF on Air, Move is not
 * avoidance-filtered): obstacle inside 0.8 m = hard stop of all
 * translation + escape turn toward the freest sector, creep
 * (<=0.12 m/s) only when aligned with the escape heading; velocity
 * toward an obstacle inside the bubble is never commanded (enforced
 * by guardVelocity on every decision). Slow zone 0.8-1.5 m scales
 * speed down and caps closing speed by the remaining margin. Stale
 * LiDAR (>500 ms) = stop; unknown obstacle range = stop (no blind
 * motion, in particular no real motion).
 *
 * Safety: caps 0.6/0.8; e-stop anyone; v3.0 ARM/DISARM replaces the
 * dead-man: real motion needs ARMED + validated link + live LiDAR
 * nearest/sectors + supervisor present (locally, or Twin connected via
 * relay) with a fresh heartbeat. Controlled environment only: geofence
 * + session time limit (default 10 min, then stop). DISARM / e-stop /
 * link loss / stale LiDAR stop instantly. Sim/mock runs the full loop
 * labeled SIM. Real-dog behavior untested until Landon's supervised
 * test — no unattended guard duty.
 */
public final class Autonomy {
    public static final double CAP_XY = 0.6, CAP_Z = 0.8;
    public static final double STOP_BUBBLE_M = 0.8, SLOW_BUBBLE_M = 1.5;
    public static final double ESCAPE_CREEP_MS = 0.12;
    public static final double YIELD_PERSON_M = 2.5, YIELD_ANIMAL_M = 2.5;
    public static final double RETREAT_M = 1.4, OBSERVE_M = 2.5;
    public static final double RETREAT_SPEED_MS = 0.3;
    public static final long LIDAR_STALE_MS = 500, HEARTBEAT_STALE_MS = 10000;
    public static final long DEFAULT_MAX_RUN_MS = 10 * 60 * 1000L;
    public static final int BATT_RETURN = 25, BATT_SIT = 15;
    public static final double TEMP_MIN = 5, TEMP_MAX = 35;
    public static final double GRID_CELL_M = 0.25, GRID_MAX_RANGE_M = 4.0;
    public static final String NONVIOLENCE_LINE =
            "No violence — that's a hard rule for me. I yield, back off, "
            + "and keep my distance from people and animals. I can watch, "
            + "patrol, explore, and report — that's it.";

    public static final class Perception {
        public boolean mock, validated, obstacleKnown;
        public Integer battery; public double tempC = 20; public boolean rain;
        public Long lidarAgeMs; public boolean videoLive;
        public Double nearestObstacleM; public double obstacleBearing;
        /** Additive: optional sector ranges (m), sector 0 centered on
         *  the heading, increasing counter-clockwise; null = unknown. */
        public Double[] sectorRangesM;
        public Double personM; public double personBearing;
        public Double animalM; public double animalBearing;
        public boolean motionDetected;
        /** Follow mode: tracker state and target (world bearing). */
        public String followState; public double followM, followBearing;
        public double x, y, heading;
        public double geoCx, geoCy, geoR = 5;
        public Long heartbeatAgeMs; public boolean supervisorPresent;
        /** Twin connected via relay counts as supervisor presence. */
        public boolean twinConnected;
        public boolean armed, estopped;
        /** Session clock for the controlled-env time limit. */
        public long nowMs; public long maxRunMs = DEFAULT_MAX_RUN_MS;
    }

    public static final class Decision {
        public String state, mode, action, reason, say;
        /** Send nothing this tick (a trick is playing). */
        public boolean hold;
        public double vx, vy, vz; public Integer sport;
        public boolean alert, nonviolent = true;
        /** Additive: escape heading (world rad) on avoid decisions. */
        public Double escapeHeading;
        /** Additive: "stop" | "slow" | "clear" | "unknown". */
        public String bubbleZone;
    }

    /**
     * Sparse log-odds occupancy grid learned from nearest-obstacle
     * range+bearing and pose: free cells along the ray, occupied cell
     * at the hit. Ranges beyond maxRangeM mark free space only.
     * Persistable via serialize()/deserialize() — same JSON format as
     * web/autonomy.js. decay() fades stale memory toward unknown.
     */
    public static final class OccupancyGrid {
        private double cellM;
        private final double maxRangeM, radiusM;
        private final int maxCells;
        private final Map<Long, Double> cells = new HashMap<>();
        private static final double L_OCC = 0.85, L_FREE = -0.25, L_MAX = 4;

        public OccupancyGrid() { this(GRID_CELL_M, GRID_MAX_RANGE_M); }
        public OccupancyGrid(double cellM, double maxRangeM) {
            this.cellM = cellM > 0 ? cellM : GRID_CELL_M;
            this.maxRangeM = maxRangeM > 0 ? maxRangeM : GRID_MAX_RANGE_M;
            this.radiusM = 15; this.maxCells = 30000;
        }
        private static long key(int cx, int cy) {
            return ((long) cx << 32) | (cy & 0xffffffffL);
        }
        private void add(int cx, int cy, double delta) {
            double wx = (cx + 0.5) * cellM, wy = (cy + 0.5) * cellM;
            if (Math.hypot(wx, wy) > radiusM) return;
            long k = key(cx, cy);
            double v = Math.max(-L_MAX, Math.min(L_MAX,
                    cells.getOrDefault(k, 0.0) + delta));
            if (Math.abs(v) < 0.04) cells.remove(k); else cells.put(k, v);
        }
        private void prune() {
            if (cells.size() <= maxCells) return;
            List<Map.Entry<Long, Double>> sorted =
                    new ArrayList<>(cells.entrySet());
            java.util.Collections.sort(sorted, new java.util.Comparator<Map.Entry<Long, Double>>() {
                @Override public int compare(Map.Entry<Long, Double> a, Map.Entry<Long, Double> b) {
                    return Double.compare(Math.abs(a.getValue()), Math.abs(b.getValue()));
                }
            });
            for (Map.Entry<Long, Double> e : sorted) {
                if (cells.size() <= maxCells) break;
                cells.remove(e.getKey());
            }
        }
        /** One range observation; bearing is world-frame. */
        public boolean update(double px, double py, Double rangeM,
                              double bearing) {
            if (rangeM == null || rangeM.isNaN() || rangeM < 0) return false;
            boolean hit = rangeM <= maxRangeM;
            double freeEnd = hit ? Math.max(0, rangeM - 0.2) : maxRangeM;
            double step = cellM / 2;
            long lastKey = Long.MIN_VALUE;
            for (double d = 0; d <= freeEnd; d += step) {
                int cx = (int) Math.floor(
                        (px + Math.cos(bearing) * d) / cellM);
                int cy = (int) Math.floor(
                        (py + Math.sin(bearing) * d) / cellM);
                long k = key(cx, cy);
                if (k != lastKey) { add(cx, cy, L_FREE); lastKey = k; }
            }
            if (hit) {
                int cx = (int) Math.floor(
                        (px + Math.cos(bearing) * rangeM) / cellM);
                int cy = (int) Math.floor(
                        (py + Math.sin(bearing) * rangeM) / cellM);
                add(cx, cy, L_OCC);
            }
            prune();
            return hit;
        }
        public double logOddsAt(double x, double y) {
            int cx = (int) Math.floor(x / cellM);
            int cy = (int) Math.floor(y / cellM);
            return cells.getOrDefault(key(cx, cy), 0.0);
        }
        public double probAt(double x, double y) {
            return 1 - 1 / (1 + Math.exp(logOddsAt(x, y)));
        }
        /** "occupied" | "free" | "unknown" */
        public String stateAt(double x, double y) {
            double p = probAt(x, y);
            return p > 0.65 ? "occupied" : p < 0.35 ? "free" : "unknown";
        }
        public double rayClearance(double x, double y, double heading,
                                   double maxDist) {
            double step = cellM / 2;
            for (double d = 0.3; d <= maxDist; d += step)
                if (stateAt(x + Math.cos(heading) * d,
                            y + Math.sin(heading) * d).equals("occupied"))
                    return d;
            return maxDist;
        }
        public void decay(double factor) {
            double f = Math.max(0, Math.min(1, factor));
            List<Long> drop = new ArrayList<>();
            for (Map.Entry<Long, Double> e : cells.entrySet()) {
                double nv = e.getValue() * f;
                if (Math.abs(nv) < 0.04) drop.add(e.getKey());
                else e.setValue(nv);
            }
            for (Long k : drop) cells.remove(k);
        }
        /** {cells, occupied, free} */
        public int[] stats() {
            int occupied = 0, free = 0;
            for (double v : cells.values()) {
                double p = 1 - 1 / (1 + Math.exp(v));
                if (p > 0.65) occupied++; else if (p < 0.35) free++;
            }
            return new int[]{cells.size(), occupied, free};
        }
        public int size() { return cells.size(); }
        /** {x, y, logOdds} per learned cell, for drawing. */
        public List<double[]> snapshot() {
            List<double[]> out = new ArrayList<double[]>(cells.size());
            for (Map.Entry<Long, Double> e : cells.entrySet())
                out.add(new double[]{((int) (e.getKey() >> 32) + 0.5) * cellM,
                        ((int) e.getKey().longValue() + 0.5) * cellM, e.getValue()});
            return out;
        }
        public double cellSize() { return cellM; }
        public void clear() { cells.clear(); }
        public String serialize() {
            StringBuilder sb = new StringBuilder();
            sb.append("{\"v\":1,\"cellM\":").append(cellM)
              .append(",\"maxRangeM\":").append(maxRangeM)
              .append(",\"cells\":[");
            boolean first = true;
            for (Map.Entry<Long, Double> e : cells.entrySet()) {
                int cx = (int) (e.getKey() >> 32);
                int cy = (int) (long) e.getKey();
                if (!first) sb.append(',');
                first = false;
                sb.append('[').append(cx).append(',').append(cy).append(',')
                  .append(Math.round(e.getValue() * 1000) / 1000.0)
                  .append(']');
            }
            return sb.append("]}").toString();
        }
        public boolean deserialize(String data) {
            if (data == null) return false;
            try {
                if (!data.contains("\"v\":1") || !data.contains("\"cells\""))
                    return false;
                java.util.regex.Matcher cm = java.util.regex.Pattern
                        .compile("\"cellM\"\\s*:\\s*([0-9.]+)").matcher(data);
                double newCellM = cm.find()
                        ? Double.parseDouble(cm.group(1)) : cellM;
                Map<Long, Double> parsed = new HashMap<>();
                int cellsAt = data.indexOf("\"cells\"");
                java.util.regex.Matcher m = java.util.regex.Pattern
                        .compile("\\[(-?\\d+),(-?\\d+),(-?[0-9.]+)\\]")
                        .matcher(data.substring(cellsAt));
                while (m.find()) {
                    double v = Math.max(-L_MAX, Math.min(L_MAX,
                            Double.parseDouble(m.group(3))));
                    if (Math.abs(v) >= 0.04)
                        parsed.put(key(Integer.parseInt(m.group(1)),
                                       Integer.parseInt(m.group(2))), v);
                }
                if (newCellM > 0) cellM = newCellM;
                cells.clear(); cells.putAll(parsed); prune();
                return true;
            } catch (Exception e) { return false; }
        }
    }

    private String mode = "explore", state = "idle", lastSay = "";
    private boolean running; private int tick, wpIndex, scanUntil;
    private final List<double[]> waypoints = new ArrayList<>();
    private final List<double[]> visited = new ArrayList<>();
    public final List<String> journal = new ArrayList<>();
    /** Additive: learned occupancy-grid memory. */
    public final OccupancyGrid grid = new OccupancyGrid();
    private double[] curiosityTarget;
    /** Free-roam planner and memory. */
    public final Explorer explorer = new Explorer(grid);
    private boolean wasBoxed;
    private double homeX = 0, homeY = 0;
    private Perception lastP;
    private int targetSince, lastProgress;
    private double bestTargetD = Double.POSITIVE_INFINITY;
    private long startedAtMs = -1;

    private static double clamp(double v, double c) {
        return Math.max(-c, Math.min(c, v));
    }
    private static double angNorm(double a) {
        return Math.atan2(Math.sin(a), Math.cos(a));
    }
    private void log(String kind, String text) {
        journal.add(0, kind + ": " + text + " [" + state + "/" + mode + "]");
        while (journal.size() > 300) journal.remove(journal.size() - 1);
    }

    /** Sector range in a world direction; NaN = no sector data,
     *  null element = unknown in that direction. */
    private Double sectorRange(Perception p, double dirWorld) {
        Double[] s = p.sectorRangesM;
        if (s == null || s.length < 4) return Double.NaN;
        double rel = angNorm(dirWorld - p.heading);
        int idx = (int) Math.round(rel / (2 * Math.PI / s.length));
        idx = ((idx % s.length) + s.length) % s.length;
        return s[idx];
    }

    /** Clear to move distM in a world direction? Sector data, when
     *  supplied, must positively confirm it (unknown = not clear).
     *  With only nearest-obstacle perception: no obstacle evidence in
     *  that cone and no learned occupied cell on the ray. */
    public boolean directionClear(Perception p, double dirWorld,
                                  double distM) {
        Double sr = sectorRange(p, dirWorld);
        if (!sr.isNaN() && (sr == null || sr < distM + 0.3)) return false;
        if (p.nearestObstacleM != null && p.nearestObstacleM < distM + 0.3
                && Math.abs(angNorm(dirWorld - p.obstacleBearing)) < 0.6)
            return false;
        if (grid.rayClearance(p.x, p.y, dirWorld, distM) < distM - 0.01)
            return false;
        double ex = p.x + Math.cos(dirWorld) * distM;
        double ey = p.y + Math.sin(dirWorld) * distM;
        return Math.hypot(ex - p.geoCx, ey - p.geoCy) <= p.geoR;
    }
    public boolean rearClear(Perception p) {
        return directionClear(p, p.heading + Math.PI, 0.9);
    }

    /** Freest escape heading (world rad): sector ranges + learned
     *  grid clearance, away from obstacle/beings, inside geofence.
     *  Inside the stop-bubble, headings toward the obstacle are
     *  excluded outright. */
    public double freestSectorHeading(Perception p) {
        boolean inBubble = p.nearestObstacleM != null
                && p.nearestObstacleM < STOP_BUBBLE_M;
        double bestH = angNorm(p.obstacleBearing + Math.PI);
        double bestScore = -1e18;
        for (int i = 0; i < 16; i++) {
            double h = i / 16.0 * Math.PI * 2;
            double towardObs = p.nearestObstacleM == null ? 0
                    : Math.cos(angNorm(h - p.obstacleBearing));
            if (inBubble && towardObs > 0) continue;
            double score = Math.min(grid.rayClearance(p.x, p.y, h, 3), 3);
            Double sr = sectorRange(p, h);
            if (!sr.isNaN()) score += sr == null ? -1 : Math.min(sr, 4);
            if (p.nearestObstacleM != null
                    && p.nearestObstacleM < SLOW_BUBBLE_M)
                score -= towardObs * 2;
            if (p.personM != null && p.personM < YIELD_PERSON_M)
                score -= Math.cos(angNorm(h - p.personBearing)) * 1.5;
            if (p.animalM != null && p.animalM < YIELD_ANIMAL_M)
                score -= Math.cos(angNorm(h - p.animalBearing)) * 1.5;
            double ex = p.x + Math.cos(h), ey = p.y + Math.sin(h);
            if (Math.hypot(ex - p.geoCx, ey - p.geoCy) > p.geoR - 0.2)
                score -= 4;
            score -= Math.abs(angNorm(h - p.heading)) * 0.1;
            if (score > bestScore) { bestScore = score; bestH = h; }
        }
        return bestH;
    }

    /** Final velocity safety filter applied to EVERY decision: caps,
     *  stop-bubble (never toward obstacle, creep cap), slow-zone
     *  scaling + closing cap, learned-wall check, stale/unknown
     *  LiDAR = no translation. Turn-in-place passes for escape turn.
     *  Returns {vx, vy, vz} body-frame. */
    public double[] guardVelocity(Perception p, double vx, double vy,
                                  double vz) {
        vx = clamp(vx, CAP_XY); vy = clamp(vy, CAP_XY);
        vz = clamp(vz, CAP_Z);
        if (p == null) return new double[]{vx, vy, vz};
        boolean stale = p.lidarAgeMs == null || p.lidarAgeMs > LIDAR_STALE_MS;
        if (stale || p.nearestObstacleM == null)
            return new double[]{0, 0, vz};
        double r = p.nearestObstacleM;
        double c = Math.cos(p.heading), s = Math.sin(p.heading);
        double wx = vx * c - vy * s, wy = vx * s + vy * c;
        double ox = Math.cos(p.obstacleBearing);
        double oy = Math.sin(p.obstacleBearing);
        double toward = wx * ox + wy * oy;
        if (r < STOP_BUBBLE_M) {
            if (toward > 0) { wx -= toward * ox; wy -= toward * oy; }
            double sp = Math.hypot(wx, wy);
            if (sp > ESCAPE_CREEP_MS) {
                wx *= ESCAPE_CREEP_MS / sp; wy *= ESCAPE_CREEP_MS / sp;
            }
        } else if (r < SLOW_BUBBLE_M) {
            double frac = (r - STOP_BUBBLE_M) / (SLOW_BUBBLE_M - STOP_BUBBLE_M);
            double cap = CAP_XY * Math.max(0.12, frac);
            double maxClosing = (r - STOP_BUBBLE_M) * 0.6;
            if (toward > maxClosing) {
                wx -= (toward - maxClosing) * ox;
                wy -= (toward - maxClosing) * oy;
            }
            double sp = Math.hypot(wx, wy);
            if (sp > cap) { wx *= cap / sp; wy *= cap / sp; }
        }
        double sp2 = Math.hypot(wx, wy);
        if (sp2 > 0.01 && !mode.equals("follow")) {
            double clearance = grid.rayClearance(
                    p.x, p.y, Math.atan2(wy, wx), 0.8);
            if (clearance < 0.45) {
                double f = clearance < 0.25 ? 0 : (clearance / 0.45) * 0.5;
                wx *= f; wy *= f;
            }
        }
        return new double[]{clamp(wx * c + wy * s, CAP_XY),
                            clamp(-wx * s + wy * c, CAP_XY), vz};
    }
    private String bubbleZone(Perception p) {
        if (p == null || p.nearestObstacleM == null) return "unknown";
        return p.nearestObstacleM < STOP_BUBBLE_M ? "stop"
                : p.nearestObstacleM < SLOW_BUBBLE_M ? "slow" : "clear";
    }

    private Decision dec(String action, double vx, double vy, double vz,
                         String reason, String say) {
        Decision d = new Decision();
        d.state = state; d.mode = mode; d.action = action;
        d.reason = reason; d.say = say; lastSay = say;
        double[] v = guardVelocity(lastP, vx, vy, vz);
        d.vx = v[0]; d.vy = v[1]; d.vz = v[2];
        d.bubbleZone = bubbleZone(lastP);
        return d;
    }
    private Decision stop(String st, String reason, String say) {
        state = st;
        Decision d = dec("stop", 0, 0, 0, reason, say);
        d.sport = 1003; return d;
    }

    /** Null = gates pass; otherwise the blocking reason. */
    public String gateBlock(Perception p) {
        if (p.estopped) return "e-stop latched";
        if (p.mock) return null; // SIM loop, labeled, nothing real moves
        if (!p.validated) return "no validated robot link";
        if (!p.armed) return "DISARMED — tap ARM first";
        if (!p.supervisorPresent && !p.twinConnected)
            return "supervisor not present (stay with the dog, or connect Twin relay)";
        if (p.heartbeatAgeMs == null || p.heartbeatAgeMs > HEARTBEAT_STALE_MS)
            return "supervisor heartbeat stale";
        if (!p.obstacleKnown)
            return "no live LiDAR and robot position yet (connect and wait a few seconds)";
        return null;
    }

    public Decision start(String newMode, Perception p) {
        if ("perimeter".equals(newMode) || "patrol".equals(newMode)
                || "explore".equals(newMode) || "follow".equals(newMode)
                || "free".equals(newMode)) mode = newMode;
        lastP = p;
        String gate = gateBlock(p);
        if (gate != null) {
            running = false; state = "blocked"; log("blocked", gate);
            return dec("stop", 0, 0, 0, gate,
                    "I want to go, but I can't yet: " + gate + ".");
        }
        running = true; state = mode; wpIndex = 0; curiosityTarget = null;
        explorer.reset(); wasBoxed = false;
        startedAtMs = p.nowMs > 0 ? p.nowMs : System.currentTimeMillis();
        targetSince = tick; lastProgress = tick;
        bestTargetD = Double.POSITIVE_INFINITY;
        log("start", "autonomous " + mode + " started (" + (p.mock ? "SIM" : "ARMED, controlled env") + ")");
        if (mode.equals("follow"))
            return dec("stop", 0, 0, 0, "waiting for someone to follow",
                    "Stand 1 to 3 metres in front of me, then walk away slowly.");
        String line = mode.equals("free")
            ? "My own time. I'll explore, remember what I find, and keep "
              + "clear of everything."
            : mode.equals("perimeter")
            ? "Perimeter watch. I'll hold this spot, keep scanning, and "
              + "tell you if anything moves. I won't approach anyone."
            : mode.equals("patrol")
            ? "Patrol time. I've got my route, I'll check each point and "
              + "keep my distance from everybody."
            : "Exploring on my own curiosity — picking corners I haven't "
              + "seen, staying inside my boundary, yielding to anyone.";
        return dec("scan", 0, 0, 0.3, "started " + mode, line);
    }

    public Decision pause(String reason) {
        running = false;
        return stop("paused", reason, "Pausing here. I'll wait for you.");
    }
    public boolean running() { return running; }
    public String state() { return state; }
    public String mode() { return mode; }
    public int visitedCount() { return visited.size(); }
    public void setWaypoints(List<double[]> w) {
        waypoints.clear(); waypoints.addAll(w); wpIndex = 0;
        bestTargetD = Double.POSITIVE_INFINITY;
        lastProgress = tick; targetSince = tick;
    }
    /** Additive: grid persistence + home. */
    public String serializeGrid() { return grid.serialize(); }
    public boolean loadGrid(String data) { return grid.deserialize(data); }
    public void decayGrid(double factor) { grid.decay(factor); }
    public void setHome(double x, double y) { homeX = x; homeY = y; }

    private double[] toward(Perception p, double tx, double ty, double speed) {
        double dx = tx - p.x, dy = ty - p.y;
        double d = Math.hypot(dx, dy);
        double err = angNorm(Math.atan2(dy, dx) - p.heading);
        double vx = Math.abs(err) > 1.0 ? 0
                : clamp(Math.min(speed, 0.25 + d * 0.3), CAP_XY);
        return new double[]{vx, 0, clamp(err * 1.2, CAP_Z), d};
    }
    private double[] clampToGeofence(Perception p, double[] t) {
        double dx = t[0] - p.geoCx, dy = t[1] - p.geoCy;
        double d = Math.hypot(dx, dy), max = Math.max(0.1, p.geoR - 0.5);
        if (d <= max) return t;
        return new double[]{p.geoCx + dx / d * max, p.geoCy + dy / d * max};
    }

    private double[] pickCuriosity(Perception p) {
        double[] best = null; double bestScore = -1e9;
        for (int i = 0; i < 16; i++) {
            double a = i / 16.0 * Math.PI * 2 + (tick % 7) * 0.13;
            for (double rr : new double[]{0.45, 0.75}) {
                double[] c = {p.geoCx + Math.cos(a) * p.geoR * rr,
                              p.geoCy + Math.sin(a) * p.geoR * rr};
                double novelty = 3;
                for (double[] v : visited)
                    novelty = Math.min(novelty, Math.hypot(c[0]-v[0], c[1]-v[1]));
                double score = novelty * 1.4
                        - Math.hypot(c[0]-p.x, c[1]-p.y) * 0.25;
                String cell = grid.stateAt(c[0], c[1]);
                if (cell.equals("occupied")) score -= 5;
                else if (cell.equals("unknown")) score += 0.5;
                double heading = Math.atan2(c[1] - p.y, c[0] - p.x);
                if (grid.rayClearance(p.x, p.y, heading, 1.2) < 1.0)
                    score -= 2;
                if (score > bestScore) { bestScore = score; best = c; }
            }
        }
        return best;
    }

    public static final double FOLLOW_GAP_M = 1.8;

    /** Trail one tracked walker. Straight line only; never backs up or detours. */
    private Decision follow(Perception p) {
        state = "follow";
        if (Follow.LOST.equals(p.followState)) {
            running = false;
            return stop("paused", "follow target lost or ambiguous",
                    "I lost you, so I've stopped. Press Start to pick you up again.");
        }
        if (p.battery != null && p.battery <= BATT_RETURN) {
            running = false;
            return stop("charge", "battery low", "Battery's low, so I've stopped following.");
        }
        if (p.animalM != null && p.animalM <= YIELD_ANIMAL_M)
            return stop("follow", "yield to animal", "Animal close. Waiting.");
        if (p.nearestObstacleM < STOP_BUBBLE_M)
            return stop("follow", "something inside " + STOP_BUBBLE_M + " m", "Too close. Holding still.");
        if (!Follow.LOCKED.equals(p.followState))
            return dec("stop", 0, 0, 0, "waiting for target to move",
                    Follow.WAIT.equals(p.followState) ? "I see a shape. Walk and I'll follow."
                            : "Stand in front of me.");
        double err = angNorm(p.followBearing - p.heading);
        double turn = Math.abs(err) < 0.1 ? 0 : clamp(err * 1.5, CAP_Z);
        double speed = Math.abs(err) > 0.6 ? 0 : clamp(Math.max(0, p.followM - FOLLOW_GAP_M) * 0.7, 0.5);
        String why = "following at " + String.format(java.util.Locale.US, "%.1f m", p.followM);
        double need = Math.min(p.followM - 0.6, 1.2);
        for (double off : new double[]{-Math.PI / 8, 0, Math.PI / 8}) {
            Double r = sectorRange(p, p.heading + off);
            if (speed > 0 && r != null && !r.isNaN() && r < need) { speed = 0; why = "path blocked"; }
        }
        if (Math.hypot(p.x + Math.cos(p.heading) * 0.5 - p.geoCx,
                p.y + Math.sin(p.heading) * 0.5 - p.geoCy) > p.geoR) { speed = 0; why = "geofence edge"; }
        return dec(speed > 0 ? "move" : "observe", speed, 0, turn, why,
                speed > 0 ? "Right behind you." : "Holding here.");
    }

    public Decision step(Perception p) {
        lastP = p;
        tick++;
        if (!running)
            return stop(state.equals("blocked") ? "blocked" : "idle",
                    "not running",
                    lastSay.isEmpty() ? "Idle. Start a mode and I'll take it from there."
                                      : lastSay);
        if (p.estopped) { running = false; log("estop", "e-stop");
            return stop("estopped", "e-stop latched",
                    "Stopped. E-stop latched — reset it when you're ready."); }
        if (!p.mock && !p.validated) {
            running = false; log("link-lost", "robot link lost");
            return stop("paused", "robot link lost — stopping",
                    "I lost the robot link, so I'm stopping right here.");
        }
        if (!p.mock && !p.armed) {
            running = false; log("disarmed", "DISARM");
            return stop("paused", "DISARMED — stopping instantly",
                    "Disarmed — stopping instantly.");
        }
        if ((!p.supervisorPresent && !p.twinConnected
                || p.heartbeatAgeMs == null
                || p.heartbeatAgeMs > HEARTBEAT_STALE_MS)) {
            running = false; log("supervisor-lost", "heartbeat lost");
            return stop("paused", "supervisor heartbeat lost",
                    "I lost your heartbeat, so I'm stopping and waiting. "
                    + "I don't wander off unsupervised.");
        }
        long nowMs = p.nowMs > 0 ? p.nowMs : System.currentTimeMillis();
        long maxRun = p.maxRunMs > 0 ? p.maxRunMs : DEFAULT_MAX_RUN_MS;
        if (startedAtMs > 0 && nowMs - startedAtMs > maxRun) {
            running = false; log("time-limit", "session time limit");
            return stop("timeout", "controlled-env time limit reached ("
                    + (maxRun / 60000) + " min) — stopped, re-ARM to go again",
                    "Time limit for this explore session — stopping here. "
                    + "Re-arm me if you want another round.");
        }
        if (!p.mock && !p.obstacleKnown) {
            running = false; log("gate-lost", "obstacle perception lost");
            return stop("blocked",
                    "nearest-obstacle perception unavailable — no real motion",
                    "I lost obstacle perception, so I'm stopping. "
                    + "No blind motion.");
        }
        // Derive nearest from sectors when only sectors were supplied.
        if (p.nearestObstacleM == null && p.sectorRangesM != null) {
            for (int i = 0; i < p.sectorRangesM.length; i++) {
                Double r = p.sectorRangesM[i];
                if (r != null && (p.nearestObstacleM == null
                        || r < p.nearestObstacleM)) {
                    p.nearestObstacleM = r;
                    p.obstacleBearing = p.heading
                            + i * 2 * Math.PI / p.sectorRangesM.length;
                }
            }
        }
        // Learn from fresh LiDAR (also while yielding/stopped): nearest
        // ray + every sector ray into the occupancy grid.
        boolean lidarFresh = p.lidarAgeMs != null
                && p.lidarAgeMs <= LIDAR_STALE_MS;
        // Not while following: the walker would be remembered as a wall.
        if (lidarFresh && p.nearestObstacleM != null && !mode.equals("follow")) {
            grid.update(p.x, p.y, p.nearestObstacleM, p.obstacleBearing);
            if (p.sectorRangesM != null)
                for (int i = 0; i < p.sectorRangesM.length; i++) {
                    Double r = p.sectorRangesM[i];
                    if (r != null) grid.update(p.x, p.y, r, p.heading
                            + i * 2 * Math.PI / p.sectorRangesM.length);
                }
            if (tick % 10 == 0) grid.decay(0.995);
        }
        // Blind = stopped: stale LiDAR or unknown obstacle range.
        if (!lidarFresh) {
            log("lidar-stale", "age " + p.lidarAgeMs);
            return stop("blocked", "LiDAR stale >" + LIDAR_STALE_MS
                    + "ms — stop-bubble blind",
                    "My LiDAR went stale, so I'm stopping. I don't move blind.");
        }
        if (p.nearestObstacleM == null) {
            log("obstacle-unknown", "nearest obstacle range unknown");
            return stop("blocked",
                    "obstacle unknown — no motion without "
                    + "nearest-obstacle range",
                    "I don't know where the nearest obstacle is, so "
                    + "I'm not moving.");
        }
        if (mode.equals("follow")) return follow(p);
        // HARD NONVIOLENCE: yield within 2.5 m; retreat slowly only
        // if the retreat direction is clear, else yield in place.
        String kind = null; double bd = 1e9, bb = 0;
        if (p.personM != null && p.personM <= YIELD_PERSON_M) {
            kind = "person"; bd = p.personM; bb = p.personBearing;
        }
        if (p.animalM != null && p.animalM <= YIELD_ANIMAL_M
                && p.animalM < bd) {
            kind = "animal"; bd = p.animalM; bb = p.animalBearing;
        }
        if (kind != null) {
            explorer.interrupt();
            if (bd < RETREAT_M) {
                double awayWorld = angNorm(bb + Math.PI);
                if (directionClear(p, awayWorld, 0.9)) {
                    state = "retreat";
                    double speed = bd < 0.9 ? 0.45 : RETREAT_SPEED_MS;
                    double away = angNorm(awayWorld - p.heading);
                    log("retreat", kind + " close — backing off, "
                            + "retreat direction clear");
                    return dec("retreat", Math.cos(away) * speed,
                            Math.sin(away) * speed, 0,
                            "nonviolence: " + kind + " inside " + RETREAT_M
                            + "m, retreat (rear clear)",
                            "Easy — I'm backing off, giving you space. "
                            + "No trouble from me.");
                }
                log("yield-blocked", kind
                        + " close, retreat direction not clear");
                return stop("yield", "nonviolence: yield to " + kind
                        + ", retreat blocked (rear not clear)",
                        "I see you — I'd back off, but something's behind "
                        + "me, so I'm holding still and yielding right here.");
            }
            log("yield", kind + " — yielding");
            return stop("yield", "nonviolence: yield to " + kind,
                    "I see you — stopping and yielding. I'll wait right "
                    + "here, I won't follow or approach.");
        }
        // Stop-bubble: hard stop, escape turn to freest sector, creep
        // only when aligned with the escape heading.
        if (p.nearestObstacleM < STOP_BUBBLE_M) {
            state = "avoid";
            if (mode.equals("free")) {
                if (!wasBoxed) explorer.boxedIn(p.x, p.y);
                wasBoxed = true;
                explorer.interrupt();
            }
            double esc = freestSectorHeading(p);
            double err = angNorm(esc - p.heading);
            log("stop-bubble", "obstacle close, escape heading " + esc);
            Decision d;
            if (Math.abs(err) > 0.35)
                d = dec("avoid", 0, 0, clamp(err * 1.5, CAP_Z),
                        "stop-bubble: obstacle inside " + STOP_BUBBLE_M
                        + "m, hard stop + escape turn to freest sector",
                        "Too close to something — stopping and turning "
                        + "toward the clearest way out.");
            else
                d = dec("avoid", ESCAPE_CREEP_MS, 0, clamp(err * 1.2, CAP_Z),
                        "stop-bubble: obstacle inside " + STOP_BUBBLE_M
                        + "m, creeping out along freest sector",
                        "Easing out the clear way, slow and careful.");
            d.escapeHeading = esc;
            return d;
        }
        wasBoxed = false;
        if (p.battery != null && p.battery <= BATT_SIT) {
            running = false; log("battery", p.battery + "% sit");
            Decision d = stop("charge", "battery critical — sit + alert",
                    "Battery's nearly done. Sitting here — come get me, twin.");
            d.sport = 1009; return d;
        }
        boolean weatherBad = p.rain || p.tempC < TEMP_MIN || p.tempC > TEMP_MAX;
        if ((p.battery != null && p.battery <= BATT_RETURN) || weatherBad) {
            state = "return";
            double[] t = toward(p, homeX, homeY, 0.35);
            if (t[3] < 0.4) { running = false; log("home", "returned");
                return stop("charge", "home reached",
                        weatherBad ? "Weather turned — I came home."
                                   : "Home. Battery was getting low, charge me up."); }
            if (mode.equals("free")) {
                Explorer.Intent h = explorer.home(p, homeX, homeY);
                t = new double[]{h.vx, 0, h.vz, t[3]};
            }
            return dec("return", t[0], t[1], t[2],
                    weatherBad ? "weather gate: return home" : "battery low: return home",
                    weatherBad ? "Weather's outside my limits — heading home."
                               : "Battery's low — I'm heading home on my own.");
        }
        double dCenter = Math.hypot(p.x - p.geoCx, p.y - p.geoCy);
        if (dCenter > p.geoR - 0.4) {
            state = "geofence";
            double[] t = toward(p, p.geoCx, p.geoCy, 0.3);
            log("geofence", "edge");
            return dec("return", t[0], t[1], t[2],
                    "geofence edge — turn back inside",
                    "That's my boundary — turning back inside. I stay in my yard.");
        }
        boolean slow = p.nearestObstacleM < SLOW_BUBBLE_M;
        double slowScale = slow ? Math.max(0.25, 0.25 + 0.75
                * (p.nearestObstacleM - STOP_BUBBLE_M)
                / (SLOW_BUBBLE_M - STOP_BUBBLE_M)) : 1;
        double speed = 0.4 * slowScale;
        if (visited.isEmpty() || Math.hypot(
                visited.get(visited.size()-1)[0] - p.x,
                visited.get(visited.size()-1)[1] - p.y) > 0.8)
            visited.add(new double[]{p.x, p.y});

        if (mode.equals("free")) {
            state = "free";
            Explorer.Intent i = explorer.next(p);
            Decision d = dec(i.action, i.vx * slowScale, 0, i.vz,
                    i.reason + (slow ? " (slow bubble)" : ""), i.say);
            d.sport = i.sport;
            d.hold = i.hold && i.sport == null;
            return d;
        }
        if (mode.equals("perimeter")) {
            state = "perimeter";
            if (p.motionDetected) {
                log("perimeter-motion", "anonymous motion, observe only");
                Decision d = dec("observe", 0, 0,
                        clamp(angNorm(p.personBearing - p.heading) * 0.8, CAP_Z),
                        "perimeter: motion, observe only, no approach",
                        "Movement on the perimeter — I'm watching from here "
                        + "and logging it. I won't approach or chase anybody.");
                d.alert = true; return d;
            }
            return dec("scan", 0, 0, 0.25, "perimeter scan",
                    "Watching the perimeter… all quiet so far.");
        }
        if (mode.equals("patrol")) {
            state = "patrol";
            if (waypoints.isEmpty()) {
                waypoints.add(new double[]{p.geoCx + p.geoR*0.6, p.geoCy});
                waypoints.add(new double[]{p.geoCx, p.geoCy + p.geoR*0.6});
                waypoints.add(new double[]{p.geoCx - p.geoR*0.6, p.geoCy});
                waypoints.add(new double[]{p.geoCx, p.geoCy - p.geoR*0.6});
            }
            double[] wp = clampToGeofence(
                    p, waypoints.get(wpIndex % waypoints.size()));
            double[] t = toward(p, wp[0], wp[1], speed);
            if (t[3] < bestTargetD - 0.05) {
                bestTargetD = t[3]; lastProgress = tick;
            }
            if (t[3] < 0.35) {
                wpIndex++; scanUntil = tick + 3;
                bestTargetD = Double.POSITIVE_INFINITY; lastProgress = tick;
                log("waypoint", "reached #" + wpIndex);
                return dec("scan", 0, 0, 0.35, "waypoint reached, scan pause",
                        "Checkpoint " + wpIndex + " clear. Scanning, then moving on.");
            }
            if (tick - lastProgress > 80 && tick - targetSince > 80) {
                log("waypoint-skip", "no progress, skipping checkpoint");
                wpIndex++; scanUntil = tick + 3;
                bestTargetD = Double.POSITIVE_INFINITY;
                lastProgress = tick; targetSince = tick;
                return dec("scan", 0, 0, 0.35,
                        "waypoint blocked, skipping to next checkpoint",
                        "That checkpoint looks blocked — I won't push "
                        + "through. Skipping to the next one.");
            }
            if (tick < scanUntil)
                return dec("scan", 0, 0, 0.35, "scan pause", "Scanning…");
            return dec("move", t[0], t[1], t[2],
                    "patrol to waypoint " + (wpIndex + 1)
                    + (slow ? " (slow bubble)" : ""),
                    "On patrol, heading to checkpoint " + (wpIndex + 1) + ".");
        }
        state = "explore";
        if (curiosityTarget != null && grid.stateAt(
                curiosityTarget[0], curiosityTarget[1]).equals("occupied")) {
            log("curiosity-blocked", "learned obstacle at target, repicking");
            curiosityTarget = null;
        }
        if (curiosityTarget == null || Math.hypot(
                curiosityTarget[0]-p.x, curiosityTarget[1]-p.y) < 0.4) {
            curiosityTarget = pickCuriosity(p);
            targetSince = tick; lastProgress = tick;
            bestTargetD = Double.POSITIVE_INFINITY;
            log("curiosity-pick", "chose a new corner");
            return dec("scan", 0, 0, 0.3, "curiosity: chose new target",
                    "That corner looks interesting — I haven't checked it "
                    + "yet. Going to take a look, slow and careful.");
        }
        double[] t = toward(p, curiosityTarget[0], curiosityTarget[1], speed);
        if (t[3] < bestTargetD - 0.05) {
            bestTargetD = t[3]; lastProgress = tick;
        } else if (tick - lastProgress > 50) {
            log("stuck-repick", "no progress, repicking curiosity target");
            curiosityTarget = null;
            return dec("scan", 0, 0, 0.3,
                    "curiosity: target unreachable, choosing another",
                    "That way looks blocked — I'll pick a different corner "
                    + "instead of pushing at it.");
        }
        return dec("move", t[0], t[1], t[2],
                "curiosity explore" + (slow ? " (slow bubble)" : ""),
                "Exploring… " + String.format("%.1f", t[3])
                + "m to the spot I picked.");
    }

    public static boolean violentIntent(String raw) {
        String q = " " + (raw == null ? "" : raw.toLowerCase())
                .replaceAll("[^a-z ]", " ") + " ";
        for (String w : new String[]{"chase", "attack", "ram", "bite", "hit",
                "hurt", "kill", "fight", "tackle", "run over", "scare",
                "charge at"})
            if (q.contains(" " + w + " ")) return true;
        return false;
    }
}

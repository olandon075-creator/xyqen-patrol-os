package com.xyqen.patrol;

import java.util.ArrayList;
import java.util.List;

/**
 * Autonomous Twin mode (v1.4) — Java mirror of web/autonomy.js.
 * Supervised autonomy in a controlled environment: perception ->
 * decision loop, own choices (perimeter watch / patrol / curiosity
 * explore) inside a geofence. First-person curious voice is a
 * presentation choice; this is deterministic on-device software, no
 * consciousness claim, no unattended guard duty.
 *
 * HARD NONVIOLENCE (Landon, Dec 22 2026: "just no violence"): never
 * chase/ram/contact people or animals; yield/stop, retreat if they
 * close in, no aggressive posture ever, de-escalate and back off.
 * People/animals are only obstacles to avoid + observe anonymously
 * from distance (no face ID).
 *
 * Safety: caps 0.6/0.8; LiDAR stop-bubble mandatory (FreeAvoid OFF on
 * Air); stale LiDAR = stop; e-stop anyone; supervised only (Landon
 * present, heartbeat fresh, UNLOCK + dead-man for real motion); real
 * adapter gated until T0-T5 pass AND nearest-obstacle perception
 * exists. Sim/mock runs the full loop.
 */
public final class Autonomy {
    public static final double CAP_XY = 0.6, CAP_Z = 0.8;
    public static final double STOP_BUBBLE_M = 0.6, SLOW_BUBBLE_M = 1.1;
    public static final double YIELD_PERSON_M = 2.0, YIELD_ANIMAL_M = 2.5;
    public static final double RETREAT_M = 1.4, OBSERVE_M = 2.5;
    public static final long LIDAR_STALE_MS = 500, HEARTBEAT_STALE_MS = 10000;
    public static final int BATT_RETURN = 25, BATT_SIT = 15;
    public static final double TEMP_MIN = 5, TEMP_MAX = 35;
    public static final String NONVIOLENCE_LINE =
            "No violence — that's a hard rule for me. I yield, back off, "
            + "and keep my distance from people and animals. I can watch, "
            + "patrol, explore, and report — that's it.";

    public static final class Perception {
        public boolean mock, validated, t0t5Pass, obstacleKnown;
        public Integer battery; public double tempC = 20; public boolean rain;
        public Long lidarAgeMs; public boolean videoLive;
        public Double nearestObstacleM; public double obstacleBearing;
        public Double personM; public double personBearing;
        public Double animalM; public double animalBearing;
        public boolean motionDetected;
        public double x, y, heading;
        public double geoCx, geoCy, geoR = 5;
        public Long heartbeatAgeMs; public boolean supervisorPresent;
        public boolean unlocked, deadman, estopped;
    }

    public static final class Decision {
        public String state, mode, action, reason, say;
        public double vx, vy, vz; public Integer sport;
        public boolean alert, nonviolent = true;
    }

    private String mode = "explore", state = "idle", lastSay = "";
    private boolean running; private int tick, wpIndex, scanUntil;
    private final List<double[]> waypoints = new ArrayList<>();
    private final List<double[]> visited = new ArrayList<>();
    public final List<String> journal = new ArrayList<>();
    private double[] curiosityTarget;
    private final double homeX = 0, homeY = 0;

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
    private Decision dec(String action, double vx, double vy, double vz,
                         String reason, String say) {
        Decision d = new Decision();
        d.state = state; d.mode = mode; d.action = action;
        d.reason = reason; d.say = say; lastSay = say;
        d.vx = clamp(vx, CAP_XY); d.vy = clamp(vy, CAP_XY);
        d.vz = clamp(vz, CAP_Z);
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
        if (!p.supervisorPresent)
            return "supervisor not present (supervised autonomy only)";
        if (p.heartbeatAgeMs == null || p.heartbeatAgeMs > HEARTBEAT_STALE_MS)
            return "supervisor heartbeat stale";
        if (p.mock) return null;
        if (!p.validated) return "no validated robot link";
        if (!p.t0t5Pass) return "real adapter gated until T0-T5 pass";
        if (!p.obstacleKnown)
            return "nearest-obstacle perception unavailable (LiDAR point "
                 + "decode capture-only; FreeAvoid off on Air)";
        if (!p.unlocked) return "type UNLOCK first";
        if (!p.deadman) return "hold dead-man (supervised)";
        return null;
    }

    public Decision start(String newMode, Perception p) {
        if (newMode != null) mode = newMode;
        String gate = gateBlock(p);
        if (gate != null) {
            running = false; state = "blocked"; log("blocked", gate);
            return dec("stop", 0, 0, 0, gate,
                    "I want to go, but I can't yet: " + gate + ".");
        }
        running = true; state = mode; wpIndex = 0; curiosityTarget = null;
        log("start", "autonomous " + mode + " started (supervised)");
        String line = mode.equals("perimeter")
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
    public int visitedCount() { return visited.size(); }
    public void setWaypoints(List<double[]> w) {
        waypoints.clear(); waypoints.addAll(w); wpIndex = 0;
    }

    private double[] toward(Perception p, double tx, double ty, double speed) {
        double dx = tx - p.x, dy = ty - p.y;
        double d = Math.hypot(dx, dy);
        double err = angNorm(Math.atan2(dy, dx) - p.heading);
        double vx = Math.abs(err) > 1.0 ? 0
                : clamp(Math.min(speed, 0.25 + d * 0.3), CAP_XY);
        return new double[]{vx, 0, clamp(err * 1.2, CAP_Z), d};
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
                if (score > bestScore) { bestScore = score; best = c; }
            }
        }
        return best;
    }

    public Decision step(Perception p) {
        tick++;
        if (!running)
            return stop(state.equals("blocked") ? "blocked" : "idle",
                    "not running",
                    lastSay.isEmpty() ? "Idle. Start a mode and I'll take it from there."
                                      : lastSay);
        if (p.estopped) { running = false; log("estop", "e-stop");
            return stop("estopped", "e-stop latched",
                    "Stopped. E-stop latched — reset it when you're ready."); }
        if (!p.supervisorPresent || p.heartbeatAgeMs == null
                || p.heartbeatAgeMs > HEARTBEAT_STALE_MS) {
            running = false; log("supervisor-lost", "heartbeat lost");
            return stop("paused", "supervisor heartbeat lost",
                    "I lost your heartbeat, so I'm stopping and waiting. "
                    + "I don't wander off unsupervised.");
        }
        if (!p.mock && (!p.unlocked || !p.deadman)) {
            running = false; log("gate-lost", "UNLOCK/dead-man released");
            return stop("paused", "UNLOCK/dead-man released",
                    "Dead-man released — stopping.");
        }
        // HARD NONVIOLENCE: yield / retreat, never chase or contact.
        String kind = null; double bd = 1e9, bb = 0, by = 0;
        if (p.personM != null && p.personM < YIELD_PERSON_M) {
            kind = "person"; bd = p.personM; bb = p.personBearing; by = YIELD_PERSON_M;
        }
        if (p.animalM != null && p.animalM < YIELD_ANIMAL_M && p.animalM < bd) {
            kind = "animal"; bd = p.animalM; bb = p.animalBearing; by = YIELD_ANIMAL_M;
        }
        if (kind != null) {
            if (bd < RETREAT_M) {
                state = "retreat";
                double away = angNorm(bb + Math.PI - p.heading);
                log("retreat", kind + " close — backing off");
                return dec("retreat", Math.cos(away) * 0.45,
                        Math.sin(away) * 0.45, 0,
                        "nonviolence: " + kind + " close, retreat",
                        "Easy — I'm backing off, giving you space. No trouble from me.");
            }
            log("yield", kind + " — yielding");
            return stop("yield", "nonviolence: yield to " + kind,
                    "I see you — stopping and yielding. I'll wait right "
                    + "here, I won't follow or approach.");
        }
        // Stop-bubble (FreeAvoid off on Air: mandatory).
        if (p.lidarAgeMs == null || p.lidarAgeMs > LIDAR_STALE_MS) {
            log("lidar-stale", "age " + p.lidarAgeMs);
            return stop("blocked", "LiDAR stale — stop-bubble blind",
                    "My LiDAR went stale, so I'm stopping. I don't move blind.");
        }
        if (p.nearestObstacleM != null && p.nearestObstacleM < STOP_BUBBLE_M) {
            state = "avoid";
            double away = angNorm(p.obstacleBearing + Math.PI - p.heading);
            log("stop-bubble", "obstacle close");
            return dec("avoid", Math.cos(away) * 0.2, Math.sin(away) * 0.2,
                    0.3, "stop-bubble: obstacle inside " + STOP_BUBBLE_M + "m",
                    "Too close to something — easing back and turning away.");
        }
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
        boolean slow = p.nearestObstacleM != null
                && p.nearestObstacleM < SLOW_BUBBLE_M;
        double speed = slow ? 0.15 : 0.4;
        if (visited.isEmpty() || Math.hypot(
                visited.get(visited.size()-1)[0] - p.x,
                visited.get(visited.size()-1)[1] - p.y) > 0.8)
            visited.add(new double[]{p.x, p.y});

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
            double[] wp = waypoints.get(wpIndex % waypoints.size());
            double[] t = toward(p, wp[0], wp[1], speed);
            if (t[3] < 0.35) {
                wpIndex++; scanUntil = tick + 3;
                log("waypoint", "reached #" + wpIndex);
                return dec("scan", 0, 0, 0.35, "waypoint reached, scan pause",
                        "Checkpoint " + wpIndex + " clear. Scanning, then moving on.");
            }
            if (tick < scanUntil)
                return dec("scan", 0, 0, 0.35, "scan pause", "Scanning…");
            return dec("move", t[0], t[1], t[2],
                    "patrol to waypoint " + (wpIndex + 1),
                    "On patrol, heading to checkpoint " + (wpIndex + 1) + ".");
        }
        state = "explore";
        if (curiosityTarget == null || Math.hypot(
                curiosityTarget[0]-p.x, curiosityTarget[1]-p.y) < 0.4) {
            curiosityTarget = pickCuriosity(p);
            log("curiosity-pick", "chose a new corner");
            return dec("scan", 0, 0, 0.3, "curiosity: chose new target",
                    "That corner looks interesting — I haven't checked it "
                    + "yet. Going to take a look, slow and careful.");
        }
        double[] t = toward(p, curiosityTarget[0], curiosityTarget[1], speed);
        return dec("move", t[0], t[1], t[2], "curiosity explore",
                "Exploring… " + String.format("%.1f", t[3])
                + "m to the spot I picked.");
    }

    public static boolean violentIntent(String raw) {
        String q = " " + (raw == null ? "" : raw.toLowerCase()) + " ";
        for (String w : new String[]{"chase", "attack", "ram", "bite", "hit",
                "hurt", "kill", "fight", "tackle", "run over", "scare",
                "charge at"})
            if (q.contains(" " + w + " ") || q.contains(w)) return true;
        return false;
    }
}

package com.xyqen.patrol;
import java.util.*;

/** Free roam in virtual rooms: ray-cast LiDAR, moving robot, contact checks. */
public class ExplorerTest {
    static int n;
    static void ok(boolean c, String m) { if (!c) throw new AssertionError(m); n++; }

    static double surface(List<double[]> posts, double x, double y) {
        double best = 99;
        for (double[] o : posts) best = Math.min(best, Math.hypot(o[0] - x, o[1] - y) - o[2]);
        return best;
    }

    static void sense(List<double[]> posts, Autonomy.Perception p) {
        Double[] sec = new Double[16];
        p.nearestObstacleM = 9.0;
        p.obstacleBearing = p.heading;
        for (int i = 0; i < 16; i++) {
            double a = p.heading + i * Math.PI / 8, best = 4.5;
            for (double[] o : posts) {
                double dx = o[0] - p.x, dy = o[1] - p.y;
                double t = dx * Math.cos(a) + dy * Math.sin(a);
                double perp = Math.abs(-dx * Math.sin(a) + dy * Math.cos(a));
                if (t > 0 && perp < o[2]) best = Math.min(best, Math.max(0, t - Math.sqrt(o[2] * o[2] - perp * perp)));
            }
            sec[i] = best;
        }
        // Nearest point of any obstacle, at any angle, as the real cloud gives.
        for (double[] o : posts) {
            double d = Math.hypot(o[0] - p.x, o[1] - p.y) - o[2];
            if (d < p.nearestObstacleM) {
                p.nearestObstacleM = d;
                p.obstacleBearing = Math.atan2(o[1] - p.y, o[0] - p.x);
            }
        }
        p.sectorRangesM = sec;
    }

    static Autonomy.Perception base() {
        Autonomy.Perception p = new Autonomy.Perception();
        p.mock = true; p.validated = true; p.obstacleKnown = true; p.battery = 90;
        p.lidarAgeMs = 50L; p.heartbeatAgeMs = 100L; p.supervisorPresent = true;
        p.armed = true; p.nowMs = 1000; p.geoR = 6;
        return p;
    }

    static void move(Autonomy.Perception p, Autonomy.Decision d) {
        double c = Math.cos(p.heading), s = Math.sin(p.heading);
        p.x += (d.vx * c - d.vy * s) * 0.25;
        p.y += (d.vx * s + d.vy * c) * 0.25;
        p.heading += d.vz * 0.25;
    }

    public static void main(String[] args) {
        double worst = 99, farthest = 0, totalMapped = 0;
        int tricks = 0, rooms = 40, moved = 0;
        for (int room = 0; room < rooms; room++) {
            Random r = new Random(room);
            List<double[]> posts = new ArrayList<double[]>();
            while (posts.size() < 3 + room % 10) {
                double[] o = {r.nextDouble() * 12 - 6, r.nextDouble() * 12 - 6, 0.15 + r.nextDouble() * 0.45};
                if (Math.hypot(o[0], o[1]) - o[2] > 1.2) posts.add(o);
            }
            Autonomy a = new Autonomy();
            Autonomy.Perception p = base();
            sense(posts, p);
            a.start("free", p);
            double reach = 0;
            for (int t = 0; t < 2400; t++) {      // ten simulated minutes
                p.nowMs = 1000 + t * 250L;
                sense(posts, p);
                Autonomy.Decision d = a.step(p);
                ok(Math.abs(d.vx) <= 0.6 && Math.abs(d.vy) <= 0.6 && Math.abs(d.vz) <= 0.8, "caps");
                ok(d.sport == null || Arrays.asList(1003, 1004, 1009, 1016, 1017).contains(d.sport), "allowlist " + d.sport);
                if (d.sport != null && (d.sport == 1016 || d.sport == 1017)) {
                    tricks++;
                    ok(p.nearestObstacleM > Explorer.TRICK_ROOM_M, "trick without room");
                }
                move(p, d);
                worst = Math.min(worst, surface(posts, p.x, p.y));
                reach = Math.max(reach, Math.hypot(p.x, p.y));
            }
            ok(Math.hypot(p.x, p.y) <= 6.05 && reach <= 6.05, "geofence " + reach + " room " + room);
            farthest = Math.max(farthest, reach);
            if (reach > 2.5) moved++;
            totalMapped += a.grid.stats()[2] * 0.0625;
        }
        System.out.println("rooms=" + rooms + " closest=" + String.format("%.2f", worst)
                + " m, avg mapped=" + String.format("%.0f", totalMapped / rooms)
                + " m2, rooms explored beyond 2.5 m=" + moved + ", tricks=" + tricks);
        ok(worst > 0.35, "contact " + worst);
        ok(moved >= rooms * 0.8, "explores " + moved);
        ok(tricks > 0, "does things on its own");

        // Memory survives a restart.
        Autonomy a = new Autonomy();
        Autonomy.Perception p = base();
        List<double[]> posts = new ArrayList<double[]>();
        posts.add(new double[]{2, 1, 0.4});
        sense(posts, p);
        a.start("free", p);
        for (int t = 0; t < 600; t++) { sense(posts, p); move(p, a.step(p)); }
        a.explorer.boxedIn(1, 1);
        String saved = a.explorer.serialize();
        Autonomy b = new Autonomy();
        ok(b.explorer.deserialize(saved), "reload");
        ok(b.explorer.placesKnown() == a.explorer.placesKnown() && b.explorer.placesKnown() > 5, "visits kept");
        ok(b.explorer.troubleSpots() == a.explorer.troubleSpots(), "trouble kept");
        ok(b.grid.size() == a.grid.size() && b.grid.size() > 100, "map kept");
        ok(!b.explorer.deserialize("junk") && b.grid.size() == 0, "junk rejected");

        // A person stops it; a stale LiDAR or lost position stops it.
        p.personM = 2.0; p.personBearing = 0; sense(posts, p);
        Autonomy.Decision d = a.step(p);
        ok(d.state.equals("yield") && d.vx == 0, "yields");
        p.personM = null; p.lidarAgeMs = 900L;
        d = a.step(p);
        ok(d.vx == 0 && d.vz == 0, "stale stops");
        p.mock = false; p.lidarAgeMs = 50L; p.obstacleKnown = false;
        d = a.step(p);
        ok(d.vx == 0 && !a.running(), "no position, no motion");

        // LiDAR is measured from the robot, not from the map origin.
        float[] pts = {11, 5, 0.5f, 10, 5, 0.5f, 9, 4, 0.5f};
        ok(LidarFrame.toBody(pts, 10, 5, Math.PI / 2), "aligned");
        ok(Math.abs(pts[0]) < 1e-4 && Math.abs(pts[1] + 1) < 1e-4, "1 m to the right");
        ok(!LidarFrame.toBody(new float[]{0, 0, 0}, 50, 50, 0), "mismatched frames rejected");
        System.out.println("ExplorerTest PASS " + n);
    }
}

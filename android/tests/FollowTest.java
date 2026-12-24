package com.xyqen.patrol;

public class FollowTest {
    static void ok(boolean c, String m) { if (!c) throw new AssertionError(m); System.out.println("ok " + m); }
    static float[] blob(double... xy) {
        float[] p = new float[xy.length / 2 * 48];
        for (int b = 0; b < xy.length / 2; b++)
            for (int i = 0; i < 16; i++) {
                int o = b * 48 + i * 3;
                p[o] = (float) (xy[2 * b] + 0.18 * Math.cos(i));
                p[o + 1] = (float) (xy[2 * b + 1] + 0.18 * Math.sin(i));
                p[o + 2] = 0.2f + 0.08f * i;
            }
        return p;
    }
    static Autonomy.Perception per(Follow f, double x, double y, double h, long t) {
        Autonomy.Perception p = new Autonomy.Perception();
        p.mock = true; p.nowMs = t; p.lidarAgeMs = 50L; p.heartbeatAgeMs = 100L; p.supervisorPresent = true;
        p.x = x; p.y = y; p.heading = h; p.geoR = 15; p.nearestObstacleM = 5.0; p.obstacleBearing = 3.14;
        p.followState = f.state; p.followM = Math.hypot(f.x - x, f.y - y); p.followBearing = Math.atan2(f.y - y, f.x - x);
        return p;
    }
    public static void main(String[] a) {
        Follow f = new Follow();
        for (int i = 0; i < 20; i++) f.update(blob(2, 0), 0, 0, 0, 1000 + i * 250);
        ok(f.state.equals(Follow.WAIT), "a still post never locks");

        f.reset();
        Autonomy brain = new Autonomy();
        brain.start("follow", per(f, 0, 0, 0, 1000));
        double x = 0, y = 0, h = 0, wx = 2, wy = 0, min = 9;
        for (int i = 0; i < 160; i++) {
            long t = 1000 + i * 250;
            if (i > 4) { wx += 0.35 * 0.25 * Math.cos(i * 0.01); wy += 0.35 * 0.25 * Math.sin(i * 0.01); }
            f.update(blob(wx, wy), x, y, h, t);
            Autonomy.Decision d = brain.step(per(f, x, y, h, t));
            x += d.vx * Math.cos(h) * 0.25; y += d.vx * Math.sin(h) * 0.25; h += d.vz * 0.25;
            min = Math.min(min, Math.hypot(wx - x, wy - y));
        }
        ok(f.state.equals(Follow.LOCKED) && x > 3 && Math.hypot(wx - x, wy - y) < 3, "follows an arc");
        ok(min > 1.5, "keeps its distance, min " + min);

        Autonomy.Perception p = per(f, x, y, h, 41000);
        p.nearestObstacleM = 0.5;
        ok(brain.step(p).vx == 0, "holds when something is close");
        f.update(blob(), x, y, h, 50000);
        Autonomy.Decision d = brain.step(per(f, x, y, h, 50000));
        ok(f.state.equals(Follow.LOST) && d.vx == 0 && !brain.running(), "stops when lost");

        f.reset();
        f.update(blob(2, 0), 0, 0, 0, 0);
        f.update(blob(2.5, 0), 0, 0, 0, 250);
        f.update(blob(3.0, 0.4, 3.0, -0.4), 0, 0, 0, 500);
        ok(f.state.equals(Follow.LOST), "two candidates: gives up instead of guessing");

        f.reset();
        f.update(blob(1.2, 0.5, 2.5, -0.3), 0, 0, 0, 0);
        f.update(blob(1.2, 0.5, 2.8, -0.3), 0, 0, 0, 250);
        f.update(blob(1.2, 0.5, 3.1, -0.3), 0, 0, 0, 500);
        ok(f.state.equals(Follow.LOCKED) && f.x > 3, "ignores a nearer chair, locks the walker");

        float[] wall = new float[300];
        for (int i = 0; i < 100; i++) { wall[i * 3] = 2; wall[i * 3 + 1] = -2 + i * 0.04f; wall[i * 3 + 2] = 1; }
        ok(Follow.blobs(wall).isEmpty(), "a wall is not a person");
    }
}

package com.xyqen.patrol;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Runs the Autonomy decision loop, either on a simulated yard or on the
 * robot. Real motion goes out only through RobotSession's gates.
 */
final class AutoPilot {
    static final double[][] OBSTACLES = {{2, 1, 0.4}, {-2, -1.5, 0.4}, {1, -2.5, 0.35}};

    private final MainActivity app;
    private final RobotSession robot;
    final Autonomy brain = new Autonomy();
    final Follow follow = new Follow();
    private long followFrameMs;
    private double walk;

    boolean sim = true, running;
    double x, y, heading, geoR;
    private double simBattery = 90;
    private double heading0;
    double[] person, animal;
    final List<double[]> route = new ArrayList<double[]>();
    final List<double[]> trail = new ArrayList<double[]>();
    String say = "Pick a mode and press Start.";
    String reason = "";
    String state = "idle";
    private int generation;
    /** Robot position and heading when the run started: the map's origin. */
    private double startX, startY, startYaw;
    private boolean simMemory = true;
    private int sinceSave;

    AutoPilot(MainActivity app, RobotSession robot) {
        this.app = app;
        this.robot = robot;
        geoR = robot.prefs.getInt("geofence", 5);
        loadMemory(true);
    }

    void resetPose() {
        x = y = heading = 0;
        trail.clear();
        person = animal = null;
    }

    Autonomy.Decision start(String mode, boolean simulate) {
        halt("restart");
        sim = simulate;
        follow.reset();
        followFrameMs = 0;
        walk = 0;
        heading0 = heading;
        if (sim && mode.equals("follow")) person = new double[]{x + 2 * Math.cos(heading), y + 2 * Math.sin(heading), 0, 0};
        if (!sim) {
            resetPose();
            startX = robot.poseX; startY = robot.poseY; startYaw = robot.poseYaw;
        }
        if (simMemory != sim) loadMemory(sim);
        brain.setWaypoints(new ArrayList<double[]>(route));
        Autonomy.Decision d = brain.start(mode, perceive());
        show(d);
        app.assistant.journal("autonomy", mode + (sim ? " (simulated): " : " (robot): ") + d.reason);
        running = brain.running();
        robot.cue(running ? "start" : "battery");
        if (running) {
            if (!sim) app.keepScreenOn(true);
            final int mine = ++generation;
            robot.ui.postDelayed(new Runnable() {
                @Override public void run() {
                    if (!running || mine != generation) return;
                    try {
                        tick();
                    } catch (Throwable t) {
                        running = false;
                        robot.disarm("autonomy error");
                        say = "Stopped after an internal error.";
                        reason = String.valueOf(t.getMessage());
                        robot.log("autonomy error: " + t);
                        app.refresh();
                        return;
                    }
                    if (running && mine == generation) robot.ui.postDelayed(this, 250);
                }
            }, 250);
        }
        app.refresh();
        return d;
    }

    /** Stops the loop. Safe to call at any time. */
    void halt(String why) {
        if (!running) return;
        running = false;
        generation++;
        show(brain.pause(why));
        saveMemory();
        if (!sim) robot.stopMotion();
        robot.log("autonomy stopped: " + why);
    }

    private void show(Autonomy.Decision d) {
        state = d.state;
        say = d.say;
        reason = d.reason;
    }

    private void tick() {
        Autonomy.Decision d = brain.step(perceive());
        double dt = 0.25, c = Math.cos(heading), s = Math.sin(heading);
        if (sim) {
            x += (d.vx * c - d.vy * s) * dt;
            y += (d.vx * s + d.vy * c) * dt;
            heading += d.vz * dt;
        }
        if (++sinceSave >= 120) saveMemory();
        trail.add(new double[]{x, y});
        if (trail.size() > 400) trail.remove(0);
        show(d);
        if (sim) {
            simBattery = Math.max(0, simBattery - 0.01);
            if (brain.mode().equals("follow") && person != null) {
                walk += dt;
                // The simulated walker strolls a gentle arc after a short wait.
                double a = heading0 + walk * 0.12, v = walk > 1.5 ? 0.35 : 0;
                person[2] = v * Math.cos(a);
                person[3] = v * Math.sin(a);
            }
            for (double[] b : new double[][]{person, animal})
                if (b != null) { b[0] += b[2] * dt; b[1] += b[3] * dt; }
            if (person != null && Math.hypot(person[0], person[1]) > geoR + 2) person = null;
            if (animal != null && Math.hypot(animal[0], animal[1]) > geoR + 2) animal = null;
        } else if (robot.canMove()) {
            if (d.hold) {
                // A trick is playing; sending anything would cut it off.
            } else if (d.sport != null && d.sport != RobotSession.STOP) {
                robot.stopMotion();
                robot.web.evaluateJavascript("sport(" + d.sport + ",{})", null);
            } else if (d.vx == 0 && d.vy == 0 && d.vz == 0) {
                robot.web.evaluateJavascript("stopMove()", null);
            } else {
                robot.move(d.vx, d.vy, d.vz);
            }
        } else {
            robot.web.evaluateJavascript("stopMove()", null);
        }
        if (d.alert) { app.assistant.journal("alert", d.say); robot.cue("alert"); }
        if (!brain.running()) {
            running = false;
            if (!sim) robot.stopMotion();
            if (d.state.equals("timeout")) robot.disarm("time limit");
            saveMemory();
            app.assistant.journal("autonomy", d.state + ": " + d.reason);
        }
        app.autoTick();
    }

    void addPerson() { person = new double[]{geoR * 0.8, 0, -0.45, 0.05}; }

    void addAnimal() { animal = new double[]{0, geoR * 0.8, 0.02, -0.35}; }

    private Autonomy.Perception perceive() {
        Autonomy.Perception p = new Autonomy.Perception();
        long now = System.currentTimeMillis();
        p.mock = sim;
        p.validated = sim || robot.connected;
        p.battery = sim ? Integer.valueOf((int) simBattery) : robot.battery;
        p.x = x; p.y = y; p.heading = heading;
        p.geoR = geoR;
        p.nowMs = now;
        p.armed = robot.armed;
        p.estopped = robot.latched;
        p.twinConnected = app.relay.isRunning();
        if (sim) {
            p.obstacleKnown = true;
            p.lidarAgeMs = 50L;
            double nearest = 9, bearing = 0;
            for (double[] o : OBSTACLES) {
                double d = Math.hypot(o[0] - x, o[1] - y) - o[2];
                if (d < nearest) { nearest = d; bearing = Math.atan2(o[1] - y, o[0] - x); }
            }
            p.nearestObstacleM = nearest;
            p.obstacleBearing = bearing;
            Double[] sec = new Double[16];
            for (int i = 0; i < 16; i++) {
                double a = heading + i * 2 * Math.PI / 16, best = 4.0;
                for (double[] o : OBSTACLES) {
                    double dx = o[0] - x, dy = o[1] - y;
                    double t = dx * Math.cos(a) + dy * Math.sin(a);
                    if (t <= 0) continue;
                    double perp = Math.abs(-dx * Math.sin(a) + dy * Math.cos(a));
                    if (perp < o[2])
                        best = Math.min(best, Math.max(0, t - Math.sqrt(o[2] * o[2] - perp * perp)));
                }
                // Beyond the map's range means "clear", not a wall at 4 m.
                sec[i] = best < 4.0 ? best : 4.5;
            }
            p.sectorRangesM = sec;
            if (person != null) {
                p.personM = Math.hypot(person[0] - x, person[1] - y);
                p.personBearing = Math.atan2(person[1] - y, person[0] - x);
                p.motionDetected = true;
            }
            if (animal != null) {
                p.animalM = Math.hypot(animal[0] - x, animal[1] - y);
                p.animalBearing = Math.atan2(animal[1] - y, animal[0] - x);
                p.motionDetected = true;
            }
            p.supervisorPresent = true;
            p.heartbeatAgeMs = 100L;
        } else {
            // Position comes from the robot, relative to where this run began.
            if (robot.poseFresh()) {
                double dx = robot.poseX - startX, dy = robot.poseY - startY;
                x = dx * Math.cos(startYaw) + dy * Math.sin(startYaw);
                y = -dx * Math.sin(startYaw) + dy * Math.cos(startYaw);
                heading = robot.poseYaw - startYaw;
                p.x = x; p.y = y; p.heading = heading;
            }
            // Without a position, obstacle distances can't be trusted: no motion.
            boolean live = robot.lidarLiveFrames > 0 && robot.poseFresh() && robot.lidarAligned;
            p.obstacleKnown = live;
            p.lidarAgeMs = live ? Long.valueOf(now - robot.lidarLiveMs) : null;
            p.nearestObstacleM = live ? robot.nearestM : null;
            p.obstacleBearing = heading;
            Double[] sec = live ? robot.sectors : null;
            if (sec != null && robot.nearestM != null)
                for (int i = 0; i < sec.length; i++)
                    if (sec[i] != null && Math.abs(sec[i] - robot.nearestM) < 1e-9) {
                        p.obstacleBearing = heading + i * 2 * Math.PI / sec.length;
                        break;
                    }
            p.sectorRangesM = sec;
            p.supervisorPresent = true;
            p.heartbeatAgeMs = app.relay.isRunning() && app.relay.lastPollMs > 0
                    ? Long.valueOf(now - app.relay.lastPollMs) : Long.valueOf(100L);
        }
        if (brain.mode().equals("follow")) track(p, now);
        return p;
    }

    /** Feeds new LiDAR (or the simulated walker) to the follow tracker. */
    private void track(Autonomy.Perception p, long now) {
        if (sim) {
            if (person != null) {
                float[] pts = new float[48];
                for (int i = 0; i < 16; i++) {
                    pts[i * 3] = (float) (person[0] + 0.18 * Math.cos(i));
                    pts[i * 3 + 1] = (float) (person[1] + 0.18 * Math.sin(i));
                    pts[i * 3 + 2] = 0.2f + 0.08f * i;
                }
                follow.update(pts, x, y, heading, now);
                followFrameMs = now;
            }
        } else if (robot.mapPoints != null && robot.lidarLiveMs != followFrameMs && robot.poseFresh()) {
            followFrameMs = robot.lidarLiveMs;
            // Robot map frame -> this run's frame.
            float[] pts = robot.mapPoints.clone();
            double c = Math.cos(startYaw), s = Math.sin(startYaw);
            for (int i = 0; i + 2 < pts.length; i += 3) {
                double dx = pts[i] - startX, dy = pts[i + 1] - startY;
                pts[i] = (float) (dx * c + dy * s);
                pts[i + 1] = (float) (-dx * s + dy * c);
            }
            follow.update(pts, x, y, heading, now);
        }
        p.followState = follow.state.equals(Follow.LOCKED) && !follow.fresh(now) ? Follow.LOST : follow.state;
        p.followM = Math.hypot(follow.x - x, follow.y - y);
        p.followBearing = Math.atan2(follow.y - y, follow.x - x);
        // The sim's person is the target, not someone to yield to.
        if (sim) p.personM = null;
    }

    // ---------- learned memory (separate for simulator and robot) ----------
    private java.io.File memoryFile(boolean simulated) {
        return new java.io.File(app.getFilesDir(), simulated ? "memory-sim.txt" : "memory-robot.txt");
    }

    void loadMemory(boolean simulated) {
        simMemory = simulated;
        String text = null;
        try {
            java.io.File f = memoryFile(simulated);
            byte[] b = new byte[(int) f.length()];
            java.io.DataInputStream in = new java.io.DataInputStream(new java.io.FileInputStream(f));
            try { in.readFully(b); } finally { in.close(); }
            text = new String(b, "UTF-8");
        } catch (java.io.IOException ignored) { }
        brain.explorer.deserialize(text);
    }

    void saveMemory() {
        sinceSave = 0;
        try {
            java.io.File f = memoryFile(simMemory), tmp = new java.io.File(f.getPath() + ".tmp");
            java.io.FileOutputStream out = new java.io.FileOutputStream(tmp);
            try { out.write(brain.explorer.serialize().getBytes("UTF-8")); } finally { out.close(); }
            if (!tmp.renameTo(f)) robot.log("could not save memory");
        } catch (java.io.IOException e) {
            robot.log("could not save memory: " + e.getMessage());
        }
    }

    void forgetMemory() {
        halt("memory cleared");
        brain.explorer.forget();
        brain.grid.clear();
        saveMemory();
    }

    boolean hasRobotMemory() { return memoryFile(false).length() > 200; }

    void useMemory(boolean simulated) {
        if (simMemory != simulated) loadMemory(simulated);
    }

    String position() {
        return String.format(Locale.US, "%.1f, %.1f m%s", x, y, "");
    }
}

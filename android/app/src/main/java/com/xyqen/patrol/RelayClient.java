package com.xyqen.patrol;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/**
 * Optional remote assistant link: polls go.xyqen.com/relay while switched on.
 * Every command passes the same ARM / E-stop gates as the on-screen controls.
 */
final class RelayClient {
    private static final String BASE = "https://go.xyqen.com/relay";

    private final MainActivity app;
    private final RobotSession robot;
    String code = newCode();
    String status = "Off";
    private volatile boolean running;
    private volatile String token;
    volatile long lastPollMs;
    private Thread thread;
    private final List<JSONObject> acks = new ArrayList<JSONObject>();

    RelayClient(MainActivity app, RobotSession robot) {
        this.app = app;
        this.robot = robot;
    }

    private static String newCode() {
        return String.format(Locale.US, "%06d", new SecureRandom().nextInt(1000000));
    }

    boolean isRunning() { return running; }

    void start() {
        if (running) return;
        running = true;
        token = null;
        code = newCode();
        synchronized (acks) { acks.clear(); }
        status = "Registering…";
        thread = new Thread(new Runnable() {
            @Override public void run() { loop(); }
        }, "relay");
        thread.setDaemon(true);
        thread.start();
        robot.log("remote link on");
        app.refresh();
    }

    void stop(String why) {
        if (!running) return;
        running = false;
        token = null;
        robot.stopMotion();
        if (thread != null) thread.interrupt();
        thread = null;
        status = why;
        robot.log("remote link off");
        app.refresh();
    }

    private void post(final String message, final boolean fatal) {
        final Thread from = Thread.currentThread();
        robot.ui.post(new Runnable() {
            @Override public void run() {
                if (from != thread) return;
                if (fatal) stop(message);
                else { status = message; app.refresh(); }
            }
        });
    }

    private void loop() {
        try {
            if (!register()) return;
            while (running && thread == Thread.currentThread()) {
                long began = System.currentTimeMillis();
                try {
                    JSONObject body = new JSONObject();
                    body.put("phoneToken", token);
                    body.put("telemetry", telemetry());
                    body.put("acks", drain());
                    JSONObject r = send("/phone", body);
                    lastPollMs = System.currentTimeMillis();
                    if (!r.optBoolean("ok", false)) {
                        if (!register()) return;
                    } else {
                        post("Connected", false);
                        JSONArray cmds = r.optJSONArray("commands");
                        for (int i = 0; cmds != null && i < cmds.length(); i++) {
                            final JSONObject c = cmds.optJSONObject(i);
                            if (c != null) robot.ui.post(new Runnable() {
                                @Override public void run() { if (running) execute(c); }
                            });
                        }
                    }
                } catch (InterruptedException e) {
                    return;
                } catch (Exception e) {
                    post("Retrying: " + e.getMessage(), false);
                }
                long wait = 2000 - (System.currentTimeMillis() - began);
                if (wait > 0) Thread.sleep(wait);
            }
        } catch (InterruptedException ignored) { }
    }

    private boolean register() {
        try {
            JSONObject body = new JSONObject();
            body.put("code", code);
            JSONObject r = send("/register", body);
            String t = r.optString("phoneToken", "");
            if (!r.optBoolean("ok", false) || t.length() == 0)
                throw new Exception("server refused the code");
            token = t;
            lastPollMs = System.currentTimeMillis();
            post("Connected", false);
            return running;
        } catch (Exception e) {
            post("Couldn't connect: " + e.getMessage(), true);
            return false;
        }
    }

    private static Object orNull(Object o) { return o == null ? JSONObject.NULL : o; }

    private JSONObject telemetry() throws Exception {
        final JSONObject[] out = new JSONObject[1];
        final CountDownLatch latch = new CountDownLatch(1);
        robot.ui.post(new Runnable() {
            @Override public void run() {
                try {
                    JSONObject t = new JSONObject();
                    t.put("validated", robot.connected);
                    t.put("battery", orNull(robot.battery));
                    t.put("mode", orNull(robot.robotMode));
                    t.put("gait", orNull(robot.gait));
                    t.put("lidarFps", robot.lidarLiveFrames == 0 ? JSONObject.NULL
                            : Integer.valueOf((int) Math.round(robot.lidarFps())));
                    t.put("lidarBytes", orNull(robot.lidarBytes));
                    t.put("video", robot.video);
                    t.put("armed", robot.armed);
                    t.put("estopped", robot.latched);
                    t.put("lidarNearestM", orNull(robot.nearestM));
                    if (robot.sectors != null) {
                        JSONArray a = new JSONArray();
                        for (Double v : robot.sectors)
                            a.put(v == null ? JSONObject.NULL
                                    : Double.valueOf(Math.round(v * 100) / 100.0));
                        t.put("lidarSectors", a);
                    } else t.put("lidarSectors", JSONObject.NULL);
                    t.put("autonomyState", app.pilot.brain.state());
                    t.put("autonomyMode", app.pilot.brain.mode());
                    t.put("nightVision", robot.nightMode);
                    t.put("appVersion", MainActivity.VERSION);
                    out[0] = t;
                } catch (Exception ignored) { }
                latch.countDown();
            }
        });
        if (!latch.await(2, TimeUnit.SECONDS) || out[0] == null)
            throw new Exception("telemetry timed out");
        return out[0];
    }

    private JSONArray drain() {
        JSONArray a = new JSONArray();
        synchronized (acks) {
            for (JSONObject o : acks) a.put(o);
            acks.clear();
        }
        return a;
    }

    private void ack(Object id, String result) {
        if (id == null || id == JSONObject.NULL) return;
        try {
            JSONObject o = new JSONObject();
            o.put("id", id);
            o.put("result", result);
            synchronized (acks) { acks.add(o); }
        } catch (Exception ignored) { }
    }

    private JSONObject send(String path, JSONObject body) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(BASE + path).openConnection();
        try {
            c.setRequestMethod("POST");
            c.setConnectTimeout(5000);
            c.setReadTimeout(5000);
            c.setDoOutput(true);
            c.setRequestProperty("Content-Type", "application/json");
            OutputStream os = c.getOutputStream();
            os.write(body.toString().getBytes(StandardCharsets.UTF_8));
            os.close();
            int status = c.getResponseCode();
            if (status < 200 || status >= 300) throw new Exception("HTTP " + status);
            InputStream in = c.getInputStream();
            StringBuilder sb = new StringBuilder();
            BufferedReader r = new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8));
            String line;
            while ((line = r.readLine()) != null) sb.append(line);
            r.close();
            return new JSONObject(sb.toString());
        } finally {
            c.disconnect();
        }
    }

    private String gate() {
        if (robot.latched) return "(e-stop latched)";
        if (!robot.connected) return "(robot not connected)";
        if (!robot.armed) return "(DISARMED, send arm first)";
        return "(gate closed)";
    }

    /** UI thread. */
    private void execute(JSONObject c) {
        final Object id = c.opt("id");
        final String type = c.optString("type", "").trim().toLowerCase(Locale.US);
        robot.log("remote command: " + type);
        if (type.equals("stop") || type.equals("disarm")) {
            robot.disarm("remote " + type);
            ack(id, "executed:" + type + " (DISARMED, stopped)");
        } else if (type.equals("arm")) {
            if (!robot.arm("remote")) { ack(id, "refused:arm " + gate()); return; }
            Autonomy.Decision d = app.pilot.start("explore", false);
            ack(id, "executed:arm ARMED + explore [" + d.state + "] " + d.reason);
        } else if (type.equals("explore") || type.equals("patrol") || type.equals("perimeter")) {
            if (!robot.canMove()) { ack(id, "refused:" + type + " " + gate()); return; }
            Autonomy.Decision d = app.pilot.start(type, false);
            ack(id, "executed:" + type + " [" + d.state + "] " + d.reason);
        } else if (type.equals("stand") || type.equals("sit") || type.equals("damp")) {
            int sport = type.equals("stand") ? RobotSession.STAND
                    : type.equals("sit") ? RobotSession.LIE_DOWN : RobotSession.DAMP;
            ack(id, robot.posture(sport) ? "executed:" + type + " sport " + sport
                    : "refused:" + type + " " + gate());
        } else if (type.equals("move")) {
            if (!robot.canMove()) { ack(id, "refused:move " + gate()); return; }
            final double x = c.optDouble("x", 0), y = c.optDouble("y", 0), z = c.optDouble("z", 0);
            app.pilot.halt("remote move");
            robot.stopMotion();
            final int generation = robot.moveGeneration;
            final long end = System.currentTimeMillis() + 1200;
            new Runnable() {
                @Override public void run() {
                    if (generation != robot.moveGeneration) { ack(id, "aborted:move superseded"); return; }
                    if (!robot.canMove() || System.currentTimeMillis() > end) {
                        robot.stopMotion();
                        ack(id, "executed:move burst finished");
                        return;
                    }
                    robot.move(x, y, z);
                    robot.ui.postDelayed(this, 150);
                }
            }.run();
        } else if (type.equals("status")) {
            ack(id, "status validated=" + robot.connected + " battery=" + robot.battery
                    + " armed=" + robot.armed + " estopped=" + robot.latched
                    + " lidarNearestM=" + robot.nearestM + " autonomy="
                    + app.pilot.brain.state() + "/" + app.pilot.brain.mode()
                    + " appVersion=" + MainActivity.VERSION);
        } else {
            ack(id, "refused:unknown type '" + type + "'");
        }
        app.refresh();
    }
}

package com.xyqen.patrol;

import android.content.SharedPreferences;
import android.content.res.AssetFileDescriptor;
import android.media.MediaPlayer;
import android.os.Handler;
import android.os.Looper;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Everything that talks to the robot: link state, ARM / E-stop gates,
 * governor-capped motion, and telemetry / LiDAR intake. UI-thread only
 * except where noted. Screens never send motion any other way.
 */
public final class RobotSession {
    static final String DEFAULT_IP = "192.168.12.56";
    static final int DAMP = 1001, STOP = 1003, STAND = 1004, LIE_DOWN = 1005,
            SIT = 1009, HELLO = 1016, STRETCH = 1017;

    interface Listener {
        void onStateChanged();
        void onLidar();
        void onSnapshot(String base64Jpeg);
    }

    private final MainActivity app;
    private final Listener listener;
    final SharedPreferences prefs;
    final SecureStore secure;
    final Handler ui = new Handler(Looper.getMainLooper());
    WebView web;

    boolean connected, connecting, armed, latched;
    String status = "";
    String nightMode;
    double nightGain;
    int headlight;           // 0=off .. 10=max (VUI brightness)
    String ledColor;         // "" = none, else white/red/yellow/green/cyan/blue/purple
    boolean ledFlash;
    private final Runnable ledKeepalive = new Runnable() {
        @Override public void run() {
            if (!connected || ledColor.length() == 0) return;
            sendLed();
            ui.postDelayed(this, 240000);
        }
    };
    double capV, capW;

    Integer battery, lidarBytes;
    String robotMode, gait, lastTopic;
    boolean video;
    int topics;

    Double nearestM;
    Double[] sectors;
    /** Latest aligned cloud in map-frame xyz, for follow mode. */
    float[] mapPoints;
    double nearestBearing;
    LidarMap.Frame frame;
    long lidarLiveMs;
    /** The robot's own position estimate, from rt/utlidar/robot_pose. */
    double poseX, poseY, poseYaw;
    long poseMs;
    /** True when the last LiDAR frame was measured from the robot's position. */
    boolean lidarAligned;
    int lidarLiveFrames;
    private int decodeFails;
    private final java.util.ArrayDeque<Long> frameTimes = new java.util.ArrayDeque<Long>();
    private final AtomicBoolean decodeBusy = new AtomicBoolean(false);

    /** Bumped whenever motion must be abandoned (disarm, stop, new command). */
    int moveGeneration;
    private double stickX, stickY, stickW;
    private boolean driving;
    private long connectAttempt;
    private final Map<String, Long> lastTopicLog = new LinkedHashMap<String, Long>();
    final StringBuilder log = new StringBuilder();

    RobotSession(MainActivity app, Listener listener) {
        this.app = app;
        this.listener = listener;
        prefs = app.getSharedPreferences("xyqen-go", MainActivity.MODE_PRIVATE);
        secure = new SecureStore(app);
        latched = prefs.getBoolean("estop-latched", false);
        capV = cap(prefs.getFloat("cap-v", 0.35f), Governor.CAP_V);
        capW = cap(prefs.getFloat("cap-w", 0.5f), Governor.CAP_W);
        nightMode = prefs.getString("night-mode", "off");
        nightGain = prefs.getFloat("night-gain", 1.6f);
        headlight = Math.max(0, Math.min(10, prefs.getInt("headlight", 0)));
        ledColor = prefs.getString("led-color", "");
        ledFlash = prefs.getBoolean("led-flash", false);
    }

    private static double cap(double v, double max) {
        return (Double.isNaN(v) || v <= 0) ? max : Math.min(max, v);
    }

    void setCaps(double v, double w) {
        capV = cap(v, Governor.CAP_V);
        capW = cap(w, Governor.CAP_W);
        prefs.edit().putFloat("cap-v", (float) capV).putFloat("cap-w", (float) capW).apply();
    }

    String ip() { return prefs.getString("ip", DEFAULT_IP); }

    String aesKey() { return secure.get("aes-key"); }

    boolean hasAesKey() {
        String k = aesKey();
        return k != null && k.length() == 32;
    }

    void log(String m) {
        log.append(new SimpleDateFormat("HH:mm:ss", Locale.US).format(new Date()))
                .append("  ").append(m).append('\n');
        if (log.length() > 16000) log.delete(0, log.indexOf("\n", log.length() - 12000) + 1);
    }

    void cue(String name) {
        if (!prefs.getBoolean("sounds", true)) return;
        try {
            AssetFileDescriptor fd = app.getAssets().openFd("sounds/" + name + ".wav");
            MediaPlayer mp = new MediaPlayer();
            mp.setDataSource(fd.getFileDescriptor(), fd.getStartOffset(), fd.getLength());
            fd.close();
            mp.setOnCompletionListener(new MediaPlayer.OnCompletionListener() {
                @Override public void onCompletion(MediaPlayer m) { m.release(); }
            });
            mp.prepare();
            mp.start();
        } catch (Exception ignored) { }
    }

    private void changed() { listener.onStateChanged(); }

    // ---------- link ----------
    void connect() {
        if (connected || connecting) return;
        String ip = ip();
        if (!BleProtocol.isPrivateIp(ip)) {
            status = "The robot address must be a local network IP. Check Setup.";
            changed();
            return;
        }
        connecting = true;
        status = "Connecting to " + ip + "…";
        log("connect " + ip);
        js("startConnect(" + JSONObject.quote(phoneIp()) + "," + JSONObject.quote(ip) + ")");
        final long attempt = ++connectAttempt;
        ui.postDelayed(new Runnable() {
            @Override public void run() {
                if (attempt == connectAttempt && connecting) {
                    abandon("Couldn't connect. Check that the phone and robot share a "
                            + "Wi-Fi network, the official app is closed and VPN is off.");
                }
            }
        }, 25000);
        changed();
    }

    void disconnect() {
        disarm("disconnect");
        abandon("Disconnected.");
    }

    private void abandon(String why) {
        connectAttempt++;
        js("disconnectRobot()");
        connected = false;
        connecting = false;
        ui.removeCallbacks(ledKeepalive);
        resetTelemetry();
        status = why;
        log(why);
        changed();
    }

    private void resetTelemetry() {
        battery = null; lidarBytes = null; robotMode = null; gait = null;
        lastTopic = null; video = false; topics = 0;
        nearestM = null; sectors = null; mapPoints = null; lidarLiveFrames = 0; lidarLiveMs = 0;
        decodeFails = 0; poseMs = 0; lidarAligned = false;
        synchronized (frameTimes) { frameTimes.clear(); }
    }

    // ---------- gates and motion ----------
    boolean arm(String source) {
        if (latched || !connected) {
            log("arm refused: " + (latched ? "e-stop latched" : "not connected"));
            return false;
        }
        if (!armed) {
            armed = true;
            log("ARMED (" + source + ")");
            cue("start");
            app.keepScreenOn(true);
            changed();
        }
        return true;
    }

    void disarm(String source) {
        boolean was = armed;
        armed = false;
        stopMotion();
        app.pilot.halt("disarmed");
        if (was) {
            log("DISARMED (" + source + ")");
            cue("estop");
        }
        app.keepScreenOn(false);
        changed();
    }

    void estop() {
        latched = true;
        prefs.edit().putBoolean("estop-latched", true).apply();
        disarm("e-stop");
        log("E-STOP latched");
    }

    void resetEstop() {
        latched = false;
        prefs.edit().putBoolean("estop-latched", false).apply();
        log("E-STOP reset");
        changed();
    }

    /** Cancels every in-flight movement and tells the robot to stop. */
    void stopMotion() {
        moveGeneration++;
        driving = false;
        stickX = stickY = stickW = 0;
        js("stopMove()");
    }

    boolean canMove() { return Governor.allowed(latched, armed, connected); }

    /**
     * Held stick input in -1..1. Re-sent every 100 ms while non-zero, because
     * the robot drops a velocity command that is not refreshed.
     */
    void setStick(double forward, double left, double turnLeft) {
        boolean active = forward != 0 || left != 0 || turnLeft != 0;
        if (!active) {
            if (driving) stopMotion();
            return;
        }
        if (!canMove()) return;
        if (!driving) app.pilot.halt("manual control");
        stickX = forward; stickY = left; stickW = turnLeft;
        if (driving) return;
        driving = true;
        final int generation = ++moveGeneration;
        new Runnable() {
            @Override public void run() {
                if (!driving || generation != moveGeneration) return;
                if (!canMove()) { stopMotion(); return; }
                move(stickX * capV, stickY * capV, stickW * capW);
                ui.postDelayed(this, 100);
            }
        }.run();
    }

    /** One governor-clamped velocity command. No-op unless every gate passes. */
    void move(double vx, double vy, double w) {
        if (!canMove()) return;
        js(String.format(Locale.US, "move(%.3f,%.3f,%.3f)",
                Governor.clamp(vx, capV), Governor.clamp(vy, capV),
                Governor.clamp(w, capW)));
    }

    boolean posture(int sport) {
        if (!canMove()) return false;
        app.pilot.halt("posture command");
        stopMotion();
        js("sport(" + sport + ",{})");
        log("posture " + sport);
        return true;
    }

    // ---------- camera ----------
    void applyNightVision() {
        prefs.edit().putString("night-mode", nightMode)
                .putFloat("night-gain", (float) nightGain).apply();
        js(String.format(Locale.US, "setNightVision(%s,%.2f)",
                JSONObject.quote(nightMode), nightGain));
    }

    void snapshot() { js("snapshot()"); }

    // ---------- headlight / face LED (VUI; lights are not motion, no ARM) ----------
    void setHeadlight(int level) {
        headlight = Math.max(0, Math.min(10, level));
        prefs.edit().putInt("headlight", headlight).apply();
        if (connected) js("headlight(" + headlight + ")");
        log("headlight " + (headlight == 0 ? "off" : headlight + "/10"));
        changed();
    }

    void setLedColor(String color, boolean flash) {
        ledColor = color == null ? "" : color;
        ledFlash = flash && ledColor.length() > 0;
        prefs.edit().putString("led-color", ledColor)
                .putBoolean("led-flash", ledFlash).apply();
        ui.removeCallbacks(ledKeepalive);
        if (connected && ledColor.length() > 0) {
            sendLed();
            ui.postDelayed(ledKeepalive, 240000);
        }
        log("LED " + (ledColor.length() == 0 ? "default" : ledColor
                + (ledFlash ? " flashing" : "")));
        changed();
    }

    private void sendLed() {
        js("ledColor(" + JSONObject.quote(ledColor) + "," + ledFlash + ")");
    }

    /** Re-apply saved light settings after a fresh validated link. */
    private void applyLights() {
        if (headlight > 0) js("headlight(" + headlight + ")");
        ui.removeCallbacks(ledKeepalive);
        if (ledColor.length() > 0) {
            sendLed();
            ui.postDelayed(ledKeepalive, 240000);
        }
    }

    private void js(String code) {
        if (web != null) web.evaluateJavascript(code, null);
    }

    private static String phoneIp() {
        try {
            java.util.Enumeration<java.net.NetworkInterface> ifs =
                    java.net.NetworkInterface.getNetworkInterfaces();
            String fallback = "";
            while (ifs.hasMoreElements()) {
                java.net.NetworkInterface ni = ifs.nextElement();
                if (!ni.isUp() || ni.isLoopback()) continue;
                java.util.Enumeration<java.net.InetAddress> as = ni.getInetAddresses();
                while (as.hasMoreElements()) {
                    java.net.InetAddress a = as.nextElement();
                    if (a instanceof java.net.Inet4Address && !a.isLoopbackAddress()) {
                        if (ni.getName().startsWith("wlan")) return a.getHostAddress();
                        if (fallback.length() == 0) fallback = a.getHostAddress();
                    }
                }
            }
            return fallback;
        } catch (Exception e) { return ""; }
    }

    // ---------- LiDAR ----------
    double lidarFps() {
        long now = System.currentTimeMillis();
        synchronized (frameTimes) {
            while (!frameTimes.isEmpty() && now - frameTimes.peekFirst() > 2000)
                frameTimes.pollFirst();
            return frameTimes.size() / 2.0;
        }
    }

    boolean lidarFresh() {
        return lidarLiveFrames > 0 && System.currentTimeMillis() - lidarLiveMs < 2000;
    }

    /** Single decode lane, latest wins: frames arriving while busy are dropped. */
    private void decode(final byte[] binary, final JSONObject json) {
        if (!decodeBusy.compareAndSet(false, true)) return;
        new Thread(new Runnable() {
            @Override public void run() {
                try {
                    float[] points;
                    JSONObject data = json;
                    if (binary != null && binary.length > 0 && binary[0] == '{') {
                        JSONObject m = new JSONObject(new String(binary, StandardCharsets.UTF_8));
                        data = m.optJSONObject("data") != null ? m.optJSONObject("data") : m;
                    }
                    if (data != null) points = decodeJson(data);
                    else points = Perception.parseBinaryLidarFrame(binary).points;
                    publish(points);
                } catch (final Throwable e) {
                    ui.post(new Runnable() {
                        @Override public void run() {
                            if (++decodeFails == 1 || decodeFails % 50 == 0)
                                log("LiDAR decode failed x" + decodeFails + ": " + e.getMessage());
                        }
                    });
                } finally {
                    decodeBusy.set(false);
                }
            }
        }, "lidar-decode").start();
    }

    private static float[] decodeJson(JSONObject data) throws Exception {
        double[] origin = {0, 0, 0};
        JSONArray oa = data.optJSONArray("origin");
        if (oa != null)
            for (int i = 0; i < Math.min(3, oa.length()); i++) origin[i] = oa.optDouble(i, 0);
        Object payload = data.has("data") ? data.opt("data") : data.opt("payload");
        byte[] bytes;
        if (payload instanceof String) {
            bytes = java.util.Base64.getDecoder().decode(((String) payload).trim());
        } else if (payload instanceof JSONArray) {
            JSONArray a = (JSONArray) payload;
            bytes = new byte[a.length()];
            for (int i = 0; i < bytes.length; i++) bytes[i] = (byte) a.optInt(i, 0);
        } else {
            throw new IllegalArgumentException("voxel payload missing");
        }
        return Perception.parseVoxelMapCompressed(bytes,
                data.optInt("src_size", data.optInt("srcSize", 0)), origin,
                data.optDouble("resolution", 0.05)).points;
    }

    boolean poseFresh() {
        return poseMs > 0 && System.currentTimeMillis() - poseMs < 1000;
    }

    /** Decode thread: the heavy statistics stay off the UI thread. */
    private void publish(float[] raw) {
        // LiDAR points are in the robot's map frame: measure them from
        // where the robot is now, not from where it was switched on.
        final float[] inMap = raw.clone();
        final boolean aligned = poseFresh() && LidarFrame.toBody(raw, poseX, poseY, poseYaw);
        Perception.PointCloud cloud = new Perception.PointCloud();
        cloud.addPoints(raw, true, false);
        final Perception.PointCloud.Stats st =
                cloud.stats(new double[]{0, 0, 0}, 0.1, 1.5, 0.25);
        final Double[] sec = cloud.sectors();
        float[] xyz = cloud.points();
        int total = xyz.length / 3;
        int stride = Math.max(1, total / 12000);
        final List<LidarMap.Point> pts = new ArrayList<LidarMap.Point>();
        for (int i = 0; i < total; i += stride)
            pts.add(new LidarMap.Point(xyz[i * 3], xyz[i * 3 + 1], xyz[i * 3 + 2]));
        ui.post(new Runnable() {
            @Override public void run() {
                if (!connected) return;
                lidarAligned = aligned;
                nearestM = aligned ? st.nearestDistance : null;
                nearestBearing = st.nearestDistance == null ? 0 : st.nearestBearingDeg;
                sectors = aligned ? sec : null;
                mapPoints = aligned ? inMap : null;
                lidarLiveMs = System.currentTimeMillis();
                if (++lidarLiveFrames == 1) log("LiDAR live: " + st.count + " points");
                synchronized (frameTimes) {
                    frameTimes.addLast(lidarLiveMs);
                    while (frameTimes.size() > 40) frameTimes.pollFirst();
                }
                frame = new LidarMap.Frame(pts, lidarLiveMs, false);
                listener.onLidar();
            }
        });
    }

    // ---------- bridge from assets/robot.html (JS thread) ----------
    public final class Bridge {
        @JavascriptInterface public String md5(String s) {
            try { return RobotLink.md5B64(s); } catch (Exception e) { return ""; }
        }

        @JavascriptInterface public void onLidarBinary(String b64) {
            try {
                decode(java.util.Base64.getDecoder().decode(b64), null);
            } catch (IllegalArgumentException ignored) { }
        }

        @JavascriptInterface public void onSnapshot(final String b64) {
            ui.post(new Runnable() {
                @Override public void run() { listener.onSnapshot(b64); }
            });
        }

        @JavascriptInterface public void signal(final String offerJson) {
            final String ip = ip();
            final long attempt = connectAttempt;
            new Thread(new Runnable() {
                @Override public void run() {
                    try {
                        final RobotLink.Result r = RobotLink.signal(ip, offerJson, aesKey());
                        ui.post(new Runnable() {
                            @Override public void run() {
                                if (attempt != connectAttempt) return;
                                status = "Robot answered. Securing the link…";
                                log("signaling ok data2=" + r.data2);
                                js("setAnswer(" + JSONObject.quote(r.answerSdp) + ","
                                        + JSONObject.quote(ip) + ")");
                                changed();
                            }
                        });
                    } catch (final Exception e) {
                        ui.post(new Runnable() {
                            @Override public void run() {
                                if (attempt == connectAttempt)
                                    abandon("Connect failed: " + e.getMessage());
                            }
                        });
                    }
                }
            }, "signal").start();
        }

        @JavascriptInterface public void onEvent(final String json) {
            ui.post(new Runnable() {
                @Override public void run() {
                    try { handle(new JSONObject(json)); } catch (Exception ignored) { }
                }
            });
        }
    }

    private void handle(JSONObject o) throws Exception {
        String k = o.optString("k");
        if (k.equals("voxel")) {
            JSONObject d = o.optJSONObject("data");
            if (d != null) decode(null, d);
            return;
        }
        if (k.equals("validated")) {
            if (!connecting) return;
            connected = true;
            connecting = false;
            status = "Connected. Arm when the area is clear.";
            log("link validated");
            app.assistant.journal("link", "Connected to robot");
            applyNightVision();
            applyLights();
        } else if (k.equals("stall")) {
            disarm("unstable link");
            status = "Link unstable. Movement stopped.";
        } else if (k.equals("lost")) {
            if (!connected && !connecting) return;
            disarm("link lost");
            abandon("Link lost. Reconnect, then arm again.");
            return;
        } else if (k.equals("error")) {
            if (connecting) abandon("Connect failed: " + o.optString("m"));
            return;
        } else if (k.equals("topic")) {
            String topic = o.optString("topic");
            long now = System.currentTimeMillis();
            Long last = lastTopicLog.get(topic);
            if (last == null || now - last > 5000) {
                lastTopicLog.put(topic, now);
                log("telemetry " + topic);
            }
            topics++;
            lastTopic = topic;
            if (o.has("soc")) battery = o.optInt("soc");
            if (o.has("mode")) robotMode = String.valueOf(o.optInt("mode"));
            if (o.has("gait")) gait = String.valueOf(o.optInt("gait"));
        } else if (k.equals("pose")) {
            double x = o.optDouble("x"), y = o.optDouble("y"), yaw = o.optDouble("yaw");
            if (Double.isNaN(x) || Double.isNaN(y) || Double.isNaN(yaw)) return;
            poseX = x; poseY = y; poseYaw = yaw;
            poseMs = System.currentTimeMillis();
            return;
        } else if (k.equals("lidar")) {
            lidarBytes = o.optInt("bytes");
        } else if (k.equals("video")) {
            video = true;
            log("video live");
        } else if (k.equals("status")) {
            log(o.optString("m"));
            return;
        } else {
            return;
        }
        changed();
    }
}

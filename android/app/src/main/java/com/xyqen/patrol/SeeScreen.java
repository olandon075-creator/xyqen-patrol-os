package com.xyqen.patrol;

import android.view.View;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.io.InputStream;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/** Camera controls and the LiDAR viewer. */
final class SeeScreen extends Screen {
    private static final String[] DEMOS = {"yard", "park", "driveway", "room"};

    private final LinearLayout camera, lidar;
    private final LidarView cloud;
    private final TextView stats, demoButton, nightNote, lightNote;
    private final Ui.Segments headSeg;
    private final Ui.Segments night;
    boolean showingCamera = true;
    private LidarMap.Frame demo;
    private int demoIndex = -1;

    SeeScreen(final MainActivity app) {
        super(app);
        Ui.Segments tabs = new Ui.Segments(app, new String[]{"Camera", "LiDAR"}, 0, new Ui.Pick() {
            @Override public void on(int i) {
                showingCamera = i == 0;
                app.layoutDock();
                refresh();
            }
        });
        Ui.add(body, tabs.view, 0);

        camera = Ui.column(app);
        Ui.add(body, camera, 12);
        Ui.button(camera, "Take photo", Ui.PRIMARY, new Runnable() {
            @Override public void run() { app.takePhoto(); }
        });
        LinearLayout nv = Ui.card(camera, "Night vision");
        night = new Ui.Segments(app, new String[]{"Off", "Auto", "On"}, nightIndex(), new Ui.Pick() {
            @Override public void on(int i) {
                robot.nightMode = i == 0 ? "off" : i == 1 ? "auto" : "on";
                robot.applyNightVision();
            }
        });
        Ui.add(nv, night.view, 10);
        Ui.slider(nv, "Brightness boost", 5, 30, (int) Math.round(robot.nightGain * 10),
                new Ui.Format() {
                    @Override public String format(int v) {
                        return String.format(Locale.US, "%.1f×", v / 10.0);
                    }
                }, new Ui.Value() {
                    @Override public void on(int v) {
                        robot.nightGain = v / 10.0;
                        robot.applyNightVision();
                    }
                });
        nightNote = Ui.note(nv, "A display filter, not infrared: total darkness stays dark.");
        LinearLayout light = Ui.card(camera, "Headlight");
        headSeg = new Ui.Segments(app, new String[]{"Off", "Low", "Med", "High", "Max"},
                headIndex(), new Ui.Pick() {
                    @Override public void on(int i) {
                        robot.setHeadlight(new int[]{0, 3, 6, 8, 10}[i]);
                    }
                });
        Ui.add(light, headSeg.view, 10);
        Ui.slider(light, "Brightness", 0, 10, robot.headlight,
                new Ui.Format() {
                    @Override public String format(int v) {
                        return v == 0 ? "off" : v + "/10";
                    }
                }, new Ui.Value() {
                    @Override public void on(int v) { robot.setHeadlight(v); }
                });
        Ui.note(light, "Face LED color (tap again for default):");
        LinearLayout row1 = Ui.row(app), row2 = Ui.row(app);
        Ui.add(light, row1, 8);
        Ui.add(light, row2, 8);
        String[] colors = {"white", "red", "yellow", "green", "cyan", "blue", "purple"};
        for (int i = 0; i < colors.length; i++) {
            final String c = colors[i];
            Ui.button(i < 4 ? row1 : row2,
                    c.substring(0, 1).toUpperCase(java.util.Locale.US) + c.substring(1),
                    Ui.SECONDARY, new Runnable() {
                        @Override public void run() {
                            robot.setLedColor(c.equals(robot.ledColor) ? "" : c,
                                    robot.ledFlash);
                        }
                    });
        }
        Ui.button(light, "Flash on/off", Ui.SECONDARY, new Runnable() {
            @Override public void run() {
                if (robot.ledColor.length() == 0) robot.setLedColor("white", true);
                else robot.setLedColor(robot.ledColor, !robot.ledFlash);
            }
        });
        lightNote = Ui.note(light, "");

        lidar = Ui.column(app);
        Ui.add(body, lidar, 12);
        cloud = new LidarView(app);
        lidar.addView(cloud, Ui.lp(app, Ui.MATCH, Ui.dp(app, 320), 0));
        Ui.Segments views = new Ui.Segments(app, new String[]{"Follow", "Robot eye", "3D", "Top"},
                0, new Ui.Pick() {
                    @Override public void on(int i) { cloud.setMode(i); }
                });
        Ui.add(lidar, views.view, 10);
        stats = Ui.add(lidar, Ui.text(app, "", 13, Ui.DIM), 10);
        demoButton = Ui.button(lidar, "Show a demo scan", Ui.SECONDARY, new Runnable() {
            @Override public void run() { nextDemo(); }
        });
        Ui.button(lidar, "Save point cloud (.ply)", Ui.SECONDARY, new Runnable() {
            @Override public void run() { export(); }
        });
    }

    private int headIndex() {
        return robot.headlight == 0 ? 0 : robot.headlight <= 3 ? 1
                : robot.headlight <= 6 ? 2 : robot.headlight <= 8 ? 3 : 4;
    }

    private int nightIndex() {
        return robot.nightMode.equals("auto") ? 1 : robot.nightMode.equals("on") ? 2 : 0;
    }

    private boolean usingLive() { return robot.lidarLiveFrames > 0; }

    private void nextDemo() {
        demoIndex = (demoIndex + 1) % DEMOS.length;
        try {
            InputStream in = app.getAssets().open("lidar/" + DEMOS[demoIndex] + ".bin");
            java.io.DataInputStream d = new java.io.DataInputStream(in);
            d.readFully(new byte[44]);
            List<LidarMap.Point> pts = new ArrayList<LidarMap.Point>();
            byte[] buf = new byte[12];
            while (pts.size() < 8000) {
                try { d.readFully(buf); } catch (java.io.EOFException end) { break; }
                ByteBuffer b = ByteBuffer.wrap(buf).order(ByteOrder.LITTLE_ENDIAN);
                pts.add(new LidarMap.Point(b.getFloat(), b.getFloat(), b.getFloat()));
            }
            d.close();
            demo = new LidarMap.Frame(pts, System.currentTimeMillis(), true);
            robot.cue("scan");
        } catch (Exception e) {
            robot.log("demo scan failed: " + e.getMessage());
        }
        refresh();
    }

    private void export() {
        LidarMap.Frame f = usingLive() ? robot.frame : demo;
        if (f == null || f.points.isEmpty()) {
            app.toast("Nothing to save yet");
            return;
        }
        StringBuilder sb = new StringBuilder("ply\nformat ascii 1.0\ncomment source: ")
                .append(usingLive() ? "robot LiDAR" : "bundled synthetic demo, not sensor data")
                .append("\nelement vertex ").append(f.points.size())
                .append("\nproperty float x\nproperty float y\nproperty float z\nend_header\n");
        for (LidarMap.Point p : f.points)
            sb.append(String.format(Locale.US, "%.3f %.3f %.3f\n", p.x, p.y, p.z));
        app.saveDocument("xyqen-scan.ply", "application/octet-stream",
                sb.toString().getBytes(java.nio.charset.StandardCharsets.UTF_8));
    }

    @Override String title() { return "View"; }

    @Override void onShow() { night.select(nightIndex()); headSeg.select(headIndex()); }

    @Override void refresh() {
        camera.setVisibility(showingCamera ? View.VISIBLE : View.GONE);
        lidar.setVisibility(showingCamera ? View.GONE : View.VISIBLE);
        if (showingCamera) {
            lightNote.setText(robot.connected
                    ? "Headlight " + (robot.headlight == 0 ? "off"
                            : robot.headlight + "/10")
                            + " · LED " + (robot.ledColor.length() == 0 ? "default"
                            : robot.ledColor + (robot.ledFlash ? " flashing" : ""))
                    : "Connect to the robot to use the headlight. Settings are saved.");
            return;
        }
        boolean live = usingLive();
        cloud.setFrame(live ? robot.frame : demo, live, live && !robot.lidarFresh());
        demoButton.setVisibility(live ? View.GONE : View.VISIBLE);
        demoButton.setText(demo == null ? "Show a demo scan" : "Next demo scan");
        if (live) {
            stats.setText(String.format(Locale.US, "%.1f fps · %d points · nearest %s",
                    robot.lidarFps(), robot.frame.points.size(), robot.nearestM == null
                            ? "unknown (not an all-clear)"
                            : String.format(Locale.US, "%.2f m at %.0f°",
                                    robot.nearestM, robot.nearestBearing)));
        } else {
            stats.setText(demo == null ? "Live scans appear here once the robot is connected."
                    : DEMOS[demoIndex] + " demo · " + demo.points.size() + " points");
        }
    }
}

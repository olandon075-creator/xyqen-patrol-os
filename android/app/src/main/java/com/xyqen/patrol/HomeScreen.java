package com.xyqen.patrol;

import com.xyqen.go.R;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.Locale;

final class HomeScreen extends Screen {
    private final TextView headline, detail, connect, battery, lidar, nearest, night;
    private final LinearLayout setupCard;
    private final RelayCard relayCard;

    HomeScreen(final MainActivity app) {
        super(app);
        LinearLayout hero = Ui.card(body);
        headline = Ui.add(hero, Ui.bold(app, "", 22, Ui.TEXT), 0);
        detail = Ui.note(hero, "");
        LinearLayout stats = Ui.row(app);
        battery = Ui.stat(stats, "Battery");
        lidar = Ui.stat(stats, "LiDAR fps");
        nearest = Ui.stat(stats, "Nearest");
        Ui.add(hero, stats, 14);
        connect = Ui.button(hero, "Connect", Ui.PRIMARY, new Runnable() {
            @Override public void run() {
                if (robot.connected || robot.connecting) robot.disconnect();
                else if (!robot.hasAesKey()) app.open(MainActivity.SETUP);
                else robot.connect();
            }
        });

        relayCard = new RelayCard(app, body);

        setupCard = Ui.card(body, "Finish setting up");
        Ui.note(setupCard, "Add your robot's key and address once, then connect with one tap.");
        Ui.button(setupCard, "Open setup", Ui.SECONDARY, new Runnable() {
            @Override public void run() { app.open(MainActivity.SETUP); }
        });
        Ui.button(setupCard, "Try connecting without a key", Ui.GHOST, new Runnable() {
            @Override public void run() { robot.connect(); }
        });

        LinearLayout quick = Ui.card(body, "Quick actions");
        LinearLayout a = Ui.row(app);
        tile(a, "Drive", R.drawable.ic_drive, new Runnable() {
            @Override public void run() { app.open(MainActivity.DRIVE); }
        });
        tile(a, "Autopilot", R.drawable.ic_auto, new Runnable() {
            @Override public void run() { app.open(MainActivity.AUTO); }
        });
        Ui.add(quick, a, 12);
        LinearLayout b = Ui.row(app);
        tile(b, "Take photo", R.drawable.ic_camera, new Runnable() {
            @Override public void run() { app.takePhoto(); }
        });
        night = tile(b, "Night vision", R.drawable.ic_moon, new Runnable() {
            @Override public void run() {
                robot.nightMode = robot.nightMode.equals("off") ? "auto"
                        : robot.nightMode.equals("auto") ? "on" : "off";
                robot.applyNightVision();
                app.refresh();
            }
        });
        Ui.add(quick, b, 8);
        LinearLayout c = Ui.row(app);
        tile(c, "Assistant", R.drawable.ic_chat, new Runnable() {
            @Override public void run() { app.open(MainActivity.ASSISTANT); }
        });
        tile(c, "Safety guide", R.drawable.ic_shield, new Runnable() {
            @Override public void run() { app.open(MainActivity.SAFETY); }
        });
        Ui.add(quick, c, 8);
    }

    private TextView tile(LinearLayout row, String label, int icon, Runnable r) {
        TextView t = Ui.button(app, label, Ui.SECONDARY);
        t.setTextSize(13);
        android.graphics.drawable.Drawable d = app.getDrawable(icon).mutate();
        d.setTint(Ui.ACCENT);
        t.setCompoundDrawablesWithIntrinsicBounds(null, d, null, null);
        t.setCompoundDrawablePadding(Ui.dp(app, 6));
        t.setPadding(0, Ui.dp(app, 14), 0, Ui.dp(app, 12));
        Ui.click(t, r);
        return Ui.cell(row, t);
    }

    @Override String title() { return "XYQEN Go"; }

    @Override void refresh() {
        headline.setText(robot.latched ? "Emergency stop is on"
                : robot.armed ? "Armed" : robot.connected ? "Connected"
                : robot.connecting ? "Connecting…" : "Not connected");
        headline.setTextColor(robot.latched ? Ui.RED : robot.armed ? Ui.AMBER
                : robot.connected ? Ui.GREEN : Ui.TEXT);
        detail.setText(robot.latched ? "Tap Reset at the top when the area is safe."
                : robot.status.length() > 0 ? robot.status
                : "Join the robot's Wi-Fi, close the official app, then connect.");
        connect.setText(robot.connected ? "Disconnect"
                : robot.connecting ? "Cancel" : "Connect robot");
        battery.setText(robot.battery == null ? "—" : robot.battery + "%");
        lidar.setText(robot.lidarFresh()
                ? String.valueOf(Math.round(robot.lidarFps())) : "—");
        nearest.setText(robot.lidarFresh() && robot.nearestM != null
                ? String.format(Locale.US, "%.1f m", robot.nearestM) : "—");
        relayCard.refresh();
        night.setText("Night: " + robot.nightMode);
        setupCard.setVisibility(!robot.connected && !robot.hasAesKey()
                ? android.view.View.VISIBLE : android.view.View.GONE);
    }
}

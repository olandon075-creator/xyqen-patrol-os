package com.xyqen.patrol;

import android.app.AlertDialog;
import android.content.DialogInterface;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.Locale;

final class AutoScreen extends Screen {
    private static final String[] MODES = {"explore", "patrol", "perimeter"};
    private static final String[] ABOUT = {
            "Wanders and maps the area on its own.",
            "Walks your route in order. Tap the map to add points.",
            "Keeps watch around the edge of the area."};

    private final ArenaView map;
    private final TextView say, why, start, about;
    private final LinearLayout simTools;
    private int mode;
    private boolean simulate = true;

    AutoScreen(final MainActivity app) {
        super(app);
        Ui.Segments target = new Ui.Segments(app, new String[]{"Simulator", "Real robot"}, 0,
                new Ui.Pick() {
                    @Override public void on(int i) {
                        app.pilot.halt("target changed");
                        simulate = i == 0;
                        app.pilot.sim = simulate;
                        app.pilot.resetPose();
                        refresh();
                    }
                });
        Ui.add(body, target.view, 0);
        this.target = target;

        map = new ArenaView(app, app.pilot, new Runnable() {
            @Override public void run() { refresh(); }
        });
        body.addView(map, Ui.lp(app, Ui.MATCH, Ui.dp(app, 300), 10));

        LinearLayout status = Ui.card(body);
        say = Ui.add(status, Ui.bold(app, "", 15, Ui.TEXT), 0);
        why = Ui.note(status, "");

        Ui.Segments modes = new Ui.Segments(app, new String[]{"Explore", "Patrol", "Perimeter"}, 0,
                new Ui.Pick() {
                    @Override public void on(int i) {
                        app.pilot.halt("mode changed");
                        mode = i;
                        refresh();
                    }
                });
        Ui.add(body, modes.view, 12);
        about = Ui.note(body, "");
        start = Ui.button(body, "Start", Ui.PRIMARY, new Runnable() {
            @Override public void run() { toggle(); }
        });

        simTools = Ui.row(app);
        chip(simTools, "Add person", new Runnable() {
            @Override public void run() { app.pilot.addPerson(); map.invalidate(); }
        });
        chip(simTools, "Add animal", new Runnable() {
            @Override public void run() { app.pilot.addAnimal(); map.invalidate(); }
        });
        chip(simTools, "Reset", new Runnable() {
            @Override public void run() {
                app.pilot.halt("reset");
                app.pilot.resetPose();
                refresh();
            }
        });
        Ui.add(body, simTools, 10);

        LinearLayout area = Ui.card(body, "Area and route");
        Ui.slider(area, "Geofence radius", 2, 15, (int) app.pilot.geoR, new Ui.Format() {
            @Override public String format(int v) { return v + " m"; }
        }, new Ui.Value() {
            @Override public void on(int v) {
                app.pilot.geoR = v;
                robot.prefs.edit().putInt("geofence", v).apply();
                map.invalidate();
            }
        });
        Ui.button(area, "Clear route", Ui.SECONDARY, new Runnable() {
            @Override public void run() {
                app.pilot.halt("route cleared");
                app.pilot.route.clear();
                refresh();
            }
        });
        Ui.note(area, "Stops for obstacles, yields to people and animals, and ends after "
                + "10 minutes. Stay with the robot: this is not unattended guard duty.");
    }

    private final Ui.Segments target;

    private void chip(LinearLayout row, String label, Runnable r) {
        TextView t = Ui.button(app, label, Ui.SECONDARY);
        t.setTextSize(13);
        Ui.click(t, r);
        Ui.cell(row, t);
    }

    private void toggle() {
        if (app.pilot.running) {
            app.pilot.halt("stopped by you");
            app.refresh();
            return;
        }
        if (simulate) {
            app.pilot.start(MODES[mode], true);
            return;
        }
        if (!robot.connected || robot.latched) {
            app.toast(robot.latched ? "Reset the emergency stop first" : "Connect the robot first");
            return;
        }
        new AlertDialog.Builder(app)
                .setTitle("Let the robot move by itself?")
                .setMessage("This arms the robot. Clear the area, stay close and keep the "
                        + "STOP button at the top within reach.")
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Arm and start", new DialogInterface.OnClickListener() {
                    @Override public void onClick(DialogInterface d, int w) {
                        if (!robot.arm("autopilot")) return;
                        Autonomy.Decision first = app.pilot.start(MODES[mode], false);
                        if (!app.pilot.running) {
                            robot.disarm("autopilot could not start");
                            app.toast("Can't start: " + first.reason);
                        }
                    }
                }).show();
    }

    @Override String title() { return "Autopilot"; }

    @Override void onShow() {
        // The assistant or remote link may have switched target.
        simulate = app.pilot.sim;
        target.select(simulate ? 0 : 1);
    }

    @Override void refresh() {
        say.setText(app.pilot.say);
        why.setText(app.pilot.reason.length() == 0 ? "Idle"
                : app.pilot.state + " · " + app.pilot.reason + " · " + app.pilot.position());
        about.setText(ABOUT[mode]);
        start.setText(app.pilot.running ? "Stop" : "Start " + MODES[mode]
                + String.format(Locale.US, "%s", simulate ? " (simulated)" : ""));
        start.setBackground(Ui.ripple(app, app.pilot.running ? Ui.RED : Ui.ACCENT, 0, 14));
        start.setTextColor(app.pilot.running ? 0xFFFFFFFF : Ui.ON_ACCENT);
        simTools.setVisibility(simulate ? View.VISIBLE : View.GONE);
        map.invalidate();
    }
}

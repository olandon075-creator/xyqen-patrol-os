package com.xyqen.patrol;

import android.app.AlertDialog;
import android.content.DialogInterface;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.Locale;

final class AutoScreen extends Screen {
    private static final String[] MODES = {"free", "explore", "patrol", "perimeter", "follow"};
    private static final String[] ABOUT = {
            "Does its own thing: explores, remembers the area, looks around, "
                    + "stretches, waves and rests.",
            "Wanders between random points in the area.",
            "Walks your route in order. Tap the map to add points.",
            "Keeps watch around the edge of the area.",
            "Stand 1-3 m in front, then walk slowly. Keeps about 2 m back, stops if it loses "
                    + "you. It tracks your shape, not your face."};

    private final ArenaView map;
    private final TextView say, why, start, about;
    private final LinearLayout simTools;
    private final TextView learned;
    private final RelayCard relayCard;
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
                        app.pilot.useMemory(simulate);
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

        Ui.Segments modes = new Ui.Segments(app, new String[]{"Free roam", "Explore", "Patrol", "Perimeter", "Follow"}, 0,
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

        relayCard = new RelayCard(app, body);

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

        LinearLayout memory = Ui.card(body, "What it has learned");
        learned = Ui.note(memory, "");
        Ui.button(memory, "Forget this map", Ui.SECONDARY, new Runnable() {
            @Override public void run() {
                app.pilot.forgetMemory();
                refresh();
            }
        });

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
        AlertDialog.Builder ask = new AlertDialog.Builder(app)
                .setTitle("Let the robot move by itself?")
                .setNegativeButton("Cancel", null);
        if (app.pilot.hasRobotMemory()) {
            ask.setMessage("This arms the robot. Clear the area, stay close and keep STOP "
                    + "within reach.\n\nReuse the saved map only if the robot is on the same "
                    + "spot, facing the same way, as last time.")
                    .setPositiveButton("Same spot, reuse", armAndStart(false))
                    .setNeutralButton("New map", armAndStart(true));
        } else {
            ask.setMessage("This arms the robot. Clear the area, stay close and keep the "
                    + "STOP button at the top within reach.")
                    .setPositiveButton("Arm and start", armAndStart(false));
        }
        ask.show();
    }

    private DialogInterface.OnClickListener armAndStart(final boolean freshMap) {
        return new DialogInterface.OnClickListener() {
            @Override public void onClick(DialogInterface d, int w) {
                app.pilot.useMemory(false);
                if (freshMap) app.pilot.forgetMemory();
                if (!robot.arm("autopilot")) return;
                Autonomy.Decision first = app.pilot.start(MODES[mode], false);
                if (!app.pilot.running) {
                    robot.disarm("autopilot could not start");
                    app.toast("Can't start: " + first.reason);
                }
            }
        };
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
        start.setText(app.pilot.running ? "Stop" : "Start " + (mode == 0 ? "free roam" : MODES[mode])
                + String.format(Locale.US, "%s", simulate ? " (simulated)" : ""));
        start.setBackground(Ui.ripple(app, app.pilot.running ? Ui.RED : Ui.ACCENT, 0, 14));
        start.setTextColor(app.pilot.running ? 0xFFFFFFFF : Ui.ON_ACCENT);
        relayCard.refresh();
        simTools.setVisibility(simulate ? View.VISIBLE : View.GONE);
        int[] g = app.pilot.brain.grid.stats();
        double cell = app.pilot.brain.grid.cellSize();
        learned.setText(String.format(Locale.US,
                "%.0f m² of floor mapped · %d wall or object cells · %d tricky spots\n"
                        + "Saved on this phone, separately for the simulator and the robot.",
                g[2] * cell * cell, g[1], app.pilot.brain.explorer.troubleSpots()));
        map.invalidate();
    }
}

package com.xyqen.patrol;

import android.app.AlertDialog;
import android.content.DialogInterface;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.TextView;

import java.util.Locale;

final class SettingsScreen extends Screen {
    private final TextView relayCode, relayStatus, relayButton;
    private final SeekBar speed, turn;

    SettingsScreen(final MainActivity app) {
        super(app);
        LinearLayout m = Ui.card(body, "Speed limits");
        Ui.Format metres = new Ui.Format() {
            @Override public String format(int v) {
                return String.format(Locale.US, "%.2f m/s", v / 100.0);
            }
        };
        Ui.Format radians = new Ui.Format() {
            @Override public String format(int v) {
                return String.format(Locale.US, "%.2f rad/s", v / 100.0);
            }
        };
        speed = Ui.slider(m, "Walking", 5, 60, (int) Math.round(robot.capV * 100), metres,
                new Ui.Value() {
                    @Override public void on(int v) { robot.setCaps(v / 100.0, robot.capW); }
                });
        turn = Ui.slider(m, "Turning", 10, 80, (int) Math.round(robot.capW * 100), radians,
                new Ui.Value() {
                    @Override public void on(int v) { robot.setCaps(robot.capV, v / 100.0); }
                });
        Ui.note(m, "0.60 m/s and 0.80 rad/s are hard maximums.");

        LinearLayout f = Ui.card(body, "Feedback");
        Ui.toggle(f, "Sounds", robot.prefs.getBoolean("sounds", true), new Ui.Toggle() {
            @Override public void on(boolean on) {
                robot.prefs.edit().putBoolean("sounds", on).apply();
            }
        });
        Ui.toggle(f, "Vibrate on tap", Ui.haptics, new Ui.Toggle() {
            @Override public void on(boolean on) {
                Ui.haptics = on;
                robot.prefs.edit().putBoolean("haptics", on).apply();
            }
        });

        LinearLayout r = Ui.card(body, "Remote assistant link");
        Ui.note(r, "Lets whoever has the code arm, drive and start autopilot over the "
                + "internet through go.xyqen.com. Leave it off unless you need it.");
        relayCode = Ui.add(r, Ui.bold(app, "", 34, Ui.TEXT), 10);
        relayCode.setLetterSpacing(0.2f);
        relayCode.setGravity(android.view.Gravity.CENTER);
        relayStatus = Ui.note(r, "");
        relayButton = Ui.button(r, "", Ui.SECONDARY, new Runnable() {
            @Override public void run() { toggleRelay(); }
        });

        LinearLayout k = Ui.card(body, "Saved data");
        Ui.button(k, "Forget robot and Bluetooth keys", Ui.SECONDARY, new Runnable() {
            @Override public void run() { confirmForget(); }
        });
    }

    private void toggleRelay() {
        if (app.relay.isRunning()) {
            app.relay.stop("Off");
            return;
        }
        new AlertDialog.Builder(app)
                .setTitle("Allow remote control?")
                .setMessage("Anyone you give the code to can arm the robot and make it move "
                        + "while the link is on. Only share it with someone you trust, and "
                        + "only while you are next to the robot.")
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Turn on", new DialogInterface.OnClickListener() {
                    @Override public void onClick(DialogInterface d, int w) { app.relay.start(); }
                }).show();
    }

    private void confirmForget() {
        new AlertDialog.Builder(app)
                .setTitle("Forget saved keys?")
                .setMessage("You will need to enter the robot key again to connect.")
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Forget", new DialogInterface.OnClickListener() {
                    @Override public void onClick(DialogInterface d, int w) {
                        robot.disconnect();
                        app.getSharedPreferences("xyqen-go-secure", MainActivity.MODE_PRIVATE)
                                .edit().clear().apply();
                        app.toast("Keys removed");
                        app.refresh();
                    }
                }).show();
    }

    @Override String title() { return "Settings"; }

    @Override void onShow() {
        speed.setProgress((int) Math.round(robot.capV * 100) - 5);
        turn.setProgress((int) Math.round(robot.capW * 100) - 10);
    }

    @Override void refresh() {
        boolean on = app.relay.isRunning();
        relayCode.setVisibility(on ? android.view.View.VISIBLE : android.view.View.GONE);
        relayCode.setText(app.relay.code);
        relayStatus.setText("Status: " + app.relay.status);
        relayButton.setText(on ? "Turn remote link off" : "Turn remote link on");
    }
}

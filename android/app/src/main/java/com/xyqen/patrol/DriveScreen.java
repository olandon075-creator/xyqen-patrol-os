package com.xyqen.patrol;

import android.app.AlertDialog;
import android.content.DialogInterface;
import android.widget.HorizontalScrollView;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.Locale;

final class DriveScreen extends Screen {
    private final TextView arm, hint;
    private final JoystickView move, turn;
    private final LinearLayout postures;
    private final Ui.Segments speed;
    private double forward, left, yaw;

    DriveScreen(final MainActivity app) {
        super(app);
        body.setPadding(Ui.dp(app, 16), Ui.dp(app, 10), Ui.dp(app, 16), Ui.dp(app, 12));
        arm = Ui.button(app, "", Ui.SECONDARY);
        arm.setTextSize(17);
        Ui.click(arm, new Runnable() {
            @Override public void run() {
                if (robot.armed) robot.disarm("drive screen");
                else robot.arm("drive screen");
                app.refresh();
            }
        });
        Ui.add(body, arm, 0);
        hint = Ui.add(body, Ui.text(app, "", 13, Ui.DIM), 6);
        hint.setGravity(android.view.Gravity.CENTER);

        LinearLayout sticks = Ui.row(app);
        move = new JoystickView(app, "Move", false, new JoystickView.Listener() {
            @Override public void on(double x, double y) {
                forward = y; left = -x;
                robot.setStick(forward, left, yaw);
            }
        });
        turn = new JoystickView(app, "Turn", true, new JoystickView.Listener() {
            @Override public void on(double x, double y) {
                yaw = -x;
                robot.setStick(forward, left, yaw);
            }
        });
        sticks.addView(move, new LinearLayout.LayoutParams(0, Ui.dp(app, 184), 1f));
        sticks.addView(turn, new LinearLayout.LayoutParams(0, Ui.dp(app, 184), 1f));
        Ui.add(body, sticks, 8);

        speed = new Ui.Segments(app, new String[]{"Slow", "Normal", "Fast"}, speedIndex(),
                new Ui.Pick() {
                    @Override public void on(int i) {
                        double v = i == 0 ? 0.2 : i == 1 ? 0.35 : Governor.CAP_V;
                        robot.setCaps(v, i == 0 ? 0.35 : i == 1 ? 0.5 : Governor.CAP_W);
                        app.refresh();
                    }
                });
        Ui.add(body, speed.view, 10);

        postures = Ui.row(app);
        chip("Stand", RobotSession.STAND);
        chip("Sit", RobotSession.SIT);
        chip("Lie down", RobotSession.LIE_DOWN);
        chip("Wave", RobotSession.HELLO);
        chip("Stretch", RobotSession.STRETCH);
        chip("Motors off", RobotSession.DAMP);
        HorizontalScrollView scroll = new HorizontalScrollView(app);
        scroll.setHorizontalScrollBarEnabled(false);
        scroll.addView(postures);
        Ui.add(body, scroll, 10);
    }

    private void chip(final String label, final int sport) {
        TextView t = Ui.button(app, label, Ui.SECONDARY);
        t.setTextSize(14);
        t.setPadding(Ui.dp(app, 18), 0, Ui.dp(app, 18), 0);
        Ui.click(t, new Runnable() {
            @Override public void run() {
                if (sport == RobotSession.DAMP) confirmDamp();
                else robot.posture(sport);
            }
        });
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(Ui.WRAP, Ui.dp(app, 48));
        p.rightMargin = Ui.dp(app, 8);
        postures.addView(t, p);
    }

    private void confirmDamp() {
        new AlertDialog.Builder(app)
                .setTitle("Turn the motors off?")
                .setMessage("The robot goes limp and will drop if it is standing. "
                        + "Lie it down first.")
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Motors off", new DialogInterface.OnClickListener() {
                    @Override public void onClick(DialogInterface d, int w) {
                        robot.posture(RobotSession.DAMP);
                    }
                }).show();
    }

    private int speedIndex() {
        return robot.capV <= 0.25 ? 0 : robot.capV <= 0.45 ? 1 : 2;
    }

    @Override String title() { return "Drive"; }

    @Override void onShow() { speed.select(speedIndex()); }

    @Override void onHide() {
        move.release();
        turn.release();
    }

    @Override void refresh() {
        boolean ready = robot.connected && !robot.latched;
        arm.setText(robot.armed ? "ARMED · tap to disarm" : "Tap to arm");
        arm.setTextColor(robot.armed ? Ui.ON_ACCENT : Ui.TEXT);
        arm.setBackground(Ui.ripple(app, robot.armed ? Ui.AMBER : Ui.RAISED,
                robot.armed ? 0 : Ui.LINE, 14));
        Ui.enable(arm, ready);
        move.setEnabled(robot.canMove());
        turn.setEnabled(robot.canMove());
        if (!robot.canMove()) { move.release(); turn.release(); }
        move.invalidate();
        turn.invalidate();
        for (int i = 0; i < postures.getChildCount(); i++)
            Ui.enable(postures.getChildAt(i), robot.canMove());
        String text = robot.latched ? "Emergency stop is on. Reset it at the top."
                : !robot.connected ? "Connect on the Home tab to drive."
                : !robot.armed ? "Check the area is clear, then arm."
                : String.format(Locale.US, "Up to %.2f m/s · release to stop", robot.capV);
        if (robot.lidarFresh() && robot.nearestM != null)
            text += String.format(Locale.US, " · nearest %.1f m", robot.nearestM);
        hint.setText(text);
    }
}

package com.xyqen.patrol;

import android.view.View;
import android.widget.LinearLayout;
import android.widget.TextView;

/**
 * Prominent Twin Relay card, shared by Home and Autopilot (v4.4).
 * One tap starts the phone relay; the big 6-digit code is what Landon
 * sends Twin so Twin can join and explore. Settings keeps the same card.
 */
final class RelayCard {
    private final MainActivity app;
    private final TextView code, status, button;

    RelayCard(final MainActivity app, LinearLayout parent) {
        this.app = app;
        LinearLayout card = Ui.card(parent, "Twin Relay — let Twin connect");
        Ui.note(card, "Tap Start, then send Twin the 6-digit code. Twin joins through "
                + "your phone, sees video + LiDAR, and can explore when ARMED. "
                + "Stay next to the robot; STOP always works.");
        code = Ui.add(card, Ui.bold(app, "", 40, Ui.GREEN), 10);
        code.setLetterSpacing(0.25f);
        code.setGravity(android.view.Gravity.CENTER);
        status = Ui.note(card, "");
        button = Ui.button(card, "", Ui.PRIMARY, new Runnable() {
            @Override public void run() { app.toggleRelay(); }
        });
        refresh();
    }

    void refresh() {
        boolean on = app.relay.isRunning();
        code.setVisibility(on ? View.VISIBLE : View.GONE);
        code.setText(app.relay.code);
        status.setText(on
                ? "Twin Relay ON · " + app.relay.status + " · send Twin this code"
                : "Twin Relay off · status: " + app.relay.status);
        button.setText(on ? "Stop Twin Relay" : "▶  Start Twin Relay");
        button.setBackground(Ui.ripple(app, on ? Ui.RED : Ui.ACCENT, 0, 14));
        button.setTextColor(on ? 0xFFFFFFFF : Ui.ON_ACCENT);
    }
}

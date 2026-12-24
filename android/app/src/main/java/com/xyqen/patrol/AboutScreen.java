package com.xyqen.patrol;

import android.widget.LinearLayout;

final class AboutScreen extends Screen {
    AboutScreen(MainActivity app) {
        super(app);
        LinearLayout a = Ui.card(body, "XYQEN Go " + MainActivity.VERSION);
        Ui.note(a, "A companion app for the Unitree Go2 Air. Not made or endorsed by Unitree. "
                + "Driving and autopilot have not been proven on a real robot.");
        LinearLayout p = Ui.card(body, "Privacy");
        Ui.note(p, "No analytics, ads or location tracking. The app talks to your robot on "
                + "the local network. It uses the internet only if you fetch a key from "
                + "Unitree or turn on the remote assistant link. Voice input uses your "
                + "phone's speech service.");
        LinearLayout m = Ui.card(body, "Robot model");
        Ui.note(m, "Drag to rotate.");
        m.addView(new Go2View(app), Ui.lp(app, Ui.MATCH, Ui.dp(app, 300), 8));
    }

    @Override String title() { return "About"; }
}

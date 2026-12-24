package com.xyqen.patrol;

import com.xyqen.go.R;
import android.view.Gravity;
import android.widget.LinearLayout;

final class MoreScreen extends Screen {
    MoreScreen(MainActivity app) {
        super(app);
        item(R.drawable.ic_setup, "Setup", "Robot key, address and Wi-Fi", MainActivity.SETUP);
        item(R.drawable.ic_chat, "Assistant", "Type or talk to your robot", MainActivity.ASSISTANT);
        item(R.drawable.ic_settings, "Settings", "Speed, sound, remote link", MainActivity.SETTINGS);
        item(R.drawable.ic_shield, "Safety guide", "First-run checklist and rules", MainActivity.SAFETY);
        item(R.drawable.ic_log, "Activity", "Journal and technical log", MainActivity.LOG);
        item(R.drawable.ic_info, "About", "Version, privacy, 3D model", MainActivity.ABOUT);
    }

    private void item(int icon, String title, String sub, final int screen) {
        LinearLayout r = Ui.row(app);
        r.setBackground(Ui.ripple(app, Ui.SURFACE, Ui.LINE, 16));
        int p = Ui.dp(app, 14);
        r.setPadding(p, p, p, p);
        r.addView(Ui.icon(app, icon, Ui.ACCENT), Ui.dp(app, 26), Ui.dp(app, 26));
        LinearLayout words = Ui.column(app);
        words.setPadding(p, 0, p, 0);
        Ui.add(words, Ui.bold(app, title, 16, Ui.TEXT), 0);
        Ui.add(words, Ui.text(app, sub, 13, Ui.DIM), 0);
        r.addView(words, new LinearLayout.LayoutParams(0, Ui.WRAP, 1f));
        r.addView(Ui.icon(app, R.drawable.ic_next, Ui.DIM), Ui.dp(app, 18), Ui.dp(app, 18));
        r.setGravity(Gravity.CENTER_VERTICAL);
        Ui.click(r, new Runnable() {
            @Override public void run() { app.open(screen); }
        });
        Ui.add(body, r, body.getChildCount() == 0 ? 0 : 10);
    }

    @Override String title() { return "More"; }
}

package com.xyqen.patrol;

import android.graphics.BitmapFactory;
import android.widget.CheckBox;
import android.widget.CompoundButton;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.io.InputStream;

final class SafetyScreen extends Screen {
    private static final String[] STEPS = {
            "Robot stationary on a clear floor, you next to it, official app closed",
            "Key saved and robot address set",
            "Connected, with nothing commanded to move",
            "Camera live and battery reading looks right",
            "LiDAR updating, nearest distance matches a box you place",
            "First drive on Slow with STOP within reach"};
    private static final String[] PAGES = {"safety-zones", "t0-t5", "nonviolence", "anatomy"};
    private int page;
    private final ImageView image;

    SafetyScreen(final MainActivity app) {
        super(app);
        LinearLayout rules = Ui.card(body, "Rules that always apply");
        Ui.note(rules, "• Movement needs a live link and Armed.\n"
                + "• STOP at the top latches until you reset it.\n"
                + "• Speed never exceeds 0.60 m/s.\n"
                + "• The app's stop is not a substitute for keeping clear of the robot.");

        LinearLayout list = Ui.card(body, "First run checklist");
        for (int i = 0; i < STEPS.length; i++) {
            final String key = "check-" + i;
            CheckBox c = new CheckBox(app);
            c.setText(STEPS[i]);
            c.setTextColor(Ui.TEXT);
            c.setTextSize(14);
            c.setMinHeight(Ui.dp(app, 48));
            c.setChecked(robot.prefs.getBoolean(key, false));
            c.setOnCheckedChangeListener(new CompoundButton.OnCheckedChangeListener() {
                @Override public void onCheckedChanged(CompoundButton b, boolean on) {
                    robot.prefs.edit().putBoolean(key, on).apply();
                }
            });
            Ui.add(list, c, 4);
        }

        LinearLayout manual = Ui.card(body, "Field manual");
        image = new ImageView(app);
        image.setAdjustViewBounds(true);
        image.setContentDescription("Field manual page");
        Ui.add(manual, image, 10);
        Ui.button(manual, "Next page", Ui.SECONDARY, new Runnable() {
            @Override public void run() { page = (page + 1) % PAGES.length; load(); }
        });
        load();
    }

    private void load() {
        try {
            InputStream in = app.getAssets().open("manual/" + PAGES[page] + ".jpg");
            image.setImageBitmap(BitmapFactory.decodeStream(in));
            in.close();
        } catch (Exception ignored) { }
    }

    @Override String title() { return "Safety guide"; }
}

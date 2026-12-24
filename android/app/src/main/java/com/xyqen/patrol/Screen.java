package com.xyqen.patrol;

import android.widget.LinearLayout;
import android.widget.ScrollView;

/** One page of the app. Built once; refreshed while visible. */
abstract class Screen {
    final MainActivity app;
    final RobotSession robot;
    final ScrollView view;
    final LinearLayout body;

    Screen(MainActivity app) {
        this.app = app;
        robot = app.robot;
        view = new ScrollView(app);
        view.setFillViewport(true);
        body = Ui.column(app);
        int p = Ui.dp(app, 16);
        body.setPadding(p, Ui.dp(app, 12), p, p);
        view.addView(body);
    }

    abstract String title();
    void refresh() { }
    void onShow() { }
    void onHide() { }
}

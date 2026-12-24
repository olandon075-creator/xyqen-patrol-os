package com.xyqen.patrol;

import android.content.Intent;
import android.graphics.Typeface;
import android.widget.LinearLayout;
import android.widget.TextView;

final class LogScreen extends Screen {
    private final TextView text;
    private boolean technical;

    LogScreen(final MainActivity app) {
        super(app);
        Ui.Segments tabs = new Ui.Segments(app, new String[]{"Journal", "Technical log"}, 0,
                new Ui.Pick() {
                    @Override public void on(int i) { technical = i == 1; refresh(); }
                });
        Ui.add(body, tabs.view, 0);
        LinearLayout buttons = Ui.row(app);
        TextView share = Ui.button(app, "Share", Ui.SECONDARY);
        Ui.click(share, new Runnable() {
            @Override public void run() {
                Intent i = new Intent(Intent.ACTION_SEND);
                i.setType("text/plain");
                i.putExtra(Intent.EXTRA_TEXT, content());
                app.startActivity(Intent.createChooser(i, "Share"));
            }
        });
        TextView clear = Ui.button(app, "Clear", Ui.SECONDARY);
        Ui.click(clear, new Runnable() {
            @Override public void run() {
                if (technical) robot.log.setLength(0);
                else robot.prefs.edit().remove("twin-journal").apply();
                refresh();
            }
        });
        Ui.cell(buttons, share);
        Ui.cell(buttons, clear);
        Ui.add(body, buttons, 10);
        LinearLayout card = Ui.card(body);
        text = Ui.add(card, Ui.text(app, "", 12, Ui.DIM), 0);
        text.setTextIsSelectable(true);
    }

    private String content() {
        return technical ? robot.log.toString() : robot.prefs.getString("twin-journal", "");
    }

    @Override String title() { return "Activity"; }

    @Override void refresh() {
        String s = content();
        text.setTypeface(technical ? Typeface.MONOSPACE : Typeface.DEFAULT);
        String next = s.length() == 0 ? "Nothing here yet." : s;
        if (!next.contentEquals(text.getText())) text.setText(next);
    }
}

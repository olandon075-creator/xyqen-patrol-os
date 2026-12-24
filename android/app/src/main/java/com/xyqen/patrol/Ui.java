package com.xyqen.patrol;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.text.InputType;
import android.view.Gravity;
import android.view.HapticFeedbackConstants;
import android.view.View;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.Switch;
import android.widget.TextView;

/** Design system: one palette, one type scale, a few components. */
final class Ui {
    static final int BG = 0xFF090B0F, SURFACE = 0xFF12161D, RAISED = 0xFF1B212B,
            LINE = 0xFF252D39, TEXT = 0xFFF2F4F8, DIM = 0xFF9AA5B5,
            ACCENT = 0xFF5B8CFF, GREEN = 0xFF3DD68C, AMBER = 0xFFFFB224,
            RED = 0xFFE5484D, CYAN = 0xFF4CC9F0, ON_ACCENT = 0xFF06101F;
    static final int MATCH = -1, WRAP = -2;
    static final int PRIMARY = 0, SECONDARY = 1, DANGER = 2, GHOST = 3;
    static boolean haptics = true;

    private Ui() { }

    static int dp(Context c, float v) {
        return Math.round(v * c.getResources().getDisplayMetrics().density);
    }

    static GradientDrawable shape(Context c, int fill, int stroke, float radius) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(fill);
        g.setCornerRadius(dp(c, radius));
        if (stroke != 0) g.setStroke(Math.max(1, dp(c, 1)), stroke);
        return g;
    }

    static Drawable ripple(Context c, int fill, int stroke, float radius) {
        return new RippleDrawable(ColorStateList.valueOf(0x33FFFFFF),
                shape(c, fill, stroke, radius), shape(c, 0xFFFFFFFF, 0, radius));
    }

    static <T extends View> T click(final T v, final Runnable r) {
        v.setClickable(true);
        v.setFocusable(true);
        v.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View x) {
                if (haptics) x.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP);
                r.run();
            }
        });
        return v;
    }

    static TextView text(Context c, CharSequence s, float sp, int color) {
        TextView t = new TextView(c);
        t.setText(s);
        t.setTextSize(sp);
        t.setTextColor(color);
        t.setLineSpacing(0, 1.18f);
        return t;
    }

    static TextView bold(Context c, CharSequence s, float sp, int color) {
        TextView t = text(c, s, sp, color);
        t.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        return t;
    }

    static LinearLayout column(Context c) {
        LinearLayout l = new LinearLayout(c);
        l.setOrientation(LinearLayout.VERTICAL);
        return l;
    }

    static LinearLayout row(Context c) {
        LinearLayout l = new LinearLayout(c);
        l.setOrientation(LinearLayout.HORIZONTAL);
        l.setGravity(Gravity.CENTER_VERTICAL);
        return l;
    }

    static LinearLayout.LayoutParams lp(Context c, int w, int h, int top) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(w, h);
        p.topMargin = dp(c, top);
        return p;
    }

    /** Adds v full width below the previous child. */
    static <T extends View> T add(LinearLayout parent, T v, int topDp) {
        parent.addView(v, lp(parent.getContext(), MATCH, WRAP, topDp));
        return v;
    }

    /** Adds v to a row, sharing width equally, with a gap after the first. */
    static <T extends View> T cell(LinearLayout row, T v) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0, WRAP, 1f);
        if (row.getChildCount() > 0) p.leftMargin = dp(row.getContext(), 8);
        row.addView(v, p);
        return v;
    }

    static LinearLayout card(LinearLayout parent) {
        Context c = parent.getContext();
        LinearLayout l = column(c);
        l.setBackground(shape(c, SURFACE, LINE, 20));
        int p = dp(c, 16);
        l.setPadding(p, p, p, p);
        add(parent, l, parent.getChildCount() == 0 ? 0 : 12);
        return l;
    }

    static LinearLayout card(LinearLayout parent, String title) {
        LinearLayout l = card(parent);
        add(l, bold(parent.getContext(), title, 16, TEXT), 0);
        return l;
    }

    static TextView note(LinearLayout parent, CharSequence s) {
        return add(parent, text(parent.getContext(), s, 13, DIM), 6);
    }

    static TextView button(Context c, String label, int style) {
        TextView t = bold(c, label, 15, style == PRIMARY ? ON_ACCENT
                : style == DANGER ? 0xFFFFFFFF : style == GHOST ? ACCENT : TEXT);
        t.setGravity(Gravity.CENTER);
        t.setMinHeight(dp(c, 50));
        t.setPadding(dp(c, 12), dp(c, 8), dp(c, 12), dp(c, 8));
        t.setBackground(ripple(c, style == PRIMARY ? ACCENT : style == DANGER ? RED
                : style == GHOST ? 0 : RAISED, style == SECONDARY ? LINE : 0, 14));
        t.setClickable(true);
        t.setFocusable(true);
        return t;
    }

    static TextView button(LinearLayout parent, String label, int style, Runnable r) {
        TextView t = button(parent.getContext(), label, style);
        click(t, r);
        return add(parent, t, 10);
    }

    static void enable(View v, boolean on) {
        v.setEnabled(on);
        v.setAlpha(on ? 1f : 0.4f);
    }

    static ImageView icon(Context c, int res, int tint) {
        ImageView i = new ImageView(c);
        i.setImageResource(res);
        i.setImageTintList(ColorStateList.valueOf(tint));
        return i;
    }

    static EditText field(Context c, String hint, boolean secret) {
        EditText e = new EditText(c);
        e.setHint(hint);
        e.setContentDescription(hint);
        e.setTextColor(TEXT);
        e.setHintTextColor(DIM);
        e.setTextSize(15);
        e.setMinHeight(dp(c, 50));
        e.setSingleLine(true);
        e.setBackground(shape(c, RAISED, LINE, 14));
        e.setPadding(dp(c, 14), dp(c, 10), dp(c, 14), dp(c, 10));
        e.setInputType(InputType.TYPE_CLASS_TEXT | (secret
                ? InputType.TYPE_TEXT_VARIATION_PASSWORD
                : InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS));
        return e;
    }

    interface Pick { void on(int index); }
    interface Value { void on(int value); }

    /** Segmented control: exactly one option highlighted. */
    static final class Segments {
        final LinearLayout view;
        private final TextView[] items;

        Segments(Context c, String[] labels, int selected, final Pick pick) {
            view = row(c);
            view.setBackground(shape(c, RAISED, LINE, 14));
            int p = dp(c, 4);
            view.setPadding(p, p, p, p);
            items = new TextView[labels.length];
            for (int i = 0; i < labels.length; i++) {
                final int k = i;
                items[i] = bold(c, labels[i], 13, DIM);
                items[i].setGravity(Gravity.CENTER);
                items[i].setMinHeight(dp(c, 40));
                click(items[i], new Runnable() {
                    @Override public void run() { select(k); pick.on(k); }
                });
                view.addView(items[i], new LinearLayout.LayoutParams(0, WRAP, 1f));
            }
            select(selected);
        }

        void select(int index) {
            for (int i = 0; i < items.length; i++) {
                boolean on = i == index;
                items[i].setSelected(on);
                items[i].setTextColor(on ? ON_ACCENT : DIM);
                items[i].setBackground(shape(view.getContext(), on ? ACCENT : 0, 0, 11));
            }
        }
    }

    /** Labelled slider; value is reported in the slider's own integer units. */
    static SeekBar slider(LinearLayout parent, String label, int min, int max,
                          int value, final Format f, final Value changed) {
        Context c = parent.getContext();
        LinearLayout head = row(c);
        head.addView(text(c, label, 14, TEXT), new LinearLayout.LayoutParams(0, WRAP, 1f));
        final TextView v = bold(c, f.format(value), 14, ACCENT);
        head.addView(v);
        add(parent, head, 12);
        SeekBar s = new SeekBar(c);
        final int lo = min;
        s.setMax(max - min);
        s.setProgress(Math.max(0, Math.min(max - min, value - min)));
        s.setContentDescription(label);
        s.setProgressTintList(ColorStateList.valueOf(ACCENT));
        s.setThumbTintList(ColorStateList.valueOf(ACCENT));
        s.setMinimumHeight(dp(c, 40));
        s.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override public void onProgressChanged(SeekBar sb, int p, boolean user) {
                v.setText(f.format(lo + p));
                if (user) changed.on(lo + p);
            }
            @Override public void onStartTrackingTouch(SeekBar sb) { }
            @Override public void onStopTrackingTouch(SeekBar sb) { }
        });
        add(parent, s, 2);
        return s;
    }

    interface Format { String format(int v); }

    interface Toggle { void on(boolean checked); }

    static Switch toggle(LinearLayout parent, String label, boolean checked,
                         final Toggle t) {
        Context c = parent.getContext();
        Switch s = new Switch(c);
        s.setText(label);
        s.setTextColor(TEXT);
        s.setTextSize(14);
        s.setMinHeight(dp(c, 48));
        s.setChecked(checked);
        s.setOnCheckedChangeListener(new android.widget.CompoundButton.OnCheckedChangeListener() {
            @Override public void onCheckedChanged(android.widget.CompoundButton b, boolean on) {
                t.on(on);
            }
        });
        add(parent, s, 8);
        return s;
    }

    /** Small "value over label" tile. Returns the value view. */
    static TextView stat(LinearLayout row, String label) {
        Context c = row.getContext();
        LinearLayout t = column(c);
        t.setBackground(shape(c, RAISED, 0, 14));
        t.setPadding(dp(c, 12), dp(c, 10), dp(c, 12), dp(c, 10));
        TextView v = bold(c, "—", 18, TEXT);
        add(t, v, 0);
        add(t, text(c, label, 11, DIM), 0);
        cell(row, t);
        return v;
    }
}

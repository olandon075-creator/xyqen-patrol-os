package com.xyqen.patrol;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.view.MotionEvent;
import android.view.View;

/** Thumb stick. Reports x (right +) and y (up +) in -1..1; zero on release. */
final class JoystickView extends View {
    interface Listener { void on(double x, double y); }

    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final String label;
    private final boolean horizontalOnly;
    private final Listener listener;
    private float kx, ky;
    private boolean held;

    JoystickView(Context c, String label, boolean horizontalOnly, Listener l) {
        super(c);
        this.label = label;
        this.horizontalOnly = horizontalOnly;
        listener = l;
        setContentDescription(label + " joystick");
    }

    private float radius() {
        return Math.min(getWidth(), getHeight() - Ui.dp(getContext(), 22)) / 2f
                - Ui.dp(getContext(), 4);
    }

    @Override protected void onDraw(Canvas c) {
        float r = radius(), cx = getWidth() / 2f, cy = r + Ui.dp(getContext(), 4);
        float knob = r * 0.38f, travel = r - knob;
        paint.setStyle(Paint.Style.FILL);
        paint.setColor(Ui.SURFACE);
        c.drawCircle(cx, cy, r, paint);
        paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeWidth(Ui.dp(getContext(), 1.5f));
        paint.setColor(held ? Ui.ACCENT : Ui.LINE);
        c.drawCircle(cx, cy, r, paint);
        paint.setColor(Ui.DIM);
        paint.setStrokeWidth(Ui.dp(getContext(), 2));
        float a = Ui.dp(getContext(), 6), e = r - Ui.dp(getContext(), 12);
        chevron(c, cx - e, cy, a, 0, -1, 0);
        chevron(c, cx + e, cy, a, 0, 1, 0);
        if (!horizontalOnly) {
            chevron(c, cx, cy - e, a, 1, 0, -1);
            chevron(c, cx, cy + e, a, 1, 0, 1);
        }
        paint.setStyle(Paint.Style.FILL);
        paint.setColor(isEnabled() ? Ui.ACCENT : Ui.RAISED);
        c.drawCircle(cx + kx * travel, cy - ky * travel, knob, paint);
        paint.setColor(Ui.DIM);
        paint.setTextSize(Ui.dp(getContext(), 12));
        paint.setTextAlign(Paint.Align.CENTER);
        c.drawText(label, cx, getHeight() - Ui.dp(getContext(), 4), paint);
    }

    private void chevron(Canvas c, float x, float y, float a, int vertical, int dx, int dy) {
        float tx = x + dx * a / 2, ty = y + dy * a / 2;
        if (vertical == 1) {
            c.drawLine(x - a, ty - dy * a, tx - dx * a / 2, ty, paint);
            c.drawLine(x + a, ty - dy * a, tx - dx * a / 2, ty, paint);
        } else {
            c.drawLine(tx - dx * a, y - a, tx, y, paint);
            c.drawLine(tx - dx * a, y + a, tx, y, paint);
        }
    }

    void release() {
        boolean was = held;
        held = false;
        kx = ky = 0;
        invalidate();
        if (was) listener.on(0, 0);
    }

    @Override public boolean onTouchEvent(MotionEvent e) {
        if (!isEnabled()) return false;
        int action = e.getActionMasked();
        if (action == MotionEvent.ACTION_UP || action == MotionEvent.ACTION_CANCEL) {
            release();
            return true;
        }
        if (action == MotionEvent.ACTION_DOWN) {
            held = true;
            getParent().requestDisallowInterceptTouchEvent(true);
        }
        if (!held) return true;
        float r = radius(), travel = r * 0.62f;
        float dx = (e.getX() - getWidth() / 2f) / travel;
        float dy = horizontalOnly ? 0 : (r + Ui.dp(getContext(), 4) - e.getY()) / travel;
        float len = (float) Math.hypot(dx, dy);
        if (len > 1) { dx /= len; dy /= len; }
        kx = dx;
        ky = dy;
        invalidate();
        // Dead zone so a resting thumb does not creep.
        listener.on(Math.abs(kx) < 0.12f ? 0 : kx, Math.abs(ky) < 0.12f ? 0 : ky);
        return true;
    }
}

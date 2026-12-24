package com.xyqen.patrol;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.DashPathEffect;
import android.graphics.Paint;
import android.graphics.Path;
import android.view.GestureDetector;
import android.view.MotionEvent;
import android.view.View;

/** Top-down map of the autonomy run. Tap to drop route points. */
final class ArenaView extends View {
    private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final AutoPilot pilot;
    private final Runnable routeChanged;
    private final GestureDetector taps;

    ArenaView(Context c, AutoPilot pilot, Runnable routeChanged) {
        super(c);
        this.pilot = pilot;
        this.routeChanged = routeChanged;
        setBackground(Ui.shape(c, 0xFF0C1015, Ui.LINE, 16));
        setClickable(true);
        setContentDescription("Map of the area. Tap inside the circle to add a route point.");
        taps = new GestureDetector(c, new GestureDetector.SimpleOnGestureListener() {
            @Override public boolean onDown(MotionEvent e) { return true; }
            @Override public boolean onSingleTapUp(MotionEvent e) {
                addPoint(e.getX(), e.getY());
                return true;
            }
        });
    }

    private float scale() {
        return (float) (Math.min(getWidth(), getHeight()) / 2.0 / (pilot.geoR + 0.6));
    }

    // Robot frame: x forward is drawn up, y left is drawn left.
    private float sx(double y) { return getWidth() / 2f - (float) y * scale(); }
    private float sy(double x) { return getHeight() / 2f - (float) x * scale(); }

    private void addPoint(float px, float py) {
        if (pilot.running) return;
        double x = (getHeight() / 2f - py) / scale(), y = (getWidth() / 2f - px) / scale();
        if (Math.hypot(x, y) > pilot.geoR - 0.5 || pilot.route.size() >= 12) return;
        pilot.route.add(new double[]{x, y});
        invalidate();
        routeChanged.run();
    }

    @Override public boolean onTouchEvent(MotionEvent e) {
        return taps.onTouchEvent(e);
    }

    @Override protected void onDraw(Canvas c) {
        float s = scale(), dp = Ui.dp(getContext(), 1);
        p.setPathEffect(null);
        p.setStyle(Paint.Style.STROKE);
        p.setStrokeWidth(1);
        p.setColor(0xFF1A212C);
        int n = (int) Math.ceil(pilot.geoR) + 1;
        for (int i = -n; i <= n; i++) {
            c.drawLine(sx(i), 0, sx(i), getHeight(), p);
            c.drawLine(0, sy(i), getWidth(), sy(i), p);
        }
        p.setStrokeWidth(2 * dp);
        p.setColor(Ui.AMBER);
        p.setPathEffect(new DashPathEffect(new float[]{8 * dp, 6 * dp}, 0));
        c.drawCircle(sx(0), sy(0), (float) pilot.geoR * s, p);
        p.setPathEffect(null);

        p.setStyle(Paint.Style.FILL);
        float half = (float) pilot.brain.grid.cellSize() / 2 * s;
        for (double[] cell : pilot.brain.grid.snapshot()) {
            if (Math.abs(cell[2]) < 0.6) continue;
            p.setColor(cell[2] > 0 ? 0xCC8A99AD : 0x224CC9F0);
            float cx = sx(cell[1]), cy = sy(cell[0]);
            c.drawRect(cx - half, cy - half, cx + half, cy + half, p);
        }
        java.util.List<double[]> plan = pilot.brain.explorer.path();
        if (pilot.running && !plan.isEmpty()) {
            double[] goal = plan.get(plan.size() - 1);
            p.setStyle(Paint.Style.STROKE);
            p.setStrokeWidth(2 * dp);
            p.setColor(Ui.GREEN);
            c.drawCircle(sx(goal[1]), sy(goal[0]), 8 * dp, p);
        }
        if (pilot.sim) {
            p.setStyle(Paint.Style.FILL);
            p.setColor(0xFF39424F);
            for (double[] o : AutoPilot.OBSTACLES)
                c.drawCircle(sx(o[1]), sy(o[0]), (float) o[2] * s, p);
        }
        if (!pilot.route.isEmpty()) {
            p.setStyle(Paint.Style.STROKE);
            p.setColor(Ui.ACCENT);
            p.setStrokeWidth(1.5f * dp);
            Path path = new Path();
            for (int i = 0; i <= pilot.route.size(); i++) {
                double[] q = pilot.route.get(i % pilot.route.size());
                if (i == 0) path.moveTo(sx(q[1]), sy(q[0]));
                else path.lineTo(sx(q[1]), sy(q[0]));
            }
            c.drawPath(path, p);
            p.setStyle(Paint.Style.FILL);
            p.setTextSize(11 * dp);
            p.setTextAlign(Paint.Align.CENTER);
            for (int i = 0; i < pilot.route.size(); i++) {
                double[] q = pilot.route.get(i);
                p.setColor(Ui.ACCENT);
                c.drawCircle(sx(q[1]), sy(q[0]), 10 * dp, p);
                p.setColor(Ui.ON_ACCENT);
                c.drawText(String.valueOf(i + 1), sx(q[1]), sy(q[0]) + 4 * dp, p);
            }
        }
        p.setStyle(Paint.Style.STROKE);
        p.setColor(0x884CC9F0);
        p.setStrokeWidth(2 * dp);
        for (int i = 1; i < pilot.trail.size(); i++) {
            double[] a = pilot.trail.get(i - 1), b = pilot.trail.get(i);
            c.drawLine(sx(a[1]), sy(a[0]), sx(b[1]), sy(b[0]), p);
        }
        p.setStyle(Paint.Style.FILL);
        p.setTextSize(11 * dp);
        p.setTextAlign(Paint.Align.CENTER);
        marker(c, pilot.person, Ui.RED, "person");
        marker(c, pilot.animal, Ui.AMBER, "animal");

        c.save();
        c.translate(sx(pilot.y), sy(pilot.x));
        c.rotate((float) -Math.toDegrees(pilot.heading));
        p.setColor(Ui.GREEN);
        Path arrow = new Path();
        arrow.moveTo(0, -13 * dp);
        arrow.lineTo(9 * dp, 10 * dp);
        arrow.lineTo(0, 5 * dp);
        arrow.lineTo(-9 * dp, 10 * dp);
        arrow.close();
        c.drawPath(arrow, p);
        c.restore();

        p.setColor(Ui.DIM);
        p.setTextAlign(Paint.Align.LEFT);
        c.drawText((pilot.sim ? "SIMULATED" : "ROBOT · position from robot") + " · grid 1 m",
                10 * dp, 18 * dp, p);
    }

    private void marker(Canvas c, double[] at, int colour, String label) {
        if (at == null || !pilot.sim) return;
        p.setColor(colour);
        c.drawCircle(sx(at[1]), sy(at[0]), Ui.dp(getContext(), 8), p);
        c.drawText(label, sx(at[1]), sy(at[0]) - Ui.dp(getContext(), 12), p);
    }
}

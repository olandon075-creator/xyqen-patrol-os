package com.xyqen.patrol;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.view.MotionEvent;
import android.view.View;

import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;

/** Point cloud viewer: follow camera, robot eye, orbit and top-down. */
final class LidarView extends View {
    static final int FOLLOW = 0, POV = 1, ORBIT = 2, TOP = 3;

    private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
    private LidarMap.Frame frame, cachedFrame;
    private List<LidarMap.Point> cached;
    private boolean live, stale;
    private int mode = FOLLOW;
    private double yaw = -0.6, pitch = 0.95, zoom = 1, lookYaw, lookPitch;
    private float lastX, lastY, lastSpan;

    LidarView(Context c) {
        super(c);
        setBackground(Ui.shape(c, 0xFF000000, Ui.LINE, 16));
        setClipToOutline(true);
        setContentDescription("LiDAR point cloud. Drag to look around, pinch to zoom.");
    }

    void setFrame(LidarMap.Frame f, boolean isLive, boolean isStale) {
        frame = f;
        live = isLive;
        stale = isStale;
        invalidate();
    }

    void setMode(int m) {
        mode = m;
        lookYaw = lookPitch = 0;
        if (m == ORBIT) { pitch = 0.95; yaw = -0.6; }
        if (m == TOP) { pitch = Math.PI / 2; yaw = 0; }
        invalidate();
    }

    private List<LidarMap.Point> points() {
        if (frame == null) return new ArrayList<LidarMap.Point>();
        if (frame != cachedFrame) {
            cached = LidarMap.voxelDownsample(LidarMap.sanitize(frame.points, 30.0), 0.07);
            cachedFrame = frame;
        }
        return cached;
    }

    private static int colour(double t) {
        // near = warm, far = cool
        float hue = (float) (10 + 200 * Math.max(0, Math.min(1, t)));
        return Color.HSVToColor(new float[]{hue, 0.75f, 1f});
    }

    @Override protected void onDraw(Canvas c) {
        float w = getWidth(), h = getHeight();
        p.setStyle(Paint.Style.FILL);
        if (mode == FOLLOW || mode == POV) drawPerspective(c, w, h);
        else drawOrbit(c, w, h);
        p.setStyle(Paint.Style.FILL);
        p.setTextSize(Ui.dp(getContext(), 12));
        p.setColor(live && !stale ? Ui.GREEN : Ui.AMBER);
        String tag = frame == null ? "WAITING FOR DATA" : !live ? "DEMO DATA · not from the robot"
                : stale ? "STALE · do not trust" : "● LIVE";
        c.drawText(tag, Ui.dp(getContext(), 12), Ui.dp(getContext(), 22), p);
        p.setColor(Ui.DIM);
        p.setTextSize(Ui.dp(getContext(), 11));
        c.drawText("Drag to look · pinch to zoom", Ui.dp(getContext(), 12),
                h - Ui.dp(getContext(), 10), p);
    }

    private void drawPerspective(Canvas c, float w, float h) {
        double camX = mode == POV ? 0 : -1.7, camZ = mode == POV ? 0.45 : 1.15;
        double focal = (w / 2.0) / Math.tan(Math.toRadians(95) / 2) * zoom;
        double horizon = h * (mode == POV ? 0.5 : 0.42) + lookPitch * focal;
        double cy = Math.cos(-lookYaw), sy = Math.sin(-lookYaw);
        List<double[]> scr = new ArrayList<double[]>();
        for (LidarMap.Point pt : points()) {
            double dx = pt.x - camX, dy = pt.y, dz = pt.z - camZ;
            double fwd = dx * cy - dy * sy, left = dx * sy + dy * cy;
            if (fwd < 0.12) continue;
            double x = w / 2 - left / fwd * focal, y = horizon - dz / fwd * focal;
            if (x < -8 || x > w + 8 || y < -8 || y > h + 8) continue;
            scr.add(new double[]{x, y, fwd});
        }
        Collections.sort(scr, new Comparator<double[]>() {
            @Override public int compare(double[] a, double[] b) {
                return Double.compare(b[2], a[2]);
            }
        });
        for (double[] q : scr) {
            p.setColor(colour(q[2] / 6.0));
            p.setAlpha(stale ? 90 : 255);
            float r = (float) Math.max(1.2, Math.min(8, 6 / q[2])) * Ui.dp(getContext(), 0.8f);
            c.drawCircle((float) q[0], (float) q[1], r, p);
        }
        p.setAlpha(255);
    }

    private void drawOrbit(Canvas c, float w, float h) {
        double scale = Math.min(w, h) / 10.0 * zoom;
        p.setColor(Ui.LINE);
        p.setStrokeWidth(1);
        for (int i = -4; i <= 4; i++) {
            line(c, i, -4, i, 4, w, h, scale);
            line(c, -4, i, 4, i, w, h, scale);
        }
        for (LidarMap.Point pt : LidarMap.sortedForDraw(points(), yaw, pitch)) {
            double[] v = LidarMap.project(pt, yaw, pitch);
            p.setColor(colour(Math.hypot(pt.x, pt.y) / 6.0));
            p.setAlpha(stale ? 90 : 255);
            c.drawCircle((float) (w / 2 + v[0] * scale), (float) (h / 2 - v[1] * scale),
                    Ui.dp(getContext(), 1.5f), p);
        }
        p.setAlpha(255);
        p.setColor(Ui.GREEN);
        p.setStrokeWidth(Ui.dp(getContext(), 3));
        line(c, 0, 0, 0.6, 0, w, h, scale);
        double[] o = LidarMap.project(new LidarMap.Point(0, 0, 0), yaw, pitch);
        c.drawCircle((float) (w / 2 + o[0] * scale), (float) (h / 2 - o[1] * scale),
                Ui.dp(getContext(), 6), p);
    }

    private void line(Canvas c, double x1, double y1, double x2, double y2,
                      float w, float h, double scale) {
        double[] a = LidarMap.project(new LidarMap.Point(x1, y1, 0), yaw, pitch);
        double[] b = LidarMap.project(new LidarMap.Point(x2, y2, 0), yaw, pitch);
        c.drawLine((float) (w / 2 + a[0] * scale), (float) (h / 2 - a[1] * scale),
                (float) (w / 2 + b[0] * scale), (float) (h / 2 - b[1] * scale), p);
    }

    @Override public boolean onTouchEvent(MotionEvent e) {
        getParent().requestDisallowInterceptTouchEvent(true);
        if (e.getPointerCount() >= 2) {
            float span = (float) Math.hypot(e.getX(0) - e.getX(1), e.getY(0) - e.getY(1));
            if (e.getActionMasked() == MotionEvent.ACTION_MOVE && lastSpan > 0)
                zoom = LidarMap.clampZoom(zoom * span / lastSpan);
            lastSpan = span;
            lastX = -1;
            invalidate();
            return true;
        }
        if (e.getActionMasked() == MotionEvent.ACTION_DOWN) {
            lastSpan = 0;
        } else if (e.getActionMasked() == MotionEvent.ACTION_MOVE && lastX >= 0) {
            float dx = e.getX() - lastX, dy = e.getY() - lastY;
            if (mode == FOLLOW || mode == POV) {
                lookYaw = Math.max(-1.2, Math.min(1.2, lookYaw - dx * 0.005));
                lookPitch = Math.max(-0.5, Math.min(0.5, lookPitch + dy * 0.002));
            } else {
                yaw += dx * 0.008;
                pitch = LidarMap.clampPitch(pitch + dy * 0.005);
            }
            invalidate();
        }
        lastX = e.getX();
        lastY = e.getY();
        return true;
    }
}

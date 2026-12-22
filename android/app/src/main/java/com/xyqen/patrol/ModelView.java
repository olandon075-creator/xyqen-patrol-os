package com.xyqen.patrol;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.view.MotionEvent;
import android.view.View;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.util.ArrayList;
import java.util.List;

/** Rotating wireframe viewer for bundled models/go2.obj (original). */
public class ModelView extends View {
    private final List<float[]> verts = new ArrayList<>();
    private final List<int[]> faces = new ArrayList<>();
    private float yaw = -0.6f, pitch = 0.5f, lastX, lastY;
    private final Paint edge = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint dot = new Paint(Paint.ANTI_ALIAS_FLAG);

    public ModelView(Context c) {
        super(c);
        edge.setColor(0xFFFFB300); edge.setStrokeWidth(2f);
        dot.setColor(0xFF7DD3FC);
        try (BufferedReader r = new BufferedReader(new InputStreamReader(
                c.getAssets().open("models/go2.obj")))) {
            String line;
            while ((line = r.readLine()) != null) {
                String[] p = line.trim().split("\\s+");
                if (p.length == 4 && p[0].equals("v"))
                    verts.add(new float[]{Float.parseFloat(p[1]),
                            Float.parseFloat(p[2]), Float.parseFloat(p[3])});
                else if (p.length >= 4 && p[0].equals("f")) {
                    int[] f = new int[p.length - 1];
                    for (int i = 1; i < p.length; i++)
                        f[i - 1] = Integer.parseInt(p[i].split("/")[0]) - 1;
                    faces.add(f);
                }
            }
        } catch (Exception ignored) { }
        setContentDescription("3D robot model, drag to rotate");
    }

    public int vertexCount() { return verts.size(); }

    @Override public boolean onTouchEvent(MotionEvent e) {
        if (e.getAction() == MotionEvent.ACTION_DOWN) {
            lastX = e.getX(); lastY = e.getY();
        } else if (e.getAction() == MotionEvent.ACTION_MOVE) {
            yaw += (e.getX() - lastX) * 0.01f;
            pitch += (e.getY() - lastY) * 0.01f;
            pitch = Math.max(-1.2f, Math.min(1.2f, pitch));
            lastX = e.getX(); lastY = e.getY(); invalidate();
        }
        return true;
    }

    @Override protected void onDraw(Canvas cv) {
        cv.drawColor(Color.BLACK);
        float cx = getWidth() / 2f, cy = getHeight() / 2f;
        float scale = Math.min(getWidth(), getHeight()) * 0.85f;
        float cyaw = (float) Math.cos(yaw), syaw = (float) Math.sin(yaw);
        float cp = (float) Math.cos(pitch), sp = (float) Math.sin(pitch);
        float[][] proj = new float[verts.size()][2];
        for (int i = 0; i < verts.size(); i++) {
            float[] v = verts.get(i);
            float x = v[0] * cyaw - v[2] * syaw;
            float z = v[0] * syaw + v[2] * cyaw;
            float y = v[1] * cp - z * sp;
            proj[i][0] = cx + x * scale;
            proj[i][1] = cy - (y - 0.35f) * scale;
        }
        for (int[] f : faces)
            for (int i = 0; i < f.length; i++) {
                int a = f[i], b = f[(i + 1) % f.length];
                if (a < proj.length && b < proj.length)
                    cv.drawLine(proj[a][0], proj[a][1], proj[b][0], proj[b][1], edge);
            }
        for (float[] p : proj) cv.drawCircle(p[0], p[1], 2.5f, dot);
    }
}

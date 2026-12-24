package com.xyqen.patrol;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RadialGradient;
import android.graphics.RectF;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.view.GestureDetector;
import android.view.MotionEvent;
import android.view.View;

import java.util.Arrays;
import java.util.Comparator;

/**
 * Interactive 3D articulated Unitree Go2 renderer (pure Android Canvas,
 * zero external libraries, zero heavy per-frame allocations).
 *
 * Models authentic Go2 proportions & signature silhouette:
 *  - Matte pearl-white chamfered carapace + dark carbon spine & belly pan
 *  - Iconic protruding chin-mounted 4D LiDAR L1/L2 hemispherical glass dome
 *    with sweeping laser scan ring & recessed binocular front visor/headlamp
 *  - 4 anodized hip actuator drums with brushed aluminum rings
 *  - 4 articulated 2-bone IK legs (thigh fairing, knee drum, tapered carbon
 *    calf strut, rubber ball paws) in true Go2 reverse-knee stance
 *  - Rear battery pack with live SOC-colored LED strip & grab rail
 *  - Lifecycle-aware animation loop (pauses when hidden/backgrounded)
 */
public class Go2View extends View {

    public enum Pose { STAND, SIT, DAMP, TROT, ESTOP }

    private static final float HERO_YAW = 0.62f;   // 3/4 front-right view
    private static final float HERO_PITCH = 0.24f;

    // Go2 real-world proportions (meters)
    private static final float HIP_X = 0.193f;
    private static final float HIP_Y = 0.056f;
    private static final float HIP_ABDUCT = 0.088f;
    private static final float THIGH_LEN = 0.213f;
    private static final float CALF_LEN = 0.213f;

    private static final float MAX_FACES = 240;

    private float yaw = HERO_YAW;
    private float pitch = HERO_PITCH;
    private float targetYaw = HERO_YAW;
    private float targetPitch = HERO_PITCH;
    private float lastX, lastY;
    private boolean dragging;

    private Pose pose = Pose.STAND;
    private float batteryPct = 82f;
    private boolean connected;
    private boolean mockMode = true;
    private boolean lidarActive = true;
    private boolean compact;

    // Animation state
    private long startNanos = System.nanoTime();
    private long lastFrameNanos;
    private float phase;
    private boolean running;
    private float bodyHeight = 0.305f;
    private float bodyPitchDeg = 0f;
    private float bodyRollDeg = 0f;

    // Reusable drawing primitives
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint strokePaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint textPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint glowPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path path = new Path();
    private final RectF rect = new RectF();
    private int lastW, lastH;
    private RadialGradient bgGrad;
    private RadialGradient shadowGrad;

    // Preallocated light vector (normalized, top-front-right)
    private static final float LX = 0.50f, LY = -0.35f, LZ = 0.79f;

    // Reusable projection scratch
    private final float[] tmpA = new float[3];
    private final float[] tmpB = new float[3];
    private final float[] tmpC = new float[3];
    private final float[] tmpD = new float[3];
    private final float[] tmpN = new float[3];

    // Preallocated face buffer for painter's algorithm
    private static final class Face {
        final float[] x = new float[4];
        final float[] y = new float[4];
        int count;
        float depth;
        int fill;
        int stroke;
        float strokeW;
    }

    private final Face[] faces = new Face[(int) MAX_FACES];
    private final Face[] sorted = new Face[(int) MAX_FACES];
    private int faceCount;
    private final Comparator<Face> faceCmp = new Comparator<Face>() {
        @Override public int compare(Face a, Face b) { return Float.compare(b.depth, a.depth); }
    };

    // Precomputed trigonometric cache per frame
    private float cosY, sinY, cosP, sinP, scalePx, cx, cy;
    private float curBodyZ, curBodyPitchRad, curBodyRollRad;

    private final GestureDetector gestures;

    public Go2View(Context ctx) {
        this(ctx, false);
    }

    public Go2View(Context ctx, boolean compact) {
        super(ctx);
        this.compact = compact;
        for (int i = 0; i < faces.length; i++) faces[i] = new Face();
        strokePaint.setStyle(Paint.Style.STROKE);
        strokePaint.setStrokeCap(Paint.Cap.ROUND);
        strokePaint.setStrokeJoin(Paint.Join.ROUND);
        textPaint.setColor(0xFF94A3B8);
        textPaint.setTypeface(Typeface.create(Typeface.SANS_SERIF, Typeface.BOLD));
        glowPaint.setStyle(Paint.Style.FILL);
        setContentDescription("Interactive 3D Unitree Go2 robot dog model. Drag to orbit, double-tap to reset.");

        gestures = new GestureDetector(ctx, new GestureDetector.SimpleOnGestureListener() {
            @Override public boolean onDoubleTap(MotionEvent e) {
                targetYaw = HERO_YAW;
                targetPitch = HERO_PITCH;
                invalidate();
                return true;
            }
        });
    }

    public void setState(Pose pose, float batteryPct, boolean connected, boolean mockMode, boolean lidarActive) {
        this.pose = pose == null ? Pose.STAND : pose;
        this.batteryPct = Math.max(0f, Math.min(100f, batteryPct));
        this.connected = connected;
        this.mockMode = mockMode;
        this.lidarActive = lidarActive;
        if (running) invalidate();
    }

    public void setCompact(boolean compact) {
        this.compact = compact;
    }

    private float dp(float v) {
        return v * getResources().getDisplayMetrics().density;
    }

    private boolean shouldAnimate() {
        return isAttachedToWindow() && getVisibility() == VISIBLE && getWindowVisibility() == VISIBLE;
    }

    private final Runnable tick = new Runnable() {
        @Override public void run() {
            if (!shouldAnimate()) {
                running = false;
                return;
            }
            long now = System.nanoTime();
            float dt = lastFrameNanos == 0 ? 0.016f : Math.min(0.05f, (now - lastFrameNanos) / 1e9f);
            lastFrameNanos = now;
            phase += dt;

            // Smooth camera spring when not dragging
            if (!dragging) {
                yaw += (targetYaw - yaw) * Math.min(1f, dt * 8f);
                pitch += (targetPitch - pitch) * Math.min(1f, dt * 8f);
            }

            // Smooth posture interpolation
            float goalZ = 0.305f, goalPitch = 0f, goalRoll = 0f;
            switch (pose) {
                case STAND:
                    goalZ = 0.305f + (float) Math.sin(phase * 1.9f) * 0.006f;
                    goalPitch = (float) Math.sin(phase * 1.2f) * 0.8f;
                    break;
                case TROT:
                    goalZ = 0.295f + (float) Math.abs(Math.sin(phase * 6.0f)) * 0.014f;
                    goalPitch = (float) Math.sin(phase * 6.0f) * 2.2f;
                    goalRoll = (float) Math.sin(phase * 3.0f) * 2.4f;
                    break;
                case SIT:
                    goalZ = 0.23f;
                    goalPitch = -22f; // nose up, rear haunches dropped
                    break;
                case DAMP:
                    goalZ = 0.125f;
                    goalPitch = 1.5f;
                    break;
                case ESTOP:
                    goalZ = 0.145f;
                    goalPitch = 3.0f;
                    break;
            }
            float lerp = Math.min(1f, dt * 7f);
            bodyHeight += (goalZ - bodyHeight) * lerp;
            bodyPitchDeg += (goalPitch - bodyPitchDeg) * lerp;
            bodyRollDeg += (goalRoll - bodyRollDeg) * lerp;

            invalidate();
            postOnAnimation(this);
        }
    };

    private void updateLoop() {
        if (shouldAnimate()) {
            if (!running) {
                running = true;
                lastFrameNanos = 0;
                postOnAnimation(tick);
            }
        } else {
            running = false;
            removeCallbacks(tick);
        }
    }

    @Override protected void onAttachedToWindow() {
        super.onAttachedToWindow();
        updateLoop();
    }

    @Override protected void onDetachedFromWindow() {
        super.onDetachedFromWindow();
        running = false;
        removeCallbacks(tick);
    }

    @Override protected void onWindowVisibilityChanged(int visibility) {
        super.onWindowVisibilityChanged(visibility);
        updateLoop();
    }

    @Override public void setVisibility(int visibility) {
        super.setVisibility(visibility);
        updateLoop();
    }

    @Override public boolean onTouchEvent(MotionEvent e) {
        gestures.onTouchEvent(e);
        if (compact) return super.onTouchEvent(e);
        switch (e.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                dragging = true;
                lastX = e.getX();
                lastY = e.getY();
                if (getParent() != null) getParent().requestDisallowInterceptTouchEvent(true);
                return true;
            case MotionEvent.ACTION_MOVE: {
                float dx = e.getX() - lastX;
                float dy = e.getY() - lastY;
                yaw += dx * 0.011f;
                targetYaw = yaw;
                pitch = Math.max(0.06f, Math.min(0.85f, pitch + dy * 0.007f));
                targetPitch = pitch;
                lastX = e.getX();
                lastY = e.getY();
                invalidate();
                return true;
            }
            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_CANCEL:
                dragging = false;
                if (getParent() != null) getParent().requestDisallowInterceptTouchEvent(false);
                return true;
        }
        return super.onTouchEvent(e);
    }

    private int accentColor() {
        if (pose == Pose.ESTOP) return 0xFFEF4444;
        if (connected && !mockMode) return 0xFF22C55E;
        if (pose == Pose.TROT) return 0xFF38BDF8;
        if (mockMode) return 0xFF38BDF8;
        return 0xFF7DD3FC;
    }

    private int batteryColor() {
        if (pose == Pose.ESTOP) return 0xFFEF4444;
        if (batteryPct <= 20f) return 0xFFEF4444;
        if (batteryPct <= 40f) return 0xFFFFB300;
        return 0xFF22C55E;
    }

    // Transform body-local point to world coords (applying body pose pitch/roll/height)
    private void bodyToWorld(float lx, float ly, float lz, float[] out) {
        float cr = (float) Math.cos(curBodyRollRad), sr = (float) Math.sin(curBodyRollRad);
        float cp = (float) Math.cos(curBodyPitchRad), sp = (float) Math.sin(curBodyPitchRad);
        // Roll around X
        float y1 = ly * cr - lz * sr;
        float z1 = ly * sr + lz * cr;
        // Pitch around Y (positive pitch tilts nose down -> +x goes to -z)
        float x2 = lx * cp + z1 * sp;
        float z2 = -lx * sp + z1 * cp;
        out[0] = x2;
        out[1] = y1;
        out[2] = z2 + curBodyZ;
    }

    // Project world point (x fwd, y left, z up) -> screen (sx, sy, depth)
    private void projectWorld(float wx, float wy, float wz, float[] out) {
        float rx = wx * cosY - wy * sinY;
        float ry = wx * sinY + wy * cosY;
        float depth = rx * cosP + wz * sinP;
        float up = -rx * sinP + wz * cosP;
        // Subtle perspective foreshortening for authentic 3D volume
        float persp = 2.4f / Math.max(0.8f, 2.4f + depth * 0.65f);
        out[0] = cx + ry * scalePx * persp;
        out[1] = cy - up * scalePx * persp;
        out[2] = depth;
    }

    private void addQuadWorld(float[] p0, float[] p1, float[] p2, float[] p3,
                              int baseRgb, int strokeArgb, float strokeW, boolean doubleShade) {
        if (faceCount >= faces.length) return;
        // Compute face normal for lighting
        float ux = p1[0] - p0[0], uy = p1[1] - p0[1], uz = p1[2] - p0[2];
        float vx = p2[0] - p0[0], vy = p2[1] - p0[1], vz = p2[2] - p0[2];
        float nx = uy * vz - uz * vy;
        float ny = uz * vx - ux * vz;
        float nz = ux * vy - uy * vx;
        float nlen = (float) Math.sqrt(nx * nx + ny * ny + nz * nz);
        if (nlen > 1e-6f) { nx /= nlen; ny /= nlen; nz /= nlen; }

        float ndl = nx * LX + ny * LY + nz * LZ;
        if (doubleShade) ndl = Math.abs(ndl);
        float light = 0.56f + Math.max(-0.12f, ndl) * 0.48f;
        // Cool sky rim boost on upward-facing facets
        if (nz > 0.35f) light += 0.08f * nz;

        int r = Math.min(255, Math.max(0, Math.round(Color.red(baseRgb) * light)));
        int g = Math.min(255, Math.max(0, Math.round(Color.green(baseRgb) * light)));
        int b = Math.min(255, Math.max(0, Math.round(Color.blue(baseRgb) * light)));

        projectWorld(p0[0], p0[1], p0[2], tmpA);
        projectWorld(p1[0], p1[1], p1[2], tmpB);
        projectWorld(p2[0], p2[1], p2[2], tmpC);
        projectWorld(p3[0], p3[1], p3[2], tmpD);

        Face f = faces[faceCount++];
        f.count = 4;
        f.x[0] = tmpA[0]; f.y[0] = tmpA[1];
        f.x[1] = tmpB[0]; f.y[1] = tmpB[1];
        f.x[2] = tmpC[0]; f.y[2] = tmpC[1];
        f.x[3] = tmpD[0]; f.y[3] = tmpD[1];
        f.depth = (tmpA[2] + tmpB[2] + tmpC[2] + tmpD[2]) * 0.25f;
        f.fill = Color.rgb(r, g, b);
        f.stroke = strokeArgb;
        f.strokeW = strokeW;
    }

    private void addBoxBody(float x0, float x1, float y0, float y1, float z0, float z1,
                            int topCol, int sideCol, int bottomCol, int edgeCol, float edgeW) {
        float[][] v = new float[8][3];
        bodyToWorld(x0, y0, z0, v[0]);
        bodyToWorld(x1, y0, z0, v[1]);
        bodyToWorld(x1, y1, z0, v[2]);
        bodyToWorld(x0, y1, z0, v[3]);
        bodyToWorld(x0, y0, z1, v[4]);
        bodyToWorld(x1, y0, z1, v[5]);
        bodyToWorld(x1, y1, z1, v[6]);
        bodyToWorld(x0, y1, z1, v[7]);
        // Top, Bottom, Front, Back, Right, Left
        addQuadWorld(v[4], v[5], v[6], v[7], topCol, edgeCol, edgeW, true);
        addQuadWorld(v[3], v[2], v[1], v[0], bottomCol, edgeCol, edgeW, true);
        addQuadWorld(v[1], v[2], v[6], v[5], sideCol, edgeCol, edgeW, true);
        addQuadWorld(v[3], v[0], v[4], v[7], sideCol, edgeCol, edgeW, true);
        addQuadWorld(v[0], v[1], v[5], v[4], sideCol, edgeCol, edgeW, true);
        addQuadWorld(v[2], v[3], v[7], v[6], sideCol, edgeCol, edgeW, true);
    }

    // Tapered chamfered torso hull that matches the sleek Unitree Go2 silhouette
    private void buildTorso() {
        int pearl = 0xFFE5EAF0;      // matte pearl-white Go2 shell
        int pearlSide = 0xFFD2DAE3;
        int carbon = 0xFF1A222E;     // dark carbon belly / spine frame
        int visor = 0xFF0E1520;      // glossy dark front visor
        int seam = 0x440B0F17;
        float sw = dp(0.75f);

        // Main upper pearl carapace (chamfered slightly narrower at top)
        float xB = -0.255f, xF = 0.255f;
        float yW = 0.108f, yTop = 0.088f;
        float zMid = -0.008f, zTop = 0.068f;
        float[][] v = new float[8][3];
        bodyToWorld(xB, -yW, zMid, v[0]);
        bodyToWorld(xF, -yW, zMid, v[1]);
        bodyToWorld(xF,  yW, zMid, v[2]);
        bodyToWorld(xB,  yW, zMid, v[3]);
        bodyToWorld(xB + 0.025f, -yTop, zTop, v[4]);
        bodyToWorld(xF - 0.020f, -yTop, zTop, v[5]);
        bodyToWorld(xF - 0.020f,  yTop, zTop, v[6]);
        bodyToWorld(xB + 0.025f,  yTop, zTop, v[7]);
        addQuadWorld(v[4], v[5], v[6], v[7], pearl, seam, sw, true);
        addQuadWorld(v[0], v[1], v[5], v[4], pearlSide, seam, sw, true);
        addQuadWorld(v[2], v[3], v[7], v[6], pearlSide, seam, sw, true);
        addQuadWorld(v[1], v[2], v[6], v[5], visor, seam, sw, true);
        addQuadWorld(v[3], v[0], v[4], v[7], pearlSide, seam, sw, true);

        // Dark carbon underbelly chassis (tapered inward toward bottom)
        addBoxBody(-0.225f, 0.225f, -0.092f, 0.092f, -0.062f, -0.008f,
                carbon, 0xFF141B25, 0xFF0E131B, 0x33000000, sw);

        // Iconic dark top center spine strip & recessed accessory rail
        addBoxBody(-0.205f, 0.195f, -0.032f, 0.032f, 0.068f, 0.075f,
                0xFF202938, 0xFF161D28, 0xFF10161F, 0x44000000, sw);

        // Sculpted forward-protruding Go2 nose/head cowling (angular stealth brow)
        float[][] nose = new float[8][3];
        bodyToWorld(0.245f, -0.098f, -0.004f, nose[0]);
        bodyToWorld(0.348f, -0.072f, -0.018f, nose[1]);
        bodyToWorld(0.348f,  0.072f, -0.018f, nose[2]);
        bodyToWorld(0.245f,  0.098f, -0.004f, nose[3]);
        bodyToWorld(0.225f, -0.086f,  0.064f, nose[4]);
        bodyToWorld(0.332f, -0.064f,  0.038f, nose[5]);
        bodyToWorld(0.332f,  0.064f,  0.038f, nose[6]);
        bodyToWorld(0.225f,  0.086f,  0.064f, nose[7]);
        addQuadWorld(nose[4], nose[5], nose[6], nose[7], pearl, seam, sw, true);
        addQuadWorld(nose[0], nose[1], nose[5], nose[4], pearlSide, seam, sw, true);
        addQuadWorld(nose[2], nose[3], nose[7], nose[6], pearlSide, seam, sw, true);
        // Dark glossy front visor face
        addQuadWorld(nose[1], nose[2], nose[6], nose[5], visor, 0x5538BDF8, dp(0.6f), true);
        // Lower sloped nose chin under the visor leading to LiDAR L1/L2 pod
        addQuadWorld(nose[3], nose[2], nose[1], nose[0], carbon, seam, sw, true);

        // Rear chamfered battery pack housing (black lower, pearl trim cap)
        addBoxBody(-0.305f, -0.245f, -0.082f, 0.082f, -0.038f, 0.048f,
                0xFF1F2734, 0xFF161D28, 0xFF0E131B, 0x44000000, sw);
        // Subtle pearl top rear lip
        addBoxBody(-0.295f, -0.240f, -0.070f, 0.070f, 0.046f, 0.056f,
                pearlSide, 0xFFC5CFDB, 0xFF1A222E, seam, sw);

        // Side ventilation louver dark inlays
        addBoxBody(-0.105f, 0.095f, -0.111f, -0.106f, 0.008f, 0.042f,
                0xFF111827, 0xFF0B1120, 0xFF0B1120, 0x33000000, sw * 0.5f);
        addBoxBody(-0.105f, 0.095f,  0.106f,  0.111f, 0.008f, 0.042f,
                0xFF111827, 0xFF0B1120, 0xFF0B1120, 0x33000000, sw * 0.5f);

        // Small glowing side accent strips (Go2 stealth trim)
        int accent = accentColor();
        addBoxBody(-0.085f, 0.080f, -0.112f, -0.109f, 0.018f, 0.025f,
                accent, accent, accent, 0, 0);
        addBoxBody(-0.085f, 0.080f,  0.109f,  0.112f, 0.018f, 0.025f,
                accent, accent, accent, 0, 0);

        // Rear battery LED charge bar (width proportional to battery %)
        float frac = Math.max(0.12f, batteryPct / 100f);
        float ledHalf = 0.052f * frac;
        int bCol = batteryColor();
        addBoxBody(-0.310f, -0.304f, -ledHalf, ledHalf, 0.016f, 0.028f,
                bCol, bCol, bCol, 0, 0);

        // Front LED headlamp bar on the visor face
        int headCol = pose == Pose.ESTOP ? 0xFFEF4444 : 0xFFE0F2FE;
        addBoxBody(0.333f, 0.341f, -0.050f, 0.050f, 0.020f, 0.029f,
                headCol, headCol, headCol, 0, 0);
    }

    // Draw one leg with 2-bone analytical IK in sagittal (x, z) plane.
    // Iconic Go2 reverse-knee stance: knee bends BACK (-x) for both front & rear legs.
    private void drawLeg(Canvas cv, boolean front, boolean left, float strideX, float liftZ) {
        float side = left ? 1f : -1f;
        float hx = front ? HIP_X : -HIP_X;
        float hy = side * HIP_Y;
        float shoulderY = side * (HIP_Y + HIP_ABDUCT);

        // Target foot position in world space
        float footX = hx + strideX;
        if (pose == Pose.SIT && front) footX = hx + 0.07f;
        if (pose == Pose.SIT && !front) footX = hx - 0.02f;
        if (pose == Pose.DAMP) footX = hx + (front ? 0.08f : -0.06f);
        float footY = shoulderY + side * 0.008f;
        float footZ = Math.max(0f, liftZ);

        // Hip joint in world space
        float[] hipW = new float[3];
        float[] shW = new float[3];
        bodyToWorld(hx, hy, -0.012f, hipW);
        bodyToWorld(hx, shoulderY, -0.012f, shW);

        // 2-bone IK from shoulder to paw in world (x, z) plane
        float dx = footX - shW[0];
        float dz = footZ - shW[2];
        float dist = (float) Math.sqrt(dx * dx + dz * dz);
        float maxReach = (THIGH_LEN + CALF_LEN) * 0.96f;
        float minReach = 0.09f;
        dist = Math.max(minReach, Math.min(maxReach, dist));

        float baseAng = (float) Math.atan2(dx, -dz); // 0 = straight down
        float cosKnee = (THIGH_LEN * THIGH_LEN + dist * dist - CALF_LEN * CALF_LEN)
                / (2f * THIGH_LEN * dist);
        cosKnee = Math.max(-1f, Math.min(1f, cosKnee));
        float kneeOffset = (float) Math.acos(cosKnee);
        // Subtract kneeOffset so knee bends rearward (-x) like the real Unitree Go2
        float thighAng = baseAng - kneeOffset;

        float kx = shW[0] + (float) Math.sin(thighAng) * THIGH_LEN;
        float ky = shW[1] + side * 0.004f;
        float kz = shW[2] - (float) Math.cos(thighAng) * THIGH_LEN;

        // Ground contact shadow right beneath each paw
        projectWorld(footX, footY, 0.0f, tmpA);
        paint.setStyle(Paint.Style.FILL);
        paint.setColor(0x55000000);
        float shR = dp(compact ? 4f : 7f) * Math.max(0.4f, 1f - footZ * 4f);
        cv.drawOval(tmpA[0] - shR * 1.4f, tmpA[1] - shR * 0.55f,
                tmpA[0] + shR * 1.4f, tmpA[1] + shR * 0.55f, paint);

        // Project hip, shoulder, knee, paw
        projectWorld(hipW[0], hipW[1], hipW[2], tmpA);
        projectWorld(shW[0], shW[1], shW[2], tmpB);
        projectWorld(kx, ky, kz, tmpC);
        projectWorld(footX, footY, footZ, tmpD);

        float limbScale = scalePx / dp(140f);
        limbScale = Math.max(0.55f, Math.min(1.6f, limbScale));

        // 1. Abduction arm (hip -> shoulder actuator)
        strokePaint.setColor(0xFF1E293B);
        strokePaint.setStrokeWidth(dp(12f) * limbScale);
        cv.drawLine(tmpA[0], tmpA[1], tmpB[0], tmpB[1], strokePaint);

        // 2. Lower calf strut (tapered matte carbon-black with subtle highlight)
        strokePaint.setColor(0xFF0F172A);
        strokePaint.setStrokeWidth(dp(7.5f) * limbScale);
        cv.drawLine(tmpC[0], tmpC[1], tmpD[0], tmpD[1], strokePaint);
        strokePaint.setColor(0xFF334155);
        strokePaint.setStrokeWidth(dp(2.6f) * limbScale);
        cv.drawLine(tmpC[0], tmpC[1], tmpD[0], tmpD[1], strokePaint);

        // 3. Upper thigh fairing (pearl-white aerodynamic shell over dark core)
        strokePaint.setColor(0xFF1F2937);
        strokePaint.setStrokeWidth(dp(14.5f) * limbScale);
        cv.drawLine(tmpB[0], tmpB[1], tmpC[0], tmpC[1], strokePaint);
        strokePaint.setColor(0xFFE2E8F0);
        strokePaint.setStrokeWidth(dp(10.5f) * limbScale);
        cv.drawLine(tmpB[0], tmpB[1], tmpC[0], tmpC[1], strokePaint);
        // Subtle thigh metallic highlight ridge
        strokePaint.setColor(0xFFF8FAFC);
        strokePaint.setStrokeWidth(dp(2.2f) * limbScale);
        cv.drawLine(tmpB[0], tmpB[1] - dp(1f), tmpC[0], tmpC[1] - dp(1f), strokePaint);

        // 4. Anodized hip actuator drum (iconic Go2 round joint!)
        float drumR = dp(10.5f) * limbScale;
        paint.setStyle(Paint.Style.FILL);
        paint.setColor(0xFF111827);
        cv.drawCircle(tmpB[0], tmpB[1], drumR, paint);
        strokePaint.setColor(0xFF64748B);
        strokePaint.setStrokeWidth(dp(1.4f) * limbScale);
        cv.drawCircle(tmpB[0], tmpB[1], drumR * 0.78f, strokePaint);
        paint.setColor(0xFF273449);
        cv.drawCircle(tmpB[0], tmpB[1], drumR * 0.45f, paint);
        // Tiny joint status LED dot
        paint.setColor(accentColor());
        cv.drawCircle(tmpB[0], tmpB[1], Math.max(dp(1.3f), drumR * 0.17f), paint);

        // 5. Knee joint cap
        float kneeR = dp(5.8f) * limbScale;
        paint.setColor(0xFF1E293B);
        cv.drawCircle(tmpC[0], tmpC[1], kneeR, paint);
        paint.setColor(0xFF94A3B8);
        cv.drawCircle(tmpC[0], tmpC[1], kneeR * 0.42f, paint);

        // 6. Rubber ball paw pad
        float pawR = dp(5.6f) * limbScale;
        paint.setColor(0xFF0A0D12);
        cv.drawCircle(tmpD[0], tmpD[1], pawR, paint);
        strokePaint.setColor(0xFF475569);
        strokePaint.setStrokeWidth(dp(1.1f) * limbScale);
        cv.drawCircle(tmpD[0], tmpD[1], pawR, strokePaint);
    }

    // Iconic Go2 chin-mounted 4D LiDAR L1/L2 hemispherical glass dome + animated scan ring
    private void drawLidarDome(Canvas cv) {
        float[] domeW = new float[3];
        bodyToWorld(0.305f, 0f, -0.044f, domeW);
        projectWorld(domeW[0], domeW[1], domeW[2], tmpA);

        float r = Math.max(dp(5f), scalePx * 0.046f);
        // Only show front dome prominently if facing forward-ish, else muted silhouette
        float facing = (float) (Math.cos(yaw) * Math.cos(pitch));

        // Bezel ring
        paint.setStyle(Paint.Style.FILL);
        paint.setColor(0xFF0A0E14);
        cv.drawCircle(tmpA[0], tmpA[1], r * 1.15f, paint);
        strokePaint.setColor(0xFF475569);
        strokePaint.setStrokeWidth(dp(1.1f));
        cv.drawCircle(tmpA[0], tmpA[1], r * 1.15f, strokePaint);

        // Glossy tinted glass hemisphere
        paint.setColor(0xFF111C2D);
        cv.drawCircle(tmpA[0], tmpA[1], r, paint);

        // Animated sweeping LiDAR laser dot & glow arc
        if (lidarActive && pose != Pose.DAMP) {
            int col = pose == Pose.ESTOP ? 0xFFEF4444 : 0xFF38BDF8;
            float sweepX = (float) Math.cos(phase * 3.8f) * r * 0.62f;
            float sweepY = (float) Math.sin(phase * 2.3f) * r * 0.25f;
            glowPaint.setColor(col);
            glowPaint.setAlpha(60);
            cv.drawCircle(tmpA[0] + sweepX, tmpA[1] + sweepY, r * 0.85f, glowPaint);
            glowPaint.setAlpha(220);
            cv.drawCircle(tmpA[0] + sweepX, tmpA[1] + sweepY, Math.max(dp(1.5f), r * 0.24f), glowPaint);
            glowPaint.setAlpha(255);

            // Subtle forward scan fan on the floor when visible
            if (!compact && facing > -0.3f) {
                float[] fanL = new float[3];
                float[] fanR = new float[3];
                float sweepAngle = (float) Math.sin(phase * 1.9f) * 0.35f;
                projectWorld(0.95f, (float) Math.sin(-0.42f + sweepAngle) * 0.72f, 0f, fanL);
                projectWorld(0.95f, (float) Math.sin(0.42f + sweepAngle) * 0.72f, 0f, fanR);
                path.reset();
                path.moveTo(tmpA[0], tmpA[1]);
                path.lineTo(fanL[0], fanL[1]);
                path.lineTo(fanR[0], fanR[1]);
                path.close();
                paint.setColor(col);
                paint.setAlpha(pose == Pose.ESTOP ? 26 : 18);
                cv.drawPath(path, paint);
                paint.setAlpha(255);
            }
        }

        // Specular glass highlight crescent
        paint.setColor(0x66FFFFFF);
        cv.drawCircle(tmpA[0] - r * 0.30f, tmpA[1] - r * 0.32f, r * 0.24f, paint);
    }

    private void drawFloorGrid(Canvas cv) {
        if (compact) return;
        strokePaint.setStrokeWidth(dp(0.8f));
        for (int i = -3; i <= 3; i++) {
            float g = i * 0.22f;
            int alpha = i == 0 ? 45 : 22;
            strokePaint.setColor(Color.argb(alpha, 56, 189, 248));
            projectWorld(g, -0.66f, 0f, tmpA);
            projectWorld(g,  0.66f, 0f, tmpB);
            cv.drawLine(tmpA[0], tmpA[1], tmpB[0], tmpB[1], strokePaint);

            projectWorld(-0.66f, g, 0f, tmpA);
            projectWorld( 0.66f, g, 0f, tmpB);
            cv.drawLine(tmpA[0], tmpA[1], tmpB[0], tmpB[1], strokePaint);
        }
        // Subtle heading tick under front of robot
        strokePaint.setColor(0x6638BDF8);
        strokePaint.setStrokeWidth(dp(1.4f));
        projectWorld(0.36f, 0f, 0f, tmpA);
        projectWorld(0.62f, 0f, 0f, tmpB);
        cv.drawLine(tmpA[0], tmpA[1], tmpB[0], tmpB[1], strokePaint);
    }

    @Override protected void onDraw(Canvas cv) {
        super.onDraw(cv);
        int w = getWidth(), h = getHeight();
        if (w <= 0 || h <= 0) return;

        if (w != lastW || h != lastH) {
            lastW = w; lastH = h;
            bgGrad = new RadialGradient(w * 0.5f, h * 0.45f, Math.max(w, h) * 0.65f,
                    0xFF10192A, 0xFF060A12, Shader.TileMode.CLAMP);
            shadowGrad = new RadialGradient(0, 0, 1f,
                    0x99000000, 0x00000000, Shader.TileMode.CLAMP);
        }

        // Deep obsidian studio backdrop
        paint.setStyle(Paint.Style.FILL);
        paint.setShader(bgGrad);
        cv.drawRect(0, 0, w, h, paint);
        paint.setShader(null);

        // Compute projection parameters
        cosY = (float) Math.cos(yaw);
        sinY = (float) Math.sin(yaw);
        cosP = (float) Math.cos(pitch);
        sinP = (float) Math.sin(pitch);
        curBodyZ = bodyHeight;
        curBodyPitchRad = (float) Math.toRadians(bodyPitchDeg);
        curBodyRollRad = (float) Math.toRadians(bodyRollDeg);

        float minDim = Math.min(w, h);
        scalePx = minDim * (compact ? 1.05f : 0.96f);
        cx = w * 0.5f;
        cy = h * (compact ? 0.72f : 0.69f);

        drawFloorGrid(cv);

        // Ground contact ambient occlusion shadow beneath Go2
        projectWorld(0f, 0f, 0f, tmpA);
        float shRx = scalePx * 0.42f;
        float shRy = scalePx * (0.14f + Math.abs(sinP) * 0.08f);
        paint.setColor(0x66000000);
        cv.drawOval(tmpA[0] - shRx, tmpA[1] - shRy, tmpA[0] + shRx, tmpA[1] + shRy, paint);

        // Subtle ESTOP red pulse halo
        if (pose == Pose.ESTOP) {
            float pulse = 0.5f + 0.5f * (float) Math.sin(phase * 7f);
            paint.setColor(Color.argb((int) (25 + pulse * 45), 239, 68, 68));
            cv.drawOval(tmpA[0] - shRx * 1.15f, tmpA[1] - shRy * 1.25f,
                    tmpA[0] + shRx * 1.15f, tmpA[1] + shRy * 1.25f, paint);
        }

        // Leg gait offsets (diagonal trot when TROT)
        float flS = 0, flL = 0, frS = 0, frL = 0, rlS = 0, rlL = 0, rrS = 0, rrL = 0;
        if (pose == Pose.TROT) {
            float t = phase * 6.0f;
            float sA = (float) Math.sin(t);
            float lA = Math.max(0f, (float) Math.cos(t));
            float sB = (float) Math.sin(t + Math.PI);
            float lB = Math.max(0f, (float) Math.cos(t + Math.PI));
            flS = sA * 0.075f; flL = lA * 0.048f;
            rrS = sA * 0.075f; rrL = lA * 0.048f;
            frS = sB * 0.075f; frL = lB * 0.048f;
            rlS = sB * 0.075f; rlL = lB * 0.048f;
        }

        // Depth-sort far legs behind torso and near legs in front of torso
        float[][] legInfo = {
            { 1,  1, flS, flL }, // FL
            { 1, -1, frS, frL }, // FR
            {-1,  1, rlS, rlL }, // RL
            {-1, -1, rrS, rrL }, // RR
        };
        float[] legDepth = new float[4];
        for (int i = 0; i < 4; i++) {
            float hx = legInfo[i][0] > 0 ? HIP_X : -HIP_X;
            float hy = legInfo[i][1] * (HIP_Y + HIP_ABDUCT);
            projectWorld(hx, hy, curBodyZ, tmpA);
            legDepth[i] = tmpA[2];
        }
        // Draw far legs (depth > 0) first
        for (int i = 0; i < 4; i++) {
            if (legDepth[i] > 0f) {
                drawLeg(cv, legInfo[i][0] > 0, legInfo[i][1] > 0, legInfo[i][2], legInfo[i][3]);
            }
        }

        // Build & Z-sort Go2 torso carapace
        faceCount = 0;
        buildTorso();
        for (int i = 0; i < faceCount; i++) sorted[i] = faces[i];
        Arrays.sort(sorted, 0, faceCount, faceCmp);
        for (int i = 0; i < faceCount; i++) {
            Face f = sorted[i];
            path.reset();
            path.moveTo(f.x[0], f.y[0]);
            for (int k = 1; k < f.count; k++) path.lineTo(f.x[k], f.y[k]);
            path.close();
            paint.setStyle(Paint.Style.FILL);
            paint.setColor(f.fill);
            cv.drawPath(path, paint);
            if (f.stroke != 0 && f.strokeW > 0) {
                strokePaint.setColor(f.stroke);
                strokePaint.setStrokeWidth(f.strokeW);
                cv.drawPath(path, strokePaint);
            }
        }

        // Iconic chin-mounted 4D LiDAR L1/L2 glass dome
        drawLidarDome(cv);

        // Draw near legs (depth <= 0) in front of torso
        for (int i = 0; i < 4; i++) {
            if (legDepth[i] <= 0f) {
                drawLeg(cv, legInfo[i][0] > 0, legInfo[i][1] > 0, legInfo[i][2], legInfo[i][3]);
            }
        }

        // HUD badges inside Go2 viewport (clean, non-intrusive)
        if (!compact) {
            textPaint.setTextSize(dp(10.5f));
            textPaint.setColor(0xFF94A3B8);
            cv.drawText("UNITREE Go2 AIR  ·  " + pose.name(), dp(12), dp(20), textPaint);

            String hint = "drag to orbit · double-tap reset";
            float hw = textPaint.measureText(hint);
            textPaint.setColor(0xFF64748B);
            cv.drawText(hint, w - hw - dp(12), h - dp(10), textPaint);

            // Live/mock pill bottom-left
            String tag = connected && !mockMode ? "● LIVE LINK" : "○ DIGITAL TWIN (MOCK)";
            textPaint.setColor(connected && !mockMode ? 0xFF22C55E : 0xFFFFB300);
            cv.drawText(tag, dp(12), h - dp(10), textPaint);
        }
    }

    /**
     * Draw a compact 2D/3D oriented Go2 wireframe/shaded silhouette onto another Canvas
     * (used inside LidarView at origin instead of the old green circle).
     */
    public static void drawMiniGo2Top(Canvas cv, float cx, float cy, float dirX, float dirY,
                                      float sizePx, int bodyCol, int accentCol, Paint fill, Paint stroke) {
        float len = (float) Math.hypot(dirX, dirY);
        float ux = len > 1e-4f ? dirX / len : 1f;
        float uy = len > 1e-4f ? dirY / len : 0f;
        float px = -uy, py = ux;

        float hl = sizePx * 0.65f;
        float hw = sizePx * 0.28f;

        // 4 legs sticking out slightly from corners (authentic top-down Go2 stance)
        stroke.setColor(0xFF334155);
        stroke.setStrokeWidth(Math.max(1.5f, sizePx * 0.14f));
        stroke.setStrokeCap(Paint.Cap.ROUND);
        float[] sx = { hl * 0.62f, hl * 0.62f, -hl * 0.62f, -hl * 0.62f };
        float[] sy = { hw * 1.0f, -hw * 1.0f, hw * 1.0f, -hw * 1.0f };
        for (int i = 0; i < 4; i++) {
            float ax = cx + ux * sx[i] + px * sy[i];
            float ay = cy + uy * sx[i] + py * sy[i];
            float bx = cx + ux * sx[i] + px * sy[i] * 1.72f;
            float by = cy + uy * sx[i] + py * sy[i] * 1.72f;
            cv.drawLine(ax, ay, bx, by, stroke);
        }

        // Torso rounded chamfered hull
        Path hull = new Path();
        hull.moveTo(cx + ux * hl * 1.15f + px * hw * 0.55f, cy + uy * hl * 1.15f + py * hw * 0.55f);
        hull.lineTo(cx + ux * hl * 1.15f - px * hw * 0.55f, cy + uy * hl * 1.15f - py * hw * 0.55f);
        hull.lineTo(cx + ux * hl * 0.55f - px * hw, cy + uy * hl * 0.55f - py * hw);
        hull.lineTo(cx - ux * hl - px * hw * 0.85f, cy - uy * hl - py * hw * 0.85f);
        hull.lineTo(cx - ux * hl + px * hw * 0.85f, cy - uy * hl + py * hw * 0.85f);
        hull.lineTo(cx + ux * hl * 0.55f + px * hw, cy + uy * hl * 0.55f + py * hw);
        hull.close();

        fill.setStyle(Paint.Style.FILL);
        fill.setColor(bodyCol);
        cv.drawPath(hull, fill);

        stroke.setColor(0xFF0F172A);
        stroke.setStrokeWidth(Math.max(1f, sizePx * 0.06f));
        cv.drawPath(hull, stroke);

        // Front LiDAR L1/L2 glass dome dot
        fill.setColor(accentCol);
        cv.drawCircle(cx + ux * hl * 0.92f, cy + uy * hl * 0.92f, Math.max(1.8f, sizePx * 0.16f), fill);
    }
}

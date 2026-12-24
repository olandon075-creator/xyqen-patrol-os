package com.xyqen.patrol;

/** Moves map-frame LiDAR points into the robot's own frame. Pure Java. */
public final class LidarFrame {
    /**
     * Rewrites xyz in place as x forward, y left. Returns false, changing
     * nothing, when the robot is nowhere near the cloud: the frames do not
     * match and distances from it cannot be trusted.
     */
    public static boolean toBody(float[] xyz, double px, double py, double yaw) {
        if (xyz == null || xyz.length < 3) return false;
        double x0 = xyz[0], x1 = x0, y0 = xyz[1], y1 = y0;
        for (int i = 0; i + 2 < xyz.length; i += 3) {
            x0 = Math.min(x0, xyz[i]); x1 = Math.max(x1, xyz[i]);
            y0 = Math.min(y0, xyz[i + 1]); y1 = Math.max(y1, xyz[i + 1]);
        }
        if (px < x0 - 1 || px > x1 + 1 || py < y0 - 1 || py > y1 + 1) return false;
        double c = Math.cos(yaw), s = Math.sin(yaw);
        for (int i = 0; i + 2 < xyz.length; i += 3) {
            double dx = xyz[i] - px, dy = xyz[i + 1] - py;
            xyz[i] = (float) (dx * c + dy * s);
            xyz[i + 1] = (float) (-dx * s + dy * c);
        }
        return true;
    }
}

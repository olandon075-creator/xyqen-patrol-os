package com.xyqen.patrol;

/**
 * Motion governor caps + verdict, pure Java (no Android imports).
 * Sole motion egress rule: caps stay 0.6 m/s / 0.8 rad/s.
 * v3.0: ARM/DISARM toggle replaces the dead-man switch (Landon).
 * Motion is allowed only when ARMED, not e-stop latched, and linked.
 * DISARM stops instantly (callers send Move(0)+StopMove on disarm).
 * This class decides and clamps only; it sends nothing.
 */
public final class Governor {

    public static final double CAP_V = 0.6;
    public static final double CAP_W = 0.8;

    private Governor() { }

    /** Clamp v to [-cap, cap]. NaN fails safe to 0; infinities clamp to the cap. */
    public static double clamp(double v, double cap) {
        if (Double.isNaN(v) || Double.isNaN(cap) || cap < 0) {
            return 0.0;
        }
        return Math.max(-cap, Math.min(cap, v));
    }

    /** Clamp a linear velocity (m/s) to +/- CAP_V. */
    public static double clampV(double v) {
        return clamp(v, CAP_V);
    }

    /** Clamp an angular velocity (rad/s) to +/- CAP_W. */
    public static double clampW(double w) {
        return clamp(w, CAP_W);
    }

    /** Motion is allowed only when not latched, ARMED, and linked. */
    public static boolean allowed(boolean latched, boolean armed, boolean linked) {
        return !latched && armed && linked;
    }

    /**
     * Verdict for an intent, in authority order: e-stop latch first,
     * then ARM state, then link.
     */
    public static String verdict(boolean latched, boolean armed, boolean linked) {
        if (latched) {
            return "REFUSED e-stop latched";
        }
        if (!armed) {
            return "REFUSED disarmed — tap ARM";
        }
        if (!linked) {
            return "REFUSED no link (robot not connected)";
        }
        return "ACCEPTED by governor (ARMED, caps 0.6/0.8)";
    }
}

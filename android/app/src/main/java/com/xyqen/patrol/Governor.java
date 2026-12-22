package com.xyqen.patrol;

/**
 * Motion governor caps + verdict, pure Java (no Android imports).
 * Sole motion egress rule (D-001/D-002): caps stay 0.6 m/s / 0.8 rad/s.
 * Verdict strings match MainActivity's mock-governor wording exactly.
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

    /** Motion is allowed only when not latched, dead-man held, and linked. */
    public static boolean allowed(boolean latched, boolean deadman, boolean linked) {
        return !latched && deadman && linked;
    }

    /**
     * Verdict for an intent, in authority order: e-stop latch first,
     * then dead-man, then link. Strings identical to MainActivity.
     */
    public static String verdict(boolean latched, boolean deadman, boolean linked) {
        if (latched) {
            return "REFUSED e-stop latched";
        }
        if (!deadman) {
            return "REFUSED dead-man not held";
        }
        if (!linked) {
            return "REFUSED no link (stub down)";
        }
        return "ACCEPTED by mock governor \u2192 discarded (no egress)";
    }
}

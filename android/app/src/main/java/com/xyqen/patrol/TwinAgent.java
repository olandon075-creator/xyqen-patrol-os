package com.xyqen.patrol;

import java.util.Locale;

/**
 * Twin embodied mode — on-device agent persona + senses context + gated
 * tool router. Mirror of web/twin.js (same spec, same gates).
 * Twin here is software on the phone using the robot's telemetry/video/
 * LiDAR as senses. No consciousness claim, no cloud brain, no autonomous
 * unattended motion: posture tools need confirm, drive tools need
 * UNLOCK + dead-man + confirm, patrol/explore are proposals only.
 * Pure Java (no Android imports) so it unit-tests on the JVM.
 */
public final class TwinAgent {

    public static final double CAP_XY = Governor.CAP_V; // 0.6 m/s
    public static final double CAP_Z = Governor.CAP_W;  // 0.8 rad/s

    private TwinAgent() { }

    /** Robot senses snapshot fed from WebRTC topics / mock explore. */
    public static final class Senses {
        public boolean connected, validated, mock, videoLive;
        public boolean estopped, unlocked, deadman;
        public Integer battery, lidarFps, lidarBytes;
        public String mode, gait, lastTopic;
        public int topics;
    }

    /** A tool Twin proposes. Caller executes only after gateVerdict ok. */
    public static final class Proposal {
        public final String tool, gate, label;
        public final int sport;          // sport api_id, 0 = none
        public final double x, y, z;     // drive step, capped
        Proposal(String tool, String gate, String label, int sport,
                 double x, double y, double z) {
            this.tool = tool; this.gate = gate; this.label = label;
            this.sport = sport;
            this.x = Governor.clamp(x, CAP_XY);
            this.y = Governor.clamp(y, CAP_XY);
            this.z = Governor.clamp(z, CAP_Z);
        }
    }

    public static final class Reply {
        public final String text, intent, sensesLine;
        public final Proposal proposal; // may be null
        Reply(String text, String intent, String sensesLine, Proposal p) {
            this.text = text; this.intent = intent;
            this.sensesLine = sensesLine; this.proposal = p;
        }
    }

    public static Senses mockSenses(int tick) {
        Senses s = new Senses();
        s.connected = s.validated = s.mock = s.videoLive = true;
        s.battery = Math.max(20, 86 - tick / 12);
        s.mode = "mock-stand"; s.gait = "mock-trot";
        s.lidarFps = 6; s.lidarBytes = 42000 + (tick % 5) * 900;
        s.topics = 120 + tick * 7;
        s.lastTopic = "rt/lf/lowstate (MOCK)";
        return s;
    }

    static final String[] MOCK_ROOM = {
        "MOCK room scan: open floor ahead ~3.2 m, wall left ~1.4 m, "
            + "doorway right, low obstacle (chair legs) front-left ~1.1 m.",
        "MOCK room scan: clearest path is straight, then right through the "
            + "doorway. Nothing moving detected (anonymous, no face ID).",
        "MOCK room scan: ceiling/floor returns steady, no drop-off ahead, "
            + "tightest gap ~0.9 m — passable at capped speed, spotter present.",
    };

    public static String sensesLine(Senses s) {
        String src = s.mock ? "MOCK senses"
                : s.validated ? "live senses" : "no live senses";
        String batt = s.battery == null ? "battery ?" : "battery " + s.battery + "%";
        String lidar = s.lidarFps == null ? "LiDAR —"
                : "LiDAR " + s.lidarFps + " fps / "
                  + (s.lidarBytes == null ? 0 : s.lidarBytes) + " B/s";
        String vid = s.videoLive ? "video live" : "video off";
        String mode = s.mode == null ? "mode ?"
                : "mode " + s.mode + (s.gait == null ? "" : "/" + s.gait);
        String gate = s.estopped ? "E-STOP LATCHED"
                : s.unlocked ? (s.deadman ? "drive LIVE (dead-man held)"
                                           : "unlocked, dead-man up")
                : "drive locked";
        return src + " · " + batt + " · " + mode + " · " + lidar + " · " + vid
                + " · topics " + s.topics + " · " + gate;
    }

    /** Intent name for a chat/voice utterance. */
    public static String parseIntent(String raw) {
        String q = " " + (raw == null ? "" : raw.toLowerCase(Locale.US))
                .replaceAll("[^a-z0-9 ]", " ") + " ";
        if (has(q, "stop", "halt", "freeze", "e stop", "estop")) return "stop";
        if (has(q, "stand up", "stand", "get up")) return "stand";
        if (has(q, "sit down", "sit")) return "sit";
        if (has(q, "damp", "lie down", "lay down")) return "damp";
        if (has(q, "look around", "scan", "what do you see", "see", "look", "around"))
            return "look";
        if (has(q, "patrol", "route")) return "patrol";
        if (has(q, "explore", "wander", "check the room", "investigate"))
            return "explore";
        if (has(q, "journal", "log", "remember", "notes")) return "journal";
        if (has(q, "forward", "ahead", "walk", "go straight")) return "forward";
        if (has(q, "back", "backward", "reverse")) return "back";
        if (has(q, "turn left", "left")) return "left";
        if (has(q, "turn right", "right")) return "right";
        if (has(q, "status", "battery", "how are you", "report", "telemetry",
                "lidar", "camera")) return "status";
        if (has(q, "help", "what can you do")) return "help";
        if (has(q, "hello", "hi", "twin", "yo")) return "greet";
        return "unknown";
    }

    private static boolean has(String q, String... ws) {
        for (String w : ws) if (q.contains(w)) return true;
        return false;
    }

    private static int sportFor(String tool) {
        switch (tool) {
            case "stand": return 1004;
            case "sit": return 1009;
            case "damp": return 1001;
            case "stop": return 1003;
            default: return 0;
        }
    }

    /** Decide reply + proposal. Pure: executes nothing. */
    public static Reply respond(String raw, Senses s, int tick) {
        if (s == null) s = new Senses();
        String intent = parseIntent(raw);
        String line = sensesLine(s);
        boolean offline = !s.validated && !s.mock;
        String reply;
        Proposal proposal = null;

        switch (intent) {
            case "stop":
                reply = "Stopping. Move(0) + StopMove sent, drive locked. "
                        + "Anyone can stop me, anytime.";
                proposal = new Proposal("stop", "read", "Stop now", 1003, 0, 0, 0);
                break;
            case "greet":
                reply = "Twin here, riding in the robot body as software — "
                        + "senses in, gated tools out. " + line
                        + ". Say \"look around\", \"status\", \"stand\", "
                        + "\"patrol\", or \"explore\".";
                break;
            case "help":
                reply = "I can: report senses (status), look around (scan "
                        + "summary), stand/sit/damp (you confirm), drive steps "
                        + "(UNLOCK + hold dead-man + confirm, caps 0.6 m/s / "
                        + "0.8 rad/s), propose a patrol route or exploration "
                        + "plan (never runs itself), and keep an exploration "
                        + "journal. I never move unattended and \"stop\" "
                        + "always works.";
                break;
            case "status":
                reply = offline
                    ? "No live body yet — connect the robot (same Wi-Fi, "
                      + "official app closed) or turn on Mock Explore. "
                      + line + "."
                    : "Body report: " + line + "."
                      + (s.lastTopic != null ? " Last topic: " + s.lastTopic + "." : "")
                      + (s.battery != null && s.battery < 30
                         ? " Battery low — charge before exploring." : "");
                break;
            case "look":
                if (s.mock) {
                    reply = MOCK_ROOM[Math.floorMod(tick, MOCK_ROOM.length)]
                            + " " + line + ".";
                } else if (offline) {
                    reply = "Eyes are dark — no validated link, no video/"
                            + "LiDAR to look with. Connect first, or Mock "
                            + "Explore. " + line + ".";
                } else {
                    reply = "Looking with what I have: " + line + ". "
                        + (s.videoLive ? "Camera feed is live on the Camera tab. "
                                       : "No video track yet. ")
                        + (s.lidarFps != null
                           ? "LiDAR frames streaming (point decode still "
                             + "capture-only, so no fake map). "
                           : "No LiDAR frames yet. ")
                        + "Want a slow 360° rotation scan? That is a drive "
                        + "move — UNLOCK, hold dead-man, confirm.";
                    proposal = new Proposal("look_rotate", "drive",
                            "rotate-scan (yaw 0.4 rad/s while dead-man held)",
                            0, 0, 0, 0.4);
                }
                break;
            case "stand": case "sit": case "damp": {
                String label = intent.equals("stand") ? "Stand up"
                        : intent.equals("sit") ? "Sit down" : "Damp (go limp-safe)";
                if (offline) {
                    reply = "Cannot " + intent + " — no validated robot link. "
                            + "Connect first (or Mock Explore to rehearse).";
                } else if (s.estopped) {
                    reply = "E-stop is latched. Reset it before any posture command.";
                } else {
                    reply = "Ready to " + label.toLowerCase(Locale.US)
                            + (s.mock ? " (MOCK — nothing real moves)" : "")
                            + ". Confirm and I will send it. Clear area, you present.";
                    proposal = new Proposal(intent, "confirm", label,
                            sportFor(intent), 0, 0, 0);
                }
                break;
            }
            case "forward": case "back": case "left": case "right": {
                double x = intent.equals("forward") ? 0.35
                        : intent.equals("back") ? -0.3 : 0;
                double z = intent.equals("left") ? 0.5
                        : intent.equals("right") ? -0.5 : 0;
                String label = intent.equals("forward") ? "forward step"
                        : intent.equals("back") ? "back step"
                        : "turn " + intent;
                if (offline) {
                    reply = "No body to drive — connect and validate first, "
                            + "or Mock Explore.";
                } else if (s.estopped) {
                    reply = "E-stop latched. No drive until reset + re-UNLOCK.";
                } else {
                    reply = "Drive proposal: " + label + " at capped speed. "
                            + "To run it: type UNLOCK, hold the dead-man, "
                            + "then Confirm. Release = instant stop. "
                            + "I do not drive unattended.";
                    proposal = new Proposal("drive", "drive", label, 0, x, 0, z);
                }
                break;
            }
            case "patrol":
                reply = "Patrol route proposal (proposal only, nothing runs): "
                        + "1) Stand, scan 360°. 2) Forward leg at ≤0.6 m/s "
                        + "inside geofence, LiDAR stop-bubble armed. 3) Pause "
                        + "+ scan each waypoint, anonymous detection only, no "
                        + "face ID. 4) Return + sit. Gates before any real "
                        + "run: T0–T5 pass, battery >50%, weather 5–35°C dry, "
                        + "you present with dead-man. Say \"explore\" for a "
                        + "room plan.";
                proposal = new Proposal("patrol", "proposal",
                        "Patrol route proposal", 0, 0, 0, 0);
                break;
            case "explore":
                reply = (s.mock
                        ? MOCK_ROOM[Math.floorMod(tick, MOCK_ROOM.length)] + " " : "")
                        + "Exploration plan (proposal only): scan → note "
                        + "obstacles in journal → short capped steps between "
                        + "scans, you confirm each drive step with dead-man "
                        + "held → stop on stale LiDAR (>500 ms), low battery, "
                        + "or your word. "
                        + (offline
                           ? "Turn on Mock Explore to rehearse offline, or "
                             + "connect the real body."
                           : "Say \"look around\" to start, then \"forward\" "
                             + "for a gated step.");
                proposal = new Proposal("explore", "proposal",
                        "Exploration plan", 0, 0, 0, 0);
                break;
            case "journal":
                reply = "Journal is below — every scan, proposal, confirm, "
                        + "and stop gets logged with senses. Export it anytime.";
                proposal = new Proposal("journal", "read", "Show journal",
                        0, 0, 0, 0);
                break;
            default:
                reply = "Heard you. I run on-device with a fixed tool set — "
                        + "try \"status\", \"look around\", \"stand\", "
                        + "\"forward\", \"patrol\", \"explore\", \"journal\", "
                        + "or \"help\". " + line + ".";
        }
        return new Reply(reply, intent, line, proposal);
    }

    /** Gate check before a confirmed proposal may execute. Null = allowed. */
    public static String gateBlockReason(Proposal p, Senses s) {
        if (p == null) return "no proposal";
        if (s == null) s = new Senses();
        if (p.tool.equals("stop")) return null; // stop always allowed
        if (p.gate.equals("read") || p.gate.equals("proposal")) return null;
        if (s.estopped) return "e-stop latched";
        if (!s.validated && !s.mock) return "no validated link";
        if (p.gate.equals("confirm")) return null;
        if (p.gate.equals("drive")) {
            if (!s.unlocked) return "type UNLOCK first";
            if (!s.deadman) return "hold dead-man";
            return null;
        }
        return "unknown gate";
    }
}

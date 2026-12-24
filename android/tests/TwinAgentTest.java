import com.xyqen.patrol.TwinAgent;
public class TwinAgentTest {
    static int n;
    static void c(boolean b, String m) { if (!b) throw new AssertionError(m); n++; }
    public static void main(String[] a) {
        TwinAgent.Senses off = new TwinAgent.Senses();
        TwinAgent.Senses live = new TwinAgent.Senses();
        live.connected = live.validated = live.videoLive = true;
        live.battery = 77; live.mode = "stand"; live.gait = "trot";
        live.lidarFps = 6; live.lidarBytes = 43000; live.topics = 42;
        TwinAgent.Senses mock = TwinAgent.mockSenses(0);

        c(TwinAgent.parseIntent("stop!").equals("stop"), "stop");
        c(TwinAgent.parseIntent("stand up twin").equals("stand"), "stand");
        c(TwinAgent.parseIntent("look around").equals("look"), "look");
        c(TwinAgent.parseIntent("walk forward").equals("forward"), "forward");
        c(TwinAgent.parseIntent("blorp").equals("unknown"), "unknown");

        c(TwinAgent.respond("stand up", off, 0).proposal == null, "offline stand refused");
        c(TwinAgent.respond("forward", off, 0).proposal == null, "offline drive none");
        c(TwinAgent.respond("look around", off, 0).text.contains("Eyes are dark"), "offline look");

        TwinAgent.Reply r = TwinAgent.respond("stand", live, 0);
        c(r.proposal != null && r.proposal.gate.equals("confirm") && r.proposal.sport == 1004, "stand proposal");
        c(TwinAgent.gateBlockReason(r.proposal, live) == null, "stand gate ok");
        live.estopped = true;
        c(TwinAgent.gateBlockReason(r.proposal, live) != null, "stand estop blocked");
        live.estopped = false;

        r = TwinAgent.respond("forward", live, 0);
        c(r.proposal.gate.equals("drive") && r.proposal.x <= TwinAgent.CAP_XY, "drive capped");
        c(TwinAgent.gateBlockReason(r.proposal, live) != null, "drive DISARMED blocked");
        live.armed = true;
        c(TwinAgent.gateBlockReason(r.proposal, live) == null, "drive ok ARMED");
        c(TwinAgent.sensesLine(live).contains("ARMED"), "senses ARMED");
        live.armed = false;

        r = TwinAgent.respond("look around", live, 0);
        c(r.proposal.tool.equals("look_rotate") && r.proposal.gate.equals("drive"), "look rotate gated");
        c(Math.abs(r.proposal.z) <= TwinAgent.CAP_Z, "yaw capped");

        r = TwinAgent.respond("look around", mock, 1);
        c(r.text.contains("MOCK") && r.sensesLine.contains("MOCK senses"), "mock labeled");
        r = TwinAgent.respond("patrol", live, 0);
        c(r.proposal.gate.equals("arm"), "patrol ARM gate");
        c(TwinAgent.gateBlockReason(r.proposal, live) != null, "patrol DISARMED blocked");
        live.armed = true;
        c(TwinAgent.gateBlockReason(r.proposal, live) == null, "patrol ARMED ok");
        live.armed = false;
        r = TwinAgent.respond("explore", live, 0);
        c(r.proposal.gate.equals("arm") && r.text.contains("Autonomous explore"),
          "explore ARM gate");
        r = TwinAgent.respond("stop", off, 0);
        c(TwinAgent.gateBlockReason(r.proposal, off) == null, "stop always ok");
        c(TwinAgent.respond("help", live, 0).text.contains("DISARM/stop always"), "help gates");
        c(TwinAgent.respond("hello twin", live, 0).text.contains("software"), "greet honest");
        c(TwinAgent.sensesLine(live).contains("battery 77%"), "senses line");
        c(TwinAgent.mockSenses(240).battery < TwinAgent.mockSenses(0).battery, "mock drains");
        System.out.println("TwinAgentTest PASS " + n);
    }
}

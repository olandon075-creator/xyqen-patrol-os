package com.xyqen.patrol;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothManager;
import android.bluetooth.le.BluetoothLeScanner;
import android.bluetooth.le.ScanCallback;
import android.bluetooth.le.ScanFilter;
import android.bluetooth.le.ScanResult;
import android.bluetooth.le.ScanSettings;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.ParcelUuid;
import android.text.InputType;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.TextView;
import android.widget.ImageView;
import android.graphics.BitmapFactory;
import android.graphics.Typeface;
import android.media.MediaPlayer;
import android.content.res.AssetFileDescriptor;
import android.webkit.*;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import android.speech.tts.TextToSpeech;
import org.json.JSONObject;

import java.net.InetSocketAddress;
import java.net.Socket;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;

/**
 * XYQEN Go v1.3 — original companion for owner's Go2 Air / Patrol OS.
 * v1.3: Twin embodied mode (TwinAgent): chat/voice, senses context,
 * gated tool proposals, exploration journal, offline mock explore.
 * Twin is on-device software, no consciousness claim, no unattended motion.
 * BLE discovery + Wi-Fi provisioning (user-entered key/IV, Keystore),
 * LAN handoff probe, real WebRTC, governor-capped gated drive,
 * LiDAR point-mapping section (synthetic mock cloud, labeled).
 * Pairing/drive NOT claimed working until T0-T5 on real Air, owner
 * present. No vendor code/assets/account/cloud binding/OTA.
 */
public class MainActivity extends Activity {
    static final int BLACK = Color.BLACK, CARD = 0xFF060606, BORDER = 0xFF262626;
    static final int TEXT = 0xFFF5F5F5, MUTED = 0xFFB5B5B5, AMBER = 0xFFFFB300;
    static final int CYAN = 0xFF7DD3FC, GREEN = 0xFF4ADE80, RED = 0xFFF87171;
    private SharedPreferences prefs;
    private SecureStore secure;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private boolean latched, deadman, robotConnected, scanning;
    private long resetArmMs;
    private double capV = Governor.CAP_V, capW = Governor.CAP_W, batt = 82.0;
    private String mode = "LocalSTA";
    private FrameLayout pages;
    private LinearLayout tabBar, deviceList;
    private TextView statusTv, logTv, connTv, driveTv, battTv, camTv, pairTv, handoffTv;
    private TextView lidarStatsTv, lidarWarnTv;
    private LidarView lidarView;
    private LidarMap.Frame lidarFrame;
    private int lidarSimMode; // 0 fresh mock, 1 stale, 2 empty
    private Button estopBtn, scanBtn;
    private WebView web; private boolean motionUnlocked; private EditText aesEt, unlockEt; private long lastMoveMs;
    private EditText ssidEt, passEt, countryEt, keyEt, ivEt, ipEt;
    private BluetoothDevice selected;
    private BlePairing pairing;
    private final Map<String, BluetoothDevice> found = new LinkedHashMap<>();
    private final String[] TABS = {"Home", "Twin", "Pair", "Drive", "Camera", "LiDAR", "Patrol", "Settings"};
    // Twin embodied mode state
    private TextView twinChatTv, twinSensesTv, twinJournalTv, twinProposalTv;
    private EditText twinInput;
    private Button twinConfirmBtn, twinMockBtn, twinSpeakBtn;
    private TwinAgent.Proposal pendingProposal;
    private boolean mockExplore, twinSpeak, twinExecuting;
    private int twinTick, twinTopics;
    private Integer twinBattery, twinLidarFps, twinLidarBytes;
    private String twinMode, twinGait, twinLastTopic;
    private boolean twinVideo;
    // Autonomous Twin (v1.4) sim state
    private final Autonomy autonomy = new Autonomy();
    private TextView autoTv;
    private boolean autoSim = true, autoSupervisor = true, autoRunning;
    private double autoX, autoY, autoHeading, autoBatt = 90;
    private double[] autoPerson, autoAnimal;
    private Typeface fontBold, fontBody;
    private int mapIdx, manualIdx, scenarioIdx;
    private ImageView mapIv, manualIv, scenarioIv;
    private TextView scenarioTv;
    private static final String[] MAPS = {"yard","driveway","park","warehouse","home","night"};
    private static final String[] MANUAL = {"anatomy","safety-zones","nonviolence","t0-t5"};
    private static final String[] SCENARIOS = {"first-yard","person-crossing","dog-meet","tight-gate","night-perimeter","warehouse-aisle","driveway","garden","low-battery","rain-call","crowd-edge","full-route"};
    private TextToSpeech tts;
    private SpeechRecognizer recognizer;

    private static double sanitizeCap(double v, double max) {
        return (Double.isFinite(v) && v > 0) ? Math.min(max, v) : max;
    }

    private int dp(int v) { return Math.round(v * getResources().getDisplayMetrics().density); }

    private ImageView assetImage(String path, int heightDp) {
        ImageView iv = new ImageView(this);
        try { iv.setImageBitmap(BitmapFactory.decodeStream(getAssets().open(path))); }
        catch (Exception ignored) { }
        iv.setScaleType(ImageView.ScaleType.CENTER_CROP);
        iv.setLayoutParams(new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(heightDp)));
        iv.setContentDescription(path);
        return iv;
    }
    private void setAssetImage(ImageView iv, String path) {
        try { iv.setImageBitmap(BitmapFactory.decodeStream(getAssets().open(path))); }
        catch (Exception ignored) { }
    }
    private void playCue(String name) {
        try {
            AssetFileDescriptor fd = getAssets().openFd("sounds/" + name + ".wav");
            MediaPlayer mp = new MediaPlayer();
            mp.setDataSource(fd.getFileDescriptor(), fd.getStartOffset(), fd.getLength());
            mp.setOnCompletionListener(MediaPlayer::release);
            mp.prepare(); mp.start();
        } catch (Exception ignored) { }
    }
    private GradientDrawable bg(int fill, int stroke, int r) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(fill); g.setCornerRadius(dp(r));
        if (stroke != 0) g.setStroke(Math.max(1, dp(1)), stroke);
        return g;
    }

    private TextView tv(String s, int sp, int color) {
        TextView t = new TextView(this);
        t.setText(s); t.setTextSize(sp); t.setTextColor(color);
        t.setLineSpacing(0, 1.35f);
        if (fontBody != null) t.setTypeface(fontBody);
        return t;
    }

    private Button btn(String s, int color) {
        Button b = new Button(this);
        b.setText(s); b.setTextColor(color); b.setTextSize(15); b.setAllCaps(false);
        b.setBackground(bg(0xFF141414, BORDER, 12));
        b.setPadding(dp(12), dp(12), dp(12), dp(12));
        b.setMinHeight(dp(52));
        if (fontBold != null) b.setTypeface(fontBold);
        b.setContentDescription(s);
        return b;
    }

    private EditText field(String hint, boolean password) {
        EditText e = new EditText(this);
        e.setHint(hint); e.setTextColor(TEXT); e.setHintTextColor(MUTED);
        e.setTextSize(15); e.setMinHeight(dp(48));
        e.setBackground(bg(0xFF111111, BORDER, 12));
        e.setPadding(dp(12), dp(10), dp(12), dp(10));
        e.setContentDescription(hint);
        e.setInputType(password
                ? InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD
                : InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(8);
        e.setLayoutParams(lp);
        return e;
    }

    private LinearLayout card(LinearLayout parent, String title) {
        LinearLayout c = new LinearLayout(this);
        c.setOrientation(LinearLayout.VERTICAL);
        c.setBackground(bg(CARD, BORDER, 16));
        c.setPadding(dp(14), dp(12), dp(14), dp(12));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.bottomMargin = dp(12);
        parent.addView(c, lp);
        TextView h = tv(title, 16, TEXT);
        h.setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
        c.addView(h);
        return c;
    }

    private LinearLayout page() {
        ScrollView s = new ScrollView(this);
        s.setBackgroundColor(BLACK);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(14), dp(10), dp(14), dp(14));
        s.addView(root);
        pages.addView(s, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        return root;
    }

    private void show(int idx) {
        for (int i = 0; i < pages.getChildCount(); i++)
            pages.getChildAt(i).setVisibility(i == idx ? View.VISIBLE : View.GONE);
        for (int i = 0; i < tabBar.getChildCount(); i++) {
            TextView t = (TextView) tabBar.getChildAt(i);
            t.setTextColor(i == idx ? CYAN : MUTED);
            t.setBackground(bg(i == idx ? 0xFF141414 : BLACK, 0, 10));
            t.setSelected(i == idx);
        }
        if (idx != 3) deadman = false;
        if (idx == 5 && lidarFrame == null) {
            lidarFrame = LidarMap.mockFrame(System.currentTimeMillis(), 42L);
            if (lidarView != null) lidarView.frame = lidarFrame;
            refreshLidar();
        }
        refresh();
    }

    private void log(String m) {
        if (logTv == null) return;
        logTv.append(new SimpleDateFormat("HH:mm:ss", Locale.US).format(new Date())
                + " " + m + "\n");
    }

    private void refresh() {
        if (statusTv == null) return;
        statusTv.setText(latched ? "■ E-STOP LATCHED (local only)"
                : robotConnected ? "● VALIDATED live link — motion gated (UNLOCK + dead-man)"
                : "○ OFFLINE — SIM autonomy ready; connect robot on Home");
        statusTv.setTextColor(latched ? RED : robotConnected ? GREEN : MUTED);
        if (battTv != null) battTv.setText(robotConnected?"Battery/telemetry: see log topics below (live)":"Battery — connect robot (Home) for live telemetry");
        if (twinSensesTv != null) twinSensesTv.setText(TwinAgent.sensesLine(currentSenses()));
        if (estopBtn != null) {
            estopBtn.setText(latched ? "E-STOP LATCHED — tap twice to reset"
                    : "E-STOP (local latch)");
            estopBtn.setTextColor(latched ? RED : TEXT);
        }
    }

    private void stubConnect() {
        if (robotConnected) { web.evaluateJavascript("disconnectRobot()",null); robotConnected=false; connTv.setText("Disconnected."); refresh(); return; }
        String ip = prefs.getString("ip","192.168.12.1");
        connTv.setText("Connecting WebRTC to "+ip+" (close official Unitree app first — one client). Firmware 1.1.12 = data2=2 expected.");
        log("webrtc connect "+ip);
        web.evaluateJavascript("startConnect()",null);
    }
    private String safeAes(){try{return secure.get("aes-key");}catch(Exception e){return null;}}
    public class Bridge {
        @JavascriptInterface public String md5(String s){ try{return RobotLink.md5B64(s);}catch(Exception e){return "";} }
        @JavascriptInterface public void signal(String offerJson){
            String ip=prefs.getString("ip","192.168.12.1");
            new Thread(()->{ try{
                RobotLink.Result r=RobotLink.signal(ip,offerJson,safeAes());
                ui.post(()->{ connTv.setText("Signaling OK data2="+r.data2+" path="+r.path+" — ICE/DTLS…"); log("signaling ok data2="+r.data2);
                    web.evaluateJavascript("setAnswer("+JSONObject.quote(r.answerSdp)+")",null); });
            }catch(Exception e){ ui.post(()->{ connTv.setText("Connect failed: "+e.getMessage()+"\nCheck: same Wi-Fi as dog, IP correct (Pair tab discover), official app closed."); log("connect fail"); }); } }).start();
        }
        @JavascriptInterface public void onEvent(String j){
            ui.post(()->{ try{ JSONObject o=new JSONObject(j); String k=o.optString("k");
                if(k.equals("validated")){ robotConnected=true; connTv.setText("● VALIDATED live link. Telemetry/LiDAR subscribing. Motion still gated until unlock in Drive."); twinJournal("link","VALIDATED live link"); }
                if(k.equals("topic")) { log(o.optString("topic")+" "+o.optString("data"));
                    twinTopics++; twinLastTopic=o.optString("topic");
                    try{ JSONObject d=new JSONObject(o.optString("data"));
                        if(d.has("bms_state")) twinBattery=d.getJSONObject("bms_state").optInt("soc",-1)>=0?d.getJSONObject("bms_state").optInt("soc"):twinBattery;
                        if(d.has("battery")) twinBattery=d.optInt("battery");
                        if(d.has("mode")) twinMode=String.valueOf(d.optInt("mode"));
                        if(d.has("gait_type")) twinGait=String.valueOf(d.optInt("gait_type"));
                    }catch(Exception ignored){} }
                if(k.equals("lidar")) { log("lidar binary frames="+o.optInt("frames")+" bytes="+o.optInt("bytes")+"/s");
                    twinLidarFps=o.optInt("frames"); twinLidarBytes=o.optInt("bytes");
                    if(lidarStatsTv!=null) lidarStatsTv.setText("LIVE LiDAR binary: "+o.optInt("frames")+" frames, "+o.optInt("bytes")+" B/s (decoder pending capture)"); }
                if(k.equals("video")) { log("video track live"); twinVideo=true; }
                if(k.equals("status")) log(o.optString("m"));
                refresh();
            }catch(Exception ignored){} });
        }
    }
    private void intent(double vx, double vy, double w, String src) {
        double cvx = Governor.clamp(vx, capV), cvy = Governor.clamp(vy, capV);
        double cw = Governor.clamp(w, capW);
        String verdict = Governor.verdict(latched, deadman, robotConnected);
        if (driveTv != null) driveTv.setText(String.format(Locale.US,
                "%s vx=%.2f vy=%.2f w=%.2f\ncaps %.2f m/s / %.2f rad/s → "
                + "%.2f / %.2f / %.2f\n%s", src, vx, vy, w, capV, capW,
                cvx, cvy, cw, verdict));
        log("intent " + src + " " + verdict);
        if (robotConnected && motionUnlocked && !latched && deadman) {
            long now=System.currentTimeMillis();
            if (now-lastMoveMs>=100) { lastMoveMs=now;
                web.evaluateJavascript(String.format(Locale.US,"move(%.3f,%.3f,%.3f)",cvx,cvy,cw),null); }
        }
    }

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        try {
            buildUi();
        } catch (Throwable t) {
            // Last-resort launch guard: show the failure instead of a
            // silent crash-to-home-screen (Nothing OS gives no detail).
            TextView err = new TextView(this);
            err.setBackgroundColor(BLACK); err.setTextColor(RED);
            err.setTextSize(16); err.setPadding(dp(20), dp(40), dp(20), dp(20));
            err.setText("XYQEN Go v2.0 failed to start.\n\n"
                    + t.getClass().getSimpleName() + ": " + t.getMessage()
                    + "\n\nScreenshot this and send it to Twin. "
                    + "No robot command was sent.");
            setContentView(err);
        }
    }

    private void buildUi() {
        prefs = getSharedPreferences("xyqen-go", MODE_PRIVATE);
        try {
            fontBold = Typeface.createFromAsset(getAssets(), "fonts/DejaVuSans-Bold.ttf");
            fontBody = Typeface.createFromAsset(getAssets(), "fonts/DejaVuSans.ttf");
        } catch (Exception ignored) { }
        secure = new SecureStore(this);
        latched = prefs.getBoolean("estop-latched", false);
        capV = sanitizeCap(prefs.getFloat("cap-v", (float) Governor.CAP_V), Governor.CAP_V);
        capW = sanitizeCap(prefs.getFloat("cap-w", (float) Governor.CAP_W), Governor.CAP_W);
        mode = prefs.getString("mode", "LocalSTA");
        if (!"LocalAP".equals(mode) && !"LocalSTA".equals(mode)) mode = "LocalSTA";

        LinearLayout shell = new LinearLayout(this);
        shell.setOrientation(LinearLayout.VERTICAL);
        shell.setBackgroundColor(BLACK);
        LinearLayout head = new LinearLayout(this);
        head.setOrientation(LinearLayout.VERTICAL);
        head.setPadding(dp(14), dp(14), dp(14), dp(4));
        TextView title = tv("XYQEN Go  ·  Twin", 27, TEXT);
        if (fontBold != null) title.setTypeface(fontBold);
        head.addView(title);
        head.addView(tv("v2.0 final · Autonomous Twin, supervised, hard "
                + "nonviolence · real motion gated T0–T5 · LAN only", 12, AMBER));
        statusTv = tv("", 13, MUTED);
        statusTv.setPadding(dp(10), dp(8), dp(10), dp(8));
        statusTv.setBackground(bg(0xFF101010, BORDER, 999));
        head.addView(statusTv);
        shell.addView(head);
        pages = new FrameLayout(this);
        shell.addView(pages, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        buildHome(); buildTwin(); buildPair(); buildDrive(); buildCamera(); buildLidar(); buildPatrol(); buildSettings();
        tabBar = new LinearLayout(this);
        tabBar.setOrientation(LinearLayout.HORIZONTAL);
        tabBar.setPadding(dp(6), dp(6), dp(6), dp(10));
        tabBar.setBackgroundColor(BLACK);
        for (int i = 0; i < TABS.length; i++) {
            final int idx = i;
            String[] icons = {"⌂","◉","⬡","✥","▣","≋","◎","⚙"};
            TextView t = tv(icons[i] + "\n" + TABS[i], 11, MUTED);
            t.setGravity(Gravity.CENTER);
            t.setPadding(0, dp(12), 0, dp(12));
            t.setMinHeight(dp(48));
            t.setContentDescription(TABS[i] + " tab");
            t.setOnClickListener(v -> show(idx));
            tabBar.addView(t, new LinearLayout.LayoutParams(0,
                    ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        }
        shell.addView(tabBar);
        setContentView(shell);
        show(0);
        log("app start v2.0");
        ui.postDelayed(new Runnable() {
            @Override public void run() {
                if (robotConnected && batt > 5) batt -= 0.1;
                refresh(); ui.postDelayed(this, 5000);
            }
        }, 5000);
    }

    private void buildHome() {
        LinearLayout root = page();
        root.addView(assetImage("renders/hero0.jpg", 190));
        LinearLayout c = card(root, "Robot");
        battTv = tv("", 14, TEXT); c.addView(battTv);
        c.addView(tv("Go2 Air (owner unit) · firmware unknown until T0–T5\n"
                + "Telemetry source: none yet — simulated, labeled.", 13, MUTED));
        LinearLayout link = card(root, "Connection — WebRTC (gated)");
        connTv = tv("Offline. Pair tab provisions Wi-Fi over BLE; handoff "
                + "probe checks LAN signaling ports. Real WebRTC motion "
                + "stays refused until T0–T11 gates pass.", 13, MUTED);
        link.addView(connTv);
        Button conn = btn("Connect robot (WebRTC)", CYAN);
        conn.setOnClickListener(v -> {
            stubConnect();
            conn.setText(robotConnected ? "Connect robot (WebRTC)" : "Disconnect");
        });
        link.addView(conn);
        LinearLayout wiz = card(root, "T0–T5 test wizard");
        wiz.addView(tv("T0 dog stationary clear area, you present, official app closed\nT1 Pair: Discover IP (multicast) or enter router IP, AES key only if data2=3\nT2 Home: Connect → expect Signaling OK data2=2 → VALIDATED\nT3 Camera: video live · Home log: lowstate/sportmodestate topics\nT4 LiDAR tab: live binary frames/s counting\nT5 Screenshot log + send Twin. Motion unlock only after T0–T5 pass.", 13, TEXT));
        LinearLayout safety = card(root, "Safety");
        safety.addView(tv("Governor sole motion egress, caps 0.6 m/s / "
                + "0.8 rad/s hard max. Phone holds no motion token. "
                + "E-stop here is a local latch, not the robot stop.", 13, MUTED));
        estopBtn = btn("E-STOP (local latch)", TEXT);
        estopBtn.setOnClickListener(v -> {
            if (web!=null) web.evaluateJavascript("stopMove()",null);
            if (!latched) {
                latched = true; deadman = false;
                prefs.edit().putBoolean("estop-latched", true).apply();
                log("E-STOP latched (local)");
            } else {
                long now = System.currentTimeMillis();
                if (now - resetArmMs < 3000) {
                    latched = false;
                    prefs.edit().putBoolean("estop-latched", false).apply();
                    log("E-STOP reset (two-step)");
                } else { resetArmMs = now; log("E-STOP reset armed"); }
            }
            refresh();
        });
        safety.addView(estopBtn);
        LinearLayout logCard = card(root, "Event log (local, no secrets)");
        logTv = tv("", 12, MUTED); logCard.addView(logTv);
    }


    // ---------- Twin tab: embodied agent mode ----------
    private TwinAgent.Senses currentSenses() {
        TwinAgent.Senses s;
        if (mockExplore) {
            s = TwinAgent.mockSenses(twinTick);
        } else {
            s = new TwinAgent.Senses();
            s.connected = robotConnected; s.validated = robotConnected;
            s.battery = twinBattery; s.mode = twinMode; s.gait = twinGait;
            s.lidarFps = twinLidarFps; s.lidarBytes = twinLidarBytes;
            s.videoLive = twinVideo; s.topics = twinTopics;
            s.lastTopic = twinLastTopic;
        }
        s.estopped = latched; s.unlocked = motionUnlocked; s.deadman = deadman;
        return s;
    }

    private void twinJournal(String kind, String text) {
        if (prefs == null) return;
        String stamp = new SimpleDateFormat("MM-dd HH:mm:ss", Locale.US).format(new Date());
        String entry = stamp + " [" + kind + "] " + text + " | "
                + TwinAgent.sensesLine(currentSenses()) + "\n";
        String old = prefs.getString("twin-journal", "");
        String all = entry + old;
        if (all.length() > 20000) all = all.substring(0, 20000);
        prefs.edit().putString("twin-journal", all).apply();
        if (twinJournalTv != null) twinJournalTv.setText(all);
    }

    private void twinAppend(String who, String text) {
        if (twinChatTv != null) twinChatTv.append(who + ": " + text + "\n\n");
    }

    private void twinSay(String userText) {
        if (userText == null || userText.trim().isEmpty()) return;
        twinAppend("You", userText.trim());
        TwinAgent.Reply r = TwinAgent.respond(userText, currentSenses(), twinTick);
        twinAppend("Twin", r.text);
        twinJournal("chat:" + r.intent, userText.trim());
        pendingProposal = r.proposal;
        if (twinProposalTv != null) {
            twinProposalTv.setText(pendingProposal == null
                    ? "No pending tool proposal."
                    : "Pending: " + pendingProposal.label + " [gate: "
                      + pendingProposal.gate + "]"
                      + (pendingProposal.gate.equals("drive")
                         ? " — UNLOCK in Drive, hold dead-man there or here, then Confirm."
                         : pendingProposal.gate.equals("confirm")
                         ? " — tap Confirm to send."
                         : " — proposal/read only, Confirm just logs it."));
        }
        if (twinConfirmBtn != null)
            twinConfirmBtn.setEnabled(pendingProposal != null);
        // Stop executes immediately, no confirm: anyone can stop.
        if (pendingProposal != null && pendingProposal.tool.equals("stop"))
            executeProposal();
        if (twinSpeak && tts != null)
            tts.speak(r.text, TextToSpeech.QUEUE_FLUSH, null, "twin");
        refresh();
    }

    private void executeProposal() {
        if (pendingProposal == null) return;
        TwinAgent.Proposal prop = pendingProposal;
        String block = TwinAgent.gateBlockReason(prop, currentSenses());
        if (block != null) {
            twinAppend("Twin", "Gate blocked that: " + block
                    + ". Nothing sent.");
            twinJournal("gate-block", prop.label + " — " + block);
            return;
        }
        pendingProposal = null;
        if (twinConfirmBtn != null) twinConfirmBtn.setEnabled(false);
        if (twinProposalTv != null)
            twinProposalTv.setText("Executed/logged: " + prop.label);
        twinJournal("execute", prop.label + (mockExplore ? " (MOCK)" : ""));
        log("twin execute " + prop.tool);
        if (prop.tool.equals("stop")) {
            motionUnlocked = false; deadman = false;
            if (web != null) web.evaluateJavascript("stopMove()", null);
            twinAppend("Twin", "Stopped and locked.");
            refresh(); return;
        }
        if (mockExplore) {
            twinAppend("Twin", "MOCK executed: " + prop.label
                    + ". Nothing real moved.");
            return;
        }
        if (prop.sport != 0 && web != null) {
            web.evaluateJavascript("sport(" + prop.sport + ",{})", null);
            twinAppend("Twin", "Sent: " + prop.label + ". Watch the body.");
        } else if (prop.gate.equals("drive") && web != null) {
            // Capped step: repeat move while dead-man held, max ~1.2 s,
            // then Move(0)+StopMove. Release/estop aborts instantly.
            twinExecuting = true;
            final long end = System.currentTimeMillis() + 1200;
            final Runnable[] step = new Runnable[1];
            step[0] = () -> {
                if (!deadman || latched || !motionUnlocked
                        || System.currentTimeMillis() > end) {
                    twinExecuting = false; deadman = false;
                    web.evaluateJavascript("stopMove()", null);
                    twinAppend("Twin", "Step done/stopped: " + prop.label);
                    twinJournal("drive-end", prop.label);
                    return;
                }
                web.evaluateJavascript(String.format(Locale.US,
                        "move(%.3f,%.3f,%.3f)", prop.x, prop.y, prop.z), null);
                ui.postDelayed(step[0], 150);
            };
            step[0].run();
        } else {
            twinAppend("Twin", "Logged proposal: " + prop.label
                    + ". Nothing moves on a proposal.");
        }
        refresh();
    }


    private Autonomy.Perception autoPerception() {
        Autonomy.Perception p = new Autonomy.Perception();
        p.mock = autoSim; p.validated = autoSim || robotConnected;
        p.t0t5Pass = false; p.obstacleKnown = autoSim;
        p.battery = autoSim ? (int) autoBatt : twinBattery;
        p.lidarAgeMs = autoSim ? 50L : (twinLidarFps != null ? 100L : null);
        p.x = autoX; p.y = autoY; p.heading = autoHeading;
        p.geoR = 5;
        double[][] obs = {{2,1,0.4},{-2,-1.5,0.4},{1,-2.5,0.35}};
        double nearest = 9, nb = 0;
        for (double[] o : obs) {
            double d = Math.hypot(o[0]-autoX, o[1]-autoY) - o[2];
            if (d < nearest) { nearest = d; nb = Math.atan2(o[1]-autoY, o[0]-autoX); }
        }
        p.nearestObstacleM = autoSim ? nearest : null; p.obstacleBearing = nb;
        if (autoSim && autoPerson != null) {
            p.personM = Math.hypot(autoPerson[0]-autoX, autoPerson[1]-autoY);
            p.personBearing = Math.atan2(autoPerson[1]-autoY, autoPerson[0]-autoX);
            p.motionDetected = true;
        }
        if (autoSim && autoAnimal != null) {
            p.animalM = Math.hypot(autoAnimal[0]-autoX, autoAnimal[1]-autoY);
            p.animalBearing = Math.atan2(autoAnimal[1]-autoY, autoAnimal[0]-autoX);
            p.motionDetected = true;
        }
        p.supervisorPresent = autoSupervisor;
        p.heartbeatAgeMs = autoSupervisor ? 100L : 99999L;
        p.unlocked = motionUnlocked; p.deadman = deadman; p.estopped = latched;
        return p;
    }

    private void startAutonomy(String mode) {
        Autonomy.Decision d = autonomy.start(mode, autoPerception());
        autoTv.setText("Twin [" + d.state + "]: " + d.say + " [" + d.reason + "]");
        twinJournal("autonomy-start", mode + ": " + d.reason);
        playCue(autonomy.running() ? "start" : "battery");
        autoRunning = autonomy.running();
        if (autoRunning) ui.postDelayed(new Runnable() {
            @Override public void run() {
                if (!autoRunning || !autonomy.running()) return;
                Autonomy.Decision dec = autonomy.step(autoPerception());
                if (autoSim) {
                    double dt = 0.25, c = Math.cos(autoHeading), s = Math.sin(autoHeading);
                    autoX += (dec.vx * c - dec.vy * s) * dt;
                    autoY += (dec.vx * s + dec.vy * c) * dt;
                    autoHeading += dec.vz * dt;
                    autoBatt = Math.max(0, autoBatt - 0.01);
                    for (double[] b : new double[][]{autoPerson, autoAnimal})
                        if (b != null) { b[0] += b[2] * dt; b[1] += b[3] * dt; }
                    if (autoPerson != null && Math.hypot(autoPerson[0], autoPerson[1]) > 6)
                        autoPerson = null;
                }
                // Real velocity path unreachable until gates pass; when
                // they do, Governor + dead-man re-check before any send.
                autoTv.setText("Twin [" + dec.state + "/" + dec.action + "]: "
                        + dec.say + " [" + dec.reason + "] pos "
                        + String.format("%.1f,%.1f", autoX, autoY));
                if (dec.alert) { twinJournal("perimeter-alert", dec.say); playCue("alert"); }
                if (dec.state.equals("yield")) playCue("yield");
                if (dec.state.equals("retreat")) playCue("retreat");
                ui.postDelayed(this, 250);
            }
        }, 250);
    }

    private void buildTwin() {
        LinearLayout root = page();
        LinearLayout head = card(root, "Twin — embodied mode");
        head.addView(tv("Twin loaded into the robot body as on-device "
                + "software: telemetry/video/LiDAR are my senses, tools are "
                + "gated, journal remembers. No consciousness claim, no cloud "
                + "brain, never moves unattended. \"Stop\" always works.",
                13, AMBER));
        twinSensesTv = tv("", 13, CYAN); head.addView(twinSensesTv);
        twinMockBtn = btn("Mock Explore: OFF (offline rehearsal)", TEXT);
        twinMockBtn.setOnClickListener(v -> {
            mockExplore = !mockExplore;
            twinMockBtn.setText(mockExplore
                    ? "Mock Explore: ON — MOCK senses, nothing real moves"
                    : "Mock Explore: OFF (offline rehearsal)");
            twinJournal("mock", mockExplore ? "mock explore ON" : "mock explore OFF");
            twinSay(mockExplore ? "hello twin" : "status");
        });
        head.addView(twinMockBtn);

        LinearLayout chat = card(root, "Talk to Twin");
        twinChatTv = tv("", 14, TEXT); chat.addView(twinChatTv);
        twinInput = field("Say: look around / status / stand / forward / patrol / explore", false);
        chat.addView(twinInput);
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        Button send = btn("Send", CYAN);
        send.setOnClickListener(v -> {
            String t = twinInput.getText().toString();
            twinInput.setText(""); twinSay(t);
        });
        Button mic = btn("🎤 Voice", TEXT);
        mic.setOnClickListener(v -> startVoice());
        twinSpeakBtn = btn("Speak replies: OFF", TEXT);
        twinSpeakBtn.setOnClickListener(v -> {
            twinSpeak = !twinSpeak;
            twinSpeakBtn.setText(twinSpeak ? "Speak replies: ON" : "Speak replies: OFF");
            if (twinSpeak && tts == null)
                tts = new TextToSpeech(this, st -> { });
        });
        for (Button b : new Button[]{send, mic, twinSpeakBtn})
            row.addView(b, new LinearLayout.LayoutParams(0,
                    ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        chat.addView(row);
        LinearLayout chips = new LinearLayout(this);
        chips.setOrientation(LinearLayout.HORIZONTAL);
        for (String q : new String[]{"Look around", "Status", "Stand", "Patrol"}) {
            Button b = btn(q, TEXT);
            b.setOnClickListener(v -> twinSay(q));
            chips.addView(b, new LinearLayout.LayoutParams(0,
                    ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        }
        chat.addView(chips);
        LinearLayout chips2 = new LinearLayout(this);
        chips2.setOrientation(LinearLayout.HORIZONTAL);
        for (String q : new String[]{"Explore", "Forward", "Sit", "Stop"}) {
            Button b = btn(q, q.equals("Stop") ? RED : TEXT);
            b.setOnClickListener(v -> twinSay(q));
            chips2.addView(b, new LinearLayout.LayoutParams(0,
                    ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        }
        chat.addView(chips2);

        LinearLayout gate = card(root, "Tool gate");
        twinProposalTv = tv("No pending tool proposal.", 13, TEXT);
        gate.addView(twinProposalTv);
        Button dm = btn("HOLD — dead-man (for drive proposals)", AMBER);
        dm.setOnTouchListener((v, e) -> {
            if (e.getAction() == MotionEvent.ACTION_DOWN) {
                deadman = !latched && motionUnlocked;
                dm.setText(deadman ? "DEAD-MAN HELD — tap Confirm now"
                        : "HOLD — dead-man (UNLOCK in Drive first)");
            } else if (e.getAction() == MotionEvent.ACTION_UP
                    || e.getAction() == MotionEvent.ACTION_CANCEL) {
                // Keep deadman through the Confirm tap: Confirm checks it,
                // the step loop aborts on release after execute starts.
                ui.postDelayed(() -> {
                    if (!twinExecuting) deadman = false;
                }, 4000);
                dm.setText("HOLD — dead-man (for drive proposals)");
            }
            refresh(); return true;
        });
        gate.addView(dm);
        twinConfirmBtn = btn("Confirm tool", GREEN);
        twinConfirmBtn.setEnabled(false);
        twinConfirmBtn.setOnClickListener(v -> executeProposal());
        gate.addView(twinConfirmBtn);
        gate.addView(tv("Posture (stand/sit/damp): confirm only. Drive: "
                + "UNLOCK (Drive tab) + dead-man + confirm, caps 0.6/0.8. "
                + "Patrol/explore: proposals, never auto-run.", 12, MUTED));


        LinearLayout auto = card(root, "Autonomous Twin — supervised");
        auto.addView(tv("My own decisions in a controlled environment: "
                + "perimeter watch, patrol, curiosity explore — geofence, "
                + "stop-bubble (FreeAvoid off on Air), battery/weather "
                + "gates. HARD NONVIOLENCE: never chase/ram/contact people "
                + "or animals; yield, retreat, de-escalate. Supervised "
                + "only, you present. SIM runs the full loop; real motion "
                + "gated until T0-T5 + obstacle perception. No unattended "
                + "guard duty.", 13, AMBER));
        mapIv = assetImage("maps/yard.jpg", 220); auto.addView(mapIv);
        Button mapBtn = btn("Environment map: yard (tap to change)", TEXT);
        mapBtn.setOnClickListener(v -> {
            mapIdx = (mapIdx + 1) % MAPS.length;
            setAssetImage(mapIv, "maps/" + MAPS[mapIdx] + ".jpg");
            mapBtn.setText("Environment map: " + MAPS[mapIdx] + " (tap to change)");
        });
        auto.addView(mapBtn);
        scenarioIv = assetImage("scenarios/first-yard.jpg", 150); auto.addView(scenarioIv);
        scenarioTv = tv("Training scenario: first-yard", 13, CYAN); auto.addView(scenarioTv);
        Button scenBtn = btn("Next training scenario", TEXT);
        scenBtn.setOnClickListener(v -> {
            scenarioIdx = (scenarioIdx + 1) % SCENARIOS.length;
            setAssetImage(scenarioIv, "scenarios/" + SCENARIOS[scenarioIdx] + ".jpg");
            scenarioTv.setText("Training scenario: " + SCENARIOS[scenarioIdx]
                    + " (supervised, nonviolence)");
            playCue("curiosity");
        });
        auto.addView(scenBtn);
        autoTv = tv("Twin: Idle. Pick a mode — I'll take it from there.", 13, CYAN);
        auto.addView(autoTv);
        LinearLayout arow = new LinearLayout(this);
        arow.setOrientation(LinearLayout.HORIZONTAL);
        for (String m : new String[]{"perimeter", "patrol", "explore"}) {
            Button b = btn(m, TEXT);
            b.setOnClickListener(v -> startAutonomy(m));
            arow.addView(b, new LinearLayout.LayoutParams(0,
                    ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        }
        auto.addView(arow);
        LinearLayout arow2 = new LinearLayout(this);
        arow2.setOrientation(LinearLayout.HORIZONTAL);
        Button apause = btn("Pause", RED);
        apause.setOnClickListener(v -> {
            autoRunning = false;
            Autonomy.Decision d = autonomy.pause("paused by operator");
            autoTv.setText("Twin: " + d.say);
            twinJournal("autonomy", "paused");
        });
        Button aperson = btn("Sim: person in", GREEN);
        aperson.setOnClickListener(v -> {
            autoPerson = new double[]{4, 0, -0.45, 0.05};
            autoTv.setText("Twin: Someone is coming in — watch me yield, never chase.");
        });
        Button asim = btn("SIM: ON", TEXT);
        asim.setOnClickListener(v -> {
            autoSim = !autoSim;
            asim.setText(autoSim ? "SIM: ON" : "SIM: OFF (real, gated)");
        });
        for (Button b : new Button[]{apause, aperson, asim})
            arow2.addView(b, new LinearLayout.LayoutParams(0,
                    ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        auto.addView(arow2);

        LinearLayout journal = card(root, "Exploration journal (on-device)");
        twinJournalTv = tv(prefs.getString("twin-journal", "Empty. Talk to Twin."),
                12, MUTED);
        journal.addView(twinJournalTv);
        LinearLayout jrow = new LinearLayout(this);
        jrow.setOrientation(LinearLayout.HORIZONTAL);
        Button share = btn("Share journal", TEXT);
        share.setOnClickListener(v -> {
            android.content.Intent i = new android.content.Intent(
                    android.content.Intent.ACTION_SEND);
            i.setType("text/plain");
            i.putExtra(android.content.Intent.EXTRA_SUBJECT,
                    "XYQEN Go Twin exploration journal");
            i.putExtra(android.content.Intent.EXTRA_TEXT,
                    prefs.getString("twin-journal", ""));
            startActivity(android.content.Intent.createChooser(i, "Share journal"));
        });
        Button clear = btn("Clear journal", RED);
        clear.setOnClickListener(v -> {
            prefs.edit().remove("twin-journal").apply();
            twinJournalTv.setText("Cleared.");
        });
        jrow.addView(share, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        jrow.addView(clear, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        journal.addView(jrow);

        // Mock senses ticker + greeting.
        ui.postDelayed(new Runnable() {
            @Override public void run() {
                if (mockExplore) { twinTick++; refresh(); }
                ui.postDelayed(this, 4000);
            }
        }, 4000);
        twinAppend("Twin", "Loaded. Connect the body on Home, or turn on "
                + "Mock Explore and say \"look around\".");
    }

    private void startVoice() {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO)
                != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 42);
            twinAppend("Twin", "Grant mic permission, then tap Voice again.");
            return;
        }
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            twinAppend("Twin", "No speech recognizer on this phone — type instead.");
            return;
        }
        if (recognizer == null) {
            recognizer = SpeechRecognizer.createSpeechRecognizer(this);
            recognizer.setRecognitionListener(new RecognitionListener() {
                public void onReadyForSpeech(Bundle p) { }
                public void onBeginningOfSpeech() { }
                public void onRmsChanged(float r) { }
                public void onBufferReceived(byte[] b) { }
                public void onEndOfSpeech() { }
                public void onError(int e) {
                    twinAppend("Twin", "Voice error " + e + " — type instead.");
                }
                public void onResults(Bundle b) {
                    java.util.ArrayList<String> r = b.getStringArrayList(
                            SpeechRecognizer.RESULTS_RECOGNITION);
                    if (r != null && !r.isEmpty()) twinSay(r.get(0));
                }
                public void onPartialResults(Bundle b) { }
                public void onEvent(int t, Bundle p) { }
            });
        }
        android.content.Intent i = new android.content.Intent(
                RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
        i.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
        i.putExtra(RecognizerIntent.EXTRA_PROMPT, "Talk to Twin");
        recognizer.startListening(i);
        twinAppend("Twin", "Listening…");
    }

    // ---------- Pair tab: BLE discovery + provisioning + handoff ----------
    private String[] blePermissions() {
        if (Build.VERSION.SDK_INT >= 31)
            return new String[]{Manifest.permission.BLUETOOTH_SCAN,
                    Manifest.permission.BLUETOOTH_CONNECT};
        return new String[]{Manifest.permission.ACCESS_FINE_LOCATION};
    }

    private boolean hasBlePerms() {
        for (String p : blePermissions())
            if (checkSelfPermission(p) != PackageManager.PERMISSION_GRANTED) return false;
        return true;
    }

    private BluetoothAdapter adapter() {
        BluetoothManager bm = (BluetoothManager) getSystemService(Context.BLUETOOTH_SERVICE);
        return bm == null ? null : bm.getAdapter();
    }

    private final ScanCallback scanCb = new ScanCallback() {
        @Override public void onScanResult(int type, ScanResult r) {
            BluetoothDevice d = r.getDevice();
            String name = null;
            try { name = d.getName(); } catch (SecurityException ignored) {}
            if (name == null && r.getScanRecord() != null)
                name = r.getScanRecord().getDeviceName();
            String key = d.getAddress();
            if (!found.containsKey(key)) {
                found.put(key, d);
                final String label = (name == null ? "Go2 (unnamed)" : name)
                        + " · " + r.getRssi() + " dBm";
                ui.post(() -> {
                    Button b = btn(label, TEXT);
                    b.setOnClickListener(v -> {
                        selected = d;
                        pairTv.setText("Selected " + label
                                + "\nSerial display only if read during pairing; "
                                + "never stored/logged.");
                        log("ble device selected");
                    });
                    deviceList.addView(b);
                });
            }
        }
        @Override public void onScanFailed(int err) {
            scanning = false;
            ui.post(() -> {
                scanBtn.setText("Scan for Go2 (BLE)");
                pairTv.setText("Scan failed (code " + err + "). Bluetooth on? "
                        + "Location services on (older Android)? Robot in pairing mode?");
            });
        }
    };

    private void toggleScan() {
        BluetoothAdapter a = adapter();
        if (a == null) { pairTv.setText("No Bluetooth adapter."); return; }
        if (!a.isEnabled()) { pairTv.setText("Bluetooth is off — turn it on, retry."); return; }
        BluetoothLeScanner sc = a.getBluetoothLeScanner();
        if (sc == null) { pairTv.setText("BLE scanner unavailable."); return; }
        if (scanning) {
            sc.stopScan(scanCb); scanning = false;
            scanBtn.setText("Scan for Go2 (BLE)");
            return;
        }
        found.clear(); deviceList.removeAllViews(); selected = null;
        List<ScanFilter> filters = new ArrayList<>();
        filters.add(new ScanFilter.Builder()
                .setServiceUuid(ParcelUuid.fromString(BleProtocol.SERVICE_UUID)).build());
        ScanSettings settings = new ScanSettings.Builder()
                .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build();
        try {
            sc.startScan(filters, settings, scanCb);
        } catch (SecurityException e) {
            pairTv.setText("Bluetooth permission denied — grant Scan/Connect, retry.");
            return;
        }
        scanning = true;
        scanBtn.setText("Stop scan");
        pairTv.setText("Scanning for Go2 BLE service ffe0 (20s)… "
                + "Close vendor app; one client at a time.");
        log("ble scan start");
        ui.postDelayed(() -> { if (scanning) toggleScan(); }, 20000);
    }

    private void provision() {
        if (selected == null) { pairTv.setText("Scan and select your Go2 first."); return; }
        String keyHex = secure.get("ble-key"), ivHex = secure.get("ble-iv");
        if (keyHex == null || ivHex == null) {
            pairTv.setText("Save BLE key/IV first (Pair tab, secure storage).");
            return;
        }
        final byte[] key, iv;
        try {
            key = BleProtocol.hexToBytes(keyHex);
            iv = BleProtocol.hexToBytes(ivHex);
            // validate early for a clean error, no radio touched on bad input
            BleProtocol.validateCredential(ssidEt.getText().toString(), "SSID", 32);
            BleProtocol.validateCredential(passEt.getText().toString(), "password", 63);
            BleProtocol.validateCountry(countryEt.getText().toString().trim().toUpperCase(Locale.US));
        } catch (IllegalArgumentException e) {
            pairTv.setText("Input rejected: " + e.getMessage()
                    + "\nShell metacharacters are refused to protect the robot.");
            return;
        }
        new AlertDialog.Builder(this)
                .setTitle("Provision Wi-Fi over BLE?")
                .setMessage("Sends SSID/password to your robot over BLE "
                        + "(fixed firmware key — readable in radio range, "
                        + "so use a dedicated robot SSID). No cloud binding. "
                        + "Decline any firmware update. Owner present, "
                        + "robot stationary, area clear.")
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Provision", (d, w) -> {
                    if (scanning) toggleScan();
                    pairing = new BlePairing(this, new BlePairing.Listener() {
                        @Override public void onStatus(String m) { pairTv.setText(m); }
                        @Override public void onDone(boolean ok, String m) {
                            pairTv.setText((ok ? "✓ " : "✗ ") + m);
                            log("pairing " + (ok ? "accepted" : "failed"));
                            passEt.setText("");
                        }
                    });
                    try {
                        pairing.start(selected, ssidEt.getText().toString(),
                                passEt.getText().toString(),
                                countryEt.getText().toString().trim().toUpperCase(Locale.US),
                                key, iv);
                    } catch (IllegalArgumentException e) {
                        pairTv.setText("Rejected: " + e.getMessage());
                    } catch (SecurityException e) {
                        pairTv.setText("Bluetooth permission denied.");
                    }
                }).show();
    }

    private void handoffProbe() {
        String ip = ipEt.getText().toString().trim();
        if (!BleProtocol.isPrivateIp(ip)) {
            handoffTv.setText("Refused: robot IP must be LAN/private. No cloud/remote.");
            return;
        }
        prefs.edit().putString("ip", ip).apply();
        handoffTv.setText("Probing " + ip + " signaling ports 9991/8081 (TCP, 2s)…");
        new Thread(() -> {
            StringBuilder sb = new StringBuilder();
            for (int port : new int[]{9991, 8081}) {
                boolean open = false;
                try (Socket s = new Socket()) {
                    s.connect(new InetSocketAddress(ip, port), 2000);
                    open = true;
                } catch (Exception ignored) {}
                sb.append(port).append(open ? " OPEN" : " closed/timeout").append("\n");
            }
            final String out = sb.toString()
                    + "Open port = signaling reachable (claimed path), not "
                    + "proof of WebRTC/control. Motion still gated.";
            ui.post(() -> { handoffTv.setText(out); log("handoff probe done"); });
        }).start();
    }

    private void buildPair() {
        LinearLayout root = page();
        LinearLayout c = card(root, "1 · Discover (BLE)");
        c.addView(tv("Robot powered, stationary, pairing mode. Permissions "
                + "requested only for scan/connect; no location tracking.", 13, MUTED));
        scanBtn = btn("Scan for Go2 (BLE)", CYAN);
        scanBtn.setOnClickListener(v -> {
            if (!hasBlePerms()) {
                requestPermissions(blePermissions(), 41);
                pairTv.setText("Grant Bluetooth permissions, then scan again.");
            } else toggleScan();
        });
        c.addView(scanBtn);
        deviceList = new LinearLayout(this);
        deviceList.setOrientation(LinearLayout.VERTICAL);
        c.addView(deviceList);
        pairTv = tv("No device selected.", 13, MUTED);
        c.addView(pairTv);

        LinearLayout k = card(root, "2 · BLE key / IV (secure storage)");
        k.addView(tv("User-entered 32-hex each, encrypted with Android "
                + "Keystore, never hardcoded/logged/backed up. "
                + "Status checked when you save/provision.", 13, MUTED));
        keyEt = field("BLE AES key (32 hex)", true); k.addView(keyEt);
        ivEt = field("BLE AES IV (32 hex)", true); k.addView(ivEt);
        Button saveKey = btn("Save key/IV securely", CYAN);
        saveKey.setOnClickListener(v -> {
            try {
                byte[] kk = BleProtocol.hexToBytes(keyEt.getText().toString().trim());
                byte[] ii = BleProtocol.hexToBytes(ivEt.getText().toString().trim());
                if (kk.length != 16 || ii.length != 16)
                    throw new IllegalArgumentException("must be 16 bytes (32 hex) each");
                secure.put("ble-key", keyEt.getText().toString().trim().toLowerCase(Locale.US));
                secure.put("ble-iv", ivEt.getText().toString().trim().toLowerCase(Locale.US));
                keyEt.setText(""); ivEt.setText("");
                pairTv.setText("Key/IV saved to Keystore-encrypted storage.");
                log("ble key/iv saved (values not logged)");
            } catch (Exception e) {
                pairTv.setText("Key/IV rejected: " + e.getMessage());
            }
        });
        k.addView(saveKey);
        Button clearKey = btn("Clear saved key/IV", RED);
        clearKey.setOnClickListener(v -> {
            secure.clearBleKeyIv();
            pairTv.setText("Saved key/IV cleared.");
        });
        k.addView(clearKey);

        LinearLayout w = card(root, "3 · Wi-Fi provisioning (STA, LAN only)");
        w.addView(tv("Dedicated robot SSID recommended. Password used once, "
                + "never stored/logged. No cloud binding, decline OTA.", 13, MUTED));
        ssidEt = field("Wi-Fi SSID", false); w.addView(ssidEt);
        passEt = field("Wi-Fi password", true); w.addView(passEt);
        countryEt = field("Country code (US)", false);
        countryEt.setText("US"); w.addView(countryEt);
        Button prov = btn("Provision Wi-Fi over BLE", AMBER);
        prov.setOnClickListener(v -> provision());
        w.addView(prov);
        Button cancel = btn("Cancel pairing", TEXT);
        cancel.setOnClickListener(v -> { if (pairing != null) pairing.cancel(); });
        w.addView(cancel);

        LinearLayout a = card(root, "4 · WebRTC AES key (only data2=3)");
        a.addView(tv("Only needed fw>=1.1.15 data2=3: per-device dev.key 32-hex. fw 1.1.12 data2=2 automatic, leave blank. Keystore only, never logged.",13,MUTED));
        aesEt = field("AES key (32 hex)", true); a.addView(aesEt);
        Button saveAes = btn("Save AES key securely", CYAN);
        saveAes.setOnClickListener(v->{ String t=aesEt.getText().toString().trim();
            if(t.length()!=32){pairTv.setText("AES key must be 32 hex.");return;}
            try{secure.put("aes-key",t.toLowerCase(Locale.US));}catch(Exception e){pairTv.setText("Save failed: "+e.getMessage());return;} aesEt.setText(""); pairTv.setText("AES key saved."); log("aes key saved"); });
        a.addView(saveAes);
        LinearLayout h = card(root, "5 · LAN discovery + probe");
        h.addView(tv("After provisioning, find robot IP on your router, "
                + "probe signaling ports. Private IP only.", 13, MUTED));
        ipEt = field("Robot LAN IP", false);
        ipEt.setText(prefs.getString("ip", "192.168.12.1"));
        h.addView(ipEt);
        Button disc = btn("Discover robot IP (multicast)", CYAN);
        disc.setOnClickListener(v->{ handoffTv.setText("Discovering 231.1.1.1… same Wi-Fi required");
            new Thread(()->{ String ip=RobotLink.discover(4000);
                ui.post(()->{ if(ip!=null){ipEt.setText(ip);prefs.edit().putString("ip",ip).apply();handoffTv.setText("Found robot "+ip);} else handoffTv.setText("Not found. Enter IP from router/official app."); }); }).start(); });
        h.addView(disc);
        Button probe = btn("Probe LAN handoff", CYAN);
        probe.setOnClickListener(v -> handoffProbe());
        h.addView(probe);
        handoffTv = tv("Not probed.", 13, MUTED);
        h.addView(handoffTv);
    }

    private void buildDrive() {
        LinearLayout root = page();
        LinearLayout c = card(root, "Drive — gated real motion");
        c.addView(tv("Motion gated. After T0–T5 pass, type UNLOCK, hold dead-man, pad drives capped 0.6/0.8. Release = Move(0)+StopMove.", 13, AMBER));
        unlockEt = field("Type UNLOCK after T0-T5", false); c.addView(unlockEt);
        Button unl = btn("Unlock motion", AMBER);
        unl.setOnClickListener(v->{ motionUnlocked="UNLOCK".equals(unlockEt.getText().toString().trim()) && robotConnected && !latched;
            driveTv.setText(motionUnlocked?"MOTION UNLOCKED — clear area, dead-man required":"Unlock refused: need UNLOCK + live link + e-stop clear"); log("motion unlock="+motionUnlocked); });
        c.addView(unl);
        Button dm = btn("HOLD — dead-man", AMBER);
        dm.setOnTouchListener((v, e) -> {
            if (e.getAction() == MotionEvent.ACTION_DOWN) {
                deadman = !latched;
                dm.setText(deadman ? "DEAD-MAN HELD" : "HOLD — dead-man (e-stop!)");
            } else if (e.getAction() == MotionEvent.ACTION_UP
                    || e.getAction() == MotionEvent.ACTION_CANCEL) {
                deadman = false; dm.setText("HOLD — dead-man"); if(web!=null) web.evaluateJavascript("stopMove()",null);
                driveTv.setText("Dead-man released → governor stop intent.");
            }
            return true;
        });
        c.addView(dm);
        JoystickView joy = new JoystickView();
        joy.setContentDescription("Mock drive pad, intents discarded");
        c.addView(joy, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(240)));
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        for (String[] a : new String[][]{{"Stand","1004"},{"Sit","1009"},
                {"Stop","1003"},{"Damp","1001"}}) {
            Button b = btn(a[0], TEXT);
            b.setOnClickListener(v -> { intent(0,0,0,a[0]);
                if(robotConnected && motionUnlocked && !latched) web.evaluateJavascript("sport("+a[1]+",{})",null); });
            row.addView(b, new LinearLayout.LayoutParams(0,
                    ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        }
        c.addView(row);
        c.addView(tv("No tricks/pursuit/speed-up/follow/voice actuation. "
                + "Voice stop anyone-can-stop by design (future).", 12, MUTED));
        driveTv = tv("No intent yet.", 13, CYAN); c.addView(driveTv);
    }

    private void buildCamera() {
        LinearLayout root = page();
        LinearLayout c = card(root, "Camera — live WebRTC video");
        web = new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setMediaPlaybackRequiresUserGesture(false);
        web.addJavascriptInterface(new Bridge(), "Android");
        web.setBackgroundColor(BLACK);
        web.loadUrl("file:///android_asset/robot.html");
        c.addView(web, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(300)));
        FrameLayout frame = new FrameLayout(this);
        frame.setBackground(bg(0xFF0A0A0A, BORDER, 16));
        camTv = tv("Connect on Home; video appears above. Local only, no cloud/face ID.", 14, MUTED);
        camTv.setGravity(Gravity.CENTER);
        frame.addView(camTv, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        c.addView(frame, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(300)));
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        for (String s : new String[]{"Snapshot", "Record", "Night"}) {
            Button b = btn(s + " (mock)", TEXT);
            b.setOnClickListener(v -> {
                camTv.setText(s.toUpperCase(Locale.US)
                        + " [MOCK]\nNo frame source. Nothing captured.");
                log("camera " + s + " mock");
            });
            row.addView(b, new LinearLayout.LayoutParams(0,
                    ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        }
        c.addView(row);
    }


    // ---------- LiDAR tab: point mapping (MOCK cloud, labeled) ----------
    private void refreshLidar() {
        if (lidarStatsTv == null) return;
        long now = System.currentTimeMillis();
        LidarMap.Frame f = lidarFrame;
        if (lidarSimMode == 1 && f != null)
            f = new LidarMap.Frame(f.points, now - 4000, true);
        if (lidarSimMode == 2)
            f = new LidarMap.Frame(new ArrayList<>(), now, true);
        LidarMap.Stats st = LidarMap.stats(f, now);
        lidarWarnTv.setText(LidarMap.warning(st.freshness));
        lidarWarnTv.setTextColor(st.freshness == LidarMap.Freshness.FRESH ? AMBER : RED);
        lidarStatsTv.setText(LidarMap.statsLine(st, 7)
                + "\nSource: synthetic mock room — NOT Go2 L2 data.");
        if (lidarView != null) {
            lidarView.frame = (lidarSimMode == 2) ? f : lidarFrame;
            lidarView.stale = st.freshness != LidarMap.Freshness.FRESH;
            lidarView.invalidate();
        }
    }

    private void buildLidar() {
        // Mock frame generated lazily on first LiDAR tab open, so
        // startup never pays for (or crashes in) point-cloud code.
        LinearLayout root = page();
        LinearLayout c = card(root, "LiDAR point map [MOCK — no sensor source]");
        c.addView(tv("Synthetic room cloud. Drag to rotate, pinch or "
                + "buttons to zoom. Real L2 voxel stream is gated "
                + "behind T5 measurement; nothing here is real LiDAR.",
                13, AMBER));
        lidarWarnTv = tv("", 13, AMBER); c.addView(lidarWarnTv);
        lidarView = new LidarView();
        lidarView.frame = lidarFrame;
        lidarView.setContentDescription(
                "Mock 3D LiDAR point cloud, synthetic room, not real sensor data");
        c.addView(lidarView, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(340)));
        lidarStatsTv = tv("", 13, CYAN); c.addView(lidarStatsTv);

        LinearLayout row1 = new LinearLayout(this);
        row1.setOrientation(LinearLayout.HORIZONTAL);
        String[] labels1 = {"◀ Rotate", "Rotate ▶", "Zoom +", "Zoom −"};
        for (int i = 0; i < labels1.length; i++) {
            final int k = i;
            Button b = btn(labels1[i], TEXT);
            b.setOnClickListener(v -> {
                if (k == 0) lidarView.yaw -= 0.35;
                if (k == 1) lidarView.yaw += 0.35;
                if (k == 2) lidarView.zoom = LidarMap.clampZoom(lidarView.zoom * 1.25);
                if (k == 3) lidarView.zoom = LidarMap.clampZoom(lidarView.zoom / 1.25);
                lidarView.invalidate();
            });
            row1.addView(b, new LinearLayout.LayoutParams(0,
                    ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        }
        c.addView(row1);
        LinearLayout row2 = new LinearLayout(this);
        row2.setOrientation(LinearLayout.HORIZONTAL);
        Button top = btn("Top-down", TEXT);
        top.setOnClickListener(v -> {
            lidarView.pitch = Math.PI / 2; lidarView.invalidate();
            log("lidar view top-down (mock)");
        });
        Button threeD = btn("3D view", TEXT);
        threeD.setOnClickListener(v -> {
            lidarView.pitch = 0.95; lidarView.yaw = -0.6; lidarView.invalidate();
        });
        Button clear = btn("Clear", RED);
        clear.setOnClickListener(v -> {
            lidarSimMode = 2; refreshLidar();
            log("lidar mock cleared -> EMPTY warning state");
        });
        Button regen = btn("Regen mock", CYAN);
        regen.setOnClickListener(v -> {
            lidarSimMode = 0;
            lidarFrame = LidarMap.mockFrame(System.currentTimeMillis(),
                    System.nanoTime());
            refreshLidar(); log("lidar mock regenerated");
        });
        for (Button b : new Button[]{top, threeD, clear, regen})
            row2.addView(b, new LinearLayout.LayoutParams(0,
                    ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        c.addView(row2);
        LinearLayout row3 = new LinearLayout(this);
        row3.setOrientation(LinearLayout.HORIZONTAL);
        Button stale = btn("Simulate stale", AMBER);
        stale.setOnClickListener(v -> {
            lidarSimMode = 1; refreshLidar();
            log("lidar stale-frame simulation");
        });
        Button export = btn("Export mock PLY", TEXT);
        export.setOnClickListener(v -> {
            String ply = LidarMap.exportMockPly(lidarFrame);
            int lines = ply.split("\n").length;
            lidarStatsTv.setText("Mock PLY ready in memory: " + lines
                    + " lines, header labeled MOCK/synthetic.\n"
                    + "File export gated until real capture exists — "
                    + "nothing written, nothing uploaded.");
            log("lidar mock export prepared (not written)");
        });
        row3.addView(stale, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        row3.addView(export, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        c.addView(row3);
        Button replay = btn("Replay bundled LiDAR cloud (synthetic)", CYAN);
        replay.setOnClickListener(v -> {
            try {
                java.io.InputStream in = getAssets().open("lidar/yard.bin");
                byte[] head = new byte[44]; int hn = in.read(head);
                java.util.List<LidarMap.Point> pts = new java.util.ArrayList<>();
                byte[] buf = new byte[12]; int read = 0;
                while (pts.size() < 4000 && (read = in.read(buf)) == 12) {
                    java.nio.ByteBuffer bb = java.nio.ByteBuffer.wrap(buf)
                            .order(java.nio.ByteOrder.LITTLE_ENDIAN);
                    pts.add(new LidarMap.Point(bb.getFloat(), bb.getFloat(), bb.getFloat()));
                }
                in.close();
                lidarFrame = new LidarMap.Frame(pts, System.currentTimeMillis(), true);
                lidarSimMode = 0; refreshLidar();
                lidarStatsTv.append("\nReplay: bundled synthetic yard cloud, "
                        + pts.size() + " pts shown — NOT sensor data.");
                playCue("scan");
            } catch (Exception e) { log("lidar replay failed"); }
        });
        c.addView(replay);
        c.addView(tv("Legend: cyan→green = low→high points · amber = "
                + "geofence · cyan line = mock route · green dot = dog "
                + "(origin). Occupancy = top-down cells with returns "
                + "above floor.", 12, MUTED));

        LinearLayout pipe = card(root, "Data pipeline (design, gated)");
        pipe.addView(tv("Go2 L2 compressed voxel map (claimed, ~5–7 Hz) "
                + "→ gated WebRTC data channel → Pi/bodyd decode → "
                + "timestamp + pose transform → sanitize (drop NaN/"
                + "absurd range) → voxel downsample 0.10 m → occupancy "
                + "+ obstacle gate → LAN-only frames to this tab.\n"
                + "Safety: stale >500 ms or empty frame = governor "
                + "stop, never all-clear. Fresh-but-empty is the "
                + "false-clear worst case. Rate/axes/latency/ghosting "
                + "all UNKNOWN until T5 on your Air.", 13, MUTED));
        refreshLidar();
    }

    private void buildPatrol() {
        LinearLayout root = page();
        root.addView(assetImage("renders/hero3.jpg", 170));
        LinearLayout model = card(root, "Robot model — drag to rotate");
        model.addView(new Go2View(this), new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(300)));
        model.addView(tv("Articulated Go2 — drag to orbit · OBJ model below", 12, MUTED));
        model.addView(new ModelView(this), new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(260)));
        LinearLayout c = card(root, "Patrol — autonomous (supervised)");
        c.addView(tv("Route: Yard loop A, geofence-checked\n"
                + "Weather gate: 5–35°C, no precip/wet/thunder, stale=hold\n"
                + "Detection: anonymous tracklets, no face ID\n"
                + "Night: slower caps, wider zones\n"
                + "Drone team: scout-ahead, dog standoff confirm (SIM)", 13, TEXT));
        RouteView route = new RouteView();
        route.setContentDescription("Mock geofence and route diagram");
        c.addView(route, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(240)));
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        for (String s : new String[]{"Perimeter", "Patrol", "Explore"}) {
            Button b = btn(s, TEXT);
            b.setOnClickListener(v -> { show(1); startAutonomy(s.toLowerCase(Locale.US)); });
            row.addView(b, new LinearLayout.LayoutParams(0,
                    ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        }
        c.addView(row);
        c.addView(tv("Start requires T0–T5 proof, gate-split decision, "
                + "recorded enable, operator present. Unattended guard "
                + "duty never claimed.", 12, AMBER));
    }

    private void buildSettings() {
        LinearLayout root = page();
        LinearLayout c = card(root, "Connection mode");
        c.addView(tv("LocalAP/LocalSTA only. Remote/cloud refused. "
                + "No account, no OTA, no cloud binding.", 13, MUTED));
        LinearLayout modes = new LinearLayout(this);
        modes.setOrientation(LinearLayout.HORIZONTAL);
        for (String m : new String[]{"LocalAP", "LocalSTA", "Remote"}) {
            Button b = btn(m, m.equals(mode) ? CYAN : TEXT);
            b.setOnClickListener(v -> {
                if (m.equals("Remote")) {
                    connTv.setText("Remote — REFUSED. LAN only, by design.");
                    log("mode Remote refused"); return;
                }
                mode = m; prefs.edit().putString("mode", m).apply();
                connTv.setText("Mode " + m + (m.equals("Remote")
                        ? " — REFUSED in Patrol build." : " (LAN only)."));
                log("mode=" + m);
            });
            modes.addView(b, new LinearLayout.LayoutParams(0,
                    ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        }
        c.addView(modes);
        LinearLayout caps = card(root, "Governor caps (down only)");
        final TextView capTv = tv("", 13, TEXT); caps.addView(capTv);
        SeekBar sv = new SeekBar(this); sv.setMax(60);
        sv.setProgress((int) Math.round(capV * 100));
        sv.setContentDescription("Linear speed cap");
        SeekBar sw = new SeekBar(this); sw.setMax(80);
        sw.setProgress((int) Math.round(capW * 100));
        sw.setContentDescription("Angular speed cap");
        Runnable showCaps = () -> capTv.setText(String.format(Locale.US,
                "Linear %.2f m/s (hard max 0.60)\nAngular %.2f rad/s (hard max 0.80)",
                capV, capW));
        SeekBar.OnSeekBarChangeListener l = new SeekBar.OnSeekBarChangeListener() {
            @Override public void onProgressChanged(SeekBar s, int p, boolean u) {
                capV = Math.min(Governor.CAP_V, sv.getProgress() / 100.0);
                capW = Math.min(Governor.CAP_W, sw.getProgress() / 100.0);
                prefs.edit().putFloat("cap-v", (float) capV)
                        .putFloat("cap-w", (float) capW).apply();
                showCaps.run();
            }
            @Override public void onStartTrackingTouch(SeekBar s) {}
            @Override public void onStopTrackingTouch(SeekBar s) {}
        };
        sv.setOnSeekBarChangeListener(l); sw.setOnSeekBarChangeListener(l);
        caps.addView(sv); caps.addView(sw); showCaps.run();
        LinearLayout manual = card(root, "Field manual");
        manualIv = assetImage("manual/anatomy.jpg", 210); manual.addView(manualIv);
        Button manBtn = btn("Next manual page", TEXT);
        manBtn.setOnClickListener(v -> {
            manualIdx = (manualIdx + 1) % MANUAL.length;
            setAssetImage(manualIv, "manual/" + MANUAL[manualIdx] + ".jpg");
        });
        manual.addView(manBtn);
        LinearLayout about = card(root, "About / gates / privacy");
        about.addView(tv("XYQEN Go v2.0 final — original assets/model/maps/sounds.\n"
                + "Permissions: Bluetooth scan/connect (pairing), Internet "
                + "(LAN probe only), network/Wi-Fi state. No location "
                + "tracking, account, cloud, OTA, analytics.\n"
                + "Offline: all tabs work offline except BLE/LAN probe.\n"
                + "LiDAR tab: synthetic mock cloud, no sensor source.\n"
                + "Gates: phone test → T0–T5 supervised → T6–T11 decision. "
                + "Pairing/drive unproven until then.", 13, MUTED));
    }

    @Override protected void onPause() {
        super.onPause(); deadman = false;
        if (tts != null) tts.stop();
        if (scanning) { try { toggleScan(); } catch (Exception ignored) {} }
    }

    @Override public void onRequestPermissionsResult(int req, String[] perms, int[] res) {
        super.onRequestPermissionsResult(req, perms, res);
        if (req == 41) {
            boolean ok = res.length > 0;
            for (int r : res) ok &= r == PackageManager.PERMISSION_GRANTED;
            pairTv.setText(ok ? "Bluetooth permission granted — scan again."
                    : "Bluetooth permission denied. Pairing unavailable; "
                    + "rest of app works offline.");
        }
    }

    private class JoystickView extends View {
        private float kx = -1, ky = -1;
        JoystickView() { super(MainActivity.this); }
        @Override protected void onDraw(Canvas cv) {
            Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
            float cx = getWidth() / 2f, cy = getHeight() / 2f;
            float r = Math.min(cx, cy) - dp(16);
            p.setStyle(Paint.Style.STROKE); p.setColor(BORDER); p.setStrokeWidth(dp(2));
            cv.drawCircle(cx, cy, r, p);
            cv.drawLine(cx - r, cy, cx + r, cy, p);
            cv.drawLine(cx, cy - r, cx, cy + r, p);
            p.setStyle(Paint.Style.FILL); p.setColor(CYAN);
            cv.drawCircle(kx < 0 ? cx : kx, ky < 0 ? cy : ky, dp(26), p);
            p.setColor(MUTED); p.setTextSize(dp(12));
            cv.drawText("PAD — gated, caps 0.6/0.8", dp(8), dp(18), p);
        }
        @Override public boolean onTouchEvent(MotionEvent e) {
            float cx = getWidth() / 2f, cy = getHeight() / 2f;
            float r = Math.min(cx, cy) - dp(16);
            if (e.getAction() == MotionEvent.ACTION_DOWN
                    || e.getAction() == MotionEvent.ACTION_MOVE) {
                kx = e.getX(); ky = e.getY();
                intent(-(ky - cy) / r * Governor.CAP_V,
                        -(kx - cx) / r * Governor.CAP_V, 0, "pad");
            } else { kx = ky = -1; intent(0, 0, 0, "pad-release"); }
            invalidate(); return true;
        }
    }


    private class LidarView extends View {
        LidarMap.Frame frame;
        boolean stale;
        double yaw = -0.6, pitch = 0.95, zoom = 1.0;
        private float lastX, lastY, lastSpan;
        LidarView() { super(MainActivity.this); setBackgroundColor(BLACK); }

        private float[] px(LidarMap.Point p, float w, float h) {
            double[] v = LidarMap.project(p, yaw, pitch);
            double scale = Math.min(w, h) / 12.5 * zoom;
            return new float[]{(float) (w / 2 + v[0] * scale),
                    (float) (h * 0.58 - v[1] * scale), (float) v[2]};
        }

        private void poly(Canvas cv, Paint p, java.util.List<LidarMap.Point> pts,
                          float w, float h) {
            for (int i = 1; i < pts.size(); i++) {
                float[] a = px(pts.get(i - 1), w, h), b = px(pts.get(i), w, h);
                cv.drawLine(a[0], a[1], b[0], b[1], p);
            }
        }

        @Override protected void onDraw(Canvas cv) {
            Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
            float w = getWidth(), h = getHeight();
            cv.drawColor(BLACK);
            // Floor grid 1 m.
            p.setStyle(Paint.Style.STROKE); p.setColor(0xFF1C1C1C);
            p.setStrokeWidth(1);
            for (int i = -4; i <= 4; i++) {
                poly(cv, p, java.util.Arrays.asList(
                        new LidarMap.Point(i, -4, 0), new LidarMap.Point(i, 4, 0)), w, h);
                poly(cv, p, java.util.Arrays.asList(
                        new LidarMap.Point(-4, i, 0), new LidarMap.Point(4, i, 0)), w, h);
            }
            // Geofence + route overlay.
            p.setColor(AMBER); p.setStrokeWidth(dp(2));
            poly(cv, p, LidarMap.mockGeofence(), w, h);
            p.setColor(CYAN);
            poly(cv, p, LidarMap.mockRoute(), w, h);
            // Points far-to-near, colored by height.
            if (frame != null) {
                java.util.List<LidarMap.Point> vox = LidarMap.voxelDownsample(
                        LidarMap.sanitize(frame.points, 30.0), LidarMap.VOXEL_M);
                p.setStyle(Paint.Style.FILL);
                for (LidarMap.Point pt : LidarMap.sortedForDraw(vox, yaw, pitch)) {
                    float[] s = px(pt, w, h);
                    if (s[0] < -4 || s[0] > w + 4 || s[1] < -4 || s[1] > h + 4) continue;
                    double t = Math.max(0, Math.min(1, pt.z / 2.2));
                    int rC = (int) (125 + (74 - 125) * t);
                    int gC = (int) (211 + (222 - 211) * t);
                    int bC = (int) (252 + (128 - 252) * t);
                    p.setColor(Color.rgb(rC, gC, bC));
                    if (stale) p.setAlpha(90);
                    cv.drawCircle(s[0], s[1], Math.max(1.3f, dp(1) * 1.4f * (float) zoom), p);
                    p.setAlpha(255);
                }
            }
            // Dog marker at origin + heading tick.
            float[] dog = px(new LidarMap.Point(0, 0, 0.35), w, h);
            float[] nose = px(new LidarMap.Point(0.7, 0, 0.35), w, h);
            p.setStyle(Paint.Style.STROKE); p.setColor(GREEN); p.setStrokeWidth(dp(2));
            cv.drawLine(dog[0], dog[1], nose[0], nose[1], p);
            p.setStyle(Paint.Style.FILL);
            cv.drawCircle(dog[0], dog[1], dp(7), p);
            p.setColor(AMBER); p.setTextSize(dp(13));
            p.setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
            cv.drawText(stale ? "MOCK — STALE/EMPTY, DO NOT TRUST"
                    : "MOCK POINT CLOUD — NOT REAL LiDAR", dp(10), dp(20), p);
            p.setColor(MUTED); p.setTextSize(dp(11));
            p.setTypeface(android.graphics.Typeface.DEFAULT);
            cv.drawText("drag rotate · pinch zoom · amber geofence · cyan route",
                    dp(10), h - dp(10), p);
        }

        @Override public boolean onTouchEvent(MotionEvent e) {
            if (e.getPointerCount() == 2) {
                float dx = e.getX(0) - e.getX(1), dy = e.getY(0) - e.getY(1);
                float span = (float) Math.hypot(dx, dy);
                if (e.getActionMasked() == MotionEvent.ACTION_MOVE && lastSpan > 0)
                    zoom = LidarMap.clampZoom(zoom * span / lastSpan);
                lastSpan = span;
                invalidate(); return true;
            }
            if (e.getAction() == MotionEvent.ACTION_DOWN) {
                lastX = e.getX(); lastY = e.getY(); lastSpan = 0;
                getParent().requestDisallowInterceptTouchEvent(true);
            } else if (e.getAction() == MotionEvent.ACTION_MOVE) {
                yaw += (e.getX() - lastX) * 0.008;
                pitch = LidarMap.clampPitch(pitch + (e.getY() - lastY) * 0.005);
                lastX = e.getX(); lastY = e.getY();
                invalidate();
            } else if (e.getAction() == MotionEvent.ACTION_UP
                    || e.getAction() == MotionEvent.ACTION_CANCEL) {
                getParent().requestDisallowInterceptTouchEvent(false);
            }
            return true;
        }
    }

    private class RouteView extends View {
        RouteView() { super(MainActivity.this); }
        @Override protected void onDraw(Canvas cv) {
            Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
            float w = getWidth(), h = getHeight();
            p.setStyle(Paint.Style.STROKE); p.setColor(AMBER); p.setStrokeWidth(dp(2));
            cv.drawRect(dp(20), dp(20), w - dp(20), h - dp(20), p);
            float[][] pts = {{0.2f,0.8f},{0.2f,0.25f},{0.8f,0.25f},{0.8f,0.8f},{0.2f,0.8f}};
            p.setColor(CYAN);
            for (int i = 1; i < pts.length; i++)
                cv.drawLine(pts[i-1][0]*w, pts[i-1][1]*h, pts[i][0]*w, pts[i][1]*h, p);
            p.setStyle(Paint.Style.FILL); p.setColor(GREEN);
            cv.drawCircle(0.2f*w, 0.8f*h, dp(8), p);
            p.setColor(MUTED); p.setTextSize(dp(12));
            cv.drawText("MOCK geofence + route (not a map)", dp(24), dp(16), p);
        }
    }
}

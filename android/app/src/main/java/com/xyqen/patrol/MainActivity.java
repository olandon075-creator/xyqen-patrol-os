package com.xyqen.patrol;

import com.xyqen.go.R;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ContentValues;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.MediaStore;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.webkit.WebView;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.io.OutputStream;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/**
 * App shell: header with an always-visible STOP, shared video dock, pages and
 * bottom navigation. Robot logic lives in RobotSession, AutoPilot and
 * RelayClient.
 */
public class MainActivity extends Activity implements RobotSession.Listener {
    static final String VERSION = "4.4";
    static final int HOME = 0, DRIVE = 1, SEE = 2, AUTO = 3, MORE = 4, SETUP = 5,
            ASSISTANT = 6, SETTINGS = 7, SAFETY = 8, LOG = 9, ABOUT = 10;
    private static final int REQUEST_SAVE = 50;

    RobotSession robot;
    AutoPilot pilot;
    RelayClient relay;
    AssistantScreen assistant;

    private Screen[] screens;
    private int current = -1, lastTab = HOME;
    private FrameLayout pages;
    private Dock dock;
    private TextView title, status, stop;
    private ImageView back;
    private LinearLayout tabs, nav;
    private byte[] pendingSave;
    private boolean resumed;

    /** 16:9 camera area, never taller than a third of the screen. */
    private static final class Dock extends FrameLayout {
        Dock(android.content.Context c) { super(c); }
        @Override protected void onMeasure(int w, int h) {
            int width = MeasureSpec.getSize(w);
            int height = Math.min(width * 9 / 16,
                    getResources().getDisplayMetrics().heightPixels / 3);
            super.onMeasure(w, MeasureSpec.makeMeasureSpec(height, MeasureSpec.EXACTLY));
        }
    }

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        try {
            build();
            open(HOME);
            if (!robot.prefs.getBoolean("welcomed", false)) welcome();
        } catch (Throwable t) {
            TextView err = Ui.text(this, "XYQEN Go couldn't start.\n\n" + t
                    + "\n\nNo command was sent to the robot.", 16, Ui.RED);
            err.setPadding(48, 96, 48, 48);
            setContentView(err);
        }
    }

    private void build() {
        robot = new RobotSession(this, this);
        relay = new RelayClient(this, robot);
        pilot = new AutoPilot(this, robot);
        Ui.haptics = robot.prefs.getBoolean("haptics", true);

        LinearLayout shell = Ui.column(this);
        shell.setBackgroundColor(Ui.BG);

        LinearLayout head = Ui.row(this);
        head.setPadding(Ui.dp(this, 16), Ui.dp(this, 10), Ui.dp(this, 16), Ui.dp(this, 6));
        back = Ui.icon(this, R.drawable.ic_back, Ui.TEXT);
        back.setContentDescription("Back");
        back.setPadding(0, Ui.dp(this, 8), Ui.dp(this, 8), Ui.dp(this, 8));
        Ui.click(back, new Runnable() { @Override public void run() { open(lastTab); } });
        head.addView(back, Ui.dp(this, 32), Ui.dp(this, 40));
        LinearLayout words = Ui.column(this);
        title = Ui.add(words, Ui.bold(this, "", 20, Ui.TEXT), 0);
        status = Ui.add(words, Ui.text(this, "", 12, Ui.DIM), 0);
        head.addView(words, new LinearLayout.LayoutParams(0, Ui.WRAP, 1f));
        stop = Ui.button(this, "STOP", Ui.DANGER);
        stop.setContentDescription("Emergency stop");
        stop.setMinWidth(Ui.dp(this, 88));
        stop.setMinHeight(Ui.dp(this, 48));
        Ui.click(stop, new Runnable() {
            @Override public void run() {
                if (robot.latched) confirmReset();
                else robot.estop();
            }
        });
        head.addView(stop);
        shell.addView(head);

        dock = new Dock(this);
        WebView web = new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setMediaPlaybackRequiresUserGesture(false);
        web.addJavascriptInterface(robot.new Bridge(), "Android");
        web.setBackgroundColor(0xFF000000);
        web.setVerticalScrollBarEnabled(false);
        web.loadUrl("file:///android_asset/robot.html");
        robot.web = web;
        dock.addView(web, new FrameLayout.LayoutParams(Ui.MATCH, Ui.MATCH));
        shell.addView(dock, new LinearLayout.LayoutParams(Ui.MATCH, Ui.WRAP));

        pages = new FrameLayout(this);
        shell.addView(pages, new LinearLayout.LayoutParams(Ui.MATCH, 0, 1f));

        assistant = new AssistantScreen(this);
        screens = new Screen[]{new HomeScreen(this), new DriveScreen(this), new SeeScreen(this),
                new AutoScreen(this), new MoreScreen(this), new SetupScreen(this), assistant,
                new SettingsScreen(this), new SafetyScreen(this), new LogScreen(this),
                new AboutScreen(this)};
        for (Screen s : screens) {
            s.view.setVisibility(View.GONE);
            pages.addView(s.view);
        }

        nav = Ui.row(this);
        nav.setBackgroundColor(Ui.SURFACE);
        nav.setPadding(Ui.dp(this, 6), Ui.dp(this, 6), Ui.dp(this, 6), Ui.dp(this, 8));
        String[] labels = {"Home", "Drive", "View", "Autopilot", "More"};
        int[] icons = {R.drawable.ic_home, R.drawable.ic_drive, R.drawable.ic_eye,
                R.drawable.ic_auto, R.drawable.ic_more};
        for (int i = 0; i < labels.length; i++) {
            final int index = i;
            LinearLayout item = Ui.column(this);
            item.setGravity(Gravity.CENTER);
            item.setMinimumHeight(Ui.dp(this, 52));
            item.setContentDescription(labels[i]);
            ImageView icon = Ui.icon(this, icons[i], Ui.DIM);
            item.addView(icon, Ui.dp(this, 24), Ui.dp(this, 24));
            TextView label = Ui.bold(this, labels[i], 11, Ui.DIM);
            label.setGravity(Gravity.CENTER);
            item.addView(label);
            Ui.click(item, new Runnable() { @Override public void run() { open(index); } });
            nav.addView(item, new LinearLayout.LayoutParams(0, Ui.WRAP, 1f));
        }
        shell.addView(nav);
        setContentView(shell);
        robot.log("app start " + VERSION);
        robot.ui.postDelayed(heartbeat, 1000);
    }

    /** Keeps freshness-based readouts honest when frames stop arriving. */
    private final Runnable heartbeat = new Runnable() {
        @Override public void run() {
            if (resumed) refresh();
            robot.ui.postDelayed(this, 1000);
        }
    };

    void open(int index) {
        if (current == index) return;
        if (current >= 0) {
            screens[current].onHide();
            screens[current].view.setVisibility(View.GONE);
        }
        current = index;
        if (index <= MORE) lastTab = index;
        screens[index].view.setVisibility(View.VISIBLE);
        screens[index].view.scrollTo(0, 0);
        screens[index].onShow();
        for (int i = 0; i < nav.getChildCount(); i++) {
            LinearLayout item = (LinearLayout) nav.getChildAt(i);
            boolean on = i == (index <= MORE ? index : lastTab);
            int colour = on ? Ui.ACCENT : Ui.DIM;
            item.setSelected(on);
            item.setBackground(Ui.ripple(this, on ? Ui.RAISED : 0, 0, 14));
            ((ImageView) item.getChildAt(0)).setImageTintList(
                    android.content.res.ColorStateList.valueOf(colour));
            ((TextView) item.getChildAt(1)).setTextColor(colour);
        }
        layoutDock();
        refresh();
    }

    void layoutDock() {
        boolean show = current == HOME || current == DRIVE
                || current == SEE && ((SeeScreen) screens[SEE]).showingCamera;
        dock.setVisibility(show ? View.VISIBLE : View.GONE);
    }

    void refresh() {
        if (screens == null || current < 0) return;
        title.setText(screens[current].title());
        back.setVisibility(current > MORE ? View.VISIBLE : View.GONE);
        String text = robot.latched ? "Emergency stop on" : robot.armed ? "Armed"
                : robot.connected ? "Connected" : robot.connecting ? "Connecting…" : "Offline";
        if (pilot.running) text += pilot.sim ? " · simulating" : " · autopilot";
        if (relay.isRunning()) text += " · Twin Relay ON " + relay.code;
        status.setText("● " + text);
        status.setTextColor(robot.latched ? Ui.RED : robot.armed ? Ui.AMBER
                : robot.connected ? Ui.GREEN : Ui.DIM);
        stop.setText(robot.latched ? "Reset" : "STOP");
        stop.setBackground(Ui.ripple(this, robot.latched ? Ui.RAISED : Ui.RED,
                robot.latched ? Ui.RED : 0, 14));
        screens[current].refresh();
    }

    /** Start/stop Twin Relay from Home, Autopilot or Settings (v4.4). */
    void toggleRelay() {
        if (relay.isRunning()) { relay.stop("Off"); refresh(); return; }
        new AlertDialog.Builder(this)
                .setTitle("Start Twin Relay?")
                .setMessage("Twin can join with the 6-digit code, see video + LiDAR, "
                        + "arm the robot and explore while the relay is on. "
                        + "Only share the code with Twin, and stay next to the robot.")
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Start Twin Relay", new DialogInterface.OnClickListener() {
                    @Override public void onClick(DialogInterface d, int w) {
                        relay.start(); refresh();
                    }
                }).show();
    }

    void autoTick() {
        if (current == AUTO) screens[AUTO].refresh();
    }

    @Override public void onStateChanged() { refresh(); }

    @Override public void onLidar() {
        if (current == SEE || current == HOME || current == DRIVE) screens[current].refresh();
    }

    void keepScreenOn(boolean on) {
        if (on) getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
    }

    void toast(String m) { Toast.makeText(this, m, Toast.LENGTH_SHORT).show(); }

    private void confirmReset() {
        new AlertDialog.Builder(this)
                .setTitle("Reset emergency stop?")
                .setMessage("Only reset when the area around the robot is clear. You will "
                        + "still need to arm before it can move.")
                .setNegativeButton("Keep stopped", null)
                .setPositiveButton("Reset", new DialogInterface.OnClickListener() {
                    @Override public void onClick(DialogInterface d, int w) { robot.resetEstop(); }
                }).show();
    }

    private void welcome() {
        new AlertDialog.Builder(this)
                .setTitle("Welcome to XYQEN Go")
                .setMessage("Drive your Go2, watch its camera and LiDAR, and try autopilot.\n\n"
                        + "• The red STOP button is on every screen.\n"
                        + "• The robot only moves after you arm it.\n"
                        + "• No robot nearby? Autopilot has a simulator.")
                .setCancelable(false)
                .setNegativeButton("Explore first", new DialogInterface.OnClickListener() {
                    @Override public void onClick(DialogInterface d, int w) { welcomed(); open(AUTO); }
                })
                .setPositiveButton("Set up robot", new DialogInterface.OnClickListener() {
                    @Override public void onClick(DialogInterface d, int w) { welcomed(); open(SETUP); }
                }).show();
    }

    private void welcomed() { robot.prefs.edit().putBoolean("welcomed", true).apply(); }

    // ---------- photos and file export ----------
    void takePhoto() {
        if (!robot.video) { toast("The camera isn't live yet"); return; }
        robot.snapshot();
    }

    @Override public void onSnapshot(String base64) {
        if (base64 == null || base64.length() == 0) { toast("Couldn't capture a frame"); return; }
        byte[] jpeg = android.util.Base64.decode(base64, android.util.Base64.DEFAULT);
        String name = "xyqen-" + new SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US)
                .format(new Date()) + ".jpg";
        if (Build.VERSION.SDK_INT < 29) {
            saveDocument(name, "image/jpeg", jpeg);
            return;
        }
        try {
            ContentValues v = new ContentValues();
            v.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
            v.put(MediaStore.MediaColumns.MIME_TYPE, "image/jpeg");
            v.put(MediaStore.MediaColumns.RELATIVE_PATH, "Pictures/XYQEN");
            Uri uri = getContentResolver().insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, v);
            OutputStream out = getContentResolver().openOutputStream(uri);
            out.write(jpeg);
            out.close();
            toast("Photo saved to Pictures/XYQEN");
        } catch (Exception e) {
            toast("Couldn't save the photo");
            robot.log("photo save failed: " + e.getMessage());
        }
    }

    void saveDocument(String name, String mime, byte[] data) {
        pendingSave = data;
        Intent i = new Intent(Intent.ACTION_CREATE_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType(mime);
        i.putExtra(Intent.EXTRA_TITLE, name);
        try {
            startActivityForResult(i, REQUEST_SAVE);
        } catch (Exception e) {
            toast("No app available to save files");
        }
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        if (request != REQUEST_SAVE) return;
        byte[] bytes = pendingSave;
        pendingSave = null;
        if (result != RESULT_OK || data == null || data.getData() == null || bytes == null) return;
        try {
            OutputStream out = getContentResolver().openOutputStream(data.getData());
            out.write(bytes);
            out.close();
            toast("Saved");
        } catch (Exception e) {
            toast("Couldn't save the file");
        }
    }

    // ---------- lifecycle ----------
    @Override public void onBackPressed() {
        if (current > MORE) open(lastTab);
        else if (current != HOME) open(HOME);
        else super.onBackPressed();
    }

    @Override public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        boolean ok = results.length > 0;
        for (int r : results) ok &= r == PackageManager.PERMISSION_GRANTED;
        if (request == 41) ((SetupScreen) screens[SETUP]).permissionResult(ok);
        if (request == 42) toast(ok ? "Microphone allowed. Tap the mic again."
                : "Microphone not allowed. You can still type.");
    }

    @Override protected void onResume() {
        super.onResume();
        resumed = true;
        refresh();
    }

    @Override protected void onPause() {
        super.onPause();
        resumed = false;
        if (screens == null) return;
        screens[current].onHide();
        pilot.saveMemory();
        // A remote-supervised run may continue; anything else stops and disarms.
        if (!(relay.isRunning() && pilot.running) || pilot.brain.mode().equals("follow")) robot.disarm("app in background");
    }

    @Override protected void onDestroy() {
        if (screens != null) {
            relay.stop("Off");
            robot.disarm("app closed");
            robot.ui.removeCallbacksAndMessages(null);
            assistant.destroy();
            robot.web.destroy();
        }
        super.onDestroy();
    }
}

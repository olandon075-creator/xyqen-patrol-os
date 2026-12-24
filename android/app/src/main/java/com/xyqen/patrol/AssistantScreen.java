package com.xyqen.patrol;

import com.xyqen.go.R;
import android.Manifest;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import android.speech.tts.TextToSpeech;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.widget.EditText;
import android.widget.HorizontalScrollView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.Locale;

/** On-device command assistant (TwinAgent) with a chat layout and voice. */
final class AssistantScreen extends Screen {
    private final LinearLayout chat, proposalCard;
    private final TextView proposalText, confirm;
    private final EditText input;
    private TwinAgent.Proposal pending;
    private boolean practice, speak;
    private int tick;
    private TextToSpeech tts;
    private SpeechRecognizer recognizer;

    AssistantScreen(final MainActivity app) {
        super(app);
        LinearLayout options = Ui.card(body);
        Ui.toggle(options, "Practice mode (nothing real moves)", false, new Ui.Toggle() {
            @Override public void on(boolean on) {
                practice = on;
                pending = null;
                say(on ? "Practice mode is on. Try \"look around\"." : "Practice mode is off.", false);
                refresh();
            }
        });
        Ui.toggle(options, "Read replies aloud", false, new Ui.Toggle() {
            @Override public void on(boolean on) {
                speak = on;
                if (on && tts == null) tts = new TextToSpeech(app, new TextToSpeech.OnInitListener() {
                    @Override public void onInit(int status) { }
                });
                if (!on && tts != null) tts.stop();
            }
        });

        chat = Ui.column(app);
        Ui.add(body, chat, 4);

        proposalCard = Ui.card(body, "Waiting for your OK");
        proposalText = Ui.note(proposalCard, "");
        confirm = Ui.button(proposalCard, "Confirm", Ui.PRIMARY, new Runnable() {
            @Override public void run() { execute(); }
        });
        Ui.button(proposalCard, "Cancel", Ui.GHOST, new Runnable() {
            @Override public void run() { pending = null; refresh(); }
        });

        LinearLayout chips = Ui.row(app);
        for (final String q : new String[]{"Status", "Look around", "Stand", "Sit", "Forward",
                "Explore", "Patrol", "Stop"}) {
            TextView t = Ui.button(app, q, Ui.SECONDARY);
            t.setTextSize(13);
            t.setPadding(Ui.dp(app, 16), 0, Ui.dp(app, 16), 0);
            Ui.click(t, new Runnable() { @Override public void run() { ask(q); } });
            LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(Ui.WRAP, Ui.dp(app, 44));
            p.rightMargin = Ui.dp(app, 8);
            chips.addView(t, p);
        }
        HorizontalScrollView hs = new HorizontalScrollView(app);
        hs.setHorizontalScrollBarEnabled(false);
        hs.addView(chips);
        Ui.add(body, hs, 12);

        LinearLayout bar = Ui.row(app);
        input = Ui.field(app, "Ask or command…", false);
        input.setImeOptions(EditorInfo.IME_ACTION_SEND);
        input.setOnEditorActionListener(new TextView.OnEditorActionListener() {
            @Override public boolean onEditorAction(TextView v, int id, KeyEvent e) {
                submit();
                return true;
            }
        });
        bar.addView(input, new LinearLayout.LayoutParams(0, Ui.WRAP, 1f));
        round(bar, R.drawable.ic_mic, "Speak", new Runnable() {
            @Override public void run() { listen(); }
        });
        round(bar, R.drawable.ic_send, "Send", new Runnable() {
            @Override public void run() { submit(); }
        });
        Ui.add(body, bar, 10);
        say("Hi. I run on this phone and understand simple commands. Movement always "
                + "needs your confirmation, and \"stop\" works right away.", false);
    }

    private void round(LinearLayout bar, int icon, String label, Runnable r) {
        ImageView i = Ui.icon(app, icon, Ui.TEXT);
        int p = Ui.dp(app, 13);
        i.setPadding(p, p, p, p);
        i.setBackground(Ui.ripple(app, Ui.RAISED, Ui.LINE, 25));
        i.setContentDescription(label);
        Ui.click(i, r);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(Ui.dp(app, 50), Ui.dp(app, 50));
        lp.leftMargin = Ui.dp(app, 8);
        bar.addView(i, lp);
    }

    private void submit() {
        String t = input.getText().toString();
        input.setText("");
        ask(t);
    }

    private void say(String text, boolean mine) {
        TextView t = Ui.text(app, text, 14, mine ? Ui.ON_ACCENT : Ui.TEXT);
        t.setBackground(Ui.shape(app, mine ? Ui.ACCENT : Ui.SURFACE, mine ? 0 : Ui.LINE, 16));
        t.setPadding(Ui.dp(app, 14), Ui.dp(app, 9), Ui.dp(app, 14), Ui.dp(app, 9));
        LinearLayout.LayoutParams p = Ui.lp(app, Ui.WRAP, Ui.WRAP, 8);
        p.gravity = mine ? Gravity.RIGHT : Gravity.LEFT;
        if (mine) p.leftMargin = Ui.dp(app, 40);
        else p.rightMargin = Ui.dp(app, 40);
        chat.addView(t, p);
        while (chat.getChildCount() > 40) chat.removeViewAt(0);
        view.post(new Runnable() {
            @Override public void run() { view.fullScroll(View.FOCUS_DOWN); }
        });
    }

    private TwinAgent.Senses senses() {
        TwinAgent.Senses s;
        if (practice) {
            s = TwinAgent.mockSenses(tick);
        } else {
            s = new TwinAgent.Senses();
            s.connected = robot.connected;
            s.validated = robot.connected;
            s.battery = robot.battery;
            s.mode = robot.robotMode;
            s.gait = robot.gait;
            s.lidarFps = robot.lidarLiveFrames == 0 ? null : (int) Math.round(robot.lidarFps());
            s.lidarBytes = robot.lidarBytes;
            s.videoLive = robot.video;
            s.topics = robot.topics;
            s.lastTopic = robot.lastTopic;
        }
        s.estopped = robot.latched;
        s.armed = robot.armed;
        s.lidarNearestM = robot.nearestM;
        s.autonomyState = app.pilot.brain.state() + "/" + app.pilot.brain.mode();
        return s;
    }

    private void ask(String raw) {
        if (raw == null || raw.trim().length() == 0) return;
        say(raw.trim(), true);
        TwinAgent.Reply r = TwinAgent.respond(raw, senses(), ++tick);
        say(r.text, false);
        journal("chat", raw.trim());
        pending = r.proposal;
        if (speak && tts != null) tts.speak(r.text, TextToSpeech.QUEUE_FLUSH, null, "reply");
        // Stopping never needs a confirmation.
        if (pending != null && pending.tool.equals("stop")) execute();
        refresh();
    }

    private void execute() {
        if (pending == null) return;
        final TwinAgent.Proposal p = pending;
        String block = TwinAgent.gateBlockReason(p, senses());
        if (block != null) {
            say("I can't do that yet: " + block + ".", false);
            return;
        }
        pending = null;
        journal("action", p.label + (practice ? " (practice)" : ""));
        if (p.tool.equals("stop")) {
            robot.disarm("assistant");
            say("Stopped and disarmed.", false);
        } else if (practice && !p.gate.equals("arm")) {
            say("Practice: " + p.label + ". Nothing real moved.", false);
        } else if (p.gate.equals("arm")) {
            Autonomy.Decision d = app.pilot.start(p.tool, practice);
            say(d.say, false);
        } else if (p.sport != 0) {
            say(robot.posture(p.sport) ? "Sent: " + p.label + "."
                    : "Arm the robot on the Drive tab first.", false);
        } else if (p.gate.equals("drive")) {
            if (!robot.canMove()) {
                say("Arm the robot on the Drive tab first.", false);
            } else {
                app.pilot.halt("assistant step");
                robot.stopMotion();
                final int generation = robot.moveGeneration;
                final long end = System.currentTimeMillis() + 1200;
                new Runnable() {
                    @Override public void run() {
                        if (generation != robot.moveGeneration) return;
                        if (!robot.canMove() || System.currentTimeMillis() > end) {
                            robot.stopMotion();
                            say("Step finished.", false);
                            return;
                        }
                        robot.move(p.x, p.y, p.z);
                        robot.ui.postDelayed(this, 150);
                    }
                }.run();
            }
        } else {
            say("Noted: " + p.label + ". Nothing moved.", false);
        }
        app.refresh();
    }

    void journal(String kind, String text) {
        String entry = new SimpleDateFormat("MMM d HH:mm", Locale.US).format(new Date())
                + "  " + kind + ": " + text + "\n";
        String all = entry + robot.prefs.getString("twin-journal", "");
        if (all.length() > 20000) all = all.substring(0, 20000);
        robot.prefs.edit().putString("twin-journal", all).apply();
    }

    private void listen() {
        if (app.checkSelfPermission(Manifest.permission.RECORD_AUDIO)
                != PackageManager.PERMISSION_GRANTED) {
            app.requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 42);
            return;
        }
        if (!SpeechRecognizer.isRecognitionAvailable(app)) {
            say("This phone has no speech recognizer. Type instead.", false);
            return;
        }
        if (recognizer == null) {
            recognizer = SpeechRecognizer.createSpeechRecognizer(app);
            recognizer.setRecognitionListener(new RecognitionListener() {
                @Override public void onReadyForSpeech(Bundle b) { input.setHint("Listening…"); }
                @Override public void onBeginningOfSpeech() { }
                @Override public void onRmsChanged(float r) { }
                @Override public void onBufferReceived(byte[] b) { }
                @Override public void onEndOfSpeech() { input.setHint("Ask or command…"); }
                @Override public void onError(int e) {
                    input.setHint("Ask or command…");
                    say("I didn't catch that. Try again or type it.", false);
                }
                @Override public void onResults(Bundle b) {
                    ArrayList<String> r = b.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
                    if (r != null && !r.isEmpty()) ask(r.get(0));
                }
                @Override public void onPartialResults(Bundle b) { }
                @Override public void onEvent(int t, Bundle b) { }
            });
        }
        Intent i = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
        i.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
        recognizer.startListening(i);
    }

    void destroy() {
        if (tts != null) tts.shutdown();
        if (recognizer != null) recognizer.destroy();
    }

    @Override String title() { return "Assistant"; }

    @Override void onHide() {
        pending = null;
        if (tts != null) tts.stop();
        if (recognizer != null) recognizer.cancel();
    }

    @Override void refresh() {
        proposalCard.setVisibility(pending == null ? View.GONE : View.VISIBLE);
        if (pending != null) proposalText.setText(pending.label);
    }
}

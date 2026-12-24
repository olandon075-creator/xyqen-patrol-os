package com.xyqen.patrol;

import android.annotation.SuppressLint;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothGatt;
import android.bluetooth.BluetoothGattCallback;
import android.bluetooth.BluetoothGattCharacteristic;
import android.bluetooth.BluetoothGattDescriptor;
import android.bluetooth.BluetoothGattService;
import android.bluetooth.BluetoothProfile;
import android.content.Context;
import android.os.Handler;
import android.os.Looper;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

/**
 * BLE Wi-Fi provisioning for the owner's Go2 Air (STA/LAN only).
 * Original implementation of the published protocol facts in
 * docs/GO2-PAIR-RESEARCH.md. No cloud binding, no OTA, no motion.
 * NOT claimed working until tested end-to-end on the real Air
 * (T0-T5, owner present). Key/IV are user-entered (SecureStore),
 * never hardcoded or logged; SSID/password never logged.
 */
@SuppressLint("MissingPermission") // caller requests runtime perms first
public final class BlePairing {
    public interface Listener {
        void onStatus(String msg);
        void onDone(boolean ok, String msg);
    }

    private static final UUID CCCD =
            UUID.fromString("00002902-0000-1000-8000-00805f9b34fb");

    private final Context ctx;
    private final Listener listener;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private BluetoothGatt gatt;
    private BluetoothGattCharacteristic writeCh;
    private byte[] key, iv;
    private final List<Step> steps = new ArrayList<>();
    private int stepIdx = -1;
    private boolean finished;
    private final Map<Integer, byte[]> serialChunks = new HashMap<>();
    private int serialTotal = 0;

    private static final class Step {
        final int inst; final byte[] payload; final boolean validate;
        final String label;
        Step(int i, byte[] p, boolean v, String l) {
            inst = i; payload = p; validate = v; label = l;
        }
    }

    public BlePairing(Context ctx, Listener listener) {
        this.ctx = ctx.getApplicationContext();
        this.listener = listener;
    }

    private void status(final String m) { ui.post(new Runnable() { @Override public void run() { listener.onStatus(m); } }); }

    private void done(final boolean ok, final String m) {
        if (finished) return;
        finished = true;
        ui.removeCallbacksAndMessages(null);
        try { if (gatt != null) { gatt.disconnect(); gatt.close(); } }
        catch (Exception ignored) {}
        gatt = null;
        ui.post(new Runnable() { @Override public void run() { listener.onDone(ok, m); } });
    }

    public void cancel() { done(false, "Pairing cancelled."); }

    /** Validate everything before touching radio. Throws on bad input. */
    public void start(BluetoothDevice device, String ssid, String password,
                      String country, byte[] bleKey, byte[] bleIv) {
        byte[] ssidB = BleProtocol.validateCredential(ssid, "SSID", 32);
        byte[] passB = BleProtocol.validateCredential(password, "password", 63);
        byte[] countryB = BleProtocol.validateCountry(country);
        if (bleKey == null || bleKey.length != 16
                || bleIv == null || bleIv.length != 16)
            throw new IllegalArgumentException("BLE key/IV must be 16 bytes each (32 hex chars)");
        key = bleKey; iv = bleIv;
        steps.clear();
        steps.add(new Step(BleProtocol.INST_HANDSHAKE,
                BleProtocol.handshakePayload(), true, "handshake"));
        steps.add(new Step(BleProtocol.INST_SERIAL, new byte[]{0}, false, "serial (best effort)"));
        steps.add(new Step(BleProtocol.INST_INIT_WIFI,
                new byte[]{(byte) BleProtocol.MODE_STA}, true, "init Wi-Fi STA"));
        addChunked(BleProtocol.INST_SSID, ssidB, "SSID");
        addChunked(BleProtocol.INST_PASSWORD, passB, "password");
        byte[] trig = new byte[countryB.length + 2];
        trig[0] = 1;
        System.arraycopy(countryB, 0, trig, 1, countryB.length);
        steps.add(new Step(BleProtocol.INST_COUNTRY, trig, true, "country trigger"));
        status("Connecting BLE…");
        gatt = device.connectGatt(ctx, false, callback,
                BluetoothDevice.TRANSPORT_LE);
        if (gatt == null) done(false, "connectGatt returned null — Bluetooth off?");
        ui.postDelayed(new Runnable() { @Override public void run() { done(false, "Pairing timed out (45s). Robot unchanged or partially provisioned — check its Wi-Fi, retry supervised."); } }, 45000);
    }

    private void addChunked(int inst, byte[] data, String label) {
        List<byte[]> parts = BleProtocol.chunkPayloads(data);
        for (int i = 0; i < parts.size(); i++)
            steps.add(new Step(inst, parts.get(i), i == parts.size() - 1,
                    label + " chunk " + (i + 1) + "/" + parts.size()));
    }

    private void nextStep() {
        stepIdx++;
        if (stepIdx >= steps.size()) {
            String sn = assembleSerial();
            done(true, "Provisioning sequence accepted by robot"
                    + (sn != null ? " (serial read)" : "")
                    + ". NOT proof of Wi-Fi join — run LAN handoff probe. "
                    + "No cloud binding, OTA declined.");
            return;
        }
        Step s = steps.get(stepIdx);
        status("BLE " + s.label + "…");
        try {
            byte[] enc = BleProtocol.aesCfbEncrypt(key, iv,
                    BleProtocol.buildPlaintext(s.inst, s.payload));
            writeCh.setValue(enc);
            writeCh.setWriteType(BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT);
            if (!gatt.writeCharacteristic(writeCh)) {
                done(false, "BLE write rejected at " + s.label);
                return;
            }
        } catch (Exception e) {
            done(false, "BLE encrypt/write failed at " + s.label);
            return;
        }
        if (s.validate) {
            final int expect = stepIdx;
            ui.postDelayed(new Runnable() { @Override public void run() {
                if (!finished && stepIdx == expect)
                    done(false, "No valid response to " + s.label
                            + " (10s). Firmware may differ — stop, "
                            + "record firmware, do not OTA.");
            } }, 10000);
        } else {
            // serial / non-final chunks: brief settle, then continue
            ui.postDelayed(new Runnable() { @Override public void run() { nextStep(); } }, s.inst == BleProtocol.INST_SERIAL ? 2000 : 150);
        }
    }

    private String assembleSerial() {
        if (serialTotal < 1 || serialChunks.size() < serialTotal) return null;
        try {
            Map<Integer, byte[]> m = serialChunks;
            if (!m.containsKey(0) && m.containsKey(1)) { // 1-based variant
                Map<Integer, byte[]> n = new HashMap<>();
                for (Map.Entry<Integer, byte[]> e : m.entrySet())
                    n.put(e.getKey() - 1, e.getValue());
                m = n;
            }
            StringBuilder sb = new StringBuilder();
            for (int i = 0; i < serialTotal; i++) {
                byte[] b = m.get(i);
                if (b == null) return null;
                sb.append(new String(b, "UTF-8"));
            }
            String s = sb.toString().replace("\0", "").trim();
            return s.isEmpty() ? null : s; // display only, never stored/logged
        } catch (Exception e) { return null; }
    }

    private final BluetoothGattCallback callback = new BluetoothGattCallback() {
        @Override public void onConnectionStateChange(BluetoothGatt g, int st, int ns) {
            if (finished) return;
            if (ns == BluetoothProfile.STATE_CONNECTED) {
                status("BLE connected, discovering services…");
                g.discoverServices();
            } else if (ns == BluetoothProfile.STATE_DISCONNECTED) {
                done(false, "BLE disconnected (status " + st + ").");
            }
        }

        @Override public void onServicesDiscovered(BluetoothGatt g, int st) {
            if (finished) return;
            BluetoothGattService svc = g.getService(
                    UUID.fromString(BleProtocol.SERVICE_UUID));
            if (svc == null) {
                done(false, "GATT service ffe0 not found — not a Go2 in "
                        + "pairing mode, or firmware changed. Stop.");
                return;
            }
            BluetoothGattCharacteristic notify = svc.getCharacteristic(
                    UUID.fromString(BleProtocol.NOTIFY_UUID));
            writeCh = svc.getCharacteristic(UUID.fromString(BleProtocol.WRITE_UUID));
            if (notify == null || writeCh == null) {
                done(false, "ffe1/ffe2 characteristics missing. Stop.");
                return;
            }
            g.setCharacteristicNotification(notify, true);
            BluetoothGattDescriptor d = notify.getDescriptor(CCCD);
            if (d != null) {
                d.setValue(BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE);
                g.writeDescriptor(d);
            }
            status("GATT ready, settling 350ms…");
            ui.postDelayed(new Runnable() { @Override public void run() { nextStep(); } }, 350);
        }

        @Override public void onCharacteristicChanged(BluetoothGatt g,
                BluetoothGattCharacteristic ch) {
            if (finished) return;
            try {
                byte[] plain = BleProtocol.aesCfbDecrypt(key, iv, ch.getValue());
                BleProtocol.Packet p = BleProtocol.parsePlaintext(plain);
                if (p.instruction == BleProtocol.INST_SERIAL
                        && p.payload.length >= 2) {
                    serialChunks.put(p.payload[0] & 0xFF,
                            java.util.Arrays.copyOfRange(p.payload, 2, p.payload.length));
                    serialTotal = p.payload[1] & 0xFF;
                    return;
                }
                if (stepIdx >= 0 && stepIdx < steps.size()) {
                    Step s = steps.get(stepIdx);
                    if (s.validate && p.instruction == s.inst
                            && p.payload.length >= 1 && p.payload[0] == 1) {
                        ui.removeCallbacksAndMessages(null);
                        // re-arm overall timeout
                        ui.postDelayed(new Runnable() { @Override public void run() { done(false, "Pairing timed out (45s)."); } }, 45000);
                        nextStep();
                    }
                }
            } catch (Exception ignored) {
                // undecryptable/foreign notify: ignore, timeouts govern
            }
        }
    };
}

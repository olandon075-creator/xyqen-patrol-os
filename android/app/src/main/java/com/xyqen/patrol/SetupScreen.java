package com.xyqen.patrol;

import android.Manifest;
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
import android.content.DialogInterface;
import android.content.pm.PackageManager;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.ParcelUuid;
import android.text.InputType;
import android.view.View;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.net.InetSocketAddress;
import java.net.Socket;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/** Guided setup: key, address, connect. Bluetooth Wi-Fi setup is optional. */
final class SetupScreen extends Screen {
    private final TextView step1, step2, step3, keyStatus, ipStatus, linkStatus,
            connect, pairStatus, scan;
    private final EditText aes, ip, bleKey, bleIv, ssid, pass, country;
    private final LinearLayout devices, advanced;
    private BluetoothDevice selected;
    private BlePairing pairing;
    private boolean scanning;
    private final Set<String> found = new LinkedHashSet<String>();

    SetupScreen(final MainActivity app) {
        super(app);
        // 1 · key
        LinearLayout k = Ui.card(body);
        step1 = Ui.add(k, Ui.bold(app, "", 16, Ui.TEXT), 0);
        Ui.note(k, "Firmware 1.1.15 and newer needs your robot's 32-character key. It is "
                + "encrypted on this phone and only ever shown as its last 4 characters.");
        aes = Ui.add(k, Ui.field(app, "Paste the 32-character key", true), 10);
        Ui.button(k, "Save key", Ui.PRIMARY, new Runnable() {
            @Override public void run() { saveKey(); }
        });
        keyStatus = Ui.note(k, "");
        if (UnitreeKeyFetch.available()) buildFetch(k);
        else Ui.note(k, "Fetching the key with your Unitree login is switched off in this "
                + "build because Unitree's signing string is not in the source. Paste it instead.");

        // 2 · address
        LinearLayout a = Ui.card(body);
        step2 = Ui.add(a, Ui.bold(app, "", 16, Ui.TEXT), 0);
        Ui.note(a, "Your phone and robot must be on the same Wi-Fi network.");
        ip = Ui.add(a, Ui.field(app, "Robot IP address", false), 10);
        ip.setText(robot.ip());
        LinearLayout row = Ui.row(app);
        TextView find = Ui.button(app, "Find robot", Ui.SECONDARY);
        TextView test = Ui.button(app, "Save and test", Ui.SECONDARY);
        Ui.click(find, new Runnable() { @Override public void run() { discover(); } });
        Ui.click(test, new Runnable() { @Override public void run() { probe(); } });
        Ui.cell(row, find);
        Ui.cell(row, test);
        Ui.add(a, row, 10);
        ipStatus = Ui.note(a, "");

        // 3 · connect
        LinearLayout c = Ui.card(body);
        step3 = Ui.add(c, Ui.bold(app, "", 16, Ui.TEXT), 0);
        Ui.note(c, "Close the official Unitree app first: the robot accepts one client at a time.");
        connect = Ui.button(c, "Connect", Ui.PRIMARY, new Runnable() {
            @Override public void run() {
                if (robot.connected || robot.connecting) robot.disconnect();
                else if (saveAddress()) robot.connect();
            }
        });
        linkStatus = Ui.note(c, "");

        // optional Bluetooth provisioning
        LinearLayout adv = Ui.card(body, "Put the robot on your Wi-Fi (optional)");
        Ui.note(adv, "Uses Bluetooth. Only needed if the robot is not on your network yet.");
        advanced = Ui.column(app);
        advanced.setVisibility(View.GONE);
        Ui.button(adv, "Show Bluetooth setup", Ui.GHOST, new Runnable() {
            @Override public void run() {
                advanced.setVisibility(advanced.getVisibility() == View.VISIBLE
                        ? View.GONE : View.VISIBLE);
            }
        });
        Ui.add(adv, advanced, 4);
        scan = Ui.button(advanced, "Scan for robot", Ui.SECONDARY, new Runnable() {
            @Override public void run() {
                if (!hasBlePermissions()) app.requestPermissions(blePermissions(), 41);
                else toggleScan();
            }
        });
        devices = Ui.column(app);
        Ui.add(advanced, devices, 0);
        pairStatus = Ui.note(advanced, "No robot selected.");
        bleKey = Ui.add(advanced, Ui.field(app, "Bluetooth AES key (32 hex)", true), 10);
        bleIv = Ui.add(advanced, Ui.field(app, "Bluetooth AES IV (32 hex)", true), 8);
        Ui.button(advanced, "Save Bluetooth key and IV", Ui.SECONDARY, new Runnable() {
            @Override public void run() { saveBle(); }
        });
        ssid = Ui.add(advanced, Ui.field(app, "Wi-Fi name", false), 10);
        pass = Ui.add(advanced, Ui.field(app, "Wi-Fi password (not stored)", true), 8);
        country = Ui.add(advanced, Ui.field(app, "Country code", false), 8);
        country.setText("US");
        Ui.button(advanced, "Send Wi-Fi to robot", Ui.PRIMARY, new Runnable() {
            @Override public void run() { provision(); }
        });
        Ui.button(advanced, "Cancel pairing", Ui.GHOST, new Runnable() {
            @Override public void run() { if (pairing != null) pairing.cancel(); }
        });
    }

    private void buildFetch(LinearLayout k) {
        Ui.note(k, "Or fetch it with your Unitree login. The password goes only to Unitree "
                + "over HTTPS and is never stored.");
        final EditText email = Ui.add(k, Ui.field(app, "Unitree email", false), 8);
        email.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS);
        email.setAutofillHints(View.AUTOFILL_HINT_EMAIL_ADDRESS);
        final EditText password = Ui.add(k, Ui.field(app, "Unitree password", true), 8);
        password.setAutofillHints(View.AUTOFILL_HINT_PASSWORD);
        Ui.button(k, "Fetch key from Unitree", Ui.SECONDARY, new Runnable() {
            @Override public void run() {
                fetch(email.getText().toString().trim(), password);
            }
        });
    }

    private void fetch(final String email, EditText passwordField) {
        final char[] password = passwordField.getText().toString().toCharArray();
        passwordField.setText("");
        if (email.indexOf('@') < 0 || password.length == 0) {
            keyStatus.setText("Enter your Unitree email and password.");
            return;
        }
        keyStatus.setText("Signing in…");
        new Thread(new Runnable() {
            @Override public void run() {
                try {
                    final List<UnitreeKeyFetch.Candidate> got =
                            new UnitreeKeyFetch().fetch(email, password);
                    robot.ui.post(new Runnable() {
                        @Override public void run() { choose(got); }
                    });
                } catch (final Exception e) {
                    robot.ui.post(new Runnable() {
                        @Override public void run() {
                            keyStatus.setText("Fetch failed: " + (e.getMessage() == null
                                    ? "check your internet connection" : e.getMessage()));
                        }
                    });
                }
            }
        }).start();
    }

    private void choose(final List<UnitreeKeyFetch.Candidate> got) {
        if (got.size() == 1) { store(got.get(0).keyHex); return; }
        String[] labels = new String[got.size()];
        for (int i = 0; i < got.size(); i++) labels[i] = got.get(i).label();
        new AlertDialog.Builder(app).setTitle("Which robot?")
                .setItems(labels, new DialogInterface.OnClickListener() {
                    @Override public void onClick(DialogInterface d, int w) {
                        store(got.get(w).keyHex);
                    }
                }).setNegativeButton("Cancel", null).show();
    }

    private void saveKey() {
        String t = aes.getText().toString().trim().toLowerCase(Locale.US);
        if (!UnitreeKeyFetch.isHex32(t)) {
            keyStatus.setText("The key is exactly 32 characters, 0-9 and a-f.");
            return;
        }
        store(t);
    }

    private void store(String key) {
        try {
            robot.secure.put("aes-key", key);
        } catch (Exception e) {
            keyStatus.setText("Couldn't save the key: " + e.getMessage());
            return;
        }
        aes.setText("");
        keyStatus.setText("");
        robot.log("robot key saved");
        app.refresh();
    }

    private boolean saveAddress() {
        String v = ip.getText().toString().trim();
        if (!BleProtocol.isPrivateIp(v)) {
            ipStatus.setText("Enter a local network address, like 192.168.1.20.");
            return false;
        }
        robot.prefs.edit().putString("ip", v).apply();
        app.refresh();
        return true;
    }

    private void probe() {
        if (!saveAddress()) return;
        final String host = robot.ip();
        ipStatus.setText("Testing " + host + "…");
        new Thread(new Runnable() {
            @Override public void run() {
                boolean open = false;
                for (int port : new int[]{9991, 8081}) {
                    try {
                        Socket s = new Socket();
                        try {
                            s.connect(new InetSocketAddress(host, port), 2000);
                            open = true;
                        } finally { s.close(); }
                    } catch (Exception ignored) { }
                }
                final String result = open ? "Something is answering at " + host + ". Try Connect."
                        : "No answer at " + host + ". Check the address and the Wi-Fi network.";
                robot.ui.post(new Runnable() {
                    @Override public void run() { ipStatus.setText(result); }
                });
            }
        }).start();
    }

    private void discover() {
        ipStatus.setText("Searching the network…");
        new Thread(new Runnable() {
            @Override public void run() {
                // Many phones drop multicast unless a lock is held.
                WifiManager wifi = (WifiManager) app.getApplicationContext()
                        .getSystemService(Context.WIFI_SERVICE);
                WifiManager.MulticastLock lock = wifi.createMulticastLock("xyqen-discover");
                lock.acquire();
                final String address;
                try { address = RobotLink.discover(4000); } finally { lock.release(); }
                robot.ui.post(new Runnable() {
                    @Override public void run() {
                        if (address == null) {
                            ipStatus.setText("Not found. Copy the address from your router.");
                            return;
                        }
                        ip.setText(address);
                        if (saveAddress()) ipStatus.setText("Found your robot at " + address + ".");
                    }
                });
            }
        }).start();
    }

    // ---------- Bluetooth ----------
    private String[] blePermissions() {
        if (Build.VERSION.SDK_INT >= 31)
            return new String[]{Manifest.permission.BLUETOOTH_SCAN,
                    Manifest.permission.BLUETOOTH_CONNECT};
        return new String[]{Manifest.permission.ACCESS_FINE_LOCATION};
    }

    private boolean hasBlePermissions() {
        for (String p : blePermissions())
            if (app.checkSelfPermission(p) != PackageManager.PERMISSION_GRANTED) return false;
        return true;
    }

    void permissionResult(boolean granted) {
        if (granted) toggleScan();
        else pairStatus.setText("Bluetooth permission was denied. Everything else still works.");
    }

    private final ScanCallback callback = new ScanCallback() {
        @Override public void onScanResult(int type, ScanResult r) {
            final BluetoothDevice d = r.getDevice();
            String name = null;
            try { name = d.getName(); } catch (SecurityException ignored) { }
            if (name == null && r.getScanRecord() != null) name = r.getScanRecord().getDeviceName();
            final String label = (name == null ? "Robot (unnamed)" : name) + " · " + r.getRssi() + " dBm";
            robot.ui.post(new Runnable() {
                @Override public void run() {
                    if (!found.add(d.getAddress())) return;
                    Ui.button(devices, label, Ui.SECONDARY, new Runnable() {
                        @Override public void run() {
                            selected = d;
                            pairStatus.setText("Selected " + label);
                        }
                    });
                }
            });
        }

        @Override public void onScanFailed(final int error) {
            robot.ui.post(new Runnable() {
                @Override public void run() {
                    scanning = false;
                    scan.setText("Scan for robot");
                    pairStatus.setText("Scan failed (code " + error + ").");
                }
            });
        }
    };

    private void toggleScan() {
        BluetoothManager bm = (BluetoothManager) app.getSystemService(Context.BLUETOOTH_SERVICE);
        BluetoothAdapter a = bm == null ? null : bm.getAdapter();
        if (a == null || !a.isEnabled() || a.getBluetoothLeScanner() == null) {
            scanning = false;
            scan.setText("Scan for robot");
            pairStatus.setText("Turn Bluetooth on, then scan again.");
            return;
        }
        BluetoothLeScanner s = a.getBluetoothLeScanner();
        try {
            if (scanning) {
                s.stopScan(callback);
                scanning = false;
                scan.setText("Scan for robot");
                return;
            }
            found.clear();
            devices.removeAllViews();
            selected = null;
            List<ScanFilter> filters = new ArrayList<ScanFilter>();
            filters.add(new ScanFilter.Builder()
                    .setServiceUuid(ParcelUuid.fromString(BleProtocol.SERVICE_UUID)).build());
            s.startScan(filters, new ScanSettings.Builder()
                    .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build(), callback);
        } catch (SecurityException e) {
            pairStatus.setText("Bluetooth permission was denied.");
            return;
        }
        scanning = true;
        scan.setText("Stop scan");
        pairStatus.setText("Scanning… keep the phone close to the robot.");
        robot.ui.postDelayed(new Runnable() {
            @Override public void run() { if (scanning) toggleScan(); }
        }, 20000);
    }

    private void saveBle() {
        try {
            String k = bleKey.getText().toString().trim().toLowerCase(Locale.US);
            String v = bleIv.getText().toString().trim().toLowerCase(Locale.US);
            if (BleProtocol.hexToBytes(k).length != 16 || BleProtocol.hexToBytes(v).length != 16)
                throw new IllegalArgumentException("each must be 32 hex characters");
            robot.secure.put("ble-key", k);
            robot.secure.put("ble-iv", v);
            bleKey.setText("");
            bleIv.setText("");
            pairStatus.setText("Bluetooth key and IV saved.");
        } catch (Exception e) {
            pairStatus.setText("Not saved: " + e.getMessage());
        }
    }

    private void provision() {
        if (selected == null) { pairStatus.setText("Scan and pick your robot first."); return; }
        String k = robot.secure.get("ble-key"), v = robot.secure.get("ble-iv");
        if (k == null || v == null) { pairStatus.setText("Save the Bluetooth key and IV first."); return; }
        final byte[] key, iv;
        final String name = ssid.getText().toString();
        final String code = country.getText().toString().trim().toUpperCase(Locale.US);
        try {
            key = BleProtocol.hexToBytes(k);
            iv = BleProtocol.hexToBytes(v);
            BleProtocol.validateCredential(name, "SSID", 32);
            BleProtocol.validateCredential(pass.getText().toString(), "password", 63);
            BleProtocol.validateCountry(code);
        } catch (IllegalArgumentException e) {
            pairStatus.setText("Check your entry: " + e.getMessage());
            return;
        }
        new AlertDialog.Builder(app)
                .setTitle("Send Wi-Fi details to the robot?")
                .setMessage("They travel over Bluetooth with a fixed firmware key, so someone "
                        + "in radio range could read them. A separate network just for the "
                        + "robot is safest.")
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Send", new DialogInterface.OnClickListener() {
                    @Override public void onClick(DialogInterface d, int w) {
                        if (scanning) toggleScan();
                        pairing = new BlePairing(app, new BlePairing.Listener() {
                            @Override public void onStatus(String m) { pairStatus.setText(m); }
                            @Override public void onDone(boolean ok, String m) {
                                pairStatus.setText((ok ? "✓ " : "✗ ") + m);
                                pass.setText("");
                            }
                        });
                        try {
                            pairing.start(selected, name, pass.getText().toString(), code, key, iv);
                        } catch (RuntimeException e) {
                            pairStatus.setText("Couldn't pair: " + e.getMessage());
                        }
                    }
                }).show();
    }

    @Override String title() { return "Setup"; }

    @Override void onHide() { if (scanning) toggleScan(); }

    @Override void refresh() {
        String key = robot.aesKey();
        boolean hasKey = key != null && key.length() == 32;
        step1.setText((hasKey ? "✓ " : "1 · ") + (hasKey ? "Robot key saved (…"
                + key.substring(28) + ")" : "Robot key"));
        step1.setTextColor(hasKey ? Ui.GREEN : Ui.TEXT);
        step2.setText("2 · Robot address (" + robot.ip() + ")");
        step3.setText((robot.connected ? "✓ Connected" : "3 · Connect"));
        step3.setTextColor(robot.connected ? Ui.GREEN : Ui.TEXT);
        connect.setText(robot.connected ? "Disconnect" : robot.connecting ? "Cancel" : "Connect");
        linkStatus.setText(robot.status);
    }
}

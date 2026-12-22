package com.xyqen.patrol;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;

import java.nio.charset.StandardCharsets;
import java.security.KeyStore;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** User-entered BLE AES key/IV, encrypted at rest with an Android
 *  Keystore AES-GCM key. Values are never hardcoded, never logged,
 *  never backed up (allowBackup=false). Wi-Fi password is NOT stored. */
public final class SecureStore {
    private static final String ALIAS = "xyqen-go-ble-wrap";
    private final SharedPreferences prefs;

    public SecureStore(Context c) {
        prefs = c.getSharedPreferences("xyqen-go-secure", Context.MODE_PRIVATE);
    }

    private SecretKey wrapKey() throws Exception {
        KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
        ks.load(null);
        if (!ks.containsAlias(ALIAS)) {
            KeyGenerator g = KeyGenerator.getInstance(
                    KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
            g.init(new KeyGenParameterSpec.Builder(ALIAS,
                    KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                    .setKeySize(256).build());
            return g.generateKey();
        }
        return (SecretKey) ks.getKey(ALIAS, null);
    }

    public void put(String name, String value) throws Exception {
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.ENCRYPT_MODE, wrapKey());
        byte[] ct = c.doFinal(value.getBytes(StandardCharsets.UTF_8));
        prefs.edit()
                .putString(name + ".iv", Base64.encodeToString(c.getIV(), Base64.NO_WRAP))
                .putString(name + ".ct", Base64.encodeToString(ct, Base64.NO_WRAP))
                .apply();
    }

    public String get(String name) {
        try {
            String iv = prefs.getString(name + ".iv", null);
            String ct = prefs.getString(name + ".ct", null);
            if (iv == null || ct == null) return null;
            Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
            c.init(Cipher.DECRYPT_MODE, wrapKey(), new GCMParameterSpec(128,
                    Base64.decode(iv, Base64.NO_WRAP)));
            return new String(c.doFinal(Base64.decode(ct, Base64.NO_WRAP)),
                    StandardCharsets.UTF_8);
        } catch (Exception e) {
            return null; // corrupt/rotated keystore entry: treat as unset
        }
    }

    public boolean hasBleKeyIv() {
        return get("ble-key") != null && get("ble-iv") != null;
    }

    public void clearBleKeyIv() {
        prefs.edit().remove("ble-key.iv").remove("ble-key.ct")
                .remove("ble-iv.iv").remove("ble-iv.ct").apply();
    }
}

package com.xyqen.patrol;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.util.ArrayList;
import java.util.List;
import javax.crypto.Cipher;
import javax.crypto.spec.IvParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/**
 * BLE provisioning protocol, pure Java (no Android imports) so it is
 * unit-testable on the desktop JVM. Mirrors go2_pair/protocol.py.
 *
 * Original implementation from published protocol descriptions.
 * No exploit payload support: SSID/password are validated to reject
 * shell metacharacters because robot firmware mishandles them.
 *
 * The AES key/IV are NEVER hardcoded here; callers load them from a
 * secret store (0600 file / secure storage) and pass them in.
 */
public final class BleProtocol {

    public static final String SERVICE_UUID = "0000ffe0-0000-1000-8000-00805f9b34fb";
    public static final String NOTIFY_UUID  = "0000ffe1-0000-1000-8000-00805f9b34fb";
    public static final String WRITE_UUID   = "0000ffe2-0000-1000-8000-00805f9b34fb";

    public static final int CHUNK = 14;
    public static final int TX = 0x52;
    public static final int RX = 0x51;

    public static final int INST_HANDSHAKE = 1;
    public static final int INST_SERIAL    = 2;
    public static final int INST_INIT_WIFI = 3;
    public static final int INST_SSID      = 4;
    public static final int INST_PASSWORD  = 5;
    public static final int INST_COUNTRY   = 6;

    public static final int MODE_AP  = 1;
    public static final int MODE_STA = 2;

    /** Shell metacharacters + whitespace/control that must never reach firmware. */
    private static final String FORBIDDEN = ";$`\\\"'|&<>(){}\n\r\t\0";

    private BleProtocol() { }

    /**
     * Validate an SSID/password. Rejects null/empty, any of
     * ; $ ` " ' \ | &amp; &lt; &gt; ( ) { } newline CR tab NUL and any other
     * control character (&lt; 0x20, plus DEL 0x7F), and UTF-8 encodings
     * longer than maxLen bytes. Returns the UTF-8 bytes.
     */
    public static byte[] validateCredential(String value, String field, int maxLen)
            throws IllegalArgumentException {
        String name = (field == null || field.isEmpty()) ? "credential" : field;
        if (value == null || value.isEmpty()) {
            throw new IllegalArgumentException(name + " required");
        }
        if (maxLen <= 0) {
            throw new IllegalArgumentException(name + " maxLen must be positive");
        }
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            if (c < 0x20 || c == 0x7F || FORBIDDEN.indexOf(c) >= 0) {
                throw new IllegalArgumentException(name + " contains forbidden characters");
            }
        }
        byte[] raw = value.getBytes(StandardCharsets.UTF_8);
        if (raw.length > maxLen) {
            throw new IllegalArgumentException(name + " too long (>" + maxLen + " bytes)");
        }
        return raw;
    }

    /** Country must be exactly two uppercase letters, e.g. "US". */
    public static byte[] validateCountry(String code) throws IllegalArgumentException {
        if (code == null || code.length() != 2
                || code.charAt(0) < 'A' || code.charAt(0) > 'Z'
                || code.charAt(1) < 'A' || code.charAt(1) > 'Z') {
            throw new IllegalArgumentException("country must be two uppercase letters");
        }
        return code.getBytes(StandardCharsets.US_ASCII);
    }

    /** Two's-complement checksum: (-sum(body)) &amp; 0xFF, so sum incl. checksum == 0 mod 256. */
    public static int checksum(byte[] body) {
        if (body == null) {
            throw new IllegalArgumentException("body required");
        }
        int sum = 0;
        for (byte b : body) {
            sum += b & 0xFF;
        }
        return (-sum) & 0xFF;
    }

    /**
     * Build a TX plaintext packet: [TX, totalLen, instruction, payload..., checksum]
     * where totalLen = payload.length + 4. Null payload is treated as empty.
     */
    public static byte[] buildPlaintext(int instruction, byte[] payload)
            throws IllegalArgumentException {
        if (instruction < INST_HANDSHAKE || instruction > INST_COUNTRY) {
            throw new IllegalArgumentException("unknown instruction");
        }
        byte[] p = (payload == null) ? new byte[0] : payload;
        if (p.length + 4 > 255) {
            throw new IllegalArgumentException("payload too long");
        }
        byte[] out = new byte[p.length + 4];
        out[0] = (byte) TX;
        out[1] = (byte) (p.length + 4);
        out[2] = (byte) instruction;
        System.arraycopy(p, 0, out, 3, p.length);
        out[out.length - 1] = (byte) checksum(slice(out, 0, out.length - 1));
        return out;
    }

    public static final class Packet {
        public final int instruction;
        public final byte[] payload;

        public Packet(int instruction, byte[] payload) {
            this.instruction = instruction;
            this.payload = (payload == null) ? new byte[0] : payload.clone();
        }
    }

    /**
     * Parse an RX plaintext packet: [RX, totalLen, instruction, payload..., checksum].
     * Requires at least 5 bytes (1+ payload byte), matching the Python reference.
     */
    public static Packet parsePlaintext(byte[] data) throws IllegalArgumentException {
        if (data == null || data.length < 5 || (data[0] & 0xFF) != RX) {
            throw new IllegalArgumentException("bad response header");
        }
        if (data.length != (data[1] & 0xFF)) {
            throw new IllegalArgumentException("bad response length");
        }
        if (checksum(slice(data, 0, data.length - 1)) != (data[data.length - 1] & 0xFF)) {
            throw new IllegalArgumentException("bad response checksum");
        }
        return new Packet(data[2] & 0xFF, slice(data, 3, data.length - 1));
    }

    /** True iff data parses, instruction matches, and first payload byte is 0x01 (OK). */
    public static boolean responseOk(byte[] data, int expectedInstruction) {
        Packet p;
        try {
            p = parsePlaintext(data);
        } catch (IllegalArgumentException e) {
            return false;
        }
        return p.instruction == expectedInstruction
                && p.payload.length >= 1 && p.payload[0] == 1;
    }

    /**
     * Split data into CHUNK-byte pieces, each prefixed [index+1, total].
     * Empty (or null) data yields one chunk: [1, 1].
     */
    public static List<byte[]> chunkPayloads(byte[] data) {
        byte[] d = (data == null) ? new byte[0] : data;
        int total = Math.max(1, (d.length + CHUNK - 1) / CHUNK);
        if (total > 255) {
            throw new IllegalArgumentException("data too long to chunk");
        }
        List<byte[]> out = new ArrayList<>(total);
        for (int i = 0; i < total; i++) {
            int start = i * CHUNK;
            int len = Math.min(CHUNK, d.length - start);
            byte[] chunk = new byte[2 + Math.max(0, len)];
            chunk[0] = (byte) (i + 1);
            chunk[1] = (byte) total;
            if (len > 0) {
                System.arraycopy(d, start, chunk, 2, len);
            }
            out.add(chunk);
        }
        return out;
    }

    /** Handshake payload: [0, 0] followed by ASCII "unitree". */
    public static byte[] handshakePayload() {
        byte[] token = "unitree".getBytes(StandardCharsets.US_ASCII);
        byte[] out = new byte[2 + token.length];
        System.arraycopy(token, 0, out, 2, token.length);
        return out;
    }

    /**
     * AES-CFB encrypt. SunJCE "AES/CFB/NoPadding" uses a 128-bit segment
     * size (CFB128) by default -- verified against the NIST CFB128-AES128
     * known-answer vector in ProtocolTest, matching Python
     * cryptography's modes.CFB (also CFB128). Key must be 16/24/32 bytes,
     * IV 16 bytes; both are caller-supplied, never hardcoded.
     */
    public static byte[] aesCfbEncrypt(byte[] key, byte[] iv, byte[] data)
            throws IllegalArgumentException {
        return aesCfb(Cipher.ENCRYPT_MODE, key, iv, data);
    }

    /** AES-CFB128 decrypt; see {@link #aesCfbEncrypt}. */
    public static byte[] aesCfbDecrypt(byte[] key, byte[] iv, byte[] data)
            throws IllegalArgumentException {
        return aesCfb(Cipher.DECRYPT_MODE, key, iv, data);
    }

    private static byte[] aesCfb(int mode, byte[] key, byte[] iv, byte[] data) {
        if (key == null || (key.length != 16 && key.length != 24 && key.length != 32)) {
            throw new IllegalArgumentException("AES key must be 16, 24 or 32 bytes");
        }
        if (iv == null || iv.length != 16) {
            throw new IllegalArgumentException("AES IV must be 16 bytes");
        }
        if (data == null) {
            throw new IllegalArgumentException("data required");
        }
        try {
            Cipher cipher = Cipher.getInstance("AES/CFB/NoPadding");
            cipher.init(mode, new SecretKeySpec(key, "AES"), new IvParameterSpec(iv));
            return cipher.doFinal(data);
        } catch (GeneralSecurityException e) {
            throw new IllegalArgumentException("AES-CFB failed", e);
        }
    }

    /**
     * Decode hex (either case) of any even length. For a 16-byte key/IV the
     * caller passes exactly 32 hex chars and checks the result is 16 bytes.
     * Rejects null/empty, odd length, and non-hex characters (incl. spaces).
     */
    public static byte[] hexToBytes(String hex) throws IllegalArgumentException {
        if (hex == null || hex.isEmpty() || (hex.length() & 1) != 0) {
            throw new IllegalArgumentException("hex must be non-empty, even length");
        }
        byte[] out = new byte[hex.length() / 2];
        for (int i = 0; i < out.length; i++) {
            int hi = hexValue(hex.charAt(2 * i));
            int lo = hexValue(hex.charAt(2 * i + 1));
            if (hi < 0 || lo < 0) {
                throw new IllegalArgumentException("invalid hex character");
            }
            out[i] = (byte) ((hi << 4) | lo);
        }
        return out;
    }

    private static int hexValue(char c) {
        if (c >= '0' && c <= '9') return c - '0';
        if (c >= 'a' && c <= 'f') return c - 'a' + 10;
        if (c >= 'A' && c <= 'F') return c - 'A' + 10;
        return -1;
    }

    /**
     * True only for IPv4 private (10/8, 172.16/12, 192.168/16) or loopback
     * (127/8) addresses. Everything else -- public, link-local, CGNAT,
     * IPv6, hostnames, malformed input -- is false. Leading zeros rejected
     * (octal ambiguity in some parsers).
     */
    public static boolean isPrivateIp(String ip) {
        if (ip == null) {
            return false;
        }
        String[] parts = ip.split("\\.", -1);
        if (parts.length != 4) {
            return false;
        }
        int[] o = new int[4];
        for (int i = 0; i < 4; i++) {
            String s = parts[i];
            if (s.isEmpty() || s.length() > 3) {
                return false;
            }
            if (s.length() > 1 && s.charAt(0) == '0') {
                return false;
            }
            for (int j = 0; j < s.length(); j++) {
                char c = s.charAt(j);
                if (c < '0' || c > '9') {
                    return false;
                }
            }
            o[i] = Integer.parseInt(s);
            if (o[i] > 255) {
                return false;
            }
        }
        if (o[0] == 10 || o[0] == 127) {
            return true;
        }
        if (o[0] == 172 && o[1] >= 16 && o[1] <= 31) {
            return true;
        }
        return o[0] == 192 && o[1] == 168;
    }

    private static byte[] slice(byte[] data, int from, int toExclusive) {
        byte[] out = new byte[toExclusive - from];
        System.arraycopy(data, from, out, 0, out.length);
        return out;
    }
}

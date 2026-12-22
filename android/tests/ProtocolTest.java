import com.xyqen.patrol.BleProtocol;
import com.xyqen.patrol.Governor;

import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.List;

/**
 * Desktop test harness for BleProtocol + Governor (pure Java, no Android).
 * Run: javac -d /tmp/pt app/src/main/java/com/xyqen/patrol/BleProtocol.java \
 *        app/src/main/java/com/xyqen/patrol/Governor.java tests/ProtocolTest.java
 *      java -cp /tmp/pt ProtocolTest
 * Prints PASS count; throws AssertionError on first failure.
 */
public class ProtocolTest {

    private static int passed = 0;

    private static void check(boolean cond, String name) {
        if (!cond) {
            throw new AssertionError("FAIL: " + name);
        }
        passed++;
    }

    private static void checkBytes(byte[] actual, byte[] expected, String name) {
        check(Arrays.equals(actual, expected),
                name + " expected=" + Arrays.toString(expected)
                        + " actual=" + Arrays.toString(actual));
    }

    private static void checkThrows(Runnable r, String name) {
        try {
            r.run();
        } catch (IllegalArgumentException e) {
            passed++;
            return;
        }
        throw new AssertionError("FAIL (no IllegalArgumentException): " + name);
    }

    private static byte[] rxPacket(int inst, byte[] payload) {
        byte[] body = new byte[payload.length + 3];
        body[0] = (byte) BleProtocol.RX;
        body[1] = (byte) (payload.length + 4);
        body[2] = (byte) inst;
        System.arraycopy(payload, 0, body, 3, payload.length);
        byte[] out = Arrays.copyOf(body, body.length + 1);
        out[out.length - 1] = (byte) BleProtocol.checksum(body);
        return out;
    }

    public static void main(String[] args) {
        // --- constants ---
        check(BleProtocol.SERVICE_UUID.equals("0000ffe0-0000-1000-8000-00805f9b34fb"), "SERVICE_UUID");
        check(BleProtocol.NOTIFY_UUID.equals("0000ffe1-0000-1000-8000-00805f9b34fb"), "NOTIFY_UUID");
        check(BleProtocol.WRITE_UUID.equals("0000ffe2-0000-1000-8000-00805f9b34fb"), "WRITE_UUID");
        check(BleProtocol.INST_HANDSHAKE == 1 && BleProtocol.INST_SERIAL == 2
                && BleProtocol.INST_INIT_WIFI == 3 && BleProtocol.INST_SSID == 4
                && BleProtocol.INST_PASSWORD == 5 && BleProtocol.INST_COUNTRY == 6, "INST_* 1..6");
        check(BleProtocol.MODE_STA == 2 && BleProtocol.CHUNK == 14, "MODE_STA/CHUNK");

        // --- validateCredential: accepts ---
        checkBytes(BleProtocol.validateCredential("HomeWiFi-5G", "ssid", 32),
                "HomeWiFi-5G".getBytes(StandardCharsets.UTF_8), "ssid ok");
        checkBytes(BleProtocol.validateCredential("p@ss w0rd!#%^*_+-=[]:,./?", "password", 63),
                "p@ss w0rd!#%^*_+-=[]:,./?".getBytes(StandardCharsets.UTF_8), "password punctuation ok");
        check(BleProtocol.validateCredential("caf\u00e9", "ssid", 32).length == 5, "utf8 byte length");

        // --- validateCredential: rejects every forbidden char + control ---
        String forbidden = ";$`\"'\\|&<>(){}\n\r\t\0";
        for (int i = 0; i < forbidden.length(); i++) {
            String bad = "ab" + forbidden.charAt(i) + "cd";
            checkThrows(() -> BleProtocol.validateCredential(bad, "ssid", 32),
                    "forbidden char 0x" + Integer.toHexString(forbidden.charAt(i)));
        }
        checkThrows(() -> BleProtocol.validateCredential("a\u0001b", "ssid", 32), "control 0x01");
        checkThrows(() -> BleProtocol.validateCredential("a\u001Fb", "ssid", 32), "control 0x1F");
        checkThrows(() -> BleProtocol.validateCredential("a\u007Fb", "ssid", 32), "DEL 0x7F");
        checkThrows(() -> BleProtocol.validateCredential(null, "ssid", 32), "null credential");
        checkThrows(() -> BleProtocol.validateCredential("", "ssid", 32), "empty credential");
        checkThrows(() -> BleProtocol.validateCredential("123456789", "ssid", 8), "too long");
        check(BleProtocol.validateCredential("12345678", "ssid", 8).length == 8, "exactly maxLen ok");
        checkThrows(() -> BleProtocol.validateCredential("caf\u00e9", "ssid", 4), "utf8 too long by bytes");

        // --- validateCountry ---
        checkBytes(BleProtocol.validateCountry("US"), new byte[]{'U', 'S'}, "country US");
        checkBytes(BleProtocol.validateCountry("DE"), new byte[]{'D', 'E'}, "country DE");
        for (String bad : new String[]{null, "", "U", "USA", "us", "U1", "U ", " U"}) {
            checkThrows(() -> BleProtocol.validateCountry(bad), "country reject: " + bad);
        }

        // --- checksum ---
        check(BleProtocol.checksum(new byte[0]) == 0, "checksum empty");
        check(BleProtocol.checksum(new byte[]{0x52, 4, 1}) == ((-0x57) & 0xFF), "checksum value");
        checkThrows(() -> BleProtocol.checksum(null), "checksum null");

        // --- buildPlaintext / parsePlaintext / responseOk ---
        byte[] hs = BleProtocol.buildPlaintext(BleProtocol.INST_HANDSHAKE, BleProtocol.handshakePayload());
        check(hs[0] == (byte) 0x52 && hs[1] == 13 && hs[2] == 1, "build header/len/inst");
        check(BleProtocol.checksum(Arrays.copyOf(hs, hs.length - 1)) == (hs[hs.length - 1] & 0xFF),
                "build checksum byte");
        int sum = 0;
        for (byte b : hs) sum += b & 0xFF;
        check((sum & 0xFF) == 0, "packet sums to 0 mod 256");
        check(BleProtocol.buildPlaintext(2, null).length == 4, "null payload = empty");
        check(BleProtocol.buildPlaintext(6, new byte[251]).length == 255, "max payload 251");
        checkThrows(() -> BleProtocol.buildPlaintext(0, new byte[0]), "inst 0 rejected");
        checkThrows(() -> BleProtocol.buildPlaintext(7, new byte[0]), "inst 7 rejected");
        checkThrows(() -> BleProtocol.buildPlaintext(1, new byte[252]), "payload 252 rejected");

        BleProtocol.Packet pkt = BleProtocol.parsePlaintext(rxPacket(2, new byte[]{1, 'A', 'B'}));
        check(pkt.instruction == 2, "parse instruction");
        checkBytes(pkt.payload, new byte[]{1, 'A', 'B'}, "parse payload");
        checkThrows(() -> BleProtocol.parsePlaintext(null), "parse null");
        checkThrows(() -> BleProtocol.parsePlaintext(new byte[4]), "parse too short");
        checkThrows(() -> BleProtocol.parsePlaintext(hs), "parse TX header rejected");
        byte[] badLen = rxPacket(1, new byte[]{1});
        badLen[1] = 99;
        checkThrows(() -> BleProtocol.parsePlaintext(badLen), "parse bad length");
        byte[] badCrc = rxPacket(1, new byte[]{1});
        badCrc[badCrc.length - 1] ^= 1;
        checkThrows(() -> BleProtocol.parsePlaintext(badCrc), "parse bad checksum");

        check(BleProtocol.responseOk(rxPacket(1, new byte[]{1}), 1), "responseOk true");
        check(!BleProtocol.responseOk(rxPacket(1, new byte[]{0}), 1), "responseOk payload 0");
        check(!BleProtocol.responseOk(rxPacket(2, new byte[]{1}), 1), "responseOk wrong inst");
        check(!BleProtocol.responseOk(badCrc, 1), "responseOk bad checksum");
        check(!BleProtocol.responseOk(null, 1), "responseOk null");

        // --- chunkPayloads ---
        List<byte[]> empty = BleProtocol.chunkPayloads(new byte[0]);
        check(empty.size() == 1, "chunk empty count");
        checkBytes(empty.get(0), new byte[]{1, 1}, "chunk empty [1,1]");
        List<byte[]> one = BleProtocol.chunkPayloads(new byte[14]);
        check(one.size() == 1 && one.get(0).length == 16
                && one.get(0)[0] == 1 && one.get(0)[1] == 1, "chunk exactly 14");
        byte[] data29 = new byte[29];
        for (int i = 0; i < 29; i++) data29[i] = (byte) i;
        List<byte[]> three = BleProtocol.chunkPayloads(data29);
        check(three.size() == 3, "chunk 29 -> 3");
        check(three.get(0)[0] == 1 && three.get(0)[1] == 3 && three.get(0).length == 16, "chunk 1 hdr");
        check(three.get(1)[0] == 2 && three.get(1)[1] == 3 && three.get(1).length == 16, "chunk 2 hdr");
        check(three.get(2)[0] == 3 && three.get(2)[1] == 3 && three.get(2).length == 3
                && three.get(2)[2] == 28, "chunk 3 tail");
        byte[] rejoined = new byte[29];
        int pos = 0;
        for (byte[] c : three) {
            System.arraycopy(c, 2, rejoined, pos, c.length - 2);
            pos += c.length - 2;
        }
        checkBytes(rejoined, data29, "chunk rejoin roundtrip");

        // --- handshakePayload ---
        checkBytes(BleProtocol.handshakePayload(),
                new byte[]{0, 0, 'u', 'n', 'i', 't', 'r', 'e', 'e'}, "handshake payload");

        // --- hexToBytes ---
        checkBytes(BleProtocol.hexToBytes("00ff10AB"), new byte[]{0, (byte) 0xFF, 0x10, (byte) 0xAB},
                "hex mixed case");
        check(BleProtocol.hexToBytes("0123456789abcdef0123456789ABCDEF").length == 16,
                "32 hex chars -> 16 bytes (key/iv)");
        for (String bad : new String[]{null, "", "0", "abc", "zz", "0g", "00 ff", "0x00"}) {
            checkThrows(() -> BleProtocol.hexToBytes(bad), "hex reject: " + bad);
        }

        // --- AES-CFB: NIST SP 800-38A CFB128-AES128 known-answer vector ---
        // Proves SunJCE "AES/CFB/NoPadding" segment size is 128 (CFB128),
        // matching Python cryptography modes.CFB. Test key/IV only, not real.
        byte[] key = BleProtocol.hexToBytes("2b7e151628aed2a6abf7158809cf4f3c");
        byte[] iv = BleProtocol.hexToBytes("000102030405060708090a0b0c0d0e0f");
        byte[] pt = BleProtocol.hexToBytes("6bc1bee22e409f96e93d7e117393172a");
        byte[] expectedCt = BleProtocol.hexToBytes("3b3fd92eb72dad20333449f8e83cfb4a");
        checkBytes(BleProtocol.aesCfbEncrypt(key, iv, pt), expectedCt, "AES-CFB128 NIST vector");
        checkBytes(BleProtocol.aesCfbDecrypt(key, iv, expectedCt), pt, "AES-CFB128 NIST decrypt");
        byte[] msg = BleProtocol.buildPlaintext(BleProtocol.INST_HANDSHAKE,
                BleProtocol.handshakePayload());
        checkBytes(BleProtocol.aesCfbDecrypt(key, iv, BleProtocol.aesCfbEncrypt(key, iv, msg)),
                msg, "AES-CFB packet roundtrip (non-block-multiple)");
        check(BleProtocol.aesCfbEncrypt(key, iv, new byte[0]).length == 0, "AES-CFB empty");
        checkThrows(() -> BleProtocol.aesCfbEncrypt(new byte[15], iv, pt), "AES key 15 rejected");
        checkThrows(() -> BleProtocol.aesCfbEncrypt(key, new byte[15], pt), "AES iv 15 rejected");
        checkThrows(() -> BleProtocol.aesCfbEncrypt(null, iv, pt), "AES key null");
        checkThrows(() -> BleProtocol.aesCfbDecrypt(key, iv, null), "AES data null");

        // --- isPrivateIp ---
        for (String ip : new String[]{"10.0.0.1", "10.255.255.255", "172.16.0.1", "172.31.255.1",
                "192.168.1.1", "192.168.0.254", "127.0.0.1", "127.5.0.9"}) {
            check(BleProtocol.isPrivateIp(ip), "private: " + ip);
        }
        for (String ip : new String[]{null, "", "8.8.8.8", "1.1.1.1", "172.15.0.1", "172.32.0.1",
                "192.167.1.1", "169.254.1.1", "100.64.0.1", "0.0.0.0", "255.255.255.255",
                "192.168.1", "192.168.1.1.1", "192.168.1.256", "192.168.01.1", "192.168.1.-1",
                "192.168.1.a", "192.168.1.1 ", " 192.168.1.1", "::1", "fe80::1", "localhost"}) {
            check(!BleProtocol.isPrivateIp(ip), "not private: " + ip);
        }

        // --- Governor ---
        check(Governor.CAP_V == 0.6 && Governor.CAP_W == 0.8, "caps 0.6/0.8");
        check(Governor.clampV(0.3) == 0.3 && Governor.clampV(2.0) == 0.6
                && Governor.clampV(-2.0) == -0.6, "clampV");
        check(Governor.clampW(0.5) == 0.5 && Governor.clampW(9.0) == 0.8
                && Governor.clampW(-9.0) == -0.8, "clampW");
        check(Governor.clamp(5.0, 1.5) == 1.5 && Governor.clamp(-5.0, 1.5) == -1.5
                && Governor.clamp(0.25, 1.5) == 0.25, "clamp generic");
        check(Governor.clampV(Double.NaN) == 0.0 && Governor.clampW(Double.NaN) == 0.0, "NaN -> 0");
        check(Governor.clampV(Double.POSITIVE_INFINITY) == 0.6
                && Governor.clampW(Double.NEGATIVE_INFINITY) == -0.8, "infinity clamps");
        check(Governor.verdict(true, true, true).equals("REFUSED e-stop latched"), "verdict latched");
        check(Governor.verdict(true, false, false).equals("REFUSED e-stop latched"),
                "verdict latch wins over deadman/link");
        check(Governor.verdict(false, false, true).equals("REFUSED dead-man not held"), "verdict deadman");
        check(Governor.verdict(false, false, false).equals("REFUSED dead-man not held"),
                "verdict deadman wins over link");
        check(Governor.verdict(false, true, false).equals("REFUSED no link (stub down)"), "verdict link");
        check(Governor.verdict(false, true, true)
                .equals("ACCEPTED by mock governor \u2192 discarded (no egress)"), "verdict accepted");
        check(Governor.allowed(false, true, true) && !Governor.allowed(true, true, true)
                && !Governor.allowed(false, false, true) && !Governor.allowed(false, true, false),
                "allowed()");

        System.out.println("PASS " + passed + " checks");
    }
}

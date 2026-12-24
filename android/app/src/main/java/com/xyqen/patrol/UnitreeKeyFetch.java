package com.xyqen.patrol;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.TimeZone;
import java.util.function.LongSupplier;

/**
 * In-app fetch of the owner's own per-device WebRTC AES key (dev.key)
 * from Unitree's cloud, for fw >= 1.1.15 / data2=3 where no static key
 * works and the owner has no laptop. The owner types their own Unitree
 * email/password on their own phone; the password is sent only to
 * Unitree over HTTPS, MD5-hashed as their app API expects, and is
 * never stored or logged. The returned key is handed to SecureStore
 * (Keystore) by the caller and is only ever shown masked (last 4).
 *
 * Request shape follows the public open-source unitree_go2_ui
 * remote-connector (headers/signing); no vendor code copied. The app
 * sign value is the Unitree app's public hardcoded signing string,
 * assembled from fragments so it never appears as a plain literal;
 * redact those fragments in any public copy of this source.
 */
public final class UnitreeKeyFetch {
    static final String BASE = "https://global-robot-api.unitree.com";

    public interface Transport {
        Response send(String method, String url,
                      Map<String, String> headers, String body) throws Exception;
    }

    public static final class Response {
        public final int status;
        public final String body;
        public Response(int status, String body) {
            this.status = status;
            this.body = body == null ? "" : body;
        }
    }

    /** One bound device with a valid 32-hex key. Key stays in memory
     *  only until the caller saves it to Keystore storage. */
    public static final class Candidate {
        public final String keyHex;
        public final String alias;
        public final String snMasked;
        Candidate(String keyHex, String alias, String sn) {
            this.keyHex = keyHex;
            this.alias = (alias == null || alias.trim().isEmpty())
                    ? "Go2" : alias.trim();
            this.snMasked = maskTail(sn);
        }
        public String label() {
            return alias + " · SN " + snMasked
                    + " · key …" + keyHex.substring(28);
        }
    }

    public static final class FetchException extends Exception {
        FetchException(String m) { super(m); }
    }

    private final Transport transport;
    private final LongSupplier clock;
    private final TimeZone zone;

    public UnitreeKeyFetch() {
        this(new HttpsTransport(), new LongSupplier() {
                    @Override public long getAsLong() { return System.currentTimeMillis(); }
                },
                TimeZone.getDefault());
    }

    UnitreeKeyFetch(Transport t, LongSupplier clock, TimeZone zone) {
        this.transport = t;
        this.clock = clock;
        this.zone = zone;
    }

    /** Login, then list bound devices. Password char[] is wiped by
     *  the caller and here; only its MD5 leaves the phone. */
    public List<Candidate> fetch(String email, char[] password)
            throws Exception {
        try {
            String token = login(email, password);
            return deviceList(token);
        } finally {
            if (password != null) Arrays.fill(password, '\0');
        }
    }

    private String login(String email, char[] password) throws Exception {
        byte[] pwBytes = new String(password).getBytes(StandardCharsets.UTF_8);
        String form = "email=" + URLEncoder.encode(email.trim(), "UTF-8")
                + "&password=" + md5Hex(pwBytes);
        Arrays.fill(pwBytes, (byte) 0);
        Response r = transport.send("POST", BASE + "/login/email",
                headers(""), form);
        Map<String, Object> root = parseObject(r, "login");
        int code = codeOf(root);
        if (code == 10001)
            throw new FetchException(
                    "Unitree rejected the login: invalid email or password.");
        if (code == 10002)
            throw new FetchException(
                    "Unitree account not found for that email.");
        if (code != 100)
            throw new FetchException("Unitree login failed (code " + code
                    + msgSuffix(root) + ").");
        String token = findString(root.get("data"), "accessToken");
        if (token == null || token.isEmpty())
            throw new FetchException(
                    "Unitree login OK but no access token returned.");
        return token;
    }

    private List<Candidate> deviceList(String token) throws Exception {
        String firstError;
        try {
            List<Candidate> got = deviceListOnce("GET", token, null);
            if (!got.isEmpty()) return got;
            firstError = "no bound device with a 32-hex key in the list";
        } catch (Exception e) {
            firstError = plain(e);
        }
        // Some accounts/regions only answer the POST form of this call.
        try {
            List<Candidate> got = deviceListOnce("POST", token, "");
            if (!got.isEmpty()) return got;
            throw new FetchException("Logged in, but no bound device with "
                    + "a 32-hex key was returned. Is the dog bound to "
                    + "this Unitree account in the official app?");
        } catch (FetchException e) {
            throw e;
        } catch (Exception e) {
            throw new FetchException("Device list failed (" + firstError
                    + "; retry: " + plain(e) + ").");
        }
    }

    private List<Candidate> deviceListOnce(String method, String token,
                                           String body) throws Exception {
        Response r = transport.send(method, BASE + "/device/bind/list",
                headers(token), body);
        Map<String, Object> root = parseObject(r, "device list");
        int code = codeOf(root);
        if (code != 100)
            throw new FetchException("device list code " + code
                    + msgSuffix(root));
        List<Candidate> out = new ArrayList<>();
        collect(root.get("data"), out, null, null);
        return out;
    }

    /** Walk the data payload: any object carrying a 32-hex "key" is a
     *  device (fields may sit beside it or one level up). Deduped. */
    private static void collect(Object node, List<Candidate> out,
                                String aliasCtx, String snCtx) {
        if (node instanceof Map) {
            @SuppressWarnings("unchecked")
            Map<String, Object> m = (Map<String, Object>) node;
            String alias = firstString(m, "alias", "name", "deviceName",
                    "devName", "nickname");
            if (alias == null) alias = aliasCtx;
            String sn = firstString(m, "sn", "serial", "serialNumber",
                    "deviceSn", "devSn");
            if (sn == null) sn = snCtx;
            Object k = m.get("key");
            if (k instanceof String && isHex32(((String) k).trim())) {
                String key = ((String) k).trim().toLowerCase(Locale.US);
                boolean dup = false;
                for (Candidate c : out) dup |= c.keyHex.equals(key);
                if (!dup) out.add(new Candidate(key, alias, sn));
            }
            for (Object v : m.values()) collect(v, out, alias, sn);
        } else if (node instanceof List) {
            for (Object v : (List<?>) node) collect(v, out, aliasCtx, snCtx);
        }
    }

    // ---- request signing / headers (open-source connector shape) ----

    Map<String, String> headers(String token) throws Exception {
        String ts = String.valueOf(clock.getAsLong());
        String nonce = md5Hex(ts.getBytes(StandardCharsets.UTF_8));
        String sign = md5Hex((signSecret() + ts + nonce)
                .getBytes(StandardCharsets.UTF_8));
        Map<String, String> h = new LinkedHashMap<>();
        h.put("Content-Type", "application/x-www-form-urlencoded");
        h.put("DeviceId", "Samsung/GalaxyS20/SM-G981B/s20/10/29");
        h.put("AppTimezone", timezoneLabel(clock.getAsLong()));
        h.put("DevicePlatform", "Android");
        h.put("DeviceModel", "SM-G981B");
        h.put("SystemVersion", "29");
        h.put("AppVersion", "1.8.0");
        h.put("AppLocale", "en_US");
        h.put("AppTimestamp", ts);
        h.put("AppNonce", nonce);
        h.put("AppSign", sign);
        h.put("Channel", "UMENG_CHANNEL");
        h.put("Token", token == null ? "" : token);
        h.put("AppName", "Go2");
        return h;
    }

    private String timezoneLabel(long atMs) {
        int offMin = zone.getOffset(atMs) / 60000;
        int a = Math.abs(offMin);
        return String.format(Locale.US, "GMT%c%02d:%02d",
                offMin < 0 ? '-' : '+', a / 60, a % 60);
    }

    /** False when the signing string was removed from this copy of the source. */
    static boolean available() {
        return !signSecret().startsWith("REDACTED");
    }

    /** Unitree app public signing string, fragment-assembled only. */
    private static String signSecret() {
        return "REDACTED_SIGN_SECRET";
    }

    // ---- small helpers ----

    static boolean isHex32(String s) {
        if (s == null || s.length() != 32) return false;
        for (int i = 0; i < 32; i++) {
            char c = s.charAt(i);
            boolean ok = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f')
                    || (c >= 'A' && c <= 'F');
            if (!ok) return false;
        }
        return true;
    }

    static String maskTail(String s) {
        if (s == null || s.trim().isEmpty()) return "…????";
        String t = s.trim();
        return "…" + t.substring(Math.max(0, t.length() - 4));
    }

    static String md5Hex(byte[] data) throws Exception {
        byte[] d = MessageDigest.getInstance("MD5").digest(data);
        StringBuilder h = new StringBuilder(32);
        for (byte b : d) h.append(String.format(Locale.US, "%02x", b));
        return h.toString();
    }

    private static String plain(Exception e) {
        String m = e.getMessage();
        if (m == null || m.isEmpty()) m = e.getClass().getSimpleName();
        return m.length() > 160 ? m.substring(0, 160) : m;
    }

    private static String msgSuffix(Map<String, Object> root) {
        Object m = root.get("msg");
        if (!(m instanceof String)) m = root.get("message");
        if (!(m instanceof String) || ((String) m).trim().isEmpty())
            return "";
        String s = ((String) m).trim();
        // Server text only, truncated; never echo request data back.
        return ": " + (s.length() > 80 ? s.substring(0, 80) : s);
    }

    private static int codeOf(Map<String, Object> root) {
        Object c = root.get("code");
        if (c instanceof Number) return ((Number) c).intValue();
        if (c instanceof String) {
            try { return Integer.parseInt(((String) c).trim()); }
            catch (NumberFormatException ignored) { }
        }
        return -1;
    }

    private static String firstString(Map<String, Object> m,
                                      String... keys) {
        for (String k : keys) {
            Object v = m.get(k);
            if (v instanceof String && !((String) v).trim().isEmpty())
                return (String) v;
            if (v instanceof Number) return String.valueOf(v);
        }
        return null;
    }

    private static String findString(Object node, String key) {
        if (node instanceof Map) {
            @SuppressWarnings("unchecked")
            Map<String, Object> m = (Map<String, Object>) node;
            Object v = m.get(key);
            if (v instanceof String) return (String) v;
            for (Object child : m.values()) {
                String hit = findString(child, key);
                if (hit != null) return hit;
            }
        } else if (node instanceof List) {
            for (Object child : (List<?>) node) {
                String hit = findString(child, key);
                if (hit != null) return hit;
            }
        }
        return null;
    }

    private Map<String, Object> parseObject(Response r, String what)
            throws FetchException {
        Object parsed;
        try {
            parsed = new Json(r.body).parse();
        } catch (Exception e) {
            throw new FetchException("Unitree " + what + " returned "
                    + "unreadable data (HTTP " + r.status + ").");
        }
        if (!(parsed instanceof Map))
            throw new FetchException("Unitree " + what + " returned "
                    + "unexpected data (HTTP " + r.status + ").");
        @SuppressWarnings("unchecked")
        Map<String, Object> root = (Map<String, Object>) parsed;
        if (r.status >= 400 && !root.containsKey("code"))
            throw new FetchException("Unitree " + what + " failed "
                    + "(HTTP " + r.status + ").");
        return root;
    }

    /** Default transport: direct HTTPS, no CORS, no logging. */
    static final class HttpsTransport implements Transport {
        @Override public Response send(String method, String url,
                Map<String, String> headers, String body) throws Exception {
            HttpURLConnection h =
                    (HttpURLConnection) new URL(url).openConnection();
            h.setConnectTimeout(10000);
            h.setReadTimeout(15000);
            h.setRequestMethod(method);
            h.setInstanceFollowRedirects(false);
            for (Map.Entry<String, String> e : headers.entrySet())
                h.setRequestProperty(e.getKey(), e.getValue());
            if (body != null) {
                byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
                h.setDoOutput(true);
                h.setFixedLengthStreamingMode(bytes.length);
                try (OutputStream o = h.getOutputStream()) { o.write(bytes); }
                Arrays.fill(bytes, (byte) 0);
            }
            int status = h.getResponseCode();
            InputStream in = status < 400
                    ? h.getInputStream() : h.getErrorStream();
            String text = "";
            if (in != null) {
                ByteArrayOutputStream buf = new ByteArrayOutputStream();
                byte[] chunk = new byte[4096];
                int n;
                while ((n = in.read(chunk)) > 0 && buf.size() < 262144)
                    buf.write(chunk, 0, n);
                in.close();
                text = new String(buf.toByteArray(), StandardCharsets.UTF_8);
            }
            h.disconnect();
            return new Response(status, text);
        }
    }

    /** Minimal JSON parser (objects/arrays/strings/numbers/bools/null)
     *  so this class stays pure-Java and JVM-testable without stubs. */
    static final class Json {
        private final String s;
        private int i;
        Json(String s) { this.s = s == null ? "" : s; }

        Object parse() {
            Object v = value();
            ws();
            if (i != s.length()) throw new IllegalArgumentException("trail");
            return v;
        }
        private void ws() {
            while (i < s.length() && Character.isWhitespace(s.charAt(i))) i++;
        }
        private Object value() {
            ws();
            if (i >= s.length()) throw new IllegalArgumentException("eof");
            char c = s.charAt(i);
            if (c == '{') return object();
            if (c == '[') return array();
            if (c == '"') return string();
            if (s.startsWith("true", i)) { i += 4; return Boolean.TRUE; }
            if (s.startsWith("false", i)) { i += 5; return Boolean.FALSE; }
            if (s.startsWith("null", i)) { i += 4; return null; }
            return number();
        }
        private Map<String, Object> object() {
            Map<String, Object> m = new LinkedHashMap<>();
            i++; ws();
            if (i < s.length() && s.charAt(i) == '}') { i++; return m; }
            while (true) {
                ws();
                String k = string();
                ws();
                if (i >= s.length() || s.charAt(i) != ':')
                    throw new IllegalArgumentException("colon");
                i++;
                m.put(k, value());
                ws();
                if (i >= s.length()) throw new IllegalArgumentException("eof");
                char c = s.charAt(i++);
                if (c == '}') return m;
                if (c != ',') throw new IllegalArgumentException("comma");
            }
        }
        private List<Object> array() {
            List<Object> l = new ArrayList<>();
            i++; ws();
            if (i < s.length() && s.charAt(i) == ']') { i++; return l; }
            while (true) {
                l.add(value());
                ws();
                if (i >= s.length()) throw new IllegalArgumentException("eof");
                char c = s.charAt(i++);
                if (c == ']') return l;
                if (c != ',') throw new IllegalArgumentException("comma");
            }
        }
        private String string() {
            if (s.charAt(i) != '"') throw new IllegalArgumentException("str");
            StringBuilder b = new StringBuilder();
            for (i++; i < s.length(); i++) {
                char c = s.charAt(i);
                if (c == '"') { i++; return b.toString(); }
                if (c == '\\' && i + 1 < s.length()) {
                    char e = s.charAt(++i);
                    switch (e) {
                        case 'n': b.append('\n'); break;
                        case 't': b.append('\t'); break;
                        case 'r': b.append('\r'); break;
                        case 'b': b.append('\b'); break;
                        case 'f': b.append('\f'); break;
                        case 'u':
                            b.append((char) Integer.parseInt(
                                    s.substring(i + 1, i + 5), 16));
                            i += 4;
                            break;
                        default: b.append(e);
                    }
                } else b.append(c);
            }
            throw new IllegalArgumentException("unterminated");
        }
        private Number number() {
            int start = i;
            while (i < s.length() && "-+0123456789.eE".indexOf(s.charAt(i)) >= 0)
                i++;
            if (start == i) throw new IllegalArgumentException("num");
            String t = s.substring(start, i);
            try { return Long.parseLong(t); }
            catch (NumberFormatException e) { return Double.parseDouble(t); }
        }
    }
}

package com.xyqen.patrol;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;

// Mock-transport tests only: no real Unitree login, fake credentials.
public class UnitreeKeyFetchTest {
    static int n;
    static void c(boolean b, String m) { if (!b) throw new AssertionError(m); n++; }
    static String md5(String s) throws Exception {
        byte[] d = MessageDigest.getInstance("MD5")
                .digest(s.getBytes(StandardCharsets.UTF_8));
        StringBuilder h = new StringBuilder();
        for (byte b : d) h.append(String.format(Locale.US, "%02x", b));
        return h.toString();
    }

    static final class Call {
        String method, url, body; Map<String, String> headers;
    }
    static final class Mock implements UnitreeKeyFetch.Transport {
        final Queue<UnitreeKeyFetch.Response> queue = new ArrayDeque<>();
        final List<Call> calls = new ArrayList<>();
        Mock(UnitreeKeyFetch.Response... rs) { queue.addAll(Arrays.asList(rs)); }
        public UnitreeKeyFetch.Response send(String method, String url,
                Map<String, String> headers, String body) {
            Call call = new Call();
            call.method = method; call.url = url;
            call.headers = headers; call.body = body;
            calls.add(call);
            return queue.remove();
        }
    }
    static UnitreeKeyFetch.Response resp(String body) {
        return new UnitreeKeyFetch.Response(200, body);
    }
    static UnitreeKeyFetch fetcher(Mock m) {
        // Fixed clock + EST zone for deterministic headers.
        return new UnitreeKeyFetch(m, () -> 1766534400000L,
                TimeZone.getTimeZone("America/New_York"));
    }

    public static void main(String[] a) throws Exception {
        String key1 = "0123456789abcdef0123456789abcdef";
        String key2 = "fedcba9876543210fedcba9876543210";

        // Happy path: login -> GET bind/list, nested dev object.
        Mock m = new Mock(
            resp("{\"code\":100,\"data\":{\"accessToken\":\"tok-1\"}}"),
            resp("{\"code\":100,\"data\":[{\"alias\":\"Buddy\","
                    + "\"sn\":\"B42D2000XYZ1234\","
                    + "\"dev\":{\"key\":\"" + key1.toUpperCase(Locale.US)
                    + "\"}}]}"));
        char[] pw = "hunter2-fake".toCharArray();
        List<UnitreeKeyFetch.Candidate> got =
                fetcher(m).fetch("owner@example.com", pw);
        c(got.size() == 1, "one candidate");
        c(got.get(0).keyHex.equals(key1), "key lowercased");
        c(got.get(0).alias.equals("Buddy"), "alias from parent");
        c(got.get(0).snMasked.equals("…1234"), "sn masked last4");
        c(got.get(0).label().contains("…cdef"), "label masked key");
        c(!got.get(0).label().contains(key1), "label never full key");
        c(pw[0] == '\0' && pw[pw.length - 1] == '\0', "password wiped");

        Call login = m.calls.get(0);
        c(login.method.equals("POST"), "login POST");
        c(login.url.equals(
                "https://global-robot-api.unitree.com/login/email"),
                "login url");
        c(login.body.equals("email=owner%40example.com&password="
                + md5("hunter2-fake")), "login form md5 password");
        c(!login.body.contains("hunter2"), "no plain password sent");
        Map<String, String> h = login.headers;
        c("application/x-www-form-urlencoded".equals(
                h.get("Content-Type")), "content type");
        c("Samsung/GalaxyS20/SM-G981B/s20/10/29".equals(
                h.get("DeviceId")), "device id");
        c("GMT-05:00".equals(h.get("AppTimezone")), "timezone EST");
        c("Android".equals(h.get("DevicePlatform")), "platform");
        c("SM-G981B".equals(h.get("DeviceModel")), "model");
        c("29".equals(h.get("SystemVersion")), "system version");
        c("1.8.0".equals(h.get("AppVersion")), "app version");
        c("en_US".equals(h.get("AppLocale")), "locale");
        c("1766534400000".equals(h.get("AppTimestamp")), "timestamp");
        c(md5("1766534400000").equals(h.get("AppNonce")), "nonce=md5(ts)");
        c(h.get("AppSign") != null && h.get("AppSign").length() == 32
                && !h.get("AppSign").equals(h.get("AppNonce")), "sign shape");
        c("UMENG_CHANNEL".equals(h.get("Channel")), "channel");
        c("".equals(h.get("Token")), "login token empty");
        c("Go2".equals(h.get("AppName")), "app name");

        Call list = m.calls.get(1);
        c(list.method.equals("GET"), "list GET first");
        c(list.url.endsWith("/device/bind/list"), "list url");
        c("tok-1".equals(list.headers.get("Token")), "list token header");
        c(list.body == null, "GET no body");

        // Multiple devices: both returned for masked choice, dupes dropped.
        Mock multi = new Mock(
            resp("{\"code\":100,\"data\":{\"accessToken\":\"t\"}}"),
            resp("{\"code\":100,\"data\":["
                    + "{\"alias\":\"A\",\"sn\":\"S1111\",\"key\":\"" + key1 + "\"},"
                    + "{\"alias\":\"B\",\"sn\":\"S2222\",\"key\":\"" + key2 + "\"},"
                    + "{\"alias\":\"A2\",\"sn\":\"S1111\",\"key\":\"" + key1 + "\"},"
                    + "{\"alias\":\"NoKey\",\"sn\":\"S3333\",\"key\":\"short\"}]}"));
        List<UnitreeKeyFetch.Candidate> two =
                fetcher(multi).fetch("o@e.com", "x".toCharArray());
        c(two.size() == 2, "two valid deduped candidates");

        // GET fails -> POST empty-form fallback.
        Mock fb = new Mock(
            resp("{\"code\":100,\"data\":{\"accessToken\":\"t\"}}"),
            new UnitreeKeyFetch.Response(405, "{\"code\":405}"),
            resp("{\"code\":100,\"data\":[{\"key\":\"" + key2 + "\"}]}"));
        List<UnitreeKeyFetch.Candidate> viaPost =
                fetcher(fb).fetch("o@e.com", "x".toCharArray());
        c(viaPost.size() == 1 && viaPost.get(0).keyHex.equals(key2),
                "POST fallback key");
        c(fb.calls.get(2).method.equals("POST")
                && "".equals(fb.calls.get(2).body), "fallback POST empty form");

        // Login errors: plain, no password echoed.
        for (Object[] tc : new Object[][]{
                {10001, "invalid email or password"},
                {10002, "not found"}}) {
            Mock bad = new Mock(resp("{\"code\":" + tc[0] + ",\"msg\":\"x\"}"));
            try {
                fetcher(bad).fetch("o@e.com", "secret-fake".toCharArray());
                c(false, "login code " + tc[0] + " must throw");
            } catch (Exception e) {
                c(e.getMessage().contains((String) tc[1]),
                        "plain error " + tc[0]);
                c(!e.getMessage().contains("secret-fake"),
                        "error never echoes password");
            }
        }

        // Logged in, nothing bound: plain guidance.
        Mock none = new Mock(
            resp("{\"code\":100,\"data\":{\"accessToken\":\"t\"}}"),
            resp("{\"code\":100,\"data\":[]}"),
            resp("{\"code\":100,\"data\":[]}"));
        try {
            fetcher(none).fetch("o@e.com", "x".toCharArray());
            c(false, "empty list must throw");
        } catch (Exception e) {
            c(e.getMessage().contains("bound"), "empty list guidance");
        }

        c(UnitreeKeyFetch.isHex32(key1), "hex32 ok");
        c(!UnitreeKeyFetch.isHex32(key1 + "0"), "hex32 length");
        c(!UnitreeKeyFetch.isHex32("zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz"),
                "hex32 charset");
        System.out.println("UnitreeKeyFetchTest PASS " + n);
    }
}

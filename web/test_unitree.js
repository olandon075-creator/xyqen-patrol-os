// Mock-fetch tests only: no real Unitree login, fake credentials.
const U = require('./unitree.js'), C = require('./crypto.js');
const nc = require('crypto');
let n = 0; const ok = (c, m) => { n++; if (!c) throw new Error(m); };
const key1 = '0123456789abcdef0123456789abcdef';
const key2 = 'fedcba9876543210fedcba9876543210';
const jsonResp = (obj, status) => ({
  status: status || 200, ok: (status || 200) < 400,
  text: async () => JSON.stringify(obj),
});

(async () => {
  // Headers shape/signing inputs (sign value itself never asserted plain).
  const h = U.headers(C.md5hex, '', 1766534400000);
  ok(h['Content-Type'] === 'application/x-www-form-urlencoded', 'ctype');
  ok(h.DeviceId === 'Samsung/GalaxyS20/SM-G981B/s20/10/29', 'deviceid');
  ok(/^GMT[+-]\d{2}:\d{2}$/.test(h.AppTimezone), 'tz format');
  ok(h.DevicePlatform === 'Android' && h.DeviceModel === 'SM-G981B', 'device');
  ok(h.SystemVersion === '29' && h.AppVersion === '1.8.0', 'versions');
  ok(h.AppLocale === 'en_US' && h.Channel === 'UMENG_CHANNEL', 'locale/channel');
  ok(h.AppTimestamp === '1766534400000', 'ts');
  ok(h.AppNonce === C.md5hex('1766534400000'), 'nonce=md5(ts)');
  ok(/^[0-9a-f]{32}$/.test(h.AppSign) && h.AppSign !== h.AppNonce, 'sign shape');
  ok(h.Token === '' && h.AppName === 'Go2', 'token/app');

  // Happy path: login form carries MD5 only; GET list with token.
  const calls = [];
  const mock = async (url, opts) => {
    calls.push({ url, opts });
    if (url.endsWith('/login/email'))
      return jsonResp({ code: 100, data: { accessToken: 'tok-1' } });
    return jsonResp({ code: 100, data: [{ alias: 'Buddy',
      sn: 'B42D2000XYZ1234', dev: { key: key1.toUpperCase() } }] });
  };
  const got = await U.fetchKey('owner@example.com', 'hunter2-fake', mock, C.md5hex);
  ok(got.length === 1 && got[0].key === key1, 'key fetched lowercased');
  ok(got[0].alias === 'Buddy' && got[0].snMasked === '…1234', 'alias+masked sn');
  ok(got[0].label.includes('…cdef') && !got[0].label.includes(key1),
    'label masked only');
  const form = new URLSearchParams(calls[0].opts.body);
  ok(form.get('email') === 'owner@example.com', 'form email');
  ok(form.get('password') === nc.createHash('md5')
    .update('hunter2-fake').digest('hex'), 'form password md5');
  ok(!calls[0].opts.body.includes('hunter2'), 'no plain password');
  ok(calls[1].opts.method === 'GET' && calls[1].opts.headers.Token === 'tok-1',
    'GET list + token');

  // Multiple + dedupe + invalid key skipped.
  const multi = async url => url.endsWith('/login/email')
    ? jsonResp({ code: 100, data: { accessToken: 't' } })
    : jsonResp({ code: 100, data: [
        { alias: 'A', sn: 'S1111', key: key1 },
        { alias: 'B', sn: 'S2222', key: key2 },
        { alias: 'A2', sn: 'S1111', key: key1 },
        { alias: 'NoKey', key: 'short' }] });
  ok((await U.fetchKey('o@e.com', 'x', multi, C.md5hex)).length === 2,
    'two deduped');

  // GET fails -> POST empty-form fallback.
  let listCalls = 0;
  const fb = async (url, opts) => {
    if (url.endsWith('/login/email'))
      return jsonResp({ code: 100, data: { accessToken: 't' } });
    listCalls++;
    if (opts.method === 'GET') return jsonResp({ code: 405 }, 405);
    ok(opts.body === '', 'fallback empty form');
    return jsonResp({ code: 100, data: [{ key: key2 }] });
  };
  const viaPost = await U.fetchKey('o@e.com', 'x', fb, C.md5hex);
  ok(viaPost[0].key === key2 && listCalls === 2, 'POST fallback');

  // Login errors plain, no password echo; CORS-style throw -> APK guidance.
  for (const [code, needle] of [[10001, 'invalid email or password'],
                                [10002, 'not found']]) {
    try {
      await U.fetchKey('o@e.com', 'secret-fake',
        async () => jsonResp({ code, msg: 'x' }), C.md5hex);
      ok(false, 'code ' + code + ' must throw');
    } catch (e) {
      ok(e.message.includes(needle), 'plain error ' + code);
      ok(!e.message.includes('secret-fake'), 'no password echo');
    }
  }
  try {
    await U.fetchKey('o@e.com', 'x',
      async () => { throw new TypeError('Failed to fetch'); }, C.md5hex);
    ok(false, 'cors must throw');
  } catch (e) {
    ok(/CORS/.test(e.message) && /APK/.test(e.message), 'cors -> APK guidance');
  }

  console.log('test_unitree PASS ' + n);
})().catch(e => { console.error(e); process.exit(1); });

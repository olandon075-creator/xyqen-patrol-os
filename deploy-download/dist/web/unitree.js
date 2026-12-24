// XYQEN Go Web — owner Unitree key fetch (fw>=1.1.15 data2=3).
// Owner types their own Unitree login; password sent only to Unitree
// over HTTPS as MD5 (their app API shape, public open-source
// unitree_go2_ui remote-connector), never stored/logged. Key returned
// to the page only, shown masked. Browsers may CORS-block this —
// the Android APK fetch has no CORS and is the reliable path.
// Sign value is the Unitree app's public hardcoded signing string,
// fragment-assembled; redact fragments in any public copy.
'use strict';
const XGUnitree = (() => {
  const BASE = 'https://global-robot-api.unitree.com';
  const signSecret = () => 'REDACTED_SIGN_SECRET';
  const isHex32 = s => /^[0-9a-fA-F]{32}$/.test(String(s || '').trim());
  const maskTail = s => {
    const t = String(s || '').trim();
    return t ? '…' + t.slice(-4) : '…????';
  };

  function headers(md5hex, token, now) {
    const ts = String(now == null ? Date.now() : now);
    const nonce = md5hex(ts);
    const offMin = -new Date(Number(ts)).getTimezoneOffset();
    const a = Math.abs(offMin);
    const tz = 'GMT' + (offMin < 0 ? '-' : '+')
      + String(Math.floor(a / 60)).padStart(2, '0') + ':'
      + String(a % 60).padStart(2, '0');
    return {
      'Content-Type': 'application/x-www-form-urlencoded',
      'DeviceId': 'Samsung/GalaxyS20/SM-G981B/s20/10/29',
      'AppTimezone': tz,
      'DevicePlatform': 'Android',
      'DeviceModel': 'SM-G981B',
      'SystemVersion': '29',
      'AppVersion': '1.8.0',
      'AppLocale': 'en_US',
      'AppTimestamp': ts,
      'AppNonce': nonce,
      'AppSign': md5hex(signSecret() + ts + nonce),
      'Channel': 'UMENG_CHANNEL',
      'Token': token || '',
      'AppName': 'Go2',
    };
  }

  function collect(node, out, aliasCtx, snCtx) {
    if (Array.isArray(node)) {
      node.forEach(v => collect(v, out, aliasCtx, snCtx));
      return;
    }
    if (!node || typeof node !== 'object') return;
    const alias = node.alias || node.name || node.deviceName
      || node.devName || node.nickname || aliasCtx || 'Go2';
    const sn = node.sn || node.serial || node.serialNumber
      || node.deviceSn || node.devSn || snCtx || '';
    if (isHex32(node.key)) {
      const key = String(node.key).trim().toLowerCase();
      if (!out.some(c => c.key === key)) {
        out.push({ key, alias: String(alias), snMasked: maskTail(sn),
          label: String(alias) + ' · SN ' + maskTail(sn)
            + ' · key …' + key.slice(-4) });
      }
    }
    Object.values(node).forEach(v => collect(v, out, alias, sn));
  }

  function findToken(node) {
    if (!node || typeof node !== 'object') return null;
    if (typeof node.accessToken === 'string') return node.accessToken;
    for (const v of Object.values(node)) {
      const hit = findToken(v);
      if (hit) return hit;
    }
    return null;
  }

  async function readJson(r, what) {
    let root;
    try { root = JSON.parse(await r.text()); }
    catch (e) {
      throw new Error('Unitree ' + what + ' returned unreadable data'
        + ' (HTTP ' + r.status + ').');
    }
    if (!root || typeof root !== 'object')
      throw new Error('Unitree ' + what + ' returned unexpected data.');
    if (r.status >= 400 && root.code == null)
      throw new Error('Unitree ' + what + ' failed (HTTP ' + r.status + ').');
    return root;
  }
  const msgSuffix = root => {
    const m = String(root.msg || root.message || '').trim();
    return m ? ': ' + m.slice(0, 80) : '';
  };

  // fetchFn/md5hex injected for tests; defaults are page fetch + XGCrypto.
  async function fetchKey(email, password, fetchFn, md5hex) {
    const F = fetchFn || fetch;
    const md5 = md5hex || XGCrypto.md5hex;
    const body = new URLSearchParams(
      { email: String(email).trim(), password: md5(String(password)) });
    let loginResp;
    try {
      loginResp = await F(BASE + '/login/email', {
        method: 'POST', headers: headers(md5, ''), body: body.toString(),
      });
    } catch (e) {
      throw new Error('Could not reach Unitree from the browser '
        + '(likely CORS-blocked). Use the APK: Pair tab step 4 '
        + 'Fetch key from Unitree.');
    }
    const login = await readJson(loginResp, 'login');
    const code = Number(login.code);
    if (code === 10001)
      throw new Error('Unitree rejected the login: invalid email or password.');
    if (code === 10002)
      throw new Error('Unitree account not found for that email.');
    if (code !== 100)
      throw new Error('Unitree login failed (code ' + code
        + msgSuffix(login) + ').');
    const token = findToken(login.data);
    if (!token) throw new Error('Unitree login OK but no access token returned.');

    const once = async (method) => {
      const r = await F(BASE + '/device/bind/list', {
        method, headers: headers(md5, token),
        body: method === 'POST' ? '' : undefined,
      });
      const root = await readJson(r, 'device list');
      if (Number(root.code) !== 100)
        throw new Error('device list code ' + root.code + msgSuffix(root));
      const out = [];
      collect(root.data, out, null, null);
      return out;
    };
    let firstError = 'no bound device with a 32-hex key in the list';
    try {
      const got = await once('GET');
      if (got.length) return got;
    } catch (e) { firstError = e.message; }
    try {
      const got = await once('POST');
      if (got.length) return got;
      throw new Error('Logged in, but no bound device with a 32-hex key '
        + 'was returned. Is the dog bound to this Unitree account '
        + 'in the official app?');
    } catch (e) {
      if (/^Logged in/.test(e.message)) throw e;
      throw new Error('Device list failed (' + firstError
        + '; retry: ' + e.message + '). If this is a browser block, '
        + 'use the APK fetch (Pair tab step 4).');
    }
  }

  return { fetchKey, headers, collect, isHex32, maskTail, BASE };
})();
if (typeof module !== 'undefined') module.exports = XGUnitree;

// Twin Relay: phone/browser side of the go.xyqen.com relay. Pure logic +
// injected-effects client/executor, unit-tested (test_relay.js). No DOM here;
// index.html wires fetch, telemetry globals, governor, and sport commands.
//
// Contract (base https://go.xyqen.com/relay):
//   POST /relay/register {code} -> {ok, phoneToken}
//   POST /relay/phone {phoneToken, telemetry, acks}
//     -> {ok, commands:[{id, type, x, y, z}]}
// Every command is acked {id, result} on the NEXT poll. Gates are enforced
// here AND re-checked by the governor (v3.0 ARM/DISARM replaces dead-man):
// stop/disarm always work; arm needs validated + not e-stopped; posture
// (stand/sit/damp), move and explore need ARMED + validated + not
// e-stopped. Move is capped via gov.move, burst ~1.2 s, then StopMove.
// Explore starts the on-device autonomy loop (executor callback).
// Status is ack-only.
'use strict';
const XGRelay = (() => {
  const BASE = 'https://go.xyqen.com/relay';
  const APP_VERSION = '3.2-web';
  const POLL_MS = 2000;
  const MOVE_BURST_MS = 1200;
  const MOVE_TICK_MS = 150;
  const SPORT = { stand: 1004, sit: 1005, damp: 1001 };

  // ---- pairing code ----
  function generateCode(randomFn) {
    let r;
    if (typeof randomFn === 'function') r = Number(randomFn());
    else if (typeof crypto !== 'undefined' && crypto.getRandomValues) {
      const a = new Uint32Array(1);
      crypto.getRandomValues(a);
      r = a[0] / 4294967296;
    } else r = Math.random();
    if (!isFinite(r)) r = 0;
    const n = Math.max(0, Math.min(999999, Math.floor(r * 1000000)));
    return String(n).padStart(6, '0');
  }
  const isValidCode = c => typeof c === 'string' && /^\d{6}$/.test(c);

  // ---- URLs / payloads ----
  const trimBase = b => String(b || BASE).replace(/\/+$/, '');
  const registerUrl = base => trimBase(base) + '/register';
  const phoneUrl = base => trimBase(base) + '/phone';
  const registerPayload = code => ({ code: String(code) });

  const numOrNull = v => (v == null || v === '' || !isFinite(Number(v)))
    ? null : Number(v);

  // Exact telemetry shape the relay contract expects. Unknown/missing
  // readings stay null, never faked.
  function buildTelemetry(t) {
    t = t || {};
    return {
      validated: !!t.validated,
      battery: numOrNull(t.battery),
      mode: t.mode == null ? null : t.mode,
      gait: t.gait == null ? null : t.gait,
      lidarFps: numOrNull(t.lidarFps),
      lidarBytes: numOrNull(t.lidarBytes),
      video: !!t.video,
      armed: !!t.armed,
      estopped: !!t.estopped,
      lidarNearestM: numOrNull(t.lidarNearestM),
      lidarSectors: Array.isArray(t.lidarSectors)
        ? t.lidarSectors.slice(0, 16).map(v => numOrNull(v)) : null,
      autonomyState: t.autonomyState == null ? null : String(t.autonomyState),
      autonomyMode: t.autonomyMode == null ? null : String(t.autonomyMode),
      nightVision: t.nightVision == null ? null : String(t.nightVision),
      appVersion: APP_VERSION,
    };
  }

  const phonePayload = (phoneToken, telemetry, acks) => ({
    phoneToken,
    telemetry: buildTelemetry(telemetry),
    acks: Array.isArray(acks) ? acks.slice() : [],
  });

  // ---- response parsing ----
  function parseRegisterResponse(data) {
    if (!data || data.ok !== true || !data.phoneToken) return null;
    return String(data.phoneToken);
  }

  // Keep only commands we can ack (id present) with a string type; coerce
  // move axes to finite numbers. Unknown types survive so they get a
  // rejected ack instead of being silently dropped / resent forever.
  function parseCommands(data) {
    if (!data || data.ok !== true || !Array.isArray(data.commands)) return [];
    const out = [];
    for (const c of data.commands) {
      if (!c || c.id == null || c.id === '' || typeof c.type !== 'string') continue;
      out.push({
        id: c.id,
        type: c.type.trim().toLowerCase(),
        x: Number(c.x) || 0,
        y: Number(c.y) || 0,
        z: Number(c.z) || 0,
      });
    }
    return out;
  }

  // ---- gating (pure decision; executor applies effects) ----
  function normalizeGate(g) {
    g = g || {};
    const validated = !!g.validated, armed = !!g.armed;
    const estopped = !!g.estopped;
    return {
      validated, armed, estopped,
      canDrive: g.canDrive != null ? !!g.canDrive
        : (validated && armed && !estopped),
    };
  }

  function decideCommand(cmd, gateIn) {
    const gate = normalizeGate(gateIn);
    const type = cmd && typeof cmd.type === 'string'
      ? cmd.type.trim().toLowerCase() : '';
    if (type === 'stop') return { action: 'stop', type, result: 'stopped (DISARMED)' };
    if (type === 'disarm') return { action: 'disarm', type, result: 'ok: disarmed' };
    if (type === 'status') return { action: 'status', type, result: 'ok: status' };
    if (type === 'arm') {
      if (gate.estopped)
        return { action: 'reject', type, result: 'rejected: e-stopped' };
      if (!gate.validated)
        return { action: 'reject', type, result: 'rejected: not validated' };
      return { action: 'arm', type, result: 'ok: ARMED' };
    }
    if (type === 'explore' || type === 'patrol' || type === 'perimeter') {
      if (!gate.canDrive) {
        const why = gate.estopped ? 'e-stopped'
          : !gate.validated ? 'not validated' : 'DISARMED — arm first';
        return { action: 'reject', type, result: 'rejected: ' + why };
      }
      return { action: 'autonomy', type, mode: type,
               result: 'ok: ' + type + ' starting (ARMED autonomy)' };
    }
    if (Object.prototype.hasOwnProperty.call(SPORT, type)) {
      if (gate.estopped)
        return { action: 'reject', type, result: 'rejected: e-stopped' };
      if (!gate.validated)
        return { action: 'reject', type, result: 'rejected: not validated' };
      if (!gate.armed)
        return { action: 'reject', type, result: 'rejected: DISARMED — arm first' };
      return { action: 'sport', type, sport: SPORT[type],
               result: 'ok: ' + type + ' sent' };
    }
    if (type === 'move') {
      if (!gate.canDrive) {
        const why = gate.estopped ? 'e-stopped'
          : !gate.validated ? 'not validated' : 'DISARMED — arm first';
        return { action: 'reject', type, result: 'rejected: ' + why };
      }
      // Axes pass through raw here; the executor caps via gov.move.
      return { action: 'move', type,
               x: Number(cmd.x) || 0, y: Number(cmd.y) || 0,
               z: Number(cmd.z) || 0,
               result: 'ok: move burst ' + (MOVE_BURST_MS / 1000) + 's' };
    }
    return { action: 'reject', type,
             result: 'rejected: unknown command' + (type ? ' ' + type : '') };
  }

  const ackFor = (cmd, result) => ({ id: cmd.id, result: String(result) });

  // ---- executor: applies decisions through injected governor/sport ----
  // deps: {gov, sport(api,param), stopMove(), getValidated?, onChange?,
  //        onArm?, onDisarm?, onAutonomy?(mode)->resultString?,
  //        setTimeoutFn?, clearTimeoutFn?, nowFn?}
  function createExecutor(deps) {
    deps = deps || {};
    const gov = deps.gov;
    const sport = deps.sport;
    const stopMove = deps.stopMove;
    const onChange = typeof deps.onChange === 'function' ? deps.onChange : () => {};
    const setT = deps.setTimeoutFn || setTimeout;
    const clearT = deps.clearTimeoutFn || clearTimeout;
    const nowFn = deps.nowFn || Date.now;
    let burstTimer = null;

    const gate = () => {
      const s = gov.state;
      return {
        validated: typeof deps.getValidated === 'function'
          ? !!deps.getValidated() : !!s.validated,
        armed: !!s.armed,
        estopped: !!s.estopped, canDrive: !!s.canDrive,
      };
    };
    const clearBurstTimer = () => {
      if (burstTimer != null) { clearT(burstTimer); burstTimer = null; }
    };
    // Cancel a running burst; if one was active, StopMove so the body
    // never keeps the last velocity. Returns whether a burst was active.
    function cancelBurst() {
      const was = burstTimer != null;
      clearBurstTimer();
      if (was) stopMove();
      return was;
    }

    function startBurst(cmd) {
      clearBurstTimer(); // a new move replaces the old burst, no stop gap
      const first = gov.move(cmd.x, cmd.y, cmd.z);
      if (!first) return false;
      sport(1008, first);
      const end = nowFn() + MOVE_BURST_MS;
      const tick = () => {
        burstTimer = null;
        if (nowFn() >= end || !gov.state.canDrive) { stopMove(); return; }
        const m = gov.move(cmd.x, cmd.y, cmd.z);
        if (!m) { stopMove(); return; }
        sport(1008, m);
        burstTimer = setT(tick, MOVE_TICK_MS);
      };
      burstTimer = setT(tick, MOVE_TICK_MS);
      return true;
    }

    // Returns the ack result string for this command.
    function execute(cmd) {
      const d = decideCommand(cmd, gate());
      if (d.action === 'stop' || d.action === 'disarm') {
        clearBurstTimer();
        try { stopMove(); } finally {
          gov.disarm();
          if (typeof deps.onDisarm === 'function') deps.onDisarm();
        }
        onChange();
        return d.result;
      }
      if (d.action === 'arm') {
        if (!gov.arm()) return 'rejected: governor refused arm';
        onChange();
        // Twin connected + ARMED = autonomous explore (Landon v3.0),
        // unless the caller opts out via onArm returning a string.
        if (typeof deps.onArm === 'function') {
          const r = deps.onArm();
          if (typeof r === 'string' && r) return r;
        }
        return d.result;
      }
      if (d.action === 'autonomy') {
        if (typeof deps.onAutonomy !== 'function')
          return 'rejected: autonomy not wired on this client';
        const r = deps.onAutonomy(d.mode);
        onChange();
        return typeof r === 'string' && r ? r : d.result;
      }
      if (d.action === 'sport') { sport(d.sport, {}); return d.result; }
      if (d.action === 'move') {
        return startBurst(d) ? d.result : 'rejected: governor blocked move';
      }
      return d.result; // status (ack only) / reject (no effects)
    }

    return { execute, cancelBurst, burstActive: () => burstTimer != null };
  }

  // ---- client: register + 2 s poll loop, acks on the next poll ----
  // deps: {code, fetchFn?, base?, getTelemetry(), executeCommand(cmd),
  //        onStatus?, pollMs?, setIntervalFn?, clearIntervalFn?}
  function createClient(deps) {
    deps = deps || {};
    const code = String(deps.code || '');
    const fetchFn = deps.fetchFn ||
      (typeof fetch !== 'undefined' ? fetch : null);
    const base = deps.base || BASE;
    const pollMs = deps.pollMs || POLL_MS;
    const onStatus = typeof deps.onStatus === 'function' ? deps.onStatus : () => {};
    const setI = deps.setIntervalFn || setInterval;
    const clearI = deps.clearIntervalFn || clearInterval;
    let running = false, phoneToken = null, timer = null, inFlight = false;
    let acks = [];
    const seen = new Map(); // command id -> result, dedupe resends

    async function postJson(url, payload) {
      if (!fetchFn) throw new Error('no fetch available');
      const res = await fetchFn(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      let data = null;
      try { data = await res.json(); } catch (e) { /* non-JSON body */ }
      if (!res || res.ok === false || !data || data.ok !== true) {
        throw new Error((data && (data.error || data.message)) ||
          ('relay HTTP ' + (res && res.status ? res.status : 'error')));
      }
      return data;
    }

    async function pollOnce() {
      if (!running || !phoneToken || inFlight) return false;
      inFlight = true;
      const sending = acks.slice();
      try {
        const data = await postJson(phoneUrl(base),
          phonePayload(phoneToken, deps.getTelemetry(), sending));
        // Sent acks are delivered; acks queued during the flight stay.
        acks = acks.filter(a => sending.indexOf(a) === -1);
        for (const cmd of parseCommands(data)) {
          let result;
          if (seen.has(cmd.id)) {
            result = seen.get(cmd.id); // resend: re-ack, never re-execute
          } else {
            try { result = await deps.executeCommand(cmd); }
            catch (e) { result = 'rejected: executor error ' +
              (e && e.message ? e.message : e); }
            result = String(result == null ? 'ok' : result);
            seen.set(cmd.id, result);
            if (seen.size > 200) seen.delete(seen.keys().next().value);
          }
          acks.push(ackFor(cmd, result)); // goes out on the next poll
        }
        onStatus('Relay live — polling every ' + (pollMs / 1000) +
          's. Tell Twin this code: ' + code);
        return true;
      } catch (e) {
        // Keep unsent acks for the next poll; keep polling (transient).
        onStatus('Relay poll failed (' + (e && e.message ? e.message : e) +
          ') — retrying. Tell Twin this code: ' + code);
        return false;
      } finally { inFlight = false; }
    }

    async function start() {
      if (running) return true;
      if (!isValidCode(code)) throw new Error('relay code must be 6 digits');
      const data = await postJson(registerUrl(base), registerPayload(code));
      phoneToken = parseRegisterResponse(data);
      if (!phoneToken) throw new Error('relay register returned no phoneToken');
      running = true;
      onStatus('Relay live — polling every ' + (pollMs / 1000) +
        's. Tell Twin this code: ' + code);
      timer = setI(() => { pollOnce(); }, pollMs);
      await pollOnce(); // first telemetry immediately, not after 2 s
      return true;
    }

    function stop() {
      if (timer != null) { clearI(timer); timer = null; }
      running = false;
      phoneToken = null;
      acks = [];
      seen.clear();
      onStatus('Relay stopped.');
    }

    return {
      start, stop, pollOnce,
      get running() { return running; },
      get code() { return code; },
      pendingAcks: () => acks.slice(),
    };
  }

  return {
    BASE, APP_VERSION, POLL_MS, MOVE_BURST_MS, MOVE_TICK_MS, SPORT,
    generateCode, isValidCode, registerUrl, phoneUrl,
    registerPayload, buildTelemetry, phonePayload,
    parseRegisterResponse, parseCommands,
    normalizeGate, decideCommand, ackFor,
    createExecutor, createClient,
  };
})();
if (typeof module !== 'undefined') module.exports = XGRelay;

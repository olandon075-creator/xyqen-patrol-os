// Twin Relay logic tests. Run: node test_relay.js
'use strict';
const assert = require('assert');
const R = require('./relay.js');
const G = require('./governor.js');
let n = 0; const ok = (c, m) => { assert(c, m); n++; };

// ---- code ----
ok(R.generateCode(() => 0) === '000000', 'code zero-padded');
ok(R.generateCode(() => 0.123456) === '123456', 'code from rng');
ok(R.generateCode(() => 0.9999999) === '999999', 'code max');
ok(R.generateCode(() => 1) === '999999', 'code clamped');
ok(/^\d{6}$/.test(R.generateCode()), 'code default 6 digits');
ok(R.isValidCode('012345') && !R.isValidCode('12345') &&
   !R.isValidCode('1234567') && !R.isValidCode('abcdef') &&
   !R.isValidCode(123456), 'isValidCode');

// ---- contract URLs / payloads ----
ok(R.BASE === 'https://go.xyqen.com/relay', 'base');
ok(R.registerUrl() === 'https://go.xyqen.com/relay/register', 'register url');
ok(R.phoneUrl() === 'https://go.xyqen.com/relay/phone', 'phone url');
ok(R.phoneUrl('https://x.test/relay/') === 'https://x.test/relay/phone',
   'trailing slash base');
ok(R.POLL_MS === 2000, 'poll every 2s');
assert.deepStrictEqual(R.registerPayload('123456'), { code: '123456' }); n++;

const tel = R.buildTelemetry({ validated: 1, battery: '77', mode: 2, gait: 1,
  lidarFps: 6, lidarBytes: 43000, video: true, armed: true,
  estopped: false, lidarNearestM: 1.25, lidarSectors: [1.25, null, 3],
  autonomyState: 'explore', autonomyMode: 'explore', nightVision: 'auto' });
assert.deepStrictEqual(tel, { validated: true, battery: 77, mode: 2, gait: 1,
  lidarFps: 6, lidarBytes: 43000, video: true, armed: true,
  estopped: false, lidarNearestM: 1.25, lidarSectors: [1.25, null, 3],
  autonomyState: 'explore', autonomyMode: 'explore', nightVision: 'auto',
  appVersion: '3.2-web' }); n++;
const telNull = R.buildTelemetry({});
ok(telNull.battery === null && telNull.mode === null &&
   telNull.lidarFps === null && telNull.validated === false &&
   telNull.appVersion === '3.2-web', 'telemetry nulls, never faked');
const pp = R.phonePayload('tok', { validated: true }, [{ id: 1, result: 'ok' }]);
ok(pp.phoneToken === 'tok' && pp.telemetry.validated === true &&
   pp.acks.length === 1 && pp.acks[0].id === 1, 'phone payload');

// ---- response parsing ----
ok(R.parseRegisterResponse({ ok: true, phoneToken: 'abc' }) === 'abc',
   'register token');
ok(R.parseRegisterResponse({ ok: false, phoneToken: 'abc' }) === null &&
   R.parseRegisterResponse({ ok: true }) === null &&
   R.parseRegisterResponse(null) === null, 'register rejects bad shapes');
const cmds = R.parseCommands({ ok: true, commands: [
  { id: 'a', type: 'Move', x: '0.3', y: null, z: -0.5 },
  { id: 'b', type: 'bogus' },
  { type: 'stop' },              // no id: cannot ack, dropped
  { id: 'c' },                   // no type, dropped
  null,
]});
ok(cmds.length === 2 && cmds[0].type === 'move' && cmds[0].x === 0.3 &&
   cmds[0].y === 0 && cmds[0].z === -0.5, 'commands coerced');
ok(cmds[1].type === 'bogus', 'unknown type kept for rejected ack');
ok(R.parseCommands({ ok: false, commands: [{ id: 1, type: 'stop' }] })
   .length === 0, 'ok:false -> no commands');

// ---- pure gating ----
const locked = { validated: false, armed: false, estopped: false };
const live = { validated: true, armed: true, estopped: false };
const disarmed = { validated: true, armed: false, estopped: false };
const driving = live;
ok(R.decideCommand({ type: 'stop' }, locked).action === 'stop', 'stop always (locked)');
ok(R.decideCommand({ type: 'stop' }, { ...driving, estopped: true }).action === 'stop',
   'stop always (e-stopped)');
ok(R.decideCommand({ type: 'status' }, locked).action === 'status', 'status ack only');
for (const [type, api] of [['stand', 1004], ['sit', 1005], ['damp', 1001]]) {
  const d = R.decideCommand({ type }, live);
  ok(d.action === 'sport' && d.sport === api, type + ' sport ' + api);
  ok(R.decideCommand({ type }, locked).result === 'rejected: not validated',
     type + ' blocked unvalidated');
  ok(R.decideCommand({ type }, disarmed).result ===
     'rejected: DISARMED — arm first', type + ' blocked disarmed');
  ok(R.decideCommand({ type }, { ...live, estopped: true }).result ===
     'rejected: e-stopped', type + ' blocked e-stop');
}
ok(R.decideCommand({ type: 'move', x: 5, y: 0, z: 0 }, disarmed).result ===
   'rejected: DISARMED — arm first', 'move needs ARMED');
ok(R.decideCommand({ type: 'move' }, locked).result ===
   'rejected: not validated', 'move blocked unvalidated');
ok(R.decideCommand({ type: 'arm' }, disarmed).action === 'arm', 'arm when validated');
ok(R.decideCommand({ type: 'arm' }, locked).result ===
   'rejected: not validated', 'arm blocked unvalidated');
ok(R.decideCommand({ type: 'arm' }, { ...live, estopped: true }).result ===
   'rejected: e-stopped', 'arm blocked e-stop');
ok(R.decideCommand({ type: 'disarm' }, locked).action === 'disarm', 'disarm always');
ok(R.decideCommand({ type: 'explore' }, live).action === 'autonomy', 'explore ARMED');
ok(R.decideCommand({ type: 'explore' }, disarmed).result ===
   'rejected: DISARMED — arm first', 'explore needs ARMED');
ok(R.decideCommand({ type: 'patrol' }, live).mode === 'patrol', 'patrol ARMED');
ok(R.decideCommand({ type: 'move' }, { ...driving, estopped: true }).result ===
   'rejected: e-stopped', 'move blocked e-stop');
const mv = R.decideCommand({ type: 'move', x: 5, y: -5, z: 5 }, driving);
ok(mv.action === 'move' && mv.x === 5, 'move allowed raw (gov caps)');
ok(R.decideCommand({ type: 'dance' }, driving).action === 'reject',
   'unknown rejected');
assert.deepStrictEqual(R.ackFor({ id: 9 }, 'ok'), { id: 9, result: 'ok' }); n++;

// ---- executor (real governor, fake timers) ----
function makeExec() {
  const gov = G.create();
  const sports = []; let stops = 0, now = 0, seq = 0;
  const timers = new Map();
  const exec = R.createExecutor({
    gov,
    sport: (api, param) => sports.push({ api, param }),
    stopMove: () => { stops++; },
    getValidated: () => gov.state.validated,
    nowFn: () => now,
    setTimeoutFn: (cb, ms) => { const id = ++seq; timers.set(id, { at: now + ms, cb }); return id; },
    clearTimeoutFn: id => timers.delete(id),
  });
  const advance = ms => {
    const target = now + ms;
    for (;;) {
      let next = null;
      for (const [id, t] of timers) if (t.at <= target && (!next || t.at < next.t.at)) next = { id, t };
      if (!next) break;
      timers.delete(next.id); now = next.t.at; next.t.cb();
    }
    now = target;
  };
  return { gov, exec, sports, advance, stops: () => stops };
}
{
  const { gov, exec, sports } = makeExec();
  ok(exec.execute({ id: 1, type: 'stand' }).startsWith('rejected') &&
     sports.length === 0, 'exec posture blocked locked, nothing sent');
  gov.setValidated(true);
  ok(exec.execute({ id: 2, type: 'stand' }) === 'rejected: DISARMED — arm first' &&
     sports.length === 0, 'exec posture blocked until ARM');
  ok(exec.execute({ id: 20, type: 'arm' }) === 'ok: ARMED' && gov.state.armed,
     'exec arm via relay');
  ok(exec.execute({ id: 21, type: 'explore' }).startsWith('rejected'),
     'exec explore rejected when autonomy not wired');
  ok(exec.execute({ id: 3, type: 'stand' }) === 'ok: stand sent' &&
     sports.length === 1 && sports[0].api === 1004, 'exec stand 1004');
  ok(exec.execute({ id: 4, type: 'sit' }) === 'ok: sit sent' &&
     sports[1].api === 1005, 'exec sit 1005');
  ok(exec.execute({ id: 5, type: 'damp' }) === 'ok: damp sent' &&
     sports[2].api === 1001, 'exec damp 1001');
  ok(exec.execute({ id: 6, type: 'status' }) === 'ok: status' &&
     sports.length === 3, 'exec status ack only');
  gov.disarm();
  ok(exec.execute({ id: 7, type: 'move', x: 0.3 }).startsWith('rejected') &&
     sports.length === 3, 'exec move blocked DISARMED');
  gov.arm();
  gov.estop();
  ok(exec.execute({ id: 8, type: 'stand' }) === 'rejected: e-stopped' &&
     sports.length === 3, 'exec posture blocked e-stopped');
}
{
  const { gov, exec, sports, advance, stops } = makeExec();
  gov.setValidated(true); gov.arm();
  const r = exec.execute({ id: 1, type: 'move', x: 5, y: -5, z: 5 });
  ok(r.startsWith('ok: move burst'), 'move burst ack');
  ok(sports.length === 1 && sports[0].api === 1008 &&
     sports[0].param.x === 0.6 && sports[0].param.y === -0.6 &&
     sports[0].param.z === 0.8, 'move capped via gov.move 0.6/0.8');
  advance(1050);
  ok(sports.length === 8 && stops() === 0, 'burst repeats ~1.2s');
  advance(150); // t=1200
  ok(stops() === 1 && !exec.burstActive(), 'burst ends with StopMove at 1.2s');
  advance(1000);
  ok(sports.length === 8 && stops() === 1, 'nothing after burst');
}
{
  const { gov, exec, sports, advance, stops } = makeExec();
  gov.setValidated(true); gov.arm();
  exec.execute({ id: 1, type: 'move', x: 0.3, y: 0, z: 0 });
  advance(150);
  gov.disarm(); // DISARM mid-burst
  advance(150);
  ok(stops() === 1 && sports.length === 2, 'disarm stops burst');
  advance(2000);
  ok(sports.length === 2 && stops() === 1, 'burst stays stopped');
}
{
  const { gov, exec, sports, advance, stops } = makeExec();
  gov.setValidated(true); gov.arm();
  exec.execute({ id: 1, type: 'move', x: 0.3, y: 0, z: 0 });
  advance(300);
  ok(exec.execute({ id: 2, type: 'stop' }) === 'stopped (DISARMED)', 'stop ack');
  ok(stops() === 1 && !gov.state.armed, 'stop = StopMove + DISARM');
  advance(2000);
  ok(sports.length === 3 && stops() === 1, 'stop cancels burst');
  // stop still works fully locked / disconnected
  gov.setValidated(false);
  ok(exec.execute({ id: 3, type: 'stop' }) === 'stopped (DISARMED)' && stops() === 2,
     'stop always, even disconnected');
  ok(exec.cancelBurst() === false && stops() === 2,
     'cancelBurst idle sends nothing');
}


// ---- executor arm -> explore callback + disarm callback ----
{
  const gov = G.create(); gov.setValidated(true);
  let explored = null, disarmed = false;
  const exec = R.createExecutor({ gov, sport: () => {}, stopMove: () => {},
    getValidated: () => true,
    onArm: () => { explored = 'explore'; return 'executed:arm ARMED + explore'; },
    onDisarm: () => { disarmed = true; },
    onAutonomy: mode => 'executed:' + mode });
  ok(exec.execute({ id: 1, type: 'arm' }).includes('explore') &&
     gov.state.armed && explored === 'explore', 'relay arm starts explore');
  ok(exec.execute({ id: 2, type: 'explore' }) === 'executed:explore',
     'relay explore ARMED');
  ok(exec.execute({ id: 3, type: 'disarm' }) === 'ok: disarmed' &&
     !gov.state.armed && disarmed, 'relay disarm stops');
  ok(exec.execute({ id: 4, type: 'explore' }).startsWith('rejected'),
     'relay explore blocked DISARMED');
}

// ---- client (fake fetch / interval) ----
function fakeFetch(script, calls) {
  return async (url, opts) => {
    calls.push({ url, body: JSON.parse(opts.body), method: opts.method,
                 headers: opts.headers });
    const next = script.shift();
    if (!next) throw new Error('unexpected fetch ' + url);
    if (next.throw) throw new Error(next.throw);
    return { ok: next.status == null || next.status < 400,
             status: next.status || 200,
             json: async () => next.data };
  };
}
async function clientTests() {
  const calls = [], executed = [], statuses = [];
  let interval = null, cleared = null, telemetry = { validated: false };
  const script = [
    { data: { ok: true, phoneToken: 'tok-1' } },
    { data: { ok: true, commands: [{ id: 'c1', type: 'status' }] } },
    { data: { ok: true, commands: [{ id: 'c1', type: 'status' },
                                    { id: 'c2', type: 'move', x: 0.3 }] } },
    { data: { ok: true, commands: [] } },
  ];
  const client = R.createClient({
    code: '123456',
    fetchFn: fakeFetch(script, calls),
    getTelemetry: () => telemetry,
    executeCommand: cmd => { executed.push(cmd.id); return 'ok: ' + cmd.type; },
    onStatus: s => statuses.push(s),
    setIntervalFn: (cb, ms) => { interval = { cb, ms }; return 42; },
    clearIntervalFn: id => { cleared = id; },
  });
  await client.start();
  ok(client.running && interval && interval.ms === 2000, 'client polls every 2s');
  ok(calls[0].url === 'https://go.xyqen.com/relay/register' &&
     calls[0].method === 'POST' && calls[0].body.code === '123456',
     'register POST {code}');
  ok(calls[1].url === 'https://go.xyqen.com/relay/phone' &&
     calls[1].body.phoneToken === 'tok-1' &&
     calls[1].body.telemetry.appVersion === '3.2-web' &&
     calls[1].body.acks.length === 0, 'first poll immediate, telemetry pushed');
  ok(executed.join() === 'c1', 'command executed');
  assert.deepStrictEqual(client.pendingAcks(),
    [{ id: 'c1', result: 'ok: status' }]); n++; // ack waits for next poll

  telemetry = { validated: true, battery: 55 };
  await client.pollOnce();
  assert.deepStrictEqual(calls[2].body.acks,
    [{ id: 'c1', result: 'ok: status' }]); n++;
  ok(calls[2].body.telemetry.validated === true &&
     calls[2].body.telemetry.battery === 55, 'fresh telemetry each poll');
  ok(executed.join() === 'c1,c2', 'resent c1 deduped, c2 executed');
  assert.deepStrictEqual(client.pendingAcks(),
    [{ id: 'c1', result: 'ok: status' }, { id: 'c2', result: 'ok: move' }]); n++;

  await client.pollOnce();
  ok(calls[3].body.acks.length === 2 && client.pendingAcks().length === 0,
     'acks delivered next poll, queue drained');
  ok(statuses.some(s => s.includes('Tell Twin this code: 123456')),
     'status tells code');

  client.stop();
  ok(!client.running && cleared === 42, 'stop clears interval');
  const before = calls.length;
  ok(await client.pollOnce() === false && calls.length === before,
     'no poll after stop');
}
async function clientFailureTests() {
  // register failure: not running, no interval
  const calls = []; let intervalSet = false;
  const bad = R.createClient({
    code: '123456',
    fetchFn: fakeFetch([{ status: 409, data: { ok: false, error: 'code in use' } }], calls),
    getTelemetry: () => ({}), executeCommand: () => 'ok',
    setIntervalFn: () => { intervalSet = true; return 1; },
    clearIntervalFn: () => {},
  });
  await assert.rejects(bad.start(), /code in use/); n++;
  ok(!bad.running && !intervalSet, 'register failure does not start polling');
  await assert.rejects(
    R.createClient({ code: '12', fetchFn: fakeFetch([], []),
      getTelemetry: () => ({}), executeCommand: () => 'ok' }).start(),
    /6 digits/); n++;

  // poll failure keeps acks; executor throw still acked
  const calls2 = [];
  const script = [
    { data: { ok: true, phoneToken: 't' } },
    { data: { ok: true, commands: [{ id: 1, type: 'stand' }] } },
    { throw: 'network down' },
    { data: { ok: true, commands: [] } },
  ];
  const client = R.createClient({
    code: '654321', fetchFn: fakeFetch(script, calls2),
    getTelemetry: () => ({}),
    executeCommand: () => { throw new Error('boom'); },
    setIntervalFn: () => 7, clearIntervalFn: () => {},
  });
  await client.start();
  assert.deepStrictEqual(client.pendingAcks(),
    [{ id: 1, result: 'rejected: executor error boom' }]); n++;
  ok(await client.pollOnce() === false && client.running,
     'poll failure keeps client running');
  ok(client.pendingAcks().length === 1, 'unsent ack retained after failure');
  ok(await client.pollOnce() === true &&
     calls2[3].body.acks.length === 1 &&
     client.pendingAcks().length === 0, 'ack resent on recovery');
  client.stop();
}

(async () => {
  await clientTests();
  await clientFailureTests();
  console.log('PASS', n, 'relay tests');
})().catch(e => { console.error(e); process.exit(1); });

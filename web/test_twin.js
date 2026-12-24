// Twin embodied-mode logic tests. Run: node test_twin.js
'use strict';
const assert = require('assert');
const T = require('./twin.js');
let n = 0; const ok = (c, m) => { assert(c, m); n++; };

const off = T.defaultSenses();
const live = Object.assign(T.defaultSenses(),
  { connected: true, validated: true, battery: 77, mode: 'stand', gait: 'trot',
    lidarFps: 6, lidarBytes: 43000, videoLive: true, topics: 42 });
const mock = T.mockSenses(0);

// Intents
ok(T.parseIntent('stop!').tool === 'stop', 'stop intent');
ok(T.parseIntent('stand up twin').tool === 'stand', 'stand intent');
ok(T.parseIntent('sit down').tool === 'sit', 'sit intent');
ok(T.parseIntent('look around, what do you see').tool === 'look', 'look intent');
ok(T.parseIntent('walk forward').tool === 'drive', 'forward intent');
ok(T.parseIntent('turn left').z > 0, 'left yaw +');
ok(T.parseIntent('turn right').z < 0, 'right yaw -');
ok(T.parseIntent('patrol route').tool === 'patrol', 'patrol intent');
ok(T.parseIntent('battery status').tool === 'status', 'status intent');
ok(T.parseIntent('blorp').tool === 'unknown', 'unknown intent');

// Offline: no motion proposals, honest reply
let r = T.respond('stand up', off);
ok(!r.proposal && /no validated/.test(r.reply), 'offline stand refused');
r = T.respond('forward', off);
ok(!r.proposal, 'offline drive no proposal');
r = T.respond('look around', off);
ok(/Eyes are dark/.test(r.reply), 'offline look honest');

// Live posture = confirm gate, correct sport api
r = T.respond('stand', live);
ok(r.proposal && r.proposal.gate === 'confirm' && r.proposal.sport === 1004, 'stand proposal');
ok(T.gateVerdict(r.proposal, live).ok, 'stand gate ok live');
ok(!T.gateVerdict(r.proposal, Object.assign({}, live, { estopped: true })).ok,
   'stand blocked by estop');

// Drive needs ARMED + confirm (no dead-man)
r = T.respond('forward', live);
ok(r.proposal.gate === 'drive' && r.proposal.x <= T.CAP_XY, 'drive capped proposal');
ok(!T.gateVerdict(r.proposal, live).ok, 'drive blocked DISARMED');
ok(T.gateVerdict(r.proposal,
   Object.assign({}, live, { armed: true })).ok, 'drive ok ARMED');
ok(!T.gateVerdict(r.proposal,
   Object.assign({}, live, { armed: true, estopped: true })).ok,
   'drive blocked estop even ARMED');
ok(/ARMED/.test(T.sensesLine(Object.assign({}, live, { armed: true }))),
   'senses ARMED');

// Look live proposes rotate-scan as drive-gated, never auto
r = T.respond('look around', live);
ok(r.proposal && r.proposal.tool === 'look_rotate' && r.proposal.gate === 'drive',
   'look rotate gated');
ok(Math.abs(r.proposal.z) <= T.CAP_Z, 'rotate yaw capped');

// Mock explore: labeled, senses line says MOCK
r = T.respond('look around', mock, 1);
ok(/MOCK/.test(r.reply) && /MOCK senses/.test(r.senses), 'mock labeled');
r = T.respond('explore', mock, 0);
ok(r.proposal.gate === 'arm' && /Autonomous explore/.test(r.reply), 'explore ARM gate');
ok(T.gateVerdict(r.proposal, mock).ok, 'explore mock ok');
r = T.respond('explore', live);
ok(!T.gateVerdict(r.proposal, live).ok, 'explore blocked DISARMED');
ok(T.gateVerdict(r.proposal, Object.assign({}, live, { armed: true })).ok,
   'explore ok ARMED');
r = T.respond('patrol', live);
ok(r.proposal.gate === 'arm' && /Patrol/.test(r.reply), 'patrol ARM gate');

// Stop always allowed, even offline/estopped
r = T.respond('stop', Object.assign({}, live, { estopped: true }));
ok(T.gateVerdict(r.proposal, off).ok, 'stop always ok');

// No consciousness / unattended claims; help names gates
r = T.respond('help', live);
ok(/DISARM\/stop always/.test(r.reply), 'help disarm/stop');
r = T.respond('hello twin', live);
ok(/software/.test(r.reply), 'greet honest software');
for (const q of ['hello', 'help', 'status', 'explore', 'patrol']) {
  const rr = T.respond(q, live);
  ok(!/conscious|sentient|alive|i feel/i.test(rr.reply), 'no consciousness claim: ' + q);
}

// Senses line + journal
ok(/battery 77%/.test(T.sensesLine(live)), 'senses battery');
ok(/E-STOP/.test(T.sensesLine(Object.assign({}, live, { estopped: true }))), 'senses estop');
const j = T.journalEntry('scan', 'looked', live, 123);
ok(j.t === 123 && j.kind === 'scan' && /live senses/.test(j.senses), 'journal entry');
ok(T.mockSenses(0).mock && T.mockSenses(240).battery < T.mockSenses(0).battery,
   'mock battery drains');

console.log('twin tests PASS', n);

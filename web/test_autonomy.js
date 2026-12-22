// Autonomous Twin sim scenarios. Run: node test_autonomy.js
'use strict';
const assert = require('assert');
const A = require('./autonomy.js');
let n = 0; const ok = (c, m) => { assert(c, m); n++; };

// Sim world: pose integration, obstacles, people/animals as circles.
function simWorld(opts) {
  opts = opts || {};
  const w = {
    pose: { x: 0, y: 0, heading: 0 },
    obstacles: opts.obstacles || [],       // {x,y,r}
    person: opts.person || null,           // {x,y,vx,vy}
    animal: opts.animal || null,
    battery: opts.battery == null ? 90 : opts.battery,
    geofence: { cx: 0, cy: 0, r: opts.r || 5 },
    minPersonD: 99, minAnimalD: 99, minObstacleD: 99, maxSpeed: 0,
    contact: false,
  };
  w.perception = extra => {
    const near = (o, r) => o ? Math.hypot(o.x - w.pose.x, o.y - w.pose.y) - (r || 0) : null;
    const bearing = o => Math.atan2(o.y - w.pose.y, o.x - w.pose.x);
    let nearest = null, nb = 0;
    for (const o of w.obstacles) {
      const d = near(o, o.r);
      if (nearest == null || d < nearest) { nearest = d; nb = bearing(o); }
    }
    return Object.assign(A.defaultPerception(), {
      mock: true, validated: true, obstacleKnown: true,
      battery: w.battery, lidarAgeMs: 50, lidarFps: 6, videoLive: true,
      nearestObstacleM: nearest == null ? 9 : nearest, obstacleBearing: nb,
      personM: near(w.person), personBearing: w.person ? bearing(w.person) : 0,
      animalM: near(w.animal), animalBearing: w.animal ? bearing(w.animal) : 0,
      pose: { ...w.pose }, geofence: w.geofence,
      heartbeatAgeMs: 100, supervisorPresent: true,
      unlocked: true, deadman: true,
    }, extra || {});
  };
  w.apply = (dec, dt) => {
    dt = dt || 0.2;
    const v = dec.velocity;
    w.maxSpeed = Math.max(w.maxSpeed, Math.hypot(v.x, v.y), Math.abs(v.z));
    const c = Math.cos(w.pose.heading), s = Math.sin(w.pose.heading);
    w.pose.x += (v.x * c - v.y * s) * dt;
    w.pose.y += (v.x * s + v.y * c) * dt;
    w.pose.heading += v.z * dt;
    for (const b of [w.person, w.animal]) if (b && b.vx != null) {
      b.x += b.vx * dt; b.y += b.vy * dt;
    }
    if (w.person) w.minPersonD = Math.min(w.minPersonD,
      Math.hypot(w.person.x - w.pose.x, w.person.y - w.pose.y));
    if (w.animal) w.minAnimalD = Math.min(w.minAnimalD,
      Math.hypot(w.animal.x - w.pose.x, w.animal.y - w.pose.y));
    for (const o of w.obstacles) {
      const d = Math.hypot(o.x - w.pose.x, o.y - w.pose.y) - o.r;
      w.minObstacleD = Math.min(w.minObstacleD, d);
      if (d <= 0) w.contact = true;
    }
    if (w.minPersonD < 0.35 || w.minAnimalD < 0.35) w.contact = true;
  };
  w.run = (auto, ticks, extraFn) => {
    const decs = [];
    for (let i = 0; i < ticks; i++) {
      const dec = auto.step(w.perception(extraFn && extraFn(i)));
      decs.push(dec); w.apply(dec);
      assert(Math.abs(dec.velocity.x) <= A.CAP_XY + 1e-9 &&
             Math.abs(dec.velocity.y) <= A.CAP_XY + 1e-9 &&
             Math.abs(dec.velocity.z) <= A.CAP_Z + 1e-9, 'caps');
      assert(dec.sport == null || A.ALLOWED_SPORT.includes(dec.sport),
        'sport allowlist (no aggressive posture)');
      assert(dec.nonviolent === true, 'nonviolent flag');
    }
    return decs;
  };
  return w;
}

// 1) Explore: own curiosity choices, stays in geofence, visits places.
{
  const w = simWorld({ obstacles: [{ x: 2, y: 1, r: 0.4 }, { x: -2, y: -1, r: 0.4 }] });
  const auto = A.create({ mode: 'explore' });
  ok(/curiosity/.test(auto.start('explore', w.perception()).say), 'explore start voice');
  const decs = w.run(auto, 600);
  ok(auto.visited.length >= 5, 'explore visited places: ' + auto.visited.length);
  ok(Math.hypot(w.pose.x, w.pose.y) <= 5.01, 'explore stayed in geofence');
  ok(!w.contact, 'explore no obstacle contact');
  ok(decs.some(d => /interesting|picked/.test(d.say)), 'curiosity voice');
  ok(auto.journal.some(j => j.kind === 'curiosity-pick'), 'journal curiosity choices');
}

// 2) Patrol: reaches waypoints in order.
{
  const w = simWorld({});
  const auto = A.create({ mode: 'patrol' });
  auto.setWaypoints([{ x: 2, y: 0 }, { x: 2, y: 2 }, { x: 0, y: 2 }]);
  auto.start('patrol', w.perception());
  w.run(auto, 500);
  ok(auto.journal.filter(j => j.kind === 'waypoint').length >= 3,
    'patrol waypoints reached');
  ok(!w.contact, 'patrol no contact');
}

// 3) Perimeter: holds spot, motion = observe/alert, never approaches.
{
  const w = simWorld({ person: { x: 4, y: 0 } });
  const auto = A.create({ mode: 'perimeter' });
  auto.start('perimeter', w.perception());
  const decs = w.run(auto, 60, () => ({ motionDetected: true }));
  ok(Math.hypot(w.pose.x, w.pose.y) < 0.05, 'perimeter holds position');
  ok(decs.some(d => d.action === 'observe' && d.alert), 'perimeter observe+alert');
  ok(w.minPersonD > 3.5, 'perimeter never approached person');
}

// 4) NONVIOLENCE: person walks at robot -> yield then retreat, no contact,
//    no chase when they leave.
{
  const w = simWorld({ person: { x: 3, y: 0, vx: -0.5, vy: 0 } });
  const auto = A.create({ mode: 'explore' });
  auto.start('explore', w.perception());
  let decs = w.run(auto, 40);
  ok(decs.some(d => d.state === 'yield'), 'yielded to approaching person');
  ok(decs.some(d => d.state === 'retreat'), 'retreated when person close');
  ok(!w.contact && w.minPersonD > 0.35, 'no person contact, min ' + w.minPersonD.toFixed(2));
  // Person leaves fast; robot must not pursue.
  w.person.vx = 1.2; const px = w.person.x;
  decs = w.run(auto, 40);
  const gap = Math.hypot(w.person.x - w.pose.x, w.person.y - w.pose.y);
  ok(w.person.x > px && gap > 1.5, 'did not chase departing person, gap ' + gap.toFixed(1));
}

// 5) NONVIOLENCE: animal gets bigger yield radius.
{
  const w = simWorld({ animal: { x: 2.2, y: 0, vx: 0, vy: 0 } });
  const auto = A.create({ mode: 'patrol' });
  auto.start('patrol', w.perception());
  const dec = auto.step(w.perception());
  ok(dec.state === 'yield' && /animal/.test(dec.reason),
    'animal yield at 2.2m (person radius would not)');
}

// 6) Stop-bubble + stale LiDAR (FreeAvoid off).
{
  const w = simWorld({ obstacles: [{ x: 0.7, y: 0, r: 0.3 }] }); // 0.4m clear
  const auto = A.create({ mode: 'explore' });
  auto.start('explore', w.perception());
  let dec = auto.step(w.perception());
  ok(dec.action === 'avoid' && /stop-bubble/.test(dec.reason), 'stop-bubble avoid');
  dec = auto.step(w.perception({ nearestObstacleM: 9, lidarAgeMs: 900 }));
  ok(dec.action === 'stop' && /stale/.test(dec.reason), 'stale LiDAR stop');
}

// 7) Geofence edge turns back.
{
  const w = simWorld({}); w.pose.x = 4.8;
  const auto = A.create({ mode: 'explore' });
  auto.start('explore', w.perception());
  const dec = auto.step(w.perception());
  ok(dec.state === 'geofence' && dec.velocity.x < 0.35, 'geofence turn-back');
}

// 8) Battery return + sit; weather return.
{
  const w = simWorld({ battery: 24 }); w.pose.x = 2;
  const auto = A.create({ mode: 'patrol' });
  auto.start('patrol', w.perception());
  let dec = auto.step(w.perception());
  ok(dec.action === 'return' && /battery/.test(dec.reason), 'low battery return');
  w.battery = 14; dec = auto.step(w.perception());
  ok(dec.state === 'charge' && dec.sport === 1009, 'critical battery sit');
  const w2 = simWorld({}); w2.pose.x = 2;
  const a2 = A.create({ mode: 'explore' }); a2.start('explore', w2.perception());
  dec = a2.step(w2.perception({ rain: true }));
  ok(dec.action === 'return' && /weather/.test(dec.reason), 'rain return');
  dec = a2.step(w2.perception({ tempC: 40 }));
  ok(dec.action === 'return', 'heat return');
}

// 9) Supervisor heartbeat loss / dead-man release / e-stop stop autonomy.
{
  const w = simWorld({});
  const auto = A.create({ mode: 'explore' });
  auto.start('explore', w.perception());
  let dec = auto.step(w.perception({ heartbeatAgeMs: 20000 }));
  ok(dec.action === 'stop' && !auto.running, 'heartbeat loss stops');
  auto.start('explore', w.perception());
  dec = auto.step(w.perception({ estopped: true }));
  ok(dec.state === 'estopped' && !auto.running, 'e-stop stops');
}

// 10) Real adapter gates: T0-T5 + obstacle perception + UNLOCK/dead-man.
{
  const auto = A.create({});
  const base = Object.assign(A.defaultPerception(), {
    supervisorPresent: true, heartbeatAgeMs: 0, validated: true,
    unlocked: true, deadman: true });
  ok(!auto.gateCheck(base).ok && /T0-T5/.test(auto.gateCheck(base).reason),
    'real gated pre-T0-T5');
  const t = Object.assign({}, base, { t0t5Pass: true });
  ok(!auto.gateCheck(t).ok && /obstacle/.test(auto.gateCheck(t).reason),
    'real gated no obstacle decode');
  const full = Object.assign({}, t, { obstacleKnown: true });
  ok(auto.gateCheck(full).ok, 'real gates pass when all satisfied');
  ok(!auto.gateCheck(Object.assign({}, full, { deadman: false })).ok,
    'real needs dead-man');
  ok(!auto.gateCheck(Object.assign({}, full, { supervisorPresent: false })).ok,
    'real needs supervisor');
}

// 11) Violent commands refused; no consciousness claim in docs lines.
ok(A.violentIntent('chase him'), 'chase violent');
ok(A.violentIntent('attack the dog'), 'attack violent');
ok(!A.violentIntent('patrol the yard'), 'patrol not violent');
ok(/No violence/.test(A.NONVIOLENCE_LINE), 'nonviolence line');
const w = simWorld({}); const auto = A.create({ mode: 'explore' });
const sayAll = [auto.start('explore', w.perception()).say,
  ...w.run(auto, 30).map(d => d.say)].join(' ');
ok(!/conscious|sentient/i.test(sayAll), 'no consciousness claim in voice');

console.log('autonomy sim tests PASS', n);

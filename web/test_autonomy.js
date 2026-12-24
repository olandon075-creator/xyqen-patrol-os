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
      armed: true,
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

// 9) Supervisor heartbeat loss / DISARM / link loss / e-stop / time limit stop autonomy.
{
  const w = simWorld({});
  const auto = A.create({ mode: 'explore' });
  auto.start('explore', w.perception());
  let dec = auto.step(w.perception({ heartbeatAgeMs: 20000 }));
  ok(dec.action === 'stop' && !auto.running, 'heartbeat loss stops');
  auto.start('explore', w.perception());
  dec = auto.step(w.perception({ estopped: true }));
  ok(dec.state === 'estopped' && !auto.running, 'e-stop stops');
  // Real: DISARM stops instantly; link loss stops; time limit stops.
  const real = extra => Object.assign(A.defaultPerception(), {
    mock: false, validated: true, armed: true, obstacleKnown: true,
    battery: 90, lidarAgeMs: 50, nearestObstacleM: 3, obstacleBearing: 0,
    supervisorPresent: true, heartbeatAgeMs: 0, nowMs: 1000,
  }, extra || {});
  const ra = A.create({ mode: 'explore' });
  ok(ra.start('explore', real()).state === 'explore', 'real explore starts ARMED');
  dec = ra.step(real({ armed: false, nowMs: 2000 }));
  ok(dec.action === 'stop' && /DISARMED/.test(dec.reason) && !ra.running,
     'DISARM stops instantly');
  ra.start('explore', real());
  dec = ra.step(real({ validated: false, nowMs: 2000 }));
  ok(dec.action === 'stop' && /link lost/.test(dec.reason) && !ra.running,
     'link loss stops');
  ra.start('explore', real({ nowMs: 1000, maxRunMs: 60000 }));
  dec = ra.step(real({ nowMs: 1000 + 61000, maxRunMs: 60000 }));
  ok(dec.state === 'timeout' && !ra.running, 'time limit stops');
  // Sector-only perception derives nearest + learns occupancy.
  const sa = A.create({ mode: 'explore' });
  const sec = new Array(16).fill(4); sec[0] = 0.5;
  sa.start('explore', real({ nearestObstacleM: null, sectorRangesM: sec }));
  dec = sa.step(real({ nearestObstacleM: null, sectorRangesM: sec, nowMs: 2000 }));
  ok(dec.action === 'avoid', 'sector stop-bubble avoid');
  ok(sa.gridStats().cells > 0, 'sector occupancy learning');
}

// 10) Real gates: ARMED + validated + live LiDAR + supervisor/Twin.
{
  const auto = A.create({});
  const base = Object.assign(A.defaultPerception(), {
    supervisorPresent: true, heartbeatAgeMs: 0, validated: true,
    armed: true });
  ok(!auto.gateCheck(base).ok && /LiDAR/.test(auto.gateCheck(base).reason),
    'real gated no live LiDAR');
  const full = Object.assign({}, base, { obstacleKnown: true });
  ok(auto.gateCheck(full).ok, 'real gates pass ARMED+LiDAR');
  ok(!auto.gateCheck(Object.assign({}, full, { armed: false })).ok,
    'real needs ARMED');
  ok(!auto.gateCheck(Object.assign({}, full, { supervisorPresent: false })).ok,
    'real needs supervisor or Twin');
  ok(auto.gateCheck(Object.assign({}, full,
    { supervisorPresent: false, twinConnected: true })).ok,
    'Twin relay counts as supervisor');
  ok(!auto.gateCheck(Object.assign({}, full, { validated: false })).ok,
    'real needs validated link');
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

// 12) Occupancy-grid learning: obstacle/free/unknown cells, persistable
//     serialize/deserialize, decay, and re-learning free space.
{
  const w = simWorld({}); const auto = A.create({ mode: 'explore' });
  auto.start('explore', w.perception());
  for (let i = 0; i < 5; i++)
    auto.step(w.perception({ nearestObstacleM: 2, obstacleBearing: 0 }));
  ok(auto.grid.stateAt(2, 0) === 'occupied', 'grid learned obstacle cell');
  ok(auto.grid.stateAt(1, 0) === 'free', 'grid learned free ray cells');
  ok(auto.grid.stateAt(-2, 0) === 'unknown', 'unseen cell stays unknown');
  ok(auto.gridStats().occupied >= 1 && auto.gridStats().free >= 1,
    'grid stats occupied+free');
  const pBefore = auto.grid.probAt(2, 0);
  const saved = auto.serializeGrid();
  ok(typeof saved === 'string' && JSON.parse(saved).v === 1,
    'grid serialize is versioned JSON');
  const a2 = A.create({});
  ok(a2.loadGrid(saved), 'grid deserialize ok');
  ok(Math.abs(a2.grid.probAt(2, 0) - pBefore) < 0.01,
    'grid roundtrip preserves obstacle probability');
  ok(!a2.loadGrid('not json'), 'grid deserialize rejects garbage');
  ok(Math.abs(a2.grid.probAt(2, 0) - pBefore) < 0.01,
    'failed deserialize keeps existing grid');
  a2.decayGrid(0.5); const pDecay1 = a2.grid.probAt(2, 0);
  a2.decayGrid(0.5);
  ok(pDecay1 < pBefore && a2.grid.probAt(2, 0) < pDecay1,
    'grid decay fades stale memory toward unknown');
  // Obstacle removed: free rays through the old cell re-learn it.
  for (let i = 0; i < 10; i++)
    auto.step(w.perception({ nearestObstacleM: 9, obstacleBearing: 0 }));
  ok(auto.grid.probAt(2, 0) < pBefore, 'grid re-learns freed cell');
  // Standalone grid factory (additive API).
  const g = A.createGrid({});
  for (let i = 0; i < 3; i++)
    g.update({ x: 0, y: 0, heading: 0 }, 1, Math.PI / 2);
  ok(g.stateAt(0, 1) === 'occupied' && g.stateAt(0, 0.5) === 'free',
    'standalone grid update');
  const g2 = A.createGrid({});
  ok(g2.deserialize(g.serialize()) && g2.stateAt(0, 1) === 'occupied',
    'standalone grid roundtrip');
}

// 13) Stop-bubble hard stop + escape creep + slow-zone scaling; never
//     command velocity toward an obstacle inside the bubble.
{
  ok(A.STOP_BUBBLE_M === 0.8 && A.SLOW_BUBBLE_M === 1.5 &&
     A.YIELD_PERSON_M === 2.5 && A.YIELD_ANIMAL_M === 2.5 &&
     A.LIDAR_STALE_MS === 500, 'bubble/yield/stale constants');
  const w = simWorld({}); const auto = A.create({ mode: 'explore' });
  auto.start('explore', w.perception());
  let dec = auto.step(w.perception(
    { nearestObstacleM: 0.5, obstacleBearing: 0 }));
  ok(dec.action === 'avoid' && /stop-bubble/.test(dec.reason),
    'inside 0.8m: avoid');
  ok(dec.velocity.x === 0 && dec.velocity.y === 0 && dec.velocity.z !== 0,
    'inside 0.8m: hard stop translation, escape turn only');
  ok(dec.bubble.zone === 'stop' && Math.cos(dec.escapeHeading) <= 0.001,
    'escape heading never toward obstacle');
  // Obstacle behind, escape ahead already aligned: slow creep out.
  const a2 = A.create({ mode: 'explore' }); a2.start('explore', w.perception());
  dec = a2.step(w.perception(
    { nearestObstacleM: 0.5, obstacleBearing: Math.PI }));
  ok(dec.action === 'avoid' && dec.velocity.x > 0 &&
     dec.velocity.x <= A.ESCAPE_CREEP_MS + 1e-9 &&
     Math.abs(dec.velocity.y) < 1e-9,
    'aligned escape: creep <=0.12 m/s away from obstacle');
  // Guard filter directly: toward component removed, creep capped.
  const guarded = auto.guardVelocity(
    w.perception({ nearestObstacleM: 0.5, obstacleBearing: 0 }),
    { x: 0.4, y: 0.4, z: 0 });
  ok(guarded.x <= 0.001 &&
     Math.hypot(guarded.x, guarded.y) <= A.ESCAPE_CREEP_MS + 1e-9,
    'guardVelocity: no toward velocity inside bubble');
  // Slow zone: closer obstacle = slower, closing speed capped.
  const slowDec = r => {
    const a = A.create({ mode: 'patrol' });
    a.setWaypoints([{ x: 3, y: 0 }]); a.start('patrol', w.perception());
    return a.step(w.perception({ nearestObstacleM: r, obstacleBearing: 0 }));
  };
  const d14 = slowDec(1.4), d09 = slowDec(0.9);
  ok(d14.bubble.zone === 'slow' && d09.bubble.zone === 'slow',
    '0.8-1.5m is slow zone');
  ok(d09.velocity.x > 0 && d09.velocity.x < d14.velocity.x,
    'slow zone scales velocity down as obstacle nears');
  ok(d09.velocity.x <= (0.9 - A.STOP_BUBBLE_M) * 0.6 + 0.01,
    'closing speed capped by remaining bubble margin');
}

// 14) Stale LiDAR and unknown obstacle both stop; recovery resumes.
{
  const w = simWorld({}); const auto = A.create({ mode: 'explore' });
  auto.start('explore', w.perception());
  let dec = auto.step(w.perception({ lidarAgeMs: 501, nearestObstacleM: 9 }));
  ok(dec.action === 'stop' && /stale/.test(dec.reason) &&
     dec.velocity.x === 0 && dec.velocity.y === 0,
    'LiDAR stale >500ms stops');
  dec = auto.step(w.perception({ lidarAgeMs: 50, nearestObstacleM: null }));
  ok(dec.action === 'stop' && /unknown/.test(dec.reason) &&
     dec.velocity.x === 0 && dec.velocity.y === 0 &&
     dec.bubble.zone === 'unknown',
    'unknown obstacle range stops (no blind motion)');
  dec = auto.step(w.perception({ lidarAgeMs: 50, nearestObstacleM: 9 }));
  ok(auto.running && dec.action !== 'stop', 'fresh LiDAR resumes loop');
}

// 15) Nonviolence yield at 2.5 m; retreat only if rear/retreat dir clear.
{
  const w = simWorld({});
  const mk = () => { const a = A.create({ mode: 'explore' });
    a.start('explore', w.perception()); return a; };
  let dec = mk().step(w.perception({ personM: 2.5, personBearing: 0 }));
  ok(dec.state === 'yield' && dec.velocity.x === 0 && dec.velocity.y === 0,
    'person at 2.5m: stop + yield');
  dec = mk().step(w.perception({ animalM: 2.4, animalBearing: 0 }));
  ok(dec.state === 'yield' && /animal/.test(dec.reason),
    'animal at 2.4m: stop + yield');
  dec = mk().step(w.perception({ personM: 1.0, personBearing: 0,
    nearestObstacleM: 9 }));
  ok(dec.state === 'retreat' && dec.velocity.x < 0 &&
     Math.hypot(dec.velocity.x, dec.velocity.y) <= 0.31,
    'person close + rear clear: slow retreat');
  dec = mk().step(w.perception({ personM: 1.0, personBearing: 0,
    nearestObstacleM: 0.6, obstacleBearing: Math.PI }));
  ok(dec.state === 'yield' && /rear not clear/.test(dec.reason) &&
     dec.velocity.x === 0 && dec.velocity.y === 0,
    'person close + obstacle behind: yield in place, no blind retreat');
  const sectors = rear => [9, 9, 9, 9, rear, 9, 9, 9];
  dec = mk().step(w.perception({ personM: 1.0, personBearing: 0,
    nearestObstacleM: 9, sectorRangesM: sectors(0.5) }));
  ok(dec.state === 'yield' && /rear not clear/.test(dec.reason),
    'sector data: rear blocked = no retreat');
  dec = mk().step(w.perception({ personM: 1.0, personBearing: 0,
    nearestObstacleM: 9, sectorRangesM: sectors(null) }));
  ok(dec.state === 'yield' && /rear not clear/.test(dec.reason),
    'sector data: rear unknown = no retreat');
  const a = mk();
  ok(a.rearClear(w.perception({ sectorRangesM: sectors(3) })),
    'rearClear true when rear sector confirms space');
  ok(!a.rearClear(w.perception({ sectorRangesM: sectors(0.5) })),
    'rearClear false when rear sector is blocked');
  dec = a.step(w.perception({ personM: 1.0, personBearing: 0,
    nearestObstacleM: 9, sectorRangesM: sectors(3) }));
  ok(dec.state === 'retreat', 'sector-confirmed rear clear: retreat');
}

// 16) Escape sector: freest sector wins; learned wall steers escape.
{
  const w = simWorld({}); const auto = A.create({ mode: 'explore' });
  const esc = auto.freestSector(w.perception({
    nearestObstacleM: 0.5, obstacleBearing: 0,
    sectorRangesM: [0.5, 0.6, 4, 4, 4, 4, 4, 0.6] }));
  ok(Math.cos(esc.heading) <= 0.001,
    'freest sector never toward the obstacle');
  ok(Math.abs(Math.atan2(Math.sin(esc.heading - Math.PI),
    Math.cos(esc.heading - Math.PI))) < 0.8,
    'freest sector is the open rear sector');
  const a2 = A.create({ mode: 'explore' });
  a2.grid.update({ x: 0, y: 0, heading: 0 }, 1, Math.PI); // wall behind
  const esc2 = a2.freestSector(w.perception({
    nearestObstacleM: 0.5, obstacleBearing: 0 }));
  ok(Math.abs(Math.atan2(Math.sin(esc2.heading - Math.PI),
    Math.cos(esc2.heading - Math.PI))) > 0.3,
    'learned wall behind steers escape to a side sector');
}

// 17) Geofence: outside turns back in; at edge never moves outward.
{
  const w = simWorld({}); w.pose = { x: 6, y: 0, heading: Math.PI };
  const auto = A.create({ mode: 'explore' });
  auto.start('explore', w.perception());
  let dec = auto.step(w.perception());
  ok(dec.state === 'geofence' && dec.velocity.x > 0,
    'outside geofence: drive back toward center');
  w.pose = { x: 4.9, y: 0, heading: 0 };
  dec = auto.step(w.perception());
  ok(dec.state === 'geofence' && dec.velocity.x <= 0.001,
    'geofence edge facing out: no outward velocity');
}

// 18) SIM full loop with learning: no contact, map grows, stays fenced.
{
  const w = simWorld({ obstacles: [{ x: 1.5, y: 0, r: 0.4 },
                                   { x: 1.5, y: 1, r: 0.4 },
                                   { x: -2, y: -1.5, r: 0.4 }] });
  const auto = A.create({ mode: 'explore' });
  auto.start('explore', w.perception());
  w.run(auto, 400);
  ok(!w.contact, 'learning sim: no obstacle contact');
  ok(auto.gridStats().occupied >= 1 && auto.gridStats().cells > 10,
    'learning sim: occupancy map built while navigating');
  ok(Math.hypot(w.pose.x, w.pose.y) <= 5.01,
    'learning sim: stayed in geofence');
  ok(auto.visited.length >= 2, 'learning sim: visited places');
}

console.log('autonomy sim tests PASS', n);

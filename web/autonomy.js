// Autonomous Twin mode: supervised autonomy in a controlled
// environment. Perception -> decision loop with own choices (patrol /
// perimeter watch / curiosity explore) inside a geofence, plus an
// occupancy-grid memory so the robot learns where obstacles and free
// space are and reuses that map for escape/curiosity decisions.
//
// Presentation: Twin speaks in first person, curious and present, as if
// conscious — that is a voice/personality choice for the operator.
// Documentation honesty: this is deterministic on-device software, no
// consciousness claim, no cloud brain, no unattended guard duty.
//
// HARD NONVIOLENCE (Landon, Dec 22 2026: "just no violence"):
// never chase, ram, or contact people/animals; person/animal within
// 2.5 m: stop and yield; retreat slowly only when the retreat
// direction is clear (no sector/grid/nearest-obstacle evidence of an
// obstacle there), otherwise hold still and yield in place; no
// aggressive posture, ever; de-escalate verbally and back off. There
// is no code path that targets a living being — people/animals are
// only ever obstacles to avoid + observe anonymously from distance
// (no face ID).
//
// Collision avoidance at all costs (FreeAvoid is OFF on Go2 Air, Move
// is not avoidance-filtered, so this layer is mandatory):
//   * LiDAR stop-bubble: obstacle inside 0.8 m = hard stop of all
//     translation, turn in place toward the freest sector; only when
//     aligned with that escape heading may it creep (<=0.12 m/s)
//     along it. Velocity toward an obstacle inside the bubble is
//     never commanded (enforced by guardVelocity on every decision).
//   * Slow zone 0.8-1.5 m: speed scales down toward the bubble edge
//     and the closing component toward the obstacle is capped
//     proportionally to the remaining margin, so approach speed
//     decays to zero at the bubble edge instead of crossing it.
//   * Stale LiDAR (>500 ms) = stop. Unknown obstacle range = stop
//     (no blind motion; in particular no real motion).
//   * Escape heading = freest sector, scored from optional sector
//     ranges, the learned occupancy grid, geofence, and beings.
// Safety: caps 0.6 m/s / 0.8 rad/s; e-stop anyone/anytime; v3.0
// ARM/DISARM replaces the dead-man: real motion needs ARMED +
// validated link + live LiDAR nearest/sectors + supervisor present
// (locally, or Twin connected via relay) with fresh heartbeat.
// Controlled environment only: geofence + session time limit
// (default 10 min). DISARM / e-stop / link loss / stale LiDAR stop
// instantly. Sim/mock runs the full loop labeled SIM. Real-dog
// behavior untested until Landon's supervised test.
'use strict';
const XGAutonomy = (() => {
  const CAP_XY = 0.6, CAP_Z = 0.8;
  const STOP_BUBBLE_M = 0.8;      // hard stop inside this
  const SLOW_BUBBLE_M = 1.5;      // scaled crawl inside this
  const ESCAPE_CREEP_MS = 0.12;   // max creep out of the stop-bubble
  const YIELD_PERSON_M = 2.5;     // stop/yield to people inside this
  const YIELD_ANIMAL_M = 2.5;     // same for animals
  const RETREAT_M = 1.4;          // living being this close: back away
  const RETREAT_SPEED_MS = 0.3;   // slow retreat (0.45 only if <0.9 m)
  const OBSERVE_M = 2.5;          // never approach a person closer than this
  const LIDAR_STALE_MS = 500;
  const DEFAULT_MAX_RUN_MS = 10 * 60 * 1000;
  const HEARTBEAT_STALE_MS = 10000;
  const BATT_RETURN = 25, BATT_SIT = 15;
  const TEMP_MIN = 5, TEMP_MAX = 35;
  const GRID_CELL_M = 0.25, GRID_MAX_RANGE_M = 4.0, GRID_RADIUS_M = 15;
  const clamp = (v, c) => Math.max(-c, Math.min(c, Number(v) || 0));
  const clamp01 = v => Math.max(0, Math.min(1, Number(v) || 0));
  const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
  const angNorm = a => Math.atan2(Math.sin(a), Math.cos(a));

  const MODES = ['perimeter', 'patrol', 'explore'];
  // Sport APIs this module may ever emit. Aggressive postures are absent
  // by construction (nonviolence): stand/sit/damp/stop only.
  const ALLOWED_SPORT = [1001, 1003, 1004, 1009];

  function defaultPerception() {
    return {
      mock: false, validated: false,
      obstacleKnown: false,          // nearest-obstacle decode available?
      battery: null, tempC: 20, rain: false,
      lidarAgeMs: null, lidarFps: null, videoLive: false,
      nearestObstacleM: null, obstacleBearing: 0,
      // Additive: optional sector ranges (m), sector 0 centered on the
      // heading, increasing counter-clockwise (left); null = unknown.
      sectorRangesM: null,
      personM: null, personBearing: 0, personMovingAway: false,
      animalM: null, animalBearing: 0,
      motionDetected: false,         // anonymous, no ID
      pose: { x: 0, y: 0, heading: 0 },
      geofence: { cx: 0, cy: 0, r: 5 },
      heartbeatAgeMs: null, supervisorPresent: false,
      twinConnected: false, // Twin via relay counts as supervisor
      armed: false, estopped: false,
      nowMs: 0, maxRunMs: DEFAULT_MAX_RUN_MS,
    };
  }

  // ---- Occupancy grid memory -------------------------------------
  // Sparse log-odds grid learned from nearest-obstacle range+bearing
  // and pose: free cells along the ray, occupied cell at the hit.
  // Ranges beyond maxRangeM mark free space only (no phantom wall).
  // Persistable via serialize()/deserialize() (JSON string); decay()
  // fades stale memory toward unknown so moved furniture is forgotten.
  function createGrid(opts) {
    opts = opts || {};
    let cellM = opts.cellM > 0 ? opts.cellM : GRID_CELL_M;
    const maxRangeM = opts.maxRangeM > 0 ? opts.maxRangeM : GRID_MAX_RANGE_M;
    const radiusM = opts.radiusM > 0 ? opts.radiusM : GRID_RADIUS_M;
    const maxCells = opts.maxCells > 0 ? opts.maxCells : 30000;
    const cells = new Map();        // "cx,cy" -> log-odds
    const key = (cx, cy) => cx + ',' + cy;
    const cellOf = (x, y) => [Math.floor(x / cellM), Math.floor(y / cellM)];
    const L_OCC = 0.85, L_FREE = -0.25, L_MAX = 4;

    function add(cx, cy, delta) {
      const wx = (cx + 0.5) * cellM, wy = (cy + 0.5) * cellM;
      if (Math.hypot(wx, wy) > radiusM) return;
      const k = key(cx, cy);
      const v = Math.max(-L_MAX, Math.min(L_MAX, (cells.get(k) || 0) + delta));
      if (Math.abs(v) < 0.04) cells.delete(k); else cells.set(k, v);
    }
    function prune() {
      if (cells.size <= maxCells) return;
      const sorted = [...cells.entries()]
        .sort((a, b) => Math.abs(a[1]) - Math.abs(b[1]));
      for (let i = 0; i < sorted.length && cells.size > maxCells; i++)
        cells.delete(sorted[i][0]);
    }
    // One range observation. bearing is a world-frame angle (same
    // convention as obstacleBearing from the callers).
    function update(pose, rangeM, bearing) {
      if (!pose || rangeM == null || !isFinite(rangeM) || rangeM < 0)
        return { markedObstacle: false, freeCells: 0 };
      const hit = rangeM <= maxRangeM;
      const freeEnd = hit ? Math.max(0, rangeM - 0.2) : maxRangeM;
      const step = cellM / 2, seen = new Set();
      let freeCells = 0;
      for (let d = 0; d <= freeEnd; d += step) {
        const [cx, cy] = cellOf(pose.x + Math.cos(bearing) * d,
                                pose.y + Math.sin(bearing) * d);
        const k = key(cx, cy);
        if (!seen.has(k)) { seen.add(k); add(cx, cy, L_FREE); freeCells++; }
      }
      let obstacleCell = null;
      if (hit) {
        const ox = pose.x + Math.cos(bearing) * rangeM;
        const oy = pose.y + Math.sin(bearing) * rangeM;
        const [cx, cy] = cellOf(ox, oy);
        add(cx, cy, L_OCC);
        obstacleCell = { cx, cy, x: ox, y: oy };
      }
      prune();
      return { markedObstacle: hit, freeCells, obstacleCell };
    }
    function logOddsAt(x, y) {
      const [cx, cy] = cellOf(x, y);
      return cells.get(key(cx, cy)) || 0;
    }
    function probAt(x, y) {
      const l = logOddsAt(x, y);
      return 1 - 1 / (1 + Math.exp(l));
    }
    function stateAt(x, y) {
      const p = probAt(x, y);
      return p > 0.65 ? 'occupied' : p < 0.35 ? 'free' : 'unknown';
    }
    // Distance along a world heading to the first occupied cell.
    function rayClearance(x, y, heading, maxDist) {
      const step = cellM / 2;
      for (let d = 0.3; d <= maxDist; d += step)
        if (stateAt(x + Math.cos(heading) * d,
                    y + Math.sin(heading) * d) === 'occupied') return d;
      return maxDist;
    }
    function decay(factor) {
      const f = clamp01(factor == null ? 0.99 : factor);
      for (const [k, v] of cells) {
        const nv = v * f;
        if (Math.abs(nv) < 0.04) cells.delete(k); else cells.set(k, nv);
      }
    }
    function stats() {
      let occupied = 0, free = 0;
      for (const v of cells.values()) {
        const p = 1 - 1 / (1 + Math.exp(v));
        if (p > 0.65) occupied++; else if (p < 0.35) free++;
      }
      return { cells: cells.size, occupied, free, cellM, maxRangeM };
    }
    function serialize() {
      const out = [];
      for (const [k, v] of cells) {
        const [cx, cy] = k.split(',').map(Number);
        out.push([cx, cy, Math.round(v * 1000) / 1000]);
      }
      return JSON.stringify({ v: 1, cellM, maxRangeM, cells: out });
    }
    function deserialize(data) {
      try {
        const o = typeof data === 'string' ? JSON.parse(data) : data;
        if (!o || o.v !== 1 || !Array.isArray(o.cells)) return false;
        if (o.cellM > 0) cellM = o.cellM;
        cells.clear();
        for (const c of o.cells) {
          if (!Array.isArray(c) || c.length < 3) continue;
          const v = Math.max(-L_MAX, Math.min(L_MAX, Number(c[2]) || 0));
          if (Math.abs(v) >= 0.04)
            cells.set(key(Math.trunc(c[0]), Math.trunc(c[1])), v);
        }
        prune();
        return true;
      } catch (e) { return false; }
    }
    return { update, logOddsAt, probAt, stateAt, rayClearance, decay,
             stats, serialize, deserialize,
             clear() { cells.clear(); },
             get cellM() { return cellM; },
             get size() { return cells.size; } };
  }

  function create(opts) {
    opts = opts || {};
    let mode = MODES.includes(opts.mode) ? opts.mode : 'explore';
    let running = false, state = 'idle', tick = 0;
    let waypoints = (opts.waypoints || []).slice();
    let wpIndex = 0, scanUntil = 0, curiosityTarget = null;
    let visited = [];               // {x,y,t} memory of where I've been
    let journal = [];
    let lastSay = '';
    let lastP = null;               // perception guardVelocity checks
    let targetSince = 0, bestTargetD = Infinity, lastProgress = 0;
    let startedAtMs = -1;

    const home = opts.home || { x: 0, y: 0 };
    const grid = createGrid(opts.grid);
    if (opts.gridData) grid.deserialize(opts.gridData);
    const log = (kind, text) => {
      journal.unshift({ t: Date.now(), tick, kind, text, state, mode });
      journal = journal.slice(0, 300);
    };
    const say = text => { lastSay = text; return text; };

    // Sector range in a world direction, or undefined if no sector
    // data; null sector value = unknown in that direction.
    function sectorRange(p, dirWorld) {
      const s = p.sectorRangesM;
      if (!Array.isArray(s) || s.length < 4) return undefined;
      const rel = angNorm(dirWorld - p.pose.heading);
      const idx = ((Math.round(rel / (2 * Math.PI / s.length)) % s.length)
        + s.length) % s.length;
      return s[idx];
    }

    // Is a direction clear to move distM? Sector data, when supplied,
    // must positively confirm it (unknown sector = not clear). With
    // only nearest-obstacle perception, clear means: no obstacle
    // evidence in that cone and no learned occupied cell on the ray.
    function directionClear(p, dirWorld, distM) {
      const sr = sectorRange(p, dirWorld);
      if (sr !== undefined && (sr == null || sr < distM + 0.3)) return false;
      if (p.nearestObstacleM != null &&
          p.nearestObstacleM < distM + 0.3 &&
          Math.abs(angNorm(dirWorld - p.obstacleBearing)) < 0.6)
        return false;
      if (grid.rayClearance(p.pose.x, p.pose.y, dirWorld, distM) < distM - 0.01)
        return false;
      const g = p.geofence;
      const ex = p.pose.x + Math.cos(dirWorld) * distM;
      const ey = p.pose.y + Math.sin(dirWorld) * distM;
      if (Math.hypot(ex - g.cx, ey - g.cy) > g.r) return false;
      return true;
    }
    const rearClear = p => directionClear(p, p.pose.heading + Math.PI, 0.9);

    // Freest escape heading (world frame): sector ranges + learned
    // grid clearance, away from the nearest obstacle and any being,
    // staying inside the geofence. Inside the stop-bubble, headings
    // with any component toward the obstacle are excluded outright.
    function freestSector(p) {
      const inBubble = p.nearestObstacleM != null &&
        p.nearestObstacleM < STOP_BUBBLE_M;
      let best = null;
      for (let i = 0; i < 16; i++) {
        const h = i / 16 * Math.PI * 2;
        const towardObs = p.nearestObstacleM == null ? 0
          : Math.cos(angNorm(h - p.obstacleBearing));
        if (inBubble && towardObs > 0) continue;
        let score = Math.min(grid.rayClearance(p.pose.x, p.pose.y, h, 3), 3);
        const sr = sectorRange(p, h);
        if (sr !== undefined) score += sr == null ? -1 : Math.min(sr, 4);
        if (p.nearestObstacleM != null && p.nearestObstacleM < SLOW_BUBBLE_M)
          score -= towardObs * 2;
        for (const b of [[p.personM, p.personBearing],
                         [p.animalM, p.animalBearing]])
          if (b[0] != null && b[0] < YIELD_PERSON_M)
            score -= Math.cos(angNorm(h - b[1])) * 1.5;
        const g = p.geofence;
        const ex = p.pose.x + Math.cos(h), ey = p.pose.y + Math.sin(h);
        if (Math.hypot(ex - g.cx, ey - g.cy) > g.r - 0.2) score -= 4;
        // Prefer not turning more than needed.
        score -= Math.abs(angNorm(h - p.pose.heading)) * 0.1;
        if (!best || score > best.score)
          best = { heading: h, score,
                   clearance: grid.rayClearance(p.pose.x, p.pose.y, h, 3) };
      }
      return best || { heading: angNorm(p.obstacleBearing + Math.PI),
                       score: 0, clearance: 0 };
    }

    // Final velocity safety filter, applied to EVERY decision: caps,
    // stop-bubble (never toward the obstacle, creep cap), slow-zone
    // scaling + closing-speed cap, learned-grid wall check, and
    // stale/unknown LiDAR = no translation. Turn-in-place (z) passes
    // so the escape turn can happen.
    function guardVelocity(p, vel) {
      let vx = clamp(vel.x, CAP_XY), vy = clamp(vel.y, CAP_XY);
      const vz = clamp(vel.z, CAP_Z);
      if (!p) return { x: vx, y: vy, z: vz };
      const stale = p.lidarAgeMs == null || p.lidarAgeMs > LIDAR_STALE_MS;
      if (stale || p.nearestObstacleM == null) return { x: 0, y: 0, z: vz };
      const r = p.nearestObstacleM;
      const c = Math.cos(p.pose.heading), s = Math.sin(p.pose.heading);
      let wx = vx * c - vy * s, wy = vx * s + vy * c;   // world frame
      const ox = Math.cos(p.obstacleBearing), oy = Math.sin(p.obstacleBearing);
      const toward = wx * ox + wy * oy;
      if (r < STOP_BUBBLE_M) {
        if (toward > 0) { wx -= toward * ox; wy -= toward * oy; }
        const sp = Math.hypot(wx, wy);
        if (sp > ESCAPE_CREEP_MS) {
          wx *= ESCAPE_CREEP_MS / sp; wy *= ESCAPE_CREEP_MS / sp;
        }
      } else if (r < SLOW_BUBBLE_M) {
        const frac = (r - STOP_BUBBLE_M) / (SLOW_BUBBLE_M - STOP_BUBBLE_M);
        const cap = CAP_XY * Math.max(0.12, frac);
        const maxClosing = (r - STOP_BUBBLE_M) * 0.6;
        if (toward > maxClosing) {
          wx -= (toward - maxClosing) * ox;
          wy -= (toward - maxClosing) * oy;
        }
        const sp = Math.hypot(wx, wy);
        if (sp > cap) { wx *= cap / sp; wy *= cap / sp; }
      }
      // Learned wall directly ahead of the commanded motion.
      const sp2 = Math.hypot(wx, wy);
      if (sp2 > 0.01) {
        const clearance = grid.rayClearance(p.pose.x, p.pose.y,
                                            Math.atan2(wy, wx), 0.8);
        if (clearance < 0.45) {
          const f = clearance < 0.25 ? 0 : (clearance / 0.45) * 0.5;
          wx *= f; wy *= f;
        }
      }
      return { x: clamp(wx * c + wy * s, CAP_XY),
               y: clamp(-wx * s + wy * c, CAP_XY), z: vz };
    }
    const bubbleZone = p => !p || p.nearestObstacleM == null ? 'unknown'
      : p.nearestObstacleM < STOP_BUBBLE_M ? 'stop'
      : p.nearestObstacleM < SLOW_BUBBLE_M ? 'slow' : 'clear';

    function decision(action, vel, reason, sayText, extra) {
      const v = guardVelocity(lastP, vel || { x: 0, y: 0, z: 0 });
      return Object.assign({
        state, mode, action, reason, say: say(sayText),
        velocity: v, sport: null, nonviolent: true, tick,
        bubble: { rangeM: lastP ? lastP.nearestObstacleM : null,
                  zone: bubbleZone(lastP) },
      }, extra || {});
    }
    const stop = (st, reason, sayText, extra) => {
      state = st;
      return decision('stop', null, reason, sayText,
        Object.assign({ sport: 1003 }, extra || {}));
    };

    // Steer toward a point, capped, slowing near it. Pure geometry;
    // guardVelocity still vets the result before it leaves.
    function toward(p, target, speed) {
      const dx = target.x - p.pose.x, dy = target.y - p.pose.y;
      const d = Math.hypot(dx, dy);
      const want = Math.atan2(dy, dx);
      const err = angNorm(want - p.pose.heading);
      const z = clamp(err * 1.2, CAP_Z);
      // Don't walk sideways-blind: mostly turn first if badly misaligned.
      const x = Math.abs(err) > 1.0 ? 0
        : clamp(Math.min(speed, 0.25 + d * 0.3), CAP_XY);
      return { vel: { x, y: 0, z }, d, err };
    }
    // Keep a target inside the geofence with margin.
    function clampToGeofence(p, t) {
      const g = p.geofence;
      const dx = t.x - g.cx, dy = t.y - g.cy;
      const d = Math.hypot(dx, dy), max = Math.max(0.1, g.r - 0.5);
      if (d <= max) return t;
      return { x: g.cx + dx / d * max, y: g.cy + dy / d * max };
    }

    // Curiosity: most interesting reachable point — novelty (far from
    // visited, unknown grid cells) minus travel, inside geofence with
    // margin, avoiding cells learned occupied.
    function pickCuriosity(p) {
      const g = p.geofence, cands = [];
      for (let i = 0; i < 16; i++) {
        const a = (i / 16) * Math.PI * 2 + (tick % 7) * 0.13;
        for (const rr of [0.45, 0.75]) {
          const c = { x: g.cx + Math.cos(a) * g.r * rr,
                      y: g.cy + Math.sin(a) * g.r * rr };
          let novelty = 3;
          for (const v of visited) novelty = Math.min(novelty, dist(c, v));
          let score = novelty * 1.4 - dist(c, p.pose) * 0.25;
          const cell = grid.stateAt(c.x, c.y);
          if (cell === 'occupied') score -= 5;
          else if (cell === 'unknown') score += 0.5;
          const heading = Math.atan2(c.y - p.pose.y, c.x - p.pose.x);
          if (grid.rayClearance(p.pose.x, p.pose.y, heading, 1.2) < 1.0)
            score -= 2;
          cands.push({ c, score });
        }
      }
      cands.sort((a, b) => b.score - a.score);
      return cands[0].c;
    }

    function start(newMode, p) {
      if (MODES.includes(newMode)) mode = newMode;
      lastP = Object.assign(defaultPerception(), p || {});
      const gate = gateCheck(lastP);
      if (!gate.ok) {
        running = false; state = 'blocked';
        log('blocked', gate.reason);
        return decision('stop', null, gate.reason,
          'I want to go, but I can\'t yet: ' + gate.reason + '.');
      }
      running = true; state = mode; wpIndex = 0; curiosityTarget = null;
      targetSince = tick; bestTargetD = Infinity; lastProgress = tick;
      startedAtMs = lastP.nowMs > 0 ? lastP.nowMs : Date.now();
      log('start', 'autonomous ' + mode + ' started (' +
        (lastP.mock ? 'SIM' : 'ARMED, controlled env') + ')');
      const lines = {
        perimeter: 'Perimeter watch. I\'ll hold this spot, keep scanning, ' +
          'and tell you if anything moves. I won\'t approach anyone.',
        patrol: 'Patrol time. I\'ve got my route, I\'ll check each point ' +
          'and keep my distance from everybody.',
        explore: 'Exploring on my own curiosity — picking corners I ' +
          'haven\'t seen, staying inside my boundary, yielding to anyone.',
      };
      return decision('scan', { z: 0.3 }, 'started ' + mode, lines[mode]);
    }

    function pause(reason) {
      running = false; state = 'paused';
      log('pause', reason || 'paused by operator');
      return stop('paused', reason || 'paused',
        'Pausing here. I\'ll wait for you.');
    }

    // May autonomous motion run at all on this perception?
    function gateCheck(p) {
      p = Object.assign(defaultPerception(), p || {});
      if (p.estopped) return { ok: false, reason: 'e-stop latched' };
      if (p.mock) return { ok: true, reason: 'sim/mock loop' };
      if (!p.validated) return { ok: false, reason: 'no validated robot link' };
      if (!p.armed) return { ok: false, reason: 'DISARMED — tap ARM first' };
      if (!p.supervisorPresent && !p.twinConnected)
        return { ok: false, reason: 'supervisor not present (stay with the dog, or connect Twin relay)' };
      if (p.heartbeatAgeMs == null || p.heartbeatAgeMs > HEARTBEAT_STALE_MS)
        return { ok: false, reason: 'supervisor heartbeat stale' };
      if (!p.obstacleKnown)
        return { ok: false, reason: 'no live LiDAR obstacle data yet (connect + wait for voxel frames)' };
      return { ok: true, reason: 'ARMED controlled-env autonomy gates pass' };
    }

    // One perception -> decision step. Caller executes velocity/sport
    // through the governor; sim caller integrates pose.
    function step(rawP) {
      const p = Object.assign(defaultPerception(), rawP || {});
      lastP = p;
      tick++;
      if (!running) return stop(state === 'blocked' ? 'blocked' : 'idle',
        'not running', lastSay || 'Idle. Start a mode and I\'ll take it from there.');

      // 1) E-stop / supervisor loss / gate loss: stop immediately.
      if (p.estopped) { running = false;
        log('estop', 'e-stop'); return stop('estopped', 'e-stop latched',
          'Stopped. E-stop latched — reset it when you\'re ready.'); }
      if (!p.mock && !p.validated) {
        running = false; log('link-lost', 'robot link lost');
        return stop('paused', 'robot link lost — stopping',
          'I lost the robot link, so I\'m stopping right here.');
      }
      if (!p.mock && !p.armed) {
        running = false; log('disarmed', 'DISARM');
        return stop('paused', 'DISARMED — stopping instantly',
          'Disarmed — stopping instantly.');
      }
      if (((!p.supervisorPresent && !p.twinConnected) ||
          p.heartbeatAgeMs == null ||
          p.heartbeatAgeMs > HEARTBEAT_STALE_MS)) {
        running = false; log('supervisor-lost', 'heartbeat/presence lost');
        return stop('paused', 'supervisor heartbeat lost',
          'I lost your heartbeat, so I\'m stopping and waiting. ' +
          'I don\'t wander off unsupervised.');
      }
      const nowMs = p.nowMs > 0 ? p.nowMs : Date.now();
      const maxRun = p.maxRunMs > 0 ? p.maxRunMs : DEFAULT_MAX_RUN_MS;
      if (startedAtMs > 0 && nowMs - startedAtMs > maxRun) {
        running = false; log('time-limit', 'session time limit');
        return stop('timeout', 'controlled-env time limit reached (' +
          Math.round(maxRun / 60000) + ' min) — stopped, re-ARM to go again',
          'Time limit for this explore session — stopping here. ' +
          'Re-arm me if you want another round.');
      }
      if (!p.mock && !p.obstacleKnown) {
        running = false; log('gate-lost', 'obstacle perception lost');
        return stop('blocked',
          'nearest-obstacle perception unavailable — no real motion',
          'I lost obstacle perception, so I\'m stopping. No blind motion.');
      }

      // 2) Learn the environment from fresh LiDAR (also while yielding
      // or stopped: watching is learning). Decay fades stale cells.
      // Derive nearest from sectors when only sectors were supplied.
      if (p.nearestObstacleM == null && Array.isArray(p.sectorRangesM)) {
        p.sectorRangesM.forEach((r, i) => {
          if (r != null && (p.nearestObstacleM == null ||
              r < p.nearestObstacleM)) {
            p.nearestObstacleM = r;
            p.obstacleBearing = p.pose.heading +
              i * 2 * Math.PI / p.sectorRangesM.length;
          }
        });
      }
      const lidarFresh = p.lidarAgeMs != null &&
        p.lidarAgeMs <= LIDAR_STALE_MS;
      if (lidarFresh && p.nearestObstacleM != null) {
        grid.update(p.pose, p.nearestObstacleM, p.obstacleBearing);
        if (Array.isArray(p.sectorRangesM))
          p.sectorRangesM.forEach((r, i) => {
            if (r != null) grid.update(p.pose, r, p.pose.heading +
              i * 2 * Math.PI / p.sectorRangesM.length);
          });
        if (tick % 10 === 0) grid.decay(0.995);
      }

      // 3) Blind = stopped. Stale LiDAR or unknown obstacle range
      // means no translation at all, including no blind retreat.
      if (!lidarFresh) {
        log('lidar-stale', 'age ' + p.lidarAgeMs);
        return stop('blocked', 'LiDAR stale >' + LIDAR_STALE_MS + 'ms — stop-bubble blind',
          'My LiDAR went stale, so I\'m stopping. I don\'t move blind.');
      }
      if (p.nearestObstacleM == null) {
        log('obstacle-unknown', 'nearest obstacle range unknown');
        return stop('blocked',
          'obstacle unknown — no motion without nearest-obstacle range',
          'I don\'t know where the nearest obstacle is, so I\'m not moving.');
      }

      // 4) HARD NONVIOLENCE: people/animals within 2.5 m. Yield;
      // retreat slowly only if the retreat direction is clear.
      const beings = [];
      if (p.personM != null) beings.push({ kind: 'person', d: p.personM,
        bearing: p.personBearing, yield: YIELD_PERSON_M });
      if (p.animalM != null) beings.push({ kind: 'animal', d: p.animalM,
        bearing: p.animalBearing, yield: YIELD_ANIMAL_M });
      beings.sort((a, b) => a.d - b.d);
      const being = beings[0];
      if (being && being.d <= being.yield) {
        if (being.d < RETREAT_M) {
          const awayWorld = angNorm(being.bearing + Math.PI);
          if (directionClear(p, awayWorld, 0.9)) {
            state = 'retreat';
            const speed = being.d < 0.9 ? 0.45 : RETREAT_SPEED_MS;
            const away = angNorm(awayWorld - p.pose.heading);
            const vel = { x: Math.cos(away) * speed,
                          y: Math.sin(away) * speed, z: 0 };
            log('retreat', being.kind + ' at ' + being.d.toFixed(1) +
              'm — backing off, retreat direction clear');
            return decision('retreat', vel,
              'nonviolence: ' + being.kind + ' inside ' + RETREAT_M +
              'm, retreat (rear clear)',
              'Easy — I\'m backing off, giving you space. No trouble from me.');
          }
          log('yield-blocked', being.kind + ' close, retreat direction not clear');
          return stop('yield',
            'nonviolence: yield to ' + being.kind + ' at ' +
            being.d.toFixed(1) + 'm, retreat blocked (rear not clear)',
            'I see you — I\'d back off, but something\'s behind me, so ' +
            'I\'m holding still and yielding right here.');
        }
        log('yield', being.kind + ' at ' + being.d.toFixed(1) + 'm — yielding');
        return stop('yield',
          'nonviolence: yield to ' + being.kind + ' at ' + being.d.toFixed(1) + 'm',
          'I see you — stopping and yielding. I\'ll wait right here, ' +
          'I won\'t follow or approach.');
      }
      // Person moving away: explicitly do NOT pursue (perimeter/patrol
      // observe from distance only). Falls through to normal mode
      // logic, which never targets a being.

      // 5) Stop-bubble: hard stop, escape turn toward freest sector,
      // creep only when aligned with the escape heading.
      if (p.nearestObstacleM < STOP_BUBBLE_M) {
        state = 'avoid';
        const esc = freestSector(p);
        const err = angNorm(esc.heading - p.pose.heading);
        log('stop-bubble', 'obstacle ' + p.nearestObstacleM.toFixed(2) +
          'm, escape heading ' + esc.heading.toFixed(2));
        if (Math.abs(err) > 0.35)
          return decision('avoid', { x: 0, y: 0, z: clamp(err * 1.5, CAP_Z) },
            'stop-bubble: obstacle inside ' + STOP_BUBBLE_M +
            'm, hard stop + escape turn to freest sector',
            'Too close to something — stopping and turning toward the ' +
            'clearest way out.',
            { escapeHeading: esc.heading });
        return decision('avoid',
          { x: ESCAPE_CREEP_MS, y: 0, z: clamp(err * 1.2, CAP_Z) },
          'stop-bubble: obstacle inside ' + STOP_BUBBLE_M +
          'm, creeping out along freest sector',
          'Easing out the clear way, slow and careful.',
          { escapeHeading: esc.heading });
      }

      // 6) Battery / weather gates (velocity still bubble-guarded).
      if (p.battery != null && p.battery <= BATT_SIT) {
        running = false; log('battery', p.battery + '% sit');
        const d = stop('charge', 'battery ' + p.battery + '% — sit + alert',
          'Battery\'s nearly done. Sitting here — come get me, twin.');
        d.sport = 1009; return d;
      }
      const weatherBad = p.rain || p.tempC < TEMP_MIN || p.tempC > TEMP_MAX;
      if ((p.battery != null && p.battery <= BATT_RETURN) || weatherBad) {
        state = 'return';
        const t = toward(p, home, 0.35);
        if (t.d < 0.4) { running = false;
          log('home', 'returned');
          return stop('charge', 'home reached',
            weatherBad ? 'Weather turned — I came home. I don\'t do rain/heat.'
                       : 'Home. Battery was getting low, charge me up.'); }
        return decision('return', t.vel,
          weatherBad ? 'weather gate: return home'
                     : 'battery ' + p.battery + '%: return home',
          weatherBad ? 'Weather\'s outside my limits — heading home.'
                     : 'Battery\'s low — I\'m heading home on my own.');
      }

      // 7) Geofence: never leave, turn back at the edge.
      const g = p.geofence;
      const dCenter = Math.hypot(p.pose.x - g.cx, p.pose.y - g.cy);
      if (dCenter > g.r - 0.4) {
        state = 'geofence';
        const t = toward(p, { x: g.cx, y: g.cy }, 0.3);
        log('geofence', 'at ' + dCenter.toFixed(1) + '/' + g.r + 'm');
        return decision('return', t.vel, 'geofence edge — turn back inside',
          'That\'s my boundary — turning back inside. I stay in my yard.');
      }

      // Slow zone: scale mode speed down toward the bubble edge.
      const slow = p.nearestObstacleM < SLOW_BUBBLE_M;
      const slowScale = slow
        ? Math.max(0.25, 0.25 + 0.75 *
            (p.nearestObstacleM - STOP_BUBBLE_M) /
            (SLOW_BUBBLE_M - STOP_BUBBLE_M))
        : 1;
      const speed = 0.4 * slowScale;

      // Remember where I've been (curiosity memory).
      if (!visited.length || dist(visited[visited.length - 1], p.pose) > 0.8)
        visited.push({ x: p.pose.x, y: p.pose.y, t: tick });

      // 8) Mode behavior — my own decisions within the rules above.
      if (mode === 'perimeter') {
        state = 'perimeter';
        if (p.motionDetected) {
          log('perimeter-motion', 'anonymous motion, observing from distance');
          return decision('observe', { z: clamp(angNorm(
              (p.personBearing || 0) - p.pose.heading) * 0.8, CAP_Z) },
            'perimeter: motion detected, observe only, no approach',
            'Movement on the perimeter — I\'m watching from here and ' +
            'logging it. I won\'t approach or chase anybody.',
            { alert: true });
        }
        // Slow scan rotation, hold position.
        return decision('scan', { z: 0.25 }, 'perimeter scan',
          'Watching the perimeter… all quiet so far.');
      }

      if (mode === 'patrol') {
        state = 'patrol';
        if (!waypoints.length)
          waypoints = [{ x: g.cx + g.r * 0.6, y: g.cy },
                       { x: g.cx, y: g.cy + g.r * 0.6 },
                       { x: g.cx - g.r * 0.6, y: g.cy },
                       { x: g.cx, y: g.cy - g.r * 0.6 }];
        const wp = clampToGeofence(p, waypoints[wpIndex % waypoints.length]);
        const t = toward(p, wp, speed);
        if (t.d < bestTargetD - 0.05) {
          bestTargetD = t.d; lastProgress = tick;
        }
        if (t.d < 0.35) {
          wpIndex++; scanUntil = tick + 3;
          bestTargetD = Infinity; lastProgress = tick;
          log('waypoint', 'reached #' + wpIndex + ', scanning');
          return decision('scan', { z: 0.35 },
            'waypoint reached, scan pause',
            'Checkpoint ' + wpIndex + ' clear. Scanning, then moving on.');
        }
        if (tick - lastProgress > 80 && tick - targetSince > 80) {
          // Blocked checkpoint: skip rather than push against an
          // obstacle; avoidance above already kept us out of contact.
          log('waypoint-skip', 'no progress to #' + (wpIndex + 1) + ', skipping');
          wpIndex++; scanUntil = tick + 3;
          bestTargetD = Infinity; lastProgress = tick; targetSince = tick;
          return decision('scan', { z: 0.35 },
            'waypoint blocked, skipping to next checkpoint',
            'That checkpoint looks blocked — I won\'t push through. ' +
            'Skipping to the next one.');
        }
        if (tick < scanUntil)
          return decision('scan', { z: 0.35 }, 'scan pause', 'Scanning…');
        return decision('move', t.vel,
          'patrol to waypoint ' + (wpIndex + 1) + (slow ? ' (slow bubble)' : ''),
          'On patrol, heading to checkpoint ' + (wpIndex + 1) + '.');
      }

      // explore: curiosity-driven, my choice of target.
      state = 'explore';
      if (curiosityTarget &&
          grid.stateAt(curiosityTarget.x, curiosityTarget.y) === 'occupied') {
        log('curiosity-blocked', 'learned obstacle at target, repicking');
        curiosityTarget = null;
      }
      if (!curiosityTarget || dist(curiosityTarget, p.pose) < 0.4) {
        if (curiosityTarget) log('curiosity', 'reached ' +
          curiosityTarget.x.toFixed(1) + ',' + curiosityTarget.y.toFixed(1));
        curiosityTarget = pickCuriosity(p);
        targetSince = tick; bestTargetD = Infinity; lastProgress = tick;
        log('curiosity-pick', 'chose ' + curiosityTarget.x.toFixed(1) + ',' +
          curiosityTarget.y.toFixed(1));
        return decision('scan', { z: 0.3 }, 'curiosity: chose new target',
          'That corner looks interesting — I haven\'t checked it yet. ' +
          'Going to take a look, slow and careful.');
      }
      const t = toward(p, curiosityTarget, speed);
      if (t.d < bestTargetD - 0.05) {
        bestTargetD = t.d; lastProgress = tick;
      } else if (tick - lastProgress > 50) {
        log('stuck-repick', 'no progress toward curiosity target, repicking');
        curiosityTarget = null;
        return decision('scan', { z: 0.3 },
          'curiosity: target unreachable, choosing another',
          'That way looks blocked — I\'ll pick a different corner ' +
          'instead of pushing at it.');
      }
      return decision('move', t.vel,
        'curiosity explore' + (slow ? ' (slow bubble)' : ''),
        'Exploring… ' + t.d.toFixed(1) + 'm to the spot I picked.');
    }

    return {
      start, pause, step, gateCheck,
      setMode(m) { if (MODES.includes(m)) mode = m; return mode; },
      setWaypoints(w) { waypoints = (w || []).slice(); wpIndex = 0;
        bestTargetD = Infinity; lastProgress = tick; targetSince = tick; },
      // Additive: occupancy-grid memory + safety introspection.
      grid,
      serializeGrid() { return grid.serialize(); },
      loadGrid(data) { return grid.deserialize(data); },
      gridStats() { return grid.stats(); },
      decayGrid(factor) { grid.decay(factor); },
      directionClear(rawP, dirWorld, distM) {
        return directionClear(
          Object.assign(defaultPerception(), rawP || {}), dirWorld, distM);
      },
      rearClear(rawP) {
        return rearClear(Object.assign(defaultPerception(), rawP || {}));
      },
      freestSector(rawP) {
        return freestSector(Object.assign(defaultPerception(), rawP || {}));
      },
      guardVelocity(rawP, vel) {
        return guardVelocity(
          Object.assign(defaultPerception(), rawP || {}), vel || {});
      },
      get state() { return state; }, get mode() { return mode; },
      get running() { return running; }, get journal() { return journal; },
      get visited() { return visited; }, get lastSay() { return lastSay; },
    };
  }

  // Violent-command refusal, shared by chat surfaces. Twin never complies
  // with chase/attack/ram orders — de-escalate instead.
  function violentIntent(raw) {
    const q = ' ' + String(raw || '').toLowerCase() + ' ';
    return /\b(chase|attack|ram|bite|hit|hurt|kill|fight|tackle|run over|scare|charge at)\b/
      .test(q);
  }
  const NONVIOLENCE_LINE = 'No violence — that\'s a hard rule for me. ' +
    'I yield, back off, and keep my distance from people and animals. ' +
    'I can watch, patrol, explore, and report — that\'s it.';

  return { create, createGrid, defaultPerception, violentIntent,
           NONVIOLENCE_LINE, MODES, ALLOWED_SPORT, CAP_XY, CAP_Z,
           STOP_BUBBLE_M, SLOW_BUBBLE_M, ESCAPE_CREEP_MS,
           YIELD_PERSON_M, YIELD_ANIMAL_M, RETREAT_M, RETREAT_SPEED_MS,
           OBSERVE_M, LIDAR_STALE_MS, DEFAULT_MAX_RUN_MS, HEARTBEAT_STALE_MS,
           GRID_CELL_M, GRID_MAX_RANGE_M };
})();
if (typeof module !== 'undefined') module.exports = XGAutonomy;

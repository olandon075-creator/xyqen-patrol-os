// Autonomous Twin mode (v1.4): supervised autonomy in a controlled
// environment. Perception -> decision loop with own choices (patrol /
// perimeter watch / curiosity explore) inside a geofence.
//
// Presentation: Twin speaks in first person, curious and present, as if
// conscious — that is a voice/personality choice for the operator.
// Documentation honesty: this is deterministic on-device software, no
// consciousness claim, no cloud brain, no unattended guard duty.
//
// HARD NONVIOLENCE (Landon, Dec 22 2026: "just no violence"):
// never chase, ram, or contact people/animals; yield/stop on approach;
// retreat if they close in; no aggressive posture, ever; de-escalate
// verbally and back off. There is no code path that targets a living
// being — people/animals are only ever obstacles to avoid + observe
// anonymously from distance (no face ID).
//
// Safety: caps 0.6 m/s / 0.8 rad/s; LiDAR stop-bubble mandatory (FreeAvoid
// is OFF on Go2 Air, Move is not avoidance-filtered); stale LiDAR = stop;
// e-stop anyone/anytime; supervised only — Landon present, supervisor
// heartbeat fresh, UNLOCK + dead-man for real motion; real adapter gated
// until T0-T5 pass AND nearest-obstacle perception exists (LiDAR point
// decode is still capture-only, so real autonomous motion stays blocked
// with an explicit reason; sim/mock runs the full loop).
'use strict';
const XGAutonomy = (() => {
  const CAP_XY = 0.6, CAP_Z = 0.8;
  const STOP_BUBBLE_M = 0.6;      // hard stop inside this
  const SLOW_BUBBLE_M = 1.1;      // crawl + steer away inside this
  const YIELD_PERSON_M = 2.0;     // stop/yield to people inside this
  const YIELD_ANIMAL_M = 2.5;     // animals get more room
  const RETREAT_M = 1.4;          // living being this close: back away
  const OBSERVE_M = 2.5;          // never approach a person closer than this
  const LIDAR_STALE_MS = 500;
  const HEARTBEAT_STALE_MS = 10000;
  const BATT_RETURN = 25, BATT_SIT = 15;
  const TEMP_MIN = 5, TEMP_MAX = 35;
  const clamp = (v, c) => Math.max(-c, Math.min(c, Number(v) || 0));
  const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
  const angNorm = a => Math.atan2(Math.sin(a), Math.cos(a));

  const MODES = ['perimeter', 'patrol', 'explore'];
  // Sport APIs this module may ever emit. Aggressive postures are absent
  // by construction (nonviolence): stand/sit/damp/stop only.
  const ALLOWED_SPORT = [1001, 1003, 1004, 1009];

  function defaultPerception() {
    return {
      mock: false, validated: false, t0t5Pass: false,
      obstacleKnown: false,          // nearest-obstacle decode available?
      battery: null, tempC: 20, rain: false,
      lidarAgeMs: null, lidarFps: null, videoLive: false,
      nearestObstacleM: null, obstacleBearing: 0,
      personM: null, personBearing: 0, personMovingAway: false,
      animalM: null, animalBearing: 0,
      motionDetected: false,         // anonymous, no ID
      pose: { x: 0, y: 0, heading: 0 },
      geofence: { cx: 0, cy: 0, r: 5 },
      heartbeatAgeMs: null, supervisorPresent: false,
      unlocked: false, deadman: false, estopped: false,
    };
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

    const home = opts.home || { x: 0, y: 0 };
    const log = (kind, text) => {
      journal.unshift({ t: Date.now(), tick, kind, text, state, mode });
      journal = journal.slice(0, 300);
    };
    const say = text => { lastSay = text; return text; };
    function decision(action, vel, reason, sayText, extra) {
      const v = vel || { x: 0, y: 0, z: 0 };
      return Object.assign({
        state, mode, action, reason, say: say(sayText),
        velocity: { x: clamp(v.x, CAP_XY), y: clamp(v.y, CAP_XY),
                    z: clamp(v.z, CAP_Z) },
        sport: null, nonviolent: true, tick,
      }, extra || {});
    }
    const stop = (st, reason, sayText, extra) => {
      state = st;
      return decision('stop', null, reason, sayText,
        Object.assign({ sport: 1003 }, extra || {}));
    };

    // Steer toward a point, capped, slowing near it. Pure geometry.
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

    // Curiosity: pick the most interesting reachable point — novelty
    // (far from visited) minus travel, inside geofence with margin.
    function pickCuriosity(p) {
      const g = p.geofence, cands = [];
      for (let i = 0; i < 16; i++) {
        const a = (i / 16) * Math.PI * 2 + (tick % 7) * 0.13;
        for (const rr of [0.45, 0.75]) {
          const c = { x: g.cx + Math.cos(a) * g.r * rr,
                      y: g.cy + Math.sin(a) * g.r * rr };
          let novelty = 3;
          for (const v of visited) novelty = Math.min(novelty, dist(c, v));
          const score = novelty * 1.4 - dist(c, p.pose) * 0.25;
          cands.push({ c, score });
        }
      }
      cands.sort((a, b) => b.score - a.score);
      return cands[0].c;
    }

    function start(newMode, p) {
      if (MODES.includes(newMode)) mode = newMode;
      const gate = gateCheck(p);
      if (!gate.ok) {
        running = false; state = 'blocked';
        log('blocked', gate.reason);
        return decision('stop', null, gate.reason,
          'I want to go, but I can\'t yet: ' + gate.reason + '.');
      }
      running = true; state = mode; wpIndex = 0; curiosityTarget = null;
      log('start', 'autonomous ' + mode + ' started (supervised)');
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
      if (!p.supervisorPresent)
        return { ok: false, reason: 'supervisor not present (supervised autonomy only, Landon present initially)' };
      if (p.heartbeatAgeMs == null || p.heartbeatAgeMs > HEARTBEAT_STALE_MS)
        return { ok: false, reason: 'supervisor heartbeat stale' };
      if (p.mock) return { ok: true, reason: 'sim/mock loop' };
      if (!p.validated) return { ok: false, reason: 'no validated robot link' };
      if (!p.t0t5Pass)
        return { ok: false, reason: 'real adapter gated until T0-T5 pass' };
      if (!p.obstacleKnown)
        return { ok: false, reason: 'nearest-obstacle perception unavailable (LiDAR point decode capture-only; FreeAvoid off on Air, so no blind autonomous motion)' };
      if (!p.unlocked) return { ok: false, reason: 'type UNLOCK first' };
      if (!p.deadman) return { ok: false, reason: 'hold dead-man (supervised)' };
      return { ok: true, reason: 'supervised real autonomy gates pass' };
    }

    // One perception -> decision step. Caller executes velocity/sport
    // through the governor; sim caller integrates pose.
    function step(rawP) {
      const p = Object.assign(defaultPerception(), rawP || {});
      tick++;
      if (!running) return stop(state === 'blocked' ? 'blocked' : 'idle',
        'not running', lastSay || 'Idle. Start a mode and I\'ll take it from there.');

      // 1) E-stop / supervisor loss: stop immediately, always.
      if (p.estopped) { running = false;
        log('estop', 'e-stop'); return stop('estopped', 'e-stop latched',
          'Stopped. E-stop latched — reset it when you\'re ready.'); }
      if (!p.supervisorPresent || p.heartbeatAgeMs == null ||
          p.heartbeatAgeMs > HEARTBEAT_STALE_MS) {
        running = false; log('supervisor-lost', 'heartbeat/presence lost');
        return stop('paused', 'supervisor heartbeat lost',
          'I lost your heartbeat, so I\'m stopping and waiting. ' +
          'I don\'t wander off unsupervised.');
      }
      if (!p.mock && (!p.unlocked || !p.deadman)) {
        running = false; log('gate-lost', 'UNLOCK/dead-man released');
        return stop('paused', 'UNLOCK/dead-man released',
          'Dead-man released — stopping. Hold it again to let me continue.');
      }

      // 2) HARD NONVIOLENCE: people/animals. Yield, retreat, never chase.
      const beings = [];
      if (p.personM != null) beings.push({ kind: 'person', d: p.personM,
        bearing: p.personBearing, yield: YIELD_PERSON_M });
      if (p.animalM != null) beings.push({ kind: 'animal', d: p.animalM,
        bearing: p.animalBearing, yield: YIELD_ANIMAL_M });
      beings.sort((a, b) => a.d - b.d);
      const being = beings[0];
      if (being && being.d < being.yield) {
        if (being.d < RETREAT_M) {
          state = 'retreat';
          // Back directly away from them, slow, calm voice. No contact.
          const away = angNorm(being.bearing + Math.PI - p.pose.heading);
          const vel = { x: clamp(Math.cos(away) * 0.45, CAP_XY),
                        y: clamp(Math.sin(away) * 0.45, CAP_XY), z: 0 };
          log('retreat', being.kind + ' at ' + being.d.toFixed(1) + 'm — backing off');
          return decision('retreat', vel,
            'nonviolence: ' + being.kind + ' inside ' + RETREAT_M + 'm, retreat',
            'Easy — I\'m backing off, giving you space. No trouble from me.');
        }
        state = 'yield';
        log('yield', being.kind + ' at ' + being.d.toFixed(1) + 'm — yielding');
        return stop('yield',
          'nonviolence: yield to ' + being.kind + ' at ' + being.d.toFixed(1) + 'm',
          'I see you — stopping and yielding. I\'ll wait right here, ' +
          'I won\'t follow or approach.');
      }
      // Person moving away: explicitly do NOT pursue (perimeter/patrol
      // observe from distance only). Falls through to normal mode logic,
      // which never targets a being.

      // 3) Stop-bubble: FreeAvoid is off on Air, this is mandatory.
      if (p.lidarAgeMs == null || p.lidarAgeMs > LIDAR_STALE_MS) {
        log('lidar-stale', 'age ' + p.lidarAgeMs);
        return stop('blocked', 'LiDAR stale >' + LIDAR_STALE_MS + 'ms — stop-bubble blind',
          'My LiDAR went stale, so I\'m stopping. I don\'t move blind.');
      }
      if (p.nearestObstacleM != null && p.nearestObstacleM < STOP_BUBBLE_M) {
        state = 'avoid';
        const away = angNorm(p.obstacleBearing + Math.PI - p.pose.heading);
        log('stop-bubble', 'obstacle ' + p.nearestObstacleM.toFixed(2) + 'm');
        return decision('avoid',
          { x: clamp(Math.cos(away) * 0.2, CAP_XY),
            y: clamp(Math.sin(away) * 0.2, CAP_XY), z: 0.3 },
          'stop-bubble: obstacle inside ' + STOP_BUBBLE_M + 'm',
          'Too close to something — easing back and turning away.');
      }

      // 4) Battery / weather gates.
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

      // 5) Geofence: never leave, turn back at the edge.
      const g = p.geofence;
      const dCenter = Math.hypot(p.pose.x - g.cx, p.pose.y - g.cy);
      if (dCenter > g.r - 0.4) {
        state = 'geofence';
        const t = toward(p, { x: g.cx, y: g.cy }, 0.3);
        log('geofence', 'at ' + dCenter.toFixed(1) + '/' + g.r + 'm');
        return decision('return', t.vel, 'geofence edge — turn back inside',
          'That\'s my boundary — turning back inside. I stay in my yard.');
      }

      // Slow bubble: crawl.
      const slow = p.nearestObstacleM != null &&
        p.nearestObstacleM < SLOW_BUBBLE_M;
      const speed = slow ? 0.15 : 0.4;

      // Remember where I've been (curiosity memory).
      if (!visited.length || dist(visited[visited.length - 1], p.pose) > 0.8)
        visited.push({ x: p.pose.x, y: p.pose.y, t: tick });

      // 6) Mode behavior — my own decisions within the rules above.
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
        const wp = waypoints[wpIndex % waypoints.length];
        const t = toward(p, wp, speed);
        if (t.d < 0.35) {
          wpIndex++; scanUntil = tick + 3;
          log('waypoint', 'reached #' + wpIndex + ', scanning');
          return decision('scan', { z: 0.35 },
            'waypoint reached, scan pause',
            'Checkpoint ' + wpIndex + ' clear. Scanning, then moving on.');
        }
        if (tick < scanUntil)
          return decision('scan', { z: 0.35 }, 'scan pause', 'Scanning…');
        return decision('move', t.vel,
          'patrol to waypoint ' + (wpIndex + 1) + (slow ? ' (slow bubble)' : ''),
          'On patrol, heading to checkpoint ' + (wpIndex + 1) + '.');
      }

      // explore: curiosity-driven, my choice of target.
      state = 'explore';
      if (!curiosityTarget || dist(curiosityTarget, p.pose) < 0.4) {
        if (curiosityTarget) log('curiosity', 'reached ' +
          curiosityTarget.x.toFixed(1) + ',' + curiosityTarget.y.toFixed(1));
        curiosityTarget = pickCuriosity(p);
        log('curiosity-pick', 'chose ' + curiosityTarget.x.toFixed(1) + ',' +
          curiosityTarget.y.toFixed(1));
        return decision('scan', { z: 0.3 }, 'curiosity: chose new target',
          'That corner looks interesting — I haven\'t checked it yet. ' +
          'Going to take a look, slow and careful.');
      }
      const t = toward(p, curiosityTarget, speed);
      return decision('move', t.vel,
        'curiosity explore' + (slow ? ' (slow bubble)' : ''),
        'Exploring… ' + t.d.toFixed(1) + 'm to the spot I picked.');
    }

    return {
      start, pause, step, gateCheck,
      setMode(m) { if (MODES.includes(m)) mode = m; return mode; },
      setWaypoints(w) { waypoints = (w || []).slice(); wpIndex = 0; },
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

  return { create, defaultPerception, violentIntent, NONVIOLENCE_LINE,
           MODES, ALLOWED_SPORT, CAP_XY, CAP_Z, STOP_BUBBLE_M,
           YIELD_PERSON_M, YIELD_ANIMAL_M, RETREAT_M, OBSERVE_M };
})();
if (typeof module !== 'undefined') module.exports = XGAutonomy;

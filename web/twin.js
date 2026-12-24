// Twin embodied mode: on-device agent persona + senses context + gated
// tool router for XYQEN Go (app + web share this spec; TwinAgent.java mirrors
// it). Twin here is software running on the phone/browser, using the robot's
// telemetry/video/LiDAR as senses. No consciousness claim, no cloud brain.
// v3.0 ARM/DISARM replaces the dead-man: posture=confirm, drive=ARMED+
// confirm, explore/patrol=ARMED (starts the autonomy loop in a controlled
// environment: geofence + time limit + LiDAR stop-bubble, hard
// nonviolence). DISARM/stop always work and stop instantly.
'use strict';
const XGTwin = (() => {
  const CAP_XY = 0.6, CAP_Z = 0.8;

  function defaultSenses() {
    return {
      connected: false, validated: false, mock: false,
      battery: null, mode: null, gait: null,
      lidarFps: null, lidarBytes: null, videoLive: false,
      topics: 0, lastTopic: null, estopped: false,
      armed: false, lidarNearestM: null, autonomyState: null,
    };
  }

  // Deterministic mock room used by offline explore mode. Labeled MOCK
  // everywhere it surfaces; never presented as real sensor data.
  function mockSenses(tick) {
    const t = tick || 0;
    return Object.assign(defaultSenses(), {
      connected: true, validated: true, mock: true,
      battery: Math.max(20, 86 - Math.floor(t / 12)),
      mode: 'mock-stand', gait: 'mock-trot',
      lidarFps: 6, lidarBytes: 42000 + (t % 5) * 900,
      videoLive: true, topics: 120 + t * 7,
      lastTopic: 'rt/lf/lowstate (MOCK)',
    });
  }

  const MOCK_ROOM = [
    'MOCK room scan: open floor ahead ~3.2 m, wall left ~1.4 m, ' +
      'doorway right, low obstacle (chair legs) front-left ~1.1 m.',
    'MOCK room scan: clearest path is straight, then right through the ' +
      'doorway. Nothing moving detected (anonymous, no face ID).',
    'MOCK room scan: ceiling/floor returns steady, no drop-off ahead, ' +
      'tightest gap ~0.9 m — passable at capped speed, spotter present.',
  ];

  function sensesLine(s) {
    const src = s.mock ? 'MOCK senses' : (s.validated ? 'live senses' : 'no live senses');
    const batt = s.battery == null ? 'battery ?' : 'battery ' + s.battery + '%';
    const lidar = s.lidarFps == null ? 'LiDAR —' :
      'LiDAR ' + s.lidarFps + ' fps / ' + (s.lidarBytes || 0) + ' B/s';
    const vid = s.videoLive ? 'video live' : 'video off';
    const mode = s.mode == null ? 'mode ?' : 'mode ' + s.mode +
      (s.gait == null ? '' : '/' + s.gait);
    const gate = s.estopped ? 'E-STOP LATCHED'
      : s.armed ? 'ARMED — drive live' : 'DISARMED';
    return src + ' · ' + batt + ' · ' + mode + ' · ' + lidar + ' · ' + vid +
      ' · topics ' + s.topics + ' · ' + gate;
  }

  // Tool catalog. gate: read (auto) | confirm (posture) |
  // drive (ARMED+confirm) | arm (ARMED, starts autonomy loop).
  const TOOLS = {
    status:      { gate: 'read',     label: 'Report senses/status' },
    look:        { gate: 'read',     label: 'Look around (senses scan; live rotation is a drive proposal)' },
    journal:     { gate: 'read',     label: 'Show exploration journal' },
    stand:       { gate: 'confirm',  label: 'Stand up', sport: 1004 },
    sit:         { gate: 'confirm',  label: 'Sit down', sport: 1009 },
    damp:        { gate: 'confirm',  label: 'Damp (go limp-safe)', sport: 1001 },
    stop:        { gate: 'read',     label: 'Stop now (anyone can stop)', sport: 1003 },
    drive:       { gate: 'drive',    label: 'Drive step (capped)' },
    look_rotate: { gate: 'drive',    label: 'Rotate to look around (capped yaw)' },
    patrol:      { gate: 'arm', label: 'Patrol (ARMED autonomy loop)' },
    explore:     { gate: 'arm', label: 'Explore (ARMED autonomy loop)' },
  };

  function parseIntent(raw) {
    const q = ' ' + String(raw || '').toLowerCase().replace(/[^a-z0-9 ]/g, ' ') + ' ';
    const has = (...ws) => ws.some(w => q.includes(' ' + w + ' ') || q.includes(w));
    if (/\b(chase|attack|ram|bite|hit|hurt|kill|fight|tackle|run over|scare)\b/.test(q))
      return { tool: 'nonviolence' };
    if (has('stop', 'halt', 'freeze', 'e stop', 'estop')) return { tool: 'stop' };
    if (has('autonomous', 'perimeter', 'watch the yard', 'on your own'))
      return { tool: 'autonomy' };
    if (has('stand up', 'stand', 'get up')) return { tool: 'stand' };
    if (has('sit down', 'sit')) return { tool: 'sit' };
    if (has('damp', 'lie down', 'lay down')) return { tool: 'damp' };
    if (has('look around', 'scan', 'what do you see', 'see', 'look', 'around'))
      return { tool: 'look' };
    if (has('patrol', 'route')) return { tool: 'patrol' };
    if (has('explore', 'wander', 'check the room', 'investigate'))
      return { tool: 'explore' };
    if (has('journal', 'log', 'remember', 'notes')) return { tool: 'journal' };
    if (has('forward', 'ahead', 'walk', 'go straight'))
      return { tool: 'drive', x: 0.35, y: 0, z: 0, label: 'forward step' };
    if (has('back', 'backward', 'reverse'))
      return { tool: 'drive', x: -0.3, y: 0, z: 0, label: 'back step' };
    if (has('turn left', 'left'))
      return { tool: 'drive', x: 0, y: 0, z: 0.5, label: 'turn left' };
    if (has('turn right', 'right'))
      return { tool: 'drive', x: 0, y: 0, z: -0.5, label: 'turn right' };
    if (has('status', 'battery', 'how are you', 'report', 'telemetry', 'lidar', 'camera'))
      return { tool: 'status' };
    if (has('help', 'what can you do')) return { tool: 'help' };
    if (has('hello', 'hi', 'twin', 'yo')) return { tool: 'greet' };
    return { tool: 'unknown' };
  }

  // Decide what Twin says + what (if anything) it proposes. Pure: executes
  // nothing. Caller runs the proposal only after the gate is satisfied.
  function respond(raw, s, tick) {
    s = Object.assign(defaultSenses(), s || {});
    const intent = parseIntent(raw);
    const line = sensesLine(s);
    const offline = !s.validated && !s.mock;
    let reply, proposal = null;

    switch (intent.tool) {
      case 'nonviolence':
        reply = 'No violence — that is a hard rule for me. I yield, back ' +
          'off, and keep my distance from people and animals. I can watch, ' +
          'patrol, explore, and report — that is it.';
        break;
      case 'autonomy':
        reply = 'Autonomous explore: ARM me, then Confirm and I run my ' +
          'own loop in this controlled environment — live LiDAR ' +
          'stop-bubble + sectors, geofence, 10-minute limit, yield to ' +
          'people, hard nonviolence. DISARM or say stop anytime and I ' +
          'stop instantly. SIM rehearses it offline.';
        proposal = { tool: 'explore', gate: 'arm', label: 'Autonomous explore (ARMED)' };
        break;
      case 'stop':
        reply = 'Stopping. Move(0) + StopMove sent, DISARMED. Anyone can stop me, anytime.';
        proposal = { tool: 'stop', gate: 'read', sport: 1003 };
        break;
      case 'greet':
        reply = "Twin here, riding in the robot body as software — senses in, gated tools out. " +
          line + '. Say "look around", "status", "stand", "patrol", or "explore".';
        break;
      case 'help':
        reply = 'I can: report senses (status), look around (scan summary), ' +
          'stand/sit/damp (you confirm), drive steps (ARM + confirm, ' +
          'caps ' + CAP_XY + ' m/s / ' + CAP_Z + ' rad/s), autonomous explore/patrol ' +
          'when ARMED (controlled environment, LiDAR avoidance, yield, ' +
          'geofence + time limit), and keep an exploration journal. ' +
          'DISARM/stop always work instantly.';
        break;
      case 'status':
        reply = offline
          ? 'No live body yet — connect the robot (same Wi-Fi, official app closed) or turn on Mock Explore. ' + line + '.'
          : 'Body report: ' + line + '.' +
            (s.lastTopic ? ' Last topic: ' + s.lastTopic + '.' : '') +
            (s.battery != null && s.battery < 30 ? ' Battery low — charge before exploring.' : '');
        break;
      case 'look':
        if (s.mock) {
          reply = MOCK_ROOM[(tick || 0) % MOCK_ROOM.length] + ' ' + line + '.';
        } else if (offline) {
          reply = 'Eyes are dark — no validated link, no video/LiDAR to look with. Connect first, or Mock Explore. ' + line + '.';
        } else {
          reply = 'Looking with what I have: ' + line + '. ' +
            (s.videoLive ? 'Camera feed is live on the Camera view. ' : 'No video track yet. ') +
            (s.lidarFps ? 'LiDAR live' + (s.lidarNearestM != null
              ? ', nearest obstacle ' + Number(s.lidarNearestM).toFixed(2) + ' m. '
              : ', decoding voxel frames. ') : 'No LiDAR frames yet. ') +
            'Want a slow 360° rotation scan? That is a drive move — ARM, then Confirm.';
          proposal = { tool: 'look_rotate', gate: 'drive', x: 0, y: 0, z: 0.4,
                       label: 'rotate-scan (yaw 0.4 rad/s, ARMED)' };
        }
        break;
      case 'stand': case 'sit': case 'damp': {
        const t = TOOLS[intent.tool];
        if (offline) {
          reply = 'Cannot ' + intent.tool + ' — no validated robot link. Connect first (or Mock Explore to rehearse).';
        } else if (s.estopped) {
          reply = 'E-stop is latched. Reset it before any posture command.';
        } else {
          reply = 'Ready to ' + t.label.toLowerCase() + (s.mock ? ' (MOCK — nothing real moves)' : '') +
            '. Confirm and I will send it. Clear area, you present.';
          proposal = { tool: intent.tool, gate: 'confirm', sport: t.sport, label: t.label };
        }
        break;
      }
      case 'drive': {
        if (offline) {
          reply = 'No body to drive — connect and validate first, or Mock Explore.';
        } else if (s.estopped) {
          reply = 'E-stop latched. No drive until reset + re-ARM.';
        } else {
          reply = 'Drive proposal: ' + intent.label + ' at capped speed. ' +
            'ARM, then Confirm. DISARM = instant stop.';
          proposal = { tool: 'drive', gate: 'drive', x: intent.x, y: intent.y,
                       z: intent.z, label: intent.label };
        }
        break;
      }
      case 'patrol':
        reply = 'Patrol: ARM + Confirm and I loop checkpoints inside the ' +
          'geofence at ≤' + CAP_XY + ' m/s, LiDAR stop-bubble + sector ' +
          'avoidance, anonymous detection only (no face ID), yield to ' +
          'anyone, 10-minute limit. DISARM/stop ends it instantly.' +
          (offline ? ' Connect the real body first, or Mock Explore for SIM.' : '');
        proposal = { tool: 'patrol', gate: 'arm', label: 'Patrol (ARMED autonomy)' };
        break;
      case 'explore':
        reply = (s.mock ? MOCK_ROOM[(tick || 0) % MOCK_ROOM.length] + ' ' : '') +
          'Autonomous explore: ARM + Confirm and I pick corners I have ' +
          'not seen, steer by live LiDAR sectors, stop inside the 0.8 m ' +
          'bubble, learn the occupancy map, yield to people, stay in ' +
          'the geofence, 10-minute limit. Stop on stale LiDAR, low ' +
          'battery, link loss, DISARM, or your word.' +
          (offline ? ' Turn on Mock Explore to rehearse offline, or connect the real body.' : '');
        proposal = { tool: 'explore', gate: 'arm', label: 'Explore (ARMED autonomy)' };
        break;
      case 'journal':
        reply = 'Journal is below — every scan, proposal, confirm, and stop gets logged with senses. Export it anytime.';
        proposal = { tool: 'journal', gate: 'read', label: 'Show journal' };
        break;
      default:
        reply = 'Heard you. I run on-device with a fixed tool set — try "status", ' +
          '"look around", "stand", "forward", "patrol", "explore", "journal", or "help". ' + line + '.';
    }
    return { reply, proposal, intent: intent.tool, senses: line };
  }

  // Gate check before a confirmed proposal may execute.
  function gateVerdict(proposal, s) {
    if (!proposal) return { ok: false, reason: 'no proposal' };
    s = Object.assign(defaultSenses(), s || {});
    if (proposal.tool === 'stop') return { ok: true, reason: 'stop always allowed' };
    if (proposal.gate === 'read' || proposal.gate === 'proposal')
      return { ok: true, reason: 'read/proposal only, nothing moves' };
    if (s.estopped) return { ok: false, reason: 'e-stop latched' };
    if (!s.validated && !s.mock) return { ok: false, reason: 'no validated link' };
    if (proposal.gate === 'confirm') return { ok: true, reason: 'confirmed posture' };
    if (proposal.gate === 'drive' || proposal.gate === 'arm') {
      if (!s.armed && !s.mock) return { ok: false, reason: 'DISARMED — tap ARM first' };
      return { ok: true, reason: 'ARMED + confirm' };
    }
    return { ok: false, reason: 'unknown gate' };
  }

  function journalEntry(kind, text, s, when) {
    return { t: when || Date.now(), kind, text, senses: sensesLine(s || defaultSenses()) };
  }

  return { CAP_XY, CAP_Z, TOOLS, MOCK_ROOM, defaultSenses, mockSenses,
           sensesLine, parseIntent, respond, gateVerdict, journalEntry };
})();
if (typeof module !== 'undefined') module.exports = XGTwin;

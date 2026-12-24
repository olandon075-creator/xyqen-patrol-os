// XYQEN Go perception: LiDAR point cloud, owner-only face match, objects.
//
// HONESTY RULES (do not weaken):
// - No fake points. The cloud only ever contains points handed to
//   addPoints()/decoded from a real voxel frame, or SIM points from
//   simRoomPoints() which are labeled SIM everywhere they surface.
// - Face matching is OWNER-CONSENTED ONLY and EXPERIMENTAL. There is
//   exactly one enrolled template (the owner, enrolled with an explicit
//   consent flag), held in memory only. There is NO stranger database
//   and NO identification of non-enrolled people: everyone who does not
//   match the owner is "unknown person", full stop. The feature vector
//   is a normalized grayscale patch, NOT a real face-recognition
//   embedding: expect false accepts/rejects with lighting, angle, and
//   expression changes. Never use it as a security/access control.
// - Object labels only come from a real loaded COCO-SSD model. Without
//   it, status is "model not loaded" and motion blobs are labeled
//   "unknown object" — heuristics never invent a class name.
//
// LiDAR format (v3.1 binary framing — the real dog sends BINARY data-
// channel frames, ~8 fps / ~100 KB/s measured Dec 23 2026, NOT JSON):
//   [uint16-LE headerLen][2 reserved][JSON header][payload]
// Header is the usual {type,topic,data:{origin,resolution,src_size,...}}
// envelope; payload is the LZ4 voxel block below. Air onboard-SLAM
// variant: header data carries xmin/ymin/zmin (no src_size) and payload
// is packed uint16-LE XYZ millimetres offset by those mins.
// topic rt/utlidar/voxel_map_compressed; header data carries origin
// (3-vector), resolution (default 0.05 m), src_size. Payload is an LZ4
// block decompressing to src_size bytes: a bit-packed occupancy grid,
// MSB-first per byte. Byte idx: z = idx // 0x800, y = (idx % 0x800) //
// 0x10, x_base = (idx % 0x10) * 8, bit position adds 0..7 to x.
// Point = (x,y,z) * resolution + origin. Each z-slice is 128x128
// voxels (6.4 m x 6.4 m at 0.05 m). Frame/origin semantics (robot-
// centred vs world) are UNKNOWN until measured on hardware.
'use strict';
const XGPerception = (() => {
  const MAX_SRC_SIZE = 4 * 1024 * 1024; // sanity cap on decompressed grid
  const MAX_POINTS = 500000;

  // ---------- LZ4 block decompression (pure, no deps) ----------
  // Standard LZ4 block format (not the .lz4 frame format). Throws on
  // malformed input instead of returning partial garbage.
  function lz4DecompressBlock(input, expectedSize) {
    const src = input instanceof Uint8Array ? input : new Uint8Array(input);
    if (!Number.isInteger(expectedSize) || expectedSize < 0 || expectedSize > MAX_SRC_SIZE)
      throw new Error('lz4: bad expectedSize ' + expectedSize);
    const out = new Uint8Array(expectedSize);
    let ip = 0, op = 0;
    while (ip < src.length) {
      const token = src[ip++];
      let litLen = token >> 4;
      if (litLen === 15) {
        let b;
        do { if (ip >= src.length) throw new Error('lz4: truncated literal length');
             b = src[ip++]; litLen += b; } while (b === 255);
      }
      if (ip + litLen > src.length) throw new Error('lz4: literal overruns input');
      if (op + litLen > expectedSize) throw new Error('lz4: output overruns expectedSize');
      out.set(src.subarray(ip, ip + litLen), op);
      ip += litLen; op += litLen;
      if (ip >= src.length) break; // last sequence: literals only
      if (ip + 2 > src.length) throw new Error('lz4: truncated offset');
      const offset = src[ip] | (src[ip + 1] << 8); ip += 2;
      if (offset === 0 || offset > op) throw new Error('lz4: bad offset ' + offset);
      let matchLen = token & 0x0f;
      if (matchLen === 15) {
        let b;
        do { if (ip >= src.length) throw new Error('lz4: truncated match length');
             b = src[ip++]; matchLen += b; } while (b === 255);
      }
      matchLen += 4;
      if (op + matchLen > expectedSize) throw new Error('lz4: match overruns expectedSize');
      for (let i = 0; i < matchLen; i++) { out[op] = out[op - offset]; op++; }
    }
    if (op !== expectedSize)
      throw new Error('lz4: decoded ' + op + ' bytes, expected ' + expectedSize);
    return out;
  }

  // ---------- Unitree voxel grid ----------
  function decodeVoxelGrid(bytes, opts) {
    const o = opts || {};
    const origin = o.origin || [0, 0, 0];
    const res = o.resolution > 0 ? o.resolution : 0.05;
    const grid = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    let count = 0;
    for (let i = 0; i < grid.length; i++) { let b = grid[i]; while (b) { b &= b - 1; count++; } }
    if (count > MAX_POINTS) throw new Error('voxel grid: ' + count + ' points exceeds cap');
    const pts = new Float32Array(count * 3);
    let p = 0;
    for (let idx = 0; idx < grid.length; idx++) {
      const byte = grid[idx];
      if (!byte) continue;
      const z = Math.floor(idx / 0x800);
      const y = Math.floor((idx % 0x800) / 0x10);
      const xBase = (idx % 0x10) * 8;
      for (let bit = 0; bit < 8; bit++) {
        if (!(byte & (0x80 >> bit))) continue; // MSB-first
        pts[p++] = (xBase + bit) * res + origin[0];
        pts[p++] = y * res + origin[1];
        pts[p++] = z * res + origin[2];
      }
    }
    return pts;
  }

  function toBytes(payload) {
    if (payload instanceof Uint8Array) return payload;
    if (payload instanceof ArrayBuffer) return new Uint8Array(payload);
    if (Array.isArray(payload)) return Uint8Array.from(payload);
    if (typeof payload === 'string') { // base64
      if (typeof atob === 'function') {
        const bin = atob(payload); const u = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
        return u;
      }
      return new Uint8Array(Buffer.from(payload, 'base64'));
    }
    throw new Error('voxel frame: unsupported payload type');
  }

  // Accepts {data:{origin,resolution,src_size,data|payload}} or the flat
  // header object itself. Payload: Uint8Array/ArrayBuffer/number[]/base64.
  // If payload length == src_size it is treated as an already-decompressed
  // grid (rt/utlidar/voxel_map variant); otherwise an LZ4 block.
  function parseVoxelMapCompressed(frame) {
    if (!frame || typeof frame !== 'object') throw new Error('voxel frame: not an object');
    const h = frame.data && typeof frame.data === 'object' &&
      (frame.data.src_size !== undefined || frame.data.origin !== undefined)
      ? frame.data : frame;
    const payload = h.data !== undefined ? h.data : h.payload;
    if (payload === undefined) throw new Error('voxel frame: no payload (data/payload)');
    const bytes = toBytes(payload);
    const srcSize = h.src_size !== undefined ? h.src_size : h.srcSize;
    let grid;
    if (srcSize === undefined) grid = bytes; // caller gave raw grid
    else if (bytes.length === srcSize) grid = bytes;
    else grid = lz4DecompressBlock(bytes, srcSize); // LZ4 block; may exceed
    // src_size when data is incompressible (literal-heavy), still valid.
    const origin = Array.isArray(h.origin) && h.origin.length >= 3
      ? [Number(h.origin[0]) || 0, Number(h.origin[1]) || 0, Number(h.origin[2]) || 0]
      : [0, 0, 0];
    const resolution = h.resolution > 0 ? h.resolution : 0.05;
    return { points: decodeVoxelGrid(grid, { origin, resolution }),
             origin, resolution, srcSize: grid.length, sim: false,
             label: 'LiDAR voxel frame (rt/utlidar/voxel_map_compressed, untested on Air)' };
  }

  // ---------- Binary LiDAR frame (real dog framing, v3.1) ----------
  // [uint16-LE headerLen][2 reserved][JSON header][payload bytes]
  // Stock: header data has src_size -> LZ4 voxel grid (above).
  // Air SLAM: header data has xmin/ymin/zmin -> uint16-LE XYZ mm.
  function parseBinaryLidarFrame(bytes) {
    const b = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    if (b.length < 5) throw new Error('binary lidar: frame too short (' + b.length + ' B)');
    if (b[0] === 0x7b) { // plain JSON voxel message, no binary framing
      const m = JSON.parse(new TextDecoder().decode(b));
      const r = parseVoxelMapCompressed(m);
      r.topic = m.topic || null; r.header = m;
      return r;
    }
    const headerLen = b[0] | (b[1] << 8); // uint16 little-endian
    if (headerLen <= 0 || 4 + headerLen > b.length)
      throw new Error('binary lidar: bad header length ' + headerLen +
        ' for ' + b.length + ' B frame (first bytes ' +
        Array.from(b.subarray(0, 8)).map(x => x.toString(16).padStart(2, '0')).join(' ') + ')');
    let header;
    try { header = JSON.parse(new TextDecoder().decode(b.subarray(4, 4 + headerLen))); }
    catch (e) { throw new Error('binary lidar: header JSON unparseable: ' + e.message); }
    const payload = b.subarray(4 + headerLen);
    const d = (header.data && typeof header.data === 'object') ? header.data : header;
    if (d.src_size !== undefined || d.srcSize !== undefined) {
      const r = parseVoxelMapCompressed(Object.assign({}, d, { data: payload }));
      r.topic = header.topic || null; r.header = header;
      r.label = 'LIVE LiDAR binary voxel frame (' + (header.topic || 'voxel_map_compressed') + ')';
      return r;
    }
    if (d.xmin !== undefined || d.ymin !== undefined || d.zmin !== undefined) {
      const mins = [Number(d.xmin) || 0, Number(d.ymin) || 0, Number(d.zmin) || 0];
      const n = Math.floor(payload.length / 6);
      if (n > MAX_POINTS) throw new Error('binary lidar: SLAM points exceed cap');
      const pts = new Float32Array(n * 3);
      const dv = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
      for (let i = 0; i < n; i++)
        for (let a = 0; a < 3; a++)
          pts[i * 3 + a] = mins[a] + dv.getUint16(i * 6 + a * 2, true) / 1000;
      return { points: pts, origin: mins, resolution: 0.001, srcSize: payload.length,
               sim: false, topic: header.topic || null, header,
               label: 'LIVE LiDAR binary SLAM frame (uint16 mm, map frame)' };
    }
    throw new Error('binary lidar: header has neither src_size nor xmin/ymin/zmin; keys=' +
      Object.keys(d).join(',') + ' topic=' + (header.topic || '?'));
  }

  // ---------- Point cloud accumulator ----------
  class PointCloud {
    constructor(opts) {
      const o = opts || {};
      this.maxPoints = o.maxPoints > 0 ? o.maxPoints : MAX_POINTS;
      this._pts = new Float32Array(0);
      this.sim = false;          // true once any SIM points are in
      this.frames = 0;
      this.lastFrameMs = null;
    }
    get count() { return this._pts.length / 3; }
    get points() { return this._pts.slice(); } // copy; xyz interleaved, metres
    get label() {
      if (this.count === 0) return 'no LiDAR points';
      return this.sim ? 'SIM points — synthetic, not LiDAR' : 'LiDAR points';
    }
    clear() { this._pts = new Float32Array(0); this.sim = false; this.frames = 0; this.lastFrameMs = null; }
    // xyz: Float32Array or number[], length multiple of 3. Non-finite
    // triples are dropped, never repaired into invented points.
    addPoints(xyz, opts) {
      const o = opts || {};
      if (!xyz || xyz.length % 3 !== 0) throw new Error('addPoints: length must be multiple of 3');
      const clean = [];
      for (let i = 0; i < xyz.length; i += 3) {
        const x = xyz[i], y = xyz[i + 1], z = xyz[i + 2];
        if (Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(z)) clean.push(x, y, z);
      }
      const base = o.replace ? new Float32Array(0) : this._pts;
      let merged = new Float32Array(base.length + clean.length);
      merged.set(base); merged.set(clean, base.length);
      if (merged.length / 3 > this.maxPoints)
        merged = merged.slice(merged.length - this.maxPoints * 3); // keep newest
      this._pts = merged;
      if (o.replace) this.sim = !!o.sim; else if (o.sim) this.sim = true;
      this.frames++;
      this.lastFrameMs = o.nowMs !== undefined ? o.nowMs : Date.now();
      return clean.length / 3;
    }
    // One centroid per voxel cell of edge `size` metres.
    voxelDownsample(size) {
      if (!(size > 0)) throw new Error('voxelDownsample: size must be > 0');
      const cells = new Map();
      for (let i = 0; i < this._pts.length; i += 3) {
        const x = this._pts[i], y = this._pts[i + 1], z = this._pts[i + 2];
        const k = Math.floor(x / size) + ',' + Math.floor(y / size) + ',' + Math.floor(z / size);
        let c = cells.get(k);
        if (!c) { c = [0, 0, 0, 0]; cells.set(k, c); }
        c[0] += x; c[1] += y; c[2] += z; c[3]++;
      }
      const out = new Float32Array(cells.size * 3);
      let p = 0;
      for (const c of cells.values()) { out[p++] = c[0] / c[3]; out[p++] = c[1] / c[3]; out[p++] = c[2] / c[3]; }
      return out;
    }
    // Nearest obstacle = nearest point outside ignoreRadius (robot's own
    // body/ground returns) within the z band, measured from `origin`
    // (default robot at 0,0,0; x fwd, y left). Bearing: degrees, 0 = ahead,
    // positive = left. Empty cloud -> nearest null, never "all clear".
    stats(opts) {
      const o = opts || {};
      const org = o.origin || [0, 0, 0];
      const minZ = o.minZ !== undefined ? o.minZ : -Infinity;
      const maxZ = o.maxZ !== undefined ? o.maxZ : Infinity;
      const ignoreR = o.ignoreRadius !== undefined ? o.ignoreRadius : 0.25;
      let bounds = null, nearest = null;
      for (let i = 0; i < this._pts.length; i += 3) {
        const x = this._pts[i], y = this._pts[i + 1], z = this._pts[i + 2];
        if (!bounds) bounds = { min: [x, y, z], max: [x, y, z] };
        else for (let a = 0; a < 3; a++) {
          const v = [x, y, z][a];
          if (v < bounds.min[a]) bounds.min[a] = v;
          if (v > bounds.max[a]) bounds.max[a] = v;
        }
        if (z < minZ || z > maxZ) continue;
        const dx = x - org[0], dy = y - org[1];
        const d = Math.hypot(dx, dy);
        if (d < ignoreR) continue;
        if (!nearest || d < nearest.distance)
          nearest = { distance: d, bearingDeg: Math.atan2(dy, dx) * 180 / Math.PI,
                      point: [x, y, z] };
      }
      return { count: this.count, bounds, nearest, sim: this.sim,
               label: this.label, frames: this.frames, lastFrameMs: this.lastFrameMs };
    }
    // Nearest range per angular sector, robot frame (x fwd, y left).
    // Sector 0 centered ahead, increasing counter-clockwise (left) —
    // same convention autonomy.js consumes. null = unknown, not clear.
    sectors(opts) {
      const o = opts || {};
      const n = o.n >= 4 ? o.n : 16;
      const minZ = o.minZ !== undefined ? o.minZ : 0.1;
      const maxZ = o.maxZ !== undefined ? o.maxZ : 1.5;
      const ignoreR = o.ignoreRadius !== undefined ? o.ignoreRadius : 0.25;
      const out = new Array(n).fill(null);
      for (let i = 0; i < this._pts.length; i += 3) {
        const x = this._pts[i], y = this._pts[i + 1], z = this._pts[i + 2];
        if (z < minZ || z > maxZ) continue;
        const d = Math.hypot(x, y);
        if (d < ignoreR) continue;
        let idx = Math.round(Math.atan2(y, x) / (2 * Math.PI / n));
        idx = ((idx % n) + n) % n;
        if (out[idx] === null || d < out[idx]) out[idx] = d;
      }
      return out;
    }
    // Orbit projection to 2D: yaw/pitch radians, returns screen points
    // with depth (larger = farther) and shade 0..1 (near = bright).
    project(opts) {
      const o = opts || {};
      const yaw = o.yaw || 0, pitch = o.pitch !== undefined ? o.pitch : 0.6;
      const scale = o.scale || 60, cx = o.cx || 0, cy = o.cy || 0;
      const cyaw = Math.cos(yaw), syaw = Math.sin(yaw);
      const cp = Math.cos(pitch), sp = Math.sin(pitch);
      const out = [];
      let dMin = Infinity, dMax = -Infinity;
      const raw = [];
      for (let i = 0; i < this._pts.length; i += 3) {
        const x = this._pts[i], y = this._pts[i + 1], z = this._pts[i + 2];
        const rx = x * cyaw - y * syaw, ry = x * syaw + y * cyaw;
        const depth = rx * cp + z * sp;         // into screen
        const up = -rx * sp + z * cp;
        raw.push([cx - ry * scale, cy - up * scale, depth]);
        if (depth < dMin) dMin = depth;
        if (depth > dMax) dMax = depth;
      }
      const span = (dMax - dMin) || 1;
      for (const r of raw)
        out.push({ x: r[0], y: r[1], depth: r[2],
                   shade: 1 - (r[2] - dMin) / span,
                   size: 1 + 2 * (1 - (r[2] - dMin) / span) });
      return out;
    }
    // Canvas 2D render, far-to-near so near points paint on top.
    draw(ctx, w, h, opts) {
      const o = opts || {};
      ctx.clearRect(0, 0, w, h);
      if (this.count === 0) {
        ctx.fillStyle = '#888'; ctx.font = '14px sans-serif';
        ctx.fillText('no LiDAR points — nothing to draw', 12, 24);
        return 0;
      }
      const pts = this.project({ yaw: o.yaw, pitch: o.pitch,
        scale: o.scale || Math.min(w, h) / 9, cx: w / 2, cy: h / 2 });
      pts.sort((a, b) => b.depth - a.depth);
      for (const p of pts) {
        const v = Math.round(60 + 195 * p.shade);
        ctx.fillStyle = this.sim ? 'rgb(' + v + ',' + Math.round(v * 0.75) + ',40)'
                                 : 'rgb(40,' + v + ',' + Math.round(v * 0.9) + ')';
        ctx.fillRect(p.x - p.size / 2, p.y - p.size / 2, p.size, p.size);
      }
      ctx.fillStyle = '#ccc'; ctx.font = '12px sans-serif';
      ctx.fillText(this.label + ' · ' + this.count + ' pts', 8, 16);
      return pts.length;
    }
  // Camera-angle projection (v3.1): perspective like another camera.
  // mode 'chase' = behind/above the dog looking forward; 'pov' = dog's
  // own viewpoint. x fwd, y left, z up. Returns screen pts + depth.
  projectCamera(w, h, opts) {
    const o = opts || {};
    const mode = o.mode === 'pov' ? 'pov' : 'chase';
    const cam = mode === 'pov' ? [0, 0, 0.45] : [-1.7, 0, 1.15];
    const lookYaw = o.lookYaw || 0, lookPitch = o.lookPitch || 0;
    const fov = (o.fovDeg || 95) * Math.PI / 180;
    const focal = (w / 2) / Math.tan(fov / 2);
    const horizon = h * (mode === 'pov' ? 0.46 : 0.40) + lookPitch * focal;
    const out = [];
    const cy = Math.cos(-lookYaw), sy = Math.sin(-lookYaw);
    for (let i = 0; i < this._pts.length; i += 3) {
      const dx = this._pts[i] - cam[0], dy = this._pts[i + 1] - cam[1];
      const dz = this._pts[i + 2] - cam[2];
      const fwd = dx * cy - dy * sy, left = dx * sy + dy * cy;
      if (fwd < 0.12) continue; // behind camera / too close
      const sx = w / 2 - (left / fwd) * focal;
      const syPx = horizon - (dz / fwd) * focal;
      if (sx < -8 || sx > w + 8 || syPx < -8 || syPx > h + 8) continue;
      out.push({ x: sx, y: syPx, depth: fwd,
                 size: Math.max(1.2, Math.min(9, 7 / fwd)) });
    }
    return out;
  }
  // Depth-colored camera render: near = hot, far = cool. Far-to-near.
  drawCamera(ctx, w, h, opts) {
    const o = opts || {};
    const grad = ctx.createLinearGradient(0, 0, 0, h);
    grad.addColorStop(0, '#0a1622'); grad.addColorStop(0.45, '#05080c');
    grad.addColorStop(1, '#000000');
    ctx.fillStyle = grad; ctx.fillRect(0, 0, w, h);
    if (this.count === 0) {
      ctx.fillStyle = '#9fb3c8'; ctx.font = '15px sans-serif';
      ctx.fillText('LiDAR camera — waiting for live frames…', 14, 28);
      return 0;
    }
    const pts = this.projectCamera(w, h, o);
    pts.sort((a, b) => b.depth - a.depth);
    for (const p of pts) {
      const d = Math.min(1, p.depth / 7); // 0 near -> 1 far
      let r, g, b;
      if (this.sim) { r = 255; g = Math.round(190 - 120 * d); b = 40; }
      else if (d < 0.18) { r = 255; g = Math.round(70 + 500 * d); b = 60; }
      else if (d < 0.45) { r = Math.round(255 - 560 * (d - 0.18)); g = 230; b = 90; }
      else { r = 40; g = Math.round(230 - 160 * (d - 0.45)); b = 255; }
      ctx.fillStyle = 'rgb(' + r + ',' + g + ',' + b + ')';
      ctx.beginPath(); ctx.arc(p.x, p.y, p.size / 2, 0, 6.2832); ctx.fill();
    }
    // Crosshair + dog marker (chase) so it reads as a camera feed.
    ctx.strokeStyle = 'rgba(255,255,255,.35)'; ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(w / 2 - 14, h / 2); ctx.lineTo(w / 2 + 14, h / 2);
    ctx.moveTo(w / 2, h / 2 - 14); ctx.lineTo(w / 2, h / 2 + 14);
    ctx.stroke();
    if (o.mode !== 'pov') {
      ctx.fillStyle = '#34d399';
      ctx.beginPath(); ctx.arc(w / 2, h - 26, 7, 0, 6.2832); ctx.fill();
      ctx.fillRect(w / 2 - 1.5, h - 48, 3, 16);
    }
    ctx.fillStyle = '#fff'; ctx.font = 'bold 13px sans-serif';
    ctx.fillText((this.sim ? 'SIM LiDAR CAMERA' : '● LIVE LiDAR CAMERA') +
      ' · ' + (o.mode === 'pov' ? 'dog POV' : 'chase angle') +
      ' · ' + this.count + ' pts', 10, 20);
    return pts.length;
  }
  }

  // Deterministic synthetic room for UI/demo ONLY. Always labeled SIM.
  function simRoomPoints(opts) {
    const o = opts || {};
    const half = o.halfM || 3, step = o.stepM || 0.15;
    const pts = [];
    for (let x = -half; x <= half; x += step)
      for (let y = -half; y <= half; y += step) pts.push(x, y, 0); // floor
    for (let y = -half; y <= half; y += step)
      for (let z = 0; z <= 2.4; z += step) pts.push(half, y, z); // front wall
    for (let x = -half; x <= half; x += step)
      for (let z = 0; z <= 2.4; z += step) { pts.push(x, half, z); pts.push(x, -half, z); }
    for (let z = 0; z <= 1.2; z += step) // a box obstacle ahead-left
      for (let x = 1.2; x <= 1.8; x += step)
        for (let y = 0.4; y <= 1.0; y += step) pts.push(x, y, z);
    return { points: Float32Array.from(pts), sim: true,
             label: 'SIM — synthetic demo points, not LiDAR' };
  }

  // ---------- Owner-only face match (experimental) ----------
  // Feature vector: face box resampled to grid x grid grayscale,
  // zero-mean, unit-norm. Crude by design; see header honesty rules.
  function featureVectorFromGray(gray, w, h, box, grid) {
    const g = grid || 16;
    if (!gray || gray.length < w * h) throw new Error('featureVector: gray buffer too small');
    const bx = Math.max(0, Math.floor(box.x)), by = Math.max(0, Math.floor(box.y));
    const bw = Math.min(w - bx, Math.floor(box.width)), bh = Math.min(h - by, Math.floor(box.height));
    if (bw < 4 || bh < 4) throw new Error('featureVector: face box too small');
    const vec = new Float32Array(g * g);
    for (let gy = 0; gy < g; gy++)
      for (let gx = 0; gx < g; gx++) {
        // box-average the source cell
        const x0 = bx + Math.floor(gx * bw / g), x1 = Math.max(x0 + 1, bx + Math.floor((gx + 1) * bw / g));
        const y0 = by + Math.floor(gy * bh / g), y1 = Math.max(y0 + 1, by + Math.floor((gy + 1) * bh / g));
        let sum = 0, n = 0;
        for (let y = y0; y < y1 && y < by + bh; y++)
          for (let x = x0; x < x1 && x < bx + bw; x++) { sum += gray[y * w + x]; n++; }
        vec[gy * g + gx] = n ? sum / n : 0;
      }
    let mean = 0; for (const v of vec) mean += v; mean /= vec.length;
    let norm = 0;
    for (let i = 0; i < vec.length; i++) { vec[i] -= mean; norm += vec[i] * vec[i]; }
    norm = Math.sqrt(norm);
    if (norm < 1e-6) throw new Error('featureVector: blank/flat face box, cannot enroll or match');
    for (let i = 0; i < vec.length; i++) vec[i] /= norm;
    return vec;
  }
  function cosine(a, b) {
    if (!a || !b || a.length !== b.length) return 0;
    let dot = 0, na = 0, nb = 0;
    for (let i = 0; i < a.length; i++) { dot += a[i] * b[i]; na += a[i] * a[i]; nb += b[i] * b[i]; }
    if (na < 1e-12 || nb < 1e-12) return 0;
    return dot / Math.sqrt(na * nb);
  }

  const FACE_THRESHOLD = 0.80; // experimental; tune on-device, expect errors
  class OwnerFace {
    constructor() { this._template = null; }
    get isEnrolled() { return this._template !== null; }
    // Enrollment REQUIRES explicit consent: {consent:true}. The caller UI
    // must obtain that consent from the owner in person before calling.
    enroll(vector, opts) {
      if (!opts || opts.consent !== true)
        throw new Error('enroll refused: explicit owner consent flag required');
      if (!vector || vector.length < 16) throw new Error('enroll: bad feature vector');
      this._template = Float32Array.from(vector);
      return true;
    }
    deleteEnrollment() { this._template = null; }
    // Only two outcomes exist. Non-matching people are never identified.
    match(vector, threshold) {
      const t = threshold !== undefined ? threshold : FACE_THRESHOLD;
      if (!this._template)
        return { label: 'unknown person', isOwner: false, score: null,
                 note: 'no owner enrolled (experimental face match)' };
      const score = cosine(vector, this._template);
      const isOwner = score >= t;
      return { label: isOwner ? 'owner (experimental match)' : 'unknown person',
               isOwner, score, threshold: t,
               note: 'experimental grayscale match — not security-grade' };
    }
  }

  // Browser face detection via Shape Detection API where available
  // (Chrome/Android WebView behind flag or origin trial in some builds).
  // Returns {available:false,...} honestly when unsupported.
  async function detectFacesWeb(source) {
    const FD = typeof FaceDetector !== 'undefined' ? FaceDetector
      : (typeof window !== 'undefined' ? window.FaceDetector : undefined);
    if (!FD) return { available: false, faces: [],
      reason: 'FaceDetector API not available in this browser' };
    try {
      const detector = new FD({ fastMode: true, maxDetectedFaces: 8 });
      const found = await detector.detect(source);
      return { available: true,
        faces: found.map(f => ({ x: f.boundingBox.x, y: f.boundingBox.y,
          width: f.boundingBox.width, height: f.boundingBox.height })) };
    } catch (e) {
      return { available: false, faces: [], reason: 'FaceDetector failed: ' + e.message };
    }
  }
  // Browser-only: grayscale patch vector from a video/canvas/image + box.
  function faceVectorFromImage(source, box, grid) {
    if (typeof document === 'undefined')
      throw new Error('faceVectorFromImage: browser only');
    const w = source.videoWidth || source.naturalWidth || source.width;
    const h = source.videoHeight || source.naturalHeight || source.height;
    const c = document.createElement('canvas'); c.width = w; c.height = h;
    const ctx = c.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(source, 0, 0, w, h);
    const img = ctx.getImageData(0, 0, w, h).data;
    const gray = new Uint8Array(w * h);
    for (let i = 0, p = 0; i < gray.length; i++, p += 4)
      gray[i] = (img[p] * 0.299 + img[p + 1] * 0.587 + img[p + 2] * 0.114) | 0;
    return featureVectorFromGray(gray, w, h, box, grid);
  }

  // ---------- Object recognition (COCO-SSD, optional CDN model) ----------
  // Real labels only when the TFJS COCO-SSD model actually loads (needs
  // internet for scripts + weights). Offline/blocked -> status stays
  // "model not loaded" and detect() returns no detections, never guesses.
  const COCO_CDN = {
    tf: 'https://cdn.jsdelivr.net/npm/@tensorflow/tfjs@4.17.0/dist/tf.min.js',
    coco: 'https://cdn.jsdelivr.net/npm/@tensorflow-models/coco-ssd@2.2.3/dist/coco-ssd.min.js',
  };
  function loadScript(url) {
    return new Promise((resolve, reject) => {
      if (typeof document === 'undefined') return reject(new Error('no DOM'));
      const s = document.createElement('script');
      s.src = url; s.onload = resolve;
      s.onerror = () => reject(new Error('failed to load ' + url));
      document.head.appendChild(s);
    });
  }
  class ObjectRecognizer {
    constructor(opts) {
      const o = opts || {};
      this._loader = o.loader || null; // injectable for tests/offline bundle
      this._model = null;
      this.status = 'model not loaded';
    }
    get isLoaded() { return this._model !== null; }
    async load() {
      if (this._model) return this.status;
      try {
        if (this._loader) this._model = await this._loader();
        else {
          if (typeof cocoSsd === 'undefined') {
            if (typeof tf === 'undefined') await loadScript(COCO_CDN.tf);
            await loadScript(COCO_CDN.coco);
          }
          this._model = await cocoSsd.load({ base: 'lite_mobilenet_v2' });
        }
        this.status = 'COCO-SSD loaded (lite_mobilenet_v2)';
      } catch (e) {
        this._model = null;
        this.status = 'model not loaded (' + e.message + ')';
      }
      return this.status;
    }
    async detect(input, minScore) {
      if (!this._model)
        return { status: 'model not loaded', detections: [] };
      const preds = await this._model.detect(input);
      const floor = minScore !== undefined ? minScore : 0.5;
      return { status: this.status,
        detections: preds.filter(p => p.score >= floor).map(p => ({
          label: p.class, score: p.score,
          box: { x: p.bbox[0], y: p.bbox[1], width: p.bbox[2], height: p.bbox[3] } })) };
    }
  }

  // Motion/blob heuristic: changed-region boxes between two grayscale
  // frames. This is NOT recognition — every blob is "unknown object".
  function motionBlobs(prevGray, curGray, w, h, opts) {
    const o = opts || {};
    const threshold = o.threshold !== undefined ? o.threshold : 25;
    const minArea = o.minArea !== undefined ? o.minArea : 40;
    if (!prevGray || !curGray || prevGray.length < w * h || curGray.length < w * h)
      throw new Error('motionBlobs: gray buffers too small');
    const mask = new Uint8Array(w * h);
    for (let i = 0; i < w * h; i++)
      if (Math.abs(curGray[i] - prevGray[i]) > threshold) mask[i] = 1;
    const seen = new Uint8Array(w * h);
    const blobs = [];
    const stack = [];
    for (let start = 0; start < w * h; start++) {
      if (!mask[start] || seen[start]) continue;
      let minX = w, maxX = 0, minY = h, maxY = 0, area = 0;
      stack.length = 0; stack.push(start); seen[start] = 1;
      while (stack.length) {
        const i = stack.pop(), x = i % w, y = (i / w) | 0;
        area++;
        if (x < minX) minX = x; if (x > maxX) maxX = x;
        if (y < minY) minY = y; if (y > maxY) maxY = y;
        if (x > 0 && mask[i - 1] && !seen[i - 1]) { seen[i - 1] = 1; stack.push(i - 1); }
        if (x < w - 1 && mask[i + 1] && !seen[i + 1]) { seen[i + 1] = 1; stack.push(i + 1); }
        if (y > 0 && mask[i - w] && !seen[i - w]) { seen[i - w] = 1; stack.push(i - w); }
        if (y < h - 1 && mask[i + w] && !seen[i + w]) { seen[i + w] = 1; stack.push(i + w); }
      }
      if (area >= minArea)
        blobs.push({ label: 'unknown object', area,
          box: { x: minX, y: minY, width: maxX - minX + 1, height: maxY - minY + 1 } });
    }
    blobs.sort((a, b) => b.area - a.area);
    return blobs;
  }


  // ---------- Night vision filter (v3.0) ----------
  // Display filter on the normal camera feed (brightness/contrast/
  // green-phosphor IR style). No IR illuminator is controlled, so this
  // cannot see in total darkness. Mirror of Perception.java.
  const NIGHT_LUMA_THRESHOLD = 70; // mean luminance 0..255 below = dark
  function nightVision(mode, gain, luma) {
    let m = String(mode || 'off').trim().toLowerCase();
    if (m !== 'auto' && m !== 'on') m = 'off';
    const g = isFinite(Number(gain))
      ? Math.max(0.5, Math.min(3, Number(gain))) : 1.6;
    const active = m === 'on' ||
      (m === 'auto' && luma != null && Number(luma) < NIGHT_LUMA_THRESHOLD);
    if (!active) return { active: false, mode: m, filter: 'none', gain: g };
    return { active: true, mode: m, gain: g,
      filter: 'brightness(' + (1.15 * g).toFixed(2) +
        ') contrast(1.35) grayscale(1) sepia(1) hue-rotate(62deg) saturate(3.2)' };
  }
  function meanLuma(gray) {
    if (!gray || !gray.length) return NaN;
    let sum = 0;
    for (let i = 0; i < gray.length; i++)
      sum += Math.max(0, Math.min(255, gray[i]));
    return sum / gray.length;
  }

  return { PointCloud, lz4DecompressBlock, decodeVoxelGrid,
           parseVoxelMapCompressed, parseBinaryLidarFrame, simRoomPoints,
           featureVectorFromGray, cosine, OwnerFace, FACE_THRESHOLD,
           detectFacesWeb, faceVectorFromImage,
           ObjectRecognizer, COCO_CDN, motionBlobs,
           nightVision, meanLuma, NIGHT_LUMA_THRESHOLD };
})();
if (typeof module !== 'undefined') module.exports = XGPerception;

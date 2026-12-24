// Node tests for perception.js — pure logic only, no robot, no network.
const P = require('./perception.js');
let n = 0;
const ok = (c, m) => { n++; if (!c) throw new Error(m); };
const near = (a, b, e, m) => ok(Math.abs(a - b) <= (e || 1e-6), m + ' (' + a + ' vs ' + b + ')');
const throws = (fn, m) => { let t = false; try { fn(); } catch (e) { t = true; } ok(t, m); };

// --- LZ4 block: literal-only encoder + a back-reference sequence ---
function lz4LiteralBlock(data) {
  const out = [];
  let len = data.length;
  if (len < 15) out.push(len << 4);
  else { out.push(0xf0); let r = len - 15; while (r >= 255) { out.push(255); r -= 255; } out.push(r); }
  for (const b of data) out.push(b);
  return Uint8Array.from(out);
}
{
  const data = Uint8Array.from({ length: 300 }, (_, i) => i % 7);
  const dec = P.lz4DecompressBlock(lz4LiteralBlock(data), data.length);
  ok(dec.length === 300 && dec.every((v, i) => v === data[i]), 'lz4 literal roundtrip');
  // "abcd" literal + match offset 4 len 8 -> abcdabcdabcd
  const seq = Uint8Array.from([0x44, 97, 98, 99, 100, 4, 0]);
  const dec2 = P.lz4DecompressBlock(seq, 12);
  ok(String.fromCharCode(...dec2) === 'abcdabcdabcd', 'lz4 back-reference');
  throws(() => P.lz4DecompressBlock(seq, 11), 'lz4 size mismatch throws');
  throws(() => P.lz4DecompressBlock(Uint8Array.from([0x40, 1, 2]), 4), 'lz4 truncated throws');
  throws(() => P.lz4DecompressBlock(Uint8Array.from([0x44, 1, 2, 3, 4, 9, 0]), 12), 'lz4 bad offset throws');
}

// --- Voxel grid decode: MSB-first, x/y/z decomposition ---
{
  // byte0 bit7 -> (0,0,0); byte0 bit0 -> x=7; byte 0x10 -> y=1,x=0; byte 0x800 -> z=1
  const grid = new Uint8Array(0x801);
  grid[0] = 0x81; grid[0x10] = 0x80; grid[0x800] = 0x80;
  const pts = P.decodeVoxelGrid(grid, { origin: [1, 2, 3], resolution: 0.05 });
  ok(pts.length === 12, 'voxel point count');
  near(pts[0], 1, 1e-6, 'voxel p0 x'); near(pts[1], 2, 1e-6, 'voxel p0 y'); near(pts[2], 3, 1e-6, 'voxel p0 z');
  near(pts[3], 1 + 7 * 0.05, 1e-6, 'voxel MSB-first x=7');
  near(pts[7], 2 + 0.05, 1e-6, 'voxel y slice');
  near(pts[11], 3 + 0.05, 1e-6, 'voxel z slice');
  ok(P.decodeVoxelGrid(new Uint8Array(16), {}).length === 0, 'empty grid = zero points, none invented');
}

// --- parseVoxelMapCompressed: LZ4 payload, raw payload, base64, junk ---
{
  const grid = new Uint8Array(0x800); grid[0] = 0x80; grid[5] = 0xff;
  const comp = lz4LiteralBlock(grid);
  const frame = { data: { origin: [-3.2, -3.2, 0], resolution: 0.05,
                          src_size: grid.length, data: comp } };
  const r = P.parseVoxelMapCompressed(frame);
  ok(r.points.length === 27, 'compressed frame decodes 9 points');
  ok(r.sim === false, 'real frame not labeled sim');
  const raw = P.parseVoxelMapCompressed({ origin: [0, 0, 0], resolution: 0.05,
    src_size: grid.length, data: grid });
  ok(raw.points.length === 27, 'raw grid frame decodes');
  const b64 = Buffer.from(comp).toString('base64');
  ok(P.parseVoxelMapCompressed({ src_size: grid.length, data: b64 }).points.length === 27,
     'base64 payload decodes');
  throws(() => P.parseVoxelMapCompressed({ src_size: 10, data: new Uint8Array(20) }),
         'oversize payload throws');
  throws(() => P.parseVoxelMapCompressed({}), 'missing payload throws');
  throws(() => P.parseVoxelMapCompressed(null), 'null frame throws');
}

// --- PointCloud: accumulate, drop non-finite, stats, voxel, project ---
{
  const c = new P.PointCloud();
  ok(c.count === 0 && c.stats().nearest === null, 'empty cloud nearest null (never all-clear)');
  ok(c.label === 'no LiDAR points', 'empty label honest');
  c.addPoints(Float32Array.from([2, 0, 0.5, 0, 3, 0.5, NaN, 0, 0, 0.1, 0, 0.5]));
  ok(c.count === 3, 'non-finite triple dropped');
  let s = c.stats();
  near(s.nearest.distance, 2, 1e-6, 'nearest distance ignores own-body radius');
  near(s.nearest.bearingDeg, 0, 1e-6, 'nearest bearing ahead = 0');
  ok(s.bounds.min[0] === 0 && s.bounds.max[1] === 3, 'bounds');
  c.addPoints(Float32Array.from([-1, 1, 0.5]), {});
  s = c.stats();
  near(s.nearest.distance, Math.SQRT2, 1e-6, 'accumulated nearest');
  near(s.nearest.bearingDeg, 135, 1e-6, 'bearing back-left 135');
  ok(c.stats({ minZ: 1 }).nearest === null, 'z band can exclude all');
  throws(() => c.addPoints(Float32Array.from([1, 2])), 'bad length throws');

  const d = new P.PointCloud();
  d.addPoints(Float32Array.from([0.01, 0.01, 0.01, 0.03, 0.03, 0.03, 1, 1, 1]));
  const down = d.voxelDownsample(0.1);
  ok(down.length === 6, 'voxel downsample merges same cell');
  near(down[0], 0.02, 1e-6, 'voxel centroid');
  throws(() => d.voxelDownsample(0), 'voxel size 0 throws');

  const proj = d.project({ yaw: 0, pitch: 0, scale: 10, cx: 100, cy: 50 });
  ok(proj.length === 3 && proj.every(p => p.shade >= 0 && p.shade <= 1), 'projection shade range');
  const nearPt = proj.reduce((a, b) => (a.depth < b.depth ? a : b));
  ok(nearPt.shade === 1, 'nearest projected point brightest');

  const capped = new P.PointCloud({ maxPoints: 2 });
  capped.addPoints(Float32Array.from([1, 0, 0, 2, 0, 0, 3, 0, 0]));
  ok(capped.count === 2 && capped.points[0] === 2, 'cap keeps newest');

  // draw() against a stub ctx: empty says so, sim labels itself
  const texts = [];
  const ctx = { clearRect() {}, fillRect() {}, fillText(t) { texts.push(t); },
                set fillStyle(v) {}, set font(v) {} };
  ok(new P.PointCloud().draw(ctx, 100, 100) === 0 && /no LiDAR points/.test(texts[0]),
     'draw empty is honest');
  const sim = P.simRoomPoints();
  ok(sim.sim === true && /SIM/.test(sim.label) && sim.points.length > 300, 'sim generator labeled SIM');
  const sc = new P.PointCloud();
  sc.addPoints(sim.points, { sim: true, replace: true });
  ok(/SIM/.test(sc.label) && sc.stats().sim === true, 'sim cloud labeled SIM in stats');
  texts.length = 0;
  ok(sc.draw(ctx, 200, 200) === sc.count && /SIM/.test(texts[0]), 'draw labels SIM');
  const ss = sc.stats({ minZ: 0.1 });
  ok(ss.nearest && ss.nearest.distance > 0.25 && ss.nearest.distance < 2,
     'sim nearest obstacle is the box, sane range');
}

// --- Face: consent gate, owner match, unknown, delete ---
{
  // synthetic "face": bright left half, dark right half + bright band
  const W = 64, H = 64, gray = new Uint8Array(W * H);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++)
    gray[y * W + x] = (x < 32 ? 200 : 60) + (y > 20 && y < 28 ? 40 : 0);
  const box = { x: 8, y: 8, width: 48, height: 48 };
  const vec = P.featureVectorFromGray(gray, W, H, box);
  ok(vec.length === 256, 'feature vector 16x16');
  near(P.cosine(vec, vec), 1, 1e-6, 'cosine self = 1');
  // slight brightness change still matches (zero-mean normalization)
  const gray2 = Uint8Array.from(gray, v => Math.min(255, v + 15));
  const vec2 = P.featureVectorFromGray(gray2, W, H, box);
  ok(P.cosine(vec, vec2) > 0.99, 'brightness-invariant-ish');
  // inverted pattern = different person
  const gray3 = Uint8Array.from(gray, v => 255 - v);
  const vec3 = P.featureVectorFromGray(gray3, W, H, box);
  ok(P.cosine(vec, vec3) < 0, 'inverted pattern anti-correlates');
  throws(() => P.featureVectorFromGray(new Uint8Array(W * H).fill(128), W, H, box),
         'flat box refused');

  const owner = new P.OwnerFace();
  ok(owner.match(vec).label === 'unknown person', 'no enrollment -> unknown person');
  throws(() => owner.enroll(vec), 'enroll without consent throws');
  throws(() => owner.enroll(vec, { consent: false }), 'enroll consent:false throws');
  throws(() => owner.enroll(vec, { consent: 'yes' }), 'enroll consent must be boolean true');
  ok(!owner.isEnrolled, 'refused enrollments did not enroll');
  owner.enroll(vec, { consent: true });
  ok(owner.isEnrolled, 'consented enroll works');
  const m1 = owner.match(vec2);
  ok(m1.isOwner && /owner/.test(m1.label) && /experimental/.test(m1.label),
     'owner matches, labeled experimental');
  const m2 = owner.match(vec3);
  ok(!m2.isOwner && m2.label === 'unknown person', 'non-owner is unknown person, never identified');
  ok(owner.match(vec2, 1.01).isOwner === false, 'threshold respected');
  owner.deleteEnrollment();
  ok(!owner.isEnrolled && owner.match(vec).label === 'unknown person',
     'delete enrollment works');
}

// --- Objects: offline fallback, injected model, motion blobs ---
(async () => {
  const rec = new P.ObjectRecognizer();
  ok(rec.status === 'model not loaded' && !rec.isLoaded, 'starts model not loaded');
  let r = await rec.detect({});
  ok(r.status === 'model not loaded' && r.detections.length === 0,
     'detect without model: no invented labels');
  const failing = new P.ObjectRecognizer({ loader: async () => { throw new Error('offline'); } });
  ok(/model not loaded/.test(await failing.load()), 'failed load stays model not loaded');
  const fake = new P.ObjectRecognizer({ loader: async () => ({
    detect: async () => [
      { class: 'person', score: 0.9, bbox: [1, 2, 30, 40] },
      { class: 'dog', score: 0.3, bbox: [0, 0, 5, 5] }] }) });
  await fake.load();
  r = await fake.detect({});
  ok(r.detections.length === 1 && r.detections[0].label === 'person' &&
     r.detections[0].box.width === 30, 'loaded model labels pass through, low score filtered');

  const W = 40, H = 30;
  const prev = new Uint8Array(W * H).fill(100);
  const cur = Uint8Array.from(prev);
  for (let y = 5; y < 15; y++) for (let x = 10; x < 22; x++) cur[y * W + x] = 220;
  const blobs = P.motionBlobs(prev, cur, W, H);
  ok(blobs.length === 1 && blobs[0].label === 'unknown object' &&
     blobs[0].box.x === 10 && blobs[0].box.width === 12 && blobs[0].area === 120,
     'motion blob boxed, labeled unknown object');
  ok(P.motionBlobs(prev, prev, W, H).length === 0, 'no motion = no blobs');
  throws(() => P.motionBlobs(prev, cur, 999, 999), 'bad buffers throw');

  const fd = await P.detectFacesWeb({});
  ok(fd.available === false && fd.faces.length === 0, 'FaceDetector absent in node, honest');

  
// ---- v3.0 sectors + night vision ----
{
  const c = new P.PointCloud();
  c.addPoints(new Float32Array([1,0,0.5, 0,2,0.5, -3,0,0.5, 0.1,0,0.5, 5,0,3]),
    { replace: true });
  const sec = c.sectors({ n: 4 });
  ok(sec[0] === 1 && sec[1] === 2 && sec[2] === 3 && sec[3] === null,
     'sectors nearest per quadrant, null=unknown');
  ok(c.sectors().length === 16, 'sectors default 16');
  const nv = P.nightVision('auto', 1.6, 30);
  ok(nv.active && /brightness\(1\.84\)/.test(nv.filter) &&
     /hue-rotate/.test(nv.filter), 'night auto dark on + green filter');
  ok(!P.nightVision('auto', 1.6, 200).active, 'night auto bright off');
  ok(!P.nightVision('auto', 1.6, null).active, 'night auto unknown luma off');
  ok(P.nightVision('on', 99, 255).gain === 3, 'night gain clamped');
  ok(!P.nightVision('off', 1.6, 0).active &&
     P.nightVision('off', 1.6, 0).filter === 'none', 'night off');
  ok(P.meanLuma([0, 100, 200]) === 100, 'mean luma');
}

// --- v3.1 binary LiDAR framing: [u16le len][2 reserved][JSON][payload] ---
{
  const grid = new Uint8Array(0x800); grid[0] = 0x80; grid[5] = 0xff;
  const comp = lz4LiteralBlock(grid);
  const header = new TextEncoder().encode(JSON.stringify({
    type: 'msg', topic: 'rt/utlidar/voxel_map_compressed',
    data: { origin: [-3.2, -3.2, -0.5], resolution: 0.05,
            src_size: grid.length } }));
  const frame = new Uint8Array(4 + header.length + comp.length);
  frame[0] = header.length & 0xff; frame[1] = header.length >> 8;
  frame.set(header, 4); frame.set(comp, 4 + header.length);
  const r = P.parseBinaryLidarFrame(frame);
  ok(r.points.length === 27, 'binary voxel frame decodes 9 points');
  ok(r.topic === 'rt/utlidar/voxel_map_compressed', 'binary topic carried');
  near(r.points[0], -3.2, 1e-6, 'binary origin applied');
  // Air SLAM variant: xmin/ymin/zmin + uint16-LE mm triples
  const slamHeader = new TextEncoder().encode(JSON.stringify({
    topic: 'rt/mapping/grid_map',
    data: { xmin: 1, ymin: -2, zmin: 0 } }));
  const payload = new Uint8Array(12);
  const dv = new DataView(payload.buffer);
  dv.setUint16(0, 500, true); dv.setUint16(2, 1000, true); dv.setUint16(4, 250, true);
  dv.setUint16(6, 0, true); dv.setUint16(8, 0, true); dv.setUint16(10, 0, true);
  const sf = new Uint8Array(4 + slamHeader.length + payload.length);
  sf[0] = slamHeader.length & 0xff; sf[1] = slamHeader.length >> 8;
  sf.set(slamHeader, 4); sf.set(payload, 4 + slamHeader.length);
  const sr = P.parseBinaryLidarFrame(sf);
  ok(sr.points.length === 6, 'SLAM binary decodes 2 points');
  near(sr.points[0], 1.5, 1e-6, 'SLAM x = xmin + mm/1000');
  near(sr.points[1], -1, 1e-6, 'SLAM y');
  near(sr.points[2], 0.25, 1e-6, 'SLAM z');
  throws(() => P.parseBinaryLidarFrame(new Uint8Array([9, 0, 0, 0, 1])),
         'bad header length throws');
  throws(() => P.parseBinaryLidarFrame(new Uint8Array(3)), 'short frame throws');
  // Camera projection: ahead point center, left point screen-left, behind culled
  const c = new P.PointCloud();
  c.addPoints(Float32Array.from([3, 0, 0.5, 3, 1.5, 0.5, -5, 0, 0.5]),
              { replace: true });
  const cam = c.projectCamera(800, 450, { mode: 'chase' });
  ok(cam.length === 2, 'camera culls behind-camera point');
  const ahead = cam.find(q => Math.abs(q.x - 400) < 2);
  ok(!!ahead, 'ahead point projects to center');
  ok(cam.some(q => q.x < 380), 'left point projects screen-left');
  const pov = c.projectCamera(800, 450, { mode: 'pov' });
  ok(pov.length === 2 && pov[0].depth < cam[0].depth, 'pov closer than chase');
}

console.log('PASS', n, 'perception tests');
})().catch(e => { console.error('FAIL', e.message); process.exit(1); });

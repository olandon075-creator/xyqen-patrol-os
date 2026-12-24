// Local tests for relay/worker.js with a fake Durable Object namespace.
// Run: node relay/test_worker.mjs
import worker, { RelayRoom } from "./worker.js";
import assert from "node:assert";

const store = new Map();
const room = new RelayRoom({
  storage: {
    get: async (k) => store.get(k),
    put: async (k, v) => store.set(k, structuredClone(v)),
    delete: async (k) => store.delete(k),
  },
});
const env = { RELAY_ROOM: { idFromName: () => "global", get: () => ({ fetch: (r) => room.fetch(r) }) } };
const BASE = "https://go.xyqen.com/relay";

async function call(method, path, body, headers = {}) {
  const res = await worker.fetch(new Request(BASE + path, {
    method,
    headers: { "Content-Type": "application/json", ...headers },
    body: body === undefined ? undefined : JSON.stringify(body),
  }), env);
  return { status: res.status, headers: res.headers, json: await res.json().catch(() => null) };
}

let r = await call("GET", "/health");
assert.equal(r.json.ok, true);
assert.equal(r.json.version, "4.4");
assert.equal(r.headers.get("access-control-allow-origin"), "*");

// No session yet.
r = await call("POST", "/join", { code: "123456" });
assert.equal(r.status, 404); assert.equal(r.json.error, "no_session");

// Bad code format.
r = await call("POST", "/register", { code: "12345" });
assert.equal(r.status, 400);

// Register -> phoneToken + 2h expiry.
const before = Date.now();
r = await call("POST", "/register", { code: "482913" });
assert.equal(r.json.ok, true);
const phoneToken = r.json.phoneToken;
assert.ok(phoneToken.length >= 32);
assert.ok(r.json.expiresAt >= before + 2 * 3600e3 - 5000 && r.json.expiresAt <= Date.now() + 2 * 3600e3 + 5000);
// Stored session must not contain raw code/tokens.
const stored = JSON.stringify(store.get("session"));
assert.ok(!stored.includes(phoneToken) && !stored.includes("482913"));

// Wrong code, then right code.
r = await call("POST", "/join", { code: "000000" });
assert.equal(r.status, 401);
r = await call("POST", "/join", { code: "482913" });
assert.equal(r.json.ok, true);
const op = r.json.operatorToken;
assert.ok(!JSON.stringify(store.get("session")).includes(op));

// Auth failures.
r = await call("POST", "/phone", { phoneToken: "nope", telemetry: {} });
assert.equal(r.status, 401);
r = await call("GET", "/status?operatorToken=nope");
assert.equal(r.status, 401);
r = await call("POST", "/command", { operatorToken: op, type: "backflip" });
assert.equal(r.status, 400);

// v3.0 command types accepted: arm/disarm/explore/patrol/perimeter.
for (const type of ["arm", "explore", "patrol", "perimeter", "disarm"]) {
  r = await call("POST", "/command", { operatorToken: op, type });
  assert.equal(r.json.ok, true, type + " accepted");
}
// Drain those before the stop/move sequence below.
r = await call("POST", "/phone", { phoneToken, telemetry: { armed: true } });
assert.equal(r.json.commands.length, 5);
r = await call("POST", "/phone", { phoneToken, telemetry: {},
  acks: r.json.commands.map((c) => ({ id: c.id, result: "ok" })) });

// Queue stop + over-cap move (clamped), phone poll receives both once.
r = await call("POST", "/command", { operatorToken: op, type: "stop" });
assert.equal(r.json.ok, true);
const stopId = r.json.id;
r = await call("POST", "/command", { operatorToken: op, type: "move", x: 5, y: -5, z: 9 });
assert.deepEqual([r.json.command.x, r.json.command.y, r.json.command.z], [0.6, -0.6, 0.8]);
const moveId = r.json.id;

r = await call("POST", "/phone", { phoneToken, telemetry: { battery: 87, mode: "stand" }, acks: [] });
assert.equal(r.json.commands.length, 2);
assert.equal(r.json.commands[0].id, stopId);
assert.deepEqual(Object.keys(r.json.commands[0]).sort(), ["id", "ts", "type", "x", "y", "z"]);
// Second poll: no redelivery.
r = await call("POST", "/phone", { phoneToken, telemetry: { battery: 86 }, acks: [{ id: stopId, result: "done" }] });
assert.equal(r.json.commands.length, 0);

// Status via query token and via Bearer header.
r = await call("GET", `/status?operatorToken=${op}`);
assert.equal(r.json.ok, true);
assert.ok(r.json.phoneSeenAgoMs >= 0 && r.json.phoneSeenAgoMs < 5000);
assert.equal(r.json.telemetry.battery, 86);
assert.equal(r.json.pending, 1); // move still unacked
assert.equal(r.json.lastAcks.at(-1).id, stopId);
assert.equal(r.json.lastAcks.at(-1).result, "done");
r = await call("GET", "/status", undefined, { Authorization: `Bearer ${op}` });
assert.equal(r.json.ok, true);

// Queue cap: 1 pending + 19 more = 20, next is 429.
for (let i = 0; i < 19; i++) {
  r = await call("POST", "/command", { operatorToken: op, type: "status" });
  assert.equal(r.json.ok, true);
}
r = await call("POST", "/command", { operatorToken: op, type: "status" });
assert.equal(r.status, 429); assert.equal(r.json.error, "queue_full");

// Command expiry: age the queue past 30s, status prunes it.
const s = store.get("session");
for (const c of s.queue) c.ts -= 31000;
room.session = s;
r = await call("GET", `/status?operatorToken=${op}`);
assert.equal(r.json.pending, 0);

// Re-register replaces session: old tokens dead.
r = await call("POST", "/register", { code: "111111" });
assert.equal(r.json.ok, true);
r = await call("GET", `/status?operatorToken=${op}`);
assert.equal(r.status, 401);
r = await call("POST", "/phone", { phoneToken, telemetry: {} });
assert.equal(r.status, 401);

// Unknown path / wrong method / CORS preflight.
r = await call("POST", "/nope", {});
assert.equal(r.status, 404);
r = await call("GET", "/register");
assert.equal(r.status, 405);
const pre = await worker.fetch(new Request(BASE + "/command", { method: "OPTIONS" }), env);
assert.equal(pre.status, 204);
assert.equal(pre.headers.get("access-control-allow-origin"), "*");

console.log("relay worker tests: ALL PASS");

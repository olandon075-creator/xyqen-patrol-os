// XYQEN Go v4.2 phone-relay backend.
//
// Single global session (one dog). The phone (on the dog's Wi-Fi) registers a
// 6-digit code and polls for commands while posting telemetry; an operator
// (Twin CLI / web) joins with that code and queues commands.
//
// Contract (base https://go.xyqen.com/relay):
//   POST /relay/register {code}                       -> {ok, phoneToken, expiresAt}
//   POST /relay/join     {code}                       -> {ok, operatorToken}
//   POST /relay/phone    {phoneToken, telemetry,
//                         acks:[{id, result}]}        -> {ok, commands:[{id,type,x,y,z,ts}]}
//   GET  /relay/status?operatorToken=...              -> {ok, phoneSeenAgoMs, telemetry, pending, lastAcks}
//   POST /relay/command  {operatorToken, type, x,y,z} -> {ok, id, command}
//        type in status|stop|arm|disarm|explore|patrol|perimeter|
//        stand|sit|damp|move; |x|,|y| <= 0.6, |z| <= 0.8 (clamped
//        server-side). Arm/disarm/explore gating is enforced on the
//        phone (ARMED state lives there); telemetry carries armed,
//        lidarNearestM/lidarSectors/lidarFps, autonomyState.
//
// Session/code expires 2h after register. Commands expire 30s after queueing,
// queue max 20 pending. Tokens are random and stored only as SHA-256 hashes.
// A command is delivered to the phone at most once (marked delivered on poll);
// it stays "pending" until acked or expired. Registering again replaces the
// whole session (new code, new tokens, empty queue).

const SESSION_TTL_MS = 2 * 60 * 60 * 1000;
const COMMAND_TTL_MS = 30 * 1000;
const QUEUE_MAX = 20;
const LAST_ACKS_MAX = 20;
const OPERATOR_TOKENS_MAX = 8;
const BODY_MAX_BYTES = 64 * 1024;
const TELEMETRY_MAX_BYTES = 16 * 1024;
const JOIN_FAIL_MAX = 10; // consecutive bad codes before a lockout
const JOIN_LOCKOUT_MS = 60 * 1000;
const COMMAND_TYPES = new Set(["status", "stop", "arm", "disarm", "explore", "patrol", "perimeter", "stand", "sit", "damp", "move"]);
const CAP_XY = 0.6;
const CAP_Z = 0.8;

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, Authorization",
  "Access-Control-Max-Age": "86400",
};

function json(status, obj) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store", ...CORS_HEADERS },
  });
}

function err(status, error, message) {
  return json(status, { ok: false, error, message });
}

async function sha256Hex(text) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function randomToken() {
  const bytes = new Uint8Array(32);
  crypto.getRandomValues(bytes);
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

// Constant-time-ish compare for equal-length hex hashes.
function hashEqual(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

function clamp(v, cap) {
  return Math.min(cap, Math.max(-cap, v));
}

function validCode(code) {
  return typeof code === "string" && /^\d{6}$/.test(code);
}

export class RelayRoom {
  constructor(state) {
    this.state = state;
    this.session = undefined; // undefined = not loaded yet, null = none
  }

  async load() {
    if (this.session === undefined) {
      this.session = (await this.state.storage.get("session")) || null;
    }
    return this.session;
  }

  async save() {
    if (this.session) await this.state.storage.put("session", this.session);
    else await this.state.storage.delete("session");
  }

  // Drop expired commands; returns true if the queue changed.
  pruneQueue(now) {
    const before = this.session.queue.length;
    this.session.queue = this.session.queue.filter((c) => now - c.ts < COMMAND_TTL_MS);
    return this.session.queue.length !== before;
  }

  async fetch(request) {
    const url = new URL(request.url);
    const path = url.pathname.replace(/\/+$/, "") || "/relay";
    const now = Date.now();

    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS_HEADERS });
    }

    if (path === "/relay" || path === "/relay/health") {
      if (request.method !== "GET") return err(405, "method_not_allowed", "GET only");
      return json(200, { ok: true, service: "xyqen-go-relay", version: "4.2" });
    }

    const routes = {
      "/relay/register": "POST",
      "/relay/join": "POST",
      "/relay/phone": "POST",
      "/relay/command": "POST",
      "/relay/status": "GET",
    };
    if (!(path in routes)) return err(404, "not_found", "unknown relay endpoint");
    if (request.method !== routes[path]) {
      return err(405, "method_not_allowed", `${routes[path]} only`);
    }

    let body = {};
    if (request.method === "POST") {
      const text = await request.text();
      if (text.length > BODY_MAX_BYTES) return err(413, "body_too_large", "request body too large");
      if (text.trim()) {
        try {
          body = JSON.parse(text);
        } catch {
          return err(400, "invalid_json", "request body is not valid JSON");
        }
        if (body === null || typeof body !== "object" || Array.isArray(body)) {
          return err(400, "invalid_body", "request body must be a JSON object");
        }
      }
    }

    const session = await this.load();
    const live = session && now < session.expiresAt ? session : null;

    if (path === "/relay/register") {
      const code = typeof body.code === "number" ? String(body.code).padStart(6, "0") : body.code;
      if (!validCode(code)) return err(400, "invalid_code", "code must be a 6-digit string");
      const phoneToken = randomToken();
      this.session = {
        codeHash: await sha256Hex(code),
        phoneTokenHash: await sha256Hex(phoneToken),
        operatorTokenHashes: [],
        createdAt: now,
        expiresAt: now + SESSION_TTL_MS,
        phoneSeenAt: null,
        telemetry: null,
        queue: [],
        lastAcks: [],
        joinFails: 0,
        joinLockedUntil: 0,
      };
      await this.save();
      return json(200, {
        ok: true,
        phoneToken,
        expiresAt: this.session.expiresAt,
        expiresAtIso: new Date(this.session.expiresAt).toISOString(),
      });
    }

    if (!live) {
      return session
        ? err(410, "session_expired", "session expired; phone must register a new code")
        : err(404, "no_session", "no active session; phone must register a code first");
    }

    if (path === "/relay/join") {
      if (now < live.joinLockedUntil) {
        return err(429, "join_locked", "too many bad codes; try again shortly");
      }
      const code = typeof body.code === "number" ? String(body.code).padStart(6, "0") : body.code;
      if (!validCode(code)) return err(400, "invalid_code", "code must be a 6-digit string");
      if (!hashEqual(await sha256Hex(code), live.codeHash)) {
        live.joinFails += 1;
        if (live.joinFails >= JOIN_FAIL_MAX) {
          live.joinLockedUntil = now + JOIN_LOCKOUT_MS;
          live.joinFails = 0;
        }
        await this.save();
        return err(401, "invalid_code", "code does not match the active session");
      }
      live.joinFails = 0;
      const operatorToken = randomToken();
      live.operatorTokenHashes.push(await sha256Hex(operatorToken));
      if (live.operatorTokenHashes.length > OPERATOR_TOKENS_MAX) {
        live.operatorTokenHashes = live.operatorTokenHashes.slice(-OPERATOR_TOKENS_MAX);
      }
      await this.save();
      return json(200, { ok: true, operatorToken, expiresAt: live.expiresAt });
    }

    if (path === "/relay/phone") {
      if (typeof body.phoneToken !== "string" || !body.phoneToken) {
        return err(401, "unauthorized", "phoneToken required");
      }
      if (!hashEqual(await sha256Hex(body.phoneToken), live.phoneTokenHash)) {
        return err(401, "unauthorized", "bad phoneToken");
      }
      if (body.telemetry !== undefined) {
        if (JSON.stringify(body.telemetry).length > TELEMETRY_MAX_BYTES) {
          return err(413, "telemetry_too_large", "telemetry exceeds 16KB");
        }
        live.telemetry = body.telemetry;
      }
      live.phoneSeenAt = now;
      this.pruneQueue(now);
      if (body.acks !== undefined) {
        if (!Array.isArray(body.acks)) return err(400, "invalid_acks", "acks must be an array");
        for (const ack of body.acks.slice(0, 50)) {
          if (!ack || typeof ack.id !== "string") continue;
          live.queue = live.queue.filter((c) => c.id !== ack.id);
          live.lastAcks.push({
            id: ack.id,
            result: ack.result === undefined ? null : ack.result,
            ts: now,
          });
        }
        live.lastAcks = live.lastAcks.slice(-LAST_ACKS_MAX);
      }
      const commands = [];
      for (const c of live.queue) {
        if (c.deliveredAt) continue; // at-most-once delivery
        c.deliveredAt = now;
        commands.push({ id: c.id, type: c.type, x: c.x, y: c.y, z: c.z, ts: c.ts });
      }
      await this.save();
      return json(200, { ok: true, commands, expiresAt: live.expiresAt });
    }

    // Operator endpoints: token via body, ?operatorToken=, or Authorization: Bearer.
    const authHeader = request.headers.get("Authorization") || "";
    const operatorToken =
      body.operatorToken ||
      url.searchParams.get("operatorToken") ||
      (authHeader.startsWith("Bearer ") ? authHeader.slice(7) : null);
    if (typeof operatorToken !== "string" || !operatorToken) {
      return err(401, "unauthorized", "operatorToken required");
    }
    const operatorHash = await sha256Hex(operatorToken);
    if (!live.operatorTokenHashes.some((h) => hashEqual(operatorHash, h))) {
      return err(401, "unauthorized", "bad operatorToken");
    }

    if (path === "/relay/status") {
      if (this.pruneQueue(now)) await this.save();
      return json(200, {
        ok: true,
        phoneSeenAgoMs: live.phoneSeenAt === null ? null : now - live.phoneSeenAt,
        phoneOnline: live.phoneSeenAt !== null && now - live.phoneSeenAt < 10000,
        telemetry: live.telemetry,
        pending: live.queue.length,
        pendingCommands: live.queue.map((c) => ({
          id: c.id, type: c.type, x: c.x, y: c.y, z: c.z, ts: c.ts,
          delivered: Boolean(c.deliveredAt),
        })),
        lastAcks: live.lastAcks,
        expiresAt: live.expiresAt,
      });
    }

    // POST /relay/command
    const type = body.type;
    if (!COMMAND_TYPES.has(type)) {
      return err(400, "invalid_type", `type must be one of ${[...COMMAND_TYPES].join(", ")}`);
    }
    let x = 0, y = 0, z = 0;
    if (type === "move") {
      for (const [name, cap] of [["x", CAP_XY], ["y", CAP_XY], ["z", CAP_Z]]) {
        const v = body[name] === undefined ? 0 : body[name];
        if (typeof v !== "number" || !Number.isFinite(v)) {
          return err(400, "invalid_velocity", `${name} must be a finite number`);
        }
        if (name === "x") x = clamp(v, cap);
        if (name === "y") y = clamp(v, cap);
        if (name === "z") z = clamp(v, cap);
      }
    }
    this.pruneQueue(now);
    if (live.queue.length >= QUEUE_MAX) {
      await this.save();
      return err(429, "queue_full", `queue full (${QUEUE_MAX} pending commands)`);
    }
    const command = { id: crypto.randomUUID(), type, x, y, z, ts: now, deliveredAt: null };
    live.queue.push(command);
    await this.save();
    return json(200, {
      ok: true,
      id: command.id,
      command: { id: command.id, type, x, y, z, ts: now },
      pending: live.queue.length,
    });
  }
}

export default {
  async fetch(request, env) {
    // One dog, one session: every request goes to the same Durable Object.
    const stub = env.RELAY_ROOM.get(env.RELAY_ROOM.idFromName("global"));
    return stub.fetch(request);
  },
};

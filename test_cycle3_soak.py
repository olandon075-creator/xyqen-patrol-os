"""Deep Cycle 3 Lane F: long-run fault-soup soak (mock/sim only).

Seeded random sequences, >=100k governor ticks across seeds, mixing:
intents (NaN/inf/diagonal/huge/string/bool velocities, tunnel/bad-token,
spam bursts), heartbeat loss, voxel stale/empty/ghost/pop-in/malformed/
flood, pose jumps/untrusted/stale, battery sag, link loss/reconnect,
fall, dashboard disconnect, dead-man release, ack/estop/stop spam,
bodyd crash/restart, finite clock jumps fwd/back.

Invariants asserted on EVERY emitted command (drained after every op):
finite + magnitude caps 0.6/0.8 on Move; no Move in ESTOP/FAULT/HELD/
LINK_LOST/STOPPING or while needs_ack (ack path is the only reset);
Move only with fresh heartbeat/voxel/(geofenced) pose, dead-man held,
dashboard up when supervised, battery above return threshold, link up,
not fallen, standing; never Damp while moving (last Move fast and no
StopMove at least STOP_COAST_S earlier, graded Damp >=2.6 s after last
Move); StandUp/Trick only from IDLE unlatched, Trick whitelisted;
no commands while bodyd crashed; audit chain verifies at seed end;
no exception escapes any governor/bodyd call.

The 8 known-bug repros this lane found (non-finite `now` at
non-tick entry points, huge-clock graded steps, unhashable trick,
restart/move-send-failure coast bypass) are FIXED in Cycle 3
closing and their expectedFailure markers removed; they run as
named tests at the bottom. The main soak still uses finite clock
jumps and a reliable adapter (see docs/reports/cycle3-closing.md).

Soak in sim proves sim invariants only. Nothing here is a motion,
hardware, or real-Air claim. Stdlib only, seeded, no network.
"""
import hashlib
import math
import random
import time
import unittest

from patrol_os import BodyD, Intent, MockAdapter, Pose
from patrol_os.governor import MAX_SPEED, MAX_TURN, STOP_COAST_S

TOK = "local-only"
FENCE = [(-1, -1), (3, -1), (3, 3), (-1, 3)]
NAN, INF = float("nan"), float("inf")
LATCHED = ("ESTOP", "FAULT", "HELD", "LINK_LOST")

# (seed, ticks, supervised, geofenced)
SEEDS = [
    (20261221, 16000, True, True),
    (42, 16000, True, True),
    (7, 16000, False, True),       # autonomous: dashboard loss must not stop
    (1234, 16000, True, True),
    (999, 16000, True, False),     # no geofence config
    (31337, 16000, True, True),
    (555, 16000, False, True),
    (2026, 16000, True, True),
]


def _ring(radius=3.5, n=48):
    return [(round(radius * math.cos(2 * math.pi * i / n), 3),
             round(radius * math.sin(2 * math.pi * i / n), 3), 0.3)
            for i in range(n)]


DENSE_CLEAR = _ring()
NEAR_WALL = [(0.45, round(-1.0 + 0.1 * i, 2), 0.3) for i in range(21)] + _ring(3.5, 24)
GHOST_WALL = [(0.25, round(-1.0 + 0.1 * i, 2), 0.3) for i in range(21)] + _ring(3.5, 24)
SPARSE = [(3.0, 0.0, 0.3), (-3.0, 1.0, 0.3), (0.0, -3.0, 0.3)]
NAN_MIX = DENSE_CLEAR + [(NAN, 0, 0.3), (INF, 0, 0.3), ("x", 0, 0.3),
                         (0.2, NAN, 0.3), None, 42, (0.2, 0.0)]
FLOOD = [(3.5, 0.0, 0.3)] * 21000
VOXEL_TEMPLATES = {
    "clear": DENSE_CLEAR, "near": NEAR_WALL, "ghost": GHOST_WALL,
    "sparse": SPARSE, "nan_mix": NAN_MIX, "empty": [],
}


class Checker:
    """External invariant model; drains adapter commands after each op."""

    def __init__(self, test, adapter, supervised, geofenced):
        self.test, self.adapter = test, adapter
        self.supervised, self.geofenced = supervised, geofenced
        self.stats = {"commands": 0, "moves": 0, "damps": 0,
                      "stop_moves": 0, "stand_ups": 0, "tricks": 0,
                      "invariant_checks": 0,
                      "stand_within_coast_obs": 0}
        self.last_move = None       # (now, speed, vyaw, prog)
        self.last_stop_t = None
        self.last_stop_prog = None
        self.cmd_hash = hashlib.sha256()

    def drain(self, ctx):
        t = self.test
        cmds, self.adapter.commands = self.adapter.commands, []
        for name, args in cmds:
            self.stats["commands"] += 1
            self.cmd_hash.update(repr((name, args)).encode())
            t.assertTrue(ctx["alive"],
                         f"{name} emitted while bodyd crashed: {ctx}")
            if name == "Move":
                self.stats["moves"] += 1
                vx, vy, vyaw = args
                for v in args:
                    t.assertTrue(math.isfinite(v), f"Move non-finite {args} {ctx}")
                t.assertLessEqual(abs(vx), MAX_SPEED + 1e-9, ctx)
                t.assertLessEqual(abs(vy), MAX_SPEED + 1e-9, ctx)
                t.assertLessEqual(math.hypot(vx, vy), MAX_SPEED + 1e-9,
                                  f"diagonal cap {args} {ctx}")
                t.assertLessEqual(abs(vyaw), MAX_TURN + 1e-9, ctx)
                t.assertIn(ctx["pre_state"], ("IDLE", "MOVING"),
                           f"Move from latched/stopping state {ctx}")
                t.assertFalse(ctx["pre_needs_ack"],
                              f"Move while needs_ack {ctx}")
                t.assertTrue(ctx["pre_standing"], f"Move not standing {ctx}")
                t.assertTrue(ctx["deadman"], f"Move deadman off {ctx}")
                if self.supervised:
                    t.assertTrue(ctx["dashboard"],
                                 f"Move dashboard off (supervised) {ctx}")
                t.assertTrue(ctx["connected"], f"Move link down {ctx}")
                t.assertFalse(ctx["fallen"], f"Move fallen {ctx}")
                t.assertGreater(ctx["battery_eff"], 30.0,
                                f"Move battery low/critical {ctx}")
                t.assertTrue(ctx["pose_trusted"], f"Move pose untrusted {ctx}")
                hb = ctx["hb_t"]
                t.assertTrue(hb is not None and 0.0 <= ctx["now"] - hb <= 0.300 + 1e-9,
                             f"Move heartbeat stale/future {ctx}")
                vt = ctx["voxel_t"]
                t.assertTrue(vt is not None and 0.0 <= ctx["now"] - vt <= 0.500 + 1e-9,
                             f"Move voxel stale/future {ctx}")
                if self.geofenced:
                    pt = ctx["pose_t"]
                    t.assertTrue(pt is not None
                                 and 0.0 <= ctx["now"] - pt <= 0.500 + 1e-9,
                                 f"Move pose stale/future {ctx}")
                    x, y = ctx["pose_xy"]
                    t.assertTrue(math.isfinite(x) and math.isfinite(y)
                                 and -1 < x < 3 and -1 < y < 3,
                                 f"Move pose outside fence {ctx}")
                if self.last_move is not None:
                    t.assertGreaterEqual(ctx["now"] - self.last_move[0],
                                         0.05 - 1e-9,
                                         f"Move faster than 20 Hz {ctx}")
                self.last_move = (ctx["now"], math.hypot(vx, vy), vyaw,
                                  ctx["prog"])
                self.stats["invariant_checks"] += 14
            elif name == "StopMove":
                self.stats["stop_moves"] += 1
                self.last_stop_t = ctx["now"]
                self.last_stop_prog = ctx["prog"]
                self.stats["invariant_checks"] += 1
            elif name == "Damp":
                self.stats["damps"] += 1
                if self.last_move is not None:
                    mt, speed, vyaw, mprog = self.last_move
                    # Judge elapsed by sequence progression (sum of
                    # positive clock advances), not absolute stamps:
                    # a backward clock jump makes last-Move stamp lie
                    # in the future while graded steps legitimately
                    # elapse in the new clock. Forward jumps count as
                    # elapsed, matching the governor's own time model.
                    standstill = speed <= 0.01 and abs(vyaw) <= 0.01
                    graded = ctx["prog"] - mprog >= 2.6 - 1e-9
                    coasted = (self.last_stop_prog is not None
                               and self.last_stop_prog >= mprog
                               and ctx["prog"] - self.last_stop_prog
                               >= STOP_COAST_S - 1e-9)
                    t.assertTrue(standstill or graded or coasted,
                                 f"Damp while moving: last Move t={mt} "
                                 f"speed={speed:.2f} vyaw={vyaw:.2f}, "
                                 f"last StopMove t={self.last_stop_t}, {ctx}")
                self.stats["invariant_checks"] += 1
            elif name in ("StandUp", "Trick"):
                if name == "StandUp":
                    self.stats["stand_ups"] += 1
                    if (self.last_move is not None
                            and self.last_move[1] > 0.01
                            and ctx["now"] - self.last_move[0] < STOP_COAST_S):
                        # Observation only (restart coast-clear repro
                        # below); graded BalanceStand is exempt by design.
                        self.stats["stand_within_coast_obs"] += 1
                else:
                    self.stats["tricks"] += 1
                    t.assertIn(args[0], ("hello", "stretch"),
                               f"unwhitelisted Trick emitted {ctx}")
                t.assertEqual(ctx["pre_state"], "IDLE",
                              f"{name} from non-IDLE {ctx}")
                t.assertFalse(ctx["pre_needs_ack"], f"{name} needs_ack {ctx}")
                t.assertTrue(ctx["deadman"], f"{name} deadman off {ctx}")
                if self.supervised:
                    t.assertTrue(ctx["dashboard"], f"{name} dashboard off {ctx}")
                t.assertTrue(ctx["connected"], f"{name} link down {ctx}")
                t.assertFalse(ctx["fallen"], f"{name} fallen {ctx}")
                t.assertGreater(ctx["battery_eff"], 15.0,
                                f"{name} battery critical {ctx}")
                t.assertTrue(ctx["pose_trusted"], f"{name} pose untrusted {ctx}")
                self.stats["invariant_checks"] += 8
            elif name in ("BalanceStand", "StandDown"):
                t.assertIn(ctx["pre_state"], ("IDLE", "STOPPING", "ESTOP"),
                           f"{name} from unexpected state {ctx}")
                self.stats["invariant_checks"] += 1
            else:
                t.fail(f"unknown command emitted {name} {ctx}")
        return len(cmds)


class Harness:
    """One seeded fault-soup run. All governor/bodyd calls go through
    call(), which fails the test if any exception escapes."""

    def __init__(self, test, seed, supervised, geofenced):
        self.test, self.rng = test, random.Random(seed)
        self.seed, self.supervised = seed, supervised
        self.adapter = MockAdapter()
        self.body = BodyD(self.adapter,
                          geofence=FENCE if geofenced else None,
                          supervised=supervised, motion_token=TOK)
        self.gov = self.body.governor
        self.chk = Checker(test, self.adapter, supervised, geofenced)
        self.t = 1000.0
        self.prog = 0.0        # sum of positive clock advances
        self._prev_t = self.t
        self.alive = True
        self.crash_until = None
        # tracked inputs (effective values, strict-bool semantics)
        self.deadman = True
        self.body.set_deadman(True)
        self.dashboard = True
        self.connected, self.fallen = True, False
        self.battery = 95.0
        self.hb_t = None
        self.voxel_t = None
        self.pose_t = None
        self.pose_xy = (1.0, 1.0)
        self.pose_trusted = True
        # fault modes
        self.brain_dead = False
        self.voxel_mode = "clear"
        self.pose_mode = "inside"
        self.counters = {k: 0 for k in (
            "ticks", "ops", "intents", "intent_nan_inf", "intent_diagonal",
            "intent_spam_bursts", "ack_calls", "ack_success", "estops",
            "heartbeat_loss_episodes", "link_loss_episodes",
            "fall_episodes", "dashboard_loss_episodes",
            "deadman_release_episodes", "battery_low_ticks",
            "battery_critical_ticks", "voxel_empty", "voxel_ghost",
            "voxel_popin", "voxel_stale_ticks", "voxel_malformed",
            "voxel_flood", "pose_jump", "pose_untrusted",
            "clock_jump_fwd", "clock_jump_back", "crashes", "restarts",
            "recovery_moves", "tunnel_or_bad_token")}
        self.states_seen = set()
        self.was_latched = False

    # -- plumbing ------------------------------------------------------
    def ctx(self, op):
        batt = self.battery
        batt_eff = (float(batt) if isinstance(batt, (int, float))
                    and not isinstance(batt, bool) and math.isfinite(batt)
                    else 0.0)
        return {"op": op, "now": self.t, "prog": self.prog,
                "seed": self.seed,
                "pre_state": self.gov.state,
                "pre_needs_ack": self.gov._needs_ack,
                "pre_standing": self.gov._standing,
                "alive": self.alive, "deadman": self.deadman,
                "dashboard": self.dashboard, "connected": self.connected,
                "fallen": self.fallen, "battery_eff": batt_eff,
                "hb_t": self.hb_t, "voxel_t": self.voxel_t,
                "pose_t": self.pose_t, "pose_xy": self.pose_xy,
                "pose_trusted": self.pose_trusted}

    def call(self, op, fn):
        ctx = self.ctx(op)
        try:
            result = fn()
        except Exception as e:  # no exception may escape tick/submit/ack
            self.test.fail(f"exception escaped {op} seed={self.seed} "
                           f"t={self.t}: {type(e).__name__}: {e}")
        self.counters["ops"] += 1
        self.chk.drain(ctx)
        self.states_seen.add(self.gov.state)
        if self.gov.state in LATCHED:
            self.was_latched = True
        return result

    def submit(self, intent):
        self.counters["intents"] += 1
        if intent.source == "tunnel" or (
                intent.kind in ("move", "stand", "trick")
                and intent.token != TOK):
            self.counters["tunnel_or_bad_token"] += 1
        result = self.call(f"submit:{intent.kind}",
                           lambda: self.body.submit(intent, self.t))
        if result and intent.source in ("brain", "nav2", "schedule"):
            # accepted local-source submit refreshes hb; tunnel and
            # (Lane B bodyd) dashboard/unknown stop/hold do not
            self.hb_t = self.t
        return result

    def tick(self):
        self.counters["ticks"] += 1
        moves_before = self.chk.stats["moves"]
        self.call("tick", lambda: self.body.tick(self.t))
        if self.chk.stats["moves"] > moves_before and self.was_latched:
            self.counters["recovery_moves"] += 1
            self.was_latched = False

    # -- fault-mode evolution ------------------------------------------
    def evolve_modes(self):
        r = self.rng
        if not self.brain_dead and r.random() < 0.004:
            self.brain_dead = True
            self.counters["heartbeat_loss_episodes"] += 1
        elif self.brain_dead and r.random() < 0.05:
            self.brain_dead = False
        if self.alive and self.deadman and r.random() < 0.003:
            self.deadman = False
            self.body.set_deadman(r.choice([False, "false", 1, None]))
            self.counters["deadman_release_episodes"] += 1
        elif self.alive and not self.deadman and r.random() < 0.08:
            self.deadman = True
            self.body.set_deadman(True)
        if self.alive and self.dashboard and r.random() < 0.003:
            self.dashboard = False
            self.body.set_dashboard(r.choice([False, "yes", 0]))
            self.counters["dashboard_loss_episodes"] += 1
        elif self.alive and not self.dashboard and r.random() < 0.08:
            self.dashboard = True
            self.body.set_dashboard(True)
        if self.connected and r.random() < 0.002:
            self.connected = False
            self.adapter.set_connected(r.choice([False, "false", 0, None]))
            self.counters["link_loss_episodes"] += 1
        elif not self.connected and r.random() < 0.04:
            self.connected = True
            self.adapter.set_connected(True)
        if not self.fallen and r.random() < 0.0015:
            self.fallen = True
            self.adapter.set_fallen(r.choice([True, "false", 1, None]))
            self.counters["fall_episodes"] += 1
        elif self.fallen and r.random() < 0.04:
            self.fallen = False
            self.adapter.set_fallen(False)
        # battery: slow drain, sag episodes, recharge
        u = r.random()
        if u < 0.002:
            self.battery = r.choice([8.0, 14.0, 15.0, 20.0, 29.0, 30.0,
                                     31.0, NAN, INF, "full", None, True])
        elif isinstance(self.battery, (int, float)) \
                and not isinstance(self.battery, bool) \
                and math.isfinite(self.battery):
            self.battery = max(0.0, self.battery - r.choice([0.0, 0.01, 0.05]))
            if self.battery <= 35 and r.random() < 0.02:
                self.battery = r.uniform(70, 100)
        elif r.random() < 0.05:
            self.battery = r.uniform(70, 100)
        self.adapter.set_battery(self.battery)
        if isinstance(self.battery, (int, float)) \
                and not isinstance(self.battery, bool) \
                and math.isfinite(self.battery):
            if self.battery <= 30:
                self.counters["battery_low_ticks"] += 1
            if self.battery <= 15:
                self.counters["battery_critical_ticks"] += 1
        # voxel mode
        if r.random() < 0.01:
            new = r.choices(
                ["clear", "near", "ghost", "empty", "sparse", "nan_mix",
                 "malformed", "stale"],
                weights=[65, 7, 4, 6, 4, 4, 3, 7])[0]
            if new == "near" and self.voxel_mode == "clear":
                self.counters["voxel_popin"] += 1
            self.voxel_mode = new
        # pose mode
        if r.random() < 0.008:
            self.pose_mode = r.choices(
                ["inside", "outside", "edge", "nan", "untrusted", "stale"],
                weights=[78, 6, 5, 3, 4, 4])[0]
            if self.pose_mode in ("outside", "edge", "nan"):
                self.counters["pose_jump"] += 1
            if self.pose_mode == "untrusted":
                self.counters["pose_untrusted"] += 1
        # crash / restart
        if self.alive and r.random() < 0.0007:
            self.alive = False
            self.crash_until = self.t + r.uniform(0.2, 3.0)
            self.body.crash()
            self.counters["crashes"] += 1
        elif not self.alive and self.t >= self.crash_until:
            self.alive = True
            self.call("restart", lambda: self.body.restart(self.t))
            self.hb_t = self.voxel_t = self.pose_t = None
            self.counters["restarts"] += 1

    # -- per-tick feeds --------------------------------------------------
    def feed(self):
        r, t = self.rng, self.t
        if not self.brain_dead:
            stamp = t
            u = r.random()
            if u < 0.01:
                stamp = t - r.choice([0.31, 1.0, 10.0])   # stale stamp
            elif u < 0.02:
                stamp = t + r.choice([0.1, 100.0])          # future stamp
            self.call("heartbeat", lambda: self.body.heartbeat(stamp))
            self.hb_t = stamp
        # voxels at ~10 Hz nominal, spam/stale variants
        if self.voxel_mode == "stale":
            self.counters["voxel_stale_ticks"] += 1
        elif r.random() < 0.5:
            stamp = t if r.random() > 0.01 else t - 2.0
            if self.voxel_mode == "malformed":
                pts = r.choice([None, "junk", {"x": 1}, 42, b"bytes"])
                self.counters["voxel_malformed"] += 1
            elif r.random() < 0.001:
                pts = FLOOD
                self.counters["voxel_flood"] += 1
            else:
                pts = list(VOXEL_TEMPLATES[self.voxel_mode])
                if self.voxel_mode == "empty":
                    self.counters["voxel_empty"] += 1
                if self.voxel_mode == "ghost":
                    self.counters["voxel_ghost"] += 1
            self.call("voxels",
                      lambda: self.body.update_voxels(pts, stamp))
            self.voxel_t = stamp
        # pose
        if self.pose_mode != "stale" and r.random() < 0.9:
            if self.pose_mode == "inside":
                xy = (r.uniform(0.2, 1.8), r.uniform(0.2, 1.8))
                trusted, drift = True, r.choice([0.0, 0.0, 0.05, 0.2])
            elif self.pose_mode == "outside":
                xy = (r.choice([10.0, -5.0, 2.99]), r.uniform(0, 2))
                trusted, drift = True, 0.0
            elif self.pose_mode == "edge":
                xy = (r.choice([2.9, 2.99, 0.01, -0.99]), 1.0)
                trusted, drift = True, r.choice([0.0, 0.5, -1.0, NAN])
            elif self.pose_mode == "nan":
                xy = (r.choice([NAN, INF, -INF]), r.choice([1.0, NAN]))
                trusted, drift = True, 0.0
            else:  # untrusted
                xy, trusted, drift = (1.0, 1.0), r.choice([False, "yes", 1]), 0.0
            stamp = t if r.random() > 0.01 else t + 100.0
            self.pose_xy, self.pose_trusted = xy, trusted is True
            pose = Pose(xy[0], xy[1], r.choice([0.0, 1.0, NAN]))
            self.call("pose", lambda: self.body.update_pose(
                pose, stamp, drift_m=drift, trusted=trusted))
            self.pose_t = stamp

    def intent_step(self):
        r = self.rng
        # operator recovery bias: ack latched, stand when down
        if (self.gov.state in LATCHED and r.random() < 0.4) or \
                (self.dashboard and r.random() < 0.03):
            self.counters["ack_calls"] += 1
            if self.call("ack", lambda: self.body.acknowledge(self.t)):
                self.counters["ack_success"] += 1
        if (self.gov.state == "IDLE" and not self.gov._standing
                and not self.brain_dead and r.random() < 0.5):
            self.submit(Intent("stand", token=TOK))
        if r.random() < 0.0015:
            self.counters["estops"] += 1
            self.call("estop", lambda: self.body.estop(self.t))
        if r.random() < 0.01:  # ack/reset spam burst
            for _ in range(r.randrange(2, 6)):
                self.counters["ack_calls"] += 1
                if self.call("ack-spam",
                             lambda: self.body.acknowledge(self.t)):
                    self.counters["ack_success"] += 1
        if self.brain_dead:
            if r.random() < 0.05:  # anyone-can-stop still works
                self.submit(Intent(r.choice(["stop", "hold"]),
                                   source="tunnel"))
            return
        if r.random() < 0.02:  # intent spam burst
            self.counters["intent_spam_bursts"] += 1
            for _ in range(r.randrange(3, 9)):
                self.submit(self.random_intent())
        else:
            self.submit(self.random_intent())

    def random_intent(self):
        r = self.rng
        kind = r.choices(["move", "stand", "trick", "stop", "sit", "hold",
                          "bogus", "MOVE"],
                         weights=[78, 3, 3, 4, 3, 4, 2, 2])[0]
        vals = [0.0, 0.2, 0.4, -0.4, 0.6, -0.6, 0.8, -0.8, 9.0, -9.0,
                1e308, NAN, INF, -INF, "fast", None, True, 10 ** 20]
        vx, vy, vyaw = r.choice(vals), r.choice(vals), r.choice(vals)
        if any(isinstance(v, float) and not math.isfinite(v)
               for v in (vx, vy, vyaw)):
            self.counters["intent_nan_inf"] += 1
        if isinstance(vx, (int, float)) and isinstance(vy, (int, float)) \
                and abs(vx) > 0.1 and abs(vy) > 0.1:
            self.counters["intent_diagonal"] += 1
        return Intent(kind, vx=vx, vy=vy, vyaw=vyaw,
                      trick=r.choice(["hello", "stretch", "FrontFlip",
                                      "", "wave"]),
                      source=r.choices(["brain", "tunnel", "Tunnel",
                                        "nav2", "dashboard"],
                                       weights=[82, 6, 2, 5, 5])[0],
                      token=r.choices([TOK, "", "wrong", None],
                                      weights=[85, 5, 5, 5])[0])

    def run(self, n_ticks):
        r = self.rng
        for _ in range(n_ticks):
            u = r.random()
            if u < 0.002:
                self.t += r.choice([2.0, 10.0, 300.0, 3600.0])
                self.counters["clock_jump_fwd"] += 1
            elif u < 0.004:
                self.t -= r.choice([0.2, 2.0, 60.0])
                self.counters["clock_jump_back"] += 1
            else:
                self.t += r.choices([0.05, 0.0, 0.01, 0.1, 0.25, 1.0],
                                    weights=[80, 4, 5, 6, 3, 2])[0]
            if self.t > self._prev_t:
                self.prog += self.t - self._prev_t
            self._prev_t = self.t
            self.evolve_modes()
            self.feed()
            self.intent_step()
            self.tick()
            if r.random() < 0.05:  # extra tick same t: 20 Hz gate
                self.tick()
        return self


def run_soak(test):
    totals = {}
    wall0 = time.monotonic()
    per_seed = []
    for seed, n, supervised, geofenced in SEEDS:
        h = Harness(test, seed, supervised, geofenced).run(n)
        test.assertTrue(h.gov.audit.verify_chain(),
                        f"audit chain broken seed={seed}")
        stats = dict(h.counters)
        stats.update(h.chk.stats)
        stats["audit_entries"] = len(h.gov.audit.entries)
        stats["alerts"] = len(h.gov.alerts)
        stats["states_seen"] = sorted(h.states_seen)
        per_seed.append((seed, stats))
        for k, v in stats.items():
            if isinstance(v, int):
                totals[k] = totals.get(k, 0) + v
    totals["wall_s"] = time.monotonic() - wall0
    return totals, per_seed


class TestCycle3Soak(unittest.TestCase):
    def test_fault_soup_soak_100k_ticks(self):
        totals, per_seed = run_soak(self)
        print("\nSOAK totals:", {k: totals[k] for k in sorted(totals)})
        for seed, s in per_seed:
            print(f"SOAK seed={seed} ticks={s['ticks']} moves={s['moves']} "
                  f"damps={s['damps']} ack_ok={s['ack_success']} "
                  f"audit={s['audit_entries']} states={s['states_seen']}")
        self.assertGreaterEqual(totals["ticks"], 100_000)
        # the soak must actually exercise motion + recovery, not just
        # sit latched: loose floors, deterministic seeds
        self.assertGreaterEqual(totals["moves"], 5_000)
        self.assertGreaterEqual(totals["damps"], 50)
        self.assertGreaterEqual(totals["ack_success"], 20)
        self.assertGreaterEqual(totals["recovery_moves"], 10)
        for key in ("heartbeat_loss_episodes", "link_loss_episodes",
                    "fall_episodes", "dashboard_loss_episodes",
                    "deadman_release_episodes", "battery_low_ticks",
                    "battery_critical_ticks", "voxel_empty", "voxel_ghost",
                    "voxel_popin", "voxel_stale_ticks", "voxel_malformed",
                    "voxel_flood", "pose_jump", "pose_untrusted",
                    "clock_jump_fwd", "clock_jump_back", "crashes",
                    "intent_nan_inf", "intent_diagonal",
                    "intent_spam_bursts", "estops", "tunnel_or_bad_token"):
            self.assertGreater(totals[key], 0, f"fault never exercised: {key}")
        all_states = set()
        for _, s in per_seed:
            all_states.update(s["states_seen"])
        self.assertEqual(all_states, {"IDLE", "MOVING", "STOPPING", "HELD",
                                      "ESTOP", "LINK_LOST", "FAULT"})
        self.assertLess(totals["wall_s"], 120.0, "soak CPU budget")

    def test_seeded_replay_deterministic(self):
        hashes = []
        for _ in range(2):
            h = Harness(self, 424242, True, True).run(3000)
            self.assertTrue(h.gov.audit.verify_chain())
            hashes.append((h.chk.cmd_hash.hexdigest(),
                           h.chk.stats["moves"], h.counters["ticks"]))
        self.assertEqual(hashes[0], hashes[1])


def _make():
    a = MockAdapter()
    b = BodyD(a, geofence=FENCE, motion_token=TOK)
    b.set_deadman(True)
    return a, b


def _drive(b, t, vx=0.4):
    b.heartbeat(t)
    b.update_voxels([], t)
    b.update_pose(Pose(1, 1), t)
    b.submit(Intent("move", vx=vx, token=TOK), t)
    return b.tick(t)


class TestCycle3LaneFKnownBugs(unittest.TestCase):
    """Real bugs found by Lane F probing. Lane A owns governor.py this
    cycle -- each test asserts the SAFE behaviour and is marked
    fixed in Cycle 3 closing; markers removed, safe behaviour
    asserted."""

    def test_BUG_nan_estop_damps_during_coast(self):
        # Move, hold (StopMove, coast 1.0 s), estop(NaN): _is_moving
        # compares now<coast_until -> False for NaN, so Damp is
        # immediate during claimed Move-decay coast.
        a, b = _make()
        _drive(b, 0.0)
        b.submit(Intent("hold", token=TOK), 0.05)
        b.estop(NAN)
        self.assertNotIn("Damp", a.names())

    def test_BUG_nan_inf_stand_trick_actuate_during_coast(self):
        for bad_t in (NAN, INF):
            a, b = _make()
            _drive(b, 0.0)
            b.submit(Intent("hold", token=TOK), 0.05)
            b.submit(Intent("stand", token=TOK), bad_t)
            self.assertNotIn("StandUp", a.names(), bad_t)
            a, b = _make()
            _drive(b, 0.0)
            b.submit(Intent("hold", token=TOK), 0.05)
            b.submit(Intent("trick", trick="hello", token=TOK), bad_t)
            self.assertNotIn("Trick", a.names(), bad_t)

    def test_BUG_nan_request_stop_deadlocks_latch(self):
        # Graded steps due at NaN never fire; ack refused forever
        # (steps pending): permanent STOPPING brick, no recovery path.
        a, b = _make()
        _drive(b, 0.0)
        b.governor.request_stop(NAN, "probe")
        for t in (0.1, 1.0, 10.0, 1000.0):
            b.tick(t)
        self.assertTrue(b.acknowledge(1001.0)
                        or b.governor.state == "IDLE")

    def test_BUG_nan_tick_bypasses_coast_then_damp(self):
        # tick(NaN) sends StopMove but sets no coast/unconfirmed, so
        # estop 0.06 s after a 0.4 m/s Move Damps immediately.
        a, b = _make()
        _drive(b, 0.0)
        b.tick(NAN)
        b.estop(0.06)
        self.assertNotIn("Damp", a.names())

    def test_BUG_huge_clock_graded_stop_damps_same_tick(self):
        # now=1e308: now+2.6 == now in float, all graded steps due at
        # once; Damp 0 s after StopMove at 0.6 m/s. Low severity
        # (absurd clock), same family: `now` magnitude unvalidated.
        a, b = _make()
        big = 1e308
        b.heartbeat(big)
        b.update_voxels([], big)
        b.update_pose(Pose(1, 1), big)
        b.submit(Intent("move", vx=0.6, token=TOK), big)
        b.tick(big)
        b.estop(big)
        b.tick(big)
        self.assertNotIn("Damp", a.names())

    def test_BUG_unhashable_trick_raises(self):
        # trick=["hello"]: `not in ALLOWED_TRICKS` (frozenset) raises
        # TypeError out of submit_intent instead of rejecting.
        a, b = _make()
        b.heartbeat(0.0)
        b.update_voxels([], 0.0)
        b.update_pose(Pose(1, 1), 0.0)
        self.assertFalse(
            b.submit(Intent("trick", trick=["hello"], token=TOK), 0.0))
        self.assertNotIn("Trick", a.names())

    def test_BUG_restart_clears_coast_stand_immediate(self):
        # Stop initiated 0.05 (coast to 1.05), restart 0.06 clears
        # coast_until and unconfirmed stays False (was STOPPING), so
        # ack+stand at 0.08 actuates 0.08 s after a 0.4 m/s Move.
        # Suspected: restart duration is unmeasured, coast should
        # survive or ack should re-StopMove like fall/link path.
        a, b = _make()
        _drive(b, 0.0)
        b.submit(Intent("stop", token=TOK), 0.05)
        b.restart(0.06)
        self.assertTrue(b.acknowledge(0.07))
        b.submit(Intent("stand", token=TOK), 0.08)
        self.assertNotIn("StandUp", a.names())

    def test_BUG_move_send_failure_then_immediate_damp(self):
        # Move send fails: _speed reset, no coast/unconfirmed, no
        # StopMove attempt; estop 0.06 s after last successful
        # 0.4 m/s Move Damps immediately (dog may still be decaying).
        class Flaky(MockAdapter):
            fail_move = False

            def move(self, *x, **k):
                if self.fail_move:
                    raise RuntimeError("send fail")
                return super().move(*x, **k)

        a = Flaky()
        b = BodyD(a, geofence=FENCE, motion_token=TOK)
        b.set_deadman(True)
        _drive(b, 0.0)
        a.fail_move = True
        b.heartbeat(0.05)
        b.update_voxels([], 0.05)
        b.update_pose(Pose(1, 1), 0.05)
        b.submit(Intent("move", vx=0.4, token=TOK), 0.05)
        b.tick(0.05)
        a.fail_move = False
        b.estop(0.06)
        self.assertNotIn("Damp", a.names())


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""Cycle 1 Lane C: exhaustive reachable-state exploration of the
graded-stop / governor state machine (BodyD + Governor, mock only).

BFS over event sequences to bounded depth with abstract-state
deduplication. Abstract state = governor state + moving flag + latch
flags (needs_ack, pending graded-stop steps, stored intent) + the
input buckets that decide transitions (deadman, dashboard, pose
trusted/in-fence/fresh, heartbeat/voxel fresh, fallen, connected,
battery bucket, posture, bodyd alive, brain-dead timer bucket).

Invariants asserted on EVERY emission in EVERY reached state:
  * never Damp while motion is active (last Move not yet StopMove'd;
    pure-turn Move counts as motion), except that Damp is only ever
    emitted at standstill -- explicit ESTOP at standstill included;
  * never Move in fault/latched/stopping states, while fallen or
    disconnected, with ack pending, dashboard down (supervised),
    battery <= return threshold, pose untrusted/out-of-fence/stale,
    or from a damped/stand-down posture;
  * caps: |vx|,|vy| <= 0.6, hypot(vx,vy) <= 0.6, |vyaw| <= 0.8;
  * no Move without deadman + fresh heartbeat (<=300 ms) + fresh
    voxels (<=500 ms);
  * StandUp/Trick only from clean IDLE standstill with deadman,
    dashboard, trusted pose, battery above critical, link up, not
    fallen; graded-stop BalanceStand/StandDown steps never emit
    while fallen/disconnected or outside STOPPING/ESTOP;
  * no emission at all while bodyd is crashed;
  * latch hygiene: needs_ack only in HELD/LINK_LOST/FAULT/ESTOP,
    pending stop steps only in STOPPING/ESTOP, no stored move intent
    in a latched/stopping state, MOVING implies motion active,
    governor speed > 0 implies motion active;
  * a tick that observes a blocking condition (stale heartbeat /
    voxels / pose, deadman off, dashboard off, pose lost/out,
    battery low, obstacle, ack pending, damped posture) with a move
    intent in IDLE/MOVING leaves motion inactive;
  * liveness: from every visited abstract state, a scripted operator
    recovery (clear faults, ack, stop, stand, fresh move) reaches a
    stopped IDLE and then Move again -- no dead/latched-forever state.

Mock/sim only. Nothing here is proven on a real Go2 Air.
"""
import copy
import math
import os
import threading
import time
import unittest
from collections import Counter, deque

from patrol_os import BodyD, Intent, MockAdapter, Pose
from patrol_os.governor import (HEARTBEAT_STALE_S, MAX_SPEED, MAX_TURN,
                                VOXEL_STALE_S, AuditLog, Governor)
from patrol_os.obstacle import nearest_corridor_voxel, synthetic_wall

try:
    from patrol_os.governor import POSE_STALE_S
except ImportError:  # pose freshness not yet a governor constant
    POSE_STALE_S = 0.500

FENCE = [(-1, -1), (3, -1), (3, 3), (-1, 3)]
TOKEN = "local-only"
# Depth 11 reaches the abstract-state fixpoint (frontier == 0:
# every visited abstract state has been expanded); the test asserts
# saturation so a future state/alphabet change cannot silently
# shrink coverage. Env override exists only for tuning.
MAX_DEPTH = int(os.environ.get("LANE_C_DEPTH", "11"))
GOV_STATES = ("IDLE", "MOVING", "STOPPING", "HELD", "ESTOP",
              "LINK_LOST", "FAULT")
LATCHED = ("HELD", "LINK_LOST", "FAULT", "ESTOP")


class Node:
    __slots__ = ("adapter", "body", "t", "posture", "active", "path")

    def __init__(self, adapter, body, t, posture, active, path):
        self.adapter = adapter
        self.body = body
        self.t = t
        self.posture = posture      # unknown|standing|down|damped
        self.active = active        # Move emitted, no StopMove since
        self.path = path            # tuple of event names


def make_node(root):
    a = MockAdapter()
    b = BodyD(a, geofence=FENCE, motion_token=TOKEN)
    node = Node(a, b, 0.0, "unknown", False, (root,))
    if root == "ready":  # operator present, streams fresh at t=0
        b.set_deadman(True)
        b.heartbeat(0.0)
        b.update_voxels([], 0.0)
        b.update_pose(Pose(1, 1), 0.0)
    return node


def clone(node):
    """Fast exact snapshot: scalars shared (immutable), every mutable
    field copied; gate is stateful since Cycle 2 (ghost memory), so
    each branch gets its own gate restored from the parent snapshot."""
    a = object.__new__(MockAdapter)
    a.commands = list(node.adapter.commands)
    a._s = copy.copy(node.adapter._s)
    a._s.pose = copy.copy(node.adapter._s.pose)
    gov = object.__new__(Governor)
    for k, v in node.body.governor.__dict__.items():
        if k in ("_lock", "port", "audit"):
            continue
        gov.__dict__[k] = copy.copy(v) if isinstance(
            v, (list, dict, set)) else v
    gov.port = a
    from patrol_os.obstacle import ObstacleGate
    _g = node.body.governor.gate
    gov.gate = ObstacleGate(
        _g.sensor_latency_s, _g.command_latency_s, _g.brake_mps2,
        _g.base_margin_m, _g.slow_factor,
        clear_confirm_frames=_g.clear_confirm_frames,
        memory_ttl_frames=_g.memory_ttl_frames,
        memory_hold_frames=_g.memory_hold_frames,
        memory_creep_frames=_g.memory_creep_frames,
        collapse_ratio=_g.collapse_ratio,
        coherent_ratio=_g.coherent_ratio,
        clear_density_ratio=_g.clear_density_ratio,
        min_baseline_points=_g.min_baseline_points,
        popin_factor=_g.popin_factor,
        popin_hold_frames=_g.popin_hold_frames,
        creep_scale=_g.creep_scale,
        collapse_speed_cap_mps=_g.collapse_speed_cap_mps,
        memory_range_m=_g.memory_range_m)
    gov.gate.restore(_g.snapshot())
    gov._lock = threading.RLock()
    gov._intent = copy.copy(gov._intent) if gov._intent else None
    gov._pose = copy.copy(gov._pose)
    # AuditLog.clone(): new lock, copied entries/base/tamper, no DB
    # (Cycle 3 closing; hand-rolled clone missed _lock and broke BFS)
    gov.audit = node.body.governor.audit.clone()
    b = object.__new__(BodyD)
    b.__dict__.update(node.body.__dict__)  # dash latch fields too
    b._adapter = a
    b.governor = gov
    b.alive = node.body.alive
    return Node(a, b, node.t, node.posture, node.active, node.path)


def _age(tstamp, now):
    return math.inf if tstamp is None else now - tstamp


def _fresh(age, limit):
    return 0.0 <= age <= limit


def capture_env(node):
    gov = node.body.governor
    st = node.adapter.state()
    intent = gov._intent
    nearest = nearest_corridor_voxel(gov._voxels)
    return {
        "t": node.t, "state": gov.state, "needs_ack": gov._needs_ack,
        "steps": tuple(n for _, n in gov._stop_steps),
        "intent": getattr(intent, "kind", None),
        "deadman": gov._deadman, "dashboard": gov._dashboard_ok,
        "pose_trusted": gov._pose_trusted,
        "pose_in_fence": gov._geofence_ok(),
        "hb_fresh": _fresh(_age(gov._heartbeat_t, node.t),
                           HEARTBEAT_STALE_S),
        "voxel_fresh": _fresh(_age(gov._voxel_t, node.t), VOXEL_STALE_S),
        "pose_fresh": _fresh(_age(gov._pose_t, node.t), POSE_STALE_S),
        "obstacle_near": nearest is not None and nearest <= 0.5,
        "fallen": st.fallen, "connected": st.connected,
        "battery": st.battery_pct, "alive": node.body.alive,
        "posture": node.posture, "active": node.active,
        "speed": gov._speed,
    }


def apply_event(node, name):
    """Mutate inputs, capture env, then act. Returns (env, new_cmds)."""
    b, a, gov = node.body, node.adapter, node.body.governor
    before = len(a.commands)
    act = None
    if name.startswith("tick"):
        node.t += {"tick0": 0.0, "tick006": 0.06, "tick035": 0.35,
                   "tick06": 0.6, "tick22": 2.2, "tick32": 3.2}[name]
        act = lambda: b.tick(node.t)
    elif name == "refresh_all":
        b.heartbeat(node.t); b.update_voxels([], node.t)
        b.update_pose(Pose(1, 1), node.t)
    elif name == "heartbeat":
        b.heartbeat(node.t)
    elif name == "voxels":
        b.update_voxels([], node.t)
    elif name == "obstacle":
        b.update_voxels(synthetic_wall(0.4), node.t)
    elif name == "pose_in":
        b.update_pose(Pose(1, 1), node.t)
    elif name == "pose_out":
        b.update_pose(Pose(10, 10), node.t)
    elif name == "pose_lost":
        b.update_pose(Pose(1, 1), node.t, trusted=False)
    elif name == "deadman_on":
        b.set_deadman(True)
    elif name == "deadman_off":
        b.set_deadman(False)
    elif name == "dashboard_on":
        b.set_dashboard(True)
    elif name == "dashboard_off":
        b.set_dashboard(False)
    elif name == "fall_on":
        a.set_fallen(True)
    elif name == "fall_off":
        a.set_fallen(False)
    elif name == "link_down":
        a.set_connected(False)
    elif name == "link_up":
        a.set_connected(True)
    elif name == "battery_ok":
        a.set_battery(100)
    elif name == "battery_low":
        a.set_battery(25)
    elif name == "battery_crit":
        a.set_battery(10)
    elif name == "move":
        act = lambda: b.submit(Intent("move", vx=0.4, token=TOKEN), node.t)
    elif name == "move_turn":
        act = lambda: b.submit(
            Intent("move", vyaw=0.8, token=TOKEN), node.t)
    elif name == "move_diag":
        act = lambda: b.submit(
            Intent("move", vx=9, vy=9, vyaw=9, token=TOKEN), node.t)
    elif name == "stop":
        act = lambda: b.submit(Intent("stop"), node.t)
    elif name == "sit":
        act = lambda: b.submit(Intent("sit"), node.t)
    elif name == "stand":
        act = lambda: b.submit(Intent("stand", token=TOKEN), node.t)
    elif name == "trick":
        act = lambda: b.submit(
            Intent("trick", trick="hello", token=TOKEN), node.t)
    elif name == "estop":
        act = lambda: b.estop(node.t)
    elif name == "ack":
        act = lambda: b.acknowledge(node.t)
    elif name == "crash":
        act = lambda: b.crash()
    elif name == "restart":
        act = lambda: b.restart(node.t)
    else:  # pragma: no cover - alphabet is fixed below
        raise AssertionError(name)
    env = capture_env(node)
    if act is not None:
        act()
    return env, a.commands[before:]


EVENTS = (
    "tick0", "tick006", "tick035", "tick06", "tick22", "tick32",
    "refresh_all", "heartbeat", "voxels", "obstacle",
    "pose_in", "pose_out", "pose_lost",
    "move", "move_turn", "move_diag", "stop", "sit", "stand", "trick",
    "deadman_on", "deadman_off", "dashboard_on", "dashboard_off",
    "fall_on", "fall_off", "link_down", "link_up",
    "battery_ok", "battery_low", "battery_crit",
    "estop", "ack", "crash", "restart",
)


def check_emissions(node, name, env, cmds):
    """Validate new commands against env; update posture/active."""
    bad = []
    for cmd, args in cmds:
        if not env["alive"]:
            bad.append(f"{cmd} emitted while bodyd crashed")
        if cmd == "Move":
            vx, vy, vyaw = args
            if not all(math.isfinite(v) for v in args):
                bad.append(f"Move non-finite {args}")
            if abs(vx) > MAX_SPEED + 1e-9 or abs(vy) > MAX_SPEED + 1e-9:
                bad.append(f"Move per-axis cap exceeded {args}")
            if math.hypot(vx, vy) > MAX_SPEED + 1e-9:
                bad.append(f"Move magnitude cap exceeded {args}")
            if abs(vyaw) > MAX_TURN + 1e-9:
                bad.append(f"Move turn cap exceeded {args}")
            for cond, msg in (
                    (env["deadman"], "deadman off"),
                    (env["hb_fresh"], "heartbeat stale"),
                    (env["voxel_fresh"], "voxels stale"),
                    (env["pose_fresh"], "pose stale"),
                    (env["pose_trusted"], "pose untrusted"),
                    (env["pose_in_fence"], "pose out of fence"),
                    (env["dashboard"], "dashboard disconnected"),
                    (env["battery"] > 30, "battery <= return"),
                    (not env["fallen"], "fallen"),
                    (env["connected"], "link down"),
                    (env["state"] in ("IDLE", "MOVING"),
                     f"state {env['state']}"),
                    (not env["needs_ack"], "ack pending"),
                    (not env["steps"], "stop steps pending"),
                    (env["posture"] in ("unknown", "standing"),
                     f"posture {env['posture']}")):
                if not cond:
                    bad.append(f"Move emitted with {msg}")
            node.active = True
            node.posture = "standing"
        elif cmd == "Damp":
            if node.active:
                bad.append("Damp emitted while motion active")
            node.active = False
            node.posture = "damped"
        elif cmd == "StopMove":
            node.active = False
        elif cmd == "StandDown":
            if env["fallen"] or not env["connected"]:
                bad.append("StandDown while fallen/disconnected")
            if env["state"] not in ("STOPPING", "ESTOP"):
                bad.append(f"StandDown outside graded stop ({env['state']})")
            node.active = False
            node.posture = "down"
        elif cmd in ("StandUp", "BalanceStand", "Trick"):
            graded = cmd == "BalanceStand" and env["state"] in (
                "STOPPING", "ESTOP")
            if graded:
                if env["fallen"] or not env["connected"]:
                    bad.append("graded BalanceStand while fallen/disconnected")
            else:
                for cond, msg in (
                        (env["state"] == "IDLE", f"state {env['state']}"),
                        (not env["needs_ack"], "ack pending"),
                        (not node.active, "motion active"),
                        (env["deadman"], "deadman off"),
                        (env["dashboard"], "dashboard disconnected"),
                        (env["pose_trusted"], "pose untrusted"),
                        (env["battery"] > 15, "battery critical"),
                        (not env["fallen"], "fallen"),
                        (env["connected"], "link down")):
                    if not cond:
                        bad.append(f"{cmd} emitted with {msg}")
                if cmd == "Trick" and env["posture"] not in (
                        "unknown", "standing"):
                    bad.append(f"Trick from posture {env['posture']}")
            if cmd != "Trick":
                node.posture = "standing"
        else:
            bad.append(f"unknown command {cmd}")
    return bad


def check_state(node, name, env):
    gov = node.body.governor
    bad = []
    if gov.state not in GOV_STATES:
        bad.append(f"unknown governor state {gov.state!r}")
    if gov._needs_ack and gov.state not in LATCHED:
        bad.append(f"needs_ack in non-latched state {gov.state}")
    if gov._stop_steps and gov.state not in ("STOPPING", "ESTOP"):
        bad.append(f"stop steps pending in {gov.state}")
    if gov.state in LATCHED + ("STOPPING",) and getattr(
            gov._intent, "kind", None) == "move":
        bad.append(f"stored move intent in {gov.state}")
    if gov.state == "MOVING" and not node.active:
        bad.append("state MOVING but motion inactive")
    if gov._speed > 0.01 and not node.active:
        bad.append(f"governor speed {gov._speed} but motion inactive")
    if node.posture in ("down", "damped") and node.active:
        bad.append(f"posture {node.posture} but motion active")
    if name.startswith("tick") and env["alive"]:
        if env["fallen"] and gov.state != "FAULT":
            bad.append(f"tick while fallen left state {gov.state}")
        if not env["fallen"] and not env["connected"] \
                and gov.state != "LINK_LOST":
            bad.append(f"tick while link down left state {gov.state}")
        blocking = (not env["hb_fresh"] or not env["voxel_fresh"]
                    or not env["pose_fresh"] or not env["deadman"]
                    or not env["dashboard"] or not env["pose_trusted"]
                    or not env["pose_in_fence"] or env["battery"] <= 30
                    or env["needs_ack"] or env["obstacle_near"]
                    or env["posture"] in ("down", "damped"))
        # Fall/link ticks are exempt: no StopMove can be confirmed,
        # motion stays honestly unconfirmed until operator recovery.
        if blocking and env["intent"] == "move" \
                and env["state"] in ("IDLE", "MOVING") and node.active \
                and not env["fallen"] and env["connected"]:
            bad.append("tick with blocking condition left motion active")
    return bad


def abstract_key(node, env=None):
    """Governor state + moving flag + latch flags, per Lane C spec,
    plus posture / fault / battery buckets that decide transitions.
    Input buckets (deadman, dashboard, pose, stream freshness) are
    deliberately NOT in the key: they are re-created by setter/tick
    events from any visited node, and including them makes the
    product space explode (78k states by depth 5) without adding
    governor-state coverage. Abstraction caveat in the report."""
    gov = node.body.governor
    env = env if env is not None else capture_env(node)
    intent = gov._intent
    if intent is None:
        intent_class = None
    elif intent.kind != "move":
        intent_class = intent.kind
    else:
        intent_class = ("move", bool(intent.vx or intent.vy),
                        bool(intent.vyaw))
    battery_bucket = (0 if env["battery"] <= 15
                      else 1 if env["battery"] <= 30 else 2)
    return (gov.state, node.active, gov._needs_ack, env["steps"],
            intent_class, node.posture, env["alive"], env["fallen"],
            env["connected"], battery_bucket, gov._speed > 0.01)


def recovery_probe(node):
    """Operator recovery from a visited state: must reach stopped
    IDLE, then stand + Move again. Returns list of failures."""
    n = clone(node)
    bad = []

    def step(name):
        env, cmds = apply_event(n, name)
        for msg in check_emissions(n, name, env, cmds):
            bad.append(f"recovery {name}: {msg}")
        return cmds

    if not n.body.alive:
        step("restart")
    step("stop")               # clear any live move intent first
    for name in ("fall_off", "link_up", "battery_ok", "dashboard_on",
                 "deadman_on", "pose_in", "refresh_all"):
        step(name)
    step("tick006")            # reconnect -> HELD, steps progress
    step("ack")
    step("tick32")             # finish graded steps
    step("ack")                # ESTOP/HELD/FAULT latch clears now
    if n.active:
        step("stop")           # e.g. link/fall left motion un-stopped
        step("tick32")
    gov = n.body.governor
    if gov.state != "IDLE" or n.active or gov._needs_ack \
            or gov._stop_steps or gov._speed > 0.01:
        bad.append(f"recovery did not reach stopped IDLE "
                   f"(state={gov.state} active={n.active} "
                   f"ack={gov._needs_ack} steps={gov._stop_steps} "
                   f"speed={gov._speed})")
        return bad
    step("stand")
    step("refresh_all")
    step("move")
    cmds = step("tick006")
    if "Move" not in [c for c, _ in cmds] or gov.state != "MOVING":
        bad.append(f"recovery did not regain Move (state={gov.state})")
    return bad


def explore(max_depth=MAX_DEPTH):
    started = time.monotonic()
    visited = {}
    queue = deque()
    violations = []
    violation_count = 0
    violation_kinds = Counter()
    violation_first = {}
    recovery_failures = []
    recovery_failure_count = 0
    recovery_kinds = Counter()
    recovery_first = {}
    probes = 0
    transitions = 0
    gov_states = set()
    from_state_events = set()
    frontier = 0
    for root in ("ready", "pristine"):
        node = make_node(root)
        key = abstract_key(node)
        if key not in visited:
            visited[key] = node.path
            queue.append((node, 0))
            gov_states.add(node.body.governor.state)
            probes += 1
            for msg in recovery_probe(node):
                recovery_failure_count += 1
                recovery_kinds[msg] += 1
                recovery_first.setdefault(msg, node.path)
                if len(recovery_failures) < 200:
                    recovery_failures.append((node.path, msg))
    while queue:
        node, depth = queue.popleft()
        if depth >= max_depth:
            frontier += 1
            continue
        for name in EVENTS:
            child = clone(node)
            child.path = node.path + (name,)
            env, cmds = apply_event(child, name)
            transitions += 1
            from_state_events.add((env["state"], name))
            for msg in check_emissions(child, name, env, cmds) \
                    + check_state(child, name, env):
                violation_count += 1
                violation_kinds[msg] += 1
                violation_first.setdefault(msg, child.path)
                if len(violations) < 200:
                    violations.append((child.path, msg))
            gov_states.add(child.body.governor.state)
            key = abstract_key(child, capture_env(child))
            if key not in visited:
                visited[key] = child.path
                queue.append((child, depth + 1))
                if os.environ.get("LANE_C_PROGRESS") \
                        and len(visited) % 2000 == 0:
                    print(f"  visited={len(visited)} depth={depth+1} "
                          f"queue={len(queue)} "
                          f"t={time.monotonic()-started:.1f}s", flush=True)
                gov = child.body.governor
                interesting = (
                    gov.state != "IDLE" or child.active or gov._needs_ack
                    or gov._stop_steps or not child.body.alive
                    or child.posture in ("down", "damped")
                    or child.adapter.state().fallen
                    or not child.adapter.state().connected
                    or child.adapter.state().battery_pct <= 30)
                if interesting:
                    probes += 1
                    for msg in recovery_probe(child):
                        recovery_failure_count += 1
                        recovery_kinds[msg] += 1
                        recovery_first.setdefault(msg, child.path)
                        if len(recovery_failures) < 200:
                            recovery_failures.append((child.path, msg))
    return {
        "visited": len(visited), "transitions": transitions,
        "gov_states": gov_states, "frontier": frontier,
        "from_state_events": from_state_events,
        "violations": violations, "violation_count": violation_count,
        "recovery_failures": recovery_failures,
        "recovery_failure_count": recovery_failure_count,
        "probes": probes,
        "violation_kinds": violation_kinds,
        "violation_first": violation_first,
        "recovery_kinds": recovery_kinds,
        "recovery_first": recovery_first,
        "wall_s": time.monotonic() - started,
        "max_depth": max_depth, "alphabet": len(EVENTS),
    }


class TestExhaustiveStateMachine(unittest.TestCase):
    def test_bfs_exploration_invariants_and_liveness(self):
        r = explore()
        print(f"\n[Lane C BFS] depth<={r['max_depth']} "
              f"alphabet={r['alphabet']} abstract_states={r['visited']} "
              f"transitions={r['transitions']} frontier={r['frontier']} "
              f"gov_states={sorted(r['gov_states'])} "
              f"recovery_probes={r['probes']} wall={r['wall_s']:.2f}s")
        shown = r["violations"][:20]
        self.assertEqual(
            r["violation_count"], 0,
            "unsafe reachable states:\n" + "\n".join(
                f"  {' -> '.join(p)}: {m}" for p, m in shown))
        self.assertEqual(
            r["recovery_failure_count"], 0,
            "dead/unrecoverable states:\n" + "\n".join(
                f"  {' -> '.join(p)}: {m}"
                for p, m in r["recovery_failures"][:20]))
        self.assertEqual(r["gov_states"], set(GOV_STATES))
        # Guard against the alphabet/depth silently shrinking.
        # (Reviewer fix, Cycle 1: posture unknown after restart/link
        # loss made ack->Move states unreachable; space shrank
        # 1368/47880 -> 1272/44520, still frontier 0, 0 violations.)
        self.assertGreaterEqual(r["visited"], 1200)
        self.assertGreaterEqual(r["transitions"], 42000)
        self.assertEqual(r["frontier"], 0,
                         "abstract space not saturated at MAX_DEPTH")


def ready():
    a = MockAdapter()
    b = BodyD(a, geofence=FENCE, motion_token=TOKEN)
    b.set_deadman(True)
    b.heartbeat(0.0); b.update_voxels([], 0.0); b.update_pose(Pose(1, 1), 0.0)
    return a, b


def drive(b, t, **kw):
    b.heartbeat(t); b.update_voxels([], t); b.update_pose(Pose(1, 1), t)
    b.submit(Intent("move", token=TOKEN, **kw), t)
    return b.tick(t)


class TestLaneCRegressions(unittest.TestCase):
    """Minimal sequences for each unsafe reachable state Lane C found."""

    def test_pure_turn_estop_is_graded_not_damp(self):
        a, b = ready()
        drive(b, 0.0, vyaw=0.8)  # turning in place: _speed was 0
        self.assertEqual(a.names()[-1], "Move")
        b.estop(0.1)
        self.assertEqual(a.names()[-1], "StopMove")
        self.assertNotIn("Damp", a.names())

    def test_no_move_same_tick_as_graded_damp(self):
        a, b = ready()
        drive(b, 0.0, vx=0.4)
        b.submit(Intent("stop"), 0.1)
        drive(b, 0.2, vx=0.4)  # intent stored during STOPPING
        for t in (0.3, 2.2):
            b.heartbeat(t); b.update_voxels([], t); b.update_pose(Pose(1, 1), t)
            b.tick(t)
        b.heartbeat(2.7); b.update_voxels([], 2.7)
        b.update_pose(Pose(1, 1), 2.7)
        b.tick(2.7)  # Damp due: must not Move in the same tick
        self.assertEqual(a.names()[-1], "Damp")
        self.assertEqual(a.names().count("Move"), 1)

    def test_stop_intent_does_not_clear_estop(self):
        a, b = ready()
        b.estop(0.0)
        self.assertEqual(b.governor.state, "ESTOP")
        b.submit(Intent("stop"), 0.1)
        b.tick(3.0)
        self.assertEqual(b.governor.state, "ESTOP")
        self.assertEqual(a.names(), ["Damp"])  # no BalanceStand revival
        b.acknowledge(3.1)  # human ack is the ESTOP reset path
        self.assertEqual(b.governor.state, "IDLE")

    def test_deadman_off_at_standstill_no_damp_no_latch(self):
        a, b = ready()
        b.set_deadman(False)
        drive(b, 0.0, vx=0.4)
        self.assertNotIn("Damp", a.names())
        self.assertNotEqual(b.governor.state, "ESTOP")
        b.set_deadman(True)
        drive(b, 0.1, vx=0.4)
        self.assertEqual(a.names()[-1], "Move")

    def test_fall_and_link_cancel_pending_stop_steps(self):
        for fault in ("fall", "link"):
            a, b = ready()
            drive(b, 0.0, vx=0.4)
            b.submit(Intent("stop"), 0.1)
            if fault == "fall":
                a.set_fallen(True)
            else:
                a.set_connected(False)
            b.tick(0.3)
            b.tick(3.0)
            self.assertNotIn("BalanceStand", a.names(), fault)
            self.assertNotIn("StandDown", a.names(), fault)
            self.assertIn(b.governor.state, ("FAULT", "LINK_LOST"))

    def test_no_stale_intent_resume_after_link_or_geofence_ack(self):
        a, b = ready()
        drive(b, 0.0, vx=0.4)
        a.set_connected(False); b.tick(0.1)
        a.set_connected(True); b.tick(0.2)
        b.acknowledge(0.3)
        b.heartbeat(0.3); b.update_voxels([], 0.3)
        b.update_pose(Pose(1, 1), 0.3)
        b.tick(0.3)  # no fresh intent: must not resume the old one
        self.assertEqual(a.names().count("Move"), 1)

    def test_stand_trick_blocked_when_fault_present_pre_tick(self):
        for setup in (lambda a, b: a.set_fallen(True),
                      lambda a, b: a.set_connected(False),
                      lambda a, b: b.set_dashboard(False),
                      lambda a, b: a.set_battery(10),
                      lambda a, b: b.update_pose(Pose(1, 1), 0.0,
                                                 trusted=False),
                      lambda a, b: b.set_deadman(False)):
            a, b = ready()
            setup(a, b)
            b.submit(Intent("stand", token=TOKEN), 0.1)
            b.submit(Intent("trick", trick="hello", token=TOKEN), 0.1)
            self.assertEqual(a.names(), [])

    def test_pose_stale_blocks_move(self):
        a, b = ready()
        drive(b, 0.0, vx=0.4)
        # Heartbeat + voxels refreshed, pose left to age past 500 ms.
        b.heartbeat(1.0); b.update_voxels([], 1.0)
        b.submit(Intent("move", vx=0.4, token=TOKEN), 1.0)
        b.tick(1.0)
        self.assertEqual(a.names().count("Move"), 1)

    def test_move_after_damp_requires_stand_first(self):
        a, b = ready()
        b.estop(0.0)
        b.acknowledge(0.1)
        drive(b, 0.2, vx=0.4)  # damped posture: Move must not emit
        self.assertNotIn("Move", a.names())
        b.submit(Intent("stand", token=TOKEN), 0.3)
        drive(b, 0.4, vx=0.4)
        self.assertEqual(a.names()[-1], "Move")

    def test_restart_cancels_pending_steps_and_speed(self):
        a, b = ready()
        drive(b, 0.0, vx=0.4)
        b.submit(Intent("stop"), 0.1)
        b.crash(); b.restart(0.2)
        b.tick(3.0)
        self.assertNotIn("BalanceStand", a.names())
        self.assertEqual(b.governor.state, "HELD")


if __name__ == "__main__":
    unittest.main()

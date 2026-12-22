"""Simulation scenarios (Lane C): yard, intruder, rain abort,
low battery, link loss — each producing an event timeline + report.

Every scenario drives the REAL stack in-process (BodyD -> Governor ->
MockAdapter, RouteFollower/SimOdometry, PerceptionPolicy,
BatteryBehavior) at 20 Hz sim time. Nothing here holds a real
adapter, changes a cap, or weakens a latch: motion still only ever
leaves through the governor, and RealWebRTCAdapter is never touched.

Honesty rules:
- SIM/MOCK ONLY (timeline.SIM_LABEL on every result/report).
  "expectation_met" means the *simulation* behaved as the scenario
  script expected — it is not a hardware claim of any kind.
- Injected signals are labelled as injected: the rain signal is an
  external-input stub (no rain sensor exists in this repo), battery
  drain is an arbitrary sim rate (not a measured pack curve), the
  intruder is a scripted Detection (no camera, no identity, D-002),
  link loss flips the mock's connected flag (real dog behaviour on
  link loss is UNMEASURED, runbook T8).
- Tokens (motion/ack) are generated per run, used in-process only,
  and never recorded in timelines, metrics, or reports.

Run: python3 -m patrol_os.scenarios [--all | NAME]
     [--format text|markdown|json] [--seed N]
"""
import argparse
import json
import math
from dataclasses import dataclass

from .behaviors import BatteryBehavior
from .bodyd import BodyD, generate_motion_token
from .follower import RouteFollower, SimOdometry
from .governor import MAX_SPEED, MAX_TURN
from .perception import Detection, PerceptionPolicy, apply_to_intent
from .port import Intent, MockAdapter
from .timeline import SIM_LABEL, EventTimeline, build_report

DT = 0.05                      # 20 Hz, matches governor MOVE_HZ
YARD_FENCE = [(-2.0, -2.0), (5.0, -2.0), (5.0, 5.0), (-2.0, 5.0)]
YARD_WAYPOINTS = [(3.0, 0.0), (3.0, 3.0), (0.0, 3.0), (0.0, 0.0)]
YARD_TAGS = [(0.0, 0.0, "dock"), (3.0, 3.0, "tag-ne")]


@dataclass
class ScenarioResult:
    name: str
    outcome: str
    expectation_met: bool       # sim expectation only, see docstring
    final_state: str
    metrics: dict
    timeline: EventTimeline
    report: object              # timeline.PatrolReport
    label: str = SIM_LABEL

    def to_dict(self):
        return {"label": self.label, "scenario": self.name,
                "outcome": self.outcome,
                "expectation_met": self.expectation_met,
                "final_state": self.final_state,
                "metrics": self.metrics,
                "report": self.report.to_dict()}


class _Rig:
    """One mock dog + brain, stepped at 20 Hz, timeline-recording."""

    def __init__(self, seed=7, battery_pct=90.0):
        self.adapter = MockAdapter(battery_pct=battery_pct)
        self._token = generate_motion_token()  # never recorded
        self.body = BodyD(self.adapter, geofence=list(YARD_FENCE),
                          motion_token=self._token,
                          perception_policy=PerceptionPolicy())
        self.body.set_deadman(True)
        self.odom = SimOdometry(seed=seed, drift_rate=0.05)
        self.follower = RouteFollower(list(YARD_WAYPOINTS),
                                      tags=list(YARD_TAGS),
                                      token=self._token)
        self.timeline = EventTimeline()
        self.moves = 0
        self.move_times = []
        self.distance_m = 0.0
        self.max_speed = 0.0
        self.max_turn = 0.0
        self.cap_violations = 0
        self.min_battery_at_move = None
        self.states_visited = [self.body.governor.state]
        self._last_state = self.body.governor.state
        self._last_wp_idx = self.follower.idx
        self._last_tag_fixes = 0
        self._last_perception = None
        self._alert_cursor = 0
        self._audit_cursor = 0
        self._last_audit_event = None   # (kind, detail, t)
        self.audit_events_suppressed = 0
        self.alerts_suppressed = 0
        self.commands_suppressed = 0
        self._last_alert_event = None
        self._last_command_event = None
        # Governor posture, tracked brain-side: adapter.standing is
        # mock truth and stays True through link loss, while the
        # governor (correctly) treats posture as unknown after it.
        self.posture_standing = True
        self.decision = None
        self.t = 0.0

    # -- brain-side helpers (intents only; governor decides) --
    def stand(self, t):
        return self.body.submit(Intent("stand", token=self._token), t)

    def stop_intent(self, t):
        return self.body.submit(Intent("stop", token=self._token), t)

    def ack(self, t):
        """Operator ack, in-process sim only; token never recorded."""
        return self.body.acknowledge(
            t, token=self.body.governor.ack_token, source="operator")

    def event(self, t, kind, detail, severity="info",
              source="scenario", data=None):
        return self.timeline.record(t, kind, detail,
                                    severity=severity, source=source,
                                    data=data)

    def step(self, t, detections=(), submit_intent=True,
             intent_override=None):
        """One 20 Hz tick: heartbeat, voxels, pose, perception,
        intent, governor tick; then observe + record what happened."""
        self.t = t
        body, adapter = self.body, self.adapter
        body.heartbeat(t)
        body.update_voxels([], t)          # empty synthetic voxel frame
        body.update_pose(self.odom.est, t, drift_m=self.odom.drift_m)
        self.decision = body.update_perception(
            list(detections), t, t)
        if submit_intent:
            intent = intent_override
            if intent is None:
                intent = apply_to_intent(
                    self.follower.intent(self.odom), self.decision)
            body.submit(intent, t)
        before = len(adapter.commands)
        state = body.tick(t)
        for name, args in adapter.commands[before:]:
            if name == "Move":
                vx, vy, vyaw = args
                self.moves += 1
                self.move_times.append(t)
                speed = math.hypot(vx, vy)
                self.distance_m += speed * DT
                self.max_speed = max(self.max_speed, speed)
                self.max_turn = max(self.max_turn, abs(vyaw))
                if speed > MAX_SPEED + 1e-9 \
                        or abs(vyaw) > MAX_TURN + 1e-9:
                    self.cap_violations += 1
                batt = adapter.state().battery_pct
                self.min_battery_at_move = batt if \
                    self.min_battery_at_move is None else min(
                        self.min_battery_at_move, batt)
                self.odom.step(vx, vy, vyaw, DT)
                adapter.teleport(self.odom.true.x, self.odom.true.y,
                                 self.odom.true.yaw)
            else:
                if name in ("Damp", "StandDown"):
                    self.posture_standing = False
                elif name == "StandUp":
                    self.posture_standing = True
                last = self._last_command_event
                if last is not None and last[0] == name \
                        and t - last[1] < 2.0:
                    self.commands_suppressed += 1
                else:
                    self._last_command_event = (name, t)
                    self.event(t, "command", name, source="governor")
        self._observe(t, state)
        return state

    def _observe(self, t, state):
        if state != self._last_state:
            self.event(t, "state", f"{self._last_state} -> {state}",
                       severity=("fault" if state in
                                 ("FAULT", "LINK_LOST", "ESTOP")
                                 else "info"),
                       source="governor",
                       data={"from": self._last_state, "to": state})
            self.states_visited.append(state)
            self._last_state = state
            if state in ("LINK_LOST", "FAULT"):
                self.posture_standing = False
        if self.follower.idx != self._last_wp_idx:
            self._last_wp_idx = self.follower.idx
            self.event(t, "waypoint",
                       f"reached waypoint {self.follower.idx}/"
                       f"{len(self.follower.waypoints)}",
                       source="follower")
        if len(self.follower.tag_fixes) != self._last_tag_fixes:
            self._last_tag_fixes = len(self.follower.tag_fixes)
            self.event(t, "tag-fix",
                       f"AprilTag-style pose reset "
                       f"({self.follower.tag_fixes[-1]}), drift "
                       f"{self.odom.drift_m:.3f} m (sim)",
                       source="follower")
        action = getattr(self.decision, "action", None)
        if action is not None and action != self._last_perception:
            self._last_perception = action
            self.event(t, "perception",
                       f"{action}: {self.decision.reason}",
                       severity=("stop" if action == "stop" else
                                 "alert" if action in
                                 ("alert", "slow") else "info"),
                       source="perception",
                       data={"action": action,
                             "persons": self.decision.persons})
        alerts = self.body.governor.alerts
        while self._alert_cursor < len(alerts):
            at, msg = alerts[self._alert_cursor]
            self._alert_cursor += 1
            last = self._last_alert_event
            if last is not None and last[0] == msg \
                    and at - last[1] < 2.0:
                self.alerts_suppressed += 1
                continue
            self._last_alert_event = (msg, at)
            self.event(at, "alert", msg, severity="alert",
                       source="governor")
        # Significant audit entries, coalescing identical repeats
        # inside 2 s (counted as suppressed, never silently lost).
        entries = self.body.governor.audit.entries
        while self._audit_cursor < len(entries):
            e = entries[self._audit_cursor]
            self._audit_cursor += 1
            if e["kind"] not in ("stop", "estop", "reject", "ack",
                                 "ack-refused", "port-error"):
                continue
            key = (e["kind"], e["detail"])
            last = self._last_audit_event
            if last is not None and last[0] == key \
                    and e["t"] - last[1] < 2.0:
                self.audit_events_suppressed += 1
                continue
            self._last_audit_event = (key, e["t"])
            self.event(e["t"] if e["t"] >= 0 else None,
                       f"audit:{e['kind']}", e["detail"],
                       severity=("fault" if e["kind"] in
                                 ("estop", "port-error") else
                                 "stop" if e["kind"] == "stop"
                                 else "info" if e["kind"] == "ack"
                                 else "warn"),
                       source="audit")

    def moves_between(self, t0, t1):
        return sum(1 for mt in self.move_times if t0 <= mt < t1)

    def finish(self, name, outcome, expectation_met, facts,
               extra_metrics=None):
        gov = self.body.governor
        metrics = {
            "sim_seconds": round(self.t, 2),
            "moves": self.moves,
            "distance_m": round(self.distance_m, 3),
            "max_speed_mps": round(self.max_speed, 4),
            "max_turn_radps": round(self.max_turn, 4),
            "cap_violations": self.cap_violations,
            "caps_mps_radps": [MAX_SPEED, MAX_TURN],
            "min_battery_at_move_pct": self.min_battery_at_move,
            "states_visited": list(self.states_visited),
            "commands": {n: self.adapter.names().count(n)
                         for n in sorted(set(self.adapter.names()))},
            "audit_entries": len(gov.audit.entries),
            "audit_ok": gov.audit.verify_chain(),
            "audit_events_suppressed": self.audit_events_suppressed,
            "alerts_suppressed": self.alerts_suppressed,
            "commands_suppressed": self.commands_suppressed,
            "final_drift_m": round(self.odom.drift_m, 3),
            "tag_fixes": list(self.follower.tag_fixes),
            "route_done": self.follower.done,
        }
        if extra_metrics:
            metrics.update(extra_metrics)
        self.event(self.t, "motion-peaks",
                   f"peak commanded speed {self.max_speed:.3f} m/s, "
                   f"turn {self.max_turn:.3f} rad/s over "
                   f"{self.moves} Move commands (sim)",
                   data={"peak_speed_mps": round(self.max_speed, 4),
                         "peak_turn_radps": round(self.max_turn, 4)})
        self.event(self.t, "scenario-end",
                   f"{name}: {outcome} "
                   f"(expectation_met={expectation_met}, sim only)",
                   severity="info")
        report = build_report(
            self.timeline, title=f"scenario {name}",
            outcome=outcome,
            facts={**facts, "expectation_met_sim_only":
                   expectation_met, **metrics})
        return ScenarioResult(
            name=name, outcome=outcome,
            expectation_met=bool(expectation_met),
            final_state=gov.state, metrics=metrics,
            timeline=self.timeline, report=report)


def _ticks(max_s):
    return [round(i * DT, 10) for i in range(int(max_s / DT) + 1)]


def _start(rig, name, detail):
    rig.event(0.0, "scenario-start", f"{name}: {detail}")
    rig.stand(0.0)


# ------------------------------------------------------------------
def scenario_yard_patrol(seed=7):
    """Full yard loop: 4 waypoints, tag resets, graded stop at dock."""
    rig = _Rig(seed=seed)
    _start(rig, "yard_patrol",
           "4-waypoint yard loop inside geofence, clear perception")
    stopped_at = None
    for t in _ticks(120):
        rig.step(t, submit_intent=stopped_at is None)
        if rig.follower.done and stopped_at is None:
            stopped_at = t
            rig.event(t, "route-complete",
                      "all waypoints reached; follower stop intent "
                      "started the graded stop")
        if stopped_at is not None \
                and rig.body.governor.state == "IDLE" \
                and "Damp" in rig.adapter.names():
            break
    met = (rig.follower.done and rig.moves > 0
           and rig.cap_violations == 0
           and rig.body.governor.state == "IDLE"
           and "Damp" in rig.adapter.names()
           and len(rig.follower.tag_fixes) >= 2)
    return rig.finish(
        "yard_patrol",
        "route-complete" if rig.follower.done else "route-incomplete",
        met,
        {"yard": "synthetic 3x3 m loop, fence -2..5 m",
         "unknowns": "real drift/voxel rate/latency UNKNOWN (T0-T11)"})


def scenario_intruder(seed=7):
    """Scripted person in stop zone mid-patrol: alert -> confirmed
    stop -> person leaves -> re-stand -> resume. Count/zone only,
    no identity (D-002); detection is scripted, not a camera."""
    rig = _Rig(seed=seed)
    _start(rig, "intruder",
           "scripted person Detection at 1.0 m from t=4s to t=9s")
    person = [Detection("person", 0.9, (0.4, 0.2, 0.2, 0.5),
                        distance_m=1.0)]
    phase = "patrol"
    stop_confirmed_t = cleared_t = resumed_t = None
    last_stand_try = -10.0
    for t in _ticks(150):
        present = 4.0 <= t < 9.0
        if present and phase == "patrol":
            phase = "intruder"
            rig.event(t, "intruder-present",
                      "scripted person in stop zone (1.0 m); "
                      "count only, no identity",
                      severity="alert", source="scenario",
                      data={"persons": 1, "distance_m": 1.0})
        if not present and phase == "intruder":
            phase = "clearing"
            cleared_t = t
            rig.event(t, "intruder-cleared",
                      "scripted person gone; clear-hold must pass "
                      "before resume", source="scenario")
        # While perception says stop, brain submits nothing new
        # (BodyD hold + first stop intent already stopped the dog);
        # resubmitting stop every tick would only spam the audit.
        submit = not (phase in ("intruder", "clearing")
                      and getattr(rig.decision, "action", None)
                      == "stop")
        if phase == "clearing" \
                and getattr(rig.decision, "action", None) == "clear" \
                and rig.body.governor.state == "IDLE" \
                and not rig.posture_standing \
                and t - last_stand_try >= 1.0:
            last_stand_try = t
            if rig.stand(t):
                rig.event(t, "resume-stand",
                          "operator/brain re-stand after intruder "
                          "stop (graded stop had damped the dog)")
                phase = "resumed"
        moves_before = rig.moves
        rig.step(t, detections=person if present else (),
                 submit_intent=submit)
        if stop_confirmed_t is None \
                and getattr(rig.decision, "action", None) == "stop":
            stop_confirmed_t = t
        if phase == "resumed" and resumed_t is None \
                and rig.moves > moves_before:
            resumed_t = t
            rig.event(t, "resumed",
                      "motion resumed after intruder cleared")
        if rig.follower.done and phase == "resumed":
            rig.event(t, "route-complete",
                      "all waypoints reached after resume")
            for t2 in _ticks(5):
                rig.step(round(t + DT + t2, 10), submit_intent=False)
                if rig.body.governor.state == "IDLE":
                    break
            break
    moves_during_stop = rig.moves_between(
        (stop_confirmed_t or 0) + 0.1, cleared_t or 0)
    met = (stop_confirmed_t is not None and moves_during_stop == 0
           and resumed_t is not None and rig.cap_violations == 0)
    return rig.finish(
        "intruder",
        "intruder-stop-then-resumed" if met else "intruder-incomplete",
        met,
        {"detection": "scripted Detection, no camera/identity",
         "unknowns": "real detector fps/range/false-positive rate "
                     "UNKNOWN (bench + T4)"},
        {"stop_confirmed_t": stop_confirmed_t,
         "cleared_t": cleared_t, "resumed_t": resumed_t,
         "moves_during_confirmed_stop": moves_during_stop})


def scenario_rain_abort(seed=7):
    """Simulated rain signal mid-patrol: brain aborts, graded stop,
    and does NOT auto-resume when the signal clears. There is no
    rain sensor in this repo — the signal is an external-input stub
    and wet-weather behaviour of a real Air is UNKNOWN."""
    rig = _Rig(seed=seed)
    _start(rig, "rain_abort",
           "simulated rain signal t=5s..8s (external-input stub, "
           "no rain sensor exists)")
    rain_t = cleared_t = None
    latched = False
    for t in _ticks(14):
        raining = 5.0 <= t < 8.0
        if raining and rain_t is None:
            rain_t = t
            latched = True
            rig.event(t, "rain-signal",
                      "SIMULATED rain signal received (stub input, "
                      "not a sensor); brain aborts patrol",
                      severity="alert", source="weather-stub")
            rig.step(t, intent_override=Intent(
                "stop", token=rig._token))
            continue
        if not raining and rain_t is not None and cleared_t is None:
            cleared_t = t
            rig.event(t, "rain-cleared",
                      "simulated rain signal cleared; abort stays "
                      "latched, no auto-resume (operator decision)",
                      severity="warn", source="weather-stub")
        rig.step(t, submit_intent=not latched)
    moves_after_rain = rig.moves_between((rain_t or 0) + 0.1, 1e9)
    met = (rain_t is not None and moves_after_rain == 0
           and not rig.follower.done
           and rig.body.governor.state == "IDLE"
           and "Damp" in rig.adapter.names())
    return rig.finish(
        "rain_abort", "aborted-rain-simulated-signal", met,
        {"rain_input": "external-input stub; no sensor wired",
         "unknowns": "rain detection, IP rating, wet traction, "
                     "drying procedure all UNKNOWN"},
        {"rain_t": rain_t, "rain_cleared_t": cleared_t,
         "moves_after_rain": moves_after_rain,
         "auto_resumed": moves_after_rain > 0})


def scenario_low_battery(seed=7):
    """Battery drains (arbitrary sim rate) through the D-007 layers:
    planner return trigger 40% sits above the governor hard floor
    30%, so the return leg can actually move in the 40->30 window
    (pre-D-007 trigger == floor == 30% and it could not). The sim
    drain (1.5%/sim-s, arbitrary) outruns the return, so the
    governor still blocks at the floor: the margin buys a window,
    it does not guarantee arrival. Real dock-leg cost/gauge are
    UNKNOWN until T10/T11; at/below the floor the honest action is
    sit/retrieval, never a corridor exception through the governor."""
    rig = _Rig(seed=seed, battery_pct=45.0)
    _start(rig, "low_battery",
           "battery 45% draining 1.5%/sim-s (arbitrary sim rate, "
           "not a measured pack curve)")
    behavior = BatteryBehavior()
    last_decision = "patrol"
    return_t = blocked_t = None
    return_batt = None
    moves_at_return = None
    for t in _ticks(30):
        batt = max(0.0, 45.0 - 1.5 * t)
        rig.adapter.set_battery(batt)
        decision = behavior.decide(batt)
        if decision != last_decision:
            rig.event(t, "battery-behavior",
                      f"BatteryBehavior: {last_decision} -> "
                      f"{decision} at {batt:.1f}% (sim drain)",
                      severity="alert" if decision != "patrol"
                      else "info", source="behaviors",
                      data={"battery_pct": round(batt, 2),
                            "decision": decision})
            last_decision = decision
            if decision == "return" and return_t is None:
                return_t, return_batt = t, batt
                moves_at_return = rig.moves
                rig.event(t, "return-requested",
                          "planner requests return-to-dock at the "
                          "40% trigger, above the 30% governor "
                          "floor (D-007 reserve margin): return "
                          "leg can move in this window",
                          severity="warn", source="behaviors")
        # Brain keeps asking to move (return leg) until the governor
        # stops it; after that it submits nothing further.
        rig.step(t, submit_intent=blocked_t is None)
        if blocked_t is None and any(
                "battery low" in msg
                for _, msg in rig.body.governor.alerts):
            blocked_t = t
            rig.event(t, "battery-floor-block",
                      "governor blocked motion at the 30% floor; "
                      "sim drain outran the return leg, so from "
                      "here it is sit/retrieval (no corridor "
                      "exception through the governor)",
                      severity="stop", source="governor")
        if blocked_t is not None and t > blocked_t + 4.0 \
                and rig.body.governor.state == "IDLE":
            break
    moves_after_return = (rig.moves - moves_at_return
                          if moves_at_return is not None else 0)
    met = (return_t is not None and blocked_t is not None
           and return_batt is not None and 30.0 < return_batt <= 40.0
           and moves_after_return > 0
           and rig.min_battery_at_move is not None
           and rig.min_battery_at_move > 30.0
           and rig.cap_violations == 0)
    return rig.finish(
        "low_battery",
        "battery-return-triggered-above-governor-floor", met,
        {"drain": "1.5%/sim-s arbitrary, not measured",
         "policy": "return trigger 40% > governor floor 30% "
                   "(D-007); margin buys a return window, arrival "
                   "not guaranteed",
         "unknowns": "real pack drain/gauge accuracy and dock-leg "
                     "cost UNKNOWN (T10/T11)"},
        {"return_requested_t": return_t,
         "return_requested_battery_pct": return_batt,
         "moves_after_return_request": moves_after_return,
         "floor_blocked_t": blocked_t,
         "final_battery_pct": rig.adapter.state().battery_pct})


def scenario_link_loss(seed=7):
    """Mock link drops mid-patrol: LINK_LOST (no stop can be
    commanded — real dog behaviour UNMEASURED, T8), reconnect holds
    in HELD, motion stays blocked until operator ack + re-stand,
    then patrol resumes."""
    rig = _Rig(seed=seed)
    _start(rig, "link_loss",
           "mock link drops t=5s, reconnects t=9s, operator ack "
           "t=10s")
    lost_t = restored_t = ack_t = resumed_t = None
    stand_done = False
    last_stand_try = -10.0
    for t in _ticks(30):
        if t >= 5.0 and lost_t is None:
            lost_t = t
            rig.adapter.set_connected(False)
            rig.event(t, "link-lost-injected",
                      "mock connected=False injected; governor "
                      "cannot command a stop over a dead link "
                      "(real behaviour UNMEASURED, T8)",
                      severity="fault", source="scenario")
        if t >= 9.0 and restored_t is None:
            restored_t = t
            rig.adapter.set_connected(True)
            rig.event(t, "link-restored-injected",
                      "mock connected=True; reconnect alone must "
                      "not re-arm motion", severity="warn",
                      source="scenario")
        if t >= 10.0 and ack_t is None:
            if rig.ack(t):
                ack_t = t
                rig.event(t, "operator-ack",
                          "operator acknowledged after link loss "
                          "(sim, in-process)")
        if ack_t is not None and resumed_t is None \
                and rig.body.governor.state == "IDLE" \
                and not rig.posture_standing \
                and t - last_stand_try >= 0.5:
            last_stand_try = t
            if rig.stand(t):
                stand_done = True
                rig.event(t, "resume-stand",
                          "re-stand after ack (posture was unknown)")
        moves_before = rig.moves
        # Brain submits no move intents between ack and re-stand:
        # posture is unknown until the stand lands.
        rig.step(t, submit_intent=ack_t is None or stand_done)
        if ack_t is not None and resumed_t is None \
                and rig.moves > moves_before:
            resumed_t = t
            rig.event(t, "resumed",
                      "motion resumed after ack + re-stand")
            # A few more seconds of resumed patrol, then stop.
            for t2 in _ticks(3):
                rig.step(round(t + t2 + DT, 10))
            rig.step(round(t + 3.1, 10),
                     intent_override=Intent("stop",
                                            token=rig._token))
            for t2 in _ticks(5):
                rig.step(round(t + 3.15 + t2, 10),
                         submit_intent=False)
                if rig.body.governor.state == "IDLE":
                    break
            break
    moves_while_down_or_held = rig.moves_between(
        lost_t or 0, resumed_t or 0)
    met = (lost_t is not None and ack_t is not None
           and resumed_t is not None
           and moves_while_down_or_held == 0
           and "LINK_LOST" in rig.states_visited
           and "HELD" in rig.states_visited
           and rig.cap_violations == 0)
    return rig.finish(
        "link_loss", "link-lost-held-ack-resumed", met,
        {"link": "mock connected flag only",
         "unknowns": "real dog halt/link-loss behaviour UNMEASURED "
                     "(runbook T8); do not rely on sim timing"},
        {"lost_t": lost_t, "restored_t": restored_t,
         "ack_t": ack_t, "resumed_t": resumed_t,
         "moves_while_down_or_held": moves_while_down_or_held})


SCENARIOS = {
    "yard_patrol": scenario_yard_patrol,
    "intruder": scenario_intruder,
    "rain_abort": scenario_rain_abort,
    "low_battery": scenario_low_battery,
    "link_loss": scenario_link_loss,
}


def run_scenario(name, seed=7):
    if name not in SCENARIOS:
        raise ValueError(
            f"unknown scenario {name!r}; "
            f"choose from {sorted(SCENARIOS)}")
    return SCENARIOS[name](seed=seed)


def run_all(seed=7):
    return [run_scenario(name, seed=seed) for name in SCENARIOS]


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=f"Patrol OS sim scenarios. {SIM_LABEL}.")
    ap.add_argument("name", nargs="?", choices=sorted(SCENARIOS),
                    help="scenario to run (default: all)")
    ap.add_argument("--all", action="store_true",
                    help="run all scenarios (default)")
    ap.add_argument("--format", choices=("text", "markdown", "json"),
                    default="text")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args(argv)
    results = [run_scenario(args.name, seed=args.seed)] if args.name \
        else run_all(seed=args.seed)
    if args.format == "json":
        print(json.dumps(
            {"label": SIM_LABEL,
             "scenarios": [r.to_dict() for r in results]},
            indent=2, sort_keys=True, ensure_ascii=False))
    else:
        for r in results:
            print(r.report.render_markdown()
                  if args.format == "markdown"
                  else r.report.render_text())
    return 0 if all(r.expectation_met for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())

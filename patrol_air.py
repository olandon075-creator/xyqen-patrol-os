#!/usr/bin/env python3
"""Go2 Air AI autonomous patrol — prototype state machine.

Brain on your computer, body over WebRTC (unofficial route; Air has no
official secondary development — see README). Mock/dry-run is the
default and is fully tested. Live mode is a skeleton adapter over
unitree_webrtc_connect: verify it against the driver's own
examples/go2/data_channel/sportmode/ on YOUR firmware before trusting
it, because sport command IDs changed at firmware 1.1.7 (MCF) and
auth changed at 1.1.15 (per-device AES key). This code never hardcodes
command IDs — it uses the driver's SPORT_CMD constants.

States: IDLE -> STAND -> PATROL <-> SCAN, with OBSTACLE_STOP,
PERSON_ALERT and ESTOP able to interrupt any leg.

Safety:
- speed caps 0.6 m/s, turn 0.8 rad/s (starter-kit caps)
- Move refreshed at 20 Hz (Claude correction; halt time UNMEASURED, test T7)
- dead-man: live patrol only moves while the dead-man is held
  (--deadman-file PATH that must exist and be touched <2 s ago,
  or hold Enter in the terminal prompt between legs for mock)
- Graded stop StopMove->BalanceStand hold->StandDown->Damp; Damp immediate
  only on explicit ESTOP at standstill (never damp a moving dog)
- route validation caps legs/loops/total time (starter-kit rules)
"""
import argparse
import json
import math
import os
import sys
import time

from perception import LivePerception, MockPerception

MAX_SPEED = 0.6
MAX_TURN = 0.8
MAX_LEG_DISTANCE_M = 10.0
MAX_LOOPS = 20
MAX_TOTAL_SECONDS = 1800.0
OBSTACLE_STOP_M = 0.8
TICK_S = 0.05  # 20 Hz Move refresh, as claimed

STATES = ("IDLE", "STAND", "PATROL", "SCAN", "OBSTACLE_STOP",
          "PERSON_ALERT", "ESTOP", "DONE")


def cap(v, limit):
    # NaN/non-numeric must mean no motion: max(-l, min(l, nan)) == l.
    if not isinstance(v, (int, float)) or isinstance(v, bool) \
            or not math.isfinite(v):
        return 0.0
    return max(-limit, min(limit, v))


def cap_velocity(vx, vy, vyaw):
    """Per-axis caps AND vector cap: diagonal may not exceed MAX_SPEED."""
    vx, vy, vyaw = cap(vx, MAX_SPEED), cap(vy, MAX_SPEED), cap(vyaw, MAX_TURN)
    speed = math.hypot(vx, vy)
    if speed > MAX_SPEED:
        vx, vy = vx * MAX_SPEED / speed, vy * MAX_SPEED / speed
    return vx, vy, vyaw


class MockRobot:
    """Records commands instead of sending them."""

    def __init__(self):
        self.commands = []

    def _log(self, name, *args):
        self.commands.append((name, args))
        print(f"[mock] {name}{args}")
        return 0

    def stand_up(self):
        return self._log("StandUp")

    def balance_stand(self):
        return self._log("BalanceStand")

    def move(self, vx, vy, vyaw):
        return self._log("Move", *cap_velocity(vx, vy, vyaw))

    def stop_move(self):
        return self._log("StopMove")

    def stand_down(self):
        return self._log("StandDown")

    def damp(self):
        return self._log("Damp")

    def trick(self, name):
        return self._log("Trick", name)


class WebRTCRobot:
    """Live adapter skeleton over unitree_webrtc_connect.

    Env: UNITREE_ROBOT_IP (LocalSTA) or UNITREE_ROBOT_SN,
    UNITREE_AES_128_KEY (required on Go2 firmware >= 1.1.15; fetch
    with your own account via `unitree-fetch-aes-key --device-type Go2`).
    Close the Unitree app first — Go2 accepts one WebRTC client.
    """

    def __init__(self):
        # D-001 (docs/DECISIONS.md): governor is sole motion egress and
        # the real adapter refuses motion until T0-T11 passes on this
        # unit + Landon's recorded enable. This legacy direct-WebRTC
        # path bypassed the governor entirely, so it refuses outright.
        # Skeleton below is reference only, unreachable until that gate.
        raise NotImplementedError(
            "WebRTCRobot: live path refused (D-001). Governor is sole "
            "egress; pass T0-T11 + recorded enable first.")
        try:
            from unitree_webrtc_connect import (SPORT_CMD, RTC_TOPIC,
                                                UnitreeWebRTCConnection,
                                                WebRTCConnectionMethod)
        except ImportError:
            sys.exit("unitree_webrtc_connect not installed: "
                     "pip install unitree_webrtc_connect")
        self._SPORT_CMD = SPORT_CMD
        self._RTC_TOPIC = RTC_TOPIC
        ip = os.environ.get("UNITREE_ROBOT_IP")
        sn = os.environ.get("UNITREE_ROBOT_SN")
        key = os.environ.get("UNITREE_AES_128_KEY") or None
        if ip:
            self.conn = UnitreeWebRTCConnection(
                WebRTCConnectionMethod.LocalSTA, ip=ip, aes_128_key=key)
        elif sn:
            self.conn = UnitreeWebRTCConnection(
                WebRTCConnectionMethod.LocalSTA, serialNumber=sn,
                aes_128_key=key)
        else:
            sys.exit("Set UNITREE_ROBOT_IP (same LAN) or UNITREE_ROBOT_SN.")
        self._loop = None

    def connect(self):
        import asyncio
        self._loop = asyncio.new_event_loop()
        self._loop.run_until_complete(self.conn.connect())
        # TODO(first test): subscribe LiDAR/video callbacks here and feed
        # LivePerception.on_lidar / on_frame, following the driver's
        # examples/go2/data_channel/lidar/ and examples/go2/video/.

    def _sport(self, name, parameter=None):
        # Verify this call shape against examples/go2/data_channel/
        # sportmode/ for your driver+firmware version before live use.
        payload = {"api_id": self._SPORT_CMD[name]}
        if parameter is not None:
            payload["parameter"] = json.dumps(parameter)
        return self._loop.run_until_complete(
            self.conn.datachannel.pub_sub.publish_request_new(
                self._RTC_TOPIC["SPORT_MOD"], payload))

    def stand_up(self):
        return self._sport("StandUp")

    def balance_stand(self):
        return self._sport("BalanceStand")

    def move(self, vx, vy, vyaw):
        vx, vy, vyaw = cap_velocity(vx, vy, vyaw)
        return self._sport("Move", {"x": vx, "y": vy, "z": vyaw})

    def stop_move(self):
        return self._sport("StopMove")

    def stand_down(self):
        return self._sport("StandDown")

    def damp(self):
        return self._sport("Damp")

    def trick(self, name):
        return self._sport({"hello": "Hello", "stretch": "Stretch"}[name])


class DeadMan:
    """Live movement requires a fresh dead-man signal.

    File mode: PATH must exist with mtime < 1 s old, not in the future (touch it from a
    hold-to-run switch/script). Mock mode: always held unless a test
    flips .held.
    """

    def __init__(self, path=None):
        self.path = path
        self.held = True

    def ok(self):
        if self.path:
            try:
                age = time.time() - os.path.getmtime(self.path)
                return 0.0 <= age < 1.0  # future mtime never passes
            except OSError:
                return False
        return self.held


def _num(wp, key, default=None):
    v = wp.get(key, default)
    if not isinstance(v, (int, float)) or isinstance(v, bool) \
            or not math.isfinite(v):
        raise ValueError(f"{key} must be a finite number, got {v!r}")
    return float(v)


def validate_route(route):
    wps = route.get("waypoints") if isinstance(route, dict) else None
    if not wps or not isinstance(wps, list):
        raise ValueError("route needs non-empty 'waypoints' list")
    loops = route.get("loops", 1)
    if not isinstance(loops, int) or isinstance(loops, bool) \
            or not 1 <= loops <= MAX_LOOPS:
        raise ValueError(f"loops must be int 1..{MAX_LOOPS}")
    total = 0.0
    for wp in wps:
        if not isinstance(wp, dict):
            raise ValueError("waypoint must be an object")
        a = wp.get("action")
        if a in ("forward", "back", "strafe"):
            d = abs(_num(wp, "distance_m"))
            if d == 0 or d > MAX_LEG_DISTANCE_M:
                raise ValueError("leg must be >0 and <=10 m — split it")
            speed = _num(wp, "speed", 0.3)
            if speed <= 0:
                raise ValueError("speed must be > 0")
            total += d / min(speed, MAX_SPEED)
        elif a == "turn":
            rate = _num(wp, "rate", 0.5)
            if rate <= 0:
                raise ValueError("rate must be > 0")
            total += math.radians(abs(_num(wp, "angle_deg"))) / min(rate, MAX_TURN)
        elif a == "scan":
            rate = _num(wp, "rate", 0.4)
            pause = _num(wp, "pause_s", 1)
            if rate <= 0 or pause < 0:
                raise ValueError("scan rate > 0, pause_s >= 0")
            # scan sweeps angle, 2x back, angle again (see Patrol.scan)
            total += 4 * math.radians(abs(_num(wp, "angle_deg", 45))) \
                / min(rate, MAX_TURN) + 3 * pause
        elif a == "pause":
            secs = _num(wp, "seconds", 2)
            if secs < 0:
                raise ValueError("pause seconds must be >= 0")
            total += secs
        elif a == "trick":
            if wp.get("name") not in ("hello", "stretch"):
                raise ValueError(f"unknown trick {wp.get('name')!r}")
            total += 3
        elif a in ("stand", "down"):
            total += 3
        else:
            raise ValueError(f"unknown action {a!r}")
    if not math.isfinite(total) or total * loops > MAX_TOTAL_SECONDS:
        raise ValueError("route too long (30 min cap)")
    return loops, total

class Patrol:
    def __init__(self, robot, perception, deadman=None, fast=False,
                 obstacle_stop_m=OBSTACLE_STOP_M):
        self.robot = robot
        self.perception = perception
        self.deadman = deadman or DeadMan()
        self.fast = fast
        self.obstacle_stop_m = obstacle_stop_m
        self.state = "IDLE"
        self.history = ["IDLE"]

    def set_state(self, s):
        assert s in STATES
        self.state = s
        self.history.append(s)
        print(f"[state] {s}")

    def _sleep(self, seconds):
        time.sleep(0 if self.fast else seconds)

    def _check_perception(self):
        """Returns interrupt state name or None."""
        seen = self.perception.tick()
        if seen.get("unknown") or seen.get("stale"):
            return "OBSTACLE_STOP"  # no fresh data is never "clear"
        r = seen.get("obstacle_range_m")
        if r is not None and (not isinstance(r, (int, float))
                              or not math.isfinite(r)
                              or r < self.obstacle_stop_m):
            return "OBSTACLE_STOP"
        if seen.get("person"):
            return "PERSON_ALERT"
        return None

    def move_leg(self, vx, vy, vyaw, seconds):
        """Timed leg with 10 Hz Move refresh + perception/dead-man checks.
        Returns 'done' or the interrupt state that stopped it."""
        self.set_state("PATROL")
        ticks = max(1, int(seconds / TICK_S))
        for _ in range(ticks):
            if not self.deadman.ok():
                self.robot.stop_move()
                self.set_state("ESTOP")
                return "ESTOP"
            interrupt = self._check_perception()
            if interrupt:
                self.robot.stop_move()
                self.set_state(interrupt)
                return interrupt
            self.robot.move(vx, vy, vyaw)
            self._sleep(TICK_S)
        self.robot.stop_move()
        return "done"

    def scan(self, angle_deg=45, rate=0.4, pause_s=1.0):
        self.set_state("SCAN")
        if not (math.isfinite(angle_deg) and math.isfinite(rate)) or rate <= 0:
            raise ValueError("scan angle/rate must be finite, rate > 0")
        secs = math.radians(abs(angle_deg)) / min(rate, MAX_TURN)
        for vyaw, s in ((rate, secs), (-rate, secs * 2), (rate, secs)):
            result = self.move_leg(0, 0, vyaw, s)
            if result != "done":
                return result
            self.set_state("SCAN")
            self._sleep(pause_s)
        return "done"

    def run_waypoint(self, wp):
        a = wp["action"]
        print(f"  -> {wp.get('label', a)}: {wp}")
        if a in ("forward", "back", "strafe"):
            speed = min(abs(float(wp.get("speed", 0.3))), MAX_SPEED)
            secs = abs(float(wp["distance_m"])) / speed
            vx = vy = 0.0
            if a == "forward":
                vx = speed
            elif a == "back":
                vx = -speed
            else:
                vy = speed
            return self.move_leg(vx, vy, 0, secs)
        if a == "turn":
            rate = min(abs(float(wp.get("rate", 0.5))), MAX_TURN)
            secs = math.radians(abs(float(wp["angle_deg"]))) / rate
            sign = -1 if float(wp["angle_deg"]) < 0 else 1
            return self.move_leg(0, 0, sign * rate, secs)
        if a == "scan":
            return self.scan(float(wp.get("angle_deg", 45)),
                             float(wp.get("rate", 0.4)),
                             float(wp.get("pause_s", 1)))
        if a in ("trick", "stand", "down") and not self.deadman.ok():
            self.robot.stop_move()
            self.set_state("ESTOP")
            return "ESTOP"
        if a == "pause":
            self._sleep(float(wp.get("seconds", 2)))
            return "done"
        if a == "trick":
            self.robot.trick(wp["name"])
            self._sleep(3)
            return "done"
        if a == "stand":
            self.robot.stand_up()
            self._sleep(2)
            self.robot.balance_stand()
            return "done"
        if a == "down":
            self.robot.stand_down()
            return "done"
        raise ValueError(a)

    def run(self, route, loops=None):
        cfg_loops, total = validate_route(route)
        loops = cfg_loops if loops is None else loops
        if not isinstance(loops, int) or isinstance(loops, bool) \
                or not 1 <= loops <= MAX_LOOPS \
                or total * loops > MAX_TOTAL_SECONDS:
            raise ValueError("loops override fails route caps")
        if not self.deadman.ok():
            self.set_state("ESTOP")
            return "ESTOP"  # never stand up with dead-man released
        self.set_state("STAND")
        if route.get("start_stand", True):
            self.robot.stand_up()
            self._sleep(2)
            self.robot.balance_stand()
        for i in range(1, loops + 1):
            print(f"Loop {i}/{loops}")
            for wp in route["waypoints"]:
                result = self.run_waypoint(wp)
                if result != "done":
                    print(f"Patrol interrupted: {result}. "
                          "Robot stopped; human decides next move.")
                    return result
        self.robot.stop_move()
        if route.get("end_down", True):
            self.robot.stand_down()
        self.set_state("DONE")
        return "done"

    def estop(self):
        # Graded stop: never Damp a moving dog. Each step attempted
        # even if an earlier one fails; failures are logged, not eaten.
        self.set_state("ESTOP")
        ok = True
        for name, fn, wait in (("StopMove", self.robot.stop_move, 0),
                               ("BalanceStand", self.robot.balance_stand, 2),
                               ("StandDown", self.robot.stand_down, 0),
                               ("Damp", self.robot.damp, 0)):
            try:
                fn()
            except Exception as e:
                ok = False
                print(f"[estop] {name} FAILED: {type(e).__name__}: {e}")
            if wait:
                self._sleep(wait)
        return ok

def main():
    p = argparse.ArgumentParser(description="Go2 Air patrol (mock default)")
    p.add_argument("route")
    p.add_argument("--live", action="store_true",
                   help="WebRTC to a real Air (default: mock)")
    p.add_argument("--fast", action="store_true", help="mock: no real waits")
    p.add_argument("--loops", type=int, default=None)
    p.add_argument("--deadman-file", default=None,
                   help="live: file that must stay freshly touched")
    p.add_argument("--mock-obstacle-at", type=int, default=None,
                   help="mock: obstacle appears at this perception tick")
    p.add_argument("--mock-person-at", type=int, default=None)
    a = p.parse_args()

    with open(a.route) as f:
        route = json.load(f)
    validate_route(route)

    if a.live:
        # D-001: real motion only via governor after T0-T11 + Landon's
        # recorded enable. This legacy path refuses, full stop.
        sys.exit("LIVE REFUSED (D-001): governor is sole motion egress; "
                 "real adapter stays stubbed until T0-T11 passes on "
                 "this unit and Landon records the enable in "
                 "docs/DECISIONS.md. Mock only.")
    else:
        robot = MockRobot()
        perception = MockPerception(obstacle_at_tick=a.mock_obstacle_at,
                                    person_at_tick=a.mock_person_at)
        deadman = DeadMan()

    patrol = Patrol(robot, perception, deadman=deadman, fast=a.fast)
    try:
        result = patrol.run(route, loops=a.loops)
        print(f"Result: {result}; states: {' -> '.join(patrol.history)}")
    except KeyboardInterrupt:
        print("\nCtrl+C — estop.")
        patrol.estop()
    except Exception:
        print("\nError — estop before exit.")
        patrol.estop()
        raise


if __name__ == "__main__":
    main()

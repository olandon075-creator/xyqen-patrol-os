"""RobotPort: the only interface Patrol OS uses to talk to a dog.

Adapters: MockAdapter (simulated body), ReplayAdapter (recorded session),
RealWebRTCAdapter (STUB — untested on a real Air, refuses to move).
Nothing outside bodyd/governor may hold an adapter. UNTESTED on hardware.
"""
import json, math
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

@dataclass
class Pose:
    x: float = 0.0; y: float = 0.0; yaw: float = 0.0  # dock frame, m/rad
    def copy(self): return Pose(self.x, self.y, self.yaw)

@dataclass
class RobotState:
    pose: Pose = field(default_factory=Pose)
    battery_pct: float = 100.0
    connected: bool = True
    fallen: bool = False
    standing: bool = False
    speed_mps: float = 0.0
    source: str = "mock"  # mock|replay|real — never claim real in mock

@dataclass
class Intent:
    """Brain -> governor. Intents are requests, never commands."""
    kind: str  # move|stand|stop|sit|trick|hold
    vx: float = 0.0; vy: float = 0.0; vyaw: float = 0.0
    trick: str = ""
    source: str = "brain"  # brain|dashboard|tunnel|schedule
    # repr=False (WS6): the motion token must never leak via
    # repr()/str()/logging of an Intent. Tunnel source never gets one.
    token: str = field(default="", repr=False)

    def redacted_dict(self):
        """Only sanctioned serialization (Lane C).

        dataclasses.asdict()/vars()/pickle of an Intent still carry
        the token field (WS6 residual) -- never use them on an
        Intent, Governor or BodyD. This dict is safe to log/return
        over a transport: token presence only, never the value.
        """
        return {"kind": self.kind, "vx": self.vx, "vy": self.vy,
                "vyaw": self.vyaw, "trick": self.trick,
                "source": self.source,
                "token_present": bool(self.token)}

class RobotPort(ABC):
    @abstractmethod
    def stand_up(self): ...
    @abstractmethod
    def balance_stand(self): ...
    @abstractmethod
    def move(self, vx, vy, vyaw, dt=0.05): ...
    @abstractmethod
    def stop_move(self): ...
    @abstractmethod
    def stand_down(self): ...  # Sit/StandDown
    @abstractmethod
    def damp(self): ...
    @abstractmethod
    def trick(self, name): ...
    @abstractmethod
    def state(self) -> RobotState: ...

class MockAdapter(RobotPort):
    """Simulated body: integrates Move into a true pose, records commands."""
    def __init__(self, battery_pct=100.0):
        self.commands = []  # (name, args)
        self._s = RobotState(battery_pct=battery_pct)
    def _log(self, name, *a):
        self.commands.append((name, a)); return 0
    def stand_up(self): self._s.standing = True; return self._log("StandUp")
    def balance_stand(self): self._s.standing = True; return self._log("BalanceStand")
    def move(self, vx, vy, vyaw, dt=0.05):
        p = self._s.pose
        p.x += (vx * math.cos(p.yaw) - vy * math.sin(p.yaw)) * dt
        p.y += (vx * math.sin(p.yaw) + vy * math.cos(p.yaw)) * dt
        p.yaw += vyaw * dt
        self._s.speed_mps = math.hypot(vx, vy)
        return self._log("Move", vx, vy, vyaw)
    def stop_move(self): self._s.speed_mps = 0.0; return self._log("StopMove")
    def stand_down(self): self._s.standing = False; self._s.speed_mps = 0.0; return self._log("StandDown")
    def damp(self): self._s.standing = False; self._s.speed_mps = 0.0; return self._log("Damp")
    def trick(self, name): return self._log("Trick", name)
    def state(self): return self._s
    # fault-injection knobs (mock only)
    def set_connected(self, v): self._s.connected = v
    def set_fallen(self, v): self._s.fallen = v
    def set_battery(self, v): self._s.battery_pct = v
    def teleport(self, x, y, yaw=0.0): self._s.pose = Pose(x, y, yaw)
    def names(self): return [c[0] for c in self.commands]

class ReplayAdapter(RobotPort):
    """Replays a recorded session (list of dicts or JSONL path).

    Events: {"t":s,"pose":[x,y,yaw],"battery":pct,"voxels":[[x,y,z],...],
             "connected":bool,"fallen":bool}
    Commands are recorded, not sent. advance(t) moves the replay clock.
    """
    def __init__(self, events):
        if isinstance(events, str):
            with open(events) as f:
                events = [json.loads(l) for l in f if l.strip()]
        self.events = sorted(events, key=lambda e: e.get("t", 0))
        self.commands = []; self.t = 0.0; self._i = 0
        self._s = RobotState(source="replay"); self.voxels = []
        self.advance(0.0)
    def advance(self, t):
        self.t = t
        while self._i < len(self.events) and self.events[self._i].get("t", 0) <= t:
            e = self.events[self._i]; self._i += 1
            if "pose" in e: self._s.pose = Pose(*e["pose"])
            if "battery" in e: self._s.battery_pct = e["battery"]
            if "connected" in e: self._s.connected = e["connected"]
            if "fallen" in e: self._s.fallen = e["fallen"]
            if "voxels" in e: self.voxels = [tuple(v) for v in e["voxels"]]
        return self._s
    def _log(self, n, *a): self.commands.append((n, a)); return 0
    def stand_up(self): return self._log("StandUp")
    def balance_stand(self): return self._log("BalanceStand")
    def move(self, vx, vy, vyaw, dt=0.05): return self._log("Move", vx, vy, vyaw)
    def stop_move(self): return self._log("StopMove")
    def stand_down(self): return self._log("StandDown")
    def damp(self): return self._log("Damp")
    def trick(self, name): return self._log("Trick", name)
    def state(self): return self._s
    def names(self): return [c[0] for c in self.commands]

class RealWebRTCAdapter(RobotPort):
    """STUB. Real Air path (unitree_webrtc_connect) is UNTESTED.

    Refuses every motion call until a human passes the first-test
    checklist (README T0-T11) and explicitly enables it in code review.
    This prevents mock code paths from ever driving a real dog by accident.
    """
    def __init__(self, *a, **kw):
        self._s = RobotState(connected=False, source="real-stub")
    def _refuse(self, name):
        raise NotImplementedError(
            f"RealWebRTCAdapter.{name}: stub, untested on Air. "
            "Pass first-test checklist T0-T11 before implementing.")
    def stand_up(self): self._refuse("stand_up")
    def balance_stand(self): self._refuse("balance_stand")
    def move(self, vx, vy, vyaw, dt=0.05): self._refuse("move")
    def stop_move(self): self._refuse("stop_move")
    def stand_down(self): self._refuse("stand_down")
    def damp(self): self._refuse("damp")
    def trick(self, name): self._refuse("trick")
    def state(self): return self._s

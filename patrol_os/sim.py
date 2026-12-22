"""Mock patrol simulation: follower + odometry + bodyd/governor loop.

Deterministic, no robot. Proves route completion, tag drift resets,
geofence/obstacle interaction in simulation only. UNTESTED on Air.
Run: python3 -m patrol_os.sim
"""
import math
from .bodyd import BodyD, generate_motion_token
from .follower import RouteFollower, SimOdometry
from .port import MockAdapter, Pose

def run_sim(waypoints=((2, 0), (2, 2), (0, 2), (0, 0)), tags=None,
            geofence=((-1, -1), (3, -1), (3, 3), (-1, 3)),
            max_ticks=4000, seed=7, drift_rate=0.05, voxels=()):
    adapter = MockAdapter()
    token = generate_motion_token()  # explicit, never default
    body = BodyD(adapter, geofence=list(geofence) if geofence else None,
                 motion_token=token)
    odom = SimOdometry(seed=seed, drift_rate=drift_rate)
    tags = tags if tags is not None else [(0, 0, "dock"), (2, 2, "tag-ne")]
    follower = RouteFollower(list(waypoints), tags=tags,
                             token=body.governor.motion_token)
    body.set_deadman(True)
    body.submit(__import__("patrol_os.port", fromlist=["Intent"]).Intent(
        "stand", token=token), 0.0)
    max_drift = 0.0; t = 0.0
    for i in range(max_ticks):
        t = i * 0.05  # 20 Hz
        intent = follower.intent(odom)
        body.heartbeat(t); body.submit(intent, t)
        body.update_voxels(list(voxels), t)
        body.update_pose(odom.est, t, drift_m=odom.drift_m)
        before = len(adapter.commands)
        body.tick(t)
        for name, args in adapter.commands[before:]:
            if name == "Move":
                odom.step(args[0], args[1], args[2], 0.05)
                adapter.teleport(odom.true.x, odom.true.y, odom.true.yaw)
        max_drift = max(max_drift, odom.drift_m)
        if follower.done:
            break
    return {"done": follower.done, "ticks": i + 1, "sim_seconds": round(t, 1),
            "true_pose": vars(odom.true), "est_pose": vars(odom.est),
            "final_drift_m": round(odom.drift_m, 3),
            "max_drift_m": round(max_drift, 3),
            "tag_fixes": follower.tag_fixes,
            "governor_state": body.governor.state,
            "alerts": body.governor.alerts,
            "commands": len(adapter.commands),
            "audit_ok": body.governor.audit.verify_chain(),
            "source": "mock-simulation, UNTESTED on Air"}

if __name__ == "__main__":
    import json; print(json.dumps(run_sim(), indent=2, default=str))

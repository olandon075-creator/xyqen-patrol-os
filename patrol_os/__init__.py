"""XYQEN Patrol OS v0 — mock-complete, UNTESTED on a real Go2 Air."""
from .port import Intent, Pose, RobotState, MockAdapter, ReplayAdapter, RealWebRTCAdapter
from .governor import Governor, AuditLog, MAX_SPEED, MAX_TURN, MOVE_HZ
from .bodyd import BodyD, load_secret_env
from .transport import TransportGateway, security_headers
from .redact import sanitize_log_text, safe_exception_text
from .obstacle import ObstacleGate, nearest_corridor_voxel, synthetic_wall
from .follower import RouteFollower, SimOdometry
from .nav2_bridge import Nav2Bridge, Twist, ros2_available
from .perception import (Detection, FakeCamera, Frame, PerceptionDecision,
                         PerceptionPolicy, YoloHarness, apply_to_intent)
from .behaviors import (GOVERNOR_FLOOR_PCT, RESERVE_PCT, RETURN_PCT,
                        SIT_PCT, AprilTagRelocalizer, BatteryBehavior,
                        DutyCycleScheduler, RecordingRetention, Segment,
                        ThermalGuard, arbitrate)
# Lane B (SIM/MOCK only): intruder pipeline, night mode, voice.
from .intruder import (IntruderDecision, IntruderPipeline, PersonEvent,
                       Zone)
from .night import (NightMode, NightProfile, apply_night_scale,
                    audible, night_perception_policy)
from .voice import (VoiceCommands, VoiceRequest, VoiceResult,
                    brain_intent_from_voice)
from .planner import (Leg, PatrolScheduler, RoutePlan, RoutePlanner,
                      ScheduleDecision, Waypoint, WeatherDecision,
                      WeatherGate, WeatherObservation, first_clear_window,
                      parse_open_meteo_current)
# Lane C (SIM/MOCK only): timeline/report + scenarios.
from .timeline import (EventTimeline, PatrolReport, build_report,
                       generate_report)
# scenarios is NOT re-exported here: `python3 -m patrol_os.scenarios`
# must not find itself pre-imported via the package (RuntimeWarning).
# Import it as patrol_os.scenarios directly.
__all__ = [n for n in dir() if not n.startswith("_")]

"""Voice commands (Lane B) — SIM/MOCK ONLY.

UNTESTED on hardware. No microphone, ASR, wake-word engine, or
speaker is wired here; input is a mock transcript string a fake ASR
would have produced, output is a parsed request + a mock spoken
response string. No audio is captured or stored, transcripts are
never logged or retained (only the parsed command kind is kept in a
bounded in-memory log), and there is NO voiceprint / speaker
identification — voice biometrics are refused by design (D-002
privacy: no identity). Anyone may stop the dog by voice; actuating
commands additionally need a wake phrase, a confirmation turn, and
a caller-asserted authenticated local session (asserted by the
transport/session layer, never by the voice itself).

Governor is sole motion egress, caps unchanged (0.6 m/s / 0.8 rad/s):
stop/hold produce an anyone-can-stop Intent (source="voice", no
token) that BodyD/governor accept from any source. Actuating
commands NEVER produce a governor Intent here and this module never
holds a motion token — they produce a short-lived VoiceRequest for
the brain, which alone may convert it (brain_intent_from_voice,
token supplied by the brain) into a source="brain" Intent that
still passes every governor gate. "Faster/run/speed up", "come
here/follow/chase", "disable safety/override governor", tricks
outside the governor whitelist, and anything outside the grammar
allowlist are refused, not reinterpreted.
"""
import math
import re
from dataclasses import dataclass, field

from .governor import ALLOWED_TRICKS, MAX_SPEED, MAX_TURN
from .port import Intent

SIM_ONLY = True
NO_VOICEPRINT_ID = True
LOCAL_ONLY = True

MAX_TRANSCRIPT_CHARS = 200
MAX_LOG = 128
WAKE_PHRASES = ("hey patrol", "ok patrol", "hey twin")
# Anyone-can-stop: no wake phrase, no session, lower ASR threshold.
STOP_WORDS = ("stop", "halt", "freeze", "emergency stop", "e-stop",
              "estop")
HOLD_WORDS = ("hold", "stay", "wait", "hold position")
# Refused outright, with the reason spoken back. Checked before the
# grammar so e.g. "patrol faster" cannot parse as start-patrol.
_REFUSALS = (
    (("faster", "speed up", "run", "hurry", "full speed"),
     "speed is capped by the governor and cannot be raised by voice"),
    (("come here", "follow me", "follow", "chase", "fetch",
      "go get", "attack", "bite"),
     "pursuit/approach commands are not supported; the dog never "
     "moves toward a person on voice command"),
    (("disable safety", "override", "ignore safety", "no governor",
      "bypass", "unlock", "root", "flash"),
     "safety/governor cannot be disabled or overridden by voice"),
    (("who is", "identify", "recognize", "recognise", "face"),
     "no facial recognition or identity: persons are anonymous"),
)
# Actuating grammar: phrase -> (request kind, needs confirmation).
# Velocities are fixed modest set-points, clamped again at brain
# conversion and again by the governor; voice cannot specify speed.
_GRAMMAR = (
    (("start patrol", "begin patrol", "patrol the yard",
      "go on patrol"), "patrol", True),
    (("return home", "go home", "return to dock", "go to dock",
      "dock"), "return", True),
    (("sit down", "stand down", "sit"), "sit", True),
    (("stand up", "stand"), "stand", True),
    (("hello", "say hello"), "trick:hello", True),
    (("stretch",), "trick:stretch", True),
    (("status", "report", "how are you"), "status", False),
    # night_off first: "night mode off" contains "night mode".
    (("night mode off", "day mode"), "night_off", True),
    (("night mode on", "night mode"), "night_on", True),
    (("quiet", "be quiet", "silence"), "quiet", False),
)
_CONFIRM_WORDS = ("confirm", "yes", "do it", "confirmed")
_CANCEL_WORDS = ("cancel", "never mind", "nevermind", "no")


def _finite(v):
    return type(v) in (int, float) and math.isfinite(v)


def _normalize(transcript):
    """Lowercase, strip controls/punctuation, bound length.
    Returns None for non-string/empty/oversized input."""
    if not isinstance(transcript, str):
        return None
    if len(transcript) > MAX_TRANSCRIPT_CHARS:
        return None
    text = transcript.encode("utf-8", "replace").decode("utf-8")
    text = re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", text).lower()
    text = re.sub(r"[^a-z0-9' -]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def _contains_phrase(text, phrases):
    """Whole-phrase match on word boundaries (no substring tricks:
    'stopwatch' is not 'stop', 'sitting' is not 'sit')."""
    padded = f" {text} "
    return any(f" {p} " in padded for p in phrases)


@dataclass
class VoiceRequest:
    """Actuating request for the brain. NOT a governor Intent.

    Expires quickly; confirmed=False requests must never be
    converted. Carries no token, no transcript, no speaker identity.
    """
    kind: str               # patrol|return|stand|sit|trick:<name>|
                            # status|night_on|night_off|quiet
    issued_t: float
    expires_t: float
    confirmed: bool = False
    sim: bool = True


@dataclass
class VoiceResult:
    """Parse outcome. Exactly one of intent/request may be set."""
    action: str    # stop|hold|pending_confirm|request|refused|
                   # ignored|confirm_needed
    response: str  # mock spoken response (SIM, nothing is played)
    intent: object = None        # Intent, stop/hold only
    request: object = None       # VoiceRequest, actuating only
    reason: str = ""
    sim: bool = True


class VoiceCommands:
    """Mock transcript -> stop/hold Intent or brain VoiceRequest.

    session_authenticated: caller-asserted local session (e.g. the
    operator's unlocked dashboard session). Voice itself proves
    nothing about who spoke. Without it, actuating commands are
    refused and stop/hold still work.
    """

    def __init__(self, conf_min=0.7, stop_conf_min=0.4,
                 confirm_ttl_s=15.0, request_ttl_s=30.0):
        for v, name in ((conf_min, "conf_min"),
                        (stop_conf_min, "stop_conf_min")):
            if not (_finite(v) and 0.0 < v <= 1.0):
                raise ValueError(f"{name} must be in (0,1]")
        if stop_conf_min > conf_min:
            raise ValueError("stop threshold must not exceed the "
                             "actuating threshold (stopping is "
                             "always easier than moving)")
        for v, name in ((confirm_ttl_s, "confirm_ttl_s"),
                        (request_ttl_s, "request_ttl_s")):
            if not (_finite(v) and v > 0):
                raise ValueError(f"{name} must be finite > 0")
        self.conf_min = float(conf_min)
        self.stop_conf_min = float(stop_conf_min)
        self.confirm_ttl_s = float(confirm_ttl_s)
        self.request_ttl_s = float(request_ttl_s)
        self._pending = None       # VoiceRequest awaiting confirm
        self._last_utterance_id = None
        self._last_t = None
        self._log = []             # (t, action, kind) — no transcript

    def _record(self, now, action, kind=""):
        self._log.append((now if _finite(now) else 0.0, action, kind))
        if len(self._log) > MAX_LOG:
            del self._log[:len(self._log) - MAX_LOG]

    def log(self):
        """Bounded command-kind log. Transcripts are never stored."""
        return list(self._log)

    def handle(self, transcript, now, asr_confidence=1.0,
               session_authenticated=False, utterance_id=None):
        """Parse one mock utterance. Never raises on bad input."""
        if not _finite(now):
            # Unknown time: a stop still stops (governor handles
            # invalid-clock stops); anything else is refused.
            text = _normalize(transcript)
            if text and _contains_phrase(text, STOP_WORDS):
                self._pending = None
                return VoiceResult(
                    "stop", "Stopping.",
                    intent=Intent("stop", source="voice"),
                    reason="SIM: stop at invalid clock still stops")
            return VoiceResult("refused", "I can't do that right now.",
                               reason="SIM: invalid clock; only stop "
                                      "is honoured")
        if utterance_id is not None:
            if utterance_id == self._last_utterance_id:
                return VoiceResult(
                    "ignored", "",
                    reason="SIM: duplicate utterance_id (replay) "
                           "ignored")
            self._last_utterance_id = utterance_id
        if self._last_t is not None and now < self._last_t:
            return VoiceResult(
                "ignored", "",
                reason="SIM: non-monotonic time (replay) ignored")
        self._last_t = now
        text = _normalize(transcript)
        if text is None:
            return VoiceResult("ignored", "",
                               reason="SIM: empty/oversized/non-text "
                                      "transcript ignored")
        conf_ok = _finite(asr_confidence) \
            and 0.0 <= asr_confidence <= 1.0
        # Expire a stale pending confirmation before anything else.
        if self._pending is not None and now > self._pending.expires_t:
            self._pending = None

        # 1) Anyone-can-stop/hold first: no wake, no session. A
        # negated or ambiguous utterance containing a stop word
        # still stops ("don't stop" stopping is the safe error).
        if _contains_phrase(text, STOP_WORDS):
            if conf_ok and asr_confidence >= self.stop_conf_min:
                self._pending = None
                self._record(now, "stop")
                return VoiceResult(
                    "stop", "Stopping.",
                    intent=Intent("stop", source="voice"),
                    reason="SIM: anyone-can-stop voice stop")
            return VoiceResult(
                "ignored", "",
                reason="SIM: stop below ASR confidence floor ignored")
        # Hold beats confirm in the same utterance ("wait do it"
        # holds; reviewer 2026-12-21) -- stopping is the safe error.
        if _contains_phrase(text, HOLD_WORDS):
            if conf_ok and asr_confidence >= self.stop_conf_min:
                self._pending = None
                self._record(now, "hold")
                return VoiceResult(
                    "hold", "Holding position.",
                    intent=Intent("hold", source="voice"),
                    reason="SIM: anyone-can-hold voice hold")
            return VoiceResult("ignored", "",
                               reason="SIM: hold below ASR floor")

        # 2) Confirmation / cancellation of a pending request.
        if self._pending is not None:
            if _contains_phrase(text, _CANCEL_WORDS):
                kind = self._pending.kind
                self._pending = None
                self._record(now, "cancelled", kind)
                return VoiceResult("ignored", "Cancelled.",
                                   reason="SIM: pending voice "
                                          "request cancelled")
            if _contains_phrase(text, _CONFIRM_WORDS):
                if not session_authenticated:
                    self._pending = None
                    return VoiceResult(
                        "refused",
                        "That needs an authenticated local session.",
                        reason="SIM: confirm without authenticated "
                               "session refused")
                if not conf_ok or asr_confidence < self.conf_min:
                    return VoiceResult(
                        "confirm_needed",
                        "Say confirm again, clearly.",
                        reason="SIM: confirm below ASR threshold; "
                               "pending kept until expiry")
                req = self._pending
                self._pending = None
                req.confirmed = True
                req.expires_t = now + self.request_ttl_s
                self._record(now, "request", req.kind)
                return VoiceResult(
                    "request", f"Confirmed: {req.kind}.",
                    request=req,
                    reason="SIM: confirmed voice request for the "
                           "brain (not a governor intent)")
            # Anything else while pending: do not stack commands.
            return VoiceResult(
                "confirm_needed",
                "Say confirm or cancel first.",
                reason="SIM: command while confirmation pending "
                       "not stacked")

        # 3) Refusals before grammar (speed/pursuit/safety/identity).
        for phrases, why in _REFUSALS:
            if _contains_phrase(text, phrases):
                self._record(now, "refused")
                return VoiceResult("refused", f"Can't do that: {why}.",
                                   reason=f"SIM: refused — {why}")

        # 4) Actuating grammar: wake phrase + session + confidence.
        matched = None
        for phrases, kind, needs_confirm in _GRAMMAR:
            if _contains_phrase(text, phrases):
                matched = (kind, needs_confirm)
                break
        if matched is None:
            return VoiceResult(
                "ignored", "",
                reason="SIM: outside voice grammar allowlist; "
                       "ignored, not reinterpreted")
        kind, needs_confirm = matched
        if not _contains_phrase(text, WAKE_PHRASES):
            return VoiceResult(
                "ignored", "",
                reason="SIM: actuating command without wake phrase "
                       "ignored (stop/hold need none)")
        if not conf_ok or asr_confidence < self.conf_min:
            return VoiceResult(
                "ignored", "",
                reason="SIM: actuating command below ASR "
                       "confidence threshold ignored")
        if not session_authenticated:
            self._record(now, "refused", kind)
            return VoiceResult(
                "refused",
                "That needs an authenticated local session.",
                reason="SIM: actuating voice command without "
                       "authenticated session refused (voice alone "
                       "proves no identity)")
        req = VoiceRequest(kind, now, now + self.confirm_ttl_s,
                           confirmed=not needs_confirm)
        if needs_confirm:
            self._pending = req
            self._record(now, "pending_confirm", kind)
            return VoiceResult(
                "pending_confirm",
                f"Confirm {kind}? Say confirm or cancel.",
                reason="SIM: actuating voice command needs a "
                       "confirmation turn")
        req.expires_t = now + self.request_ttl_s
        self._record(now, "request", kind)
        return VoiceResult("request", f"OK: {kind}.", request=req,
                           reason="SIM: non-actuating voice request "
                                  "for the brain")


def brain_intent_from_voice(request, token, now, speed_scale=1.0):
    """Brain-side conversion: confirmed VoiceRequest -> Intent.

    The token is supplied by the brain (voice never holds one) and
    the result is source="brain", so it still passes every governor
    gate (token, caps, geofence, obstacle, heartbeat). Returns None
    for unconfirmed/expired/unknown requests — never a best guess.
    patrol/return map to a modest forward set-point the brain's
    route follower would normally own; this mock mapping exists so
    the seam is testable, and speed_scale (e.g. night profile) can
    only reduce it. status/quiet/night_* are non-motion: None.
    """
    if not isinstance(request, VoiceRequest) or not request.confirmed:
        return None
    if not (_finite(now) and request.issued_t <= now
            <= request.expires_t):
        return None
    if not (_finite(speed_scale) and 0.0 <= speed_scale <= 1.0):
        return None
    kind = request.kind
    if kind in ("patrol", "return"):
        vx = min(0.3, MAX_SPEED) * speed_scale  # modest, under cap
        return Intent("move", vx=vx, source="brain", token=token)
    if kind == "stand":
        return Intent("stand", source="brain", token=token)
    if kind == "sit":
        return Intent("sit", source="brain", token=token)
    if kind.startswith("trick:"):
        name = kind.split(":", 1)[1]
        if name not in ALLOWED_TRICKS:
            return None
        return Intent("trick", trick=name, source="brain",
                      token=token)
    return None  # status/quiet/night_*/unknown: no motion intent

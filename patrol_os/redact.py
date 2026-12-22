"""Central secret redaction / log-text hygiene (Lane C).

One implementation for audit detail, alerts, perception errors and
transport-gateway audit entries, so no caller can forget or drift.
Bound first (a multi-MB hostile string must not be copied whole),
strip controls/bidi (log forging, terminal escapes, spoofing),
redact secret-looking values. Ordinary prose such as
"unauthorized move" / "ack auth failed" is NOT mangled: auth/session
words only redact in explicit assignment form.

This is defence in depth, not a guarantee: never put a secret in a
log line in the first place, and never serialize Intent/BodyD/
Governor objects (dataclasses.asdict(Intent) still carries the
token field; use Intent.redacted_dict()).
"""
import re

_CONTROL_RE = re.compile(
    r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ufeff]")
_SECRET_WORDS = (
    r"(?:api[\s_-]?key|aes(?:[\s_-]?128)?[\s_-]?key|"
    r"access[\s_-]?key|private[\s_-]?key|secret|token|"
    r"password|passwd|pwd|psk|credential)")
_SECRET_LABEL = (
    r"(?:[A-Za-z0-9]+[_-])*" + _SECRET_WORDS +
    r"(?:[_-][A-Za-z0-9]+)*")
# label=value / label: value / label is value / "label": "value"
# (auth/session/cookie/bare key included only in this explicit
# assignment form, so prose is untouched). Lane C additions vs WS6:
# bare `key=` (AES key under its short name), JSON-style quoted
# labels/values, Authorization Basic/Digest (WS6 caught Bearer only,
# so `Authorization: Basic <b64>` persisted verbatim).
_SECRET_EQ_RE = re.compile(
    r"(?i)([\"']?\b(?:" + _SECRET_LABEL +
    r"|(?:[A-Za-z0-9]+[_-])*(?:auth|session|cookie|key)"
    r"(?:[_-][A-Za-z0-9]+)*)[\"']?)"
    r"(\s*(?:is|:|=)\s*)(\"[^\"]*\"|'[^']*'|\S+)")
# label<space>value for strong secret words only.
_SECRET_SPACE_RE = re.compile(
    r"(?i)\b(" + _SECRET_LABEL + r")\s+(\S+)")
_BEARER_RE = re.compile(r"(?i)\b(Bearer|Basic|Digest)\s+\S+")
_AUTH_HEADER_RE = re.compile(
    r"(?i)\b(Authorization|Proxy-Authorization)(\s*:\s*)\S+(?:\s+\S+)?")
_URL_USERINFO_RE = re.compile(r"(://[^/\s:@]+:)[^/\s@]+(@)")
# PEM private-key blocks: redact the body, keep the marker visible
# so an operator can see a key was pasted into a log.
_PEM_RE = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?"
    r"(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.S)


def sanitize_log_text(text, limit=1024):
    """Bound, strip controls/bidi, redact secret-looking values."""
    if not isinstance(text, str):
        # Never repr()/str() an arbitrary object: a hostile/buggy
        # __repr__ can embed a secret (or raise). Plain numbers are
        # safe and keep audit kinds readable; anything else is a
        # type name only.
        if type(text) in (int, float, bool):
            text = str(text)
        else:
            text = f"<{type(text).__name__}>"
    if len(text) > limit:
        text = text[:limit]
    text = text.encode("utf-8", "replace").decode("utf-8")
    text = _CONTROL_RE.sub("?", text)
    text = _PEM_RE.sub("<redacted private key>", text)
    text = _URL_USERINFO_RE.sub(r"\1<redacted>\2", text)
    text = _AUTH_HEADER_RE.sub(r"\1\2<redacted>", text)
    text = _BEARER_RE.sub(r"\1 <redacted>", text)
    text = _SECRET_EQ_RE.sub(r"\1=<redacted>", text)
    text = _SECRET_SPACE_RE.sub(r"\1=<redacted>", text)
    if len(text) > limit:
        marker = "...[truncated]"
        text = text[:max(0, limit - len(marker))] + marker
    return text


def safe_exception_text(exc, limit=512):
    """Exception -> log-safe text: type name + sanitized message.

    Never repr(exc) raw: adapter/backend exceptions can echo the
    AES key, a bearer token, or a credentialed URL.
    """
    try:
        msg = str(exc)
    except Exception:
        msg = "<unprintable exception>"
    return sanitize_log_text(f"{type(exc).__name__}: {msg}", limit)

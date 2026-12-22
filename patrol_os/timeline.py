"""Event timeline + patrol report generator (Lane C).

Turns what happened during a patrol (scenario events, governor audit
entries, alerts) into one ordered, bounded, secret-safe timeline and
a human-readable report (Markdown / text / JSON).

Hard rules, matching the rest of Patrol OS:
- SIM/MOCK ONLY. Every rendered report carries SIM_LABEL in its
  header and footer. Nothing here is evidence about a real Go2 Air;
  a report generated from mock data must never read as a robot log.
- Read-only: this module holds no adapter, submits no intents, and
  cannot move anything. Caps are imported only to *check* recorded
  velocities against them, never to change them.
- Secret-safe: detail/source/data/facts pass through redact.py;
  secret-named data keys are dropped to "<redacted>" regardless of
  value; arbitrary objects are never repr()'d (type name only), so a
  hostile __repr__ cannot leak a token into a report.
- Bounded + honest: retention is capped and evictions are counted
  (dropped_events), out-of-order and unknown-time events are counted,
  malformed audit entries become visible warn events, never crashes
  and never silently vanished rows.
- No identity: person events are counts/zones only (D-002). This
  module has no field for a name, face, or image, by design.

UNTESTED on hardware; there is no hardware path here at all.
"""
import json
import math
from dataclasses import dataclass, field

from .governor import MAX_SPEED, MAX_TURN
from .redact import sanitize_log_text

SIM_LABEL = ("SIM/MOCK ONLY — UNTESTED on a real Go2 Air; "
             "no robot was commanded")
SEVERITIES = ("info", "warn", "alert", "stop", "fault")
# Governor audit kinds that are high-volume at 20 Hz: skipped by
# default on ingest (and counted), everything else is timeline-worthy.
_AUDIT_SKIP_KINDS = frozenset({"intent"})
_AUDIT_SEVERITY = {
    "estop": "fault", "fault": "fault", "port-error": "fault",
    "stop": "stop", "alert": "alert", "ack-refused": "alert",
    "reject": "warn", "ack": "info", "cmd": "info",
}
_SECRET_KEY_WORDS = ("token", "secret", "password", "passwd", "pwd",
                     "credential", "api_key", "apikey", "aes",
                     "private_key", "session", "cookie", "auth")
_MAX_DATA_KEYS = 32
_MAX_DATA_ITEMS = 32
_MAX_DATA_DEPTH = 3


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) \
        and math.isfinite(v)


def _sanitize_value(v, depth=0):
    """JSON-safe, bounded, secret-safe copy of an arbitrary value."""
    if v is None or isinstance(v, bool):
        return v
    if _is_num(v):
        return float(v) if isinstance(v, float) else v
    if isinstance(v, str):
        return sanitize_log_text(v, 256)
    if depth >= _MAX_DATA_DEPTH:
        return f"<{type(v).__name__} truncated>"
    if isinstance(v, dict):
        out = {}
        for k in list(v)[:_MAX_DATA_KEYS]:
            key = sanitize_log_text(k, 64) if isinstance(k, str) \
                else f"<{type(k).__name__} key>"
            if any(w in key.lower() for w in _SECRET_KEY_WORDS):
                out[key] = "<redacted>"
            else:
                out[key] = _sanitize_value(v[k], depth + 1)
        if len(v) > _MAX_DATA_KEYS:
            out["<truncated>"] = f"{len(v) - _MAX_DATA_KEYS} more keys"
        return out
    if isinstance(v, (list, tuple)):
        items = [_sanitize_value(x, depth + 1)
                 for x in list(v)[:_MAX_DATA_ITEMS]]
        if len(v) > _MAX_DATA_ITEMS:
            items.append(f"<{len(v) - _MAX_DATA_ITEMS} more items>")
        return items
    # Numbers that are non-finite, and everything else: type only.
    # Never repr()/str() an arbitrary object into a report.
    if isinstance(v, (int, float)):
        return "<non-finite number>"
    return f"<{type(v).__name__}>"


def _sanitize_data(data):
    if data is None:
        return {}
    if not isinstance(data, dict):
        return {"value": _sanitize_value(data)}
    return _sanitize_value(data)


@dataclass(frozen=True)
class TimelineEvent:
    seq: int
    t: object          # float sim-seconds, or None = time unknown
    kind: str
    detail: str
    severity: str = "info"
    source: str = "scenario"
    data: dict = field(default_factory=dict)

    def to_dict(self):
        return {"seq": self.seq, "t": self.t, "kind": self.kind,
                "detail": self.detail, "severity": self.severity,
                "source": self.source, "data": dict(self.data)}


class EventTimeline:
    """Bounded, append-only event timeline for one patrol run."""

    def __init__(self, max_events=5000):
        if isinstance(max_events, bool) \
                or not isinstance(max_events, int) or max_events < 10:
            raise ValueError("max_events must be int >= 10")
        self.max_events = max_events
        self._events = []
        self._seq = 0
        self.dropped_events = 0     # evicted by the cap, counted
        self.out_of_order_events = 0
        self._last_known_t = None

    def __len__(self):
        return len(self._events)

    def record(self, t, kind, detail, severity="info",
               source="scenario", data=None):
        """Append one event. Programmer errors raise (bad severity,
        empty kind, negative/non-finite t); use t=None for an event
        whose time is genuinely unknown (audit sentinel)."""
        if severity not in SEVERITIES:
            raise ValueError(f"severity must be one of {SEVERITIES}")
        if t is not None and not (_is_num(t) and t >= 0):
            raise ValueError("t must be finite >= 0 or None (unknown)")
        kind = sanitize_log_text(kind, 128).strip()
        if not kind:
            raise ValueError("kind must be non-empty")
        ev = TimelineEvent(
            seq=self._seq, t=(None if t is None else float(t)),
            kind=kind, detail=sanitize_log_text(detail, 1024),
            severity=severity,
            source=sanitize_log_text(source, 64) or "scenario",
            data=_sanitize_data(data))
        self._seq += 1
        if ev.t is not None:
            if self._last_known_t is not None \
                    and ev.t < self._last_known_t:
                self.out_of_order_events += 1
            self._last_known_t = max(
                ev.t, self._last_known_t or ev.t)
        self._events.append(ev)
        overflow = len(self._events) - self.max_events
        if overflow > 0:
            del self._events[:overflow]
            self.dropped_events += overflow
        return ev

    # ---- ingest from existing Patrol OS records (never raises) ----
    def ingest_audit(self, entries, include_intents=False,
                     include_move_cmds=False):
        """Governor AuditLog.entries -> timeline events.

        High-volume kinds (per-tick intents, Move cmds) are skipped
        by default and counted in the return value, not hidden.
        Malformed entries become warn events (type name only, never
        repr). The audit unknown-time sentinel (t=-1) becomes t=None.
        Returns {"ingested": n, "skipped": n, "malformed": n}.
        """
        counts = {"ingested": 0, "skipped": 0, "malformed": 0}
        try:
            iterator = iter(entries)
        except TypeError:
            self.record(None, "malformed-audit-entry",
                        f"audit entries not iterable "
                        f"({type(entries).__name__})",
                        severity="warn", source="audit")
            counts["malformed"] += 1
            return counts
        for e in iterator:
            if not isinstance(e, dict) \
                    or not isinstance(e.get("kind"), str) \
                    or "detail" not in e:
                self.record(None, "malformed-audit-entry",
                            f"entry type {type(e).__name__} "
                            f"missing kind/detail",
                            severity="warn", source="audit")
                counts["malformed"] += 1
                continue
            kind = e["kind"]
            detail = e["detail"] if isinstance(e["detail"], str) \
                else f"<{type(e['detail']).__name__} detail>"
            if kind in _AUDIT_SKIP_KINDS and not include_intents:
                counts["skipped"] += 1
                continue
            if kind == "cmd" and detail.startswith("Move ") \
                    and not include_move_cmds:
                counts["skipped"] += 1
                continue
            t = e.get("t")
            t = float(t) if _is_num(t) and t >= 0 else None
            self.record(t, f"audit:{kind}", detail,
                        severity=_AUDIT_SEVERITY.get(kind, "info"),
                        source="audit")
            counts["ingested"] += 1
        return counts

    def ingest_alerts(self, alerts):
        """Governor alerts [(t, msg), ...] -> timeline events."""
        counts = {"ingested": 0, "malformed": 0}
        try:
            iterator = iter(alerts)
        except TypeError:
            iterator = iter(())
            counts["malformed"] += 1
        for a in iterator:
            try:
                t, msg = a
            except Exception:
                self.record(None, "malformed-alert",
                            f"alert type {type(a).__name__}",
                            severity="warn", source="alerts")
                counts["malformed"] += 1
                continue
            self.record(float(t) if _is_num(t) and t >= 0 else None,
                        "alert",
                        msg if isinstance(msg, str)
                        else f"<{type(msg).__name__} alert>",
                        severity="alert", source="governor")
            counts["ingested"] += 1
        return counts

    def merge(self, other):
        """Append another timeline's events (no dedupe: repeats are
        evidence). Returns count merged."""
        n = 0
        for ev in other.sorted_events():
            self.record(ev.t, ev.kind, ev.detail,
                        severity=ev.severity, source=ev.source,
                        data=dict(ev.data))
            n += 1
        return n

    # ---- views ----
    def sorted_events(self):
        """Known-time events ascending (stable by seq); unknown-time
        events last, in record order. Sorting never invents a time."""
        known = [e for e in self._events if e.t is not None]
        unknown = [e for e in self._events if e.t is None]
        known.sort(key=lambda e: (e.t, e.seq))
        return known + unknown

    def summary(self):
        events = self.sorted_events()
        by_kind, by_severity = {}, {}
        transitions = []
        max_speed = max_turn = 0.0
        cap_violations = 0
        for e in events:
            by_kind[e.kind] = by_kind.get(e.kind, 0) + 1
            by_severity[e.severity] = \
                by_severity.get(e.severity, 0) + 1
            if e.kind == "state":
                transitions.append(
                    f"{e.data.get('from', '?')}->{e.data.get('to', '?')}")
            vx, vy, vyaw = (e.data.get("vx"), e.data.get("vy"),
                            e.data.get("vyaw"))
            if _is_num(vx) and _is_num(vy):
                speed = math.hypot(vx, vy)
                max_speed = max(max_speed, speed)
                if speed > MAX_SPEED + 1e-9:
                    cap_violations += 1
            if _is_num(vyaw):
                max_turn = max(max_turn, abs(vyaw))
                if abs(vyaw) > MAX_TURN + 1e-9:
                    cap_violations += 1
            # Scenario rigs record one motion-peaks event instead of
            # 20 Hz Move rows; peaks get the same cap check.
            peak_v, peak_w = (e.data.get("peak_speed_mps"),
                              e.data.get("peak_turn_radps"))
            if _is_num(peak_v):
                max_speed = max(max_speed, peak_v)
                if peak_v > MAX_SPEED + 1e-9:
                    cap_violations += 1
            if _is_num(peak_w):
                max_turn = max(max_turn, abs(peak_w))
                if abs(peak_w) > MAX_TURN + 1e-9:
                    cap_violations += 1
        known_t = [e.t for e in events if e.t is not None]
        return {
            "label": SIM_LABEL,
            "events": len(events),
            "dropped_events": self.dropped_events,
            "out_of_order_events": self.out_of_order_events,
            "unknown_time_events": len(events) - len(known_t),
            "duration_s": (round(max(known_t) - min(known_t), 3)
                           if known_t else None),
            "first_t": min(known_t) if known_t else None,
            "last_t": max(known_t) if known_t else None,
            "by_kind": dict(sorted(by_kind.items())),
            "by_severity": {s: by_severity[s] for s in SEVERITIES
                            if s in by_severity},
            "state_transitions": transitions,
            "max_recorded_speed_mps": round(max_speed, 4),
            "max_recorded_turn_radps": round(max_turn, 4),
            "cap_violations": cap_violations,
            "caps_mps_radps": [MAX_SPEED, MAX_TURN],
        }


@dataclass
class PatrolReport:
    """One patrol run, rendered. Every rendering carries SIM_LABEL."""
    title: str
    outcome: str
    facts: dict
    summary: dict
    events: list          # list[TimelineEvent], sorted

    def to_dict(self):
        return {"label": SIM_LABEL, "title": self.title,
                "outcome": self.outcome, "facts": self.facts,
                "summary": self.summary,
                "events": [e.to_dict() for e in self.events]}

    def to_json(self, indent=2):
        return json.dumps(self.to_dict(), indent=indent,
                          sort_keys=True, ensure_ascii=False)

    @staticmethod
    def _fmt_t(t):
        return "t=unknown" if t is None else f"t={t:8.2f}s"

    def render_text(self):
        lines = [f"Patrol report: {self.title}", SIM_LABEL,
                 f"Outcome: {self.outcome}", "", "Facts:"]
        for k in sorted(self.facts):
            lines.append(f"  {k}: {self.facts[k]}")
        s = self.summary
        lines += ["", f"Events: {s['events']} "
                      f"(dropped {s['dropped_events']}, "
                      f"unknown-time {s['unknown_time_events']}, "
                      f"out-of-order {s['out_of_order_events']})",
                  f"Duration: {s['duration_s']}s  "
                  f"cap violations: {s['cap_violations']} "
                  f"(caps {s['caps_mps_radps'][0]} m/s / "
                  f"{s['caps_mps_radps'][1]} rad/s)",
                  "", "Timeline:"]
        for e in self.events:
            lines.append(f"  {self._fmt_t(e.t)} [{e.severity:5s}] "
                         f"{e.kind}: {e.detail}")
        lines += ["", SIM_LABEL]
        return "\n".join(lines) + "\n"

    def render_markdown(self):
        def esc(text):
            return str(text).replace("|", "\\|") \
                            .replace("`", "'").replace("\n", " ")
        lines = [f"# Patrol report: {esc(self.title)}", "",
                 f"**{SIM_LABEL}.**", "",
                 f"**Outcome:** {esc(self.outcome)}", "",
                 "## Facts", "", "| Fact | Value |", "|---|---|"]
        for k in sorted(self.facts):
            lines.append(f"| {esc(k)} | {esc(self.facts[k])} |")
        s = self.summary
        lines += ["", "## Summary", "",
                  f"- Events: {s['events']} (dropped "
                  f"{s['dropped_events']}, unknown-time "
                  f"{s['unknown_time_events']}, out-of-order "
                  f"{s['out_of_order_events']})",
                  f"- Duration: {s['duration_s']}s",
                  f"- Max recorded speed/turn: "
                  f"{s['max_recorded_speed_mps']} m/s / "
                  f"{s['max_recorded_turn_radps']} rad/s "
                  f"(caps {s['caps_mps_radps'][0]} / "
                  f"{s['caps_mps_radps'][1]}; violations "
                  f"{s['cap_violations']})",
                  f"- State transitions: "
                  f"{', '.join(s['state_transitions']) or 'none'}",
                  "", "## Timeline", "",
                  "| t (sim-s) | Severity | Kind | Detail |",
                  "|---|---|---|---|"]
        for e in self.events:
            t = "unknown" if e.t is None else f"{e.t:.2f}"
            lines.append(f"| {t} | {e.severity} | {esc(e.kind)} "
                         f"| {esc(e.detail)} |")
        lines += ["", f"**{SIM_LABEL}.**", ""]
        return "\n".join(lines)


def build_report(timeline, title="patrol", outcome="unknown",
                 facts=None):
    """Timeline -> PatrolReport. Title/outcome/facts are sanitized
    like event data; the SIM label is not caller-controlled."""
    return PatrolReport(
        title=sanitize_log_text(title, 128) or "patrol",
        outcome=sanitize_log_text(outcome, 256) or "unknown",
        facts=_sanitize_data(facts),
        summary=timeline.summary(),
        events=timeline.sorted_events())


# Alias matching the lane wording ("report generator").
generate_report = build_report

"""Lane C: event timeline/report generator + sim scenarios.

SIM/MOCK ONLY. Scenarios drive BodyD/Governor/MockAdapter; nothing
here touches a real adapter, and caps are pinned unchanged.
"""
import io
import json
import math
import re
import unittest
from contextlib import redirect_stdout

from patrol_os.governor import MAX_SPEED, MAX_TURN, MOVE_HZ
from patrol_os.port import RealWebRTCAdapter
from patrol_os.scenarios import SCENARIOS, main, run_all, run_scenario
from patrol_os.timeline import (SIM_LABEL, EventTimeline, build_report,
                                generate_report)


class TestTimelineBasics(unittest.TestCase):
    def test_record_sort_unknown_last_and_summary(self):
        tl = EventTimeline()
        tl.record(2.0, "state", "MOVING -> STOPPING",
                  data={"from": "MOVING", "to": "STOPPING"})
        tl.record(1.0, "waypoint", "reached 1/4")   # out of order
        tl.record(None, "note", "time unknown")
        tl.record(3.0, "alert", "something", severity="alert")
        events = tl.sorted_events()
        self.assertEqual([e.t for e in events], [1.0, 2.0, 3.0, None])
        s = tl.summary()
        self.assertEqual(s["label"], SIM_LABEL)
        self.assertEqual(s["events"], 4)
        self.assertEqual(s["out_of_order_events"], 1)
        self.assertEqual(s["unknown_time_events"], 1)
        self.assertEqual(s["duration_s"], 2.0)
        self.assertEqual(s["state_transitions"], ["MOVING->STOPPING"])
        self.assertEqual(s["by_severity"], {"info": 3, "alert": 1})
        self.assertEqual(s["caps_mps_radps"], [0.6, 0.8])

    def test_validation_raises(self):
        tl = EventTimeline()
        for args in [(-1.0, "k", "d"), (float("nan"), "k", "d"),
                     (float("inf"), "k", "d"), (0.0, "", "d"),
                     (0.0, "   ", "d")]:
            with self.assertRaises(ValueError):
                tl.record(*args)
        with self.assertRaises(ValueError):
            tl.record(0.0, "k", "d", severity="critical")
        with self.assertRaises(ValueError):
            EventTimeline(max_events=5)
        self.assertEqual(len(tl), 0)

    def test_bounded_retention_counts_drops(self):
        tl = EventTimeline(max_events=10)
        for i in range(25):
            tl.record(float(i), "tick", f"event {i}")
        self.assertEqual(len(tl), 10)
        self.assertEqual(tl.dropped_events, 15)
        self.assertEqual(tl.summary()["dropped_events"], 15)
        self.assertEqual(tl.sorted_events()[0].detail, "event 15")

    def test_merge_keeps_repeats(self):
        a, b = EventTimeline(), EventTimeline()
        a.record(1.0, "alert", "same", severity="alert")
        b.record(1.0, "alert", "same", severity="alert")
        self.assertEqual(a.merge(b), 1)
        self.assertEqual(len(a), 2)  # repeats are evidence, no dedupe


class TestTimelineSecretSafety(unittest.TestCase):
    def test_secret_keys_and_assignments_redacted(self):
        tl = EventTimeline()
        tl.record(0.0, "note", "motion token=supersecretvalue123 ok",
                  data={"motion_token": "supersecretvalue123",
                        "nested": {"password": "hunter2hunter2"},
                        "battery_pct": 55})
        blob = json.dumps(build_report(tl).to_dict())
        self.assertNotIn("supersecretvalue123", blob)
        self.assertNotIn("hunter2hunter2", blob)
        self.assertIn("<redacted>", blob)
        self.assertIn("55", blob)

    def test_hostile_repr_never_called(self):
        class Hostile:
            def __repr__(self):
                raise AssertionError("repr must not be called")
            __str__ = __repr__
        tl = EventTimeline()
        tl.record(0.0, "note", Hostile(), data={"obj": Hostile(),
                                                "nan": float("nan")})
        report = build_report(tl, title=Hostile(),
                              facts={"x": Hostile()})
        blob = report.to_json()
        self.assertIn("Hostile", blob)          # type name only
        self.assertIn("<non-finite number>", blob)

    def test_data_bounded(self):
        tl = EventTimeline()
        tl.record(0.0, "note", "x",
                  data={f"k{i}": i for i in range(100)} |
                       {"big": list(range(100))})
        data = tl.sorted_events()[0].data
        self.assertLessEqual(len(data), 33)
        self.assertIn("<truncated>", data)


class TestTimelineIngest(unittest.TestCase):
    ENTRIES = [
        {"t": 0.0, "kind": "intent", "detail": "move vx=0.40"},
        {"t": 0.0, "kind": "cmd", "detail": "Move vx=0.40 vy=0.00"},
        {"t": 1.0, "kind": "cmd", "detail": "StandUp+BalanceStand"},
        {"t": 2.0, "kind": "stop", "detail": "intent-stop: graded"},
        {"t": 3.0, "kind": "reject", "detail": "unauthorized move"},
        {"t": -1.0, "kind": "alert", "detail": "unknown-time alert"},
        {"t": 4.0, "kind": "estop", "detail": "dashboard-estop"},
        "not-a-dict",
        {"kind": 7, "detail": "bad kind"},
        {"kind": "cmd"},                        # missing detail
    ]

    def test_ingest_audit_skips_high_volume_and_counts(self):
        tl = EventTimeline()
        counts = tl.ingest_audit(self.ENTRIES)
        self.assertEqual(counts, {"ingested": 5, "skipped": 2,
                                  "malformed": 3})
        kinds = [e.kind for e in tl.sorted_events()]
        self.assertIn("audit:stop", kinds)
        self.assertIn("malformed-audit-entry", kinds)
        alert = [e for e in tl.sorted_events()
                 if e.kind == "audit:alert"][0]
        self.assertIsNone(alert.t)              # -1 sentinel -> unknown
        estop = [e for e in tl.sorted_events()
                 if e.kind == "audit:estop"][0]
        self.assertEqual(estop.severity, "fault")

    def test_ingest_audit_include_flags(self):
        tl = EventTimeline()
        counts = tl.ingest_audit(self.ENTRIES, include_intents=True,
                                 include_move_cmds=True)
        self.assertEqual(counts["skipped"], 0)
        self.assertEqual(counts["ingested"], 7)

    def test_ingest_non_iterable_never_raises(self):
        tl = EventTimeline()
        self.assertEqual(tl.ingest_audit(42)["malformed"], 1)
        self.assertEqual(tl.ingest_alerts(None)["malformed"], 1)

    def test_ingest_alerts(self):
        tl = EventTimeline()
        counts = tl.ingest_alerts(
            [(1.0, "link lost"), ("bad",), (2.0, "restored")])
        self.assertEqual(counts, {"ingested": 2, "malformed": 1})
        self.assertEqual(tl.summary()["by_kind"]["alert"], 2)


class TestReportGenerator(unittest.TestCase):
    def _report(self):
        tl = EventTimeline()
        tl.record(0.0, "scenario-start", "yard | pipe `tick`")
        tl.record(1.0, "command", "Move",
                  data={"vx": 0.4, "vy": 0.0, "vyaw": 0.2})
        tl.record(2.0, "scenario-end", "done")
        return build_report(tl, title="yard", outcome="complete",
                            facts={"moves": 10})

    def test_all_renderings_carry_sim_label(self):
        r = self._report()
        for blob in (r.render_text(), r.render_markdown(),
                     r.to_json()):
            self.assertIn(SIM_LABEL, blob)
        self.assertTrue(r.render_text().rstrip().endswith(SIM_LABEL))
        self.assertEqual(r.to_dict()["label"], SIM_LABEL)
        self.assertIs(generate_report, build_report)

    def test_markdown_escapes_pipes(self):
        md = self._report().render_markdown()
        self.assertIn("yard \\| pipe", md)
        self.assertIn("| t (sim-s) |", md)

    def test_cap_violation_detection(self):
        tl = EventTimeline()
        tl.record(0.0, "command", "Move",
                  data={"vx": 0.6, "vy": 0.6, "vyaw": 0.9})
        s = tl.summary()
        self.assertEqual(s["cap_violations"], 2)  # speed + turn
        self.assertAlmostEqual(s["max_recorded_speed_mps"],
                               math.hypot(0.6, 0.6), places=3)

    def test_label_not_caller_controlled(self):
        tl = EventTimeline()
        tl.record(0.0, "note", "x")
        r = build_report(tl, facts={"label": "REAL ROBOT LOG"})
        self.assertEqual(r.to_dict()["label"], SIM_LABEL)


class TestScenarios(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = {r.name: r for r in run_all()}

    def test_registry_and_unknown(self):
        self.assertEqual(sorted(SCENARIOS),
                         ["intruder", "link_loss", "low_battery",
                          "rain_abort", "yard_patrol"])
        with self.assertRaises(ValueError):
            run_scenario("nope")

    def test_all_expectations_met_sim_only(self):
        for name, r in self.results.items():
            with self.subTest(scenario=name):
                self.assertTrue(r.expectation_met, r.outcome)
                self.assertEqual(r.label, SIM_LABEL)
                self.assertEqual(r.final_state, "IDLE")
                self.assertTrue(r.metrics["audit_ok"])
                self.assertEqual(r.metrics["cap_violations"], 0)
                self.assertLessEqual(r.metrics["max_speed_mps"],
                                     MAX_SPEED)
                self.assertLessEqual(r.metrics["max_turn_radps"],
                                     MAX_TURN)
                self.assertIn(SIM_LABEL, r.report.render_markdown())
                self.assertEqual(
                    r.report.summary["max_recorded_speed_mps"],
                    r.metrics["max_speed_mps"])
                self.assertEqual(r.report.summary["cap_violations"], 0)
                kinds = [e.kind for e in r.timeline.sorted_events()]
                self.assertEqual(kinds[0], "scenario-start")
                self.assertEqual(kinds[-1], "scenario-end")
                # No 64-hex token/hash strings leak into the report.
                self.assertIsNone(re.search(
                    r"\b[0-9a-f]{64}\b", r.report.to_json()))

    def test_yard_patrol(self):
        r = self.results["yard_patrol"]
        self.assertEqual(r.outcome, "route-complete")
        self.assertTrue(r.metrics["route_done"])
        self.assertGreaterEqual(len(r.metrics["tag_fixes"]), 2)
        self.assertIn("Damp", r.metrics["commands"])
        self.assertGreater(r.metrics["distance_m"], 10.0)

    def test_intruder(self):
        r = self.results["intruder"]
        self.assertEqual(r.metrics["moves_during_confirmed_stop"], 0)
        self.assertLess(r.metrics["stop_confirmed_t"],
                        r.metrics["cleared_t"])
        self.assertLess(r.metrics["cleared_t"], r.metrics["resumed_t"])
        details = " ".join(e.detail
                           for e in r.timeline.sorted_events())
        self.assertIn("no identity", details)
        self.assertIn("scripted", r.report.render_text())

    def test_rain_abort(self):
        r = self.results["rain_abort"]
        self.assertEqual(r.metrics["moves_after_rain"], 0)
        self.assertFalse(r.metrics["auto_resumed"])
        self.assertFalse(r.metrics["route_done"])
        text = r.report.render_text()
        self.assertIn("no rain sensor", text)
        self.assertIn("UNKNOWN", text)

    def test_low_battery_return_above_governor_floor(self):
        # D-007: trigger 40% > floor 30%, so the return leg moves in
        # the window; sim drain still outruns it and the governor
        # blocks at the floor (margin buys a window, not arrival).
        r = self.results["low_battery"]
        self.assertEqual(
            r.outcome, "battery-return-triggered-above-governor-floor")
        self.assertGreater(r.metrics["min_battery_at_move_pct"], 30.0)
        self.assertLess(r.metrics["return_requested_t"],
                        r.metrics["floor_blocked_t"])
        self.assertGreater(
            r.metrics["return_requested_battery_pct"], 30.0)
        self.assertLessEqual(
            r.metrics["return_requested_battery_pct"], 40.0)
        self.assertGreater(r.metrics["moves_after_return_request"], 0)
        self.assertIn("return trigger 40% > governor floor 30%",
                      r.report.render_text())

    def test_link_loss(self):
        r = self.results["link_loss"]
        self.assertEqual(r.metrics["moves_while_down_or_held"], 0)
        states = r.metrics["states_visited"]
        self.assertLess(states.index("LINK_LOST"),
                        states.index("HELD"))
        self.assertLess(r.metrics["ack_t"], r.metrics["resumed_t"])
        self.assertIn("UNMEASURED", r.report.render_text())

    def test_deterministic_same_seed(self):
        a, b = run_scenario("yard_patrol"), run_scenario("yard_patrol")
        self.assertEqual(a.metrics, b.metrics)
        self.assertEqual(
            [(e.t, e.kind, e.detail) for e in a.timeline.sorted_events()],
            [(e.t, e.kind, e.detail) for e in b.timeline.sorted_events()])

    def test_other_seed_still_completes_yard(self):
        r = run_scenario("yard_patrol", seed=3)
        self.assertTrue(r.expectation_met, r.outcome)

    def test_caps_and_real_adapter_unchanged(self):
        self.assertEqual((MAX_SPEED, MAX_TURN, MOVE_HZ), (0.6, 0.8, 20.0))
        adapter = RealWebRTCAdapter()
        for call in (adapter.stand_up, adapter.balance_stand,
                     adapter.stop_move, adapter.stand_down,
                     adapter.damp):
            with self.assertRaises(NotImplementedError):
                call()
        with self.assertRaises(NotImplementedError):
            adapter.move(0.1, 0.0, 0.0)
        import patrol_os.scenarios as scenarios
        with open(scenarios.__file__) as f:
            self.assertNotIn("RealWebRTCAdapter(", f.read())

    def test_cli_formats(self):
        for fmt in ("text", "markdown", "json"):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["rain_abort", "--format", fmt])
            self.assertEqual(rc, 0)
            self.assertIn(SIM_LABEL, buf.getvalue())
            if fmt == "json":
                parsed = json.loads(buf.getvalue())
                self.assertEqual(parsed["label"], SIM_LABEL)
                self.assertEqual(len(parsed["scenarios"]), 1)


DT_EPS = 0.051

if __name__ == "__main__":
    unittest.main()

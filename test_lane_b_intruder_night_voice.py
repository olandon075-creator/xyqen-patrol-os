"""Lane B: intruder pipeline + night mode + voice commands (SIM/MOCK).

Pins: SIM labels everywhere, no facial ID / identity / voiceprint,
privacy-minimal events (no bbox/frame/transcript stored), governor
sole egress (voice/intruder/night mint no actuating intent, hold no
token, caps 0.6/0.8 unchanged), fail-closed blind/stale/flood,
anyone-can-stop by voice, actuating voice needs wake + authenticated
session + confirmation, night only slows/expands/quiets.
"""
import inspect
import unittest

from patrol_os import (Detection, Intent, MockAdapter, Pose,
                       PerceptionPolicy)
from patrol_os.governor import (ALLOWED_TRICKS, Governor, MAX_SPEED,
                                MAX_TURN, MOVE_HZ)
from patrol_os.intruder import (IntruderPipeline, PersonEvent, Zone,
                                MAX_EVENTS, MAX_TRACKS)
import patrol_os.intruder as intruder_mod
import patrol_os.night as night_mod
import patrol_os.voice as voice_mod
from patrol_os.night import (NightMode, NightProfile, apply_night_scale,
                             audible, night_perception_policy)
from patrol_os.voice import VoiceCommands, brain_intent_from_voice

STRONG = "lane-b-test-token-9f27c1ab84e05d63a7f"  # test fixture only
POSE = Pose(0.0, 0.0, 0.0)
# Person 4 m ahead of pose at origin -> dock-frame ~(4, 0).
PERSON_4M = Detection("person", 0.9, (0.45, 0.2, 0.1, 0.4),
                      distance_m=4.0)
PERSON_CLOSE = Detection("person", 0.9, (0.4, 0.2, 0.2, 0.7),
                         distance_m=1.0)
DRIVEWAY = Zone("driveway", "restricted", 2.0, -2.0, 6.0, 2.0)
PORCH = Zone("porch", "allowed", 2.0, -2.0, 6.0, 2.0)


def confirmed(pipe, det=PERSON_4M, t0=0.0, **kw):
    pipe.observe([det], t0, t0, pose=POSE, **kw)
    return pipe.observe([det], t0 + 0.1, t0 + 0.1, pose=POSE, **kw)


class TestIntruderPipeline(unittest.TestCase):
    def test_restricted_zone_armed_alerts_after_confirmation(self):
        pipe = IntruderPipeline(zones=[DRIVEWAY])
        d1 = pipe.observe([PERSON_4M], 0.0, 0.0, pose=POSE)
        self.assertEqual(d1.action, "none")  # unconfirmed: no alert
        d2 = pipe.observe([PERSON_4M], 0.1, 0.1, pose=POSE)
        self.assertEqual((d2.action, d2.level), ("alert", "alert"))
        kinds = [e.kind for e in d2.events]
        self.assertIn("zone_restricted", kinds)
        ev = [e for e in d2.events if e.kind == "zone_restricted"][0]
        self.assertEqual(ev.zone, "driveway")
        # Honest wording: identity unknown, resident alerts identically.
        self.assertIn("identity unknown", ev.detail)
        self.assertTrue(ev.sim)

    def test_allowed_and_public_zones_do_not_alert(self):
        for zones in ([PORCH], []):
            pipe = IntruderPipeline(zones=zones)
            d = confirmed(pipe)
            self.assertNotEqual(d.action, "alert")
            self.assertNotIn("zone_restricted",
                             [e.kind for e in pipe.events() and d.events])

    def test_restricted_wins_zone_overlap(self):
        pipe = IntruderPipeline(zones=[PORCH, DRIVEWAY])
        self.assertEqual(confirmed(pipe).action, "alert")

    def test_disarmed_person_is_info_only(self):
        pipe = IntruderPipeline(zones=[DRIVEWAY],
                                armed_windows=[(22 * 60, 6 * 60)])
        d = confirmed(pipe, minute_of_day=12 * 60)  # noon, disarmed
        self.assertEqual(d.action, "none")
        self.assertIn("disarmed_person", [e.kind for e in d.events])

    def test_armed_overnight_window_alerts(self):
        pipe = IntruderPipeline(zones=[DRIVEWAY],
                                armed_windows=[(22 * 60, 6 * 60)])
        self.assertEqual(confirmed(pipe, minute_of_day=2 * 60).action,
                         "alert")

    def test_invalid_clock_no_armed_guess(self):
        pipe = IntruderPipeline(zones=[DRIVEWAY],
                                armed_windows=[(22 * 60, 6 * 60)])
        d = confirmed(pipe, minute_of_day=float("nan"))
        self.assertNotEqual(d.action, "alert")
        self.assertIn("clock_invalid",
                      [e["kind"] for e in pipe.events()])

    def test_unknown_range_no_zone_escalation(self):
        pipe = IntruderPipeline(zones=[DRIVEWAY])
        no_range = Detection("person", 0.9, (0.45, 0.2, 0.1, 0.4))
        d = confirmed(pipe, det=no_range)
        self.assertNotEqual(d.action, "alert")  # position unknown

    def test_identity_labels_dropped_never_tracked(self):
        pipe = IntruderPipeline(zones=[DRIVEWAY])
        dets = [Detection("face", 0.99, (0.4, 0.2, 0.2, 0.4),
                          distance_m=4.0),
                Detection("person_id", 0.99, (0.4, 0.2, 0.2, 0.4),
                          distance_m=4.0),
                Detection("recognized_person", 0.99, (0.4, 0.2, 0.2, 0.4),
                          distance_m=4.0)]
        pipe.observe(dets, 0.0, 0.0, pose=POSE)
        d = pipe.observe(dets, 0.1, 0.1, pose=POSE)
        self.assertEqual(d.persons, 0)
        self.assertEqual(pipe.dropped_forbidden, 6)
        # No identity fields exist on the event type at all.
        for f in ("identity", "name", "face", "embedding", "bbox",
                  "image", "frame"):
            self.assertNotIn(f, PersonEvent.__dataclass_fields__)

    def test_events_privacy_minimal_and_sim_labelled(self):
        pipe = IntruderPipeline(zones=[DRIVEWAY])
        confirmed(pipe)
        for ev in pipe.events():
            self.assertTrue(ev["sim"])
            self.assertIn("SIM", ev["source"])
            self.assertIn(ev["distance_bucket"],
                          ("close", "near", "mid", "far", "unknown"))
            self.assertNotIn("bbox", ev)
            self.assertNotIn("4.0", ev["detail"])  # no exact range

    def test_alert_cooldown_dedupes_events_not_state(self):
        pipe = IntruderPipeline(zones=[DRIVEWAY],
                                alert_cooldown_s=60.0,
                                track_expiry_s=1000.0)
        confirmed(pipe)
        d = pipe.observe([PERSON_4M], 1.0, 1.0, pose=POSE)
        # State stays alert; only the event emission is deduped.
        self.assertEqual(d.action, "alert")
        self.assertNotIn("zone_restricted", [e.kind for e in d.events])
        d = pipe.observe([PERSON_4M], 61.0, 61.0, pose=POSE)
        self.assertIn("zone_restricted", [e.kind for e in d.events])

    def test_loitering_escalates(self):
        pipe = IntruderPipeline(zones=[DRIVEWAY], loiter_s=10.0,
                                alert_cooldown_s=1000.0)
        confirmed(pipe)
        d = None
        for t in range(1, 12):  # continuous presence, 1 fps
            d = pipe.observe([PERSON_4M], float(t), float(t), pose=POSE)
        self.assertIn("loitering",
                      [e["kind"] for e in pipe.events()])
        self.assertEqual(d.level, "alert")

    def test_close_person_requests_hold_never_pursuit(self):
        pipe = IntruderPipeline(zones=[])
        d = confirmed(pipe, det=PERSON_CLOSE)
        self.assertEqual(d.action, "hold")
        intent = d.hold_intent()
        self.assertEqual((intent.kind, intent.source),
                         ("hold", "perception"))
        self.assertEqual(intent.token, "")  # holds no motion token
        self.assertTrue(intruder_mod.NO_PURSUIT)

    def test_approaching_person_warns_and_holds(self):
        pipe = IntruderPipeline(zones=[], approach_mps=0.8)
        d = None
        for i, dist in enumerate((6.0, 5.0, 4.0)):
            det = Detection("person", 0.9, (0.45, 0.2, 0.1, 0.4),
                            distance_m=dist)
            d = pipe.observe([det], float(i), float(i), pose=POSE)
        self.assertEqual(d.action, "hold")
        self.assertIn("approaching",
                      [e["kind"] for e in pipe.events()])

    def test_blind_inputs_hold_never_clear(self):
        pipe = IntruderPipeline(zones=[DRIVEWAY])
        for dets, ft, now in ((None, 0.0, 0.0), ("person", 0.0, 0.0),
                              ([], 0.0, 5.0),        # stale
                              ([], 5.0, 0.0),        # future
                              ([PERSON_4M] * 301, 0.0, 0.0),  # flood
                              ([], float("nan"), 0.0)):
            d = IntruderPipeline().observe(dets, ft, now, pose=POSE)
            self.assertEqual(d.action, "hold", (dets, ft, now))
            self.assertIsNotNone(d.hold_intent())

    def test_replay_frame_is_blind(self):
        pipe = IntruderPipeline()
        pipe.observe([], 2.0, 2.0, pose=POSE)
        self.assertEqual(pipe.observe([], 1.0, 2.0, pose=POSE).action,
                         "hold")

    def test_same_frame_does_not_double_confirm(self):
        pipe = IntruderPipeline(zones=[DRIVEWAY])
        pipe.observe([PERSON_4M], 0.0, 0.0, pose=POSE)
        d = pipe.observe([PERSON_4M], 0.0, 0.0, pose=POSE)
        self.assertEqual(d.confirmed_persons, 0)
        self.assertNotEqual(d.action, "alert")

    def test_track_expiry_emits_person_left_and_purge(self):
        pipe = IntruderPipeline(zones=[DRIVEWAY], track_expiry_s=5.0)
        confirmed(pipe)
        d = pipe.observe([], 10.0, 10.0, pose=POSE)
        self.assertIn("person_left", [e.kind for e in d.events])
        pipe.purge()
        self.assertEqual(pipe.events(), [])

    def test_bounded_tracks_and_events(self):
        pipe = IntruderPipeline()
        dets = [Detection("person", 0.9,
                          (i / 100.0, 0.2, 0.01, 0.4),
                          distance_m=4.0 + i) for i in range(40)]
        d = pipe.observe(dets, 0.0, 0.0, pose=POSE)
        self.assertEqual(d.persons, 40)
        self.assertLessEqual(len(pipe._tracks), MAX_TRACKS)
        for i in range(MAX_EVENTS + 50):
            pipe.observe(None, float(i + 1), float(i + 1))
        self.assertLessEqual(len(pipe.events()), MAX_EVENTS)

    def test_zone_and_config_validation(self):
        with self.assertRaises(ValueError):
            Zone("x", "secret", 0, 0, 1, 1)
        with self.assertRaises(ValueError):
            Zone("x", "restricted", 2, 0, 1, 1)  # inverted
        with self.assertRaises(ValueError):
            IntruderPipeline(zones=[DRIVEWAY, DRIVEWAY])  # dup name
        with self.assertRaises(ValueError):
            IntruderPipeline(conf_min=1.5)
        with self.assertRaises(ValueError):
            IntruderPipeline(armed_windows=[(0, 2000)])

    def test_no_adapter_or_motion_surface(self):
        src = inspect.getsource(intruder_mod)
        for banned in ("MockAdapter", "RealWebRTCAdapter", ".move(",
                       "submit_intent"):
            self.assertNotIn(banned, src)


class TestNightMode(unittest.TestCase):
    def test_schedule_day_dusk_night(self):
        nm = NightMode()  # night 19:00-07:00, dusk margin 60m
        self.assertEqual(nm.decide(minute_of_day=12 * 60).mode, "day")
        self.assertEqual(nm.decide(minute_of_day=2 * 60).mode, "night")
        self.assertEqual(nm.decide(minute_of_day=18 * 60 + 30).mode,
                         "dusk")
        self.assertEqual(nm.decide(minute_of_day=6 * 60 + 30).mode,
                         "dusk")

    def test_unknown_light_clock_fails_toward_night(self):
        nm = NightMode()
        p = nm.decide()
        self.assertEqual(p.mode, "unknown")
        self.assertLessEqual(p.speed_scale, 0.5)
        self.assertGreater(p.zone_expand_m, 0)
        self.assertEqual(nm.decide(minute_of_day=float("nan"),
                                   lux=float("nan")).mode, "unknown")

    def test_invalid_lux_outranks_day_schedule(self):
        nm = NightMode()
        self.assertEqual(nm.decide(minute_of_day=12 * 60,
                                   lux=-5).mode, "unknown")

    def test_darker_of_lux_and_schedule_wins(self):
        nm = NightMode()
        self.assertEqual(nm.decide(minute_of_day=12 * 60, lux=2).mode,
                         "night")       # dark at noon (storm/mock)
        nm2 = NightMode()
        self.assertEqual(nm2.decide(minute_of_day=2 * 60, lux=500).mode,
                         "night")       # bright mock lux != day

    def test_lux_hysteresis_no_flap(self):
        nm = NightMode(night_lux=10, day_lux=50)
        self.assertEqual(nm.decide(lux=5).mode, "night")
        self.assertEqual(nm.decide(lux=30).mode, "night")  # in band
        self.assertEqual(nm.decide(lux=60).mode, "day")
        self.assertEqual(nm.decide(lux=30).mode, "dusk")   # in band

    def test_override_expires_never_latches_day(self):
        nm = NightMode(override_ttl_s=60)
        self.assertTrue(nm.set_override("day", now=100.0))
        self.assertEqual(nm.decide(minute_of_day=2 * 60, now=120.0).mode,
                         "day")
        self.assertEqual(nm.decide(minute_of_day=2 * 60, now=200.0).mode,
                         "night")  # expired
        self.assertFalse(nm.set_override("party", now=0.0))

    def test_profiles_can_only_slow_expand_quiet(self):
        for p in (night_mod.DAY, night_mod.DUSK, night_mod.NIGHT,
                  night_mod.UNKNOWN):
            self.assertLessEqual(p.speed_scale, 1.0)
            self.assertGreaterEqual(p.zone_expand_m, 0.0)
            self.assertTrue(p.sim)
        with self.assertRaises(ValueError):
            NightProfile("night", 1.5, 0.0, 0.5, "on", False, 0.5)
        with self.assertRaises(ValueError):
            NightProfile("night", 0.5, -1.0, 0.5, "on", False, 0.5)
        self.assertFalse(night_mod.NIGHT.audible_alerts)
        self.assertFalse(audible(night_mod.NIGHT, "warn"))
        self.assertTrue(audible(night_mod.NIGHT, "alert"))
        self.assertTrue(audible(night_mod.DAY, "info"))

    def test_night_policy_expands_zones_lowers_conf(self):
        day = night_perception_policy(night_mod.DAY)
        night = night_perception_policy(night_mod.NIGHT)
        self.assertGreater(night.stop_m_eff, day.stop_m_eff)
        self.assertGreater(night.slow_m_eff, day.slow_m_eff)
        self.assertLess(night.conf_min, day.conf_min)
        self.assertEqual(night.confirm_frames, day.confirm_frames)
        # Safe-direction base kwargs are preserved, unsafe ones not.
        wide = night_perception_policy(night_mod.NIGHT, stop_m=9.0,
                                       slow_m=10.0, conf_min=0.3)
        self.assertEqual(wide.stop_m, 9.0)
        self.assertEqual(wide.conf_min, 0.3)

    def test_apply_night_scale_only_slows(self):
        intent = Intent("move", vx=0.6, vy=0.0, vyaw=0.8,
                        source="brain", token=STRONG)
        slowed = apply_night_scale(intent, night_mod.NIGHT)
        self.assertAlmostEqual(slowed.vx, 0.3)
        self.assertLessEqual(abs(slowed.vyaw), MAX_TURN)
        stop = Intent("stop", source="voice")
        self.assertIs(apply_night_scale(stop, night_mod.NIGHT), stop)
        bad = apply_night_scale(Intent("move", vx=float("nan")),
                                night_mod.NIGHT)
        self.assertEqual(bad.kind, "stop")
        self.assertEqual(apply_night_scale(intent, None).kind, "stop")

    def test_night_config_validation(self):
        with self.assertRaises(ValueError):
            NightMode(night_lux=50, day_lux=10)  # inverted band
        with self.assertRaises(ValueError):
            NightMode(night_start_min=1500)


class TestVoiceCommands(unittest.TestCase):
    def test_anyone_can_stop_no_wake_no_session(self):
        v = VoiceCommands()
        for phrase in ("stop", "STOP!", "emergency stop", "freeze",
                       "please halt"):
            r = VoiceCommands().handle(phrase, 0.0)
            self.assertEqual(r.action, "stop", phrase)
            self.assertEqual((r.intent.kind, r.intent.source,
                              r.intent.token), ("stop", "voice", ""))
            self.assertIsNone(r.request)
        r = v.handle("hold position", 0.0)
        self.assertEqual(r.action, "hold")

    def test_stop_words_whole_phrase_only(self):
        v = VoiceCommands()
        self.assertNotEqual(v.handle("stopwatch", 0.0).action, "stop")
        self.assertNotEqual(
            VoiceCommands().handle("sitting room", 0.0).action, "stop")

    def test_negated_stop_still_stops_safe_error(self):
        r = VoiceCommands().handle("don't stop", 0.0)
        self.assertEqual(r.action, "stop")

    def test_stop_at_invalid_clock_still_stops(self):
        r = VoiceCommands().handle("stop", float("nan"))
        self.assertEqual(r.action, "stop")
        r = VoiceCommands().handle("hey patrol stand", float("nan"),
                                   session_authenticated=True)
        self.assertEqual(r.action, "refused")

    def test_actuating_needs_wake_session_confirm(self):
        v = VoiceCommands()
        # No wake phrase.
        self.assertEqual(v.handle("start patrol", 0.0,
                                  session_authenticated=True).action,
                         "ignored")
        # Wake but no authenticated session (voice != identity).
        r = v.handle("hey patrol start patrol", 1.0)
        self.assertEqual(r.action, "refused")
        self.assertIsNone(r.request)
        # Wake + session -> pending, not yet a request.
        r = v.handle("hey patrol start patrol", 2.0,
                     session_authenticated=True)
        self.assertEqual(r.action, "pending_confirm")
        self.assertIsNone(r.request)
        # Confirm without session refused, pending cleared.
        self.assertEqual(v.handle("confirm", 3.0).action, "refused")
        # Full path.
        v.handle("hey patrol start patrol", 4.0,
                 session_authenticated=True)
        r = v.handle("confirm", 5.0, session_authenticated=True)
        self.assertEqual(r.action, "request")
        self.assertTrue(r.request.confirmed)
        self.assertIsNone(r.intent)  # never a governor intent here

    def test_pending_cancel_and_expiry_and_no_stacking(self):
        v = VoiceCommands(confirm_ttl_s=10)
        v.handle("hey patrol stand up", 0.0, session_authenticated=True)
        self.assertEqual(v.handle("hey patrol sit", 1.0,
                                  session_authenticated=True).action,
                         "confirm_needed")
        self.assertEqual(v.handle("cancel", 2.0).response, "Cancelled.")
        v.handle("hey patrol stand up", 3.0, session_authenticated=True)
        # Confirm after expiry does nothing.
        self.assertNotEqual(v.handle("confirm", 20.0,
                                     session_authenticated=True).action,
                            "request")

    def test_refusals_speed_pursuit_safety_identity(self):
        for phrase in ("hey patrol go faster",
                       "hey patrol come here",
                       "hey patrol follow me",
                       "hey patrol disable safety",
                       "hey patrol override the governor",
                       "hey patrol who is that person",
                       "hey patrol recognize her face"):
            r = VoiceCommands().handle(phrase, 0.0,
                                       session_authenticated=True)
            self.assertEqual(r.action, "refused", phrase)
            self.assertIsNone(r.request)
            self.assertIsNone(r.intent)

    def test_outside_grammar_ignored_not_reinterpreted(self):
        for phrase in ("hey patrol do a backflip",
                       "hey patrol open the gate",
                       "blah blah"):
            r = VoiceCommands().handle(phrase, 0.0,
                                       session_authenticated=True)
            self.assertEqual(r.action, "ignored", phrase)

    def test_stand_down_is_sit_not_stand(self):
        v = VoiceCommands()
        v.handle("hey patrol stand down", 0.0,
                 session_authenticated=True)
        r = v.handle("confirm", 1.0, session_authenticated=True)
        self.assertEqual(r.request.kind, "sit")

    def test_asr_confidence_thresholds(self):
        v = VoiceCommands(conf_min=0.7, stop_conf_min=0.4)
        # Stop honoured at lower confidence than actuating.
        self.assertEqual(v.handle("stop", 0.0,
                                  asr_confidence=0.5).action, "stop")
        self.assertEqual(VoiceCommands().handle(
            "hey patrol stand", 0.0, asr_confidence=0.5,
            session_authenticated=True).action, "ignored")
        self.assertEqual(VoiceCommands().handle(
            "stop", 0.0, asr_confidence=0.1).action, "ignored")
        with self.assertRaises(ValueError):
            VoiceCommands(conf_min=0.4, stop_conf_min=0.9)

    def test_replay_and_oversized_and_transcript_not_stored(self):
        v = VoiceCommands()
        v.handle("hey patrol status", 0.0, session_authenticated=True,
                 utterance_id="u1")
        self.assertEqual(v.handle("hey patrol status", 1.0,
                                  session_authenticated=True,
                                  utterance_id="u1").action, "ignored")
        self.assertEqual(v.handle("x" * 500, 2.0).action, "ignored")
        self.assertEqual(v.handle(None, 3.0).action, "ignored")
        # Log holds kinds only, never transcript text.
        self.assertNotIn("status report please", str(v.log()))
        for entry in v.log():
            self.assertEqual(len(entry), 3)

    def test_brain_conversion_gates(self):
        v = VoiceCommands()
        v.handle("hey patrol start patrol", 0.0,
                 session_authenticated=True)
        r = v.handle("confirm", 1.0, session_authenticated=True)
        intent = brain_intent_from_voice(r.request, STRONG, now=2.0)
        self.assertEqual((intent.kind, intent.source), ("move", "brain"))
        self.assertLessEqual(intent.vx, MAX_SPEED)
        # Night scale only reduces.
        slowed = brain_intent_from_voice(r.request, STRONG, now=2.0,
                                         speed_scale=0.5)
        self.assertLess(slowed.vx, intent.vx)
        self.assertIsNone(brain_intent_from_voice(
            r.request, STRONG, now=2.0, speed_scale=1.5))
        # Expired / unconfirmed / non-motion -> None, never a guess.
        self.assertIsNone(brain_intent_from_voice(
            r.request, STRONG, now=10_000.0))
        r.request.confirmed = False
        self.assertIsNone(brain_intent_from_voice(r.request, STRONG,
                                                  now=2.0))
        v2 = VoiceCommands()
        status = v2.handle("hey patrol status", 0.0,
                           session_authenticated=True)
        self.assertIsNone(brain_intent_from_voice(status.request,
                                                  STRONG, now=1.0))

    def test_night_mode_off_not_parsed_as_on(self):
        for phrase, kind in (("hey patrol night mode off", "night_off"),
                             ("hey patrol night mode on", "night_on")):
            v = VoiceCommands()
            v.handle(phrase, 0.0, session_authenticated=True)
            r = v.handle("confirm", 1.0, session_authenticated=True)
            self.assertEqual(r.request.kind, kind)

    def test_stop_clears_pending_confirmation(self):
        v = VoiceCommands()
        v.handle("hey patrol stand up", 0.0, session_authenticated=True)
        self.assertEqual(v.handle("stop", 1.0).action, "stop")
        self.assertNotEqual(v.handle("confirm", 2.0,
                                     session_authenticated=True).action,
                            "request")

    def test_tricks_limited_to_governor_whitelist(self):
        for phrase, kind in (("hey patrol say hello", "trick:hello"),
                             ("hey patrol stretch", "trick:stretch")):
            v = VoiceCommands()
            v.handle(phrase, 0.0, session_authenticated=True)
            r = v.handle("confirm", 1.0, session_authenticated=True)
            self.assertEqual(r.request.kind, kind)
            intent = brain_intent_from_voice(r.request, STRONG, now=2.0)
            self.assertIn(intent.trick, ALLOWED_TRICKS)


class TestGovernorEgressIntegration(unittest.TestCase):
    """Lane B outputs pass through the governor; caps unchanged."""

    def test_caps_unchanged(self):
        self.assertEqual((MAX_SPEED, MAX_TURN, MOVE_HZ), (0.6, 0.8, 20.0))

    def test_voice_stop_accepted_actuating_voice_source_rejected(self):
        gov = Governor(MockAdapter(), motion_token=STRONG)
        r = VoiceCommands().handle("stop", 0.0)
        self.assertTrue(gov.submit_intent(r.intent, 0.0))
        # Even hand-forging a voice-sourced move with the token is
        # rejected: voice is not a local motion source.
        forged = Intent("move", vx=0.3, source="voice", token=STRONG)
        self.assertFalse(gov.submit_intent(forged, 1.0))

    def test_intruder_hold_accepted_by_governor(self):
        gov = Governor(MockAdapter(), motion_token=STRONG)
        pipe = IntruderPipeline()
        d = confirmed(pipe, det=PERSON_CLOSE)
        self.assertTrue(gov.submit_intent(d.hold_intent(), 1.0))

    def test_sim_labels_on_all_lane_b_modules(self):
        for mod in (intruder_mod, night_mod, voice_mod):
            self.assertTrue(mod.SIM_ONLY)
            self.assertIn("SIM/MOCK ONLY", mod.__doc__)
            self.assertIn("UNTESTED on hardware", mod.__doc__)
        self.assertTrue(intruder_mod.NO_FACE_RECOGNITION)
        self.assertTrue(voice_mod.NO_VOICEPRINT_ID)

    def test_night_plus_intruder_plus_voice_end_to_end_sim(self):
        # Night: wider zones + slower; intruder alert still fires;
        # voice stop still wins. All SIM, governor caps intact.
        nm = NightMode()
        profile = nm.decide(minute_of_day=2 * 60)
        self.assertEqual(profile.mode, "night")
        policy = night_perception_policy(profile)
        self.assertIsInstance(policy, PerceptionPolicy)
        pipe = IntruderPipeline(zones=[DRIVEWAY],
                                armed_windows=[(22 * 60, 6 * 60)])
        d = confirmed(pipe, minute_of_day=2 * 60)
        self.assertEqual(d.action, "alert")
        self.assertFalse(audible(profile, "warn"))
        self.assertTrue(audible(profile, "alert"))
        r = VoiceCommands().handle("stop", 10.0)
        self.assertEqual(r.intent.kind, "stop")


if __name__ == "__main__":
    unittest.main()

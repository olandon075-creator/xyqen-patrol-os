"""Independent REVIEWER probes, Deep Cycle 4 (lanes A-F).

Written by an agent that did not write this cycle's code. Passing
tests pin claims that held under attack; the test_BUG_* tests were
real breaks reproduced against the pre-closing tree, each
asserting the behaviour the lane claimed/implied. Cycle 4 closing
fixed all 17 breaks (see docs/reports/cycle4-closing.md) and
converted them to plain regression pins with assertions unchanged.

SIM-ONLY. Caps 0.6/0.8. No motion/hardware claim. Fixture tokens are
test strings, not secrets.
"""
import csv
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

from patrol_os.bodyd import BodyD
from patrol_os.governor import Governor, token_is_predictable
from patrol_os.nav2_bridge import Nav2Bridge, Twist
from patrol_os.obstacle import ObstacleGate, synthetic_wall
from patrol_os.perception import (Detection, PerceptionPolicy,
                                  apply_to_intent, max_dog_speed_mps,
                                  required_stop_zone_m)
from patrol_os.port import Intent, MockAdapter, Pose

sys.path.insert(0, os.path.join(os.path.dirname(
    os.path.abspath(__file__)), "hardware", "bench"))
import bank_runtime as bank  # noqa: E402

FENCE = [(-5, -5), (5, -5), (5, 5), (-5, 5)]
MOTION = "Motion-r4v8k2m9x7q3w6e1t5y0u4i8o2p6a9s3d"
ACK = "AckOp-r7k2m9x4q8w3e6t1y5u0i4o8p2a6s9d3f7g"
ROOT = Path(__file__).resolve().parent


def bg(jitter=0.0, n=200):
    return [(-2.0 + (i % 25) * 0.2 + jitter,
             1.5 if i % 2 else -1.5, 0.3) for i in range(n)]


def scene(wall_d=None, jitter=0.0):
    pts = bg(jitter)
    return pts + synthetic_wall(wall_d) if wall_d else pts


def primed_gate(wall_d=0.5, **kw):
    g = ObstacleGate(**kw)
    for f in range(10):
        g.evaluate(scene(wall_d, jitter=f * 0.001), 0.6,
                   now_s=-10.0 + f * 0.2)
    return g


# ---------------------------------------------------------------- Lane A
class TestReviewerLaneA(unittest.TestCase):
    def test_governor_wiring_actually_engages_duration(self):
        """Coordinator wiring pin: through BodyD/Governor tick (not
        gate-direct), a density-consistent vanish creeps at <=0.06
        for the full 3 s and only then releases full speed. If
        now_s=now wiring regresses, full speed returns at ~0.4 s."""
        a = MockAdapter()
        b = BodyD(a, geofence=FENCE, motion_token=MOTION,
                  ack_token=ACK)
        b.set_deadman(True)

        def drive(t, pts):
            b.heartbeat(t)
            b.update_pose(Pose(0, 0), t)
            if pts is not None:
                b.update_voxels(pts, t)
            b.submit(Intent("stand", source="brain", token=MOTION), t)
            b.tick(t)
            b.submit(Intent("move", vx=0.6, source="brain",
                            token=MOTION), t)
            b.tick(t)

        for k in range(41):            # prime wall, 5 Hz frames
            drive(k * 0.05,
                  scene(0.5, jitter=k * 0.001) if k % 4 == 0 else None)
        a.commands.clear()
        speeds = []
        for k in range(101):           # vanish at t=2.05
            t = 2.05 + k * 0.05
            before = len([c for c in a.commands if c[0] == "Move"])
            drive(t, scene(jitter=0.2 + k * 0.001)
                  if k % 4 == 0 else None)
            mv = [c for c in a.commands if c[0] == "Move"]
            if len(mv) > before:
                speeds.append((t - 2.05,
                               math.hypot(mv[-1][1][0], mv[-1][1][1])))
        self.assertTrue(speeds)
        for t, s in speeds:
            self.assertLessEqual(s, 0.6 + 1e-9)      # cap holds
            if t < 2.95:
                self.assertLessEqual(s, 0.061, (t, s))  # creep only
        first_full = next(t for t, s in speeds if s > 0.3)
        self.assertGreaterEqual(first_full, 2.95)
        self.assertLessEqual(first_full, 3.35)

    def test_BUG_decay_preempts_duration_above_33hz(self):
        """BREAK (lane-disclosed residual, still a break): the
        100-frame decay bound is frame-counted, so at 50 Hz frames
        it fires at ~2.0 s and full clear follows at 2.02 s --
        inside a 2.5 s dropout the 3 s duration was bought to
        cover. Any producer faster than ~33 Hz voids the duration
        guarantee. Fix: decay bound must also be time-based
        (max(frames, clear_confirm_s + margin)) when now_s is
        injected."""
        g = primed_gate()
        first_clear = None
        for k in range(200):
            t = k / 50.0
            act, _, _ = g.evaluate(scene(jitter=0.1 + k * 0.001),
                                   0.6, now_s=t)
            if act == "clear":
                first_clear = t
                break
        self.assertIsNotNone(first_clear)
        self.assertGreaterEqual(first_clear, 3.0)

    def test_BUG_turn_away_creeps_until_decay_not_duration(self):
        """BREAK (availability): after a latched vanish, driving
        directly AWAY from the remembered wall stays creep-capped
        (scale 0.1) for ~9 s until the 100-frame decay, because
        confirmation only advances when the memory is inside the
        corridor. 3 s of coherent absent frames facing away should
        complete/release; instead the dog crawls away from a wall
        behind it. Fix: direction-aware latch release or count
        absent frames toward duration regardless of corridor."""
        g = primed_gate()
        for k in range(10):            # vanish facing wall, latch
            g.evaluate(scene(jitter=0.1 + k * 0.001), 0.6,
                       now_s=k * 0.1)
        released = None
        for k in range(60):            # reverse away, absent frames
            t = 1.0 + k * 0.1
            _, s, _ = g.evaluate(scene(jitter=0.3 + k * 0.001), 0.6,
                                 velocity=(-0.6, 0, 0), now_s=t)
            if s >= 1.0:
                released = t
                break
        self.assertIsNotNone(released)
        self.assertLessEqual(released, 4.5)

    def test_sparse_frames_gap_credit_pinned_residual(self):
        """Pin: frames every 0.99 s (just under CLEAR_MAX_GAP_S)
        accumulate duration credit -- 5 observations over ~4 s
        confirm. Disclosed; governor 500 ms voxel staleness gates
        motion between frames, but confirmation itself is sparse."""
        g = primed_gate()
        out = []
        for k in range(6):
            t = k * 0.99
            act, _, _ = g.evaluate(scene(jitter=0.1 + k * 0.001),
                                   0.6, now_s=t)
            out.append((round(t, 2), act))
        self.assertNotIn("clear", [a for t, a in out if t < 3.0])
        self.assertEqual(out[4], (3.96, "clear"))

    def test_creep_floor_and_stop_threshold(self):
        """Pin: waiting scale is creep 0.1 above base margin, full
        stop at/below it -- the residual collision floor is creep
        travel, never a scale above 0.1 during confirmation."""
        self.assertEqual(
            primed_gate(0.29).evaluate(scene(jitter=0.1), 0.6,
                                       now_s=0.0)[:2], ("stop", 0.0))
        self.assertEqual(
            primed_gate(0.31).evaluate(scene(jitter=0.1), 0.6,
                                       now_s=0.0)[:2], ("slow", 0.1))

    def test_clock_epoch_jump_resets_not_completes(self):
        """Pin: a valid-but-huge epoch mid-confirmation, then back
        to normal time, resets the streak instead of completing
        on the jump."""
        g = primed_gate()
        for k in range(20):
            g.evaluate(scene(jitter=0.1 + k * 0.001), 0.6,
                       now_s=k * 0.1)
        act, s, _ = g.evaluate(scene(jitter=0.5), 0.6, now_s=1e11)
        self.assertNotEqual(act, "clear")
        act, s, _ = g.evaluate(scene(jitter=0.6), 0.6, now_s=2.1)
        self.assertNotEqual(act, "clear")
        self.assertLessEqual(s, 0.1)


# ---------------------------------------------------------------- Lane B
def prod_body(**kw):
    a = MockAdapter()
    b = BodyD(a, geofence=FENCE, motion_token=MOTION, ack_token=ACK,
              require_strong_token=True, **kw)
    b.set_deadman(True)
    return a, b


class TestReviewerLaneB(unittest.TestCase):
    def test_BUG_rate_limit_bypass_by_clock_domain_alternation(self):
        """BREAK: failures are windowed per clock domain and each
        failure filters the list to its own domain, so alternating
        reanchor(now=<sim>) / reanchor(now=None -> monotonic)
        wipes the other domain's failures every attempt. 20 wrong
        tokens, 0 lockouts: brute-force rate limit never engages
        for a caller who can vary `now` validity. Fix: count
        failures in one domain (monotonic always, or keep both
        windows and lock on either)."""
        g = Governor(MockAdapter(), motion_token=MOTION,
                     ack_token=ACK)
        for i in range(20):
            g.reanchor_checkpoint(
                token="wrong-%d" % i, source="operator",
                now=100.0 + i if i % 2 == 0 else None)
        self.assertGreaterEqual(g.ack_lockouts_total, 1)

    def test_BUG_lockout_renewable_resume_dos(self):
        """BREAK vs 'spam cannot lock the operator out forever':
        each lockout is bounded and non-extending, but an attacker
        who waits for expiry and spends 5 more bad acks re-locks
        indefinitely -- the operator's correct ack races the
        attacker's next 5. Stop is unaffected (good), resume is
        deniable forever by a persistent unauthenticated caller.
        Fix options: correct-token+operator ack bypasses lockout
        (rate limit then only slows guessing, which a strong token
        already defeats), or escalating lockout with operator
        alerting."""
        _, b = prod_body()
        b.estop(0.0)
        for i in range(5):
            b.acknowledge(1 + i, token="x%d" % i, source="operator")
        self.assertFalse(b.acknowledge(6.0, token=ACK,
                                       source="operator"))
        for i in range(5):             # attacker re-locks at expiry
            b.acknowledge(70 + i, token="y%d" % i, source="operator")
        self.assertTrue(b.acknowledge(76.0, token=ACK,
                                      source="operator"))

    def test_BUG_prod_path_does_not_require_distinct_ack_token(self):
        """BREAK (documented weaker default, still the prod path):
        BodyD(require_strong_token=True) without ack_token falls
        back to ack_token == motion_token, so the brain -- a
        motion-token holder -- claiming source='operator' acks an
        ESTOP. Distinctness is only flagged in state(), not
        enforced where it matters. Fix: prod path refuses
        ack_token == motion_token (or generates a distinct one
        and surfaces it to the operator exactly once)."""
        a = MockAdapter()
        b = BodyD(a, geofence=FENCE, motion_token=MOTION,
                  require_strong_token=True)
        b.estop(0.0)
        self.assertFalse(b.acknowledge(1.0, token=MOTION,
                                       source="operator"))

    def test_source_lying_without_token_refused(self):
        """Pin: source='operator' alone (no/wrong token) never
        acks in prod; dashboard with the real token never acks."""
        _, b = prod_body()
        b.estop(0.0)
        self.assertFalse(b.acknowledge(1.0, source="operator"))
        self.assertFalse(b.acknowledge(2.0, token=ACK,
                                       source="dashboard"))
        self.assertEqual(b.governor.state, "ESTOP")
        self.assertTrue(b.acknowledge(3.0, token=ACK,
                                      source="operator"))

    def test_anyone_can_stop_during_lockout(self):
        """Pin: lockout never touches stop/hold/ESTOP."""
        _, b = prod_body()
        b.estop(0.0)
        for i in range(5):
            b.acknowledge(1 + i, token="x%d" % i, source="operator")
        self.assertTrue(b.submit(Intent("stop", source="tunnel"), 6.5))
        self.assertTrue(b.submit(Intent("hold", source="dashboard"),
                                 6.6))
        b.estop(6.7)
        self.assertEqual(b.governor.state, "ESTOP")

    def test_BUG_keyboard_walk_token_counts_as_strong(self):
        """BREAK (minor, heuristic floor): a 36-char keyboard walk
        passes token_is_predictable -- length/distinct/period
        checks only. Anyone hand-typing a 'strong' token this way
        gets prod ack auth on a guessable secret. Fix: reject
        keyboard sequences / require generated tokens in prod."""
        self.assertTrue(token_is_predictable(
            "qwertyuiopasdfghjklzxcvbnm1234567890"))


# ---------------------------------------------------------------- Lane C
class TestReviewerLaneC(unittest.TestCase):
    def test_BUG_stale_frame_age_exceeds_modelled_latency(self):
        """BREAK: decide() accepts frames up to stale_s=0.5 s old,
        but the dynamic zone is sized with pipeline_latency_s=0.21.
        A frame delivered at the stale limit eats 0.29 s x closing
        (0.58 m at 2 m/s) of margin the model claims to preserve:
        required zone at latency=0.5 is 4.14 m vs the 3.56 m zone
        actually enforced. Fix: size zones with
        max(pipeline_latency_s, stale_s) or tighten stale_s in
        dynamic mode."""
        p = PerceptionPolicy(assumed_fps=5)
        self.assertGreaterEqual(
            p.stop_m_eff,
            required_stop_zone_m(5, 2, 2.0, 0.6, latency_s=p.stale_s))

    def test_BUG_zero_stop_m_bbox_path_never_expands(self):
        """BREAK: stop_m=0/slow_m=0 is a legal config; the
        `if self.stop_m > 0` guards then skip bbox-threshold
        shrinking entirely, so the range-unknown path stays at
        legacy thresholds (h=0.35 -> slow, unconfirmed scale 0.4)
        while the range path expands to 3.56 m. The 'bbox path
        expands too' claim fails at this corner. Fix: derive bbox
        thresholds from the model ratio even when configured
        zones are 0, or refuse stop_m=0 with assumed_fps."""
        p = PerceptionPolicy(stop_m=0, slow_m=0, assumed_fps=5)
        det = [Detection("person", 0.9, (0.4, 0.2, 0.2, 0.35), None)]
        p.decide(det, 0.0, 0.0)
        self.assertEqual(p.decide(det, 0.2, 0.2).action, "stop")

    def test_dynamic_no_fail_open_grid_sequences(self):
        """Pin (stronger than lane grid: two-frame sequences so
        confirmation/held state engages): dynamic severity >=
        legacy and scale <= legacy in every cell, range and
        bbox-only paths."""
        rank = {"clear": 0, "alert": 1, "slow": 2, "stop": 3}
        for dist in (None, 0.5, 1.2, 1.5, 2.0, 3.0, 3.6, 4.4, 8.0):
            for h in (0.05, 0.2, 0.3, 0.45, 0.6, 0.9):
                det = [Detection("person", 0.9, (0.4, 0.2, 0.2, h),
                                 dist)]
                legacy = PerceptionPolicy()
                dyn = PerceptionPolicy(assumed_fps=5)
                for t in (0.0, 0.2):
                    dl = legacy.decide(det, t, t)
                    dd = dyn.decide(det, t, t)
                    self.assertGreaterEqual(rank[dd.action],
                                            rank[dl.action],
                                            (dist, h, t))
                    self.assertLessEqual(dd.scale, dl.scale + 1e-9,
                                         (dist, h, t))

    def test_opt_in_default_is_legacy_and_unwired(self):
        """Pin (honesty): default policy is legacy zones, margin
        None; nothing in patrol_os constructs assumed_fps, so
        dynamic zones are NOT active anywhere until bench fps
        exists and a coordinator wires it."""
        p = PerceptionPolicy()
        self.assertIsNone(p.margin)
        self.assertEqual((p.stop_m_eff, p.slow_m_eff), (1.5, 3.0))
        for path in (ROOT / "patrol_os").glob("*.py"):
            if path.name == "perception.py":
                continue
            self.assertNotIn("assumed_fps", path.read_text(),
                             path.name)

    def test_unconfirmed_close_scale_reaches_intent(self):
        """Pin: the harder unconfirmed slow (0.15) survives
        apply_to_intent -- alert action does not drop the scale."""
        p = PerceptionPolicy(assumed_fps=5)
        det = [Detection("person", 0.9, (0.4, 0.2, 0.2, 0.1), 3.0)]
        dec = p.decide(det, 0.0, 0.0)
        self.assertEqual((dec.action, dec.scale), ("alert", 0.15))
        intent = Intent("move", vx=0.6, source="brain", token="t")
        self.assertAlmostEqual(apply_to_intent(intent, dec).vx,
                               0.6 * 0.15)

    def test_BUG_max_dog_speed_cap_param_can_exceed_governor_cap(self):
        """BREAK (minor): max_dog_speed_mps(cap_mps=5) returns
        2.95 m/s despite 'never raises any cap' -- the cap is a
        caller parameter with no ceiling at the governor's 0.6.
        Fix: clamp cap_mps to 0.6."""
        self.assertLessEqual(
            max_dog_speed_mps(10, 15, 2, 0.0, cap_mps=5.0), 0.6)


# ---------------------------------------------------------------- Lane D
def make_bridge(**kw):
    a = MockAdapter()
    b = BodyD(a, geofence=[(-1, -1), (3, -1), (3, 3), (-1, 3)],
              motion_token="local-only")
    b.set_deadman(True)
    return a, b, Nav2Bridge(b, token="local-only", **kw)


def cmd(b, br, twist, t):
    b.update_voxels([], t)
    b.update_pose(Pose(1, 1), t)
    return br.on_cmd_vel(twist, now=t)


class TestReviewerLaneD(unittest.TestCase):
    def test_interleaved_fresh_stream_blocks_rebase(self):
        """Pin: delayed stream (age 1.0) interleaved with fresh
        samples never rebases and delayed samples never accepted
        -- the duplicate-stream attack fails."""
        _, b, br = make_bridge()
        fresh_ok = delayed_ok = 0
        for i in range(80):
            t = 10 + i * 0.05
            age = 0.02 if i % 4 == 3 else 1.0
            ok = cmd(b, br, Twist(0.4, 0, 0, stamp=t - age), t)
            if i % 4 == 3:
                fresh_ok += ok
            else:
                delayed_ok += ok
        self.assertEqual(br.stats["clock_rebases"], 0)
        self.assertEqual(delayed_ok, 0)
        self.assertGreater(fresh_ok, 0)

    def test_bimodal_majority_delay_learned_residual(self):
        """Pin (disclosed fundamental residual, quantified): a
        stream whose majority is delayed 1.0 s (minority 1.4 s,
        within reorder bound) is learned as offset -0.98 and
        truly-1.0 s-old commands are accepted as fresh. Delay
        within the bound is indistinguishable from offset; this
        pins the size of that hole so CLAIMS cannot shrink it."""
        _, b, br = make_bridge()
        accepted = 0
        for i in range(80):
            t = 10 + i * 0.05
            age = 1.4 if i % 4 == 3 else 1.0
            accepted += cmd(b, br, Twist(0.4, 0, 0, stamp=t - age), t)
        self.assertEqual(br.stats["clock_rebases"], 1)
        self.assertGreater(accepted, 0)

    def test_BUG_max_clock_offset_config_ceiling_60s(self):
        """BREAK (config): max_clock_offset_s accepts up to 60, so
        one config line turns the +-2.25 s design bound into
        learning a 30 s-delayed replay stream as 'offset'. The
        bound is the safety argument; its ceiling should be the
        design bound, not 27x it. Fix: cap config at ~2.25-3 s."""
        _, b, br = make_bridge(max_clock_offset_s=60)
        res = [cmd(b, br, Twist(0.4, 0, 0, stamp=10 + i * 0.05 - 30),
                   10 + i * 0.05) for i in range(40)]
        self.assertFalse(any(res))

    def test_low_rate_stream_deadlock_pinned(self):
        """Pin (disclosed): 1 Hz offset stream never learns (gap
        > 0.5 s restarts candidate) -- fail-closed deadlock if
        real cmd_vel rate is ever that low; 2 Hz learns."""
        _, b, br = make_bridge()
        res = [cmd(b, br, Twist(0.4, 0, 0, stamp=10 + i - 1.0),
                   10 + i) for i in range(20)]
        self.assertFalse(any(res))
        _, b, br = make_bridge()
        res = [cmd(b, br, Twist(0.4, 0, 0, stamp=10 + i / 2 - 1.0),
                   10 + i / 2) for i in range(20)]
        self.assertIn(True, res)

    def test_BUG_repeated_host_steps_accumulate_offset_past_bound(self):
        """BREAK: host-step rebase adds each step to clock_offset_s
        with no cumulative bound. Three bounded -1 s host steps
        walk the learned offset to ~+3 s, past the 2.25 s design
        bound that replay protection argues from -- each step is
        'bounded', the accumulation is not. Fix: refuse/flag when
        cumulative offset exceeds max_clock_offset_s."""
        _, b, br = make_bridge()
        for i in range(20):
            cmd(b, br, Twist(0.4, 0, 0, stamp=10 + i * 0.05),
                10 + i * 0.05)
        for step_i, host_off in enumerate((1.0, 2.0, 3.0)):
            base = 11.0 + step_i * 4.0
            for i in range(80):
                ts = base + i * 0.05
                cmd(b, br, Twist(0.4, 0, 0, stamp=ts), ts - host_off)
        self.assertLessEqual(abs(br.clock_offset_s), 2.25)

    def test_step_attack_stops_before_relearn(self):
        """Pin: sender step mid-motion holds (no Move) during the
        observation window, then recovers without Damp."""
        a, b, br = make_bridge()
        for i in range(20):
            cmd(b, br, Twist(0.4, 0, 0, stamp=i * 0.05), i * 0.05)
        n_moves = len([c for c in a.commands if c[0] == "Move"])
        res = [cmd(b, br, Twist(0.4, 0, 0, stamp=1.0 + i * 0.05 - 1.013),
                   1.0 + i * 0.05) for i in range(40)]
        first = res.index(True)
        self.assertGreaterEqual(first, 15)
        self.assertNotIn("Damp", a.names())
        self.assertGreater(len([c for c in a.commands
                                if c[0] == "Move"]), n_moves)


# ---------------------------------------------------------------- Lane E
def bank_samples(hours, watts, volts=5.0, event="", step=60):
    n = int(hours * 3600 / step)
    return [{"t_s": i * step, "volts": volts, "amps": watts / volts,
             "watts": watts, "soc_temp_c": 50,
             "event": event if i == n else ""}
            for i in range(n + 1)]


class TestReviewerLaneE(unittest.TestCase):
    def test_BUG_pass_center_without_cutoff_event(self):
        """BREAK: a log that ends live (truncated, or bank
        auto-shutoff on low current -- the exact unmodelled
        failure lane E names) still verdicts PASS_CENTER if Wh/
        runtime reach center. 'Clean cutoff' is in the PASS_CENTER
        definition but not enforced. Fix: PASS_CENTER requires a
        cutoff event; ended-live caps at PASS_LOW_ONLY/INCOMPLETE."""
        out = bank.evaluate(bank_samples(3.3, 8))
        self.assertNotEqual(out["verdict"], "PASS_CENTER")

    def test_BUG_pass_center_at_half_assumed_load(self):
        """BREAK: verdict never checks avg load against draw_w.
        6.6 h at 4 W delivers center Wh and PASS_CENTERs a bench
        that was supposed to prove 8 W patrol draw -- runtime at
        half load says nothing about cutoff sag at full load.
        Fix: gate avg_load_w within tolerance of draw_w."""
        out = bank.evaluate(bank_samples(6.6, 4, event="cutoff"),
                            draw_w=8.0)
        self.assertNotEqual(out["verdict"], "PASS_CENTER")

    def test_BUG_brownout_start_event_evasion(self):
        """BREAK: brownout counting skips any sample carrying an
        event, so a log marking every sagging sample
        event='brownout_start' reports 0 s below bar and
        PASS_CENTERs through hours at 4.6 V. Fix: only the final
        cutoff sample is exempt; brownout_start must count, not
        excuse."""
        s = bank_samples(3.3, 8, event="cutoff")
        for x in s[:-3]:
            x["volts"] = 4.6
            x["event"] = "brownout_start"
        out = bank.evaluate(s)
        self.assertEqual(out["verdict"], "FAIL")

    def test_BUG_mock_csv_source_stripped_accepted_as_real(self):
        """BREAK (honesty boundary): read_meter_csv only refuses
        rows labelled mock-synthetic; deleting the source column
        from a mock CSV makes --real ingest it as meter data.
        Fix: require source='meter' on every row."""
        rows = bank.mock_samples()
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "m.csv")
            with open(path, "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["t_s", "volts",
                                                  "amps"])
                w.writeheader()
                for r in rows:
                    w.writerow({k: r[k] for k in
                                ("t_s", "volts", "amps")})
            with self.assertRaises(ValueError):
                bank.read_meter_csv(path)

    def test_real_without_csv_fails_honestly(self):
        """Pin: --real with no meter CSV exits 1, names missing
        pieces, never fabricates a pass."""
        self.assertEqual(bank.main(["--real"]), 1)
        ok, out = bank.real(None, 37, 8)
        self.assertIsNone(ok)
        self.assertIn("missing", out)

    def test_mock_labelled_and_threshold_math(self):
        """Pin: mock verdict arithmetic -- center bars are
        37*0.70=25.9 Wh / 3.2375 h at 8 W, from sensitivity
        ESTIMATEs, and mock samples carry the synthetic label."""
        th = bank.thresholds(37, 8.0)
        self.assertAlmostEqual(th["delivered_wh"]["center"], 25.9)
        self.assertAlmostEqual(th["runtime_h"]["center"], 3.2375)
        self.assertTrue(all(s["source"] == "mock-synthetic"
                            for s in bank.mock_samples()))

    def test_BUG_cutoff_sag_none_at_zero_volts(self):
        """BREAK (minor): cutoff_volts=0.0 is falsy, so
        cutoff_sag_v reports None instead of 5.0 V -- the worst
        sag is the one not reported. Fix: `is not None` check."""
        s = bank_samples(3.3, 8, event="cutoff")
        s[-1]["volts"] = 0.0
        self.assertEqual(bank.evaluate(s)["cutoff_sag_v"], 5.0)


# ---------------------------------------------------------------- Lane F
class TestReviewerLaneF(unittest.TestCase):
    def test_doc_honesty_markers_present(self):
        """Pin: informational-only disclaimer, UNKNOWNs carried,
        no profitability claim, Columbia rate not asserted."""
        doc = (ROOT / "docs/research/cycle4-business-legal.md"
               ).read_text()
        self.assertIn("not legal, tax, or insurance advice", doc)
        self.assertIn("No profitability claim", doc)
        self.assertIn("UNKNOWN", doc)
        report = (ROOT / "docs/reports/cycle4-lane-f.md").read_text()
        self.assertIn("UNKNOWN", report)

    def test_BUG_sled_claims_rest_on_secondary_guides(self):
        """BREAK (confidence): SLED bond/qualifying-principal
        details cite secondary guides [L8][L9] while confidence
        reads High for the regime shape; no sled.sc.gov primary
        source is in the source list. (Reviewer spot-check:
        SLED's own checklist confirms $10,000 bond + 2-year
        qualifying experience -- the facts hold, the citation
        grade does not.) Fix: cite SLED primary, keep High."""
        doc = (ROOT / "docs/research/cycle4-business-legal.md"
               ).read_text()
        self.assertIn("sled.sc.gov", doc)


if __name__ == "__main__":
    unittest.main()

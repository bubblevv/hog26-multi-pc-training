"""Behavior of the first visible Royal Giant response, with the Hog deck fixed."""
import json
import unittest

from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from hog_engine import specialist_defense as defense, specialist_train as tr
from test_specialist import HAS_ENGINE


class DefenseTests(unittest.TestCase):
    d = defense

    def test_requires_visible_enemy_rg_and_no_live_friendly_cannon(self):
        # Entity columns are team, source card and HP at indices 1, 3 and 7.
        names = {8: "royal-giant", 9: "cannon"}
        rg = [0, 1, 0, 8, -1, 1, 2, 4000]
        cannon = [0, 0, 0, 9, -1, 1, 2, 300]
        self.assertTrue(self.d.exposed([rg], 0, names))
        self.assertFalse(self.d.exposed([rg], 1, names))
        self.assertFalse(self.d.exposed([rg, cannon], 0, names))
        self.assertTrue(self.d.exposed([rg, cannon[:-1]+[0]], 0, names))
        self.assertFalse(self.d.exposed([rg[:-1]+[0]], 0, names))
        self.assertFalse(self.d.exposed([], 0, names))

    def test_selects_only_legal_cannon_with_original_actor_and_position_prior(self):
        logits = np.zeros(98)
        bias = np.full(98, -1e9)
        logits[21] = 1e10  # still illegal
        logits[12] = 100  # different card
        bias[12] = 0
        self.assertIsNone(self.d.cannon_action(logits, bias))
        bias[19], bias[69] = 4, -1
        logits[69] = 3
        self.assertEqual(self.d.cannon_action(logits, bias), 19)
        logits[69] = 6
        self.assertEqual(self.d.cannon_action(logits, bias), 69)

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_uses_only_first_visible_opportunity_for_either_seat(self):
        _, models = tr.start(7, 2, 1, 1, None, None, False, 10, 0, tr.L.Side(), tr.L.Side())
        actor = models["actor"]
        actor["c"][1], actor["c"][19] = 500, 300
        for seat in (0, 1):
            match = self.d.FACTORIES["rotate"](42, seat, "royal-giant", shuffle=False)
            state = match.state
            self.assertEqual(match.decide(state, seat, actor, None)[1][2], 1)
            after = match.advance(state, [match.scripted(state, 1-seat)], 10)
            tap, choice = match.decide(after, seat, actor, None)
            self.assertEqual(choice[2], 19)
            self.assertEqual(tap[0:2], (seat, 3))
            self.assertEqual(match.battle.check_deploy(*tap), 0)
            self.assertEqual(match.decide(after, seat, actor, None)[1][2], 1)

    def test_counterattack_window_excludes_first_action_and_stops_on_game_end(self):
        # Opening snapshot and subsequent cumulative spend, Hog count, and tower HP.
        rows = [(100, 0, 0, 5000, 5000), (110, 3, 0, 4700, 5000),
                (400, 4, 0, 4600, 4900), (410, 8, 1, 4600, 4900),
                (450, 8, 1, 4600, 4000)]
        a, b = self.d.windows(rows)
        self.assertEqual(a, dict(ticks=300, spent=4, hogs=0, taken=400, dealt=100))
        self.assertEqual(b, dict(ticks=50, spent=4, hogs=1, taken=0, dealt=900))
        self.assertEqual(self.d.windows(rows[:2])[1]["ticks"], 0)

    def test_counterpush_needs_same_survivor_and_expires_after_ten_seconds(self):
        names = {8: "royal-giant", 9: "musketeer", 10: "hog-rider"}
        rg = [6, 1, 0, 8, -1, 0, 0, 500]
        survivor = [7, 0, 0, 9, -1, 0, 0, 600]
        fresh = [8, *survivor[1:]]
        hog = [9, 0, 0, 10, -1, 0, 0, 100]
        follow = self.d.Survivors()
        def observe(tick, *units):
            return follow.observe(tick, units, 0, names)

        self.assertIsNone(observe(90, survivor))
        self.assertIsNone(observe(100, rg, survivor))
        self.assertIsNone(observe(110, rg, survivor))
        self.assertEqual(observe(120, survivor), 0)
        self.assertEqual(observe(320, survivor), 200)
        self.assertIsNone(observe(325, survivor))
        self.assertIsNone(observe(330, rg, survivor))
        self.assertIsNone(observe(340, fresh))
        self.assertIsNone(observe(350, rg, fresh))
        self.assertIsNone(observe(360, fresh, hog))
        self.assertIsNone(observe(370, fresh))  # no second Hog on this defense
        self.assertIsNone(observe(380, rg, survivor))
        self.assertIsNone(observe(390, survivor[:-1]+[0]))

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_hero_turret_cannot_replace_a_dead_musketeer(self):
        match = self.d.FACTORIES["rotate"](12, 0, "royal-giant", shuffle=False, forms=True)
        s = match.state
        s = match.advance(s, [(0, 1, *match.point(7, 0, s)), match.scripted(s, 1)], 10)
        s = match.advance(s, [(0, 4, 0, 0)], 10)
        s = match.advance(s, [], 20)
        pair = [e for e in s["entities"] if e[3] == match.by_slug["musketeer"]]
        self.assertEqual(len(pair), 2)
        turret = next(e for e in pair if e[2] == 1)
        follow = self.d.Survivors()
        self.assertIsNone(follow.observe(s["tick"], s["entities"], 0, match.names))
        self.assertIsNone(follow.observe(s["tick"]+10, [turret], 0, match.names))

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_counterpush_only_replaces_wait_once_after_rg_leaves_either_seat(self):
        _, models = tr.start(7, 2, 1, 1, None, None, False, 10, 0, tr.L.Side(), tr.L.Side())
        actor = models["actor"]
        actor["c"][0], actor["c"][1] = 500, 300
        for style, factory in self.d.FACTORIES.items():
            for seat in (0, 1):
                with self.subTest(style=style, seat=seat):
                    match = factory(42, seat, "royal-giant", shuffle=False, forms=True)
                    match.counterpush = True
                    state = match.state
                    self.assertIsNone(match.decide(state, seat, actor, None)[0])
                    musk = (seat, 1, *match.point(7, seat, state))
                    state = match.advance(state, sorted([musk, match.scripted(state, 1-seat)]), 10)
                    while any(e[3] == match.by_slug["royal-giant"] and e[7] > 0 for e in state["entities"]):
                        self.assertIsNone(match.decide(state, seat, actor, None)[0])
                        state = match.advance(state, [], 10)
                    tap, choice = match.decide(state, seat, actor, None)
                    self.assertEqual(choice[2], 1)
                    self.assertEqual(tap[:2], (seat, 0))
                    self.assertEqual(match.battle.check_deploy(*tap), 0)
                    self.assertEqual(match.event["since_clear"], 0)
                    self.assertIsNone(match.decide(state, seat, actor, None)[0])

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_first_cannon_tracks_actual_spend_and_both_towers(self):
        _, models = tr.start(7, 2, 1, 1, None, None, False, 10, 0, tr.L.Side(), tr.L.Side())
        actor = models["actor"]
        actor["c"][1], actor["c"][19] = 500, 300
        for intervene, cost in [(True, 3), (False, 4)]:
            match = self.d.FACTORIES["fixed"](42, 0, "royal-giant", shuffle=False)
            match.intervene = intervene
            match.advance(match.state, [match.scripted(match.state, 1)], 10)
            result, _ = match.play(actor, actor)
            self.assertTrue(result["changed"])
            self.assertEqual(result["event"]["tick"], 100)
            self.assertEqual(match.snapshots[1][1], cost)
            self.assertEqual(match.snapshots[1][2], int(not intervene))
            self.assertEqual(len(result["event"]["windows"]), 2)

    def test_refuses_missing_paired_panel(self):
        with TemporaryDirectory() as tmp:
            (Path(tmp)/"demo").mkdir()
            with self.assertRaises(ValueError):
                self.d.compare("demo", 1800000000, root=Path(tmp))

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_paired_trial_detects_edited_per_game_timing_even_when_scores_match(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "demo"
            folder.mkdir()
            meta, models = tr.start(10, 2, 4, 1, None, root, False, 10, 0,
                                    tr.L.Side(), tr.L.Side(), pretrain_epochs=1)
            meta.update(update=1, history=[{}], warmup={"epochs": 1})
            models["warmup"] = tr.ck.clone(models["actor"])
            models["actor"]["c"][1] = 500
            tr.save(folder, meta, models)
            opts = dict(run="demo", first_seed=1800000000, root=root)
            tr.evaluate(**opts, deals=1, checkpoint="latest", baseline="warmup")
            panel = self.d.compare(**opts)
            self.assertEqual(panel, self.d.compare(**opts))
            self.assertEqual(len(panel["guarded_games"]), 8)
            push = self.d.compare(**opts, counterpush=True)
            self.assertEqual(push, self.d.compare(**opts, counterpush=True))
            self.assertEqual(push["guard"], "counterpush")
            self.assertEqual(push["reference_games"], panel["reference_games"])
            self.assertNotEqual(push["reference_games"], panel["ppo_games"])
            for g, ref in zip(push["guarded_games"], panel["reference_games"], strict=True):
                if g["changed"]:
                    self.assertEqual(g["original"], ref)
                else:
                    self.assertEqual(g, dict(ref, changed=False))
            edited = next(g for g in panel["guarded_games"] if g["changed"])
            edited["event"]["tick"] += 10
            path = folder / "defense" / "first-cannon-1800000000.json"
            path.write_text(json.dumps(panel), "utf8")
            with self.assertRaises(ValueError):
                self.d.compare(**opts)

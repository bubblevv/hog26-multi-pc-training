"""Regression tests for the level-aware Hog specialist."""
import importlib.util
import os
from pathlib import Path
import unittest

import numpy as np

from hog_engine import ladder as L

HAS_ENGINE = importlib.util.find_spec("royalesim") or (L.ROOT / ".lib/level_sim/royalesim").is_dir()


class SpecialistTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec("hog_engine.specialist"),
                             "missing level-aware specialist")
        from hog_engine import specialist
        self.s = specialist

    def test_reveals_keep_card_identity_and_count_only_enemy_cycle(self):
        s = self.s
        self.assertEqual(set(s.PUBLIC), {c["id"] for c in L.reference()["cards"].values()})
        x = s.opponent_features([28000010, 28000009])
        self.assertEqual(x[s.PUBLIC[28000009]], 1)
        self.assertEqual(x[s.PUBLIC[28000010]], 0)
        self.assertGreater(x[len(s.PUBLIC)+s.PUBLIC[28000010]], 0)
        self.assertLess(x[len(s.PUBLIC)+s.PUBLIC[28000010]], x[len(s.PUBLIC)+s.PUBLIC[28000009]])
        after = s.opponent_features([28000010, 28000009, 26000000, 26000015, 26000023])
        self.assertEqual(after[len(s.PUBLIC)+s.PUBLIC[28000010]], 0)
        self.assertGreater(after.sum(), 1)
        self.assertFalse(s.opponent_features([]).any())

    def test_fee_overflow_is_reported_as_uncapped_loss_without_forcing_a_wait_error(self):
        s = self.s
        self.assertAlmostEqual(s.fee_overflow(10000, 10000, 10), 1000/56*10)
        self.assertEqual(s.fee_overflow(10000, 8214, 10, 2000), 0)
        with self.assertRaises(ValueError):
            s.fee_overflow(10000, 10000, -1)

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_both_sides_leak_at_actual_rates_until_tiebreak(self):
        s = self.s
        match = s.Match(45, 1, "mirror", shuffle=False)
        match.battle.reset(45, match.decks, 0, 2390, [10000, 9000], None, [])
        from hog_engine import ladder_train
        actor = s.expand(ladder_train.network(np.random.default_rng(3)))
        actor["c"][0] = 1e5
        game, _ = match.play(actor, actor)
        # 10 single, 2400 double and 1200 triple ticks. Hog starts one short.
        self.assertIn("opponent_overflow_milli", game)
        self.assertAlmostEqual(game["opponent_overflow_milli"], 8410*1000/56, delta=1)
        self.assertAlmostEqual(game["overflow_milli"], 8410*1000/56-1000, delta=2)
        self.assertEqual(game["opponent_capped_waits"], 361)
        self.assertGreater(game["capped_waits"], 0)

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_old_action_numbers_unchanged_and_extra_cells_resolve_for_both_seats(self):
        s = self.s
        m = s.Match(45, 0, "mirror", shuffle=False)
        hp = m.state["players"][0]["tower_max_hp"]
        for seat in (0, 1):
            for mask in range(4):
                enemy = [hp[0], 0 if mask & 1 else hp[1], 0 if mask & 2 else hp[2]]
                for offset in (0, 4):
                    deck = m.decks[0][offset:] + m.decks[0][:offset]
                    towers = [enemy, hp] if seat else [hp, enemy]
                    m.battle.reset(45, [deck]*2, 0, 100, [10000]*2, towers, [])
                    state = m.state
                    saved = m.battle.save()
                    x, bias = m.observe(state, seat)
                    self.assertEqual(len(x), s.OBS)
                    self.assertEqual(np.sum(bias > -1e8), 49)  # wait + 4x12, no ability
                    for slot in range(4):
                        found = set()
                        for j in range(6):
                            first = (slot+offset)*6 + 1+j
                            self.assertEqual(m.point(first, seat, state), L.Match.point(m, first, seat, state))
                            for a in (first, first+48):
                                self.assertGreater(bias[a], -100)
                                tap = m.point(a, seat, state)
                                self.assertNotIn(tap, found)
                                found.add(tap)
                                _, reason, _, x, y = m.battle.step([(seat, slot, *tap)], 1)[0]
                                self.assertEqual((reason, x, y), (0, *tap))
                                m.battle.load(saved)

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_hidden_hand_invariance_and_reveals_in_observation(self):
        s = self.s
        m = s.Match(14, 0, "graveyard")
        state = m.state
        x, bias = m.observe(state, 0)
        state["players"][1]["hand"] = []
        state["players"][1]["elixir_milli"] = 0
        a, b = m.observe(state, 0)
        np.testing.assert_array_equal(a, x)
        np.testing.assert_array_equal(b, bias)
        m.events.append((80, 1, 28000010, 3500))
        x, _ = m.observe(state, 0)
        self.assertEqual(x[L.OBS+s.PUBLIC[28000010]], 1)
        m.events.append((85, 0, 26000014, 1500))
        y, mask = m.observe(state, 0)
        self.assertEqual(y[L.OBS+s.PUBLIC[28000010]], 1)
        self.assertEqual(np.sum(mask > -1e8), 1)

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_hero_ability_available_only_when_ready_and_does_not_rotate_hand(self):
        s = self.s
        m = s.Match(12, 0, "mirror", shuffle=False, forms=True)
        state = m.state
        self.assertEqual(state["players"][0]["forms"], [0, 2, 0, 1, 1, 0, 0, 0])
        self.assertLess(m.observe(state, 0)[1][97], -1e8)
        m.advance(state, [(0, 1, *L.centre(8, 8, 0))], 35)
        state = m.state
        self.assertGreater(m.observe(state, 0)[1][97], -100)
        m.advance(state, [(0, 4, 0, 0)], 5)
        self.assertEqual(len(m.events), 1)
        self.assertEqual(state["players"][0]["hand"], m.state["players"][0]["hand"])
        self.assertEqual(m.log[-1]["kind"], "ability")
        self.assertLess(m.observe(m.state, 0)[1][97], -1e8)

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_migrated_frozen_actor_matches_old_decisions_and_full_game(self):
        from hog_engine import ladder_train as old
        s = self.s
        rng = np.random.default_rng(27)
        actor = old.network(rng)
        extended = s.expand(actor)
        orig = L.Match(552, 1, "royal-giant")
        want, _ = orig.play(actor, actor)
        match = s.Match(552, 1, "royal-giant")
        got, _ = match.play(extended, extended, legacy=True)
        for field in ("opening", "plays", "outcome", "tick", "tower_hp"):
            self.assertEqual(got[field], want[field])
        self.assertEqual(got["extra"], 0)
        self.assertEqual(sum(got["cards"]), got["plays"])

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_real_rollouts_both_strides_and_ppo_mask(self):
        from hog_engine import ladder_train as old
        s = self.s
        rng = np.random.default_rng(27)
        actor = s.expand(old.network(rng))
        paths = []
        for seat, stride in enumerate((10, 5)):
            match = s.Match(112, seat, "graveyard", forms=True)
            result, path = match.play(actor, actor, rng=rng, stride=stride)
            self.assertTrue(match.state["game_over"])
            self.assertGreater(result["extra"], 0)
            self.assertEqual(len(path), result["decisions"])
            self.assertIn("skill_ready", result)
            self.assertEqual(result["skill_ready"], sum(b[97] > -100 for _,b,*_ in path))
            self.assertEqual(result["fireball_ready"], sum(b[37] > -100 for _,b,*_ in path))
            self.assertLessEqual(result["abilities"], result["skill_ready"])
            self.assertLessEqual(result["cards"][6], result["fireball_ready"])
            self.assertGreater(result["other_plays"], 0)
            self.assertLessEqual(result["tick"], 90 + len(path)*stride)
            paths.append(path)
        x, bias, acts, lp, rewards, done, valid = s.batch(paths)
        self.assertEqual(x.shape[2], s.OBS)
        self.assertEqual(bias.shape[2], 98)
        for a, b in np.argwhere(valid):
            self.assertGreater(bias[a,b,acts[a,b]], -100)
        self.assertEqual(done.sum(), 2)
        self.assertEqual(valid.sum(), sum(map(len, paths)))
        self.assertTrue(np.isfinite(lp).all() and np.isfinite(rewards).all())


def replay(part="train", result=1):
    from prepare import split
    tag = next(str(i) for i in range(300) if split(str(i)) == part)
    return dict(tag=tag, side="team", split=part, result=result, deck=list(L.ORDER),
                tower="tower-princess", actions=[
                    [79, 0, "play_card", "graveyard", 3000, 27000],
                    [90, 1, "play_card", "hog-rider", 2500, 17500],
                    [92, 0, "play_card", "poison", 3000, 22000],
                    [96, 1, "activate_ability", None, None, None],
                    [101, 1, "play_card", "fireball", 3500, 9500],
                ])


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec("hog_engine.specialist_replays"))
        from hog_engine import specialist_replays, specialist
        self.r, self.s = specialist_replays, specialist

    def test_pre_window_labels_vertical_flip_and_same_window_privacy(self):
        data, _ = self.r.extract([replay()], "train", 10, 0)
        x, labels, locations = self.r.inputs(data)
        self.assertEqual(labels.tolist(), [0, 6])
        self.assertEqual(locations.tolist(), [6, 6])  # (2,14) hog, (3,22) fireball
        self.assertEqual(x[0, L.OBS+self.s.PUBLIC[28000010]], 1)
        self.assertEqual(x[0, L.OBS+self.s.PUBLIC[28000009]], 0)
        self.assertEqual(x[1, L.OBS+self.s.PUBLIC[28000009]], 1)
        self.assertEqual(x[0, :32].sum(), 0)
        self.assertEqual(x[1, 0], 1)
        lag, _ = self.r.extract([replay()], "train", 10, 21)
        self.assertFalse(self.r.inputs(lag)[0][:, L.OBS:-4].any())

    def test_winner_only_targets_deck_pool_from_all_training_views_never_validation(self):
        row = replay(result=-1)
        for i, k in enumerate(["knight","cannon","archers","ice-wizard","royal-giant","hunter"]):
            row["actions"].append([150+i, 0, "play_card", k, 2500, 22500])
        d, pool = self.r.extract([row], "train", 10, 0)
        self.assertEqual(len(d), 0)
        self.assertEqual(len(pool), 1)
        self.assertEqual(len(next(iter(pool))), 8)
        dup = replay("validation", -1)
        dup["actions"] = row["actions"]
        d, pool = self.r.extract([dup], "validation", 10, 0)
        self.assertEqual(len(d), 2)
        self.assertFalse(pool)
        with self.assertRaises(ValueError):
            self.r.extract([replay("test")], "test", 10, 0)
        with self.assertRaises(ValueError):
            self.r.extract([replay(), replay()], "train", 10, 0)

    def test_multi_play_bins_split_only_on_finer_stride(self):
        r = replay()
        r["actions"].insert(3, [95, 1, "play_card", "skeletons", 1500, 17500])
        a, _ = self.r.extract([r], "train", 10, 0)
        b, _ = self.r.extract([r], "train", 5, 0)
        self.assertEqual(self.r.inputs(a)[1].tolist(), [6])
        self.assertEqual(self.r.inputs(b)[1].tolist(), [0,4,6])
        self.assertEqual(self.r.inputs(a)[0][0,4], 1)

    def test_supervision_learns_card_and_location_without_training_wait_or_button(self):
        from hog_engine import ladder_train
        r = replay()
        data, _ = self.r.extract([r], "train", 10, 0)
        actor = self.s.expand(ladder_train.network(np.random.default_rng(38)))
        before = self.r.score(actor, data)
        frozen = actor["u"][:, [0,97]].copy()
        for _ in range(12):
            self.r.correct(actor, data, rate=.05)
        after = self.r.score(actor, data)
        self.assertLess(after["nll"], before["nll"])
        self.assertLess(after["tile_nll"], before["tile_nll"])
        np.testing.assert_array_equal(frozen, actor["u"][:, [0,97]])


class LeagueTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec("hog_engine.specialist_league"))
        from hog_engine import specialist_league
        self.lg = specialist_league

    def test_deck_holdout_is_stable_and_never_used_for_learning(self):
        c = {tuple(sorted(set(L.ORDER[1:]) | {name})): i+1 for i, name in
             enumerate(list(set(L.reference()["cards"]) - set(L.ORDER))[:55])}
        train, reserved = self.lg.split_pool(c)
        self.assertTrue(train and reserved)
        self.assertFalse(set(train).intersection(reserved))
        self.assertEqual(len(train)+len(reserved), len(c))
        self.assertEqual(self.lg.split_pool(dict(reversed(list(c.items())))), (train, reserved))
        sched = []
        for u in range(1, 12):
            jobs = self.lg.schedule(5, u, 5, train, {}, ["previous"])
            self.assertEqual(jobs, self.lg.schedule(5, u, 5, train, {}, ["previous"]))
            self.assertEqual(jobs[0]["opponent"], "mirror")
            for j in jobs:
                self.assertLess(j["seed"], 1_000_000_000)
                if j["deck"]:
                    self.assertIn(tuple(sorted(j["deck"])), train)
            sched.extend(jobs)
        self.assertTrue({"common","hard","broad"} <= {j["bucket"] for j in sched})
        self.assertTrue({"royal-giant","graveyard"} <= {j["opponent"] for j in sched})
        self.assertIn("previous", {j["rival"] for j in sched})
        self.assertEqual(len({j["seed"] for j in sched}), len(sched))

    def test_pairs_compare_exact_same_seats_and_refuse_a_changed_cycle(self):
        def games(points):
            return [dict(seed=i//2+5, opponent="giant", seat=i%2, opening=[[1],[2]],
                         queues=[[3],[4]], deck=None, outcome=o, extra=1, abilities=0,
                         plays=1, cards=[1]+[0]*7, decisions=22) for i,o in enumerate(points)]
        ref, new = games([-1,1,1,0]), games([1,1,0,1])
        out = self.lg.compare(ref, new)
        self.assertEqual(out["delta"], .25)
        self.assertEqual(out["pairs"], 2)
        self.assertEqual(out["groups"]["giant"]["candidate"]["wins"], 3)
        new[1]["queues"] = [[4],[3]]
        with self.assertRaises(ValueError):
            self.lg.compare(ref, new)
        with self.assertRaises(ValueError):
            self.lg.compare(ref[:3], ref[:3])

    def test_zero_improvement_or_matchup_regression_keeps_champion(self):
        lg = self.lg
        groups = {k:dict(delta=0.) for k in L.native.DECKS}
        self.assertFalse(lg.promote(dict(delta=0, groups=groups)))
        groups["giant"]["delta"] = .5
        self.assertTrue(lg.promote(dict(delta=.125, groups=groups)))
        groups["graveyard"]["delta"] = -.25
        self.assertFalse(lg.promote(dict(delta=.0625, groups=groups)))

    def test_losing_history_increases_weak_matchup_weight_without_test_data(self):
        lg = self.lg
        rows = [dict(opponent="royal-giant", outcome=-1, deck=None)]*48 + [
            dict(opponent="graveyard", outcome=1, deck=None)]*48
        hist = {}
        lg.record(hist, rows)
        self.assertEqual(len(hist["royal-giant"]),32)
        sched = [j for u in range(1,21) for j in lg.schedule(101, u, 5, {}, hist, [])
                 if j["bucket"]=="hard"]
        self.assertGreater(sum(j["opponent"]=="royal-giant" for j in sched),len(sched)//2)

    def test_focus_decks_still_get_practice_when_other_decks_keep_losing(self):
        lg = self.lg
        history = {"giant": [0]*32, "royal-giant": [1]*32, "graveyard": [1]*32}
        jobs = [j for u in range(17,21) for j in lg.schedule(50, u, 6, {}, history, [])
                if j["bucket"] == "hard"]
        self.assertEqual(len(jobs), 6)
        self.assertEqual({j["opponent"] for j in jobs}, {"giant", "graveyard", "royal-giant"})

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_rotating_support_reaches_the_whole_deck_without_changing_openings(self):
        from hog_engine import specialist_train as tr
        lg = self.lg
        meta, models = tr.start(12, 3, 2, 1, None, None, False, 10, 0, L.Side(), L.Side())

        def run(style):
            config = dict(meta["config"], sparring=style)
            games, _ = lg.play_pair((lg.job(91, "royal-giant", "fixed"), config,
                                     models["actor"], models["initial"], False, False))
            return games

        fixed, rotated = run("fixed"), run("rotate")
        for before, after in zip(fixed, rotated, strict=True):
            self.assertEqual(before["opening"], after["opening"])
            self.assertEqual(before["queues"], after["queues"])
            self.assertEqual(len(before["opponent_cards"]), 5)
            self.assertEqual(set(after["opponent_cards"]), set(L.slugs("royal-giant")))
            self.assertGreater(after["opponent_cards"]["royal-giant"], 0)
        self.assertEqual(run("rotate"), rotated)

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_script_saves_for_royal_giant_and_records_actual_plays(self):
        lg = self.lg
        g = lg.Match(12, 0, "royal-giant", shuffle=False)
        g.battle.reset(12, g.decks, 0, 100, [5000,5000], None, [])
        self.assertIsNone(g.scripted(g.state, 1))
        g.battle.reset(12, g.decks, 0, 100, [6000,6000], None, [])
        self.assertEqual(g.scripted(g.state, 1)[:2], (1, 0))
        from hog_engine import specialist_train as tr
        meta, models = tr.start(12, 3, 2, 1, None, None, False, 10, 0, L.Side(), L.Side())
        games, _ = lg.play_pair((lg.job(91, "royal-giant", "fixed"), meta["config"],
                                 models["actor"], models["initial"], False, False))
        for game in games:
            self.assertGreater(game["opponent_cards"].get("royal-giant", 0), 0)
            self.assertEqual(sum(game["opponent_cards"].values()), game["other_plays"])
        self.assertEqual(lg.summary(games)["opponent_cards"]["royal-giant"],
                         sum(g["opponent_cards"]["royal-giant"] for g in games))


class TrainerTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec("hog_engine.specialist_train"))
        from hog_engine import specialist_train as tr
        self.tr = tr

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_interrupted_assessment_reuses_complete_pairs_and_checks_plan(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        tr = self.tr
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root/"trial"
            folder.mkdir()
            meta, models = tr.start(28, 2, 2, 1, None, None, False, 10, 0, L.Side(), L.Side())
            tr.save(folder, meta, models)
            original = (folder/tr.ARCHIVE).read_bytes()
            first = 1700300000
            opts = dict(root=root, deals=1, baseline="all", first_seed=first)
            real = tr.league.play_pair
            completed = []

            def interrupt(task):
                if task[0]["seed"] != first:
                    raise InterruptedError("interrupted after first opening")
                pair, paths = real(task)
                completed.append(pair)
                return pair, paths

            with patch.object(tr.league, "play_pair", interrupt), self.assertRaises(InterruptedError):
                tr.evaluate("trial", **opts)
            self.assertFalse(list(folder.glob("assessment-*.json")))
            progress = folder/f"assessment-{first}.progress"
            self.assertTrue(progress.is_file())
            # A new plan, changed weights, or a different overlapping start
            # must never consume the interrupted run's paired results.
            for change in (dict(sparring="fixed"), dict(first_seed=first+1), dict(baseline="legacy")):
                with self.assertRaises(ValueError):
                    tr.evaluate("trial", **{**opts, **change})
            models["champion"]["c"][0] += 1
            tr.save(folder, meta, models)
            with self.assertRaises(ValueError):
                tr.evaluate("trial", **opts)
            (folder/tr.ARCHIVE).write_bytes(original)
            saved = progress.read_bytes()
            progress.write_bytes(saved.replace(b'"outcome":', b'"outcome":9', 1))
            with self.assertRaises(ValueError):
                tr.evaluate("trial", **opts)
            progress.write_bytes(saved+b'{"unfinished":')

            def remaining(task):
                self.assertGreater(task[0]["seed"], first)
                return real(task)

            with patch.object(tr.league, "play_pair", remaining):
                result = tr.evaluate("trial", **opts)
            self.assertFalse(progress.exists())
            self.assertEqual(result["reference_games"][:2], completed[0])
            self.assertEqual(result["candidate_games"][:2], completed[1])
            self.assertEqual(result["pairs"], 4)
            self.assertEqual(result["controls"]["initial"]["delta"], 0)
            self.assertEqual((folder/tr.ARCHIVE).read_bytes(), original)

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_resume_during_control_uses_the_same_candidate_and_openings(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from hog_engine.specialist_review import verify
        tr = self.tr
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            meta = tr.run("round", 1, root=root, no_replays=True, pairs=2)
            first = 1700200100
            opts = dict(root=root, deals=1, baseline="all", first_seed=first, checkpoint="latest")
            real = tr.league.play_pair

            def interrupt_control(task):
                job, _, actor, mirror, legacy, _ = task
                if actor is mirror and not legacy and job["seed"] == first + 1:
                    raise InterruptedError("second control opening")
                return real(task)

            with patch.object(tr.league, "play_pair", interrupt_control), self.assertRaises(InterruptedError):
                tr.evaluate("round", **opts)

            def remaining_control(task):
                job, _, actor, mirror, legacy, _ = task
                self.assertIs(actor, mirror)
                self.assertFalse(legacy)
                self.assertGreater(job["seed"], first)
                return real(task)

            with patch.object(tr.league, "play_pair", remaining_control):
                report = tr.evaluate("round", **opts)
            self.assertEqual(set(verify(meta, report, first)), {"legacy", "initial"})
            self.assertEqual(len(report["controls"]["initial"]["reference_games"]), 8)
            self.assertEqual(report["controls"]["initial"]["candidate"], report["candidate"])

    def test_cli_specialist_is_available_with_independent_options(self):
        import subprocess, sys
        for cmd, option in (("specialist-train","--from-native"), ("specialist-train","--pretrain-epochs"),
                            ("specialist-status","--run"),
                            ("specialist-eval","--deals")):
            output = subprocess.check_output([sys.executable, "-X", "utf8", "-m", "hog_engine", cmd, "--help"],
                                             encoding="utf8")
            self.assertIn(option, output)

    def test_fixed_version_only_accepted_for_unchanged_fixed_runs(self):
        tr = self.tr
        meta, models = tr.start(123, 3, 2, 1, None, None, False, 10, 0, L.Side(), L.Side())
        meta["config"].pop("sparring", None)
        meta["version"] = "dd3fb4c06b0245ce2aa81c356baec1ffbb4c7caf4a3404de807358b0c688c9c6"
        tr._validate(meta, models)
        meta["config"]["sparring"] = "rotate"
        with self.assertRaises(ValueError):
            tr._validate(meta, models)

    def test_pre_journal_version_requires_a_valid_stored_style(self):
        tr = self.tr
        meta, models = tr.start(123, 3, 2, 1, None, None, False, 10, 0, L.Side(), L.Side())
        meta["version"] = "620b621345b918834e798c8279d62ce9f6bfc0ce711c37fd3acd93e88de97aae"
        for style in ("rotate", "fixed"):
            meta["config"]["sparring"] = style
            tr._validate(meta, models)
        meta["config"].pop("sparring")
        with self.assertRaises(ValueError):
            tr._validate(meta, models)

    def test_gate_rules_cannot_be_silently_changed_when_resuming(self):
        tr = self.tr
        meta, models = tr.start(42, 2, 1, 1, None, Path("."), False, 10, 0, L.Side(), L.Side())
        meta["warmup"] = {"epochs": 2}
        models["warmup"] = tr.ck.clone(models["actor"])
        tr._validate(meta, models)
        gate = meta["config"].pop("warmup_gate")
        with self.assertRaises(ValueError):
            tr._validate(meta, models)
        meta["version"] = "fb5517b36a92f88ce06d8d7582c092b8e83d54178dcf112d46d50d9edc959097"
        tr._validate(meta, models)
        meta["config"]["warmup_gate"] = gate
        with self.assertRaises(ValueError):
            tr._validate(meta, models)

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_latest_after_rollback_identifies_the_restored_policy(self):
        from tempfile import TemporaryDirectory
        tr = self.tr
        meta, models = tr.start(42, 3, 2, 1, None, None, False, 10, 0, L.Side(), L.Side())
        meta.update(update=6, rollbacks=1, history=[dict(update=6, rollback=True)])
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"reset").mkdir()
            tr.save(root/"reset", meta, models)
            report = tr.evaluate("reset", root=root, deals=1, first_seed=1700000310, checkpoint="latest")
            self.assertEqual(report["stage"], "initial")
            self.assertEqual(report["update"], 0)
            self.assertEqual(report["delta"], 0)

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_sparring_persists_and_evaluation_override_is_read_only(self):
        from tempfile import TemporaryDirectory
        tr = self.tr
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root/"styles"
            meta = tr.run("styles", 1, root=root, pairs=2, no_replays=True)
            self.assertEqual(meta["config"].get("sparring"), "rotate")
            with self.assertRaises(ValueError):
                tr.run("styles", 2, root=root, resume=True, sparring="fixed")
            raw = (folder/tr.ARCHIVE).read_bytes()
            report = tr.evaluate("styles", root=root, deals=1, first_seed=1700000340, sparring="fixed")
            self.assertEqual(report["sparring"], "fixed")
            self.assertEqual(report["config"]["sparring"], "rotate")
            self.assertEqual((folder/tr.ARCHIVE).read_bytes(), raw)
            for g in report["candidate_games"]:
                if g["opponent"] == "royal-giant":
                    self.assertEqual(len(g["opponent_cards"]), 5)

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_warmup_consumes_training_wins_once_and_keeps_frozen_controls(self):
        import gzip, json
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with gzip.open(root/"part-1.jsonl.gz", "wt", encoding="utf8") as out:
                for part in ("train", "validation"):
                    print(json.dumps(replay(part)), file=out)
            tr = self.tr
            opts = dict(root=root, samples=root, pairs=2, seed=50, gate_every=4, reveal_delay=0)
            tr.run("warm", 1, **opts)
            meta, models = tr.read(root/"warm")
            self.assertIn("warmup", meta)
            self.assertEqual(meta["warmup"]["steps"], 2)
            self.assertEqual(meta["warmup"]["epochs"], 2)
            self.assertEqual(meta["warmup"]["validation"]["plays"], 2)
            self.assertLess(meta["warmup"]["validation"]["nll"], meta["initial_validation"]["nll"])
            self.assertFalse(np.array_equal(models["warmup"]["u"], models["initial"]["u"]))
            self.assertFalse(np.array_equal(models["actor"]["u"], models["warmup"]["u"]))
            np.testing.assert_array_equal(models["initial"]["u"], models["champion"]["u"])
            tr.run("warm", 2, root=root, resume=True)
            resumed, trained = tr.read(root/"warm")
            self.assertEqual(resumed["warmup"], meta["warmup"])
            for name in ("initial", "warmup"):
                for k in models[name]:
                    np.testing.assert_array_equal(trained[name][k], models[name][k])
            with self.assertRaises(ValueError):
                tr.run("warm", 3, root=root, resume=True, pretrain_epochs=0)
            with self.assertRaises(ValueError):
                tr.run("invalid", 1, root=root, no_replays=True, pretrain_epochs=1)
            self.assertFalse((root/"invalid").exists())

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_joint_assessment_uses_one_candidate_panel_with_paired_controls(self):
        import gzip, json
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with gzip.open(root/"part-1.jsonl.gz", "wt", encoding="utf8") as out:
                for part in ("train", "validation"):
                    print(json.dumps(replay(part)), file=out)
            tr = self.tr
            tr.run("ab", 1, root=root, samples=root, pairs=2, seed=51, pretrain_epochs=1)
            with self.assertRaises(ValueError):
                tr.evaluate("ab", root=root, deals=1, first_seed=1700000990, baseline="unknown")
            try:
                report = tr.evaluate("ab", root=root, deals=1, first_seed=1700000990,
                                     baseline="all", checkpoint="latest")
            except ValueError as exc:
                self.fail(str(exc))
            self.assertEqual(report["baseline"], "legacy")
            self.assertEqual(set(report["controls"]), {"initial", "warmup"})
            self.assertEqual(len(report["candidate_games"]), 8)
            for control in report["controls"].values():
                paired = tr.league.compare(control["reference_games"], report["candidate_games"])
                self.assertEqual(control["delta"], paired["delta"])
                self.assertEqual(control["candidate"], report["candidate"])
            with self.assertRaises(ValueError):
                tr.evaluate("ab", root=root, deals=1, first_seed=1700000991, baseline="legacy")

    def test_atomic_checkpoints_refuse_changed_source_and_corrupt_tensor(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            tr = self.tr
            meta, models = tr.start(123, 3, 2, 1, None, None, False, 10, 0, L.Side(), L.Side())
            tr.save(folder, meta, models)
            saved, rest = tr.read(folder)
            self.assertEqual(saved, meta)
            np.testing.assert_array_equal(rest["actor"]["w"], models["actor"]["w"])
            with self.assertRaises(ValueError):
                tr.save(folder, meta, {**models, "actor":{**models["actor"], "w":np.ones((1,1))}})
            tr.read(folder)
            file = folder/"specialist.npz"
            with np.load(file, allow_pickle=False) as f:
                arrays = dict(f)
            import json
            wrong = json.loads(arrays["metadata"].item())
            wrong["version"] = "outdated"
            arrays["metadata"] = json.dumps(wrong)
            np.savez(file, **arrays)
            with self.assertRaises(ValueError):
                tr.read(folder)

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_checkpoint_survives_a_concurrent_status_reader(self):
        from tempfile import TemporaryDirectory
        from threading import Timer
        tr = self.tr
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            meta, models = tr.start(100, 2, 4, 1, None, None, False, 10, 0, L.Side(), L.Side())
            tr.save(folder, meta, models)
            old = (folder / "specialist.npz").open("rb")
            closer = Timer(.3, old.close)
            closer.start()
            try:
                models["actor"]["c"][0] = 1.
                try:
                    tr.save(folder, meta, models)
                except PermissionError as exc:
                    self.fail(str(exc))
            finally:
                closer.join()
            self.assertEqual(tr.read(folder)[1]["actor"]["c"][0], 1.)
            self.assertFalse((folder / "specialist.partial").exists())

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_first_gate_compares_warmup_and_ppo_on_one_panel(self):
        import gzip, json
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with gzip.open(root/"part-1.jsonl.gz", "wt", encoding="utf8") as out:
                for part in ("train", "validation"):
                    print(json.dumps(replay(part)), file=out)
            tr = self.tr
            tr.run("gate", 1, root=root, samples=root, pairs=2, gate_every=1, gate_deals=1,
                   seed=123, workers=4)
            meta, models = tr.read(root/"gate")
            self.assertEqual(meta["gate_games"], 24)
            self.assertEqual(meta["warmup"]["gate"]["pairs"], 4)
            row = meta["history"][-1]
            source = "warmup" if tr.league.promote(meta["warmup"]["gate"]) else "initial"
            self.assertEqual(row["incumbent_stage"], source)
            initial_gate = meta["warmup"]["gate"]
            self.assertEqual(row["gate"]["reference"],
                             initial_gate["candidate" if source=="warmup" else "reference"])
            self.assertEqual(meta["best_stage"], "ppo" if row["promoted"] else source)
            expected = "actor" if row["promoted"] else source
            for k in models["champion"]:
                np.testing.assert_array_equal(models["champion"][k], models[expected][k])

    def test_no_reserved_decks_in_gradient_rows_or_training_pool(self):
        from hog_engine import specialist_replays as human
        row = replay()
        keys = ["knight","cannon","archers","ice-wizard","royal-giant","hunter"]
        row["actions"] += [[150+i, 0, "play_card", k, 2500, 22500] for i,k in enumerate(keys)]
        reserved = {tuple(sorted(["graveyard","poison"]+keys))}
        d, p = human.extract([row], "train", 10, 0, exclude=reserved)
        self.assertEqual((len(d), len(p)), (0,0))

    def test_zero_updates_publishes_pretraining_as_best_without_ppo(self):
        import gzip, json
        from tempfile import TemporaryDirectory
        tr = self.tr
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with gzip.open(root/"part-1.jsonl.gz", "wt", encoding="utf8") as out:
                for part in ("train", "validation"):
                    print(json.dumps(replay(part)), file=out)
            opts = dict(root=root, samples=root, seed=123, pairs=2, reveal_delay=0)
            tr.run("frozen", 0, **opts)
            meta, models = tr.read(root/"frozen")
            self.assertEqual((meta["best_stage"], meta["update"], meta["games"], meta["gate_games"]),
                             ("warmup", 0, 0, 0))
            self.assertFalse(np.array_equal(models["initial"]["u"], models["warmup"]["u"]))
            for key, value in models["warmup"].items():
                for name in ("champion", "actor"):
                    np.testing.assert_array_equal(models[name][key], value)
            with self.assertRaises(ValueError):
                tr.run("empty", 0, **opts, pretrain_epochs=0)
            self.assertFalse((root/"empty").exists())

    def _second_gate(self, warmup_points, candidate_points, *, legacy=False, incumbent="ppo"):
        # Keep the real panel and all comparisons. Supply hand-scored pairs
        # so the promotion scenarios don't depend on an engine or a lucky seed.
        from types import SimpleNamespace
        tr = self.tr
        meta, models = tr.start(42, 2, 1, 1, None, Path("."), False, 10, 0, L.Side(), L.Side())
        meta.update(update=1, best=int(incumbent=="ppo"), best_stage=incumbent,
                    warmup={"epochs": 2}, gate_games=24)
        if legacy:
            meta["config"].pop("warmup_gate", None)
        models["warmup"] = tr.ck.clone(models["actor"])
        models["warmup"]["c"][0] = 2.
        models["champion"]["c"][0] = 2. if incumbent == "warmup" else 1.
        def scored_pair(task):
            spec, _, actor, _, _, _ = task
            points = (warmup_points if actor is models["warmup"] else
                      candidate_points if actor is models["actor"] else (1, 1, 1, 1))
            n = points[tr.league.FIXED.index(spec["opponent"])]
            return [dict(spec, opening=[], queues=[], seat=seat, outcome=1 if seat < n else -1,
                         plays=0, extra=0, abilities=0, decisions=1, cards=[0]*8)
                    for seat in (0, 1)], []

        row = dict(update=2)
        executor = SimpleNamespace(map=lambda fn, jobs: map(scored_pair, jobs))
        tr._gate(executor, meta, models, row)
        return meta, models, row

    def test_late_gate_restores_warmup_when_it_beats_both_ppo_policies(self):
        meta, models, row = self._second_gate((2, 1, 2, 1), (2, 1, 1, 1))
        self.assertFalse(row["promoted"])
        self.assertEqual((meta["best_stage"], meta["best"], meta["gate_games"]), ("warmup", 0, 48))
        self.assertEqual(row["gate"]["delta"], -.125)
        self.assertEqual(row["warmup_gate"]["delta"], .25)
        for k, value in models["warmup"].items():
            np.testing.assert_array_equal(models["champion"][k], value)

    def test_beating_incumbent_is_insufficient_if_one_group_loses_to_warmup(self):
        meta, _, row = self._second_gate((0, 1, 2, 1), (2, 2, 1, 1))
        self.assertEqual(row["gate"]["delta"], .25)
        self.assertFalse(row["promoted"])
        self.assertEqual(meta["best"], 1)
        self.assertLess(row["against_warmup"]["groups"]["royal-giant"]["delta"], 0)
        meta, _, row = self._second_gate((0, 1, 2, 1), (2, 2, 2, 1))
        self.assertTrue(row["promoted"])
        self.assertEqual(meta["best"], 2)

    def test_legacy_gate_and_incumbent_warmup_do_not_play_a_third_policy(self):
        for opts in (dict(legacy=True), dict(incumbent="warmup")):
            meta, _, row = self._second_gate((2, 1, 2, 1), (2, 1, 1, 1), **opts)
            self.assertEqual(meta["gate_games"], 40)
            self.assertTrue(row["promoted"])
            self.assertEqual(meta["best"], 2)

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_resume_reproduces_actor_and_sampling_and_refuses_new_replays(self):
        import gzip, json
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            f = root/"part-0.jsonl.gz"
            with gzip.open(f, "wt", encoding="utf8") as out:
                for part in ("train", "validation", "test"):
                    print(json.dumps(replay(part)), file=out)
            opts = dict(seed=734, pairs=2, root=root, samples=root, workers=1,
                        forms=True, stride=10, reveal_delay=0, gate_every=4)
            self.tr.run(run="first", updates=1, **opts)
            a, m = self.tr.read(root/"first")
            self.assertEqual(a["data"]["train_plays"], 2)
            self.assertEqual(a["data"]["validation_plays"], 2)
            self.assertEqual(a["history"][-1]["train"]["games"], 4)
            self.assertTrue(a["history"][-1]["bc_samples"])
            self.assertTrue(np.any(m["actor"]["w"] != m["initial"]["w"]))
            self.tr.run("first", 2, root=root, resume=True)
            self.tr.run(run="second", updates=2, **opts)
            a, m = self.tr.read(root/"first")
            b, n = self.tr.read(root/"second")
            self.assertEqual(a["history"], b["history"])
            for group in m:
                for k in m[group]:
                    np.testing.assert_array_equal(m[group][k], n[group][k])
            with self.assertRaises(ValueError):
                self.tr.run("first", 3, root=root, resume=True, seed=25)
            f.write_bytes(f.read_bytes()+b"extra")
            with self.assertRaises(ValueError):
                self.tr.run("first", 3, root=root, resume=True)

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_gate_and_evaluation_use_separate_deals_and_never_update_checkpoint(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.tr.run("test", 1, root=root, seed=8, pairs=2, gate_every=1, gate_deals=1,
                        no_replays=True, level=11)
            meta, _ = self.tr.read(root/"test")
            self.assertEqual(meta["history"][0]["gate"]["pairs"], 4)
            self.assertEqual(meta["config"]["mine"]["level"],11)
            archive = root/"test"/"specialist.npz"
            before = archive.read_bytes()
            with self.assertRaises(ValueError):
                self.tr.evaluate("test", root=root, deals=1, first_seed=1000000000)
            result = self.tr.evaluate("test", root=root, deals=1, first_seed=1700001000)
            self.assertEqual(result["pairs"], 4)
            self.assertEqual(result["candidate"]["games"], 8)
            self.assertEqual(archive.read_bytes(), before)
            with self.assertRaises(ValueError):
                self.tr.evaluate("test", root=root, deals=1, first_seed=1700001001)


class RefinementTests(unittest.TestCase):
    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_reserving_elixir_for_musketeer_does_not_mask_cheaper_actions(self):
        from hog_engine import specialist as s
        g = s.Match(33, 0, "mirror", shuffle=False)
        for elixir in (3500, 4000):
            g.battle.reset(33, g.decks, 0, 100, [elixir]*2, None, [])
            state = g.state
            _, old = L.Match.observe(g, state, 0)
            _, bias = g.observe(state, 0)
            self.assertGreater(bias[13], -1e8)
            if elixir < 4000:
                self.assertGreater(bias[0], old[0])
            else:
                self.assertEqual(bias[0], old[0])

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_point_specific_fireball_value_uses_public_enemies_and_level_breakpoint(self):
        from hog_engine import specialist as s
        m = s.Match(42, 0, "mirror", shuffle=False)
        deck = m.decks[0][4:]+m.decks[0][:4]
        def board(targets, tower=600, level=16):
            game = s.Match(42, 0, "mirror", mine=L.Side(level), shuffle=False)
            hp = game.state["players"][1]["tower_max_hp"]
            game.battle.reset(1, [deck]*2, 0, 100, [10000]*2, [hp,[hp[0],tower,hp[2]]], targets,
                              levels=[[level]*8,[16]*8])
            return game.observe(game.state, 0)
        plain, b = board([])
        own, _ = board([(0,m.by_slug["musketeer"],*L.centre(3,22,0),-1)])
        visible, tilted = board([(1,m.by_slug["musketeer"],*L.centre(3,22,0),-1)])
        self.assertEqual(len(plain)-L.OBS-2*len(s.PUBLIC)-4, 12)
        self.assertEqual(plain[-10], own[-10])
        self.assertGreater(visible[-10], plain[-10])  # first extra fireball point
        self.assertGreater(tilted[85], b[85])
        self.assertEqual(tilted[88], b[88])
        self.assertGreater(board([], 180, 16)[1][37], board([], 180, 11)[1][37]+5)
        self.assertEqual(board([], 180, 16)[1][40], b[40])

    def test_supervised_warmup_improves_exact_card_and_tile_likelihood(self):
        from hog_engine import specialist_replays as human, specialist as s, ladder_train
        self.assertTrue(hasattr(human, "pretrain"))
        r = replay()
        data, _ = human.extract([r], "train", 10, 0)
        actor = s.expand(ladder_train.network(np.random.default_rng(80)))
        before = human.score(actor, data)
        stats = human.pretrain(actor, np.tile(data, (600, 1)), 4, seed=21)
        self.assertEqual(stats["steps"], 12)
        after = human.score(actor, data)
        self.assertLess(after["nll"], before["nll"])
        self.assertLess(after["tile_nll"], before["tile_nll"])

    def test_ability_press_has_positive_prior_when_playable_and_full_elixir(self):
        if not HAS_ENGINE:
            self.skipTest("requires royalesim")
        from hog_engine import specialist as s
        m = s.Match(78, 0, "mirror", forms=True, shuffle=False)
        m.advance(m.state, [(0,1,*L.centre(8,0,0))], 30)
        self.assertGreater(m.observe(m.state,0)[1][97], 0)

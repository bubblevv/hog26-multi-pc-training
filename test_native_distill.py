import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from prepare import split
from hog_engine import checkpoint as ck, learning, native_distill as distill
from hog_engine.features import ORDER
from hog_engine import duel
from tools.hog_lab import matches, renderer


def sample(part='train', result=1, start=0):
    tag = next(str(i) for i in range(start, start + 200) if split(str(i)) == part)
    return dict(tag=tag, side='team', split=part, result=result, deck=list(ORDER), actions=[
        [0, 0, 'play_card', 'royal-giant', 3500, 17500],
        [20, 1, 'play_card', 'cannon-ev1', 6500, 10500],
        [40, 1, 'activate_ability', 'musketeer-hero', None, None],
        [50, 1, 'play_card', 'hog-rider', 16500, 14500],
        [61, 1, 'play_card', 'skeletons', 8500, 500],
        [70, 1, 'play_card', 'ice-spirit', 3500, 14500],
        [75, 1, 'play_card', 'ice-golem', 2500, 14500],
    ])


class ExpertTests(unittest.TestCase):
    def test_only_wins_and_exact_native_cells_with_causal_history(self):
        rows, tiles, counts = distill.extract([sample(), sample(result=-1, start=500)], 'train', set())
        self.assertEqual(counts['views'], 1)
        self.assertEqual(rows[:, 15].tolist(), [3, 0, 4])
        self.assertEqual(rows[:, 7].tolist(), [-1, 18, 18])
        self.assertEqual(tiles.tolist(), [0, 3, -1])
        self.assertEqual(rows[0, 16], -1)  # The teacher uses different Cannon placements.
        self.assertEqual(rows[2, 1:3].tolist(), [1, 4])
        self.assertEqual(rows[0, 1:5].tolist(), [0]*4)

    def test_orientation_and_exclusion_are_per_replay(self):
        opposite = sample(start=300)
        for a in opposite['actions']:
            if a[5] is not None:
                a[5] = 32000-a[5]
        rows, cells, _ = distill.extract([opposite], 'train', set())
        self.assertEqual(cells.tolist(), [0, 3, -1])
        with self.assertRaises(ValueError):
            distill.extract([sample()], 'train', {('royal-giant',)})
        with self.assertRaises(ValueError):
            distill.extract([sample('test')], 'test', set())
        with self.assertRaises(ValueError):
            distill.extract([sample('validation')], 'train', set())
        with self.assertRaises(ValueError):
            distill.extract([sample(), sample()], 'train', set())
        val, _, _ = distill.extract([sample('validation', -1)], 'validation', set())
        self.assertEqual(len(val), 3)

    def test_exact_tile_and_soft_card_losses_match_numerical_gradient(self):
        actor = learning.network(np.random.default_rng(5))
        rows, tiles, _ = distill.extract([sample()], 'train', set())
        soft = np.full((len(rows), 8), .125, dtype='f4')
        grad = distill.gradients(actor, rows, tiles, soft)
        self.assertTrue(np.all(grad['u'][:, 0] == 0))
        self.assertEqual(grad['c'][0], 0)
        self.assertLess(grad['c'][19], grad['c'][20])

        def loss():
            _, _, p = distill.distribution(actor, rows)
            marginal = p.sum(axis=2)
            chosen = (np.arange(3), [3, 0, 4])
            exact = -np.log(p[0, 3, 0]/marginal[0, 3])-np.log(p[1, 0, 3]/marginal[1, 0])
            return (-.5*np.log(marginal[chosen]).sum()-.5*(np.log(marginal)*soft).sum()+.25*exact)/3

        for j in [1, 4, 19, 20, 25, 48]:
            actor['c'][j] += .01
            high = loss()
            actor['c'][j] -= .02
            low = loss()
            actor['c'][j] += .01
            self.assertAlmostEqual(grad['c'][j], (high-low)/.02, delta=.0002)

    def test_fit_keeps_both_source_models_frozen_and_uses_training_only(self):
        actor = learning.network(np.random.default_rng(7))
        orig = ck.clone(actor)
        rows, tiles, _ = distill.extract([sample()], 'train', set())
        soft = np.eye(8, dtype='f4')[[3, 0, 4]]
        with patch.object(distill.human, 'distribution', return_value=(
                None, None, None, np.repeat(soft[:, :, None]/12, 12, axis=2))):
            candidate = distill.fit(actor, {}, rows, tiles, 4, 71)
        self.assertTrue(all(np.array_equal(actor[k], orig[k]) for k in actor))
        self.assertTrue(np.array_equal(candidate['u'][:, 0], orig['u'][:, 0]))
        self.assertLess(distill.audit(candidate, rows, tiles)['nll'], distill.audit(actor, rows, tiles)['nll'])

    def test_live_anchor_retains_wait_and_masks_unavailable_cards(self):
        actor = learning.network(np.random.default_rng(4))
        states = np.zeros((3, len(actor["w"])), dtype='f4')
        bias = np.full((3, 49), -1e9, dtype='f4')
        bias[:, [0, 4]] = 0
        target = np.zeros_like(bias)
        target[:, 0] = .9
        target[:, 4] = .1
        grad = distill.anchor_gradients(actor, states, bias, target)
        self.assertAlmostEqual(grad['c'][0], -.4, places=5)
        self.assertAlmostEqual(grad['c'][4], .4, places=5)
        self.assertEqual(np.count_nonzero(grad['c']), 2)

    def test_fit_penalizes_changes_to_legal_live_decisions(self):
        from hog_engine import specialist
        actor = learning.network(np.random.default_rng(4))
        teacher = specialist.expand(actor)
        rows, tiles, _ = distill.extract([sample()], 'train', set())
        states = np.zeros((1, len(actor['w'])), dtype='f4')
        bias = np.full((1, 49), -1e9, dtype='f4')
        bias[:, [0, 19]] = 0
        target = np.zeros_like(bias)
        target[:, [0, 19]] = .5
        data = states, bias, target
        free = distill.fit(actor, teacher, rows, tiles, 12, 42)
        guarded = distill.fit(actor, teacher, rows, tiles, 12, 42, anchors=data, weight=20.)
        def gap(model):
            logits = learning.forward(model, states)[0]
            return abs(logits[0, 19]-logits[0, 0])
        self.assertLess(gap(guarded), gap(free))
        self.assertEqual(gap(actor), 0)
        self.assertGreater(guarded['c'][0], 0.)
        self.assertLess(distill.audit(guarded, rows, tiles)['nll'], distill.audit(actor, rows, tiles)['nll'])

    def test_evaluation_cannot_reuse_training_seeds(self):
        config = dict(first=100, deals=5)
        for first, size in [(99, 2), (104, 2), (100, 5)]:
            with self.assertRaises(ValueError):
                distill.check_evaluation_seeds(config, first, size)
        distill.check_evaluation_seeds(config, 105, 2)
        distill.check_evaluation_seeds(config, 95, 5)
        distill.check_evaluation_seeds(None, 102, 1)

    def test_cpu_screen_uses_native_points_and_redeals_both_queues(self):
        from hog_engine import native_probe
        from hog_engine.specialist_tempo import deal
        games = list(native_probe.pair(157301))
        self.assertEqual([g.seat for g in games], [0, 1])
        self.assertEqual(deal(games[0]), deal(games[1])[::-1])
        for i, game in enumerate(games):
            x, y = game.point(19, i)
            self.assertEqual((x, y), (117000, [189000, 387000][i]))
            self.assertEqual(game.state['players'][i]['tower_hp'], [7728, 4858, 4858])

    def test_cpu_commands_replay_without_a_model_and_capture_the_counterattack(self):
        from hog_engine import native_probe
        actor = learning.network(np.random.default_rng(4))
        rows = native_probe.screen({'reference': actor}, 1958431000, 1)
        self.assertEqual([r['seat'] for r in rows], [0, 1])
        self.assertEqual(rows[0]['opening'], rows[1]['opening'])
        for row in rows:
            self.assertGreaterEqual(row['loss30'], 0)
            self.assertGreaterEqual(row['initial_milli'], 7500)
            self.assertLess(len(row['actions']), 3000)
            events = duel.decode(row['actions'], row['end'], duel.LOCAL, 'royal-giant')
            cannon = next(t for t, side, k, *_ in events if not side and k == 3)
            after = next((t-cannon for t, side, k, *_ in events if not side and not k and t > cannon), None)
            self.assertEqual(row['counter_ticks'], after)
            native_probe.recheck(row)
            with self.assertRaises(ValueError):
                native_probe.recheck(dict(row, end=row['end']+1))
            with self.assertRaises(ValueError):
                native_probe.recheck(dict(row, counter_ticks=-10))

    def test_difference_groups_seats_by_deal_and_rejects_mismatched_queues(self):
        from hog_engine import native_probe
        games = []
        for seed, outcomes in [(1, [1, 0, -1, 1]), (2, [1, 1, 1, 0])]:
            for i, outcome in enumerate(outcomes):
                games.append(dict(key=['reference','candidate'][i%2], seed=seed, seat=i//2,
                                  opening=[list(range(8))]*2, outcome=outcome, initial_milli=7607))
        diff = native_probe.paired_delta(games)
        self.assertEqual(diff['deals'], 2)
        self.assertEqual((diff['better'], diff['worse'], diff['equal']), (1, 1, 0))
        self.assertEqual(diff['delta'], 0.)
        self.assertAlmostEqual(diff['lower95'], -.49)
        self.assertAlmostEqual(diff['upper95'], .49)
        with self.assertRaises(ValueError):
            native_probe.paired_delta(games[:-1])
        games[2]['opening'] = [list(range(8)), [0, 1, 2, 3, 4, 5, 7, 6]]
        with self.assertRaises(ValueError):
            native_probe.paired_delta(games)


class RecordingTests(unittest.TestCase):
    def test_rg_sparring_waits_only_with_rg_in_its_own_hand_and_below_cost(self):
        from hog_engine.native_duel import NativeGame
        from hog_engine.native_battle import DECKS
        for seat in (0, 1):
            game = NativeGame(83, 'royal-giant', seat, (None, None))
            rival = 1-seat
            rg, support = DECKS['royal-giant'][:2]
            player = dict(elixirRaw=59999, hand=[dict(cardId=rg, cost=6), dict(cardId=support, cost=3)])
            game.state = dict(players=[None, None], objects=[])
            game.state['players'][rival] = player
            self.assertEqual(game.sparring_move(rival)[0], support)
            game.reserve_rg = True
            self.assertIsNone(game.sparring_move(rival))
            player['elixirRaw'] = 60000
            self.assertEqual(game.sparring_move(rival)[0], rg)
            player['elixirRaw'] = 48000
            player['hand'].pop(0)
            self.assertEqual(game.sparring_move(rival)[0], support)

    class Game:
        """Tiny deterministic offline engine. A different policy chooses the other bridge."""
        def __init__(self, seat):
            self.seat = seat
            self.tick = 90
            self.done = False
            self.winner = 0
            self.moves = []

        def reset(self, order):
            return [list(range(8)), list(reversed(range(8)))]

        def choose(self, actor):
            return [(0, 0, 1 if actor['c'][1] == 1 else 16, 14), (1, 0, 3, 17)]

        def observation(self):
            return str((self.seat, self.tick, self.moves)).encode()

        def step(self, moves):
            self.tick += 1
            self.moves.extend(moves)
            self.done = self.tick == 92
            return [(m, {}) for m in moves]

        def verify_end(self):
            if self.tick != 92:
                raise ValueError("not at end")

        def hp(self):
            return [7728, 4858, 4858, 7728, 0, 4858]

        @property
        def state(self):
            return dict(players=[dict(elixirRaw=76020 - (self.tick-90)*39822),
                                 dict(elixirRaw=76020)][::1-2*self.seat])

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.models = {key: learning.network(np.random.default_rng(i)) for i, key in
                       enumerate(('reference', 'candidate'))}
        self.models['reference']['c'][1] = 1
        patcher = patch.object(matches, 'LIBRARY', self.folder)
        patcher.start()
        self.addCleanup(patcher.stop)

    def engine(self, rule, seed, enemy, seat, channel, level):
        self.assertEqual((rule, seed, enemy, channel, level),
                         ('native', 83, 'royal-giant', 'offline', 16))
        return self.Game(seat)

    def test_both_policies_replay_before_two_distinct_tiny_files_are_published(self):
        with patch.object(duel, '_game', self.engine):
            saved = distill.record_pair(self.models, 83, 'offline')
        self.assertEqual(len(list((self.folder/'full').glob('*.json'))), 2)
        for key, x in [('reference', 1), ('candidate', 16)]:
            record = matches.read(saved[key]['id'])
            self.assertEqual(record['order'][0], list(range(8)))
            for seat in (0, 1):
                self.assertEqual(renderer.describe(record, seat)['events'][0]['tap'], [x, 14])
                sample = saved[key]['verified'][seat]
                self.assertEqual(sample['hog-rider']['tick'], 0)
                self.assertEqual(sample['hog-rider']['before']['raw'], [76020, 76020])
                self.assertEqual(sample['hog-rider']['after']['raw'], [36198, 76020])
                self.assertEqual(sample['end']['tick'], 2)
                self.assertEqual(sample['end']['hp'], record['games'][seat]['hp'])
            self.assertLess(len(matches.compact(record)), 1024)
        self.assertNotEqual(saved['reference']['id'], saved['candidate']['id'])

    def test_inconsistent_replay_is_never_published(self):
        with patch.object(duel, '_game', self.engine), patch.object(duel, 'replay',
                side_effect=[[], [], [], ValueError('trace differs')]):
            with self.assertRaisesRegex(ValueError, 'trace differs'):
                distill.record_pair(self.models, 83, 'offline')
        self.assertFalse(list(self.folder.rglob('*.json')))

    def test_same_pair_reuses_one_library_file(self):
        with patch.object(duel, '_game', self.engine):
            saved = distill.record_pair(dict.fromkeys(self.models, self.models["reference"]), 83, 'offline')
        self.assertEqual(saved['candidate']['id'], saved['reference']['id'])
        self.assertEqual(len(list((self.folder/'full').glob('*.json'))), 1)

        review = distill.review_pair(saved, 83, distill.fingerprint(self.models["reference"]))
        self.assertEqual([s["change"] for s in review], [None, None])

    def test_review_matches_the_model_and_both_seats_without_the_engine(self):
        with patch.object(duel, '_game', self.engine):
            saved = distill.record_pair(self.models, 83, 'offline')
        sha = distill.fingerprint(self.models["candidate"])
        review = distill.review_pair(saved, 83, sha)
        self.assertEqual([s["seat"] for s in review], [0, 1])
        self.assertEqual(review[1]["change"], dict(tick=0, reference=["hog-rider", 1, 14],
                                                  candidate=["hog-rider", 16, 14]))
        self.assertEqual(review[0]["candidate"]["hog-rider"], [0])
        self.assertEqual(review[0]["candidate"]["cannon"], [])
        with self.assertRaises(ValueError):
            distill.review_pair(saved, 83, 'f'*64)
        with self.assertRaises(ValueError):
            distill.review_pair(saved, 84, sha)
        seat = saved["candidate"]["verified"][1]
        for obj, key, wrong in [(seat["end"], "hp", [0]*6),
                                (seat["hog-rider"], "tick", 10),
                                (seat["hog-rider"]["after"], "raw", [76020, 76020]),
                                (saved["reference"], "winners", [0, 1]),
                                (saved["candidate"], "verified", [seat])]:
            with self.subTest(key=key), patch.dict(obj, {key:wrong}), self.assertRaises(ValueError):
                distill.review_pair(saved, 83, sha)

    def test_first_change_compares_the_same_tick_even_if_one_policy_waits(self):
        self.assertEqual(distill.first_change({870:["the-log", 3, 10]}, {930:["cannon", 6, 10]}),
                         dict(tick=870, reference=["the-log", 3, 10], candidate=None))

    def test_reserve_rg_games_keep_separate_ids_and_report_all_enemy_rg_taps(self):
        with patch.object(duel, '_game', self.engine):
            normal = distill.record_pair(self.models, 83, 'offline')
            reserve = distill.record_pair(self.models, 83, 'offline', reserve_rg=True)
        for role in normal:
            self.assertNotEqual(normal[role]['id'], reserve[role]['id'])
            self.assertIn('-reserve', reserve[role]['id'])
        sha = distill.fingerprint(self.models['candidate'])
        with self.assertRaises(ValueError):
            distill.review_pair(reserve, 83, sha)
        rows = distill.review_pair(reserve, 83, sha, reserve_rg=True)
        for row in rows:
            self.assertEqual(row['reference']['royal-giant'], [0])
            self.assertEqual(row['candidate']['royal-giant'], [0])
        with self.assertRaises(ValueError):
            duel.simulate(duel.NATIVE, "mirror", 83, 'offline', reserve_rg=True)

    def test_record_rejects_training_seeds_before_opening_settlement(self):
        from contextlib import nullcontext
        meta = dict(profile=duel.PROFILES[duel.NATIVE], version=distill.native_train.version(),
                    anchor=dict(first=81, deals=3))
        meta.update({k+'_sha256':distill.fingerprint(v) for k,v in self.models.items()})
        ck.write(self.folder/distill.ARCHIVE, meta, self.models)
        with self.assertRaisesRegex(ValueError, '重叠'):
            distill.record(self.folder, [85,83], session=nullcontext('offline'))
        self.assertFalse(list(self.folder.rglob('*.json')))

    def test_native_training_observations_alternate_seats_and_exclude_final_ticks(self):
        class TrainingGame(self.Game):
            history = ()

            @property
            def state(self):
                from hog_engine.native_battle import HOG
                players = [None, None]
                players[self.seat] = dict(elixirRaw=76020, nextCard=dict(cardId=HOG[4]),
                                          hand=[dict(cardId=HOG[i], cost=4) for i in range(4)])
                return dict(tick=self.tick, players=players, objects=[])

        def spawn(rule, seed, enemy, seat, channel, level):
            return TrainingGame(seat)

        with patch.object(duel, '_game', spawn):
            data, records = distill.native_anchors(self.models['reference'], 83, 1, 'offline')
        states, bias, target = data
        self.assertEqual(len(states), 2)
        self.assertTrue(np.array_equal(states[0], states[1]))
        self.assertTrue(np.all(bias[:, 25:] < -1e8))
        self.assertTrue(np.all(target[:, 25:] == 0))
        self.assertTrue(np.allclose(target.sum(axis=1), 1))
        self.assertEqual([g['states'] for g in records], [[1,1]])
        self.assertEqual(matches.read(records[0]['id'])['checksum'], records[0]['checksum'])

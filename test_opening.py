import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from hog_engine.defense import opening as pilot, waves as w


class OpeningSource(unittest.TestCase):
    def test_only_opponent_first_including_mirrored_and_spell_taps(self):
        enemy = (120, 0, 'play_card', 'hog-rider', 16500, 14500)
        own = (170, 1, 'play_card', 'cannon', 8500, 21500)
        self.assertEqual(pilot.opening_event(dict(actions=[enemy, own])), ('hog-rider', 1, 17))
        spell = (120, 0, 'play_card', 'zap', 3500, 25500)
        self.assertEqual(pilot.opening_event(dict(actions=[spell, own])), ('zap', 3, 6))
        self.assertIsNone(pilot.opening_event(dict(actions=[(90, *own[1:]), enemy])))
        self.assertIsNone(pilot.opening_event(dict(actions=[enemy, (120, *own[1:])])))
        self.assertIsNone(pilot.opening_event(dict(actions=[(90, *enemy[1:4], None, None), enemy, own])))

    def test_each_point_has_matched_hands_with_and_without_cannon(self):
        cells = [(1, 17), (16, 17)]
        cases = list(pilot.tasks(dict(cards={'hog-rider': dict(train=cells)})))
        self.assertEqual(len(cases), 24)
        train, held = set(), set()
        for x, y in cells:
            items = [t for t in cases if t[2:4] == (x, y)]
            self.assertEqual(len({tuple(sorted(t[4])) for t in items}), 12)
            train.update(tuple(sorted(t[4])) for t in items[:8])
            held.update(tuple(sorted(t[4])) for t in items[8:])
            for a, b in (items[8:10], items[10:12]):
                self.assertEqual(a[5], b[5])
                self.assertNotEqual(3 in a[4], 3 in b[4])
            self.assertNotEqual(items[8][5], items[10][5])
        self.assertFalse(train & held)

    def test_reference_prefers_three_elixir_cannon_to_more_expensive_zero_damage(self):
        group = pilot.sample_task((113, 'hog-rider', 1, 17, w.e.HANDS[0][:4], 10000))
        self.assertIn('reference', group)
        plan, pair = group['actions'][group['reference']]
        self.assertEqual(plan, ((21, 3, 8, 10),))
        self.assertEqual([a[0] for a in pair], [0, 0])

    def test_fit_reloads_only_unseen_hands_and_includes_wait_and_elixir(self):
        groups = [pilot.sample_task((1844000000+i, 'hog-rider', 1, 17, hand, 8100))
                  for i, hand in ((8, (0, 1, 2, 3)), (0, (4, 5, 6, 7)))]
        with TemporaryDirectory() as folder:
            meta, rows = pilot.fit_pilot(groups, Path(folder), epochs=2)
            net, saved = pilot.rank.load(Path(folder) / 'opening-pilot.npz')
        self.assertEqual([r['seed'] for r in rows], [1844000008])
        self.assertEqual((meta['train'], saved['held_out']), (1, 1))
        row, g = rows[0], groups[0]
        scores = pilot.rank.predict(net, pilot.rank.features(g['public'], [a[0] for a in g['actions']]))
        self.assertEqual(row['model_index'], int(scores.argmax()))
        self.assertEqual(row['best_index'], g['reference'])
        self.assertEqual(row['wait_loss'], [3549, 3549])
        self.assertEqual(row['model_overflow'], g['overflow_milli'][row['model_index']])


OUT = pilot.OUT


@unittest.skipUnless((OUT / 'opening-data.json').is_file(), '需要本机开局试训存档')
class OpeningPilot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = pilot.data.read(OUT / 'opening-manifest.json')
        cls.doc = pilot.data.read(OUT / 'opening-data.json')
        cls.groups = pilot.data.read(OUT / 'opening-groups.json.gz')

    def test_uses_only_frequent_mirrored_opponent_first_taps(self):
        self.assertEqual(self.manifest['source']['split'], 'train')
        self.assertEqual(self.manifest['source']['first'], 'opponent')
        self.assertEqual(len(self.manifest['cards']), 8)
        self.assertEqual(self.manifest['cards']['hog-rider']['train'], [[1, 17], [16, 17]])
        for info in self.manifest['cards'].values():
            self.assertTrue(1 <= len(info['pairs']) <= 3)
            self.assertTrue(all(p['count'] >= 4 for p in info['pairs']))
            self.assertEqual(len(info['train']), 2 * len(info['pairs']))
            self.assertTrue(all(0 <= x < 18 and 0 <= y < 32 for x, y in info['train']))

    def test_report_has_separate_held_out_group_indices(self):
        self.assertEqual(self.doc['groups'], 456)
        self.assertEqual(len(self.doc['rows']), 152)
        self.assertEqual(len(self.groups), self.doc['groups'])
        self.assertEqual({r['group_index'] for r in self.doc['rows']},
                         {i for i, g in enumerate(self.groups) if g['held']})
        trained = {frozenset(g['wave'][1][:4]) for g in self.groups if not g['held']}
        net, meta = pilot.rank.load(OUT / 'opening-pilot.npz')
        self.assertEqual(meta['train'], 304)
        self.assertEqual(pilot.data.sha(OUT / 'opening-pilot.npz'), self.doc['fit']['model_sha'])
        for row in self.doc['rows']:
            self.assertNotIn(frozenset(row['hand']), trained)
            group = self.groups[row['group_index']]
            scores = pilot.rank.predict(net, pilot.rank.features(
                pilot.data.public(group), [a[0] for a in group['actions']]))
            self.assertEqual(row['model_index'], int(scores.argmax()))
            self.assertEqual(row['best_index'], group['reference'])
            self.assertEqual(group['wave'][0], row['seed'])
            self.assertEqual(group['wave'][3][-1][1], row['enemy'])
            self.assertEqual(group['wave'][3][-1][3:], row['point'])

    def test_render_adapter_replays_both_seats_and_all_routes(self):
        from tools.hog_lab import opening
        row = next(r for r in self.doc['rows'] if r['seed'] == 1844050008)
        for variant, prefix in [('model','model'), ('reference','best'), ('wait','wait')]:
            for seat in (0, 1):
                result = opening.replay(None, dict(seed=row['seed'], variant=variant, seat=seat))
                self.assertGreater(len(result['frames']), 10)
                self.assertEqual(result['events'][0]['tap'], row['point'])
                self.assertEqual(result['frames'][0]['hand'], row['hand'])
                self.assertEqual(result['frames'][0]['draw'], row['next'])
                self.assertEqual(result['frames'][0]['mana'][0], row['mana'])
                self.assertEqual(result['record']['seat'], seat)
                self.assertEqual(result['tower_levels'], [16, 16])
                self.assertEqual(result['king_levels'], [16, 16])
                self.assertEqual(result['scores']['trained'][seat][0], row[prefix+'_loss'][seat])
                if variant == 'wait':
                    self.assertEqual(len(result['events']), 1)
                else:
                    self.assertEqual(result['opening']['overflow'], row[prefix+'_overflow'][seat])

    def test_rejects_fit_seed_or_invalid_replay_request(self):
        from tools.hog_lab import opening
        for request in [dict(seed=1844050000), dict(seed=1844050008, seat=True),
                        dict(seed=1844050008, variant='unknown')]:
            with self.assertRaises(ValueError):
                opening.replay(None, request)


if __name__ == '__main__':
    unittest.main()

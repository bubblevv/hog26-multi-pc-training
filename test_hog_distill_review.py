import unittest

from hog_engine.defense import bridge_pair as bridge, data, waves as w
from tools.hog_lab import distill_review as review, drills


class DistillReviewTests(unittest.TestCase):
    def test_fresh_deals_cover_unseen_four_card_sets_and_draws(self):
        seen = {frozenset(deck[:4]) for deck in bridge.DEALS}
        waves = list(review.fresh_waves(seen))
        self.assertEqual(len(waves), 13 * 4 * 2)
        self.assertEqual(len({wave.seed for wave in waves}), len(waves))
        choices = set()
        for wave in waves:
            hand = frozenset(wave.blue[:4])
            self.assertNotIn(hand, seen)
            self.assertTrue({2, 4} <= hand)
            self.assertEqual(sorted(wave.blue), list(range(8)))
            self.assertEqual(wave.mana, 10000)
            choices.add((hand, wave.blue[4], wave.red))
        self.assertEqual(len(choices), len(waves))

    def test_cooldown_and_damage_are_exact_to_one_tick(self):
        wave = w.Wave(2026134006, bridge.DEALS[2], 10000,
                      ((0, 'hog-rider', 'base', 1, 17),))
        cases = w.pair(wave, ())
        plan = bridge.route_plans(cases[0].public)[0]
        pair = [bridge.play(c, plan) for c in cases]
        row = dict(wave=wave, pair={'trained': pair}, plans={'trained': plan})
        run = drills.expand(row, None, 'trained', 0)
        self.assertIn(None, run['frames'][23]['hand'])
        self.assertNotIn(None, run['frames'][43]['hand'])
        trace = review.compact(run)
        self.assertEqual(trace['clear'], 167)
        self.assertFalse(any(i < 3 for t, i, v in trace['hits']))
        self.assertEqual([e['t'] for e in trace['events']], [0, 21, 22])
        delayed = tuple((t + 2, c, x, y) for t, c, x, y in plan)
        report = review.Review()
        row = report.add('delay', wave, cases, (plan, delayed), lag=2)
        self.assertEqual(row['sides'][1]['loss'], [507, 507])
        for index in row['sides'][1]['traces']:
            self.assertEqual(report.traces[index]['hits'][0], [156, 1, 507])

    @unittest.skipUnless((review.OUT / 'traces.json.gz').is_file(), 'requires exported replays')
    def test_every_seat_and_cost_match_render_data(self):
        doc = data.read(review.OUT / 'review.json')
        traces = data.read(review.OUT / 'traces.json.gz')
        self.assertEqual(review.summary(doc['rows'])['fresh']['n'], 104)
        self.assertEqual(len(doc['rows']), 145)
        for row in doc['rows']:
            for side in row['sides']:
                self.assertEqual(len(side['traces']), 2)
                for seat, index in enumerate(side['traces']):
                    run = traces[index]
                    self.assertEqual(run['frames'][0][0], row['mana'])
                    self.assertEqual(sum(e['cost'] for e in run['events'] if not e['side']),
                                     side['cost'])
                    self.assertEqual([e['t'] for e in run['events'][1:]],
                                     [m[0] for m in side['plan']])
                    for name, foe in [('loss', False), ('gain', True)]:
                        amount = sum(v for t, i, v in run['hits'] if (i >= 3) == foe)
                        self.assertEqual(amount, side[name][seat])


if __name__ == '__main__':
    unittest.main()

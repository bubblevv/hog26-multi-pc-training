"""Offline checks for the 2.6 teacher."""
from importlib.util import find_spec
import json
import unittest


def teacher_module():
    if not find_spec('teacher'):
        raise AssertionError('Missing teacher module')
    import teacher
    return teacher


def action(tick, own, card, x=3500, y=14500):
    return [tick, own, 'play_card', card, x, y]


def replay(tag, actions, part='train', side='team', hero='musketeer'):
    deck = ['cannon-ev1', 'skeletons-ev1', 'ice-spirit', 'the-log',
            'fireball', 'hog-rider', 'ice-golem', 'musketeer']
    deck[deck.index(hero)] += '-hero'
    return dict(tag=tag, side=side, actions=actions, deck=deck,
                tower='tower-princess', split=part, result=1)


class PriorTests(unittest.TestCase):
    def test_preplay_window_excludes_same_tick_and_abilities(self):
        t = teacher_module()
        steps = [action(1, 0, 'giant-ev1'), action(101, 0, 'bandit'),
                 action(101, 1, 'cannon-ev1'), [105, 1, 'activate_ability', None, None, None],
                 action(202, 1, 'hog-rider')]
        p = t.prior([dict(actions=steps, split='train')])
        self.assertEqual(p['order'][3], 'cannon')
        self.assertEqual(p['order'][0], 'hog-rider')
        self.assertEqual(set(p['responses']), {'giant'})
        self.assertEqual(set(p['previous']), {'cannon'})
        self.assertGreater(p['responses']['giant'][3], p['overall'][3])
        self.assertGreater(p['previous']['cannon'][0], p['overall'][0])
        for row in [p['overall'], *p['responses'].values(), *p['previous'].values()]:
            self.assertAlmostEqual(sum(row), 1)
            self.assertTrue(all(v>0 for v in row))

    def test_test_and_validation_never_fit(self):
        t = teacher_module()
        for part in ['validation','test']:
            with self.assertRaises(ValueError):
                t.prior([dict(actions=[action(1,1,'cannon')], split=part)])


class HistoricalTeacherTests(unittest.TestCase):
    def test_duplicate_mismatched_and_corrupt_views_rejected_before_fitting(self):
        t = teacher_module()
        good = replay('a', [action(1, 1, 'hog-rider')])
        bad = [good, replay('c', good['actions']), replay('l', good['actions'], 'test'),
               replay('b', [action(9, 1, 'cannon'), action(8, 0, 'giant')]),
               replay('b', [action(90, 1, 'giant')]), dict(good, tag='b', deck=['cannon']*8)]
        for row in bad:
            with self.subTest(row=row), self.assertRaises(ValueError):
                t.prior([good, row])

    def test_mirror_one_game_two_setups_abilities_excluded_from_card_times(self):
        t = teacher_module()
        a = replay('a', [action(11, 0, 'wizard'), action(80, 1, 'cannon'),
                         [90, 1, 'activate_ability', None, None, None],
                         action(100, 1, 'hog-rider'), action(400, 1, 'hog-rider')])
        b = replay('a', [action(220, 1, 'hog-rider')], side='opponent', hero='ice-golem')
        p = t.prior([a, b])
        self.assertEqual((p['games'], p['views'], p['plays'], p['ability_events']), (1, 2, 4, 1))
        self.assertEqual(len(p['by_setup']), 2)
        first = p['first_play_seconds']['hog-rider']
        self.assertEqual((first['n'], first['median']), (2, 8.0))
        self.assertAlmostEqual(sum(p['opening']), 1)
        self.assertGreater(p['opening'][3], p['opening'][2])
        ice = p['by_setup']['hog-rider/musketeer/ice-golem-hero/cannon-ev1/skeletons-ev1/ice-spirit/fireball/the-log']
        self.assertEqual((ice['views'], ice['ability_events']), (1, 0))
        self.assertEqual(ice['first_play_seconds']['hog-rider']['median'], 11.0)
        self.assertEqual(ice['previous'], {})

    def test_decisions_ignore_same_tick_future_ability_and_result(self):
        t = teacher_module()
        prefix = [action(11, 0, 'giant'), action(40, 1, 'ice-golem')]
        a = replay('a', prefix + [action(52, 1, 'hog-rider')])
        b = replay('b', prefix + [[41, 1, 'activate_ability', None, None, None],
                                  action(52, 0, 'bandit'), action(52, 1, 'cannon'),
                                  action(52, 1, 'skeletons'), action(61, 0, 'knight')])
        b['result'] = -1
        state = list(t.examples(a))[1][0]
        self.assertEqual(list(t.examples(b))[1:3], [(state, 'cannon'), (state, 'skeletons')])

    def test_fit_predict_and_score_with_rotation_baseline(self):
        t = teacher_module()
        rows = [replay(tag, [action(5, 0, 'giant'), action(12, 1, 'cannon')])
                for tag in ['a', 'b', 'd', 'e', 'f']]
        rows += [replay(tag, [action(5, 0, 'golem'), action(12, 1, 'hog-rider')])
                 for tag in ['g', 'h', 'i', 'j', 'k']]
        model, prior = t.fit(rows)
        model = json.loads(json.dumps(model))
        for row, target in [(rows[0], 3), (rows[-1], 0)]:
            state = next(t.examples(row))[0]
            scores = t.predict(model, state)
            self.assertAlmostEqual(sum(scores), 1)
            self.assertEqual(scores.index(max(scores)), target)
        valid = replay('c', [action(1, 1, 'hog-rider'), action(100, 1, 'cannon')], 'validation')
        result = t.evaluate(model, prior, [valid], 'validation')
        self.assertEqual(result['plays'], 2)
        self.assertEqual(result['scores']['frequency']['top1'], .5)
        self.assertEqual(result['scores']['rotation']['top1'], 1.)
        self.assertLess(t.predict(model, list(t.examples(valid))[1][0])[0], .01)
        with self.assertRaises(ValueError):
            t.evaluate(model, prior, [rows[0]], 'validation')
        with self.assertRaises(ValueError):
            t.fit(rows + [valid])

    def test_frozen_pair_and_paired_game_metrics(self):
        t = teacher_module()
        model, prior = t.fit([replay('a', [action(10, 1, 'cannon')])])
        side_a = replay('l', [action(1, 1, 'cannon')], 'test')
        side_b = replay('l', [action(1, 1, 'hog-rider')], 'test', 'opponent')
        views = [side_a, side_b]
        mirror = t.evaluate(model, prior, views, 'test')
        self.assertEqual((mirror['games'], mirror['views'], mirror['plays']), (1, 2, 2))
        self.assertIsNone(mirror['teacher_minus_rotation_game_top1']['normal_ci95'])
        views.append(replay('n', [action(1, 1, 'cannon')], 'test'))
        result = t.evaluate(model, prior, views, 'test')
        self.assertEqual(result['scores']['frequency']['game_top1'], .75)
        self.assertAlmostEqual(result['scores']['frequency']['top1'], 2/3)
        self.assertIsNotNone(result['teacher_minus_rotation_game_top1']['normal_ci95'])
        with self.assertRaises(ValueError):
            t.evaluate(model, dict(prior, views=99), views, 'test')
        with self.assertRaises(ValueError):
            t.evaluate(model, prior, views, 'train')

    def test_rotation_exactly_four_preceding_own_cards(self):
        t = teacher_module()
        steps = [action(i+1, 1, card) for i, card in enumerate(t.ORDER[:5])]
        steps += [action(6, 0, 'giant'), action(7, 1, 'hog-rider')]
        history, card = list(t.examples(replay('a', steps)))[-1]
        self.assertEqual(t.cycle(history), set(t.ORDER[1:5]))
        self.assertNotIn(card, t.cycle(history))

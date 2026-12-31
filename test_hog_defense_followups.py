"""Scenarios where the next reveal should change the options, not the past."""
import unittest

from hog_engine.defense import combos, data, policy, rank, search, waves as w


class Followups(unittest.TestCase):
    def test_visible_draw_swap_keeps_hands_held_out_and_all_other_conditions_fixed(self):
        from hog_engine.defense import hands, evaluate
        for variant in w.e.VARIANTS:
            test = evaluate.held_out(variant)
            held = {frozenset(a.blue[:4]) for a in test}
            pairs = hands.deals(variant)
            self.assertEqual(len(pairs), 2)
            self.assertEqual(len({a.seed for a,b in pairs}), 2)
            for a,b in pairs:
                self.assertEqual(a._replace(blue=b.blue), b)
                self.assertIn(frozenset(a.blue[:4]),held)
                self.assertIn(frozenset(b.blue[:4]),held)
                self.assertNotEqual(a.blue[4],b.blue[4])
                self.assertEqual(sorted(a.blue[:5]),sorted(b.blue[:5]))
                self.assertEqual(a.blue[5:],b.blue[5:])
                self.assertEqual(sum(u!=v for u,v in zip(a.blue,b.blue)),2)

    def test_unchanged_hidden_draw_cannot_justify_a_changed_response(self):
        from hog_engine.defense import hands
        a,b = hands.deals(('royal-giant','base'))[0]
        row = hands.compare(a,b,rank.new(42),3)
        self.assertEqual(row['original']['wave'],a)
        self.assertEqual(row['swapped']['wave'],b)
        for k in ('original','swapped'):
            line = row[k]
            self.assertEqual(len(line['pair']),2)
            hand = list(line['wave'].blue)
            for t,c,x,y in line['plan']:
                self.assertIn(c, hand[:4])
                hand[hand.index(c)] = hand.pop(4)
        with self.assertRaises(ValueError):
            hands.compare(a,b._replace(mana=b.mana-50),rank.new(42),3)

    def test_training_rejects_rewriting_previous_taps_or_using_a_different_opening(self):
        from hog_engine.defense import chains
        wave = combos.waves(36, 'train')[0]
        net = rank.new(19)
        rows = combos.labels(wave, net, 3, 4)
        counts = chains.verify(wave, rows, net, 3)
        self.assertEqual((counts['waves'], counts['decisions']), (1, 2))
        for j in (0, 1):
            p = rows[j]['public']
            # A legal tap from the same hand cannot replace one already committed.
            fake = ((21, 3, 8, 11),)
            self.assertNotEqual(p.played, fake)
            rows[j]['public'] = p._replace(played=fake)
            with self.assertRaisesRegex(ValueError, '已出'):
                chains.verify(wave, rows, net, 3)
            rows[j]['public'] = p
        with self.assertRaises(ValueError):
            chains.verify(wave, rows[:1], net, 3)
        changed = wave._replace(red=wave.red[:2]+((wave.red[2][0],'skeletons','base',14,17),))
        with self.assertRaises(ValueError):
            chains.verify(changed, rows, net, 3)

    def test_opening_control_stops_at_second_reveal_without_undoing_deployments(self):
        from hog_engine.defense import evaluate, audit
        wave = combos.waves(36, 'train')[0]
        net = rank.new(19)
        row = evaluate.compare(wave, net, rank.new(22), 3, False)
        self.assertIn('opening', row['plans'])
        expected = tuple(m for m in row['turns'][0]['plan'] if m[0] < 47)
        self.assertEqual(row['plans']['opening'], expected)
        self.assertEqual(row['plans']['trained'][:len(expected)], expected)
        self.assertEqual(row['plans']['control'][:len(expected)], expected)
        for seat in (0,1):
            self.assertEqual(row['pair']['opening'][seat][:9],
                             audit.replay(wave, expected, seat)[:9])

    def test_hogs_on_left_do_not_hide_recruits_still_on_right(self):
        wave = combos.waves(34, 'train')[5]
        prior = ((21, 3, 9, 10), (42, 1, 12, 9))
        cases = w.pair(wave, prior)
        p = cases[0].public
        right = ((136, 7, 14, 11),)
        left = ((136, 5, 3, 14), (157, 7, 14, 4), (178, 4, 3, 13))
        plans = policy.followups(p, search.options(p), ())
        self.assertIn(right, plans)
        self.assertIn(left, plans)
        self.assertEqual([r.loss for r in search.try_pair(cases, right)], [4738, 5328])
        self.assertLess(max(r.loss for r in search.try_pair(cases, right)),
                        max(r.loss for r in search.try_pair(cases, left)))
        self.assertIn(((136, 5, 3, 14), (157, 7, 14, 11)), plans)
        self.assertEqual(len(set(plans)), len(plans))
        for plan in plans:
            w.validate(p, plan)

    def test_reveal_keeps_unplayed_suffix_as_an_option_not_a_commitment(self):
        wave = combos.waves(10, 'train')[0]
        prior = ((21, 1, 5, 9),)
        p = w.Public(47, 47, (3, 5, 2, 4), 7, 4700, wave.red, prior, (), ())
        pending = ((59, 3, 8, 9), (99, 5, 3, 12))
        menu = search.options(p)
        plans = policy.followups(p, menu, pending)
        self.assertEqual(plans[0], ())
        self.assertIn(pending, plans)
        self.assertTrue(set(menu) <= set(plans))
        self.assertFalse(any(m[0] < 47 for plan in plans for m in plan))
        with self.assertRaises(w.Rejected):
            policy.followups(p, menu, prior + pending)
        with self.assertRaises(w.Rejected):
            policy.followups(p, menu, ((59, 6, 3, 15),))

    def test_third_card_does_not_change_either_earlier_decision(self):
        wave = combos.waves(36, 'train')[0]
        alt = wave._replace(red=wave.red[:2]+((wave.red[2][0], 'skeletons', 'base', 14, 17),))
        single, combo = rank.new(19), rank.new(22)
        a, b = [policy.decide(v, single, combo, 3) for v in (wave, alt)]
        self.assertEqual(a.turns[:2], b.turns[:2])
        self.assertEqual([m for m in a.plan if m[0] < a.turns[2]['tick']],
                         [m for m in b.plan if m[0] < b.turns[2]['tick']])

    def test_both_lanes_are_explored_in_teacher_labels(self):
        wave = combos.waves(10, 'train')[0]
        group, = combos.labels(wave, rank.new(19), 4, 28)
        p = data.public(group)
        original = set(search.options(p))
        played = [a for a, results in group['actions']]
        self.assertTrue(any(plan not in original for plan in played))
        for plan in played:
            w.validate(p, plan)

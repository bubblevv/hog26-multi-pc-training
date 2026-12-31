"""End-to-end checks for the two-stage Hog defence policy."""
import unittest

from hog_engine.defense import waves as w, policy, combos


class Position(unittest.TestCase):
    def test_drill_holdouts_do_not_snap_back_to_a_training_tile_on_either_side(self):
        from hog_engine.defense import positions
        for form in ('base','ev1'):
            variant = ('goblin-drill',form)
            train = w.singles(variant,'train')[:6]
            anchor, others = positions.grid(variant)[0]
            for seat in (0,1):
                locations = [w.Battle(wave,(),seat).actions[-1][-1][3:]
                             for wave in [*train,anchor,*others]]
                self.assertEqual(len(set(locations)),10,(form,seat,locations))

    def test_review_can_recover_a_missed_air_defence_without_changing_the_baseline(self):
        from hog_engine.defense import review
        wave = w.singles(('skeleton-barrel', 'ev1'), 'test')[5]
        # The two unequal damage totals below refer to this historical tap.
        wave = wave._replace(red=((0,'skeleton-barrel','ev1',12,19),))
        plan = ((39, 2, 12, 9), (81, 5, 12, 10))
        row = dict(wave=wave, plans={'trained': plan}, push=None,
                   pair={'trained': tuple(c.play(plan) for c in w.pair(wave, ()))})
        record = review.check(row)
        self.assertEqual(record['loss'], [2341, 2081])
        self.assertEqual(record['wider']['loss'], [0, 0])
        self.assertGreater(record['wider']['count'], 8)
        self.assertEqual(row['plans']['trained'], plan)

    def test_review_does_not_retroactively_change_earlier_taps(self):
        from hog_engine.defense import review
        wave = combos.waves(0, 'train')[0]
        # Deliberately poor first response held constant until the second reveal.
        plan = ((21, 2, 9, 13),)
        row = dict(wave=wave, plans={'trained': plan}, push=None,
                   pair={'trained': tuple(c.play(()) for c in w.pair(wave, plan))})
        record = review.check(row)
        self.assertEqual(record['wider']['plan'][:1], plan)

    def test_counterfactuals_keep_seed_opening_and_mana_at_all_four_test_positions(self):
        from hog_engine.defense import positions
        for variant in (('mirror', 'ev1'), ('clone', 'base'), ('royal-giant', 'base')):
            rows = positions.grid(variant)
            self.assertEqual(len(rows), 2)
            for anchor, others in rows:
                self.assertEqual(len(others), 3)
                self.assertEqual({x[:3] for x in (anchor, *others)}, {anchor[:3]})
                seen = {x.red[-1][3:] for x in (anchor, *others)}
                self.assertEqual(seen, set(w.cells(variant[0])[6:]))
                for x in others:
                    self.assertEqual(x.red[0][3], x.red[-1][3])

    def test_fixed_plan_is_never_reselected_after_relocation(self):
        from hog_engine.defense import positions, rank
        net = rank.new(34)
        request = positions.grid(('royal-giant', 'base'))[0]
        rows = positions.compare(*request, net, 3)
        self.assertEqual(len(rows), 3)
        self.assertEqual(len({r['fixed'] for r in rows}), 1)
        self.assertEqual(len(rows[0]['pair']['adapt']), 2)
        self.assertTrue(all(r['wave'].red != request[0].red for r in rows))
        self.assertEqual(len({r['wave'].seed for r in rows}), 1)


class Practice(unittest.TestCase):
    def test_cheaper_counterattack_option_never_trades_tower_safety_for_output(self):
        from hog_engine.defense import transition, search
        wave = w.Wave(2026125101, w.e.HANDS[0], 9300,
                                      ((0, 'royal-giant', 'base', 3, 17),))
        cases = w.pair(wave, ())
        home = ((21, 1, 5, 9), (42, 3, 8, 10), (63, 4, 3, 13))
        cheaper = ((21, 1, 8, 7), (51, 3, 8, 9))
        leak = ((21, 1, 5, 11), (63, 4, 3, 9))
        rows = [(p, search.try_pair(cases, p)) for p in (home, cheaper, leak)]
        option = transition.choose(cases, rows, rows[0][1])
        self.assertEqual(option['plan'], cheaper)
        self.assertEqual(option['push']['delta'], [5712, 5712])
        self.assertIsNone(transition.choose(cases, rows[2:], rows[0][1]))
        challenge = transition.challenge(wave, option['plan'], option['push'])
        self.assertEqual(challenge['reply'], (229, 'archers', 5, 22))
        self.assertEqual(challenge['hold'], [(0, 694)]*2)
        self.assertEqual(challenge['hog'], [(0, 2055)]*2)
        from hog_engine.defense import practice
        text = practice.describe(dict(wave=wave, plan=home, pair=rows[0][1], push=None,
                                      alternative=dict(option, challenge=challenge),
                                      phases=[dict(tick=21, hand=wave.blue[:4], mana=9675,
                                                   options=3, played=home)]))
        self.assertIn('弓箭手', text)
        self.assertIn('2055', text)
        self.assertIn('694', text)

    def test_manual_deal_and_script_are_interpreted_from_hog_perspective(self):
        from hog_engine.defense import practice
        wave = practice.scenario('加农炮,火枪手,戈仑冰人,骷髅兵,冰雪精灵,野猪骑士,火球,复仇滚木',
                                 ['0:皇家巨人:ev1:3:17', '45:bats:14:17'], 7607, 120)
        self.assertEqual(wave.blue, w.e.HANDS[0])
        self.assertEqual(wave.red, ((0, 'royal-giant', 'ev1', 3, 17), (45, 'bats', 'base', 14, 17)))
        for bad in [['0:balloon:20:18'], ['0:balloon:base:4:19','1:freeze:4:8'],
                    ['0:balloon:invalid:5:19'], ['0:mirror:5:7']]:
            with self.assertRaises(ValueError):
                practice.scenario('3,1,2,4,5,0,6,7', bad, 9000, 120)
        with self.assertRaises(ValueError):
            practice.scenario('3,1,2,4,5,0,6,3', ['0:balloon:5:19'], 9000, 120)

    def test_advice_only_shows_committed_taps_and_replays_their_effect(self):
        from hog_engine.defense import practice, rank, audit
        first = w.Wave(113, w.e.HANDS[0], 7607, ((0, 'royal-giant', 'base', 3, 17),))
        wave = first._replace(red=first.red + ((45, 'bats', 'base', 3, 17),))
        net = rank.new(34)
        advice = practice.solve(wave, net, net, 5)
        pre = practice.solve(first, net, None, 5)
        self.assertEqual(advice['phases'][0]['played'], tuple(m for m in pre['plan'] if m[0] < 66))
        self.assertEqual(advice['plan'], sum((p['played'] for p in advice['phases']), ()))
        for seat, outcome in enumerate(advice['pair']):
            self.assertEqual(outcome, audit.replay(wave, advice['plan'], seat))
        self.assertIn('皇家巨人', practice.describe(advice))
        self.assertIn('蝙蝠', practice.describe(advice))
        self.assertIn('塔损', practice.describe(advice))
        with self.assertRaises(ValueError):
            practice.solve(wave, net, None, 5)


class Replay(unittest.TestCase):
    def test_vines_continue_to_damage_the_tower_after_the_spell_disappears(self):
        from hog_engine.defense import audit
        wave = w.singles(('vines', 'base'), 'train')[0]
        for seat, case in enumerate(w.pair(wave, ())):
            case.b.load(case.snapshot)
            case.b.step([], 31-case.now)
            self.assertTrue(w.pending_damage(case.state(), seat))
            for result in (case.play(()), audit.replay(wave, (), seat)):
                self.assertEqual((result.clear, result.loss, result.mana), (59, 114, 6453))

    def test_fireworks_and_poison_must_finish_ticking_on_a_tower(self):
        from hog_engine.defense import audit
        for variant, final_hit, damage in [(('firecracker', 'ev1'), 181, 558),
                                          (('poison', 'base'), 166, 256)]:
            wave = w.singles(variant, 'test')[0]
            for seat, case in enumerate(w.pair(wave, ())):
                case.b.load(case.snapshot)
                case.b.step([], final_hit - case.now - 1)
                self.assertTrue(w.threats(case.state(), case.foe))
                for result in [case.play(()), audit.replay(wave, (), seat)]:
                    self.assertGreaterEqual(result.clear, final_hit)
                    self.assertEqual(result.loss, damage)
        frozen = w.Battle(w.singles(('freeze', 'base'), 'test')[0], (), 0)
        self.assertFalse(w.threats(frozen.initial, 1))

    def test_search_and_independent_replay_measure_the_same_instant(self):
        from hog_engine.defense import audit
        wave = w.singles(('royal-giant', 'base'), 'train')[0]
        plan = ((27, 4, 3, 13), (48, 1, 5, 9), (69, 3, 8, 10))
        for seat, case in enumerate(w.pair(wave, ())):
            self.assertEqual(case.play(plan)[:9], audit.replay(wave, plan, seat)[:9])

    def test_audit_shards_resume_only_for_an_identical_evaluation(self):
        import tempfile
        from pathlib import Path
        from hog_engine.defense import audit, data, evaluate, rank
        wave = w.singles(('fireball','base'), 'train')[0]
        row = evaluate.compare(wave, rank.new(1), None, 2, True)
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder)/'in.json.gz'
            dest = Path(folder)/'out.json.gz'
            data.write(src, dict(id='test', rows=[row]))
            task = ('audit', dest, 'test', src, [wave])
            result = audit.shard(task)
            self.assertEqual(result['pairs'], 1)
            self.assertEqual(result['seats'], 10)
            self.assertEqual(result, audit.shard(task))
            self.assertEqual(list(evaluate.results([task]))[0]['pair']['trained'][0].loss, 253)
            data.write(src, dict(id='test', rows=[]))
            with self.assertRaises(ValueError):
                audit.shard(task)

    def test_clear_on_first_tick_without_threats_and_no_credit_to_cannon(self):
        from hog_engine.defense import audit
        wave = w.Wave(1841014600, (0, 3, 4, 6, 1, 2, 7, 5), 7607,
                      ((0, 'royal-giant', 'base', 3, 17),))
        plan = ((27, 4, 3, 13), (48, 1, 5, 9), (69, 3, 8, 10))
        r = audit.replay(wave, plan, 0)
        self.assertEqual((r.clear, r.hp, r.healthy), (165, 1543, 4))
        self.assertEqual((r.loss, r.gain, r.counter, r.cost), (0, 1735, 1735, 8))
        self.assertEqual(sorted(d[0] for d in r.defenders), [1, 4, 4, 4])
        with self.assertRaises(ValueError):
            audit.replay(wave, ((20, 4, 3, 13),), 0)
        with self.assertRaises(ValueError):
            audit.replay(wave, ((27, 4, 3, 13), (45, 1, 5, 9)), 0)

    def test_replay_checks_both_sides_of_the_actual_reinforcement(self):
        from hog_engine.defense import audit
        wave = w.Wave(2026125101, w.e.HANDS[0], 9300, ((0, 'royal-giant', 'base', 3, 17),))
        plan = ((21, 1, 5, 9), (42, 3, 8, 9))
        push = policy.reinforce(w.pair(wave, ()), plan)
        for seat in (0, 1):
            r = audit.replay(wave, plan, seat, push)
            self.assertEqual(r.hp, 1153)
            self.assertEqual(r.loss, 0)
            broken = dict(push, delta=[0, 0])
            with self.assertRaises(ValueError):
                audit.replay(wave, plan, seat, broken)

    def test_replay_uses_all_three_reveals_and_detects_wrong_totals(self):
        from hog_engine.defense import audit, evaluate, rank
        wave = combos.waves(36, 'train')[9]
        net = rank.new(63)
        record = evaluate.compare(wave, net, net, 4, False)
        result = audit.validate(record)
        self.assertEqual(result['pair']['trained'][0].loss, record['pair']['trained'][0].loss)
        self.assertEqual(len(result['pair']['warmup']), 2)
        r, s = record['pair']['trained']
        record['pair']['trained'] = (r._replace(loss=r.loss + 1), s)
        with self.assertRaises(ValueError):
            audit.validate(record)

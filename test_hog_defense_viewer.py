"""The local viewer must reproduce the defence and both branches of a counterpush."""
import unittest

from hog_engine.defense import waves as w, data, policy, transition


class TrainingReplay(unittest.TestCase):
    def test_held_out_detail_keeps_the_original_seats_and_the_wider_plan_separate(self):
        from tools.hog_lab import card_report
        a,b = self.row['pair']['trained']
        pair = (a._replace(loss=85), b._replace(loss=130))
        row = dict(self.row, pair={'trained':pair}, plans={'trained':()})
        wide = dict(plan=self.row['plans']['trained'],pair=[list(a),list(b)],count=36,loss=[0,0])
        review = dict(seed=self.wave.seed,loss=[85,130],wider=wide)
        result = card_report.held_game(row,review)
        self.assertEqual(result['seed'],2026125101)
        self.assertEqual(result['loss'],[85,130])
        self.assertEqual(result['defence'],['留费，不出牌'])
        self.assertEqual(result['seat'],1)
        self.assertEqual(result['wider']['loss'],[0,0])
        self.assertEqual(result['wider']['defence'],['1.05 秒 火枪手 (8, 7)','2.55 秒 加农炮 (8, 9)'])
        self.assertEqual(result['wider']['counter'],[1735,1735])
        self.assertTrue(result['improved'])
        self.assertEqual(result['attack'],['0.00 秒 皇家巨人 (3, 17)'])
        self.assertEqual(result['hand'],['加农炮','火枪手','戈仑冰人','骷髅兵'])
        with self.assertRaises(ValueError):
            card_report.held_game(row,dict(review,seed=33))
        with self.assertRaises(ValueError):
            card_report.held_game(row,dict(review,loss=[130,85]))
        with self.assertRaises(ValueError):
            card_report.held_game(row,dict(review,wider=dict(wide,loss=[23,0])))

    def test_held_out_detail_compares_total_loss_on_a_tie_and_handles_unaudited_expansion(self):
        from tools.hog_lab import card_report
        a,b = self.row['pair']['trained']
        pair = (a._replace(loss=120), b._replace(loss=120))
        row = dict(self.row,pair={'trained':pair})
        wide = dict(plan=(),pair=(pair[0],b),count=20,loss=[120,0])
        review = dict(seed=self.wave.seed,loss=[120,120],wider=wide)
        self.assertTrue(card_report.held_game(row,review)['improved'])
        same = dict(wide,loss=[120,120],pair=pair)
        self.assertFalse(card_report.held_game(row,dict(review,wider=same))['improved'])
        self.assertIsNone(card_report.held_game(row,None)['wider'])
        self.assertFalse(card_report.held_game(self.row,None)['improved'])

    def test_card_report_counts_only_held_out_deals_and_links_worst_deal(self):
        from tools.hog_lab import card_report
        variant = ('royal-giant','base')
        samples = [dict(stage=1,wave=v,loss=0,complete=i<6)
                   for i,v in enumerate(w.singles(variant,'test'))]
        samples[-1]['loss'] = 311
        demo = dict(samples[0],stage=5)
        result = card_report.held_stats([demo,*samples], [variant])[variant]
        self.assertEqual(result['zero'],9)
        self.assertEqual(result['complete'],6)
        self.assertEqual(result['worst'],1841014669)
        with self.assertRaises(ValueError):
            card_report.held_stats([*samples[:-1],samples[0]], [variant])
        with self.assertRaises(ValueError):
            card_report.held_stats([*samples[:-1],demo], [variant])

    def test_card_report_rejects_the_old_drill_tap_which_overlaps_a_training_tile(self):
        from tools.hog_lab import card_report
        for variant in (('goblin-drill','base'), ('goblin-drill','ev1')):
            rows = [dict(stage=1,wave=v,loss=32,complete=False) for v in w.singles(variant,'test')]
            valid = rows[0]['wave']
            rows[0]['wave'] = valid._replace(red=((*valid.red[-1][:3],13,7),))
            with self.assertRaises(ValueError):
                card_report.held_stats(rows,[variant])
            rows[0]['wave'] = valid
            self.assertEqual(card_report.held_stats(rows,[variant])[variant]['zero'],0)

    @unittest.skipUnless((w.OUT/'stage-1-verified.json').is_file(), 'requires local 1229 archive')
    def test_archived_viewer_keeps_original_replay_and_frozen_weights(self):
        from tools.hog_lab import drills
        from hog_engine.defense import practice
        saved = drills.library()
        self.assertEqual(len(saved),2480)
        self.assertEqual(tuple(saved[1841006060][1]['wave'][3][-1][3:]), (5,19))
        self.assertEqual(len(drills.relocations()[1841006060]),3)
        self.assertIn(1841006058, drills.demonstrations())
        self.assertTrue(all(practice.load(w.OUT, True)))

    def test_card_report_links_first_damaged_seat_and_keeps_invalid_delays_distinct(self):
        from tools.hog_lab import card_report
        a,b = self.row['pair']['trained']
        pair = (a._replace(loss=300),b._replace(loss=100))
        self.assertEqual(card_report.delay_seat(pair, [None,[300,100],[300,150]]),1)
        self.assertIsNone(card_report.delay_seat(pair,[None,[300,100]]))

    def test_portable_card_list_keeps_deal_and_seat_differences(self):
        from tools.hog_lab import card_report
        a,b = self.row['pair']['trained']
        sample = dict(wave=self.wave,plan=self.row['plans']['trained'],demo='train',
                      delay=None, complete=False, robust=False, revised=False)
        entry = card_report.entry(sample,(a,b._replace(loss=311,hp=502,counter=694)))
        self.assertEqual(entry['defence'],['1.05 秒 火枪手 (8, 7)','2.55 秒 加农炮 (8, 9)'])
        self.assertEqual(entry['loss'],[0,311])
        self.assertEqual(entry['hp'],[1153,502])
        self.assertEqual(entry['counter'],[1735,694])
        self.assertEqual(entry['title'],'皇家巨人')
        self.assertEqual(entry['url'],'http://127.0.0.1:8767/defense.html?best=all&seed=2026125101')
        sample.update(demo=None,plan=())
        wait = card_report.entry(sample,tuple(c.play(()) for c in w.pair(self.wave,())))
        self.assertEqual(wait['defence'],['留费，不出牌'])
        self.assertIn('?best=1&seed=',wait['url'])

    def test_cost_tradeoff_keeps_previous_example_on_its_own_route(self):
        from tools.hog_lab import drills
        old = dict(row=self.row)
        row = dict(self.row,plans={'trained':()},pair={'trained':tuple(c.play(()) for c in w.pair(self.wave,()))})
        shown = drills.with_previous(dict(row=row), old)
        result = drills.expand(shown['row'],None,'previous',1)
        self.assertEqual(result['scores']['previous'][1],[0,1735,7])
        self.assertEqual(result['turns'],[])
        self.assertNotIn('previous', row['pair'])
        self.assertNotIn('previous', drills.with_previous(old,old)['row']['plans'])

    def test_delay_replays_the_same_taps_on_both_seats_without_rewriting_the_example(self):
        from tools.hog_lab import drills
        from hog_engine.defense import refine_examples
        from unittest.mock import patch
        plan = self.row['plans']['trained']
        late = refine_examples.delays(w.pair(self.wave, ()), plan)
        item = dict(row=self.row, detail=dict(self.review, delays=late))
        with patch.object(drills,'demonstrations',return_value={self.wave.seed:item}):
            request = dict(seed=self.wave.seed, demo=True, method='late', delay=5)
            for seat in (0,1):
                result = drills.play(None, dict(request,seat=seat))
                self.assertEqual([m['t'] for m in result['events']],[0,26,56])
                self.assertEqual([s[0] for s in result['scores']['late']],late[4])
                self.assertEqual(result['delays'],late)
                self.assertEqual(result['turns'],[])
            for delay in (0,11,True,1.5,None):
                with self.assertRaises(ValueError):
                    drills.play(None,dict(request,delay=delay))
            late[4] = [1,2]
            with self.assertRaises(ValueError):
                drills.play(None,request)
        self.assertEqual(self.row['plans'],{'trained':plan})

    def test_showcase_delay_summary_uses_each_seats_own_loss_and_skips_incomplete_tests(self):
        from tools.hog_lab import drills
        a,b = self.row['pair']['trained']
        pair = (a._replace(loss=300), b._replace(loss=100))
        self.assertIsNone(drills.delay_summary(pair, None))
        self.assertIsNone(drills.delay_summary(pair, {'delays': []}))
        later = [[300,100]] * 10
        self.assertEqual(drills.delay_summary(pair, {'delays': later}),
                         dict(first=None, worst=300, failed=0, invalid=0))
        later[2] = [100,150]
        later[5] = None
        later[9] = [410,100]
        self.assertEqual(drills.delay_summary(pair, {'delays': later}),
                         dict(first=3, worst=410, failed=2, invalid=1))

    def test_showcase_includes_the_cheaper_model_line_on_the_selected_hand(self):
        from hog_engine.defense import refine_examples
        wave = w.singles(('bomber', 'ev1'), 'train')[5]
        before = ((21,1,9,7), (56,2,10,12), (91,4,12,11))
        standard = ((21,1,9,7), (51,2,10,12))
        cases = w.pair(wave, ())
        plan, pair, count = refine_examples.best_on_hand(cases, before, standard)
        self.assertGreater(count, 8)
        self.assertEqual([r.loss for r in pair], [0,0])
        self.assertTrue(all(r.cost <= 6 and r.hp >= 2438 and r.counter >= 2910 for r in pair))
        self.assertEqual(tuple(c.play(plan) for c in cases), pair)

    def test_showcase_rejects_impossible_baselines_and_distinguishes_wait_from_a_delay(self):
        from hog_engine.defense import refine_examples
        cases = w.pair(self.wave, ())
        with self.assertRaises(ValueError):
            refine_examples.best_on_hand(cases, ((0,1,9,7),), ())
        self.assertEqual(refine_examples.delays(cases, ()), [])
        plan = self.row['plans']['trained']
        late = refine_examples.delays(cases, plan)
        self.assertEqual(len(late),10)
        for i, expected in enumerate(late,1):
            shifted = tuple((t+i,c,x,y) for t,c,x,y in plan)
            self.assertEqual(expected,[c.play(shifted).loss for c in cases])

    def test_training_example_checks_both_seats_and_keeps_the_standard_decision_separate(self):
        from hog_engine.defense import examples, rank
        net = rank.new(8)
        choice = examples.recipe(self.wave, self.row['plans']['trained'],
                                 self.row['pair']['trained'], 'train', 24, net)
        row,detail = choice['row'],choice['detail']
        self.assertEqual(row['plans']['trained'],self.row['plans']['trained'])
        self.assertEqual(row['pair']['trained'][1].hp,1153)
        self.assertIn('standard',row['pair'])
        self.assertEqual(detail['reply']['hog'][1][1],2055)
        bad = list(self.row['pair']['trained'])
        bad[1] = bad[1]._replace(healthy=0)
        with self.assertRaises(ValueError):
            examples.recipe(self.wave, self.row['plans']['trained'], bad, 'train', 24, net)

    def test_best_single_examples_are_by_form_and_use_the_worse_seat_before_counter_damage(self):
        from tools.hog_lab import drills
        def row(seed,form,a,b):
            wave = self.wave._replace(seed=seed,red=((0,'royal-giant',form,3,17),))
            return 1,dict(wave=wave,pair=dict(trained=(a,b),wait=(a,b))),None,8
        a,b = self.row['pair']['trained']
        bad = b._replace(loss=1,counter=5000)
        quiet = b._replace(counter=0,hp=0,healthy=0)
        choices = {11:row(11,'base',a,bad),12:row(12,'base',a,quiet),13:row(13,'base',a,b),
                   14:row(14,'ev1',quiet,quiet),15:(2,{},None,8)}
        self.assertEqual(drills.best_singles(choices), {13,14})

    def test_placement_comparison_only_changes_the_attack_and_our_response(self):
        from tools.hog_lab import drills
        from hog_engine.defense import audit
        seed = 1841014660
        anchor = w.Wave(seed,(5,1,3,6,2,7,0,4),7607,((0,'royal-giant','base',5,19),))
        wave = anchor._replace(red=((0,'royal-giant','base',11,22),))
        fixed = ((21,1,5,9),(42,3,8,10))
        adapt = ((21,1,9,7),(51,3,9,9))
        original = dict(wave=anchor,plans=dict(trained=fixed))
        pair = {name:tuple(audit.replay(wave, moves, seat, isolated=True) for seat in (0,1))
                for name, moves in [('fixed', fixed),('adapt', adapt)]}
        moved = dict(anchor=anchor.red,wave=wave,fixed=fixed,adapt=adapt,pair=pair)
        self.assertTrue(hasattr(drills,'relocate'), '转移敌牌落点时必须核对起手与原出牌')
        row = drills.relocate(original, moved)
        for seat in (0,1):
            ready = drills.expand(row, None, 'adapt', seat)
            copy = drills.expand(row, None, 'fixed', seat)
            self.assertEqual(ready['wave'], wave)
            self.assertEqual(copy['wave'], wave)
            self.assertEqual(ready['scores']['adapt'][seat], [0,1735,7])
            self.assertEqual(copy['scores']['fixed'][seat][0], 3920)
            self.assertEqual(ready['defence'][seat].hp, 1153)
        for bad in [dict(fixed=adapt),dict(wave=wave._replace(mana=9300)),
                    dict(anchor=wave.red),dict(wave=wave._replace(seed=12)),
                    dict(wave=wave._replace(red=((0,'giant','base',11,22),)))]:
            with self.assertRaises(ValueError):
                drills.relocate(original,dict(moved,**bad))

    def test_reveal_notes_exclude_pending_steps_replaced_by_the_next_decision(self):
        from tools.hog_lab import drills
        from hog_engine.defense import combos, rank, evaluate
        wave = combos.waves(36,'train')[0]
        row = evaluate.compare(wave, rank.new(19), rank.new(22), 3, False)
        match = drills.expand(row, None, 'trained', 1)
        # The 11th elixir is not available until tick 59 of the attack.
        self.assertEqual([step['tick'] for step in match.get('turns',[])], [21,47,80])
        played = [m for step in match['turns'] for m in step['played']]
        self.assertEqual(tuple(played),row['plans']['trained'])
        for step in match['turns']:
            f = match['frames'][step['tick']]
            self.assertEqual(tuple(f['hand']), tuple(step['hand']))
            self.assertEqual(f['mana'][0],step['mana'])
        self.assertEqual(drills.expand(row, None, 'control', 0)['turns'], [])

    def test_filters_require_both_seats_to_keep_health_and_gain_after_the_interception(self):
        from tools.hog_lab import drills
        match = drills.expand(self.row, self.review, 'blockhog', 0)
        self.assertIn('targets', match)
        self.assertTrue(match['targets']['complete'])
        self.assertTrue(match['targets']['robust'])
        self.assertEqual(match['targets']['extra'], [1361, 1361])
        a,b = self.row['pair']['trained']
        for change in [dict(healthy=0), dict(counter=0), dict(loss=1)]:
            row = dict(self.row, pair=dict(trained=(a,b._replace(**change))))
            self.assertFalse(drills.targets(row, None)['complete'])
        reply = self.review['reply']
        unsafe = dict(reply, hog=[reply['hog'][0], (1, 2055)], safe=False)
        self.assertFalse(drills.targets(self.row, dict(reply=unsafe))['robust'])
        self.assertIsNone(drills.targets(self.row, None)['extra'])

    @classmethod
    def setUpClass(cls):
        cls.wave = w.Wave(2026125101, w.e.HANDS[0], 9300, ((0,'royal-giant','base',3,17),))
        cases = w.pair(cls.wave, ())
        plan = ((21,1,8,7), (51,3,8,9))
        result = tuple(c.play(plan) for c in cases)
        push = policy.reinforce(cases, plan, result)
        cls.row = dict(wave=cls.wave, plans={'trained':plan}, pair={'trained':result}, push=push)
        cls.review = dict(reply=transition.challenge(cls.wave, plan, push), wider=None)

    def test_at_clear_only_the_musketeer_remains_available_for_the_push(self):
        from tools.hog_lab import drills
        for seat in (0, 1):
            match = drills.expand(self.row, self.review, 'trained', seat)
            for name in ('king_levels','tower_levels','unit_levels'):
                self.assertEqual(match[name],[16,16])
            self.assertEqual({u[15] for f in match['frames'] for u in f['units']},{16})
            self.assertEqual(match['frames'][0]['hand'], [3,1,2,4])
            self.assertEqual(match['frames'][200]['mana'][0], 5871)
            self.assertEqual(match['scores']['trained'][seat], [0,1735,7])
            self.assertEqual(match['defence'][seat].clear, 200)
            self.assertEqual(match['defence'][seat].hp, 1153)
            self.assertEqual([e['t'] for e in match['events']], [0,21,51])
            self.assertEqual([e['tap'] for e in match['events']], [[3,17],[8,7],[8,9]])

    def test_hog_interception_is_the_same_action_in_hold_and_attack_branches(self):
        from tools.hog_lab import drills
        for seat in (0,1):
            hold = drills.expand(self.row, self.review, 'block', seat)
            hog = drills.expand(self.row, self.review, 'blockhog', seat)
            self.assertEqual(hold['events'][-1], hog['events'][-1])
            self.assertEqual((hog['events'][-1]['t'],hog['events'][-1]['key']), (229,'archers'))
            self.assertEqual(hog['events'][-2]['t'],208)
            self.assertEqual(hold['frames'][:209],hog['frames'][:209])
            self.assertEqual([sum(h[2] for h in a['hits'] if h[1]>=3) for a in [hold,hog]], [694,2055])
            self.assertEqual(hog['scores']['hog'][seat],[0,7447,11])
            self.assertEqual(hog['scores']['blockhog'][seat],[0,2055,11])

    def test_rejects_unverified_or_nonexistent_routes(self):
        from tools.hog_lab import drills
        old = self.row['pair']['trained'][0]
        corrupted = dict(self.row, pair=dict(trained=(old._replace(loss=1),old)))
        with self.assertRaises(ValueError):
            drills.expand(corrupted, None, 'trained', 0)
        with self.assertRaises(ValueError):
            drills.expand(self.row, None, 'blockhog', 0)
        for bad in (2,-1,True):
            with self.assertRaises(ValueError):
                drills.expand(self.row, None, 'trained', bad)

    def test_poison_last_pulse_is_visible_even_when_spell_vanishes(self):
        from tools.hog_lab import drills
        wave = w.singles(('poison','base'), 'test')[0]
        pair = tuple(case.play(()) for case in w.pair(wave, ()))
        row = dict(wave=wave, plans={'trained':()},pair={'trained':pair},push=None)
        match = drills.expand(row, None, 'trained', 1)
        self.assertEqual(match['hits'][-1][::2],[166,32])
        self.assertEqual(sum(h[2] for h in match['hits']),256)
        self.assertNotIn('hog',match['scores'])

    def test_no_training_rows_are_published_before_the_stage_audit(self):
        from tools.hog_lab import drills
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            data.write(out/'stage-1-results.json', dict(stage=1))
            self.assertEqual(drills.library(out), {})

    def test_change_hand_and_cell_but_keep_the_attack_order_and_seed(self):
        from tools.hog_lab import drills
        change = dict(blue=[4,5,1,2,3,7,6,0], mana=6200, cells=[[14,19]])
        updated = drills.edit(self.wave, change)
        self.assertEqual(updated.seed, 2026125101)
        self.assertEqual(updated.blue[:4], (4,5,1,2))
        self.assertEqual(updated.red, ((0,'royal-giant','base',14,19),))
        self.assertEqual(updated.mana, 6200)
        for bad in [dict(blue=[0]*8), dict(mana=True), dict(cells=[[1,32]]),
                    dict(cells=[[1,6],[2,8]]), dict(seed=3)]:
            with self.assertRaises(ValueError):
                drills.edit(self.wave, dict(change, **bad))

    def test_same_hand_replay_uses_the_saved_seat_specific_warmup_plan(self):
        from tools.hog_lab import drills
        moves = [(),self.row['plans']['trained']]
        pair = [c.play(m) for c,m in zip(w.pair(self.wave,()),moves)]
        row = dict(self.row, plans=dict(self.row['plans'],warmup=moves),
                   pair=dict(self.row['pair'],warmup=pair))
        self.assertEqual(len(drills.expand(row,None,'warmup',0)['events']),1)
        self.assertEqual(len(drills.expand(row,None,'warmup',1)['events']),3)

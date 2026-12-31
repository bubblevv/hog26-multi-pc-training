"""Paired evaluation of Hog 2.6 defence and its surviving counterpush."""
import unittest

from hog_engine.defense import waves as w
from hog_engine.defense import search
from hog_engine.defense import data
from hog_engine.defense import rank
from hog_engine.defense import fit
from hog_engine.defense import policy
from hog_engine.defense import combos
from hog_engine.defense import evaluate
import numpy as np
from tools.hog_lab import engine as e


class Waves(unittest.TestCase):
    def test_frozen_model_uses_the_real_visible_hand_and_shares_first_wave(self):
        wave=w.Wave(937,e.HANDS[0],7607,((0,'royal-giant','base',3,17),))
        pairs=evaluate.frozen(wave,True)
        self.assertEqual(len(pairs),2)
        for case,(moves,result) in zip(w.pair(wave,()),pairs):
            w.validate(case.public,moves)
            self.assertEqual(result,case.play(moves))

    def test_auditing_counts_one_opening_once_and_compares_tower_loss_first(self):
        r=w.Outcome(0,0,0,0,0,0,0,0,100,120,())
        a=r._replace(healthy=1,hp=800,cost=4,counter=1030,gain=1030)
        b=r._replace(loss=106)
        rows=[dict(base=(r,r),new=(a,a)),dict(base=(b,b),new=(r,b))]
        metrics=evaluate.metrics(rows,'new','base')
        self.assertEqual(metrics['n'],2)
        self.assertEqual(metrics['zero'],1)
        self.assertEqual(metrics['avg_loss'],26.5)
        self.assertEqual(metrics['avg_hp'],400)
        self.assertEqual(metrics['better'],2)
        self.assertEqual(metrics['counter_both'],1)
        self.assertEqual(metrics['healthy_both'],1)

    def test_combo_scripts_have_no_hand_or_timing_leak_across_splits(self):
        self.assertGreaterEqual(len(combos.PROGRAMS),32)
        for i,program in enumerate(combos.PROGRAMS):
            a=combos.waves(i,'train')
            b=combos.waves(i,'test')
            self.assertEqual(len({frozenset(s.blue[:4]) for s in a+b}),70)
            self.assertTrue(all(len(s.red) in (2,3) for s in a+b))
            self.assertFalse({s.red for s in a} & {s.red for s in b})
            self.assertEqual(len(a),60)
            for s in (a[0],a[1],b[0]):
                self.assertTrue(all(q[0]-p[0]>=20 for p,q in zip(s.red,s.red[1:])))
                cases=w.pair(s,())
                self.assertEqual(cases[0].deal,cases[1].deal)

    def test_followup_training_starts_from_committed_first_response(self):
        s=combos.waves(0,'train')[0]
        net=rank.new(1)
        pre=policy.respond(w.pair(w.prefix(s,1),()),net,4)
        steps=combos.labels(s,net,4,7)
        self.assertEqual(len(steps),len(s.red)-1)
        state=data.public(steps[0])
        self.assertEqual(state.played,tuple(m for m in pre.plan if m[0]<state.tick))
        self.assertEqual(state.seen,s.red[:2])
        self.assertFalse(any(a and a[0][0]<state.ready for a,b in steps[0]['actions']))

    def test_adding_a_secret_next_enemy_card_cannot_change_committed_moves(self):
        first=w.Wave(113,e.HANDS[0],7607,((0,'royal-giant','base',3,17),))
        changed=[first._replace(red=first.red+((45,key,'base',x,17),)) for key,x in
                 [('bats',3),('firecracker',14)]]
        net=rank.new(34)
        plain=policy.respond(w.pair(first,()),net,5)
        self.assertTrue(plain.plan)
        for wave in changed:
            result=policy.decide(wave,net,net,5)
            self.assertEqual(result.turns[0]['plan'],plain.plan)
            self.assertEqual(tuple(m for m in result.plan if m[0]<66),
                             tuple(m for m in plain.plan if m[0]<66))
            self.assertTrue(all(m[0]>=66 for m in result.turns[1]['plan']))
            self.assertEqual(len(result.results),2)

    def test_followup_hog_only_after_real_defenders_survive_and_reserve_is_met(self):
        first=w.Wave(2026125101,e.HANDS[0],9300,((0,'royal-giant','base',3,17),))
        cases=w.pair(first,())
        plan=((21,1,5,9),(42,3,8,9))
        answer=policy.reinforce(cases,plan)
        self.assertIsNotNone(answer)
        self.assertEqual(answer['move'][1],0)
        self.assertTrue(all(r[0]==0 for r in answer['after']))
        self.assertGreater(min(answer['delta']),0)
        self.assertGreaterEqual(min(answer['reserve']),2000)
        self.assertIsNone(policy.reinforce(cases,()))
        self.assertIsNone(policy.reinforce(cases,plan,reserve=10001))

    def test_fit_separates_all_stages_by_battle_and_refits_without_test_hands(self):
        items=w.singles(('royal-giant','base'),'train')
        self.assertEqual(sum(fit.dev(i.seed) for i in items),6)
        for wv in w.singles(('royal-giant','base'),'test'):
            with self.assertRaises(ValueError):
                fit.dev(wv.seed)
        g=data.sample(items[0],(),8)
        block=fit.pack([g,g])
        raw=rank.batch([g,g])
        for a,b in zip(fit.unpack(block),raw):
            np.testing.assert_array_equal(a,b)
        net=rank.new(1)
        before=net['v'].copy()
        net,step=fit.learn(net,[block],[block],3,0.001,1,False)
        self.assertGreater(step,0)
        self.assertFalse(np.array_equal(net['v'],before))
        self.assertTrue(np.all(np.isfinite(net['v'])))

    def test_ranking_learns_on_small_group_and_roundtrips(self):
        import tempfile
        from pathlib import Path
        s=w.Wave(203,e.HANDS[1],7607,((0,'balloon','base',3,17),))
        g=data.sample(s,(),12)
        p=data.public(g)
        options=[a[0] for a in g['actions']]
        x=rank.features(p,options)
        net=rank.new(2026)
        pre=rank.predict(net,x)
        best=g['best']
        batch=rank.batch([g,g])
        self.assertEqual(batch[0].shape[0],24)
        opt=rank.learning.optimizer(net)
        for step in range(1,65):
            rank.train_batch(net,opt,batch,step,.004)
        post=rank.predict(net,x)
        self.assertGreater(post[best]-post[0],pre[best]-pre[0]+1)
        self.assertIn(options[best],rank.sort(net,p,options)[:5])
        self.assertEqual(rank.sort(net,p,options)[0],())
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'model.npz'
            rank.save(f,net,dict(stage=1))
            saved,meta=rank.load(f)
            self.assertTrue(np.array_equal(post,rank.predict(saved,x)))
            self.assertEqual(meta['stage'],1)
            with self.assertRaises(ValueError):
                rank.load(f,expected='other')

    def test_features_do_not_use_labels_seed_or_hidden_queue(self):
        wave=w.Wave(123,e.HANDS[0],7607,((0,'hog-rider','base',3,17),))
        p=w.pair(wave,())[0].public
        plan=[(),((21,3,8,9),)]
        x=rank.features(p,plan)
        self.assertFalse(np.array_equal(x[0],x[1]))
        self.assertFalse(np.array_equal(x,rank.features(p._replace(mana=5400),plan)))
        self.assertTrue(np.isfinite(x).all())
        self.assertEqual(x.shape[1],rank.new(1)['w'].shape[0])

    def test_training_shard_records_the_paired_teacher_without_frames(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'group.json.gz'
            s=w.singles(('royal-giant','base'),'train')[0]
            group=data.sample(s,(),12)
            data.write(path,{'id':'trial','groups':[group]})
            doc=data.read(path,'trial')
            with self.assertRaises(ValueError):
                data.read(path,'wrong')
            stored=doc['groups'][0]
            self.assertEqual(stored['wave'][0],s.seed)
            self.assertEqual(len(stored['actions']),12)
            self.assertNotIn('frames',str(stored))
            values=[(max(a[1][0][0],a[1][1][0]),sum(r[0] for r in a[1])) for a in stored['actions']]
            self.assertEqual(values[stored['best']],min(values))
            p=data.public(stored)
            self.assertEqual(p,w.pair(s,())[0].public)
            self.assertNotIn('seed',p._fields)

    def test_search_sees_only_four_and_one_and_can_cycle(self):
        wave=w.Wave(203,e.HANDS[1],7607,((0,'balloon','base',3,17),))
        cases=w.pair(wave,())
        p=cases[0].public
        plans=search.options(p)
        self.assertEqual(plans[0],())
        self.assertTrue(any(len(a)>1 and a[1][1]==1 for a in plans))
        self.assertFalse(any(a and a[0][1]==1 for a in plans))
        other=wave._replace(blue=wave.blue[:5]+wave.blue[5:][::-1])
        self.assertEqual(plans,search.options(w.pair(other,())[0].public))
        for a in plans:
            w.validate(p,a)
        rows=search.explore(cases,budget=15)
        self.assertEqual(len(rows),15)
        self.assertEqual(len(rows[0][1]),2)
        self.assertLess(min(max(r.loss for r in results) for _,results in rows),rows[0][1][0].loss)

    def test_no_counter_credit_for_unrelated_hog_or_late_deployment(self):
        case=w.pair(w.Wave(1,e.HANDS[4],9300,((0,'spear-goblins','base',3,17),)),())[0]
        out=case.play(((21,0,14,14),))
        self.assertEqual(out.hp,0)
        self.assertEqual(out.counter,0)
        self.assertGreater(out.gain,0)

    def test_each_form_has_six_distinct_cells_and_unseen_hands(self):
        for v in e.VARIANTS:
            train = w.singles(v, 'train')
            test = w.singles(v, 'test')
            self.assertEqual(len({s.red[-1][3:] for s in train}), 6, v)
            self.assertEqual(len({frozenset(s.blue[:4]) for s in train+test}), 70)
            self.assertFalse({s.red[-1][3:] for s in train} & {s.red[-1][3:] for s in test})
            self.assertEqual(len(train), 60)
            self.assertEqual(len(test), 10)

    def test_golden_position_profiles_keep_non_building_pressure_out_of_the_middle(self):
        for key in sorted({key for key, _ in e.VARIANTS}):
            points = w.cells(key)
            self.assertEqual(len(points), 10, key)
            self.assertEqual(len(set(points)), 10, key)
            self.assertEqual(len(w.placement_manifest()[key]['train']), 6, key)
            self.assertEqual(len(w.placement_manifest()[key]['test']), 4, key)
            if w.placement_profile(key) not in {'defensive-building', 'siege-building', 'split', 'collector'}:
                self.assertTrue(all(x not in (8, 9) for x, _ in points), (key, points))

    def test_real_bridge_pressure_and_split_push_have_distinct_responses(self):
        self.assertEqual(w.cells('hog-rider')[:2], ((1,17),(16,17)))
        self.assertIn((0,18), w.cells('balloon')[:6])
        self.assertIn((0,30), w.cells('lava-hound')[:6])
        self.assertIn((1,29), w.cells('elixir-collector')[:6])
        self.assertIn((2,19), w.cells('x-bow')[:6])
        self.assertIn((1,6), w.cells('graveyard')[:6])
        self.assertIn((2,17), w.cells('royal-hogs')[:6])
        self.assertIn((8,17), w.cells('royal-hogs')[:6])
        wave = w.Wave(113, e.HANDS[0], 7607, ((0,'royal-hogs','base',8,17),))
        public = w.pair(wave, ())[0].public
        self.assertTrue(any(len(plan)==1 and plan[0][1:]==(4,14,5)
                            for plan in search.options(public)))

    def test_single_card_labels_include_both_overflows_only_up_to_clear(self):
        wave = w.Wave(113, e.HANDS[0], 10000, ((0,'giant','base',3,17),))
        sample = data.sample(wave, (), 3)
        self.assertIn('overflow_milli', sample)
        self.assertEqual(len(sample['overflow_milli']), len(sample['actions']))
        for (mine, enemy), result in zip(sample['overflow_milli'][0],sample['actions'][0][1]):
            self.assertAlmostEqual(mine, result[8]*1000/56, delta=1)
            self.assertAlmostEqual(enemy, max(0,mine-5000), delta=1)
        self.assertGreater(sample['overflow_milli'][0][0][0],sample['overflow_milli'][1][0][0])

    def test_two_seats_get_same_deal_and_visible_enemy_only(self):
        single = w.Wave(100, e.HANDS[0], 7607, ((0,'royal-giant','base',3,17),))
        combo = single._replace(red=single.red + ((40,'firecracker','base',3,18),))
        a,b = w.pair(single, ())
        self.assertEqual(a.deal,b.deal)
        self.assertEqual(a.public,b.public)
        self.assertEqual(w.prefix(combo,1),single)
        self.assertEqual(w.pair(w.prefix(combo,1), ())[0].public,a.public)
        self.assertEqual(a.public.hand, (3,1,2,4))
        self.assertEqual(a.public.next_card,5)
        self.assertEqual(a.public.tick,21)
        self.assertFalse(hasattr(a.public,'queue'))

    def test_survivor_is_measured_before_counterpush_excluding_buildings(self):
        wave = w.Wave(2026125101,e.HANDS[0],7607,((0,'royal-giant','base',3,17),))
        for case in w.pair(wave,()):
            result=case.play(((21,1,5,9),(42,3,8,9)))
            self.assertEqual(result.loss,0)
            self.assertEqual(result.hp,1153)
            self.assertEqual(result.healthy,1)
            self.assertEqual(result.cost,7)
            self.assertGreater(result.counter,0)
            self.assertLess(result.clear,result.stop)
            self.assertEqual(result.defenders[0][0],1)
            self.assertGreater(case.play(()).loss,result.loss)

    def test_do_not_invite_a_future_draw_or_tap_before_reveal(self):
        wave=w.Wave(15,e.HANDS[0],7607,((0,'balloon','base',8,17),))
        case=w.pair(wave,())[0]
        for bad in [((10,3,8,10),),((21,5,3,12),),((21,1,4,9),(40,3,8,9)),
                    ((21,3,8,10),(42,4,3,8),(63,0,3,14)),((21,6,7,8),)]:
            with self.assertRaises(ValueError):
                case.play(bad)
        self.assertEqual(case.play(((21,3,8,10),(42,5,8,12))).cost,4)

    def test_score_cannot_trade_tower_loss_for_enemy_damage(self):
        base=w.Outcome(0,0,0,0,0,0,0,0,100,120,())
        self.assertLess(w.score([base]*2),w.score([base,base._replace(loss=1,hp=3000,counter=5000)]))
        healthy=base._replace(hp=1153,healthy=1,cost=4,counter=1041)
        self.assertLess(w.score([healthy]*2),w.score([base._replace(cost=3)]*2))
        self.assertLess(w.score([base]*2),w.score([base._replace(cost=3)]*2))

    def test_a_spell_alone_cannot_farm_healthy_defenders(self):
        wave=w.Wave(10,e.HANDS[0],7607,((0,'fireball','base',3,7),))
        case=w.pair(wave,())[0]
        wait=case.play(())
        self.assertEqual(wait.loss,253)
        self.assertEqual(wait.hp,0)
        self.assertEqual(wait.counter,0)
        late=case.play(((21,1,8,9),))
        self.assertFalse(late.defenders)
        self.assertEqual(late.counter,0)
        self.assertLess(w.score([wait]*2),w.score([late]*2))

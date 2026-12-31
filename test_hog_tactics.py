"""Native skill training, using only the fixed 2.6 deck."""
import copy
import unittest

from hog_engine import duel, tactics as t


class Lessons(unittest.TestCase):
    def test_transfer_suite_never_reuses_a_training_cue_or_a_training_seed(self):
        from hog_engine import tactic_review as r
        self.assertTrue(hasattr(r,'variants'))
        known={t.visible(c.public(right)) for c in t.courses() for right in (False,True)}
        used=set()
        for c in r.variants():
            for right in (False,True):
                key=t.visible(c.public(right))
                self.assertNotIn(key,known)
                self.assertNotIn(key,used)
                used.add(key)
        self.assertGreaterEqual(len(used),50)

    def test_realistic_endgame_variants_keep_both_choices_at_the_correct_time(self):
        from hog_engine import tactic_review as r
        self.assertTrue(hasattr(r,'endgames'))
        self.assertEqual(len(r.endgames()),4)
        for c in r.endgames():
            hand=t.deal(c,False,'test',48).order[0]
            last=0
            mana=76020
            for tick,side,card,x,y in c.public(False):
                mana=min(100000,mana+178*(tick-last))
                last=tick
                if not side:
                    self.assertIn(card,hand[:4])
                    mana-=t.COST[card]*10000
                    self.assertGreaterEqual(mana,0)
                    hand[hand.index(card)]=hand.pop(4)
                    hand.append(card)
            self.assertEqual(side,1)
            self.assertTrue({t.L,t.F}.intersection(hand[:4]))

    def test_generalization_uses_visible_offsets_and_declines_ambiguous_neighbours(self):
        self.assertTrue(hasattr(t,'transfer'))
        old=[(0,1,'ice-golem',3,17),(18,1,'hog-rider',3,17)]
        learned=t.fit([(t.visible(old),[(0,((20,0,t.C,6,11),)),(100,())])])
        play=lambda events,raw=76020:t.transfer(learned,events,[0,1,3,4],raw)
        self.assertEqual(play([(100,1,'ice-golem',3,17),(124,1,'hog-rider',3,17)]),
                         ((144,0,t.C,6,11),))
        self.assertEqual(play(old,100),())
        self.assertIsNone(play([(0,1,'ice-golem',3,17),(200,1,'hog-rider',3,17)]))
        self.assertIsNone(play([(0,1,'ice-golem',3,17),(18,1,'hog-rider',14,17)]))
        self.assertIsNone(play([(0,1,'ice-golem',3,17),(18,1,'balloon',3,17)]))
        self.assertIsNone(play([]))
        for x in (1,3):
            learned[t.visible([(0,1,'hog-rider',x,17)])]=[(0,((20,0,t.C,x,11),))]
        self.assertIsNone(play([(11,1,'hog-rider',2,17)]))
        self.assertEqual(play([(11,1,'hog-rider',4,17)]),((31,0,t.C,3,11),))
        self.assertIsNone(play([(11,1,'hog-rider',6,17)]))
        self.assertIsNone(play([(11,0,t.C,3,11)]))

    def test_paired_report_rejects_empty_or_one_sided_passes(self):
        from hog_engine import tactic_review as review
        good=dict(hp=[7728,4858,4858]*2)
        self.assertFalse(review.passed('guard',[],[]))
        self.assertFalse(review.passed('guard',[good],[good]))
        self.assertFalse(review.passed('guard',[good,good],[good]))

    def test_finisher_uses_both_seats_to_measure_marginal_spell_damage(self):
        from hog_engine import tactics as t
        base=[[0,4830,0],[0,4700,0]]
        fire=[[0,5105,0],[0,4975,0]]
        log=[[0,4886,0],[0,4756,0]]
        rows=[[0,[],base],[200,[[15,0,6,3,25]],fire],[100,[[15,0,7,3,14]],log],
              [-4700,[[15,0,6,3,25],[22,0,7,3,14]],[[0,5126,0]]*2]]
        self.assertTrue(hasattr(t,'measure_spells'))
        self.assertEqual(t.measure_spells([rows]),{'fireball':275,'the-log':56})
        fire[1][1]-=1
        with self.assertRaises(ValueError):
            t.measure_spells([rows])

    def test_live_spell_policy_respects_lethal_thresholds_reserve_and_public_hp(self):
        damage={'fireball':275,'the-log':56}
        def choose(left,right,mana=60000,hand=(6,7,0,1),reserve=()):
            return t.finisher(damage,[7728,left,right],hand,mana,reserve)
        self.assertTrue(hasattr(t,'finisher'))
        self.assertEqual(choose(56,275),((7,3,14),))
        self.assertEqual(choose(0,57),((6,14,25),))
        self.assertEqual(choose(331,0),((6,3,25),(7,3,14)))
        self.assertEqual(choose(56,275,reserve=(7,)),((6,3,25),))
        self.assertEqual(choose(56,500,hand=(6,0,1,2)),((6,3,25),))
        self.assertIsNone(choose(332,500))
        self.assertIsNone(choose(310,400,59999))
        self.assertIsNone(choose(0,0))
        self.assertIsNone(choose(400,56,19999))
        self.assertIsNone(choose(200,400,hand=(7,0,1,2)))
        self.assertEqual(t.finisher({'fireball':200,'the-log':50},[7728,210,500],[6,7],60000),
                         ((6,3,25),(7,3,14)))

    def test_all_fixed_friendly_plays_fit_the_native_mana_and_queue(self):
        for c in t.courses():
            hand=t.deal(c,False,'train',0).order[0]
            last=0
            mana=76020
            for tick,side,card,x,y in c.public(False):
                mana=min(100000,mana+178*(tick-last))
                last=tick
                if not side:
                    self.assertIn(card,hand[:4])
                    mana-=t.COST[card]*10000
                    self.assertGreaterEqual(mana,0,(c.key,tick))
                    hand[hand.index(card)]=hand.pop(4)
                    hand.append(card)

    def test_combined_threats_can_split_duties_across_three_cards(self):
        for key, trio in [('yard',{t.M,t.I,t.L}),('hunter',{t.M,t.C,t.E}),
                          ('balloon-bats',{t.M,t.E,t.C}),('cluster',{t.F,t.M,t.C})]:
            c=next(c for c in t.courses() if c.key==key)
            self.assertTrue(any({m[2] for m in p}==trio for p in c.choices(False)),key)

    def test_spells_must_target_the_already_weakened_tower(self):
        from hog_engine import tactic_review as r
        idle=dict(hp=[7728,4858,4858,7728,275,4858])
        wrong=dict(hp=[7728,4858,4858,7728,275,0])
        lost=dict(hp=[7728,0,4858,7728,0,4858])
        self.assertFalse(r.passed('finish',[wrong,wrong],[idle,idle]))
        self.assertFalse(r.passed('finish',[lost,lost],[idle,idle]))
        self.assertIn('finish',{c.mode for c in t.courses()})

    def test_pig_push_requires_a_logical_same_lane_hog_damage_and_a_live_cannon(self):
        from hog_engine import tactic_train as tr
        cases=[c for c in t.courses() if c.mode=='push']
        self.assertTrue(cases)
        for c in cases:
            for right in (False,True):
                for p in c.choices(right)[1:]:
                    self.assertEqual(p[-1][2],t.H)
                    self.assertEqual(p[-1][3]>=9,right)
                    self.assertTrue(all(m[2] in (t.S,t.E,t.H) for m in p))
        cannon=dict(cardId=27000000,owner=0,maxHp=1000,hp=500)
        hog=dict(cardId=26000021,owner=1,maxHp=2711,hp=400)
        tower=[7728,4858,4858,7728,4858,4351]
        self.assertTrue(tr.bypassed([cannon,hog],1,True,tower))
        self.assertFalse(tr.bypassed([cannon,hog],1,False,tower))
        self.assertFalse(tr.bypassed([cannon,hog],0,True,tower))
        self.assertFalse(tr.bypassed([dict(cannon,hp=0),hog],1,True,tower))
        self.assertFalse(tr.bypassed([cannon,hog],1,True,tower[:-1]+[4728]))
        projectile=dict(cannon,hp=None,maxHp=None)
        self.assertEqual(tr.remaining([projectile,cannon,hog],1),[27000000])
        self.assertFalse(tr.bypassed([projectile,hog],1,True,tower))

    def test_passage_and_tower_damage_cannot_substitute_for_each_other(self):
        from hog_engine import tactic_review as r
        intact=dict(hp=[7728,4858,4858]*2)
        hit=dict(hp=[7728,4858,4858,7728,4351,4858])
        self.assertFalse(r.passed('push',[hit,hit],[intact,intact],bypass=[True,False]))
        self.assertFalse(r.passed('push',[hit,intact],[intact,intact],bypass=[True,True]))
        self.assertTrue(r.passed('push',[hit,hit],[intact,intact],bypass=[True,True]))

    def test_guide_alternatives_cover_two_stage_and_one_card_short_defence(self):
        courses={c.key:c for c in t.courses()}
        for k in ['no-log','no-cannon','save-log','pull-hog','musk-snipe','double-lane']:
            self.assertIn(k,courses)
        for key,forbidden in [('no-log',t.L),('no-cannon',t.C)]:
            self.assertNotIn(forbidden,courses[key].hand)
        for c in (courses['save-log'],courses['double-lane']):
            self.assertGreaterEqual(len(c.public(False)),3)

    def test_unresolved_threat_cannot_pass_on_tower_hp_alone(self):
        from hog_engine.tactic_review import passed
        intact=dict(hp=[7728,4858,4858]*2)
        active=dict(hp=[7100,4858,4858,7728,4858,4858])
        for mode, row in [('guard',intact),('activate',active)]:
            for danger in [[[],[26000021]],[[26000004],[]]]:
                self.assertFalse(passed(mode,[row,row],[intact,intact],danger))
            self.assertTrue(passed(mode,[row,row],[intact,intact],[[],[]]))

    def test_threats_use_physical_seats_and_living_enemy_units_only(self):
        from hog_engine import tactic_train as tr
        objects=[
            dict(cardId=-1,owner=0,hp=4858,maxHp=4858),
            dict(cardId=26000004,owner=0,hp=200,maxHp=6000),
            dict(cardId=26000021,owner=1,hp=0,maxHp=2711),
            dict(cardId=28000000,owner=1,hp=5,maxHp=0),
            dict(cardId=26000010,owner=1,hp=130,maxHp=130),
            dict(cardId=26000010,owner=1,hp=40,maxHp=130)]
        self.assertEqual(tr.remaining(objects,1),[26000004])
        self.assertEqual(tr.remaining(objects,0),[26000010,26000010])

    def test_lumber_allows_kiting_then_cannon_and_musketeer(self):
        c=next(c for c in t.courses() if c.key=='lumber')
        self.assertTrue(any([m[2] for m in plan]==[t.I,t.C,t.M] for plan in c.choices(False)))

    def test_drill_has_an_option_for_keeping_the_log(self):
        c=next(c for c in t.courses() if c.key=='drill')
        self.assertTrue(any({m[2] for m in plan}=={t.I,t.S,t.E} for plan in c.choices(False)))

    def test_policy_can_pick_a_visible_suffix_without_using_the_deal_or_clock(self):
        c=t.courses()[0]
        model=t.fit([(t.visible(c.public(False)),[(5,()),(0,((25,0,t.I,3,10),(30,0,t.S,3,10)))])])
        cue=[(12,1,'archers',11,22),(233,1,'hog-rider',1,17)]
        self.assertEqual(t.respond(model,cue,[2,4,1,0],76020),((258,0,2,3,10),(263,0,4,3,10)))
        self.assertEqual(t.respond(model,cue,[2,5,3,6],76020),())
        self.assertIsNone(t.respond(model,cue+[(255,1,'bats',3,17)],[2,4,1,0],76020))
        self.assertIsNone(t.respond(model,[],[2,4,1,0],76020))
        combo=t.visible(cue)
        model[combo]=[(0,((22,0,t.C,6,11),))]
        self.assertEqual(t.respond(model,cue,[2,4,3,0],76020),((255,0,t.C,6,11),))

    def test_finish_must_take_a_tower_and_prefer_the_cheaper_lethal(self):
        from dataclasses import replace
        from hog_engine.tactic_review import passed
        c=replace(t.courses()[0],mode='finish')
        close=[(0,4857,0)]*2
        lethal=[(0,4858,0)]*2
        self.assertLess(t.loss(c,lethal,4),t.loss(c,close,2))
        self.assertLess(t.loss(c,lethal,2),t.loss(c,lethal,4))
        a=dict(hp=[7728,4858,4858,7728,0,4858])
        b=dict(hp=[7728,4858,4858,7728,1,4858])
        self.assertTrue(passed('finish',[a,a],[b,b]))
        self.assertFalse(passed('finish',[a,b],[b,b]))

    def test_new_bridge_opener_preserves_original_attack_and_uses_spaced_taps(self):
        from tools.hog_lab import duels
        for lane in ('left','right'):
            old=duels.native_bridge(lane)
            clean=duels.native_bridge(lane,clean=True)
            self.assertEqual(old['order'],clean['order'])
            self.assertEqual(old['opening'][0],clean['opening'][0])
            duel.check_bridge(clean['opening'],clean['order'])
            self.assertGreaterEqual(clean['opening'][2][0]-clean['opening'][1][0],5)
            record=dict(opponent='mirror',engine='native',bridge=dict(moves=clean['opening']),
                        seed=123,level=16,games=[dict(wave=[0,268])]*2)
            self.assertTrue(duels.library_id(record).endswith('-clean'))
            record['games'][1]['wave'][0]=507
            self.assertFalse(duels.library_id(record).endswith('-clean'))

    def test_lesson_comparison_keeps_seat_metrics_and_attack_separate(self):
        from hog_engine import tactic_review as review
        def end(king,left,opp):
            return dict(hp=[king,left,4858,7728,opp,4858])
        perfect=end(7728,4858,4300)
        damaged=end(7728,4351,4100)
        active=end(7300,4858,4858)
        idle=end(7728,4858,4858)
        self.assertFalse(review.passed('guard',[perfect,damaged],[idle,idle]))
        self.assertTrue(review.passed('activate',[active,active],[idle,idle]))
        self.assertFalse(review.passed('activate',[active,damaged],[idle,idle]))
        self.assertFalse(review.passed('attack',[perfect,damaged],[perfect,idle]))
        self.assertFalse(review.passed('trade',[perfect,damaged],[idle,damaged]))
        self.assertTrue(review.passed('attack',[perfect,perfect],[idle,idle]))

    def test_crown_loss_never_counts_as_a_king_activation(self):
        from hog_engine import tactic_train as tr
        self.assertEqual(tr.score(dict(hp=[7299,0,4858,7728,4858,4858]))[2],0)
        self.assertEqual(tr.score(dict(hp=[7299,4858,4858,7728,4858,4858]))[2],1)
        self.assertEqual(tr.score(dict(hp=[7299,4857,4858,7728,4858,4858]))[2],0)

    def test_training_requires_each_declared_pair(self):
        from hog_engine import tactic_train as tr
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from unittest.mock import patch
        c=t.courses()[0]
        with TemporaryDirectory() as folder:
            root=Path(folder)
            (root/'samples').mkdir()
            for r in (0,1):
                d=t.deal(c,r,'train',0)
                tr.save(root/'samples'/f'block-{d.seed}.json',dict(seed=d.seed,version=tr.signature(c),
                        actions=[[0,[],[[0,0,0]]*2]],state=t.visible(c.public(r))))
            with patch.object(tr,'Trial',side_effect=tr.Illegal('missing')):
                with self.assertRaisesRegex(ValueError,'缺少训练'):
                    tr.train(None,root,2,[c])

    def test_evaluation_accepts_only_the_selected_action_and_reserved_deal(self):
        from hog_engine import tactic_train as tr
        c=t.courses()[0]
        d=t.deal(c,False,'test',0)
        key=t.visible(c.public(False))
        model=t.fit([(key,[(10,()),(0,c.choices(False)[1])])])
        end=dict(end=600,hp=[7728,4858,4858]*2,raw=[100000,100000],trace='0'*64)
        row=dict(key='block',right=False,order=d.order,seed=d.seed,observed=c.public(False),
                 plan=c.choices(False)[1],permutation=d.order,pair=[end,end],wait=[end,end],
                 version=duel.digest([tr.signature(c),model[key]]))
        import json
        row=json.loads(json.dumps(row))
        self.assertTrue(hasattr(tr,'validate_result'))
        tr.validate_result(c,False,d,model,row)
        for patch in (dict(plan=[]),dict(seed=t.deal(c,False,'train',0).seed),
                      dict(observed=c.public(True)),dict(order=d.order[::-1]),dict(version='')):
            with self.assertRaises(ValueError):
                tr.validate_result(c,False,d,model,dict(row,**patch))

    def test_cycle_clears_king_tower_and_redraws_hog(self):
        c=next(c for c in t.courses() if c.key=='cycle')
        for r in (False,True):
            deck=t.deal(c,r,'test',1).order[0]
            for tick,side,card,x,y in c.public(r):
                if side:
                    continue
                self.assertIn(card,deck[:4])
                if card==t.S:
                    self.assertFalse(7<=x<=10 and y<=4, '骷髅兵落在国王塔上')
                deck[deck.index(card)]=deck.pop(4)
                deck.append(card)
            self.assertIn(t.H,deck[:4])

    def test_compact_lesson_rejects_stale_results_and_uses_observed_cards(self):
        from hog_engine import native_lesson as nl
        from hog_engine.rendered_duel import RenderedGame
        from tools.hog_lab import renderer
        c = t.courses()[0]
        d = t.deal(c,True,'test',0)
        end = dict(end=600,hp=[7728,4858,4858]*2,raw=[100000,100000],trace='0'*64)
        row=dict(order=d.order,seed=d.seed,observed=c.public(True),plan=c.choices(True)[1],
                 permutation=d.order,pair=[end,end],wait=[end,end],right=True)
        pair=nl.pack(c,row)
        for seat in (0,1):
            run=renderer.describe(pair,seat)
            self.assertNotIn('frames',run)
            self.assertEqual(run['full']['losses'],[0,0])
            self.assertEqual(run['events'][0]['key'],'hog-rider')
            self.assertEqual(run['events'][1]['tap'],[14,10])
            self.assertEqual(run['events'][2]['key'],'ice-golem')
            self.assertEqual(run['clear'],600)
            game=RenderedGame(pair,seat,(None,None))
            self.assertEqual(game.decks[1][0],26000021)
        for change in (lambda r:r['games'][0]['raw'].__setitem__(0,5000),
                       lambda r:r['lesson']['moves'][1].__setitem__(0,0),
                       lambda r:r['lesson']['enemy'].__setitem__(1,'hog-rider'),
                       lambda r:r['lesson']['moves'][1].__setitem__(3,18),
                       lambda r:r['games'][0].update(end=1)):
            bad=copy.deepcopy(pair)
            change(bad)
            with self.assertRaises(ValueError):
                duel.validate(bad)
        for change in (lambda r:r['games'][0].update(end=1),
                       lambda r:r['lesson']['moves'][1].__setitem__(3,18),
                       lambda r:r['lesson']['enemy'].__setitem__(1,'hog-rider')):
            bad=copy.deepcopy(pair)
            change(bad)
            bad['checksum']=duel.checksum(bad)
            with self.assertRaises(ValueError):
                duel.validate(bad)

    def test_native_practice_uses_fixed_hog_and_a_real_separate_opponent(self):
        from hog_engine import tactic_train as tr
        from hog_engine.native_duel import card_offsets
        from hog_engine.native_battle import HOG, DECKS
        old = dict(DECKS)
        for c in t.courses():
            g=tr.practice_game(1,c.enemy,0,(None,None))
            self.assertEqual(g.decks[0],HOG)
            self.assertEqual(tuple(g.names[1]),c.enemy)
            for cid in g.decks[1]:
                self.assertIn(cid,card_offsets())
        self.assertEqual(DECKS,old)

    def test_shifted_inference_and_guard_for_missing_defense(self):
        c=t.courses()[0]
        self.assertEqual(c.key,'block')
        plan=c.choices(False)[1]
        self.assertEqual(t.choose(t.fit([(t.visible(c.public(False)),[(0,plan)])]),
                                  t.visible(c.public(False)),(1,3,5,0),100000),None)
        self.assertEqual(len({t.visible(c.public(r)) for c in t.courses() for r in (0,1)}),2*len(t.courses()))

    def test_unseen_hand_and_rotations(self):
        for course in t.courses():
            for right in (False, True):
                cue = course.public(right)
                self.assertEqual(cue[-1][1], 1, course.key)
                self.assertEqual(len(set(course.enemy)), 8)
                for split in ('train','test'):
                    a = t.deal(course, right, split, 0)
                    duel.check_order(a.order)
                    self.assertEqual(a, t.deal(course, right, split, 0))
                    self.assertTrue(set(course.hand) <= set(a.order[0][:4]))
                self.assertNotEqual(a.seed,t.deal(course,right,'train',0).seed)
                self.assertNotEqual(a.order[0], t.deal(course,right,'train',0).order[0])
                for plan in course.choices(right):
                    self.assertEqual(sorted(plan), list(plan))
                    self.assertTrue(all(m[0] > cue[-1][0] and m[1]==0 for m in plan))

    def test_deck_hand_evidence_and_abstention(self):
        rows = t.courses()
        self.assertGreaterEqual(len(rows), 28)
        self.assertEqual(len(set(c.key for c in rows)), len(rows))
        self.assertEqual({m[2] for c in rows for p in c.choices(False) for m in p},set(range(8)))
        c = next(c for c in rows if c.key=='block')
        state = t.visible(c.public(False))
        plan = c.choices(False)[1]
        scores = [(1,()),(0,plan)]
        model = t.fit([(state,scores)])
        self.assertEqual(t.choose(model,state,c.hand,76020), plan)
        self.assertEqual(t.choose(model,state,(1,3,0,5),76020), ())
        self.assertEqual(t.choose(model,state,c.hand,100), ())
        self.assertIsNone(t.choose(model,t.visible(c.public(True)),c.hand,76020))
        self.assertEqual(t.choose(t.fit([(state,[(0,()),(1,plan)])]),state,c.hand,76020), ())

    def test_worst_seat_matters_and_outcomes_never_enter_features(self):
        c = next(c for c in t.courses() if c.key=='block')
        self.assertLess(t.loss(c,[(0,0,0)]*2,3),t.loss(c,[(0,0,0),(507,900,0)],3))
        self.assertLess(t.loss(c,[(0,0,0)]*2,3),t.loss(c,[(0,0,0)]*2,5))
        self.assertEqual(t.visible([(0,1,'hog-rider',1,17)]), t.visible([(45,1,'hog-rider',1,17)]))
        self.assertNotEqual(t.visible([(0,1,'hog-rider',1,17)]), t.visible([(0,1,'hog-rider',2,17)]))

if __name__=='__main__':
    unittest.main()

"""Regression tests for paired tactical choices and independent review."""
import unittest
from hog_engine import tactics as t, tactic_train as tr, tactic_review as review


class Refinement(unittest.TestCase):
    def test_bridge_measures_hp_until_hog_disappears_even_if_it_survives_first_hit(self):
        self.assertTrue(hasattr(review,'wave_observer'))
        from types import SimpleNamespace
        record={}
        observe=review.wave_observer(record)
        g=SimpleNamespace(seat=1,state={},hp=lambda:[7728,4858,4858,7728,4858,4858])
        g.state['objects']=[dict(cardId=26000021,maxHp=2711,hp=2711,owner=0)]
        observe(g,1)
        g.hp=lambda:[7728,4351,4858,7728,4858,4858]
        observe(g,110)
        g.state['objects'][0]['hp']=0
        observe(g,151)
        self.assertEqual(record[1]['gone'],151)
        self.assertEqual(record[1]['damage'],507)
        g.state['objects'][0]['hp']=1000
        with self.assertRaises(ValueError):
            observe(g,170)
        observe(g,610)

    def test_approach_report_needs_each_native_arm_with_an_identical_opening(self):
        self.assertTrue(hasattr(review,'approach_summary'))
        c,index=next(iter(review.approaches()))
        intact=dict(hp=[7728,4858,4858]*2)
        hurt=dict(hp=[7728,4351,4858,7728,4858,4858])
        row=dict(seed=1960000260,plan=[[62,0,2,3,10],[67,0,4,3,10]],base=[[42,0,2,3,10],[47,0,4,3,10]],
                 pair=[intact,intact],early=[intact,hurt],wait=[hurt,hurt],remaining=[[],[]],
                 base_remaining=[[],[]])
        x=review.approach_summary(c,row)
        self.assertTrue(x['passed'])
        self.assertFalse(x['original'])
        self.assertEqual(x['cost'],3)
        self.assertFalse(review.approach_summary(c,{**row,'remaining':[[],[26000021]]})['passed'])
        with self.assertRaises(ValueError):
            review.approach_summary(c,{**row,'early':[intact]})

    def test_both_seats_are_required_to_choose_the_second_step(self):
        from hog_engine import skillbook
        self.assertTrue(hasattr(review,'confirm_setup'))
        c=next(c for c in skillbook.refined() if c.key=='save-log')
        state=t.visible(c.public(False)[:1])
        d=t.deal(c,False,'test',20)
        model={state:[[0,[[21,0,7,3,7]]],[1,[[30,0,5,3,11],[62,0,2,4,11]]],[100,[]]]}
        self.assertTrue(review.confirm_setup(model,c.public(False),d.order[0][:4]))
        self.assertFalse(review.confirm_setup(model,c.public(False),[7,1,2,4]))
        self.assertFalse(review.confirm_setup(model,c.public(True),d.order[0][:4]))
        self.assertFalse(review.confirm_setup(model,c.public(False)[:-1],d.order[0][:4]))
        model[state][1][1][0][0]=31
        self.assertFalse(review.confirm_setup(model,c.public(False),d.order[0][:4]))

    def test_field_results_have_to_come_from_the_locked_visible_policy(self):
        self.assertTrue(hasattr(review,'validate_approach'))
        from hog_engine import duel
        c,index=next(iter(review.approaches()))
        d=t.deal(c,False,'test',index)
        key=t.visible([(0,1,'hog-rider',1,17)])
        model={key:[[1,[[25,0,2,3,10],[30,0,4,3,10]]]]}
        rates={'hog-rider':10}
        row=dict(order=d.order,seed=d.seed,observed=list(map(list,c.public(False))),
                 plan=[[62,0,2,3,10],[67,0,4,3,10]],policy=duel.digest([model,rates]),
                 base=[[42,0,2,3,10],[47,0,4,3,10]])
        review.validate_approach(c,False,d,model,rates,row)
        for change in [dict(plan=[]),dict(plan=row['base']),dict(base=[]),dict(policy='other'),
                       dict(seed=d.seed+1),dict(observed=[])]:
            with self.assertRaises(ValueError):
                review.validate_approach(c,False,d,model,rates,{**row,**change})

    def test_delay_challenge_has_no_overlap_with_training_or_prior_tests(self):
        from hog_engine import skillbook, tactic_review as r
        self.assertTrue(hasattr(r,'approaches'))
        known={t.visible(c.public(right)) for c in skillbook.refined() for right in (False,True)}
        seeds=set()
        for c,i in r.approaches():
            self.assertGreaterEqual(i,60)
            for right in (False,True):
                self.assertNotIn(t.visible(c.public(right)),known)
                d=t.deal(c,right,'test',i)
                self.assertNotIn(d.seed,seeds)
                self.assertIn(c.cue[0][1],('hog-rider','mega-knight','pekka','royal-giant'))
                seeds.add(d.seed)
        self.assertGreaterEqual(len(seeds),32)

    def test_clean_training_cannot_be_replaced_by_tampered_costs_or_missing_action(self):
        from hog_engine import tactic_review as r
        self.assertTrue(hasattr(r,'refit'))
        from pathlib import Path
        import tempfile
        c=t.courses()[0]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            samples=root/'samples'
            samples.mkdir()
            for right in (False,True):
                d=t.deal(c,right,'train',0)
                sample=dict(state=t.visible(c.public(right)),actions=[[5000,[],[[500,0,0],[500,0,0]]]],
                            version=tr.signature(c),seed=d.seed)
                target=samples/f'{c.key}-{d.seed}.json'
                tr.save(target,sample)
            model=t.fit([(t.visible(c.public(right)),[(5000,())]) for right in (False,True)])
            tr.save(root/'policy.json',model)
            self.assertEqual(r.refit(root,[c],1),{key:[[5000,[]]] for key in model})
            sample['actions'][0][0]=1
            tr.save(target,sample)
            with self.assertRaises(ValueError):
                r.refit(root,[c],1)
            sample['actions']=[]
            tr.save(target,sample)
            with self.assertRaises(ValueError):
                r.refit(root,[c],1)

    def test_late_drill_defence_allows_two_cheaper_cycles(self):
        from hog_engine import skillbook
        for course in skillbook.refined():
            if course.key in ('drill','drill-back'):
                for card in (t.E,t.S):
                    self.assertTrue(any([m[1] for m in plan]==[card,t.L] and plan[0][0]>=50
                                        for plan in course.plans))

    def test_learn_timing_from_both_lanes_with_identical_unit_and_square(self):
        self.assertTrue(hasattr(t,'calibrate'))
        rows=[]
        for x in (1,16):
            def add(row,actions):
                rows.append((t.visible([(0,1,'hog-rider',x,row)]),[
                    (score,((dt,0,t.S,x,11),(dt+5,0,t.I,x,9))) for dt,score in actions]))
            add(17,[(39,100)])
            add(18,[(46,0 if x==1 else 8000),(49,100),(50,300)])
        model=t.fit(rows)
        self.assertEqual(t.calibrate(model,'hog-rider',1),10)
        self.assertIsNone(t.calibrate(model,'hog-rider',2))
        self.assertIsNone(t.calibrate(model,'royal-giant',1))

    def test_order_and_location_match_while_defence_is_model_selected(self):
        self.assertTrue(hasattr(t,'bridge_opening'))
        hand=[4,0,2,1,5,3,6,7]
        attack=[0,1,0,1,17]
        model=t.fit([(t.visible([(0,1,'hog-rider',1,17)]),[(0,((25,0,t.I,3,10),(30,0,t.S,3,10)))])])
        self.assertEqual(t.bridge_opening(model,hand[:4],attack),[attack,[25,0,t.I,3,10],[30,0,t.S,3,10]])
        self.assertIsNone(t.bridge_opening(model,hand[1:5],attack))
        self.assertIsNone(t.bridge_opening(model,hand[:4],[0,1,0,16,17]))

    def test_refined_curriculum_has_legal_frames_and_separate_deal_ids(self):
        from hog_engine import skillbook
        self.assertTrue(hasattr(skillbook,'refined'))
        base={c.key:c for c in t.courses()}
        extra=skillbook.refined()
        self.assertGreater(len(extra),len(base))
        seen=set()
        seeds=set()
        for c in extra:
            for right in (False,True):
                cue=c.public(right)
                state=t.visible(cue)
                self.assertNotIn(state,seen)
                seen.add(state)
                deal=t.deal(c,right,'test',20)
                self.assertNotIn(deal.seed,seeds)
                seeds.add(deal.seed)
                if c.key in base:
                    self.assertEqual(deal.seed,t.deal(base[c.key],right,'test',20).seed)
                for plan in c.choices(right):
                    self.assertLessEqual(len(set(c.hand)),4)
                    hand=deal.order[0].copy()
                    previous=-1
                    for tick,side,card,x,y in (*cue,*plan):
                        self.assertLess(previous,tick)
                        previous=tick
                        if not side:
                            self.assertIn(card,hand[:4],(c.key,plan))
                            hand[hand.index(card)]=hand.pop(4)
                            hand.append(card)

    def test_bait_prefix_is_itself_an_executable_reserved_plan(self):
        from hog_engine import skillbook
        self.assertTrue(hasattr(skillbook,'refined'))
        book={c.key:c for c in skillbook.refined()}
        for right in (False,True):
            bait=book['save-log'].public(right)
            self.assertEqual(bait[0][2],'goblin-gang')
            self.assertEqual(bait[-1][2],'goblin-barrel')
            self.assertEqual({m[2] for m in bait[1:-1]},{t.E,t.I})
            self.assertIn(bait[1:-1],book['gang'].choices(right))
            self.assertTrue(all(t.L not in [m[2] for m in plan] for plan in
                                book['barrel-free'].choices(right)))

    def test_lane_clock_accounts_for_spawn_distance_before_checking_cost(self):
        history=[(200,1,'hog-rider',1,19)]
        key=t.visible([(0,1,'hog-rider',1,17)])
        model=t.fit([(key,[(0,((25,0,2,3,10),(30,0,4,3,10))),(1000,())])])
        self.assertTrue(hasattr(t,'arrival_response'))
        self.assertEqual(t.arrival_response(model,history,[2,4,1,7],22000,{'hog-rider':10}),
                         ((245,0,2,3,10),(250,0,4,3,10)))
        self.assertEqual(t.arrival_response(model,history,[2,4,1,7],20000,{'hog-rider':10}),())
        self.assertIsNone(t.arrival_response(model,[(200,1,'hog-rider',2,19)],[2,4],70000,{'hog-rider':10}))
        self.assertIsNone(t.arrival_response(model,[(0,1,'bats',1,17),*history],[2,4],70000,{'hog-rider':10}))
        self.assertIsNone(t.arrival_response(model,history,[2,4],70000,{}))

    def test_reservation_keeps_log_for_possible_barrel_without_peeking(self):
        h=[(71,1,'goblin-gang',3,17)]
        model=t.fit([(t.visible(h),[(0,((21,0,t.L,3,7),)),
                  (1,((30,0,t.E,3,11),(62,0,t.I,4,11))),(2,())])])
        self.assertTrue(hasattr(t,'reserved_response'))
        self.assertEqual(t.reserved_response(model,h,[2,5,7,0],76020,[t.L]),
                         ((101,0,5,3,11),(133,0,2,4,11)))
        self.assertEqual(t.reserved_response(model,h,[1,5,7,0],76020,[t.L]),())
        self.assertEqual(t.reserved_response(model,h,[2,5,7,0],76020,[]),((92,0,7,3,7),))
        self.assertIsNone(t.reserved_response(model,[(0,1,'hog-rider',1,17),*h],[2,5,7,0],76020,[]))

    def test_only_complete_two_seat_evidence_receives_credit_for_pig_push(self):
        self.assertTrue(hasattr(review,'assisted'))
        pair=dict(plan=[[20,0,5,2,14],[26,0,0,1,14]],bare=[False,False],bypass=[True,True])
        self.assertTrue(review.assisted(pair))
        for change in [dict(bare=[]),dict(bare=[True,False]),dict(bypass=[False,True]),
                       dict(plan=[[26,0,0,1,14]]),dict(plan=[[20,0,5,2,14],[26,0,0,16,14]])]:
            self.assertFalse(review.assisted({**pair,**change}))

    def test_incomplete_action_coverage_cannot_win_a_two_round_fit(self):
        empty=()
        tap=((25,0,4,3,10),)
        model=t.fit([('x',[(2,empty),(0,tap)]),('x',[(3,empty)])])
        self.assertEqual(t.choose(model,'x',[4,2],76020),())

    def test_prevent_spurious_context_fallback_when_scoring_exact_cue(self):
        cue=[(0,1,'royal-giant',3,25),(140,1,'hunter',3,17)]
        model=t.fit([(t.visible(cue[-1:]),[(0,((21,0,5,3,12),))])])
        self.assertIsNone(t.transfer(model,cue,[5],76020))


if __name__=='__main__':
    unittest.main()

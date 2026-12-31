import unittest
from hog_engine import tactics as t


class Sequences(unittest.TestCase):
    def test_log_window_is_local_to_a_tile_and_preserves_better_scores(self):
        from hog_engine.tactic_series import prefer_log_margin
        def log(at,x=1,score=180):
            return [score,[[at,0,t.L,x,1]]]
        samples=[log(40),log(42),log(44),log(46),log(48,score=190),
                 log(42,2),log(44,2),log(48,2),log(50,2)]
        original=samples.copy()
        ranked=prefer_log_margin({'key':samples})['key']
        self.assertEqual(ranked[0],log(44))
        self.assertEqual(samples,original)
        self.assertEqual(prefer_log_margin({'key':samples+[log(60,score=179)]})['key'][0],
                         log(60,score=179))
        for rows in ([log(40),log(40)], [[0,[]]], [[1,[[1,0,t.E,1,1]]]]):
            with self.assertRaises(ValueError):
                prefer_log_margin({'key':rows})
        with self.assertRaises(ValueError):
            prefer_log_margin({'key':samples},0)

    def test_barrel_timing_depends_on_observed_opener_but_is_pooled_over_delays(self):
        from hog_engine import tactic_series as s
        prior=[(0,1,'goblin-gang',14,17),(21,0,t.E,14,11),(69,0,t.S,15,11)]
        edge=(81,1,'goblin-barrel',16,4)
        key=s.gang_follow_key([*prior,edge])
        self.assertIsNotNone(key)
        table={key:[[0,[[46,0,t.L,16,1]]]]}
        for offset in (75,83,117,145):
            history=[*prior,(offset,*edge[1:])]
            self.assertEqual(s.gang_follow_key(history),key)
            self.assertEqual(s.decide({},history,[t.L],22000,True,table),((offset+46,0,t.L,16,1),))
            self.assertFalse(s.decide({},history,[t.L],22000,False,table))
            self.assertFalse(s.decide({},history,[t.L],10000,True,table))
        for h in ([edge],[*prior,(86,1,'goblin-barrel',1,4)],[*prior,(146,*edge[1:])],
                  [*prior[:2],(70,0,t.S,15,11),edge],[prior[0],prior[2],prior[1],edge]):
            self.assertFalse(s.decide({},h,[t.L],30000,True,table))

    def test_double_cannon_checks_the_visible_draw_and_actual_cycle(self):
        from hog_engine import tactic_scout as scout
        case=scout.balloon()
        self.assertEqual(case.mode,'activate')
        hand=[t.C,t.S,t.E,t.I]
        for r in (False,True):
            order=t.deal(case,r,'train',0).order[0]
            self.assertEqual(set(order[:4]),set(hand))
            self.assertEqual(order[4],t.L)
        cue=case.public(False)
        key=t.visible(cue)
        a=cue[-1][0]
        first=case.choices(False)[1]
        moves=[(at-a,*m) for at,*m in first]
        model={key:[[0,moves],[1,[]]]}
        self.assertEqual(t.cannon_cycle(model,cue,hand,t.L,100000),first)
        self.assertEqual(t.cannon_cycle(model,cue,hand,t.F,100000),())
        self.assertEqual(t.cannon_cycle(model,cue,hand,t.L,0),())
        for alteration in (moves[:-2]+moves[-1:],moves[:-1]+[(200,0,t.H,8,6)],
                           moves[:-1]+[(moves[-2][0]+1,0,t.C,8,6)]):
            self.assertIsNone(t.cannon_cycle({key:[[0,alteration]]},cue,hand,t.L,100000))

    def test_opener_is_optional_must_be_playable_and_cannot_override_log_release(self):
        from hog_engine import tactic_series as s
        gang=(31,1,'goblin-gang',14,17)
        barrel=(115,1,'goblin-barrel',16,4)
        k=t.visible([gang])
        normal={k:[[0,[[24,0,t.S,14,11]]]],
                t.visible([barrel]):[[0,[[42,0,t.L,15,2]]]]}
        follow={k:[[0,[[19,0,t.L,14,7]]],[1,[[21,0,t.E,14,13],[53,0,t.I,13,11]]]],
                t.visible([barrel]):[[0,[[44,0,t.L,16,1]]]]}
        hand=[t.E,t.S,t.L,t.I]
        self.assertEqual(s.decide(normal,[],hand,76020,True,follow),())
        for missing in (t.I,t.L):
            self.assertEqual(s.decide(normal,[gang],set(hand)-{missing},76020,True,follow),((55,0,t.S,14,11),))
        self.assertEqual(s.decide(normal,[gang],hand,10000,True,follow),((55,0,t.S,14,11),))
        first=s.decide(normal,[list(gang)],hand,76020,True,follow)
        self.assertEqual(first,((52,0,t.E,14,13),(84,0,t.I,13,11)))
        self.assertEqual(s.decide(normal,[gang,*first,barrel],hand,76020,True,follow),((157,0,t.L,15,2),))
        self.assertEqual(s.decide(normal,[gang],hand,76020,True,{}),((55,0,t.S,14,11),))

    def test_scout_has_fixed_hands_and_rejects_damaged_or_unresolved_seats(self):
        from hog_engine import tactic_scout as scout
        cards=list(scout.options())
        for c in cards:
            self.assertTrue(len(c.hand)==4 and all(k in c.hand for p in c.plans for _,k,_,_ in p))
            self.assertTrue(all(all(a[0]<b[0] for a,b in zip(p,p[1:])) for p in c.plans))
            self.assertNotEqual(t.deal(c,False,'dev',0).seed,t.deal(c,False,'test',0).seed)
        gang,drill,_,king=cards[:4]
        self.assertTrue(all({m[1] for m in p}=={t.S,t.E} for p in gang.plans))
        self.assertTrue(all(t.L not in {m[1] for m in p} for p in drill.plans))
        self.assertFalse(scout.good(gang,[(0,0,0),(130,0,0)],[[],[]]))
        self.assertFalse(scout.good(drill,[(41,0,0)]*2,[[1],[]]))
        self.assertTrue(scout.good(drill,[(41,0,0)]*2,[[],[]]))
        self.assertFalse(scout.good(drill,[(41,0,0),(233,0,0)],[[],[]]))
        self.assertFalse(scout.good(king,[(102,0,1),(0,0,0)],[[],[]]))

    def test_sequence_training_uses_the_reserved_opener_without_peeking(self):
        from hog_engine import tactic_series as series
        event=(0,1,'goblin-gang',14,17)
        key=t.visible([event])
        hand=[t.E,t.I,t.S,t.L]
        normal={key:[[0,[[21,0,t.L,14,7]]],[1,[[40,0,t.E,13,12],[72,0,t.I,14,12]]]]}
        trained={key:[[1,[[40,0,t.E,14,13],[72,0,t.I,13,11]]]]}
        self.assertEqual(series.decide(normal,[event],hand,76020,True,trained),
                         ((40,0,t.E,14,13),(72,0,t.I,13,11)))
        self.assertEqual(series.decide(normal,[event],hand,76020,False,trained),((21,0,t.L,14,7),))
    def test_forced_pressure_preserves_rank_and_lane_of_the_hog_not_its_support(self):
        import importlib.util
        self.assertIsNotNone(importlib.util.find_spec('hog_engine.tactic_pressure'))
        from hog_engine import tactic_pressure as p
        actions=[[0,[]],[1,[[10,0,t.H,1,12]]],[2,[[5,0,t.I,3,14],[10,0,t.H,16,14]]],
                 [3,[[10,0,t.H,3,14]]]]
        self.assertEqual(p.only_same({'k':actions},'k',False)['k'],actions[1::2])
        self.assertEqual(p.only_same({'k':actions},'k',True)['k'],actions[2:3])
    def test_ice_golem_assist_also_needs_both_unassisted_runs_to_fail(self):
        from hog_engine import tactic_review as r
        row=dict(bypass=[True,True],bare=[False,False],plan=[[23,0,t.I,15,13],[30,0,t.H,17,12]])
        self.assertTrue(r.assisted(row))
        self.assertFalse(r.assisted(dict(row,bare=[False,True])))
        self.assertFalse(r.assisted(dict(row,plan=[[23,0,t.I,2,13],row['plan'][1]])))

    def test_attack_selection_has_the_same_hand_and_both_lanes_every_time(self):
        from hog_engine import skillbook
        self.assertTrue(hasattr(skillbook,'pressure'))
        cases=skillbook.pressure()
        self.assertEqual(len(cases),5)
        self.assertEqual(len({c.cue for c in cases}),5)
        for c in cases:
            self.assertEqual(c.mode,'attack')
            self.assertEqual(set(c.hand),{t.H,t.S,t.E,t.I})
            self.assertTrue(all(p[-1][1]==t.H for p in c.plans))
            self.assertTrue(any(len(p)==1 and p[-1][2]>8 for p in c.plans))
            self.assertTrue(any(len(p)==1 and p[-1][2]<9 for p in c.plans))
            self.assertTrue(any(len(p)==2 and p[0][1]==t.I for p in c.plans))
            for r in (False,True):
                self.assertGreaterEqual(t.deal(c,r,'test',70).seed,1960000000)

    def test_rotation_can_play_only_the_redrawn_card_in_slot_five(self):
        self.assertTrue(hasattr(t,'rotation_response'))
        hist=[(0,0,t.H,1,14),(21,1,'cannon',6,21)]
        hand=[t.S,t.E,t.I,t.L]
        key=t.visible(hist)
        moves=[[24,0,t.S,8,6],[54,0,t.E,3,14],[89,0,t.I,3,14],[137,0,t.L,3,14],[343,0,t.H,16,14]]
        model={key:[[0,moves],[100,[]]]}
        self.assertEqual(t.rotation_response(model,hist,hand,39758)[-1],(364,0,t.H,16,14))
        self.assertEqual(t.rotation_response(model,hist,hand,21000),())
        self.assertEqual(t.rotation_response(model,hist,[t.S,t.M,t.I,t.L],39758),())
        for card in (t.L,t.M):
            bad=moves[:-1]+[[343,0,card,16,14]]
            self.assertEqual(t.rotation_response({key:[[0,bad],[5,[]]]},hist,hand,39758),())
        self.assertIsNone(t.rotation_response(model,hist[:1],hand,39758))

    def test_second_log_only_applies_on_the_observed_bridge_sequence(self):
        self.assertTrue(hasattr(t,'follow_barrel'))
        first=(0,1,'hog-rider',3,17)
        cannon=(20,0,t.C,8,11)
        second=(102,1,'goblin-barrel',1,4)
        table={t.visible([second]):[[0,[[33,0,t.L,2,3]]]]}
        self.assertEqual(t.follow_barrel(table,[first,cannon,second],[t.L],30000),((135,0,t.L,2,3),))
        for h in ([second],[first,second],[first,cannon,(102,1,'goblin-barrel',16,4)],
                  [(0,1,'goblin-gang',3,17),cannon,second]):
            self.assertIsNone(t.follow_barrel(table,h,[t.L],30000))
        self.assertIsNone(t.follow_barrel(table,[first,cannon,second],[t.L],7000))

    def test_first_wave_is_invariant_to_unseen_second_tap(self):
        from hog_engine import skillbook
        self.assertTrue(hasattr(skillbook,'series'))
        cases=skillbook.series()
        self.assertEqual(len(cases),8)
        for c in cases:
            self.assertEqual(len(c.cue),2)
            self.assertTrue(all(isinstance(k,str) for _,k,x,y in c.cue))
            self.assertEqual(c.cue[1][1],'goblin-barrel')
            self.assertIn(t.L,c.hand)
            self.assertEqual(c.hand,next(s.hand for s in cases if s.cue[0]==c.cue[0]))
            self.assertFalse(c.plans)
            for r in (False,True):
                self.assertIn(t.L,t.deal(c,r,'test',51).order[0][:4])
    def test_advanced_topics_keep_original_cues_and_separate_bare_hog_controls(self):
        from hog_engine import skillbook as b
        self.assertTrue(hasattr(b,'advanced'))
        original={c.key:c for c in b.refined()}
        new={c.key:c for c in b.advanced()}
        seen=set()
        for key,c in new.items():
            if key in original:
                self.assertEqual(c.cue,original[key].cue)
                self.assertEqual(c.hand,original[key].hand)
            for r in (False,True):
                state=t.visible(c.public(r))
                self.assertNotIn(state,seen)
                seen.add(state)
                self.assertIn(c.cue[-1][1],c.enemy)
        self.assertEqual({18,19,20,21,22},{c.cue[0][-1] for c in new.values()
                         if len(c.cue)==1 and c.cue[0][1]=='royal-giant' and c.cue[0][-1]>17})
        c=new['push-tech']
        self.assertEqual(c.mode,'push')
        self.assertTrue(any(len(p)==2 and p[-1:] in c.plans for p in c.plans))
        for key in ('drill','drill-back'):
            self.assertTrue(any(sum(t.COST[k] for a,k,x,y in p)==3 and p[0][0]>=70 for p in new[key].plans))
    def test_live_reaction_reserves_log_only_until_a_barrel_is_seen(self):
        self.assertTrue(hasattr(t,'wave_response'))
        gang=(0,1,'goblin-gang',14,17)
        barrel=(92,1,'goblin-barrel',3,6)
        left=(0,1,'goblin-barrel',3,6)
        model={t.visible([gang]):[[0,[[21,0,t.L,14,7]]],[5,[[40,0,t.E,13,12],[72,0,t.I,14,12]]]],
               t.visible([left]):[[0,[[42,0,t.L,3,4]]]]}
        hand=(t.E,t.L,t.I,t.S)
        first=t.wave_response(model,gang,hand,76020,save_log=True)
        self.assertEqual(first,((40,0,t.E,13,12),(72,0,t.I,14,12)))
        self.assertEqual(t.wave_response(model,gang,hand,76020,save_log=False),((21,0,t.L,14,7),))
        self.assertEqual(t.wave_response(model,barrel,hand,76020,save_log=True),((134,0,t.L,3,4),))
        self.assertIsNone(t.wave_response(model,barrel,(t.E,t.S),76020,save_log=True))
        self.assertIsNone(t.wave_response(model,(92,0,t.H,3,6),hand,76020,save_log=True))

    def test_live_cycle_stops_on_unknown_draws_short_mana_or_a_recycled_counter(self):
        self.assertTrue(hasattr(t,'can_outcycle'))
        visible=[(0,0,t.H,1,14),(21,1,'cannon',6,21),(45,0,t.S,8,6),(75,0,t.E,3,14),
                 (110,0,t.I,3,14),(158,0,t.L,3,14),(343,1,'knight',3,27)]
        self.assertTrue(t.can_outcycle(visible,[t.H,t.C,t.M,t.F],40000,'cannon'))
        self.assertFalse(t.can_outcycle(visible,[t.H,t.C,t.M,t.F],39999,'cannon'))
        self.assertFalse(t.can_outcycle(visible,[t.S,t.C,t.M,t.F],40000,'cannon'))
        self.assertFalse(t.can_outcycle(visible[:-2],[t.H],40000,'cannon'))
        self.assertFalse(t.can_outcycle(visible+[(351,1,'bats',4,20),(360,1,'skeletons',1,18),
                                              (370,1,'the-log',5,16)],[t.H],50000,'cannon'))
        self.assertFalse(t.can_outcycle(visible[2:],[t.H],50000,'cannon'))
        self.assertFalse(t.can_outcycle(visible,[t.H],50000,'tesla'))
        self.assertFalse(t.can_outcycle(visible+[(360,0,t.H,1,14)],[t.H],40000,'cannon'))

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from hog_engine import (tactic_reserve as reserve, tactics as t, tactic_series as series,
                        skillbook, tactic_recheck as recheck, tactic_king as king)


class ReserveTraining(unittest.TestCase):
    def test_visible_first_hands_have_no_bucket_information(self):
        self.assertEqual(len(set(reserve.neighbourhood())),420)
        for (a,e,_,_),(b,s,_,_) in reserve.neighbourhood():
            self.assertEqual((e,s),(t.E,t.S))
            self.assertTrue(0<a<b<min(reserve.GAPS))
        self.assertTrue(set(range(75,91))<=set(reserve.GAPS))

    def test_worst_seat_or_a_surviving_enemy_vetoes_a_plan(self):
        empty=[[],[]]
        zero=[[0,0,0],[0,0,0]]
        self.assertTrue(reserve.clean((zero,empty)))
        for scores,enemies in ((zero,[[],[1]]),([[130,0,0],zero[1]],empty),
                               ([zero[0],[130,0,0]],empty)):
            self.assertFalse(reserve.clean((scores,enemies)))
        for scores,enemies in ((zero[:1],empty), (zero,None),([[0,0],zero[1]],empty)):
            with self.assertRaises(ValueError):
                reserve.clean((scores,enemies))

    def test_missing_opposite_lane_cannot_change_the_prior(self):
        with patch.object(reserve,'train_lane',side_effect=[[('a','b')],[]]):
            self.assertIsNone(reserve.fit(None,{},{}))

    def test_opener_is_shared_and_chosen_by_number_of_clean_followups(self):
        c=skillbook.series()[1]
        table={}
        lanes=[]
        for side in (False,True):
            def x(col):
                return t.reflect(col,side)
            key=t.visible(c.public(side)[:1])
            old=((21,0,t.E,x(3),11),(69,0,t.S,x(2),11))
            new=(old[0],(68,0,t.S,x(2),11))
            table[key]=[[180,list(map(list,old))]]
            action=(44,0,t.L,x(1),1)
            lanes.append([(old,action),(new,action),(new,(46,0,t.L,x(2),2))])
        frozen=json.dumps(table)
        with patch.object(reserve,'train_lane',side_effect=lanes):
            fitted=reserve.fit(None,{},table)
        self.assertEqual(json.dumps(table),frozen)
        for side in (False,True):
            a,b=c.public(side)
            plan,move=lanes[side][1]
            hand=t.deal(c,side,'test',5).order
            for gap in (75,77,88,97,145):
                result=series.expected({},(a,(gap,*b[1:])),hand,True,fitted)
                self.assertEqual(result,[plan,((gap+move[0],*move[1:]),)])

    def test_trial_cannot_reuse_different_plans_or_deal(self):
        course=skillbook.series()[1]
        deal=t.deal(course,False,'train',40)
        with TemporaryDirectory() as temp:
            path=Path(temp)
            with self.assertRaisesRegex(ValueError,'不完整'):
                reserve._trial(path,course,False,deal,None,[()])
            (path/f'{deal.seed}.json').write_text(json.dumps(
                dict(seed=deal.seed,rows=[],stamp='another pool')),'utf8')
            with self.assertRaisesRegex(ValueError,'候选变化'):
                reserve._trial(path,course,False,deal,None,[()])

    def test_new_deals_are_disjoint_from_all_previous_series_hands(self):
        old=[i for _,start,gaps in recheck.HISTORY for i in range(start,start+len(gaps))]
        self.assertEqual(len(old),len(set(old)))
        fresh=range(recheck.NEW_START,recheck.NEW_START+len(recheck.NEW_GAPS))
        self.assertFalse(set(old+[50,51,52]).intersection(fresh))
        timings={g for _,_,gaps in recheck.HISTORY for g in gaps}
        self.assertEqual(timings|set(recheck.NEW_GAPS),set(range(75,146)))

    def test_full_training_covers_all_delays_and_only_unused_train_ids(self):
        self.assertEqual(len(reserve.EXTRA_GAPS),len(set(reserve.TRAIN_IDS)))
        self.assertFalse(set(reserve.GAPS)&set(reserve.EXTRA_GAPS))
        self.assertEqual(set(reserve.GAPS+reserve.EXTRA_GAPS),set(range(75,146)))
        self.assertFalse(set(reserve.TRAIN_IDS)&set([*range(12),*range(20,31),*range(40,62)]))
        self.assertTrue(set(reserve.TRAIN_IDS)<=set(range(100)))

    def test_complete_ranks_by_tolerance_and_rejects_one_bad_seat(self):
        op=((21,0,t.E,3,11),(69,0,t.S,2,11))
        alt=((19,0,t.E,3,11),op[1])
        covers=(50,0,t.L,2,3)
        narrow=(44,0,t.L,1,1)
        pool=[(alt,narrow)]*4+[(alt,covers),(op,covers)]
        self.assertEqual(reserve.ranked(pool),[(op,covers),(alt,covers),(alt,narrow)])
        deals=[]
        def sample(path,case,right,deal,conn,plans):
            moves,=plans
            self.assertEqual(deal,t.deal(case,right,'train',deal.seed%100))
            self.assertEqual(moves[2],case.public(right)[-1])
            self.assertEqual(moves[-1][0],moves[2][0]+50)
            deals.append(moves[2][0])
            fail=moves[:2]==op and moves[2][0]==92
            return [([[0,0,0],[130 if fail else 0,0,0]],[[],[]])]
        with patch.object(reserve,'_trial',side_effect=sample):
            selected=reserve.complete(Path('.'),False,pool)
        self.assertEqual(selected,[(alt,covers)])
        self.assertEqual(deals,[91,92,*reserve.EXTRA_GAPS])

    def test_activation_courses_keep_taps_legal_and_distinct(self):
        seen=set()
        for c in king.options():
            self.assertNotIn(c.key,seen)
            seen.add(c.key)
            self.assertEqual(c.mode,'activate')
            self.assertEqual(len(c.plans),len(set(c.plans)))
            self.assertEqual(len(set(c.hand)),4)
            d=t.deal(c,False,'dev',0)
            if c.key=='king-loon':
                self.assertEqual(d.order[0][4],t.L)
            for moves in c.plans:
                self.assertTrue(all(0<=x<18 and 0<=y<32 and 0<a<c.duration-c.cue[-1][0]
                                    for a,k,x,y in moves))
                self.assertTrue(all(a[0]<b[0] for a,b in zip(moves,moves[1:])))
                if c.key=='king-loon':
                    self.assertEqual([k for _,k,*_ in moves],[t.C,t.S,t.E,t.I,t.L,t.C])
                else:
                    self.assertTrue({k for _,k,*_ in moves}.issubset(c.hand))

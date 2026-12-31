import unittest
from dataclasses import replace

from hog_engine import tactic_combos as cb, tactic_coverage as coverage
from hog_engine import tactic_hands as hands, tactic_redraw as redraw, tactics as t


class RevealPolicy(unittest.TestCase):
    def setUp(self):
        self.event=(10,1,'balloon',3,17)
        self.hand=(t.S,t.H,t.L,t.F)
        self.draw=t.I
        self.key=t.visible([self.event])
        self.prefix=[[4,0,t.S,3,11],[9,0,t.I,3,11]]
        self.rows=[]
        self.table={self.key:self.rows}
        self.add(0,self.prefix+[[25,0,t.C,9,12]])
        self.add(0,self.prefix+[[25,0,t.M,2,10]])
        self.add(384,self.prefix+[[40,0,t.E,3,11]])
        self.add(384,[[30,0,t.F,3,12]])

    def add(self,loss,moves):
        cost=sum(t.COST[k] for _,_,k,_,_ in moves)
        self.rows.append([[False,loss,loss,cost,len(moves)],moves])

    def choose(self,raw=76020):
        return redraw.start(self.table,self.event,self.hand,self.draw,raw)

    def test_one_tap_before_evidence_and_real_draw_after(self):
        response=self.choose()
        self.assertIsInstance(response,redraw.Pending)
        self.assertEqual(response.first,(14,0,t.S,3,11))
        hand=[t.I,t.H,t.L,t.F]
        for draw in (t.C,t.M,t.E):
            moves=response.continue_with(hand,draw,66910)
            self.assertEqual(moves[0],(19,0,t.I,3,11))
            self.assertEqual(moves[-1][2],draw)
        for draw in (t.S,t.H,t.I,True,9):
            self.assertIsNone(response.continue_with(hand,draw,66910))
        self.assertIsNone(response.continue_with(self.hand,t.C,66910))
        self.assertIsNone(response.continue_with(hand,t.M,10000))

    def test_no_cherry_picking_missing_or_bad_outcome(self):
        last=self.rows.pop(2)
        fixed=((40,0,t.F,3,12),)
        self.assertEqual(self.choose(),fixed)
        self.rows.append(last)
        last[0][1]=385
        self.assertEqual(self.choose(),fixed)
        last[0][1]=384
        self.assertIsInstance(self.choose(),redraw.Pending)
        self.assertIsNone(self.choose(100))

    def test_sixth_card_is_not_in_hand_during_refill(self):
        self.assertIsInstance(self.choose(),redraw.Pending)
        self.rows[0][1][-1][0]=24
        self.assertEqual(self.choose(),((40,0,t.F,3,12),))
        self.rows[0][1][-1][0]=25
        self.assertIsInstance(self.choose(),redraw.Pending)

    def test_no_use_of_hidden_card_on_second_tap_or_replaying_spent_card(self):
        self.rows.clear()
        for k in (t.C,t.E,t.M):
            self.add(0,[self.prefix[0],[16,0,k,3,9]])
        self.add(0,self.prefix+[[20,0,t.S,3,9]])
        self.add(0,self.prefix+[[20,0,t.I,3,9]])
        self.add(0,self.prefix+[[8,0,t.L,3,9]])
        self.assertIsNone(self.choose())

    def test_static_suffix_returns_without_preview(self):
        self.rows.clear()
        self.add(0,self.prefix)
        self.assertEqual(self.choose(),((14,0,t.S,3,11),(19,0,t.I,3,11)))


class DrawCoverage(unittest.TestCase):
    def test_same_four_for_both_lanes_and_four_disjoint_draws(self):
        seeds=set()
        for base,topic in coverage.topics():
            rows=[]
            for batch in coverage.batches(topic):
                for index,hand in enumerate(hands.HANDS):
                    for side in (False,True):
                        d=coverage.draw_deal(batch,side,index)
                        self.assertEqual(sorted(d.order[0]),list(range(8)))
                        self.assertEqual(tuple(sorted(d.order[0][:4])),hand)
                        self.assertEqual(d.order[0],coverage.draw_deal(batch,not side,index).order[0])
                        self.assertNotIn(d.seed,seeds)
                        seeds.add(d.seed)
                        if topic==batch:
                            self.assertEqual(d,hands.test_deal(topic,side,index))
                        rows.append(dict(right=side,hand=hand,draw=d.order[0][4]))
            coverage.complete(rows)
            with self.assertRaises(ValueError):
                coverage.complete(rows[:-1]+rows[:1])
        self.assertEqual(len(seeds),2800)

    def test_training_options_have_distinct_seeds_and_legal_structure(self):
        seeds=set()
        for topic in [*(x[1] for x in cb.courses()),*cb.reveal_courses()]:
            self.assertEqual(len(set(topic.plans)),len(topic.plans))
            for n,group in enumerate(hands.groups(topic)):
                for plan in group.plans:
                    self.assertEqual(len(plan),len({m[1] for m in plan}))
                    self.assertTrue(all(a[0]<b[0] for a,b in zip(plan,plan[1:])))
                    self.assertTrue(all(k in group.hand for _,k,x,y in plan))
                for side in (False,True):
                    for i in (0,1):
                        seed=t.deal(group,side,'train',n*2+i).seed
                        self.assertNotIn(seed,seeds)
                        seeds.add(seed)

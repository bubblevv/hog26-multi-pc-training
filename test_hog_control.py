import unittest
from itertools import permutations

from hog_engine import tactic_redraw as rd, tactics as t
from hog_engine import tactic_control as ctl, tactic_cycle as cy, tactic_branches as branches


class OpeningControl(unittest.TestCase):
    def setUp(self):
        self.event=(17,1,'royal-giant',3,17)
        self.rows=[]
        self.hand=(t.E,t.S,t.L,t.H)
        self.draw=t.I
        self.after=(t.S,t.L,t.H,t.I)
        self.prefix=((2,0,t.E,3,12),(9,0,t.S,3,14))
        for k in (t.C,t.M,t.F):
            self.put((*self.prefix,(23,0,k,7,10),(55,0,t.L,3,12)))

    def put(self,moves):
        self.rows.append([[False,0,0,sum(t.COST[m[2]] for m in moves),len(moves)],moves])

    def start(self,**kw):
        return rd.start({t.visible([self.event]):self.rows},self.event,
                        kw.pop('hand',self.hand),self.draw,76020,**kw)

    def test_only_visible_cards_after_first_tap(self):
        self.assertIsNone(self.start())
        action=self.start(depth=4)
        self.assertIsInstance(action,rd.Pending)
        self.assertEqual(action.first,(19,0,t.E,3,12))
        for hand in permutations(self.hand):
            self.assertEqual(self.start(depth=4,hand=hand),action)
        for k in (t.C,t.M,t.F):
            moves=action.continue_with(self.after,k,66554)
            self.assertEqual([m[2] for m in moves],[t.S,k,t.L])
            self.assertEqual(moves[1][0],40)
        self.assertIsNone(action.continue_with(self.after,t.C,32000))
        self.assertIsNone(action.continue_with(self.after,t.E,66554))
        self.assertIsNone(action.continue_with(self.after[:3],t.M,66554))
        self.assertIsNone(self.start(depth=4,hand=(t.E,t.S,t.L,False)))
        self.assertIsNone(self.start(depth=5))

    def test_no_double_spending_or_hidden_seventh(self):
        self.rows.clear()
        for k in (t.C,t.M,t.F):
            for j in (k,t.E,t.S,t.M,t.C,t.F):
                self.put((*self.prefix,(23,0,k,7,10),(55,0,j,3,12)))
        self.assertIsNone(self.start(depth=4))

    def test_sixth_on_last_tap_respects_refill(self):
        self.rows.clear()
        for k in (t.C,t.M,t.F):
            self.put((*self.prefix,(19,0,t.L,3,12),(23,0,k,7,10)))
        self.assertIsInstance(self.start(depth=4),rd.Pending)
        self.assertIsNone(self.start(depth=4,refill=21))
        self.rows.pop()
        self.assertIsNone(self.start(depth=4))

    def test_protect_every_reveal_even_if_worst_case_improves(self):
        # The first policy loses 980 only when drawing F. The new one
        # concedes just 490 but does so against C, a previously clean case.
        self.rows[2][0][1:3]=[980,980]
        for k in (t.C,t.M,t.F):
            self.put(((2,0,t.S,3,14),(9,0,t.E,3,12),(23,0,k,7,10)))
        self.rows[3][0][1:3]=[490,490]
        self.assertEqual(self.start(depth=4).first[2],t.S)
        self.assertEqual(self.start(depth=4,added=[3,4,5]).first[2],t.E)
        self.rows[3][0][1:3]=[0,0]
        self.assertEqual(self.start(depth=4,added=[3,4,5]).first[2],t.S)

    def test_new_candidates_can_be_paid_and_scheduled(self):
        table={t.visible(c.public(right)):[] for c in ctl.h.courses() for right in (False,True)}
        seen=set()
        for generate in (ctl.courses,cy.courses):
            for c in generate(dict(hands=table)):
                self.assertEqual(len(set(c.plans)),len(c.plans))
                self.assertGreater(len(c.plans),0)
                for p in c.plans:
                    self.assertTrue(ctl.affordable(p))
                    self.assertEqual(len(p),len({m[1] for m in p}))
                    self.assertTrue(all(1<=a<c.duration and k in range(8) and 0<=x<18
                                        and 0<=y<(32 if k==t.F else 15)
                                        for a,k,x,y in p))
                for i,g in enumerate(ctl.h.groups(c)):
                    for split,first,count in (('train',2*i,2),('dev',i,1)):
                        for right in (False,True):
                            for j in range(first,first+count):
                                seed=t.deal(g,right,split,j).seed
                                self.assertNotIn(seed,seen)
                                seen.add(seed)
        self.assertFalse(ctl.affordable(((3,t.M,3,12),(22,t.F,3,12))))
        self.assertTrue(ctl.affordable(((3,t.M,3,12),(23,t.F,3,12))))
        self.assertFalse(ctl.affordable(((3,t.E,3,12),(3,t.L,3,12))))


class BranchDeals(unittest.TestCase):
    def test_holdout_orders_are_complete_and_paired(self):
        seeds=set()
        for _,topic in branches.related():
            for index,hand in enumerate(ctl.h.HANDS):
                tail=set(range(8))-set(hand)
                orders=set()
                for b in range(12):
                    _,left=branches.new_deal(topic,False,index,b)
                    _,right=branches.new_deal(topic,True,index,b)
                    for d in (left,right):
                        self.assertNotIn(d.seed,seeds)
                        seeds.add(d.seed)
                        self.assertEqual(sorted(d.order[0]),list(range(8)))
                        self.assertEqual(tuple(sorted(d.order[0][:4])),hand)
                    self.assertEqual(left.order[0],right.order[0])
                    orders.add(tuple(left.order[0][4:6]))
                self.assertEqual(orders,set(permutations(tail,2)))
        self.assertEqual(len(seeds),4*70*12*2)

    def test_audit_catches_hidden_draw_and_incomplete_coverage(self):
        rows=[dict(hand=[0,1,2,3],draw=4,right=side,sixth=card,
                   seed=10*side+card,first=dict(old=[],new=[2,0,1,3,10]))
              for side in (False,True) for card in (5,6,7)]
        self.assertEqual(branches.check_groups(rows),1)
        with self.assertRaises(ValueError):
            branches.check_groups(rows[:-1])
        rows[1]['first']['new'][0]+=1
        with self.assertRaises(ValueError):
            branches.check_groups(rows)

    def test_protected_policy_cannot_drop_old_measurements(self):
        old=dict(hands={'x':[[[False,0],[[3,0,1,3,13]]]]})
        new=dict(hands={'x':[[[False,0],[[2,0,1,3,13]]],*old['hands']['x']]})
        self.assertEqual(branches.protect(old,new)['added_openings'],{'x':[0]})
        with self.assertRaises(ValueError):
            branches.protect(new,old)

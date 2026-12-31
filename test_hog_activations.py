import copy
import unittest

from hog_engine import tactic_activation as a, tactic_scout, tactics as t
from hog_engine.native_duel import TOWERS_16


class Activation(unittest.TestCase):
    def setUp(self):
        self.plan=tactic_scout.balloon().choices(False)[1]
        self.hit=dict(hp=[TOWERS_16[0]-200,*TOWERS_16[1:],*TOWERS_16],end=810)
        self.safe=dict(hp=TOWERS_16*2,end=810)
        self.row=dict(plan=self.plan,pair=[self.hit,self.hit],remaining=[[],[]])
        self.compare={key:dict(plan=plan,pair=[self.safe,self.safe],remaining=[[],[]])
                      for key,plan in a.controls(self.plan).items()}

    def test_needs_second_cannon_on_both_seats(self):
        self.assertTrue(a.certify(self.row,self.compare))
        for name in ('one','cycle'):
            for seat in (0,1):
                comparison=copy.deepcopy(self.compare)
                comparison[name]['pair'][seat]=self.hit
                self.assertFalse(a.certify(self.row,comparison))

    def test_cannot_call_king_only_if_princess_hit_dead_king_or_enemy_left(self):
        for slot in (1,2):
            damaged=copy.deepcopy(self.hit)
            damaged['hp'][slot]-=1
            self.assertFalse(a.certify(dict(self.row,pair=[self.hit,damaged]),self.compare))
        dead=copy.deepcopy(self.hit)
        dead['hp'][0]=0
        self.assertFalse(a.certify(dict(self.row,pair=[dead,self.hit]),self.compare))
        self.assertFalse(a.certify(dict(self.row,remaining=[[],[26000006]]),self.compare))

    def test_controls_preserve_the_real_timing_and_spend(self):
        for right in (False,True):
            plan=tactic_scout.balloon().choices(right)[3]
            cases=a.controls(plan)
            self.assertEqual(cases['one'],plan[:1])
            self.assertEqual(cases['cycle'],plan[:-1])
            self.assertEqual(sum(t.COST[m[2]] for m in plan),12)
        for broken in (self.plan[:-1], self.plan[::-1], self.plan[:-2]+self.plan[1:2]+self.plan[-1:],
                       (*self.plan[:-1],(300,1,t.C,9,5))):
            with self.assertRaises(ValueError):
                a.controls(broken)
        with self.assertRaises(ValueError):
            a.certify(self.row,dict(self.compare,one=self.compare['cycle']))

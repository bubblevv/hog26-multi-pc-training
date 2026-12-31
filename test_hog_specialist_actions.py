import unittest

from hog_engine import tactic_specialist as spec, tactic_series as series, tactics as t
from hog_engine.tactic_exam import hand_at, prediction


class SpecialistActions(unittest.TestCase):
    def setUp(self):
        self.gang=(10,1,'goblin-gang',3,17)
        self.edge=(88,1,'goblin-barrel',1,4)
        self.cheap=((31,0,t.E,3,11),(79,0,t.S,2,11))
        self.history=[self.gang,*self.cheap,self.edge]
        self.held=[t.S,t.E,t.I,t.L]
        self.model=dict(base={},follow={},bridge={},extra={},cycle={},attack={},
                        spells={'the-log':56,'fireball':275})
        self.model['base'][t.visible([self.gang])]=[[0,[[21,0,t.L,3,7]]]]
        self.model['base'][t.visible([self.edge])]=[[0,[[42,0,t.L,2,2]]]]
        special=self.model['follow']
        special[t.visible([self.gang])]=[[0,[[21,0,t.E,3,11],[69,0,t.S,2,11]]]]
        special[series.gang_follow_key(self.history)]=[[0,[[44,0,t.L,1,1]]]]

    def test_two_visible_decisions_reproduce_plan_without_route_or_seed(self):
        self.assertEqual(spec.respond(self.model,[self.gang],self.held,76020),self.cheap)
        r=dict(order=[self.held+[t.H,t.C,t.M,t.F]],observed=self.history,
               plan=[[132,0,t.L,1,1]])
        self.assertTrue(prediction(self.model,r,two=True))
        self.assertFalse(prediction(self.model,dict(r,plan=[[130,0,t.L,1,1]]),two=True))
        self.assertEqual(spec.respond(self.model,[self.gang],self.held,76020,save_log=False),
                         ((31,0,t.L,3,7),))
        self.assertIsNone(spec.respond(self.model,[self.gang],[t.H,t.C,t.I,t.L],76020))

    def test_multi_card_wave_does_not_borrow_a_last_card_response(self):
        for hist in ([self.gang,self.edge], [self.gang,*self.cheap,(160,*self.edge[1:])],
                     [self.gang,*self.cheap,(90,1,'goblin-barrel',2,3)],
                     [self.gang,(30,0,t.E,3,11),self.cheap[1],self.edge]):
            self.assertIsNone(spec.respond(self.model,hist,self.held,76020))

    def test_exact_defence_and_free_lane_have_separate_actions(self):
        cannon=(13,1,'cannon',8,23)
        k=t.visible([cannon])
        self.model['attack'][k]=[[0,[[30,0,t.H,16,14]]]]
        self.model['cycle'][k]=[[0,[[24,0,t.I,2,13],[30,0,t.H,0,12]]]]
        hand=[t.I,t.H,t.E,t.S]
        self.assertEqual(spec.respond(self.model,[cannon],hand,76020),((43,0,t.H,16,14),))
        self.assertEqual(spec.respond(self.model,[cannon],hand,76020,same_lane=True),
                         ((37,0,t.I,2,13),(43,0,t.H,0,12)))
        self.assertIsNone(spec.respond(self.model,[cannon],hand,21000))

    def test_reconstructs_current_cards_and_elixir_only_after_actual_moves(self):
        order=self.held+[t.C,t.H,t.M,t.F]
        hand,raw=hand_at(order,self.history)
        self.assertEqual(hand,[t.H,t.C,t.I,t.L])
        self.assertEqual(raw,76020+88*178-20000)
        self.assertEqual(order,self.held+[t.C,t.H,t.M,t.F])
        self.assertIsNone(spec.respond(self.model,[self.gang],self.held[:3],76020))
        self.assertIsNone(spec.respond(self.model,[self.gang],self.held,100001))

    def test_spells_obey_measured_lethal_and_reserve(self):
        def play(hp,mana,reserve=()):
            return spec.finish(self.model,[7728,4858,hp],[t.H,t.S,t.L,t.F],mana,reserve)
        self.assertEqual(play(56,60000),((t.L,14,14),))
        self.assertEqual(play(57,60000),((t.F,14,25),))
        self.assertEqual(play(331,60000),((t.F,14,25),(t.L,14,14)))
        self.assertIsNone(play(332,60000))
        self.assertIsNone(play(331,59999))
        self.assertIsNone(play(331,60000,(t.L,)))

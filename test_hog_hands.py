import unittest

from hog_engine import tactic_hands as h, tactic_specialist as s, tactics as t


class OpeningHands(unittest.TestCase):
    def test_every_unordered_hand_once_per_lane_and_disjoint_seeds(self):
        self.assertEqual(len(h.HANDS),70)
        seeds=set()
        for c in h.courses():
            self.assertEqual(c.hand,())
            for right in (False,True):
                hands=[]
                for i in range(70):
                    d=h.test_deal(c,right,i)
                    self.assertNotIn(d.seed,seeds)
                    seeds.add(d.seed)
                    self.assertEqual(sorted(d.order[0]),list(range(8)))
                    self.assertIn(0,d.order[1][:4])
                    self.assertEqual(d.order[0],h.test_deal(c,not right,i).order[0])
                    hands.append(tuple(sorted(d.order[0][:4])))
                self.assertEqual(tuple(hands),h.HANDS)
                for start,batch in ((0,c),(40,h.refine(c))):
                    tested=[]
                    for n,g in enumerate(h.groups(batch)):
                        for i in (0,1):
                            d=t.deal(g,right,'train',start+2*n+i)
                            self.assertNotIn(d.seed,seeds)
                            seeds.add(d.seed)
                            for p in g.plans:
                                self.assertTrue({a[1] for a in p}<=set(d.order[0][:4]))
                        tested.extend(g.plans)
                    self.assertCountEqual(tested,batch.plans)
            self.assertFalse(set(c.plans)&set(h.refine(c).plans))

    def setUp(self):
        self.event=(22,1,'goblin-barrel',3,6)
        self.key=t.visible([self.event])
        self.held=[t.S,t.M,t.H,t.I]
        self.moves=[[12,0,t.S,7,10],[42,0,t.L,3,4]]
        self.model=dict(hands={self.key:[[0,self.moves],[1,[]]]},bridge={},base={},
                        cycle={},follow={},extra={})

    def play(self,draw,mana=76020):
        return s.respond(self.model,[self.event],self.held,mana,next_card=draw)

    def test_real_next_card_is_required_and_never_played_first(self):
        self.assertEqual(self.play(t.L),((34,0,t.S,7,10),(64,0,t.L,3,4)))
        self.assertEqual(self.play(t.F),())
        self.assertIsNone(self.play(None))
        self.assertIsNone(self.play(t.S))
        self.assertIsNone(self.play(123))
        self.assertIsNone(self.play(True))
        self.assertEqual(self.play(t.L,30000-42*178-1),())
        self.assertTrue(self.play(t.L,30000-42*178))
        self.moves[0][2]=t.L
        self.assertEqual(self.play(t.L),())

    def test_no_second_draw_or_duplicate_uses_or_overlapping_taps(self):
        for move in ([13,0,t.F,2,3],[12,0,t.L,2,4],[42,0,t.S,3,3],[42,1,t.L,3,3]):
            self.moves[1]=move
            self.assertEqual(self.play(t.L),())
        self.moves[1]=[42,0,t.L,3,4]
        self.moves.append([72,0,t.F,3,4])
        self.assertEqual(self.play(t.L),())

    def test_third_tap_uses_known_cards_and_checks_the_entire_cost(self):
        self.moves.append([54,0,t.M,3,9])
        required=70000-54*178
        self.assertEqual(self.play(t.L,required-1),())
        self.assertEqual(self.play(t.L,required),
                         ((34,0,t.S,7,10),(64,0,t.L,3,4),(76,0,t.M,3,9)))
        self.moves[2][2]=t.S
        self.assertEqual(self.play(t.L),())
        self.moves[2][2]=t.M
        self.moves.append([61,0,t.I,3,11])
        self.assertEqual(self.play(t.L,100000),())

    def test_unsupported_combinations_do_not_inherit_single_card_moves(self):
        prior=(0,1,'bandit',3,17)
        self.assertIsNone(s.respond(self.model,[prior,self.event],self.held,76020,next_card=t.L))

    def test_occupied_lane_still_keeps_log_for_followup(self):
        event=(0,1,'hog-rider',3,17)
        key=t.visible([event])
        self.model['hands'][key]=[[0,[[21,0,t.L,3,6]]]]
        self.model['base'][key]=[[0,[[21,0,t.C,6,10]]]]
        plan=s.respond(self.model,[event],[t.C,t.E,t.L,t.S],76020,next_card=t.I)
        self.assertEqual(plan,((21,0,t.C,6,10),))

    def test_loss_rank_and_seatwise_failures(self):
        def result(a,b,alive=None):
            return [([(a,0,0),(b,0,0)],[[],alive or []])]
        clean=h.rank(result(0,0),self.moves)
        self.assertLess(clean,h.rank(result(0,1),()))
        self.assertLess(clean,h.rank(result(0,0,[23]),()))
        self.assertLess(h.rank(result(50,50),()),h.rank(result(60,0),()))
        self.assertEqual(h.rank(result(50,0),()),h.rank(result(50,0)*4,()))


if __name__=='__main__':
    unittest.main()

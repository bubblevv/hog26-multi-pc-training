import unittest
from hog_engine import tactics as t


class BridgeDefence(unittest.TestCase):
    def test_complete_book_preserves_original_training_and_audits_every_legal_point(self):
        from hog_engine import skillbook,bridge_defense
        self.assertTrue(hasattr(bridge_defense,'complete_courses'))
        courses=bridge_defense.complete_courses()
        self.assertEqual(len(courses),35)
        self.assertEqual({c.cue[0][2:] for c in courses},set(skillbook.BRIDGE_CELLS))
        self.assertTrue(set(skillbook.bridge_courses())<=set(courses))
        for c in courses:
            self.assertTrue(all({m[1] for m in p}=={t.I,t.S} for p in c.plans))
            for r in (False,True):
                self.assertNotEqual(t.deal(c,r,'test',40),t.deal(c,r,'test',30))

    def test_bridge_deals_are_disjoint_and_choices_always_use_the_pair(self):
        from hog_engine import skillbook
        self.assertTrue(hasattr(skillbook,'bridge_courses'))
        courses=skillbook.bridge_courses()
        self.assertEqual(len(courses),19)
        used=set()
        for c in courses:
            self.assertGreater(len(c.plans),1)
            self.assertEqual(len(set(c.plans)),len(c.plans))
            for a,b in c.plans:
                self.assertTrue(0<a[0]<b[0]<c.duration)
                self.assertEqual({a[1],b[1]},{t.S,t.I})
            for right in (False,True):
                for split in ('train','dev','test'):
                    d=t.deal(c,right,split,0)
                    self.assertNotIn(d.seed,used)
                    used.add(d.seed)
                    self.assertTrue({t.S,t.I}<=set(d.order[0][:4]))

    def test_board_probes_reject_only_the_unavailable_corner(self):
        from hog_engine import skillbook
        self.assertTrue(hasattr(skillbook,'BRIDGE_CELLS'))
        cells=set(skillbook.BRIDGE_CELLS)
        self.assertEqual(cells,{(x,y) for x in range(6) for y in range(17,23)}-{(0,17)})
        self.assertEqual(len(skillbook.BRIDGE_ANCHORS),19)
        self.assertEqual(len(cells-set(skillbook.BRIDGE_ANCHORS)),16)
        self.assertEqual(len(skillbook.EXTRA_IDS),len(set(skillbook.EXTRA_IDS.values())))

    def test_nearest_route_keeps_column_and_uses_live_time_and_mana(self):
        self.assertTrue(hasattr(t,'block_hog'))
        cue=lambda x,y: [(51,1,'hog-rider',x,y)]
        plan=[[13,0,t.S,14,12],[18,0,t.I,12,11]]
        model={t.visible(cue(16,20)): [[0,plan]], t.visible(cue(16,17)):[[1,plan]]}
        self.assertEqual(t.block_hog(model,cue(16,22),[t.S,t.I],25000),
                         ((81,0,t.S,14,12),(86,0,t.I,12,11)))
        self.assertIsNone(t.block_hog(model,cue(16,22),[t.S,t.I],10000))
        self.assertIsNone(t.block_hog(model,cue(16,22),[t.S,t.E],100000))
        self.assertIsNone(t.block_hog(model,cue(1,22),[t.S,t.I],100000))
        self.assertIsNone(t.block_hog(model,cue(16,17)+cue(16,19),[t.I,t.S],100000))
        self.assertIsNone(t.block_hog(model,cue(17,17),[t.I,t.S],100000))
        # Never extrapolate the special river jump from row 17.
        self.assertIsNone(t.block_hog({t.visible(cue(16,17)):[[1,plan]]},
                                     cue(16,18),[t.I,t.S],100000))
        self.assertIsNone(t.block_hog(model,cue(16,23),[t.I,t.S],100000))

    def test_three_cost_course_cannot_claim_a_cannon_or_missing_hog_as_a_win(self):
        from hog_engine import tactic_review as rev
        self.assertTrue(hasattr(rev,'clean_block'))
        full={'hp':[7728,4858,4858]*2}
        hit={'hp':[7728,4351,4858,7728,4858,4858]}
        row=dict(observed=[[0,1,'hog-rider',1,17]],plan=[[25,0,t.I,3,10],[30,0,t.S,3,10]],
                 pair=[full,full],wait=[hit,hit],remaining=[[],[]])
        self.assertTrue(rev.clean_block(row))
        for bad in [dict(plan=[[21,0,t.C,6,12]]),dict(remaining=[[26000021],[]]),
                    dict(wait=[hit,full]),dict(pair=[hit,full]),dict(observed=[]),
                    dict(observed=[[0,1,'hog-rider',0,17]]),dict(plan=row['plan']*2)]:
            self.assertFalse(rev.clean_block({**row,**bad}))

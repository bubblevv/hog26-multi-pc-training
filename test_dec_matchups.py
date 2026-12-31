import importlib.util
import unittest
import math


class MatchupTests(unittest.TestCase):
    def load(self):
        if not importlib.util.find_spec("dec_matchups"):
            self.fail("No all-card matchup analysis")
        import dec_matchups
        return dec_matchups

    def test_includes_new_cards_and_rejects_future_rows(self):
        m=self.load()
        run=m.dataset("train")
        self.assertEqual(len(run["names"]),124)
        self.assertEqual(sum(run["n"]),5946)
        self.assertEqual(sum(run["wins"]),2774)
        for key,n in [("minion-giant",80),("barbarian-king",117),("ronin",335)]:
            i=run["names"].index(key)
            self.assertEqual(int(run["x"][:,i+1]@run["n"]),n)
        with self.assertRaises(ValueError):
            m.fit({**run,"part":"test"},5.)

    def test_constant_model_scores_all_views_including_drawn_records(self):
        m=self.load()
        import numpy as np
        d=dict(n=np.array([4.,6.]),wins=np.array([4.,1.]))
        s=m.metrics(d,np.array([.5,.5]))
        self.assertAlmostEqual(s["log_loss"],math.log(2))
        self.assertAlmostEqual(s["brier"],.25)
        self.assertAlmostEqual(s["observed"],.5)
        with self.assertRaises(ValueError):
            m.metrics(d,np.array([.3,.4,.5]))

    def test_effect_direction_group_weights_and_shrinkage(self):
        m=self.load()
        import numpy as np
        d=dict(part="train",x=np.array([[1.,0.],[1.,1.]]),n=np.array([10.,10.]),wins=np.array([9.,1.]))
        w=m.fit(d,1.)
        q=m.prob(d,w)
        self.assertGreater(q[0],.5)
        self.assertLess(q[1],.5)
        self.assertAlmostEqual(sum(q),1.,places=7)
        self.assertLess(abs(m.fit(d,100.)[1]),abs(w[1]))

    def test_view_statistics_dont_mix_all_matches_with_hog_opponents(self):
        m=self.load()
        d=m.dataset("train")
        rec=m.grouped(d)["barbarian-king"]
        self.assertEqual(rec["views"],117)
        self.assertTrue(rec["low"]<rec["fraction"]<rec["high"])

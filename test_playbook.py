import importlib.util
import unittest


class ReplayTests(unittest.TestCase):
    def api(self):
        if not importlib.util.find_spec("playbook"):
            self.fail("No offline event tracker")
        import playbook
        return playbook

    def test_exact_cycle_drops_one_slot_per_play_not_per_skill(self):
        m=self.api()
        t=m.Tracker()
        t.play(0,"hog-rider")
        t.ability(28,1)
        self.assertEqual(t.until("hog-rider"),4)
        self.assertIsNone(t.until("bats"))
        for i,card in enumerate(("skeletons","ice-spirit","the-log","cannon")):
            t.play(130*(1+i),card)
            self.assertEqual(t.until("hog-rider"),3-i)
        self.assertEqual(t.errors,0)
        t.play(670,"hog-rider")
        self.assertEqual(t.until("hog-rider"),4)

    def test_elixir_boundaries_and_unknown_observations(self):
        m=self.api()
        t=m.Tracker()
        t.play(0,"hog-rider")
        self.assertEqual(t.bounds(56),(3.,3.))
        t.ability(56,None)
        self.assertEqual(t.bounds(56),(0.,3.))
        self.assertEqual(t.bounds(120*20),(10.,10.))
        self.assertAlmostEqual(m.gain(119*20,121*20),3/2.8)
        self.assertAlmostEqual(m.gain(239*20,241*20),5/2.8)
        with self.assertRaises(ValueError):
            t.play(100,"skeletons")
        t.play(2450,"spirit-empress")
        self.assertEqual(t.bounds(2450),(4.,4.))
        t.play(2450,"mirror")
        self.assertGreater(t.errors,0)

    def test_duplicate_impossible_card_must_degrade_cycle(self):
        t=self.api().Tracker()
        t.play(0,"skeletons")
        t.play(55,"skeletons")
        self.assertGreater(t.errors,0)
        self.assertIsNone(t.until("skeletons"))

    def test_mirror_uses_prior_price_not_constant(self):
        m=self.api()
        t=m.Tracker()
        t.play(0,"ice-golem")
        t.play(0,"mirror")
        self.assertEqual(t.bounds(0),(1.,1.))
        self.assertEqual(t.until("ice-golem"),3)

    def test_opposite_sides_map_to_same_grid_and_reject_impossible_locations(self):
        m=self.api()
        self.assertEqual(m.cell(1499,14500,False),(1,14))
        self.assertEqual(m.cell(16500,17499,True),(1,14))
        self.assertIsNone(m.cell(None,1200,True))
        self.assertIsNone(m.cell(18200,1200,True))

    def test_no_same_tick_reply_and_truncated_window_excluded(self):
        p=self.api()
        row={"split":"train","actions":[
            [19,0,"play_card","hog-rider",3500,17499],
            [19,1,"play_card","ice-golem",1499,14500],
            [59,1,"play_card","cannon-ev1",8500,9500],
            [130,0,"play_card","balloon",14499,17499],
            [150,1,"play_card","hog-rider",16500,14500]]}
        a=p.spatial([row])
        self.assertEqual(a["answers"]["hog-rider"]["first"],{"cannon":1})
        self.assertEqual(a["answers"]["hog-rider"]["seconds"],2.)
        self.assertNotIn("balloon",a["answers"])
        with self.assertRaises(ValueError):
            p.spatial([{**row,"split":"test"}])

    def test_central_cannon_and_return_attack_use_distinct_complete_windows(self):
        p = self.api()
        self.assertTrue(hasattr(p,"patterns"))
        row = {"split":"train","actions":[
            [1,0,"play_card","hog-rider",1500,17000],
            [1,1,"play_card","cannon",4000,12000],
            [22,1,"play_card","cannon-ev1",8500,9500],
            [50,1,"play_card","hog-rider",1500,14500],
            [50,0,"play_card","knight",12000,21000],
            [80,0,"play_card","tesla",4500,22800],
            [85,0,"activate_ability",None,None,None],
            [89,0,"play_card","ice-spirit",15500,20800],
            [100,0,"play_card","knight",12000,21000],
            [120,0,"play_card","the-log",4500,22000],
            [135,0,"play_card","fireball",14000,19000],
            [135,1,"play_card","hog-rider",16500,14500],
            [140,0,"play_card","balloon",15500,18000]]}
        s = p.patterns([row])
        self.assertEqual(s["cannon"]["hog-rider"],dict(windows=1,placed=1,central=1))
        self.assertEqual(s["cannon"]["balloon"]["windows"],0)
        self.assertEqual(s["return_hog"],dict(replies=1,before_four=1))
        other = row["actions"][:-3]+[[130,0,"play_card","bats",5500,18900]]+row["actions"][-3:]
        self.assertEqual(p.patterns([dict(row,actions=other)])["return_hog"]["before_four"],0)
        with self.assertRaises(ValueError):
            p.patterns([dict(row,split="validation")])

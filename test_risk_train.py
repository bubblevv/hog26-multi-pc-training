import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import dec_arena as a


def subject():
    if not importlib.util.find_spec("risk_train"):
        raise AssertionError("missing balanced risk trainer")
    import risk_train
    return risk_train


class RiskTests(unittest.TestCase):
    def test_training_moves_towards_the_winning_perturbation(self):
        m = subject()
        start = m.locked(m.BEST)["weights"][3]
        win = [1,1800,3,32,84,6144,3500,3200,2,32,84,6144,0,3500]+[4]*8+[0]*6
        loss = [-1,1800,2,32,84,6144,0,3500,3,32,84,6144,3500,3200]+[4]*8+[0]*6

        # Controlled objective to exercise the full pairing, update and
        # selection path. Both signs must work regardless of population order.
        class ThresholdLeague:
            def evaluate(self, variants, jobs, rival):
                return [[win if direction*(w[3]-start)>0 else loss]*len(jobs)
                        for w in variants]

        for direction in (1, -1):
            with self.subTest(direction=direction), TemporaryDirectory() as tmp:
                result = m.train(ThresholdLeague(), Path(tmp), generations=1, population=4)
                self.assertGreater(direction*(result["weights"][3]-start), 0)
                self.assertEqual(result["total"]["win_rate"], 1.)

    def test_counterbalances_styles_in_every_mode_and_form(self):
        m = subject()
        hard = [a.pool("train")["entries"][0][0]]
        jobs, tags = m.schedule("train", 400000000, 1, hard)
        self.assertEqual((len(jobs), len(tags)), (96, 48))
        self.assertEqual(len({j[0] for j in jobs}), 48)
        for i, tag in enumerate(tags):
            s, seat, form, d = jobs[i * 2]
            self.assertEqual(seat, 0)
            self.assertEqual(jobs[2*i+1], (s, 1, form, d))
            a.validate_job(jobs[2*i])
            if tag == "mirror":
                self.assertEqual(d, a.FORMS[form])
        for f in range(3):
            for tag in ("base","stress","hard","mirror"):
                styles = [j[0] % 2 for j,t in zip(jobs[::2],tags) if t==tag and j[2]==f]
                self.assertGreater(len(styles), 0)
                self.assertEqual(styles.count(0), styles.count(1))
        self.assertEqual((jobs,tags), m.schedule("train",400000000,1,hard))

    def test_no_training_or_mined_decks_in_validation(self):
        m = subject()
        with self.assertRaises(ValueError):
            m.schedule("test", 400000000, 1)
        with self.assertRaises(ValueError):
            m.schedule("validation", 400000000, 1)
        jobs, tags = m.schedule("validation", 1800000000, 2)
        self.assertNotIn("hard",tags)
        self.assertEqual(len(set(j[0] for j in jobs)), 96)

    def test_double_loss_and_tower_loss_penalized_at_equal_wins(self):
        m = subject()
        w = [1,1800,3,36,100,6144,3500,3200,2,37,100,6144,0,3500]+[4]*8+[0]*6
        l = [-1,1800,2,36,100,6144,0,3200,3,37,100,6144,3500,3500]+[4]*8+[0]*6
        bad = l.copy()
        bad[2],bad[5] = 0,0
        good = m.metrics([w,l,l,w])
        self.assertEqual(good["wins"],2)
        self.assertEqual(good["double_loss"],0)
        self.assertEqual(m.metrics([w,w,l,l])["double_loss"],.5)
        self.assertLess(m.utility([w,w,l,l]),m.utility([w,l,l,w]))
        self.assertLess(m.utility([w,bad,w,l]),m.utility([w,l,w,l]))
        with self.assertRaises(ValueError):
            m.metrics([w])

    def test_selection_rejects_more_losses_or_tail_regression(self):
        m = subject()
        old = dict(win_rate=.80, score=.80, double_loss=.10, severe=.04)
        self.assertFalse(m.promote(old,dict(old,win_rate=.79)))
        self.assertFalse(m.promote(old,dict(old,win_rate=.82,score=.82,severe=.06)))
        self.assertTrue(m.promote(old,dict(old,win_rate=.82,score=.82,double_loss=.09)))

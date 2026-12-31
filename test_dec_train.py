import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dec_arena import League, EXE, baseline, initial


def module():
    if not importlib.util.find_spec("dec_train"):
        raise AssertionError("Missing versioned training entry")
    import dec_train
    return dec_train


class TrainTest(unittest.TestCase):
    def test_seed_schedule_partitions(self):
        dt=module()
        for seed in [2604,2605]:
            c=dt.config(seed,4,2,4)
            start=dt.deal_start(c,1)
            self.assertLess(start+2,dt.deal_start(c,2))
            self.assertGreaterEqual(start,100000)
            self.assertLess(dt.deal_start(c,500),1_000_000_000)
        self.assertNotEqual(dt.deal_start(dt.config(2604,4,2,4),1),
                            dt.deal_start(dt.config(2605,4,2,4),1))

    def test_teacher_cannot_be_disabled_by_unconstrained_perturbations(self):
        dt=module()
        for sign in [-1,1]:
            weights=dt.limit([sign*7.]*64)
            self.assertGreater(weights[56],0.)
            self.assertLessEqual(weights[56],1.)
            self.assertLessEqual(max(map(abs,weights)),3.5)
        with self.assertRaises(ValueError):
            dt.limit([0.]*63)

    @unittest.skipUnless(EXE.exists(),"build worker first")
    def test_small_real_run_resume_and_freeze(self):
        dt=module()
        with TemporaryDirectory() as root, League(2) as league:
            a,b=[Path(root)/x for x in ("split","full")]
            conf=dt.config(2604,4,3,8)
            dt.train(league,a,conf,1,False)
            with self.assertRaises(ValueError):
                dt.train(league,a,conf,2,False)
            with self.assertRaises(ValueError):
                dt.train(league,a,{**conf,"seed":2605},2,True)
            s=dt.train(league,a,conf,2,True)
            t=dt.train(league,b,conf,2,False)
            self.assertEqual(s["weights"],t["weights"])
            self.assertEqual(s["best_generation"],t["best_generation"])
            self.assertEqual(s["train_games"],48)
            self.assertEqual(s["validation_games"],t["validation_games"])
            self.assertNotEqual(s["weights"],list(initial()))
            chosen=dt.freeze(league,[a,b],Path(root)/"chosen.json",deals=12)
            self.assertNotEqual(chosen["weights"],list(baseline()))
            self.assertEqual(chosen["split"],"validation")
            self.assertEqual(chosen["games_per_candidate"],24)
            with self.assertRaises(ValueError):
                dt.freeze(league,[a],Path(root)/"chosen.json",deals=12)
            self.assertEqual(2,len(chosen["candidates"]))

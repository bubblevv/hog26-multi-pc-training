"""Regression tests for real league jobs and the independent temporal splits."""
import importlib.util
import json
import unittest
from pathlib import Path
from collections import Counter
import math

from build_dec import EXE, ROOT
import arena
import teacher


def load_api():
    if importlib.util.find_spec("dec_arena") is None:
        raise AssertionError("December offline runner not installed")
    import dec_arena
    return dec_arena


class TemporalTests(unittest.TestCase):
    def test_no_date_or_capacity_mismatch(self):
        api=load_api()
        data=api.read_archive()
        self.assertEqual([data[s]["hog_views"] for s in api.SPLITS], [5946,2100,1077])
        data["train"]["dates"]["20261224"]=5
        with self.assertRaises(ValueError):
            api.validate(data,"train")
        data=api.read_archive()
        data["validation"]["hog_views"]+=1
        with self.assertRaises(ValueError):
            api.validate(data,"validation")

    def test_trainer_never_receives_test_mix(self):
        api=load_api()
        with self.assertRaises(ValueError):
            api.schedule("test", 100, 20)
        with self.assertRaises(ValueError):
            api.schedule("train", 2_800_000_000, 20)
        jobs=api.schedule("train",153001,48)
        self.assertEqual(jobs, api.schedule("train",153001,48))
        self.assertEqual(len(jobs),96)
        for i in range(0,96,2):
            seed,seat,form,enemy=jobs[i]
            self.assertEqual((seat,jobs[i+1]),(0,(seed,1,form,enemy)))
            self.assertEqual(len(set(enemy)),8)

    def test_absent_cards_excluded_as_entire_decks_and_kings_in_special_slots(self):
        api=load_api()
        pool=api.pool("train")
        self.assertGreater(pool["excluded"],0)
        self.assertEqual(pool["excluded"]+sum(row[1] for row in pool["entries"]),5946)
        seen=set()
        for deck,n,names in pool["entries"]:
            self.assertEqual(len(deck),8)
            seen.update(names.split(","))
            for i,c in enumerate(deck):
                if c in range(115,123):
                    self.assertIn(i,(1,2))
        self.assertNotIn("barbarian-king",seen)
        self.assertNotIn("minion-giant",seen)
        self.assertIn("ronin",seen)
        self.assertGreater(len(seen),115)

    def test_paired_summary_is_clustered_not_gamewise(self):
        api=load_api()
        # First paired deal changes by +.5. Second by -.5.
        self.assertEqual(api.delta([0,0,1,1],[1,0,1,0])["change"],0.)
        self.assertAlmostEqual(api.delta([0,0,1,1],[1,0,1,0])["ci95"][1],.98)
        with self.assertRaises(ValueError):
            api.delta([1,1],[1,1,0,1])

    def test_bad_weights_and_schedules_rejected_before_writing(self):
        api=load_api()
        with self.assertRaises(ValueError):
            api.serial([0]*63+[math.inf])
        with self.assertRaises(ValueError):
            api.serial([0]*56)
        with self.assertRaises(ValueError):
            api.validate_job((15,1,0,(1,1,1,1,1,1,1,1)))


@unittest.skipUnless(EXE.exists(),"requires python build_dec.py")
class NativeTests(unittest.TestCase):
    def test_native_teacher_logits_match_frozen_python_model(self):
        api=load_api()
        model=json.loads((api.OUT/"teacher_model.json").read_text("utf8"))
        with api.League(1) as league:
            for form in range(3):
                for tick,own,theirs in [(0,[],[]),(1230,[(100,15),(1214,40)],[(1188,45),(1231-2,6)]),
                                        (2400,[(2392,24)],[(2298,2),(2350,15)])]:
                    actual=league.predict(form,tick,own,theirs)
                    h=teacher.History(2*tick,api.setup_name(form),
                        tuple((2*t,api.name(i)) for t,i in own),
                        tuple((2*t,api.name(i)) for t,i in theirs))
                    for a,b in zip(actual,teacher.predict(model,h),strict=True):
                        self.assertAlmostEqual(a,b,places=7)

    def test_mirror_reverses_identically_and_exercises_abilities(self):
        api=load_api()
        jobs=[(seed,s,f,api.FORMS[f]) for seed in (61,71,93,132) for f in range(3) for s in (0,1)]
        policy=api.initial()
        with api.League(2) as league:
            a,b=league.evaluate([policy,policy],jobs,policy)
            self.assertEqual(a,b)
            for x,y in zip(a[::2],a[1::2]):
                self.assertEqual((x[0],x[1],x[2:8]),(-y[0],y[1],y[8:14]))
            self.assertEqual(sum(r[22] for r,j in zip(a,jobs) if j[2]==0),0)
            for f in (1,2):
                self.assertGreater(sum(r[22] for r,j in zip(a,jobs) if j[2]==f),0)
                self.assertGreater(sum(r[23] for r,j in zip(a,jobs) if j[2]==f),0)

    def test_paired_roundtrip_all_registered_base_cards(self):
        api=load_api()
        entries=api.pool("train")["entries"]
        decks=[]
        seen=set()
        for deck,n,names in entries:
            if set(deck)-seen:
                decks.append(deck)
                seen.update(deck)
        jobs=[(i+100,s,i%3,d) for i,d in enumerate(decks) for s in (0,1)]
        with api.League(2) as league:
            rows,=league.evaluate([api.initial()],jobs,api.baseline())
            self.assertEqual(len(rows),len(jobs))
            self.assertGreater(len(seen),115)
            self.assertGreater(min(r[9] for r in rows),0)
            for r in rows:
                self.assertEqual(sum(r[14:22]),r[3])
                self.assertEqual(sum(c*q for c,q in zip(arena.COST,r[14:22]))+r[24],r[4])

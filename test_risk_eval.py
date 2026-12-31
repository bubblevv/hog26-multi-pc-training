"""Check the regression comparison without invoking the full schedule."""
import csv
import gzip
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import dec_arena as a
from dec_eval import BEST, HEADER, locked, sha
import risk_train


def module():
    if importlib.util.find_spec("risk_eval") is None:
        raise AssertionError("missing paired risk evaluation")
    import risk_eval
    return risk_eval


class RiskEvaluation(unittest.TestCase):
    def test_deck_clusters_preserve_repeats_and_seat_pairs(self):
        m = module()
        w = [1, 2000, 3, 30, 100, 6144, 2000, 2000, 2]
        d = [0, 3000, 3, 30, 100, 6144, 2000, 2000, 3]
        l = [-1, 2000, 1, 30, 100, 6144, 0, 0, 3]
        before = [w,w,l,l,w,w,d,w]
        after  = [w,w,l,w,w,w,d,w]
        result = m.compare(before, after, ["x","x","y","y"])
        self.assertEqual(result["pairs"], 4)
        self.assertEqual(result["decks"], 2)
        self.assertEqual(result["g96"]["win_rate"], 5/8)
        self.assertEqual(result["candidate"]["score"], 6.5/8)
        self.assertEqual(result["change"]["win_rate"], 1/8)
        self.assertEqual(result["change"]["double_loss"], -1/4)
        self.assertEqual(result["change"]["severe"], -1/8)
        low, high = result["by_deck_ci95"]["win_rate"]
        self.assertAlmostEqual(low, -.12)
        self.assertAlmostEqual(high, .37)
        solo = m.compare([w,w], [l,l], ["x"])
        self.assertIsNone(solo["by_deck_ci95"]["double_loss"])
        for x,y,z in [(before,after[:-1],["x"]*4),(before,after,["x"]*3),([],[],[])]:
            with self.assertRaises(ValueError):
                m.compare(x,y,z)

    def test_no_mismatched_parent_or_unselected_checkpoint(self):
        m = module()
        w = locked(BEST)["weights"]
        parent = dict(weights=w,generation=0,grade=.61,total={},forms=[])
        cfg = dict(parent=sha(BEST),source=sha(Path(risk_train.__file__)))
        data = dict(parent,config=cfg,ranking=[parent],split="validation")
        with TemporaryDirectory() as td:
            p = Path(td)/"candidate.json"
            p.write_text(json.dumps(data),"utf8")
            self.assertEqual(m.load_candidate(p)["weights"], w)
            for change in (dict(split="test"),dict(config=dict(cfg,parent="incorrect")),
                           dict(weights=[0]*64),dict(generation=1),dict(ranking=[])):
                p.write_text(json.dumps(dict(data,**change)),"utf8")
                with self.assertRaises(ValueError):
                    m.load_candidate(p)

    def test_native_fixture_contract(self):
        m = module()
        (d,_,x),(other,_,y) = a.pool("test")["entries"][:2]
        weights = locked(BEST)["weights"]
        entries = [(d,2,x),(other,1,y)]
        with TemporaryDirectory() as td, a.League(1) as league:
            path = Path(td)/"games.csv.gz"
            result = m.regression(league,weights,weights,entries,path)
            self.assertEqual(league.count,72)
            self.assertEqual(result["overall"]["total"]["pairs"],18)
            self.assertEqual(result["base"]["total"]["g96"]["games"],18)
            self.assertEqual(result["stress"]["forms"][1]["candidate"]["games"],6)
            self.assertEqual(result["overall"]["total"]["change"]["win_rate"],0)
            with gzip.open(path,"rt",encoding="utf8",newline="") as stream:
                data = csv.DictReader(stream)
                self.assertEqual(data.fieldnames,HEADER)
                rows = list(data)
            self.assertEqual(len(rows),72)
            seen = {}
            for row in rows:
                seed = int(row["seed"])
                self.assertGreater(seed,3_100_000_000)
                self.assertLess(seed,2**32)
                seen.setdefault(seed,[]).append(row)
            self.assertEqual(len(seen),18)
            for group in seen.values():
                self.assertEqual(len(group),4)
                self.assertEqual(len({(r["form"],r["deck"],r["mode"],r["opponent_ids"]) for r in group}),1)
                self.assertEqual({(r["model"],r["seat"]) for r in group},
                                 {(m,s) for m in ("g96","candidate") for s in ("0","1")})
                for seat in ("0","1"):
                    a1,b1 = [r for r in group if r["seat"]==seat]
                    self.assertEqual([a1[k] for k in HEADER[7:]],[b1[k] for k in HEADER[7:]])
            for mode in ("base","stress"):
                for f in range(3):
                    block = [r for r in rows if r["mode"]==mode and int(r["form"])==f]
                    self.assertEqual(sum(r["deck"]==x for r in block),8)
                    self.assertEqual({int(r["seed"])%2 for r in block},{0,1})
            with self.assertRaises(FileExistsError):
                m.regression(league,weights,weights,entries,path)


if __name__=="__main__":
    unittest.main()

"""Prevent silent holdout substitutions and broken paired comparisons."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

from dec_arena import EXE, League, baseline, initial, validate_job, FORMS


def api():
    if not importlib.util.find_spec("dec_eval"):
        raise AssertionError("Missing holdout protocol")
    import dec_eval
    return dec_eval


class EvaluationTest(unittest.TestCase):
    def test_every_view_gets_same_number_of_deals_and_both_seats(self):
        m=api()
        entries=[(FORMS[0],1,"x"),((1,2,3,4,5,6,7,8),2,"y")]
        data=list(m.pairs(entries,2,False,2_400_000_000,2))
        self.assertEqual([e[0] for e in data],["x","x","y","y","y","y"])
        self.assertEqual(len(set(pair[0][0] for label,pair in data)),6)
        for label,(a,b) in data:
            validate_job(a)
            self.assertEqual(b,(a[0],1,a[2],a[3]))
            self.assertEqual(a[1:3],(0,2))
        with self.assertRaises(ValueError):
            list(m.pairs(entries,0,False,1000,1))

    def test_clusters_do_not_count_repeated_deals_as_independent_decks(self):
        m=api()
        a=m.cluster([1,-1],["x","y"])
        self.assertEqual(a,m.cluster([1,1,-1,-1],["x","x","y","y"]))
        self.assertIsNone(m.cluster([0,1],["x","x"]))
        with self.assertRaises(ValueError):
            m.cluster([1,-1],["x"])

    def test_release_ignores_uncertified_checkpoint(self):
        m=api()
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"selected.json"
            path.write_text('{"split":"test","weights":[]}',"utf8")
            with self.assertRaises(ValueError):
                m.locked(path)

    @unittest.skipUnless(EXE.exists(),"build native worker")
    def test_same_games_required_and_trace_matches_expenses(self):
        m=api()
        pair=[(2_410_000_000,seat,1,FORMS[1]) for seat in (0,1)]
        with League(1) as league:
            rows,=league.evaluate([initial()],pair,baseline(),True)
            for (row,events),job in zip(rows,pair):
                m.audit_trace(row,events,job)
                with self.assertRaises(ValueError):
                    m.audit_trace(row,events[1:],job)
            with self.assertRaises(ValueError):
                m.compare([rows[0][0]]*4,[rows[0][0]]*2,["a","b"])

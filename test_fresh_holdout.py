import gzip
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import dec_arena as arena
from test_recent import match


class FreshHoldout(unittest.TestCase):
    def module(self):
        self.assertIsNotNone(importlib.util.find_spec("fresh_holdout"), "missing temporal holdout")
        import fresh_holdout
        return fresh_holdout

    def test_cutoff_uses_match_clock_and_never_exports_players_or_results(self):
        m = self.module()
        row = match("20261225", battle_time="20261225T110005.000Z")
        old = dict(row, battle_time="20261225T060143.000Z")
        late = dict(row, battle_time="20261225T235959.000Z")
        swapped = dict(row, winner_tag=row["loser_tag"], loser_tag=row["winner_tag"],
                       winner_deck_names=row["loser_deck_names"], loser_deck_names=row["winner_deck_names"])
        mix = m.extract([old, row, row, late])
        self.assertEqual((mix["games"], mix["views"], mix["excluded_time"], mix["duplicates"]), (1,1,2,1))
        self.assertEqual(mix, m.extract([old, swapped, row, late]))
        self.assertNotIn("secret", json.dumps(mix))
        self.assertNotIn("wins", json.dumps(mix))
        self.assertEqual(m.pool(mix), ([], 1))
        with self.assertRaises(ValueError):
            m.extract([dict(row, battle_time="20261225T125999.000Z")])

    def test_schedules_cross_both_styles_and_seats_per_view(self):
        m = self.module()
        x, y = arena.pool("test")["entries"][:2]
        entries, missing = m.pool(dict(views=3, opponents={x[2]:2, y[2]:1}))
        self.assertEqual(missing, 0)
        self.assertEqual(entries, [(x[0],2,x[2]),(y[0],1,y[2])])
        used = set()
        for mode in ("base", "stress"):
            for form in range(3):
                jobs, names = m.schedule(entries, mode, form)
                self.assertEqual(len(jobs), 24)
                self.assertEqual(names.count(x[2]), 8)
                for i in range(0,24,2):
                    seed, seat, f, deck = jobs[i]
                    self.assertEqual((seat,f), (0,form))
                    self.assertEqual(jobs[i+1], (seed,1,f,deck))
                    self.assertNotIn(seed,used)
                    self.assertTrue(3_200_000_000 <= seed < 4_000_000_000)
                    used.add(seed)
                    arena.validate_job(jobs[i])
                for i in range(0,24,8):
                    self.assertEqual({j[0]%4 for j in jobs[i:i+8]}, {0,1,2,3})
        with self.assertRaises(ValueError):
            m.pool(dict(views=4, opponents={x[2]:1}))

    def test_rejected_challenger_remains_exploratory_and_parent_cannot_be_duplicated(self):
        m = self.module()
        parent = dict(generation=0, grade=.90, weights=[0.]*64)
        a = dict(generation=12, grade=.85, weights=[1.]*64)
        b = dict(generation=30, grade=.86, weights=[2.]*64)
        record = dict(parent,ranking=[parent,a,b],split="validation")
        self.assertEqual(m.challenger(record), (b,False))
        self.assertEqual(m.challenger(dict(record,**a)), (a,True))
        for change in (dict(split="test"), dict(ranking=[parent]), dict(generation=42)):
            with self.assertRaises(ValueError):
                m.challenger(dict(record,**change))

    def test_wrong_snapshot_or_changed_totals_are_rejected(self):
        m = self.module()
        mix = m.extract([match("20261225",battle_time="20261225T103004.000Z")])
        m.check_mix(mix)
        for change in (dict(revision="other"),dict(rows=2),dict(after_utc="20261225T000000.000Z"),
                       dict(modes={"Ladder":2}),dict(blobs={})):
            with self.assertRaises(ValueError):
                m.check_mix(dict(mix,**change))

    def test_ledger_audit_rejects_missing_or_reordered_records(self):
        m = self.module()
        entries = [(d,1,n) for d,_,n in arena.pool("test")["entries"][:2]]
        models = dict.fromkeys(("g84", "g96", "risk"), arena.baseline())
        with TemporaryDirectory() as tmp, arena.League(1) as league:
            path = Path(tmp)/"games.csv.gz"
            m.simulate(league, path, entries, models)
            self.assertEqual(league.count, 288)
            result = m.audit(path, entries, models, league)
            self.assertEqual(result["simulations"], 288)
            self.assertEqual(result["replayed"], 36)
            self.assertEqual(result["base"]["total"]["g96"]["games"],48)
            self.assertEqual(result["stress"]["forms"][1]["risk_vs_g96"]["change"]["score"],0.)
            with self.assertRaises(FileExistsError):
                m.simulate(league, path, entries, models)
            with gzip.open(path, "rt", encoding="utf8") as fp:
                lines = fp.readlines()
            for broken in [lines[:-1], lines+[lines[-1]], [lines[0],lines[2],lines[1],*lines[3:]]]:
                with gzip.open(path, "wt", encoding="utf8") as fp:
                    fp.writelines(broken)
                with self.assertRaises(ValueError):
                    m.audit(path, entries, models)

    def test_heal_spirit_cannot_increase_tower_hp(self):
        m = self.module()
        job = (3_200_005_824,1,0,(3,78,74,0,5,42,60,29))
        weights = m.locked(m.BEST)["weights"]
        with m.evaluation_league(1) as league:
            (row,), = league.evaluate([weights],[job],weights)
        self.assertLessEqual(row[13],3584)
        self.assertEqual(row[13],3267)

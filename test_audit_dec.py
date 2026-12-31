"""Independent checks for the December ledger audit."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

from dec_arena import FORMS


def module():
    if not importlib.util.find_spec("audit_dec"):
        raise AssertionError("No published-ledger audit")
    import audit_dec
    return audit_dec


JOB = (2_400_000_000, 0, 0, FORMS[0])
WIN = [1, 1800, 3, 1, 4, 6144, 3584, 3500, 2, 1, 3, 6144, 0, 3584,
       1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
LOSS = [-1, 1800, 1, 1, 4, 6144, 0, 0, 3, 1, 3, 6144, 3584, 3584,
        1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
DRAW = [0, 3000, 3, 1, 4, 6144, 3584, 3584, 3, 1, 3, 6144, 3584, 3584,
        1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]


def line():
    return ["base", "0", "deck", "15 6 40 25 24 72 7 33", "2400000000", "0", "g84",
            *map(str, WIN)]


class LedgerChecks(unittest.TestCase):
    def test_schedule_substitutions_are_rejected(self):
        m = module()
        self.assertEqual(m.parse(line(), "base", "deck", JOB, "g84"), WIN)
        for idx, value in enumerate(("duel", "1", "x", "15 6 40 25 24 72 33 7",
                                     "2400000001", "1", "learned")):
            row = line()
            row[idx] = value
            with self.subTest(idx=idx), self.assertRaises(ValueError):
                m.parse(row, "base", "deck", JOB, "g84")

    def test_settle_and_accounting(self):
        m = module()
        # Wrong winner, premature timeout, false tower count, unsupported
        # skill and mismatched play counts must each be caught.
        for idx, value in ((0, -1), (1, 1799), (2, 1), (3, 0), (4, 3), (7, 3999),
                           (9, 10), (14, 0), (22, 1), (23, 2), (26, 2)):
            row = line()
            row[7 + idx] = str(value)
            with self.subTest(idx=idx), self.assertRaises(ValueError):
                m.parse(row, "base", "deck", JOB, "g84")

    def test_paired_results_and_risk_keep_draws_separate(self):
        m = module()
        g = m.Group()
        g.add("x", [LOSS, WIN], [WIN, WIN])
        g.add("y", [DRAW, LOSS], [LOSS, DRAW])
        result, risk = g.finish()
        self.assertEqual(result["change"], .25)
        self.assertEqual(result["decks"], 2)
        self.assertEqual(result["g84"]["score"], .375)
        self.assertEqual(risk["g84"]["win_rate"], .25)
        self.assertEqual(risk["learned"]["win_rate"], .5)
        self.assertEqual(risk["learned"]["large_losses"], 1)
        self.assertEqual(risk["g84"]["large_loss_rate"], .5)
        self.assertEqual(risk["loss_to_win"], 1)
        self.assertEqual(risk["win_to_loss"], 0)
        self.assertAlmostEqual(result["by_deck_ci95"][0], -.24)
        self.assertAlmostEqual(result["ci95"][1], .74)

    def test_one_wrong_event_invalidates_trace(self):
        m = module()
        events = [[0, 0, 15, 3, 15, 6, 4, 0, -1], [0, 1, 25, 7, 11, 6, 3, 0, -1]]
        trace = dict(mode="base", model="g84", job=[*JOB[:3], list(JOB[3])],
                     deck="x", row=WIN, events=events)
        m.check_trace(trace, "base", "g84", "x", JOB, WIN)
        for idx, value in ((0, -5), (2, 10), (5, 3), (6, 1), (7, 1), (8, 1)):
            broken = [e[:] for e in events]
            broken[0][idx] = value
            with self.subTest(idx=idx), self.assertRaises(ValueError):
                m.check_trace(dict(trace, events=broken), "base", "g84", "x", JOB, WIN)
        with self.assertRaises(ValueError):
            m.check_trace(dict(trace, row=LOSS), "base", "g84", "x", JOB, WIN)

    def test_gzip_hash_mismatch_rejected_before_parsing(self):
        m = module()
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / "games.csv.gz"
            file.write_bytes(b"corrupt")
            with self.assertRaises(ValueError):
                m.check_hash(file, "f" * 64)

    def test_recursive_mismatch_and_missing_values_fail(self):
        m = module()
        report = {"summary": [{"score": .5, "games": 12}]}
        m.compare(report, report)
        for mismatch in ({}, {"summary": []}, {"summary": [{"score": .51, "games": 12}]}):
            with self.assertRaises(ValueError):
                m.compare(report, mismatch)

"""Synthetic 2.6 hand and elixir observations only."""
import importlib.util
import unittest


def frame(tick=100, elixir=8, hand=(15, 6, 24, 33), **extra):
    return dict(tick=tick, elixir=elixir, hand=list(hand), band=True, **extra)


class ConfirmTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec("risk_confirm"),
                             "Missing independent play confirmation")
        from risk_confirm import confirmed
        self.check = confirmed

    def test_only_one_new_card_and_expected_departure(self):
        before = frame()
        self.assertTrue(self.check(before, frame(110, 4.3, (24, 6, 33, 7)), 15, 1))
        for hand in ((15, 6, 24, 33), (15, 7, 24, 33), (7, 40, 24, 33),
                     (6, 24, 33), (6, 24, 33, 6), (6, 24, 33, 29), (6, 24, 33, 7.0)):
            with self.subTest(hand=hand):
                self.assertFalse(self.check(before, frame(110, 4.3, hand), 15, 1))

    def test_sufficient_mana_and_magnitude_required(self):
        for old, new in ((8, 8.3), (8, 6.3), (8, 3.2), (3.8, .15)):
            self.assertFalse(self.check(frame(elixir=old), frame(110, new, (7, 6, 24, 33)), 15, 1))
        self.assertTrue(self.check(frame(elixir=4), frame(107, .25, (7, 6, 24, 33)), 15, .7))

    def test_full_bar_delayed_commit_and_one_cost(self):
        hand = (15, 6, 40, 33)
        self.assertTrue(self.check(frame(elixir=10), frame(109, 9.02, hand), 24, .9))
        self.assertTrue(self.check(frame(elixir=10), frame(109, 9.42, hand), 24, .9))
        self.assertFalse(self.check(frame(elixir=10), frame(109, 9.95, hand), 24, .9))
        self.assertFalse(self.check(frame(2500, 10), frame(2512, 10, hand), 24, 1.2))

    def test_regeneration_depends_on_elapsed_match_phase(self):
        hand = (15, 6, 24, 40)
        self.assertTrue(self.check(frame(1400), frame(1420, 7.43, hand), 33, 2))
        self.assertFalse(self.check(frame(100), frame(120, 7.43, hand), 33, 2))
        self.assertTrue(self.check(frame(2390), frame(2410, 7.79, hand), 33, 2))
        self.assertTrue(self.check(frame(2500), frame(2520, 8.14, hand), 33, 2))

    def test_different_games_stale_and_timing_mismatch(self):
        after = frame(110, 4.35, (7, 6, 24, 33), match_id="A")
        self.assertTrue(self.check(frame(match_id="A"), after, 15, 1))
        for before in (frame(match_id="B"), frame(), frame(111, match_id="A"),
                       frame(110, match_id="A"), frame(90, match_id="A")):
            self.assertFalse(self.check(before, after, 15, 1))
        self.assertFalse(self.check(frame(),frame(130,5.07,(7,6,24,33)),15,3))
        self.assertFalse(self.check(frame(2995),frame(3005,4.9,(7,6,24,33)),15,1))

    def test_bad_fields_fail_closed(self):
        before, after = frame(), frame(110, 4.35, (7, 6, 24, 33))
        for key, value in (("tick", 100.0), ("tick", -1), ("hand", None),
                           ("hand", [6, [], 24, 33]), ("band", False), ("band", 1),
                           ("elixir", "8"), ("elixir", float("nan")), ("elixir", 10.1)):
            self.assertFalse(self.check(dict(before, **{key:value}), after, 15, 1))
            self.assertFalse(self.check(before, dict(after, **{key:value}), 15, 1))
        for invalid in (None, [], {}, {"band": True}):
            self.assertFalse(self.check(invalid, after, 15, 1))
        for dt in (-1, True, None, float("nan"), float("inf")):
            self.assertFalse(self.check(before, after, 15, dt))
        for card in (None, [], 15.0, 7):
            self.assertFalse(self.check(before, after, card, 1))


if __name__ == "__main__":
    unittest.main()

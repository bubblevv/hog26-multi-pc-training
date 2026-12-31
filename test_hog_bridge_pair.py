import unittest

from hog_engine.defense import bridge_pair, waves as w


class BridgePairTests(unittest.TestCase):
    def wave(self, hog_x, deck=(2, 4, 0, 1, 3, 5, 6, 7)):
        return w.Wave(2026122905 + hog_x, deck, 10000,
                      ((0, "hog-rider", "base", hog_x, 17),))

    def test_exact_bridge_routes_hold_both_seats(self):
        for hog_x, route_index in ((1, 0), (16, 1)):
            cases = w.pair(self.wave(hog_x), ())
            route = bridge_pair.route_plans(cases[0].public)[route_index]
            pair = tuple(bridge_pair.play(case, route) for case in cases)
            self.assertEqual(tuple(result.loss for result in pair), (0, 0))
            self.assertEqual(tuple(result.cost for result in pair), (3, 3))

    def test_route_requires_both_cards_in_hand_and_exact_bridge_point(self):
        unavailable = w.pair(self.wave(16, (2, 0, 1, 3, 4, 5, 6, 7)), ())[0]
        shifted = w.pair(w.Wave(2026122906, (2, 4, 0, 1, 3, 5, 6, 7), 10000,
                               ((0, "hog-rider", "base", 15, 17),)), ())[0]
        self.assertEqual(bridge_pair.route_plans(unavailable.public), ())
        self.assertEqual(bridge_pair.route_plans(shifted.public), ())


if __name__ == "__main__":
    unittest.main()

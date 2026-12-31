"""Offline integration checks for the field worker and generation 84."""
import unittest
from itertools import combinations

import arena
from field_agent import EXE, Policy
from field_vision import Card


HP = [3584] * 4


def card(cid, x=178, *, color=51.7, match=.86):
    return Card(id=cid, x=x, y=1110, width=124, match=match, color=color)


@unittest.skipUnless(EXE.exists() and (arena.OUT/'hog26_03/g0084.json').exists(),
                     "requires build_field.py and the trained g0084 checkpoint")
class FieldAgentTest(unittest.TestCase):
    def test_all_hand_subsets_and_gray_slot_masks(self):
        costs = dict(zip(arena.IDS, arena.COST))
        positions = (
            (0, 10, HP, []),
            (1220, 4, [0, 1290, 183, 3350], [[1, 5.33, 14, 1250, 0], [1, 11, 9.1, 470, 1]]),
            (1910, 2, [254, 1760, 3100, 0], [[1, 5.33, 14, 1250, 0]]),
        )
        with Policy() as agent:
            for size in range(1, 5):
                for ids in combinations(arena.IDS, size):
                    for mask in range(1 << size):
                        cards = [card(cid, 178 + i * 139, color=0 if mask & (1 << i) else 46)
                                 for i, cid in enumerate(ids)]
                        for tick, e, hp, bodies in positions:
                            action = agent.choose(tick, e, cards, hp, bodies)
                            if action is not None:
                                valid = [c.id for c in cards if c.ready and costs[c.id] <= e]
                                self.assertIn(action.card, valid, (cards, tick, e))

    def test_partial_hand_and_unavailable_cards(self):
        with Policy() as agent:
            for cards in ([], [card(99)], [card(24, color=3.1)],
                          [card(24, match=.65)], [card(24), card(24, 310)]):
                self.assertIsNone(agent.choose(0, 10, cards, HP, []))
            # The only real card would pass if a dummy Hog leaked into hogReady.
            play = agent.choose(0, 4, [card(24)], HP, [])
            self.assertEqual((play.card, play.x, play.y), (24, 3, 4))
            # Gray Skeletons would normally outscore Hog, even with full elixir.
            mixed = [card(24, color=4), card(-1, 320), card(15, 460)]
            self.assertEqual(agent.choose(0, 10, mixed, HP, []).card, 15)
            self.assertIsNone(agent.choose(0, 10, [card(25)], HP, []))

    def test_tower_order_cost_and_observed_units(self):
        with Policy() as agent:
            hp = [1250, 2100, 206, 3584]
            self.assertIsNone(agent.choose(800, 3.99, [card(7)], hp, []))
            play = agent.choose(800, 4, [card(7)], hp, [])
            self.assertEqual((play.card, play.x, play.y), (7, 3, 27))
            hand = [card(cid, 178+i*139) for i, cid in enumerate((15, 6, 40, 25))]
            self.assertIsNone(agent.choose(800, 6, hand, HP, []))
            play = agent.choose(800, 6, hand, HP, [[1, 3.13, 13, 1500, 1]])
            self.assertEqual((play.card, play.x, play.y), (6, 7, 9))

    def test_only_confirmed_plays_affect_timing(self):
        with Policy() as agent:
            play = agent.choose(50, 10, [card(15)], HP, [])
            self.assertEqual(play, agent.choose(51, 10, [card(15)], HP, []))
            self.assertGreater(play.score, 0)
            agent.commit(51, play)
            self.assertIsNone(agent.choose(60, 10, [card(24)], HP, []))
            self.assertEqual(agent.choose(61, 10, [card(24)], HP, []).card, 24)
            # Compare against an equally recent deployment of a non-Hog card.
            body = [[1, 3, 13, 800, 0]]
            self.assertEqual(agent.choose(61, 7, [card(72)], HP, body).card, 72)
        with Policy() as fresh:
            fresh.commit(51, fresh.choose(51, 10, [card(24)], HP, []))
            self.assertIsNone(fresh.choose(61, 7, [card(72)], HP, body))

    def test_malformed_frame_does_not_desynchronize_worker(self):
        with Policy() as agent:
            for e, hp, bodies in ((float("nan"), HP, []), (10, HP[:3], []),
                                  (10, HP, [[1, 4, 5, 80]]),
                                  (10, HP, [[1, 3, 34, 800, 0]])):
                with self.assertRaises(ValueError):
                    agent.choose(0, e, [card(15)], hp, bodies)
            self.assertEqual(agent.choose(0, 10, [card(15)], HP, []).card, 15)


if __name__ == "__main__":
    unittest.main()

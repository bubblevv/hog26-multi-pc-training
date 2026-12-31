"""卫队猪出牌统计的窗口边界、分母和换路检查。"""
import json
import unittest

from tactics import summarize


def play(t, card, x=3, fee=5):
    return dict(seconds=t, side="对手" if card == 82 else "我方",
                card_id=card, x=x, elixir_before=fee)


def game(*events, end=180):
    return dict(deck=1, seconds=end, events=events)


class TacticsTest(unittest.TestCase):
    def test_adjacent_hogs_never_cross_games(self):
        first = game(play(1, 15, fee=7), play(3, 24), play(5, 82), play(9, 6),
                     play(13, 72), play(16, 33), play(20, 15, x=14, fee=6.99))
        second = game(play(5, 15, fee=4))
        result = summarize(iter([first, second, game(play(8, 24)), dict(deck=0)]))
        raw = result["raw"]
        self.assertEqual(raw["games"], 3)
        self.assertEqual(raw["games_with_hog"], 2)
        self.assertEqual(raw["first_hog_seconds"], 3)
        self.assertEqual(raw["reserve_median"], 2.99)
        self.assertEqual(raw["reserve_ge3"], 1)
        self.assertEqual(raw["hog_plays"], 3)
        self.assertEqual(raw["adjacent_hogs"], 1)
        self.assertEqual(raw["four_card_cycles"], 1)
        self.assertEqual(raw["lane_changes"], 1)
        self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))

    def test_simultaneous_actions_and_incomplete_windows(self):
        simultaneous = game(play(5, 82), play(5, 25), play(7, 24), play(10, 25))
        reversed_order = game(play(5, 25), play(5, 82), play(7, 24), play(10, 25))
        self.assertEqual(summarize([simultaneous]), summarize([reversed_order]))
        raw = summarize([simultaneous, game(play(1, 82), play(6.5, 25)),
                         game(play(175, 82), play(176, 25)),
                         game(play(175, 82), play(175.5, 25), end=180.1)])["raw"]
        self.assertEqual(raw["royal_hogs"], 4)
        self.assertEqual(raw["windows"], 3)
        self.assertEqual(raw["windows_with_cannon"], 2)
        self.assertEqual(raw["median_cannon_delay_seconds"], 2.75)
        self.assertEqual(raw["first_after_royal_hogs"],
                         {"骷髅兵": 1, "未出牌": 1, "加农炮": 1})

    def test_no_events(self):
        result = summarize([game()])
        self.assertTrue(all(item["value"] == "无样本" for item in result["metrics"]))
        self.assertEqual(result["raw"]["windows"], 0)
        self.assertIsNone(result["raw"]["median_cannon_delay_seconds"])
        self.assertEqual(len(result["metrics"]), 8)
        self.assertEqual(len(summarize([])["metrics"]), 8)


if __name__ == "__main__":
    unittest.main()

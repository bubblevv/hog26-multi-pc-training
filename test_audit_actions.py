"""Independent fixtures for the exported Recruits game and event tables."""
import csv
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from audit_actions import audit


class ActionAuditTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.games = [
            ["策略", "对手", "种子", "席位", "结果", "秒数", "我方出牌", "对手出牌",
             "我方耗费", "对手耗费", "野猪骑士", "火枪手", "戈仑冰人", "加农炮",
             "骷髅兵", "冰雪精灵", "火球", "复仇滚木"],
            ["初始", "巨人", 10, 0, "胜", 20, 0, 0, 0, 0] + [0] * 8,
            ["初始", "卫队猪变体", 11, 0, "胜", 110, 6, 2, 18, 10, 2, 1, 1, 1, 1, 0, 0, 0],
            ["初始", "卫队猪变体", 11, 1, "负", 180, 2, 2, 7, 10, 1, 0, 0, 1, 0, 0, 0, 0],
            ["初始", "卫队猪变体", 12, 0, "平", 180, 0, 0, 0, 0] + [0] * 8,
            ["初始", "卫队猪变体", 12, 1, "平", 180, 0, 0, 0, 0] + [0] * 8,
        ]
        self.log = [
            ["策略", "种子", "席位", "秒数", "出牌方", "卡牌", "X", "出牌前费用"],
            ["初始", 11, 0, 10, "我方", "野猪骑士", 3, 7],
            ["初始", 11, 0, 20, "对手", "皇家野猪", 3, 6],
            ["初始", 11, 0, 20, "我方", "骷髅兵", 7, 6],
            ["初始", 11, 0, 22, "我方", "火枪手", 7, 6],
            ["初始", 11, 0, 25, "我方", "加农炮", 7, 3],
            ["初始", 11, 0, 35, "我方", "戈仑冰人", 3, 3],
            ["初始", 11, 0, 40, "对手", "皇家野猪", 3, 6],
            ["初始", 11, 0, 50, "我方", "野猪骑士", 14, 6.99],
            ["初始", 11, 1, 20, "我方", "野猪骑士", 3, 4],
            ["初始", 11, 1, 80, "对手", "皇家野猪", 3, 9],
            ["初始", 11, 1, 80.5, "我方", "加农炮", 7, 7],
            ["初始", 11, 1, 175, "对手", "皇家野猪", 3, 6],
        ]

    def run_audit(self, summary=None):
        with (self.folder / "games.csv").open("w", encoding="utf-8-sig", newline="") as g:
            csv.writer(g).writerows(self.games)
        with gzip.open(self.folder / "actions.csv.gz", "wt", encoding="utf-8-sig", newline="") as a:
            csv.writer(a).writerows(self.log)
        return audit(self.folder, summary)

    def test_windows_costs_cycles_results_and_empty_game(self):
        split = self.run_audit()["初始"]
        self.assertEqual(split["胜"]["reserve_median"], 2.995)
        self.assertEqual(split["负"]["windows"], 1)
        self.assertEqual(split["平"]["games"], 2)
        self.assertIsNone(split["平"]["first_hog_seconds"])
        self.assertEqual(split["全部"], dict(
            games=4, openers={"野猪骑士": 2}, games_with_hog=2, first_hog_seconds=15,
            hog_plays=3, reserve_median=2.99, reserve_ge3=1, adjacent_hogs=1,
            four_card_cycles=1, lane_changes=1, royal_hogs=4, windows=3,
            first_after_royal_hogs={"火枪手": 1, "未出牌": 1, "加农炮": 1},
            windows_with_cannon=2, median_cannon_delay_seconds=2.75))
        self.assertEqual(split, json.loads(json.dumps(split, allow_nan=False)))

    def test_summary_disagrees(self):
        summary = {"baseline_tactics": {"raw": self.run_audit()["初始"]["全部"]}, "runs": []}
        self.run_audit(summary)
        summary["baseline_tactics"]["raw"]["lane_changes"] += 1
        with self.assertRaisesRegex(ValueError, "lane_changes"):
            self.run_audit(summary)

    def test_summary_result_counts(self):
        self.games.extend([["训练", *row[1:]] for row in self.games[1:]])
        self.log.extend([["训练", *row[1:]] for row in self.log[1:]])
        raw = self.run_audit()["初始"]["全部"]
        counts = dict(wins=1, losses=1, draws=2)
        matchup = dict(opponent="卫队猪变体", initial=counts, trained=counts.copy(), seed_start=11)
        run = dict(id="训练", tactics=dict(raw=raw), evaluation=dict(matchups=[matchup]))
        summary = dict(baseline_tactics=dict(raw=raw), runs=[run], deals=2)
        self.run_audit(summary)
        with self.assertRaisesRegex(ValueError, "换边赛程"):
            self.run_audit(dict(summary, deals=3))
        self.games[-1][4] = "胜"  # Totals stay unchanged, but outcome groups differ.
        with self.assertRaisesRegex(ValueError, "训练 胜局数"):
            self.run_audit(summary)

    def test_corrupt_tables(self):
        for table, row, column, wrong in [
            (self.log, 2, 2, 1), (self.log, 1, 3, 30), (self.log, 1, 7, 2), (self.log, 1, 6, "nan"),
            (self.games, 2, 9, 12), (self.games, 2, 10, 0), (self.log, 2, 4, "我方")
        ]:
            with self.subTest(row=row, column=column, wrong=wrong):
                original = table[row][column]
                table[row][column] = wrong
                with self.assertRaises(ValueError):
                    self.run_audit()
                table[row][column] = original
        extra = self.log.pop()
        with self.assertRaises(ValueError):
            self.run_audit()
        self.log.extend([extra, extra])
        with self.assertRaises(ValueError):
            self.run_audit()


if __name__ == "__main__":
    unittest.main()

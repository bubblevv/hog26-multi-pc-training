"""Contract and tactical guardrails for the offline 2.6 reference."""
import json
import unittest

import dec_arena
import defense_cards as guide


class DefenseCatalogTests(unittest.TestCase):
    def test_every_training_card_has_distinct_guidance_and_catalog_cost(self):
        self.assertEqual(len(guide.CARDS), 124)
        self.assertEqual(set(guide.CARDS), set(dec_arena.CARDS))
        self.assertEqual(len({v["name"] for v in guide.CARDS.values()}), 124)
        self.assertEqual(len({v["answer"] for v in guide.CARDS.values()}), 124)
        for slug, row in guide.CARDS.items():
            with self.subTest(slug=slug):
                for field in ("name", "role", "effect", "answer", "fallback", "reserve", "group", "cost_label"):
                    self.assertIsInstance(row[field], str)
                    self.assertTrue(row[field].strip())
                self.assertEqual(row["cost"], dec_arena.CARDS[slug]["cost"])
                self.assertEqual(row["supported"], slug in dec_arena.BASE)
        self.assertTrue(guide.validate())
        self.assertEqual(json.loads(json.dumps(guide.CARDS)), guide.CARDS)

    def test_our_deck_describes_timing_use_combos_and_resource_errors(self):
        self.assertEqual(set(guide.OWN), {dec_arena.name(i) for i in dec_arena.FORMS[0]})
        for slug, row in guide.OWN.items():
            with self.subTest(slug=slug):
                self.assertEqual(row["name"], guide.CARDS[slug]["name"])
                self.assertEqual(row["cost"], guide.CARDS[slug]["cost"])
                for key in ("role", "use", "timing", "combo", "mistake", "reserve"):
                    self.assertTrue(row[key].strip())
        self.assertIn("对空", guide.OWN["musketeer"]["role"])
        self.assertIn("不能对空", guide.OWN["cannon"]["use"])

    def test_missing_simulations_and_variable_costs_cannot_look_fixed(self):
        missing = {key for key, row in guide.CARDS.items() if not row["supported"]}
        self.assertEqual(missing, {"minion-giant", "barbarian-king"})
        for slug in missing:
            self.assertIn("无法验证", guide.CARDS[slug]["effect"])
        self.assertIn("上一张", guide.CARDS["mirror"]["cost_label"])
        self.assertIn("3费", guide.CARDS["spirit-empress"]["cost_label"])
        self.assertIn("6费", guide.CARDS["spirit-empress"]["cost_label"])

    def test_priority_matchups_describe_the_actual_defensive_decisions(self):
        terms = {"golem": ("沉底", "分裂", "加农炮"), "balloon": ("火枪手", "拉", "炸弹"),
                 "goblin-barrel": ("偏", "滚木", "落点"), "hog-rider": ("加农炮", "桥", "地震"),
                 "miner": ("出土", "骷髅兵", "毒药"), "x-bow": ("锁", "冰人"),
                 "electro-giant": ("加农炮", "火枪手", "雷电")}
        for slug, words in terms.items():
            text = " ".join(guide.CARDS[slug][k] for k in ("effect", "answer", "fallback", "reserve"))
            with self.subTest(slug=slug):
                for word in words:
                    self.assertIn(word, text)


if __name__ == "__main__":
    unittest.main()

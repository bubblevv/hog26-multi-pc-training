"""Small, hand-counted counterexamples to false attribution of card responses."""
import unittest

import defense_expert as de


def play(t, side, card, x=3, y=None):
    if y is None:
        y = 10 if side else 17
    return [t, side, "play_card", card, 1000*x+500, 1000*y+500]


def skill(t, side):
    return [t, side, "activate_ability", None, None, None]


def replay(*actions):
    return {"split": "train", "actions": list(actions)}


class DefenseHistoryTests(unittest.TestCase):
    def test_right_and_flipped_coordinates_are_aligned(self):
        normal = replay(play(60, 0, "hog-rider", 1), play(81, 1, "cannon-ev1", 8, 10), skill(160, 0))
        right = replay(play(60, 0, "hog-rider", 16), play(90, 1, "cannon", 9, 9), skill(165, 0))
        rotated = replay(play(60, 0, "hog-rider", 16, 14), play(100, 1, "cannon", 9, 21), skill(200, 0))
        result = de.analyze([normal, right, rotated])
        leaders = de.priors("hog-rider", "bridge", result)
        self.assertEqual(len(leaders), 1)
        self.assertEqual(leaders[0]["n"], 3)
        self.assertEqual(leaders[0]["card"], "cannon")
        self.assertEqual(leaders[0]["cell"], [8, 10])
        self.assertEqual(leaders[0]["common"], [8, 10])
        self.assertEqual(leaders[0]["seconds"], 1.5)

    def test_complete_windows_have_an_open_left_and_closed_right_boundary(self):
        a = de.analyze([replay(play(20, 0, "balloon"), play(20, 1, "cannon"),
                               play(120, 1, "musketeer"), play(121, 0, "balloon"),
                               play(220, 1, "skeletons"))])
        r = a["cards"]["balloon"]
        self.assertEqual((r["observed"], r["truncated"]), (2, 1))
        self.assertEqual(r["all"]["windows"], 1)
        self.assertEqual(r["all"]["first"][0]["card"], "musketeer")
        self.assertEqual(r["all"]["first"][0]["seconds"], 5)
        self.assertEqual(r["clean"]["windows"], 0)
        self.assertEqual(r["excluded"], {"same_tick": 1})

    def test_an_ambiguous_first_action_is_not_reassigned_to_a_later_play(self):
        a = de.analyze([replay(play(0, 0, "miner"), play(50, 1, "ice-spirit"),
                               play(50, 1, "skeletons"), play(60, 1, "cannon"), skill(120, 0))])
        r = a["cards"]["miner"]
        self.assertEqual(r["all"]["tied"], 1)
        self.assertEqual(r["all"]["first"], [])
        self.assertEqual(r["excluded"], {"tie": 1})

    def test_follow_up_at_reply_time_or_before_cannot_claim_a_clean_hit(self):
        rows = [replay(play(0, 0, "balloon", 1), play(t, 0, "freeze", 2, 7),
                       play(25, 1, "musketeer"), skill(125, 1)) for t in [20, 25]]
        result = de.analyze(rows)
        r = result["cards"]["balloon"]
        self.assertEqual(r["all"]["first"][0]["n"], 2)
        self.assertEqual(r["excluded"], {"follow": 2})
        self.assertEqual(result["cards"]["freeze"]["clean"]["windows"], 0)
        self.assertEqual(de.priors("balloon", data=result), [])

    def test_close_combos_and_skill_interference_are_separated(self):
        rows = [
            replay(play(5, 0, "lumberjack"), play(31, 0, "balloon"), play(55, 1, "musketeer"), skill(131, 0)),
            replay(play(16, 1, "skeletons"), play(31, 0, "balloon"), play(55, 1, "cannon"), skill(131, 0)),
            replay(play(31, 0, "balloon"), skill(40, 0), play(55, 1, "musketeer"), skill(131, 0)),
            replay(play(31, 0, "balloon"), play(35, 1, "ice-spirit"), skill(131, 0)),
            replay(play(31, 0, "balloon"), play(100, 1, "cannon"), play(101, 0, "freeze"), skill(131, 0)),
        ]
        r = de.analyze(rows)["cards"]["balloon"]
        self.assertEqual(r["excluded"], {"enemy_chain": 1, "own_chain": 1, "ability": 1, "early": 1})
        self.assertEqual(r["clean"]["windows"], 1)
        self.assertEqual(r["clean"]["first"][0]["card"], "cannon")
        self.assertEqual(r["prior_pairs"]["lumberjack"]["first"][0]["card"], "musketeer")

    def test_no_response_and_unknown_coordinate_do_not_invent_a_point(self):
        missing = [60, 1, "play_card", "the-log", None, None]
        r = de.analyze([
            replay(play(0, 1, "ice-golem"), play(40, 0, "goblin-barrel", 14, 6), missing, skill(140, 0)),
            replay(play(0, 1, "ice-golem"), play(40, 0, "goblin-barrel", 3, 6), play(141, 1, "cannon")),
        ])["cards"]["goblin-barrel"]
        z = r["zones"]["center"]
        self.assertEqual((z["windows"], z["none"]), (2, 1))
        self.assertIsNone(z["first"][0]["cell"])
        self.assertIsNone(z["first"][0]["common"])

    def test_mana_and_recent_cards_only_use_strictly_earlier_plays(self):
        # Fireball consumes four mana, leaving 2 + 28/56 = 2.5 on the threat.
        r = de.analyze([
            replay(play(0, 1, "fireball"), play(28, 0, "hog-rider"),
                   play(58, 1, "cannon"), skill(128, 0)),
            replay(play(0, 1, "cannon"), play(56, 0, "hog-rider"),
                   play(70, 1, "hog-rider"), skill(156, 0)),
            replay(skill(0, 1), play(56, 0, "hog-rider"),
                   play(84, 1, "skeletons"), skill(156, 0)),
        ])["cards"]["hog-rider"]
        self.assertEqual(r["mana"]["lt3"]["first"][0]["card"], "cannon")
        self.assertEqual(r["mana"]["4to7"]["first"][0]["card"], "hog-rider")
        self.assertEqual(r["mana"]["unknown"]["first"][0]["card"], "skeletons")
        self.assertEqual(r["recent4"]["spent"]["first"][0]["card"], "hog-rider")

    def test_positions_describe_the_cast_not_the_eventual_target(self):
        for card, xy, zone in [
            ("golem", (9, 31), "back"), ("electro-giant", (15, 17), "bridge"),
            ("miner", (14, 4), "deep"), ("miner", (1, 6), "outer"),
            ("miner", (12, 6), "inner"), ("miner", (1, 8), "front"),
            ("goblin-barrel", (14, 7), "front"), ("goblin-barrel", (3, 5), "rear"),
            ("goblin-barrel", (14, 3), "deep"), ("goblin-barrel", (14, 6), "center"),
        ]:
            self.assertEqual(de.zone(card, xy), zone, (card, xy))

    def test_two_card_sequences_stop_on_intervening_foe_or_simultaneous_second(self):
        first = [play(0, 0, "hog-rider", 1), play(20, 1, "ice-spirit")]
        second = play(50, 1, "cannon")
        rows = [replay(*first, *tail, skill(140, 0)) for tail in (
            [second], [play(31, 0, "freeze", 2, 7), second], [second, play(50, 1, "ice-golem")],
            [skill(35, 1), second], [play(101, 1, "cannon")], [second, play(55, 0, "archers")])]
        r = de.analyze(rows)["cards"]["hog-rider"]
        group = r["sequences"]
        self.assertEqual(group["conflict"], 3)
        self.assertEqual(group["single"], 1)
        self.assertEqual(group["pairs"], [dict(first="ice-spirit", second="cannon", n=2,
                                                first_seconds=1, second_seconds=2.5, gap=1.5)])

    def test_sequences_require_a_complete_clean_window_with_a_first_reply(self):
        threat = play(0, 0, "archers")
        first = play(20, 1, "ice-spirit")
        second = play(50, 1, "cannon")
        end = skill(120, 0)
        r = de.analyze([
            replay(threat, first, second),  # truncated
            replay(threat, play(101, 1, "cannon")),  # no reply
            replay(threat, play(4, 1, "skeletons"), first, second, end),
            replay(threat, first, play(20, 1, "skeletons"), second, end),
            replay(threat, first, skill(20, 0), second, end),
        ])["cards"]["archers"]
        self.assertEqual((r["truncated"], r["clean"]["windows"], r["clean"]["none"]), (1, 1, 1))
        self.assertEqual(r.get("sequences"), dict(single=0, conflict=0, pairs=[]))

    def test_second_tick_interference_cannot_be_skipped_for_a_later_card(self):
        first = [play(0, 0, "hog-rider"), play(20, 1, "ice-spirit")]
        second = play(50, 1, "cannon")
        foe = play(50, 0, "freeze")
        rows = [replay(*first, *tail, play(80, 1, "skeletons"), skill(120, 0)) for tail in (
            [skill(30, 0), second], [second, skill(50, 0)], [skill(50, 1), second],
            [foe, second], [second, foe], [second, play(50, 1, "ice-golem")])]
        r = de.analyze(rows)["cards"]["hog-rider"]
        self.assertEqual(r["clean"]["windows"], 6)
        self.assertEqual(r.get("sequences"), dict(single=0, conflict=6, pairs=[]))

    def test_sequences_use_original_deadline_and_median_of_observed_gaps(self):
        # Delays are relative to tick 60. Gaps are 80, 20 and 40 ticks.
        rows = [replay(play(60, 0, "archers"), play(60+a, 1, "ice-spirit"),
                       play(60+b, 1, card), play(61+b, 1, "skeletons"), skill(180, 0))
                for a, b, card in [(10, 90, "cannon"), (20, 40, "cannon-ev1"),
                                    (60, 100, "cannon"), (80, 101, "cannon")]]
        r = de.analyze(rows)["cards"]["archers"]
        self.assertEqual(r.get("sequences"), dict(single=1, conflict=0, pairs=[
            dict(first="ice-spirit", second="cannon", n=3, first_seconds=1, second_seconds=4.5, gap=2)
        ]))

    def test_observed_training_coverage_and_first_counts_match_frozen_playbook(self):
        import json
        archive = de.ROOT/"output"/"dec25"/"playbook.json"
        if not (de.OUT.is_file() and archive.is_file()):
            self.skipTest("Optional local train summaries missing")
        old = json.loads(archive.read_text("utf8"))
        new = de.load()
        self.assertEqual(new["split"], "train")
        self.assertEqual(new["views"], old["views"])
        self.assertEqual(new["ambiguous"], old["ambiguous"])
        self.assertEqual(set(new["cards"]), set(de.CARDS))
        for c, r in new["cards"].items():
            a, clean = r["all"], r["clean"]
            old_answer = old["answers"].get(c, {"windows": 0, "first": {}})
            self.assertEqual(a["windows"], old_answer["windows"], c)
            self.assertEqual({x["card"]: x["n"] for x in a["first"]}, old_answer["first"], c)
            self.assertEqual(a["windows"]+r["truncated"], r["observed"], c)
            self.assertEqual(clean["windows"] + sum(r["excluded"].values()), a["windows"], c)
            for k in ["zones", "mana", "recent4"]:
                if k in r:
                    self.assertEqual(sum(x["windows"] for x in r[k].values()), clean["windows"], c)
            if "sequences" in r:
                seq = r["sequences"]
                self.assertEqual(seq["single"] + seq["conflict"] + sum(x["n"] for x in seq["pairs"]),
                                 clean["windows"] - clean["none"], c)
            self.assertTrue(de.sentence(c, new))

    def test_invalid_input_and_no_coverage(self):
        row = replay(play(4, 1, "cannon"), play(5, 0, "hog-rider"))
        with self.assertRaises(ValueError):
            de.analyze([dict(row, split="test")])
        with self.assertRaises(ValueError):
            de.analyze([replay(*row["actions"][::-1])])
        result = de.analyze([replay(play(0, 0, "miner"), play(100, 1, "fireball"))])
        self.assertEqual(result["ambiguous"], 1)
        self.assertEqual(de.priors("barbarian-king", data=result), [])
        self.assertIn("没有", de.sentence("barbarian-king", result))


if __name__ == "__main__":
    unittest.main()

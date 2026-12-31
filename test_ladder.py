"""Integration tests with the pinned, optional offline training library."""
import importlib.util
import json
from pathlib import Path
import unittest

AVAILABLE = importlib.util.find_spec("royalesim") or (Path(__file__).parent / ".lib/level_sim/royalesim").is_dir()


@unittest.skipUnless(AVAILABLE, "requires royalesim 0.1.76")
class LadderTests(unittest.TestCase):
    def test_reference_stats_at_every_level_against_unit_and_hero_tables(self):
        from hog_engine import cards, ladder
        source = json.loads(ladder.runtime().EMBEDDED_CARDS_172612006_20261207_JSON)
        units = source["units"].copy()
        for hero in source["hero_forms"]:
            units.update(hero["tables"]["units"])
        for level in range(11, 17):
            power = source["rarities"]["Common"]["multiplier_percent_by_level"][level - 1]
            for slug, card in cards.load_catalog(level)["cards"].items():
                for form in card["forms"].values():
                    for unit in form["units"]:
                        ref = units[unit["key"]]
                        key = (level, slug, unit["key"])
                        self.assertEqual(unit["hp"], ref["hitpoints"] * power // 100, key)
                        if ref.get("shield_hitpoints"):
                            self.assertEqual(unit["shield_hp"], ref["shield_hitpoints"] * power // 100, key)
                        if ref.get("damage"):
                            # The December 16 balance update supersedes December 7.
                            base = 164 if slug == "barbarian-king" else ref["damage"]
                            self.assertEqual(unit["attack"]["damage"], base * power // 100, key)

    def test_all_tower_hp_and_first_shot_in_runtime(self):
        from hog_engine import cards
        from hog_engine.ladder import Match
        m = Match(1, 0, "mirror")
        target = m.by_slug["giant"]
        for lv in range(11, 17):
            for tower, data in cards.load_catalog(lv)["towers"].items():
                king = tower == "king"
                pos = (162000, 133000) if king else (63000, 198000)
                flank = None if tower in ("king", "princess") else data["key"]
                m.battle.reset(1, m.decks, 0, 100, [10000]*2, None, [(1, target, *pos, -1)],
                               tower_levels=[lv, 11], king_levels=[lv, 11], tower_troops=[flank, None],
                               king_wake_ms=[15000 if king else -1, -1])
                s = m.state
                self.assertEqual(s["players"][0]["tower_max_hp"][0 if king else 1], data["hp"], (tower, lv))
                initial = next(e[7] for e in s["entities"] if e[3] == target)
                for _ in range(60):
                    m.battle.step([], 1)
                    hp = next(e[7] for e in m.state["entities"] if e[3] == target)
                    if hp < initial:
                        break
                self.assertEqual(initial - hp, data["attack"]["damage"], (tower, lv))

    def test_direct_spell_damage_to_tower_in_runtime_for_every_level(self):
        from hog_engine import cards
        from hog_engine.ladder import Match, centre
        m = Match(1, 0, "mirror")
        for lv in range(11, 17):
            for name, card in cards.load_catalog(lv)["cards"].items():
                spell = card["forms"]["base"].get("spell", {})
                hit = spell.get("tower_damage", spell.get("tower_damage_by_targets", [None])[0])
                if hit is None:
                    continue
                cid = m.by_slug[name]
                hand = [cid] + [c for c in m.decks[0] if c != cid][:7]
                m.battle.reset(1, [hand, m.decks[1]], 0, 100, [10000]*2, None, [],
                               levels=[[lv]*8, [11]*8], tower_levels=[11, 16])
                initial = m.state["players"][1]["tower_hp"][1]
                tap = centre(3, 14 if name == "the-log" else 25, 0)
                self.assertEqual(m.battle.step([(0, 0, *tap)], 1)[0][1], 0, (name, lv))
                for _ in range(100):
                    hp = m.state["players"][1]["tower_hp"][1]
                    if hp < initial:
                        break
                    m.battle.step([], 1)
                self.assertEqual(initial - hp, hit, (name, lv))

    def test_both_seats_and_independent_card_tower_king_levels(self):
        from hog_engine.ladder import Match, Side
        for seat in (0, 1):
            m = Match(33, seat, "mirror", Side(16, "dagger-duchess", 15, 16, {"hog-rider": 11}),
                      Side(15, "royal-chef", 16, 15), shuffle=False)
            s = m.state
            self.assertEqual(s["players"][seat]["tower_max_hp"], [7728, 4013, 4013])
            self.assertEqual(s["players"][1-seat]["tower_max_hp"], [7032, 4302, 4302])
            m.battle.step([(seat, 0, *m.point(1, seat))], 25)
            hog = next(e for e in m.state["entities"] if e[3] == m.by_slug["hog-rider"])
            self.assertEqual((hog[8], hog[21]), (1697, 11))

    def test_visible_level_differences_and_no_unplayed_enemy_card_leak(self):
        from hog_engine.ladder import Match, Side
        import numpy as np
        a = Match(12, 0, "mirror")
        b = Match(12, 0, "mirror", enemy=Side(overrides={"fireball": 11}))
        c = Match(12, 0, "mirror", mine=Side(overrides={"fireball": 11}))
        x, bias = a.observe(a.state, 0)
        np.testing.assert_array_equal(x, b.observe(b.state, 0)[0])
        self.assertFalse(np.array_equal(x, c.observe(c.state, 0)[0]))
        self.assertEqual(len(bias), 49)

    def test_every_opening_point_is_legal_and_both_sides_mirror(self):
        from hog_engine.ladder import Match
        m = Match(17, 0, "mirror", shuffle=False)
        for offset in (0, 4):
            deck = m.decks[0][offset:] + m.decks[0][:offset]
            m.battle.reset(17, [deck, deck], 0, 100, [10000]*2, None, [])
            for i in range(24):
                action = 1 + 6*offset + i
                x, y = m.point(action, 0)
                self.assertEqual(m.point(action, 1), (x, 32*18000-y))
                for seat in (0, 1):
                    self.assertEqual(m.battle.check_deploy(seat, i//6, *m.point(action, seat)), 0, action)
        self.assertNotEqual(m.battle.check_deploy(0, 3, 63000, 279000), 0)

    def test_opening_elixir_is_the_pinned_table_default(self):
        from hog_engine.ladder import Match
        m = Match(11, 0, "mirror", shuffle=False)
        self.assertEqual([p["elixir_milli"] for p in m.state["players"]], [7607, 7607])

    def test_existing_cannon_does_not_block_a_different_legal_new_grid_cell(self):
        from hog_engine.ladder import Match, centre
        m = Match(2, 0, "mirror", shuffle=False)
        for seat in (0, 1):
            # The legacy action 19 was (6, 10), near the existing cannon.
            # The actual action is (8, 10) and can be played unchanged.
            building = (seat, m.by_slug["cannon"], *centre(5, 9, seat), -1)
            m.battle.reset(2, m.decks, 0, 100, [10000]*2, None, [building])
            _, bias = m.observe(m.state, seat)
            tap = centre(8, 10, seat)
            receipt = m.battle.step([(seat, 3, *tap)], 1)[0]
            self.assertEqual((receipt[1], *receipt[-2:]), (0, *tap))
            self.assertGreater(bias[19], -100)

    def test_forward_points_only_open_in_the_destroyed_lane_for_both_seats(self):
        from hog_engine.ladder import Match, centre
        m = Match(2, 0, "mirror", shuffle=False)
        hp = m.state["players"][0]["tower_max_hp"]
        for seat in (0, 1):
            for left, right in ((False, False), (True, False), (False, True), (True, True)):
                enemy = [hp[0], 0 if left else hp[1], 0 if right else hp[2]]
                towers = [hp, enemy] if seat == 0 else [enemy, hp]
                for off in (0, 4):
                    hand = m.decks[0][off:] + m.decks[0][:off]
                    m.battle.reset(2, [hand]*2, 0, 100, [10000]*2, towers, [])
                    s = m.state
                    for action in range(off*6+1, off*6+25):
                        tap = m.point(action, seat, s)
                        self.assertEqual(m.battle.check_deploy(seat, (action-1)//6-off, *tap), 0)
                    self.assertEqual(m.point(3, seat, s), centre(8, 20 if left else 14, seat))
                    self.assertEqual(m.point(6, seat, s), centre(9, 20 if right else 14, seat))
                    self.assertEqual(m.point(37, seat, s), centre(8, 28, seat) if left else centre(3, 25, seat))

    def test_fireball_breakpoints_and_tower_reduction_in_runtime(self):
        from itertools import product
        from hog_engine import cards
        from hog_engine.ladder import Match
        m = Match(42, 0, "mirror")
        deck = m.decks[0]
        catalogs = {lv: cards.load_catalog(lv) for lv in range(11, 17)}
        for atk, df, against_tower in product(catalogs, catalogs, (False, True)):
            with self.subTest(attack=atk, defense=df, tower=against_tower):
                spell = catalogs[atk]["cards"]["fireball"]["forms"]["base"]["spell"]
                victim = catalogs[df]["cards"]["musketeer"]["forms"]["base"]["units"][0]
                targets = [] if against_tower else [(1, m.by_slug["musketeer"], 63000, 395000, -1)]
                m.battle.reset(1, [deck[4:]+deck[:4], deck], 0, 100, [10000]*2, None, targets,
                               levels=[[atk]*8, [df]*8], tower_levels=[atk, df])
                before = m.state["players"][1]["tower_hp"][1]
                self.assertEqual(before, catalogs[df]["towers"]["princess"]["hp"])
                if not against_tower:
                    initial = next(u[7] for u in m.state["entities"] if u[3] == m.by_slug["musketeer"])
                    self.assertEqual(initial, victim["hp"])
                result = m.battle.step([(0, 2, 63000, 459000 if against_tower else 369000)], 65)
                self.assertEqual(result[0][1], 0)
                if against_tower:
                    self.assertEqual(before - m.state["players"][1]["tower_hp"][1], spell["tower_damage"])
                else:
                    remaining = sum(u[7] for u in m.state["entities"] if u[3] == m.by_slug["musketeer"])
                    self.assertEqual(remaining, max(0, victim["hp"] - spell["damage"]))

    def test_paired_policies_finish_and_emit_usable_ppo_and_resolved_landings(self):
        from hog_engine.ladder import Match, OBS, Side
        from hog_engine import ladder_train as train
        import numpy as np
        actor = train.network(np.random.default_rng(1))
        for seat, opp in enumerate(("mirror", "giant")):
            match = Match(51, seat, opp, mine=Side(16), enemy=Side(15))
            result, path = match.play(actor, actor, np.random.default_rng(11))
            self.assertIn(result["outcome"], [-1, 0, 1])
            self.assertTrue(match.state["game_over"])
            self.assertTrue(result["plays"] and result["other_plays"])
            self.assertEqual(len(match.log), result["plays"] + result["other_plays"])
            self.assertEqual({row["level"] for row in match.log if row["owner"] == seat}, {16})
            self.assertTrue(all(0 <= e["xy"][0] < 18 and 0 <= e["xy"][1] < 32 for e in match.log))
            x, bias, acts, old, rewards, done, valid = train.batch([path])
            self.assertEqual(x.shape, (len(path), 1, OBS))
            self.assertTrue(np.isfinite(x).all() and np.isfinite(rewards).all())
            self.assertTrue(done[-1, 0] and not done[:-1].any())
            self.assertTrue((bias[np.arange(len(acts)), 0, acts[:, 0]] > -100).all())


    def test_training_resume_uses_same_levels_and_refuses_a_changed_setup(self):
        from tempfile import TemporaryDirectory
        from hog_engine import ladder_train as train
        import numpy as np
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            common = dict(root=root, run="trial", pairs=1, level=16, enemy_level=15,
                          card_level=["火球=14"], enemy_tower="royal-chef")
            train.run(updates=1, **common)
            meta, first = train.read(root/"trial")
            self.assertEqual(meta["mine"]["overrides"], {"fireball": 14})
            self.assertEqual(meta["enemy"]["tower"], "royal-chef")
            self.assertEqual(meta["enemy"]["level"], 15)
            self.assertEqual(meta["history"][0]["games"], 2)
            self.assertTrue(np.any(first["actor"]["w"] != first["initial"]["w"]))
            with self.assertRaises(ValueError):
                train.run(root=root, run="trial", updates=2, resume=True, level=11)
            train.run(root=root, run="trial", updates=2, resume=True)
            resumed, models = train.read(root/"trial")
            self.assertEqual(resumed["update"], 2)
            self.assertEqual(resumed["mine"], meta["mine"])
            self.assertEqual(resumed["enemy"], meta["enemy"])
            self.assertTrue(np.any(first["actor"]["w"] != models["actor"]["w"]))

    def test_mode_and_override_validation(self):
        from hog_engine import ladder_train as train
        args = train.settings(league=True)
        self.assertEqual([p.level for p in args], [11, 11])
        self.assertEqual([p.level for p in train.settings()], [16, 16])
        for options in (dict(league=True, enemy_level=12), dict(card_level=["骑士=11"]),
                        dict(card_level=["火球=15", "fireball=16"]), dict(enemy_level=17)):
            with self.assertRaises(ValueError):
                train.settings(**options)


    def test_four_evaluation_settings_and_cli(self):
        import subprocess, sys
        from hog_engine.ladder_train import cases
        from hog_engine.ladder import Side
        self.assertEqual([(a.level, b.level) for a, b in cases(Side(), Side())],
                         [(16, 16), (16, 15), (15, 16), (11, 11)])
        help_text = subprocess.check_output([sys.executable, "-X", "utf8", "-m", "hog_engine",
                                             "ladder-train", "--help"], encoding="utf8")
        self.assertIn("--enemy-level", help_text)
        self.assertIn("--league", help_text)



@unittest.skipUnless(AVAILABLE, "requires royalesim 0.1.76")
class LayoutTests(unittest.TestCase):
    def test_tower_centres_water_and_territory_after_tower_loss(self):
        from hog_engine.map_audit import geometry
        m = geometry()
        self.assertEqual(m["tiles"], [18, 32])
        self.assertEqual(m["centres"][0], [[9, 3], [3.5, 6.5], [14.5, 6.5]])
        self.assertEqual(m["centres"][1], [[9, 29], [3.5, 25.5], [14.5, 25.5]])
        for mode in ("intact", "left", "right", "both"):
            self.assertEqual(set(m["masks"][mode]), set(m["cells"]))
            ground = m["masks"][mode]["hog-rider"]
            self.assertEqual(len(ground), 32)
            self.assertTrue(all(len(row) == 18 for row in ground))
            self.assertEqual(ground[15][8], "~")
            self.assertEqual(ground[14][1], ".")
            self.assertEqual(ground[14][0], "#")
            for side, x in (("left", 3), ("right", 14)):
                for y in [15, 16, 17, 20]:
                    self.assertEqual(ground[y][x], "." if mode in ("both", side) else "-")
                self.assertNotEqual(ground[21][x], ".")
        self.assertEqual(m["masks"]["intact"]["fireball"][25][3], ".")
        self.assertEqual(m["masks"]["intact"]["cannon"][6][3], "r")
        self.assertTrue("upper" in m)
        self.assertEqual(m["shifts"]["intact"]["cannon"]["3,6"], [3, 3])
        self.assertEqual(m["upper"]["shifts"]["intact"]["cannon"]["3,6"], [3, 9])
        self.assertEqual(m["masks"]["intact"]["hog-rider"][4][8], "r")
        self.assertEqual(m["upper"]["masks"]["intact"]["hog-rider"][4][8], "#")
        self.assertEqual(m["cells_by_state"]["left"]["hog-rider"][2], (8, 20))
        self.assertEqual(m["cells_by_state"]["left"]["hog-rider"][5], (9, 14))

    def test_replay_heat_folds_vertical_orientation_without_mixing_lanes(self):
        from hog_engine.map_audit import replay_counts
        rows = [dict(split="train", actions=[[101, 1, "play_card", "hog-rider", 16500, y],
                                             [111, 0, "play_card", "knight", 1500, 13500]])
                for y in (17499, 14500)]
        stats = replay_counts(rows)
        self.assertEqual(stats["matches"], 2)
        self.assertEqual(stats["counts"]["hog-rider"], [[16, 14, 2]])
        mirror = replay_counts([dict(row, tag="shared-match") for row in rows])
        self.assertEqual(mirror["matches"], 1)
        self.assertEqual(mirror["views"], 2)
        self.assertEqual(mirror["counts"], stats["counts"])
        with self.assertRaises(ValueError):
            replay_counts([{**rows[0], "split": "test"}])

    def test_forward_push_cannot_reverse_the_opening_seat(self):
        from hog_engine import map_audit
        layout = json.loads((Path(__file__).parent / "data/arena_1v1.json").read_text("utf8"))
        # The last four troop placements follow a tower loss. The opening
        # spells can go toward the other side and must not decide the seat.
        for upper in (False, True):
            def tap(t, name, x, y):
                return [t, 1, "play_card", name, x*1000+500, (31-y if upper else y)*1000+500]

            row = dict(split="train", actions=[
                tap(91, "fireball", 14, 25), tap(122, "the-log", 14, 16),
                tap(203, "hog-rider", 16, 14), tap(232, "ice-spirit", 14, 14),
                tap(317, "cannon-ev1", 10, 10),
                tap(751, "skeletons", 14, 20), tap(917, "hog-rider", 14, 20),
                tap(921, "ice-golem", 14, 20), tap(991, "ice-spirit", 14, 20)])
            stats = map_audit.replay_counts([row])
            self.assertEqual(stats["counts"]["cannon"], [[10, 10, 1]])
            self.assertEqual(stats["counts"]["skeletons"], [[14, 20, 1]])
            check = map_audit.compare_placements(layout, [row])
            self.assertEqual(check["opening"], 4)
            self.assertEqual(check["requires_tower_loss"], 5)
            self.assertEqual(check["unmatched"], 0)

    def test_water_misses_keep_the_seat_and_actual_cell_even_when_it_repeats(self):
        from hog_engine import map_audit
        layout = json.loads((Path(__file__).parent / "data/arena_1v1.json").read_text("utf8"))
        row = dict(split="train", actions=[
            [104, 1, "play_card", "hog-rider", 3500, 17500],
            [501, 1, "play_card", "the-log", 4500, 16500],
            [901, 1, "play_card", "the-log", 4500, 16500]])
        summary = map_audit.compare_placements(layout, [row])
        self.assertEqual(summary["unmatched"], 2)
        self.assertEqual(summary["unmatched_by_card"], {"the-log": 2})
        self.assertEqual(summary.get("unmatched_cells"), [
            dict(card="the-log", seat="upper", x=4, y=15, count=2, masks="~~~~")])

    def test_replay_check_only_counts_reachable_positions_for_the_recorded_seat(self):
        from hog_engine import map_audit
        layout = json.loads((Path(__file__).parent / "data/arena_1v1.json").read_text("utf8"))
        rows = [dict(split="train", actions=[
            [90, 1, "play_card", "hog-rider", 8500, 4500],
            [100, 1, "play_card", "hog-rider", 8500, 20500],
            [110, 1, "play_card", "hog-rider", 1500, 14500]]),
            dict(split="train", actions=[[90, 1, "play_card", "hog-rider", 8500, 27500]])]
        summary = map_audit.compare_placements(layout, rows)
        self.assertEqual(summary["total"], 4)
        self.assertEqual(summary["opening"], 2)
        self.assertEqual(summary["requires_tower_loss"], 1)
        self.assertEqual(summary["unmatched"], 1)
        self.assertEqual(summary["candidate"], 2)
        with self.assertRaises(ValueError):
            map_audit.compare_placements(layout, [dict(rows[0], split="test")])


@unittest.skipUnless(importlib.util.find_spec("cv2"), "optional camera calibration")
class CaptureTests(unittest.TestCase):
    def test_only_two_water_bounded_spans_are_treated_as_bridges(self):
        import numpy as np
        from hog_engine import map_audit
        water = np.ones(180, dtype=bool)
        water[:7] = water[25:45] = water[135:155] = water[-3:] = False
        self.assertEqual(map_audit.bridge_spans(water), [(25, 45), (135, 155)])
        water[110:112] = False  # Too small to be a bridge.
        self.assertEqual(map_audit.bridge_spans(water), [(25, 45), (135, 155)])
        water[75:105] = False  # Obstructed river.
        self.assertIsNone(map_audit.bridge_spans(water))

"""Offline contracts for the international level-11 battle reference."""
import base64
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
requires_icons = unittest.skipUnless((ROOT / "data/card_icons").is_dir(),
                                     "Optional local card artwork is not bundled")


class BattleCardsTest(unittest.TestCase):
    def setUp(self):
        self.assertTrue((ROOT / "data/battle_cards.json").is_file(), "Missing offline card data")
        from hog_engine import cards
        self.db = cards.load_catalog()
        self.get = cards.get_card

    def test_every_form_resolves_with_its_own_identity(self):
        roster = self.db["cards"]
        self.assertEqual(len(roster), 124)
        self.assertEqual(Counter(f for row in roster.values() for f in row["forms"]),
                         {"base": 124, "ev1": 46, "hero": 18})
        self.assertEqual(len({c["id"] for c in roster.values()}), 124)
        for slug, row in roster.items():
            for form in row["forms"]:
                with self.subTest(slug=slug, form=form):
                    card = self.get(row["id"], form)
                    self.assertEqual((card["slug"], card["form"]), (slug, form))
                    self.assertEqual(self.get(row["name_zh"], form), card)
                    self.assertTrue(card["units"] or card.get("spell"))
                    if form == "ev1":
                        self.assertGreater(card["cycles"], 0)
                    if form == "hero" or row["rarity"] == "champion":
                        self.assertGreater(card["ability"]["cost"], 0)
        self.assertEqual(self.get("Knight")["sim_id"], 0)
        self.assertIsNone(self.get(26000107)["sim_id"])
        self.assertIsNone(self.get("barbarian-king")["sim_id"])
        with self.assertRaises(ValueError):
            self.get("hog-rider", "ev1")
        with self.assertRaises(ValueError):
            self.get(0)  # A simulator id is not an API id.

    def test_attack_distance_is_not_sight_spell_radius_or_projectile_travel(self):
        hog = self.get("Hog Rider")["units"][0]
        self.assertEqual(hog["move_tiles_s"], 2.4)
        self.assertEqual(hog["sight_tiles"], 9.5)
        self.assertEqual(hog["attack"]["targets"], ["building", "tower"])
        self.assertEqual(hog["attack"]["range_tiles"], 0.8)
        self.assertEqual(hog["attack"]["interval_s"], 1.6)
        gun = self.get("火枪手")["units"][0]["attack"]
        self.assertIn("air", gun["targets"])
        self.assertEqual((gun["range_tiles"], gun["projectile_tiles_s"]), (6, 20))
        cannon = self.get("加农炮")["units"][0]
        self.assertEqual(cannon["move_tiles_s"], 0)
        self.assertNotIn("air", cannon["attack"]["targets"])
        mortar = self.get("mortar")["units"][0]["attack"]
        self.assertEqual((mortar["min_range_tiles"], mortar["range_tiles"]), (3.5, 11.5))
        arrow = self.get("magic-archer")["units"][0]["attack"]
        self.assertEqual((arrow["range_tiles"], arrow["travel_tiles"]), (7, 11))

    def test_spells_do_not_get_fake_attacks(self):
        ball = self.get("fireball")
        self.assertFalse(ball["units"])
        self.assertEqual(ball["spell"]["radius_tiles"], 2.5)
        self.assertEqual((ball["spell"]["damage"], ball["spell"]["tower_damage"]), (688, 159))
        log = self.get("The Log")["spell"]
        self.assertNotIn("air", log["targets"])
        self.assertEqual((log["travel_tiles"], log["width_tiles"]), (10.1, 3.9))
        self.assertEqual(self.get("lightning")["spell"]["priority"], "highest_hp")
        self.assertEqual(self.get("mirror")["cost_rule"], "previous_plus_one")
        self.assertEqual(self.get("mirror")["spell"]["method"], "copy")
        self.assertEqual(self.get("void")["spell"]["damage_by_targets"], [696, 335, 168])
        self.assertEqual(self.get("void")["spell"]["first_hit_s"], 0.8)

    def test_compound_cards_preserve_distinct_attacks(self):
        ram, rider = self.get("ram-rider")["units"]
        self.assertEqual(ram["attack"]["targets"], ["building", "tower"])
        self.assertEqual(rider["attack"]["targets"], ["ground", "air"])
        self.assertEqual(rider["attack"]["interval_s"], 1)
        goblins = self.get("goblin-gang")["units"]
        self.assertEqual([(u["count"], "air" in u["attack"]["targets"]) for u in goblins],
                         [(3, False), (3, True)])
        forms = self.get("spirit-empress")["units"]
        self.assertEqual([(u["cost"], u["movement"]) for u in forms], [(3, "ground"), (6, "air")])
        self.assertEqual(self.get("heal-spirit")["type"], "troop")
        furnace = self.get("furnace")
        self.assertEqual(furnace["type"], "troop")
        self.assertEqual(furnace["units"][1]["spawn_interval_s"], 6)
        hut = self.get("goblin-hut")["units"]
        self.assertIsNone(hut[0]["attack"])
        self.assertEqual(hut[1]["spawn_interval_s"], 2.4)
        self.assertEqual(self.get("goblin-barrel")["units"][0]["count"], 3)

    def test_form_effects_override_base_unit_defaults(self):
        cage = self.get("goblin-cage", "ev1")["units"][0]
        self.assertEqual((cage["sight_tiles"], cage["attack"]["range_tiles"]), (7, 3))
        self.assertEqual(cage["attack"]["targets"], ["ground"])
        ground, flying = self.get("wizard", "hero")["units"]
        self.assertEqual((ground["move_tiles_s"], flying["move_tiles_s"]), (1.2, 1.8))

    def test_secondary_units_have_distinct_crown_damage(self):
        for slug, form, ordinary, tower in (
            ("balloon", "hero", 204, 21), ("bowler", "hero", 366, 183),
            ("lumberjack", "ev1", 256, 128), ("miner", "base", 194, 39),
        ):
            with self.subTest(slug=slug):
                attack = self.get(slug, form)["units"][-1]["attack"]
                self.assertEqual((attack["damage"], attack.get("tower_damage")), (ordinary, tower))

    def test_latest_balance_values_and_exceptions(self):
        giant = self.get("亡灵巨人")["units"][0]
        self.assertEqual((giant["movement"], giant["attack"]["range_tiles"],
                          giant["attack"]["damage"], giant["attack"]["interval_s"]),
                         ("air", 4, 153, 1.7))
        king = self.get("野蛮人之王")
        hit = king["units"][0]["attack"]
        self.assertEqual((hit["damage"], hit["interval_s"], king["ability"]["tower_damage"]),
                         (419, 1.4, 419))
        queen, archers = self.get("archer-queen", "ev1")["units"]
        self.assertEqual((queen["count"], archers["count"]), (1, 2))
        self.assertEqual(archers["ability_hit_speed_bonus_pct"], 0)
        pekka = self.get("P.E.K.K.A")["units"][0]
        self.assertEqual((pekka["hp"], pekka["attack"]["damage"], pekka["sight_tiles"]),
                         (3891, 867, 5.5))
        self.assertEqual(self.get("cannon", "ev1")["evolution"]["delay_s"], 0.75)
        self.assertEqual(self.get("fisherman")["units"][0]["attack"]["interval_s"], 1.1)
        self.assertEqual(self.get("bowler", "hero")["units"][0]["move_tiles_s"], 1.2)
        self.assertEqual(self.db["towers"]["princess"]["hp"], 3052)
        self.assertEqual(self.db["towers"]["king"]["hp"], 4824)


class CardsCommandTest(unittest.TestCase):
    def test_invalid_range_is_rejected(self):
        self.assertTrue((ROOT / "hog_engine/cards.py").is_file(), "Missing card reader")
        from hog_engine import cards
        db = cards.load_catalog()
        db["cards"]["mortar"]["forms"]["base"]["units"][0]["attack"]["range_tiles"] = 1
        with self.assertRaisesRegex(ValueError, "mortar"):
            cards.validate(db)
        self.assertEqual(cards.get_card("十字连弩")["slug"], "x-bow")

    def test_rejects_missing_targets_invalid_speeds_and_incomplete_damage_bands(self):
        from hog_engine import cards
        cases = [
            ("fireball", lambda p: p["spell"].update(targets=[])),
            ("the-log", lambda p: p["spell"].update(travel_tiles=-1)),
            ("void", lambda p: p["spell"].update(damage_by_targets=[696])),
            ("hog-rider", lambda p: p["units"][0].update(move_tiles_s=float("nan"))),
            ("musketeer", lambda p: p["units"][0]["attack"].pop("projectile_tiles_s")),
            ("goblin-machine", lambda p: p["units"][0]["secondary_attack"].update(interval_s=0)),
        ]
        for slug, corrupt in cases:
            with self.subTest(slug=slug):
                db = cards.load_catalog()
                corrupt(db["cards"][slug]["forms"]["base"])
                with self.assertRaisesRegex(ValueError, slug):
                    cards.validate(db)

    def test_legacy_coverage_and_current_stats_can_be_joined_without_substitution(self):
        import card_catalog as cc
        self.assertTrue(hasattr(cc, "with_battle_stats"), "Missing training catalog join")
        if not (cc.OUT / "catalog.json").is_file():
            self.skipTest("requires the frozen December index")
        old = json.loads((cc.OUT / "catalog.json").read_text("utf8"))
        joined = cc.with_battle_stats(old)
        self.assertEqual(joined["cards"]["minion-giant"]["sim"], {})
        self.assertEqual(joined["cards"]["minion-giant"]["battle"]["rarity"], "rare")
        self.assertNotIn("battle", old["cards"]["minion-giant"])
        old["cards"]["knight"]["sim"]["base"] = 999
        with self.assertRaisesRegex(ValueError, "knight"):
            cc.with_battle_stats(old)

    def test_royaleapi_against_frozen_files(self):
        self.assertTrue((ROOT / "collect_royaleapi.py").is_file(), "Missing data collector")
        import collect_royaleapi as api
        if not (api.CACHE / "cards.json").is_file():
            self.skipTest("optional public RoyaleAPI source cache")
        report = api.compare(api.collect())
        self.assertEqual(report["matched_ids"], 109)
        self.assertEqual(len(report["missing"]), 15)
        self.assertIn("barbarian-king", report["missing"])
        self.assertEqual(report["changes"]["goblin-hut"]["cost"], [5, 4])
        self.assertEqual(report["changes"]["cannon"]["interval_s"], [0.9, 1.0])

    def test_royaleapi_reports_which_fields_were_comparable(self):
        import collect_royaleapi as api
        if not (api.CACHE / "cards.json").is_file():
            self.skipTest("optional public RoyaleAPI source cache")
        report = api.compare(api.collect())
        self.assertIn("comparisons", report)
        pairs = report["comparisons"]
        self.assertEqual(len(pairs), 109)
        self.assertNotIn("barbarian-king", pairs)
        self.assertEqual(pairs["hog-rider"]["range_tiles"], [0.8, 0.8])
        self.assertEqual(pairs["the-log"]["travel_tiles"], [10.1, 10.1])
        self.assertEqual(pairs["fireball"]["radius_tiles"], [2.5, 2.5])
        self.assertNotIn("radius_tiles", pairs["arrows"])
        self.assertNotIn("interval_s", pairs["ice-spirit"])
        self.assertNotIn("cost", pairs["mirror"])
        self.assertEqual(len(report["changes"]), 34)
        self.assertEqual(report["current_balance"], "2026-12-16")
        self.assertEqual(report["old_evolutions"], 8)

    def test_corrupt_royaleapi_cache_fails_before_parsing(self):
        import collect_royaleapi as api
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            first = next(iter(json.loads(api.HASHES.read_text("utf8"))))
            (path / (first + ".json")).write_bytes(b"invalid")
            with self.assertRaisesRegex(ValueError, "校验失败"):
                api.collect(path)

    @requires_icons
    def test_offline_export_keeps_both_attackers_and_all_forms(self):
        self.assertTrue((ROOT / "hog_engine/card_report.py").is_file(), "Missing offline export")
        from hog_engine.card_report import export
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            export(folder)
            with (folder / "cards.csv").open(encoding="utf-8-sig", newline="") as fp:
                rows = list(csv.DictReader(fp))
            self.assertEqual(len({(r["标准名"], r["形态"]) for r in rows if r["类型"] != "塔"}), 188)
            ram = [r for r in rows if r["标准名"] == "ram-rider"]
            self.assertEqual([r["单位"] for r in ram], ["蛮羊", "骑手"])
            self.assertEqual([float(r["攻击距离（格）"]) for r in ram], [0.8, 5.5])
            page = (folder / "cards.html").read_text("utf8")
            self.assertIn("野蛮人之王", page)
            self.assertNotIn('<script src=', page)
            data = json.loads(page.split('id="data">', 1)[1].split("</script>", 1)[0])
            mirror = next(e for e in data["entries"] if e["slug"] == "mirror" and e["form"] == "基础")
            self.assertEqual(mirror["profile"].get("cost_rule"), "previous_plus_one")
            self.assertNotIn("legacy", mirror)

    @requires_icons
    def test_offline_page_embeds_the_matching_icon_for_each_form_and_tower(self):
        from hog_engine.card_report import export
        with tempfile.TemporaryDirectory() as temp:
            page = export(Path(temp)).read_text("utf8")
        data = json.loads(page.split('id="data">', 1)[1].split("</script>", 1)[0])
        folder = ROOT / "data/card_icons"
        manifest = json.loads((folder / "sources.json").read_text("utf8"))
        self.assertEqual(set(data["icons"]), set(manifest["icons"]))
        self.assertEqual(len(set(data["icons"].values())), 193)
        self.assertEqual(len(data["entries"]), 193)
        for entry in data["entries"]:
            slug, form = entry["slug"], entry["form"]
            expected = {"基础": slug, "觉醒": slug+"-ev1", "精英": slug+"-hero", "塔": "tower-"+slug}[form]
            with self.subTest(slug=slug, form=form):
                self.assertEqual(entry["icon"], expected)
                prefix, encoded = data["icons"][expected].split(",", 1)
                self.assertEqual(prefix, "data:image/webp;base64")
                raw = base64.b64decode(encoded, validate=True)
                self.assertEqual(raw[:4], b"RIFF")
                self.assertEqual(raw[8:12], b"WEBP")
                self.assertEqual(hashlib.sha256(raw).hexdigest(), manifest["icons"][expected]["sha256"])

    @requires_icons
    def test_bad_icon_stops_export_before_overwriting_a_working_report(self):
        from hog_engine import card_report
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            assets = folder / "icons"
            shutil.copytree(ROOT / "data/card_icons", assets)
            (folder / "cards.html").write_text("saved", "utf8")
            with patch.object(card_report, "ICONS", assets):
                icon = assets / "princess.webp"
                icon.write_bytes((assets / "tower-princess.webp").read_bytes())
                with self.assertRaisesRegex(ValueError, "princess"):
                    card_report.export(folder)
                icon.unlink()
                with self.assertRaisesRegex(ValueError, "princess"):
                    card_report.export(folder)
            self.assertEqual((folder / "cards.html").read_text("utf8"), "saved")
            self.assertFalse((folder / "cards.csv").exists())

    @requires_icons
    def test_export_includes_timing_and_damage_conditions(self):
        from hog_engine.card_report import export
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            export(folder)
            with (folder / "cards.csv").open(encoding="utf-8-sig", newline="") as fp:
                rows = {r["标准名"]: r for r in csv.DictReader(fp)
                        if r["形态"] == "基础" and r["来源"] in ("部署", "施放")}
            void = rows["void"]
            self.assertEqual(void.get("目标数分档"), "1 / 2-4 / 5+")
            self.assertEqual(void["单次伤害"], "696 / 335 / 168")
            self.assertEqual(void["波次"], "3")
            self.assertEqual(void["首次生效（秒）"], "0.8")
            self.assertEqual(rows["inferno-tower"]["伤害序列"], "43 / 158 / 847")
            self.assertEqual(rows["little-prince"]["间隔序列（秒）"], "1.2 / 0.6 / 0.4")
            self.assertEqual(rows["earthquake"]["单次建筑伤害"], "286")
            self.assertEqual(rows["hunter"]["每次弹丸数"], "10")
            self.assertEqual(rows["fireball"]["攻击距离（格）"], "")

    @requires_icons
    def test_tower_charge_is_not_the_attack_interval(self):
        from hog_engine.card_report import export
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            html = export(folder).read_text("utf8")
            data = json.loads(html.split('id="data">', 1)[1].split("</script>", 1)[0])
            towers = {e["slug"]: e for e in data["entries"] if e["form"] == "塔"}
            with (folder / "cards.csv").open(encoding="utf-8-sig", newline="") as fp:
                rows = {r["标准名"]: r for r in csv.DictReader(fp) if r["形态"] == "塔"}
        for slug, alias, values in (
            ("royal-chef", "煎饼塔", {"interval": 1, "cookStart": 13, "cookIdle": 23,
                                    "cookMixed": 35.4, "cookAttacking": 76}),
            ("dagger-duchess", "飞刀公爵塔", {"interval": 0.5, "ammo": 8, "recharge": 0.9, "refill": 7.2}),
        ):
            self.assertIn(alias, towers[slug]["aliases"])
            with self.subTest(search=alias):
                self.assertEqual([key for key, row in rows.items() if alias in row["机制说明"]], [slug])
            for key, value in values.items():
                self.assertEqual(towers[slug]["lines"][0][key], value)
                self.assertEqual(float(rows[slug][data["fields"][key]]), value)
        self.assertIn("36 秒", rows["royal-chef"]["机制说明"])
        self.assertEqual(rows["royal-chef"][data["fields"]["recharge"]], "")
        self.assertEqual(rows["dagger-duchess"][data["fields"]["cookStart"]], "")
        self.assertEqual(rows["princess"][data["fields"]["ammo"]], "")

    def test_tower_charge_validation_rejects_missing_or_invalid_times(self):
        from hog_engine import cards
        for slug, key, value in (("royal-chef", "first_level_up_delay_s", None),
                                 ("royal-chef", "cooking_one_idle_estimate_s", 11),
                                 ("dagger-duchess", "ammo", 1.5),
                                 ("dagger-duchess", "recharge_s", 0)):
            db = cards.load_catalog()
            db["towers"][slug][key] = value
            with self.assertRaisesRegex(ValueError, slug):
                cards.validate(db)

    @requires_icons
    def test_offline_page_compares_only_base_cards_and_uses_verified_sources(self):
        import collect_royaleapi as api
        from hog_engine.card_report import export
        if not (api.CACHE / "cards.json").is_file():
            self.skipTest("optional public RoyaleAPI source cache")
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            shutil.copytree(api.CACHE, folder / "royaleapi")
            html = export(folder).read_text("utf8")
            data = json.loads(html.split('id="data">', 1)[1].split("</script>", 1)[0])
            entries = {(e["slug"], e["form"]): e for e in data["entries"]}
            cannon = entries["cannon", "基础"]
            self.assertEqual(cannon.get("legacy", {}).get("攻击间隔（秒）"), [0.9, 1.0])
            self.assertEqual(entries["barbarian-king", "基础"]["legacy"], {})
            self.assertNotIn("legacy", entries["cannon", "觉醒"])
            self.assertNotIn("legacy", entries["king", "塔"])
            self.assertEqual(entries["furnace", "基础"]["legacy"]["卡牌类型"], ["建筑", "部队"])
            (folder / "royaleapi/cards.json").write_bytes(b"[]")
            with self.assertRaisesRegex(ValueError, "校验失败"):
                export(folder)

    def test_cli_loads_by_id_and_reports_unavailable_forms(self):
        cmd = [sys.executable, "-S", "-X", "utf8", "-m", "hog_engine", "cards", "26000014", "--json"]
        result = subprocess.run(cmd, capture_output=True, encoding="utf8", cwd=ROOT)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["name_zh"], "火枪手")
        result = subprocess.run(cmd + ["--form", "invalid"], capture_output=True, cwd=ROOT)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(b"Traceback", result.stderr)

    def test_cli_includes_conditional_values_and_distinguishes_sight_and_range(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from hog_engine import cards
        for slug, pieces in {
            "煎饼塔": ["皇家厨师", "13 秒", "23 秒", "35.4 秒", "76 秒", "36 秒"],
            "飞刀公爵塔": ["飞刀女爵", "8 把", "0.9 秒", "7.2 秒", "间隔 0.5 秒"],
            "princess": ["公主 · 基础"],
            "公主塔": ["公主塔", "3052"],
            "fisherman": ["射程 1.2 格", "钩索 3.5–7 格", "钩速 16 格/秒"],
            "hog-rider": ["索敌 9.5 格", "射程 0.8 格"],
            "inferno-tower": ["43 / 158 / 847"],
            "little-prince": ["1.2 / 0.6 / 0.4 秒"],
            "void": ["3 波", "首次生效 0.8 秒", "1 / 2-4 / 5+", "97 / 51 / 35"],
        }.items():
            with self.subTest(slug=slug), redirect_stdout(StringIO()) as out:
                cards.run(slug)
                for part in pieces:
                    self.assertIn(part, out.getvalue())

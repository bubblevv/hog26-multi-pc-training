"""Level, placement and matched-deal training contracts."""
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

from hog_engine import cards


class LevelData(unittest.TestCase):
    def test_offline_bundle_refreshes_all_level_files_and_filters_stale_checks(self):
        from hog_engine import card_report
        cache = card_report.OUT / "royaleapi"
        if not cache.exists():
            self.skipTest("requires local RoyaleAPI snapshot")
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            shutil.copytree(cache, dest / "royaleapi")
            (dest / "cards.html").write_text("previous", "utf8")
            (dest / "arena-validation.json").write_text('{"map_sha256":"old"}', "utf8")
            archive = card_report.bundle(dest)
            with zipfile.ZipFile(archive) as z:
                sums = z.read("SHA256SUMS.txt").decode().splitlines()
                expected = {name: digest for digest, name in (s.split("  ", 1) for s in sums)}
                self.assertEqual(set(z.namelist()), set(expected) | {"SHA256SUMS.txt"})
                for name in expected:
                    self.assertEqual(hashlib.sha256(z.read(name)).hexdigest(), expected[name])
                self.assertNotIn("output/cards/arena-validation.json", expected)
                self.assertEqual(sum("royaleapi/" in name for name in expected), 15)
                self.assertIn("output/cards/cards-16.csv", expected)
                self.assertIn("output/cards/cards-by-level.csv", expected)
                self.assertIn("output/cards/battle_cards-by-level.json", expected)
                html = z.read("output/cards/cards.html").decode()
                payload = json.loads(html.split('id="data">', 1)[1].split("</script>", 1)[0])
                self.assertEqual(payload["arena"], json.loads(z.read("data/arena_1v1.json")))
                self.assertEqual(payload["defaultLevel"], 16)
            previous = archive.read_bytes()
            (dest / "royaleapi/cards.json").write_text("[]", "utf8")
            with self.assertRaises(ValueError):
                card_report.bundle(dest)
            self.assertEqual(archive.read_bytes(), previous)

    def test_special_hits_and_healing_scale_before_combining(self):
        # A spin has four separately rounded hits. The witch's cap uses
        # her rounded HP, not a second independent HP growth curve.
        for level, shot, pull, heal, cap, spin in [
            (11, 140, 40, 153, 1451, 348),
            (12, 154, 44, 168, 1593, 380),
            (15, 204, 59, 223, 2110, 504),
            (16, 224, 65, 245, 2319, 556),
        ]:
            with self.subTest(level=level):
                profiles = cards.load_catalog(level)["cards"]
                archers = profiles["archers"]["forms"]["ev1"]["evolution"]
                witch = profiles["witch"]["forms"]["ev1"]["evolution"]
                valk = profiles["valkyrie"]["forms"]
                self.assertEqual(archers["power_shot_damage"], shot)
                self.assertEqual(valk["ev1"]["evolution"]["damage"], pull)
                self.assertEqual((witch["heal_per_skeleton"], witch["max_hp"]), (heal, cap))
                self.assertEqual(valk["hero"]["ability"]["damage_per_s"], spin)

    def test_levels_use_original_integer_stats_and_separate_tower_curves(self):
        for level, hp, hit, king, side, chef, dagger, cannon in [
            (11, 1697, 317, 4824, 3052, 2703, 2768, 2616),
            (15, 2466, 461, 7032, 4424, 3918, 4013, 3792),
            (16, 2711, 507, 7728, 4858, 4302, 4406, 4164),
        ]:
            db = cards.load_catalog(level)
            hog = cards.get_card("野猪骑士", level=level)["units"][0]
            self.assertEqual((hog["hp"], hog["attack"]["damage"]), (hp, hit))
            self.assertEqual(hog["attack"]["interval_s"], 1.6)
            self.assertEqual(db["level"], level)
            self.assertEqual([db["towers"][key]["hp"] for key in
                              ("king", "princess", "royal-chef", "dagger-duchess", "cannoneer")],
                             [king, side, chef, dagger, cannon])
            self.assertEqual(db["towers"]["dagger-duchess"]["recharge_s"], 0.9)
            self.assertEqual(db["towers"]["royal-chef"]["cooking_while_idle_s"], 23)
        self.assertEqual(cards.load_catalog()["level"], 11)
        for invalid in (10, 17, True, 15.2, "16"):
            with self.assertRaises(ValueError):
                cards.get_card("火球", level=invalid)

    def test_equal_plus_and_minus_one_fireball_interactions(self):
        for attack, defense, damage, tower_hit, remaining in [
            (16, 16, 1100, 253, 53), (16, 15, 1100, 253, -51),
            (15, 16, 1000, 230, 153), (11, 11, 688, 159, 33),
        ]:
            hit = cards.get_card("火球", level=attack)["spell"]
            target = cards.get_card("火枪手", level=defense)["units"][0]
            self.assertEqual((hit["damage"], hit["tower_damage"]), (damage, tower_hit))
            self.assertEqual(target["hp"] - hit["damage"], remaining)
        self.assertEqual(cards.get_card("复仇滚木", level=16)["spell"]["tower_damage"], 56)
        self.assertEqual(cards.get_card("虚空法术", level=16)["spell"]["damage_by_targets"], [1112, 535, 269])
        self.assertEqual(cards.get_card("地狱之塔", level=16)["units"][0]["attack"]["damage_sequence"],
                         [69, 253, 1353])

    def test_cli_defaults_to_16_and_supports_11_without_engine(self):
        for args, expected in [(["野猪骑士"], 2711), (["野猪骑士", "--level", "11"], 1697)]:
            line = [sys.executable, "-S", "-X", "utf8", "-m", "hog_engine", "cards", *args, "--json"]
            content = json.loads(subprocess.check_output(line))
            self.assertEqual(content["units"][0]["hp"], expected)


    def test_offline_report_includes_per_level_csv_json_and_map(self):
        from hog_engine.card_report import export
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            page = export(dest).read_text("utf8")
            data = json.loads(page.split('id="data">', 1)[1].split("</script>", 1)[0])
            self.assertEqual(data["defaultLevel"], 16)
            self.assertEqual(data["arena"]["tiles"], [18, 32])
            levels = json.loads((dest/"battle_cards-by-level.json").read_text("utf8"))
            with (dest/"cards-by-level.csv").open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 269*6)
            with (dest/"cards-16.csv").open(encoding="utf-8-sig", newline="") as stream:
                self.assertEqual(list(csv.DictReader(stream)), [r for r in rows if r["等级"] == "16"])
            self.assertEqual(set(levels), set("11 12 13 14 15 16".split()))
            for level in levels:
                r = next(r for r in rows if r["等级"] == level and r["标准名"] == "fireball")
                hit = levels[level]["cards"]["fireball"]["forms"]["base"]["spell"]
                self.assertEqual(int(r["单次伤害"]), hit["damage"])
                self.assertEqual(int(r["单次塔伤"]), hit["tower_damage"])
                self.assertEqual(levels[level], cards.load_catalog(int(level)))
            self.assertEqual(int(r["单次伤害"]), 1100)

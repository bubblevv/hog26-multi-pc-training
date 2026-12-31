"""Paired receipts after a 2.6 Hog counterattack against Royal Giant."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from hog_engine import specialist_defense as defense, specialist_train as tr
from test_specialist import HAS_ENGINE


class FollowupTests(unittest.TestCase):
    def test_first_defensive_card_ignores_opponent_skill_spells_and_window_boundary(self):
        from hog_engine import specialist_followup as follow
        log = [
            dict(owner=0, tick=90, kind="play_card", card="cannon"),
            dict(owner=0, tick=100, kind="play_card", card="hog-rider"),
            dict(owner=1, tick=100, kind="play_card", card="skeletons"),
            dict(owner=0, tick=110, kind="ability", card="musketeer"),
            dict(owner=0, tick=120, kind="play_card", card="fireball"),
            dict(owner=0, tick=150, kind="play_card", card="ice-spirit"),
            dict(owner=0, tick=160, kind="play_card", card="cannon"),
        ]
        self.assertEqual(follow.first_reply(log, 0, 100, 60), dict(ticks=50, card="ice-spirit"))
        self.assertIsNone(follow.first_reply(log, 0, 100, 50))
        self.assertEqual(follow.first_reply(log, 1, 100, 50), dict(ticks=0, card="skeletons"))

    def test_no_receipt_is_not_an_invented_delay_and_short_games_are_counted_separately(self):
        from hog_engine import specialist_followup as follow

        def sample(ticks, a, b):
            def reply(at):
                return None if at is None else dict(card="cannon", ticks=at)
            return dict(observed_ticks=ticks, warmup=reply(a), forced=reply(b))

        stats = follow.reply_stats([sample(600, 10, 80), sample(600, 30, 10),
                                    sample(60, 20, None), sample(110, None, 90),
                                    sample(100, None, None)])
        self.assertEqual((stats["both"], stats["only_warmup"], stats["only_forced"], stats["neither"]),
                         (2, 1, 1, 1))
        self.assertEqual(stats["mean_delay_seconds"], 1.25)
        self.assertEqual(stats["five_seconds"], dict(eligible=4, warmup=2, forced=3))
        empty = follow.reply_stats([])
        self.assertIsNone(empty["mean_delay_seconds"])
        self.assertEqual(empty["five_seconds"]["eligible"], 0)

    def test_lane_is_measured_at_the_river_for_each_seat_not_from_deployment(self):
        from hog_engine import specialist_followup as follow
        tile = tr.L.TILE
        for seat in (0, 1):
            with self.subTest(seat=seat):
                def troop(uid, x, y, kind=0):
                    return [uid, seat, kind, 7, -1, x*tile, (32-y if seat else y)*tile, 400]
                crossing = {}
                follow.observe_crossings(crossing, [troop(1, 8, 15), troop(2, 11, 17, 1)], seat)
                self.assertEqual(crossing, {})
                follow.observe_crossings(crossing, [troop(1, 10, 17), troop(3, 5, 18)], seat)
                follow.observe_crossings(crossing, [troop(1, 8, 19)], seat)
                self.assertEqual(crossing, {1: "right", 3: "left"})

    def test_only_mirror_a_legal_hog_point_if_all_survivors_are_across_the_arena(self):
        from hog_engine import specialist_followup as follow
        tile = tr.L.TILE
        right, left = (16.5*tile, 14.5*tile), (1.5*tile, 14.5*tile)
        points = {4: right, 1: left, 3: (1.5*tile, 13.5*tile)}
        self.assertEqual(follow.support_action(4, points, [3*tile, 5*tile]), 1)
        self.assertEqual(follow.support_action(1, points, [15*tile]), 4)
        self.assertEqual(follow.support_action(4, points, [3*tile, 12*tile]), 4)
        self.assertEqual(follow.support_action(4, points, []), 4)
        self.assertEqual(follow.support_action(4, {4: right, 3: points[3]}, [2*tile]), 4)

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_replay_verifies_both_branches_and_never_exports_hidden_cards(self):
        from hog_engine import specialist_followup as follow
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "demo"
            folder.mkdir()
            meta, models = tr.start(10, 2, 4, 1, None, root, True, 10, 0,
                                    tr.L.Side(), tr.L.Side(), pretrain_epochs=1)
            meta.update(update=1, history=[{}], warmup={"epochs": 1})
            models["warmup"] = tr.ck.clone(models["actor"])
            scores = models["warmup"]["c"]
            scores[7], scores[0], scores[4] = 500, 300, 250
            tr.save(folder, meta, models)
            opts = dict(run="demo", root=root, first_seed=1800000018)
            tr.evaluate(**opts, deals=1, checkpoint="latest", baseline="warmup")
            with self.assertRaises(FileNotFoundError):
                follow.review(**opts)
            panel = defense.compare(**opts, counterpush=True)
            result = follow.review(**opts)
            self.assertEqual(result["games"], 2)
            row = result["rows"][0]
            self.assertEqual((row["seed"], row["seat"], row["tick"]), (1800000020, 0, 390))
            self.assertNotIn("queues", json.dumps(result))
            self.assertNotIn("opening", json.dumps(result))
            self.assertTrue((folder / "counterpush/followup-1800000018.md").is_file())
            self.assertEqual(result, json.loads((folder / "counterpush/followup-1800000018.json").read_bytes()))
            with self.assertRaises(ValueError):
                follow.review(**dict(opts, first_seed=[1800000018, 1800000018]))
            lane = follow.review(**opts, test_lane=True)
            self.assertEqual(lane["vs_forced"]["pairs"], 1)
            self.assertEqual(lane["vs_warmup"]["reference"]["games"], 2)
            self.assertEqual(lane["rows"][0]["tap"], [16.5, 14.5])
            self.assertEqual(lane["rows"][0]["alternative"], [1.5, 14.5])
            self.assertNotIn("queues", json.dumps(lane))
            self.assertNotIn("opening", json.dumps(lane))
            self.assertTrue((folder / "counterpush/lane-1800000018.md").is_file())
            trial = next(g for g in panel["guarded_games"] if g["changed"])
            trial["event"]["windows"][0]["spent"] += 1
            with self.assertRaises(ValueError):
                follow.replay(trial, meta["config"], models["warmup"], models["initial"])
            (folder / "counterpush/counterpush-1800000018.json").write_text(json.dumps(panel), "utf8")
            with self.assertRaises(ValueError):
                follow.review(**opts)

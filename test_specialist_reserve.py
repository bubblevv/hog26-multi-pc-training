"""Evaluation-only checks for holding a cheap card before the next Royal Giant."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from hog_engine import specialist_train as tr
from test_specialist import HAS_ENGINE


class ReserveTests(unittest.TestCase):
    def test_requires_four_confirmed_ordinary_enemy_plays_after_latest_rg(self):
        from hog_engine import specialist_reserve as reserve
        names = {1: "ice-golem", 2: "cannon", 3: "royal-giant"}
        player = dict(hand=[1, 2], hand_costs=[2, 3], elixir_milli=2999)
        state = dict(players=[None, player], tick=900, entities=[])
        def play(card, owner=0, kind="play_card", tick=800):
            return dict(owner=owner, kind=kind, tick=tick, card=card)
        log = [play("royal-giant"), play("hunter"), play("fireball"), play("fisherman"),
               play("skeletons", 1), play("musketeer", kind="ability")]
        def check(tap=(1, 0, 0, 0)):
            return reserve.opportunity(state, 1, tap, log, names)
        self.assertIsNone(check())
        log.append(play("the-log", tick=900))
        self.assertIsNone(check())  # no same-step lookahead
        log[-1]["tick"] = 890
        self.assertEqual(check(), dict(card="ice-golem", elixir=2999, tick=900, since_rg=4,
                                       last_four=["hunter", "fireball", "fisherman", "the-log"]))
        for command in (None, (0, 0, 0, 0), (1, 4, 0, 0), (1, 1, 0, 0)):
            self.assertIsNone(check(command))
        player["elixir_milli"] = 3000
        self.assertIsNone(check())
        player["elixir_milli"] = 2000
        player["hand"].pop()
        self.assertIsNone(check())
        player["hand"].append(2)
        for team, card in [(0, 3), (1, 2)]:
            state["entities"] = [[1, team, 0, card, -1, 0, 0, 1]]
            self.assertIsNone(check())
            state["entities"][0][-1] = 0
            self.assertIsNotNone(check())
        log.append(play("skeletons", tick=890))
        self.assertEqual(check()["since_rg"], 5)
        log.append(play("royal-giant", tick=890))
        self.assertIsNone(check())
        log.pop()
        log.pop(0)
        self.assertIsNone(check())

    def test_receipts_ignore_abilities_and_stop_at_common_end(self):
        from hog_engine import specialist_reserve as reserve
        log = [dict(owner=0, tick=tick, card=card, kind=kind) for tick, card, kind in (
            (90, "cannon", "play_card"), (100, "musketeer", "ability"),
            (110, "ice-spirit", "play_card"), (150, "cannon", "play_card"))]
        log.append(dict(owner=1, tick=120, card="royal-giant", kind="play_card"))
        self.assertEqual(reserve.receipts(log, 0, 100, 150),
                         dict(first_card="ice-spirit", first_tick=10, cannon=None, royal_giant=20))
        self.assertEqual(reserve.receipts(log, 0, 100, 151)["cannon"], 50)
        self.assertIsNone(reserve.receipts(log, 0, 100, 110)["first_card"])

    def test_timing_counts_only_both_observed_for_changes_in_cannon_time(self):
        from hog_engine import specialist_reserve as reserve
        events = [dict(before=dict(cannon=a), after=dict(cannon=b)) for a, b in
                  [(50, 20), (20, 20), (40, 50), (0, None), (None, 50), (None, None)]]
        self.assertEqual(reserve.cannon_times(events),
                         dict(earlier=1, same=1, later=1, before_only=1, after_only=1, neither=1,
                              mean_seconds=-1/3))
        self.assertIsNone(reserve.cannon_times(events[3:])["mean_seconds"])

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_one_wait_only_for_hog_player_both_seats_and_sparring_modes(self):
        from hog_engine import specialist_reserve as reserve
        _, models = tr.start(7, 2, 1, 1, None, None, False, 10, 0, tr.L.Side(), tr.L.Side())
        actor = models["actor"]
        actor["c"][13] = 500  # Ice Golem
        for style in ("fixed", "rotate"):
            for seat in (0, 1):
                with self.subTest(seat=seat, style=style):
                    match = reserve.FACTORIES[style](42, seat, "mirror", shuffle=False)
                    state = match.state
                    for p in state["players"]:
                        p["elixir_milli"] = 2100
                    cards = ("royal-giant", "hunter", "fireball", "fisherman", "the-log")
                    match.log = [dict(owner=side, card=card, kind="play_card", tick=i)
                                 for side in (0, 1) for i, card in enumerate(cards)]
                    self.assertEqual(match.decide(state, 1-seat, actor, None)[1][2], 13)
                    self.assertIsNone(match.event)
                    tap, choice = match.decide(state, seat, actor, None)
                    self.assertIsNone(tap)
                    self.assertEqual(choice[2], 0)
                    self.assertEqual(match.event["card"], "ice-golem")
                    next_state = match.advance(state, [], 10)
                    next_state["players"][seat]["elixir_milli"] = 2300
                    self.assertEqual(match.decide(next_state, seat, actor, None)[1][2], 13)

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_command_pairs_warmup_and_keeps_archive_and_unchanged_games(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "demo"
            folder.mkdir()
            meta, models = tr.start(10, 2, 4, 1, None, root, True, 10, 0,
                                    tr.L.Side(), tr.L.Side(), pretrain_epochs=1)
            meta.update(update=1, history=[{}], warmup={"epochs": 1})
            models["warmup"] = tr.ck.clone(models["actor"])
            # This policy spends on pressure and cheap cards, holding Cannon.
            bias = models["warmup"]["c"]
            for i, weight in enumerate((400, 500, 300, -500, 200, 100, 80, 150)):
                bias[i*6+1:i*6+7] = weight
            bias[0] = 5
            models["actor"]["c"][1] = 500
            tr.save(folder, meta, models)
            archive = (folder/tr.ARCHIVE).read_bytes()
            seed = 1800000000
            tr.evaluate("demo", root=root, first_seed=seed, deals=1, checkpoint="latest", baseline="warmup")
            raw = (folder/f"assessment-{seed}.json").read_bytes()
            panel = json.loads(raw)
            cmd = [sys.executable, "-X", "utf8", "-m", "hog_engine", "specialist-reserve",
                   "--run", "demo", "--root", tmp, "--first-seed", str(seed)]
            proc = subprocess.run(cmd, capture_output=True, encoding="utf8")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = folder/"reserve"/f"reserve-{seed}.json"
            result = json.loads(out.read_bytes())
            self.assertTrue(out.with_suffix(".md").is_file())
            self.assertEqual(result["assessment_sha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(result["reference_games"], panel["reference_games"])
            self.assertNotEqual(result["reference_games"], panel["candidate_games"])
            self.assertEqual(result["warmup_vs_guard"]["pairs"], 4)
            self.assertEqual([g["seat"] for g in result["guarded_games"] if g["changed"]], [0, 1])
            for original, trial in zip(panel["reference_games"], result["guarded_games"], strict=True):
                if trial["opponent"] != "royal-giant" or not trial["changed"]:
                    self.assertEqual(trial, dict(original, changed=False))
                else:
                    self.assertEqual(trial["original"], original)
                    self.assertEqual(trial["opponent"], "royal-giant")
                    event = trial["event"]
                    self.assertEqual(event["before"]["first_tick"], 0)
                    self.assertGreaterEqual(event["after"]["first_tick"], 10)
                    self.assertEqual(event["before"]["first_card"], event["card"])
            self.assertEqual((folder/tr.ARCHIVE).read_bytes(), archive)
            self.assertEqual((folder/f"assessment-{seed}.json").read_bytes(), raw)
            from hog_engine import specialist_reserve as reserve
            self.assertEqual(reserve.compare("demo", [seed], root=root), result)
            with self.assertRaises(ValueError):
                reserve.compare("demo", [seed, seed], root=root)
            next(g for g in result["guarded_games"] if g["changed"])["event"]["tick"] += 10
            out.write_text(json.dumps(result), "utf8")
            with self.assertRaises(ValueError):
                reserve.compare("demo", [seed], root=root)

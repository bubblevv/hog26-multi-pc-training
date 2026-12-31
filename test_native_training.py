"""Local regressions for the offline 2.6 native training loop."""
from copy import deepcopy
from contextlib import nullcontext, redirect_stdout
import gzip
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import numpy as np

from hog_engine import native_battle as battle
from hog_engine import native_replays as replay
from hog_engine import checkpoint as ck, native_eval as match, native_review, native_train as native
from prepare import split


def position():
    players, objects = [], []
    cards = [26000021, 26000014, 26000038, 27000000, 26000010, 26000030, 28000000, 28000011]
    for owner in (0, 1):
        players.append(dict(owner=owner, accountIdHigh=0, accountIdLow=owner + 1, elixirRaw=35000,
                            hand=[dict(cardId=c, commandCardId=c, cardParameter=i, handIndex=i, cost=cost)
                                  for i, (c, cost) in enumerate(zip(cards, [4, 4, 2, 3]))],
                            cycle=[dict(cardId=c) for c in cards[4:]], nextCard=dict(cardId=cards[4])))
        for x, y, hp in ((9000, 3000, 2400), (3500, 6500, 1512), (14500, 6500, 1512)):
            objects.append(dict(cardId=-1, owner=owner, x=x, y=32000-y if owner else y, hp=hp, maxHp=hp))
    return dict(tick=90, generation=1, players=players, objects=objects, finalized=False, truncated=False)


class ReplayTests(unittest.TestCase):
    def test_focus_responds_to_underuse_without_reading_holdout(self):
        counts = [10, 10, 10, 10, 10, 10, 0, 10]
        human = dict(support=[100] * 8, recall=[.5] * 8)
        self.assertEqual(replay.focus(human, counts), "fireball")
        counts[6] = 10
        counts[3] = 0
        self.assertEqual(replay.focus(human, counts), "cannon")

    def test_human_correction_updates_model_toward_target_card(self):
        rng = np.random.default_rng(100)
        actor = battle.learning.network(rng)
        data = np.array([[100, 0, 0, 0, 0, -1000, 0, -1, -1000, 0, i, 1]
                         for i in (1, 7, 13, 19, 25, 31, 37, 43)] * 32, dtype="f4")
        before = replay.audit(actor, data)
        self.assertEqual(before["support"], [32] * 8)
        feedback = replay.correct(actor, data, "fireball", rng)
        self.assertGreater(feedback["after"], feedback["before"])
        self.assertEqual(feedback["card"], "fireball")
        self.assertTrue(np.isfinite(replay.audit(actor, data)["nll"]))

    def test_human_feedback_only_fits_winning_training_views(self):
        def row(part, outcome, i):
            tag = next(str(t) for t in range(i, i+500) if split(str(t)) == part)
            return dict(tag=tag, split=part, side="team", deck=list(battle.ORDER), result=outcome,
                        actions=[[10, 0, "play_card", "royal-giant", 3500, 20000],
                                 [30, 1, "play_card", "hog-rider", 1500, 14500]])
        data, counts = replay.extract([row("train", 1, 1), row("train", -1, 500)], "train")
        self.assertEqual(len(data), 1)
        self.assertEqual(counts["royal-giant"], [2, 1])
        with self.assertRaises(ValueError):
            replay.extract([row("test", 1, 1)], "train")


class NativeBattleTests(unittest.TestCase):
    def test_paired_game_uses_real_hand_and_credits_correct_seat(self):
        state = position()
        for p in state["players"]:
            p["elixirRaw"] = 80000
        final = deepcopy(state)
        for p in final["players"]:
            p["hand"][0] = p["cycle"].pop(0)
            p["cycle"].append(dict(cardId=26000021))
            p["elixirRaw"] = 41780
        final.update(tick=100, ended=True, finalized=True, winner=1, crownsRaw=[0, 1])
        replies = [dict(configured=True, generation=1, tick=0), dict(generation=1, tick=90), state,
                   dict(tick=90, generation=1), dict(tick=90, generation=1),
                   dict(generation=1, tick=100), final, dict(tick=100, winner=1, finalized=True, crownsRaw=[0, 1])]
        engine = Mock()
        engine.request.side_effect = [dict(r, ok=True) for r in replies]
        actor = battle.learning.network(np.random.default_rng(4))
        actor["c"][1] = 60
        template = dict(battle=dict(deck0={}, deck1={}), endTick=7200)
        result, path = battle.play(engine, template, 37, 1, actor, "mirror", actor, np.random.default_rng(7))
        self.assertEqual((result["outcome"], result["plays"], result["missed"]), (1, 1, 0))
        self.assertEqual(result["opening"], [list(range(8))]*2)
        self.assertEqual(result["available"], [1]*4 + [0]*4)
        self.assertEqual(path[0][2], 1)
        self.assertEqual(path[0][-1], 1)
        commands = [call.args[0] for call in engine.request.call_args_list]
        plays = [json.loads(cmd.split(" ", 1)[1])["c"] for cmd in commands if cmd.startswith("inject ")]
        self.assertEqual([(p["idLo"], p["py"], p["sel"]["os"]) for p in plays],
                         [(1, 14500, 26000021), (2, 17500, 26000021)])

    def test_no_advance_when_observation_is_truncated_or_stale(self):
        for changes in (dict(generation=2), dict(truncated=True), dict(tick=110)):
            s = position()
            s.update(changes)
            with self.assertRaises(RuntimeError):
                battle.validate(s, 1, 90)

    def test_only_own_hand_is_used_and_unaffordable_actions_masked(self):
        state = position()
        frame = battle.frame(state, 0, [])
        np.testing.assert_array_equal(frame["hand"], [1, 1, 1, 1, 0, 0, 0, 0])
        self.assertEqual(frame["mask"].nonzero()[0].tolist(), [0, *range(13, 25)])
        state["players"][1].update(hand=[], cycle=[], elixirRaw=0)
        np.testing.assert_array_equal(frame, battle.frame(state, 0, []))
        np.testing.assert_array_equal(frame["hp"], [6144, 3584, 3584] * 2)

    def test_actions_rotate_y_and_observe_native_cooldown(self):
        self.assertEqual(battle.point(1, 0), (1500, 14500))
        self.assertEqual(battle.point(1, 1), (1500, 17500))
        s = position()
        s["tick"] = 100
        frame = battle.frame(s, 1, [(90, 1, 26000021, 1500)])
        self.assertEqual(frame["mask"].nonzero()[0].tolist(), [0])
        self.assertEqual(frame["history"][1], 1)
        self.assertEqual(frame["history"][0], 5)
        self.assertEqual(frame["history"][5], 0)

    def test_confirm_cost_and_rotation_not_just_queued(self):
        player = position()["players"][0]
        after = deepcopy(player)
        self.assertFalse(battle.confirmed(player, after, 27000000))
        after["hand"][-1] = after["cycle"].pop(0)
        after["cycle"].append(dict(cardId=27000000))
        self.assertFalse(battle.confirmed(player, after, 27000000))
        after["elixirRaw"] = 6780
        self.assertTrue(battle.confirmed(player, after, 27000000))

    def test_terminal_padding_is_excluded_from_policy_update(self):
        row = (np.zeros(battle.INPUTS), np.zeros(49), 0, -0.2, 0.1)
        *_, rewards, done, valid = battle.batch([[row, row], [row]])
        np.testing.assert_array_equal(done, [[False, True], [True, True]])
        np.testing.assert_array_equal(valid, [[True, True], [True, False]])
        self.assertEqual(rewards[1, 1], 0)


def synthetic_game(engine, template, seed, seat, actor, opponent, rival, rng=None):
    # Deterministic short fixture with one legal decision per match. Real PPO
    # and replay updates, no ADB or dependency on local models.
    cards = [1]*8
    cards[6 if rng is not None else 3] = 0
    result = dict(seed=seed, seat=seat, opponent=opponent, opening=[list(range(8))]*2,
                  outcome=1 if seat else -1, tick=100, crowns=[0, 1], plays=7, other_plays=2,
                  missed=0, other_missed=0, cards=cards, available=[20]*8)
    path = []
    if rng is not None:
        x = rng.normal(size=(1, battle.INPUTS)).astype("f4")
        logp = battle.learning.log_probs(battle.learning.forward(actor, x)[0])
        action = battle.learning.sample(logp, rng)[0]
        path.append((x[0], np.zeros(49, "f4"), action, logp[0, action], result["outcome"]))
    return result, path


class LoopTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.samples = self.root / "samples"
        self.samples.mkdir()
        with gzip.open(self.samples / "part-0.jsonl.gz", "wt", encoding="utf8") as stream:
            for part in ("train", "validation", "test"):
                tag = next(str(i) for i in range(500) if split(str(i)) == part)
                actions = [[1, 0, "play_card", "royal-giant", 3500, 20000]]
                actions += [[30+i*40, 1, "play_card", card, 3500, 13500] for i, card in enumerate(battle.ORDER)]
                row = dict(tag=tag, side="team", split=part, deck=list(battle.ORDER), result=1, actions=actions)
                if part == "test":
                    del row["actions"]  # accidental access to held-out labels must fail
                stream.write(json.dumps(row)+"\n")
                if part == "train":
                    # Include losing perspectives for matchup prioritization.
                    for loser in [str(i) for i in range(500) if split(str(i)) == part][1:3]:
                        stream.write(json.dumps(dict(row, tag=loser, result=-1))+"\n")
        actor = battle.learning.network(np.random.default_rng(11))
        selection = dict(selected="best", hashes=dict(best="a"*64), rules="android")
        source = selection, {"best": (dict(update=40), actor)}
        self.enterContext(patch.object(ck, "confirmed", side_effect=lambda _: deepcopy(source)))
        self.session = self.enterContext(patch.object(match, "session", side_effect=lambda _: nullcontext((0, {}))))
        self.play = self.enterContext(patch.object(battle, "play", side_effect=synthetic_game))
        self.enterContext(redirect_stdout(io.StringIO()))
        self.folder = self.root / "run"

    def start(self, updates=1, folder=None):
        return native.run(folder or self.folder, "fake", updates=updates, samples=self.samples, from_run="base")

    def test_exact_resume_and_next_round_uses_greedy_evidence(self):
        self.start()
        meta, first = native.read(self.folder)
        self.assertEqual(meta["last"]["correction"]["card"], "fireball")
        self.assertEqual(meta["last"]["focus_opponent"], "royal-giant")
        self.assertEqual((meta["train_plays"], meta["validation_plays"]), (8, 8))
        self.assertEqual((meta["games"], meta["gate_games"], meta["best"]), (6, 16, 0))
        native.run(self.folder, "fake", updates=2, resume=True)
        other = self.root / "other"
        self.start(2, other)
        resumed, actual = native.read(self.folder)
        continuous, expected = native.read(other)
        self.assertEqual(resumed["last"]["correction"]["card"], "cannon")
        self.assertEqual(resumed["last"]["correction"]["source"], "gate")
        self.assertEqual(resumed["last"]["correction"]["evidence_round"], 1)
        self.assertEqual(resumed["decisions"], 12)
        self.assertEqual(resumed["last"]["games"], continuous["last"]["games"])
        self.assertNotEqual(meta["last"]["games"][0]["seed"], resumed["last"]["games"][0]["seed"])
        self.assertFalse(np.array_equal(actual["actor"]["w"], first["actor"]["w"]))
        for group in actual:
            for key in actual[group]:
                np.testing.assert_array_equal(actual[group][key], expected[group][key])

    def test_forever_finishes_current_round_then_stops_and_can_resume(self):
        def stop(*args):
            (self.folder / "STOP").touch()
            return synthetic_game(*args)
        self.play.side_effect = stop
        meta = native.run(self.folder, "fake", forever=True, samples=self.samples, from_run="base")
        self.assertEqual(meta["update"], 1)
        self.assertEqual(self.play.call_count, 22)
        self.assertRaises(ValueError, native.run, self.folder, "fake", resume=True, forever=True)
        self.session.assert_called_once()
        (self.folder / "STOP").unlink()
        self.assertEqual(native.run(self.folder, "fake", resume=True, forever=True)["update"], 2)

    def test_broken_game_does_not_commit_a_partial_update(self):
        self.start()
        before, models = native.read(self.folder)
        self.play.side_effect = RuntimeError("disconnected")
        with self.assertRaisesRegex(RuntimeError, "disconnected"):
            native.run(self.folder, "fake", updates=2, resume=True)
        after, recovered = native.read(self.folder)
        self.assertEqual(before, after)
        np.testing.assert_array_equal(models["opt_actor"]["mw"], recovered["opt_actor"]["mw"])

    def test_rejects_mutated_data_and_bad_resume_before_device_use(self):
        self.start()
        for opts in (dict(updates=1), dict(updates=2, seed=8), dict(forever=True, updates=2)):
            self.assertRaises(ValueError, native.run, self.folder, "fake", resume=True, **opts)
        (self.samples / "part-1.jsonl.gz").write_bytes(b"changed")
        self.assertRaisesRegex(ValueError, "分片", native.run, self.folder, "fake", resume=True, updates=2)
        self.session.assert_called_once()
        self.assertRaises(ValueError, ck.read, self.folder / "latest.npz")

    def test_evaluation_is_paired_independent_and_does_not_update_weights(self):
        self.start()
        latest = (self.folder / "latest.npz").read_bytes()
        self.assertRaises(ValueError, native.evaluate, self.folder, "fake", 10000, 2, "latest")
        result = native.evaluate(self.folder, "fake", 1600000000, 2, "latest")
        self.assertEqual(result["tied_pairs"], 8)
        self.assertEqual(result["candidate"]["games"], 16)
        self.assertEqual(result["reference"]["score"], .5)
        self.assertEqual((self.folder / "latest.npz").read_bytes(), latest)
        self.assertRaises(ValueError, native.evaluate, self.folder, "fake", 1600000000, 2, "latest")
        result["candidate_games"][0]["opening"] = []
        self.assertRaises(RuntimeError, match.paired, result["reference_games"], result["candidate_games"])

    def test_review_compares_only_winning_labels_and_reuses_recorded_games(self):
        self.start()
        native.evaluate(self.folder, "fake", 1600000000, 2, "best")
        self.session.reset_mock()
        latest = (self.folder / "latest.npz").read_bytes()
        gate = native_review.review(self.folder)
        held = native_review.review(self.folder, 1600000000)
        self.assertEqual(gate["giant"]["gaps"], [])
        self.assertEqual(held["royal-giant"]["human"]["views"], 3)
        self.assertEqual(held["royal-giant"]["human"]["wins"], 1)
        gap = held["royal-giant"]["gaps"][0]
        self.assertEqual((gap["card"], gap["model"], gap["human"], gap["available"]), ("cannon", 0, 1, 80))
        self.assertAlmostEqual(gap["gap"], .125)
        self.assertEqual((self.folder / "latest.npz").read_bytes(), latest)
        self.session.assert_not_called()

    def test_foreign_metadata_and_incomplete_archive_are_rejected(self):
        self.start()
        meta, models = native.read(self.folder)
        ck.write(self.folder / "latest.npz", dict(meta, version="different"), models)
        self.assertRaises(ValueError, native.read, self.folder)
        del models["opt_actor"]
        ck.write(self.folder / "latest.npz", meta, models)
        self.assertRaises(ValueError, native.read, self.folder)

    def test_no_promotion_for_single_group_regression_and_rollback_after_three_losses(self):
        # Training uses the regular fixture. During each comparison, the call
        # order is reference then candidate for the same seed and seat.
        index = 0
        def outcomes(*args):
            nonlocal index
            row, path = synthetic_game(*args)
            if not path:
                step, offset = divmod(index, 16)
                index += 1
                candidate = offset % 2
                if step == 0:
                    row["outcome"] = candidate  # promote
                elif step == 1:
                    row["outcome"] = candidate * (-1 if row["opponent"] == "giant" else 1)
                else:
                    row["outcome"] = -candidate
            return row, path
        self.play.side_effect = outcomes
        self.start(5)
        meta, models = native.read(self.folder)
        self.assertEqual([r["promote"] for r in meta["history"]], [True, False, False, False, False])
        self.assertEqual((meta["best"], meta["rollbacks"], meta["step"]), (1, 1, 0))
        self.assertTrue(meta["last"]["rollback"])
        export, saved = ck.unpack(self.folder / "best.npz")
        self.assertEqual(export["update"], 1)
        for key in models["actor"]:
            np.testing.assert_array_equal(models["actor"][key], models["champion"][key])
            np.testing.assert_array_equal(models["actor"][key], saved["actor"][key])
        self.assertTrue(all(not t.any() for t in models["opt_actor"].values()))

    def test_matchup_difficulty_tracks_native_failures_and_rotates_coverage(self):
        meta = self.start()
        self.assertEqual(native.schedule(meta)[1][1], "royal-giant")
        meta["last"]["gate"]["groups"]["graveyard"]["candidate"]["score"] = 0
        self.assertEqual(native.schedule(meta)[1][1], "graveyard")
        meta["last"]["rollback"] = True
        self.assertEqual(native.schedule(meta)[1][1], "royal-giant")

    def test_directory_lock_is_released_on_error(self):
        self.folder.mkdir()
        with native.exclusive(self.folder):
            with self.assertRaises(RuntimeError):
                with native.exclusive(self.folder):
                    self.fail("two concurrent writers")
        with native.exclusive(self.folder):
            pass

"""Offline checks for the trainable environment and the IL/PPO loop."""
from contextlib import redirect_stdout
import gzip
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

import arena
from prepare import split
from hog_engine import build, checkpoint as ck, env, features, learning, replays, report, rollout, train


def replay(part):
    tag = next(str(i) for i in range(500) if split(str(i)) == part)
    return dict(tag=tag, split=part, deck=list(features.ORDER), side="team", result=1, actions=[
        [100, 0, "play_card", "royal-hogs", 3500, 17500],
        [100, 1, "play_card", "hog-rider", 1500, 14500],
        [104, 0, "play_card", "goblin-cage", 7500, 21500],
        [116, 1, "activate_ability", None, None, None],
        [132, 1, "play_card", "cannon-ev1", 7500, 10500],
    ])


def fixture(folder):
    path = folder / "part-000000.jsonl.gz"
    with gzip.open(path, "wt", encoding="utf8") as out:
        for part in ("train", "validation", "test"):
            out.write(json.dumps(replay(part))+"\n")
    return path


class ReplayTests(unittest.TestCase):
    def test_window_is_causal_and_ability_does_not_cycle(self):
        row = replay("train")
        data = list(replays.examples(row, stride=1))
        first, second = [s for s in data if s[10]]
        self.assertEqual(first[:10], (50, 0, 0, 0, 0, -1000, 0, -1, -1000, 0))
        self.assertEqual(first[10], 1)
        self.assertEqual(second[:10], (65, 1, 0, 0, 0, 50, 1, 97, 52, 7))
        self.assertEqual((second[10]-1)//6, 3)
        self.assertTrue(all(s[10] == 0 for s in data if s[0] < 50))
        row["actions"][0][3] = "knight"
        row["result"] = -1
        self.assertEqual(data, list(replays.examples(row, stride=1)))
        for action in row["actions"]:
            if action[-1] is not None:
                action[-1] = 32000-action[-1]
        self.assertEqual(data, list(replays.examples(row, stride=1)))

    def test_multi_play_history_is_kept_without_inventing_a_label(self):
        row = replay("train")
        row["actions"].insert(3, [109, 1, "play_card", "ice-spirit", 2500, 14500])
        data = list(replays.examples(row, stride=1))
        self.assertFalse(any(s[0] == 50 for s in data))
        self.assertEqual(data[-1][1:5], (6, 1, 0, 0))
        row["actions"].reverse()
        with self.assertRaises(ValueError):
            list(replays.examples(row))

    def test_splits_and_missing_live_features(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = fixture(folder)
            paths, fingerprint = replays.sources(folder)
            for part in ("train", "validation"):
                data, size = replays.dataset(paths, part)
                self.assertEqual(size["views"], 1)
                self.assertEqual(size["plays"], 2)
                x, _, _ = replays.inputs(data)
                self.assertFalse(x[:, features.HISTORY:].any())
            with self.assertRaises(ValueError):
                replays.dataset(paths, "test")
            with self.assertRaises(ValueError):
                replays.dataset(paths*2, "train")
            with gzip.open(path, "at", encoding="utf8") as out:
                out.write(json.dumps(dict(replay("test"), split="train"))+"\n")
            self.assertNotEqual(fingerprint, replays.sources(folder)[1])
            with self.assertRaisesRegex(ValueError, "partition"):
                replays.dataset(paths, "train")


class LearningTests(unittest.TestCase):
    def test_gae_resets_at_each_terminal(self):
        r = np.array([[0., .5], [1., 0], [99., 0]])
        v = np.array([[.1, .2], [.4, 0], [.2, 0]])
        done = np.array([[False, True], [True, True], [True, True]])
        adv, target = learning.gae(r, v, done, gamma=.9, lam=1.)
        np.testing.assert_allclose(adv[:2], [[.8, .3], [.6, 0]])
        np.testing.assert_allclose(target[:2], [[.9, .5], [1., 0]])

    def test_masked_sampling_and_clipped_gradient(self):
        rng = np.random.default_rng(14)
        p = learning.log_probs(np.tile([0., -1e9, .5, -1e9], (4096, 1)))
        self.assertEqual(set(learning.sample(p, rng)), {0, 2})
        logits = np.log(np.array([[.8, .2], [.2, .8]]))
        grad, _ = learning.surrogate(logits, np.zeros(2, int), np.log([.5, .5]), np.array([1., -1.]),
                                     logits, entropy=0, anchor=0)
        np.testing.assert_array_equal(grad, 0.)

    def test_ppo_gradient_against_finite_difference(self):
        rng = np.random.default_rng(23)
        params = {k: v.astype(float) for k, v in learning.network(rng).items()}
        x = rng.normal(size=(5, features.INPUTS))
        logits, h = learning.forward(params, x)
        chosen = np.arange(5)
        old = learning.log_probs(logits)[chosen, chosen] + np.array([.4, -.5, 0, .08, -.03])
        ref = learning.log_probs(rng.normal(size=logits.shape))
        args = (chosen, old, np.array([-1., 1., .3, -.4, .8]), ref)
        grad, _ = learning.surrogate(logits, *args)
        grads = learning.backward(params, x, h, grad)
        for k, p in params.items():
            ix = np.unravel_index(abs(grads[k]).argmax(), p.shape)
            base = p[ix]
            def loss(offset):
                p[ix] = base+offset
                return learning.surrogate(learning.forward(params, x)[0], *args)[1][0]
            numeric = (loss(1e-5)-loss(-1e-5))/2e-5
            p[ix] = base
            self.assertAlmostEqual(grads[k][ix], numeric, places=7)

    def test_pairing_and_opponent_priority(self):
        self.assertGreater(rollout.priority([-1]*8), rollout.priority([1]*8))
        games = rollout.schedule(42, 27, 128, {"initial": None, "champion": None}, {})
        self.assertEqual(games, rollout.schedule(42, 27, 128, {"champion": None, "initial": None}, {}))
        self.assertEqual(len({g.seed for g in games}), 128)
        for left, right in zip(games[::2], games[1::2]):
            self.assertEqual([left, right], rollout.pair(left.seed, left.opponent))
            self.assertLess(left.seed, 10**9)
            self.assertNotIn(left.opponent, rollout.RULES[3:])
        self.assertIn("current", {g.opponent for g in games})
        with self.assertRaises(ValueError):
            train.config(dict(pairs=0))
        with self.assertRaises(ValueError):
            ck.folder(Path("."), "../escape")

    def test_promotion_requires_both_conditions(self):
        def scores(duel, bench, previous):
            rows = lambda xs: [[s]+[0]*21 for s in xs]
            with patch.object(rollout, "evaluate", side_effect=[rows(duel+bench), rows(previous)]):
                return rollout.gate(None, None, None, None, 3, 1)["promote"]
        self.assertTrue(scores([1, 1], [1]*6, [1]*6))
        self.assertFalse(scores([1, -1], [1]*6, [-1]*6))
        self.assertFalse(scores([1, 1], [-1]*6, [1]*6))

    def test_rollback_restores_actor_and_keeps_failed_opponents(self):
        meta, models = train.initialize(train.DEFAULTS, None, None)
        models["champion"] = ck.clone(models["actor"])
        models["actor"]["c"][0] = 3.
        models["opt_actor"]["mc"][0] = 2.
        for step in range(1, 4):
            meta["update"] = step
            gate = dict(duel=.25, benchmark=.1, previous=.4, promote=False, games=14)
            train.select(meta, models, gate)
            self.assertEqual(gate["rollback"], step == 3)
        self.assertEqual(meta["rollbacks"], 1)
        self.assertEqual(meta["gate_games"], 42)
        self.assertEqual(models["snapshot_3"]["c"][0], 3.)
        self.assertEqual(models["actor"]["c"][0], 0.)
        self.assertEqual(models["opt_actor"]["mc"][0], 0.)

    def test_unknown_enemy_and_full_elixir_prior(self):
        frames = np.zeros(2, env.FRAME)
        frames["history"][:, 7] = [-2, 175]
        frames["mask"][:, :2] = 1
        frames["elixir"] = [5., 10.]
        frames["guide"] = 1
        x, bias = features.encode(frames)
        np.testing.assert_array_equal(x[0, :features.HISTORY], x[1, :features.HISTORY])
        self.assertLess(bias[1, 0], bias[0, 0])
        self.assertTrue((bias[:, 2:] < -1e8).all())

    def test_checkpoints_reject_foreign_version_and_invalid_tensors(self):
        model = learning.network(np.random.default_rng(3))
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.npz"
            ck.write(path, {"version": "other", "guide": arena.ZERO}, {"actor": model})
            with self.assertRaisesRegex(ValueError, "版本"):
                ck.read(path)
            model["c"][0] = np.nan
            with self.assertRaises(ValueError):
                ck.write(path, {}, {"actor": model})

    def test_classic_guide_must_match_the_existing_runner(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "g0084.json"
            weights = [i/100 for i in range(56)]
            arena.save(path, dict(config=dict(source=arena.source_id()), weights=weights))
            meta, _ = train.initialize(train.DEFAULTS, path, None)
            self.assertEqual(meta["guide"], weights)
            arena.save(path, dict(config=dict(source="other"), weights=weights))
            with self.assertRaises(ValueError):
                train.initialize(train.DEFAULTS, path, None)


class SelectionTests(unittest.TestCase):
    def test_confirmation_uses_only_unused_validation_deals(self):
        last_gate_end = 1_000_000_000 + 1_000_000*512
        for mode, groups in (("classic", (0, 1, 2)), ("december", (1, 2))):
            games = report.validation_games(mode, 3)
            self.assertEqual(len(games), 6*len(groups))
            self.assertEqual({g.opponent for g in games}, {rollout.RULES[i] for i in groups})
            self.assertEqual(len({g.seed for g in games}), len(games)//2)
            for left, right in zip(games[::2], games[1::2]):
                self.assertTrue(last_gate_end <= left.seed < 2_000_000_000)
                self.assertEqual([left, right], rollout.pair(left.seed, left.opponent))
        for count in (1, 10001):
            with self.assertRaises(ValueError):
                report.validation_games("classic", count)

    def test_require_paired_evidence_to_replace_a_baseline(self):
        def select(a, b, c):
            def rows(values):
                return [[outcome]+[0]*21 for outcome in values for _ in range(2)]
            return report.ranking(rows(a), rows(b), rows(c))["selected"]
        win, loss, draw = [1]*12, [-1]*12, [0]*12
        self.assertEqual(select(loss, draw, win), "best")
        self.assertEqual(select(loss, win, draw), "initial")
        self.assertEqual(select(win, loss, draw), "guide")
        self.assertEqual(select(draw, draw, draw), "guide")
        self.assertEqual(select(draw, draw, [1]+draw[1:]), "guide")


@unittest.skipUnless(build.LIBRARY.is_file(), "python -m hog_engine build")
class NativeTests(unittest.TestCase):
    @unittest.skipUnless(arena.EXE.is_file(), "python setup_arena.py")
    def test_full_classic_parity(self):
        with redirect_stdout(io.StringIO()):
            env.check(2)

    def test_legal_masks_and_simultaneous_events(self):
        with env.BattleBatch(2) as batch:
            with self.assertRaises(RuntimeError):
                batch.step([[0, 0]])
            for task in [(123, 0, 1, 1), (11, 2, 0, 1), (-50, 0, 0, 1)]:
                with self.assertRaises(ValueError):
                    batch.reset([task])
            first = batch.reset([(31, 0, 0, 1)])
            self.assertTrue((first["hand"].sum(axis=-1) == 4).all())
            self.assertTrue((first["history"][:, :, 7] == -1).all())
            illegal = np.where(first["mask"][0, 0] == 0)[0][0]
            for actions in ([[illegal, 0]], [[49, 0]], [[1.5, 0]], [[0]], [[-2, -1]]):
                with self.assertRaises(ValueError):
                    batch.step(actions)
            moves = np.array([[np.where(m[1:])[0][-1]+1 for m in first["mask"][0]]])
            second = batch.step(moves)
            self.assertTrue((second["history"][:, :, 0] == 5).all())
            np.testing.assert_array_equal(second["history"][0, :, 7], second["event"][0, ::-1, 0])
            self.assertEqual(int(second["mask"].sum()), 2)
            self.assertFalse(first["plays"].any())
            third = batch.step([[0, 0]])
            for i, hand in enumerate(third["hand"][0]):
                for card, ready in enumerate(hand):
                    if ready != 1 or third["elixir"][0, i] < arena.COST[card]:
                        self.assertFalse(third["mask"][0, i, 1+6*card:7+6*card].any())

    def test_on_policy_identity_and_critic_actor_update(self):
        rng = np.random.default_rng(18)
        actor = learning.network(rng)
        models = dict(actor=actor, critic=learning.network(rng, 1), initial=ck.clone(actor))
        opt = {k: learning.optimizer(models[k]) for k in ("actor", "critic")}
        with env.BattleBatch(2) as engine:
            rows, batch = rollout.play(engine, actor, arena.ZERO, rollout.pair(42, "current"), rng=rng)
        x, bias, chosen, old, rewards, done, valid = batch
        prob = learning.log_probs(learning.forward(actor, x[valid])[0]+bias[valid])
        np.testing.assert_allclose(prob[np.arange(len(prob)), chosen[valid]], old[valid], atol=2e-6)
        self.assertTrue(done[-1].all())
        self.assertFalse(rewards[~valid].any())
        self.assertEqual(valid.sum(), sum((row[1]+4)//5 for row in rows))
        _, metrics = learning.ppo(models, opt, 0, batch, rng)
        self.assertTrue(np.isfinite(list(metrics.values())).all())
        self.assertFalse(np.array_equal(actor["u"], models["initial"]["u"]))
        self.assertTrue(opt["critic"]["mu"].any())

    def test_resume_equals_continuous_even_changing_worker_count(self):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            base = Path(tmp)
            fixture(base)
            a, b = base/"a", base/"b"
            for f, steps in ((a, 2), (b, 1)):
                train.train(f, steps, 1, False, base, pairs=2, il_epochs=1, gate_deals=1)
            with self.assertRaises(ValueError):
                train.train(b, 2, 1, True, None, seed=7)
            with self.assertRaises(ValueError):
                train.train(b, 2, 1, False, None)
            (b / "metrics.jsonl").write_bytes(b'{"part')
            train.train(b, 2, 2, True, None)
            left, ml = ck.read(a / "latest.npz")
            right, mr = ck.read(b / "latest.npz")
            for meta in (left, right):
                del meta["last"]["seconds"]
            self.assertEqual(left, right)
            for name in ml:
                for key in ml[name]:
                    np.testing.assert_array_equal(ml[name][key], mr[name][key])
            records = (b / "metrics.jsonl").read_text("utf8").splitlines()
            self.assertEqual([json.loads(r)["update"] for r in records], [1, 2])
            data = report.evaluate(b, "best", 2, 2, 2100000000)
            self.assertEqual(data["vs_initial"]["total"]["trained"]["games"], 24)
            trace = report.trace(b, "latest", 2100000000, 1, 1)
            self.assertEqual(trace, report.trace(a, "latest", 2100000000, 1, 1))
            self.assertGreater(len(trace["events"]), 0)

    def test_il_only_then_resume_without_shards(self):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            root = Path(tmp)
            path = fixture(root)
            folder = root / "warm"
            meta = train.train(folder, 0, 1, False, root, il_epochs=2, gate_deals=1, pairs=2)
            self.assertEqual(meta["il_epochs_done"], 2)
            self.assertEqual(meta["games"], 0)
            path.rename(root / "offline.gz")
            resumed = train.train(folder, 1, 1, True, None)
            self.assertEqual(resumed["games"], 4)

    def test_interrupted_imitation_checks_data_and_recovers_exactly(self):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            root = Path(tmp)
            path = fixture(root)
            folder = root / "recover"
            original = learning.imitate
            def interrupt(*args):
                if args[-1] > 0:
                    raise KeyboardInterrupt
                return original(*args)
            with patch.object(learning, "imitate", side_effect=interrupt):
                with self.assertRaises(KeyboardInterrupt):
                    train.train(folder, 0, 1, False, root, il_epochs=3)
            self.assertEqual(ck.read(folder / "latest.npz")[0]["il_epochs_done"], 1)
            with self.assertRaisesRegex(ValueError, "尚未结束"):
                ck.policy(folder, "latest")
            data = path.read_bytes()
            path.write_bytes(data+b"changed")
            with self.assertRaisesRegex(ValueError, "分片已变化"):
                train.train(folder, 0, 1, True, None)
            path.write_bytes(data)
            train.train(folder, 0, 1, True, None)
            train.train(root/"full", 0, 1, False, root, il_epochs=3)
            left, a = ck.policy(folder, "initial")
            right, b = ck.policy(root/"full", "initial")
            self.assertEqual(left, right)
            for key in a:
                np.testing.assert_array_equal(a[key], b[key])

    def test_confirmed_choice_guards_both_candidates_and_supports_trace(self):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            folder = Path(tmp)/"confirm"
            train.train(folder, 1, 1, False, None, pairs=2, gate_deals=1)
            original = {p: p.read_bytes() for p in folder.glob("*.npz")}
            with patch.object(arena, "test_schedule", side_effect=AssertionError("No test deals")):
                selected = report.select(folder, 2, 2)
            self.assertEqual({p: p.read_bytes() for p in original}, original)
            self.assertEqual(selected["split"], "validation")
            self.assertEqual(selected["best_vs_initial"]["trained"]["games"], 12)
            which = selected["selected"]
            meta, actor = ck.policy(folder, "selected")
            self.assertEqual(meta["source"], which)
            self.assertEqual(actor is None, which == "guide")
            evaluation = report.evaluate(folder, "selected", 1, 2, 3100000000)
            self.assertEqual(evaluation["source"], which)
            self.assertEqual(evaluation["hashes"], selected["hashes"])
            self.assertEqual(evaluation["best_update"], selected["best_update"])
            self.assertEqual(evaluation["best_vs_initial"]["total"]["trained"]["games"], 24)
            self.assertEqual(evaluation["best_vs_initial"]["total"]["initial"],
                             evaluation["vs_initial"]["total"]["initial"])
            self.assertEqual(json.loads((folder/"selection.json").read_text("utf8")), selected)
            trace = report.trace(folder, "selected", 3100000000, 0, 0)
            self.assertEqual(trace["source"], which)
            self.assertGreater(len(trace["events"]), 0)
            for p in (folder/"initial.npz", folder/"best.npz"):
                info, models = ck.read(p)
                models["actor"]["c"][0] += 1.
                ck.write(p, info, models)
                with self.assertRaisesRegex(ValueError, "select"):
                    ck.policy(folder, "selected")
                p.write_bytes(original[p])

    @unittest.skipUnless(build.CORRECTED.exists(), "python -m hog_engine build --december")
    def test_december_ppo_and_replay(self):
        import coach
        import dec_arena
        for seed in (100000, 1000000000, 2000000000):
            a, b = (coach.scenario(seed, seat, 2, 0) for seat in (0, 1))
            self.assertEqual((a.deck, a.form), (b.deck, b.form))
        with self.assertRaises(ValueError):
            coach.scenario(1000000000, 0, 3, 0)
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            folder = Path(tmp)/"dec"
            train.train(folder, 1, 2, False, None, rules="december", pairs=3, gate_deals=1)
            with self.assertRaises(ValueError):
                train.train(folder, 2, 2, True, None, rules="classic")
            with patch.object(dec_arena, "draws", wraps=dec_arena.draws) as draws:
                decision = report.select(folder, 2, 2)
                self.assertEqual({c.args for c in draws.call_args_list}, {("validation",)})
            self.assertEqual(decision["best_vs_guide"]["initial"]["games"], 8)
            chosen = report.trace(folder, "selected", 2400040000, 1, 4)
            self.assertEqual(chosen["source"], decision["selected"])
            coach.validate_trace(chosen)
            data = report.evaluate(folder, "latest", 2, 2, 2400000000)
            self.assertEqual(data["vs_guide"]["stress"]["trained"]["games"], 12)
            replay = report.trace(folder, "latest", 2400040000, 1, 4)
            coach.validate_trace(replay)
            replay["row"][9] += 1
            with self.assertRaises(ValueError):
                coach.validate_trace(replay)


if __name__ == "__main__":
    unittest.main()

"""Small offline checks. Run with python -X utf8 -m unittest -v test_arena."""
import io
import json
import math
import random
import unittest
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import arena as a


# Independent of the runner's deck handshake, to catch a wrong opponent or cost.
DECKS = (
    (15, 6, 40, 25, 24, 72, 7, 33),
    (77, 82, 67, 97, 101, 75, 7, 24),
    (2, 5, 6, 9, 41, 71, 7, 29),
    (109, 61, 112, 0, 28, 30, 33, 72),
    (18, 44, 76, 6, 25, 7, 33, 75),
    (13, 15, 10, 41, 6, 7, 29, 24),
)
COSTS = {
    0: 3, 2: 5, 5: 4, 6: 4, 7: 4, 9: 2, 10: 4, 13: 7, 15: 4, 18: 6,
    24: 1, 25: 3, 28: 5, 29: 2, 30: 6, 33: 2, 40: 2, 41: 3, 44: 4,
    61: 3, 67: 4, 71: 5, 72: 1, 75: 1, 76: 3, 77: 7, 82: 5,
    97: 4, 101: 2, 109: 3, 112: 3,
}


def row(result):
    return [result, 1800, 3, 8, 21, 6144, 3584, 3584, 3, 0, 0, 6144, 3584, 3584] + [1] * 8


class ProtocolTests(unittest.TestCase):
    def test_deck_and_weights(self):
        self.assertEqual(a.IDS, DECKS[0])
        self.assertEqual(a.COST, tuple(COSTS[c] for c in a.IDS))
        self.assertTrue(set(COSTS) <= set(a.CARD_NAMES))
        self.assertEqual(list(zip(a.CARDS, a.COST)), [
            tuple(v) for v in json.loads((a.ROOT / "deck.json").read_text("utf8"))["cards"].values()
        ])
        self.assertEqual(tuple(map(float, a.serial(a.ZERO).split())), (0.0,) * 56)
        for invalid in (a.ZERO[:-1], a.ZERO + (1,), (math.inf,) * 56, (math.nan,) * 56):
            with self.assertRaises(ValueError):
                a.serial(invalid)

    def test_training_and_validation_are_paired_and_disjoint(self):
        current, old = (0.1,) * 56, (0.2,) * 56
        schedule = a.select_schedule(random.Random(421), current, [old])
        self.assertEqual([policy for policy, _ in schedule], [current, old, a.ZERO, a.ZERO, a.ZERO])
        self.assertEqual([len(tasks) for _, tasks in schedule], [10, 8, 2, 8, 4])
        games = [task for _, tasks in schedule for task in tasks]
        self.assertEqual(Counter(d for _, _, d in games), {0: 20, 1: 8, 2: 4})
        self.assertEqual(games, [(s, seat, d) for s, _, d in games[::2] for seat in (0, 1)])
        self.assertTrue(all(100_000 <= s < 1_000_000_000 for s, _, _ in games))

        validation = []

        def capture(_, candidates, matches):
            self.assertEqual(candidates, [current])
            [(rival, tasks)] = matches
            self.assertEqual(rival, a.ZERO)
            validation.extend(tasks)
            return [[row(0) for _ in tasks]]

        with patch.object(a, "groups", capture):
            scores, samples = a.validation(None, current)
        self.assertEqual(scores, [.5] * 3)
        self.assertEqual(len(samples), 384)
        self.assertEqual(validation, [(1_000_000_000 + 1000*d + s, seat, d)
                                      for d in range(3) for s in range(64) for seat in (0, 1)])

    def test_evaluation_isolation_and_held_out_decks(self):
        first = 2_100_000_000
        for deals, seed in ((1, first), (10_001, first), (2, 1_000_000_001), (2, 4_000_000_001)):
            with self.assertRaises(ValueError):
                a.test_schedule(deals, seed)
        schedule = a.test_schedule(2, first)
        self.assertEqual(schedule, [[(first + d*10_000 + i, seat, d)
                                     for i in (0, 1) for seat in (0, 1)] for d in range(6)])
        base = [row(0)] * 24
        learned = [row(1)] * 12 + [row(-1)] * 12
        result = a.compare_results(schedule, base, learned)
        self.assertEqual(result["total"]["change"], 0.)
        self.assertEqual(result["held_out"]["change"], -.5)
        self.assertEqual(result["held_out"]["trained"]["games"], 12)
        self.assertEqual([m["held_out_deck"] for m in result["matchups"]], [False]*3 + [True]*3)
        with self.assertRaises(ValueError):
            a.compare_results(schedule, base, learned[:-1])

    def test_grouping_keeps_seats_across_unequal_blocks(self):
        class Echo:
            def run(self, jobs):
                return [[(p, q, task) for task in tasks] for p, q, tasks, _ in jobs]

        policies = [a.ZERO, (0.1,) * 56, (0.2,) * 56]
        schedule = [(policies[2], a.paired(range(19), 0)), (a.ZERO, a.paired(range(3), 1))]
        result = a.groups(Echo(), policies, schedule)
        for p, games in zip(policies, result, strict=True):
            self.assertEqual(games, [(p, q, task) for q, tasks in schedule for task in tasks])

    def test_paired_change_and_draws(self):
        # Two seats per deal. The four mean changes are 0, +.5, 0 and -.5.
        base = [row(0) for _ in range(8)]
        learned = list(map(row, [-1, 1, 1, 1, 0, 0, -1, -1]))
        result = a.comparison(base, learned)
        self.assertEqual(result["trained"]["draws"], 2)
        self.assertEqual(result["trained"]["score"], .5)
        self.assertEqual(result["change"], 0)
        margin = 1.96 * math.sqrt(.5 / 3) / 2
        for actual, expected in zip(result["paired_95"], [-margin, margin], strict=True):
            self.assertAlmostEqual(actual, expected)
        self.assertEqual(a.comparison(base, [row(1)] * 8)["change"], .5)
        self.assertEqual(a.comparison(base, [row(-1)] * 8)["change"], -.5)
        for n, m in ((2, 2), (5, 5), (4, 6), (6, 4)):
            with self.assertRaises(ValueError):
                a.comparison(base[:n], learned[:m])

    def test_truncated_or_misattributed_log_rejected(self):
        r = row(1)
        task = (1234, 0, 1)
        with self.assertRaises(RuntimeError):
            a.trace_record(task, 0, r, [])
        wrong_side = [[10*i, 1, 82, 14, 18, 6, 3584, 3584] for i in range(8)]
        with self.assertRaises(RuntimeError):
            a.trace_record(task, 0, r, wrong_side)

    def test_coverage_is_a_batch_metric(self):
        short, frequent = row(0), row(0)
        short[19], frequent[19] = 0, 2
        self.assertEqual(a.coverage_gap([short, frequent]), 0)
        self.assertEqual(a.coverage_gap([short, row(0)]), .5)
        self.assertEqual(a.coverage_gap([short, short]), 1)

    def test_different_engine_rejected(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            a.save(folder / "best.json", {"config": {"source": "different"}, "weights": a.ZERO})
            with self.assertRaises(ValueError):
                a.load_policy(folder)

    def test_saved_models_when_available(self):
        folders = [a.OUT / name for name in ("hog26_02", "hog26_03")]
        if not all((p / "latest.json").exists() for p in folders):
            self.skipTest("Local calibrated runs are optional")
        for folder in folders:
            with self.subTest(folder=folder.name):
                state, best = a.load_policy(folder, "latest"), a.load_policy(folder)
                config = state["config"]
                n = state["generation"]
                self.assertEqual(state["train_games"], n * config["population"] * 32)
                self.assertEqual(len(state["history"]), n // 6 + 1)
                self.assertEqual(len(state["metrics"]), n)
                self.assertEqual(best["generation"], state["best_generation"])
                saved = [a.load_policy(folder, f"g{m['generation']:04d}")
                         for m in state["metrics"] if "validation" in m]
                self.assertEqual(state["validation_games"], len(saved) * 384)
                self.assertEqual(best, max(saved, key=lambda item: item["selection_score"]))
                for item in saved:
                    self.assertEqual(item["config"], config)
                    scores = item["validation"]
                    score = sum(w * s for w, s in zip((.5, .3, .2), scores, strict=True))
                    if "coverage_penalty" in config:
                        # The stored per-card means are rounded to two decimal places.
                        cards = state["metrics"][item["generation"] - 1]["cards"]
                        score -= config["coverage_penalty"] * sum(max(0, 1-v) for v in cards.values())
                    self.assertAlmostEqual(item["selection_score"], score, delta=.16 * .005 * 8)


@unittest.skipUnless(a.EXE.is_file(), "Build the native offline runner using setup_arena.py")
class NativeTests(unittest.TestCase):
    def test_scenario(self):
        with redirect_stdout(io.StringIO()):
            a.scenario_test()

    def test_mirror_and_repeated_seed(self):
        # Reverse both players AND the seat, so each physical side keeps its policy.
        rival = tuple((i % 3 - 1) * .8 for i in range(56))
        seeds = [0, 261, 2**32 - 1]
        original = (a.ZERO, rival, [(seed, 0, 0) for seed in seeds], True)
        swapped = (rival, a.ZERO, [(seed, 1, 0) for seed in seeds], True)
        with a.Arena(1) as engine:
            first, other, repeat = engine.run([original, swapped, original])
        self.assertEqual(first, repeat)
        for (left, log), (right, log2) in zip(first, other, strict=True):
            self.assertEqual(log, log2)
            self.assertEqual(left[0], -right[0])
            self.assertEqual(left[1], right[1])
            self.assertEqual(left[2:8], right[8:14])
            self.assertEqual(left[8:14], right[2:8])

    def check_plays(self, plays, deck, team):
        # The phase changes as the engine advances to tick 1200 and 1800.
        def budget(tick):
            return .035 * (tick + max(0, tick-1199) + max(0, tick-1799))

        previous, available, last = 0, 5., {}
        for i, (tick, _, card, x, y, elixir, hp1, hp2) in enumerate(plays):
            self.assertIn(card, DECKS[deck])
            self.assertEqual(tick % 5, 0)
            if i:
                self.assertGreaterEqual(tick - previous, 10)
            if card in last:
                # Four subsequent plays put this card back in hand, then 2s cooldown.
                replenished = last[card] + 4
                self.assertGreater(i, replenished)
                self.assertGreaterEqual(tick - plays[replenished][0], 20)
            self.assertTrue(0 <= x <= 17 and 0 <= y <= 33)
            local_y = 33-y if team else y
            if card not in (7, 29, 30, 109):
                self.assertLessEqual(local_y, 17.5 if card == 33 else 15)
            self.assertTrue(hp1 <= 3584 and hp2 <= 3584)
            expected = min(10, available + budget(tick) - budget(previous))
            self.assertAlmostEqual(elixir, expected, delta=.002)
            self.assertGreaterEqual(elixir, COSTS[card])
            available, previous = expected - COSTS[card], tick
            last[card] = i

    def test_trace_reconciles_with_results_and_costs(self):
        tasks = [(2_100_000_173 + d*10_000, seat, d) for d in range(6) for seat in (0, 1)]
        with TemporaryDirectory() as tmp, a.Arena(1) as engine:
            folder = Path(tmp)
            a.save(folder / "best.json",
                   {"config": {"source": a.source_id()}, "weights": a.ZERO, "generation": 0})
            traced, plain = engine.run([(a.ZERO, a.ZERO, tasks, flag) for flag in (True, False)])
            for (seed, seat, deck), (r, log), raw in zip(tasks, traced, plain, strict=True):
                with self.subTest(deck=deck, seat=seat):
                    self.assertEqual(r, raw)
                    self.assertEqual(len(log), r[3] + r[9])
                    self.assertEqual(log, sorted(log, key=lambda play: play[0]))
                    self.assertTrue(all(0 <= event[0] < r[1] for event in log))
                    for team, d, index in ((seat, 0, 2), (1-seat, deck, 8)):
                        plays = [p for p in log if p[1] == team]
                        self.check_plays(plays, d, team)
                        self.assertEqual(r[index + 1], len(plays))
                        self.assertEqual(r[index + 2], sum(COSTS[p[2]] for p in plays))
                        self.assertEqual(r[index], sum(hp > 0 for hp in r[index+3:index+6]))
                        if team == seat:
                            counts = Counter(p[2] for p in plays)
                            self.assertEqual(r[14:], [counts[c] for c in DECKS[0]])
                    record = a.trace_game(engine, folder, seed, deck, seat)
                    self.assertEqual(record["result"], r[0])
                    self.assertEqual(record["seconds"], r[1]/10)
                    self.assertEqual(record["towers"], [r[5:8], r[11:14]])
                    for event, raw_event in zip(record["events"], log, strict=True):
                        tick, team, card, x, y, elixir, hp1, hp2 = raw_event
                        self.assertEqual(event["seconds"], tick/10)
                        self.assertEqual(event["side"], "我方" if team == seat else "对手")
                        self.assertEqual(event["card_id"], card)
                        self.assertEqual(event["card"], a.CARD_NAMES[card])
                        self.assertEqual(event["x"], round(x, 2))
                        self.assertEqual(event["y"], round(33-y if seat else y, 2))
                        self.assertEqual(event["elixir_before"], round(elixir, 2))
                        self.assertEqual(event["own_towers"], [max(0, hp1), max(0, hp2)])

    def test_resume_matches_uninterrupted_training(self):
        # Tiny, isolated experiment. One worker at a time and 2048 total games.
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            direct, split = Path(tmp) / "direct", Path(tmp) / "split"
            with a.Arena(1) as engine:
                a.train(engine, direct, 2, 4, 491, False, True)
                a.train(engine, split, 1, 4, 491, False, True)
            with a.Arena(1) as engine:
                for seed, resume, balanced in ((492, True, True), (491, False, True), (491, True, False)):
                    with self.assertRaises(SystemExit):
                        a.train(engine, split, 2, 4, seed, resume, balanced)
                a.train(engine, split, 2, 4, 491, True, True)
            for name in ("latest", "best", "g0001", "g0002"):
                left, right = (a.load_policy(p, name) for p in (direct, split))
                for key in ("seconds", "sampled_rss_mb"):
                    left.pop(key, None)
                    right.pop(key, None)
                self.assertEqual(left, right)
            self.assertFalse(list(Path(tmp).rglob("*.partial")))


if __name__ == "__main__":
    unittest.main()

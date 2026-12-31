"""A change of seat must not reshuffle either deck or move a card's form."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from hog_engine import specialist_train as tr
from test_specialist import HAS_ENGINE


class TempoReportTests(unittest.TestCase):
    def test_contrasts_keep_one_sample_per_seed_across_thresholds(self):
        from hog_engine import specialist_tempo_review as review
        result = review.contrasts({"4000": [0.5, -0.5], "4800": [0, 0.5], "6000": [0.5, -0.5]})
        self.assertEqual(result["variants"]["pairs"], 2)
        self.assertEqual(result["variants"]["delta"], 0)
        self.assertAlmostEqual(result["variants"]["interval"][1], 0.98)
        self.assertEqual(result["4000-4800"]["delta"], -0.25)
        self.assertEqual(result["6000-4800"]["delta"], -0.25)
        with self.assertRaises(ValueError):
            review.contrasts({"4000": [0.5], "4800": [0, 0.5], "6000": [0.5, -0.5]})

    def test_no_wave_or_different_wave_ticks_are_not_failed_defenses(self):
        from hog_engine import specialist_tempo_review as review
        def pair(a, b):
            return dict(before=dict(wave=a), after=dict(wave=b))
        no = dict(active=False, legal=False, tick=10)
        active = dict(no, active=True)
        legal = dict(no, legal=True)
        counts = review.readiness([pair(None, None), pair(no, None), pair(no, active), pair(legal, no),
                                   pair(legal, active), pair(no, dict(active, tick=20))])
        self.assertEqual(counts, dict(matched=3, before=2, after=2, gained=1, lost=1,
                                      different=1, one=1, neither=1))

    def test_changed_queue_on_one_seat_cannot_pass_even_when_both_policies_match(self):
        from hog_engine import specialist_tempo as tempo
        rows = []
        for seat in (0, 1):
            game = dict(seed=1800000000, seat=seat, opponent="royal-giant", deck=None,
                        opening=[[1, 2, 3, 4], [9, 10, 11, 12]][::1-2*seat],
                        queues=[[5, 6, 7, 8], [13, 14, 15, 16]][::1-2*seat])
            rows.append(dict(seed=game["seed"], seat=seat,
                             **{k: dict(reference=game, candidate=game, event=None)
                                for k in ("4000", "4800", "6000")}))
        rows[1]["4000"]["reference"]["queues"][0].reverse()
        with self.assertRaises(ValueError):
            tempo._collect(rows)


@unittest.skipUnless(HAS_ENGINE, "requires royalesim")
class TempoTests(unittest.TestCase):
    def test_only_live_enemy_troops_inside_our_half_count_as_pressure(self):
        from hog_engine import specialist_tempo as tempo
        for seat in (0, 1):
            y = (15 if seat == 0 else 17)*tr.L.TILE
            visible = [[1, 1-seat, 0, 44, -1, 0, y, 100],
                       [2, 1-seat, 0, 44, -1, 0, 16*tr.L.TILE, 100],
                       [3, seat, 0, 44, -1, 0, y, 100],
                       [4, 1-seat, 0, 44, -1, 0, y, 0],
                       [5, 1-seat, 1, 44, -1, 0, y, 100]]
            self.assertEqual(tempo.invaders(visible, seat, {44: "hunter"}), ["hunter"])

    def test_swapped_players_keep_independent_deals_forms_and_script_order(self):
        from hog_engine import specialist_tempo as tempo
        a = tr.league.RotatingMatch(2012300510, 0, "royal-giant", forms=True)
        order = tempo.deal(a)
        self.assertEqual(order[0][:4], [10, 93, 14, 108])
        self.assertEqual(order[1][:4], [50, 24, 78, 61])
        for seat in (0, 1):
            game = tempo.Match(2012300510, seat, "royal-giant", forms=True)
            tempo.reset(game, order)
            self.assertEqual(tempo.deal(game)[::1-2*seat], order)
            players = game.state["players"]
            for player in players:
                forms = {game.names[c]: f for c, f in zip(player["deck"], player["forms"]) if f}
                expected = {"cannon": 1, "skeletons": 1, "musketeer": 2}
                self.assertEqual(forms, expected if player["team"] == seat else {})
            self.assertEqual(game.decks[1-seat], a.decks[1])

    def test_only_support_threshold_changes_and_rg_still_waits_for_six(self):
        from hog_engine import specialist_tempo as tempo
        for seat in (0, 1):
            game = tempo.Match(42, seat, "royal-giant", forms=True)
            owner = 1-seat
            deck = game.decks[owner]
            for has_rg in (True, False):
                order = [game.decks[seat], deck if has_rg else deck[1:]+deck[:1]]
                tempo.reset(game, order)
                for threshold in (4000, 4800, 6000):
                    game.threshold = threshold
                    state = game.state
                    p = state["players"][owner]
                    p["elixir_milli"] = (6000 if has_rg else threshold) - 1
                    self.assertIsNone(game.scripted(state, owner))
                    p["elixir_milli"] += 1
                    cmd = game.scripted(state, owner)
                    self.assertEqual(cmd[0], owner)
                    self.assertEqual(game.names[p["hand"][cmd[1]]], "royal-giant" if has_rg else "hunter")
                    self.assertEqual(p["elixir_milli"], 6000 if has_rg else threshold)

    def test_replay_produces_identical_unmodified_results_and_checks_all_seats(self):
        from hog_engine import specialist_tempo as tempo
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "demo"
            folder.mkdir()
            meta, models = tr.start(10, 2, 4, 1, None, root, True, 10, 0,
                                    tr.L.Side(), tr.L.Side(), pretrain_epochs=1)
            meta.update(update=1, history=[{}], warmup={"epochs": 1})
            models["warmup"] = tr.ck.clone(models["actor"])
            models["warmup"]["c"][13] = 500
            tr.save(folder, meta, models)
            raw = (folder/tr.ARCHIVE).read_bytes()
            seed = 1800000000
            args = dict(run="demo", root=root, first_seed=[seed], deals=1)
            result = tempo.compare(**args)
            old = tr.league.RotatingMatch(seed, 0, "royal-giant", forms=True)
            original, _ = old.play(models["warmup"], models["initial"])
            first = result["4800"]["reference"][0]
            self.assertEqual({k: first[k] for k in original}, original)
            for style in ("4000", "4800", "6000"):
                for key in ("reference", "candidate"):
                    a, b = result[style][key]
                    self.assertEqual(a["opening"], first["opening"])
                    self.assertEqual(a["queues"], first["queues"])
                    self.assertEqual(a["opening"], b["opening"][::-1])
                    self.assertEqual(a["queues"], b["queues"][::-1])
            self.assertEqual(tempo.compare(**args), result)
            proc = subprocess.run([sys.executable, "-X", "utf8", "-m", "hog_engine", "specialist-tempo",
                                   "--run", "demo", "--root", tmp, "--first-seed", str(seed), "--deals", "1"],
                                  capture_output=True, encoding="utf8")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            summary = folder/"tempo"/f"summary-{seed}.json"
            self.assertTrue(summary.with_suffix(".md").is_file())
            report = json.loads(summary.read_bytes())
            self.assertIsNone(report["tempos"]["4800"]["interval"])
            self.assertEqual(report["contrasts"]["variants"]["pairs"], 1)
            self.assertEqual((folder/tr.ARCHIVE).read_bytes(), raw)
            with self.assertRaises(ValueError):
                tempo.compare("demo", [seed, seed], deals=1, root=root)
            with self.assertRaises(ValueError):
                tempo.compare("demo", [seed-1], deals=2, root=root)
            out = folder/"tempo"/f"tempo-{seed}.json"
            data = json.loads(out.read_bytes())
            data["games"][0]["4800"]["reference"]["tick"] += 10
            out.write_text(json.dumps(data), "utf8")
            with self.assertRaises(ValueError):
                tempo.compare(**args)

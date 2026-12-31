"""Tests for paired, public-state specialist decision diagnostics."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from hog_engine import specialist_diff as diff
from hog_engine import specialist_train as tr
from test_specialist import HAS_ENGINE


class DivergenceTests(unittest.TestCase):
    def test_first_divergence_classifies_wait_card_and_placement(self):
        common = {"tick": 100, "state": {"elixir_milli": 4000}}
        reference = [
            {**common, "action": {"kind": "wait"}},
            {**common, "tick": 110, "action": {"kind": "card", "card": "ice-golem", "point": [2, 14]}},
        ]
        candidate = [
            {**common, "action": {"kind": "card", "card": "ice-golem", "point": [2, 14]}},
            {**common, "tick": 110, "action": {"kind": "card", "card": "ice-golem", "point": [8, 14]}},
        ]

        first = diff.first_divergence(reference, candidate)

        self.assertEqual(first["index"], 0)
        self.assertEqual(first["kind"], "wait_vs_play")
        self.assertEqual(diff.classify_action_change(
            reference[1]["action"], candidate[1]["action"]), "placement")

    def test_first_divergence_reports_truncated_trace(self):
        result = diff.first_divergence(
            [{"tick": 1, "action": {"kind": "wait"}}], [])

        self.assertEqual(result["kind"], "trace_length")
        self.assertEqual(result["index"], 0)

    def test_equal_deployments_and_unaligned_public_states(self):
        cannon = {"kind": "card", "card": "cannon", "point": [7.5, 10.5]}
        left = {"tick": 90, "action": dict(cannon, bank="original")}
        right = {"tick": 90, "action": dict(cannon, bank="extra")}
        self.assertIsNone(diff.first_divergence([left], [right]))
        for field in ({"tick": 100}, {"state": {"elixir_milli": 1000}}):
            with self.assertRaises(ValueError):
                diff.first_divergence([left], [dict(right, **field)])

    def test_mispaired_rows_are_not_silently_filtered(self):
        left = {"seed": 10, "seat": 0, "opponent": "royal-giant", "outcome": -1}
        for field in ({"seed": 11}, {"seat": 1}, {"opponent": "mirror"}):
            with self.assertRaises(ValueError):
                diff.disagreement_cases([left], [dict(left, **field)], "royal-giant")

    def test_disagreement_cases_keep_paired_seed_and_seat_metadata(self):
        rows = [
            {"seed": 10, "seat": 0, "opponent": "royal-giant", "outcome": -1},
            {"seed": 10, "seat": 1, "opponent": "royal-giant", "outcome": 1},
            {"seed": 11, "seat": 0, "opponent": "giant", "outcome": -1},
        ]
        candidate = [dict(rows[0], outcome=1), dict(rows[1]), dict(rows[2], outcome=1)]

        cases = diff.disagreement_cases(rows, candidate, "royal-giant", limit=1)

        self.assertEqual([(c["seed"], c["seat"]) for c in cases], [(10, 0)])
        self.assertEqual(cases[0]["reference_outcome"], -1)
        self.assertEqual(cases[0]["candidate_outcome"], 1)

    def test_markdown_lists_first_divergence_and_public_decision_context(self):
        case = {
            "seed": 10, "seat": 1, "reference_outcome": -1, "candidate_outcome": 1,
            "divergence": {
                "index": 3, "kind": "wait_vs_play",
                "reference": {"state": {"elixir_milli": 2500}, "action": {"kind": "wait"}},
                "candidate": {"state": {"elixir_milli": 2500},
                              "action": {"kind": "card", "card": "cannon", "point": [8, 10]}},
            },
        }

        text = diff.render_markdown("demo", "royal-giant", 2000000000, [case])

        self.assertIn("皇家巨人", text)
        self.assertIn("种子 10，席位 1", text)
        self.assertIn("第 4 个决策", text)
        self.assertIn("等待 → 加农炮", text)

    def test_public_state_contains_own_hand_and_public_entities_only(self):
        class Match:
            names = {1: "hog-rider", 2: "royal-giant"}

        state = {
            "tick": 120,
            "players": [
                {"elixir_milli": 3500, "hand": [1], "hand_costs": [4],
                 "next_card": 1, "tower_hp": [100, 80, 70]},
                {"elixir_milli": 9000, "hand": [2], "hand_costs": [6],
                 "next_card": 2, "tower_hp": [100, 90, 80]},
            ],
            "entities": [[0, 1, 2, 2, -1, 18000, 9000, 500, 1000]],
        }

        snapshot = diff.public_state(Match(), state, 0)

        self.assertEqual(snapshot["hand"], ["hog-rider"])
        self.assertNotIn("royal-giant", snapshot["hand"])
        self.assertEqual(snapshot["entities"][0]["card"], "royal-giant")

    def test_action_record_exposes_legal_actions_and_selected_public_action(self):
        class Match:
            names = {1: "hog-rider"}

            @staticmethod
            def point(action, owner, state):
                return (18000, 9000)

        state = {"tick": 120, "players": [{"elixir_milli": 4000, "hand": [1],
                                              "hand_costs": [4], "next_card": 1,
                                              "tower_hp": [100, 80, 70]},
                                             {"elixir_milli": 8000, "hand": [2],
                                              "hand_costs": [6], "next_card": 2,
                                              "tower_hp": [100, 90, 80]}],
                 "entities": []}
        choice = (None, [0, 0, -1e9, 0] + [-1e9] * 94, 1, 0.)

        row = diff.action_record(Match(), state, 0, choice)

        self.assertEqual(row["action"]["kind"], "card")
        self.assertEqual(row["action"]["card"], "hog-rider")
        self.assertIn("wait", [a["kind"] for a in row["legal_actions"]])

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_diagnose_replays_one_real_engine_pair_and_writes_public_trace(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            meta, models = tr.start(10, 2, 4, 1, None, None, False, 10, 0,
                                    tr.L.Side(), tr.L.Side())
            folder = root / "demo"
            folder.mkdir()
            tr.save(folder, meta, models)
            spec = tr.league.job(1800000000, "royal-giant", "fixed")
            config = dict(meta["config"], sparring="fixed")
            result, trace = diff.trace_game(spec, config, models["initial"],
                                            models["initial"])

            self.assertEqual(result["seed"], 1800000000)
            self.assertEqual(result["seat"], 0)
            self.assertTrue(trace)
            self.assertIn("hand", trace[0]["state"])
            self.assertNotIn("players", trace[0]["state"])
            self.assertIn("legal_actions", trace[0])
            guarded, _ = diff.guarded_pair((spec, config, models["initial"],
                                            models["initial"], False, False))
            self.assertEqual(len(guarded), 2)
            self.assertEqual(guarded[0]["opening"], result["opening"])
            self.assertEqual(guarded[0]["queues"], result["queues"])

    def test_opening_wait_guard_changes_only_an_opening_hog_action(self):
        from hog_engine import specialist as specialist_model

        choice = (None, [0] * specialist_model.MOVES, 1, 0.)
        state = {"tick": 90}

        guarded = diff.opening_wait_choice(state, choice)
        later = diff.opening_wait_choice({"tick": 100}, choice)

        self.assertEqual(guarded[2], 0)
        self.assertEqual(later[2], 1)
        for action in (0, 7, 55, 97):
            other = (*choice[:2], action, 0.)
            self.assertEqual(diff.opening_wait_choice(state, other), other)
        self.assertEqual(diff.opening_wait_choice(state, (*choice[:2], 49, 0.))[2], 0)

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_only_learner_waits_when_both_sides_open_hog(self):
        _, policies = tr.start(10, 2, 4, 1, None, None, False, 10, 0,
                               tr.L.Side(), tr.L.Side())
        actor = policies["actor"]
        actor["c"][1] = 500
        for style, factory in diff.GUARDED_SPARRING.items():
            for seat in (0, 1):
                with self.subTest(style=style, seat=seat):
                    match = factory(42, seat, "mirror", shuffle=False)
                    state = match.state
                    for legacy in (False, True):
                        other, choice = match.decide(state, 1-seat, actor, None, legacy)
                        self.assertEqual(choice[2], 1)
                        self.assertEqual(other[0], 1-seat)
                    mine, choice = match.decide(state, seat, actor, None)
                    self.assertIsNone(mine)
                    self.assertEqual(choice[2], 0)
                    state = match.advance(state, [other], 10)
                    self.assertEqual(match.decide(state, seat, actor, None)[1][2], 1)

    def test_guard_rejects_missing_warmup_or_ppo(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "demo"
            folder.mkdir()
            meta, models = tr.start(10, 2, 4, 1, None, None, False, 10, 0,
                                    tr.L.Side(), tr.L.Side())
            tr.save(folder, meta, models)
            with self.assertRaises(ValueError):
                diff.guard_eval("demo", 1800000000, 1, root=root)
            self.assertFalse(list(folder.glob("assessment-*")))

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_single_worker_guard_preserves_controls_and_checks_existing_results(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "demo"
            folder.mkdir()
            meta, models = tr.start(10, 2, 4, 1, None, root, False, 10, 0,
                                    tr.L.Side(), tr.L.Side(), pretrain_epochs=1)
            meta.update(update=1, history=[{}], warmup={"epochs": 1})
            models["warmup"] = tr.ck.clone(models["actor"])
            models["actor"]["c"][1] = 500
            tr.save(folder, meta, models)
            opts = dict(run="demo", first_seed=1800000000, deals=1, root=root)
            result = diff.guard_eval(**opts)
            self.assertEqual(len(result["guarded_games"]), 8)
            standard = json.loads((folder / "assessment-1800000000.json").read_bytes())
            self.assertEqual(result["ppo_games"], standard["candidate_games"])
            self.assertEqual(result["reference_games"], standard["reference_games"])
            self.assertEqual(result, diff.guard_eval(**opts))
            diff_opts = dict(run="demo", first_seed=1800000000, root=root, opponent="mirror")
            replay = diff.diagnose(**diff_opts)
            self.assertTrue(replay["cases"])
            for case in replay["cases"]:
                self.assertNotIn("opening", case["candidate_result"])
                self.assertNotIn("queues", case["reference_result"])
                self.assertNotIn("players", case["candidate_trace"][0]["state"])
            original = folder / "assessment-1800000000.json"
            for field in ("tick", "archive_sha256"):
                edited = json.loads(json.dumps(standard))
                if field == "tick":
                    for game in edited["candidate_games"][:2]:
                        game["tick"] += 10
                else:
                    edited[field] = "changed"
                original.write_text(json.dumps(edited), "utf8")
                with self.assertRaises(ValueError):
                    diff.diagnose(**diff_opts)
            original.write_text(json.dumps(standard, ensure_ascii=False, indent=2), "utf8")
            with self.assertRaises(ValueError):
                diff.guard_eval("demo", 1800000001, 1, root=root)
            path = next(folder.rglob("guard-eval-*.json"))
            # A changed terminal tick can leave the score and every play count intact.
            changed = next(g for g in result["guarded_games"] if g["changed"])
            changed["tick"] += 1
            path.write_text(json.dumps(result), "utf8")
            with self.assertRaises(ValueError):
                diff.guard_eval(**opts)
            changed["tick"] -= 1
            result["guarded_games"][0]["queues"][0].reverse()
            path.write_text(json.dumps(result), "utf8")
            with self.assertRaises(ValueError):
                diff.guard_eval(**opts)


if __name__ == "__main__":
    unittest.main()

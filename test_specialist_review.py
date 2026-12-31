"""Read-only review of paired specialist evaluations."""
import gzip
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from hog_engine import specialist_train as tr


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec("hog_engine.specialist_review"))
        from hog_engine import specialist_review
        self.review = specialist_review
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root/"demo"
        self.folder.mkdir()
        self.meta, models = tr.start(10, 2, 4, 1, None, None, False, 10, 0, tr.L.Side(), tr.L.Side())
        tr.save(self.folder, self.meta, models)
        self.first = 1720500000
        self.path = self.folder/f"assessment-{self.first}.json"
        rows = [dict(job, seat=seat, outcome=0, opening=[[1,2,3,4],[1,2,3,4]],
                     queues=[[5,6,7,8],[5,6,7,8]],
                     extra=0, abilities=0, plays=1, decisions=4, cards=[1]+[0]*7,
                     skill_ready=0, fireball_ready=1, other_plays=1,
                     opponent_cards={"hog-rider" if job["opponent"] == "mirror" else job["opponent"]:1})
                for job in tr.league.panel(self.first, 1) for seat in (0,1)]
        other = [dict(r, outcome=1 if r["opponent"]=="giant" else 0) for r in rows]
        self.data = dict(tr.league.compare(rows, other), baseline="legacy", split="independent",
                         stage="initial", checkpoint="best", update=0, config=self.meta["config"],
                         version=self.meta["version"], cards=list(tr.S.ORDER),
                         first_seed=self.first, last_seed=self.first+3, reference_games=rows,
                         candidate_games=other)

    def render(self):
        self.path.write_text(json.dumps(self.data), encoding="utf8")
        return self.review.review("demo", self.first, root=self.root)

    def test_writes_matched_scores_and_usage_without_changing_results(self):
        archive = (self.folder/tr.ARCHIVE).read_bytes()
        path = self.render()
        md = path.read_text("utf8")
        self.assertIn("62.50%", md)
        self.assertIn("+12.50", md)
        self.assertIn("皇家巨人", md)
        self.assertIn("火球", md)
        self.assertIn("技能", md)
        self.assertEqual(json.loads(self.path.read_text("utf8")), self.data)
        self.assertEqual((self.folder/tr.ARCHIVE).read_bytes(), archive)

    def test_refuses_mismatched_openings_or_incorrect_statistics(self):
        self.data["candidate_games"][0]["queues"] = [[6,5,7,8],[5,6,7,8]]
        with self.assertRaises(ValueError):
            self.render()
        self.data["candidate_games"][0]["queues"] = [[5,6,7,8],[5,6,7,8]]
        self.data["delta"] = 1
        with self.assertRaises(ValueError):
            self.render()
        self.assertFalse(list(self.folder.glob("*.md")))

    def test_rejects_impossible_games_even_when_summaries_agree(self):
        for invalid in ({"queues": [[1,6,7,8],[5,6,7,8]]}, {"opponent_cards": {"graveyard":1}},
                        {"extra":2}, {"abilities":1}, {"decisions":0}):
            with self.subTest(invalid=invalid):
                before = [dict(g) for g in self.data["reference_games"]]
                after = [dict(g) for g in self.data["candidate_games"]]
                for rows in before, after:
                    rows[0].update(invalid)
                bad = dict(self.data, **tr.league.compare(before, after),
                           reference_games=before, candidate_games=after)
                with self.assertRaises(ValueError):
                    self.review.verify(self.meta, bad, self.first)

    def test_counts_usage_per_distinct_policy(self):
        before, after = self.data["reference_games"], self.data["candidate_games"]
        after[2].update(extra=1, abilities=2, skill_ready=3)
        self.data.update(tr.league.compare(before, after))
        md = self.render().read_text("utf8")
        self.assertIn("| 原 49 动作 | 0 / 8 / 0 | 0 | 0 | 0 / 8 | 0.00% |", md)
        self.assertIn("| 扩展起点 | 2 / 6 / 0 | 0 | 2 | 1 / 8 | 12.50% |", md)

    def test_rejects_mixed_opponent_styles_and_duplicate_controls(self):
        self.data["sparring"] = "rotate"
        for g in self.data["candidate_games"] + self.data["reference_games"]:
            g["sparring"] = "rotate"
        self.data["reference_games"][0]["sparring"] = "fixed"
        with self.assertRaises(ValueError):
            self.render()
        self.data["reference_games"][0]["sparring"] = "rotate"
        self.data["controls"] = {"legacy": dict(self.data)}
        with self.assertRaises(ValueError):
            self.render()

    def test_exposes_actual_opponent_coverage_per_game(self):
        cards = tr.L.slugs("giant")
        for rows in (self.data["reference_games"], self.data["candidate_games"]):
            for g in rows:
                if g["opponent"] == "giant":
                    used = cards if g["seat"] == 0 else cards[:5]
                    g.update(opponent_cards=dict.fromkeys(used, 2), other_plays=2*len(used))
        self.data.update(tr.league.compare(self.data["reference_games"], self.data["candidate_games"]))
        md = self.render().read_text("utf8")
        self.assertIn("| 巨人 | 6.50 | 1 / 2 |", md)

    def test_separates_stage_gains_and_uses_paired_deals_for_intervals(self):
        # Two deals per opponent. Only the first Giant deal improves at
        # expansion. The second improves at warmup, for the other seat only.
        initial, warmup, legacy = [], [], []
        for job in tr.league.panel(self.first, 2):
            giant = job["opponent"] == "giant"
            for seat in (0, 1):
                g = dict(self.data["reference_games"][seat], **job)
                g["opponent_cards"] = {"hog-rider" if job["opponent"] == "mirror" else job["opponent"]:1}
                legacy.append(g)
                initial.append(dict(g, outcome=int(giant and job["seed"] == self.first+2)))
                warmup.append(dict(g, outcome=int(giant and (job["seed"] == self.first+2 or seat == 1))))
        self.data.update(tr.league.compare(legacy, warmup), stage="warmup", last_seed=self.first+7,
                         reference_games=legacy, candidate_games=warmup, controls={
                             name: dict(tr.league.compare(rows, warmup), reference_games=rows)
                             for name, rows in [("initial", initial), ("warmup", warmup)]})
        md = self.render().read_text("utf8")
        self.assertIn("| 巨人 | +25.00（-24.00～+74.00） | +12.50（-12.00～+37.00） |", md)
        self.assertNotIn("真人预训练 → 真人预训练", md)

    def test_validation_diagnostics_keep_unsupported_tiles_out_of_accuracy(self):
        from test_specialist import replay
        # One extra tile for Hog, one unsupported tile for Fireball.
        validation = replay("validation")
        validation["actions"][-1][-2:] = [1500, 5500]
        shard = self.root/"part-1.jsonl.gz"
        with gzip.open(shard, "wt", encoding="utf8") as out:
            for row in (replay(), validation):
                print(json.dumps(row), file=out)
        meta, models = tr.start(10, 2, 4, 1, None, self.root, False, 10, 0,
                                tr.L.Side(), tr.L.Side(), pretrain_epochs=0)
        tr.datasets(meta)
        self.data["config"] = meta["config"]
        # Force one extra point in each head. Fireball still has no exact label.
        for actor in ("champion", "initial"):
            models[actor]["c"][49] = 10
            models[actor]["c"][85] = 8
        tr.save(self.folder, meta, models)
        self.path.write_text(json.dumps(self.data), encoding="utf8")
        path = self.review.review("demo", self.first, root=self.root, with_replays=True)
        md = path.read_text("utf8")
        self.assertIn("| 野猪骑士 | 1 | 1 | 1 | 1 | 100.00% |", md)
        self.assertIn("| 火球 | 1 | 0 | 0 | 0 | — |", md)
        self.assertIn("| 扩展起点 | 50.00% | 100.00% |", md)
        shard.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.review.review("demo", self.first, root=self.root, with_replays=True)
        self.assertEqual(path.read_text("utf8"), md)

"""Regression checks for scorekeeping and the offline report."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import arena
from audit_results import check_confirmation, parse, settle
import compare


class ReportTests(unittest.TestCase):
    def test_settlement_and_invalid_ending(self):
        a, b = [6144, 3000, 20], [6144, 400, 0]
        self.assertEqual(settle(a, b, 1800), 1)
        self.assertEqual(settle(a, [6144, 300, 21], 3000), -1)
        self.assertEqual(settle(a, [6144, 300, 20], 3000), 0)
        self.assertEqual(settle(b, [0, 3584, 3584], 1400), 1)
        self.assertEqual(settle([0, 1, 1], [0, 0, 0], 1000), 0)
        for other, tick in ((a, 2999), (b, 1799), ([6144, 3585, 1], 3000)):
            with self.assertRaises(ValueError):
                settle(a, other, tick)

    def test_result_and_game_identity(self):
        row = [1, 1800, 3, 8, 21, 6144, 90, 2, 2, 7, 19, 6000, 0, 1500] + [1]*8
        task = (2200000000, 1, 2)
        record = list(map(str, compare.game_row("a", "巨人", task, row)))
        self.assertEqual(parse(record, "a", "巨人", task), row)
        for index, value in ((0, "b"), (2, "10"), (3, "0"), (4, "负"), (5, "179.9"),
                             (7, "22"), (9, "0"), (16, "2")):
            changed = record.copy()
            changed[index] = value
            with self.subTest(column=index), self.assertRaises(ValueError):
                parse(changed, "a", "巨人", task)

    def test_interval_uses_deals_and_counts_draws(self):
        rows = [[r, 3000] + [0]*20 for r in (1, -1, 0, 0)]
        s = compare.duel_summary(rows)
        self.assertEqual((s["wins"], s["draws"], s["losses"], s["at_limit"]), (1, 2, 1, 4))
        self.assertEqual(s["paired_95"], [.5, .5])
        for length in (2, 3, 5):
            with self.assertRaises(ValueError):
                compare.duel_summary((rows*2)[:length])

    def test_reject_overlapping_retest(self):
        c = dict(first_seed=2200000000, deals=2, duel_first_seed=2200060000, duel_deals=5)
        with self.assertRaisesRegex(ValueError, "重叠"):
            check_confirmation(None, c, 2200000000, 5)

    def test_embedded_data_round_trip(self):
        original = {"text": "中文</script><script>alert(1)</script>"}
        page = compare.render(original)
        payload = page.split('id="reportData" type="application/json">')[1].split("</script>")[0]
        self.assertNotIn("<", payload)
        self.assertEqual(json.loads(payload), original)


@unittest.skipUnless(arena.EXE.is_file() and all((arena.OUT/r/"latest.json").is_file()
                     for r in compare.RUNS), "Requires local trained policies and engine")
class PipelineTests(unittest.TestCase):
    def test_small_evaluation_retest_publish_and_reject_corruption(self):
        runs = compare.load_runs(compare.RUNS)
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            root = Path(tmp)
            stage, out = root / "stage", root / "reports"
            stage.mkdir()
            out.mkdir()
            with arena.Arena(2) as engine:
                data = compare.evaluate_all(engine, runs, arena.test_schedule(2, 2400000000), stage)
                arena.save(stage / "comparison.json", data)
                for i in (0, 2):
                    c = compare.confirm(engine, runs[i:i+2], stage, 2500000000, 2, 3)
                    arena.save(stage / f"confirmation_{c['seed']}.json", c)
            with patch.object(compare, "OUT", out):
                compare.publish(stage, runs)
                page = (out / "report.html").read_bytes()
                self.assertNotIn(b"__REPORT_JSON__", page)
                compare.publish(out, runs)
                self.assertEqual(page, (out / "report.html").read_bytes())
                with (stage / "duels.csv").open("ab") as file:
                    file.write(b"broken\n")
                with self.assertRaises(ValueError):
                    compare.publish(stage, runs)
                self.assertEqual(page, (out / "report.html").read_bytes())

    def test_replay_published_examples(self):
        report = arena.OUT / "comparison.json"
        if not report.is_file():
            self.skipTest("No published report")
        data = json.loads(report.read_text(encoding="utf8"))
        compare.check_runs(data, compare.load_runs(compare.RUNS))
        self.assertEqual(compare.render(data), (arena.OUT / "report.html").read_text("utf8"))
        with arena.Arena(1) as engine:
            for r in data["runs"]:
                for g in r["traces"]:
                    replay = arena.trace_game(engine, arena.OUT / r["id"], g["seed"], g["deck"],
                                              g["seat"], f"g{r['generation']:04d}")
                    self.assertEqual(dict(replay, case=compare.RESULT[replay["result"]]+"局"), g)


if __name__ == "__main__":
    unittest.main()

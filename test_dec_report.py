import csv
import gzip
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dec_eval import HEADER


class ReportChecks(unittest.TestCase):
    def setUp(self):
        self.assertTrue(importlib.util.find_spec("dec_report"), "missing December report")
        import dec_report
        self.api = dec_report

    def test_only_healing_decks_may_change_and_seeds_must_match(self):
        def save(path, label, seed, result):
            with gzip.open(path,"wt",encoding="utf8",newline="") as f:
                w = csv.writer(f)
                w.writerow(HEADER)
                w.writerow(["base",1,label,"74",seed,0,"g96",result,*([0]*27)])
        with TemporaryDirectory() as root:
            x, y = Path(root)/"a.gz", Path(root)/"b.gz"
            save(x, "heal-spirit", 4, 1)
            save(y, "heal-spirit", 4, 0)
            self.assertEqual(self.api.difference(x,y),dict(games=1,changed=1,outcomes=1))
            save(y, "heal-spirit", 6, 0)
            with self.assertRaises(ValueError):
                self.api.difference(x,y)
            save(x, "knight", 4, 1)
            save(y, "knight", 4, 0)
            with self.assertRaises(ValueError):
                self.api.difference(x,y)

    def test_hidden_cost_or_evolution_is_never_used_to_predict_itself(self):
        # Six elixir at the start, then four more over 11.2 s.
        row = dict(job=[10,0,0,[]],events=[
            [0,1,129,0,0,6,3,1,-1], [112,1,24,0,0,7,1,0,-1]])
        stats = self.api.observations([row])
        self.assertEqual(stats["actions"],2)
        self.assertEqual(stats["eligible_evolutions"],0)
        invalid = [e.copy() for e in row["events"]]
        invalid[1][5] = 5
        with self.assertRaises(ValueError):
            self.api.observations([dict(row,events=invalid)])

    def test_report_embeds_data_without_local_or_remote_fetches(self):
        html = self.api.render(dict(sample="</script><script>alert(0)</script>"))
        self.assertNotIn("<script>alert",html)
        self.assertNotIn("fetch(",html)
        self.assertIn('lang="zh-CN"',html)
        self.assertNotIn("{{DATA}}",html)

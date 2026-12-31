"""Checks for the optional, evaluation-only location comparison."""
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from hog_engine import specialist_train as tr
from test_specialist import HAS_ENGINE


class PlacementTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec("hog_engine.specialist_placement"))
        from hog_engine import specialist_placement
        self.p = specialist_placement

    def test_reranks_only_legal_points_of_the_same_card(self):
        logits = np.zeros(98, dtype="f4")
        bias = np.full(98, -1e9, dtype="f4")
        bias[1], bias[49] = 4, -1
        logits[49] = 2.5
        logits[50] = 10  # unavailable
        bias[7], logits[7] = 0, 3  # a different card
        prior = bias.copy()
        self.assertEqual(self.p.rerank(1, logits, bias), 49)
        np.testing.assert_array_equal(bias, prior)
        logits[49] = 1.5
        self.assertEqual(self.p.rerank(1, logits, bias), 1)
        self.assertEqual(self.p.rerank(49, logits, bias), 1)

    def test_preserves_wait_skill_and_both_banks_of_fireball(self):
        logits = np.zeros(98, dtype="f4")
        bias = np.zeros_like(logits)
        for action in (0, 97, 37, 40, 42, 85, 88, 90):
            self.assertEqual(self.p.rerank(action, logits, bias), action)

    @unittest.skipUnless(HAS_ENGINE, "requires royalesim")
    def test_comparison_uses_exact_saved_deals_and_refuses_changed_weights(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root/"panel"
            path.mkdir()
            meta, models = tr.start(7, 2, 1, 2, None, None, True, 10, 0, tr.L.Side(), tr.L.Side())
            tr.save(path, meta, models)
            seed = 1765000000
            main = tr.evaluate("panel", root=root, first_seed=seed, deals=1, sparring="fixed")
            source = path/f"assessment-{seed}.json"
            before = source.read_bytes(), (path/tr.ARCHIVE).read_bytes()
            original = tr.league.SPARRING.copy()
            opts = dict(run="panel", root=root, first_seed=seed)
            result = self.p.compare(**opts)
            self.assertEqual(tr.league.SPARRING, original)
            self.assertEqual(result["pairs"], 4)
            self.assertEqual(len(result["games"]), 8)
            self.assertTrue(all(g["sparring"] == "fixed" for g in result["games"]))
            self.assertEqual(result["reference"], main["candidate"])
            self.assertEqual(result["candidate"], tr.league.summary(result["games"]))
            self.assertEqual((source.read_bytes(), (path/tr.ARCHIVE).read_bytes()), before)
            out = path/"placement"/f"half-guide-{seed}.json"
            self.assertEqual(json.loads(out.read_text("utf8")), result)
            self.assertEqual(self.p.compare(**opts), result)
            models["champion"]["b"][0] += 1
            tr.save(path, meta, models)
            with self.assertRaises(ValueError):
                self.p.compare(**opts)

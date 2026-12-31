import unittest

from hog_engine.defense import distill, real_wave, waves as w


class DistillTiming(unittest.TestCase):
    def test_late_cannon_grid_stays_inside_visible_window(self):
        wave = next(
            item for item in w.singles(("giant", "base"), "train")
            if w.ORDER.index("cannon") in item.blue[:4]
        )
        public = w.pair(wave, ())[0].public
        plans = distill.late_cannon_plans(public)
        self.assertEqual(len(plans), len(distill.timing_offsets()))
        self.assertEqual([plan[0][0] for plan in plans], sorted(plan[0][0] for plan in plans))
        for plan in plans:
            self.assertEqual(plan[0][1], w.ORDER.index("cannon"))
            self.assertGreaterEqual(plan[0][0], public.ready)
            self.assertLessEqual(plan[0][0], public.tick + 300)

    def test_training_development_and_holdout_seeds_do_not_overlap(self):
        train = {wave.seed for wave in distill.source_waves("train", distill.TRAIN_RANGE)}
        development = {wave.seed for wave in distill.source_waves(
            "train", distill.DEVELOPMENT_RANGE)}
        held_out = {wave.seed for wave in distill.source_waves("test", distill.HELD_OUT_RANGE)}
        self.assertTrue(train)
        self.assertTrue(development)
        self.assertTrue(held_out)
        self.assertFalse(train & development)
        self.assertFalse(train & held_out)
        self.assertFalse(development & held_out)

    def test_real_wave_uses_specialist_tick_units(self):
        payload = real_wave.extract()
        self.assertEqual(payload["counts"], {
            "events": 272,
            "representable": 237,
            "unrepresentable": 35,
        })
        row = payload["rows"][0]
        self.assertAlmostEqual(row["delay_seconds"], row["delay_ticks"] * 0.05)


if __name__ == "__main__":
    unittest.main()

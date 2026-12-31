import unittest
from hog_engine.defense import waves as w, data


class GoldenReport(unittest.TestCase):
    def test_table_uses_training_views_and_marks_zero_evidence(self):
        from hog_engine.defense import golden
        table = data.read(w.PLACEMENTS)
        self.assertEqual(table['source']['split'], 'train')
        row = table['cards']['hog-rider']
        self.assertEqual((row['hits'][0], row['samples']), (1689,2109))
        self.assertEqual(table['cards']['barbarian-hut']['samples'],0)
        folder = data.ROOT/'samples/hog26-v2'
        if folder.is_dir() and golden.replays.sources(folder)[1] == table['source']['sha256']:
            import json
            self.assertEqual(json.loads(json.dumps(golden.build(folder))), table)

    def test_samples_show_the_hand_at_reveal_and_pair_by_seat(self):
        from hog_engine.defense import golden_report as report
        wave = w.Wave(113,w.e.HANDS[0],10000,((0,'giant','base',3,17),))
        group = data.sample(wave,(),3)
        item = report.training_row(group)
        self.assertEqual(item['hand'],(3,1,2,4))
        self.assertEqual(item['point'],[3,17])
        self.assertEqual(item['loss'],[0,0])
        self.assertEqual(item['cost'],7)
        self.assertEqual(item['overflow'],[(375,0),(375,0)])
        self.assertEqual(item['plan'],((21,3,8,10),(42,1,5,9)))
        self.assertNotIn('cheaper',item)

    def test_outer_hog_has_a_three_elixir_defence_with_less_counter_damage(self):
        from hog_engine.defense import golden_report as report
        wave = w.singles(('hog-rider','base'),'train')[0]
        item = report.training_row(data.sample(wave,(),10))
        self.assertIn('cheaper',item)
        self.assertEqual(item['cheaper']['loss'],[0,0])
        self.assertEqual(item['cheaper']['plan'],((21,3,8,10),))
        self.assertEqual(item['cheaper']['cost'],3)
        self.assertEqual(item['cheaper']['counter'],[0,0])
        self.assertEqual(item['counter'],[1735,1735])

    def test_probe_does_not_use_the_fit_or_the_formal_holdouts(self):
        from hog_engine.defense import golden_report as report
        waves = report.probes(2)
        self.assertTrue(waves)
        for wave in waves:
            self.assertTrue(20 <= wave.seed%100 < 60)
            self.assertIn(wave.red[-1][3:],w.cells(wave.red[-1][1])[:6])
        with self.assertRaises(ValueError):
            report.probes(6)

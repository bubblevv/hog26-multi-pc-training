"""Numerical checks on deterministic defense drills."""
from dataclasses import replace
import unittest
import defense as d


class SyllabusTests(unittest.TestCase):
    def test_all_registered_cards_have_a_legal_exercise(self):
        items = d.syllabus()
        self.assertEqual(set(i.key for i in items), set(d.a.BASE))
        self.assertEqual(len(set(i.tag for i in items)), len(items))
        for i in items:
            self.assertEqual(len(set(i.order)), 8)
            self.assertIn(d.a.BASE[i.key], [a[1] for a in i.wave])
            self.assertLessEqual(i.order[0], 100)

    def test_five_priority_cards_get_all_four_card_openings(self):
        from itertools import combinations
        for k in (19, 45, 109, 15, 52):
            test = d.exam(k)
            self.assertEqual(len({frozenset(i.order[:4]) for i in test}), 70)
            self.assertFalse(set(i.tag for i in test) & set(i.tag for i in d.syllabus()))


@unittest.skipUnless(d.EXE.exists(), 'build offline worker first')
class PhysicsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.worker = d.Lab(2)
        cls.addClassCleanup(cls.worker.__exit__, None, None, None)

    def test_mirrored_hog_requires_response_and_can_be_pulled(self):
        for side in (0, 1):
            task = d.problem(15, side=side)
            base = self.worker.run(task)
            self.assertGreater(base['damage'], 0)
            best = self.worker.run(task, 'search')
            self.assertLess(best['damage'], base['damage'])
            self.assertEqual(best['remaining'], 0)
            self.assertLessEqual(best['spent'], 4)
            self.assertGreaterEqual(best['plan'][0][0], task.react)
            replay = self.worker.run(task, 'manual', best['plan'], trace=True)
            self.assertEqual(best['damage'], replay['damage'])
            d.audit(task, replay)

    def test_incoming_damage_cannot_be_undone_with_a_defensive_log(self):
        task = d.problem(7)
        base = self.worker.run(task)
        self.assertEqual(base['damage'], 158)
        best = self.worker.run(task,'search')
        self.assertEqual(best['plan'], [])
        self.assertEqual(best['spent'],0)

    def test_no_leaking_future_hand_into_drills(self):
        task = d.problem(45)
        b = replace(task, order=task.order[:4]+task.order[4:][::-1])
        for case in (task, b):
            best = self.worker.run(case,'search')
            self.assertTrue(set(v[1] for v in best['plan']) <= set(case.order[:4]))
        self.assertEqual(self.worker.run(task,'search')['plan'], self.worker.run(b,'search')['plan'])

    def test_goblin_barrel_log_and_air_defense_are_not_interchangeable(self):
        for cid in (109,45):
            task=d.problem(cid, order=(33,6,25,72,7,24,40,15))
            best=self.worker.run(task,'search')
            if cid==109:
                self.assertIn(33, [a[1] for a in best['plan']])
            else:
                self.assertNotIn(33, [a[1] for a in best['plan']])
            self.assertEqual(best['damage'],0)

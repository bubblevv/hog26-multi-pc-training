"""Checks for the offline decision and replay pipeline."""
import unittest
from dataclasses import replace

import coach
from dec_arena import FORMS, schedule
from dec_eval import BEST, locked
from build_holdout import evaluation_league


class PolicyTests(unittest.TestCase):
    def test_paired_deals_keep_enemy_seat_and_hand_conditions(self):
        for part in ("train", "validation", "test"):
            jobs = coach.deals(part, 12, 2)
            self.assertEqual(len(jobs), 24)
            self.assertEqual(jobs, coach.deals(part, 12, 2))
            for a, b in zip(jobs[::2], jobs[1::2]):
                self.assertEqual(replace(a, seat=1), b)
                self.assertEqual(a.seat, 0)
        with self.assertRaises(ValueError):
            coach.deals("validation", 0, 1)

    def test_gradient_rewards_winning_perturbation(self):
        v = coach.direction([[1., -1.], [0., 1.]], [1., 0., 1., 1.])
        self.assertGreater(v[0], 0)
        self.assertLess(v[1], 0)
        self.assertEqual(coach.direction([[1., 2.]], [0., 0.]), [0., 0.])


@unittest.skipUnless(coach.EXE.is_file(), "build offline worker first")
class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.league = coach.League(2)
        cls.addClassCleanup(cls.league.__exit__, None, None, None)

    def test_baseline_matches_corrected_simulator(self):
        jobs = schedule("train", 3456712, 14)
        w = locked(BEST)["weights"]
        with evaluation_league(2) as old:
            target, = old.evaluate([w], jobs, w)
        trial = [coach.Job(seed, seat, deck, form, int(deck in FORMS))
                 for seed, seat, form, deck in jobs]
        actual, = self.league.evaluate([(None, None)], trial)
        for r, want in zip(actual, target):
            self.assertEqual(r[:10], [*want[:2], *want[5:8], *want[11:14], want[3], want[9]])

    def test_delayed_and_fresh_replays_are_reproducible(self):
        w = [0.0] * coach.D
        for j in coach.deals("train", 6, 3):
            for lag in (0, 5):
                job = replace(j, lag=lag)
                game = self.league.trace((w, w), job)
                expected, = self.league.evaluate([(w, w)], [job])
                self.assertEqual(game['row'], expected[0])
                self.assertEqual(game['frames'][0][:9], [0, 600, 600, 6144, 3584, 3584, 6144, 3584, 3584])
                self.assertEqual(game['frames'][-1][3:9], game['row'][2:8])
                self.assertEqual(game['frames'][-1][0], game['row'][1])
                for a, b in zip(game['frames'], game['frames'][1:]):
                    self.assertTrue(0 < b[0]-a[0] <= 2)
                    self.assertTrue(all(i>=j for i,j in zip(a[3:9], b[3:9])))
                coach.validate_trace(game)

    def test_wait_branch_matches_history_until_the_decision(self):
        w = [0.0] * coach.D
        job = coach.Job(32100, 1, FORMS[1], 1, 1)
        normal = self.league.trace((w, None), job)
        tick = next(e[0] for e in normal['events'] if e[1] == 0 and e[2]>=0)
        delay = self.league.trace((w, None), replace(job, hold=tick))
        self.assertEqual([e for e in normal['events'] if e[0]<tick],
                         [e for e in delay['events'] if e[0]<tick])
        self.assertFalse(any(e[1]==0 and tick<=e[0]<tick+20 for e in delay['events']))

    def test_no_full_elixir_stall_in_empty_openings(self):
        import itertools
        outcomes = self.league.openings([0.] * coach.D)
        self.assertEqual(len(outcomes), len(list(itertools.combinations(FORMS[0], 4))))
        for *cards, choice in outcomes:
            self.assertIn(choice, cards)
            self.assertNotIn(choice, (7, 25, 33))

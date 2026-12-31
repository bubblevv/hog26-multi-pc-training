"""Contracts for the learned policy, independent sampling, and replay safety."""
import itertools
import unittest
from dataclasses import replace

import defense as d
import defense_curriculum as dc
import defense_policy as dp


class Sampling(unittest.TestCase):
    def test_coverage_and_reaction_splits(self):
        waves = [q.wave for q in dc.situations()]
        self.assertEqual(len(waves), len(set(waves)))
        self.assertLessEqual({q.wave for q in d.syllabus()}, set(waves))
        self.assertEqual(set(d.a.BASE), {q.key for q in dc.situations()})
        self.assertEqual({q.key for q in dc.situations() if len(q.wave)>1 and q.zone!="combo"},
                         {"mirror", "heal-spirit", "clone", "freeze", "rage"})
        for a, b in itertools.combinations(dc.SPLITS.values(), 2):
            self.assertTrue(set(a).isdisjoint(b))
        train = dc.cases("train")
        self.assertEqual(len(train), 70*len(waves))
        self.assertEqual(len(train), len(set(map(dc.signature, train))))
        self.assertEqual(dc.cases("test", group="core"), dc.cases("test",group="core"))
        groups = {}
        for q in train:
            q.check()
            groups.setdefault(q.wave,set()).add(frozenset(q.order[:4]))
        self.assertEqual(set(map(len, groups.values())), {70})

    def test_delayed_support_does_not_change_committed_defense(self):
        model = dp.Policy()
        q = next(q for q in dc.situations() if q.tag=="combo-15-quake")
        first = ((7,25,7,10),)
        value = (0,0,0,0,100)
        model.add(q.wave[:1], first, value)
        model.add(q.wave, ((6,24,6,6),), value)
        model.add(q.wave, (*first, (q.wave[1][0]+q.react-1,24,3,7)), value)
        self.assertEqual(model.decide(q), first)
        good = (*first, (q.wave[1][0]+q.react,24,3,7))
        model.add(q.wave, good, value)
        model.pareto()
        self.assertEqual(model.decide(q), good)
        self.assertEqual(model.predict(q.wave[:1],q.order[:4],q.start,q.react), first)

    def test_visibility_and_schedule(self):
        q = d.problem(15, start=3, react=6)
        model = dp.Policy()
        first = ((6,25,7,11),)
        model.add(q.wave, (), (1902,0,0,0,100))
        model.add(q.wave, first, (0,0,0,0,100))
        model.add(q.wave, ((2,24,3,8),), (0,0,0,0,100))
        model.add(q.wave, ((7,33,3,6),), (0,0,0,0,100))
        self.assertEqual(model.decide(q), first)
        self.assertEqual(model.decide(replace(q,order=q.order[:4][::-1]+q.order[4:][::-1])), first)
        self.assertEqual(model.decide(replace(q,react=7)), ())
        self.assertEqual(model.decide(replace(q,start=2)), ())
        self.assertEqual(model.decide(d.problem(45)), ())
        self.assertRaises(ValueError, model.predict, q.wave, q.order, 6, 5)
        self.assertRaises(ValueError, dp.requirements, ((5,25,7,9),(16,25,7,10)))
        self.assertRaises(ValueError, dp.requirements, ((5,25,7,9),(14,24,7,10)))

    def test_keep_cheaper_coverage_when_dropping_dominated_routes(self):
        q=d.problem(45)
        model=dp.Policy()
        for t in [2,5,8,13,14,28,29,71,97]:
            for c in (25,6,72):
                plan = ((t,c,7,9),)
                model.add(q.wave, plan, (100*(t%3),0,0,0,100))
        model.add(q.wave, (), (1920,0,0,0,142))
        def sweep():
            return [model.predict(q.wave, hand, start, react)
                    for hand in dc.HANDS for start in (2,3,4,8,10) for react in (2,7,11,14)]
        want = sweep()
        model.pareto()
        self.assertEqual(sweep(), want)


@unittest.skipUnless(dp.MODEL.exists(), "train the local response table first")
class SavedPolicy(unittest.TestCase):
    def test_replay_with_hidden_draw_changes(self):
        model = dp.Policy.load()
        tasks = dc.cases("validation",group="core")[:30] + dc.cases("validation",group="combo")[:30]
        def test(q):
            other = replace(q, order=q.order[:4][::-1]+q.order[4:][::-1])
            p = model.decide(q)
            self.assertEqual(p, model.decide(other))
            original = lab.run(q,plan=p)
            replay = lab.run(other,plan=p,trace=True)
            self.assertTrue(d.audit(other,replay))
            self.assertEqual(dp.outcome(original), dp.outcome(replay))
        with d.Lab(8) as lab:
            lab.map(test, tasks)

    def test_no_blind_spending_on_direct_damage(self):
        model=dp.Policy.load()
        for c in d.DIRECT | d.PASSIVE:
            self.assertEqual(model.decide(d.problem(c)), ())


if __name__ == "__main__":
    unittest.main()


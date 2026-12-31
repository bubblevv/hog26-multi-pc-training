"""Offline tests for card IDs, forms, source provenance and training boundaries."""
import json
import unittest

import card_catalog as catalog


class ParseTest(unittest.TestCase):
    def test_helpers_and_comments_are_not_cards(self):
        sim, costs = catalog.parse_registry('''
            // add(troop(42, "Fake", 9.0f));
            return troop(9, "Helper", 1.0f);
            add(troop(0, "Knight", 3.0f));
            addEvolution(135, troop(0, "Knight", 3.0f), other);
            CardStats hero = troop(166, "Hero Knight", 3.0f);
            add(hero);
        ''')
        self.assertEqual(sim, {'knight': {'base': 0, 'ev1': 135, 'hero': 166}})
        self.assertEqual(costs, {'knight': 3})

    def test_duplicate_ids_and_wrong_parent_are_rejected(self):
        for other in ['add(spell(0, "Zap", 2.0f));',
                      'addEvolution(135, troop(1, "Knight", 3.0f), other);']:
            with self.assertRaises(ValueError):
                catalog.parse_registry('add(troop(0, "Knight", 3.0f));' + other)


@unittest.skipUnless(all(p.exists() for p in (catalog.REGISTRY, catalog.LOCAL,
                                            catalog.OUT / 'international.json')),
                     'requires local simulator sources and December training summary')
class CatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.summary = json.loads((catalog.OUT / 'international.json').read_text('utf8'))
        cls.result = catalog.build(cls.summary)
        cls.cards = cls.result['cards']

    def test_training_only_and_complete(self):
        train = self.summary['splits']['train']
        self.assertEqual(catalog.build({**self.summary, 'splits': {'train': train}}), self.result)
        self.assertEqual(set(self.cards), set(train['cards']))
        self.assertEqual(len({c['id'] for c in self.cards.values()}), 124)
        self.assertEqual(sum(c['train_slots'] for c in self.cards.values()), train['games'] * 16)
        self.assertEqual(self.result['china_sync'], 'unverified')

    def test_simulator_ids_are_distinct_from_api_ids_and_zero_is_valid(self):
        ids = [i for row in self.cards.values() for i in row['sim'].values()]
        self.assertTrue(all(type(i) is int for i in ids))
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(self.result['coverage']['sim'], {'base': 122, 'hero': 10, 'ev1': 41})
        self.assertEqual(self.cards['knight']['sim']['base'], 0)
        self.assertEqual(self.cards['mini-pekka']['sim'], {'base': 5, 'hero': 170})
        self.assertEqual(self.cards['barbarian-barrel']['sim']['hero'], 174)
        self.assertEqual(self.cards['musketeer']['sim'], {'base': 6, 'ev1': 140, 'hero': 168})
        self.assertEqual(self.cards['cannon']['sim'], {'base': 25, 'ev1': 129})
        self.assertEqual(self.cards['ice-golem']['sim']['hero'], 175)

    def test_new_cards_do_not_get_fallback_ids(self):
        for n, cid, cost, sim in [('ronin', 26000106, 5, {'base': 54}),
                                  ('minion-giant', 26000107, 4, {}),
                                  ('barbarian-king', 26000108, 7, {})]:
            c = self.cards[n]
            self.assertEqual((c['id'], c['cost'], c['sim']), (cid, cost, sim))
            self.assertEqual(c['cost_source'], 'deck_mean')
        self.assertEqual(self.result['coverage']['unsupported_opponent_views'], 197)
        self.assertNotIn('ev1', self.cards['archer-queen']['sim'])
        self.assertEqual(self.cards['archer-queen']['missing_forms']['ev1'], 'dec')

    def test_seasonal_forms_are_source_linked_and_never_substituted(self):
        gaps = self.result['coverage']['missing_forms']
        self.assertEqual(sum(n.endswith('-ev1') for n in gaps), 5)
        self.assertEqual(sum(n.endswith('-hero') for n in gaps), 8)
        for variant, source in gaps.items():
            name, form = variant.rsplit('-', 1)
            self.assertNotIn(form, self.cards[name]['sim'])
            self.assertIn(source, self.result['sources'])
        cn = self.result['china_announcements']['cn_nov']
        self.assertIn('minion-giant', cn)
        self.assertNotIn('barbarian-king', cn)

    def test_cost_exceptions(self):
        for name, old in [('monk', 4), ('void', 3)]:
            self.assertEqual(self.cards[name]['registry_original_cost'], old)
            self.assertEqual(self.cards[name]['cost'], 5)
        for name in ('mirror', 'spirit-empress'):
            self.assertIn('cost_rule', self.cards[name])

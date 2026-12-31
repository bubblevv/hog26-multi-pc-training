"""Tests for temporal and privacy boundaries in the match archive."""
import importlib.util
import json
import unittest


def match(day, **changes):
    r = dict(battle_time=day+'T052134.000Z', game_mode='Ladder',
             winner_tag='#secret-a', loser_tag='#secret-b',
             winner_starting_trophies=13000, loser_starting_trophies=13002,
             winner_deck_names=['Hog Rider','Cannon','Ice Golem','Musketeer',
                                'Fireball','The Log','Ice Spirit','Skeletons'],
             loser_deck_names=['Arrows','Barbarian King','Witch','Giant',
                               'Prince','Minions','Bats','Zap'])
    return {**r, **changes}


class ArchiveTest(unittest.TestCase):
    def summarize(self, rows):
        self.assertIsNotNone(importlib.util.find_spec('recent'))
        import recent
        return recent.summarize(rows)

    def test_uses_battle_time_not_archive_day_and_deduplicates_pairs(self):
        rows = [match(d) for d in ('20261103','20261216','20261217','20261222',
                                    '20261223','20261224','20261225','20261226')]
        s = self.summarize(rows + [rows[3]])
        self.assertEqual([s['splits'][k]['games'] for k in ('train','validation','test')], [2,1,2])
        self.assertEqual(s['duplicates'], 1)
        self.assertNotIn('secret', json.dumps(s))
        self.assertEqual(s['splits']['train']['cards']['barbarian-king'], 2)

    def test_hog_on_losing_side_and_mirror_have_correct_orientation(self):
        a = match('20261218')
        b = match('20261219',winner_deck_names=a['loser_deck_names'],loser_deck_names=a['winner_deck_names'])
        c = match('20261220',loser_deck_names=a['winner_deck_names'])
        s = self.summarize([a,b,c])['splits']['train']
        self.assertEqual((s['hog_views'],s['hog_wins']), (4,2))
        self.assertEqual(sorted(s['opponents'].values()), [[2,1],[2,1]])

    def test_excludes_low_ladder_and_malformed_decks_but_keeps_ranked(self):
        s = self.summarize([match('20261217',loser_starting_trophies=8000),
                            match('20261220',winner_deck_names=['Giant']*8),
                            match('20261219',game_mode='Ranked1v1_NewArena',winner_starting_trophies=0),
                            match('20261221',game_mode='Party')])
        self.assertEqual(s['splits']['train']['games'], 1)

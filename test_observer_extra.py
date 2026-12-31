"""Additional offline checks for the December policy's observation boundary."""
import math
import unittest

from test_dec_observer import frame, ground, module
from build_dec import BUILD
from dec_arena import baseline


def play(tick, card, **override):
    return dict(tick=tick, team=1, card=card, **override)


class ObservationBoundary(unittest.TestCase):
    def test_opponent_evolution_needs_a_confirmed_evolved_play(self):
        obs = module()
        seq = [play(100,"cannon"),play(200,"ice-spirit"),play(300,"the-log"),
               play(400,"skeletons"),play(500,"ice-golem")]
        events = seq + [dict(e,tick=e["tick"]+500) for e in seq]+[play(1100,"cannon")]
        self.assertEqual(obs.context(frame(tick=1200,events=events))["enemy_evolved_next"],{})
        events[0]["evolved"] = True
        state = obs.context(frame(tick=1100,events=events))
        self.assertEqual(state["enemy_evolved_next"],{"cannon":False})
        state = obs.context(frame(tick=1200,events=events))
        self.assertEqual(state["enemy_evolved_next"],{"cannon":True})
        state = obs.context(frame(tick=1200,events=events,complete_history=False))
        self.assertIsNone(state["enemy_evolved_next"]["cannon"])

    def test_impossible_spending_or_rotation_degrades_instead_of_guessing(self):
        obs = module()
        for events in ([play(0,"golem")],[play(0,"knight"),play(25,"knight")],
                       [play(0,"ice-spirit"),play(2,"golem")]):
            with self.subTest(events=events):
                result = obs.prepare(frame(events=events))
                self.assertIsNone(result["context"]["mana"])
                self.assertEqual(result["context"]["cycle"],{})
                self.assertFalse(result["context"]["enemy_history_reliable"])
        for event in (play(10,"knight",evolved="yes"),play(10,"knight",ability=True,evolved=True)):
            self.assertTrue(obs.prepare(frame(events=[event]))["reason"])

    def test_ignore_unconfirmed_and_duplicate_observations(self):
        obs = module()
        events = [play(12, "knight"), play(12, "knight"),
                  play(14, "balloon", confirmed=False), play(200, "pekka")]
        state = obs.context(frame(events=events))
        self.assertEqual(state["cycle"], {"knight": 4})
        self.assertAlmostEqual(state["mana"][0], 3 + 100 / 28)

    def test_cycle_ignores_abilities_and_counts_four_later_cards(self):
        obs = module()
        events = [play(40, "cannon"), play(100, "ice-spirit"),
                  dict(tick=110, team=1, ability=True, cost=1),
                  play(150, "skeletons"), play(175, "the-log"),
                  play(211, "ice-golem")]
        state = obs.context(frame(tick=221, events=events))
        self.assertEqual(state["cycle"]["cannon"], 0)
        self.assertEqual(state["cycle"]["ice-spirit"], 1)
        self.assertAlmostEqual(state["mana"][0], 6 + 221 / 28 - 10)

    def test_phase_regeneration_is_capped_before_each_cost(self):
        obs = module()
        for start, expected in ((1200, 8), (2400, 8.5)):
            state = obs.context(frame(tick=start+14, events=[play(start, "knight")]))
            self.assertAlmostEqual(state["mana"][0], expected)

    def test_variable_costs_never_assume_a_hidden_form(self):
        obs = module()
        state = obs.context(frame(tick=170, events=[play(139, "spirit-empress"),
                                                    play(167, "mirror")]))
        self.assertLess(state["mana"][0], state["mana"][1])
        known = obs.context(frame(tick=150, events=[play(139, "spirit-empress", cost=3)]))
        self.assertAlmostEqual(known["mana"][0], 7 + 11/28)
        self.assertEqual(known["mana"][0], known["mana"][1])

    def test_failed_observation_rejects_whole_frame_before_io(self):
        obs = module()
        for bad in (dict(hp=[3584] * 3), dict(elixir=math.nan), dict(tick=True),
                    dict(units=[ground(y=math.inf)]), dict(ready=[24]),
                    dict(ready=[]), dict(board=False), dict(complete_history="no"),
                    dict(events=[play(20, "knight"), play(20, "balloon")]),
                    dict(events=[play(20, "knight", cost=-1)])):
            with self.subTest(bad=bad):
                result = obs.prepare(frame(**bad))
                self.assertIsNone(result["proposal"])
                self.assertTrue(result["reason"])

    def test_only_finite_64_element_models(self):
        obs = module()
        for weights in ([0.] * 63, [0.] * 63 + [math.inf]):
            with self.assertRaises(ValueError):
                obs.Observer(weights=weights)

    @unittest.skipUnless(any(BUILD.glob("dec_observer*")), "build native observer")
    def test_score_custom_weights_with_incomplete_limited_history(self):
        obs = module()
        with obs.Observer(weights=baseline()) as agent:
            f = frame(complete_history=False, ready=[6],
                      units=[ground(card=None, kind=1, hp=1676)],
                      events=[play(20, "barbarian-king")])
            answer = agent.score(f)
            self.assertIsNone(answer["context"]["mana"])
            self.assertEqual(answer["proposal"]["id"], 6)
            self.assertTrue(0 <= answer["proposal"]["x"] <= 17)
            self.assertTrue(0 <= answer["proposal"]["y"] <= 33)
            self.assertGreater(answer["proposal"]["score"], 0)
            self.assertIsNone(agent.score(frame(hand=[]))["proposal"])
            self.assertEqual(answer, agent.score(f))

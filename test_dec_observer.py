"""A read-only scorer must never spend twice for one track or infer hidden forms."""
from pathlib import Path
import importlib.util
import unittest
from build_dec import BUILD
from dec_train import BEST


def module():
    if not importlib.util.find_spec("dec_observer"):
        raise AssertionError("Missing offline observation adapter")
    import dec_observer as observer
    return observer


def ground(**overrides):
    return dict(dict(team=1,x=3,y=14,hp=630,kind=0,card="knight"),**overrides)


def frame(**values):
    return dict(dict(tick=100,form=1,elixir=10,hand=[15,6,40,25],hp=[3584]*4,units=[]),**values)


class ConfirmationTest(unittest.TestCase):
    def test_never_charge_the_same_unit_twice_or_use_simultaneous_information(self):
        obs=module()
        state=obs.context(frame(units=[ground(),ground(y=12)],events=[
            dict(tick=95,team=1,card="knight"),dict(tick=100,team=1,card="tesla")]))
        self.assertEqual(state["cycle"],{"knight":4})
        self.assertAlmostEqual(state["mana"][0],6+100/28-3)
        self.assertEqual(state["mana"][0],state["mana"][1])

    def test_unknown_enemies_and_impossible_hand_abstain(self):
        obs=module()
        for f in (frame(units=[ground(kind=None)]),frame(hand=[15,6,15,25]),
                  frame(hand=[15,6,40]),frame(elixir=.5),frame(form=None),
                  frame(tick=3000),frame(units=[ground(x=19)])):
            self.assertIsNone(obs.prepare(f)["proposal"])
            self.assertTrue(obs.prepare(f)["reason"])

    def test_confirmed_plays_advance_only_known_cycles(self):
        obs=module()
        histories=[dict(tick=(i+1)*50,team=0,card=k)
                   for i,k in enumerate(("cannon","skeletons","ice-spirit","the-log","ice-golem","cannon"))]
        a=obs.context(frame(tick=350,events=histories))
        self.assertEqual(a["evolved_next"]["cannon"],True)
        self.assertFalse(a["evolved_next"]["skeletons"])
        self.assertNotIn("musketeer",a["evolved_next"])
        b=obs.context(frame(tick=350,events=histories,complete_history=False))
        self.assertIsNone(b["evolved_next"]["cannon"])
        self.assertIsNone(b["mana"])

    def test_explicit_unknown_ability_must_not_imply_free_mana(self):
        obs=module()
        state=obs.context(frame(events=[dict(tick=90,team=1,ability=True)]))
        self.assertLess(state["mana"][0],state["mana"][1])
        self.assertFalse(state["cycle"])

    @unittest.skipUnless(BEST.is_file() and any(BUILD.glob("dec_observer*")),"build observer first")
    def test_native_worker_maps_variants_to_real_hand_and_obeys_cooldown(self):
        m=module()
        with m.Observer() as agent:
            for form in (0,1,2):
                for allowed in ([6],[15,6,40,25]):
                    f=frame(form=form,ready=allowed,units=[ground(kind=1,card="balloon",hp=1676)])
                    a=agent.score(f)
                    self.assertIn(a["proposal"]["id"],allowed)
                    self.assertEqual(a["proposal"],agent.score(f)["proposal"])
            self.assertIsNone(agent.score(frame(events=[dict(tick=94,team=0,card="skeletons")]))["proposal"])
            self.assertIsNone(agent.score(frame(units=[ground(kind=None)]))["proposal"])
            self.assertEqual(agent.score(frame(ready=[15]))["proposal"]["id"],15)

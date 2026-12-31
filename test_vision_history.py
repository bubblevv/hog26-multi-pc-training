from dataclasses import replace
import unittest

import field_units as f
import vision_check


def knight(**overrides):
    u = f.Unit(1,4.,11.,760,f.GROUND,"knight","knight","ground",.6)
    return replace(u,**overrides)


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(hasattr(f,"UnitHistory"),"missing causal unit filter")
        self.h = f.UnitHistory()

    def test_one_low_confidence_frame_never_invents_an_identity(self):
        u = knight()
        tentative, = self.h.update(1,True,[u])
        self.assertIsNone(tentative.marker())
        self.assertIsNone(tentative.card)
        self.assertEqual(tentative.source,"unconfirmed")
        self.assertEqual(u.name,"knight")
        self.assertEqual(self.h.update(2,True,[]),[])
        advanced = knight(y=9.)
        self.assertEqual(self.h.update(3,True,[advanced]),[advanced])
        self.assertIsNone(self.h.update(6,True,[advanced])[0].marker())

    def test_requires_unique_match_by_side_layer_identity_and_distance(self):
        self.h.update(1,True,[knight()])
        units = [knight(team=0),knight(kind=f.AIR),knight(name="archer"),knight(x=12.),
                 knight(x=5.),knight(x=4.1)]
        out = self.h.update(2,True,units)
        self.assertEqual([u.marker() is not None for u in out],[False]*5+[True])
        self.assertEqual(out[-1].form,"unknown")

    def test_stationary_buildings_board_loss_and_invalid_reuse(self):
        cannon = knight(kind=f.BUILDING,name="cannon",card="cannon",layer="building")
        self.h.update(1,True,[cannon])
        self.assertIsNone(self.h.update(2,True,[replace(cannon,x=5.)])[0].marker())
        self.assertEqual(self.h.update(3,False,[cannon]),[])
        self.assertIsNone(self.h.update(4,True,[cannon])[0].marker())
        with self.assertRaises(ValueError):
            self.h.update(4,True,[cannon])

    def test_high_confidence_air_can_pass_immediately_but_unknown_stays_unknown(self):
        air = knight(kind=f.AIR,layer="air",name="balloon",card="balloon",confidence=.91)
        badge = knight(kind=None,name=None,card=None,source="badge",confidence=0.)
        self.assertEqual(self.h.update(10,True,[air,badge]),[air,badge])
        self.assertEqual(self.h.update(11,True,[badge]),[badge])

    def test_report_counts_both_removed_mismatches_and_lost_compatible_labels(self):
        self.assertTrue(hasattr(vision_check,"compare_history"))
        rows = [dict(frame="0035.jpg",board=True,units=[
            vars(knight()),vars(knight(name="golem",x=9.))]),
            dict(frame="0036.jpg",board=True,units=[vars(knight(name="golem",x=9.))])]
        stats = vision_check.compare_history(rows)
        self.assertEqual(stats["raw"]["accepted"],3)
        self.assertEqual(stats["raw"]["outside"],1)
        self.assertEqual(stats["raw"]["hits"],1)
        self.assertEqual(stats["filtered"]["accepted"],1)
        self.assertEqual(stats["filtered"]["outside"],0)
        self.assertEqual(stats["filtered"]["hits"],0)
        self.assertEqual(stats["filtered"]["compatible"],1)

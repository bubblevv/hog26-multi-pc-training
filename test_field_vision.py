"""Single-threaded, offline regression checks for visual observations."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

import cv2
import numpy as np

from field_agent import _board
from field_board import _fit
from field_common import FIELD, load
from field_vision import Board, HOG26_UNITS, Vision
from field_units import (AIR, BUILDING, GROUND, BASE_HP, LABELS, MODEL_PATHS,
                         Unit, UnitDetector, confirm, decode)

cv2.setNumThreads(1)


def grid(*detections):
    p = np.zeros((1, 220, 64, 36), np.float32)
    o = np.zeros((1, 2, 64, 36), np.float32)
    for name, team, row, col, score in detections:
        p[0, LABELS.index(name)*2 + team, row, col] = score
    return p, o


class TileTests(unittest.TestCase):
    def test_class_order_and_grid(self):
        self.assertEqual(len(set(LABELS)), 110)
        self.assertEqual(len(BASE_HP), 110)
        p, o = grid(('balloon', 1, 34, 7, .90), ('cannon', 0, 40, 15, .88),
                    ('hog_rider', 1, 32, 28, .87))
        self.assertAlmostEqual(p[0, 5, 34, 7], .90)
        self.assertAlmostEqual(p[0, 26, 40, 15], .88)
        self.assertAlmostEqual(p[0, 91, 32, 28], .87)
        o[0, :, 34, 7] = [.50, .25]
        units = confirm(decode(p,o), [])
        self.assertEqual([u.kind for u in units], [AIR, BUILDING, GROUND])
        self.assertEqual([u.card for u in units], ['balloon', 'cannon', 'hog-rider'])
        self.assertEqual(units[0].marker(), [1, 3.12, 15.25, 1676, 1])
        self.assertTrue(all(u.form == 'unknown' for u in units))
        self.assertEqual(_board([3584]*4, [u.marker() for u in units])[4], 3)

    def test_merge_same_foot_only(self):
        p,o = grid(('minion',1,20,6,.90), ('minion',1,20,7,.85),
                   ('minion',1,20,9,.80), ('hog_rider',1,20,6,.80))
        o[0,1,20,7] = -1.
        result = decode(p,o)
        self.assertCountEqual([u.kind for u in result], [AIR, AIR, GROUND])
        self.assertIsNone(result[0].card)
        self.assertEqual(result[0].name,'minion')

    def test_model_must_not_invent_a_target(self):
        p, o = grid(('bomb',1,30,7,.99), ('giant_snowball',1,28,8,.99),
                    ('knight',0,32,9,.39), ('cannon_cart',1,23,1,.98),
                    ('bat',1,27,13,.62), ('golem',1,21,11,.56),
                    ('golem',0,21,11,.59), ('archer',1,60,2,.40))
        result = confirm(decode(p,o), [])
        self.assertEqual(len(result),5)
        self.assertTrue(all(u.marker() is None and u.layer == 'unknown' for u in result))
        badge = Unit(1, 6., 21., 320, None, None, None, 'unknown', 0., 'badge')
        accepted = [u for u in confirm(decode(p,o), [badge]) if u.kind is not None]
        self.assertEqual([u.name for u in accepted], ['bat'])

    def test_nonfinite_or_incompatible_data(self):
        p, o = grid(('archer',1,5,4,float('inf')), ('cannon',0,25,12,.8))
        o[0,0,25,12] = np.nan
        self.assertFalse(decode(p,o))
        with self.assertRaises(ValueError):
            decode(p[:, :210],o)
        with self.assertRaises(ValueError):
            decode(p,o,0)

    def test_not_all_summons_are_the_same_layer(self):
        p,o = grid(('spirit_empress_mounted',0,10,6,.9),
                   ('spirit_empress',0,11,15,.8))
        units = confirm(decode(p,o), [])
        self.assertEqual([u.card for u in units],['spirit-empress']*2)
        self.assertEqual([u.kind for u in units],[AIR,GROUND])

    def test_roster_only_when_known_and_only_for_that_seat(self):
        p,o = grid(('balloon',0,38,7,.97), ('hog_rider',0,38,24,.95),
                   ('balloon',1,25,30,.91))
        units = confirm(decode(p,o), [], {0: HOG26_UNITS})
        self.assertEqual([u.kind for u in units], [None, GROUND, AIR])
        self.assertEqual(units[0].source, 'outside_roster')

    def test_unavailable_or_wrong_model_no_read(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/'test.onnx'
            self.assertIsNotNone(UnitDetector(path).error)
            path.write_bytes(b'unrecognized')
            d = UnitDetector(path)
            self.assertIsNotNone(d.error)
            self.assertEqual(d.detect(None,None), [])
            v = Vision(Path(folder), detector=d)
            frame = np.zeros((1280,720,3),np.uint8)
            v.board = Board(318,921,352,146.5,498.5,25)
            self.assertFalse(v.markers(frame))
            self.assertIsNone(v.find(frame))
            self.assertFalse(v.last_units)

    def test_optional_local_stats_match(self):
        path = FIELD.parents[1]/'.lib'/'cr_dec'/'game_data.json'
        if not path.is_file():
            self.skipTest('local stats unavailable')
        table = json.loads(path.read_text('utf8'))['units']
        self.assertEqual([table[n]['hitpoints'] or 0 for n in LABELS],list(BASE_HP))


class TowerLayoutTests(unittest.TestCase):
    # Positions of the four bar centres after the crown offset is removed.
    road = [(0, 172, 779), (1, 549, 779), (2, 171, 182), (3, 548, 182)]

    def test_road_bars_are_inset_but_the_grid_is_not_compressed(self):
        b = _fit(self.road, None)
        self.assertIsNotNone(b)
        self.assertEqual((b.enemy_y, b.our_y), (182, 779))
        # Corresponding bridge and terrain landmarks in the TV and road frames.
        self.assertAlmostEqual(b.river, 539, delta=2)
        self.assertAlmostEqual(b.dy, 25.25, delta=.25)
        self.assertAlmostEqual(b.model_river, 526, delta=2)
        self.assertAlmostEqual(b.pixel(3, 15)[1], 577, delta=2)
        self.assertAlmostEqual(b.pixel(14, 27)[1], 274, delta=2)

    def test_road_does_not_lock_on_the_spurious_lower_bar_after_tower_loss(self):
        group = [(1, 548, 840), (2, 171, 184), (3, 549, 184)]
        self.assertIsNone(_fit(group, None))
        # A unit above the destroyed tower also has a horizontal blue bar.
        self.assertIsNone(_fit([(1, 547, 768), *self.road[2:]], None))

    def test_raised_enemy_bars_keep_road_grid_and_tower_scale(self):
        # Another live tower skin raises the HP strip, not the river or bridges.
        raised = [*self.road[:2], (2, 171, 159), (3, 548, 159)]
        b = _fit(raised, None)
        self.assertIsNotNone(b)
        for group in (raised, raised[:3], raised[1:], raised[::2], raised[1::2]):
            with self.subTest(group=group):
                board = _fit(group, b)
                self.assertIsNotNone(board)
                self.assertEqual((board.enemy_y, board.our_y), (159, 779))
                self.assertAlmostEqual(board.span, 377, delta=2)
                self.assertAlmostEqual(board.river, 539, delta=2)
                self.assertAlmostEqual(board.pixel(3, 15)[1], 577, delta=2)
        self.assertIsNone(_fit([(1, 545, 768), *raised[2:]], None))

    @unittest.skipUnless((FIELD/'live_1226/series/game_0002/d001.jpg').is_file(),
                         'requires local raised-bar sample')
    def test_raised_bar_layout_does_not_pick_blue_unit_bar(self):
        v = Vision(detector=object())
        im = load(FIELD/'live_1226/series/game_0002/d001.jpg')
        board = v.find(im)
        self.assertIsNotNone(board)
        self.assertAlmostEqual(board.our_y, 779, delta=2)
        self.assertAlmostEqual(board.river, 539, delta=2)
        self.assertAlmostEqual(board.span, 377, delta=2)

    def test_consecutive_hits_confirm_a_drop_and_never_heal_the_tower(self):
        v = Vision(detector=object())
        v.board = Board(182, 779, 377, 131, 508, 26.78)
        im = np.zeros((1280, 720, 3), np.uint8)
        for width, expected in [(49, 3584), (33, 2251), (11, 1516), (78, 1516), (78, 1516)]:
            im[773:778, 521:600] = (115, 80, 64)
            im[773:778, 521:521+width] = (254, 210, 115)
            self.assertAlmostEqual(v.observe_hp(im)[1], expected, delta=55)

    def test_one_transient_or_covered_bar_cannot_remove_hp(self):
        v = Vision(detector=object())
        v.board = Board(182, 779, 377, 131, 508, 26.78)
        im = np.zeros((1280, 720, 3), np.uint8)
        for color in ((115, 80, 64), (255, 255, 255), (254, 210, 115)):
            im[773:778, 521:600] = color
            self.assertEqual(v.observe_hp(im)[1], 3584)

    @unittest.skipUnless((FIELD/'live_1226/road_1/s0466.jpg').is_file(),
                         'requires local match samples')
    def test_right_tower_loss_in_order_including_white_damage_flash(self):
        v = Vision(detector=object())
        for index in (140, 169, 198, 228, 256, 284, 312, 332, 347, 360, 377, 392, 406,
                      420, 435, 450, 466):
            im = load(FIELD/'live_1226/road_1'/f's{index:04}.jpg')
            b = v.find(im)
            self.assertIsNotNone(b)
            self.assertAlmostEqual(b.our_y, 779, delta=3)
            left, right, red_left, red_right = v.observe_hp(im)
            self.assertEqual((left, red_left, red_right), (3584, 3584, 3584))
            if index == 256:
                self.assertAlmostEqual(right/3584, 4351/4858, delta=.04)
            if index == 312:
                self.assertAlmostEqual(right/3584, 2203/4858, delta=.05)
        self.assertEqual(right, 0)

    def test_remaining_column_preserves_scale_after_tower_loss(self):
        b = _fit(self.road, None)
        self.assertIsNotNone(b)
        for remaining in (self.road[::2], self.road[1::2], self.road[2:], self.road[:2]):
            with self.subTest(remaining=remaining):
                partial = _fit(remaining, b)
                self.assertIsNotNone(partial)
                self.assertAlmostEqual(partial.span, 377, delta=2)
                self.assertAlmostEqual(partial.river, 539, delta=2)

    def test_tv_projection_is_unchanged(self):
        b = _fit([(0, 184, 921), (1, 536, 921), (2, 184, 318), (3, 536, 318)], None)
        self.assertIsNotNone(b)
        self.assertEqual(b.pixel(14, 15), (536, 709))
        self.assertAlmostEqual(b.dy, 23.55, delta=.01)

    @unittest.skipUnless((FIELD/'live_1226/road_1/s0256.jpg').is_file(),
                         'requires local match samples')
    def test_first_hand_and_correct_damage_lane_before_loss(self):
        v = Vision(detector=object())
        folder = FIELD/'live_1226/road_1'
        opening = load(folder/'s0140.jpg')
        self.assertIsNotNone(v.find(opening))
        self.assertEqual([c.id for c in v.cards.locate(opening)], [7, 40, 25, 33])
        self.assertEqual(v.observe_hp(opening), [3584]*4)
        damaged = load(folder/'s0256.jpg')
        for _ in range(2):
            self.assertIsNotNone(v.find(damaged))
            left, right, red_left, red_right = v.observe_hp(damaged)
        self.assertEqual((left, red_left, red_right), (3584, 3584, 3584))
        self.assertAlmostEqual(right/3584, 3217/4858, delta=.04)
        b = v.find(load(folder/'s0332.jpg'))
        self.assertIsNotNone(b)
        self.assertAlmostEqual(b.our_y, 781, delta=2)


@unittest.skipUnless((FIELD/'tv1'/'0055.jpg').is_file(), 'requires local TV replay')
class ReplayTests(unittest.TestCase):
    def test_badges_without_model_remain_unknown(self):
        d = Mock()
        d.detect.return_value = []
        v = Vision(detector=d)
        im = load(FIELD/'tv1'/'0055.jpg')
        self.assertIsNotNone(v.find(im))
        self.assertFalse(v.markers(im))
        self.assertGreater(len(v.last_units),0)
        self.assertTrue(all(u.kind is None and u.confidence == 0 for u in v.last_units))
        self.assertIsNone(v.find(np.zeros_like(im)))
        self.assertFalse(v.markers(im))
        self.assertEqual(d.detect.call_count,1)

    @unittest.skipUnless(any(p.is_file() for p in MODEL_PATHS), 'requires optional ONNX')
    def test_board_replay_real_cpu(self):
        try:
            import onnxruntime
        except ImportError:
            self.skipTest('requires onnxruntime')
        v = Vision()
        self.assertIsNone(v.detector.error)
        for n, expected in ((40, {(1,'golem',GROUND)}),
                            (55, {(0,'tesla',BUILDING)}),
                            (300, {(0,'knight',GROUND),(0,'x_bow',BUILDING)})):
            im = load(FIELD/'tv1'/f'{n:04d}.jpg')
            self.assertIsNotNone(v.find(im))
            markers = v.markers(im)
            self.assertEqual(_board(v.observe_hp(im), markers)[4],len(markers))
            self.assertTrue(expected <= {(u.team,u.name,u.kind) for u in v.last_units})
            self.assertFalse(any(u.kind == AIR for u in v.last_units))


if __name__ == '__main__':
    unittest.main()

"""Offline checks for hand recognition. No emulator or device required."""
import unittest

import cv2
import numpy as np

from field_common import FIELD, gray, load
from field_hand import Card, Cards, Mana, elixir_pixels


def blank():
    return np.zeros((1280, 720, 3), np.uint8)


class ManaTests(unittest.TestCase):
    def test_bar_with_separators_and_gem(self):
        im = blank()
        im[1236:1258, 70:382] = (226, 35, 242)
        for x in (132, 195, 257, 320):
            im[1236:1258, x:x+5] = 0
        cv2.circle(im, (212, 1210), 15, (216, 23, 240), -1)
        self.assertEqual(Mana(replay=True).read(im, []), (5, (70, 382, 1236, 22)))

    def test_ready_card_takes_priority_over_gray_or_missing_bar(self):
        im = blank()
        mana = Mana()
        gray_card = Card(24, 310, 1140, 126, .97, 0)
        hog = Card(15, 170, 1140, 126, .94, 47)
        self.assertEqual(mana.read(im, [hog, gray_card]), (4, None))
        im[1230:1254, 163:215] = (250, 31, 255)
        self.assertEqual(mana.read(im, [hog])[0], 4)
        self.assertIsNone(mana.start)
        im[1230:1254, 163:701] = (250, 31, 255)
        self.assertEqual(mana.read(im, [hog])[0], 10)
        self.assertLess(mana.read(im, [gray_card])[0], 1)
        self.assertEqual(mana.read(im, [gray_card, hog])[0], 4)

    def test_gems_alone_are_not_elixir(self):
        im = blank()
        for x in (140, 260, 380, 500):
            cv2.circle(im, (x, 1212), 19, (232, 30, 245), -1)
        self.assertIsNone(elixir_pixels(im))


@unittest.skipUnless((FIELD / 'deckconfirm.png').exists(), 'requires local deck artwork')
class HandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = Cards()

    def test_synthetic_live_hands(self):
        ref = load(FIELD / 'deckconfirm.png')
        slots = (97, 271, 444, 618)
        variants = [
            [(cid, ref[y-89:y+90, x-72:x+73]) for cid, x in zip(ids, slots)]
            for y, ids in ((422, (25, 40, 24, 6)), (704, (7, 15, 72, 33)))]
        variants.append([(cid, load(FIELD / (name+'.png'))[371:581, 49:219])
                         for cid, name in ((24, 'skelbase'), (25, 'cannonbase'), (40, 'icebase'))]
                        + [variants[1][2]])
        for row in variants:
            for width in (110, 127, 139, 155):
                for phase in range(4):
                    with self.subTest(ids=[cid for cid, _ in row], width=width, phase=phase):
                        a = blank()
                        expected = []
                        for j, (cid, art) in enumerate(row):
                            x = 165+151*j
                            y = 1157 - 42*((j+phase) % 2)
                            h = round(width*1.235)
                            tile = cv2.resize(art, (width, h), interpolation=cv2.INTER_AREA)
                            ready = (j+phase) % 4 < 2
                            if not ready:
                                tile = cv2.cvtColor(gray(tile), cv2.COLOR_GRAY2BGR)
                            cv2.circle(tile, (width//2, h-7), width//7, (225, 19, 240), -1)
                            x0, y0 = x-width//2, y-h//2
                            a[y0:y0+h, x0:x0+width] = tile
                            expected.append((cid, x, y, ready))
                        encoded = cv2.imencode('.jpg', a, [cv2.IMWRITE_JPEG_QUALITY, 73])[1]
                        cards = self.cards.locate(cv2.imdecode(encoded, cv2.IMREAD_COLOR))
                        self.assertEqual(len(cards), 4)
                        for card, (cid, x, y, ready) in zip(cards, expected):
                            self.assertEqual((card.id, card.ready), (cid, ready))
                            self.assertLessEqual(abs(card.x-x), 4)
                            self.assertLessEqual(abs(card.y-y), 4)
                            self.assertLessEqual(abs(card.width-width), 6)

    @unittest.skipUnless((FIELD / 'tv1' / '0055.jpg').exists(), 'requires local replay')
    def test_actual_replay_includes_gray_raised_and_unrelated_cards(self):
        mana = Mana(replay=True)
        for frame, expected, elixir in (
            (35, [], 9),
            (55, [(33, 142, 1165, False), (72, 235, 1165, True), (24, 425, 1165, True)], 1),
            (65, [(33, 142, 1144, True), (24, 425, 1165, True)], 2),
            (153, [(24, 235, 1144, True)], 2),
            (376, [(33, 142, 1165, True), (72, 235, 1165, True)], 7),
        ):
            with self.subTest(frame=frame):
                a = load(FIELD / 'tv1' / f'{frame:04}.jpg')
                cards = self.cards.locate(a, replay=True)
                self.assertEqual(len(cards), len(expected))
                for card, (cid, x, y, ready) in zip(cards, expected):
                    self.assertEqual((card.id, card.ready), (cid, ready))
                    self.assertLessEqual(abs(card.x-x), 3)
                    self.assertLessEqual(abs(card.y-y), 3)
                self.assertAlmostEqual(mana.read(a, cards)[0], elixir, delta=.06)

    def test_non_battle_screens(self):
        for name in ('deckconfirm', 'collection', 'menu', 'homebefore', 'tv', 'cannonbase'):
            with self.subTest(name=name):
                a = load(FIELD / (name+'.png'))
                self.assertFalse(self.cards.locate(a))
                self.assertIsNone(elixir_pixels(a))


if __name__ == '__main__':
    unittest.main()

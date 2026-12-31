"""Read the 2.6 hand and elixir from an offline 720 x 1280 BGR frame."""
from dataclasses import dataclass

import cv2
import numpy as np

from arena import COST, IDS
from field_common import FIELD, gray, load, multi_hits

COSTS = dict(zip(IDS, COST))


@dataclass(frozen=True)
class Card:
    id: int
    x: int
    y: int
    width: int
    match: float
    color: float

    @property
    def ready(self):
        return self.color > 13 and self.match >= .76


def _interior(image, width):
    """Keep the illustration, excluding the price, frame and level banner."""
    h = round(1.235 * width)
    a = cv2.resize(image, (width, h), interpolation=cv2.INTER_AREA)
    x, y = round(.14 * width), round(.19 * h)
    return a[y:round(.755 * h), x:width-x], width/2-x, h/2-y


class Cards:
    def __init__(self, root=FIELD):
        ref = load(root / 'deckconfirm.png')
        images = []
        for j, cid in enumerate((25, 40, 24, 6, 7, 15, 72, 33)):
            x, y = (97, 271, 444, 618)[j % 4], (422, 704)[j // 4]
            images.append((cid, ref[y-89:y+90, x-72:x+73]))
        # Evolved and ordinary artwork can alternate within the same game.
        for cid, name in ((25, 'cannonbase'), (24, 'skelbase'), (40, 'icebase')):
            images.append((cid, load(root / (name+'.png'))[371:581, 49:219]))
        self.ids = [cid for cid, _ in images]
        self.patterns = {}
        for i, (_, im) in enumerate(images):
            for w in (*range(22, 25), *range(26, 41, 2), *range(42, 84)):
                pat, dx, dy = _interior(im, w)
                self.patterns[i, w] = gray(pat), dx, dy, pat

    @staticmethod
    def _in_tray(x, y, replay):
        if replay:
            return (1126 <= y <= 1178 and
                    any(abs(x-c) <= 9 for c in (142, 235, 330, 425)))
        return 115 <= x <= 670 and 1030 <= y <= 1190

    def _refine(self, image, mono, i, width, cx, cy):
        # Check nearby scales and translations at twice the search resolution.
        # A high score on a tiny thumbnail alone is common on UI gradients.
        best = None
        for w in range(width-2, width+3):
            pat, dx, dy, rgb = self.patterns[i, w]
            h, b = pat.shape
            x = round(cx/2-dx)
            y = round((cy-980)/2-dy)
            x0, y0 = max(0, x-3), max(0, y-3)
            patch = mono[y0:y+h+3, x0:x+b+3]
            if patch.shape[0] < h or patch.shape[1] < b:
                continue
            for score, px, py in multi_hits(patch, pat, .67, 1):
                if best is None or score > best[0]:
                    best = score, px+x0, py+y0, w, dx, dy, rgb
        if best is None:
            return
        score, x, y, w, dx, dy, rgb = best
        h, b = rgb.shape[:2]
        crop = image[y:y+h, x:x+b]
        # A colored price gem or flash on a disabled card must not enable it.
        center = crop[h//8:-h//8, b//8:-b//8]
        color = float(np.ptp(center, axis=2).mean())
        if color > 13:
            if score < .76 or cv2.matchTemplate(crop, rgb, cv2.TM_CCOEFF_NORMED)[0, 0] < .70:
                return
        return Card(self.ids[i], round(2*(x+dx)), 980+round(2*(y+dy)),
                    2*w, round(score, 3), round(color, 1))

    def locate(self, im, *, replay=False):
        tray = cv2.resize(im[980:1260], (360, 140), interpolation=cv2.INTER_AREA)
        mono = gray(tray)
        small = cv2.resize(mono, (180, 70), interpolation=cv2.INTER_AREA)
        widths = (22, 23, 24) if replay else range(26, 41, 2)
        candidates = []
        for i in range(len(self.ids)):
            for w in widths:
                pat, dx, dy, _ = self.patterns[i, w]
                for score, x, y in multi_hits(small, pat, .625, 3):
                    cx, cy = round(4*(x+dx)), 980+round(4*(y+dy))
                    if self._in_tray(cx, cy, replay):
                        candidates.append((score, i, 2*w, cx, cy))
        hits = []
        for _, i, w, x, y in sorted(candidates, reverse=True):
            if any(c.id == self.ids[i] and abs(c.x-x) < 12 and c.match > .90 for c in hits):
                continue
            card = self._refine(tray, mono, i, w, x, y)
            if card and self._in_tray(card.x, card.y, replay):
                hits.append(card)
        hand = []
        for card in sorted(hits, key=lambda c: c.match, reverse=True):
            if any(c.id == card.id or abs(c.x-card.x) < .72*max(c.width, card.width)
                   for c in hand):
                continue
            hand.append(card)
            if len(hand) == 4:
                break
        return sorted(hand, key=lambda c: c.x)


def elixir_pixels(im):
    """Find the longest pink band below the cards. The right edge is exclusive."""
    b, g, r = cv2.split(im[1185:])
    mask = ((r > 156) & (b > 156) & (g < 166) & (cv2.absdiff(r, b) < 54)
            & (cv2.subtract(r, g) > 65)).astype(np.uint8)
    # Bridge narrow dividers but exclude isolated gems and price icons.
    lines = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((1, 9), np.uint8))
    lines = cv2.morphologyEx(lines, cv2.MORPH_OPEN, np.ones((5, 19), np.uint8))
    stats = cv2.connectedComponentsWithStats(lines)[2][1:]
    options = [(int(w), int(x), int(y)+1185, int(h)) for x, y, w, h, n in stats
               if 5 <= h <= 60 and w >= max(26, 1.5*h) and x < 300 and y+h > 32]
    if options:
        w, x, y, h = max(options)
        return x, x+w, y, h


class Mana:
    def __init__(self, replay=False):
        self.start = 70 if replay else None
        self.end = 694 if replay else 686

    def read(self, im, cards):
        band = elixir_pixels(im)
        # A visible, playable card is stronger evidence than a cropped bar
        # or a gray card still transitioning after a play.
        low = max((COSTS[c.id] for c in cards if c.ready), default=0)
        high = min((COSTS[c.id] for c in cards if c.color < 6 and c.match > .72),
                   default=11)
        val = low
        if band:
            x, end, y, h = band
            if self.start is None and end-x > 92:
                # The badge merges with the filled bar by about half its height.
                self.start = min(260, x + h//2)
            left = self.start if self.start is not None else x + h//2
            self.end = max(self.end, end)
            val = 10*(end-left)/max(1, self.end-left)
        return round(max(low, min(10, high-.04, val)), 2), band

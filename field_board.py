"""Locate the arena and read its visible tower bars and unit badges."""
from dataclasses import dataclass
from itertools import combinations

import cv2
import numpy as np

from field_common import FIELD, gray, load, multi_hits
from field_units import AIR, UnitDetector, Unit, confirm


# Vertical separation of the two HP rows at a 352 px horizontal tower span.
# On a 720 x 1280 frame the upper row is near 182 in play and 318 on TV.
_TV_GAP = 604
_PLAY_GAP = 558
_RAISED_GAP = 579


def _bar_gap(enemy_y):
    # In the second live layout only the enemy HP strip moves up, by
    # about 22 px at a 377 px span. Its observed row still drives HP OCR.
    if enemy_y < 170:
        return _RAISED_GAP
    return _PLAY_GAP if enemy_y < 250 else _TV_GAP


@dataclass(frozen=True)
class Board:
    enemy_y: int
    our_y: int
    span: float
    left: float
    right: float
    badge: float

    @property
    def _height(self):
        # Both live HP rows move inward. The arena, including its tile
        # spacing, scales with the horizontal tower span instead.
        if _bar_gap(self.enemy_y) != _TV_GAP:
            return self.span * _TV_GAP / 352
        return self.our_y - self.enemy_y

    def _project_y(self, fraction):
        enemy = self.enemy_y
        if _bar_gap(enemy) == _RAISED_GAP:
            enemy = self.our_y - _PLAY_GAP * self.span / 352
        top = (enemy + self.our_y - self._height) / 2
        return top + fraction * self._height

    @property
    def river(self):
        return self._project_y(.590)

    @property
    def model_river(self):
        return self._project_y(.571)

    @property
    def dy(self):
        return self._height / 25.6

    @property
    def center(self):
        # The crown sits to the left of the actual tower.
        return (self.left + self.right) / 2 + 37.5 * self.badge / 25

    def pixel(self, x, y):
        return (round(self.center + (x - 8.5) * self.span / 11),
                round(self.river + (16.5 - y) * self.dy))

    def grid(self, x, y):
        return (round(min(17, max(0, 8.5 + (x - self.center) * 11 / self.span)), 2),
                round(min(33, max(0, 16.5 + (self.river - y) / self.dy)), 2))


def _bar_pixels(image, enemy):
    """Include the dark empty part. Its hue differs from the outer border."""
    b, g, r = cv2.split(image)
    if enemy:
        fill = (r > 163) & (g < 95) & (b < 141) & (cv2.subtract(r, b) > 76)
        empty = (r > 68) & (r < 149) & (g < 70) & (b < 93) & (cv2.subtract(r, b) > 13)
    else:
        fill = (b > 195) & (g > 145) & (r < 166) & (cv2.subtract(b, r) > 78)
        empty = (b > 84) & (b < 148) & (g > 50) & (g < 103) & (r < 91) & (cv2.subtract(b, r) > 29)
    return fill, empty


def _bars(im, enemy):
    # Search the unlettered strip above the blue HP text and below the red.
    top, bottom = (65, 402) if enemy else (710, 1030)
    full, empty = _bar_pixels(im[top:bottom], enemy)
    mask = (full | empty).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((1, 4), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((2, 48), np.uint8),
                            anchor=(23, 0))
    for box in cv2.connectedComponentsWithStats(mask)[2][1:]:
        x, y, w, h, count = map(int, box)
        if 52 <= w <= 112 and 2 <= h <= 17 and count > .60 * w * h:
            cx = x + w / 2 + .5
            k = abs(cx - 360) / (164 if cx < 360 else 188)
            if .74 < k < 1.37 and abs(w - 74 * k) < 15:
                # A darkened intro screen can retain the entire rectangle.
                # Demand a lit bar or crown to reject such overlays.
                if full[y:y+h+2, x:x+w].sum() < 10:
                    bx = round(cx - 49.5*k)
                    crown = im[top+y-12:top+y+13, bx-12:bx+12]
                    if cv2.countNonZero(cv2.inRange(crown, (0, 145, 171), (112, 255, 255))) < 65:
                        continue
                cy = top + y + h / 2 + .5 + (-4 if enemy else 4) * k
                yield (2 if enemy else 0) + int(cx > 360), cx - 12*k, cy


def _fit(anchors, previous, *, gap_for=_bar_gap):
    """Fit a tower rectangle from current observations, even after tower loss."""
    left = [x for i, x, y in anchors if i % 2 == 0]
    right = [x for i, x, y in anchors if i % 2]
    our = [y for i, x, y in anchors if i < 2]
    enemy = [y for i, x, y in anchors if i >= 2]
    if any(row and max(row) - min(row) > 8 for row in (left, right, our, enemy)):
        return
    if left and right:
        span = sum(right) / len(right) - sum(left) / len(left)
        k = span / 352
    elif our and enemy:
        k = (our[0] - enemy[0]) / gap_for(enemy[0])
    else:
        return
    if not .78 <= k <= 1.32:
        return
    center = sum(x + (176 if i % 2 == 0 else -176) * k for i, x, _ in anchors) / len(anchors)
    if abs(center - 360) > 14:
        return
    if our and enemy:
        r, b = round(sum(enemy) / len(enemy)), round(sum(our) / len(our))
        gap = gap_for(r)
        # Two remaining towers alone cannot establish a different HP layout.
        # Compare the observed spacing at the current scale, in either lane.
        if previous is not None and len(anchors) == 2 and left and right:
            expected = (previous.our_y - previous.enemy_y) * (k * 352 / previous.span)
            if abs(b - r - expected) > 10:
                return
        # In the play layout a unit bar can cross just above a fallen tower.
        if abs(b - r - k * gap) > (23 if gap == _TV_GAP else 8):
            return
    elif previous:
        # Both Princess towers on the same side have gone. The new span
        # and surviving row still track camera scale and vertical movement.
        delta = round((previous.our_y - previous.enemy_y) * k * 352 / previous.span)
        r = round(sum(enemy) / len(enemy)) if enemy else round(sum(our) / len(our)) - delta
        b = r + delta
    else:
        return
    if 60 <= r <= 400 and 710 <= b <= 1030:
        return Board(r, b, 352 * k, center - 213.5 * k, center + 138.5 * k, 25 * k)


class Vision:
    gap_for = staticmethod(_bar_gap)

    def __init__(self, root=FIELD, *, detector=None, rosters=None):
        self.detector = detector if detector is not None else UnitDetector()
        self.rosters = rosters
        self.last_units = []
        self.levels = []
        # The neural detector and tower fit also work without local artwork.
        if all((root / 'tv1' / f).is_file() for f in ('0035.png', '0055.png')):
            ref = load(root / 'tv1' / '0035.png')
            units = load(root / 'tv1' / '0055.png')
            badges = (ref[349:367, 401:419], units[481:499, 470:488],
                      units[662:680, 389:407], units[662:680, 501:519])
            self.levels = [cv2.resize(gray(badge), (n, n), interpolation=cv2.INTER_AREA)
                           for badge in badges for n in (9, 10, 8)]
        self.board = None
        self.hp = [3584] * 4
        self.missing = [0] * 4
        self.pending = [None] * 4

    def find(self, im):
        self.last_units = []
        previous, self.board = self.board, None
        anchors = list(_bars(im, False)) + list(_bars(im, True))
        for n in range(4, 1 if previous else 2, -1):
            for group in combinations(anchors, n):
                if len({i for i, _, _ in group}) != n:
                    continue
                board = _fit(group, previous, gap_for=self.gap_for)
                if board is not None:
                    self.board = board
                    return board
        self.pending = [None] * 4
        return None

    def observe_hp(self, im):
        board = self.board
        if board is None:
            return self.hp.copy()
        k = board.badge / 25
        playing = _bar_gap(board.enemy_y) != _TV_GAP
        for j in range(4):
            x = (board.left, board.right)[j % 2]
            y = board.our_y if j < 2 else board.enemy_y
            start, end = round(x + 12.5 * k), round(x + 85.5 * k)
            # Avoid the digits crossing the opposite half of each HP bar.
            a, b = (-6, -1) if j < 2 else (1, 6)
            crop = im[y+round(a*k):y+round(b*k), start:end]
            fill, empty = _bar_pixels(crop, j >= 2)
            if playing and empty[:, -8:].mean() > .50:
                # During a hit, the filled prefix can flash white. Require a
                # dark tail and a contiguous prefix so digits cannot fill it.
                bright = np.all(crop > 225, axis=2)
                prefix = bright.mean(axis=0) >= .5
                # Rounded corners can obscure the first two columns.
                prefix[2:] = np.logical_and.accumulate(prefix[2:])
                fill |= bright & prefix
            valid = (fill | empty).sum(axis=0) >= len(crop) * .48
            if valid.mean() < .80:
                self.pending[j] = None
                self.missing[j] += 1
                if self.missing[j] > 8 and self.hp[j] < 2000:
                    self.hp[j] = 0
                continue
            self.missing[j] = 0
            # Estimate one filled prefix followed by one empty suffix.
            evidence = fill.sum(axis=0) - empty.sum(axis=0)
            edge = int(np.argmax(np.r_[0, np.cumsum(evidence)]))
            fraction = edge / len(evidence)
            value = 3584 if fraction > .97 else max(1, round(3584 * fraction))
            old = self.pending[j]
            # On consecutive live hits the readings can be far apart. Only
            # apply the smaller amount of damage confirmed by both frames.
            if old is not None and value < self.hp[j] - 55:
                confirmed = old < self.hp[j] - 55 if playing else abs(old - value) < 110
                if confirmed:
                    self.hp[j] = min(self.hp[j], max(old, value))
            self.pending[j] = value
        return self.hp.copy()

    def _badges(self, im):
        board = self.board
        if board is None or not self.levels:
            return []
        k = board.badge / 25
        top = max(100, round(board.river - 9 * board.dy))
        bot = min(1000, round(board.river + 10.8 * board.dy))
        scale = 1 / (2 * k)
        region = cv2.resize(gray(im[top:bot, 28:692]), None, fx=scale, fy=scale,
                            interpolation=cv2.INTER_AREA)
        hits = []
        for pat in self.levels:
            for score, x, y in multi_hits(region, pat, .65, 23):
                hits.append((score, round(28 + (x + len(pat)/2) / scale),
                             round(top + (y + len(pat)/2) / scale)))
        keep, bodies = [], []
        for score, x, y in sorted(hits, reverse=True):
            if any(abs(x-a) < 13*k and abs(y-b) < 13*k for a, b in keep):
                continue
            if abs(y-board.our_y) < 18*k and any(-16*k < x-a < 87*k for a in (board.left, board.right)):
                continue
            # Gold and white level digits occur on both teams. Require
            # corroboration from the surrounding red or blue badge.
            d = round(9 * k)
            b, g, r = cv2.split(im[y-d:y+d, x-d:x+d])
            red = (cv2.subtract(r, b) > 47) & (cv2.subtract(r, g) > 54) & (g < 126)
            blue = (cv2.subtract(b, r) > 56) & (cv2.subtract(b, g) > 27)
            digits = ((g > 138) & (r > 190) & (b < 160)) | ((g > 193) & (r > 180) & (b > 184))
            if max(red.mean(), blue.mean()) < .17 or not .16 < digits.mean() < .56:
                continue
            enemy = int(red.sum() > blue.sum())
            keep.append((x, y))
            d = round(4 * k)
            crop = im[y-d:y+d+1, x+round(9*k):x+round(75*k)]
            filled, empty = _bar_pixels(crop, enemy)
            cols = ((filled | empty).sum(axis=0) >= d).astype(np.uint8)
            # Stop at the first gap so a neighboring unit cannot extend this bar.
            cols = cv2.morphologyEx(cols[None, :], cv2.MORPH_CLOSE, np.ones((1, 4), np.uint8))[0]
            length = int(np.cumprod(cols).sum()) / k
            if length < 10:
                length = 0
            px = x + (.5 * length + 5) * k if length else x
            target = board.grid(px, y + (58 if length >= 42 else 49) * k)
            hp = 1450 if length >= 46 else 630 if length >= 26 else 320 if length else 800
            bodies.append(Unit(enemy, *target, hp, None, None, None, "unknown", 0., "badge"))
        return bodies

    def units(self, im):
        if self.board is None:
            self.last_units = []
            return []
        badges = self._badges(im)
        candidates = self.detector.detect(im, self.board)
        known = confirm(candidates, badges, self.rosters)
        # A badge establishes side and approximate position only. Its template
        # score says nothing about the class, so leave class confidence zero.
        extra = [b for b in badges
                 if not any(a.team == b.team and abs(a.x-b.x) < 1.2 and
                            abs(a.y-b.y) < (3.5 if a.kind == AIR else 2.1)
                            for a in candidates)]
        self.last_units = known + extra
        return self.last_units

    def markers(self, im):
        return [u.marker() for u in self.units(im) if u.kind is not None]

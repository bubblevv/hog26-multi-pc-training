"""Shared, read-only helpers for MuMu screen observations."""
import cv2
import numpy as np
from arena import ROOT

FIELD = ROOT / "output" / "field"
cv2.setNumThreads(2)


def gray(a):
    return cv2.cvtColor(a, cv2.COLOR_BGR2GRAY)


def load(path):
    img = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None or img.shape != (1280, 720, 3):
        raise ValueError(f"expected 720 x 1280: {path}")
    return img


def multi_hits(src, template, threshold, n=4):
    heat = cv2.matchTemplate(src, template, cv2.TM_CCOEFF_NORMED)
    for _ in range(n):
        _, val, _, (x, y) = cv2.minMaxLoc(heat)
        if val < threshold:
            return
        yield val, x, y
        h, w = template.shape[:2]
        heat[max(0,y-h//2):y+h//2+1, max(0,x-w//2):x+w//2+1] = -1

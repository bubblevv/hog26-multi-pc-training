"""Static SC5 frame composition, restricted to the selected local artwork."""
from dataclasses import dataclass
from functools import lru_cache
from struct import unpack_from
import cv2
import numpy as np
from PIL import Image

from sc5 import Table, atlas, blocks

NONE = 65535


def transform(x=0., y=0., scale=1.):
    return np.array([[scale, 0, x], [0, scale, y], [0, 0, 1]], float)


def _transform_bank(table):
    offset, count = table.vec(0)
    values = np.frombuffer(table.d, '<f4', count * 6, offset).reshape(count, 3, 2)
    matrices = np.zeros((count, 3, 3), float)
    matrices[:, :2] = values.transpose(0, 2, 1)
    matrices[:, 2, 2] = 1
    offset, count = table.vec(1)
    colors = [unpack_from('<7B', table.d, offset + i * 7) for i in range(count)]
    return matrices, colors


@dataclass
class Patch:
    source: str
    shape: int
    tile: int
    atlas: str
    xy: np.ndarray
    uv: np.ndarray
    color: tuple
    trail: tuple
    additive: bool = False


class Scene:
    approximate = False

    def __init__(self, name):
        self.name = name
        head, (bank, exp, _, shapes, clips, _, textures) = blocks(name)
        self.strings = bank.strings(0)
        self.exports = {self.strings[i]: obj for obj, i in zip(exp.data(0, 'H'), exp.data(1, 'I'), strict=True)}
        self.frames = bank.data(4, 'H')
        self.vertices = np.frombuffer(bank.d, [('xy', '<2f'), ('uv', '<2H')],
                                      bank.vec(5)[1] // 12, bank.vec(5)[0])
        # A UI clip and its children may refer to different transform banks.
        self.banks = [_transform_bank(table) for table in bank.tables(6)]
        self.shapes = {s.get(0, 'H'): s for s in shapes.tables(0)}
        self.clips = {c.get(0, 'H'): c for c in clips.tables(0)}
        self.sheets = {}
        for k, tx in enumerate(textures.tables(0)):
            info = Table(tx.d, tx.addr(1))
            p = info.addr(5)
            tex = info.d[p+4:p+4+unpack_from('<I', info.d, p)[0]].decode()
            self.sheets[k] = (tex.removesuffix('.sctx'), info.get(2, 'H'), info.get(3, 'H'))
        assert [head.get(k) for k in (2, 3, 4)] == [len(self.shapes), len(self.clips), len(self.sheets)]

    def patches(self, export, frame=0, matrix=None, replace=None):
        key = self.exports[export]
        return list(self._walk(key, frame, transform() if matrix is None else matrix,
                               (), (), replace or {}))

    def _walk(self, key, frame, mat, colors, trail, replace, additive=False):
        if key in self.shapes:
            s = self.shapes[key]
            p, count = s.vec(1)
            for i in range(count):
                mode, sheet, n, start = unpack_from('<4I', s.d, p + 16*i)
                assert mode == 0 and n >= 3
                tex, w, h = self.sheets[sheet]
                verts = self.vertices[start:start+n]
                assert len(verts) == n
                xy = verts['xy'] @ mat[:2, :2].T + mat[:2, 2]
                uv = verts['uv'] * np.array([w, h], float) / 65535
                yield Patch(self.name, key, i, tex, xy, uv, colors, trail, additive)
            return
        if self.approximate and key not in self.clips:
            # Optional attachment slots and pivots have no renderable geometry.
            return
        clip = self.clips[key]
        matrices, tints = self.banks[clip.get(10, 'B')]
        p, n = clip.vec(8)
        frame %= n
        pos = clip.get(9) + 3 * sum(unpack_from('<I', clip.d, p + i*8)[0] for i in range(frame))
        count, label = unpack_from('<II', clip.d, p + frame*8)
        children, names, blends = clip.data(5, 'H'), clip.data(6, 'I'), clip.data(7, 'B')
        for j in range(count):
            slot, mx, cx = self.frames[pos+3*j:pos+3*j+3]
            allowed = (0, 3, 4, 8) if self.approximate else (0, 8)
            assert not blends or blends[slot] in allowed, (key, slot, blends[slot])
            glow = additive or bool(blends and blends[slot] == 8)
            local = mat if mx == NONE else mat @ matrices[mx]
            tint = colors if cx == NONE else (tints[cx],) + colors
            if any(c[3] == 0 for c in tint):
                continue
            name = self.strings[names[slot]] if names else ''
            path = trail + ((key, frame, slot, name),)
            if name in replace:
                scene, export = replace[name]
                yield from scene._walk(scene.exports[export], frame, local, tint, path, {}, glow)
            else:
                yield from self._walk(children[slot], frame, local, tint, path, replace, glow)


@lru_cache(maxsize=10)
def pixels(stem):
    return np.asarray(atlas(stem))


def bounds(patches):
    xy = np.concatenate([p.xy for p in patches])
    return np.r_[xy.min(0), xy.max(0)]


def paint(canvas, patch, origin, scale):
    # All packed strips use alternating left/right vertices. Interpolate each
    # triangle separately to retain rotated, trimmed and non-affine regions.
    xy = (patch.xy - origin) * scale
    uv = patch.uv
    lo = np.maximum(0, np.floor(xy.min(0)).astype(int))
    hi = np.minimum(canvas.size, np.ceil(xy.max(0)).astype(int))
    w, h = hi - lo
    if w <= 0 or h <= 0:
        return
    xy -= lo + .5
    coords = np.full((h, w, 2), -10., np.float32)
    for k in range(len(xy)-2):
        points = xy[k:k+3]
        tri = np.c_[points, np.ones(3)]
        if abs(np.linalg.det(tri)) < .000001:
            continue
        left, top = np.maximum(0, np.floor(points.min(0)).astype(int))
        right, bottom = np.minimum((w, h), np.ceil(points.max(0)).astype(int)+1)
        if right <= left or bottom <= top:
            continue
        x, y = np.arange(left, right, dtype=np.float32), np.arange(top, bottom, dtype=np.float32)[:, None]
        inv = np.linalg.inv(tri).astype(np.float32)
        inside = np.ones((bottom-top, right-left), bool)
        for a, b, c in inv.T:
            inside &= a*x + b*y + c >= -1e-5
        out = coords[top:bottom, left:right]
        for channel, (a, b, c) in enumerate((inv @ uv[k:k+3]).T):
            v = a*x + b*y + c
            out[:, :, channel][inside] = v[inside] - .5

    # SC sheets store premultiplied BGRA (converted to RGBA on read).
    # Interpolate first, then return straight alpha for PNG and Pillow.
    tex = pixels(patch.atlas)
    mask = coords[:, :, 0] < -1
    for k in range(2):
        lo_uv, hi_uv = uv[:, k].min(), uv[:, k].max()
        if hi_uv - lo_uv >= 1:
            np.clip(coords[:, :, k], lo_uv, hi_uv-1, out=coords[:, :, k])
    rgba = cv2.remap(tex, coords, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    rgba[mask] = 0
    a = rgba[:, :, 3:].astype(np.float32)
    rgb = rgba[:, :, :3] * (255 / np.maximum(1., a))
    for r, g, b, alpha, dr, dg, db in patch.color:
        rgb = rgb * (np.array([r, g, b]) / 255) + [dr, dg, db]
        a *= alpha / 255
    rgba[:, :, :3] = np.clip(rgb + .5, 0, 255).astype('uint8')
    rgba[:, :, 3:] = (a + .5).astype('uint8')
    rgba[rgba[:, :, 3] == 0] = 0
    if patch.additive:
        # Approximate SC's glow on a transparent layer without baking in a backdrop.
        previous = np.asarray(canvas.crop((*lo, *hi)), dtype=np.float32)
        pa = previous[:, :, 3:] / 255
        alpha = np.maximum(pa, a / 255)
        mixed = previous[:, :, :3] * pa + rgba[:, :, :3] * (a / 255)
        rgba[:, :, :3] = np.clip(mixed / np.maximum(1e-6, alpha), 0, 255).astype('uint8')
        rgba[:, :, 3:] = (alpha * 255 + .5).astype('uint8')
        canvas.paste(Image.fromarray(rgba), tuple(lo.tolist()))
    else:
        canvas.alpha_composite(Image.fromarray(rgba), tuple(lo.tolist()))


def render(patches, scale=2., rect=None, padding=2):
    if rect is None:
        box = bounds(patches)
        rect = np.r_[np.floor(box[:2]*scale)-padding, np.ceil(box[2:]*scale)+padding] / scale
    origin = np.array(rect[:2], float)
    size = np.round((np.array(rect[2:]) - origin) * scale).astype(int)
    canvas = Image.new('RGBA', tuple(size.tolist()))
    for p in patches:
        paint(canvas, p, origin, scale)
    return canvas, (-origin * scale).tolist()

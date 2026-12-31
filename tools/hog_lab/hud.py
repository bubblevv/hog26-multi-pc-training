"""Bake the local battle UI layers and numeric glyphs into one small sheet."""
from io import BytesIO
import json

from PIL import Image, ImageDraw, ImageFont

from .art import Scene, render
from .engine import OUT
from render import bounds
from sc5 import asset


def build():
    scene = Scene('ui')
    layers = {}
    bars = {}
    for side, team in enumerate(('player', 'enemy')):
        for kind in ('small', 'medium', 'tower_withNumber'):
            parts = scene.patches(f'hp_{team}_{kind}')
            # The badge is the foreground layer, named "crown" only on towers.
            badge = parts[-1].trail[0][2]
            fill = [p for p in parts if p.trail[0][3] == 'bar']
            bar = [p for p in parts if p.trail[0][2] != badge]
            border = [p for p in bar if p.trail[0][3] != 'bar']
            icon = [p for p in parts if p.trail[0][2] == badge]
            x0, _, x1, _ = bounds(fill)
            left, _, right, _ = bounds(icon)
            key = ('tower' if kind.startswith('tower') else kind) + str(side)
            bars[key] = dict(start=x0, end=x1, badge=(left+right)/2)
            # Keep both bar renders on the original pivot for partial HP clipping.
            for name, patches in [('empty', border), ('full', bar), ('badge', icon)]:
                layers[key+name] = render(patches, 4)

    font = ImageFont.truetype(BytesIO(asset('font/supercell-magic_0.ttf')), 52)
    for n in '0123456789':
        glyph = Image.new('RGBA', (80, 80))
        draw = ImageDraw.Draw(glyph)
        draw.text((8, 12), n, font=font, fill='#25192d', stroke_width=4)
        draw.text((8, 9), n, font=font, fill='white', stroke_width=4, stroke_fill='#25192d')
        layers[n] = glyph.crop(glyph.getbbox()), (0, 0)

    atlas = Image.new('RGBA', (max(im.width for im, _ in layers.values()),
                               sum(im.height+2 for im, _ in layers.values())))
    rects = {}
    y = 0
    for name, (im, anchor) in layers.items():
        atlas.paste(im, (0, y))
        rects[name] = [0, y, im.width, im.height, *anchor]
        y += im.height+2
    OUT.mkdir(exist_ok=True, parents=True)
    atlas.save(OUT/'hud.png')
    (OUT/'hud.json').write_text(json.dumps(dict(rects=rects, bars=bars)), encoding='utf8')


if __name__ == '__main__':
    build()

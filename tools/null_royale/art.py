"""Assemble the training arena, towers, cannons and their source atlases."""
import hashlib
import json
from functools import lru_cache
from dataclasses import asdict
import numpy as np
from PIL import Image
from render import Scene, render, transform, pixels
from sc5 import HERE, rows, asset

# Two output pixels per SC unit. The artwork has a small asymmetric margin.
SCALE = 2
SIZE = (1440, 1920)
BOARD = (186, 189, 1068, 1542)  # x, y, width, height
ORIGIN = (722, 189)  # SC stage (0,0) on the full image
PITCH = (BOARD[2] / 18, BOARD[3] / 32)
TOWERS = [(f'{kind}_{team}', x, y if team == 'red' else 32-y)
          for team in ('red', 'blue')
          for kind, x, y in [('king', 9, 3), ('princess', 3.5, 6.5), ('princess', 14.5, 6.5)]]
index = {'version': 1, 'atlases': {}, 'sprites': {}, 'maps': {}}
layout = {'scale': SCALE, 'stage_origin_px': ORIGIN, 'sprites': {}, 'objects': []}


@lru_cache(None)
def scene(name):
    return Scene(name)


def save_png(im, path, anchor=None, **other):
    file = HERE / path
    file.parent.mkdir(exist_ok=True)
    im.save(file)
    return dict(path=path, width=im.width, height=im.height, anchor=anchor, **other)


def write_json(name, value):
    tmp = HERE / (name + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    tmp.replace(HERE / name)


def trace(parts):
    result = []
    for p in parts:
        row = asdict(p)
        for k in ('xy', 'uv'):
            row[k] = row[k].round(5).tolist()
        result.append(row)
    return result


def sprite(name, parts, **meta):
    im, anchor = render(parts, SCALE)
    index['sprites'][name] = save_png(
        im, f'sprites/{name}.png', anchor, status='assembled', **meta)
    layout['sprites'][name] = trace(parts)


def buildings():
    tower = scene('building_tower')
    king = scene('chr_king')
    princess = scene('chr_princess')
    cannon = scene('building_basic_cannon')
    evo = scene('building_cannon_evolution')
    for team in ('blue', 'red'):
        blue = team == 'blue'
        suffix = '' if blue else '_red'
        base = 'StarTower_base_' + team
        top = 'StarTower_top_' + team
        actor = 'princess_tower' + suffix + '_idle1_' + ('1' if blue else '9')
        # Ground projection estimated from the original tiled artwork.
        height = -2.2 * np.sqrt(PITCH[0]**2 - PITCH[1]**2) / SCALE
        tower_parts = tower.patches(base) + tower.patches(top)
        sprite('princess_empty_' + team, tower_parts, exports=[base, top])
        parts = tower.patches(base) + princess.patches(actor, matrix=transform(y=height)) + tower.patches(top)
        sprite('princess_' + team, parts, exports=[base, actor, top], actor_y_sc=round(height, 4),
               actor_placement='height projection estimate')
        body, actor = 'KingTower_' + team, 'King_' + team
        sprite('king_empty_' + team, tower.patches(body), exports=[body])
        parts = tower.patches(body, replace={'king_dummy': (king, actor)})
        sprite('king_' + team, parts, exports=[body, actor], actor_placement='SC king_dummy')
        body = 'building_cannon' if blue else 'building_enemy_cannon'
        frame = 0 if blue else 18
        sprite('cannon_' + team, cannon.patches(body, frame), exports=[body], frame=frame)
        body = 'building_cannon_evolution' + suffix + '_idle1_' + ('1' if blue else '18')
        sprite('cannon_evo_' + team, evo.patches(body), exports=[body], frame=0)


def point(x, y):
    return (BOARD[0]+x*PITCH[0], BOARD[1]+y*PITCH[1])


def map_art():
    rect = np.r_[-np.array(ORIGIN), np.array(SIZE)-ORIGIN] / SCALE
    data = rows('locations/training_arena.csv')
    _, file, bg, _ = data[3]
    parts = scene(file[3:-3]).patches(bg)
    layout['background'] = trace(parts)
    im, _ = render(parts, SCALE, rect)
    decos = {r[0]: (r[1][3:-3], r[2]) for r in rows('csv_logic/decos.csv')[2:]}
    placements = []
    for section, key, x, y in data[5:]:
        if section:
            break
        if key:
            current = key
        elif x not in ('x', 'int'):
            placements.append((current, int(x or 0), int(y or 0)))
    cache = {}
    layout['decorations'] = {}
    for key, xx, yy in sorted(placements, key=lambda t: t[2]):
        src, export = decos[key]
        px, py = point(xx/1000, yy/1000)
        row = dict(key=key, source=src, export=export, location=[xx, yy],
                   anchor_px=[round(px, 3), round(py, 3)], visible=False)
        layout['objects'].append(row)
        if key.startswith('foldable'):
            continue
        if key not in cache:
            parts = scene(src).patches(export)
            layout['decorations'][key] = trace(parts)
            cache[key] = render(parts, SCALE)
        obj, anchor = cache[key]
        left, top = round(px-anchor[0]), round(py-anchor[1])
        if left < SIZE[0] and top < SIZE[1] and left+obj.width > 0 and top+obj.height > 0:
            im.alpha_composite(obj, (left, top))
            row.update(visible=True, xy_px=[left, top])
    # The tiled grass underlay covers the entire viewport. Its few ASTC
    # alpha rounding errors must not expose a dark page underneath.
    im = im.convert('RGB')
    grid = dict(status='assembled', tiles=[18, 32], tile_px=PITCH,
                towers=TOWERS, bridges=[[3.5, 16], [14.5, 16]])
    maps = index['maps']
    maps['training'] = save_png(im, 'arena_training.png', list(BOARD[:2]), board_xywh=BOARD, **grid)
    x, y, w, h = BOARD
    crop = im.crop((x, y, x+w, y+h))
    maps['board'] = save_png(crop, 'arena_training_board.png', [0, 0], board_xywh=[0, 0, w, h], **grid)
    return im


def preview(im):
    im = im.convert('RGBA')
    for name, x, y in TOWERS:
        item = index['sprites'][name]
        with Image.open(HERE/item['path']) as obj:
            pos = tuple(round(v-a) for v, a in zip(point(x, y), item['anchor']))
            im.alpha_composite(obj, pos)
    index['preview'] = save_png(im.convert('RGB'), 'preview.png', list(BOARD[:2]), status='static_preview')


def main():
    buildings()
    im = map_art()
    preview(im)
    # Derive the atlas list from the actual geometry. Composite tower sprites
    # also depend on separate King and Princess textures.
    groups = [layout['background'], *layout['sprites'].values(), *layout['decorations'].values()]
    atlases = sorted({part['atlas'] for group in groups for part in group})
    sources = {'sc/' + part['source'] + '.sc' for group in groups for part in group}
    sources.update('sc/' + stem + '.sctx' for stem in atlases)
    sources.update(['locations/training_arena.csv', 'csv_logic/decos.csv'])
    index['sources'] = {path: hashlib.sha256(asset(path)).hexdigest() for path in sorted(sources)}
    for stem in atlases:
        index['atlases'][stem] = save_png(Image.fromarray(pixels(stem)), f'atlases/{stem}.png',
                                         status='atlas_only', alpha='premultiplied')
    write_json('layout.json', layout)
    write_json('index.json', index)
    print(len(index['sprites']), 'sprites,', sum(r['visible'] for r in layout['objects']), 'visible decorations')
    print(HERE / 'index.json')


if __name__ == '__main__':
    main()

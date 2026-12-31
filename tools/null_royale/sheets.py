"""Compile the selected directional SC animation frames to compact offline sheets."""
import json
import hashlib
import tomllib
from struct import unpack_from
from PIL import Image
from art import scene, HERE, SCALE
from render import render
from sc5 import asset

OUT = HERE / "motion"


class Sheet:
    def __init__(self, name, source):
        self.name = name
        self.source = source
        self.frames = []
        self.lookup = {}
        self.actions = {}
        self.inputs = set()

    def add(self, name, export, frames=None, scale=1, compose=None):
        src = scene(self.source)
        clip = src.clips[src.exports[export]]
        total, fps = clip.vec(8)[1], clip.get(2, 'B')
        picks = list(range(total) if frames is None else frames)
        ids = []
        for number in picks:
            assert 0 <= number < total
            parts = compose(number) if compose else src.patches(export, number)
            self.inputs.update(p.atlas for p in parts)
            if not parts:
                ids.append(None)
                continue
            im, a = render(parts, SCALE * scale)
            key = (im.size, tuple(a), hashlib.sha256(im.tobytes()).digest())
            if key not in self.lookup:
                self.lookup[key] = len(self.frames)
                self.frames.append((im, a))
            ids.append(self.lookup[key])
        self.actions[name] = dict(export=export, fps=fps, length=total, sourceFrames=picks, ids=ids)
        offset, _ = clip.vec(8)
        markers = [i for i in range(total)
                   if src.strings[unpack_from('<II', clip.d, offset+i*8)[1]] == 'action_frame']
        if markers:
            marker, = markers
            self.actions[name]['marker'] = marker

    def save(self):
        width, x, y, height = 2048, 0, 0, 0
        rects = []
        for im, (ax, ay) in self.frames:
            if x + im.width > width:
                y += height+2
                x = height = 0
            rects.append([x, y, im.width, im.height, ax, ay])
            x += im.width+2
            height = max(height, im.height)
        sheet = Image.new("RGBA",(max(r[0]+r[2] for r in rects),y+height))
        for (im, a),r in zip(self.frames, rects, strict=True):
            sheet.paste(im,tuple(r[:2]))
        assert sheet.width <= 4096 and sheet.height <= 8192
        sheet.save(OUT/(self.name+'.webp'),quality=94,method=4)
        files = [self.source+'.sc'] + sorted(i+'.sctx' for i in self.inputs)
        print(self.name, sheet.size, len(self.frames), flush=True)
        return dict(rects=rects, actions=self.actions, sources={
            f: hashlib.sha256(asset('sc/'+f)).hexdigest() for f in files})


def projectile_sheet():
    root = HERE.parent/'decoded_text/assets/csv_logic/characters'
    def table(name):
        return tomllib.loads((root/(name+'.toml')).read_text('utf-8-sig'))
    fx = Sheet('fx', 'effects')
    for name, file, kind, key in [
        ('royal-giant', 'royalgiant', 'CHARACTER', 'RoyalGiant'),
        ('cannon', 'cannon', 'BUILDING', 'Cannon'),
        ('musketeer', 'musketeer', 'CHARACTER', 'Musketeer'),
        ('tower', 'princesstower', 'BUILDING', 'PrincessTower'),
        ('ice-spirit', 'icespirits', 'CHARACTER', 'IceSpirits'),
    ]:
        data = table(file)
        unit = data[kind][key]
        if name == 'musketeer':
            hero = table('hero_form/musketeer_hero')['EXT']['MusketeerHero']
            assert hero['Base'] == kind+'.'+key
            unit = unit | hero
        obj = data['PROJECTILE'][unit['Projectile']]
        assert obj['FileName'] == 'sc/effects.sc'
        fx.add(name, obj['ExportName'])
        fx.actions[name].update(projectile=unit['Projectile'], z=unit.get('ProjectileStartZ', 0),
                                buffMs=obj.get('BuffTime', 0))
    log = table('logprojectile')['PROJECTILE']
    for name,key in [('throw','LogProjectile'),('log','LogProjectileRolling')]:
        export = log[key]['ExportName']
        length = scene('effects').clips[scene('effects').exports[export]].vec(8)[1]
        fx.add(name, export, range(0, length, 3))
    return fx.save()


def princess_sheet():
    # The occupied lanes have an almost vertical line of fire in the selected scenarios.
    tower, actor = scene('building_tower'), scene('chr_princess')
    from render import transform
    sprites = json.loads((HERE/'index.json').read_bytes())['sprites']
    sheet = Sheet('archer', 'chr_princess')
    for team, key in [('blue','attack'),('red','enemyAttack')]:
        info = sprites['princess_'+team]
        base, idle, top = info['exports']
        pose = transform(y=info['actor_y_sc'])
        attack = idle.replace('idle1_', 'attack1_')
        body, lip = tower.patches(base), tower.patches(top)
        sheet.add(key, attack, compose=lambda i: body+actor.patches(attack, i, matrix=pose)+lip)
    index = sheet.save()
    index['sources']['building_tower.sc'] = hashlib.sha256(asset('sc/building_tower.sc')).hexdigest()
    return index


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    result = {}
    for key,src,prefix,scale in [
        ('rg','chr_royal_giant','royalGiant_red',1),('skeleton','chr_skeleton','skeleton1',1.3),
        ('ice','chr_ice_spirits','icespirit',1),('hog','chr_hog_rider','hog_rider',.95),
        ('golem','chr_snowman','snowman_blue',1)]:
        sheet = Sheet(key,src)
        for direction in (range(1,10) if key in ('rg','skeleton','ice') else [9]):
            for state in ('run','attack','idle'):
                sheet.add(f'{state}{direction}', f'{prefix}_{state}1_{direction}',
                          [0] if state=='idle' else None, scale)
        result[key] = sheet.save()
    cannon = Sheet('cannon','building_basic_cannon')
    cannon.add('turn','building_cannon')
    result['cannon'] = cannon.save()
    result['fx'] = projectile_sheet()
    result['archer'] = princess_sheet()
    (OUT/'index.json').write_text(json.dumps(result,indent=1),encoding='utf8')


if __name__ == '__main__':
    main()


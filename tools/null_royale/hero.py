"""Pack battle LOD frames, retaining the camera's world origin as the anchor."""
import json
from PIL import Image
from sheets import OUT, HERE

src = HERE/'hero'
index = json.loads((src/'index.json').read_bytes())
hero = next(i for i in json.loads((HERE.parent/'models/catalog.json').read_bytes()) if i['file']=='hero-musketeer-battle.glb')
assert index['source'] == hero['sha256']
binding = json.loads((HERE.parent/'audit/bindings/index.json').read_bytes())
assert hero['prefab'] == binding['prefab']
rects, actions = [], {}
sheet = Image.new('RGBA',(2048,4096))
left = top = height = 0
for key, entry in index['used'].items():
    ids = []
    for i in range(entry['n']):
        with Image.open(src/f'{key}-{i}.png') as im:
            assert im.size==(216,576 if key.startswith('drop-') else 216)
            x,y,w,h=im.getbbox()
            assert x>0 and y>0 and w<im.width and h<im.height,(key,i,(x,y,w,h))
            if left+w-x>sheet.width:
                left,top,height = 0,top+height+3,0
            dest = (left, top)
            assert top+h-y <= sheet.height
            left += w-x+3
            height = max(height,h-y)
            sheet.paste(im.crop((x,y,w,h)), dest)
            ids.append(len(rects))
            rects.append([*dest,w-x,h-y,im.width//2-x,im.height//2-y])
    actions[key]=dict(ids=ids,fps=entry['n']/entry['duration'])
    if key.startswith('attack01-'):
        actions[key]['marker'] = binding['attack_marker']
    if key.startswith('walk-'):
        actions[key]['fps'] *= binding['walk_base_speed']
sheet = sheet.crop((0,0,sheet.width,top+height))
sheet.save(OUT/'hero.webp', quality=95, method=4)
(OUT/'hero.json').write_text(json.dumps(dict(actions=actions,rects=rects,glb=index['source'])), encoding='utf8')
print('Packed',len(rects),'frames')


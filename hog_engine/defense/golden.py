"""Build frozen enemy taps from the training partition, viewed from Hog's side."""
from collections import Counter, defaultdict
import json
from pathlib import Path

from prepare import base
from teacher import checked
from hog_engine import replays
from tools.hog_lab import engine as e

TABLE = Path(__file__).with_name('golden.json')
SPLIT = {'royal-hogs', 'royal-recruits', 'three-musketeers', 'archers', 'zappies', 'skeleton-dragons'}
# One tap per mirrored pair. Keep deliberate lane/split and bridge/back options
# even when the single most frequent role dominates a card's sample.
ANCHORS = {
    'hog-rider': ((1,17),(0,18),(2,17)),
    'balloon': ((1,17),(0,18),(0,30)),
    'royal-hogs': ((2,17),(8,17),(7,17)),
    'royal-recruits': ((8,31),(8,17),(6,23)),
    'three-musketeers': ((8,31),(8,17),(8,26)),
    'goblin-drill': ((3,8),(3,9),(1,7),(3,4),(5,6)),
    'mirror': ((3,6),(3,7),(3,5)),  # The setup is always Goblin Barrel.
    'elixir-collector': ((1,29),(5,29),(8,22),(8,25),(2,29)),
    'clone': ((3,14),(3,13),(4,14),(2,14),(4,15)),
    'x-bow': ((2,19),(8,18),(2,18)),
    'mortar': ((2,19),(8,18),(8,22)),
    'barbarian-hut': ((8,22),(8,21),(8,18)),
    'barbarian-king': ((3,17),(2,17),(0,30)),
}
TANKS = {'giant','golem','giant-skeleton','electro-giant','goblin-giant','pekka','sparky',
         'lava-hound','elixir-golem','royal-giant','rune-giant','mega-knight'}
BRIDGE = {'ram-rider','battle-ram','wall-breakers','bandit','royal-ghost','skeleton-barrel',
          'suspicious-bush','elite-barbarians','hog-rider','balloon','princess','minion-giant'}


def census(folder):
    files, digest = replays.sources(folder)
    counts = defaultdict(Counter)
    views = 0
    for row in checked(replays.rows(files, 'train'), 'train'):
        plays = [(own,base(k),x//1000,y//1000) for _,own,kind,k,x,y in row['actions']
                 if kind == 'play_card']
        side = sum(1 if y >= 16 else -1 for own,k,x,y in plays
                   if own and k not in ('fireball','the-log'))
        if not side:
            continue
        views += 1
        for own,k,x,y in plays:
            if not own:
                counts[k][min(x,17-x),31-y if side>0 else y] += 1
    return counts, dict(split='train', views=views, files=len(files), sha256=digest)


def family(k):
    if k in SPLIT:
        return 'split'
    if k in ('miner','clone'):
        return k
    if k in e.DIRECT:
        return 'direct'
    if k in e.ROLL:
        return 'roll'
    if k == 'elixir-collector':
        return 'collector'
    if k in e.SIEGE:
        return 'siege-building'
    kind = e.S.CATALOG[k]['type']
    if kind == 'building':
        return 'defensive-building'
    if kind == 'spell':
        return 'spell'
    if k in TANKS:
        return 'tank'
    return 'lane-pressure' if k in BRIDGE else 'lane-support'


def pick(k, counts):
    role = family(k)
    popular = sorted(counts, key=lambda p: (-counts[p],p))
    lane = [(x,y) for x,y in popular if x<=5 and 17<=y<=31]
    fallback = [(3,17),(2,17),(4,17),(1,17),(0,30),(3,21),(2,23)]
    anchors = list(ANCHORS.get(k, ()))
    if role in ('direct','miner','spell'):
        # Restrict standalone spells to useful tower or approach targets.
        choices = [(x,y) for x,y in popular if 1<=x<=6 and 3<=y<=10]
        fallback = [(3,6),(3,7),(2,6),(4,7),(2,5),(3,8)]
    elif role in ('siege-building','defensive-building','collector'):
        choices = [(x,y) for x,y in popular if 18<=y<=23 and (x>=6 or role=='siege-building')]
        fallback = [(8,22),(8,21),(8,18),(7,21),(7,18),(6,20)]
    elif role == 'split':
        choices = [(x,y) for x,y in popular if y>=17 and (x>=7 or x<=5)]
    elif role == 'roll':
        choices = [(x,y) for x,y in lane if y<=21]
    elif role == 'lane-pressure':
        choices = [(x,y) for x,y in lane if y<=19]
    else:
        choices = lane
        if role=='tank' or (role=='lane-support' and counts[8,31]>=counts.total()*.1):
            back = next((p for p in lane if p[1]>=29), (0,30))
            front = next((p for p in lane if p[1]==17), (3,17))
            anchors.extend([back,front] if counts[back]>counts[front] else [front,back])
    chosen = list(dict.fromkeys(anchors+choices+fallback))[:5]
    points = [(u,y) for x,y in chosen for u in (x,17-x)]
    return dict(profile=role, samples=counts.total(), hits=[counts[p] for p in chosen],
                train=points[:6], test=points[6:])


def build(folder):
    counts, source = census(folder)
    cards = {k:pick(k,counts[k]) for k in sorted({k for k,_ in e.VARIANTS})}
    return dict(source=source,cards=cards)


if __name__=='__main__':
    doc = build(e.ROOT/'samples/hog26-v2')
    lines = [json.dumps(k)+': '+json.dumps(v) for k,v in doc['cards'].items()]
    TABLE.write_text('{"source": '+json.dumps(doc['source'])+', "cards": {\n'+
                     ',\n'.join(lines)+'\n}}\n', encoding='utf8', newline='\n')
    print(doc['source'], len(lines))

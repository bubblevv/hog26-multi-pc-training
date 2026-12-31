"""Find naturally damaged towers by playing a legal opening, without editing state."""
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path
import random

from . import data, offline_collect as pc, offline_lessons as lessons, waves as w
from .offline_options import H, E, F, L, S, C, I, M

OUT = lessons.OUT/'finish'
SEED = 1955000000
KNIGHT = 1280


def opening():
    return w.Wave(SEED,(H,E,F,L,S,C,I,M),10000,((KNIGHT,'knight','base',14,30),))


def script(n):
    rng=random.Random(SEED+n)
    h=rng.choice((0,1,2,3,4))
    a=rng.choice((1,2,3,4,5))
    b=rng.choice((1,3,5,14))
    prefix=((0,H,h,14),(rng.randint(1,85),E,a,rng.randint(9,14)),
            (rng.randint(87,155),L,3,14),(rng.randint(190,244),F,3,25))
    # The last four taps always leave both spells, Hog and Ice Spirit in hand.
    t=rng.randint(304,475)
    return prefix+((t,S,b,rng.randint(1,14)),(t+95,C,8,9),
                   (t+rng.randint(144,250),I,rng.choice((1,3,5,14)),rng.randint(1,14)),
                   (rng.randint(785,890),M,rng.choice((1,3,5,14)),rng.randint(1,14)))


def test(b,seat,case,plan):
    b.load(case)
    now=0
    for t,k,x,y in plan:
        if t>now:
            b.step([],t-now)
        p=w.decode(b.state_json(extra=True))['players'][seat]
        cid=w.e.keys()[w.ORDER[k]]
        if cid not in p['hand']:
            return
        r,=b.step([(seat,p['hand'].index(cid),*w.e.S.L.centre(x,y,seat))],1)
        if tuple(r[:3])!=(cid,0,w.START+t):
            return
        now=t+1
    b.step([],KNIGHT-now)
    s=w.decode(b.state_json(extra=True))
    if s['game_over'] or w.e.active(s,seat) or s['players'][seat]['tower_hp']!=[7728,4858,4858]:
        return
    return s['players'][1-seat]['tower_hp'][1]


def scan(group):
    wave=opening()
    b=w.e.worker_battle()
    snapshots=[]
    for seat in (0,1):
        decks,flags,cycles,mana=w.sides(wave,seat)
        b.reset(wave.seed,decks,0,w.START,mana,None,[],forms=flags,evo_counts=cycles,
                levels=[[16]*8]*2,tower_levels=[16]*2,king_levels=[16]*2)
        snapshots.append(b.save())
    results={}
    for n in range(group*80,(group+1)*80):
        p=script(n)
        hp=test(b,0,snapshots[0],p)
        if hp and hp<=1050 and hp not in results and test(b,1,snapshots[1],p)==hp:
            results[hp]=p
    return results


def collect(out=OUT,jobs=5):
    token=data.signature(Path(__file__))
    table={}
    with ProcessPoolExecutor(jobs) as pool:
        for group,rows in enumerate(pool.map(scan,range(30))):
            for hp,plan in rows.items():
                table.setdefault(hp,plan)
    print(sorted(table),flush=True)
    data.write(out/'prefixes.json',dict(id=token,table=table))


if __name__=='__main__':
    collect()

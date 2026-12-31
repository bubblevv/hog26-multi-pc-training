"""Late Balloon rescue after the first Musketeer. No unrevealed enemy taps in the timing fit."""
from functools import lru_cache
from itertools import product
import json
from pathlib import Path

from . import data, offline_air_cover as air, offline_guide_exam as guide, offline_next_wave as nxt, waves as w
from .offline_options import H, M, I, C, S, E, F, L
from .offline_review import check

ls = guide.lessons
OUT = air.OUT/'deadline'/'held'
BASE = 2023000000
SIDES = (False, True)
CELLS = {
    C: tuple(product(range(2,9), range(9,15))),
    E: tuple(product(range(2,6), range(8,15))),
    F: tuple(product(range(2,6), range(6,15))),
}
FIELDS = tuple((k, x, y) for k in CELLS for x, y in CELLS[k])


def stamp():
    return data.signature(Path(__file__), Path(air.__file__), Path(ls.__file__), Path(nxt.__file__),
                          Path(guide.__file__), guide.OUT/'verified.json')


def order(k):
    if k == C:
        return (M,H,I,C,S,E,F,L)
    return (M,H,I,k,F,C,*sorted(set(range(8))-{M,H,I,k,F,C}))


def prefix(side):
    return air.mirror(((21, M, 4, 10),), side)


def scan(task):
    k,x,y = task
    head = (M,H,I,k)
    deck = (*head,*sorted(set(range(8))-set(head)))
    # Only expose the Balloon. The enemy Spirit is never submitted in this drill.
    cases = [w.pair(w.prefix(air.scenario(deck,side,BASE+FIELDS.index(task)*2+side),1),())
             for side in SIDES]
    last, scores = None, []
    for t in range(155, 79, -1):
        p = ((t,k,x,y),)
        hp = []
        try:
            for side, pair in enumerate(cases):
                plan = prefix(side)+air.mirror(p, side)
                for c in pair:
                    c.b.load(c.snapshot)
                    for move in plan:
                        ls.deploy(c,move)
                    hp.append(ls.pc.damage(c))
                    if hp[-1] and t != 134:
                        break
                if any(hp) and t != 134:
                    break
        except w.Rejected:
            hp = None
        scores.append((t,hp))
        if hp and len(hp)==4 and max(hp)==0:
            last = t
            break
    return dict(last=last,scores=scores)


def branch(v):
    if not v.seen or v.tick != v.seen[-1][0]+w.DELAY or len(v.hand) != 4 or not {H,I}.issubset(v.hand):
        return None
    side = v.seen[0][3] > 8
    if (v.played != prefix(side) or v.seen != ((0,'balloon','base',14 if side else 3,17),
            (v.tick-w.DELAY,'ice-spirit','base',13 if side else 4,26))):
        return None
    if C in v.hand:
        return C
    if v.next_card == C:
        # With Hog and Ice Golem held and Cannon next, only one of the two
        # other slots can be Fireball. A cheaper card is always available.
        return next((k for k in (S,E,L) if k in v.hand), None)
    return None


def cycle(k):
    return {C:(), S:((0,S,3,13),), E:((0,E,3,13),), L:((0,L,3,12),)}[k]


def candidates(k, xy):
    shield = (*cycle(k), (int(k!=C),C,*xy))
    for delay, x, y in product((12, 26, 42, 58, 70, 82, 96, 116, 142), (0,1,2,3), (12,13)):
        yield (*shield, (delay,H,x,y))
    for delay in (12, 26, 42, 58, 70, 82, 96, 116, 142):
        yield (*shield, (delay,H,1,14))


def action(p, t, side):
    return air.mirror(tuple((t+dt, k, x, y) for dt,k,x,y in p), side)


def teach(k, xy):
    # A held Cannon and a single preview draw have different payment schedules.
    deck = order(k)
    fields = [(w.pair(air.scenario(deck,side,BASE+1000+2*k+side), prefix(side)), side) for side in SIDES]
    controls = [s for pair, _ in fields for s in nxt.resolve(pair,())]
    check(all(branch(nxt.public(pair)) == k for pair, _ in fields), '训练时预览牌错误')
    best = []
    for raw in candidates(k, xy):
        if not ls.available(nxt.public(fields[0][0]), action(raw,134,False)):
            continue
        try:
            scores = [s for pair,side in fields for s in nxt.resolve(pair,action(raw,134,side))]
        except w.Rejected:
            continue
        if ls.success('trade',scores,controls):
            best.append((min(s['gain'] for s in scores), sum(s['gain'] for s in scores), raw))
    check(best, f'无可用的气球补防分支 {k}')
    return max(best, key=lambda a:(a[0],a[1],-a[2][-1][0]))


def train(jobs=2):
    tag = stamp()
    limits = {}
    for (k,x,y), row in nxt.blocks(OUT/'scan', FIELDS, tag, scan, jobs):
        if row['last']:
            limits.setdefault(k, []).append((row['last'],x,y))
    summary = {str(k):sorted(v,reverse=True)[:6] for k,v in limits.items()}
    print('latest by card',summary,flush=True)
    deadline, x, y = max(limits[C], key=lambda r:(r[0],-abs(5-r[1]),r[2]))
    branches = {}
    for k in (C,S,E,L):
        worst, gain, p = teach(k,(x,y))
        branches[str(k)] = p
        print('branch',k, worst,gain,p,flush=True)
    model = dict(choices=branches, last=deadline, leaders=summary)
    nxt.freeze(OUT/'policy.json', tag, json.loads(json.dumps(model)))


@lru_cache(1)
def model():
    return data.read(OUT/'policy.json',stamp())['model']


def rescue(v):
    k = branch(v)
    if k is None or not 129 <= v.tick <= 139:
        return None
    table = model()
    plan = action(table['choices'][str(k)],v.tick,v.seen[0][3]>8)
    if not ls.available(v,plan) or plan[-2][0]>table['last']:
        return None
    return plan


def route(case):
    plan = rescue(case.public)
    return (plan, None) if plan else guide.route(case)


if __name__ == '__main__':
    train()

"""Bridge collisions and converting a held Hog into a paid counterpush on CPU."""
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path
import random

from . import data, offline_collect as pc, offline_pressure as rule, offline_pressure_exam as base
from . import offline_push as push, offline_push_fit as fit, waves as w
from .offline_options import H, C, I, L
from .offline_review import check

OUT = rule.OUT/'counter'
BASE = 1944000000
TRAIN_TIMES = (34, 42, 49, 53, 56, 57, 59, 60, 63, 67, 77, 89)
FRESH_TIMES = (36, 55, 61, 85)


def route_trial(args):
    i, j, plan, model = args
    scores = []
    for t, right in product(TRAIN_TIMES, pc.SIDES):
        seed = BASE + i*10000 + j*100 + t
        p = push.mirror(plan, right)
        x = 14 if p[-1][2] >= 9 else 3
        wave = w.Wave(seed+100000*right, w.deal(seed, (H,C,L,I)), 7900,
                      (push.cue(rule.CELLS[i], right), (t,'hog-rider','base',x,17)))
        scores.append(base.resolve(wave, p, model))
    return dict(plan=plan, scores=scores)


def train(out, jobs=5):
    path = rule.OUT/'policy.json'
    check(data.sha(path) == data.read(rule.OUT/'verified.json')['policy'], '缺少已验收起点')
    model = data.read(path)['model']
    stamp = data.signature(Path(__file__), *(Path(m.__file__) for m in (base, rule, push, fit, pc)), path)
    tasks = []
    for i in range(len(rule.CELLS)):
        # First move remains independent of reply timing. Rank alternative
        # opposite-lane landing cells only after confirming the solo bypass.
        rows = data.read(rule.OUT/'train'/f'{i}.json')['rows']
        for j, r in enumerate(rows):
            if r['other'] and all(s['hits'] for s in r['results']):
                tasks.append((i, j, data.tuples(r['plan']), model))

    def dest(t):
        return out/'train'/f'{t[0]}-{t[1]}.json.gz'

    todo = [t for t in tasks if not dest(t).exists()]
    print('bridge candidates', len(tasks), 'remaining', len(todo), flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for t,r in zip(todo,pool.map(route_trial,todo),strict=True):
                data.write(dest(t), dict(id=stamp, **r))
    ranks = {}
    for t in tasks:
        r = data.read(dest(t), stamp)
        check(data.tuples(r['plan']) == t[2] and len(r['scores']) == 2*len(TRAIN_TIMES), '落点试验缺测')
        gains = [v for q in r['scores'] for v in q['gain']]
        if not any(max(q['loss']) for q in r['scores']):
            ranks.setdefault(t[0], []).append((-min(gains),-sum(gains),t[2]))
    for i, choices in ranks.items():
        seq = model['attack'][str(i)]
        p = min(choices)[-1]
        check(seq[-1][-1][2] >= 9, '不能改变原先选路')
        print(rule.CELLS[i], seq[-1], '->', p, -min(choices)[0], flush=True)
        seq[-1] = p
    data.write(out/'policy.json', dict(id=stamp, source=data.sha(path), model=model))


def counter(model, seen, right, hand, mana, tick, spent, cleared):
    """No attack until the invading troops/spells are gone. Keep the other answer paid."""
    if (len(seen) != 2 or spent not in (C,L) or not cleared or H not in hand or
            type(mana) is not int or not 0 <= mana <= 10000 or type(right) is not bool or
            tick < seen[1][0] + w.DELAY or tick > 320 or len(set(hand)) != len(hand)):
        return ()
    keep = C if spent == L else L
    if keep not in hand or mana < 1000*(w.COST[H]+w.COST[keep]):
        return ()
    for i, cell in enumerate(rule.CELLS):
        if seen[0] == push.cue(cell, right):
            candidates = [p for p in model['attack'][str(i)] if len(p)==1 and p[0][1]==H]
            if not candidates:
                return ()
            # Prefer the free lane for a lone Hog after defending.
            _, _, x, y = candidates[-1][0]
            return push.mirror(((tick,H,x,y),),right)
    return ()


def cleared(state, foe):
    # The enemy Cannon is the object to bypass. Exclude only that building
    # while checking projectiles, residual effects and deployment queues.
    units = [u for u in state['entities'] if not (u[1]==foe and u[3]==w.e.keys()['cannon'])]
    return not w.threats(dict(state, entities=units), foe)


def convert(wave, right, model):
    seats = []
    for c in w.pair(wave, ()):
        reply = rule.defend(model,c.public)
        check(reply, '不能选出防守动作')
        c.b.load(c.snapshot)
        pc.tap(c,reply[0])
        spent = reply[0][1]
        # Cost of one answer plus a reserve for the other and a four-elixir Hog.
        earliest = max(reply[0][0]+1, ((9000-wave.mana)*56+999)//1000)
        follow = ()
        view = None
        for tick in range(earliest, 321, 4):
            state = pc.advance(c, tick)
            if cleared(state, c.foe):
                view = pc.observe(c,state)
                follow = counter(model, wave.red, right, view[1], view[3], tick, spent, True)
                if follow:
                    pc.tap(c,follow[0])
                break
        loss,gain = fit.finish(c)
        seats.append((reply+follow, view, loss, gain))
    a,b = seats
    return dict(plans=[a[0],b[0]], views=[a[1],b[1]], loss=[a[2],b[2]], gain=[a[3],b[3]])


def fresh(start,n,right):
    seed = BASE + 300000 + n*100
    head, tail = list(start.blue[:4]), list(start.blue[4:])
    rng = random.Random(seed//200)
    rng.shuffle(head)
    # Preserve the preview, reshuffle hidden cards.
    hidden = tail[1:]
    rng.shuffle(hidden)
    deal = start._replace(seed=seed,blue=tuple(head+tail[:1]+hidden))
    for j,(t,topic,other) in enumerate(product(FRESH_TIMES,rule.COUNTERS,pc.SIDES),1):
        _,k,form,x,y = base.op.wave(topic,right ^ other,(),0).red[0]
        yield topic, deal._replace(seed=seed+j, red=(*deal.red,(t,k,form,x,y)))


if __name__ == '__main__':
    train(OUT)

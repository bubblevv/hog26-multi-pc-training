"""Learn when to withhold a push. The reply is chosen only after the counter is seen."""
from collections import defaultdict
from itertools import product
from pathlib import Path

from . import data, offline_collect as pc, offline_options as op, offline_policy as policy
from . import offline_push as push, offline_push_fit as fit, waves as w
from .offline_options import H, C, L
from .offline_review import check

OUT = pc.OUT/'pressure'
BASE = 1943000000
CELLS = ((6, 24), (8, 23), (8, 21), (7, 20), (9, 21), (7, 24))
COUNTERS = {'hog':C, 'air':C, 'barrel':L, 'offset':L}
FIRST = 31  # Earliest counter in this drill, one tick after the Hog.


def replies():
    """Use only zero-loss training labels common to both lanes and both seats."""
    docs = [data.read(pc.OUT/p)['labels'] for p in ('labels.json', 'timing/labels.json')]
    table = {}
    for topic, card in COUNTERS.items():
        lanes = []
        for side in pc.SIDES:
            options = set()
            for doc in docs:
                for p, hp in doc.get(topic, [[], []])[side]:
                    if len(p) == 1 and p[0][1] == card and not max(hp):
                        options.add(push.mirror(data.tuples(p), side)[0])
            lanes.append(options)
        shared = sorted(lanes[0] & lanes[1])
        check(shared, '缺少镜像防守解')
        grouped = defaultdict(list)
        for t, _, x, y in shared:
            grouped[x, y].append(t)
        # Prefer a placement with several measured timings.
        xy = min(grouped, key=lambda k: (-len(grouped[k]), -max(grouped[k]), k))
        table[topic] = [(t, card, *xy) for t in grouped[xy]]
    return table


def routes(cell, i, same_lane):
    """Keep the frozen same-lane route, measure opposite naked Hogs independently."""
    reference = same_lane[push.CELLS.index(cell)]
    candidates = [data.tuples(p) for p in reference]
    candidates.extend(op.mirror(p) for p in push.candidates()
                      if len(p) == 1 and p[0][2:] != (0, 14))
    pairs = []
    for right in pc.SIDES:
        seed = BASE + i*2 + right
        wave = w.Wave(seed, w.deal(seed, push.FRONT), op.MANA, (push.cue(cell, right),))
        pairs.extend((c, right) for c in w.pair(wave, ()))
    rows = []
    for p in candidates:
        other = p[-1][2] >= 9
        results = [fit.probe(c, push.mirror(p, right), right ^ other) for c, right in pairs]
        rows.append(dict(plan=p, other=other, results=results))
    return rows


def train(out):
    push_file = push.OUT/'policy.json'
    check(data.read(push.OUT/'verified.json')['policy'] == data.sha(push_file), '绕炮策略未核验')
    stamp = data.signature(Path(__file__), *(Path(m.__file__) for m in (push, fit, pc, op, policy)),
                           push_file, pc.OUT/'labels.json', pc.OUT/'timing/labels.json')
    model = dict(defend=replies(), attack={})
    for i, cell in enumerate(CELLS):
        path = out/'train'/f'{i}.json'
        if not path.exists():
            rows = routes(cell, i, data.read(push_file)['model'])
            data.write(path, dict(id=stamp, cell=cell, rows=rows))
        doc = data.read(path, stamp)
        check(tuple(doc['cell']) == cell, '炮位不一致')
        options = []
        for other in pc.SIDES:
            ok = [r for r in doc['rows'] if r['other'] == other and len(r['results']) == 4
                  and all(s['hits'] and not s['loss'] for s in r['results'])]
            if ok:
                best = min(ok, key=lambda r:(-min(s['gain'] for s in r['results']),
                                             -sum(s['gain'] for s in r['results']),r['plan']))
                options.append(best['plan'])
        model['attack'][str(i)] = options
    print('pressure', model, flush=True)
    data.write(out/'policy.json', dict(id=stamp, model=model))
    return model


def can_cover(public, plan, defend):
    """Require an affordable answer to each supported reply, including the fastest."""
    spent = 1000 * sum(w.COST[k] for _, k, *_ in plan)
    hand = set(public.hand) - {a[1] for a in plan}
    for topic, card in COUNTERS.items():
        if card not in hand or not defend[topic]:
            return False
        deadline = FIRST + defend[topic][-1][0]
        if public.mana - spent + (deadline-public.tick)*1000//56 < w.COST[card]*1000:
            return False
    return True


def attack(model, public, right, reserve=True):
    """Prefer the requested lane, allow a cheaper switch, otherwise hold."""
    if (public.played or public.tick != w.DELAY or public.ready != w.DELAY or
            type(public.mana) is not int or not 0 <= public.mana <= 10000 or type(right) is not bool):
        return None
    try:
        policy.opening_key(public.hand, public.next_card)
    except ValueError:
        return None
    visible = frozenset((*public.hand, public.next_card))
    for i, cell in enumerate(CELLS):
        if public.seen != (push.cue(cell, right),):
            continue
        for raw in model['attack'][str(i)]:
            p = push.mirror(data.tuples(raw), right)
            if (p[0][1] not in public.hand or p[-1][1] != H or p[-1][0] >= FIRST or
                    not policy.decision((p, {}), (), visible, public.tick, public.mana)):
                continue
            if not reserve or can_cover(public, p, model['defend']):
                return p
        return ()
    return None


def defend(model, public):
    """Read current elixir after the counter. If late, play the best route as soon as payable."""
    if (len(public.seen) != 2 or public.seen[0][1] != 'cannon' or
            type(public.mana) is not int or not 0 <= public.mana <= 10000):
        return None
    at, *event = public.seen[1]
    if at < FIRST or public.tick != at + w.DELAY:
        return None
    for topic, side in product(COUNTERS, pc.SIDES):
        if tuple(event) != op.wave(topic, side, (), 0).red[0][1:]:
            continue
        card = COUNTERS[topic]
        if card not in public.hand:
            return None
        need = max(0, w.COST[card]*1000 - public.mana)
        ready = max(public.ready, public.tick + (need*56+999)//1000)
        moves = push.mirror(data.tuples(model['defend'][topic]), side)
        for t, k, x, y in moves:
            if at+t >= ready:
                return ((at+t, k, x, y),)
        return ((ready, *moves[-1][1:]),)
    return None


if __name__ == '__main__':
    train(OUT)

"""Reject chip damage and broken Cannon kills before learning a lane-specific push."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import json

from . import data, offline_collect as pc, offline_options as op, offline_push as push, waves as w
from .offline_options import H
from .offline_review import check

OUT = push.OUT
BASE = 1940100000


def finish(case):
    """Resolve units, tower shots, delayed damage and both sides' spells."""
    state = case.state()
    while any(w.e.active(state, t) or w.pending_damage(state, t) for t in (0, 1)):
        check(not state['game_over'] and state['tick'] < w.START + 1800, '本波未正常结算')
        case.b.step([], 64)
        state = case.state()
    return tuple(w.e.HP - sum(state['players'][t]['tower_hp']) for t in (case.seat, case.foe))


def confirm(before, after, seat, right):
    """A live Hog was targeting this tower just before a 507 hit, Cannon survives."""
    lane = 1 + int(right)
    tower = next(u[0] for u in before['entities'] if u[1] != seat and u[4] == lane)
    delta = (before['players'][1-seat]['tower_hp'][lane] -
             after['players'][1-seat]['tower_hp'][lane])
    return (delta == push.HIT and
            any(u[1] == seat and u[3] == w.e.keys()['hog-rider'] and u[7] > 0 and u[15] == tower
                for u in before['entities']) and
            any(u[1] != seat and u[3] == w.e.keys()['cannon'] and u[7] > 0
                for u in after['entities']))


def probe(case, plan, right):
    """Replay each changed HP interval at 20 Hz. Keep only confirmed hit ticks."""
    push.play(case, plan)
    state = case.state()
    hits = []
    lane = 1 + int(right)
    while any(u[1] == case.seat and u[3] == w.e.keys()['hog-rider'] and u[7] > 0
              for u in state['entities']) or state['players'][case.seat]['pending']:
        check(state['tick'] < w.START+1000, '野猪未能退场')
        saved = case.b.save()
        case.b.step([], 24)
        end = case.state()
        if state['players'][case.foe]['tower_hp'][lane] != end['players'][case.foe]['tower_hp'][lane]:
            case.b.load(saved)
            for _ in range(24):
                case.b.step([], 1)
                after = case.state()
                if confirm(state, after, case.seat, right):
                    hits.append(after['tick'] - w.START)
                state = after
        state = end
    loss, gain = finish(case)
    return dict(hits=hits, loss=loss, gain=gain)


def neighbors(plan):
    for i, (t, *rest) in enumerate(plan):
        for delta in (-2, -1, 1, 2):
            q = (*plan[:i], (t+delta, *rest), *plan[i+1:])
            yield q if q[0][0] >= w.DELAY and q[0][0] <= q[-1][0] - (len(q)-1) else None


def shortlist(rows):
    groups = {}
    for p, scores in rows:
        if len(p) == 1 or all(v >= push.HIT and ok for v, ok in scores):
            groups.setdefault(p[0][1], []).append((p, scores))
    for key, entries in sorted(groups.items()):
        if key == H:
            yield from (p for p, _ in entries)
            continue
        entries.sort(key=lambda e: (-min(s[0] for s in e[1]), -sum(s[0] for s in e[1]),
                                    abs(e[0][0][0]-25), e[0]))
        # Spread finalists across different helper timings.
        for t in sorted({p[0][0] for p, _ in entries}):
            yield next(p for p, _ in entries if p[0][0] == t)


def refine(task):
    i, plans = task
    cases = []
    for side in pc.SIDES:
        seed = BASE + i*2 + side
        wave = w.Wave(seed, w.deal(seed, push.FRONT), op.MANA, (push.cue(push.CELLS[i], side),))
        cases.extend((c, side) for c in w.pair(wave, ()))
    cache = {}

    def measure(p):
        if p not in cache:
            cache[p] = [probe(c, push.mirror(p, side), side) for c, side in cases]
        return cache[p]

    def success(p):
        return p and all(r['hits'] and r['loss'] == 0 for r in measure(p))

    rows = []
    for p in plans:
        row = dict(plan=p, results=measure(p))
        if success(p):
            row['steady'] = [bool(success(q)) for q in neighbors(p)]
            if len(p) == 2:
                row['bare'] = measure(p[-1:])
        rows.append(row)
    return rows


def rank(r):
    return (-sum(r['steady']) / len(r['steady']), -min(len(s['hits']) for s in r['results']),
            -min(s['gain'] for s in r['results']), -sum(s['gain'] for s in r['results']), r['plan'])


def fit(out, jobs=5):
    stamp = data.signature(Path(__file__), Path(push.__file__), out/'labels.json')
    labels = data.read(out/'labels.json',
                       data.signature(*(Path(m.__file__) for m in (push, pc, op))))['rows']
    check(len(labels) == len(push.CELLS), '缺少炮位')
    tasks = [(i, list(shortlist(data.tuples(rows)))) for i, rows in enumerate(labels)]
    todo = [t for t in tasks if not (out/'verify'/f'{t[0]}.json.gz').exists()]
    print('refine', len(todo), 'cells', sum(len(t[1]) for t in tasks), 'finalists', flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for t, rows in zip(todo, pool.map(refine, todo), strict=True):
                data.write(out/'verify'/f'{t[0]}.json.gz', dict(id=stamp, rows=rows))
    model = []
    for i, plans in tasks:
        records = data.read(out/'verify'/f'{i}.json.gz', stamp)['rows']
        viable = {}
        for p, row in zip(plans, records, strict=True):
            check(data.tuples(row['plan']) == p and len(row['results']) == 4, '候选记录不完整')
            if not all(s['hits'] and not s['loss'] for s in row['results']):
                continue
            check(len(row['steady']) == len(p)*4, '时机复测不完整')
            if len(p) == 2 and (len(row['bare']) != 4 or any(r['hits'] for r in row['bare'])):
                continue
            viable.setdefault(p[0][1], []).append(row)
        # Do not credit assistance when another naked Hog can already bypass.
        keys = [H] if H in viable else sorted(viable, key=lambda k: (w.COST[k], rank(min(viable[k], key=rank))))
        best = [min(viable[k], key=rank) for k in keys]
        model.append([r['plan'] for r in best])
        if best:
            print(push.CELLS[i], [(r['plan'], sum(r['steady']), [s['gain'] for s in r['results']])
                                   for r in best], flush=True)
    doc = dict(id=stamp, cells=push.CELLS, model=model)
    file = out/'policy.json'
    if file.exists():
        check(data.read(file) == json.loads(json.dumps(doc)), '训练结果变化')
    else:
        data.write(file, doc)
    return model


if __name__ == '__main__':
    fit(OUT)

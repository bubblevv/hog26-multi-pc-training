"""Shared PC follow-up actions. Policies see resolved public taps and current cards only."""
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from itertools import product

from . import data, offline_collect as pc, offline_lessons as lessons, offline_options as op, waves as w
from .offline_options import C, E, F, L
from .offline_review import check

LABELS = pc.OUT / 'labels.json'
BARRELS = ('barrel', 'offset')


def append(wave, key, side, tick):
    event = op.wave(key, side, (), 0).red[0]
    return wave._replace(red=(*wave.red, (tick, *event[1:])))


def identify(event):
    for key, side in product((*BARRELS, 'hog', 'air'), pc.SIDES):
        if event[1:] == op.wave(key, side, (), 0).red[0][1:]:
            return key, side
    return None


@lru_cache(maxsize=1)
def options():
    """Filter both mirrors and both seats of the original CPU training table."""
    raw = data.read(LABELS)['labels']
    result = {}
    for key in (*BARRELS, 'hog', 'air'):
        lanes = []
        for right in pc.SIDES:
            rows = (data.tuples(plan) for plan, hp in raw[key][right]
                    if 1 <= len(plan) <= 2 and len(hp) == 2 and not max(hp))
            lanes.append({op.mirror(p) if right else p for p in rows})
        # Prefer the middle of a measured timing window. Don't add a helper
        # when the same card alone can already handle this enemy.
        common = lanes[0] & lanes[1]
        cards = {p[0][1] for p in common if len(p) == 1}
        compact = [p for p in common if len(p) == 1 or not any(m[1] in cards for m in p)]
        def rank(p):
            t, k, x, y = p[0]
            target = {L: 49, E: 27, F: 53, C: 30}.get(k, 36)
            return (cost(p), len(p), abs(target-t), p)
        result[key] = tuple(sorted(compact, key=rank))
    return result


def cost(plan):
    return sum(w.COST[k] for _, k, _, _ in plan)


def answer(view, prefer_log=True):
    if (not view.seen or view.tick != view.seen[-1][0]+w.DELAY or
            type(view.mana) is not int or not 0 <= view.mana <= 10000 or
            len(view.hand) != 4 or len(set((*view.hand, view.next_card))) != 5):
        return None
    target = identify(view.seen[-1])
    if target is None:
        return None
    key, side = target
    plans = options()[key]
    if prefer_log and key in BARRELS and L in view.hand:
        plans = sorted(plans, key=lambda p: p[0][1] != L)
    for raw in plans:
        p = op.mirror(raw) if side else raw
        move = tuple((view.seen[-1][0]+t, k, x, y) for t, k, x, y in p)
        if lessons.available(view, move):
            return move
    return ()


def public(cases):
    check(cases[0].public[:7] == cases[1].public[:7], '换边手牌、费用或已出牌不同')
    return cases[0].public._replace(units=(), towers=())


def resolve(cases, plan):
    return [lessons.simulate(c, plan, 'guard', False) for c in cases]


def blocks(folder, tasks, token, worker, jobs=6):
    """Keep complete, ordered blocks. Bind each block to its inputs and source."""
    def path(n):
        return folder / f'{n:04}.json.gz'
    tasks = list(tasks)
    todo = [(n, t) for n, t in enumerate(tasks) if not path(n).exists()]
    print(folder.name, 'blocks', len(todo), '/', len(tasks), flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for j, ((n,t), rows) in enumerate(zip(todo, pool.map(worker, [t for _,t in todo]), strict=True),1):
                data.write(path(n), dict(id=token, task=t, rows=rows))
                if j % 12 == 0:
                    print(folder.name, j, '/', len(todo), flush=True)
    for n, t in enumerate(tasks):
        doc = data.read(path(n),token)
        check(data.tuples(doc['task']) == t, '分块任务不符')
        yield t, doc['rows']


def freeze(path, token, policy):
    if path.exists():
        check(data.read(path,token)['model'] == policy, '重建策略与冻结版本不同')
    else:
        data.write(path, dict(id=token, model=policy))
    return policy

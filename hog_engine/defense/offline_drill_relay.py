"""Hold Log through a Goblin Drill, then react to a visible barrel. RoyaleSim only."""
from collections import Counter
from itertools import product
from pathlib import Path

from . import data, offline_collect as pc, offline_drill_guard as drill, offline_lessons as lessons
from . import offline_next_wave as nxt, offline_options as op, waves as w
from .offline_options import L
from .offline_review import check

OUT = drill.OUT / 'relay'
BASE = 1958000000
TIMES = (172, 204, 256)
TASKS = tuple(product(range(len(drill.CELLS)), pc.SIDES))
TESTS = tuple(product(range(1,5), TIMES, nxt.BARRELS, pc.SIDES))


def stamp():
    return data.signature(Path(__file__), Path(nxt.__file__), Path(drill.__file__),
                          Path(pc.__file__), Path(lessons.__file__), Path(op.__file__),
                          drill.OUT/'policy.json', nxt.LABELS)


def fit():
    tag = drill.stamp()
    model = data.read(drill.OUT/'policy.json',tag)['model']
    result = {}
    for i, side in TASKS:
        name = drill.key(drill.wave(i,side,0))
        table = data.read(drill.OUT/'train'/f'{i:02}-{int(side)}.json.gz',tag)['rows']
        routes = {}
        for label, spent in (('keep',False), ('spend',True)):
            subset = [r for r in table if any(m[1] == L for m in r[0]) == spent]
            routes[label], hp = min(subset,key=drill.rank)
            check(routes[label] and hp == min(table,key=drill.rank)[1], '两条路线第一波塔损不同')
        check(routes['keep'] == model[name], '留滚木路线与第一波档案不同')
        result[name] = routes
    return nxt.freeze(OUT/'policy.json', stamp(), result)


def opening(model, view, label='keep'):
    if label not in ('keep','spend'):
        return None
    return drill.respond({k:r[label] for k,r in model.items()}, view)


def scenario(i, side, n):
    j, at, key, other = TESTS[n]
    seed = BASE+i*10000+n*2+side
    d = drill.wave(i,side,j)._replace(seed=seed)
    return nxt.append(d,key,side ^ other,at)


def batch(task):
    i,side = task
    model = data.read(OUT/'policy.json')['model']
    samples = []
    for n in range(len(TESTS)):
        d = scenario(i,side,n)
        first = nxt.public(w.pair(w.prefix(d,1), ()))
        routes = {}
        for label in ('keep','spend'):
            plan = opening(model,first,label)
            pair = w.pair(d,plan)
            view = nxt.public(pair)
            reply = nxt.answer(view)
            check(reply is not None, '无法识别追击')
            routes[label] = dict(plan=plan, view=view, reply=reply, pair=nxt.resolve(pair,reply))
            if label == 'keep':
                routes['skip'] = dict(plan=plan,reply=(),pair=nxt.resolve(pair,()))
        samples.append(dict(wave=d,first=first,routes=routes))
    return samples


def verify_impact(a,b):
    for selected, idle in zip(a,b,strict=True):
        for r in (selected,idle):
            check(r['building'] is not None and r['spawn'] is not None and
                  r['building'] < r['spawn'], '钻机和哥布林的时序不符')
            events = [h for h in r['hits'] if r['building'] <= h[0] < r['spawn']]
            check(r['impact'] == events and r['direct'] == sum(v for _,_,v in events)
                  and r['loss'] == sum(v for _,_,v in r['hits']), '出土伤害与事件不符')
        check(selected['impact']==idle['impact'] and not selected['after']
              and selected['loss']==selected['direct'], '第一波还有补刀')


def run(jobs=6):
    model = fit()
    tag = stamp()
    old = drill.stamp()
    seen = set()
    total = Counter()
    by = {}
    for (i,side),rows in nxt.blocks(OUT/'exam', TASKS,tag,batch,jobs):
        events = data.read(drill.OUT/'exam'/f'{i:02}-{int(side)}.json.gz',old)['rows']
        check(len(rows)==len(TESTS) and len(events)==4, '回执数量不符')
        for n,r in enumerate(rows):
            j,at,key,other = TESTS[n]
            d = scenario(i,side,n)
            check(d == data.tuples(r['wave']) and d.seed not in seen, '牌序、时机或种子不同')
            seen.add(d.seed)
            origin = events[j-1]
            check(data.tuples(origin['wave']) == drill.wave(i,side,j), '第一波题面不同')
            verify_impact(origin['pair'],origin['control'])
            impact = [v['direct'] for v in origin['pair']]
            first = w.Public(*data.tuples(r['first']))
            check(first.seen == d.red[:1] and first.hand==d.blue[:4] and first.next_card==d.blue[4],
                  '首手使用了不可见牌序')
            delta = Counter(groups=1,impact=sum(impact))
            for name in ('keep','spend','skip'):
                route = r['routes'][name]
                plan = data.tuples(route['plan'])
                check(plan == opening(model,first,'keep' if name=='skip' else name), '首手无法重建')
                reply = data.tuples(route['reply'])
                if name != 'skip':
                    view = w.Public(*data.tuples(route['view']))
                    check(view.played == plan and view.seen == d.red and nxt.answer(view)==reply,
                          '未能从可见牌重建补防')
                if name == 'keep':
                    check(reply and reply[0][1]==L and route['plan']==origin['plan'], '未留滚木')
                loss = [v['loss'] for v in route['pair']]
                extra = [a-b for a,b in zip(loss,impact,strict=True)]
                check(min(extra)>=0, '出土时机或伤害变化')
                delta[name] = int(not any(extra))
                delta[name+'_extra'] = sum(extra)
                delta[name+'_zero'] = int(not any(loss))
                delta[name+'_cost'] = nxt.cost(plan+reply)
                delta[name+'_answered'] = int(bool(reply))
            total.update(delta)
            by.setdefault(key,Counter()).update(delta)
    print(total,by,flush=True)
    data.write(OUT/'verified.json',dict(id=tag, policy=data.sha(OUT/'policy.json'),total=total,by=by))


if __name__ == '__main__':
    run()

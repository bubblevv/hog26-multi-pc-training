"""Learn a stable Log timing on separate arrivals, then replay old and new drill follow-ups."""
from collections import Counter
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_drill_relay as relay, offline_next_wave as nxt, waves as w
from .offline_options import L
from .offline_review import check

drill, pc = relay.drill, relay.pc
OUT = relay.OUT/'timing'
TRAIN = (167,169,171,173,175,177,181,189)
EXTRA = (170,176,182,199,223,261)
DELAY = tuple(range(39,56,2))
BASE = 1959000000


def stamp():
    return data.signature(Path(__file__), Path(relay.__file__), relay.OUT/'policy.json',
                          relay.OUT/'verified.json', drill.OUT/'verified.json',
                          Path(nxt.__file__), Path(drill.__file__), nxt.LABELS,
                          Path(pc.__file__),Path(relay.lessons.__file__),Path(relay.op.__file__))


@lru_cache(maxsize=1)
def model():
    return data.read(relay.OUT/'policy.json',relay.stamp())['model']


def reply(view,dt):
    move = nxt.answer(view)
    if not move or nxt.identify(view.seen[-1])[0] != 'barrel':
        return move
    _, k, x, y = move[0]
    check(k == L and dt in DELAY, '没有预留滚木')
    plan = ((view.seen[-1][0]+dt,k,x,y),)
    check(relay.lessons.available(view,plan), '费用或时间不足')
    return plan


def train(task):
    i,side = task
    d = drill.wave(i,side,0)
    hand = nxt.public(w.pair(d,()))
    plan = relay.opening(model(), hand)
    rows = []
    for tick in TRAIN:
        wave = nxt.append(d,'barrel',side,tick)
        pair = w.pair(wave,plan)
        view = nxt.public(pair)
        baseline = [w.e.HP-sum(c.public.towers[:3]) for c in pair]
        results = []
        for t in DELAY:
            moves = reply(view,t)
            results.append([pc.play(c,moves)-b for c,b in zip(pair,baseline,strict=True)])
        rows.append(dict(wave=wave,view=view,loss=results))
    return rows


def fit(tag,jobs):
    board = {dt:Counter() for dt in DELAY}
    for (i,side),rows in nxt.blocks(OUT/'train',relay.TASKS,tag,train,jobs):
        for tick,r in zip(TRAIN,rows,strict=True):
            d = nxt.append(drill.wave(i,side,0),'barrel',side,tick)
            check(d == data.tuples(r['wave']), '训练时机不同')
            for dt,loss in zip(DELAY,r['loss'],strict=True):
                check(len(loss)==2 and min(loss)>=0, '塔损缺失')
                board[dt].update(groups=1,fail=int(any(loss)),loss=sum(loss))
    dt = min(DELAY, key=lambda t:(board[t]['fail'],board[t]['loss'],abs(47-t),t))
    print('delay',dt,board,flush=True)
    return nxt.freeze(OUT/'policy.json',tag,dict(delay=dt,board={str(k):v for k,v in board.items()}))


def examples(task):
    i,side = task
    previous = data.read(relay.OUT/'exam'/f'{relay.TASKS.index(task):04}.json.gz',relay.stamp())
    check(data.tuples(previous['task'])==task and len(previous['rows'])==len(relay.TESTS),'旧回执错位')
    for n,r in enumerate(previous['rows']):
        d = relay.scenario(i,side,n)
        check(d==data.tuples(r['wave']), '原题不同')
        yield d,r['routes']['keep']
    excluded = {drill.wave(i,side,j).blue for j in range(5)}
    for n,(at,key,other) in enumerate(product(EXTRA,nxt.BARRELS,pc.SIDES)):
        seed = BASE+i*10000+n*2
        while (order:=w.deal(seed,drill.FRONT)) in excluded:
            seed += 100
        excluded.add(order)
        first = drill.wave(i,side,0)._replace(seed=seed+side,blue=order)
        yield nxt.append(first,key,side ^ other,at),None


def exam(task):
    dt = data.read(OUT/'policy.json')['model']['delay']
    rows = []
    for wave,ref in examples(task):
        first = nxt.public(w.pair(w.prefix(wave,1),()))
        plan = relay.opening(model(),first)
        pair = w.pair(wave,plan)
        view = nxt.public(pair)
        before = [w.e.HP-sum(c.public.towers[:3]) for c in pair]
        old, new = nxt.answer(view), reply(view,dt)
        values = nxt.resolve(pair,new)
        initial = values if old==new else nxt.resolve(pair,old)
        if ref:
            check(data.tuples(ref['plan'])==plan and data.tuples(ref['reply'])==old and
                  initial==ref['pair'], '没有复现上轮双席结果')
        rows.append(dict(wave=wave,first=first,view=view,before=before,old=old,reply=new,
                         base=initial,pair=values))
    return rows


def run(jobs=6):
    tag = stamp()
    policy = fit(tag,jobs)
    check(set(TRAIN).isdisjoint((*EXTRA,*relay.TIMES)), '时机泄漏')
    counts = {'old':Counter(),'new':Counter()}
    ids = set()
    for task,rows in nxt.blocks(OUT/'exam',relay.TASKS,tag,exam,jobs):
        i,side = task
        refs = data.read(drill.OUT/'exam'/f'{i:02}-{int(side)}.json.gz',drill.stamp())['rows']
        impact = [v['direct'] for v in refs[0]['pair']]
        for (wave,ref),r in zip(examples(task),rows,strict=True):
            check(wave==data.tuples(r['wave']) and wave.seed not in ids, '题面不同或重复计数')
            ids.add(wave.seed)
            first = w.Public(*data.tuples(r['first']))
            view = w.Public(*data.tuples(r['view']))
            check(first.seen==wave.red[:1] and first.hand==wave.blue[:4] and first.next_card==wave.blue[4]
                  and relay.opening(model(),first)==view.played and view.seen==wave.red, '首波信息不符')
            check(nxt.answer(view)==data.tuples(r['old']) and
                  reply(view,policy['delay'])==data.tuples(r['reply']), '补防信息不符')
            if ref:
                check(ref['pair']==r['base'] and ref['reply']==r['old'],'对照与原回执不同')
            a,b = [[v['loss'] for v in r[key]] for key in ('base','pair')]
            check(r['before']==impact and len(a)==len(b)==2 and all(
                min(x,y)>=z for x,y,z in zip(a,b,impact,strict=True)), '追击前已有额外掉血或缺席')
            counts['old' if ref else 'new'].update(groups=1,previous=int(a==impact),clean=int(b==impact),
                zero=int(not any(b)),more=sum(y>x for x,y in zip(a,b,strict=True)),impact=sum(impact),
                previous_extra=sum(a)-sum(impact),extra=sum(b)-sum(impact),
                cost=nxt.cost(view.played)+nxt.cost(r['reply']))
    print(counts,flush=True)
    data.write(OUT/'verified.json',dict(id=tag,policy=data.sha(OUT/'policy.json'),scores=counts))


if __name__=='__main__':
    run()

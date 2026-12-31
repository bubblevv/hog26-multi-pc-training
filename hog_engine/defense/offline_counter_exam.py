"""Retest the bridge fixes and a delayed counter on held mana and fresh timings."""
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

from . import data, offline_counter as counter, offline_pressure as rule, offline_pressure_exam as base
from . import offline_collect as pc, waves as w
from .offline_options import H, C, L
from .offline_review import check

OUT = counter.OUT


def challenges(n, task):
    start = base.opening(n,task)
    yield from base.challenges(start,task[-1])
    yield from counter.fresh(start,n,task[-1])


def batch(args):
    n, task, models = args
    right = task[-1]
    rows = []
    for topic,wave in challenges(n,task):
        view = w.Public(w.DELAY,w.DELAY,wave.blue[:4],wave.blue[4],wave.mana+375,
                        wave.red[:1],(),(),())
        p,q = [rule.attack(m,view,right) for m in models]
        old = base.resolve(wave,p,models[0])
        if q:
            played = base.resolve(wave,q,models[1]) if q != p else old
            current = dict(plans=[played['plan']]*2,views=[None,None],loss=played['loss'],gain=played['gain'])
        else:
            current = counter.convert(wave,right,models[1])
        rows.append(dict(wave=wave,topic=topic,early=q,old=old,new=current))
    return rows


def after_defense(mana, at, cost, tick):
    """Keep 1/56 milli-elixir units until the read. The cap discards any fraction."""
    available = min(10000*56, mana*56 + at*1000)
    check(0 <= at <= tick and available >= cost*56000, '防守时刻或费用错误')
    return min(10000, (available + (tick-at)*1000)//56 - cost*1000)


def validate(wave, topic, right, models, row):
    check(data.tuples(row['wave']) == wave and topic == row['topic'], '对手脚本不符')
    view = w.Public(w.DELAY,w.DELAY,wave.blue[:4],wave.blue[4],wave.mana+375,wave.red[:1],(),(),())
    p,q = [rule.attack(m,view,right) for m in models]
    old,new = row['old'],row['new']
    check(bool(p) == bool(q) and q == data.tuples(row['early']) and p == data.tuples(old['plan'][:-1]),
          '更新落点时改变了留费判断')
    check(all(len(new[k]) == 2 for k in ('plans','views','loss','gain')), '缺少席位')
    for j in (0,1):
        plan = data.tuples(new['plans'][j])
        check(plan[:len(q)] == q and plan[len(q)] == tuple(old['plan'][-1]), '首手或补防变化')
        if q:
            check(len(plan) == len(q)+1, '先攻不能再下猪')
            continue
        check(plan[0][1] == rule.COUNTERS[topic], '先防动作错误')
        seen = new['views'][j]
        if seen is None:
            check(len(plan) == 1, '没有观察就反打')
            continue
        tick,held,draw,balance = seen
        spent = plan[0][1]
        check(set(held) == set(wave.blue[:5])-{spent} and draw == wave.blue[5], '出牌后的手牌不符')
        check(balance == after_defense(wave.mana, plan[0][0], w.COST[spent], tick), '实际回费不同')
        follow = counter.counter(models[1],wave.red,right,held,balance,tick,spent,True)
        check(follow == plan[1:], '不能由当时公开信息复现反打')
        if follow:
            keep = L if spent == C else C
            check(balance >= 1000*(w.COST[H]+w.COST[keep]) and keep in held, '没有保留另一张解牌')


def score(rows):
    def stats(k):
        pair = [r[k] for r in rows]
        return dict(zero=sum(not max(m['loss']) for m in pair),
                    hit_both=sum(min(m['gain'])>0 for m in pair),
                    clean_hit=sum(min(m['gain'])>0 and not max(m['loss']) for m in pair),
                    gain=sum(sum(m['gain']) for m in pair), loss=sum(sum(m['loss']) for m in pair),
                    cost_seats=sum(sum(w.COST[a[1]] for a in p) for m in pair
                                   for p in (m['plans'] if k=='new' else [m['plan']]*2)))
    pairs = [(r['old'],r['new']) for r in rows]
    return dict(pairs=len(rows),old=stats('old'),new=stats('new'),
                worse_loss=sum(b>a for x,y in pairs for a,b in zip(x['loss'],y['loss'],strict=True)),
                worse_gain=sum(b<a for x,y in pairs for a,b in zip(x['gain'],y['gain'],strict=True)),
                lost_clean_hits=sum(bool(min(x['gain'])) and not max(x['loss']) and
                                    (not min(y['gain']) or bool(max(y['loss']))) for x,y in pairs),
                missed=[r['wave'][0] for r in rows if max(r['new']['loss']) or not min(r['new']['gain'])])


def audit(out, jobs=6):
    paths = (rule.OUT/'policy.json',out/'policy.json')
    old_score = data.read(rule.OUT/'verified.json')
    check(data.read(paths[1])['source'] == data.sha(paths[0]) == old_score['policy'], '模型来源不符')
    models = [data.read(p)['model'] for p in paths]
    stamp = data.signature(Path(__file__), *(Path(m.__file__) for m in (rule,base,pc,counter)), *paths)
    tasks = list(product(range(len(rule.CELLS)),range(len(base.HANDS)),base.MANA,pc.SIDES))

    def path(n):
        return out/'checked'/f'{n:03}.json.gz'

    todo = [(n,t,models) for n,t in enumerate(tasks) if not path(n).exists()]
    print('paired',len(todo),'remaining blocks',flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for n,(args,rows) in enumerate(zip(todo,pool.map(batch,todo),strict=True),1):
                data.write(path(args[0]),dict(id=stamp,rows=rows))
                if n%24==0:
                    print(n,len(todo),flush=True)
    seen = set()
    fixed,fresh = [],[]
    for n,t in enumerate(tasks):
        rows = data.read(path(n),stamp)['rows']
        initial = out/'exam'/f'{n:03}.json.gz'
        if initial.exists():
            check(data.read(initial)['rows'] == rows, '修正回费校验前后的实战回执不同')
        ref = data.read(rule.OUT/'exam'/f'{n:03}.json.gz',old_score['id'])['rows']
        for j, ((topic,wave),row) in enumerate(zip(challenges(n,t),rows,strict=True)):
            check(wave.seed not in seen, '重复计分')
            seen.add(wave.seed)
            validate(wave,topic,t[-1],models,row)
            if j < len(ref):
                check(row['old'] == ref[j]['results'][0] and row['wave'] == ref[j]['wave'], '旧版未复现')
                fixed.append(row)
            else:
                fresh.append(row)
    result = dict(id=stamp,models=list(map(data.sha,paths)))
    for name,split in (('paired',fixed), ('fresh',fresh)):
        result[name] = score(split)
        for k,early in (('early',True),('delayed',False)):
            result[name][k] = score([r for r in split if bool(r['early'])==early])
        print(name,{k:v for k,v in result[name].items() if k not in ('early','delayed','missed')},flush=True)
    data.write(out/'verified.json',result)
    return result


if __name__ == '__main__':
    audit(OUT)

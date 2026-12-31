"""Recompute old and held-out challenges after the Balloon timing fit, with both seats."""
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

from . import data, offline_collect as pc, offline_counter as prior, offline_counter_exam as old
from . import offline_transition as transition, offline_pressure as rule, offline_pressure_exam as base
from . import offline_push as push, offline_push_fit as fit, offline_options as op, waves as w
from .offline_review import check

OUT = transition.OUT
TEST = (41, 54, 69, 97)
MANA = (5050, 5600, 5950, 6700, 8000, 9400)


def extra(n, task):
    i, h, mana, right = task
    start = base.opening(2000+n, (i,h,MANA[base.MANA.index(mana)],right))
    start = start._replace(seed=1946000000+n*100)
    for j, (t,topic,other) in enumerate(product(TEST, rule.COUNTERS, pc.SIDES)):
        _, *args = op.wave(topic,right ^ other,(),0).red[0]
        yield topic, start._replace(seed=start.seed+j, red=(*start.red,(t,*args)))


def all_waves(n, task):
    for tag, script in (('paired',base.challenges(base.opening(n,task),task[-1])),
                        ('previous',prior.fresh(base.opening(n,task),n,task[-1])),
                        ('fresh',extra(n,task))):
        for topic, wave in script:
            yield tag, topic, wave


def opening(wave, right, model):
    public = w.Public(w.DELAY, w.DELAY, wave.blue[:4], wave.blue[4],
                      min(10000,wave.mana+375), wave.red[:1], (), (), ())
    attack = rule.attack(model,public,right)
    check(attack is not None, '未识别炮位')
    return attack


def batch(args):
    n, task, model, previous = args
    right = task[-1]
    rows = []
    for tag, topic, wave in all_waves(n,task):
        attack = opening(wave,right,model)
        row = dict(wave=wave, topic=topic, early=attack, new=transition.resolve(wave,right,model,attack))
        if tag == 'fresh':
            if attack:
                p = base.resolve(wave, attack, previous)
                row['old'] = dict(plans=[p['plan']]*2, loss=p['loss'], gain=p['gain'])
            else:
                row['old'] = prior.convert(wave,right,previous)
        rows.append(row)
    return rows


def validate(row, wave, topic, right, model):
    check(wave == data.tuples(row['wave']) and row['topic'] == topic, '牌序或威胁不同')
    attack = opening(wave,right,model)
    check(data.tuples(row['early']) == attack, '提前读取对方脚本')
    result = row['new']
    check(all(len(result[k]) == 2 for k in ('plans','views','loss','gain')), '席位缺失')
    check(all(type(v) is int and 0<=v<=w.e.HP for v in result['gain']+result['loss']), '伤害不合法')
    t = wave.red[1][0] + w.DELAY
    held = tuple(k for k in wave.blue[:4] if k not in {m[1] for m in attack})
    balance = min(10000,wave.mana+t*1000//56-1000*sum(w.COST[m[1]] for m in attack))
    public = w.Public(t, t, held, None, balance, wave.red, attack, (), ())
    defense = rule.defend(model,public)
    check(defense and defense[0][1] == rule.COUNTERS[topic], '未按来牌和费用选防守')
    for plan, view in zip(result['plans'],result['views'],strict=True):
        plan = data.tuples(plan)
        if attack or view is None:
            check(view is None and plan == attack+defense, '无观察反打或防守变化')
            continue
        at, k, *_ = defense[0]
        tick, hand, draw, mana = view
        check(set(hand) == set(wave.blue[:5])-{k} and draw == wave.blue[5], '清场后手牌不符')
        check(at<tick and (tick-at-1)%4 == 0 and
              mana == old.after_defense(wave.mana, at, w.COST[k], tick), '反打时钟或圣水不符')
        follow = transition.respond(model,wave.red,right,view,k,True)
        check(follow and plan == defense+follow, '反打无法复现')


def score(rows):
    def summarize(key):
        vals = [r[key] for r in rows]
        return dict(zero=sum(not max(v['loss']) for v in vals),
                    clean=sum(not max(v['loss']) and min(v['gain'])>0 for v in vals),
                    gain=sum(sum(v['gain']) for v in vals), loss=sum(sum(v['loss']) for v in vals),
                    spent_seats=sum(w.COST[m[1]] for v in vals for p in v['plans'] for m in p))
    def changes(metric):
        return [a-b for r in rows for a,b in zip(r['new'][metric],r['old'][metric],strict=True)]
    return dict(pairs=len(rows), old=summarize('old'), new=summarize('new'),
                hurt=sum(d>0 for d in changes('loss')), reduced_gain=sum(d<0 for d in changes('gain')),
                fewer_clean=sum(bool(min(r['old']['gain'])) and not max(r['old']['loss']) and
                                (bool(max(r['new']['loss'])) or not min(r['new']['gain'])) for r in rows),
                misses=[r['wave'][0] for r in rows if max(r['new']['loss']) or not min(r['new']['gain'])])


def audit(out=OUT, jobs=6):
    model = transition.train(out,jobs)
    previous = data.read(transition.FILE)['model']
    stamp = data.signature(Path(__file__),*(Path(m.__file__) for m in
                           (prior, old, transition, pc, rule, base, push, fit, op)),out/'policy.json',transition.FILE)
    tasks = list(product(range(len(rule.CELLS)),range(len(base.HANDS)),base.MANA,pc.SIDES))

    def path(n):
        return out/'exam'/f'{n:03}.json.gz'

    todo = [(n,t,model,previous) for n,t in enumerate(tasks) if not path(n).exists()]
    print('paired blocks remaining',len(todo),flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for count, (args, rows) in enumerate(zip(todo,pool.map(batch,todo),strict=True),1):
                data.write(path(args[0]),dict(id=stamp,rows=rows))
                if count%18 == 0:
                    print(count, len(todo), flush=True)
    parent = data.read(prior.OUT/'verified.json')
    check(parent['models'][1]==data.sha(transition.FILE),'起点变化')
    result = dict(id=stamp, policy=data.sha(out/'policy.json'), source=data.sha(transition.FILE))
    splits = {k:[] for k in ('paired','previous','fresh')}
    ids = set()
    for n,t in enumerate(tasks):
        rows = data.read(path(n),stamp)['rows']
        ref = iter(data.read(prior.OUT/'checked'/path(n).name,parent['id'])['rows'])
        for (tag,topic,wave),row in zip(all_waves(n,t),rows,strict=True):
            check(wave.seed not in ids, '重复计分')
            ids.add(wave.seed)
            validate(row,wave,topic,t[-1],model)
            if tag != 'fresh':
                origin = next(ref)
                check(origin['wave']==row['wave'] and origin['early']==row['early'], '旧起手或先攻变化')
                row['old'] = origin['new']
            splits[tag].append(row)
        check(next(ref,None) is None, '旧样本缺测')
    for tag, rows in splits.items():
        result[tag] = score(rows)
        print(tag, {k:v for k,v in result[tag].items() if k!='misses'},flush=True)
        for key in rule.COUNTERS:
            result[tag][key] = score([r for r in rows if r['topic']==key])
    data.write(out/'verified.json',result)
    return result


if __name__ == '__main__':
    audit()

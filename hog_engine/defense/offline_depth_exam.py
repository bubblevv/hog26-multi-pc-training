"""Verify the PC escort policy without giving it the defender, Barrel or deck tail."""
from collections import Counter, defaultdict
from pathlib import Path

from . import data, offline_depth_trials as trials, offline_angle_exam as prior
from . import offline_escort_depth as depth, offline_escort_guard as guard
from . import offline_escort as escort, offline_next_wave as nxt, waves as w
from .offline_review import check

OUT = trials.OUT
NAMES = (*prior.NAMES, 'unseen', 'crossed')


def stamp():
    return data.signature(Path(__file__), Path(trials.__file__), Path(depth.__file__),
                          depth.OUT/'policy.json', guard.OUT/'policy.json', prior.OUT/'verified.json')


def validate_splits():
    other = (*escort.DROPS, *guard.old.TEST, *prior.prev.NEW, *prior.THIRD)
    used = {t for t, _ in other} | set(depth.TICKS) | set(depth.late.TIMES)
    check(not used.intersection(t for t, _ in trials.NEW), '新增时机已见')
    check(not set(other).intersection(trials.LATE), '晚拦截换格重复')
    check(not set(trials.BARRELS).intersection((*guard.TRAIN, *prior.prev.BUCKETS,
                                               *prior.TIMES, 173, 241)), '接桶时间重复')
    check(data.read(prior.OUT/'verified.json',prior.stamp())['policy'] ==
          data.sha(prior.aim.OUT/'policy.json'), '基线版本改变')
    check(data.read(depth.OUT/'policy.json',depth.stamp())['model'] == depth.model(),
          '训练结果有误')


def split(task, d):
    if task[0] < 3:
        return prior.NAMES[task[0]]
    if d.red and d.red[0][0] in {t for t, _ in trials.LATE}:
        return 'crossed'
    return 'unseen'


def receipt(folder, index, version, task):
    doc = data.read(folder/'parts'/f'{index:04}.json.gz', version)
    check(data.tuples(doc['task']) == task, '分块次序错误')
    return doc['rows']


def baseline(task, d, r):
    if task[0] == 3:
        return r['rows'][1]
    old = receipt(prior.OUT, prior.TASKS.index(task), prior.stamp(), task)
    check(data.tuples(old['wave']) == d, '对照牌序不一致')
    return old['rows'][0]


def visible(raw, wave, plan):
    v = w.Public(*data.tuples(raw))
    check(v.seen == wave.red and v.played == plan and plan[-1][0] < v.seen[-1][0]
          and v.tick == v.seen[-1][0] + w.DELAY and not v.units and not v.towers,
          '出牌不匹配，或策略读到了额外信息')
    return v


def inspect(task, d, row, policy, answer=guard.defend):
    lag = prior.lag(d)
    first = policy.start(task[1][2], lag)
    plan = data.tuples(row['plan'])
    hits = ()
    if d.red:
        v = visible(row['view'], d, first)
        follow = policy.reinforce(v, lag)
        check(follow is not None and plan == first + follow, '没有根据可见守军选招')
        hits = tuple(escort.hit_count(s['gain']) for s in row['isolated'])
        check(len(hits) == 2, '单波缺席')
    else:
        check(plan == first and row['view'] is None and row['isolated'] is None, '预读空路')
    rows = []
    for wave,a in zip(trials.waves(task,d),row['answers'],strict=True):
        v = visible(a['view'],wave,plan)
        p = data.tuples(a['defense'])
        check(data.tuples(a['wave']) == wave and p is not None and answer(v) == p and
              len(a['pair']) == 2, '防守与现场不符或缺席')
        rows.append((plan+p,a['pair']))
    return hits, rows


def score(task, d, route, base, totals, misses, ids):
    hits, answers = route
    old, control = base
    if hits:
        totals.update(isolated=1, hog_both=int(min(hits)>0), old_both=int(min(old)>0),
                      hits=sum(hits), old_hits=sum(old),
                      fewer_hits=sum(a<b for a,b in zip(hits,old)),
                      extra_hits=sum(a>b for a,b in zip(hits,old)))
        if not min(hits):
            misses.append(dict(task=task, isolated=hits))
    for z,(wave,(p,pair),(q,before)) in enumerate(zip(trials.waves(task,d),answers,control,strict=True)):
        check(wave.seed not in ids, '复用题号')
        ids.add(wave.seed)
        s = guard.report(p,pair)
        s.update(old_zero=int(not any(v['loss'] for v in before)),
                 old_loss=sum(v['loss'] for v in before),old_cost=nxt.cost(q),
                 old_damage=sum(v['gain'] for v in before),
                 more=sum(x['gain']>y['gain'] for x,y in zip(pair,before)),
                 less=sum(x['gain']<y['gain'] for x,y in zip(pair,before)),
                 worse=sum(x['loss']>y['loss'] for x,y in zip(pair,before)),
                 improved=sum(x['loss']<y['loss'] for x,y in zip(pair,before)),
                 dearer=int(nxt.cost(p)>nxt.cost(q)))
        totals.update(s)
        if not s['zero']:
            misses.append(dict(task=task,z=z,seed=wave.seed,loss=[v['loss'] for v in pair]))


def run():
    validate_splits()
    counts = defaultdict(Counter)
    ids, misses, actions = set(), [], {}
    for task,r in trials.records():
        d = trials.deal(task)
        check(data.tuples(r['wave']) == d and len(r['rows']) == 1+int(task[0]==3),
              '验收样本错误')
        side = task[1][2]
        public = (tuple(sorted(d.blue[:4])),d.blue[4],d.mana,side)
        first = depth.start(side,prior.lag(d))
        check(actions.setdefault(public,first) == first, '相同起手提前换招')
        route = inspect(task,d,r['rows'][0],depth)
        base = inspect(task,d,baseline(task,d,r),prior.aim)
        score(task,d,route,base,counts[split(task,d)],misses,ids)
    former = data.read(prior.OUT/'verified.json',prior.stamp())['scores']
    for name in prior.NAMES:
        for key,new in (('zero','old_zero'),('loss','old_loss'),('hits','old_hits'),
                        ('cost','old_cost'),('damage','old_damage'),('hog_both','old_both')):
            check(counts[name][new] == former[name][key], '对照未对齐')
    check([counts[name]['groups'] for name in NAMES] == [624,3744,3264,2496,1536]
          and len(ids) == 11664 and len(actions) == 6, '覆盖不足')
    for name in NAMES:
        print(name, dict(counts[name]))
    print('misses',len(misses),misses[:3])
    data.write(OUT/'verified.json',dict(id=stamp(), trials=trials.stamp(), scores=counts,
                                        misses=misses,policy=data.sha(depth.OUT/'policy.json')))


if __name__ == '__main__':
    run()

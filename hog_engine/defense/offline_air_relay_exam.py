"""Six possible follow-ups per observed prefix, plus a separate no-pressure timeout."""
from collections import Counter
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_air_relay as relay, offline_collect as pc, offline_lessons as lessons
from . import offline_next_wave as nxt, waves as w
from .offline_options import H
from .offline_review import check

OUT = relay.OUT/'exam'
TASKS = tuple(product(range(120),pc.SIDES,range(len(relay.TEST))))


def stamp():
    return data.signature(Path(__file__),Path(relay.__file__),relay.OUT/'policy.json',
                          relay.budget.OUT/'policy.json',relay.air.OUT/'policy.json',Path(nxt.__file__),
                          Path(relay.budget.__file__),Path(relay.air.__file__),Path(pc.__file__),
                          Path(lessons.__file__),Path(relay.op.__file__))


@lru_cache(maxsize=1)
def model():
    return data.read(relay.OUT/'policy.json',relay.stamp())['model']


def scenario(j,side,phase):
    d,at = relay.wave(j,side,phase,False)
    return d._replace(seed=1963000000+phase*20000+j*100+side*10),at


def timeout(cases,plan,side):
    rows = []
    for c in cases:
        c.b.load(c.snapshot)
        for action in plan:
            lessons.deploy(c,action)
        s = pc.advance(c,relay.SILENT)
        check(not w.threats(s,c.foe),'对手仍有威胁')
        v = pc.observe(c,s)
        rows.append((v, relay.counter(v[0],v[1],v[3],(),side)))
    check(rows[0]==rows[1], '等待后两边的手牌或费用不同')
    return rows[0]


def quiet(d,prior,now,fast,side):
    pair = w.pair(d,prior)
    now,fast = now[len(prior):],fast[len(prior):]
    obs,extra = timeout(pair,now,side)
    values = nxt.resolve(pair,now+extra)
    usual = values if now==fast else nxt.resolve(pair,fast)
    return dict(obs=obs,extra=extra,pair=values,base=usual)


def trial(task):
    j,side,phase = task
    d,at = scenario(j,side,phase)
    obs,v = relay.opening(d,side)
    now = v.played+relay.attack(v,model())
    fast = v.played+relay.air.offense(v,side)
    check(max(now[-1][0],fast[-1][0])<at,'先攻尚未执行')
    rows = []
    for n in range(len(relay.FOLLOW)):
        full = relay.incoming(d,at,n)
        active = relay.fight(full,now,side)
        baseline = active if now==fast else relay.fight(full,fast,side)
        rows.append(dict(wave=full,current=active,base=baseline))
    return dict(wave=d,obs=obs,view=v,now=now,fast=fast,rows=rows,
                quiet=quiet(d,v.played,now,fast,side))


def verify(tag,jobs):
    table = {}
    total = Counter()
    quiet_stats = Counter()
    seen = set()
    misses = []
    for task,r in nxt.blocks(OUT,TASKS,tag,trial,jobs):
        j,side,phase = task
        d,at = scenario(j,side,phase)
        v = relay.audit_start(d,side,r)
        now = v.played+relay.attack(v,model())
        fast = v.played+relay.air.offense(v,side)
        check((now,fast)==(data.tuples(r['now']),data.tuples(r['fast'])) and
              len(r['rows'])==len(relay.FOLLOW), '进攻或追击数量变化')
        check(at not in relay.TRAIN_AT and d.red[1][0]!=110,'追击时机与训练重合')
        for n,q in enumerate(r['rows']):
            full = relay.incoming(d,at,n)
            check(data.tuples(q['wave'])==full and full.seed not in seen,'重复计分或未对齐')
            seen.add(full.seed)
            cur = relay.audit_result(full,now,side,q['current'])
            old = relay.audit_result(full,fast,side,q['base'])
            delta = Counter(cur)
            for name,value in old.items():
                delta['old_'+name] = value
            for a,b in zip(q['current']['pair'],q['base']['pair'],strict=True):
                delta['more_loss'] += int(a['loss']>b['loss'])
                delta['less_gain'] += int(a['gain']<b['gain'])
            if not cur['hit']:
                misses.append(full.seed)
            total.update(delta)
            for label in (relay.branch(v),relay.FOLLOW[n][0],f't{at}'):
                table.setdefault(label,Counter()).update(delta)
        s = r['quiet']
        t,hand,preview,mana = data.tuples(s['obs'])
        extra = relay.counter(t,hand,mana,(),side)
        check(t==relay.SILENT and extra==data.tuples(s['extra']) and
              sum(m[1]==H for m in now+extra)==1 and len(s['pair'])==len(s['base'])==2,
              '无追击反打未执行')
        quiet_stats.update(groups=1,waited=int(bool(extra)),
                           hit=int(all(not v['loss'] and v['gain'] for v in s['pair'])),
                           old_hit=int(all(not v['loss'] and v['gain'] for v in s['base'])),
                           damage=sum(v['gain'] for v in s['pair']),
                           old_damage=sum(v['gain'] for v in s['base']))
    print(total,quiet_stats,'misses',len(misses),misses[:6],flush=True)
    data.write(OUT/'verified.json',dict(id=tag,policy=data.sha(relay.OUT/'policy.json'),total=total,
               scores=table,quiet=quiet_stats,misses=misses))


def run(jobs=8):
    relay.fit(relay.stamp(),jobs)
    verify(stamp(),jobs)


if __name__=='__main__':
    run()

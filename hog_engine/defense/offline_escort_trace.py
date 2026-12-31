"""Attribute individual hits in the old same-lane failures. No frames are saved."""
from collections import Counter
from pathlib import Path

from . import data, offline_escort_recheck as exam, offline_escort_exam as old
from . import offline_lessons as lessons, waves as w
from .offline_review import check


def trace(case,p):
    case.b.load(case.snapshot)
    ids = {n:k for k,n in w.e.keys().items()}
    steps = {m[0]:m for m in p}
    s = case.state()
    check(sum(s['players'][case.seat]['tower_hp'])==w.e.HP,'来桶前已受伤')
    result = []
    while w.threats(s,case.foe) or steps:
        t = s['tick']-w.START
        check(t<1000,'超过结算范围')
        if t in steps:
            lessons.deploy(case,steps.pop(t))
        else:
            case.b.step([],1)
        after = case.state()
        for u in s['entities']:
            if u[1]!=case.seat or u[4]<0:
                continue
            loss = u[7]-after['players'][case.seat]['tower_hp'][u[4]]
            if loss>0:
                targets = [ids[enemy[3]] for enemy in s['entities'] if enemy[1]==case.foe
                           and enemy[4]<0 and enemy[7]>0 and enemy[15]==u[0]]
                # Melee units can acquire the tower and strike in the same tick.
                # Record their post-step attack state, not only the former target.
                attacking = [ids[e[3]] for e in after['entities'] if e[1]==case.foe
                             and e[4]<0 and e[15]==u[0] and e[16]==2]
                result.append(dict(t=t+1,tower=u[4],loss=loss,targeting=sorted(targets),
                                   attacking=sorted(attacking)))
        s = after
    return result


def run():
    tag = exam.stamp()
    missed = set(data.read(old.OUT/'verified.json',old.stamp())['misses'])
    rows,labels = [],Counter()
    for i,task in enumerate(old.TASKS):
        d = old.setup(task)
        for k in range(4):
            wave = old.bucket(d,task[1],task[2],k)
            if wave.seed not in missed:
                continue
            r = data.read(exam.OUT/'parts'/f'{i:04}.json.gz',tag)['rows']
            route = r['rows'][exam.select(d)['previous'][0]]
            a = route['answers'][k]
            v = w.Public(*data.tuples(a['view']))
            check(v.seen==wave.red and v.played==data.tuples(route['plan']),'题面变更')
            cases = w.pair(wave,v.played)
            lines = []
            for p,pair in exam.resolve(v,a):
                hits = [trace(c,p) for c in cases]
                check([sum(h['loss'] for h in q) for q in hits]==[s['loss'] for s in pair],
                      '逐刻塔损合计有误')
                lines.append(dict(plan=p,hits=hits))
            for seat in lines[0]['hits']:
                for h in seat:
                    candidates = set(h['attacking'] or h['targeting'])
                    check(len(candidates)==1,'存在不止一种攻击来源')
                    labels[(h['loss'],tuple(sorted(candidates)))]+=1
            rows.append(dict(wave=wave,prior=v.played,lines=lines))
    check({r['wave'].seed for r in rows}==missed,'漏查旧题')
    print(len(rows),labels,flush=True)
    data.write(exam.OUT/'verified_hits.json',dict(id=data.signature(Path(__file__),exam.OUT/'verified.json'),
                                                 labels=[(*k,v) for k,v in labels.items()],rows=rows))


if __name__=='__main__':
    run()

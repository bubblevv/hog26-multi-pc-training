"""Recheck RG delays against the frozen refill policy on three disjoint seed bands."""
from collections import Counter
from functools import lru_cache
from itertools import product
from pathlib import Path
import random

from . import data, offline_collect as pc, offline_exam as exam, offline_refills as player
from . import offline_next_wave as nxt, offline_refit as refit, offline_refill_exam as prev
from . import offline_royal_delay as delay, offline_policy as policy, waves as w
from .offline_review import check

OUT = delay.OUT
FRESH = 1971000000
TASKS = tuple(product(('royal',),range(70),pc.SIDES))


def stamp():
    return data.signature(Path(__file__),*(Path(m.__file__) for m in
        (pc,exam,player,nxt,refit,prev,delay,policy)),delay.OLD,OUT/'policy.json',prev.OUT/'verified.json')


@lru_cache(maxsize=1)
def new_model():
    return data.read(OUT/'policy.json',delay.stamp())['model']


def deals(task):
    # Re-evaluate the full RG bank, the previous shuffled subset, and
    # one new order of the front hand on every RG deal.
    yield from prev.deals(task)
    for d in exam.deals(*task):
        head = list(d.blue[:4])
        seed = FRESH+d.seed-exam.BASE
        rng = random.Random(seed//100)
        earlier = list(head)
        random.Random((prev.FRESH+d.seed-exam.BASE)//100).shuffle(earlier)
        if earlier==head:
            earlier.reverse()
        while tuple(head)==d.blue[:4] or head==earlier:
            rng.shuffle(head)
        yield d._replace(blue=tuple(head)+d.blue[4:],seed=seed)


def trial(task):
    prior,base = prev.models()
    current = new_model()
    rows = []
    for d in deals(task):
        seats = []
        for c in w.pair(d,()):
            a,b = (player.respond(m,base,c.public) for m in (prior,current))
            old = exam.execute(c,a)
            new = old if b==a else exam.execute(c,b)
            seats.append((old,new))
        results = []
        for u,v in zip(*seats,strict=True):
            check(all(u[k]==v[k] for k in ('views','plan','cost')),'换边不同')
            results.append(dict(u,loss=[u['loss'],v['loss']]))
        rows.append(dict(wave=d,results=results))
    return rows


def run(jobs=8):
    tag = stamp()
    prior,base = prev.models()
    current = new_model()
    old = data.read(prev.OUT/'verified.json',prev.stamp())
    check(current['air']==prior['air'] and current.keys()==prior.keys() and
          old['models'][1]==data.sha(delay.OLD),'非皇巨分支变化')
    groups = dict(paired=[],prior_shuffle=[],fresh=[])
    used = set()
    hits,misses = [],[]
    for task,rows in nxt.blocks(OUT/'exam',TASKS,tag,trial,jobs):
        index = prev.TASKS.index(task)
        former = data.read(prev.OUT/'exam'/f'{index:04}.json.gz',old['id'])
        check(data.tuples(former['task'])==task,'第五轮题面未对齐')
        historical = {r['wave'][0]:r for r in former['rows']}
        for d,row in zip(deals(task),rows,strict=True):
            check(data.tuples(row['wave'])==d and d.seed not in used,'重复起手或更换队列')
            used.add(d.seed)
            a,b = row['results']
            prev.audit(d,a,prior,base)
            prev.audit(d,b,current,base)
            check(policy.safe((b['plan'],b['loss']),(a['plan'],a['loss'])),'原席或换边退步')
            name = 'fresh' if d.seed>=FRESH else 'prior_shuffle' if d.seed>=prev.FRESH else 'paired'
            if name!='fresh':
                ref = historical.pop(d.seed)
                check(ref['wave']==row['wave'] and ref['results'][1]==a,'第五轮无法复现')
            groups[name].append(row)
            if name=='paired' and a['loss']!=b['loss']:
                hits.append(row)
            if max(b['loss']):
                misses.append(d.seed)
        check(not historical,'缺少上轮回执')
    scores = {k:refit.summary(g) for k,g in groups.items()}
    check(scores['paired']['old']==old['topics']['royal']['paired']['new'] and
          scores['prior_shuffle']['old']==old['topics']['royal']['fresh']['new'] and
          scores['fresh']['pairs']==3360,'缺少原题或抽查')
    total = Counter(old['paired']['new'])
    total.subtract(scores['paired']['old'])
    total.update(scores['paired']['new'])
    result = dict(id=tag,models=[data.sha(delay.OLD),data.sha(OUT/'policy.json')],
        scores=scores,combined=dict(pairs=16800,replayed=3360,reused=13440,**total),misses=misses)
    print(scores,result['combined'],len(misses),flush=True)
    data.write(OUT/'improved.json.gz',dict(id=tag,rows=hits))
    data.write(OUT/'verified.json',result)


if __name__=='__main__':
    run()

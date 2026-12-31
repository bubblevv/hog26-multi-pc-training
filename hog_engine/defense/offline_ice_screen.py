"""Screen every clean single Cannon against two-front pressure, without knowing the Barrel."""
from functools import lru_cache
from itertools import product
from pathlib import Path

from . import data, offline_ice_hog as ice, offline_ice_pairs as pairs
from . import offline_next_wave as nxt, waves as w
from .offline_options import C, E, S
from .offline_review import check

OUT = pairs.OUT/'screen'
BASE = 1990000000
GAPS = (15,20)


@lru_cache(None)
def cannons(x):
    # The earlier top 32 report truncates the outer lane. Read the full table.
    plans = []
    tag = ice.stamp()
    for n,(branch,lane,i) in enumerate(ice.TASKS):
        if branch or lane!=x:
            continue
        doc = data.read(ice.OUT/'train'/f'{n:04}.json.gz',tag)
        check(data.tuples(doc['task'])==(0,x,i),'炮位训练分片不符')
        for p,r in zip(ice.PLANS[0][i:i+ice.SIZE],doc['rows'],strict=True):
            if len(r)==6 and all(len(pair)==2 and not any(v[0] for v in pair) for pair in r):
                plans.append(p[0])
    check(len(plans)==ice.model()[f'0/{x}']['clean'],'单炮候选缺失')
    return tuple(plans)


def tasks():
    return tuple((x,c) for x in ice.LANES for c in cannons(x))


def stamp():
    return data.signature(Path(__file__),Path(pairs.__file__),Path(ice.__file__),
                          Path(nxt.__file__),Path(ice.lessons.__file__),ice.OUT/'policy.json')


def defenses(k):
    # The side of each placement is relative to the first push.
    if k<2:
        for t,u in ((21,26),(21,33),(22,29),(24,29),(21,25),(23,26),(27,32),(21,38)):
            for x in (3,):
                for y in (8,9,10):
                    yield (t,S,x,4),(u,E,x,y)
        for t in (26,30,33,36,38,40):
            for x,y in ((3,8),(3,4),(2,4),(4,4),(3,9)):
                yield (t,S,x,y),
    else:
        for t,k0,x,y in ((27,E,1,6),(33,S,1,2),(31,S,2,3),(25,E,1,6),(37,S,1,2)):
            yield (t,k0,x,y),


def field(x,c,delay,k,side,gap,seed):
    d = pairs.wave((x,0,k),side,gap,delay,seed)
    p = ice.action((c,),gap,side)
    cases = w.pair(d,p)
    return nxt.public(cases),cases


def evaluate(v,cases,p):
    plan = ice.action(p,v.seen[-1][0],v.seen[-1][3]>8)
    if not ice.lessons.available(v,plan):
        return None
    try:
        return tuple(row['loss'] for row in nxt.resolve(cases,plan))
    except w.Rejected:
        return None


def sample(task):
    x,c = task
    result = []
    for i,(delay,k) in enumerate(product(pairs.TIMES,range(4))):
        v,cases = field(x,c,delay,k,False,GAPS[0],BASE+tasks().index(task)*100+i)
        losses = [evaluate(v,cases,p) for p in defenses(k)]
        result.append(losses)
    return result


def run(jobs=10):
    tag = stamp()
    rows = []
    for task,vals in nxt.blocks(OUT/'train',tasks(),tag,sample,jobs):
        summary = []
        for i,scores in enumerate(vals):
            best = min((max(v),sum(v),nxt.cost(p),p) for p,v in
                       zip(defenses(i%4),scores,strict=True) if v is not None)
            summary.append(best[0])
        rows.append((sum(v>0 for v in summary),sum(summary),task,summary))
    for row in sorted(rows):
        print(*row,flush=True)
    data.write(OUT/'scores.json',dict(id=tag,rows=sorted(rows)))


if __name__=='__main__':
    run()

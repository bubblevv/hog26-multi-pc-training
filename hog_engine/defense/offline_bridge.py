"""Fit one pre-commitment per Cannon cell against a range of potential mirror Hogs."""
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

from . import data, offline_transition as change, offline_pressure as rule, offline_push as push
from . import offline_pressure_exam as base, offline_collect as pc, offline_push_fit as fit, waves as w
from .offline_options import H,C,L,I
from .offline_review import check

OUT = change.OUT/'bridge'
CELL = (7,20)
INDEX = rule.CELLS.index(CELL)
HELD = (40,43,47,51,65,68,72,80,83,91,96,101)
TRAIN = tuple(t for t in range(31,99) if t not in HELD)
POLICY = change.OUT/'policy.json'


def candidates():
    rows = data.read(rule.OUT/'train'/f'{INDEX}.json')['rows']
    return [((t,H,*r['plan'][0][2:]),) for r in rows if r['other'] and
            all(s['hits'] for s in r['results']) for t in (21,24,27,30)]


def trial(args):
    j, plan, model = args
    gains = []
    hits = []
    for right in pc.SIDES:
        seed = 1949000000+j*1000+int(right)*200
        wave = w.Wave(seed,w.deal(seed,(H,C,L,I)),7602,(push.cue(CELL,right),))
        p = push.mirror(plan,right)
        hits.extend(fit.probe(c,p,not right) for c in w.pair(wave,()))
        for t in TRAIN:
            red = (*wave.red,(t,'hog-rider','base',3 if right else 14,17))
            sim = base.resolve(wave._replace(seed=seed+t,red=red),p,model)
            gains.append([sim['loss'],sim['gain']])
    return dict(plan=plan,solo=hits,scores=gains)


def summarize(row):
    gain=[x for _,pair in row['scores'] for x in pair]
    return dict(plan=row['plan'], loss=sum(sum(a) for a,b in row['scores']),
                miss=sum(not min(b) for a,b in row['scores']), minimum=min(gain), total=sum(gain),
                solo=min(s['gain'] for s in row['solo']), bypass=all(s['hits'] for s in row['solo']))


def train(out=OUT,jobs=5):
    model=data.read(POLICY)['model']
    stamp=data.signature(Path(__file__),POLICY,*(Path(m.__file__) for m in (pc,change,rule,push,base,fit)),
                         rule.OUT/'train'/f'{INDEX}.json')
    tasks=[(n,p,model) for n,p in enumerate(candidates())]
    def path(j):
        return out/'train'/f'{j:02}.json.gz'
    todo=[t for t in tasks if not path(t[0]).exists()]
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for t,row in zip(todo,pool.map(trial,todo),strict=True):
                data.write(path(t[0]),dict(id=stamp,**row))
    table=[]
    for j,p,_ in tasks:
        r=data.read(path(j),stamp)
        check(p==data.tuples(r['plan']) and len(r['scores'])==len(TRAIN)*2 and len(r['solo'])==4,
              '过桥策略训练缺测')
        table.append(summarize(r))
    src=model['attack'][str(INDEX)][0]
    old=next(r for r in table if r['plan']==src)
    eligible=[r for r in table if not r['loss'] and r['bypass'] and r['solo']>=old['solo']]
    best=min(eligible,key=lambda r:(r['miss'],-r['minimum'],-r['total'],-r['solo'],-r['plan'][0][0]))
    print('bridge',len(table),len(TRAIN),'old',old,'best',best,flush=True)
    model['attack'][str(INDEX)][0]=best['plan']
    doc=dict(id=stamp,source=data.sha(POLICY),model=model,ranking=table)
    path=out/'policy.json'
    if path.exists():
        check(data.read(path)==doc,'策略冻结后改变')
    else:
        data.write(path,doc)
    return model


if __name__=='__main__':
    train()

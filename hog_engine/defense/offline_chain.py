"""Find paths for the Electro Spirit jump to chain to the King on PC."""
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path
from . import offline_king_search as ks, offline_activation as king, offline_collect as pc
from . import data, waves as w
from .offline_options import I,C,E,S
from .offline_review import check

OUT = pc.OUT/'chain'


def proposals():
    # Keep the last link within three tiles of the King when the bolt reaches it.
    for first,mid,last in ((C,S,I),(C,S,E),(I,S,C),(I,S,E),(S,I,C),(E,S,C),(S,C,I),(S,C,E)):
        for t, x, y in product((21,33), (5,6,7), (8,9,10)):
            for b,u,v in product((36,44,51), (7,8), (6,7,8)):
                for at,z in product((53,58,63,68,73),(8,9)):
                    yield ((t,first,x,y),(b,mid,u,v),(at,last,z,5))


def sample(task):
    i, plans = task
    wave = ks.deal('spirit',False,2,i)
    c = w.Battle(wave, (), 0)
    rows = []
    for p in plans:
        try:
            rows.append(king.outcome(c,p))
        except w.Rejected:
            rows.append(None)
    return dict(wave=wave,plans=plans,hp=rows)


def train(out, jobs=6):
    stamp=data.signature(*(Path(m.__file__) for m in (ks,king,pc)),Path(__file__))
    plans=list(proposals())
    batch=[(i//96,plans[i:i+96]) for i in range(0,len(plans),96)]
    path=lambda i:out/'train'/f'{i}.json.gz'
    todo=[t for t in batch if not path(t[0]).exists()]
    print('CPU chain',len(plans),len(todo),'pending blocks',flush=True)
    if todo:
        with ProcessPoolExecutor(jobs) as pool:
            for task,row in zip(todo,pool.map(sample,todo),strict=True):
                data.write(path(task[0]),dict(id=stamp,**row))
                if task[0]%40==0:
                    print(task[0],len(batch),flush=True)
    seen=[]
    clean=[]
    for i,chunk in batch:
        row=data.read(path(i),stamp)
        check(data.tuples(row['wave'])==ks.deal('spirit',False,2,i) and
              data.tuples(row['plans'])==tuple(chunk),'电灵任务发生变化')
        for plan,hp in zip(chunk,row['hp'],strict=True):
            seen.append(hp)
            if hp and king.clean(hp):
                clean.append(plan)
    result=dict(id=stamp,total=len(seen),rejected=seen.count(None),passed=clean,
                activated=sum(bool(h and h[0]<king.KING) for h in seen))
    data.write(out/'candidates.json',result)
    print('clean',len(clean),'activated',result['activated'],'rejected',seen.count(None),flush=True)


if __name__=='__main__':
    train(OUT)

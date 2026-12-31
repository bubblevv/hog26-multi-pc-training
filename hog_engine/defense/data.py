"""Compact, reproducible teacher labels. Keep model fitting separate from simulation."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import time

from . import waves as w, search

HERE=Path(__file__).parent
ROOT=w.e.ROOT
BASE=ROOT/'output/hog_engine/hog26_specialist_warmup_1228/specialist.npz'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def signature(*extra):
    sources=(HERE/'waves.py', w.PLACEMENTS, Path(w.elixir.__file__), HERE/'search.py', HERE/'data.py', Path(w.e.__file__),
             ROOT/'deck.json', ROOT/'data/battle_cards.json', *extra)
    return hashlib.sha256((w.e.S.L.VERSION+''.join(sha(p) for p in sources)).encode()).hexdigest()


def write(path, doc):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+'.tmp')
    raw=json.dumps(doc,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
    tmp.write_bytes(gzip.compress(raw,compresslevel=4,mtime=0) if path.suffix=='.gz' else raw)
    tmp.replace(path)


def read(path, expected=None):
    raw=path.read_bytes()
    obj=json.loads(gzip.decompress(raw) if path.suffix=='.gz' else raw)
    if expected is not None and obj['id']!=expected:
        raise ValueError(f'数据版本不匹配 {path}')
    return obj


def tuples(a):
    return tuple(map(tuples,a)) if isinstance(a,(list,tuple)) else a


def public(group):
    return w.Public(*tuples(group['public']))


def sample(wave,prior,budget,order=None):
    cases=w.pair(wave,prior)
    overflow=[]
    rows=search.explore(cases,budget,order,overflow)
    if not rows or rows[0][0]:
        raise RuntimeError('缺少保留圣水的对照')
    best=min(range(len(rows)),key=lambda i:w.score(rows[i][1]))
    return dict(wave=wave, public=cases[0].public, best=best, overflow_milli=overflow,
                actions=[(plan,[v[:10] for v in results]) for plan,results in rows])


def stats(groups):
    c=Counter()
    for g in groups:
        c['positions']+=1
        c['plans']+=len(g['actions'])
        c['actual']+=int(g['best']!=0)
        wait=g['actions'][0][1]
        plan,pair=g['actions'][g['best']]
        for mine,other in g['overflow_milli'][g['best']]:
            c['overflow_milli']+=mine
            c['opponent_overflow_milli']+=other
        c['zero']+=int(not any(v[0] for v in pair))
        c['loss']+=sum(v[0] for v in pair)
        c['wait_loss']+=sum(v[0] for v in wait)
        c['healthy']+=int(all(v[4] for v in pair))
        c['counter']+=int(all(v[5] for v in pair))
        c['cycled']+=int(any(m[1] not in g['public'][2] for m in plan))
    return c


def shard(job):
    tag,path,items,budget=job
    if path.exists():
        groups=read(path,tag)['groups']
    else:
        groups=[sample(s,(),budget) for s in items]
        write(path,dict(id=tag,groups=groups))
    if [g['wave'][0] for g in groups]!=[s.seed for s in items]:
        raise ValueError('训练分片和预期种子不一致')
    return stats(groups)


def jobs(folder,budget):
    tag=f'{signature()}-{budget}'
    # Mix threats across the run, permitting a representative mid-run smoke test.
    for block in range(6):
        for key,form in w.e.VARIANTS:
            name=f'{block:02}-{key}-{form}.json.gz'
            group=w.singles((key,form),'train')[block*10:block*10+10]
            yield tag,folder/name,group,budget


def produce(tasks,workers,dest,worker=shard):
    start=time.monotonic()
    total=Counter()
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures={pool.submit(worker,job):job[1] for job in tasks}
        for i,f in enumerate(as_completed(futures),1):
            try:
                total.update(f.result())
            except Exception:
                print('FAILED',futures[f],flush=True)
                for job in futures:
                    job.cancel()
                raise
            if i in (1,5) or i%20==0 or i==len(futures):
                row=dict(done=i,count=len(futures),elapsed=round(time.monotonic()-start,1),**total)
                write(dest,row)
                print(row,flush=True)
    return total


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--jobs',type=int,default=5)
    ap.add_argument('--budget',type=int,default=24)
    ap.add_argument('--blocks',type=int,choices=range(1,7),default=6)
    ap.add_argument('--out',type=Path,default=w.OUT.parent/'hog26_defense_golden_1229')
    args=ap.parse_args()
    if args.budget<2:
        ap.error('至少要能比较留费和一套解牌')
    tasks=list(jobs(args.out/'singles',args.budget))[:args.blocks*len(w.e.VARIANTS)]
    info=dict(id=tasks[0][0],warmup=sha(BASE),seed=w.SINGLE_SEED,version=w.e.S.L.VERSION,
              deck=w.ORDER,budget=args.budget,forms=len(w.e.VARIANTS),reveal=w.DELAY)
    manifest=args.out/'single-source.json'
    if manifest.exists():
        read(manifest,info['id'])
    else:
        write(manifest,info)
    write(args.out/'placement-manifest.json', dict(id=tasks[0][0], **read(w.PLACEMENTS)))
    print(info,flush=True)
    produce(tasks,args.jobs,args.out/'single-progress.json')
    if signature()+'-'+str(args.budget)!=info['id'] or sha(BASE)!=info['warmup']:
        raise RuntimeError('运行期间训练代码或基准变化')


if __name__=='__main__':
    main()

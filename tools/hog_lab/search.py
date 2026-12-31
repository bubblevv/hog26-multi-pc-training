"""Evaluate the same concrete plays in both seats. Never save simulated frames."""
import os
import gzip
import json
import time
import hashlib
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from . import engine as e


def score(pair,press):
    loss,enemy,cost,_,pending,_,_ = pair[0]
    loss2,enemy2,_,_,pending2,_,_ = pair[1]
    # Maximise the worse seat's safety, then favour low cost.
    return (pending+pending2, max(loss,loss2), loss+loss2,
            -min(enemy,enemy2) if press else 0, cost, -min(enemy,enemy2), -enemy-enemy2)


def solve(case):
    twin=e.Case(case.key,case.form,case.lane,case.hand,1,case.b)
    assert case.seat==0 and twin.deal==case.deal and twin.acting==case.acting
    results=[]
    seen=set()
    def evaluate(plans):
        for plan in plans:
            if plan in seen:continue
            seen.add(plan)
            outcomes=[case.run(plan),twin.run(plan)]
            results.append((score(outcomes,case.press),plan,outcomes))
    evaluate(case.plans())
    wait=results[0][2]
    results.sort(key=lambda r:r[0])
    first=results[0][0]
    if first[1] or (results[0][2][0][2]>=5 and not case.press):
        evaluate(case.refinements([r[1] for r in results[:3]]))
        results.sort(key=lambda r:r[0])
    _,best,actual=results[0]
    # Always retain one different line for direct comparison, even if wait wins.
    choices=[r for r in results[1:] if r[1] and (not best or r[1][0][1]!=best[0][1])]
    cheaper=[r for r in choices if r[2][0][2]<actual[0][2]]
    _,alternative,other=(cheaper or choices or results[1:])[0]
    if case.press and best and best[0][1]==0:
        _,alternative,other=next(r for r in results if len(r[1])==1 and
                                 r[1][0][1]==0 and r[1][0][2]!=best[0][2])
    return dict(p=best,r=actual,w=wait,a=alternative,v=other,n=len(results),
                d=sum(r[2][0][:3]!=r[2][1][:3] for r in results),
                before=first[1])


def group(variant):
    key,form=variant
    return key+':'+form,[solve(e.Case(key,form,l,h)) for l in e.LANES for h in range(len(e.HANDS))]


def signature():
    files=[Path(__file__),Path(e.__file__),e.ROOT/'data/battle_cards.json',e.ROOT/'deck.json']
    return hashlib.sha256(b''.join(f.read_bytes() for f in files)+e.S.L.VERSION.encode()).hexdigest()


def dump(data,path):
    raw=json.dumps(data,separators=(',',':'),sort_keys=True).encode()
    tmp=path.with_suffix('.tmp')
    tmp.write_bytes(gzip.compress(raw,compresslevel=4,mtime=0))
    tmp.replace(path)


def main():
    start=time.monotonic()
    e.OUT.mkdir(parents=True,exist_ok=True)
    dest=e.OUT/'recipes.json.gz'
    partial=e.OUT/'building.json.gz'
    tag=signature()
    doc=dict(version=tag,engine=e.S.L.VERSION,seed=e.SEED,rows={})
    if partial.exists():
        prev=json.loads(gzip.decompress(partial.read_bytes()))
        if prev['version']==tag:
            doc=prev
    rows=doc['rows']
    todo=[v for v in e.VARIANTS if ':'.join(v) not in rows]
    errors=[]
    with ProcessPoolExecutor(max_workers=int(os.environ.get("HOG_JOBS","8"))) as pool:
        jobs={pool.submit(group,v):v for v in todo}
        for f in as_completed(jobs):
            try:
                key,rows_key=f.result()
            except Exception as exc:
                errors.append(jobs[f])
                print('ERROR',jobs[f],repr(exc),flush=True)
                continue
            rows[key]=rows_key
            if len(rows)%5==0 or len(rows)<3:
                dump(doc,partial)
                print(f'{len(rows)}/{len(e.VARIANTS)}: {key}, {time.monotonic()-start:.1f}s',flush=True)
    dump(doc,partial)
    if errors:
        raise RuntimeError(errors)
    assert set(rows)=={':'.join(v) for v in e.VARIANTS}
    partial.replace(dest)
    cases=[r for group in rows.values() for r in group]
    print('DONE',len(cases),'scenarios',sum(r['n'] for r in cases)*2,'runs',
          'unresolved',sum(bool(s[4]) for r in cases for k in ('r','w','v') for s in r[k]),
          'bytes',dest.stat().st_size,flush=True)


if __name__=='__main__':
    main()

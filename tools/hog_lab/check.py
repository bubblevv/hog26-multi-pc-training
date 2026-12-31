"""Independent replays of compact rows. No recording of frame sequences."""
from concurrent.futures import ProcessPoolExecutor
from collections import Counter
from functools import lru_cache
import gzip
import hashlib
import json
import os
from . import engine as e
from .replay import delayed,trace,validate
from .search import signature

PATH=e.OUT/'recipes.json.gz'


def recipes(path=PATH):
    doc=json.loads(gzip.decompress(path.read_bytes()))
    if (doc['version']!=signature() or doc['engine']!=e.S.L.VERSION or
            doc['seed']!=e.SEED or set(doc['rows'])!={':'.join(v) for v in e.VARIANTS}
            or any(len(rows)!=len(e.LANES)*len(e.HANDS) for rows in doc['rows'].values())):
        raise RuntimeError('对局库与引擎、脚本或卡表版本不一致，请重新运行 python -m tools.hog_lab.search')
    return doc


@lru_cache(maxsize=1)
def sprites():
    return json.loads((e.OUT/'sprites.json').read_bytes())


def verify(item):
    from .refine import spell_only,try_plan
    variant, rows=item
    key,form=variant.split(':')
    audit=Counter()
    actors=set()
    shots=set()
    timing=[]
    full=os.getenv('HOG_ALL_TRACES')=='1'
    for index,row in enumerate(rows):
        line,hand=divmod(index,len(e.HANDS))
        lane=e.LANES[line]
        deal=None
        later=[]
        for seat in (0,1):
            case=e.Case(key,form,lane,hand,seat)
            if deal is not None and deal!=case.deal:
                raise ValueError((variant,lane,hand,'deal'))
            deal=case.deal
            if 'spell' in row:
                observed=spell_only(case)
                if observed is None or observed!=row['spell'][seat]:
                    raise ValueError((variant,lane,hand,seat,'spell',observed,row['spell'][seat]))
                audit['spell_rechecked']+=1
            for name,plan in [('r',row['p']),('v',row['a']),('w',[])]:
                validate(plan,hand)
                result=case.run(plan)
                if result!=row[name][seat] or result[4]:
                    raise ValueError((variant,lane,hand,seat,name,result,row[name][seat]))
                audit['rechecked']+=1
                if name=='r' and result[6]:
                    audit['skills']+=1
                # Exercise the same 20Hz expansion used by the UI on all variants.
                if full or (name=='r' and hand==(line+seat)%len(e.HANDS)):
                    run=trace(case,plan,result)
                    audit['timeline']+=1
                    audit['frames']+=len(run['frames'])
                    for f in run['frames']:
                        actors.update(a[2] for a in f['units'] if a[1])
                        shots.update(a[5] for a in f['shots'])
            if row['p']:
                plan=delayed(row['p'])
                validate(plan,hand)
                result=try_plan(case,plan)
                if result is not None and not result[4]:
                    later.append(result[:2])
                    audit['late_rechecked']+=1
                    if full:
                        run=trace(case,plan,result)
                        audit['late_timeline']+=1
                        audit['late_frames']+=len(run['frames'])
        if len(later)==2:
            audit['late_cases']+=1
            audit['late_more_loss']+=any(a[0]>b[0] for a,b in zip(later,row['r']))
            audit['late_breaks_zero']+=not any(s[0] for s in row['r']) and any(s[0] for s in later)
        elif row['p']:
            audit['late_unavailable']+=1
        timing.append(later if len(later)==2 else None)
        audit['candidates']+=row['n']
        audit['cases']+=1
        if 'spell' in row:
            audit['spell_cases']+=1
            audit['spell_equal']+=all(s[0]==v for s,v in zip(row['r'],row['spell']))
            audit['spell_lower']+=all(s[0]<v for s,v in zip(row['r'],row['spell']))
            audit['spell_above']+=any(s[0]>v for s,v in zip(row['r'],row['spell']))
        audit['zero']+=max(a[0] for a in row['r'])==0
        audit['zero_control']+=max(a[0] for a in row['w'])==0
        audit['zero_active']+=bool(row['p']) and max(a[0] for a in row['r'])==0
        audit['less_damage']+=all(a[0]<b[0] for a,b in zip(row['r'],row['w']))
        audit['worse_in_one_seat']+=any(a[0]>b[0] for a,b in zip(row['r'],row['w']))
        audit['improved']+=row['before']>max(a[0] for a in row['r'])
        audit['wait']+=not row['p']
        audit['seat_diff']+=row['r'][0][:3]!=row['r'][1][:3]
        audit['seat_loss_diff']+=row['r'][0][0]!=row['r'][1][0]
        audit['cycled']+=any(a[1] not in e.HANDS[hand][:4] for a in row['p'])
    info=sprites()
    modes={'direct':[],'shared':[],'icon':[]}
    for i in sorted(actors):
        name=info['types'][i]
        source=info['units'].get(str(i))
        modes['icon' if not source else 'direct' if source[1]==name else 'shared'].append(name)
    return variant,dict(counts=dict(audit),art=modes,shots=sorted(shots),late=timing)


def main():
    doc=recipes()
    total=Counter()
    stats={}
    with ProcessPoolExecutor(max_workers=int(os.environ.get('HOG_JOBS',6))) as pool:
        for variant,row in pool.map(verify,doc['rows'].items()):
            total.update(row['counts'])
            stats[variant]=row
            if len(stats)%20==0:
                print(len(stats),total['rechecked'],flush=True)
    total['size']=PATH.stat().st_size
    total['variants_with_zero']=sum(bool(a['counts']['zero']) for a in stats.values())
    for mode in ('direct','shared','icon'):
        total[mode]=sum(bool(a['art'][mode]) for a in stats.values())
    report=dict(version=doc['version'],sha256=hashlib.sha256(PATH.read_bytes()).hexdigest(),
                refined=doc.get('refined'),summary=dict(total),variants=stats)
    temp=e.OUT/'verification.tmp'
    temp.write_text(json.dumps(report,ensure_ascii=False,separators=(',',':')),encoding='utf8')
    temp.replace(e.OUT/'verification.json')
    print(total)


if __name__=='__main__':
    main()

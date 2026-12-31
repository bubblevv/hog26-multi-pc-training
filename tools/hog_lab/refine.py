"""Second pass over the compact search. Keep the simulation and export format unchanged."""
import hashlib
import os
import random
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from . import engine as e
from .search import score, dump
from .check import recipes, PATH


def spell_only(case):
    """Reference loss for an uncontested spell at the scripted place and time."""
    if case.red[0][1]!='hog-rider' or len(case.red)!=2:
        return None
    tick,key,x,y=case.red[1]
    case.b.load(case.snapshot)
    case.b.step([],tick)
    slot=case.state()['players'][1-case.seat]['hand'].index(case.ids[key])
    receipt,=case.b.step([case.cmd(1,slot,x,y)],e.DURATIONS[0]-tick)
    if receipt[1] or receipt[2]!=e.START+tick:
        raise ValueError((key,case.form,receipt))
    return e.HP-sum(case.state()['players'][case.seat]['tower_hp'])


def spots(case):
    """Candidate taps around a tower, the opposite barrel, or a bridge fight."""
    x=case.tower
    inner=1 if x==3 else -1
    front=case.lane
    mid=8 if x==3 else 9
    target=5 if front==8 and case.key in e.DIRECT else x
    near=target+2*inner
    if case.key in e.DIRECT or case.key=='void':
        cluster=[(target,y) for y in (4,5,6,7,8)]+[(near,6),(x,3),(x,8)]
        if case.form=='ev1' and case.key in ('goblin-barrel','mirror'):
            cluster+=[(17-target,y) for y in (5,6,7,8)]
        return {
            1:[(mid,7),(x,4),(near,5),(near,8),(x,9),(mid,5)],
            2:cluster+[(front,13)],3:[(mid,9),(near,9),(x,9),(near,5),(mid,7)],
            4:cluster+[(front,13)],5:cluster,6:cluster,
            7:[(target,4),(target,3),(x,3),(x,4),(17-target,4)]}
    front_cells=[(front,y) for y in (10,12,13,14)]+[(near,11),(near,14),(mid,12)]
    if case.key=='royal-recruits':
        front_cells+=[(14,12),(13,10),(11,11)]
    return {
        1:[(x,6),(near,8),(mid,7),(front,9),(near,10),(mid,10)],
        2:front_cells,3:[(mid,9),(mid,10),(near,11),(front,10),(front,13),(near,13)],
        4:front_cells,5:front_cells,6:[(front,y) for y in (12,14,15,16,17)],
        7:[(front,11),(front,9),(x,10),(near,10)]}


def openings(case):
    """Test the two sides of an evolved barrel and delayed answers to the next wave."""
    x=5 if case.lane==8 else case.tower
    if case.key=='goblin-barrel':
        for t in (12,20,28):
            for c in (4,5,2):
                for y in (5,6,7):
                    yield ((t,c,17-x,y),(max(t+20,40),7,x,4))
                    yield ((t,4,x,7),(t+20,c,17-x,y),(t+40,1,x,4))
                    yield ((t,1,x,4),(t+20,c,17-x,y),(t+40,3,x+2 if x<9 else x-2,9))
    if case.key=='mirror':
        for t in (12,20,30):
            for y in (5,6,7,8):
                for a in (4,5,2):
                    yield ((t,a,x,y),(t+20,1,x,4),(94,7,x,4))
                    yield ((t,a,x,y),(t+20,1,x,4),(80,5,x,6))
                    yield ((40,7,x,4),(70,a,x,y),(92,1,x,4))
                yield ((t,4,x,y),(t+20,1,x,4),(75,5,17-x,6),(95,7,x,4))
                yield ((t,1,x,4),(t+20,4,x,y),(75,5,17-x,6),(95,7,x,4))
    if case.key=='graveyard':
        for t in (70,100,130,160,190,220):
            for y in (4,6,8):
                for a in (5,7,2):
                    yield ((10,4,case.lane,13),(31,1,8 if x<9 else 9,7),(t,a,x,y))
                    yield ((10,1,x,4),(t,a,x,y))
    if case.key=='three-musketeers':
        for y in (14,15,16,17):
            for t in (10,30,50,70):
                for c in (4,5,7,3):
                    yield ((t,6,case.lane,y),(t+20,c,case.lane,12))
                    yield ((10,c,case.lane,12),(max(30,t),6,case.lane,y))


def legal(case,plan):
    # Unique cards within four plays. At 1x speed one elixir takes 56 ticks.
    cost=0
    used=set()
    prev=-10
    for i,(t,c,_,_) in enumerate(plan):
        cost+=e.COSTS[c]
        if (t<prev+20 or t>480 or c in used or c not in case.blue[:4+i]
                or (cost*1000-7607)*56>t*1000):
            return False
        used.add(c)
        prev=t
    return True


def mutate(case,plan,targets,rng):
    actions=list(plan)
    for _ in range(rng.choice((1,1,1,2,3))):
        op=rng.randrange(8)
        if op==0 and len(actions)>1:
            actions.pop(rng.randrange(len(actions)))
        elif (op<=2 and len(actions)<4) or not actions:
            i=rng.randrange(len(actions)+1)
            lo=actions[i-1][0]+20 if i else 10
            hi=actions[i][0]-20 if i<len(actions) else max(lo,230 if case.key in e.DIRECT else 138)
            if lo>hi:continue
            t=rng.randint(lo,hi)
            available=[c for c in case.blue[:4+i] if c and all(a[1]!=c for a in actions)]
            if available:
                c=rng.choice(available)
                actions.insert(i,(t,c,*rng.choice(targets[c])))
        else:
            i=rng.randrange(len(actions))
            t,c,x,y=actions[i]
            if op==3:
                c=rng.choice([a for a in case.blue[:4+i] if a])
                x,y=rng.choice(targets[c])
            elif op<=5:
                lo=actions[i-1][0]+20 if i else 10
                hi=actions[i+1][0]-20 if i+1<len(actions) else t+40
                t=max(lo,min(hi,t+rng.choice((-32,-16,-8,-4,4,8,16,32))))
            elif op==6:
                x=max(0,min(17,x+rng.choice((-1,0,1))))
                y=max(0,min(14,y+rng.choice((-1,0,1))))
            else:
                x,y=rng.choice(targets[c])
            actions[i]=(t,c,x,y)
    return tuple(actions)


def try_plan(case,plan):
    """A proposed tap may be inside a tower, occupied, or on an illegal tile."""
    try:
        return case.run(plan)
    except ValueError as exc:
        detail=exc.args[0]
        if not isinstance(detail,tuple) or len(detail)!=7:
            raise
        _,_,_,_,_,cmd,receipt=detail
        if cmd[0]!=case.seat or e.S.L.runtime().DEPLOY_REASONS[receipt[1]] not in (
                'NO_DEPLOY','OCCUPIED','WATER','OUT_OF_TERRITORY','NOT_ENOUGH_ELIXIR'):
            raise
        return None


def split_barrels(case):
    """Leave one answer for the decoys, instead of spending all cards on the real barrel."""
    if case.form!='ev1' or case.lane==8:
        return
    x=case.tower
    opposite=17-x
    direction=1 if x==3 else -1
    if case.key=='goblin-barrel':
        # Pre-position Skeletons on the decoy side. Cover both edges of the real barrel.
        for t in (10,14,18):
            for y in (8,4):
                start=((t,4,opposite,4),(t+20,1,x,y),(t+40,5,x,y))
                yield start
                for delay in (20,29):
                    yield start+((t+40+delay,2,x,12-y),)
    elif case.key=='mirror':
        # The second barrel splits. Cycle into a spell for that lane.
        for dx,y in ((4,7),(5,5),(3,7),(5,6)):
            yield ((10,1,x+dx*direction,y),(30,5,x,8),(50,4,x,4),(100,7,opposite,4))
        # A cannon offset by one cell may leak a hit only after swapping seats.
        for dx in (-1,2,0,1,-2):
            for t in (10,14,18):
                yield ((t,3,x+dx*direction,9),(t+20,5,x,8),(t+40,4,x,4),(120,6,opposite,6))


def transfers(case,neighbours):
    """Borrow timing from a different deal. Rotate its taps across lanes if needed."""
    for plan in split_barrels(case):
        if legal(case,plan):
            yield plan
    for lane,plan in neighbours:
        flip=(lane==14)!=(case.lane==14)
        moves=tuple((t,c,17-x if flip else x,y) for t,c,x,y in plan)
        if legal(case,moves):
            yield moves
    # Separate the real and fake barrels. The mirrored wave arrives 54 ticks later.
    x=case.tower
    if case.key=='mirror' and case.form=='ev1':
        for t in (10,18,24):
            for y in (4,5,6,7,8):
                for a,b in ((1,5),(5,1),(3,5),(5,3),(2,1),(5,2)):
                    p=((t,a,x,4 if a==1 else y),(t+20,b,x,4 if b==1 else y),
                       (68,4,17-x,5),(94,7,x,4))
                    if legal(case,p):yield p
                    if legal(case,p[:3]):yield p[:3]
    if case.key=='goblin-barrel':
        for t in (10,14,18):
            for y in (4,5,6,7,8):
                for a,b in ((5,7),(1,5),(5,1),(1,2),(2,1)):
                    p=((t,4,17-x,5),(t+20,a,x,4 if a==1 else y),(t+40,b,x,4 if b in (1,7) else y))
                    if legal(case,p):yield p
                for a in (1,5,3):
                    p=((t,a,x,y),(t+20,4,17-x,5),(t+40,7,x,4))
                    if legal(case,p):yield p
                for c in (7,6):
                    p=((t,5,x,y),(40,7,x,4),(60,c,17-x,6))
                    if legal(case,p):yield p


def low_cost(case,plan):
    """Try dropping an unnecessary play or freezing the push near a tower or pull."""
    plan=tuple(map(tuple,plan))
    for j in range(len(plan)):
        yield plan[:j]+plan[j+1:]
    if case.key in e.DIRECT:
        return
    x=case.tower
    near,mid=(5,8) if x==3 else (12,9)
    for y in (9,10,11,12):
        yield ((10,5,near,y),)
        yield ((10,4,case.lane,y),)
        yield ((10,3,mid,y),)
        yield ((10,1,near,y),)
        yield ((10,4,case.lane,13),(31,5,near,y))
        yield ((10,5,case.lane,14),(31,4,near,y))
        yield ((10,3,mid,10),(31,5,near,y))
        yield ((10,1,near,9),(31,5,near,y))
        yield ((10,5,near,y),(31,1,near,9))
        yield ((10,4,case.lane,13),(31,3,mid,y))
        yield ((10,3,mid,y),(31,4,case.lane,12))
        yield ((10,2,mid,12),(31,5,near,y))


def improve(case,row,limit=300,neighbours=None):
    """Keep only strict improvements, judged on the worse of the two seats."""
    twin=e.Case(case.key,case.form,case.lane,case.hand,1,case.b)
    assert case.seat==0 and case.deal==twin.deal
    seed=f'{e.SEED}:{case.key}:{case.form}:{case.lane}:{case.hand}'
    rng=random.Random(seed if neighbours is None else seed+':transfer')
    targets=spots(case)
    ranked=[]
    seen=set()
    for key,stat in [('p','r'),('a','v')]:
        plan=tuple(map(tuple,row[key]))
        ranked.append((score(row[stat],False),plan,row[stat]))
        seen.add(plan)
    initial=ranked[0][0]
    diff=n=0
    def evaluate(plan):
        nonlocal n,diff
        if not plan or plan in seen or not legal(case,plan):
            return
        seen.add(plan)
        pair=[try_plan(case,plan),try_plan(twin,plan)]
        if None in pair:
            return
        n+=1
        diff+=pair[0][:3]!=pair[1][:3]
        ranked.append((score(pair,False),plan,pair))
        ranked.sort(key=lambda r:r[0])
        del ranked[12:]
    if neighbours is None:
        for plan in openings(case):
            evaluate(plan)
    else:
        plans=dict.fromkeys(transfers(case,neighbours))
        plans.update(dict.fromkeys(low_cost(case,row['p'])))
        def price(p):
            return sum(e.COSTS[c] for _,c,_,_ in p)
        for plan in sorted(plans,key=price):
            if (not limit or not ranked[0][0][1]) and price(plan)>=ranked[0][0][4]:
                break
            evaluate(plan)
    tries=0
    while n<limit and tries<limit*10:
        tries+=1
        if not ranked[0][0][1] and n>60:break
        parent=ranked[int((rng.random()**2)*len(ranked))][1]
        evaluate(mutate(case,parent,targets,rng))
    result=dict(row,n=row['n']+n,d=row['d']+diff)
    if ranked[0][0]<initial:
        _,best,actual=ranked[0]
        result.update(p=best,r=actual,a=row['p'],v=row['r'])
    return result


def refine_one(item):
    variant,i,row=item
    key,form=variant.split(':')
    lane,hand=e.LANES[i//len(e.HANDS)],i%len(e.HANDS)
    case=e.Case(key,form,lane,hand)
    if case.red[0][1]=='hog-rider' and len(case.red)==2:
        other=e.Case(key,form,lane,hand,1,case.b)
        row['spell']=[spell_only(b) for b in (case,other)]
        if key!='void' and all(s[0]<=v for s,v in zip(row['r'],row['spell'])):
            return variant,i,row
    return variant,i,improve(case,row)


def transfer_one(item):
    v,i,rows=item
    key,form=v.split(':')
    n=len(e.HANDS)
    lane,hand=e.LANES[i//n],i%n
    case=e.Case(key,form,lane,hand)
    neighbours=[(e.LANES[j//n],r['p']) for j,r in enumerate(rows) if i!=j]
    row=rows[i]
    unresolved=('spell' not in row and key not in ('goblin-drill','the-log')
                and max(s[0] for s in row['r']))
    return v,i,improve(case,row,limit=950 if unresolved else 0,neighbours=neighbours)


def main(source=PATH):
    doc=recipes(source)
    fingerprint=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    if doc.get('refined')==fingerprint:
        print('Already refined')
        return
    if doc.get('refined'):
        raise RuntimeError('上一轮补搜版本已变，请先运行 tools.hog_lab.search 重建初始库')
    work=[]
    for v,rows in doc['rows'].items():
        script=e.red_script(v.split(':')[0],e.LANES[0])
        spell=len(script)==2 and script[0][1]=='hog-rider'
        for i,r in enumerate(rows):
            if spell or (v!='the-log:base' and max(s[0] for s in r['r'])):
                work.append((v,i,r))
    original={v:[max(s[0] for s in r['r']) for r in rows] for v,rows in doc['rows'].items()}
    total=changed=0
    with ProcessPoolExecutor(max_workers=int(os.environ.get('HOG_JOBS',8))) as pool:
        jobs=[pool.submit(refine_one,item) for item in work]
        for number,f in enumerate(as_completed(jobs),1):
            v,i,r=f.result()
            old=doc['rows'][v][i]
            total+=r['n']-old['n']
            before=max(s[0] for s in old['r'])
            after=max(s[0] for s in r['r'])
            if after<before:
                changed+=1
                print(v,i,before,'->',after,r['p'],flush=True)
            doc['rows'][v][i]=r
            if number%20==0:
                print('Progress',number,len(work),total,changed,flush=True)
        jobs=[pool.submit(transfer_one,(v,i,tuple(rows)))
              for v,rows in doc['rows'].items() for i,r in enumerate(rows)
              if r['r'][0][2]>1 and not (v.split(':')[0] in e.PRESSURE and 0 in e.HANDS[i%len(e.HANDS)][:4])]
        saved=0
        for number,f in enumerate(as_completed(jobs),1):
            v,i,r=f.result()
            old=doc['rows'][v][i]
            total+=r['n']-old['n']
            before=max(s[0] for s in old['r'])
            after=max(s[0] for s in r['r'])
            if after<before:
                print('Transfer',v,i,before,'->',after,r['p'],flush=True)
            if after==before and r['r'][0][2]<old['r'][0][2]:
                saved+=1
            if number%200==0 or number==len(jobs):
                print('Lower cost',saved,'of',number,'/',len(jobs),flush=True)
            doc['rows'][v][i]=r
    doc['refined']=fingerprint
    changed=sum(max(s[0] for s in r['r'])<original[v][i]
                for v,rows in doc['rows'].items() for i,r in enumerate(rows))
    dump(doc,PATH)
    print('Done',total*2,'additional simulations, improved',changed,'rows, bytes',PATH.stat().st_size)


if __name__=='__main__':
    main()

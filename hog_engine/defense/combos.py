"""Stage 2. Learn a new defence only after the next enemy card becomes public."""
import argparse
from functools import lru_cache
from pathlib import Path
import random

from . import waves as w, data, rank, policy

# The final marker means the second line of attack is on the other lane.
PROGRAMS=(
    'royal-giant fisherman', 'royal-giant:ev1 hunter', 'royal-giant firecracker',
    'royal-giant electro-spirit', 'giant musketeer', 'giant witch',
    'giant bomber', 'giant graveyard', 'golem night-witch', 'golem baby-dragon',
    'pekka battle-ram !', 'mega-knight bats', 'goblin-giant sparky', 'electro-giant tornado',
    'knight graveyard', 'knight goblin-barrel !', 'ice-golem hog-rider', 'hog-rider fireball',
    'hog-rider earthquake', 'hog-rider freeze', 'hog-rider valkyrie', 'hog-rider bats',
    'balloon freeze', 'lumberjack balloon', 'lava-hound balloon', 'lava-hound flying-machine',
    'miner wall-breakers', 'miner bats', 'miner poison','wall-breakers goblin-barrel !',
    'goblin-barrel mirror', 'goblin-barrel mirror:ev1', 'minion-horde clone',
    'goblin-drill:ev1 poison', 'royal-recruits royal-hogs !', 'x-bow tesla',
    'royal-giant hunter electro-spirit', 'royal-giant:ev1 firecracker the-log',
    'giant musketeer zap', 'knight graveyard poison', 'ice-golem hog-rider earthquake',
    'hog-rider firecracker the-log', 'miner bats wall-breakers !', 'goblin-gang goblin-barrel princess !',
    'lumberjack balloon rage', 'mega-knight bats miner !', 'knight archers goblin-barrel !',
    'skeleton-barrel:ev1 goblin-barrel the-log')
# Never a source of training examples.
UNSEEN=(
    'royal-giant phoenix', 'giant prince', 'hog-rider giant-snowball', 'ice-golem balloon',
    'miner minions !', 'battle-ram bandit !', 'knight graveyard freeze', 'royal-giant bats arrows',
    'giant bomber archers', 'hog-rider ice-spirit fireball', 'balloon miner !', 'mortar archers')
ALL=PROGRAMS+UNSEEN


def script(program,idx):
    entries=program.split()
    split=entries[-1]=='!'
    if split:
        entries.pop()
    # Test positions and inter-card timing are both absent from training.
    test=idx>=60
    mirrored=idx%2
    x=(5 if test else (3,4,7)[idx//2%3])
    if mirrored:
        x=17-x
    lane=14 if mirrored else 3
    gap=(37,53,69,87)[idx%4] if test else (26,34,44,56,68)[idx%5]
    total=t=0
    red=[]
    for i,name in enumerate(entries):
        k,_,f=name.partition(':')
        form=f or 'base'
        cost=w.CAT[k]['cost'] if k!='mirror' else w.CAT[red[-1][1]]['cost']+1
        total+=cost
        if i:
            t=max(t+(gap if i==1 else 25+idx%3*12),56*(total-10)+3)
        far=split and i==len(entries)-1
        aim=17-lane if far else lane
        tower=(aim+(2 if aim==3 else -2)) if test else aim
        u=17-x if far else x
        y=18 if test else 17
        if k in w.DIRECT:
            u=tower
            y=8 if k=='miner' else 7 if k in ('goblin-drill','graveyard') else 6
        elif k=='clone':
            y=15 if gap<50 else 13
        elif k in w.e.ROLL:
            u=aim
        elif w.CAT[k]['type']=='spell':
            u=tower
            y=11 if k in ('tornado','earthquake','rage','freeze') else 7
        elif k in w.e.SIEGE:
            y=19 if test else 18
        elif k=='tesla':
            u=10 if mirrored else 7
            y=21
        elif not i and k in ('giant','golem','goblin-giant','lava-hound','pekka','royal-recruits','electro-giant'):
            y=22 if test else 21
        elif i and not far:
            y=19 if test else 17
        red.append((t,k,form,u,y))
    return tuple(red)


def waves(index,split):
    if index>=len(PROGRAMS) and split!='test':
        raise ValueError('陌生组合只评测')
    seed=w.COMBO_SEED+index*100
    hands=list(w.HANDS)
    random.Random(seed).shuffle(hands)
    return [w.Wave(seed+i,w.deal(seed+i,hands[i]),(6900,7607,8800,9600,8200)[(i+index)%5],
                   script(ALL[index],i))
            for i in {'train':range(60),'test':range(60,70)}[split]]


def labels(wave,net,first_budget,budget):
    first=w.prefix(wave,1)
    choice=policy.respond(w.pair(first,()),net,first_budget)
    prior=()
    groups=[]
    plan=choice.plan
    for j in range(2,len(wave.red)+1):
        current=w.prefix(wave,j)
        reveal=current.red[-1][0]+w.DELAY
        prior+=tuple(m for m in plan if m[0]<reveal)
        pending=tuple(m for m in plan if m[0]>=reveal)
        # Preserve the known state, including already spent elixir. Mix the learned
        # shortlist with other card sequences so stage two can discover new responses.
        def order(p,options):
            plans=policy.followups(p,options,pending)
            ranked=rank.sort(net,p,plans)
            original=set(options)
            extra=[a for a in ranked if a not in original]
            return list(dict.fromkeys([(),pending]+ranked[:budget//2]+extra[:budget//4]+options+ranked))
        g=data.sample(current,prior,budget,order)
        groups.append(g)
        plan=g['actions'][g['best']][0]
    return groups


def version(out,budget,first):
    return f'{data.signature(Path(__file__),Path(policy.__file__),Path(rank.__file__))}-{data.sha(out/"single.npz")}-{budget}-{first}'


@lru_cache(None)
def parent(path):
    net,meta=rank.load(path)
    if meta['stage']!=1 or meta['blocks']!=6:
        raise ValueError('不能用试训代替单牌模型')
    return net


def shard(job):
    tag,path,items,budget,first,src=job
    if path.exists():
        groups=data.read(path,tag)['groups']
    else:
        net=parent(src)
        groups=[g for item in items for g in labels(item,net,first,budget)]
        data.write(path,dict(id=tag,groups=groups))
    if [(g['wave'][0],len(g['wave'][3])) for g in groups]!=[
            (item.seed,n) for item in items for n in range(2,len(item.red)+1)]:
        raise ValueError('组合场景和牌序不匹配')
    return data.stats(groups)


def jobs(out,budget,first,blocks=6):
    tag=version(out,budget,first)
    for block in range(blocks):
        for i in range(len(PROGRAMS)):
            path=out/'combos'/f'{block:02}-{i:02}.json.gz'
            yield tag,path,waves(i,'train')[10*block:10*block+10],budget,first,out/'single.npz'


def sources(out,blocks):
    info=data.read(out/'combo-source.json')
    if version(out,info['budget'],info['first'])!=info['id']:
        raise ValueError('组合场景与单牌模型或源码不匹配')
    return [(path,tag) for tag,path,*_ in jobs(out,info['budget'],info['first'],blocks)]


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out',type=Path,default=w.OUT)
    ap.add_argument('--jobs',type=int,default=6)
    ap.add_argument('--budget',type=int,default=28)
    ap.add_argument('--first',type=int,default=8)
    args=ap.parse_args()
    tasks=list(jobs(args.out,args.budget,args.first))
    manifest=args.out/'combo-source.json'
    if manifest.exists():
        data.read(manifest,tasks[0][0])
    else:
        data.write(manifest,dict(id=tasks[0][0],parent=data.sha(args.out/'single.npz'),
                                 programs=PROGRAMS,budget=args.budget,first=args.first))
    data.produce(tasks,args.jobs,args.out/'combo-progress.json',shard)
    if tasks[0][0]!=version(args.out,args.budget,args.first):
        raise RuntimeError('组合训练样本生成期间模型或代码发生变动')

"""A CPU listwise policy over defence lines, with three auxiliary outcome targets.

Only Public and legal proposed moves enter features(). Loss, HP and counterattack
are supervision. A saved policy can order fresh plans without looking up any game.
"""
import json
from pathlib import Path
from functools import lru_cache
import numpy as np

from hog_engine import learning
from . import waves as w, data, search

KEYS=tuple(sorted(w.CAT))
WIDTH=96
HIDDEN=48


@lru_cache(None)
def traits(key,form):
    card=w.CAT[key]
    ref=card['forms'][form]
    units=ref['units']
    core=next((u for u in units if u['role']=='deploy'),units[0] if units else {})
    hit=core.get('attack') or {}
    return (key in search.AIR,hit.get('priority')=='buildings_only',key in w.DIRECT,
            key in w.e.SIEGE,card['type']=='spell',card['type']=='building',
            form=='ev1',form=='hero',hit.get('pattern','single')!='single',
            min(2,(core.get('hp') or 0)/2000),min(2,(core.get('count') or 0)/5),
            (core.get('move_tiles_s') or 0)/2,(hit.get('range_tiles') or 0)/6,
            (hit.get('damage') or 0)/400, (card['cost'] or 0)/5)


def state(p):
    _,key,form,x,y=search.focus(p)
    flip=x>=9
    tx=17-x if flip else x
    last=p.seen[-1]
    ids=[0.]*len(KEYS)
    for _,k,_,_,_ in p.seen:
        ids[KEYS.index(k)]=.65
    ids[KEYS.index(key)]=1.
    hand=[1. if c in p.hand else 0. for c in range(8)]
    nxt=[float(c==p.next_card) for c in range(8)]
    recent=[float(any(m[1]==c for m in p.played)) for c in range(8)]
    features=[p.mana/5000,(p.ready-p.tick)/20,p.tick/160,len(p.seen)/3,x>=9,
              tx/8,(y-15)/8,last[4]/24,(last[3]>=9)!=flip,
              any((r[3]>=9)!=flip for r in p.seen),len(p.played)/3]
    for i in (0,1):
        for far in (False,True):
            units=[a for a in p.units if a[0]==i and ((a[1]>=9)!=flip)==far]
            features.extend((len(units)/5,sum(u[3] for u in units)/4000,
                             sum(u[5] for u in units),max((u[3] for u in units),default=0)/3000,
                             min((u[2] for u in units),default=0)/20))
    features.extend(v/5000 for v in p.towers)
    attrs=traits(key,form)
    features.extend(attrs)
    features.extend(traits(last[1],last[2]))
    features.extend(max(a) for a in zip(*(traits(k,f) for t,k,f,u,v in p.seen)))
    return ids+hand+nxt+recent+features,tx,flip,attrs


def action(p,plan,tx,flip,attrs):
    used=[0.]*8
    slots=[]
    for i in range(4):
        slot=[0.]*8
        if i<len(plan):
            t,c,x,y=plan[i]
            used[c]=slot[c]=1.
            u=17-x if flip else x
            slot.extend(((t-p.tick)/80,u/8,y/12,(u-tx)/8,abs(u-tx)/8,
                         (y-10)/5,u>=9,t==p.ready,c==p.next_card))
        else:
            slot.extend([0.]*9)
        slots.extend(slot)
    cost=sum(w.COST[m[1]] for m in plan)
    feat=[not plan,len(plan)/3,cost/6,(p.mana*.001-cost)/6,
          min(1.,sum(used[i] for i in (1,5,6))),used[1]*used[3],
          used[1]*used[2],used[1]*used[5],used[1]*used[4],used[2]*used[4]]
    feat.extend(a*u for a in attrs[:6] for u in used[1:])
    return used+slots+feat


def features(p,plans):
    common,tx,flip,attrs=state(p)
    a=np.asarray([action(p,plan,tx,flip,attrs) for plan in plans],dtype='f4')
    x=np.empty((len(plans),len(common)+a.shape[1]),dtype='f4')
    x[:,:len(common)]=common
    x[:,len(common):]=a
    return x


def inputs():
    dummy=w.Public(21,21,(0,1,2,3),4,7607,((0,'giant','base',3,17),),(),(),(1,)*6)
    return features(dummy,[()]).shape[1]


def new(seed):
    rng=np.random.default_rng(seed)
    def mat(n,m):
        return rng.normal(0,(2/n)**.5,(n,m)).astype('f4')
    return dict(w=mat(inputs(),WIDTH), b=np.zeros(WIDTH,'f4'),
                u=mat(WIDTH,HIDDEN), c=np.zeros(HIDDEN,'f4'),
                v=mat(HIDDEN,4)*.25, d=np.zeros(4,'f4'))


def forward(net,x):
    a=np.maximum(x@net['w']+net['b'],0)
    b=np.maximum(a@net['u']+net['c'],0)
    return a,b,b@net['v']+net['d']


def predict(net,x):
    return forward(net,x)[-1][:,0]


def sort(net,p,plans):
    if plans[0]!=():
        raise ValueError('需要保留不出牌对照')
    scores=predict(net,features(p,plans))
    return [()]+[plans[i+1] for i in np.argsort(-scores[1:],kind='stable')]


def targets(group):
    # Exact lexicographic optimum gets most mass. Soften ties and near-ties for learning.
    ranks=[]
    aux=[]
    for moves,raw in group['actions']:
        pair=[w.Outcome(*r,()) for r in raw]
        loss,total,bad,worst,cost=w.score(pair)
        ranks.append((loss,total,bad,worst,cost))
        aux.append([min(1.5,np.log1p(loss)/8),min(1.5,min(r.hp for r in pair)/1200),
                    min(1.5,min(r.counter for r in pair)/1700)])
    best=min(ranks)
    if ranks[group['best']]!=best:
        raise ValueError('监督标签与塔损优先级不符')
    mass=[]
    for loss,total,bad,worst,cost in ranks:
        if (loss,total)==best[:2]:
            mass.append(np.exp(-min(15.,(bad-best[2])/325)))
        else:
            mass.append(.018*np.exp(-min(10.,(loss-best[0])/450)))
    y=np.empty((len(aux),4),'f4')
    exact=np.asarray([v==best for v in ranks],'f4')
    y[:,0]=.65*np.asarray(mass)/sum(mass)+.35*exact/exact.sum()
    y[:,1:]=aux
    return y


def batch(groups):
    xs,ys,sizes=[],[],[]
    for group in groups:
        moves=[a[0] for a in group['actions']]
        xs.append(features(data.public(group),moves))
        ys.append(targets(group))
        sizes.append(len(moves))
    return np.concatenate(xs),np.concatenate(ys),np.array(sizes,'i4')


def loss_grad(output,y,sizes):
    first=np.cumsum(sizes)-sizes
    logits=output[:,0]
    z=logits-np.repeat(np.maximum.reduceat(logits,first),sizes)
    ez=np.exp(z)
    den=np.repeat(np.add.reduceat(ez,first),sizes)
    nll=float(-np.dot(y[:,0],z-np.log(den)))/len(sizes)
    g=(output-y)*(.7/len(output))
    g[:,0]=(ez/den-y[:,0])/len(sizes)
    return nll,g


def train_batch(net,opt,pack,step,rate):
    x,y,sizes=pack
    a,b,logits=forward(net,x)
    nll,g=loss_grad(logits,y,sizes)
    db=(g@net['v'].T)*(b>0)
    da=(db@net['u'].T)*(a>0)
    grads=dict(w=x.T@da,b=da.sum(axis=0),u=a.T@db,c=db.sum(axis=0),
               v=b.T@g,d=g.sum(axis=0))
    learning.adam(net,opt,grads,step,rate)
    return nll


def version():
    return data.signature(Path(__file__),Path(learning.__file__))


def save(path,net,meta):
    if not all(np.isfinite(a).all() for a in net.values()):
        raise FloatingPointError('参数含无效值')
    tmp=path.with_suffix('.tmp')
    path.parent.mkdir(parents=True,exist_ok=True)
    with tmp.open('wb') as f:
        np.savez_compressed(f,**net,metadata=json.dumps(dict(meta,version=version(),deck=w.ORDER)))
    tmp.replace(path)


def load(path,expected=None):
    with np.load(path,allow_pickle=False) as ar:
        meta=json.loads(ar['metadata'].item())
        net={k:ar[k] for k in ar.files if k!='metadata'}
    ref=new(0)
    if (meta['version']!=(expected or version()) or tuple(meta['deck'])!=w.ORDER or
            net.keys()!=ref.keys() or any(net[k].shape!=v.shape or
            not np.isfinite(net[k]).all() for k,v in ref.items())):
        raise ValueError('解牌模型版本、权重或卡表不符')
    return net,meta

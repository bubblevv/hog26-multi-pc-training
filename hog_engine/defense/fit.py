"""Train the single-card model first, then fine-tune it on revealed follow-ups."""
import argparse
import hashlib
import random
import time
import zlib
from pathlib import Path
import numpy as np

from . import data, rank, waves as w

SEED=12292026


def dev(seed):
    if not w.SINGLE_SEED<=seed<w.COMBO_SEED+1000000 or seed%100>=60:
        raise ValueError('留出起手和评测种子禁止拟合')
    return seed%10==9


def pack(groups):
    x,y,sizes=rank.batch(groups)
    return (zlib.compress(x.tobytes(),1),y,sizes)


def unpack(block):
    raw,y,sizes=block
    x=np.frombuffer(zlib.decompress(raw),'f4').reshape(len(y),-1)
    return x,y,sizes


def chunks(groups):
    return [pack(groups[j:j+48]) for j in range(0,len(groups),48)]


def collect(sources,seed):
    rng=random.Random(seed)
    train,val=[],[]
    loc=list(sources)
    rng.shuffle(loc)
    digest=hashlib.sha256()
    ids=set()
    rows=[[],[]]
    for path,tag in loc:
        content=data.read(path,tag)
        digest.update(bytes.fromhex(data.sha(path)))
        for g in content['groups']:
            key=(g['wave'][0],len(g['wave'][3]))
            if key in ids:
                raise ValueError('重复训练场景')
            ids.add(key)
            rows[dev(key[0])].append(g)
        for i,blocks in enumerate((train,val)):
            if len(rows[i])>=500:
                rng.shuffle(rows[i])
                blocks.extend(chunks(rows[i]))
                rows[i].clear()
    for i,blocks in enumerate((train,val)):
        rng.shuffle(rows[i])
        blocks.extend(chunks(rows[i]))
    if not train or not val:
        raise ValueError('缺少独立开发样本')
    return train,val,digest.hexdigest()


def measure(net,blocks):
    n=hit=shortlist=0
    loss=0.
    for block in blocks:
        x,y,sizes=unpack(block)
        pred=rank.forward(net,x)[-1]
        loss+=rank.loss_grad(pred,y,sizes)[0]*len(sizes)
        n+=len(sizes)
        start=0
        for size in sizes:
            sl=slice(start,start+size)
            labels=y[sl,0]
            order=np.argsort(-pred[sl,0],kind='stable')
            hit+=int(labels[order[0]]==labels.max())
            shortlist+=int(labels[order[:5]].max()==labels.max())
            start+=size
    return dict(n=n,nll=round(loss/n,5),top1=round(hit/n,5),top5=round(shortlist/n,5))


def learn(initial,blocks,validation,epochs,rate,seed,verbose=True,history=None):
    rng=random.Random(seed)
    net={k:v.copy() for k,v in initial.items()}
    opt=rank.learning.optimizer(net)
    step=0
    best=float('inf')
    chosen=0
    run=list(blocks)
    for epoch in range(1,epochs+1):
        rng.shuffle(run)
        total=0.
        lr=rate/(1+.075*(epoch-1))
        for block in run:
            step+=1
            total+=rank.train_batch(net,opt,unpack(block),step,lr)*len(block[2])
        row=dict(epoch=epoch,train_nll=round(total/sum(len(b[2]) for b in run),5))
        if validation:
            row.update(measure(net,validation))
            if row['nll']<best:
                best=row['nll']
                chosen=epoch
        if history is not None:
            history.append(row)
        if verbose:
            print(row,flush=True)
    return net,chosen if validation else epochs


def sources(out,stage,blocks):
    if stage==1:
        info=data.read(out/'single-source.json')
        if info['id']!=data.signature()+'-'+str(info['budget']):
            raise ValueError('第一阶段代码或数值表与样本不匹配')
        tasks=list(data.jobs(out/'singles',info['budget']))
        tasks=tasks[:blocks*len(w.e.VARIANTS)]
        return [(path,tag) for tag,path,_,_ in tasks]
    from . import combos
    return combos.sources(out,blocks)


def train(out,stage,epochs,blocks=6,filename=None):
    t=time.monotonic()
    seed=SEED+stage
    net=rank.new(seed)
    base=None
    if stage==2:
        src=out/'single.npz'
        net,parent=rank.load(src)
        base=data.sha(src)
        if parent['stage']!=1 or parent['blocks']!=6:
            raise ValueError('先完成单牌全量训练')
    tag=rank.version()
    paths=sources(out,stage,blocks)
    train,val,source=collect(paths,seed)
    counts=dict(learn=sum(len(b[2]) for b in train),dev=sum(len(b[2]) for b in val),
                options=sum(len(b[1]) for b in train+val))
    print('Sample counts',counts,'seconds',round(time.monotonic()-t,1),flush=True)
    history=[]
    initial=measure(net,val)
    print('Before',initial,flush=True)
    if stage==2:
        # One part of old examples for three parts of new, so a follow-up does not
        # erase the first response. Exclude all held-out hands.
        original=sources(out,1,6)
        random.Random(seed).shuffle(original)
        revisit=original[:max(1,counts['learn']//27)]
        old,oldval,oldtag=collect(revisit,seed)
        counts['rehearsal']=sum(len(b[2]) for b in old+oldval)
        train+=old+oldval
        source=hashlib.sha256((source+oldtag).encode()).hexdigest()
    rate=.002 if stage==1 else .0009
    _,chosen=learn(net,train,val,epochs,rate,seed,history=history)
    print('Refit on all training hands for',chosen,'epochs',flush=True)
    fitted,_=learn(net,train+val,[],chosen,rate,seed,verbose=False)
    stem=filename or (('single' if stage==1 else 'combo') if blocks==6 else f'pilot-{stage}-{blocks}')
    dest=out/(stem+'.npz')
    meta=dict(stage=stage,seed=seed,source=source,base=base,blocks=blocks,counts=counts,
              epochs=chosen,initial=initial,development=history[chosen-1],history=history,
              train_version=data.sha(Path(__file__)),model_inputs=rank.inputs(),rate=rate)
    if rank.version()!=tag:
        raise RuntimeError('训练期间代码已变化')
    rank.save(dest,fitted,meta)
    restored,_=rank.load(dest)
    if any(not np.array_equal(v,restored[k]) for k,v in fitted.items()):
        raise RuntimeError('存档复核失败')
    report=dict(meta,sha256=data.sha(dest),seconds=round(time.monotonic()-t,1))
    data.write(out/(stem+'-fit.json'),report)
    print('Saved',dest,report['sha256'],report['seconds'],'s',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage',type=int,choices=[1,2],required=True)
    parser.add_argument('--out',type=Path,default=w.OUT)
    parser.add_argument('--epochs',type=int,default=20)
    parser.add_argument('--blocks',type=int,choices=range(1,7),default=6)
    options=parser.parse_args()
    train(options.out,options.stage,options.epochs,options.blocks)

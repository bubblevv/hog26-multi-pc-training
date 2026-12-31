"""Real human matchup frequencies, including cards missing from the simulator.

An opponent-only ridge logistic model. Keep outcomes out of the game policy.
Fit on December 17–22, choose regularization on 23, score once on 24–25.
"""
import os
for var in ("OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","OMP_NUM_THREADS"):
    os.environ[var]="1"
import argparse
import hashlib
import json
import math
import numpy as np

import arena
from dec_arena import CARDS, OUT, read_archive, validate

FILE=OUT/"matchup_model.json"
RESULT=OUT/"matchups.json"


def dataset(part):
    archive=read_archive()
    validate(archive,part)
    names=sorted(CARDS)
    index={k:i+1 for i,k in enumerate(names)}
    opponents=archive[part]["opponents"]
    labels=sorted(opponents)
    x=np.zeros((len(labels),len(index)+1),dtype=float)
    x[:,0]=1.
    for i,label in enumerate(labels):
        cols=[index[name] for name in label.split(",")]
        if len(cols)!=8 or len(set(cols))!=8:
            raise ValueError("Invalid deck")
        x[i,cols]=1.
    n,wins=np.array([opponents[k] for k in labels],dtype=float).T
    if wins.sum()!=archive[part]["hog_wins"] or np.any((wins<0)|(wins>n)):
        raise ValueError("Invalid perspective totals")
    return dict(part=part,names=names,labels=labels,x=x,n=n,wins=wins)


def prob(d,w):
    return 1/(1+np.exp(-np.clip(d["x"]@w,-30.,30.)))


def fit(d,ridge):
    if d["part"]!="train" or ridge<=0:
        raise ValueError("Fit only on training dates and regularize")
    x,n,y=d["x"],d["n"],d["wins"]
    w=np.zeros(x.shape[1])
    penalty=np.full_like(w,ridge)
    penalty[0]=0.
    for i in range(32):
        q=prob(d,w)
        gradient=x.T@(n*q-y)+penalty*w
        curvature=x.T@(x*(n*q*(1-q))[:,None])+np.diag(penalty)
        step=np.linalg.solve(curvature,gradient)
        w-=step
        if max(abs(step))<1e-9:
            return w
    raise ValueError("Logistic fit did not converge")


def metrics(d,p):
    y,n=d["wins"],d["n"]
    if p.shape!=n.shape or not np.all((p>0)&(p<1)):
        raise ValueError("One probability inside (0,1) per opponent deck")
    return dict(views=int(n.sum()),wins=int(y.sum()),observed=float(y.sum()/n.sum()),
                predicted=float(n@p/n.sum()),
                log_loss=float(-(y@np.log(p)+(n-y)@np.log1p(-p))/n.sum()),
                brier=float((y@((1-p)**2)+(n-y)@(p**2))/n.sum()))


def grouped(d):
    counts=d["x"][:,1:].T@d["n"]
    wins=d["x"][:,1:].T@d["wins"]
    result={}
    z=1.96
    for k,n,v in zip(d["names"],counts,wins):
        if n<=0:
            result[k]=dict(views=0,wins=0,fraction=None,low=None,high=None)
            continue
        p=v/n
        center=(p+z*z/(2*n))/(1+z*z/n)
        half=z*math.sqrt((p*(1-p)+z*z/(4*n))/n)/(1+z*z/n)
        result[k]=dict(views=int(n),wins=int(v),fraction=float(p),
                       low=max(0.,float(center-half)),high=min(1.,float(center+half)))
    return result


def evaluate(d,model):
    if d["names"]!=model["order"]:
        raise ValueError("Catalog changed")
    base=np.full_like(d["n"],model["constant"])
    return dict(baseline=metrics(d,base),ridge=metrics(d,prob(d,model["weights"])),cards=grouped(d))


def train():
    tr,valid=dataset("train"),dataset("validation")
    fits=[]
    for reg in (1.,4.,16.,64.,256.,1024.):
        w=fit(tr,reg)
        fits.append(dict(ridge=reg,weights=w.tolist(),loss=metrics(valid,prob(valid,w))["log_loss"]))
    best=min(fits,key=lambda x:x["loss"])
    model=dict(order=tr["names"],split="train",constant=float(tr["wins"].sum()/tr["n"].sum()),
               selected=best["ridge"],weights=best["weights"],
               validation_loss={str(x["ridge"]):x["loss"] for x in fits},train_cards=grouped(tr))
    model["validation"]=evaluate(valid,model)
    arena.save(FILE,model)
    print("validation",best["ridge"],{k:m for k,m in model["validation"].items() if k!="cards"})


def test():
    model=json.loads(FILE.read_text("utf8"))
    result=evaluate(dataset("test"),model)
    result.update(model_sha256=hashlib.sha256(FILE.read_bytes()).hexdigest(),split="test")
    arena.save(RESULT,result)
    print("test",result["ridge"],result["baseline"])


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("command",choices=["train","test"])
    args=parser.parse_args()
    (test if args.command=="test" else train)()

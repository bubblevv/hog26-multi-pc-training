"""Frozen-model evaluation on 24–25 December opponent frequencies.

The primary endpoint uses unmodified base decks and all three friendly
configurations in equal proportions. Each supported appearance gets four
fresh deals x two seats x three configurations. No human win flag is used.
"""
import argparse
from collections import defaultdict
import csv
import gzip
import hashlib
from itertools import islice
import json
import math
from pathlib import Path
import random
import statistics

import arena
from dec_arena import (OUT, FORMS, INTERNAL, League, baseline, delta, name, pool,
                       read_archive, serial, upgrade)
from dec_train import BEST, config, summary

COLUMNS=["result","ticks","own_towers","own_plays","own_cost","own_king","own_left","own_right",
         "other_towers","other_plays","other_cost","other_king","other_left","other_right",
         *map(name,arena.IDS),"own_skills","own_evolutions","own_skill_cost",
         "other_skills","other_evolutions","other_skill_cost"]
HEADER=["mode","form","deck","opponent_ids","seed","seat","model",*COLUMNS]
MODELS=("g84","learned","no_teacher")
REPORT=OUT/"evaluation.json"


def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1<<20),b""):
            h.update(block)
    return h.hexdigest()


def locked(path):
    data=json.loads(path.read_text("utf8"))
    if data.get("split")!="validation" or "selected" not in data:
        raise ValueError("Selection must be frozen on validation")
    c=data["config"]
    if c!=config(c["seed"],c["population"],c["pairs"],c["validation"]):
        raise ValueError("Training fingerprint changed")
    serial(data["weights"])
    checkpoint=json.loads((path.parent/data["selected"]/"best.json").read_text("utf8"))
    if any(data[k]!=checkpoint[k] for k in checkpoint):
        raise ValueError("Best checkpoint changed")
    return data


def pairs(entries,form,stress,first,repeats):
    if not 2_000_000_000<=first<4_000_000_000 or repeats<1 or not 0<=form<=2:
        raise ValueError("Reserved evaluation range")
    seed=first
    for deck,count,label in entries:
        for _ in range(count*repeats):
            d=upgrade(deck,random.Random(seed)) if stress else deck
            yield label,[(seed,seat,form,d) for seat in (0,1)]
            seed+=1


def cluster(changes,labels):
    """Normal interval clustering the paired score differences by exact base deck."""
    if len(changes)!=len(labels):
        raise ValueError("One deck label per paired deal")
    center=statistics.fmean(changes)
    totals=defaultdict(float)
    for value,label in zip(changes,labels):
        totals[label]+=value-center
    k=len(totals)
    if k<2:
        return None
    radius=1.96*math.sqrt(k/(k-1)*sum(x*x for x in totals.values()))/len(labels)
    return [max(-1,center-radius),min(1,center+radius)]


def compare(old,new,labels):
    if len(old)!=len(new) or len(old)!=len(labels)*2:
        raise ValueError("Unpaired results")
    before,after=([(r[0]+1)/2 for r in rows] for rows in (old,new))
    d=delta(before,after)
    changes=[(after[i]+after[i+1]-before[i]-before[i+1])/2 for i in range(0,len(new),2)]
    return dict(g84=summary(old),learned=summary(new),decks=len(set(labels)),
                by_deck_ci95=cluster(changes,labels),**d)


def audit_trace(row,events,job):
    seat=job[1]
    if not events or any(x[0]>=row[1] or x[0]%5 or x[1] not in (0,1)
                         or x[6]<0 or x[5]+.0001<x[6] for x in events):
        raise ValueError("Invalid deployment or elixir")
    for i,team in enumerate((seat,1-seat)):
        e=[x for x in events if x[1]==team]
        plays=[x for x in e if x[2]>=0]
        abilities=[x for x in e if x[8]>=0]
        if (len(plays)!=row[3+6*i] or len(plays)+len(abilities)!=len(e)
            or sum(x[6] for x in e)!=row[4+6*i] or len(abilities)!=row[22+3*i]
            or sum(x[7] for x in e)!=row[23+3*i]
            or sum(x[6] for x in abilities)!=row[24+3*i]):
            raise ValueError("Action ledger does not balance")
        if i==0:
            counts=[sum(INTERNAL[int(x[2])][2]==card for x in plays) for card in arena.IDS]
            if counts!=row[14:22]:
                raise ValueError("Own card ledger mismatch")


def block_rows(rows,indices):
    return [r for i in indices for r in rows[2*i:2*i+2]]


def by_subset(a,b,labels,keep):
    idx=[i for i,k in enumerate(labels) if keep(k)]
    if len(idx)<2:
        return None
    return compare(block_rows(a,idx),block_rows(b,idx),[labels[i] for i in idx])


def condition(league,writer,mode,form,items,models,training,records):
    labels=[]
    sets=[[] for _ in models]
    items=iter(items)
    while chunk:=list(islice(items,256)):
        batch=[task for key,pair in chunk for task in pair]
        names=[key for key,pair in chunk]
        groups=league.evaluate(models,batch,baseline())
        if not labels:
            # Always replay the first deal, independent of who won.
            for index in (0,1):
                repeated,=league.evaluate([models[index]],batch[:2],baseline(),True)
                for j,(row,events) in enumerate(repeated):
                    if row!=groups[index][j]:
                        raise ValueError("Repeated seed disagrees")
                    audit_trace(row,events,batch[j])
                    records.append(dict(mode=mode,model=MODELS[index],job=batch[j],deck=names[0],
                                        row=row,events=events))
        for idx,rows in enumerate(groups):
            sets[idx].extend(rows)
            for i,(r,(seed,seat,f,ids)) in enumerate(zip(rows,batch,strict=True)):
                writer.writerow([mode,form,names[i//2]," ".join(map(str,ids)),seed,seat,MODELS[idx],*r])
        labels.extend(names)
    a,b=sets[:2]
    result=compare(a,b,labels)
    if mode!="duel":
        result["unseen"]=by_subset(a,b,labels,lambda k:k not in training)
    if len(sets)>2:
        result["no_teacher"]=summary(sets[2])
        result["teacher_effect"]=delta(*[[(r[0]+1)/2 for r in group] for group in (sets[2],b)])
    print(mode,form, len(a), "g84 %.3f learned %.3f"%(result["g84"]["score"],result["learned"]["score"]),flush=True)
    return result,sets,labels


def evaluate(league,selected,target):
    model=locked(selected)
    weights=model["weights"]
    ablation=weights[:56]+[0.]+weights[57:]
    played=pool("test")
    test=read_archive()["test"]
    training=set(read_archive()["train"]["opponents"])
    report=dict(selected=sha(selected),generation=model["generation"],run=model["selected"],
                dates=test["dates"],views=test["hog_views"],excluded=played["excluded"],
                slots_rejected=played["slots"],supported=len(played["entries"]),
                cards_skipped=sorted({k for k in test["cards"] if k not in map(name,INTERNAL)}))
    records=[]
    tmp=target.with_name("evaluation.partial.csv.gz")
    with gzip.open(tmp,"wt",encoding="utf8",newline="",compresslevel=4) as stream:
        writer=csv.writer(stream)
        writer.writerow(HEADER)
        for i,(mode,n) in enumerate([("base",4),("stress",2),("duel",1024)]):
            groups=[]
            a,b,t,labels=[],[],[],[]
            for f in range(3):
                start=2_400_000_000+10_000_000*i+1_000_000*f
                entries=played["entries"] if mode!="duel" else [(FORMS[f],1,"self")]
                items=pairs(entries,f,mode=="stress",start,n)
                contenders=[baseline(),weights]+([ablation] if mode=="base" else [])
                result,rows,names=condition(league,writer,mode,f,items,contenders,training,records)
                groups.append(result)
                labels.extend(names)
                a.extend(rows[0]); b.extend(rows[1])
                if mode=="base":
                    t.extend(rows[2])
            total=compare(a,b,labels)
            if mode!="duel":
                total["unseen"]=by_subset(a,b,labels,lambda k:k not in training)
            if mode=="base":
                total["no_teacher"]=summary(t)
                total["teacher_effect"]=delta(*[[(r[0]+1)/2 for r in group] for group in (t,b)])
                total["families"]={card:by_subset(a,b,labels,lambda k:card in k.split(","))
                                  for card in ("balloon","hog-rider","royal-hogs","lava-hound","ronin","mega-knight",
                                               "pekka","golem","x-bow","goblin-barrel","royal-giant","goblin-drill")}
            report[mode]=dict(forms=groups,total=total)
            print(mode,"overall",round(total["change"],5),total["ci95"],flush=True)
    final=target.with_name("games.csv.gz")
    tmp.replace(final)
    trace_file=target.with_name("traces.json")
    arena.save(trace_file,dict(fields=["tick","team","card","x","y","elixir","cost","evolved","skill_slot"],
                               rows=records))
    report.update(simulations=league.count-len(records),audit_games=len(records),
                  games_sha256=sha(final),traces_sha256=sha(trace_file))
    arena.save(target,report)
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--workers",type=int,default=6)
    parser.add_argument("--selected",type=Path,default=BEST)
    parser.add_argument("--out",type=Path,default=REPORT.parent)
    args=parser.parse_args()
    args.out.mkdir(exist_ok=True,parents=True)
    if any((args.out/n).exists() for n in ("games.csv.gz","traces.json","evaluation.json")):
        parser.error("Results exist. Use --out with a separate folder to reproduce.")
    with League(args.workers) as league:
        evaluate(league,args.selected,args.out/"evaluation.json")

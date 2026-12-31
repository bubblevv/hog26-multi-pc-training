"""Refine policy 84 with a frozen November teacher and December opponent decks."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import random
import statistics
import time

import arena
from build_dec import ROOT, digest, fingerprint
from dec_arena import OUT, CARDS, League, initial, baseline, schedule, serial, read_archive

RUNS=(2604,2605)
BEST=OUT/"selected.json"


def stable(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def config(seed,population,pairs,validation):
    if (not 1<=seed<=9998 or population<4 or population%2 or
            not 2<=pairs<=99 or not 2<=validation<=10000):
        raise ValueError("invalid seed, population or batch sizes")
    parts=read_archive()
    return dict(seed=seed,population=population,pairs=pairs,validation=validation,
                selection_every=6,engine=fingerprint(),
                python=digest(*(ROOT/n for n in ("dec_arena.py","dec_train.py","arena.py"))),
                teacher=digest(OUT/"teacher_model.json",OUT/"teacher_prior.json"),
                cards=stable({k:v["sim"] for k,v in CARDS.items()}),baseline=stable(baseline()),
                opponent_mix={k:stable({d:v[0] for d,v in parts[k]["opponents"].items()})
                              for k in ("train","validation")})


def deal_start(conf,g):
    if not 1<=g<=999:
        raise ValueError("generation outside 1..999")
    return conf["seed"]*100000+100*g


def limit(w):
    serial(w)
    bounds=[(-3.5,3.5)]*56+[(.07,.85),(-1.5,1.5),(-1.5,1.5),(-.6,1.8),
                            (-1.,2.),(-1.6,1.6),(-.5,2.),(-1.2,1.6)]
    return [min(hi,max(lo,x)) for x,(lo,hi) in zip(w,bounds)]


def summary(rows):
    stats=arena.stats(rows)
    stats.update(mean_abilities=round(sum(r[22] for r in rows)/len(rows),3),
                 mean_evolved=round(sum(r[23] for r in rows)/len(rows),3))
    return stats


def grade(rows,jobs):
    # Prefer good results across loadouts without abandoning a card.
    rates=[statistics.fmean((r[0]+1)/2 for j,r in zip(jobs,rows) if j[2]==f)
           for f in set(j[2] for j in jobs)]
    raw=statistics.fmean((r[0]+1)/2 for r in rows)
    return .84*raw+.16*min(rates)-.035*arena.coverage_gap(rows)


def train(league,folder,conf,generations,resume):
    folder.mkdir(parents=True,exist_ok=True)
    latest=folder/"latest.json"
    if resume!=latest.exists() or not 1<=generations<=999:
        raise ValueError("Invalid generation count or resume flag")
    seed,pop=conf["seed"],conf["population"]
    if resume:
        state=json.loads(latest.read_text("utf8"))
        if state["config"]!=conf or generations<=state["generation"]:
            raise ValueError("Mismatched configuration or training already finished")
    else:
        state=dict(config=conf,generation=0,weights=list(initial()),momentum=[0.]*64,
                   history=[list(baseline())],best=-1.,best_generation=-1,
                   train_games=0,validation_games=0,metrics=[],seconds=0.)
    started,seconds=time.monotonic(),state["seconds"]
    validation=schedule("validation",1_010_000_000,conf["validation"])
    for g in range(state["generation"]+1,generations+1):
        rng=random.Random(f"dec-train:{seed}:{g}")
        jobs=schedule("train",deal_start(conf,g),conf["pairs"])
        current=state["weights"]
        # The random opponent weights affect only exact mirrors.
        rival=current if g%3==0 else rng.choice(state["history"])
        noise=[[rng.gauss(0,1) for _ in current] for _ in range(pop//2)]
        sigma=.125+.235*math.exp(-g/50)
        variants=[limit([m+sign*sigma*z*(1 if j<56 else .60)
                         for j,(m,z) in enumerate(zip(current,d))])
                  for d in noise for sign in (1,-1)]
        batches=league.evaluate(variants,jobs,rival)
        values=[statistics.fmean(map(arena.fitness,rows))-.075*arena.coverage_gap(rows) for rows in batches]
        sd=max(.001,statistics.pstdev(values))
        diff=[(x-y)/sd for x,y in zip(values[::2],values[1::2])]
        gradient=[sum(v*d[j] for v,d in zip(diff,noise))/pop for j in range(len(current))]
        velocity=[.63*a+.37*b for a,b in zip(state["momentum"],gradient)]
        scale=max(.04,math.sqrt(statistics.fmean(v*v for v in velocity)))
        eta=.022+.061*math.exp(-g/41)
        weights=limit([.9995*m+eta*v/scale*(1 if j<56 else .6)
                       for j,(m,v) in enumerate(zip(current,velocity))])
        state.update(generation=g,weights=weights,momentum=velocity)
        state["train_games"]+=sum(map(len,batches))
        entry=dict(generation=g,fitness=round(statistics.fmean(values),7),teacher=weights[56],
                   deals=[jobs[0][0],jobs[-1][0]])
        if g==1 or g%conf["selection_every"]==0:
            rows,=league.evaluate([weights],validation,baseline())
            state["validation_games"]+=len(rows)
            entry.update(validation=summary(rows),grade=grade(rows,validation))
            checkpoint=dict(generation=g,config=conf,weights=weights,grade=entry["grade"],
                            validation=entry["validation"],train_games=state["train_games"])
            arena.save(folder/f"g{g:04d}.json",checkpoint)
            if entry["grade"]>state["best"]:
                state.update(best=entry["grade"],best_generation=g)
                arena.save(folder/"best.json",checkpoint)
            state["history"].append(weights)
            print(f"run {seed} g{g:03} trained {state['train_games']:,} validation {entry['validation']['score']:.2%}  "
                  f"grade {entry['grade']:.4f} best g{state['best_generation']} elapsed {time.monotonic()-started:.1f}s",flush=True)
        state["metrics"].append(entry)
        state["seconds"]=round(seconds+time.monotonic()-started,3)
        arena.save(latest,state)
    return state


def freeze(league,folders,target,deals=3072):
    if target.exists():
        raise ValueError("Selection already frozen; use a distinct experiment folder")
    models=[]
    for folder in folders:
        checkpoint=json.loads((folder/"best.json").read_text("utf8"))
        c=checkpoint["config"]
        if c!=config(c["seed"],c["population"],c["pairs"],c["validation"]):
            raise ValueError("The training inputs changed")
        models.append(checkpoint)
    jobs=schedule("validation",1_220_000_000,deals)
    candidates=[baseline(),initial()]+[m["weights"] for m in models]
    original,teacher,*runs=league.evaluate(candidates,jobs,baseline())
    results=[dict(run=f.name,generation=model["generation"],grade=grade(rows,jobs),metrics=summary(rows))
             for f,model,rows in zip(folders,models,runs)]
    index=max(range(len(results)),key=lambda i:results[i]["grade"])
    out=dict(split="validation",seed_start=jobs[0][0],games_per_candidate=len(jobs),
             baseline=summary(original),teacher_initial=summary(teacher),candidates=results,
             selected=results[index]["run"],**models[index])
    arena.save(target,out)
    return out


def main():
    p=argparse.ArgumentParser(description="December offline experiment")
    p.add_argument("--workers",type=int,default=6)
    p.add_argument("--generations",type=int,default=120)
    p.add_argument("--population",type=int,default=36)
    p.add_argument("--pairs",type=int,default=24)
    p.add_argument("--validation",type=int,default=512)
    p.add_argument("--resume",action="store_true")
    p.add_argument("--folder",type=Path,default=OUT)
    args=p.parse_args()
    target=args.folder/"selected.json"
    if target.exists():
        p.error("Selection frozen. Use --folder for a new experiment.")
    folders=[]
    with League(args.workers) as league:
        for seed in RUNS:
            folder=args.folder/f"run{seed}"
            folders.append(folder)
            conf=config(seed,args.population,args.pairs,args.validation)
            latest=folder/"latest.json"
            resume=args.resume and latest.exists()
            if resume:
                state=json.loads(latest.read_text("utf8"))
                if state["config"]!=conf or state["generation"]>args.generations:
                    p.error("Configuration mismatch")
                if state["generation"]==args.generations:
                    continue
            train(league,folder,conf,args.generations,resume)
        result=freeze(league,folders,target)
    print("Selection locked",result["selected"],result["generation"],flush=True)


if __name__=="__main__":
    main()

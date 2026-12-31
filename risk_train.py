"""Fit a risk-sensitive policy on past games without changing the December baseline."""
import argparse
import json
import math
from pathlib import Path
import random
from statistics import fmean, pstdev
import time

import arena
import dec_arena as a
from dec_eval import BEST, locked, sha
from dec_train import limit, stable

# Keep the original run (with the inverted update) intact for comparison.
OUT = arena.ROOT / "output" / "risk" / "ascent"
PICK = OUT / "candidate.json"


def schedule(part, start, blocks, hard=()):
    """48 paired deals per block. The engine uses bit 0 for the enemy style."""
    if (part not in ("train", "validation") or start % 64 or blocks < 1 or
        (not 300_000_000 <= start < start+64*blocks <= 900_000_000 if part=="train"
         else not 1_500_000_000 <= start < start+64*blocks <= 2_000_000_000)):
        raise ValueError("invalid balanced schedule")
    if part=="validation" and hard:
        raise ValueError("mined opponents are train only")
    decks, cumulative = a.draws(part)
    rng = random.Random(f"risk:{part}:{start}")
    pairs = []
    for block in range(blocks):
        # Randomize lane preference bits while balancing style in every stratum.
        seeds = [list(range(start+block*64+b,start+block*64+64,2)) for b in (0,1)]
        for s in seeds:
            rng.shuffle(s)
        for form in range(3):
            for tag in ["base"]*3 + ["stress"]*3 + ["mirror", "hard" if hard else "base"]:
                for style in (0,1):
                    seed = seeds[style].pop()
                    if tag == "mirror":
                        deck = a.FORMS[form]
                    elif tag == "hard":
                        deck = rng.choice(hard)
                    else:
                        deck = rng.choices(decks,cum_weights=cumulative,k=1)[0]
                        if tag == "stress":
                            deck = a.upgrade(deck,rng)
                    pairs.append((seed,form,deck,tag))
    rng.shuffle(pairs)
    return ([(s,seat,f,d) for s,f,d,_ in pairs for seat in (0,1)],
            [tag for _,_,_,tag in pairs])


def metrics(rows):
    n = len(rows)
    if not n or n % 2:
        raise ValueError("expected complete seat pairs")
    wins = sum(r[0]>0 for r in rows)
    lost = sum(r[0]<0 for r in rows)
    return dict(games=n,wins=wins,losses=lost,draws=n-wins-lost,
                win_rate=wins/n,score=(n+wins-lost)/(2*n),
                double_loss=sum(x[0]==y[0]==-1 for x,y in zip(rows[::2],rows[1::2]))*2/n,
                severe=sum(r[0]<0 and r[8]-r[2]>=2 for r in rows)/n,
                king_lost=sum(r[5]==0 for r in rows)/n)


def value(m):
    return m["score"] - .20*m["double_loss"] - .12*m["severe"] - .08*m["king_lost"]


def utility(rows):
    return (value(metrics(rows)) + .14*fmean(arena.fitness(r)-r[0] for r in rows)
            - .015*arena.coverage_gap(rows))


def promote(old, new):
    return (new["win_rate"]>old["win_rate"] and new["score"]>old["score"] and
            new["double_loss"]<=old["double_loss"]+.002 and new["severe"]<=old["severe"]+.001)


def grade(rows,jobs):
    forms = [metrics([r for j,r in zip(jobs,rows,strict=True) if j[2]==k]) for k in range(3)]
    m = metrics(rows)
    # Give extra weight to the equipped Ice Golem setup and to the weakest setup.
    return dict(total=m,forms=forms,grade=.65*value(m)+.2*value(forms[1])+.15*min(map(value,forms)))


def mine(league, parent):
    decks = a.pool("train")["entries"]
    jobs = [(370000000+i,seat,1,d) for i,(d,_,_) in enumerate(decks) for seat in (0,1)]
    rows, = league.evaluate([parent],jobs,parent)
    hard = [d for (d,_,_),x,y in zip(decks,rows[::2],rows[1::2]) if x[0]==y[0]==-1]
    if not hard:
        raise RuntimeError("empty hard pool")
    return hard,metrics(rows)


def update(current, velocity, variants, noise, batches, g, horizon):
    values = [utility(rows) for rows in batches]
    sd = max(.001,pstdev(values))
    # Each noise direction is evaluated at +sigma first, then -sigma.
    diff = [(plus-minus)/sd for plus,minus in zip(values[::2],values[1::2])]
    gradient = [sum(v*d[j] for v,d in zip(diff,noise))/len(variants) for j in range(64)]
    velocity = [.65*m+.35*d for m,d in zip(velocity,gradient)]
    scale = max(.04, math.sqrt(fmean(v*v for v in velocity)))
    rate = .010+.032*math.exp(-3*g/horizon)
    return limit([w+rate*v/scale*(1 if i<56 else .6)
                  for i,(w,v) in enumerate(zip(current,velocity))]),velocity


def train(league, folder, generations=90, population=24):
    if population<4 or population%2 or generations<1 or generations>999:
        raise ValueError("expected an even population and 1..999 generations")
    folder.mkdir(exist_ok=True,parents=True)
    target = folder/"candidate.json"
    if target.exists():
        raise FileExistsError("choose a separate experiment directory")
    parent = locked(BEST)["weights"]
    started = time.monotonic()
    cfg = dict(parent=sha(BEST),source=sha(Path(__file__)),generations=generations,population=population)
    val,_ = schedule("validation",1_650_000_000,16)
    state = folder/"progress.json"
    if state.exists():
        run = json.loads(state.read_text("utf8"))
        if cfg!=run["config"]:
            raise ValueError("incompatible progress")
        hard = [tuple(d) for d in run["hard"]]
    else:
        hard, raw = mine(league,parent)
        base, = league.evaluate([parent],val,parent)
        run = dict(config=cfg,hard=hard,mining=raw,weights=parent,velocity=[0.]*64,generation=0,
                   choices=[dict(generation=0,weights=parent,**grade(base,val))])
        arena.save(state,run)
    print("hard",len(hard),"baseline",run["choices"][0]["total"],flush=True)
    for g in range(run["generation"]+1,generations+1):
        rng = random.Random(f"balanced:{g}")
        jobs,_ = schedule("train",400000000+64*g,1,hard)
        noise = [[rng.gauss(0,1) for _ in range(64)] for _ in range(population//2)]
        sigma = .08+.12*math.exp(-3*g/generations)
        w = run["weights"]
        variants = [limit([v+sign*sigma*x*(1 if i<56 else .6) for i,(v,x) in enumerate(zip(w,d))])
                    for d in noise for sign in (1,-1)]
        batches = league.evaluate(variants,jobs,w if g%3==0 else parent)
        w,velocity = update(w,run["velocity"],variants,noise,batches,g,generations)
        run.update(weights=w,velocity=velocity,generation=g)
        if g%6==0 or g==generations:
            rows, = league.evaluate([w],val,parent)
            entry = dict(generation=g,weights=w,**grade(rows,val))
            run["choices"].append(entry)
            m = entry["total"]
            print(g, "wins %.3f double %.3f severe %.3f grade %.4f time %.1fs" %
                  (m["win_rate"],m["double_loss"],m["severe"],entry["grade"],time.monotonic()-started),
                  flush=True)
        arena.save(state,run)
    finalists = [run["choices"][0]]+sorted(run["choices"][1:],key=lambda c:-c["grade"])[:3]
    selection,_ = schedule("validation",1_720_000_000,64)
    matches = league.evaluate([c["weights"] for c in finalists],selection,parent)
    ranking = [dict(generation=c["generation"],weights=c["weights"],**grade(rows,selection))
               for c,rows in zip(finalists,matches)]
    old = ranking[0]
    chosen = max([old]+[c for c in ranking[1:] if promote(old["total"],c["total"]) and
                          c["forms"][1]["win_rate"] >= old["forms"][1]["win_rate"]],
                 key=lambda c:c["grade"])
    result = dict(config=cfg,split="validation",train_games=generations*population*96,
                  hard_decks=len(hard),hard_digest=stable(hard),ranking=ranking,**chosen)
    arena.save(target,result)
    print("selected",chosen["generation"],chosen["total"],flush=True)
    return result


if __name__=="__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--workers",type=int,default=6)
    p.add_argument("--folder",type=Path,default=OUT)
    p.add_argument("--generations",type=int,default=90)
    p.add_argument("--population",type=int,default=24)
    args = p.parse_args()
    with a.League(args.workers) as league:
        train(league,args.folder,args.generations,args.population)

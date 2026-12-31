"""December paired simulations. No game client, input automation or network."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from functools import lru_cache
import json
import math
import os
import random
import statistics
import subprocess
import threading

import arena
import teacher
from recent import OUT, REF, REPO
from build_dec import EXE, BUILD, digest, fingerprint

SPLITS=("train","validation","test")
DATES=(range(17,23),range(23,24),range(24,26))
FORMS=(tuple(arena.IDS),(129,175,125,15,6,72,7,33),(129,168,125,15,40,72,7,33))
LABELS=("基础八张","精英冰人＋觉醒炮骷","精英火枪＋觉醒炮骷")
CARDS=json.loads((OUT/"catalog.json").read_text("utf8"))["cards"]
INTERNAL={number:(k,form,item["sim"]["base"]) for k,item in CARDS.items()
          for form,number in item["sim"].items()}
BASE={k:v["sim"]["base"] for k,v in CARDS.items() if "base" in v["sim"]}
SPECIAL={i for i,(k,f,b) in INTERNAL.items() if f=="hero" or 115<=i<=122}
EVOLVED={i for i,(k,f,b) in INTERNAL.items() if f=="ev1"}


def name(cid):
    return INTERNAL[cid][0]


def setup_name(form):
    lookup={INTERNAL[i][2]:name(i)+("" if INTERNAL[i][1]=="base" else "-"+INTERNAL[i][1])
            for i in FORMS[form]}
    return "/".join(lookup[i] for i in arena.IDS)


def baseline():
    return tuple(arena.load_policy(arena.OUT/"hog26_03","g0084")["weights"])+(0.,)*8


def initial():
    # Teacher strength, elixir lead, building cycle, known air, late defence,
    # ability threshold, finishing damage, spell response.
    return baseline()[:56]+(.32,.22,.36,.38,.24,0.,.55,.32)


def serial(weights):
    if len(weights)!=64 or not all(map(math.isfinite,weights)):
        raise ValueError("Expected 64 finite coefficients")
    return " ".join(map(str,weights))


def read_archive():
    data=json.loads((OUT/"international.json").read_text("utf8"))
    if (data["repo"],data["revision"],len(data["blobs"]))!=(REPO,REF,33):
        raise ValueError("Expected the pinned, complete December archive")
    return data["splits"]


def validate(data,part):
    d=data[part]
    days={f"202612{i:02}" for i in DATES[SPLITS.index(part)]}
    if (set(d["dates"])!=days or sum(d["dates"].values())!=d["games"]
        or sum(d["modes"].values())!=d["games"] or sum(d["cards"].values())!=16*d["games"]
        or sum(x[0] for x in d["opponents"].values())!=d["hog_views"]
        or any(x[0]<1 for x in d["opponents"].values())):
        raise ValueError(f"Inconsistent dates or sample counts in {part}")


def slots(ids):
    """Place up to two active and two evolved cards in three legal slots."""
    active=[c for c in ids if c in SPECIAL]
    ev=[c for c in ids if c in EVOLVED]
    basic=[c for c in ids if c not in SPECIAL and c not in EVOLVED]
    if len(active)>2 or len(ev)>2 or len(active)+len(ev)>3:
        raise ValueError("Unsupported slot configuration")
    return (ev.pop(0) if ev else basic.pop(0),
            active.pop(0) if active else basic.pop(0), *ev, *active, *basic)


@lru_cache(maxsize=3)
def pool(part):
    data=read_archive()
    validate(data,part)
    entries=[]
    missing=slots_rejected=0
    for label,(views,_) in sorted(data[part]["opponents"].items()):
        names=label.split(",")
        if len(set(names))!=8 or len(names)!=8:
            raise ValueError("Malformed deck")
        if not all(k in BASE for k in names):
            missing+=views
            continue
        try:
            deck=slots([BASE[k] for k in names])
        except ValueError:
            slots_rejected+=views
            continue
        entries.append((deck,views,label))
    return dict(entries=entries,excluded=missing+slots_rejected,missing=missing,slots=slots_rejected)


@lru_cache(maxsize=3)
def draws(part):
    import itertools
    entries=pool(part)["entries"]
    return [r[0] for r in entries], list(itertools.accumulate(r[1] for r in entries))


def upgrade(deck,rng):
    """Synthetic stress variant. The match summary does not specify upgrade slots."""
    ids=list(deck)
    for j in rng.sample(range(8),8):
        opts=CARDS[name(ids[j])]["sim"]
        for key in rng.sample(["ev1","hero"],2):
            if key not in opts:
                continue
            attempt=ids.copy()
            attempt[j]=opts[key]
            try:
                slots(attempt)
            except ValueError:
                continue
            ids=attempt
            break
    return slots(ids)


def schedule(part,start,n):
    # The separate evaluation command is the only consumer of the December test mix.
    if (part not in ("train","validation") or n<1 or
        not (100_000<=start<=start+n-1<1_000_000_000 if part=="train"
             else 1_000_000_000<=start<=start+n-1<2_000_000_000)):
        raise ValueError("Invalid fit/selection seed range")
    rng=random.Random(f"dec:{part}:{start}")
    decks,cumulative=draws(part)
    batch=rng.choices(decks,cum_weights=cumulative,k=n)
    jobs=[]
    for i,deck in enumerate(batch):
        form=rng.choice((0,1,1,2))
        # One eighth self-play, half stress variants, the rest exact base decks.
        if i%8==0:
            deck=FORMS[form]
        elif i%8 in (1,3,5,7):
            deck=upgrade(deck,rng)
        jobs.extend((start+i,seat,form,deck) for seat in (0,1))
    return jobs


@lru_cache(maxsize=32768)
def validate_deck(deck):
    if len(deck)!=8 or any(c not in INTERNAL for c in deck) or len({name(c) for c in deck})!=8:
        raise ValueError("Invalid or duplicated cards")
    if any((c in SPECIAL and i not in (1,2)) or (c in EVOLVED and i not in (0,2))
           for i,c in enumerate(deck)):
        raise ValueError("Invalid special slot")


def validate_job(job):
    seed,seat,form,deck=job
    if not (0<=seed<2**32 and seat in (0,1) and form in (0,1,2)):
        raise ValueError("Invalid schedule")
    validate_deck(deck)


def delta(base,new):
    if len(new)!=len(base) or len(base)%2 or len(base)<4:
        raise ValueError("Need at least two matched deals with both seats")
    d=[y-x for x,y in zip(base,new)]
    pair=[(a+b)/2 for a,b in zip(d[::2],d[1::2])]
    mean=statistics.mean(pair)
    margin=1.96*statistics.stdev(pair)/math.sqrt(len(pair))
    return dict(change=mean,ci95=[max(-1.,mean-margin),min(1.,mean+margin)])


@lru_cache(maxsize=1)
def teacher_data():
    model=json.loads((OUT/"teacher_model.json").read_text("utf8"))
    prior=json.loads((OUT/"teacher_prior.json").read_text("utf8"))
    teacher.check_pair(model,prior)
    if list(map(name,arena.IDS))!=model["order"]:
        raise ValueError("Teacher order mismatch")
    data=[str(len(INTERNAL))]
    data.extend(f"{cid} {b} {key}" for cid,(key,f,b) in sorted(INTERNAL.items()))
    for i,deck in enumerate(FORMS):
        data.append(setup_name(i)+" "+" ".join(map(str,deck)))
    data.append(f"{len(model['weights'])} {model['cycle_penalty']}")
    data.extend(key+" "+" ".join(map(str,row)) for key,row in model["weights"].items())
    return "\n".join(data)+"\n"


class League(AbstractContextManager):
    def __init__(self,workers=6):
        if not 1<=workers<=12:
            raise ValueError("workers outside 1..12")
        if not EXE.exists() or (BUILD/"dec_cpu.sha256").read_text("ascii")!=fingerprint()+" "+digest(EXE):
            raise RuntimeError("Build December worker with python build_dec.py")
        self.data=teacher_data()
        self.local=threading.local()
        self.procs=[]
        self.pool=ThreadPoolExecutor(workers,thread_name_prefix="dec")
        self.count=0

    def worker(self):
        if not hasattr(self.local,"proc"):
            flags=subprocess.CREATE_NO_WINDOW|subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name=="nt" else 0
            p=subprocess.Popen([str(EXE)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                               text=True,encoding="ascii",creationflags=flags)
            self.procs.append(p)
            p.stdin.write(self.data)
            p.stdin.flush()
            if p.stdout.readline().strip()!="ready":
                raise RuntimeError("December worker initialization failed")
            self.local.proc=p
        return self.local.proc

    def predict(self,form,tick,mine,theirs):
        p=self.worker()
        parts=[-1,form,tick]
        for seq in (mine,theirs):
            parts.extend([len(seq),*(v for pair in seq for v in pair)])
        p.stdin.write(" ".join(map(str,parts))+"\n")
        p.stdin.flush()
        return list(map(float,p.stdout.readline().split()))

    def play(self,task):
        w,rival,jobs,trace=task
        p=self.worker()
        lines=[f"{len(jobs)} {serial(w)} {serial(rival)}"]
        for job in jobs:
            seed,seat,form,deck=job
            lines.append(" ".join(map(str,(seed,seat,form,*deck,int(trace)))))
        p.stdin.write("\n".join(lines)+"\n")
        p.stdin.flush()
        result=[]
        for job in jobs:
            log=[]
            line=p.stdout.readline()
            while line.startswith("@ "):
                log.append(list(map(float,line.split()[1:])))
                line=p.stdout.readline()
            r=list(map(int,line.split()))
            if (len(r)!=28 or r[0] not in (-1,0,1) or not 0<r[1]<=3000
                or sum(r[14:22])!=r[3] or sum(c*v for c,v in zip(arena.COST,r[14:22]))+r[24]!=r[4]
                or any(k<0 for k in r[2:]) or r[22]>r[24]):
                raise RuntimeError(f"Invalid December result: {job!r} {line!r}")
            result.append((r,log) if trace else r)
        return result

    def evaluate(self,models,jobs,rival,trace=False):
        if not models or not jobs:
            raise ValueError("Empty schedule")
        for j in jobs:
            validate_job(j)
        block=12
        batches=[jobs[i:i+block] for i in range(0,len(jobs),block)]
        chunks=iter(self.pool.map(self.play,((w,rival,b,trace) for w in models for b in batches)))
        results=[[r for _ in batches for r in next(chunks)] for w in models]
        self.count+=len(models)*len(jobs)
        return results

    def __exit__(self,*args):
        self.pool.shutdown(wait=True,cancel_futures=True)
        for p in self.procs:
            try:
                p.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.communicate()

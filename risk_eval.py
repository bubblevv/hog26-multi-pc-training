"""Paired simulation regression on an already inspected December deck mix.

Only the deals are new. The stress opponents have synthetic upgrades. No game
client, labels from human match outcomes or policy updates are involved.
"""
import argparse
import csv
import gzip
import io
import json
from pathlib import Path
import random

import arena
import dec_arena as a
from dec_eval import BEST, HEADER, cluster, locked, sha
import risk_train as train

MODELS = ("g96", "candidate")
MODES = ("base", "stress")
MEASURES = ("win_rate", "score", "double_loss", "severe", "king_lost")
FIRST = 3_110_000_000
STRIDE = 1_000_000


def load_candidate(path):
    data = json.loads(path.read_text("utf8"))
    cfg = data.get("config", {})
    if (data.get("split") != "validation" or cfg.get("parent") != sha(BEST) or
            cfg.get("source") != sha(Path(train.__file__))):
        raise ValueError("expected a validation choice from this trainer and parent")
    chosen = {k:data[k] for k in ("weights", "generation", "grade", "forms", "total")}
    if chosen not in data.get("ranking", []):
        raise ValueError("candidate differs from its validation checkpoint")
    a.serial(data["weights"])
    return data


def compare(old, new, labels):
    if not labels or len(old) != len(new) or len(old) != 2*len(labels):
        raise ValueError("one deck label per complete matched deal required")
    before, after = train.metrics(old), train.metrics(new)
    # Keep both seats together when computing the paired change, then cluster
    # across all occurrences, variants and friendly forms of the same base deck.
    deltas = {k:[] for k in MEASURES}
    for i in range(0,len(old),2):
        x,y = train.metrics(old[i:i+2]),train.metrics(new[i:i+2])
        for k in MEASURES:
            deltas[k].append(y[k]-x[k])
    return dict(pairs=len(labels),decks=len(set(labels)),g96=before,candidate=after,
                change={k:after[k]-before[k] for k in MEASURES},
                by_deck_ci95={k:cluster(v,labels) for k,v in deltas.items()})


def deals(entries, mode, form):
    """One fresh seed per view, with both engine styles in each stratum."""
    start = FIRST + STRIDE*(3*MODES.index(mode)+form)
    labels = [(deck,label) for deck,n,label in entries for _ in range(n)]
    if not labels or len(labels)>STRIDE:
        raise ValueError("unexpected number of views")
    # The engine uses seed parity for pressure vs defence, so shuffling the
    # labels independently prevents a deterministic style per opponent deck.
    random.Random(f"regression:{start}").shuffle(labels)
    jobs = []
    for seed,(deck,_) in enumerate(labels,start):
        if mode=="stress":
            deck = a.upgrade(deck,random.Random(seed))
        jobs.extend((seed,seat,form,deck) for seat in (0,1))
    return jobs,[name for _,name in labels]


def regression(league, parent, candidate, entries, path):
    report = {}
    all_forms = [([],[],[]) for _ in a.FORMS]
    with path.open("xb") as raw, gzip.GzipFile(filename="",mode="wb",fileobj=raw,
            compresslevel=4,mtime=0) as gz, io.TextIOWrapper(gz,encoding="utf8",newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(HEADER)
        for mode in MODES:
            totals = ([],[],[])
            groups = []
            for f in range(len(a.FORMS)):
                jobs,names = deals(entries,mode,f)
                old,new = league.evaluate([parent,candidate],jobs,parent)
                for key,rows in zip(MODELS,(old,new)):
                    for i,((seed,seat,form,deck),row) in enumerate(zip(jobs,rows,strict=True)):
                        writer.writerow([mode,form,names[i//2]," ".join(map(str,deck)),
                                         seed,seat,key,*row])
                groups.append(compare(old,new,names))
                for storage in (totals,all_forms[f]):
                    for container,values in zip(storage,(old,new,names)):
                        container.extend(values)
                print(mode,f,"paired deals",len(names),"win change %+.3f"%groups[-1]["change"]["win_rate"],
                      flush=True)
            report[mode] = dict(total=compare(*totals),forms=groups)
    report["overall"] = dict(forms=[compare(*group) for group in all_forms],
                             total=compare(*([r for rows in group for r in rows] for group in zip(*all_forms))))
    return report


def evaluate(league, candidate=train.PICK, folder=train.OUT):
    folder.mkdir(exist_ok=True,parents=True)
    games = folder/"games.csv.gz"
    target = folder/"evaluation.json"
    partial = folder/"risk_eval.partial.csv.gz"
    if any(p.exists() for p in (games,target,partial)):
        raise FileExistsError("use --out with a fresh folder")
    parent = locked(BEST)
    model = load_candidate(candidate)
    if parent["generation"]!=96 or parent["selected"]!="run2605":
        raise ValueError("unexpected parent model")
    pool = a.pool("test")
    test = a.read_archive()["test"]
    meta = dict(scope="regression on previously inspected deck frequencies, fresh seeds only",
                dates=test["dates"],views=test["hog_views"],excluded=pool["excluded"],
                supported_views=test["hog_views"]-pool["excluded"],decks=len(pool["entries"]),
                opponent="fixed heuristics or g96 for exact mirrors",forms=list(a.LABELS),
                direction="candidate minus g96",clustering="exact opponent base deck",
                seed_start=FIRST,seed_stride=STRIDE,generation=model["generation"],
                parent_sha256=sha(BEST),candidate_sha256=sha(candidate),
                source_sha256=sha(Path(__file__)),archive_sha256=sha(a.OUT/"international.json"))
    report = regression(league,parent["weights"],model["weights"],pool["entries"],partial)
    count = 4*report["overall"]["total"]["pairs"]
    if count != meta["supported_views"]*24 or sha(candidate)!=meta["candidate_sha256"]:
        raise ValueError("candidate or schedule changed")
    partial.rename(games)
    report.update(**meta,simulations=count,games_sha256=sha(games))
    arena.save(target,report)
    return report


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--candidate",type=Path,default=train.PICK)
    p.add_argument("--out",type=Path,default=train.OUT)
    p.add_argument("--workers",type=int,default=6)
    args = p.parse_args()
    with a.League(args.workers) as league:
        report = evaluate(league,args.candidate,args.out)
    print(json.dumps(report["overall"]["total"],indent=2))

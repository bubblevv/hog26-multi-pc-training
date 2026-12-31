"""Time-separated December evaluation. Store only anonymous deck counts.

The earlier archive was committed at 06:01:43 UTC. Newer files contain
backfilled older games too, so the date in the filename is insufficient.
"""
import argparse
import csv
from datetime import datetime
import gzip
import io
import json
from pathlib import Path
import random

import arena
import audit_dec
import build_holdout
from build_holdout import evaluation_league
import dec_arena as a
from dec_eval import BEST, HEADER, locked, sha
import recent
import risk_eval
import risk_train

OUT = arena.ROOT / "output" / "holdout"
REF = "b5aef5e8ce1fb3e04e55be855a24389cdaf2767f"
START = "20261225T060143.000Z"
END = "20261225T225551.000Z"
FILES = {
    "coleta_20261225T134737_r00600.ndjson.gz": "1702fdb8b7a0d723df4d7d5c5817374bff102287",
    "coleta_20261225T225542_r00601.ndjson.gz": "675aea12399108a0825c4e5a53e1965c809c2ebd",
}
MODES = ("base", "stress")


def files():
    for name, digest in FILES.items():
        url = f"https://raw.githubusercontent.com/{recent.REPO}/{REF}/data/battles/2026/12/25/{name}"
        data = recent.download(url, 15_000_000, blob=digest)
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
            for line in stream:
                yield json.loads(line)


def extract(rows):
    excluded = 0

    def window():
        nonlocal excluded
        for row in rows:
            stamp = row["battle_time"]
            if len(stamp) != len(START):
                raise ValueError("Unexpected timestamp")
            datetime.strptime(stamp, "%Y%m%dT%H%M%S.%fZ")
            if START < stamp <= END:
                yield row
            else:
                excluded += 1

    raw = recent.summarize(window())
    part = raw["splits"]["test"]
    return dict(repo=recent.REPO, revision=REF, after_revision=recent.REF,
                blobs=FILES, after_utc=START, through_utc=END,
                rows=raw["rows"]+excluded, excluded_time=excluded,
                duplicates=raw.get("duplicates", 0), malformed=raw.get("malformed", 0),
                other_mode_or_lower=raw.get("other_mode_or_lower", 0), games=part["games"],
                modes=part["modes"], views=part["hog_views"],
                opponents={k:v[0] for k,v in sorted(part["opponents"].items())})


def pool(mix):
    entries, excluded = [], 0
    for label, n in sorted(mix["opponents"].items()):
        names = label.split(",")
        if (len(names)!=8 or len(set(names))!=8 or not all(names)
                or type(n) is not int or n<=0):
            raise ValueError("Malformed deck or count")
        try:
            deck = a.slots([a.BASE[k] for k in names])
        except (KeyError, ValueError):
            excluded += n
            continue
        a.validate_deck(deck)
        entries.append((deck,n,label))
    if sum(n for _,n,_ in entries)+excluded != mix["views"]:
        raise ValueError("View count mismatch")
    return entries, excluded


def schedule(entries, mode, form):
    if form not in range(3) or not entries or sum(n for _,n,_ in entries)>156250:
        raise ValueError("Invalid evaluation stratum")
    start = 3_200_000_000 + 10_000_000*(3*MODES.index(mode)+form)
    jobs, names = [], []
    for deck, count, name in entries:
        for _ in range(count):
            # Four deals balance opponent style (bit 0) and the two players'
            # initial lane preferences (bits 2 and 5), including interactions
            # of each single lane bit with style. Every deal swaps seats.
            for offset in (0, 5, 38, 35):
                seed = start + offset
                other = a.upgrade(deck, random.Random(seed)) if mode=="stress" else deck
                jobs.extend((seed,seat,form,other) for seat in (0,1))
                names.append(name)
            start += 64
    return jobs, names


def simulate(league, path, entries, models):
    with path.open("xb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb",
            compresslevel=4, mtime=0) as gz, io.TextIOWrapper(gz,encoding="utf8",newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(HEADER)
        for mode in MODES:
            for form in range(3):
                jobs, names = schedule(entries, mode, form)
                groups = league.evaluate(list(models.values()), jobs, models["g96"])
                for model, rows in zip(models,groups,strict=True):
                    for i, (job,row) in enumerate(zip(jobs,rows,strict=True)):
                        seed,seat,_,deck = job
                        writer.writerow([mode,form,names[i//2]," ".join(map(str,deck)),
                                         seed,seat,model,*row])
                print(mode,a.LABELS[form],len(jobs),"games per policy",flush=True)


def results(groups, names):
    summary = {k:risk_train.metrics(rows) for k,rows in groups.items()}
    summary.update(decks=len(set(names)), pairs=len(names))
    for new, old in (("g96","g84"), ("risk","g96"), ("risk","g84")):
        pair = risk_eval.compare(groups[old], groups[new], names)
        summary[f"{new}_vs_{old}"] = {k:pair[k] for k in ("change","by_deck_ci95")}
    return summary


def audit(path, entries, models, league=None):
    report = dict(simulations=0, replayed=0, games_sha256=sha(path))
    known = set(a.read_archive()["train"]["opponents"])
    with gzip.open(path,"rt",encoding="utf8",newline="") as stream:
        reader = csv.reader(stream)
        audit_dec.compare(next(reader,None),HEADER,"header")
        for mode in MODES:
            totals, labels, forms = {k:[] for k in models}, [], []
            for form in range(3):
                jobs, names = schedule(entries,mode,form)
                groups = {}
                for model, weights in models.items():
                    rows = [audit_dec.parse(next(reader,[]),mode,names[i//2],job,model)
                            for i,job in enumerate(jobs)]
                    if league is not None:
                        repeat, = league.evaluate([weights],jobs[:2],models["g96"])
                        audit_dec.compare(repeat,rows[:2],"replay")
                        report["replayed"] += 2
                    groups[model] = rows
                    totals[model].extend(rows)
                    report["simulations"] += len(rows)
                labels.extend(names)
                forms.append(results(groups,names))
            indices = [i for i,k in enumerate(labels) if k not in known]
            unseen = None
            if indices:
                subset = {k:[r for i in indices for r in rows[2*i:2*i+2]] for k,rows in totals.items()}
                unseen = results(subset,[labels[i] for i in indices])
            report[mode] = dict(total=results(totals,labels), forms=forms, unseen=unseen)
        if next(reader,None) is not None:
            raise ValueError("Trailing simulation records")
    return report


def challenger(record):
    """Do not promote a rejected model or run the parent against itself twice."""
    if record["split"] != "validation":
        raise ValueError("Validation selection required")
    matching = [v for v in record["ranking"] if v["generation"]==record["generation"]
                and v["weights"]==record["weights"]]
    if len(matching)!=1:
        raise ValueError("Invalid selection")
    if record["generation"]:
        return matching[0], True
    candidates = [v for v in record["ranking"] if v["generation"] and v["weights"]!=record["weights"]]
    return max(candidates,key=lambda v:v["grade"]), False


def check_mix(mix):
    audit_dec.compare({k:mix[k] for k in ("repo","revision","after_revision","blobs","after_utc","through_utc")},
                      dict(repo=recent.REPO, revision=REF, after_revision=recent.REF,
                           blobs=FILES, after_utc=START, through_utc=END))
    if (not 0 < mix["views"] <= 2*mix["games"] or sum(mix["modes"].values())!=mix["games"]
            or mix["rows"]!=sum(mix[k] for k in ("games","duplicates","malformed",
                                                 "other_mode_or_lower","excluded_time"))):
        raise ValueError("Invalid archive counts")


def run(command, folder, candidate, workers):
    parent = locked(BEST)
    record = risk_eval.load_candidate(candidate)
    trial, accepted = challenger(record)
    models = dict(g84=a.baseline(), g96=parent["weights"], risk=trial["weights"])
    if record["ranking"][0]["weights"]!=models["g96"] or models["risk"]==models["g96"]:
        raise ValueError("Wrong baseline or duplicate models")
    meta = dict(g96_sha256=sha(BEST), candidate_sha256=sha(candidate),
                worker_sha256=sha(build_holdout.EXE), engine=build_holdout.fingerprint(),
                risk_generation=trial["generation"], passed_selection=accepted,
                forms=list(a.LABELS), source_sha256=sha(Path(__file__)),
                regression_code_sha256=sha(Path(risk_eval.__file__)),
                opponent="fixed heuristic, g96 on exact form match",
                primary="base score, equal weight per friendly form, paired by seed and seat")
    folder.mkdir(parents=True,exist_ok=True)
    data, games, report = (folder/k for k in ("mix.json","games.csv.gz","evaluation.json"))
    partial = folder/"games.partial.csv.gz"
    if command=="evaluate" and any(p.exists() for p in (games,report,partial)):
        raise FileExistsError("Use a fresh output folder")
    if command=="evaluate" and not data.exists():
        mix = extract(files())
        check_mix(mix)
        arena.save(data,mix)
    mix = json.loads(data.read_text("utf8"))
    check_mix(mix)
    entries, excluded = pool(mix)
    meta.update(mix_sha256=sha(data), views=mix["views"], excluded=excluded, decks=len(entries))
    print("risk generation",trial["generation"],"passed selection",accepted,
          "views",mix["views"],"excluded",excluded,"decks",len(entries),flush=True)
    with evaluation_league(workers) as league:
        if command=="evaluate":
            simulate(league,partial,entries,models)
        result = audit(partial if command=="evaluate" else games,entries,models,league)
    result.update(meta)
    if (result["simulations"]!=144*(mix["views"]-excluded) or sha(candidate)!=meta["candidate_sha256"]
            or sha(BEST)!=meta["g96_sha256"] or sha(data)!=meta["mix_sha256"]):
        raise ValueError("Changed data, model or schedule")
    if command=="evaluate":
        partial.rename(games)
        arena.save(report,result)
    else:
        audit_dec.compare(json.loads(report.read_text("utf8")),result)
    print(result["simulations"],"games,",result["replayed"],"replayed")
    for mode in MODES:
        print(mode,result[mode]["total"])


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=("evaluate","verify"))
    parser.add_argument("--out",type=Path,default=OUT)
    parser.add_argument("--candidate",type=Path,default=risk_train.PICK)
    parser.add_argument("--workers",type=int,default=6)
    args = parser.parse_args()
    run(args.command,args.out,args.candidate,args.workers)

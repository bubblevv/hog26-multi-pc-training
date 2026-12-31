"""Recheck the frozen ledgers and build a portable, offline December report."""
import argparse
import csv
import gzip
import json
from pathlib import Path

import arena
import audit_dec
import dec_arena as a
import dec_eval
import dec_observer
import fresh_holdout as fresh
import risk_train
from build_holdout import evaluation_league

OUT = fresh.OUT
OLD = OUT/"previous"


def read(path):
    return json.loads(path.read_text("utf8"))


def difference(before, after):
    games = changed = outcomes = 0
    with gzip.open(before,"rt",encoding="utf8",newline="") as left, \
            gzip.open(after,"rt",encoding="utf8",newline="") as right:
        x, y = csv.reader(left), csv.reader(right)
        for stream in (x,y):
            audit_dec.compare(next(stream,None),dec_eval.HEADER)
        for first,second in zip(x,y,strict=True):
            games += 1
            if first==second:
                continue
            if first[:7]!=second[:7] or not {"heal-spirit","battle-healer"}.intersection(first[2].split(",")):
                raise ValueError("Different schedule or change outside the affected decks")
            changed += 1
            outcomes += first[7]!=second[7]
    return dict(games=games,changed=changed,outcomes=outcomes)


def observations(records):
    actions = eligible = positive = 0
    error = 0.
    for r in records:
        events = []
        for tick,team,card,_,_,mana,cost,evolved,slot in r["events"]:
            if team==r["job"][1]:
                continue
            actions += 1
            tick, card = int(tick),int(card)
            # Compare the pre-play estimate before adding this action. No
            # equipped variant or hidden opponent queue enters the history.
            state = dec_observer.context(dict(tick=tick,form=r["job"][2],events=events))
            bounds = state["mana"]
            if not bounds or bounds[0]!=bounds[1] or abs(mana-bounds[0])>.01:
                raise ValueError("Inconsistent pre-play mana")
            error = max(error,abs(mana-bounds[0]))
            key = a.name(card) if card>=0 else None
            prediction = state["enemy_evolved_next"].get(key)
            if state["cycle"].get(key):
                raise ValueError("Impossible rotation in trace")
            if prediction is not None:
                eligible += 1
                positive += prediction
                if prediction != bool(evolved):
                    raise ValueError("Incorrect evolution countdown")
            events.append(dict(tick=tick,team=1,card=key,cost=cost,ability=slot>=0,evolved=bool(evolved)))
    return dict(actions=actions,eligible_evolutions=eligible,positive=positive,max_mana_error=error)


def rerun_previous(folder,workers):
    folder.mkdir(exist_ok=False,parents=True)
    with evaluation_league(workers) as league:
        dec_eval.evaluate(league,dec_eval.BEST,folder/"evaluation.json")
    arena.save(folder/"audit.json",audit_dec.audit(folder))


def verify(workers):
    fresh.run("verify",OUT,risk_train.PICK,workers)
    checked = audit_dec.audit(OLD)
    audit_dec.compare(checked,read(OLD/"audit.json"))
    previous = read(OLD/"traces.json")["rows"]
    with evaluation_league(workers) as league:
        for model,weights in (("g84",a.baseline()),("learned",dec_eval.locked(dec_eval.BEST)["weights"])):
            rows = [r for r in previous if r["model"]==model]
            jobs = [(*r["job"][:3],tuple(r["job"][3])) for r in rows]
            replay, = league.evaluate([weights],jobs,a.baseline(),trace=True)
            for r,(row,events) in zip(rows,replay,strict=True):
                audit_dec.compare(row,r["row"])
                audit_dec.compare(events,r["events"])
    audit_dec.check_hash(a.OUT/"games.csv.gz",read(a.OUT/"evaluation.json")["games_sha256"])
    changes = dict(previous=difference(a.OUT/"games.csv.gz",OLD/"games.csv.gz"),
                   fresh=difference(OUT/"uncorrected.csv.gz",OUT/"games.csv.gz"))
    return dict(changes=changes, observation=observations(previous),
                replayed=len(previous)+read(OUT/"evaluation.json")["replayed"],
                files={str(p.relative_to(arena.ROOT)):dec_eval.sha(p) for p in (
                    a.OUT/"selected.json",a.OUT/"international.json",a.OUT/"games.csv.gz",
                    risk_train.PICK,OUT/"mix.json",OUT/"uncorrected.csv.gz",OUT/"games.csv.gz",
                    OLD/"games.csv.gz",OLD/"evaluation.json",OUT/"evaluation.json",
                    OLD/"traces.json",a.OUT/"teacher_test.json",a.OUT/"playbook.json",
                    a.OUT/"vision_history.json",a.OUT/"patterns.json")})


def data(verified):
    new, previous = read(OUT/"evaluation.json"),read(OLD/"evaluation.json")
    teacher = read(a.OUT/"teacher_test.json")
    for key in ("model","prior"):
        audit_dec.check_hash(a.OUT/f"teacher_{key}.json",teacher[key+"_sha256"])
    playbook = read(a.OUT/"playbook.json")
    families = previous["base"]["total"]["families"]
    matchups = read(a.OUT/"matchups.json")
    audit_dec.check_hash(a.OUT/"matchup_model.json",matchups["model_sha256"])
    groups = {}
    for key,x in families.items():
        groups[key] = dict(decks=x["decks"],games=x["learned"]["games"],
                           g84=x["g84"]["score"],g96=x["learned"]["score"],
                           change=x["change"],ci=x["by_deck_ci95"],
                           reply=playbook["answers"][key],human=matchups["cards"][key])
    return dict(new=new,previous={k:previous[k]["total"] for k in ("base","stress","duel")},
                groups=groups,teacher=teacher["scores"],plays=teacher["plays"],
                forms=list(a.LABELS), cards=dict(zip(map(a.name,arena.IDS),arena.CARDS)),
                placements=playbook["cards"], hog=playbook["hog"], patterns=read(a.OUT/"patterns.json"),
                vision=read(a.OUT/"vision_history.json"),audit=verified)


def render(payload):
    template = Path(__file__).with_name("dec_report.html").read_text("utf8")
    encoded = json.dumps(payload,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    return template.replace("{{DATA}}",encoded.replace("<",r"\u003c"))


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rerun-previous", type=Path, help="Reproduce the earlier assessment in a new folder")
    parser.add_argument("--workers",type=int,default=2)
    args = parser.parse_args()
    if args.rerun_previous:
        rerun_previous(args.rerun_previous,args.workers)
    else:
        evidence = verify(args.workers)
        html = render(data(evidence))
        arena.save(OUT/"verification.json",evidence)
        (OUT/"report.html").write_text(html,encoding="utf8")
        print(evidence["changes"],evidence["observation"])

"""Frozen-policy one-shot test, including a trace audit for every answer."""
import argparse
from collections import defaultdict
import hashlib
import json
import time

import defense as d
import defense_curriculum as dc
from defense_policy import DIR, MODEL, Policy, route, outcome
from learn_defense import trial_group, meter, MASS
from train_defense import _json_task
from build_coach import fingerprint


def comparison(rows):
    def paired(label):
        return dict(better=sum(r["learned"]["damage"]<r[label]["damage"] for r in rows),
                    worse=sum(r["learned"]["damage"]>r[label]["damage"] for r in rows),
                    damage_saved=sum(r[label]["damage"]-r["learned"]["damage"] for r in rows))
    need = [r for r in rows if r["idle"]["damage"] or r["idle"]["remaining"]]
    score = dict(n=len(rows), need=len(need),
                 active_clean=sum(not r["learned"]["remaining"] and not r["learned"]["damage"] for r in need),
                 unnecessary=sum(r["learned"]["spent"]>0 for r in rows if
                                 not r["idle"]["damage"] and not r["idle"]["remaining"]),
                 vs_base=paired("base"), vs_idle=paired("idle"))
    for label in ("base","idle","learned"):
        score[label] = meter([r[label] for r in rows])
    if all("search" in r for r in rows):
        score.update(vs_search=paired("search"), search=meter([r["search"] for r in rows]))
    return score


def summarize_rows(tasks, rows):
    groups = defaultdict(list)
    for q,r in zip(tasks,rows,strict=True):
        group = trial_group(q)
        groups["all"].append(r)
        groups[group].append(r)
        groups[group+"/"+q.key].append(r)
        groups["reaction/"+str(q.react)].append(r)
        groups["mana/"+str(q.start)].append(r)
        if len(q.wave)==1:
            groups["single"].append(r)
        if group=="core":
            groups["zone/"+q.key+"/"+q.zone].append(r)
        if group=="combo":
            groups["pair/"+str(q.wave[0][1])+"+"+str(q.wave[1][1])].append(r)
    return {key: comparison(values) for key, values in groups.items()}


def check_split(tasks):
    val = set(map(dc.signature,dc.cases("validation")))
    train = set(map(dc.signature,dc.cases("train")))
    source = json.loads(MASS.read_bytes())["results"][len(d.syllabus()):]
    train.update(dc.signature(dc.task(r["task"])) for r in source)
    del source
    test = set(map(dc.signature,tasks))
    if len(test)!=len(tasks) or test & (val|train) or val & train:
        raise RuntimeError("Question leakage across data splits")
    return dict(teacher_unique=len(train), validation_unique=len(val), test_unique=len(test),
                intersections=0, train_reactions=dc.SPLITS["train"],
                validation_reactions=dc.SPLITS["validation"], test_reactions=dc.SPLITS["test"])


def play(lab, model, q, reference=False):
    plan = model.decide(q)
    if not set(m[1] for m in plan).issubset(q.order[:4]):
        raise RuntimeError("Unrevealed card in answer")
    if len(q.wave)>1:
        earlier = model.predict(q.wave[:-1],q.order[:4],q.start,q.react)
        until = q.wave[-1][0]+q.react
        if [m for m in plan if m[0]<until]!=[m for m in earlier if m[0]<until]:
            raise RuntimeError("A later attack changed an earlier action")
    r = lab.run(q,"manual",plan,trace=True)
    d.audit(q,r)
    if route(r["plan"])!=plan:
        raise RuntimeError(f"Illegal response at {q.tag}")
    expected = model.table[q.wave].get(plan)
    if expected and expected.value!=outcome(r):
        raise RuntimeError(f"Inconsistent value at {q.tag}")
    del r["events"], r["frames"]
    result = dict(task=_json_task(q), learned=r, base=lab.run(q,"base"),
                  idle=lab.run(q), recorded=expected is not None)
    if result["base"]["damage"]>13312:
        raise RuntimeError(f"Invalid frozen baseline at {q.tag}")
    if reference:
        result["search"]=lab.run(q,"search",width=8)
    return result


def test(args):
    start = time.monotonic()
    meta = json.loads(MODEL.read_bytes())["meta"]
    if meta["engine"]!=fingerprint():
        raise RuntimeError("Rebuild the response policy for this engine")
    digest = hashlib.sha256(MODEL.read_bytes()).hexdigest()
    model = Policy.load()
    tasks = dc.cases("test")
    sizes = check_split(tasks)
    folder = DIR/"test"/digest[:12]
    print("frozen",digest, sizes,flush=True)
    rows=[]
    with d.Lab(args.workers) as lab:
        for i, batch in dc.chunks(tasks,512):
            path = folder/f"results_{i:06d}.json"
            if path.is_file():
                items = json.loads(path.read_bytes())
                if [dc.task(r["task"]) for r in items]!=batch:
                    raise ValueError("Mismatched test cases")
            else:
                items=lab.map(lambda q:play(lab,model,q,trial_group(q)=="core"),batch)
                dc.atomic(path,items)
            rows.extend(items)
            print(f"tested={len(rows)}/{len(tasks)} elapsed={time.monotonic()-start:.1f}s",flush=True)
    if digest!=hashlib.sha256(MODEL.read_bytes()).hexdigest():
        raise RuntimeError("Model changed during test")
    summary=summarize_rows(tasks,rows)
    report=dict(policy_sha256=digest,workers=args.workers,split=sizes,summary=summary,
                batches=folder.name, audited=len(rows), recorded=sum(r["recorded"] for r in rows),
                elapsed=round(time.monotonic()-start,3))
    dc.atomic(DIR/"test.json",report)
    for k in ("all","core","combo","other"):
        print(k,summary[k],flush=True)


def read_test():
    report=json.loads((DIR/"test.json").read_bytes())
    if hashlib.sha256(MODEL.read_bytes()).hexdigest()!=report["policy_sha256"]:
        raise ValueError("Test report is for a different policy")
    rows=[]
    for path in sorted((DIR/"test"/report["batches"]).glob("results_*.json")):
        rows.extend(json.loads(path.read_bytes()))
    if len(rows)!=report["audited"]:
        raise ValueError("Incomplete test")
    return report,rows


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers",type=int,choices=range(2,21),default=16)
    test(p.parse_args())


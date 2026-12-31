"""Fit offline response values, improve them by rollouts, then freeze for testing."""
import argparse
import collections
from dataclasses import replace
import hashlib
import json
import random
import time

import defense as d
import defense_policy as dp
import defense_curriculum as dc
from build_coach import fingerprint
from defense_curriculum import atomic, cases, chunks, task
from defense_policy import DIR, MODEL, Policy, route, requirements

MASS = d.OUT / "training_massive.json"
COURSE = dc.ROOT / "all_w8_r0"
BASES = {q.wave: q for q in dc.situations()}
CORE = {d.a.name(c) for c in d.CORE}


def trial_group(q):
    return "combo" if len(q.wave)>1 else "core" if q.key in CORE else "other"


def meter(rows):
    return dict(n=len(rows), clean=sum(not r["damage"] and not r["remaining"] for r in rows),
                damage=sum(r["damage"] for r in rows), spent=sum(r["spent"] for r in rows),
                leak=round(sum(r["leak"] for r in rows), 2),
                unresolved=sum(r["remaining"]>0 for r in rows),
                idle=sum(not r["plan"] for r in rows),
                damage_ge_3584=sum(r["damage"]>=3584 for r in rows))


def summarize(tasks, results):
    groups = collections.defaultdict(list)
    for q, r in zip(tasks, results, strict=True):
        groups["all"].append(r)
        groups[trial_group(q)].append(r)
        if trial_group(q) == "core":
            groups[q.key].append(r)
    return {key: meter(values) for key, values in groups.items()}


def measure(lab, model, validation, name, meta):
    def run(q):
        plan = model.decide(q)
        r = lab.run(q, "manual", plan)
        if r["damage"]>13312 or route(r["plan"]) != plan:
            raise RuntimeError(f"Illegal move {q.tag} {plan}")
        return r
    vals = lab.map(run, validation)
    stats = summarize(validation, vals)
    stat = stats["all"]
    nopts = sum(map(len, model.table.values()))
    rec = dict(stage=name, options=nopts, teachers=meta["teachers"],
               rollouts=meta["rollouts"], validation=stats)
    meta["curve"].append(rec)
    print(f"{name}: {stat['n']} validation, {nopts} options, "
          f"damage={stat['damage']} clean={stat['clean']} spent={stat['spent']}", flush=True)
    atomic(DIR/"curve.json", meta["curve"])


def absorb(model, rows, meta):
    for row in rows:
        q = task(row["task"])
        if q.react not in dc.SPLITS["train"] or q.wave not in BASES:
            raise ValueError("Not a training question")
        for k in ("idle", "best"):
            model.observe(q, row[k])
        meta["teachers"] += 1
        meta["teacher_simulations"] += row["best"]["tested"]


def fit(lab, model, validation, meta):
    data = json.loads(MASS.read_bytes())
    if data["failures"] or data["completed"] != data["tasks"] or data["replicates"]!=64:
        raise RuntimeError("Incomplete starting batch")
    rows = data["results"][len(d.syllabus()):]
    if len(rows) != 64*350:
        raise RuntimeError("Unexpected starting batch")
    common = [q for q in validation if trial_group(q)=="core" and
              (q.key!="balloon" or q.zone!="back")]
    for i, batch in chunks(rows, 350):
        n = i//350+1
        if any(not r["task"]["tag"].startswith(f"blind-{n-1}-") for r in batch):
            raise ValueError("Unexpected replicate")
        absorb(model, batch, meta)
        if n in (1, 4, 16, 32, 48, 64):
            measure(lab, model, common, f"core_{n}", meta)
    del data, rows
    ident = json.loads((COURSE/"manifest.json").read_bytes())
    train = cases("train")
    if ident["engine"] != fingerprint() or ident["tasks"] != hashlib.sha256(repr(train).encode()).hexdigest():
        raise RuntimeError("Incompatible course")
    for i, batch in chunks(train, ident["size"]):
        rows = json.loads((COURSE/f"batch_{i:06d}.json").read_bytes())
        if [task(r["task"]) for r in rows] != batch:
            raise ValueError("Wrong teacher batch")
        absorb(model, rows, meta)
    model.pareto()
    measure(lab, model, validation, "all_cards", meta)


def placement(q, c):
    _, _, x, y = q.wave[-1]
    near = x<8.5
    def side(v):
        return v if near else 17-v
    if c == 25:
        return [(side(a),b) for a,b in ((7,11),(8,10),(6,10),(5,9),(7,9),(3,11))]
    if c == 6:
        return [(side(a),b) for a,b in ((7,7),(5,8),(2,9),(7,10),(4,3))]
    if c == 33:
        points = [(side(3),b) for b in (3,7,10,13)]
        if y<13:
            points += [(x,max(1,y-1.5)),(x,2)]
        return points
    if c == 7:
        return [(x,y)] + [(side(3),b) for b in (7,9,12,15)]
    points = [(side(a),b) for a,b in ((7,11),(3,10),(5,9),(8,12),(3,14),(6,6))]
    if y<13:
        points += [(x,y),(side(3),3.5),(side(.5),6),(side(3),8.5),(side(5.5),6)]
    return points


def mirror(wave):
    return tuple((t,c,17-x,y) for t,c,x,y in wave)


def basics(model, q, options, rng):
    """Explore each available counter, including cheaper single-card responses."""
    active = options[()].value
    if not active[0] and not active[1]:
        return
    if d.a.BASE[q.key] in d.DIRECT | d.PASSIVE:
        return
    for p in model.table.get(mirror(q.wave), {}):
        yield mirror(p)
    for plan in options:
        for i in range(len(plan)):
            yield plan[:i]+plan[i+1:]
        if plan:
            for delay in (2, 6, 10, 14):
                shift = delay-plan[0][0]
                yield tuple((t+shift,c,x,y) for t,c,x,y in plan)
                if len(plan)>1 and plan[1][0] >= delay+10:
                    yield ((delay,*plan[0][1:]), *plan[1:])
    for c in d.DECK:
        if c==15 and q.wave[0][1] not in (92,93,94,95):
            continue
        for x,y in placement(q,c):
            times = (2,6,10,14,18,24,29,36,48,57,72,85) if q.key in CORE else (2, 14, 29, 57)
            for t in times:
                yield ((t,c,x,y),)


def altered(q, plan, hand, rng, low=2, fixed=()):
    """Change time, position, order, or the support card, keeping the past fixed."""
    free = list(plan[len(fixed):])
    used = {x[1] for x in plan}
    choices = [c for c in hand if c not in used and (c!=15 or q.wave[0][1] in (92,93,94,95))]
    op = rng.randrange(9)
    if choices and len(plan)<4 and (op in (0,1,2) or not free):
        c = rng.choice(choices)
        t = rng.choice([low,low+10,low+20,low+30,low+45,low+60,low+82,
                        plan[-1][0]+10 if plan else low,
                        rng.randrange(low, max(low+1, min(200,q.limit)))])
        free.append((t,c,*rng.choice(placement(q,c))))
    elif free:
        j = rng.randrange(len(free))
        t,c,x,y = free[j]
        if op==3 and len(free)>1:
            del free[j]
        else:
            if op==4 and choices:
                c = rng.choice(choices)
            if op in (4,5):
                x,y = rng.choice(placement(q,c))
            if op in (6,7):
                x = min(17,max(0,x+rng.choice([-2,-1,-.5,0,.5,1,2])))
                y = min(32,max(1,y+rng.choice([-2,-1,-.5,0,.5,1,2])))
            if op in (0,1,2,7,8):
                t = max(low,t+rng.choice([-28,-15,-7,-3,-1,1,3,7,15,28]))
            free[j] = (t,c,x,y)
    out = list(fixed)
    for t,c,x,y in sorted(free):
        out.append((max(low,t,out[-1][0]+10 if out else 0),c,x,y))
    return tuple(out)


def variations(model, q, options, rng, epoch):
    combo = len(q.wave)>1
    if not combo and epoch == 0:
        yield from basics(model, q, options, rng)
        return
    if not combo and (d.a.BASE[q.key] in d.DIRECT | d.PASSIVE or not any(options[()].value[:2])):
        return
    pool = tuple(options.values())
    repeats = 4 if combo else 6 if q.key in CORE else 2
    for j, hand in enumerate(dc.HANDS):
        bits = dp.mask(hand)
        available = [o for o in pool if not o.bits & ~bits]
        for k in range(repeats):
            start = 3 + (j+3*k+epoch)%8
            react = 2 + 2*((j+2*k+3*epoch)%7)
            fixed, low = (), react
            if combo:
                prev = model.predict(q.wave[:1], hand, start, react)
                low += q.wave[1][0]
                fixed = tuple(m for m in prev if m[0]<low)
                yield fixed
                yield prev
                if epoch==0:
                    for r in sorted(available, key=lambda x:x.score(start))[:6]:
                        tail = [m for m in r.plan if m[1] not in {a[1] for a in fixed}]
                        out = list(fixed)
                        for t,c,x,y in tail:
                            out.append((max(low, t, out[-1][0]+10 if out else 0), c,x,y))
                            yield tuple(out)
            if epoch==0:
                continue
            eligible = (o for o in available if o.minimum<=start and o.first>=react and
                        (not combo or tuple(m for m in o.plan if m[0]<low)==fixed))
            opt = min(eligible, key=lambda x:x.score(start), default=None)
            plan = opt.plan if opt else fixed
            difficult = opt is None or any(opt.value[:2])
            if not difficult and opt.spent<=2:
                continue
            count = (10 if q.key in CORE or combo else 4) if difficult else 2
            for _ in range(count):
                yield altered(q, plan, hand, rng, low, fixed)


def expand(lab, model, meta, epoch):
    """Use independent manual trials to score new plans, never validation rows."""
    started = time.monotonic()
    rng = random.Random(993518+epoch)
    before = meta["rollouts"]
    valid = 0
    def simulate(job):
        q, plan = job
        return lab.run(q, "manual", plan)
    for wave, base in BASES.items():
        opts = model.table[wave]
        proposals = dict.fromkeys(variations(model, base, opts, rng, epoch))
        jobs = []
        for p in proposals:
            if p in opts or not p or p[0][0]<2 or p[-1][0]>=base.limit:
                continue
            bits, minimum, first, cost = requirements(p)
            if minimum > 10:
                continue
            # Evaluate feasible plans only on training conditions. Mana and
            # response delay determine feasibility, not future draw order.
            order = d.opening(m[1] for m in p)
            jobs.append((replace(base, start=10, react=2, order=order), p))
        for i, batch in chunks(jobs, 1024):
            for (q, plan), r in zip(batch,lab.map(simulate,batch),strict=True):
                meta["rollouts"] += 1
                if r["damage"] == 100000:
                    # The worker rejects blocked tiles or an action scheduled
                    # after the fight ended. No such move enters the model.
                    meta["rejected"] += 1
                    continue
                if route(r["plan"])!=plan:
                    raise RuntimeError(f"Replay mismatch at {q.tag}")
                model.observe(q, r)
                valid += 1
    model.pareto()
    print(f"epoch={epoch} attempts={meta['rollouts']-before} valid={valid} "
          f"elapsed={time.monotonic()-started:.1f}s", flush=True)


def objective(s):
    return s["damage"] + 16*s["spent"] + 1500*s["unresolved"] + 5*s["leak"]


def train(args):
    validation = cases("validation")
    if args.resume:
        state = DIR/"latest.json"
        model = Policy.load(state)
        meta = json.loads(state.read_bytes())["meta"]
        if meta["engine"] != fingerprint():
            raise RuntimeError("Incompatible checkpoint")
    else:
        model = Policy()
        meta = dict(engine=fingerprint(), workers=args.workers, teachers=0, teacher_simulations=0,
                    rollouts=0, rejected=0, epoch=-1, curve=[], best=None, stalled=0)
    with d.Lab(args.workers) as lab:
        if not args.resume:
            fit(lab, model, validation, meta)
            meta["best"] = objective(meta["curve"][-1]["validation"]["all"])
            atomic(MODEL, model.export(meta))
            atomic(DIR/"latest.json", model.export(meta))
        for epoch in range(meta["epoch"]+1, args.rounds):
            expand(lab, model, meta, epoch)
            meta["epoch"] = epoch
            measure(lab, model, validation, f"improve_{epoch}", meta)
            obj = objective(meta["curve"][-1]["validation"]["all"])
            gain = 1-obj/meta["best"]
            meta["stalled"] = meta["stalled"]+1 if gain<.002 else 0
            if obj<meta["best"]:
                meta["best"] = obj
                atomic(MODEL, model.export(meta))
            atomic(DIR/"latest.json", model.export(meta))
            print(f"objective={obj:.2f} validation improvement={gain:.3%} "
                  f"small_steps={meta['stalled']}",flush=True)
            if meta["stalled"] >= 3 and epoch>=5:
                break
    print(f"saved {MODEL}, {meta['teachers']} teacher cases, {meta['rollouts']} proposals", flush=True)


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers", type=int, default=16, choices=range(2,21))
    p.add_argument("--rounds", type=int, default=18)
    p.add_argument("--resume", action="store_true")
    train(p.parse_args())


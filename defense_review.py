"""Render a standalone, offline text and numerical review of the frozen test."""
import json
from collections import defaultdict
from pathlib import Path

import defense as d
import defense_cards as guide
import defense_expert as history
from defense_curriculum import task
from defense_policy import DIR, MODEL, outcome
from evaluate_defense import read_test, comparison

TEMPLATE = Path(__file__).with_name("defense_review.html")
TARGET = DIR / "review.html"


def examples(rows):
    """Include setbacks as well as economical wins, across multiple placements."""
    picks = {}
    def add(label, sub, key):
        if sub:
            r = min(sub, key=lambda r: (*key(r), r["task"]["tag"]))
            picks.setdefault(r["task"]["tag"],(label,r))
    def delta(r):
        return r["learned"]["damage"]-r["base"]["damage"]
    good = [r for r in rows if r["idle"]["damage"] and not r["learned"]["damage"]
            and not r["learned"]["remaining"]]
    add("省费无伤",good,lambda r:(r["learned"]["spent"],r["learned"]["leak"],delta(r)))
    add("比旧策略失血更多",[r for r in rows if delta(r)>0],lambda r:(-delta(r),))
    add("最高塔伤",[r for r in rows if r["learned"]["damage"]],
        lambda r:(-r["learned"]["damage"],))
    add("比旧策略减伤最多",[r for r in rows if delta(r)<0],lambda r:(delta(r),))
    add("无需出牌",[r for r in rows if not r["idle"]["damage"] and not r["learned"]["plan"]],
        lambda r:(r["task"]["start"],))
    add("低费起手",rows,lambda r:(r["task"]["start"],r["learned"]["damage"]))
    add("较迟反应",rows,lambda r:(-r["task"]["react"],-r["learned"]["damage"]))
    for zone in sorted({r["task"]["zone"] for r in rows}):
        if any(r["task"]["zone"]==zone for label,r in picks.values()):
            continue
        add("其他落点",[r for r in rows if r["task"]["zone"]==zone],
            lambda r:(r["learned"]["damage"],r["learned"]["spent"]))
    return list(picks.values())


def trace(lab, item):
    label, row = item
    q = task(row["task"])
    plan = row["learned"]["plan"]
    r = lab.run(q, plan=plan, trace=True)
    d.audit(q,r)
    if outcome(r)!=outcome(row["learned"]) or r["plan"]!=plan:
        raise ValueError("Review diverged from the measured test")
    delayed = None
    if plan:
        alt = lab.run(q,plan=[(t+10,c,x,y) for t,c,x,y in plan])
        if alt["damage"]<=13312:
            delayed = [alt["damage"],alt["remaining"]]
    # A frame at tick t is sampled just before deployment at t. Keep the
    # exact resource meter on each event, and the first frame after it.
    frames = r["frames"]
    markers = defaultdict(list)
    for e in r["events"]:
        i = next(i for i,f in enumerate(frames) if f[0]>e["t"])
        markers[i].append([e[k] for k in ("t","team","card","x","y","cost","before")])
    snapshots = []
    for i,f in enumerate(frames):
        if i not in (0,len(frames)-1) and i not in markers and f[3:6]==frames[i-1][3:6] and f[0]%20:
            continue
        snapshots.append([f[0],f[1],f[2],f[3:6],f[9],markers[i]])
    return dict(label=label,id=q.tag,start=q.start,delay=q.react,zone=q.zone,side=q.side,
                wave=q.wave,hand=q.order[:4],timeline=snapshots,late=delayed,
                damage=r["damage"],spent=r["spent"],remaining=r["remaining"],leak=r["leak"],
                base=row["base"]["damage"],idle=row["idle"]["damage"],
                search=row["search"]["damage"] if "search" in row else None)


def data():
    guide.validate()
    report, rows = read_test()
    meta = json.loads(MODEL.read_bytes())["meta"]
    curve = json.loads((DIR/"curve.json").read_bytes())
    names = {cid:guide.CARDS[slug]["name"] for slug,cid in d.a.BASE.items()}
    groups = defaultdict(list)
    for r in rows:
        w = r["task"]["wave"]
        key = r["task"]["key"] if len(w)==1 else "+".join(str(m[1]) for m in w)
        groups[key].append(r)
    cases, selected = {}, []
    for key, group in groups.items():
        slug = group[0]["task"]["key"]
        choices = examples(group)
        cases[key] = dict(summary=comparison(group), slug=slug,
                          name=" ＋ ".join(names[m[1]] for m in group[0]["task"]["wave"]),
                          ids=[r["task"]["tag"] for _,r in choices])
        selected.extend(choices)
    with d.Lab(16) as lab:
        replays = lab.map(lambda item:trace(lab,item), selected)
    print(f"validated {len(replays)} traced cases for {len(groups)} groups",flush=True)
    for slug,c in guide.CARDS.items():
        if not c["supported"]:
            cases[slug]=dict(name=c["name"],slug=slug,ids=[])
    return dict(names=names,cards=guide.CARDS,own=guide.OWN,
                history={s:history.sentence(s) for s in guide.CARDS},
                core=[d.a.name(c) for c in d.CORE],cases=cases,
                replays={r["id"]:r for r in replays},
                summary=report["summary"],split=report["split"],audit=report["audited"],
                curve=curve, selected=meta["curve"][-1]["stage"], workers=meta["workers"],
                training=meta["teachers"],rollouts=meta["rollouts"]-meta["rejected"],
                model=report["policy_sha256"][:12])


if __name__=="__main__":
    js = json.dumps(data(),ensure_ascii=False,separators=(",",":"),allow_nan=False).replace("<", r"\u003c")
    template = TEMPLATE.read_text("utf8")
    if template.count("/*DATA*/")!=1:
        raise ValueError("Review template has changed")
    tmp=TARGET.with_suffix(".tmp")
    tmp.write_text(template.replace("/*DATA*/",js), "utf8")
    tmp.replace(TARGET)
    print(TARGET, TARGET.stat().st_size)

